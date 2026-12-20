"""Headless service layer — Phases 3 and 4 of the headless refactor.

The command surface the web backend will expose: each public function is a
plain command taking domain objects + params, returning results, and
emitting events through the domain.  This list becomes the FastAPI route
map (one route per command), so names and signatures chosen here persist.

No tkinter, no UI imports.  characterinterface.py becomes a thin caller of
these functions; a WebSocket handler becomes another.

Behavior provenance (Phase 1 audit -> here):
  generate_character . . charsheet_transition() + reroll()
  generate_party . . . . make_party() generation half
  generate_bulk  . . . . bulk_outcome() generation loop
  award_xp . . . . . . . boost() (+ new auto-promotion, owner ruling)
  drain_level  . . . . . drain()
  rename . . . . . . . . name_character() domain half
  adjust_attribute . . . adjust_attribute() domain half
  choose_dual_class  . . _apply_dual_class() / initiate_dual_class_ui()
  save_party et al . . . save_characters() / load_characters() /
                         show_files() / delete_characters()

Owner rulings applied (this session):
  * generate_character (random path) honors config.dual_class_enabled —
    replaces the hardcoded auto_dual_class=False vestige in reroll().
  * The explicit-selection path (Methods I-V) never auto-dual-classes at
    creation: the user chose the class; promotion happens via leveling.
  * dual_class_enabled is a single global flag meaning generation/leveling
    logic MAY go dual-class.  Manual transition via choose_dual_class() is
    ALWAYS available on eligible units and is never gated by the flag.
"""

import random

import attributes
import character
import selectclass
from savegamestat import PickleHandler


# ===========================================================================
# GENERATION COMMANDS — contexts (a) bulk, (b) party, (c)/(d) individual
# ===========================================================================

def generate_character(config, event_bus, race=None, charclass=None, attribs=None):
    """Create a single character.

    Random path (race/charclass/attribs all None): Method VI generation at
    config.level, honoring config.dual_class_enabled.
    Selection path (all three provided): Methods I-V finalization — racial
    modifiers applied to the ordered attribute list, class string split on
    '/', no creation-time auto dual-class.
    """
    if race is None and charclass is None and attribs is None:
        return character.Character(config.level, event_bus=event_bus,
                                   auto_dual_class=config.dual_class_enabled)
    formatted_atts = attributes.apply_race_modifiers(race, attribs)
    class_list = selectclass.string_to_list(charclass, '/')
    return character.Character(level=config.level, race=race, classes=class_list,
                               attrib_list=formatted_atts, gender=config.gender,
                               event_bus=event_bus)


def generate_party(config, party, event_bus):
    """Context (b): clear the party and fill all 8 slots at random levels
    drawn from [config.min_level, config.max_level]."""
    party.clear()
    for _ in range(8):
        level = random.randrange(config.min_level, config.max_level + 1)
        party.add_member(character.Character(
            level, event_bus=event_bus,
            auto_dual_class=config.dual_class_enabled))
    return party


def generate_bulk(config):
    """Context (a): generate config.samplesize characters using the bulk
    filters.  Bulk units carry no event bus (preserved behavior)."""
    character_list = []
    for _ in range(int(config.samplesize)):
        classes = config.resolved_bulk_classes    # fresh list per unit —
        character_list.append(character.Character(  # preserves the
            config.level,                           # downgrade-subsequent-
            race=config.resolved_bulk_race,         # units bugfix
            gender=config.resolved_bulk_gender,
            classes=classes,
            auto_dual_class=config.dual_class_enabled))
    return character_list


# ===========================================================================
# CHARACTER COMMANDS — context (d) interactive
# ===========================================================================

def award_xp(char, amount, config=None):
    """Award XP.  When a level is gained and config.dual_class_enabled is
    True, roll for automatic dual-class promotion (owner ruling: the toggle
    flags the POSSIBILITY of going dual on eligible units; live characters
    mirror the constructed-character probabilities).

    Odds and sequencing match _apply_auto_dual_class(); see _maybe_auto_promote() and claude/bard-track-spec.md)

    Emits through the domain: XP_AWARDED, LEVEL_CHANGED, and
    DUAL_CLASS_ELIGIBLE fire from Character.award_xp(); a promotion then
    fires CHARACTER_TRANSFORMED-adjacent state changes via
    initiate_dual_class().  Returns (message, promoted_destination|None).
    """
    message = char.award_xp(amount)
    promoted = None
    if message and config is not None and config.dual_class_enabled:
        promoted = _maybe_auto_promote(char)
    return message, promoted


def _maybe_auto_promote(char):
    """Roll for a dual-class transition on a just-leveled character (spec: claude/bard-track-spec.md);
    apply it on success.  Returns the destination or None.

    Committed Bard track (intended_class='Bard'): only Bard is ever chosen; 60/60/100 at Fighter 5-7,
    50/50/50/100 at Thief 5-8.  Outside the window, or with eligibility lost, nothing happens.
    Uncommitted single-class unit: (1) normal check at the dualprobs rate, drawing from the normal options
    (Bard never among them); if it fails, (2) a separate Bard check at Fighter 5-7 (60/60/100) when
    bard_track_eligible() passes."""
    lvl = int(max(char.level))
    if char.intended_class == 'Bard':
        if not char.interactive_dual_class_options():   # outside window, or eligibility lost
            return None
        prob = (1.0 if lvl == 7 else 0.60) if char.dual_class is None else (1.0 if lvl == 8 else 0.50)
        if random.random() >= prob:
            return None
        choose_dual_class(char, 'Bard')
        return 'Bard'
    if char.dual_class is not None or len(char.classes) != 1 or lvl < 2:
        return None
    original = char.classes[0]
    normal = selectclass.dual_class_options(original, char.attributes, char.alignment, char.race)
    prob = selectclass.dual_class_transition_prob(original, lvl)
    if normal and prob > 0 and random.random() < prob:         # (1) normal check: closes Bard path
        destination = random.choice(normal)
        choose_dual_class(char, destination)
        return destination
    if selectclass.bard_track_eligible(original, char.attributes, char.alignment, char.race, lvl):
        if random.random() < (1.0 if lvl == 7 else 0.60):      # (2) separate Bard check (path b)
            choose_dual_class(char, 'Bard')
            return 'Bard'
    return None


def choose_dual_class(char, destination):
    """Apply a dual-class decision (the deferred half of the Phase 4
    eligibility-event pattern; also the manual path, which is always
    available on eligible units regardless of the global toggle).

    The bard-track picker translation ('Bard' from a single-class state →
    intended_class='Bard', destination Thief) now lives inside
    Character.initiate_dual_class().  The stage 2→3 Bard transition starts
    at 0 XP (preserved from the UI flow)."""
    if destination == 'Bard' and char.dual_class is not None:
        char.initiate_dual_class('Bard', starting_xp=0)
    else:
        char.initiate_dual_class(destination)
    return char


def drain_level(char):
    return char.drain_level()


def rename(char, new_name):
    char.rename(new_name)
    return char


def adjust_attribute(char, attr, adjustment):
    char.change_attribute(attr, adjustment)
    return char


# ===========================================================================
# PERSISTENCE COMMANDS
# ===========================================================================
# Pickle today; the JSON/Postgres migration replaces the PickleHandler
# internals without touching these signatures (explicitly out of scope for
# this refactor per the session brief).

def save_party(party, name, location="party"):
    handler = PickleHandler(base_directory=location)
    return handler.save_party(party.members, name)


def load_party(party, name, event_bus, location="party"):
    """Load members into the party, re-injecting the event bus that
    __getstate__ stripped at save time (relocated from load_characters())."""
    handler = PickleHandler(base_directory=location)
    members = handler.load_party(name)
    party.clear()
    for member in members:
        member.event_bus = event_bus
        party.add_member(member)
    return party


def list_saves(location="party"):
    return PickleHandler(base_directory=location).list_files()


def delete_save(name, location="party"):
    return PickleHandler(base_directory=location).delete_party(name)
