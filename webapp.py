"""The web version: a small FastAPI server that runs on your own computer.

To start it, run this file (right-click > Run in PyCharm, or "python webapp.py"), then open
http://127.0.0.1:8000 in a browser.  To stop it, press the red Stop button in PyCharm or Ctrl+C.

The public site runs this same file.  Its host sets PORT, and render.yaml tells it the rest.

There are no game rules here.  Every command calls gameservices or Party, the same code the desktop
app uses, and every reply is the whole screen (Session.state), which webpage.html then draws.

Each browser gets a Session of its own, held in memory and found again by a cookie (see Sessions).  It is
lost when the server stops, or after a day without use, unless the party is saved.  Saves go in a PostgreSQL
database (see database.py), not the desktop app's "party" folder.

Only saving, loading and deleting need an account.  Signing in (see signin.py) attaches a player to the session,
and a second cookie keeps that browser signed in for 30 days, even when its session is lost.
"""

import os
import secrets
import sys
import threading
import time
from typing import Annotated, Literal, Optional

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel, Field, ValidationError, field_validator
from sqlalchemy.exc import SQLAlchemyError
from starlette.middleware.sessions import SessionMiddleware

import attributes
import bulkanalysis
import database
import datalocus
import gameservices
import psionics
import selectclass
import signin
from character import CharacterEventType
from gameevents import EventBus
from generationconfig import (DEFAULT_OA_LABEL, GENDER_OPTIONS, LEVEL_OPTIONS, OA_BLEND_OPTIONS, SAMPLESIZE_OPTIONS,
                              GenerationConfig)
from party import Party, PartyEventType

PROJECT_FOLDER = os.path.dirname(os.path.abspath(__file__))
PAGE_PATH = os.path.join(PROJECT_FOLDER, 'webpage.html')
PRIVACY_PATH = os.path.join(PROJECT_FOLDER, 'privacy.html')
SAVE_SLOTS = 8
ATTRIBUTES = ('Str', 'Int', 'Wis', 'Dex', 'Con', 'Cha', 'Com')
SESSION_COOKIE = 'chargen_session'
LOGIN_COOKIE = 'chargen_login'
SESSION_LIFETIME = 24 * 60 * 60                         # seconds without use before a session is dropped
COOKIE_LIFETIME = 30 * 24 * 60 * 60                     # longer, so a page left open can be told its session is gone
MAX_SESSIONS = 500                                      # past this, the one unused for longest is dropped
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
# METHODS I-V: rolled attributes waiting for a race and class
# ===========================================================================

METHODS = [                                             # same wording as the desktop app's main menu
    {'method': 1, 'name': 'Method I', 'description': '4d6, keep the top three, player selects order'},
    {'method': 2, 'name': 'Method II', 'description': '3d6 twelve times, keep the top six, player selects order'},
    {'method': 3, 'name': 'Method III', 'description': '3d6 six times per attribute, order is locked'},
    {'method': 4, 'name': 'Method IV',
     'description': 'create 12 characters via 3d6, player selects one, order is locked'},
    {'method': 5, 'name': 'Method V', 'description': 'class-based 3d6 to 9d6 method, order is locked'},
    {'method': 6, 'name': 'Method VI', 'description': 'hybrid of Methods I & V, order is locked'},
]


class Roll:
    """One roll of the dice.  Each set is seven scores, Str to Com, before racial modifiers.

    Methods I-III roll one set.  Method IV rolls twelve and waits for the player to choose one.  Method V
    waits for a class, then rolls a set for it.  The dice and the eligibility rules are the domain's."""

    def __init__(self, method, charclass=None):
        self.method, self.charclass = method, charclass
        self.chosen = 0
        if method == 4:
            self.sets, self.chosen = attributes.methodiv(), None
        elif method == 5 and charclass is None:
            self.sets, self.chosen = [], None
        elif method == 5:
            self.sets = [attributes.methodv(charclass)]
        else:
            self.sets = [{1: attributes.methodi, 2: attributes.methodii, 3: attributes.methodiii}[method]()]

    @property
    def scores(self):
        return None if self.chosen is None else self.sets[self.chosen]

    def choices(self):
        """Return (races, classes, pairs): what these scores qualify for, and which go together."""
        eligible = selectclass.IsEligible()
        if self.method == 5:                            # every class is listed; races wait for a class
            eligible.eligible([18] * 7)
            classes = eligible.eligible_classes
            if self.charclass is None:
                return [], classes, []
            eligible.filtered_eligibility(self.scores, self.charclass)
            return eligible.eligible_races, classes, [(race, self.charclass) for race in eligible.eligible_races]
        if self.scores is None:
            return [], [], []
        eligible.eligible(self.scores)
        pairs = [(pair[0], '/'.join(pair[1:])) for pair in eligible.eligible_races_classes]
        return eligible.eligible_races, eligible.eligible_classes, pairs

    def state(self):
        races, classes, pairs = self.choices()
        return {'method': self.method, 'sets': self.sets, 'chosen': self.chosen, 'charclass': self.charclass,
                'can_swap': self.method in (1, 2), 'races': races, 'classes': classes, 'pairs': pairs,
                'modifiers': {race: attributes.display_racial_bonuses_i(race) for race in races}}


# ===========================================================================
# THE SESSION: one browser's party, selected character and settings
# ===========================================================================

# One command at a time, whoever sends it: the rules engine keeps a single OA blend for the whole program.
engine_lock = threading.Lock()


class Session:
    def __init__(self):
        self.event_bus = EventBus()
        self.party = Party(event_bus=self.event_bus)
        self.config = GenerationConfig()
        self.message = ''
        self.player = None                              # who is signed in, as Database.find_login() describes them
        self.unsaved = False                            # True once a party member changes after a save or load
        self._subscribe()
        self.selected = None
        self.method = 6                                 # the generation method in use, 1 to 6
        self.roll = None                                # Methods I-V: a Roll waiting for a race and class
        self.bulk = bulkanalysis.BulkSample()           # Bulk Maker: the last sample's statistics
        self.bulk_settings = None                       # ...what it was generated with
        self.bulk_view = ('level', None)                # ...and the row and page being broken down
        self.sync_blend()
        self.new_character()

    def sync_blend(self):
        """Give the rules engine this session's OA blend, since the last command may have been someone else's.
        Setting it empties the engine's caches, so it's only done when the blend is different."""
        if selectclass._oa_multiplier != self.config.oa_frequency:
            self.config.set_oa_frequency(self.config.oa_frequency)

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
        self.selected = gameservices.generate_character(self.config, event_bus=self.event_bus)
        self.method, self.roll = 6, None

    def start_method(self, method):                     # Method VI makes a character at once; I-V roll first
        if method == 6:
            self.new_character()
        else:
            self.method, self.roll = method, Roll(method)

    def create_character(self, race, charclass):        # Methods I-V: the roll becomes a character
        self.selected = gameservices.generate_character(self.config, event_bus=self.event_bus, race=race,
                                                        charclass=charclass, attribs=self.roll.scores)
        self.roll = None

    def new_party(self):
        gameservices.generate_party(self.config, self.party, self.event_bus)
        self.selected = self.party.get_member(0)
        self.method, self.roll = 6, None
        self.unsaved = False                            # freshly rolled: nothing to lose by rolling again
        self.message = 'A new party has been generated'

    def new_bulk_sample(self):
        """Generate a Bulk Maker sample and keep only its statistics.  Bulk units have no event bus and never
        reach the party, the selected character or a roll in progress."""
        config = self.config
        start = time.perf_counter()
        self.bulk = bulkanalysis.BulkSample(gameservices.generate_bulk(config))
        runtime = time.perf_counter() - start
        self.bulk_settings = {
            'units': self.bulk.size, 'level': config.level, 'race': config.bulk_race, 'charclass': config.bulk_charclass,
            'gender': config.bulk_gender, 'oa_blend': config.oa_blend_label, 'dual_class': config.dual_class_enabled,
            'runtime_ms': round(1000 * runtime)}
        self.bulk_view = (self.bulk_view[0], None)  # keeps the chosen row, from its opening page

    def set_oa_blend(self, label):
        """Change the OA blend.  A Bulk Maker race or class that the new blend switches off goes back to ANY."""
        self.config.set_oa_blend_label(label)
        dropped = bulkanalysis.reset_switched_off(self.config)
        if dropped:
            kinds, names = (' and '.join(words) for words in zip(*dropped))
            self.message = f'No {names} at an OA blend of {label}: Bulk Maker {kinds} set to ANY'

    def bulk_state(self):
        config = self.config
        races, classes = bulkanalysis.filter_choices(config.bulk_race, config.bulk_charclass, config.oa_frequency)
        return {'race': config.bulk_race, 'charclass': config.bulk_charclass, 'gender': config.bulk_gender,
                'samplesize': config.samplesize, 'races': races, 'classes': classes, 'sample': self.bulk_settings,
                'rows': self.bulk.rows(), 'breakdown': self.bulk.breakdown(*self.bulk_view)}

    def load(self, name, data):
        """Load a saved party.  It is opened and checked separately first, so if anything is wrong with the
        save, the current party is left alone."""
        loaded = Party.from_dict(data, self.event_bus)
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

    def sign_in(self, player):
        """Attach a player and bring back their settings.  The party stays as it is, so it can be saved."""
        self.player = player
        if not player['settings']:                      # their first time: keep what's on the screen
            self.store_settings()
            return
        self.config.set_bulk_race('ANY')                # so these can't rule out the player's own choices
        self.config.set_bulk_charclass('ANY')
        try:
            self.apply_settings(Settings(**player['settings']))
        except (ValidationError, HTTPException) as problem:     # a choice that no longer exists: keep the rest
            print(f"Some of player {player['id']}'s settings couldn't be used: {problem!r}")
        self.message = ''

    def signed_in_player(self):                         # None for a guest, or once the 30 days are up
        if self.player and self.player['expires'] <= database.utc_now():
            self.player = None
        return self.player

    def apply_settings(self, settings):
        config = self.config
        if settings.oa_blend is not None:               # first, because it narrows the bulk race and class
            self.set_oa_blend(settings.oa_blend)
        if settings.bulk_race is not None:              # race and class also narrow each other
            if settings.bulk_race not in bulkanalysis.filter_choices(
                    charclass=config.bulk_charclass, oa_frequency=config.oa_frequency)[0]:
                refuse(f"{settings.bulk_race} isn't a race you can choose here.")
            config.set_bulk_race(settings.bulk_race)
        if settings.bulk_charclass is not None:
            if settings.bulk_charclass not in bulkanalysis.filter_choices(
                    race=config.bulk_race, oa_frequency=config.oa_frequency)[1]:
                refuse(f"{settings.bulk_charclass} isn't a class you can choose here.")
            config.set_bulk_charclass(settings.bulk_charclass)
        if settings.bulk_gender is not None:
            config.set_bulk_gender(settings.bulk_gender)
        if settings.samplesize is not None:
            config.set_samplesize(settings.samplesize)
        if settings.level is not None:
            config.set_level(settings.level)
        if settings.dual_class is not None:
            config.dual_class_enabled = settings.dual_class
        if settings.gender is not None:
            config.gender = settings.gender
        if settings.min_level is not None:              # GenerationConfig keeps min <= max
            config.set_min_level(settings.min_level)
        if settings.max_level is not None:
            config.set_max_level(settings.max_level)

    def store_settings(self):                           # a failure here isn't worth stopping anyone for
        config = self.config
        try:
            db.save_settings(self.player['id'], {
                'level': config.level, 'oa_blend': config.oa_blend_label, 'dual_class': config.dual_class_enabled,
                'gender': config.gender, 'min_level': config.min_level, 'max_level': config.max_level,
                'bulk_race': config.bulk_race, 'bulk_charclass': config.bulk_charclass,
                'bulk_gender': config.bulk_gender, 'samplesize': config.samplesize})
        except SQLAlchemyError as error:
            print(f"Player {self.player['id']}'s settings couldn't be stored: {error!r}")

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
            'method': self.method,
            'roll': None if self.roll is None else self.roll.state(),
            'unsaved': self.unsaved and not self.party.is_empty(),
            'archetypes': archetype_counts(self.party),
            'settings': {'level': self.config.level, 'oa_blend': self.config.oa_blend_label,
                         'dual_class': self.config.dual_class_enabled, 'gender': self.config.gender,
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
            'bulk': self.bulk_state(),
            # None for a guest.  The name is None until they choose one.
            'account': {key: self.player[key] for key in ('name', 'email')} if self.signed_in_player() else None,
        }


class Sessions:
    """Every open session, by the random ID in its browser's cookie.  Hold engine_lock to use this."""

    def __init__(self):
        self._sessions = {}                             # ID: (session, when last used), least recently used first

    def __len__(self):
        return len(self._sessions)

    def add(self, session):
        session_id = secrets.token_urlsafe(32)          # unguessable: knowing the ID is what opens the session
        self._sessions[session_id] = (session, time.monotonic())
        self._drop_unused()
        return session_id

    def find(self, session_id):                         # None if there's no such session, or it went unused too long
        self._drop_unused()
        if session_id not in self._sessions:
            return None
        session, _ = self._sessions.pop(session_id)
        self._sessions[session_id] = (session, time.monotonic())        # now the most recently used
        return session

    def renew_id(self, session):
        """Give a session a new ID.  Done at sign-in, so an ID someone else planted or saw earlier is no use."""
        for session_id, (known, _) in list(self._sessions.items()):
            if known is session:
                del self._sessions[session_id]
        return self.add(session)

    def of_player(self, player_id):                     # every browser this player is signed in on
        return [session for session, _ in self._sessions.values()
                if session.player and session.player['id'] == player_id]

    def _drop_unused(self):
        oldest_allowed = time.monotonic() - SESSION_LIFETIME
        while self._sessions:
            session_id, (_, last_used) = next(iter(self._sessions.items()))
            if last_used >= oldest_allowed and len(self._sessions) <= MAX_SESSIONS:
                break
            del self._sessions[session_id]


sessions = Sessions()
db = None                                               # the Database, opened when the server starts
google = None                                           # what talks to Google, likewise
app = FastAPI(title="1e Character Generator", openapi_url=None)     # no public list of commands
# A third cookie, for the minute or so someone spends on Google's page: Authlib uses it to check that the person who
# comes back is the one who left.  Its key is new each time the server starts, which only undoes unfinished sign-ins.
app.add_middleware(SessionMiddleware, secret_key=secrets.token_hex(32), session_cookie='chargen_signing_in',
                   max_age=15 * 60, same_site='lax')


def refuse(reason):                                     # the command isn't available right now
    raise HTTPException(status_code=409, detail=reason)


@app.exception_handler(SQLAlchemyError)
def database_failed(request, error):                    # any command that needs the database, when it isn't working
    print(f'Database error in {request.url.path}: {error!r}')
    return JSONResponse(status_code=503, content={
        'detail': "The database isn't working, so nothing was changed. Please try again in a minute."})


def save_owner(session):                                # whose saves to use
    player = session.signed_in_player()
    if player is None:
        refuse('Sign in to save, load or delete a party.')
    if not player['name']:
        refuse('Choose a profile name first.')
    return player['id']


def set_cookie(request, response, name, value, lifetime):       # out of reach of scripts and of other sites
    response.set_cookie(name, value, max_age=lifetime, httponly=True, samesite='lax',
                        secure=request.url.scheme == 'https')


def open_session(request, response, replace_lost):
    """The session belonging to the browser that sent this request; a browser's first request starts one."""
    session_id = request.cookies.get(SESSION_COOKIE)
    with engine_lock:
        session = sessions.find(session_id)
        if session is None:
            if session_id and not replace_lost:
                refuse('Your session has ended, so the party on this page is no longer on the server. '
                       'Refresh the page to start a new one.')
            session = Session()
            login = request.cookies.get(LOGIN_COOKIE)
            player = db.find_login(login) if login else None
            if player:                                  # still signed in from before
                session.sign_in(player)
                session.new_character()                 # with their settings
            session_id = sessions.add(session)
    set_cookie(request, response, SESSION_COOKIE, session_id, COOKIE_LIFETIME)
    return session


def session_for_page(request: Request, response: Response):         # opening the page replaces a lost session
    return open_session(request, response, replace_lost=True)


def session_for_command(request: Request, response: Response):      # a command doesn't: it was meant for the old party
    return open_session(request, response, replace_lost=False)


Visitor = Annotated[Session, Depends(session_for_command)]          # what each command's route asks for


def command(session, action, changes_party=False):
    """Run one command against the session and return the updated screen."""
    with engine_lock:
        session.sync_blend()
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
    gender: Optional[Literal[tuple(GENDER_OPTIONS)]] = None
    min_level: Optional[int] = Field(default=None, ge=LEVEL_OPTIONS[0], le=LEVEL_OPTIONS[-1])
    max_level: Optional[int] = Field(default=None, ge=LEVEL_OPTIONS[0], le=LEVEL_OPTIONS[-1])
    bulk_race: Optional[str] = None                     # the bulk_ settings and samplesize are Bulk Maker's
    bulk_charclass: Optional[str] = None
    bulk_gender: Optional[Literal[tuple(bulkanalysis.GENDERS)]] = None
    samplesize: Optional[Literal[tuple(SAMPLESIZE_OPTIONS)]] = None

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


class Method(BaseModel):
    method: int = Field(ge=1, le=6)


class Swap(BaseModel):                                  # two attributes, Str to Cha; Com is locked
    first: int = Field(ge=0, le=5)
    second: int = Field(ge=0, le=5)


class SetChoice(BaseModel):                             # Method IV: one of the twelve, or None to un-choose
    chosen: Optional[int] = Field(ge=0, le=11)


class ClassChoice(BaseModel):                           # Method V
    charclass: str


class RaceAndClass(BaseModel):
    race: str
    charclass: str


class BulkView(BaseModel):                              # Bulk Maker: a row, and the first line to show
    row: Literal[tuple(bulkanalysis.ROW_KEYS)]
    start: Optional[int] = Field(default=None, ge=1)    # None = where the row opens


class NewName(BaseModel):
    name: str = Field(max_length=40)


class ProfileName(BaseModel):                           # signin.tidy_name() has the rules; this only stops floods
    name: str = Field(max_length=200)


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


@app.get('/privacy', include_in_schema=False)
def privacy():
    return FileResponse(PRIVACY_PATH, headers={'Cache-Control': 'no-cache'})


@app.get('/health', include_in_schema=False)
async def health():                                     # the host asks this every few seconds.  It waits for nothing,
    return {'status': 'ok'}                             # so a long bulk run can't make the site look dead


@app.get('/api/options')
def options():                                          # fills the page's dropdowns
    return {'levels': LEVEL_OPTIONS, 'oa_blends': list(OA_BLEND_OPTIONS), 'default_oa_blend': DEFAULT_OA_LABEL,
            'genders': GENDER_OPTIONS, 'methods': METHODS, 'bulk_genders': bulkanalysis.GENDERS,
            'samplesizes': SAMPLESIZE_OPTIONS}


@app.get('/api/state')
def state(session: Annotated[Session, Depends(session_for_page)]):
    with engine_lock:
        return session.state()


@app.post('/api/settings')
def change_settings(settings: Settings, session: Visitor):
    def action():
        session.apply_settings(settings)
        if session.signed_in_player():
            session.store_settings()
    return command(session, action)


@app.post('/api/generate-character')
def generate_character(session: Visitor):
    return command(session, session.new_character)


# ---------------------------------------------------------------- Methods I-V

def current_roll(session, *methods):                    # the roll in progress, if it's from one of these methods
    if session.roll is None or session.roll.method not in methods:
        refuse('Choose a method and roll first.')
    return session.roll


@app.post('/api/start-method')
def start_method(choice: Method, session: Visitor):
    return command(session, lambda: session.start_method(choice.method))


@app.post('/api/reroll')
def reroll(session: Visitor):                           # Method V keeps its class
    def action():
        roll = current_roll(session, 1, 2, 3, 4, 5)
        session.roll = Roll(roll.method, roll.charclass)
    return command(session, action)


@app.post('/api/swap-attributes')
def swap_attributes(swap: Swap, session: Visitor):
    def action():
        scores = current_roll(session, 1, 2).scores
        scores[swap.first], scores[swap.second] = scores[swap.second], scores[swap.first]
    return command(session, action)


@app.post('/api/choose-set')
def choose_set(choice: SetChoice, session: Visitor):
    def action():
        current_roll(session, 4).chosen = choice.chosen
    return command(session, action)


@app.post('/api/choose-class')
def choose_class(choice: ClassChoice, session: Visitor):  # Method V: rolls for this class
    def action():
        if current_roll(session, 5).charclass is not None:       # Method V only moves forward (owner ruling)
            refuse('A class has already been chosen.')
        if choice.charclass not in Roll(5).choices()[1]:
            refuse(f"{choice.charclass} isn't a class you can choose.")
        session.roll = Roll(5, choice.charclass)
    return command(session, action)


@app.post('/api/create-character')
def create_character(choice: RaceAndClass, session: Visitor):
    def action():
        if (choice.race, choice.charclass) not in current_roll(session, 1, 2, 3, 4, 5).choices()[2]:
            refuse(f"These attributes don't qualify for {choice.race} {choice.charclass}.")
        session.create_character(choice.race, choice.charclass)
    return command(session, action)


# ----------------------------------------------------------- the sheet and party

@app.post('/api/select')
def select(slot: Position, session: Visitor):
    def action():
        member = session.party.get_member(slot.position)
        if member is None:
            refuse('That party slot is empty.')
        session.selected = member
    return command(session, action)


@app.post('/api/rename')
def rename(new: NewName, session: Visitor):
    return command(session, lambda: gameservices.rename(session.selected, new.name.strip()), changes_party=True)


@app.post('/api/adjust-attribute')
def adjust_attribute(change: Adjustment, session: Visitor):
    def action():
        if not is_classed(session.selected):
            refuse("This unit's attributes can't be changed yet.")
        gameservices.adjust_attribute(session.selected, change.attribute, change.adjustment)
    return command(session, action, changes_party=True)


@app.post('/api/drain-level')
def drain_level(session: Visitor):
    def action():
        if not session.selected.display_class:
            refuse('This unit has no levels to drain.')
        gameservices.drain_level(session.selected)
    return command(session, action, changes_party=True)


@app.post('/api/award-xp')
def award_xp(session: Visitor):
    def action():
        if not is_classed(session.selected):
            refuse("This unit can't gain experience.")
        _, promoted = gameservices.award_xp(session.selected, XP_AWARD, config=session.config)
        if promoted:
            session.describe_transition()
    return command(session, action, changes_party=True)


@app.post('/api/dual-class')
def choose_dual_class(choice: Destination, session: Visitor):
    def action():
        if choice.destination not in session.dual_class_options():
            refuse(f"{choice.destination} isn't available to this character.")
        gameservices.choose_dual_class(session.selected, choice.destination)
        session.describe_transition()
    return command(session, action, changes_party=True)


@app.post('/api/add-member')
def add_member(session: Visitor):
    def action():
        if not session.party.add_member(session.selected):
            refuse('The party is full, or this character is already in it.')
    return command(session, action, changes_party=True)


@app.post('/api/remove-member')
def remove_member(session: Visitor):                    # then starts a new character, as the desktop app does
    def action():
        if not session.party.remove_member(session.selected):
            refuse("This character isn't in the party.")
        session.start_method(session.method)
    return command(session, action, changes_party=True)


@app.post('/api/move-member')
def move_member(slot: Position, session: Visitor):
    def action():
        if not session.party.move_member(session.selected, slot.position):
            refuse("This character can't be moved there.")
    return command(session, action, changes_party=True)


@app.post('/api/sort-party')
def sort_party(session: Visitor):
    def action():
        session.party.sort_by_combat_value()
        session.message = 'The party has been sorted by combat value'
    return command(session, action)                     # not an unsaved change: sorting again costs nothing


@app.post('/api/generate-party')
def generate_party(session: Visitor):                   # replaces the current party
    return command(session, session.new_party)


# ----------------------------------------------------------------- Bulk Maker

@app.post('/api/generate-bulk')
def generate_bulk(session: Visitor):                    # a large sample takes several seconds
    return command(session, session.new_bulk_sample)


@app.post('/api/bulk-breakdown')
def bulk_breakdown(view: BulkView, session: Visitor):   # looks at the last sample again; generates nothing
    def action():
        session.bulk_view = (view.row, view.start)
    return command(session, action)


# ---------------------------------------------------------------------- saves

@app.get('/api/saves')
def saves(session: Visitor):
    with engine_lock:
        dates = db.list_saves(save_owner(session))
    return [{'name': f'Slot {number}', 'saved': dates[number].isoformat() if number in dates else None}
            for number in range(1, SAVE_SLOTS + 1)]


@app.post('/api/save-party')
def save_party(slot: Slot, session: Visitor):           # overwrites; the page asks first
    def action():
        if session.party.is_empty():
            refuse('There is no party to save.')
        db.save_party(save_owner(session), slot.slot, session.party.to_dict())
        session.unsaved = False
        session.message = f'The party has been saved in {slot.save_name}'
    return command(session, action)


@app.post('/api/load-party')
def load_party(slot: Slot, session: Visitor):
    def action():
        data = db.load_party(save_owner(session), slot.slot)
        if data is None:
            refuse(f'{slot.save_name} is empty.')
        try:
            session.load(slot.save_name, data)
        except Exception as error:                      # a damaged save, or one from a much older version
            print(f'Could not load {slot.save_name}: {error!r}')
            refuse(f"{slot.save_name} couldn't be opened, so your current party is unchanged.")
    return command(session, action)


@app.post('/api/delete-save')
def delete_save(slot: Slot, session: Visitor):          # the page asks first
    def action():
        if not db.delete_save(save_owner(session), slot.slot):
            refuse(f'{slot.save_name} is already empty.')
        session.message = f'The save in {slot.save_name} has been deleted'
    return command(session, action)


# -------------------------------------------------------------------- account

@app.get('/sign-in')
async def sign_in(request: Request):                    # off to Google's page, which always asks which account to use
    try:
        return await google.authorize_redirect(request, request.url_for('back_from_google'), prompt='select_account')
    except Exception as error:                          # Google can't be reached
        print(f'Could not start signing in: {error!r}')
        return RedirectResponse('/?sign-in=failed', status_code=303)


@app.get('/auth/google')                                # must match the address registered with Google
async def back_from_google(request: Request):
    try:
        token = await google.authorize_access_token(request)    # checks that this really came from Google, for us
        person = token['userinfo']
        google_id, email = person['sub'], person.get('email')
    except Exception as error:
        cancelled = request.query_params.get('error') == 'access_denied'
        if not cancelled:
            print(f'Sign-in failed: {error!r}')
        return RedirectResponse(f"/?sign-in={'cancelled' if cancelled else 'failed'}", status_code=303)
    request.session.clear()
    return await run_in_threadpool(finish_sign_in, request, google_id, email)


def finish_sign_in(request, google_id, email):
    response = RedirectResponse('/?sign-in=done', status_code=303)
    try:
        session = open_session(request, response, replace_lost=True)
        with engine_lock:
            token = db.start_login(db.player_for('google', google_id, email))
            session.sync_blend()
            session.sign_in(db.find_login(token))
            session_id = sessions.renew_id(session)
    except SQLAlchemyError as error:
        print(f'Sign-in failed, because of the database: {error!r}')
        return RedirectResponse('/?sign-in=failed', status_code=303)
    set_cookie(request, response, SESSION_COOKIE, session_id, COOKIE_LIFETIME)
    set_cookie(request, response, LOGIN_COOKIE, token, int(database.LOGIN_LIFETIME.total_seconds()))
    return response


@app.post('/api/profile-name')
def change_profile_name(new: ProfileName, session: Visitor):
    def action():
        player = session.signed_in_player()
        if player is None:
            refuse('Sign in to choose a profile name.')
        try:
            name = signin.tidy_name(new.name)
        except ValueError as problem:
            refuse(str(problem))
        if not db.rename_player(player['id'], name):
            refuse(f'{name} is taken. Please choose another name.')
        for other in sessions.of_player(player['id']):
            other.player['name'] = name
        session.message = f'Your profile name is {name}'
    return command(session, action)


@app.post('/api/sign-out')
def sign_out(request: Request, response: Response, session: Visitor):       # this browser only; the party stays
    def action():
        db.end_login(request.cookies.get(LOGIN_COOKIE, ''))
        session.player = None
        session.message = 'You have signed out'
    state = command(session, action)
    response.delete_cookie(LOGIN_COOKIE)
    return state


@app.post('/api/delete-account')
def delete_account(response: Response, session: Visitor):       # the page asks first
    def action():
        player = session.signed_in_player()
        if player is None:
            refuse('Sign in to delete your account.')
        db.delete_player(player['id'])
        for other in sessions.of_player(player['id']):          # signs out their other browsers too
            other.player = None
        session.unsaved = True                          # any save of this party has just gone
        session.message = 'Your account and its saves have been deleted'
    state = command(session, action)
    response.delete_cookie(LOGIN_COOKIE)
    return state


if __name__ == '__main__':
    import uvicorn
    try:
        db = database.open_database()
        google = signin.google_client()
    except (database.DatabaseProblem, signin.SignInProblem) as problem:
        sys.exit(f"\nThe server didn't start.\n\n{problem}\n")
    port = os.environ.get('PORT')
    if port:                                            # the public site.  Visitors arrive through the host's own
        uvicorn.run(app, host='0.0.0.0', port=int(port),        # server, which says whether they used https
                    proxy_headers=True, forwarded_allow_ips='*')
    else:
        uvicorn.run(app, host='127.0.0.1', port=8000)   # 127.0.0.1 = reachable from this computer only
