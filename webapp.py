"""The web version: a small FastAPI server that runs on your own computer.

To start it, run this file (right-click > Run in PyCharm, or "python webapp.py"), then open
http://127.0.0.1:8000 in a browser.  To stop it, press the red Stop button in PyCharm or Ctrl+C.

There are no game rules here.  Every command calls gameservices or Party, the same code the desktop
app uses, and every reply is the whole screen (Session.state), which webpage.html then draws.

There is one Session, held in memory: whoever opens the page shares the same party, and it is lost
when the server stops unless it's saved.  Saves go in the same "party" folder, in the same format, as the
desktop app's, so either program can open them.  Separate players come with accounts and the database.
"""

import os
import threading
from typing import Literal, Optional

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, field_validator

import datalocus
import gameservices
import psionics
from character import CharacterEventType
from gameevents import EventBus
from generationconfig import DEFAULT_OA_LABEL, LEVEL_OPTIONS, OA_BLEND_OPTIONS, GenerationConfig
from party import Party, PartyEventType

PROJECT_FOLDER = os.path.dirname(os.path.abspath(__file__))
PAGE_PATH = os.path.join(PROJECT_FOLDER, 'webpage.html')
SAVE_FOLDER = os.path.join(PROJECT_FOLDER, 'party')     # shared with the desktop app
SAVE_SLOTS = 8
ATTRIBUTES = ('Str', 'Int', 'Wis', 'Dex', 'Con', 'Cha', 'Com')
XP_AWARD = 1000                                         # the desktop app's "Award 1000xp" button


# ===========================================================================
# WHAT THE PAGE DISPLAYS
# ===========================================================================

def is_classed(char):                                   # False for 0-level units, wights and other monsters
    return list(char.classes) != ['0-level']


def character_sheet(char):
    """Return a unit's display values as plain data, ready to send as JSON.

    One sheet serves every kind of unit.  A value the unit doesn't have is None, and the page shows a
    dash (owner ruling, 2026-12-25: atypical units are anomalies to display, never errors).

    For display only: this is NOT the save format, and it leaves out internals such as dual_class."""
    classed = is_classed(char)
    scores = {name: char.attributes.get(name) for name in ATTRIBUTES}
    has_str = scores['Str'] is not None and 'Exc' in char.attributes
    if has_str:
        scores['Str'] = char.display_strength()         # adds exceptional strength, e.g. 18/42
    return {
        'name': char.character_name,
        'level': getattr(char, 'display_level', '') or ('0' if char.display_class else None),
        'race': char.race,
        'character_class': char.display_class or None,
        'gender': char.gender,
        'alignment': char.alignment,
        'age': char.age[0] or None,
        'age_category': char.age[1] or None,
        'height_inches': char.size[0],
        'weight_lbs': char.size[1],
        'hp': char.hp,
        'ac': 10 + char.calculate_ac(),
        'thac0': 20 + char.calculate_thaco(),
        'damage_bonus': int(char.str_damage_bonus()) if has_str else None,
        'movement': char.class_movement(),
        'psionics': psionics.display_strength(char) if hasattr(char, 'psionic_strength') else None,
        'xp': char.xp if classed else None,
        'xp_to_next_level': int(char.next_level[0]) - char.xp if classed else None,
        'next_level_class': char.next_level[1] if classed else None,
        'attributes': [{'name': name, 'score': None if score is None else str(score)}
                       for name, score in scores.items()],
    }


def party_row(char):                                    # one line of the party lists
    sheet = character_sheet(char)
    return {key: sheet[key] for key in ('name', 'race', 'level', 'alignment', 'character_class', 'hp', 'ac',
                                        'thac0', 'damage_bonus', 'movement')}


def archetype_counts(party):
    """Party members per archetype; a multiclass or dual-class member is split evenly between its classes."""
    counts = {'Cleric': 0, 'Fighter': 0, 'Magic User': 0, 'Thief': 0, 'No class': 0}
    for char in party:
        for char_class in char.classes:
            archetype = datalocus.archetype(char_class) if is_classed(char) else 'No class'
            counts[archetype] += 1 / len(char.classes)
    return [{'name': name, 'count': round(count, 2)} for name, count in counts.items()
            if count or name != 'No class']


# ===========================================================================
# THE SESSION: one party, one selected character, one set of settings
# ===========================================================================

class Session:
    def __init__(self):
        self.lock = threading.Lock()                    # one command at a time (also guards the shared OA blend)
        self.event_bus = EventBus()
        self.party = Party(event_bus=self.event_bus)
        self.config = GenerationConfig()
        self.message = ''
        self.unsaved = False                            # True once a party member changes after a save or load
        self._subscribe()
        self.selected = None
        self.new_character()

    def _subscribe(self):                               # same wording as the desktop app's event handlers
        def show(event_type, text):
            def handler(event):
                self.message = text(event.data)
            self.event_bus.subscribe(event_type, handler)
        show(CharacterEventType.CHARACTER_RENAMED, lambda d:
             f"{d['old_name']} is now {d['new_name']}" if d['old_name'] else
             f"{d['new_name']}'s name has been assigned")
        show(CharacterEventType.LEVEL_CHANGED, lambda d: d['message'])
        show(CharacterEventType.CHARACTER_TRANSFORMED, lambda d: d['message'])
        show(PartyEventType.MEMBER_ADDED, lambda d: f"{d['name']} has been added to the party")
        show(PartyEventType.MEMBER_REMOVED, lambda d: f"{d['name']} has been removed from the party")

    def new_character(self):
        self.config.set_oa_frequency(self.config.oa_frequency)      # re-syncs the engine-wide blend
        self.selected = gameservices.generate_character(self.config, event_bus=self.event_bus)

    def new_party(self):
        self.config.set_oa_frequency(self.config.oa_frequency)
        gameservices.generate_party(self.config, self.party, self.event_bus)
        self.selected = self.party.get_member(0)
        self.unsaved = False                            # freshly rolled: nothing to lose by rolling again
        self.message = 'A new party has been generated'

    def load(self, name):
        """Load a saved party.  It is opened and checked separately first, so if anything is wrong with the
        save, the current party is left alone."""
        loaded = Party()
        gameservices.load_party(loaded, name, self.event_bus, location=SAVE_FOLDER)
        for member in loaded:
            party_row(member)
            if is_classed(member):
                member.interactive_dual_class_options()
        self.party.clear()
        for member in loaded:
            self.party.add_member(member)
        if not self.party.is_empty():
            self.selected = self.party.get_member(0)
        self.unsaved = False
        self.message = f'{name} has been loaded'

    def dual_class_options(self):
        return self.selected.interactive_dual_class_options() if is_classed(self.selected) else []

    def describe_transition(self):                      # same wording as the desktop app
        char = self.selected
        verb = 'becomes a Bard' if char.classes == ['Bard'] else f'transitions to {char.classes[0]}'
        self.message = f"{char.character_name} {verb}"

    def state(self):
        message = self.message
        if message.startswith(' '):                     # the domain puts the name first, and this unit has none
            message = 'This character' + message
        position = self.party.get_position(self.selected)
        classed = is_classed(self.selected)
        return {
            'message': message,
            'sheet': character_sheet(self.selected),
            'position': position,                       # the selected unit's party slot, or None
            'party': [party_row(member) for member in self.party],
            'party_size': Party.MAX_SIZE,
            'unsaved': self.unsaved and not self.party.is_empty(),
            'archetypes': archetype_counts(self.party),
            'settings': {'level': self.config.level, 'oa_blend': self.config.oa_blend_label,
                         'dual_class': self.config.dual_class_enabled,
                         'min_level': self.config.min_level, 'max_level': self.config.max_level},
            'can': {                                    # which commands the page offers right now
                'add': position is None and not self.party.is_full(),
                'remove': position is not None,
                'reorder': position is not None and len(self.party) > 1,
                'drain': bool(self.selected.display_class),
                # Not offered to unclassed units: the domain can't yet change a 0-level unit's or a
                # monster's attributes, and xp turns a 0-level unit into a wight.  Needs a ruling.
                'award_xp': classed,
                'adjust': classed,
            },
            'dual_class_options': self.dual_class_options(),
        }


session = Session()
app = FastAPI(title="1E AD&D Character Generator")


def refuse(reason):                                     # the command isn't available right now
    raise HTTPException(status_code=409, detail=reason)


def command(action, changes_party=False):
    """Run one command against the session and return the updated screen."""
    with session.lock:
        session.message = ''
        was_member = session.selected in session.party
        action()
        if changes_party and (was_member or session.selected in session.party):
            session.unsaved = True
        return session.state()


# ===========================================================================
# WHAT THE PAGE SENDS
# ===========================================================================

class Settings(BaseModel):                              # only the settings that changed are sent
    level: Optional[int] = Field(default=None, ge=LEVEL_OPTIONS[0], le=LEVEL_OPTIONS[-1])
    oa_blend: Optional[str] = None
    dual_class: Optional[bool] = None
    min_level: Optional[int] = Field(default=None, ge=LEVEL_OPTIONS[0], le=LEVEL_OPTIONS[-1])
    max_level: Optional[int] = Field(default=None, ge=LEVEL_OPTIONS[0], le=LEVEL_OPTIONS[-1])

    @field_validator('oa_blend')
    @classmethod
    def known_blend(cls, label):
        if label is not None and label not in OA_BLEND_OPTIONS:
            raise ValueError(f"must be one of {', '.join(OA_BLEND_OPTIONS)}")
        return label


class Position(BaseModel):                              # party slot, counting from 0
    position: int = Field(ge=0, lt=Party.MAX_SIZE)


class Slot(BaseModel):                                  # save slot, counting from 1
    slot: int = Field(ge=1, le=SAVE_SLOTS)

    @property
    def save_name(self):
        return f'Slot {self.slot}'


class NewName(BaseModel):
    name: str = Field(max_length=40)


class Adjustment(BaseModel):
    attribute: Literal[ATTRIBUTES]
    adjustment: Literal[-1, 1]


class Destination(BaseModel):
    destination: str


# ===========================================================================
# ROUTES: one per command
# ===========================================================================

@app.get('/', include_in_schema=False)
def page():
    return FileResponse(PAGE_PATH, headers={'Cache-Control': 'no-cache'})


@app.get('/api/options')
def options():                                          # fills the page's dropdowns
    return {'levels': LEVEL_OPTIONS, 'oa_blends': list(OA_BLEND_OPTIONS), 'default_oa_blend': DEFAULT_OA_LABEL}


@app.get('/api/state')
def state():
    with session.lock:
        return session.state()


@app.post('/api/settings')
def change_settings(settings: Settings):
    def action():
        if settings.level is not None:
            session.config.set_level(settings.level)
        if settings.oa_blend is not None:
            session.config.set_oa_blend_label(settings.oa_blend)
        if settings.dual_class is not None:
            session.config.dual_class_enabled = settings.dual_class
        if settings.min_level is not None:              # GenerationConfig keeps min <= max
            session.config.set_min_level(settings.min_level)
        if settings.max_level is not None:
            session.config.set_max_level(settings.max_level)
    return command(action)


@app.post('/api/generate-character')
def generate_character():
    return command(session.new_character)


@app.post('/api/select')
def select(slot: Position):
    def action():
        member = session.party.get_member(slot.position)
        if member is None:
            refuse('That party slot is empty.')
        session.selected = member
    return command(action)


@app.post('/api/rename')
def rename(new: NewName):
    return command(lambda: gameservices.rename(session.selected, new.name.strip()), changes_party=True)


@app.post('/api/adjust-attribute')
def adjust_attribute(change: Adjustment):
    def action():
        if not is_classed(session.selected):
            refuse("This unit's attributes can't be changed yet.")
        gameservices.adjust_attribute(session.selected, change.attribute, change.adjustment)
    return command(action, changes_party=True)


@app.post('/api/drain-level')
def drain_level():
    def action():
        if not session.selected.display_class:
            refuse('This unit has no levels to drain.')
        gameservices.drain_level(session.selected)
    return command(action, changes_party=True)


@app.post('/api/award-xp')
def award_xp():
    def action():
        if not is_classed(session.selected):
            refuse("This unit can't gain experience.")
        _, promoted = gameservices.award_xp(session.selected, XP_AWARD, config=session.config)
        if promoted:
            session.describe_transition()
    return command(action, changes_party=True)


@app.post('/api/dual-class')
def choose_dual_class(choice: Destination):
    def action():
        if choice.destination not in session.dual_class_options():
            refuse(f"{choice.destination} isn't available to this character.")
        gameservices.choose_dual_class(session.selected, choice.destination)
        session.describe_transition()
    return command(action, changes_party=True)


@app.post('/api/add-member')
def add_member():
    def action():
        if not session.party.add_member(session.selected):
            refuse('The party is full, or this character is already in it.')
    return command(action, changes_party=True)


@app.post('/api/remove-member')
def remove_member():                                    # then rolls a new character, as the desktop app does
    def action():
        if not session.party.remove_member(session.selected):
            refuse("This character isn't in the party.")
        session.new_character()
    return command(action, changes_party=True)


@app.post('/api/move-member')
def move_member(slot: Position):
    def action():
        if not session.party.move_member(session.selected, slot.position):
            refuse("This character can't be moved there.")
    return command(action, changes_party=True)


@app.post('/api/sort-party')
def sort_party():
    def action():
        session.party.sort_by_combat_value()
        session.message = 'The party has been sorted by combat value'
    return command(action)                              # not an unsaved change: sorting again costs nothing


@app.post('/api/generate-party')
def generate_party():                                   # replaces the current party
    return command(session.new_party)


# ---------------------------------------------------------------------- saves

@app.get('/api/saves')
def saves():
    with session.lock:
        dates = gameservices.list_saves(location=SAVE_FOLDER)
    names = [f'Slot {number}' for number in range(1, SAVE_SLOTS + 1)]
    return [{'name': name, 'saved': dates[name] if name in dates else None} for name in names]


@app.post('/api/save-party')
def save_party(slot: Slot):                             # overwrites; the page asks first
    def action():
        if session.party.is_empty():
            refuse('There is no party to save.')
        if not gameservices.save_party(session.party, slot.save_name, location=SAVE_FOLDER):
            refuse(f"{slot.save_name} couldn't be saved. The details are in PyCharm's Run window.")
        session.unsaved = False
        session.message = f'The party has been saved in {slot.save_name}'
    return command(action)


@app.post('/api/load-party')
def load_party(slot: Slot):
    def action():
        if slot.save_name not in gameservices.list_saves(location=SAVE_FOLDER):
            refuse(f'{slot.save_name} is empty.')
        try:
            session.load(slot.save_name)
        except Exception as error:                      # a damaged save, or one from a much older version
            print(f'Could not load {slot.save_name}: {error!r}')
            refuse(f"{slot.save_name} couldn't be opened, so your current party is unchanged. "
                   f"The details are in PyCharm's Run window.")
    return command(action)


@app.post('/api/delete-save')
def delete_save(slot: Slot):                            # the page asks first
    def action():
        if not gameservices.delete_save(slot.save_name, location=SAVE_FOLDER):
            refuse(f"{slot.save_name} couldn't be deleted.")
        session.message = f'The save in {slot.save_name} has been deleted'
    return command(action)


if __name__ == '__main__':
    import uvicorn
    uvicorn.run(app, host='127.0.0.1', port=8000)       # 127.0.0.1 = reachable from this computer only
