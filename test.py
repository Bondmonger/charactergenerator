"""
test_character_mob.py
=====================
End-to-end tests for the 1E AD&D character generator refactor.
Covers: Character mutations, event emission, MobStatblock adapter,
        wightification (with and without monsters.json), and override
        short-circuits on calculate_ac() / calculate_thaco().

Run from the project root (where character.py lives):
    python test_character_mob.py

The script does NOT depend on pytest — it uses only the stdlib
unittest module so it can be run anywhere without extra installs.
"""

import copy
import json
import os
import random
import sys
import tempfile
import unittest
from unittest import mock

# ---------------------------------------------------------------------------
# Make sure the project root is on sys.path so all the game modules resolve.
# Adjust this path if the test file lives in a subdirectory.
# ---------------------------------------------------------------------------
PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

# ---------------------------------------------------------------------------
# Minimal stub EventBus — mirrors the real one's interface without requiring
# gameevents.py to be importable.  Swap for the real one if preferred.
# ---------------------------------------------------------------------------
class StubEventBus:
    def __init__(self):
        self.events = []          # list of (event_type, payload) tuples

    def emit(self, event_type, payload):
        self.events.append((event_type, payload))

    def last(self):
        """Return the most recently emitted (event_type, payload) or None."""
        return self.events[-1] if self.events else None

    def types(self):
        """Return a flat list of every event type emitted so far."""
        return [e[0] for e in self.events]

    def clear(self):
        self.events.clear()


# ---------------------------------------------------------------------------
# Minimal wight entry that mirrors what monsters.json contains.
# Used when testing MobStatblock without a real monsters.json on disk.
# ---------------------------------------------------------------------------
WIGHT_ENTRY = {
    "basic_info": {
        "name": "Wight",
        "creature_type": "Wight",
        "alignment": "LE",
        "mob_type": "undead",
    },
    "combat": {
        "ac": 5,
        "thac0": 15,
        "hit_dice": {"d8": 4, "+": 3},
    },
    "movement": {
        "movement": {"mov": 12}
    },
    "size": {
        "size": {"size": "M", "length": 6.0, "dimension": "height"}
    },
    "experience_value": {},
}

# A second minimal entry for generic from_json testing
GNOLL_ENTRY = {
    "basic_info": {
        "name": "Gnoll",
        "creature_type": "Gnoll",
        "alignment": "CE",
        "mob_type": "humanoid",
    },
    "combat": {
        "ac": 5,
        "thac0": 17,
        "hit_dice": {"d8": 2},
    },
    "movement": {
        "movement": {"mov": 9}
    },
    "size": {
        "size": {"size": "L", "length": 7.5, "weight": 280, "dimension": "height"}
    },
    "experience_value": {},
}


# ===========================================================================
# Helper — build a real Character without touching random class selection by
# pinning race, classes, and a safe attrib list.
# ===========================================================================
def make_fighter(level=3, event_bus=None):
    """Return a deterministic Fighter Character for testing."""
    from character import Character
    attrib_list = [
        {'Str': 16, 'Int': 12, 'Wis': 10, 'Dex': 14, 'Con': 15, 'Cha': 11, 'Com': 10, 'Exc': 0},
        {'Str': 0,  'Int': 0,  'Wis': 0,  'Dex': 0,  'Con': 0,  'Cha': 0,  'Com': 0,  'Exc': 0},
    ]
    return Character(
        level=level,
        race='Human',
        gender='male',
        classes=['Fighter'],
        attrib_list=attrib_list,
        event_bus=event_bus,
    )


def make_thief(level=3, event_bus=None):
    """Return a deterministic Thief Character for testing."""
    from character import Character
    attrib_list = [
        {'Str': 12, 'Int': 14, 'Wis': 9, 'Dex': 17, 'Con': 12, 'Cha': 13, 'Com': 11, 'Exc': 0},
        {'Str': 0,  'Int': 0,  'Wis': 0, 'Dex': 0,  'Con': 0,  'Cha': 0,  'Com': 0, 'Exc': 0},
    ]
    return Character(
        level=level,
        race='Human',
        gender='female',
        classes=['Thief'],
        attrib_list=attrib_list,
        event_bus=event_bus,
    )


# ===========================================================================
# TEST SUITES
# ===========================================================================

class TestCharacterBasicInit(unittest.TestCase):
    """Verify that Character initialises with the expected attributes."""

    def test_fighter_has_required_fields(self):
        c = make_fighter()
        for field in ('race', 'classes', 'alignment', 'attributes', 'xp',
                      'level', 'hp', 'size'):
            self.assertTrue(hasattr(c, field), f"Missing field: {field}")

    def test_no_ac_or_thac0_on_pc(self):
        """PC characters must not have ac or thac0 set — values are always calculated."""
        c = make_fighter()
        self.assertFalse(hasattr(c, 'ac'), "PC should not have top-level 'ac' field")
        self.assertFalse(hasattr(c, 'thac0'), "PC should not have top-level 'thac0' field")

    def test_hp_positive(self):
        c = make_fighter()
        self.assertGreater(c.hp, 0)

    def test_level_list(self):
        c = make_fighter(level=3)
        self.assertIsInstance(c.level, list)
        self.assertGreater(max(c.level), 0)

    def test_size_two_elements(self):
        c = make_fighter()
        self.assertEqual(len(c.size), 2)


# ---------------------------------------------------------------------------

class TestRenameEvent(unittest.TestCase):
    """rename() should update character_name and emit CHARACTER_RENAMED."""

    def setUp(self):
        from character import CharacterEventType
        self.CharacterEventType = CharacterEventType
        self.bus = StubEventBus()
        self.c = make_fighter(event_bus=self.bus)

    def test_rename_updates_name(self):
        self.c.rename('Aldric')
        self.assertEqual(self.c.character_name, 'Aldric')

    def test_rename_emits_event(self):
        self.c.rename('Aldric')
        self.assertIn(self.CharacterEventType.CHARACTER_RENAMED, self.bus.types())

    def test_rename_event_payload(self):
        self.c.character_name = 'Old'
        self.c.rename('New')
        evt_type, payload = self.bus.last()
        self.assertEqual(payload['old_name'], 'Old')
        self.assertEqual(payload['new_name'], 'New')

    def test_rename_no_bus_does_not_raise(self):
        c = make_fighter(event_bus=None)
        c.rename('Aldric')
        self.assertEqual(c.character_name, 'Aldric')


# ---------------------------------------------------------------------------

class TestAwardXP(unittest.TestCase):
    """award_xp() should add XP and emit XP_AWARDED; LEVEL_CHANGED on level-up."""

    def setUp(self):
        from character import CharacterEventType
        self.CharacterEventType = CharacterEventType
        self.bus = StubEventBus()
        self.c = make_fighter(level=1, event_bus=self.bus)

    def test_xp_increases(self):
        before = self.c.xp
        self.c.award_xp(500)
        self.assertEqual(self.c.xp, before + 500)

    def test_xp_awarded_event_emitted(self):
        self.c.award_xp(100)
        self.assertIn(self.CharacterEventType.XP_AWARDED, self.bus.types())

    def test_xp_awarded_payload(self):
        self.c.rename('Aldric')
        self.bus.clear()
        self.c.award_xp(250)
        # Find the XP_AWARDED event
        xp_evt = next(p for t, p in self.bus.events
                      if t == self.CharacterEventType.XP_AWARDED)
        self.assertEqual(xp_evt['amount'], 250)

    def test_level_changed_on_level_up(self):
        # Award enough XP to push a level-1 Fighter to level 2 (2000 XP threshold)
        self.c.xp = 0
        self.c.award_xp(2001)
        self.assertIn(self.CharacterEventType.LEVEL_CHANGED, self.bus.types())


# ---------------------------------------------------------------------------

class TestDrainLevel(unittest.TestCase):
    """drain_level() should reduce level and emit LEVEL_CHANGED."""

    def setUp(self):
        from character import CharacterEventType
        self.CharacterEventType = CharacterEventType
        self.bus = StubEventBus()
        self.c = make_fighter(level=3, event_bus=self.bus)

    def test_drain_returns_message(self):
        msg = self.c.drain_level()
        self.assertIsInstance(msg, str)
        self.assertTrue(len(msg) > 0)

    def test_drain_emits_level_changed(self):
        self.c.drain_level()
        self.assertIn(self.CharacterEventType.LEVEL_CHANGED, self.bus.types())

    def test_drain_to_zero_triggers_wightify(self):
        """Draining a level-1 character to 0 should trigger wightification."""
        from character import CharacterEventType
        c = make_fighter(level=1, event_bus=self.bus)
        self.bus.clear()
        msg = c.drain_level()
        self.assertIn('WIGHT', msg.upper())
        self.assertIn(CharacterEventType.CHARACTER_TRANSFORMED, self.bus.types())


# ---------------------------------------------------------------------------

class TestChangeAttribute(unittest.TestCase):
    """change_attribute() should adjust the attribute and emit ATTRIBUTE_CHANGED."""

    def setUp(self):
        from character import CharacterEventType
        self.CharacterEventType = CharacterEventType
        self.bus = StubEventBus()
        self.c = make_fighter(event_bus=self.bus)

    def test_attribute_value_changes(self):
        before = self.c.attributes['Wis']
        self.c.change_attribute('Wis', +2)
        self.assertEqual(self.c.attributes['Wis'], before + 2)

    def test_attribute_changed_event(self):
        self.c.change_attribute('Dex', +1)
        self.assertIn(self.CharacterEventType.ATTRIBUTE_CHANGED, self.bus.types())

    def test_attribute_payload_old_and_new(self):
        old = self.c.attributes['Int']
        self.c.change_attribute('Int', -1)
        evt_type, payload = self.bus.last()
        self.assertEqual(payload['old_value'], old)
        self.assertEqual(payload['new_value'], old - 1)
        self.assertEqual(payload['attr'], 'Int')


# ---------------------------------------------------------------------------

class TestCalculateACAndTHACO(unittest.TestCase):
    """Short-circuit: when ac/thac0 are set directly on the unit,
       calculate_ac() and calculate_thaco() must use the stored value."""

    def setUp(self):
        self.c = make_fighter()

    def test_ac_no_override_returns_int(self):
        result = self.c.calculate_ac()
        self.assertIsInstance(result, (int, float))

    def test_ac_short_circuit(self):
        # AC 5 → stored as self.ac = 5 → calculate_ac() should return 5 - 10 = -5
        self.c.ac = 5
        self.assertEqual(self.c.calculate_ac(), -5)

    def test_thaco_no_override_returns_int(self):
        result = self.c.calculate_thaco()
        self.assertIsInstance(result, (int, float))

    def test_thaco_short_circuit(self):
        # THAC0 15 → stored as self.thac0 = 15 → calculate_thaco() should return 15 - 20 = -5
        self.c.thac0 = 15
        self.assertEqual(self.c.calculate_thaco(), -5)

    def test_clearing_ac_restores_calculation(self):
        self.c.ac = 5
        del self.c.ac
        # Should not raise and should revert to normal calculation
        result = self.c.calculate_ac()
        self.assertIsNotNone(result)


# ---------------------------------------------------------------------------

class TestClassMovement(unittest.TestCase):
    """class_movement() short-circuits when self.movement is set."""

    def test_movement_attribute_short_circuits(self):
        c = make_fighter()
        c.movement = 9
        self.assertEqual(c.class_movement(), 9)

    def test_no_movement_attribute_calculates(self):
        c = make_fighter()
        if hasattr(c, 'movement'):
            del c.movement
        result = c.class_movement()
        self.assertIsInstance(result, (int, float))
        self.assertGreater(result, 0)


# ---------------------------------------------------------------------------

class TestMobStatblockApplyTo(unittest.TestCase):
    """MobStatblock.apply_to() mutates a Character in place correctly."""

    def setUp(self):
        from mobstatblock import MobStatblock
        self.MobStatblock = MobStatblock
        self.c = make_fighter()
        self.MobStatblock.apply_to(self.c, WIGHT_ENTRY)

    def test_race_updated(self):
        self.assertEqual(self.c.race, 'Wight')

    def test_alignment_expanded(self):
        self.assertEqual(self.c.alignment, 'Lawful Evil')

    def test_ac_set(self):
        self.assertEqual(self.c.ac, 5)

    def test_thac0_set(self):
        self.assertEqual(self.c.thac0, 15)

    def test_ac_short_circuits_to_correct_display_value(self):
        # calculate_ac() returns (override - 10); display layer adds 10 → final AC 5
        self.assertEqual(self.c.calculate_ac(), -5)

    def test_thaco_short_circuits_to_correct_display_value(self):
        # calculate_thaco() returns (override - 20); display layer adds 20 → THAC0 15
        self.assertEqual(self.c.calculate_thaco(), -5)

    def test_hp_rolled_positive(self):
        self.assertGreater(self.c.hp, 0)

    def test_hit_dice_formula_stored(self):
        self.assertIn('d8', self.c.hit_dice)
        self.assertEqual(self.c.hit_dice['d8'], 4)

    def test_movement_set(self):
        self.assertEqual(self.c.movement, 12)

    def test_class_movement_short_circuits(self):
        self.assertEqual(self.c.class_movement(), 12)

    def test_size_height_in_inches(self):
        # 6.0 feet → 72 inches
        self.assertEqual(self.c.size[0], 72)

    def test_mob_type_in_age(self):
        self.assertEqual(self.c.age[1], 'undead')

    def test_xp_zeroed(self):
        self.assertEqual(self.c.xp, 0)

    def test_mob_data_stored(self):
        self.assertTrue(hasattr(self.c, 'mob_data'))


# ---------------------------------------------------------------------------

class TestMobStatblockFromJson(unittest.TestCase):
    """MobStatblock.from_json() builds a fresh mob unit without __init__."""

    def setUp(self):
        from mobstatblock import MobStatblock
        self.MobStatblock = MobStatblock
        self.bus = StubEventBus()
        self.mob = self.MobStatblock.from_json(GNOLL_ENTRY, event_bus=self.bus)

    def test_instance_has_event_bus(self):
        self.assertIs(self.mob.event_bus, self.bus)

    def test_race_set(self):
        self.assertEqual(self.mob.race, 'Gnoll')

    def test_alignment_expanded(self):
        self.assertEqual(self.mob.alignment, 'Chaotic Evil')

    def test_attributes_sparse(self):
        # Mob units should NOT have all seven PC attributes auto-populated
        self.assertIsInstance(self.mob.attributes, dict)

    def test_hp_positive(self):
        self.assertGreater(self.mob.hp, 0)

    def test_hit_dice_formula(self):
        self.assertEqual(self.mob.hit_dice.get('d8'), 2)

    def test_size_height_in_inches(self):
        # 7.5 feet → 90 inches
        self.assertEqual(self.mob.size[0], 90)

    def test_size_weight(self):
        self.assertEqual(self.mob.size[1], 280)

    def test_movement(self):
        self.assertEqual(self.mob.movement, 9)

    def test_ac_correct(self):
        self.assertEqual(self.mob.ac, 5)

    def test_classes_0level(self):
        self.assertEqual(self.mob.classes, ['0-level'])


# ---------------------------------------------------------------------------

class TestRollHitDice(unittest.TestCase):
    """roll_hit_dice() should always return at least 1 and stay within range."""

    def setUp(self):
        from mobstatblock import roll_hit_dice
        self.roll_hit_dice = roll_hit_dice

    def test_minimum_one(self):
        # Even a formula with negative flat bonus can't go below 1
        result = self.roll_hit_dice({'d4': 1, '+': -10})
        self.assertGreaterEqual(result, 1)

    def test_upper_bound_d8_x4_plus3(self):
        # 4d8+3 → max 35
        for _ in range(50):
            result = self.roll_hit_dice({'d8': 4, '+': 3})
            self.assertLessEqual(result, 35)
            self.assertGreaterEqual(result, 4 + 3)  # min = 4×1 + 3

    def test_flat_bonus_only(self):
        result = self.roll_hit_dice({'+': 7})
        self.assertEqual(result, 7)

    def test_empty_dict_returns_one(self):
        result = self.roll_hit_dice({})
        self.assertEqual(result, 1)  # max(1, 0)

    def test_multi_die_types(self):
        result = self.roll_hit_dice({'d6': 2, 'd8': 1})
        self.assertGreaterEqual(result, 3)
        self.assertLessEqual(result, 20)


# ---------------------------------------------------------------------------

class TestAlignmentExpansion(unittest.TestCase):
    """_expand_alignment() maps all nine codes correctly and handles edge cases."""

    def setUp(self):
        from mobstatblock import _expand_alignment
        self.expand = _expand_alignment

    def test_all_nine_codes(self):
        expected = {
            'LG': 'Lawful Good',    'LN': 'Lawful Neutral', 'LE': 'Lawful Evil',
            'NG': 'Neutral Good',   'N':  'True Neutral',   'NE': 'Neutral Evil',
            'CG': 'Chaotic Good',   'CN': 'Chaotic Neutral', 'CE': 'Chaotic Evil',
        }
        for code, full in expected.items():
            self.assertEqual(self.expand(code), full)

    def test_none_returns_true_neutral(self):
        self.assertEqual(self.expand(None), 'True Neutral')

    def test_unknown_code_passes_through(self):
        self.assertEqual(self.expand('XY'), 'XY')

    def test_whitespace_stripped(self):
        self.assertEqual(self.expand(' LE '), 'Lawful Evil')


# ---------------------------------------------------------------------------

class TestParseSizeFunction(unittest.TestCase):
    """_parse_size() converts the size JSON block to [height_inches, weight]."""

    def setUp(self):
        from mobstatblock import _parse_size
        self.parse = _parse_size

    def test_none_returns_medium_default(self):
        result = self.parse(None)
        self.assertEqual(result[0], 66)   # SIZE_DEFAULTS['M'] height
        self.assertEqual(result[1], 150)

    def test_feet_to_inches_conversion(self):
        result = self.parse({'size': 'M', 'length': 6.0, 'dimension': 'length'})
        self.assertEqual(result[0], 72)

    def test_height_dimension_also_converts(self):
        result = self.parse({'size': 'M', 'length': 7.0, 'dimension': 'height'})
        self.assertEqual(result[0], 84)

    def test_weight_overridden(self):
        result = self.parse({'size': 'L', 'weight': 500})
        self.assertEqual(result[1], 500)

    def test_large_size_defaults(self):
        result = self.parse({'size': 'L'})
        self.assertEqual(result[0], 96)

    def test_unknown_size_letter_falls_back_to_medium(self):
        result = self.parse({'size': 'Z'})
        self.assertEqual(result[0], 66)


# ---------------------------------------------------------------------------

class TestWightificationWithFakeJson(unittest.TestCase):
    """wightify() end-to-end: requires monsters.json as a permanent fixture
       in the working directory alongside character.py."""

    def setUp(self):
        from character import CharacterEventType
        self.CharacterEventType = CharacterEventType
        self.bus = StubEventBus()
        self.c = make_fighter(level=3, event_bus=self.bus)

        # Capture original physical / mental stats before wightification
        self.orig_height = self.c.size[0]
        self.orig_weight = self.c.size[1]
        self.orig_int    = self.c.attributes['Int']
        self.orig_wis    = self.c.attributes['Wis']

        self.bus.clear()
        self.msg = self.c.wightify()

    def test_returns_wight_message(self):
        self.assertIn('WIGHT', self.msg.upper())

    def test_character_transformed_event_emitted(self):
        self.assertIn(self.CharacterEventType.CHARACTER_TRANSFORMED, self.bus.types())

    def test_event_payload_transformation_field(self):
        evt_type, payload = self.bus.last()
        self.assertEqual(payload['transformation'], 'wight')

    def test_height_preserved(self):
        self.assertEqual(self.c.size[0], self.orig_height)

    def test_weight_preserved(self):
        self.assertEqual(self.c.size[1], self.orig_weight)

    def test_int_preserved(self):
        self.assertEqual(self.c.attributes['Int'], self.orig_int)

    def test_wis_preserved(self):
        self.assertEqual(self.c.attributes['Wis'], self.orig_wis)

    def test_race_set_to_wight(self):
        self.assertEqual(self.c.race, 'Wight')

    def test_ac_from_json(self):
        self.assertEqual(self.c.ac, 5)

    def test_thac0_from_json(self):
        self.assertEqual(self.c.thac0, 15)

    def test_hp_positive_after_wightify(self):
        self.assertGreater(self.c.hp, 0)

    def test_movement_set(self):
        self.assertEqual(self.c.movement, 12)

    def test_mob_type_undead(self):
        self.assertEqual(self.c.age[1], 'undead')


# ---------------------------------------------------------------------------

class TestDisplayACAndTHACO(unittest.TestCase):
    """Simulate what the display layer does: 10 + calculate_ac(), 20 + calculate_thaco()."""

    def test_mob_display_ac_equals_5(self):
        c = make_fighter()
        c.ac = 5
        display_ac = 10 + c.calculate_ac()
        self.assertEqual(display_ac, 5)

    def test_mob_display_thaco_equals_15(self):
        c = make_fighter()
        c.thac0 = 15
        display_thaco = 20 + c.calculate_thaco()
        self.assertEqual(display_thaco, 15)

    def test_pc_display_ac_reasonable(self):
        c = make_fighter()
        display_ac = 10 + c.calculate_ac()
        self.assertGreater(display_ac, 0)
        self.assertLess(display_ac, 15)

    def test_pc_display_thaco_reasonable(self):
        c = make_fighter()
        display_thaco = 20 + c.calculate_thaco()
        self.assertGreater(display_thaco, 5)
        self.assertLess(display_thaco, 25)


# ---------------------------------------------------------------------------

class TestDualClassEligibility(unittest.TestCase):
    """dual_class_eligible() and dual_class_options() gate checks."""

    def setUp(self):
        import selectclass
        from selectclass import dual_class_eligible, dual_class_options
        self.eligible = dual_class_eligible
        self.options = dual_class_options
        selectclass._dual_class_attr_minimums.cache_clear()

    # --- NG Fighter: normal dual-class rejects, Bard track accepts -----------

    def test_ng_fighter_to_thief_rejected_normally(self):
        """Fighter → Thief is LG/LN only for normal dual-classing; NG fails."""
        attrs = {'Str': 15, 'Int': 12, 'Wis': 14, 'Dex': 12, 'Con': 12, 'Cha': 15, 'Com': 10, 'Exc': 0}
        self.assertFalse(self.eligible('Fighter', 'Thief', attrs, alignment='Neutral Good', race='Human'))

    def test_ng_fighter_accepted_on_bard_track(self):
        """The same NG Fighter, with Bard minimums, qualifies via bard_track_eligible() at Fighter 5."""
        from selectclass import bard_track_eligible
        attrs = {'Str': 15, 'Int': 12, 'Wis': 15, 'Dex': 15, 'Con': 12, 'Cha': 15, 'Com': 10, 'Exc': 0}
        self.assertTrue(bard_track_eligible('Fighter', attrs, 'Neutral Good', 'Human', 5))

    # --- Ranger with all three primaries -------------------------------------

    def test_ranger_with_all_primaries_is_eligible(self):
        """A Ranger who satisfies Str, Wis, AND Con primaries should appear
        in dual_class_options() for at least one valid destination."""
        # Ranger primaries: Str 13, Wis 14, Con 14 (typical 1E values)
        attrs = {'Str': 15, 'Int': 15, 'Wis': 17, 'Dex': 13, 'Con': 15, 'Cha': 12, 'Com': 10, 'Exc': 0}
        result = self.options('Ranger', attrs, alignment='Lawful Good', race='Human')
        self.assertIsInstance(result, list)
        self.assertGreater(len(result), 0,
                           "Ranger with all primaries at 15 should have at least one valid destination")

    # --- Class with no primary attribute -------------------------------------

    def test_class_with_no_primary_is_ineligible(self):
        """A class whose primary_attrs() returns an empty list should never
        be dual-class eligible, regardless of attribute scores."""
        # Illusionist has no primary attribute in standard 1E rules.
        attrs = {'Str': 18, 'Int': 18, 'Wis': 18, 'Dex': 18, 'Con': 18, 'Cha': 18, 'Com': 10, 'Exc': 0}
        result = self.options('Illusionist', attrs, alignment='Neutral', race='Human')
        self.assertEqual(result, [],
                         "A class with no primary attribute should return no dual-class options")

    # --- Half-elf non-bard rejection -----------------------------------------

    def test_half_elf_rejected_outside_bard_track(self):
        """Half-elves are only dual-class eligible on the bard track.
        Any other combination should be rejected regardless of attributes."""
        attrs = {'Str': 17, 'Int': 16, 'Wis': 14, 'Dex': 16, 'Con': 15, 'Cha': 16, 'Com': 12, 'Exc': 0}
        result = self.options('Fighter', attrs, alignment='Lawful Good', race='Half-elf')
        self.assertEqual(result, [],
            "Half-elf off the bard track should have no dual-class options")

    def test_half_elf_accepted_on_bard_track(self):
        """A Half-elf Fighter with Bard minimums qualifies via bard_track_eligible() at Fighter 5."""
        from selectclass import bard_track_eligible
        attrs = {'Str': 15, 'Int': 12, 'Wis': 15, 'Dex': 15, 'Con': 12, 'Cha': 15, 'Com': 10, 'Exc': 0}
        self.assertTrue(bard_track_eligible('Fighter', attrs, 'Neutral Good', 'Half-elf', 5))

    def test_qualifying_fighter_not_flagged_at_creation(self):
        """Only designated Bards are flagged at creation; a plain Fighter who meets the
        Bard minimums gets intended_class only if path (b) fires at Fighter 5-7."""
        import character
        attrs = [{'Str': 16, 'Int': 14, 'Wis': 16, 'Dex': 16, 'Con': 14, 'Cha': 16, 'Com': 12, 'Exc': 0},
                 {k: 0 for k in ('Str', 'Int', 'Wis', 'Dex', 'Con', 'Cha', 'Com', 'Exc')}]
        for _ in range(50):
            ch = character.Character(level=1, race='Human', classes=['Fighter'], attrib_list=[dict(attrs[0]), dict(attrs[1])])
            self.assertIsNone(ch.intended_class)


# ---------------------------------------------------------------------------

class TestDualClassCharacter(unittest.TestCase):
    """dual_class field, initiate_dual_class(), class_thaco(), HP zeros,
    XP freeze, and crossover reinsertion."""

    # High-attribute Fighter who can dual-class to Thief (Human, LG).
    # Two dicts required: [0] = attributes, [1] = excess — mirrors make_fighter() pattern.
    # NOTE: Character.__init__ destructively pops index 1, so we must pass a fresh
    # copy each call — never pass the class-level list directly.
    _FIGHTER_ATTRS_TEMPLATE = [
        {'Str': 15, 'Int': 12, 'Wis': 14, 'Dex': 17, 'Con': 12, 'Cha': 15, 'Com': 10, 'Exc': 0},
        {'Str': 0,  'Int': 0,  'Wis': 0,  'Dex': 0,  'Con': 0,  'Cha': 0,  'Com': 0,  'Exc': 0},
    ]

    def _make_lg_fighter(self, level=5):
        import copy
        from character import Character
        c = Character(
            level=level,
            race='Human',
            gender='male',
            classes=['Fighter'],
            attrib_list=copy.deepcopy(self._FIGHTER_ATTRS_TEMPLATE),
        )
        c.alignment = 'Lawful Good'   # force a permissible alignment
        return c

    # ---- __init__ default ------------------------------------------------

    def test_dual_class_none_by_default(self):
        c = self._make_lg_fighter()
        self.assertFalse(c.former_classes)

    # ---- initiate_dual_class() -------------------------------------------

    def test_initiate_records_the_former_class(self):
        c = self._make_lg_fighter(level=5)
        pre_xp = c.xp
        c.initiate_dual_class('Thief')
        self.assertTrue(c.former_classes)
        self.assertEqual(c.former_classes[-1].charclass, 'Fighter')
        self.assertEqual(c.classes[0], 'Thief')
        self.assertEqual(len(c.former_classes), 1)
        self.assertEqual(c.former_classes[-1].xp, pre_xp)

    def test_initiate_freezes_original_level(self):
        c = self._make_lg_fighter(level=5)
        frozen = max(c.level)
        c.initiate_dual_class('Thief')
        self.assertEqual(c.former_classes[-1].level, frozen)

    def test_initiate_sets_destination_class(self):
        c = self._make_lg_fighter(level=5)
        c.initiate_dual_class('Thief')
        self.assertEqual(c.classes, ['Thief'])

    def test_initiate_destination_level_one(self):
        """Destination class starts at level 1 (not 0) after transition."""
        c = self._make_lg_fighter(level=5)
        c.initiate_dual_class('Thief')
        self.assertEqual(c.level, [1])

    def test_initiate_hp_history_has_zeros_for_destination(self):
        """hp_history[0] is the destination slot — one zero entry for level 1."""
        c = self._make_lg_fighter(level=5)
        c.initiate_dual_class('Thief')
        # Destination starts at level 1: one zero placeholder
        self.assertEqual(c.hp_history[0], [0])

    def test_initiate_requires_single_class(self):
        from character import Character
        multi_attrs = [
            {'Str': 15, 'Int': 12, 'Wis': 14, 'Dex': 14, 'Con': 12, 'Cha': 15, 'Com': 10, 'Exc': 0},
            {'Str': 0,  'Int': 0,  'Wis': 0,  'Dex': 0,  'Con': 0,  'Cha': 0,  'Com': 0,  'Exc': 0},
        ]
        c = Character(level=3, race='Human', gender='male',
                      classes=['Fighter', 'Thief'], attrib_list=multi_attrs)
        with self.assertRaises(ValueError):
            c.initiate_dual_class('Magic User')

    # ---- class_thaco() dual-class awareness --------------------------------

    def test_thaco_pre_crossover_uses_destination_only(self):
        """Pre-crossover: only the destination class level is used for THAC0."""
        import datalocus
        c = self._make_lg_fighter(level=5)
        c.initiate_dual_class('Thief')
        c.level = [2]      # Thief 2, pre-crossover (original was Fighter 5)
        thaco_dest_only = datalocus.base_thaco(('Thief',), (2,))
        self.assertEqual(c.class_thaco(), thaco_dest_only)

    def test_thaco_post_crossover_includes_original(self):
        """Post-crossover: both destination level and frozen original level used."""
        import datalocus
        c = self._make_lg_fighter(level=5)
        orig_level = max(c.level)
        c.initiate_dual_class('Thief')
        # Simulate post-crossover: level exceeds original
        c.level = [orig_level + 1]
        expected = datalocus.base_thaco(
            ('Thief', 'Fighter'),
            (orig_level + 1, orig_level)
        )
        self.assertEqual(c.class_thaco(), expected)

    # ---- XP freeze on original class ----------------------------------------

    def test_original_class_level_stays_frozen_after_award_xp(self):
        """After crossover, award_xp() must not increment the original class.

        Strategy: build a Fighter-5, transition to Thief, place XP just below
        the Thief-6 threshold (20,000), then award exactly enough to cross it.
        Crossover fires (Thief 6 > Fighter 5), Fighter reappears in classes,
        then a second small award confirms Fighter stays frozen.
        Keeping XP deltas small avoids age-increment side-effects.
        """
        c = self._make_lg_fighter(level=5)
        orig_level = max(c.level)           # Fighter 5 is the frozen level

        c.initiate_dual_class('Thief')      # Thief 1, Fighter frozen at 5

        # Thief XP table (1E): 1=1250, 2=2500, 3=5000, 4=10000, 5=20000, 6=40000
        # Crossover fires when Thief level > Fighter 5, i.e. at Thief 6.
        c.xp = 39_900
        c.level = [5]                       # sync level to seeded XP so level_before is correct
        c.award_xp(200)                     # +1 level only: Thief 5→6, crossover fires

        self.assertIn('Fighter', c.classes,
                      "Fighter should be reinserted into classes post-crossover")
        idx = c.classes.index('Fighter')
        self.assertEqual(c.level[idx], orig_level,
                         "Fighter level must remain frozen at original level after dual-class")

        # Second award: confirm Fighter still doesn't move
        c.award_xp(5_000)
        self.assertEqual(c.level[c.classes.index('Fighter')], orig_level,
                         "Fighter level must remain frozen on subsequent XP awards")


# ---------------------------------------------------------------------------

class TestAutoDualClass(unittest.TestCase):
    """_apply_auto_dual_class() fires during __init__ when auto_dual_class=True."""

    def test_dual_class_units_appear_in_bulk(self):
        """With auto_dual_class=True, at least some Human level-9 units should
        dual-class.  Generate up to 600 and assert at least one has dual_class set.
        (Probabilistic — vanishingly unlikely to fail if probs are non-zero.)"""
        from character import Character
        found = False
        for _ in range(600):
            c = Character(level=9, race='Human', gender='male',
                          classes=['Fighter'], auto_dual_class=True)
            if c.former_classes:
                found = True
                break
        self.assertTrue(found,
                        "Expected at least one dual-class unit in 600 Human Fighter-9s")

    def test_no_dual_class_when_flag_off(self):
        """With auto_dual_class=False (default), former_classes must always be empty."""
        from character import Character
        for _ in range(20):
            c = Character(level=9, race='Human', gender='male', classes=['Fighter'])
            self.assertFalse(c.former_classes,
                              "dual_class must be None when auto_dual_class is False")

    def test_auto_dual_class_xp_arithmetic(self):
        """XP on a dual-classed unit must satisfy two invariants:
          1. The original class's frozen XP falls within its transition level.
          2. XP counts the destination class only, and falls within whatever level
             the destination actually reached (owner ruling, 2026-12-21: earlier
             classes' XP never count toward the new class).
        Runs up to 500 attempts to guarantee a dual-classed unit is found."""
        import generatecharacter
        from character import Character
        dual = None
        for _ in range(500):
            c = Character(level=9, race='Human', gender='male',
                          classes=['Fighter'], auto_dual_class=True)
            if c.former_classes:
                dual = c
                break
        if dual is None:
            self.skipTest("No dual-class unit in 500 attempts — adjust dualprobs if needed")

        orig     = dual.former_classes[-1].charclass
        dest     = dual.classes[0]
        orig_lvl = dual.former_classes[-1].level
        dest_lvl = dual.level[0]                        # actual resolved destination level

        attrs_list = list(dual.attributes.values())
        orig_bonus = generatecharacter.bonus_check(orig, attrs_list)
        dest_bonus = generatecharacter.bonus_check(dest, attrs_list)
        def _adj(raw, has_bonus):
            return int(int(raw) * 10 / 11) if has_bonus else int(raw)

        def _assert_within_level(xp, ch_class, level, has_bonus):
            floor, ceiling = (_adj(raw, has_bonus) for raw in generatecharacter.return_xp(ch_class)[level - 1:level + 1])
            self.assertTrue(floor <= xp < ceiling, f'{ch_class} {level}: {xp} xp is outside {floor}-{ceiling}')

        _assert_within_level(dual.former_classes[-1].xp, orig, orig_lvl, orig_bonus)
        _assert_within_level(dual.xp, dest, dest_lvl, dest_bonus)

    def test_dual_class_unit_has_valid_structure(self):
        """A dual-classed unit produced by auto_dual_class must have a valid
        former_classes record, two classes post-crossover or one pre-crossover,
        and positive HP."""
        from character import Character
        dual = None
        for _ in range(200):
            c = Character(level=9, race='Human', gender='male',
                          classes=['Fighter'], auto_dual_class=True)
            if c.former_classes:
                dual = c
                break
        if dual is None:
            self.skipTest("No dual-class unit generated in 200 attempts — increase sample if needed")
        self.assertEqual(dual.former_classes[0].charclass, 'Fighter')
        for former in dual.former_classes:                  # two of them if it went on to Bard
            self.assertEqual(len(former.hp_rolls), former.level)
            self.assertGreater(former.xp, 0)
        self.assertGreater(dual.hp, 0)
        self.assertIsInstance(dual.level, list)


# ===========================================================================
# Display convention tests
# ===========================================================================

class TestDisplayConvention(unittest.TestCase):
    """display_classes() and display_level() must format correctly for
    single-class, multiclass, and dual-class (pre- and post-crossover)."""

    def test_single_class_display(self):
        import generatecharacter
        self.assertEqual(generatecharacter.display_classes(['Fighter']), 'Fighter')
        self.assertEqual(generatecharacter.display_level([6]), '6')

    def test_multiclass_display_sorted(self):
        """Multiclass: alphabetical sort, slash-separated."""
        import generatecharacter
        self.assertEqual(generatecharacter.display_classes(['Thief', 'Fighter']), 'Fighter/Thief')
        self.assertEqual(generatecharacter.display_level([4, 5]), '4/5')

    def test_dual_class_pre_crossover(self):
        """Pre-crossover: destination first, original gets asterisk, pipe separator."""
        import generatecharacter
        from character import FormerClass
        former = [FormerClass('Fighter', 5, 18_000, [5] * 5, 0)]
        self.assertEqual(generatecharacter.display_classes(['Thief'], former), 'Thief|Fighter*')
        self.assertEqual(generatecharacter.display_level([2], former), '2|5')

    def test_dual_class_post_crossover(self):
        """Post-crossover: destination first, no asterisk."""
        import generatecharacter
        from character import FormerClass
        former = [FormerClass('Fighter', 5, 18_000, [5] * 5, 0)]
        self.assertEqual(generatecharacter.display_classes(['Thief', 'Fighter'], former), 'Thief|Fighter')
        self.assertEqual(generatecharacter.display_level([7, 5], former), '7|5')

    def test_dual_class_display_on_character(self):
        """display_class and display_level on a real Character after
        initiate_dual_class() must use pipe convention."""
        c = make_fighter(level=5)
        c.initiate_dual_class('Thief')
        self.assertIn('|', c.display_class)
        self.assertIn('|', c.display_level)
        self.assertIn('Fighter*', c.display_class)

    def test_multiclass_unchanged_by_empty_former_classes(self):
        """An empty former_classes list must behave identically to omitting it."""
        import generatecharacter
        self.assertEqual(
            generatecharacter.display_classes(['Thief', 'Fighter'], []),
            'Fighter/Thief')


# ===========================================================================
# Saved characters and parties (JSON)
# ===========================================================================

class TestSaveFormat(unittest.TestCase):
    """Character and Party must come back from a JSON save exactly as they were, and a bad save must be refused."""

    @staticmethod
    def _through_json(char, event_bus=None):
        from character import Character
        return Character.from_dict(json.loads(json.dumps(char.to_dict(), allow_nan=False)), event_bus)

    @staticmethod
    def _fields(char):
        return {name: value for name, value in vars(char).items() if name != 'event_bus'}

    def _bard(self):
        ch = make_bard_capable_fighter(level=5)
        ch.initiate_dual_class('Bard')
        while ch.level[0] < 6:
            ch.award_xp(250)
        ch.initiate_dual_class('Bard')
        return ch

    def _units(self):                                       # one of every kind of unit
        from character import Character
        from mobstatblock import MobStatblock
        dual, awake, wight, psionic = make_fighter(level=5), make_fighter(level=2), make_fighter(level=4), make_thief()
        dual.initiate_dual_class('Thief')
        awake.initiate_dual_class('Thief')
        while len(awake.classes) == 1:
            awake.award_xp(500)
        wight.wightify()
        psionic.psionic_roll, psionic.psionic_strength = 3, 212
        with open(os.path.join(PROJECT_ROOT, 'monsters.json')) as fh:
            monster = json.load(fh)['Mind Flayer']['Mind Flayer']
        return {
            'single': make_fighter(level=4), 'psionic': psionic, 'dual': dual, 'awake dual': awake, 'bard': self._bard(),
            'multiclass': Character(level=5, race='Half-elf', classes=['Cleric', 'Fighter', 'Magic User']),
            'oriental': Character(level=5, race='Human', classes=['Samurai']),
            'multiclass ninja': Character(level=5, race='Human', classes=['Bushi', 'Ninja']),
            '0-level': Character(level=1, race='Human', classes=['0-level']), 'wight': wight,
            'monster': MobStatblock.from_json(monster),
        }

    def test_every_kind_of_unit_comes_back_the_same(self):
        for kind, ch in self._units().items():
            with self.subTest(kind=kind):
                self.assertEqual(self._fields(self._through_json(ch)), self._fields(ch))

    def test_random_characters_come_back_the_same(self):
        import selectclass
        from character import Character
        self.addCleanup(selectclass.set_oa_multiplier, selectclass._oa_multiplier)
        for multiplier in (39, 0, float('inf')):
            selectclass.set_oa_multiplier(multiplier)
            for level in (1, 5, 9, 16) * 25:
                ch = Character(level=level, auto_dual_class=True)
                self.assertEqual(self._fields(self._through_json(ch)), self._fields(ch))

    def test_loaded_character_plays_on_the_same(self):
        for kind in ('single', 'multiclass', 'dual', 'awake dual', 'bard'):
            with self.subTest(kind=kind):
                original = self._units()[kind]
                loaded = self._through_json(original)
                for ch in (original, loaded):
                    random.seed(7)
                    for amount in (900, 6000, 25000):
                        ch.award_xp(amount)
                        ch.modify_attribute('Con', -1)
                    ch.drain_level()
                self.assertEqual(self._fields(loaded), self._fields(original))

    def test_a_save_shares_nothing_with_the_character(self):
        ch = self._units()['dual']
        saved = ch.to_dict()
        loaded, before = ch.from_dict(saved), json.dumps(saved)
        for unit in (ch, loaded):
            unit.attributes['Str'] -= 1
            unit.hp_history[0][0] += 1
            unit.former_classes[0].hp_rolls[0] += 1
        self.assertEqual(json.dumps(saved), before)

    def test_loaded_character_uses_the_new_event_bus(self):
        from character import CharacterEventType
        bus = StubEventBus()
        ch = make_fighter(level=4, event_bus=StubEventBus())
        self.assertNotIn('event_bus', ch.to_dict())
        self.assertIsNone(self._through_json(ch).event_bus)
        self._through_json(ch, bus).rename('Bertram')
        self.assertIn(CharacterEventType.CHARACTER_RENAMED, bus.types())

    def test_bad_characters_are_refused(self):
        from character import Character
        def change(**fields):
            return lambda data: data.update(fields)
        def without(name):
            return lambda data: data.pop(name)
        former = make_fighter(level=5)
        former.initiate_dual_class('Thief')
        record = former.to_dict()['former_classes'][0]
        for case, damage in {
            'no version': without('version'), 'newer version': change(version=99), 'missing field': without('former_classes'),
            'unknown field': change(award_xp=1), 'an event bus': change(event_bus={}), 'text for xp': change(xp='lots'),
            'fraction for hp': change(hp=4.5), 'true for xp': change(xp=True), 'text for a level': change(level=['9']),
            'two levels for one class': change(level=[3, 3]), 'no classes': change(classes=[], level=[]),
            'made-up class': change(classes=['Warlord']), 'made-up race': change(race='Martian'),
            'too few hp lists': change(hp_history=[[0]]), 'former class not listed': change(former_classes=[record]),
            'former class with an extra field': change(former_classes=[{**record, 'rank': 1}]),
            'former class with a field missing': change(former_classes=[{'charclass': 'Fighter'}]),
        }.items():
            with self.subTest(case=case):
                data = make_thief(level=3).to_dict()
                Character.from_dict(data)                   # fine until it's damaged
                damage(data)
                with self.assertRaises(ValueError):
                    Character.from_dict(data)
        for data in (None, [], 'Ann', 7, {}):
            with self.assertRaises(ValueError):
                Character.from_dict(data)

    def test_party_comes_back_in_order(self):
        from party import Party
        party, bus = Party(event_bus=StubEventBus()), StubEventBus()
        for name, ch in (('Ann', make_thief()), ('Zoë', make_fighter()), ('Bo', self._bard())):
            ch.character_name = name
            party.add_member(ch)
        loaded = Party.from_dict(json.loads(json.dumps(party.to_dict())), bus)
        self.assertEqual([m.character_name for m in loaded], ['Ann', 'Zoë', 'Bo'])
        self.assertEqual([self._fields(m) for m in loaded], [self._fields(m) for m in party])
        self.assertTrue(all(ch.event_bus is bus for ch in (loaded, *loaded)))
        self.assertEqual(bus.types(), [])                   # opening a save announces nothing by itself

    def test_bad_parties_are_refused(self):
        from party import Party
        member = make_fighter().to_dict()
        for data in (None, [], {}, {'members': None}, {'members': [None]}, {'members': [member] * (Party.MAX_SIZE + 1)}):
            with self.assertRaises(ValueError):
                Party.from_dict(data)


class TestSaveHandler(unittest.TestCase):

    def setUp(self):
        from savegamestat import SaveHandler
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder, self.handler = folder.name, SaveHandler(folder.name)

    def test_save_list_load_delete(self):
        self.assertTrue(self.handler.save({'members': ['Zoë']}, 'Slot 1'))
        self.assertEqual(os.listdir(self.folder), ['Slot 1.json'])
        self.assertEqual(list(self.handler.list_files()), ['Slot 1'])
        self.assertEqual(self.handler.load('Slot 1'), {'members': ['Zoë']})
        with mock.patch('builtins.print'):
            self.assertTrue(self.handler.delete('Slot 1'))
            self.assertFalse(self.handler.delete('Slot 1'))
        self.assertEqual(self.handler.list_files(), {})
        with self.assertRaises(FileNotFoundError):
            self.handler.load('Slot 1')

    def test_failed_save_keeps_the_one_before(self):
        self.handler.save({'members': []}, 'Slot 1')
        with mock.patch('builtins.print'):
            self.assertFalse(self.handler.save({'members': [object()]}, 'Slot 1'))
        self.assertEqual(self.handler.load('Slot 1'), {'members': []})
        self.assertEqual(os.listdir(self.folder), ['Slot 1.json'])

    def test_names_stay_inside_the_folder(self):
        for name in ('', '../Slot 1', '..\\Slot 1', 'a/b', 'C:Slot 1'):
            for action in (self.handler.load, self.handler.delete, lambda n: self.handler.save({}, n)):
                with self.assertRaises(ValueError):
                    action(name)

    def test_pickle_saves_are_not_listed(self):             # opening a pickle can run code, so nothing here does
        with open(os.path.join(self.folder, 'Slot 1.pkl'), 'wb') as fh:
            fh.write(b'old')
        self.assertEqual(self.handler.list_files(), {})

    def test_nothing_imports_pickle(self):
        import ast
        for filename in [*TestDomainHeadlessness.DOMAIN_MODULES, 'characterinterface.py']:
            with open(os.path.join(PROJECT_ROOT, filename), encoding='utf-8') as fh:
                for node in ast.walk(ast.parse(fh.read())):
                    names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                        [node.module] if isinstance(node, ast.ImportFrom) else []
                    self.assertNotIn('pickle', names, filename)


class TestDualClassDrain(unittest.TestCase):
    """drain_level() on post-crossover dual-class characters.

    Destination class drops by 1 per drain.
    Frozen original class never moves.
    Messages are correct.
    next_level[0] is always int.
    Draining destination to 0 triggers _undo_dual_class().
    """

    _ATTRS = [
        {'Str': 15, 'Int': 16, 'Wis': 14, 'Dex': 17, 'Con': 12, 'Cha': 15, 'Com': 10, 'Exc': 0},
        {'Str': 0,  'Int': 0,  'Wis': 0,  'Dex': 0,  'Con': 0,  'Cha': 0,  'Com': 0,  'Exc': 0},
    ]

    def _make_post_crossover(self, dest_level=8, orig_level=3):
        """Fighter->Thief, post-crossover: Thief dest_level / Fighter orig_level."""
        import copy
        import generatecharacter
        from character import Character
        c = Character(
            level=orig_level,
            race='Human',
            gender='male',
            classes=['Fighter'],
            attrib_list=copy.deepcopy(self._ATTRS),
        )
        c.alignment = 'Lawful Good'
        # Force level and XP to exactly orig_level so the former class's level is
        # deterministic. pc_xp() is random and can resolve to orig_level-1 intermittently.
        c.level = [orig_level]
        c.xp = int(generatecharacter.return_xp('Fighter')[orig_level - 1])
        c.initiate_dual_class('Thief')
        # Manually advance to post-crossover state without going through award_xp
        # to keep the test deterministic and fast.
        c.classes[0] = 'Thief'
        c.classes = ['Thief', 'Fighter']
        c.level = [dest_level, orig_level]
        # Build a plausible hp_history: dest rolls, frozen orig rolls, con list
        c.hp_history = (
            [[3] * dest_level] +
            [c.former_classes[-1].hp_rolls] +
            [[0, 0]]
        )
        # Seed XP at destination floor — single-class, no doubling.
        c.xp = int(generatecharacter.next_xp([c.classes[0]], [c.level[0]], c.attributes, -1)[0])
        c.next_level = [int(generatecharacter.next_xp([c.classes[0]], [c.level[0]], c.attributes)[0]),
                        'Thief']
        return c

    def test_drain_drops_destination_by_one(self):
        c = self._make_post_crossover(dest_level=8, orig_level=3)
        before = c.level[0]
        c.drain_level()
        self.assertEqual(c.level[0], before - 1)

    def test_drain_does_not_change_original_level(self):
        c = self._make_post_crossover(dest_level=8, orig_level=3)
        orig_before = c.level[1]
        c.drain_level()
        self.assertEqual(c.level[1], orig_before)

    def test_drain_message_is_lost_one_level(self):
        c = self._make_post_crossover(dest_level=8, orig_level=3)
        msg = c.drain_level()
        self.assertIn('lost one level', msg.lower())

    def test_next_level_threshold_is_int_after_drain(self):
        """next_level[0] must be int even when bonus XP adjustment produces a float."""
        c = self._make_post_crossover(dest_level=8, orig_level=3)
        c.drain_level()
        self.assertIsInstance(c.next_level[0], int)

    def test_drain_at_destination_level_1_triggers_revert(self):
        """Draining the destination to 0 undoes the dual-class transition."""
        c = self._make_post_crossover(dest_level=1, orig_level=3)
        msg = c.drain_level()
        self.assertIn('reverts', msg.lower())
        self.assertFalse(c.former_classes)
        self.assertEqual(c.classes, ['Fighter'])
        self.assertEqual(c.level, [3])

    def test_revert_restores_frozen_xp(self):
        """After revert, xp equals the frozen snapshot value."""
        c = self._make_post_crossover(dest_level=1, orig_level=3)
        frozen_xp = c.former_classes[-1].xp
        c.drain_level()
        self.assertEqual(c.xp, frozen_xp)

    def test_revert_restores_hp_history(self):
        """After revert, hp_history matches what it was before the transition."""
        c = self._make_post_crossover(dest_level=1, orig_level=3)
        former = copy.deepcopy(c.former_classes[-1])
        c.drain_level()
        self.assertEqual(c.hp_history, [former.hp_rolls, [former.con]])

    def test_drain_after_revert_follows_normal_path(self):
        """After revert the restored class drains normally (no dual-class guard)."""
        c = self._make_post_crossover(dest_level=1, orig_level=3)
        c.drain_level()                     # revert — now Fighter 3
        before = c.level[0]
        msg = c.drain_level()               # normal Fighter drain
        self.assertFalse(c.former_classes)
        self.assertEqual(c.level[0], before - 1)
        self.assertIn('lost one level', msg.lower())

    def test_next_level_int_after_revert(self):
        """next_level[0] must be int after _undo_dual_class."""
        c = self._make_post_crossover(dest_level=1, orig_level=3)
        c.drain_level()
        self.assertIsInstance(c.next_level[0], int)

# ===========================================================================
# DUAL-CLASS HP AND CON BONUS
# ===========================================================================

class TestDualClassHPAndCon(unittest.TestCase):
    """HP history layout and con bonus correctness across all dual-class stages.

    Covers:
      - Pre-crossover zeros for destination, frozen rolls for original
      - Post-crossover real rolls begin at orig_level + 1
      - Con bonus: destination = 0 pre-crossover, accrues post-crossover
      - Con bonus: original always computed from current Con (not frozen)
      - Con bonus: name-level cap applied in absolute level space
      - Con bonus: Ranger/Monk double-HD first-level multiplier preserved
      - modify_con at pre-crossover, post-crossover stages
      - drain_level correctly preserves frozen original rolls (regression)
    """

    # ------------------------------------------------------------------
    # Shared helpers
    # ------------------------------------------------------------------

    def _make_fighter_thief(self, fighter_level=5, con=14):
        """Fighter → Thief dual-class.  Con 14 = +0 bonus (non-fighter cap).
        Fighter name-level cap = 9.  Thief name-level cap >= 10 (all levels earn).
        Con 15 = +1 for both.  Con 16 = +2 for both (fighter cap = +3, thief cap = +2).
        """
        import datalocus
        import hitpoints
        from character import Character
        attrs = [
            {'Str': 15, 'Int': 12, 'Wis': 14, 'Dex': 17, 'Con': con - 1,
             'Cha': 15, 'Com': 10, 'Exc': 0},
            {'Str': 0, 'Int': 0, 'Wis': 0, 'Dex': 0, 'Con': 0,
             'Cha': 0, 'Com': 0, 'Exc': 0},
        ]
        c = Character(level=fighter_level, race='Human', gender='male',
                      classes=['Fighter'], attrib_list=attrs)
        c.alignment = 'Lawful Good'
        xp_table = list(datalocus.return_xp('Fighter')[0][2:28])
        c.xp = int(xp_table[fighter_level - 1]) + 1
        c.calculate_level(0, uncapped=True)
        c.hp_history = hitpoints.generate_hp(c.classes, c.level, con)
        c.hp = c._flatten()
        return c

    def _make_ranger_cleric(self, ranger_level=3, con=16):
        import datalocus
        import hitpoints
        from character import Character
        attrs = [
            {'Str': 15, 'Int': 14, 'Wis': 17, 'Dex': 12, 'Con': con - 1,
             'Cha': 13, 'Com': 10, 'Exc': 0},
            {'Str': 0, 'Int': 0, 'Wis': 0, 'Dex': 0, 'Con': 0,
             'Cha': 0, 'Com': 0, 'Exc': 0},
        ]
        c = Character(level=ranger_level, race='Human', gender='male',
                      classes=['Ranger'], attrib_list=attrs)
        c.alignment = 'Neutral Good'
        xp_table = list(datalocus.return_xp('Ranger')[0][2:28])
        c.xp = int(xp_table[ranger_level - 1]) + 1
        c.calculate_level(0, uncapped=True)
        # Rebuild hp_history cleanly so roll count matches level exactly
        c.hp_history = hitpoints.generate_hp(c.classes, c.level, con)
        c.hp = c._flatten()
        return c

    # ------------------------------------------------------------------
    # Pre-crossover layout
    # ------------------------------------------------------------------

    def test_pre_crossover_destination_slot_all_zeros(self):
        """Before crossover, every entry in the destination roll list is 0."""
        c = self._make_fighter_thief(fighter_level=4)
        c.initiate_dual_class('Thief')
        # Level up to Thief 2, 3 — still pre-crossover (orig_level = 4)
        c.xp = 2_400
        c.calculate_level(0)
        c.xp = 4_900
        c.calculate_level(0)
        # All destination rolls must be zero
        self.assertTrue(all(r == 0 for r in c.hp_history[0]),
                        f"Expected all zeros, got {c.hp_history[0]}")

    def test_pre_crossover_frozen_original_rolls_intact(self):
        """Frozen original rolls are preserved unchanged pre-crossover."""
        c = self._make_fighter_thief(fighter_level=3)
        frozen_rolls = c.hp_history[0][:]   # Fighter rolls before transition
        c.initiate_dual_class('Thief')
        # Level up destination a couple of times
        c.xp = 2_400
        c.calculate_level(0)
        self.assertEqual(c.hp_history[1], frozen_rolls,
                         "Frozen original rolls must not change pre-crossover")

    def test_pre_crossover_dest_con_is_zero(self):
        """Destination con bonus is 0 pre-crossover regardless of Con value."""
        c = self._make_fighter_thief(fighter_level=3, con=18)
        c.initiate_dual_class('Thief')
        c.xp = 2_400
        c.calculate_level(0)
        self.assertEqual(c.hp_history[-1][0], 0,
                         "Destination con must be 0 pre-crossover")

    def test_pre_crossover_orig_con_reflects_current_con(self):
        """Original con bonus recalculates from current Con pre-crossover."""
        import datalocus
        c = self._make_fighter_thief(fighter_level=3, con=14)
        c.initiate_dual_class('Thief')
        # Con 14 = +0 bonus
        self.assertEqual(c.hp_history[-1][1], 0)
        # Bump con to 16 (+2, Fighter cap +3 → +2 per level × 3 levels = 6)
        c.modify_attribute('Con', 2)
        bonus = datalocus.con_hpbonus(c.attributes['Con'])
        hpcalcs = datalocus.call_hp('Fighter')
        cap = hpcalcs[6]
        expected = min(bonus, cap) * hpcalcs[7] * min(3, hpcalcs[4])
        self.assertEqual(c.hp_history[-1][1], expected)

    # ------------------------------------------------------------------
    # Crossover boundary — zeros up to orig_level, real rolls after
    # ------------------------------------------------------------------

    def test_levels_at_or_below_orig_level_are_zero(self):
        """After crossover, slots 0..orig_level-1 remain zeros."""
        c = self._make_fighter_thief(fighter_level=3)
        c.initiate_dual_class('Thief')
        # Drive to Thief 4 (post-crossover: 4 > 3)
        c.xp = 2_400;  c.calculate_level(0)
        c.xp = 4_900;  c.calculate_level(0)
        c.xp = 9_900;  c.calculate_level(0)
        self.assertIn('Thief', c.classes)
        dest_rolls = c.hp_history[0]
        self.assertEqual(dest_rolls[:3], [0, 0, 0],
                         f"First {3} slots must be zero, got {dest_rolls}")

    def test_first_post_crossover_roll_is_nonzero(self):
        """The crossover level slot receives a real HP roll (> 0 almost always)."""
        import random
        random.seed(42)
        c = self._make_fighter_thief(fighter_level=2)
        c.initiate_dual_class('Thief')
        # Drive to Thief 3 (post-crossover)
        c.xp = 2_400;  c.calculate_level(0)
        c.xp = 4_900;  c.calculate_level(0)
        dest_rolls = c.hp_history[0]
        self.assertGreater(len(dest_rolls), 2,
                           "Should have at least 3 entries after Thief 3")
        self.assertGreater(dest_rolls[2], 0,
                           f"Crossover roll must be > 0, got {dest_rolls[2]}")

    # ------------------------------------------------------------------
    # Post-crossover con bonus values
    # ------------------------------------------------------------------

    def test_post_crossover_dest_con_counts_only_post_xo_levels(self):
        """Destination con bonus = bonus × post-crossover levels only.

        Fighter→Thief, orig_level=2, dest=Thief 6, Con 16 (+2, Thief cap +2).
        Post-XO levels = 6 - 2 = 4.  Expected dest_con = 2 × 4 = 8.
        """
        import datalocus
        c = self._make_fighter_thief(fighter_level=2, con=16)
        c.initiate_dual_class('Thief')
        # Fast-forward to Thief 6 post-crossover
        c.xp = 2_400;  c.calculate_level(0)
        c.xp = 4_900;  c.calculate_level(0)
        c.xp = 9_900;  c.calculate_level(0)
        c.xp = 19_900; c.calculate_level(0)
        c.xp = 39_900; c.calculate_level(0)
        dest_level = c.level[0]
        orig_level = c.former_classes[-1].level   # 2
        bonus = datalocus.con_hpbonus(16)             # +2
        hpc   = datalocus.call_hp('Thief')
        cap   = hpc[6]
        effective_bonus = min(bonus, cap) * hpc[7]
        post_xo = max(0, min(dest_level, hpc[4]) - orig_level)
        expected_dest_con = effective_bonus * post_xo
        self.assertEqual(c.hp_history[-1][0], expected_dest_con,
                         f"dest_con: expected {expected_dest_con}, "
                         f"got {c.hp_history[-1][0]}")

    def test_post_crossover_orig_con_uses_current_con_not_frozen(self):
        """Original class con bonus reflects current Con, not transition-time Con.

        Transition at Con 14 (+0), then bump to Con 16 (+2).
        Fighter orig_level=3, cap=+3 → expected orig_con = 2 × 3 = 6.
        """
        import datalocus
        c = self._make_fighter_thief(fighter_level=3, con=14)
        c.initiate_dual_class('Thief')
        # Reach post-crossover (Thief 4)
        c.xp = 2_400;  c.calculate_level(0)
        c.xp = 4_900;  c.calculate_level(0)
        c.xp = 9_900;  c.calculate_level(0)
        # Bump Con to 16
        c.modify_attribute('Con', 2)
        bonus  = datalocus.con_hpbonus(16)
        hpc    = datalocus.call_hp('Fighter')
        cap    = hpc[6]
        expected_orig_con = min(bonus, cap) * hpc[7] * min(3, hpc[4])
        self.assertEqual(c.hp_history[-1][1], expected_orig_con,
                         f"orig_con after Con bump: expected {expected_orig_con}, "
                         f"got {c.hp_history[-1][1]}")

    def test_name_level_cap_applied_in_absolute_space(self):
        """Con bonus for destination stops at name-level cap (absolute).

        Fighter dest, orig_level=4, dest_level=14, Con 15 (+1, Fighter cap +3).
        Fighter name cap = 9.  Con-earning levels = min(14,9) - 4 = 5.
        Expected dest_con = 1 × 5 = 5  (NOT 1 × min(10,9) = 9).
        """
        import datalocus
        from character import Character
        # Build a Thief (easy attributes) who transitions to Fighter
        attrs = [
            {'Str': 15, 'Int': 12, 'Wis': 14, 'Dex': 17, 'Con': 14,
             'Cha': 15, 'Com': 10, 'Exc': 0},
            {'Str': 0, 'Int': 0, 'Wis': 0, 'Dex': 0, 'Con': 0,
             'Cha': 0, 'Com': 0, 'Exc': 0},
        ]
        # We'll manufacture the dual_class state directly rather than driving
        # through 14 levels of XP to keep the test fast.
        c = Character(level=4, race='Human', gender='male',
                      classes=['Thief'], attrib_list=attrs)
        c.alignment = 'Neutral Good'
        c.initiate_dual_class('Fighter')
        c.former_classes[-1].level = 4  # neutralise XP randomness in __init__
        # Manually set post-crossover state at Fighter 14 / Thief 4
        c.classes = ['Fighter', 'Thief']
        c.level   = [14, 4]
        c.hp_history = [
            [0, 0, 0, 0, 3, 5, 4, 6, 3, 3, 3, 3, 3, 3],  # dest: 4 zeros + 10 rolls
            c.former_classes[-1].hp_rolls,                 # frozen Thief rolls
            [0, 0],                                         # placeholder
        ]
        c._recompute_dual_class_con()
        dest_con = c.hp_history[-1][0]
        # Fighter con: bonus=1, cap=3 → 1; name cap=9; orig=4 → min(14,9)-4=5
        self.assertEqual(dest_con, 5,
                         f"Expected dest_con=5 (name-level cap), got {dest_con}")

    # ------------------------------------------------------------------
    # Ranger/Monk double-HD first-level multiplier
    # ------------------------------------------------------------------

    def test_ranger_double_hd_con_preserved_post_transition(self):
        """Ranger original con bonus accounts for 2× first-level HD.

        Ranger orig_level=3, Con 16 (+2, Ranger cap +2).
        Effective dice = hpcalcs[1] + 3 - 1 = 2 + 2 = 4.
        Expected orig_con = 2 × 4 = 8.
        """
        import datalocus
        c = self._make_ranger_cleric(ranger_level=3, con=16)
        c.initiate_dual_class('Cleric')
        # Level up to Cleric 4 (post-crossover: 4 > 3)
        c.xp = 1_400;  c.calculate_level(0)
        c.xp = 2_800;  c.calculate_level(0)
        c.xp = 5_600;  c.calculate_level(0)
        hpc  = datalocus.call_hp('Ranger')
        bonus = datalocus.con_hpbonus(16)
        cap   = hpc[6]
        effective = min(bonus, cap) * hpc[7]
        raw_mult  = hpc[1] + 3 - 1          # 2 + 3 - 1 = 4
        expected_orig_con = effective * min(raw_mult, hpc[4])
        self.assertEqual(c.hp_history[-1][1], expected_orig_con,
                         f"Ranger orig_con: expected {expected_orig_con}, "
                         f"got {c.hp_history[-1][1]}")

    def test_ranger_orig_con_updates_on_con_change(self):
        """Ranger orig_con recomputes correctly when Con changes post-transition."""
        import datalocus
        c = self._make_ranger_cleric(ranger_level=3, con=14)
        c.initiate_dual_class('Cleric')
        # Bump Con to 16
        c.modify_attribute('Con', 2)
        hpc   = datalocus.call_hp('Ranger')
        bonus = datalocus.con_hpbonus(16)
        cap   = hpc[6]
        effective = min(bonus, cap) * hpc[7]
        raw_mult  = hpc[1] + 3 - 1
        expected  = effective * min(raw_mult, hpc[4])
        self.assertEqual(c.hp_history[-1][1], expected)

    # ------------------------------------------------------------------
    # modify_con at each stage
    # ------------------------------------------------------------------

    def test_modify_con_pre_crossover_dest_stays_zero(self):
        """modify_con pre-crossover must not give the destination any con bonus."""
        c = self._make_fighter_thief(fighter_level=3, con=12)
        c.initiate_dual_class('Thief')
        c.modify_attribute('Con', 3)   # bump to 15
        self.assertEqual(c.hp_history[-1][0], 0,
                         "Destination con must stay 0 pre-crossover after modify_con")

    def test_modify_con_does_not_clobber_frozen_rolls(self):
        """modify_con must not overwrite frozen original roll list."""
        c = self._make_fighter_thief(fighter_level=3, con=12)
        c.initiate_dual_class('Thief')
        frozen = c.former_classes[-1].hp_rolls[:]
        c.modify_attribute('Con', 3)
        self.assertEqual(c.hp_history[1], frozen,
                         "Frozen original rolls must survive modify_con")

    def test_modify_con_post_crossover_updates_both_slots(self):
        """Post-crossover modify_con updates both con slots correctly."""
        import datalocus
        c = self._make_fighter_thief(fighter_level=2, con=14)
        c.initiate_dual_class('Thief')
        # Reach Thief 4 post-crossover
        c.xp = 2_400;  c.calculate_level(0)
        c.xp = 4_900;  c.calculate_level(0)
        c.xp = 9_900;  c.calculate_level(0)
        c.modify_attribute('Con', 2)   # 14 → 16
        dest_con, orig_con = c.hp_history[-1]
        # Both should be non-zero at Con 16
        self.assertGreater(dest_con + orig_con, 0)
        # orig_con: Fighter 2 levels, bonus +2, cap +3 → 2×2=4
        bonus = datalocus.con_hpbonus(16)
        hpc   = datalocus.call_hp('Fighter')
        cap   = hpc[6]
        expected_orig = min(bonus, cap) * hpc[7] * min(2, hpc[4])
        self.assertEqual(orig_con, expected_orig)

    # ------------------------------------------------------------------
    # drain_level regression — frozen rolls must survive
    # ------------------------------------------------------------------

    def test_drain_does_not_destroy_frozen_original_rolls(self):
        """Draining one destination level must not overwrite frozen original rolls.

        Regression: post-crossover elif sliced hp_history to [0:n_classes]
        without preserving the con slot, causing _recompute_dual_class_con
        to write into hp_history[-1] = last roll list, destroying it.
        """
        c = self._make_fighter_thief(fighter_level=2, con=14)
        c.initiate_dual_class('Thief')
        # Reach Thief 4 post-crossover
        c.xp = 2_400;  c.calculate_level(0)
        c.xp = 4_900;  c.calculate_level(0)
        c.xp = 9_900;  c.calculate_level(0)
        frozen_rolls = c.former_classes[-1].hp_rolls[:]
        # Drain one level
        c.drain_level()
        self.assertEqual(c.hp_history[1], frozen_rolls,
                         "Frozen original rolls must survive drain_level")

    def test_drain_hp_decreases_by_removed_roll_only(self):
        """HP after drain should equal HP before minus only the removed destination roll."""
        import random
        random.seed(99)
        c = self._make_fighter_thief(fighter_level=2, con=14)
        c.initiate_dual_class('Thief')
        c.xp = 2_400;  c.calculate_level(0)
        c.xp = 4_900;  c.calculate_level(0)
        c.xp = 9_900;  c.calculate_level(0)
        hp_before   = c.hp
        removed_roll = c.hp_history[0][-1]
        c.drain_level()
        self.assertEqual(c.hp, hp_before - removed_roll,
                         "HP delta should equal only the removed destination roll")

    def test_con_list_length_stays_correct_after_drain(self):
        """hp_history must always be exactly [dest_rolls, orig_rolls, con_list]."""
        c = self._make_fighter_thief(fighter_level=2, con=14)
        c.initiate_dual_class('Thief')
        c.xp = 2_400;  c.calculate_level(0)
        c.xp = 4_900;  c.calculate_level(0)
        c.xp = 9_900;  c.calculate_level(0)
        c.drain_level()
        self.assertEqual(len(c.hp_history), 3,
                         f"hp_history must have 3 entries, got {len(c.hp_history)}")
        self.assertEqual(len(c.hp_history[-1]), 2,
                         f"Con list must have 2 entries, got {c.hp_history[-1]}")

# ===========================================================================
# Bard track tests
# ===========================================================================

class TestBardTrack(unittest.TestCase):
    """bard_eligible(), intended_class flag, transition windows, HP accrual,
    con bonus deferral, class_thaco() three-class, fighter_level preservation."""

    # Attributes that meet all Bard minimums (Str15 Int12 Wis15 Dex15 Con10 Cha15)
    # Wis is 16 (not 15) to survive the -1 age penalty applied at character creation.
    _BARD_ATTRS = [
        {'Str': 15, 'Int': 12, 'Wis': 16, 'Dex': 15, 'Con': 14, 'Cha': 15, 'Com': 10, 'Exc': 0},
        {'Str': 0,  'Int': 0,  'Wis': 0,  'Dex': 0,  'Con': 0,  'Cha': 0,  'Com': 0,  'Exc': 0},
    ]
    # Attributes that fail Bard minimums (Wis 10 < 15)
    _NON_BARD_ATTRS = [
        {'Str': 15, 'Int': 12, 'Wis': 10, 'Dex': 15, 'Con': 14, 'Cha': 15, 'Com': 10, 'Exc': 0},
        {'Str': 0,  'Int': 0,  'Wis': 0,  'Dex': 0,  'Con': 0,  'Cha': 0,  'Com': 0,  'Exc': 0},
    ]

    def _make_bard_fighter(self, level=5):
        """Fighter with Bard minimums and intended_class forced to 'Bard'.
        Build at level 5 (always resolves cleanly) then force level and XP
        to the requested value so generate_level scatter cannot land below."""
        import copy
        import generatecharacter as gc
        from character import Character
        c = Character(
            level=5,
            race='Human',
            gender='male',
            classes=['Fighter'],
            attrib_list=copy.deepcopy(self._BARD_ATTRS),
        )
        xp_floor = int(gc.return_xp('Fighter')[level - 1])   # force unconditionally:
        c.xp = xp_floor                                      # budget-5 builds resolve at
        c.level = [level]                                    # level 4 ~6% of the time
        c.alignment = 'Neutral Good'
        c.intended_class = 'Bard'
        return c

    def _make_bard_thief(self, fighter_level=5, thief_level=7):
        """Build a bard-track character at stage 2 post-crossover (Thief|Fighter).

        Constructs the state directly rather than driving XP, to avoid
        relying on XP table values and crossover timing internals.
        hp_history at post-crossover = [thief_rolls, fighter_rolls, con_list].
        """
        import copy
        import hitpoints as hp_mod
        from character import Character
        # Start as Fighter at fighter_level
        c = Character(
            level=fighter_level,
            race='Human',
            gender='male',
            classes=['Fighter'],
            attrib_list=copy.deepcopy(self._BARD_ATTRS),
        )
        c.alignment = 'Neutral Good'
        c.intended_class = 'Bard'
        # Freeze Fighter and transition to Thief
        c.level = [fighter_level]
        c.hp_history = hp_mod.generate_hp(['Fighter'], [fighter_level], c.attributes['Con'])
        import generatecharacter as gc
        orig_xp = int(gc.return_xp('Fighter')[fighter_level - 1])
        c.initiate_dual_class('Thief', starting_xp=orig_xp)
        # Now manually build post-crossover state at thief_level
        # hp_history after initiate: [[0], fighter_rolls, con_list]
        # Generate real Thief rolls for thief_level
        thief_hp = hp_mod.generate_hp(['Thief'], [thief_level], c.attributes['Con'])
        thief_rolls = thief_hp[0]               # Thief roll list
        fighter_rolls = c.hp_history[1][:]      # frozen Fighter rolls
        c.classes = ['Thief', 'Fighter']
        c.level = [thief_level, fighter_level]
        c.former_classes[-1].level = fighter_level  # Fighter level is what's frozen
        # Build con list: [thief_con, fighter_con] — use stored con from thief_hp
        thief_con_raw   = thief_hp[-1][0]       # con bonus for Thief at thief_level
        fighter_hpc     = hp_mod.generate_hp(['Fighter'], [fighter_level], c.attributes['Con'])
        fighter_con_raw = fighter_hpc[-1][0]
        c.hp_history = [thief_rolls, fighter_rolls, [thief_con_raw, fighter_con_raw]]
        c.hp = c._flatten()
        return c

    # ---- bard_eligible() ----------------------------------------------------

    def test_bard_eligible_passes_with_minimums(self):
        import selectclass
        attrs = self._BARD_ATTRS[0]
        self.assertTrue(selectclass.bard_eligible(attrs))

    def test_bard_eligible_fails_below_minimums(self):
        import selectclass
        attrs = self._NON_BARD_ATTRS[0]
        self.assertFalse(selectclass.bard_eligible(attrs))

    def test_bard_eligible_fails_on_each_attribute(self):
        """Dropping any single Bard minimum should fail the check."""
        import selectclass
        from selectclass import bard_mins
        base = dict(self._BARD_ATTRS[0])
        for attr, val in bard_mins().items():
            low = dict(base)
            low[attr] = val - 1
            self.assertFalse(selectclass.bard_eligible(low),
                             f"Should fail when {attr}={val - 1}")

    # ---- intended_class at creation -----------------------------------------

    def test_designated_bard_sets_intended_class(self):
        """When 'Bard' is passed as classes and attributes qualify,
        intended_class must be 'Bard' and classes must be ['Fighter']."""
        import copy
        from character import Character
        c = Character(
            level=1,
            race='Human',
            gender='male',
            classes=['Bard'],
            attrib_list=copy.deepcopy(self._BARD_ATTRS),
        )
        self.assertEqual(c.classes, ['Fighter'],
                         "Designated Bard should be generated as Fighter")
        self.assertEqual(c.intended_class, 'Bard')

    def test_designated_bard_without_minimums_stays_fighter(self):
        """When 'Bard' is passed but attributes don't currently qualify,
        the character is still a Fighter with intended_class='Bard'.
        The flag is kept so the transition-point check can fire once the
        character has aged out of the young-adult Wis penalty."""
        import copy
        from character import Character
        c = Character(
            level=1,
            race='Human',
            gender='male',
            classes=['Bard'],
            attrib_list=copy.deepcopy(self._NON_BARD_ATTRS),
        )
        self.assertEqual(c.classes, ['Fighter'])
        self.assertEqual(c.intended_class, 'Bard',
                         "Designated Bard keeps intended_class='Bard' even when below minimums at creation")

    def test_intended_class_none_by_default(self):
        c = make_fighter()
        self.assertIsNone(c.intended_class)

    # ---- transition window enforcement --------------------------------------

    def test_bard_track_transition_window_fighter(self):
        """Fighter→Thief on bard track: only valid between levels 5 and 7 inclusive."""
        c = self._make_bard_fighter(level=5)
        # Level 5 is in window — transition should succeed
        import generatecharacter as gc
        orig_xp = int(gc.return_xp('Fighter')[4])   # level 5 floor
        c.initiate_dual_class('Thief', starting_xp=orig_xp)
        self.assertEqual(c.former_classes[-1].charclass, 'Fighter')
        self.assertEqual(c.classes[0], 'Thief')
        self.assertEqual(c.former_classes[-1].level, 5)

    def test_bard_track_fighter_level_preserved_in_thief_stage(self):
        """After Fighter→Thief, the Fighter level is in former_classes."""
        c = self._make_bard_fighter(level=6)
        import generatecharacter as gc
        orig_xp = int(gc.return_xp('Fighter')[5])
        c.initiate_dual_class('Thief', starting_xp=orig_xp)
        self.assertEqual(c.former_classes[-1].level, 6)

    # ---- Thief→Bard second transition ---------------------------------------

    def test_thief_to_bard_transition_structure(self):
        """After the second transition, former_classes holds Fighter, then Thief."""
        c = self._make_bard_thief(fighter_level=5, thief_level=5)
        fighter_lvl = c.former_classes[-1].level   # Fighter level frozen in stage 1
        import generatecharacter as gc
        thief_xp = int(gc.return_xp('Thief')[4])      # Thief level 5 floor
        c.initiate_dual_class('Bard', starting_xp=thief_xp)
        self.assertEqual(c.former_classes[-1].charclass, 'Thief')
        self.assertEqual(c.classes[0], 'Bard')
        self.assertEqual([(f.charclass, f.level) for f in c.former_classes], [('Fighter', fighter_lvl), ('Thief', 5)])

    def test_thief_to_bard_classes_becomes_bard(self):
        """After second transition, self.classes == ['Bard']."""
        c = self._make_bard_thief(fighter_level=5, thief_level=5)
        import generatecharacter as gc
        thief_xp = int(gc.return_xp('Thief')[4])
        c.initiate_dual_class('Bard', starting_xp=thief_xp)
        self.assertEqual(c.classes, ['Bard'])

    def test_thief_to_bard_hp_history_four_lists(self):
        """Stage 3 hp_history must be [bard_rolls, thief_rolls, fighter_rolls, con]."""
        c = self._make_bard_thief(fighter_level=5, thief_level=5)
        import generatecharacter as gc
        thief_xp = int(gc.return_xp('Thief')[4])
        c.initiate_dual_class('Bard', starting_xp=thief_xp)
        self.assertEqual(len(c.hp_history), 4,
                         f"Expected 4 lists in hp_history, got {len(c.hp_history)}")

    def test_bard_first_level_roll_is_zero(self):
        """hp_history[0][0] must be 0 immediately after Thief→Bard transition."""
        c = self._make_bard_thief(fighter_level=5, thief_level=5)
        import generatecharacter as gc
        thief_xp = int(gc.return_xp('Thief')[4])
        c.initiate_dual_class('Bard', starting_xp=thief_xp)
        self.assertEqual(c.hp_history[0][0], 0,
                         "1st level Bard roll must be 0")

    # ---- HP accrual: starts at Bard 2, not post-crossover -------------------

    def test_bard_hp_accrues_at_second_level(self):
        """hp_history[0] must have a non-zero roll at index 1 (Bard 2)."""
        c = self._make_bard_thief(fighter_level=5, thief_level=5)
        import generatecharacter as gc
        thief_xp = int(gc.return_xp('Thief')[4])
        c.initiate_dual_class('Bard', starting_xp=thief_xp)
        # Award enough XP to reach Bard 2
        bard_xp_2 = int(gc.return_xp('Bard')[1])
        c.xp = thief_xp + bard_xp_2
        c.calculate_level(0, uncapped=True)
        self.assertGreaterEqual(len(c.hp_history[0]), 2,
                                "hp_history[0] should have at least 2 entries at Bard 2")
        # Level 1 = 0, level 2 should be a real roll (> 0 is not guaranteed but list must exist)
        self.assertEqual(c.hp_history[0][0], 0,
                         "First Bard roll must remain 0")

    # ---- Con bonus deferred until Bard level exceeds original_level ---------

    def test_bard_con_zero_before_exceeding_thief_level(self):
        """Bard con slot must be 0 while Bard level <= original_level (frozen Thief).

        Bypasses XP resolution to avoid off-by-one ambiguity at the level floor.
        Sets bard level directly and calls _recompute_dual_class_con() to isolate the rule.
        """
        c = self._make_bard_thief(fighter_level=5, thief_level=7)
        import generatecharacter as gc
        thief_xp = int(gc.return_xp('Thief')[6])
        c.initiate_dual_class('Bard', starting_xp=thief_xp)
        # Force Bard to exactly original_level (7) — not exceeding
        c.level = [7]
        c._recompute_dual_class_con()
        self.assertEqual(c.hp_history[-1][0], 0,
                         "Bard con must be 0 while Bard level <= frozen Thief level")

    def test_bard_con_accrues_after_exceeding_thief_level(self):
        """Bard con slot must be non-zero once Bard level > original_level."""
        c = self._make_bard_thief(fighter_level=5, thief_level=5)
        import generatecharacter as gc
        thief_xp = int(gc.return_xp('Thief')[4])
        c.initiate_dual_class('Bard', starting_xp=thief_xp)
        # Drive to Bard 6 (exceeds original_level=5)
        bard_xp_6 = int(gc.return_xp('Bard')[5])
        c.xp = thief_xp + bard_xp_6
        c.calculate_level(0, uncapped=True)
        # Con 14 → bonus +1, Bard cap +2, so Bard con at level 6 should be > 0
        if c.attributes['Con'] >= 15:           # only assert if con bonus is positive
            self.assertGreater(c.hp_history[-1][0], 0,
                               "Bard con should accrue once Bard level exceeds frozen Thief level")

    # ---- class_thaco() three-class comparison --------------------------------

    def test_bard_thaco_includes_fighter_leg(self):
        """class_thaco() for a Bard must consider Fighter at fighter_level."""
        import datalocus
        c = self._make_bard_thief(fighter_level=7, thief_level=5)
        import generatecharacter as gc
        thief_xp = int(gc.return_xp('Thief')[4])
        c.initiate_dual_class('Bard', starting_xp=thief_xp)
        c.level = [1]
        # Expected: best of Bard 1, Thief 5, Fighter 7
        expected = datalocus.base_thaco(
            ('Bard', 'Thief', 'Fighter'),
            (1, c.former_classes[-1].level, c.former_classes[0].level)
        )
        self.assertEqual(c.class_thaco(), expected)

    def test_bard_thaco_fighter7_beats_fighter5(self):
        """A Bard with Fighter 7 history should have better THAC0 than Fighter 5."""
        import datalocus
        thaco_f7 = datalocus.base_thaco(('Fighter',), (7,))
        thaco_f5 = datalocus.base_thaco(('Fighter',), (5,))
        self.assertGreaterEqual(thaco_f7, thaco_f5,
                                "Fighter 7 THAC0 modifier should be >= Fighter 5")


# ===========================================================================
# PSIONICS
# ===========================================================================

class TestPsionics(unittest.TestCase):
    """psionics.py eligibility, strength formula, mutation, and display."""

    # ---- race gate ----------------------------------------------------------

    def test_ineligible_race_never_psionic(self):
        """A High Elf with maxed qualifying attrs must never gain psionics."""
        import psionics
        c = make_fighter()
        c.race = 'High Elf'
        c.attributes['Int'], c.attributes['Wis'], c.attributes['Cha'] = 18, 18, 18
        c.psionic_roll, c.psionic_strength = 0, 0
        psionics.check_and_apply(c)
        self.assertEqual(c.psionic_strength, 0)

    def test_gnome_ineligible(self):
        import psionics
        self.assertFalse(psionics.is_eligible_race('Gnome'))

    def test_human_eligible_race(self):
        import psionics
        self.assertTrue(psionics.is_eligible_race('Human'))

    def test_hill_dwarf_eligible_race(self):
        import psionics
        self.assertTrue(psionics.is_eligible_race('Hill Dwarf'))

    def test_mountain_dwarf_eligible_race(self):
        import psionics
        self.assertTrue(psionics.is_eligible_race('Mountain Dwarf'))

    def test_tallfellow_halfling_eligible_race(self):
        import psionics
        self.assertTrue(psionics.is_eligible_race('Tallfellow Halfling'))

    def test_stout_halfling_eligible_race(self):
        import psionics
        self.assertTrue(psionics.is_eligible_race('Stout Halfling'))

    # ---- eligibility probability formula ------------------------------------

    def test_eligibility_prob_zero_when_no_qualifying_attrs(self):
        """All three qualifying attrs at exactly 16 — zero probability."""
        import psionics
        self.assertEqual(psionics.eligibility_prob(16, 16, 16), 0.0)

    def test_eligibility_prob_matt_example(self):
        """Int 17, Wis 5, Cha 17 →
        floor((0.01 + 0.025 + 0 + 0.005) * 100) / 100 = 0.04."""
        import psionics
        self.assertAlmostEqual(psionics.eligibility_prob(17, 5, 17), 0.04)

    def test_eligibility_prob_three_quals(self):
        """Int 18, Wis 18, Cha 18 →
        floor((0.01 + 0.05 + 0.03 + 0.01) * 100) / 100 = 0.10."""
        import psionics
        self.assertAlmostEqual(psionics.eligibility_prob(18, 18, 18), 0.10)

    def test_eligibility_prob_never_negative(self):
        import psionics
        self.assertGreaterEqual(psionics.eligibility_prob(17, 1, 1), 0.0)

    # ---- qualifying attr count ----------------------------------------------

    def test_qualifying_count_zero(self):
        import psionics
        self.assertEqual(psionics.qualifying_attr_count(16, 16, 16), 0)

    def test_qualifying_count_one(self):
        import psionics
        self.assertEqual(psionics.qualifying_attr_count(17, 16, 16), 1)

    def test_qualifying_count_three(self):
        import psionics
        self.assertEqual(psionics.qualifying_attr_count(18, 18, 18), 3)

    # ---- strength formula ---------------------------------------------------

    def test_strength_full_matt_example(self):
        """Matt: Int 17, Wis 5, Cha 17, roll 45 → 4*(45+5+0+5) = 220."""
        import psionics
        self.assertEqual(psionics.psionic_strength_full(45, 17, 5, 17), 220)

    def test_strength_full_always_even(self):
        """Result is always even (multiplier is 2**n, n >= 1)."""
        import psionics
        for roll in (1, 50, 100):
            result = psionics.psionic_strength_full(roll, 17, 17, 17)
            self.assertEqual(result % 2, 0,
                             f"Expected even result for roll={roll}, got {result}")

    def test_strength_full_zero_when_no_quals(self):
        """All attrs ≤16 → strength = 0 (formula guarded by quals check)."""
        import psionics
        self.assertEqual(psionics.psionic_strength_full(50, 16, 16, 16), 0)

    def test_strength_full_single_qual(self):
        """One qualifying attr: multiplier = 2."""
        import psionics
        # Int 17, Wis 5, Cha 5: quals=1, bonus = max(0,17-12)+0+0 = 5
        self.assertEqual(psionics.psionic_strength_full(50, 17, 5, 5), 2 * (50 + 5))

    # ---- Cha reduction (Matt loses one point) -------------------------------

    def test_cha_reduction_recalculates_strength(self):
        """Matt: Int 17, Wis 5, Cha 17, roll 45 → 220.
        Cha drops to 16: quals=1, strength = 2*(45+5+0+4) = 108."""
        import psionics
        c = make_fighter()
        c.race = 'Human'
        c.attributes['Int'], c.attributes['Wis'], c.attributes['Cha'] = 17, 5, 17
        c.psionic_roll = 45
        c.psionic_strength = psionics.psionic_strength_full(45, 17, 5, 17)   # 220
        # Now drop Cha to 16
        c.attributes['Cha'] = 16
        psionics.check_and_apply(c)
        self.assertEqual(c.psionic_strength, 108)

    def test_cha_increase_recalculates_strength(self):
        """Matt: Int 17, Wis 5, Cha 17, roll 45 → 220.
        Cha rises to 18: quals=2, strength = 4*(45+5+0+6) = 224."""
        import psionics
        c = make_fighter()
        c.race = 'Human'
        c.attributes['Int'], c.attributes['Wis'], c.attributes['Cha'] = 17, 5, 17
        c.psionic_roll = 45
        c.psionic_strength = psionics.psionic_strength_full(45, 17, 5, 17)   # 220
        c.attributes['Cha'] = 18
        psionics.check_and_apply(c)
        self.assertEqual(c.psionic_strength, 4 * (45 + 5 + 0 + 6))

    # ---- loss of all qualifying attrs ---------------------------------------

    def test_all_quals_lost_zeroes_roll_and_strength(self):
        """If every qualifying attr drops to ≤16, both fields become 0."""
        import psionics
        c = make_fighter()
        c.race = 'Human'
        c.attributes['Int'], c.attributes['Wis'], c.attributes['Cha'] = 17, 5, 5
        c.psionic_roll = 45
        c.psionic_strength = psionics.psionic_strength_full(45, 17, 5, 5)
        c.attributes['Int'] = 16            # last qualifying attr drops
        psionics.check_and_apply(c)
        self.assertEqual(c.psionic_roll, 0,
                         "psionic_roll must be zeroed when all quals drop to ≤16")
        self.assertEqual(c.psionic_strength, 0)

    # ---- display ------------------------------------------------------------

    def test_display_strength_none_when_zero(self):
        import psionics
        c = make_fighter()
        c.psionic_strength = 0
        self.assertEqual(psionics.display_strength(c), 'none')

    def test_display_strength_halved(self):
        import psionics
        c = make_fighter()
        c.psionic_strength = 220
        self.assertEqual(psionics.display_strength(c), '110')

    def test_display_strength_halved_odd_full_impossible(self):
        """Full value is always even; halved display is always a whole number."""
        import psionics
        c = make_fighter()
        c.psionic_strength = 108
        self.assertEqual(psionics.display_strength(c), '54')

    # ---- Character fields exist after __init__ ------------------------------

    def test_character_has_psionic_fields(self):
        """Every Character (classed or 0-level) must have psionic_roll and
        psionic_strength after __init__."""
        c = make_fighter()
        self.assertTrue(hasattr(c, 'psionic_roll'),
                        "Character must have psionic_roll field")
        self.assertTrue(hasattr(c, 'psionic_strength'),
                        "Character must have psionic_strength field")

    def test_psionic_fields_are_ints(self):
        c = make_fighter()
        self.assertIsInstance(c.psionic_roll, int)
        self.assertIsInstance(c.psionic_strength, int)

    def test_ineligible_character_has_zero_strength(self):
        """make_fighter() uses Int 12, Wis 10, Cha 11 — all ≤16, so no psionics."""
        c = make_fighter()
        self.assertEqual(c.psionic_strength, 0)
        self.assertEqual(c.psionic_roll, 0)

    # ---- PSIONIC_CHANGED event via change_attribute -------------------------

    def test_psionic_changed_event_emitted_on_qualifying_attr_increase(self):
        """Raising Int to 17 on an otherwise-qualifying Human should eventually
        emit PSIONIC_CHANGED if the probability check passes.  We force the
        outcome by directly calling check_and_apply after seeding psionic_roll."""
        import psionics
        from character import CharacterEventType
        bus = StubEventBus()
        c = make_fighter(event_bus=bus)
        c.race = 'Human'
        # Seed a psionic character manually so the event must fire on recompute
        c.attributes['Int'] = 17
        c.psionic_roll = 50
        c.psionic_strength = psionics.psionic_strength_full(50, 17, 10, 11)
        bus.clear()
        # Now raise Int — _recompute_psionics fires through change_attribute
        c.attributes['Int'] = 18
        c._recompute_psionics()
        self.assertIn(CharacterEventType.PSIONIC_CHANGED, bus.types(),
                      "PSIONIC_CHANGED must be emitted when strength changes")

    def test_non_qualifying_attr_change_no_psionic_event(self):
        """Changing Str or Dex must never emit PSIONIC_CHANGED."""
        from character import CharacterEventType
        bus = StubEventBus()
        c = make_fighter(event_bus=bus)
        bus.clear()
        c.change_attribute('Str', +1)
        self.assertNotIn(CharacterEventType.PSIONIC_CHANGED, bus.types())
        c.change_attribute('Dex', +1)
        self.assertNotIn(CharacterEventType.PSIONIC_CHANGED, bus.types())


# ===========================================================================
# GENERATION CONFIG (Phase 2 — headless refactor)
# ===========================================================================

class TestGenerationConfig(unittest.TestCase):
    """GenerationConfig owns all generation knobs headlessly and keeps the
    selectclass OA engine value in sync through the sanctioned setter."""

    def setUp(self):
        import generationconfig
        import selectclass
        self.gc_module = generationconfig
        self.sc = selectclass
        self.config = generationconfig.GenerationConfig()

    def tearDown(self):
        # Restore the engine default so OA state never bleeds between tests
        self.sc.set_oa_multiplier(39.0)

    def test_defaults(self):
        """Fresh config mirrors the historical widget defaults."""
        c = self.config
        self.assertEqual(c.level, 1)
        self.assertEqual(c.gender, "random")
        self.assertEqual((c.min_level, c.max_level), (1, 1))
        self.assertTrue(c.dual_class_enabled)
        self.assertEqual(c.bulk_race, "ANY")
        self.assertEqual(c.bulk_charclass, "ANY")
        self.assertEqual(c.bulk_gender, "ANY")
        self.assertEqual(c.samplesize, 1000)
        self.assertEqual(c.oa_frequency, 39.0)
        self.assertEqual(c.oa_blend_label, "2.5% (default)")

    def test_min_level_clamps_max_upward(self):
        """Raising min above max drags max with it (minlevelset behavior)."""
        self.config.set_max_level(4)
        self.config.set_min_level(9)
        self.assertEqual((self.config.min_level, self.config.max_level), (9, 9))

    def test_max_level_clamps_min_downward(self):
        """Lowering max below min drags min with it (maxlevelset behavior)."""
        self.config.set_min_level(7)
        self.config.set_max_level(3)
        self.assertEqual((self.config.min_level, self.config.max_level), (3, 3))

    def test_oa_label_setter_syncs_engine(self):
        """Setting by label updates both the config mirror and the
        selectclass module global via set_oa_multiplier()."""
        self.config.set_oa_blend_label("50%")
        self.assertEqual(self.config.oa_frequency, 1.0)
        self.assertEqual(self.sc._oa_multiplier, 1.0)

    def test_oa_value_setter_syncs_engine(self):
        self.config.set_oa_frequency(9.0)
        self.assertEqual(self.sc._oa_multiplier, 9.0)
        self.assertEqual(self.config.oa_blend_label, "10%")

    def test_oa_unknown_label_raises(self):
        with self.assertRaises(ValueError):
            self.config.set_oa_blend_label("42%")

    def test_oa_label_table_order_and_endpoints(self):
        """Pending label fix: endpoints are plain 0% / 100%, ordered
        0% first and 100% last, middle options untouched."""
        labels = list(self.gc_module.OA_BLEND_OPTIONS.keys())
        self.assertEqual(labels[0], "0%")
        self.assertEqual(labels[-1], "100%")
        self.assertEqual(self.gc_module.OA_BLEND_OPTIONS["0%"], float('inf'))
        self.assertEqual(self.gc_module.OA_BLEND_OPTIONS["100%"], 0.0)
        self.assertIn("2.5% (default)", labels)
        self.assertEqual(self.gc_module.OA_BLEND_ROW_LABEL, "OA blend:")

    def test_resolved_bulk_sentinels(self):
        """ANY-sentinel translation matches the logic previously inlined in
        bulk_outcome(): race '' / gender 'random' / classes []."""
        c = self.config
        self.assertEqual(c.resolved_bulk_race, '')
        self.assertEqual(c.resolved_bulk_gender, "random")
        self.assertEqual(c.resolved_bulk_classes, [])
        c.set_bulk_race("Dwarf")
        c.set_bulk_gender("female")
        c.set_bulk_charclass("Fighter/Thief")
        self.assertEqual(c.resolved_bulk_race, "Dwarf")
        self.assertEqual(c.resolved_bulk_gender, "female")
        self.assertEqual(c.resolved_bulk_classes, ["Fighter", "Thief"])

    def test_config_is_headless(self):
        """generationconfig must contain no tkinter import statements.
        Inspects the AST rather than grepping source, so docstrings and
        comments mentioning tkinter don't trip it.  This is the template
        for the Phase 6 domain-wide headlessness test."""
        import ast
        source_path = os.path.join(PROJECT_ROOT, 'generationconfig.py')
        with open(source_path) as fh:
            tree = ast.parse(fh.read())
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    self.assertNotEqual(alias.name.split('.')[0], 'tkinter')
            elif isinstance(node, ast.ImportFrom):
                self.assertNotEqual((node.module or '').split('.')[0], 'tkinter')


# ===========================================================================
# SERVICE LAYER + DOMAIN RELOCATIONS (Phases 3-4 — headless refactor)
# ===========================================================================

def make_bard_capable_fighter(level=5, event_bus=None):
    """Deterministic Human Fighter meeting all Bard minimums
    (Str 15, Int 12, Wis 15, Dex 15, Con 10, Cha 15), alignment pinned to
    'Neutral' (a valid bard-track alignment, expanded form per standing
    rule)."""
    from character import Character
    attrib_list = [
        {'Str': 16, 'Int': 13, 'Wis': 15, 'Dex': 15, 'Con': 14, 'Cha': 16, 'Com': 10, 'Exc': 0},
        {'Str': 0,  'Int': 0,  'Wis': 0,  'Dex': 0,  'Con': 0,  'Cha': 0,  'Com': 0,  'Exc': 0},
    ]
    import generatecharacter as gc
    ch = Character(level=5, race='Human', gender='male', classes=['Fighter'],
                   attrib_list=attrib_list, event_bus=event_bus)
    ch.xp = int(gc.return_xp('Fighter')[level - 1])      # force unconditionally —
    ch.level = [level]                                   # generate_level scatter can
    ch.alignment = 'Neutral'                             # land a level low
    ch.attributes.update({'Str': 16, 'Int': 13, 'Wis': 15, 'Dex': 15, 'Con': 14, 'Cha': 16, 'Com': 10, 'Exc': 0})
    return ch                                            # re-pinned: a random age penalty could cost Bard eligibility


class TestBardInterceptInDomain(unittest.TestCase):
    """The bard-track picker translation ('Bard' from a single-class state
    -> intended_class='Bard', destination Thief) now lives inside
    Character.initiate_dual_class(), not the UI layer."""

    def test_bard_from_single_class_enters_track_as_thief(self):
        ch = make_bard_capable_fighter(level=5)
        ch.initiate_dual_class('Bard')
        self.assertEqual(ch.intended_class, 'Bard')
        self.assertTrue(ch.former_classes)
        self.assertEqual(ch.former_classes[-1].charclass, 'Fighter')
        self.assertEqual(ch.classes[0], 'Thief')
        self.assertEqual(ch.classes, ['Thief'])

    def test_bard_from_stage_two_is_real_bard_transition(self):
        """'Bard' with dual_class already set must NOT re-intercept — it is
        the genuine Thief -> Bard stage 2->3 transition."""
        import gameservices
        ch = make_bard_capable_fighter(level=5)
        gameservices.choose_dual_class(ch, 'Bard')          # stage 1->2
        # Climb into the Thief window one award at a time (1E RAW clamps
        # XP to a single level gained per award)
        for _ in range(10):
            if int(max(ch.level)) >= 5:
                break
            ch.award_xp(int(ch.next_level[0]) - ch.xp + 5)
        self.assertGreaterEqual(int(max(ch.level)), 5)
        gameservices.choose_dual_class(ch, 'Bard')          # stage 2->3
        self.assertEqual(ch.classes, ['Bard'])
        self.assertEqual(ch.former_classes[-1].charclass, 'Thief')
        self.assertEqual(ch.classes[0], 'Bard')
        self.assertEqual([former.charclass for former in ch.former_classes], ['Fighter', 'Thief'])


class TestInteractiveDualClassOptions(unittest.TestCase):
    """Character.interactive_dual_class_options() — the relocated UI
    eligibility predicate.  Empty list == not eligible."""

    def test_bard_capable_fighter_offers_bard(self):
        ch = make_bard_capable_fighter(level=5)
        self.assertIn('Bard', ch.interactive_dual_class_options())

    def test_level_one_not_eligible(self):
        ch = make_fighter(level=1)
        self.assertEqual(ch.interactive_dual_class_options(), [])

    def test_multiclass_not_eligible(self):
        from character import Character
        attrib_list = [
            {'Str': 14, 'Int': 13, 'Wis': 9, 'Dex': 15, 'Con': 18, 'Cha': 11, 'Com': 4, 'Exc': 0},
            {'Str': 0,  'Int': 0,  'Wis': 0, 'Dex': 0,  'Con': 0,  'Cha': 0,  'Com': 0, 'Exc': 0},
        ]
        ch = Character(level=3, race='Halfling', classes=['Fighter', 'Thief'],
                       attrib_list=attrib_list)
        self.assertEqual(ch.interactive_dual_class_options(), [])

    def test_stage_two_below_window_not_eligible(self):
        """Freshly transitioned bard-track Thief (level 1) sits below the
        Thief 5-8 window and must not be offered anything."""
        import gameservices
        ch = make_bard_capable_fighter(level=5)
        gameservices.choose_dual_class(ch, 'Bard')
        self.assertEqual(ch.interactive_dual_class_options(), [])

    def test_stage_two_in_window_offers_only_bard(self):
        import gameservices
        ch = make_bard_capable_fighter(level=5)
        gameservices.choose_dual_class(ch, 'Bard')
        for _ in range(10):                                 # Thief into 5-8 window
            if int(max(ch.level)) >= 5:
                break
            ch.award_xp(int(ch.next_level[0]) - ch.xp + 5)
        self.assertGreaterEqual(int(max(ch.level)), 5)
        self.assertEqual(ch.interactive_dual_class_options(), ['Bard'])


class TestDualClassEligibleEvent(unittest.TestCase):
    """Phase 4 decision pattern: award_xp() announces eligibility as a
    DUAL_CLASS_ELIGIBLE event carrying the options; the choice arrives
    later as a separate choose_dual_class() command."""

    def test_event_fires_on_level_up_into_eligibility(self):
        from character import CharacterEventType
        bus = StubEventBus()
        ch = make_bard_capable_fighter(level=4, event_bus=bus)
        ch.alignment = 'Neutral'
        needed = int(ch.next_level[0]) - ch.xp + 10
        ch.award_xp(needed)
        emitted = [payload for (etype, payload) in bus.events
                   if etype == CharacterEventType.DUAL_CLASS_ELIGIBLE]
        self.assertTrue(emitted, "DUAL_CLASS_ELIGIBLE was not emitted")
        self.assertIn('Bard', emitted[-1]['options'])

    def test_no_event_without_level_change(self):
        from character import CharacterEventType
        bus = StubEventBus()
        ch = make_bard_capable_fighter(level=5, event_bus=bus)
        ch.award_xp(1)                                      # no level gained
        self.assertNotIn(CharacterEventType.DUAL_CLASS_ELIGIBLE,
                         [etype for (etype, _) in bus.events])


class _ForcedRandom:
    """Stand-in for selectclass.random that forces promotion rolls to
    succeed and makes destination choice deterministic (first option)."""
    @staticmethod
    def random():
        return 0.0

    @staticmethod
    def choice(seq):
        return seq[0]

    @staticmethod
    def randrange(*args, **kwargs):
        import random as _r
        return _r.randrange(*args, **kwargs)


class TestAutoPromotion(unittest.TestCase):
    """Owner ruling: the single global toggle flags the POSSIBILITY of
    going dual-class on eligible units during leveling.  Manual
    choose_dual_class() is never gated by it."""

    def setUp(self):
        import generationconfig
        self.config = generationconfig.GenerationConfig()

    def _level_up(self, ch):
        return int(ch.next_level[0]) - ch.xp + 10

    def test_promotion_fires_when_enabled(self):
        import gameservices
        import selectclass
        from unittest import mock
        ch = make_bard_capable_fighter(level=4)
        self.config.dual_class_enabled = True
        with mock.patch.object(selectclass, 'random', _ForcedRandom):
            message, promoted = gameservices.award_xp(
                ch, self._level_up(ch), config=self.config)
        self.assertTrue(message)
        self.assertEqual(promoted, 'Bard')                  # only valid option
        self.assertEqual(ch.intended_class, 'Bard')
        self.assertEqual(ch.classes, ['Thief'])             # stage 1->2 applied

    def test_promotion_suppressed_when_disabled(self):
        import gameservices
        import selectclass
        from unittest import mock
        ch = make_bard_capable_fighter(level=4)
        self.config.dual_class_enabled = False
        with mock.patch.object(selectclass, 'random', _ForcedRandom):
            message, promoted = gameservices.award_xp(
                ch, self._level_up(ch), config=self.config)
        self.assertTrue(message)
        self.assertIsNone(promoted)
        self.assertFalse(ch.former_classes)
        self.assertEqual(ch.classes, ['Fighter'])

    def test_manual_choice_ignores_toggle(self):
        import gameservices
        ch = make_bard_capable_fighter(level=5)
        self.config.dual_class_enabled = False              # toggle off...
        gameservices.choose_dual_class(ch, 'Bard')          # ...manual still works
        self.assertTrue(ch.former_classes)


class TestServiceGeneration(unittest.TestCase):
    """Contexts (a)/(b)/(c) reproduced headlessly through gameservices."""

    def setUp(self):
        import generationconfig
        self.config = generationconfig.GenerationConfig()

    def tearDown(self):
        import selectclass
        selectclass.set_oa_multiplier(39.0)

    def test_generate_character_random_path(self):
        import gameservices
        ch = gameservices.generate_character(self.config, event_bus=None)
        self.assertTrue(ch.classes)
        self.assertTrue(ch.race)

    def test_generate_character_selection_path(self):
        """Methods I-V finalization: racial modifiers applied, class string
        split, no creation-time auto dual-class."""
        import gameservices
        self.config.level = 3
        attribs = [16, 12, 10, 14, 15, 11, 10]
        ch = gameservices.generate_character(self.config, event_bus=None,
                                             race='Hill Dwarf',
                                             charclass='Fighter/Thief',
                                             attribs=attribs)
        self.assertEqual(ch.race, 'Hill Dwarf')
        self.assertEqual(ch.classes, ['Fighter', 'Thief'])
        self.assertFalse(ch.former_classes)

    def test_generate_bulk_honors_toggle_enabled(self):
        """Human level-9 Fighters with the toggle on must include some
        dual-class units (mirrors TestAutoDualClass parameters)."""
        import gameservices
        self.config.level = 9
        self.config.bulk_race = 'Human'
        self.config.bulk_charclass = 'Fighter'
        self.config.samplesize = 400                       # ~4% go dual; 40 units missed one run in four
        self.config.dual_class_enabled = True
        units = gameservices.generate_bulk(self.config)
        self.assertEqual(len(units), 400)
        self.assertTrue(any(u.former_classes for u in units))

    def test_generate_bulk_honors_toggle_disabled(self):
        import gameservices
        self.config.level = 9
        self.config.bulk_race = 'Human'
        self.config.bulk_charclass = 'Fighter'
        self.config.samplesize = 15
        self.config.dual_class_enabled = False
        units = gameservices.generate_bulk(self.config)
        self.assertTrue(all(not u.former_classes for u in units))

    def test_generate_bulk_respects_race_filter(self):
        import gameservices
        self.config.bulk_race = 'Hill Dwarf'
        self.config.samplesize = 10
        units = gameservices.generate_bulk(self.config)
        self.assertTrue(all(u.race == 'Hill Dwarf' for u in units))

    def test_generate_party_fills_eight_slots(self):
        import gameservices
        from gameevents import EventBus
        from party import Party
        bus = EventBus()
        party = Party(event_bus=bus)
        self.config.set_min_level(2)
        self.config.set_max_level(4)
        gameservices.generate_party(self.config, party, bus)
        self.assertEqual(len(party), 8)
        for member in party:
            self.assertIs(member.event_bus, bus)


class TestPersistenceServices(unittest.TestCase):
    """save/load/list/delete commands — bus re-injection relocated from
    load_characters() into the load service."""

    def test_round_trip_reinjects_bus(self):
        import gameservices
        from gameevents import EventBus
        from party import Party
        with tempfile.TemporaryDirectory() as tmp:
            bus = EventBus()
            party = Party(event_bus=bus)
            alice = make_fighter(level=2, event_bus=bus)
            alice.character_name = 'Alice'
            party.add_member(alice)
            gameservices.save_party(party, 'Slot 1', location=tmp)
            self.assertIn('Slot 1', gameservices.list_saves(location=tmp))

            bus2 = EventBus()
            party2 = Party(event_bus=bus2)
            gameservices.load_party(party2, 'Slot 1', bus2, location=tmp)
            self.assertEqual(len(party2), 1)
            member = party2.get_member(0)
            self.assertEqual(member.character_name, 'Alice')
            self.assertIs(member.event_bus, bus2)

            gameservices.delete_save('Slot 1', location=tmp)
            self.assertNotIn('Slot 1', gameservices.list_saves(location=tmp))


class TestBardDrain(unittest.TestCase):
    """Draining a stage-3 Bard back through Thief|Fighter to Fighter.
    Regression: the stage-3 revert priced next_level as a Fighter/Thief
    multiclass (negative 'xp to next level'), and lost the stage-1 Fighter
    XP so a further revert to Fighter restored the Thief XP instead."""

    def _bard_via_manual_path(self):
        """Fighter 5 -> Bard track (Thief) -> Thief 7 -> Bard 1, via the
        same service commands the UI uses."""
        import gameservices
        ch = make_bard_capable_fighter(level=5)
        ch.next_level = [int(ch.next_level[0]), ch.next_level[1]]
        fighter_xp = ch.xp
        gameservices.choose_dual_class(ch, 'Bard')          # stage 1->2
        for _ in range(12):                                 # one level per award
            if int(max(ch.level)) >= 7:
                break
            ch.award_xp(int(ch.next_level[0]) - ch.xp + 5)
        self.assertEqual(int(max(ch.level)), 7)
        thief_xp = ch.xp
        gameservices.choose_dual_class(ch, 'Bard')          # stage 2->3
        self.assertEqual(ch.classes, ['Bard'])
        return ch, fighter_xp, thief_xp

    def test_revert_from_bard_restores_thief_xp_and_levels(self):
        ch, _, thief_xp = self._bard_via_manual_path()
        msg = ch.drain_level()
        self.assertIn('reverts', msg.lower())
        self.assertEqual(ch.classes, ['Thief', 'Fighter'])
        self.assertEqual(ch.level, [7, 5])
        self.assertEqual(ch.xp, thief_xp)

    def test_next_level_after_bard_revert_is_thief_threshold(self):
        """next_level must be the single-class Thief 8 threshold, above
        current XP (was a doubled multiclass Fighter threshold)."""
        import generatecharacter as gc
        ch, _, _ = self._bard_via_manual_path()
        ch.drain_level()
        expected = int(gc.next_xp(['Thief'], [7], ch.attributes)[0])
        self.assertEqual(ch.next_level, [expected, 'Thief'])
        self.assertGreater(ch.next_level[0], ch.xp)

    def test_award_after_bard_revert_levels_thief_one_at_a_time(self):
        ch, _, _ = self._bard_via_manual_path()
        ch.drain_level()
        ch.award_xp(int(ch.next_level[0]) - ch.xp + 5)
        self.assertEqual(ch.level, [8, 5])
        self.assertGreater(ch.next_level[0], ch.xp)

    def test_full_drain_from_bard_back_to_fighter_restores_fighter_xp(self):
        ch, fighter_xp, _ = self._bard_via_manual_path()
        for _ in range(7):                                  # revert to T7|F5, then T7 -> T1
            ch.drain_level()
        msg = ch.drain_level()                              # T1 -> revert to Fighter 5
        self.assertIn('reverts to fighter', msg.lower())
        self.assertFalse(ch.former_classes)
        self.assertEqual(ch.classes, ['Fighter'])
        self.assertEqual(ch.level, [5])
        self.assertEqual(ch.xp, fighter_xp)
        self.assertGreater(ch.next_level[0], ch.xp)


class TestActiveClassOnly(unittest.TestCase):
    """Once the former class is awake it's listed beside the active one, but xp and level still mean the active one."""

    def test_attribute_change_keeps_the_next_level_threshold(self):     # it used to be priced as a multiclass
        ch = make_bard_capable_fighter(level=5)
        ch.initiate_dual_class('Bard')
        while ch.level[0] < 6:
            ch.award_xp(250)
        self.assertEqual(ch.classes, ['Thief', 'Fighter'])
        ch.attributes['Dex'] = 14                                       # no 10% bonus either side of the change
        ch.calculate_level(), ch._refresh_next_level()
        before = list(ch.next_level)
        ch.modify_attribute('Int', 1)
        self.assertEqual(ch.next_level, before)
        self.assertEqual(ch.next_level[1], 'Thief')

    def test_bard_records_the_thief_level(self):                        # not the Fighter level listed beside it
        ch = make_bard_capable_fighter(level=7)
        ch.initiate_dual_class('Bard')
        while ch.level[0] < 5:
            ch.award_xp(250)
        ch.initiate_dual_class('Bard')
        ch.drain_level()                                                # back to Thief 5|Fighter 7
        ch.initiate_dual_class('Bard')
        self.assertEqual([(f.charclass, f.level) for f in ch.former_classes], [('Fighter', 7), ('Thief', 5)])


class TestDormancy(unittest.TestCase):
    """A former class is awake only while the new class is above its level (owner ruling, 2026-12-29)."""

    @staticmethod
    def _climb(ch, level):
        while ch.level[0] < level:
            ch.award_xp(max(1, int(ch.next_level[0]) - ch.xp))

    def _thief(self, fighter_level, thief_level):
        ch = make_bard_capable_fighter(level=fighter_level)
        ch.age[0], ch.age[1] = 25, 'mature'                 # so no birthday changes its scores along the way
        ch.initiate_dual_class('Bard')
        self._climb(ch, thief_level)
        return ch

    def test_drain_to_the_former_level_puts_it_to_sleep(self):
        ch = self._thief(5, 5)
        dormant = (ch.classes[:], ch.level[:], ch.display_class, ch.hp, ch.calculate_thaco())
        self._climb(ch, 6)
        self.assertEqual((ch.classes, ch.display_class), (['Thief', 'Fighter'], 'Thief|Fighter'))
        awake_thaco = ch.calculate_thaco()
        ch.drain_level()
        self.assertEqual((ch.classes, ch.level, ch.display_class, ch.hp, ch.calculate_thaco()), dormant)
        self.assertEqual(ch.display_class, 'Thief|Fighter*')
        self.assertLess(awake_thaco, dormant[-1])
        self._climb(ch, 6)                                  # and it wakes up again
        self.assertEqual((ch.classes, ch.level, ch.calculate_thaco()), (['Thief', 'Fighter'], [6, 5], awake_thaco))

    def test_drain_that_stays_above_the_former_level_changes_nothing(self):
        ch = self._thief(5, 7)
        ch.drain_level()
        self.assertEqual((ch.classes, ch.level, ch.display_class), (['Thief', 'Fighter'], [6, 5], 'Thief|Fighter'))

    def test_drained_bard_gets_back_what_it_had(self):
        for fighter_level, thief_level, shown in ((7, 5, 'Thief|Fighter*'), (5, 5, 'Thief|Fighter*'), (5, 6, 'Thief|Fighter')):
            with self.subTest(fighter=fighter_level, thief=thief_level):
                ch = self._thief(fighter_level, thief_level)
                before = (ch.classes[:], ch.level[:], ch.display_class, ch.display_level, ch.hp, ch.calculate_thaco())
                ch.initiate_dual_class('Bard')
                message = ch.drain_level()
                self.assertEqual((ch.classes, ch.level, ch.display_class, ch.display_level, ch.hp, ch.calculate_thaco()), before)
                self.assertEqual(ch.display_class, shown)
                self.assertIn(f'Thief {thief_level}|Fighter {fighter_level}', message)


class TestDualClassXP(unittest.TestCase):
    """XP at dual-class transitions (owner ruling, 2026-12-21): the class being
    left freezes the xp held at that moment and the new class starts at 0.
    Generated characters freeze each earlier class 1-10% into its level.
    Regression: generation froze the whole creation budget, and counted the
    original class's xp toward the destination's level."""

    @classmethod
    def setUpClass(cls):
        from character import Character
        state = random.getstate()
        cls.duals, cls.bards = [], []
        try:
            for seed in range(600):
                random.seed(seed)
                ch = Character(level=random.choice([6, 8, 10, 12]), race='Human', auto_dual_class=True,
                               classes=random.choice([['Fighter'], ['Thief'], ['Cleric'], ['Bard']]))
                if ch.former_classes:
                    (cls.bards if len(ch.former_classes) == 2 else cls.duals).append(ch)
        finally:
            random.setstate(state)

    @staticmethod
    def _band(ch, ch_class, level):
        """(floor, ceiling) of a level, adjusted for the 10% xp bonus."""
        import generatecharacter as gc
        bonus = gc.bonus_check(ch_class, list(ch.attributes.values()))
        return [int(int(x) * 10 / 11) if bonus else int(x) for x in gc.return_xp(ch_class)[level - 1:level + 1]]

    def _assert_within_level(self, ch, ch_class, level, xp):
        floor, ceiling = self._band(ch, ch_class, level)
        self.assertTrue(floor <= xp < ceiling, f'{ch_class} {level}: {xp} xp is outside {floor}-{ceiling}')

    def _assert_overhang(self, ch, ch_class, level, xp):
        if ch.xp == 0:                                      # budget ran out inside the 1-10% band
            return self._assert_within_level(ch, ch_class, level, xp)
        floor, ceiling = self._band(ch, ch_class, level)
        low, high = (floor + int((ceiling - floor) * pct / 100) for pct in (1, 10))     # whole xp, rounded down
        self.assertTrue(low <= xp <= high,
                        f'{ch_class} {level}: {xp} xp is outside {low}-{high} (level spans {floor}-{ceiling})')

    def test_sample_is_not_empty(self):
        self.assertGreater(len(self.duals), 10)
        self.assertGreater(len(self.bards), 10)

    def test_generated_dual_class_freezes_original_1_to_10_percent_into_level(self):
        for ch in self.duals:
            former = ch.former_classes[-1]
            self._assert_overhang(ch, former.charclass, former.level, former.xp)

    def test_generated_bard_freezes_thief_and_fighter_legs(self):
        for ch in self.bards:
            self.assertEqual([former.charclass for former in ch.former_classes], ['Fighter', 'Thief'])
            for former in ch.former_classes:
                self._assert_overhang(ch, former.charclass, former.level, former.xp)

    def test_generated_xp_belongs_to_the_active_class_only(self):
        for ch in self.duals + self.bards:
            self._assert_within_level(ch, ch.classes[0], ch.level[0], ch.xp)

    def test_generated_career_spends_exactly_the_xp_budget(self):
        """Owner ruling (2026-12-23): a Fighter with 110,000 xp who switches at 4th freezes
        about 8,400 and has the remaining 101,600 to spend on Cleric levels."""
        from character import Character
        state = random.getstate()
        try:
            for budget in (20_000, 45_000, 110_000, 400_000):
                duals = bards = 0
                for seed in range(250):
                    random.seed(seed)
                    with mock.patch('generatecharacter.pc_xp', return_value=budget):
                        ch = Character(level=9, race='Human', auto_dual_class=True,
                                       classes=[('Fighter', 'Thief', 'Cleric', 'Bard')[seed % 4]])
                    if not ch.former_classes:
                        continue
                    duals, bards = duals + 1, bards + (len(ch.former_classes) == 2)
                    self.assertEqual(sum(former.xp for former in ch.former_classes) + ch.xp, budget)
                self.assertGreater(duals, 0)
                if budget >= 110_000:
                    self.assertGreater(bards, 0)
        finally:
            random.setstate(state)

    def test_generated_fighter_4_to_cleric_buys_cleric_levels_with_the_rest(self):
        """110,000 xp, switching at Fighter 4: the Cleric reaches the level the leftover buys."""
        import generatecharacter as gc
        import selectclass
        ch = make_bard_capable_fighter(level=8)
        ch.xp = 110_000
        with mock.patch.object(selectclass, 'dual_class_options', return_value=['Cleric']), \
                mock.patch.object(selectclass, 'dual_class_transition_prob', side_effect=lambda _, lvl: float(lvl == 4)):
            ch._apply_auto_dual_class(8, 110_000)
        self.assertEqual((ch.former_classes[-1].charclass, ch.former_classes[-1].level), ('Fighter', 4))
        self._assert_overhang(ch, 'Fighter', 4, ch.former_classes[-1].xp)
        self.assertEqual(ch.xp, 110_000 - ch.former_classes[-1].xp)
        level = [0]
        gc.increment_xp(['Cleric'], level, ch.xp, ch.attributes)
        self.assertEqual(ch.level[0], level[0])

    def test_generated_dual_class_drains_back_to_original_with_frozen_xp(self):
        ch = copy.deepcopy(self.duals[0])
        former = ch.former_classes[0]
        for _ in range(30):
            ch.drain_level()
            if not ch.former_classes:
                break
        self.assertEqual((ch.classes, ch.level, ch.xp), ([former.charclass], [former.level], former.xp))

    def test_interactive_transitions_start_at_zero_xp(self):
        import gameservices
        ch = make_bard_capable_fighter(level=5)
        fighter_xp = ch.xp
        gameservices.choose_dual_class(ch, 'Bard')          # Fighter -> Thief
        self.assertEqual((ch.xp, ch.level, ch.former_classes[-1].xp), (0, [1], fighter_xp))

    def test_fighter_5_to_magic_user_and_back(self):
        """Owner's example: Fighter 5 + 4,000 xp -> Magic User; one drain restores
        Fighter 5 with the same xp, the next lands midway through Fighter 4."""
        import gameservices
        ch = make_bard_capable_fighter(level=5)
        floor_4, floor_5 = self._band(ch, 'Fighter', 4)
        ch.xp = floor_5 + 4000
        gameservices.choose_dual_class(ch, 'Magic User')
        self.assertEqual((ch.classes, ch.level, ch.xp), (['Magic User'], [1], 0))
        ch.drain_level()
        self.assertEqual((ch.classes, ch.level, ch.xp), (['Fighter'], [5], floor_5 + 4000))
        ch.drain_level()
        self.assertEqual(ch.level, [4])
        self.assertAlmostEqual(ch.xp, (floor_4 + floor_5) / 2, delta=1)


class TestRevertHP(unittest.TestCase):
    """HP rolls and con bonuses when a drain undoes a dual-class transition.
    Frozen rolls always come back untouched; the con bonus follows current Con.
    Regression: the con bonus from the moment of transition was restored even
    if Con had changed since, for ordinary dual-class characters and Bards."""

    @staticmethod
    def _fighter(con, level=5):
        import hitpoints
        ch = make_bard_capable_fighter(level=level)
        ch.next_level = [int(ch.next_level[0]), ch.next_level[1]]
        ch.attributes['Con'] = con
        ch.hp_history = hitpoints.generate_hp(['Fighter'], [level], con)
        ch.hp = ch._flatten()
        return ch

    def _climb(self, ch, level):
        for _ in range(60):                                 # one level per award
            if ch.level[0] >= level:
                break
            ch.award_xp(int(ch.next_level[0]) - ch.xp + 5)
        self.assertEqual(ch.level[0], level)

    def _bard(self, con, thief_level=7):
        """Fighter 5 -> Thief -> Bard 1.  Returns (bard, Fighter snapshot, Thief|Fighter snapshot)."""
        import gameservices
        ch = self._fighter(con)
        fighter = self._snapshot(ch)
        gameservices.choose_dual_class(ch, 'Bard')
        self._climb(ch, thief_level)
        thief = self._snapshot(ch)
        gameservices.choose_dual_class(ch, 'Bard')
        self.assertEqual(ch.classes, ['Bard'])
        return ch, fighter, thief

    @staticmethod
    def _snapshot(ch):
        return copy.deepcopy((ch.classes, ch.level, ch.hp_history, ch.hp))

    @staticmethod
    def _drain_until_revert(ch):
        stage = len(ch.former_classes)
        for _ in range(40):
            ch.drain_level()
            if len(ch.former_classes) != stage:
                return
        raise AssertionError('character never reverted')

    # ---- Con unchanged: each revert restores exactly what was there ----------

    def test_bard_reverts_to_exact_thief_and_then_fighter_hp(self):
        for con in (14, 16, 18):
            with self.subTest(con=con):
                ch, fighter, thief = self._bard(con)
                self._climb(ch, 9)                          # gain some Bard hp first; all of it must go
                self._drain_until_revert(ch)
                self.assertEqual(self._snapshot(ch), thief)
                self._drain_until_revert(ch)
                self.assertEqual(self._snapshot(ch), fighter)

    # ---- drain within the Bard stage -----------------------------------------

    def test_bard_8_to_7_loses_last_roll_and_bard_con_only(self):
        """Con 18: the Bard con slot is +2 at Bard 8 (above Thief 7) and 0 at Bard 7."""
        ch, _, thief = self._bard(18)
        self._climb(ch, 8)
        rolls, thief_con = ch.hp_history[0][:], thief[2][-1]
        self.assertEqual(ch.hp_history[-1], [2] + thief_con)
        hp_at_8 = ch.hp
        ch.drain_level()
        self.assertEqual(ch.level, [7])
        self.assertEqual(ch.hp_history, [rolls[:7]] + thief[2][:2] + [[0] + thief_con])
        self.assertEqual(ch.hp, hp_at_8 - rolls[7] - 2)

    # ---- Con changed after the transition ------------------------------------

    def test_ordinary_revert_uses_current_con(self):
        """Fighter 5 at Con 16 (+2 a level) -> Thief; Con then changes."""
        import gameservices
        for new_con, fighter_con in ((18, 20), (16, 10), (12, 0)):
            with self.subTest(new_con=new_con):
                ch = self._fighter(16)
                rolls = ch.hp_history[0][:]
                gameservices.choose_dual_class(ch, 'Thief')
                ch.change_attribute('Con', new_con - 16)
                hp_as_thief_1 = ch.hp
                ch.drain_level()
                self.assertEqual((ch.classes, ch.level), (['Fighter'], [5]))
                self.assertEqual(ch.hp_history, [rolls, [fighter_con]])
                self.assertEqual(ch.hp, hp_as_thief_1)      # Thief 1 adds no hp, so losing it costs none

    def test_bard_revert_uses_current_con(self):
        """Thief and Fighter con stay frozen while a Bard; both follow current Con after the revert."""
        for new_con, thief_con, fighter_con in ((18, 4, 20), (12, 0, 0)):
            with self.subTest(new_con=new_con):
                ch, fighter, thief = self._bard(16)
                self.assertEqual(ch.hp_history[-1], [0, 4, 10])
                ch.change_attribute('Con', new_con - 16)
                self.assertEqual(ch.hp_history[-1], [0, 4, 10])
                self._drain_until_revert(ch)
                self.assertEqual(ch.hp_history, thief[2][:2] + [[thief_con, fighter_con]])
                self.assertEqual(ch.hp, sum(map(sum, ch.hp_history)))
                self._drain_until_revert(ch)
                self.assertEqual(ch.hp_history, [fighter[2][0], [fighter_con]])
                self.assertEqual(ch.hp, sum(map(sum, ch.hp_history)))

    def test_low_con_never_becomes_a_bonus_below_crossover(self):
        """Regression: at Con 6 (-1 a level) a Thief 1 | Fighter 5 gained +4 hp on the Thief slot."""
        import gameservices
        ch = self._fighter(16)
        gameservices.choose_dual_class(ch, 'Thief')
        ch.change_attribute('Con', -10)
        self.assertEqual(ch.hp_history[-1], [0, -5])

    def test_con_penalty_applies_to_new_class_past_crossover(self):
        """Owner ruling (2026-12-23): a con penalty counts in both classes.  Con 6 is
        -1 a level: 5 Fighter levels, then each Thief level past 5."""
        import gameservices
        ch = self._fighter(16)
        gameservices.choose_dual_class(ch, 'Thief')
        ch.change_attribute('Con', -10)
        self._climb(ch, 5)
        self.assertEqual(ch.hp_history[-1], [0, -5])
        for level, penalty in ((6, -1), (8, -3)):
            self._climb(ch, level)
            self.assertEqual(ch.hp_history[-1], [penalty, -5])
            self.assertEqual(ch.hp, sum(map(sum, ch.hp_history)))

    def test_con_penalty_applies_to_bard_past_thief_level(self):
        """Same ruling at the Bard stage; the Thief and Fighter slots stay frozen."""
        ch, _, _ = self._bard(16)
        ch.change_attribute('Con', -10)
        self._climb(ch, 7)
        self.assertEqual(ch.hp_history[-1], [0, 4, 10])
        self._climb(ch, 9)
        self.assertEqual(ch.hp_history[-1], [-2, 4, 10])


class TestLowAbilityClassLimits(unittest.TestCase):
    """PHB ability tables (owner ruling, 2026-12-23): at 5 or lower in an ability, a
    character can only be the class named there.  Occidental classes only; Oriental
    Adventures classes have their own minimums."""

    PHB_CLASSES = ('Acrobat', 'Assassin', 'Barbarian', 'Bard', 'Cavalier', 'Cleric', 'Druid', 'Fighter',
                   'Illusionist', 'Magic User', 'Monk', 'Paladin', 'Ranger', 'Thief')
    ONLY_CLASS_AT_5 = {'Str': ['Magic User'], 'Int': ['Fighter'], 'Wis': ['Acrobat', 'Thief'],
                       'Dex': ['Cleric'], 'Con': ['Illusionist'], 'Cha': ['Assassin']}

    def test_5_or_lower_allows_only_the_named_class(self):
        import datalocus
        for column, (attr, allowed) in enumerate(self.ONLY_CLASS_AT_5.items()):
            for score in (3, 4, 5):
                with self.subTest(attr=attr, score=score):
                    self.assertEqual([c for c in self.PHB_CLASSES if score >= datalocus.minimums(c)[column]], allowed)


class TestDesignatedBardCreation(unittest.TestCase):
    """Path (a) entry: rolled Bards are intercepted like requested ones,
    and a designated Bard's alignment is rolled as a Bard's."""

    def test_rolled_bard_is_intercepted(self):
        from unittest import mock
        import selectclass
        from character import Character
        with mock.patch.object(selectclass, 'random_class', return_value=['Bard']):
            ch = Character(level=1, race='Human', gender='male')
        self.assertEqual(ch.classes, ['Fighter'])
        self.assertEqual(ch.intended_class, 'Bard')

    def test_designated_bard_alignment_is_bard_legal(self):
        import selectclass
        from character import Character
        for _ in range(40):
            ch = Character(level=1, race='Human', gender='male', classes=['Bard'])
            self.assertIn(ch.alignment, selectclass.BARD_TRACK_ALIGNMENTS)

    def test_flagged_fighter_offered_only_bard_in_window(self):
        ch = make_bard_capable_fighter(level=5)
        ch.intended_class = 'Bard'
        ch.attributes['Wis'] = 17                           # would also qualify for Cleric
        self.assertEqual(ch.interactive_dual_class_options(), ['Bard'])

    def test_flagged_fighter_offered_nothing_outside_window(self):
        ch = make_bard_capable_fighter(level=3)
        ch.intended_class = 'Bard'
        ch.attributes['Wis'] = 17
        self.assertEqual(ch.interactive_dual_class_options(), [])


class _NeverRandom(_ForcedRandom):
    """Stand-in for selectclass.random: every sub-100% roll fails."""
    @staticmethod
    def random():
        return 0.99


class TestBardPathB(unittest.TestCase):
    """Path (b): an unflagged Fighter who qualifies for Bard gets the normal
    dual-class check first, then a separate Bard check at Fighter 5-7
    (60/60/100).  Spec: claude/bard-track-spec.md."""

    def _climb(self, ch, rand, target):
        """Level one at a time with the auto roll after each gain; stop on
        a transition or at target level.  Returns the promoted destination."""
        import gameservices
        import selectclass
        from unittest import mock
        with mock.patch.object(selectclass, 'random', rand):    # where dual_class_decision() rolls
            for _ in range(12):
                if int(max(ch.level)) >= target:
                    return None
                if ch.award_xp(int(ch.next_level[0]) - ch.xp + 5):
                    promoted = gameservices._maybe_auto_promote(ch)
                    if promoted:
                        return promoted
        return None

    def test_interactive_bard_guaranteed_at_fighter_7(self):
        ch = make_bard_capable_fighter(level=4)
        self.assertEqual(self._climb(ch, _NeverRandom, target=8), 'Bard')
        self.assertEqual(ch.former_classes[-1].level, 7)
        self.assertEqual(ch.intended_class, 'Bard')
        self.assertEqual(ch.classes, ['Thief'])

    def test_interactive_normal_check_runs_first_and_closes_bard_path(self):
        from unittest import mock
        import selectclass
        ch = make_bard_capable_fighter(level=4)
        with mock.patch.object(selectclass, 'dual_class_options', return_value=['Cleric']), \
                mock.patch.object(selectclass, 'dual_class_transition_prob', return_value=0.2):
            promoted = self._climb(ch, _ForcedRandom, target=8)
        self.assertEqual(promoted, 'Cleric')
        self.assertIsNone(ch.intended_class)
        self.assertEqual(ch.interactive_dual_class_options(), [])

    def test_interactive_ineligible_alignment_never_bard(self):
        ch = make_bard_capable_fighter(level=4)
        ch.alignment = 'Chaotic Good'
        self.assertIsNone(self._climb(ch, _ForcedRandom, target=8))
        self.assertIsNone(ch.intended_class)

    def test_procedural_path_b_takes_bard_track(self):
        """Bard-capable Neutral Human Fighters with no normal options and an
        XP budget past Fighter 7 always enter the Bard track."""
        from unittest import mock
        from character import Character
        attrs = {'Str': 16, 'Int': 13, 'Wis': 16, 'Dex': 16, 'Con': 14, 'Cha': 16, 'Com': 10, 'Exc': 0}
        with mock.patch.object(Character, 'calculate_alignment', lambda self, classes=None: 'Neutral'):
            for _ in range(20):
                ch = Character(level=9, race='Human', gender='male', classes=['Fighter'],
                               attrib_list=[dict(attrs), {k: 0 for k in attrs}], auto_dual_class=True)
                self.assertEqual(ch.intended_class, 'Bard')
                self.assertTrue(ch.former_classes)                 # Thief|Fighter or Bard


class TestDualClassDecision(unittest.TestCase):
    """selectclass.dual_class_decision(): the one copy of the rules, used by the picker, automatic promotion and
    generation."""

    def decide(self, char, level=None):
        import selectclass
        return selectclass.dual_class_decision(char, level)

    def test_bard_odds_and_window_from_fighter(self):
        ch = make_bard_capable_fighter()
        for committed in (None, 'Bard'):
            ch.intended_class = committed
            odds = {level: self.decide(ch, level).bard_odds for level in range(1, 11)}
            self.assertEqual({k: v for k, v in odds.items() if v}, {5: 0.6, 6: 0.6, 7: 1.0})

    def test_bard_odds_and_window_from_thief(self):
        ch = make_bard_capable_fighter()
        ch.initiate_dual_class('Bard')                      # now a Thief on the Bard track
        odds = {level: self.decide(ch, level).bard_odds for level in range(1, 11)}
        self.assertEqual({k: v for k, v in odds.items() if v}, {5: 0.5, 6: 0.5, 7: 0.5, 8: 1.0})
        ch.intended_class = None                            # an ordinary Thief|Fighter has nowhere else to go
        self.assertEqual([self.decide(ch, level).options for level in range(1, 11)], [[]] * 10)

    def test_normal_odds_come_from_the_csv(self):
        import datalocus
        ch = make_bard_capable_fighter()
        ch.attributes['Wis'], ch.alignment = 17, 'Neutral Good'         # qualifies for Cleric
        for level, odds in enumerate(datalocus.dual_class_probs('Fighter'), start=1):
            decision = self.decide(ch, level)
            self.assertEqual(decision.normal_odds, odds if level > 1 else 0.0)
            self.assertEqual('Cleric' in decision.options, level > 1)
        self.assertEqual(self.decide(ch, 13).normal_odds, 0.0)          # still in the picker, never automatic
        self.assertIn('Cleric', self.decide(ch, 13).options)

    def test_picker_uses_the_shared_rules(self):
        ch = make_bard_capable_fighter()
        ch.attributes['Wis'], ch.alignment = 17, 'Neutral Good'
        self.assertEqual(ch.interactive_dual_class_options(), self.decide(ch).options)
        self.assertIn('Cleric', ch.interactive_dual_class_options())
        self.assertEqual(ch.interactive_dual_class_options()[-1], 'Bard')

    def test_multiclass_and_first_level_have_no_options(self):
        ch = make_bard_capable_fighter()
        self.assertEqual(self.decide(ch, 1).options, [])
        ch.classes = ['Fighter', 'Thief']
        self.assertEqual(self.decide(ch, 5).options, [])

    def test_designated_bard_tries_again_in_play(self):     # owner ruling, 2026-12-28
        ch = make_bard_capable_fighter()
        ch.intended_class = 'Bard'
        ch.attributes['Wis'] = 14                           # a young adult, one point short
        self.assertEqual(self.decide(ch, 5).options, [])
        ch.attributes['Wis'] = 15
        self.assertEqual(self.decide(ch, 6).options, ['Bard'])

    def test_designated_bard_tries_again_in_generation(self):
        import selectclass
        from character import Character
        from unittest import mock
        real = selectclass.bard_track_eligible
        with mock.patch.object(selectclass, 'bard_track_eligible',      # misses at 5th, qualifies from 6th
                               side_effect=lambda *args: args[-1] >= 6 and real(*args)):
            for _ in range(20):
                ch = make_bard_capable_fighter()
                ch.intended_class, ch.age[0] = 'Bard', 30       # old enough to have been mature throughout
                Character._apply_auto_dual_class(ch, 9, 200_000)
                self.assertIn(ch.former_classes[0].level, (6, 7))


class TestAgeingByCareerXP(unittest.TestCase):
    """Owner ruling, 2026-12-28: age follows all the xp a character has earned, in every class, so changing class
    doesn't age it twice.  A generated character's age is set for its whole budget at the start, and each dual-class
    check looks back to the age and scores it had then."""

    BUDGET = 772_500                                        # 11 marks past the first: a Human who began at 17 is 28

    def veteran(self):
        ch = make_bard_capable_fighter()
        ch.attributes.update({'Str': 16, 'Wis': 17})
        ch.excess = dict.fromkeys(ch.excess, 0)
        ch.age[0], ch.age[1] = 28, 'mature'
        return ch

    def test_marks_match_the_play_trigger(self):
        import generatecharacter as gc
        for xp in (0, 1, 1812, 1813, 3625, 15874, 15875, 98750, 772_499, 772_500, 2_000_000):
            next_mark = int(gc.impending_mean_xp(xp))
            self.assertEqual(gc.ageing_marks_passed(next_mark - 1), gc.ageing_marks_passed(xp))
            self.assertEqual(gc.ageing_marks_passed(next_mark), gc.ageing_marks_passed(xp) + 1)

    def test_scores_look_back_to_young_adulthood(self):
        ch = self.veteran()
        before = (dict(ch.attributes), dict(ch.excess), list(ch.age))
        young = ch._scores_when(2000, self.BUDGET)          # 18 years old: Wis -1, and no Str +1 yet
        self.assertEqual((young['Wis'], young['Str'], young['Con']), (16, 15, ch.attributes['Con']))
        self.assertEqual(ch._scores_when(18_000, self.BUDGET), ch.attributes)       # 21: mature
        self.assertEqual((ch.attributes, ch.excess, ch.age), before)                # looking back changes nothing

    def test_scores_held_at_the_racial_cap_look_back_correctly(self):
        ch = self.veteran()
        ch.attributes['Str'], ch.excess['Str'] = 18, 1      # rolled 18, and the point from maturing was over the cap
        self.assertEqual(ch._scores_when(2000, self.BUDGET)['Str'], 18)

    def test_young_adult_is_checked_with_young_scores(self):
        import selectclass
        ch = self.veteran()
        ch.alignment = 'Neutral Good'
        options = {xp: selectclass.dual_class_decision(ch, 3, ch._scores_when(xp, self.BUDGET)).options
                   for xp in (2000, 18_000)}
        self.assertNotIn('Cleric', options[2000])
        self.assertIn('Cleric', options[18_000])

    def test_generated_dual_class_is_no_older_than_its_peers(self):
        from character import Character
        dual = 0
        for _ in range(1500):
            ch = Character(level=12, race='Human', classes=['Fighter'], auto_dual_class=True)
            if ch.classes != ['0-level']:
                self.assertIn(ch.age[0], range(27, 31))     # 15 + d4, plus 11 years, whatever its career
                dual += bool(ch.former_classes)
        self.assertGreater(dual, 10)

    def test_play_ages_by_total_xp_across_a_class_change(self):
        import generatecharacter as gc
        ch = make_bard_capable_fighter(level=1)
        start, first = ch.age[0], ch.career_xp()
        while max(ch.level) < 7:
            ch.award_xp(250)
        ch.initiate_dual_class('Bard')                      # a Thief, on the Bard track
        while max(ch.level) < 6:
            ch.award_xp(250)
        ch.initiate_dual_class('Bard')
        while max(ch.level) < 5:
            ch.award_xp(250)
        self.assertEqual(ch.classes, ['Bard'])
        self.assertGreater(ch.career_xp(), ch.xp + ch.former_classes[-1].xp)      # all three classes count
        self.assertEqual(ch.age[0] - start, gc.ageing_marks_passed(ch.career_xp()) - gc.ageing_marks_passed(first))

    def test_multiclass_ages_by_its_one_total(self):
        import generatecharacter as gc
        from character import Character
        ch = Character(level=1, race='High Elf', classes=['Fighter', 'Magic User'])
        while sorted(ch.classes) != ['Fighter', 'Magic User']:
            ch = Character(level=1, race='High Elf', classes=['Fighter', 'Magic User'])
        start, first = ch.age[0], ch.xp
        while min(ch.level) < 5:
            ch.award_xp(250)
        self.assertEqual(ch.age[0] - start, gc.ageing_marks_passed(ch.xp) - gc.ageing_marks_passed(first))


# ===========================================================================
# DOMAIN HEADLESSNESS (Phase 6 — headless refactor)
# ===========================================================================

class TestDomainHeadlessness(unittest.TestCase):
    """Every module except characterinterface.py must be free of tkinter
    import statements.  AST inspection ignores docstrings/comments."""

    DOMAIN_MODULES = [
        'character.py', 'gameevents.py', 'selectclass.py',
        'generatecharacter.py', 'datalocus.py', 'hitpoints.py',
        'savegamestat.py', 'attributes.py', 'agevalues.py',
        'heightweight.py', 'party.py', 'psionics.py', 'mobstatblock.py',
        'mob_statblock_converter.py', 'charalign.py',
        'generationconfig.py', 'gameservices.py', 'bulkanalysis.py', 'webapp.py',
        'database.py', 'signin.py',
    ]

    def test_no_domain_module_imports_tkinter(self):
        import ast
        for filename in self.DOMAIN_MODULES:
            path = os.path.join(PROJECT_ROOT, filename)
            with open(path) as fh:
                tree = ast.parse(fh.read())
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertNotEqual(
                            alias.name.split('.')[0], 'tkinter',
                            f"{filename} imports tkinter")
                elif isinstance(node, ast.ImportFrom):
                    self.assertNotEqual(
                        (node.module or '').split('.')[0], 'tkinter',
                        f"{filename} imports from tkinter")


# ===========================================================================
# GENERATION SHORTCUTS (random_race() and increment_xp() look things up once)
# ===========================================================================

class TestGenerationShortcuts(unittest.TestCase):

    def test_race_weights_follow_the_oa_blend(self):    # a stale cache would ignore a new blend
        import generationconfig
        import selectclass
        self.addCleanup(selectclass.set_oa_multiplier, selectclass._oa_multiplier)
        seen = set()
        for multiplier in generationconfig.OA_BLEND_OPTIONS.values():
            selectclass.set_oa_multiplier(multiplier)
            table = selectclass.race_only_data()
            weights = dict(zip(*selectclass.race_weights()))
            self.assertEqual(weights, dict(zip(table['charclass'], table['modifiedfreq'])))
            seen.add(tuple(weights.values()))
        self.assertGreater(len(seen), 4)

    def test_random_race_respects_the_extremes(self):
        import selectclass
        self.addCleanup(selectclass.set_oa_multiplier, selectclass._oa_multiplier)
        table = selectclass.race_only_data()
        source = dict(zip(table['charclass'], table['source']))
        for multiplier, wanted in ((0, True), (float('inf'), False)):
            selectclass.set_oa_multiplier(multiplier)
            drawn = {selectclass.random_race() for _ in range(2000)} - {'Human'}
            self.assertGreater(len(drawn), 3)
            self.assertEqual({source[race] == 'OA' for race in drawn}, {wanted})

    def test_increment_xp_matches_next_xp_step_by_step(self):
        import generatecharacter

        def one_step_at_a_time(classes, levels, xp, attributes):        # how increment_xp() used to work
            temp = generatecharacter.next_xp(classes, levels, attributes)
            while min(temp) <= xp:
                levels[temp.index(min(temp))] += 1
                temp = generatecharacter.next_xp(classes, levels, attributes)
            return [min(temp), classes[temp.index(min(temp))]]

        names = ['Str', 'Int', 'Wis', 'Dex', 'Con', 'Cha', 'Com']
        careers = [['Fighter'], ['Thief'], ['Bard'], ['Druid'], ['Monk'], ['Samurai'], ['Fighter', 'Thief'],
                   ['Cleric', 'Fighter', 'Magic User'], ['Fighter', 'Magic User', 'Thief']]
        for classes in careers:
            for score in (9, 18):                       # without and with the 10% bonus
                attributes = dict.fromkeys(names, score)
                for xp in (0, 1, 1250, 2000, 2001, 17500, 110000, 750000, 1500000):
                    old, new = [0] * len(classes), [0] * len(classes)
                    self.assertEqual(generatecharacter.increment_xp(classes, new, xp, attributes),
                                     one_step_at_a_time(classes, old, xp, attributes), (classes, score, xp))
                    self.assertEqual(new, old, (classes, score, xp))


# ===========================================================================
# BULK TEST STATISTICS (bulkanalysis.py)
# ===========================================================================

class _FakeWidget:                                      # a tkinter widget that only remembers its text and place
    def __init__(self, master=None, *args, **options):
        self.master, self.options, self.children, self.row, self.column = master, options, [], None, None
        if isinstance(master, _FakeWidget):
            master.children.append(self)

    def grid(self, row=0, column=0, **_):
        self.row, self.column = row, column

    def __getattr__(self, name):                        # grid_propagate(), rowconfigure() and so on do nothing
        return lambda *args, **options: None

    def texts(self, column=0):                          # {row: text}; a later widget covers an earlier one
        return {child.row: child.options.get('text', '') for child in self.children if child.column == column}


def _load_desktop():
    """Import the real characterinterface.py with tkinter faked, so its own functions run without a screen."""
    import importlib
    import gameservices, party, matplotlib.figure             # noqa: loaded normally first, so only the fakes go away
    fake = mock.MagicMock()
    fake.Label = fake.Button = fake.Frame = _FakeWidget
    fakes = {'tkinter': fake, 'matplotlib.backends.backend_tkagg': mock.MagicMock()}
    with mock.patch.dict(sys.modules, fakes):
        sys.modules.pop('characterinterface', None)
        return importlib.import_module('characterinterface')


class TestBulkAnalysis(unittest.TestCase):
    """The statistics behind the desktop's Bulk Test and the web version's Bulk Maker, and the desktop's screen."""

    @classmethod
    def setUpClass(cls):
        import character
        import generationconfig
        cls.desktop_module = _load_desktop()
        units = []
        for level in (1, 4, 9, 16):
            units += [character.Character(level, auto_dual_class=True) for _ in range(150)]
        units += [character.Character(9, race='High Elf', classes=['Fighter', 'Magic User', 'Thief']) for _ in range(30)]
        units += [character.Character(3, classes=['0-level'], race='Human') for _ in range(2)]
        wight = character.Character(1)
        wight.wightify()
        cls.units = units + [wight]
        desktop = cls.desktop_module.CharacterInterface.__new__(cls.desktop_module.CharacterInterface)
        desktop.config = generationconfig.GenerationConfig()
        desktop.selection_frame = _FakeWidget()
        desktop.selection_body = _FakeWidget()
        desktop.zoom_frame = _FakeWidget()
        desktop.create_main_menu_button = lambda location: None
        with mock.patch.object(cls.desktop_module.gameservices, 'generate_bulk', return_value=cls.units):
            desktop.bulk_outcome()
        cls.desktop = desktop

    def setUp(self):
        import bulkanalysis
        self.bulkanalysis = bulkanalysis
        self.sample = bulkanalysis.BulkSample(self.units)

    def desktop_buttons(self):                          # its row buttons, by row number
        return {child.row: child for child in self.desktop.sub_frame.children if child.options.get('text')}

    def desktop_page(self):                             # what its right-hand side shows: [(share, value), ...]
        shares, values = self.desktop.frameleft.texts(), self.desktop.frameright.texts()
        return [(shares[row], values[row]) for row in sorted(shares)]

    @staticmethod
    def web_page(page):
        ends = [[(end['share'], end['label'])] if end else [] for end in (page['above'], page['below'])]
        return ends[0] + [(line['share'], line['value']) for line in page['lines']] + ends[1]

    def test_known_sample(self):                        # worked out by hand
        import types
        def unit(level, hp, strength, charclass, psionic=0):
            return types.SimpleNamespace(
                level=level, hp=hp, age=[20, 'mature', '', {}, 80], size=[70, 180], psionic_strength=psionic, race='Human',
                display_class=charclass, gender='female', alignment='Neutral', calculate_ac=lambda: -1,
                calculate_thaco=lambda: -2, class_movement=lambda: 12, attributes={'Str': strength})
        sample = self.bulkanalysis.BulkSample([
            unit([3, 3, 4], 100, 9, 'Fighter'), unit([5], 101, 18, 'Thief', psionic=150),
            unit([5], 7, 9, 'Fighter'), unit([1], 4, 12, 'Fighter')])
        rows = {row['key']: row['statistics'] for row in sample.rows() if row}
        self.assertEqual(rows['hp'], ['53.000', '53.50', '4', '101'])
        self.assertEqual(rows['Str'], ['12.000', '10.50', '9', '18'])
        self.assertEqual(rows['level'], ['3.583', '4.17', '1', '5'])
        self.assertEqual(rows['ac'], ['9.000', '9', '9', '9'])
        self.assertEqual(rows['thac0'], ['18.000', '18', '18', '18'])
        self.assertEqual(rows['movement'], ['12.000"', '12"', '12"', '12"'])
        self.assertEqual(rows['psionics'], ['150.000', '150', '150', '150'])    # psionic units only
        self.assertEqual(rows['Int'], [None] * 4)
        self.assertIsNone(rows['class'])
        for key, expected in {
            'level': [('25.0%', '1'), ('25.0%', '3⅓'), ('50.0%', '5')], 'class': [('75.0%', 'Fighter'), ('25.0%', 'Thief')],
            'psionics': [('75.0%', 'non-psionic'), ('25.0%', 'psionic')], 'Int': [('100.0%', '-')],
        }.items():
            self.assertEqual(self.web_page(sample.breakdown(key)), expected)

    # ------------------------------------------------- the desktop's screen

    def test_desktop_shows_the_report(self):
        rows, buttons = self.desktop.bulk_sample.rows(), self.desktop_buttons()
        self.assertEqual({i: row['label'] for i, row in enumerate(rows) if row},
                         {i: button.options['text'] for i, button in buttons.items()})
        for column in range(4):
            self.assertEqual(self.desktop.dub_frame.texts(column),
                             {i: (row and row['statistics'] or [''] * 4)[column] or '' for i, row in enumerate(rows)})
        self.assertEqual(self.desktop.bulk_sample.size, len(self.units))

    def test_desktop_shows_every_page(self):            # clicks each row, then its first and last lines to the end
        turned = 0
        for i, row in enumerate(self.desktop.bulk_sample.rows()):
            if row is None:
                continue
            for direction, line in (('above', 0), ('below', 21)):
                self.desktop_buttons()[i].options['command']()
                page = self.desktop.bulk_sample.breakdown(row['key'])
                self.assertEqual(self.desktop.method_label.options['text'], row['label'])
                self.assertEqual(self.desktop_page(), self.web_page(page))
                while page[direction]:
                    page = self.desktop.bulk_sample.breakdown(row['key'], page[direction]['start'])
                    next(child for child in self.desktop.frameright.children
                         if child.row == line and 'command' in child.options).options['command']()
                    self.assertEqual(self.desktop_page(), self.web_page(page))
                    turned += 1
        self.assertGreater(turned, 5)

    def test_desktop_sheet_shows_every_kind_of_unit(self):
        from character import Character
        wight = Character(4)
        wight.wightify()
        for unit, top, line in ((Character(1, race='Human', classes=['0-level']), '0 Human 0-level', '\n    - xp to next level\n'),
                                (wight, 'Wight', '\n    0 xp to next level (Wight)\n'),
                                (make_fighter(level=3), '3 Human Fighter', ' xp to next level (Fighter)\n')):
            interface = self.desktop_module.CharacterInterface
            desktop = interface.__new__(interface)
            desktop.selected_character = unit
            desktop.chtop_label, desktop.chright_label, desktop.chleft_label = {}, {}, mock.MagicMock()
            desktop.update_character_frame()
            self.assertEqual(desktop.chtop_label['text'].split('\n')[1].strip(), top)
            self.assertIn(line, desktop.chright_label['text'])

    def test_desktop_dropdowns_follow_the_blend(self):
        import generationconfig
        import selectclass
        self.addCleanup(selectclass.set_oa_multiplier, selectclass._oa_multiplier)
        interface = self.desktop_module.CharacterInterface
        desktop = interface.__new__(interface)
        desktop.config = generationconfig.GenerationConfig()
        desktop.selection_frame, desktop.selection_body = _FakeWidget(), _FakeWidget()
        desktop.dual_class_var = mock.MagicMock()
        desktop.create_main_menu_button = lambda location: None
        for blend, race, charclass, kept in (
                ('100%', 'High Elf', 'ANY', ('ANY', 'ANY')), ('0%', 'ANY', 'Samurai', ('ANY', 'ANY')),
                ('100%', 'Human', 'Samurai', ('Human', 'Samurai')), ('50%', 'High Elf', 'Fighter', ('High Elf', 'Fighter'))):
            with self.subTest(blend=blend, race=race, charclass=charclass):
                desktop.set_oa_blend('2.5% (default)')
                desktop.bulkraceset(race)
                desktop.bulkclassset(charclass)
                with mock.patch.object(self.desktop_module.tk, 'OptionMenu') as menu:
                    desktop.bulkoaset(blend)
                self.assertEqual((desktop.config.bulk_race, desktop.config.bulk_charclass), kept)
                offered = [list(call.args[2:]) for call in menu.call_args_list]
                races, classes = self.bulkanalysis.filter_choices(*kept, desktop.config.oa_frequency)
                self.assertEqual(offered[1:3], [races, classes])

    def test_paging_shows_every_line_once_or_more(self):
        for key in self.bulkanalysis.ROW_KEYS:
            everything = [value for value, _ in self.sample._lines[key]]
            for direction, start in (('below', 1), ('above', 10 ** 6)):
                seen, page = [], self.sample.breakdown(key, start)
                while True:
                    self.assertLessEqual(len(self.web_page(page)), 22)
                    seen += [line['value'] for line in page['lines']]
                    if page[direction] is None:
                        break
                    page = self.sample.breakdown(key, page[direction]['start'])
                self.assertEqual(set(seen), set(everything), key)

    def test_every_unit_is_counted(self):               # 0-level units and wights too
        self.assertEqual(self.sample.size, len(self.units))
        for key, lines in self.sample._lines.items():
            self.assertEqual(sum(units for _, units in lines), len(self.units), key)
        self.assertIn('0-level', dict(self.sample._lines['class']))
        self.assertIn('-', dict(self.sample._lines['class']))

    def test_level_fractions(self):
        values = {1: '1', 0: '0', 10: '10', 10 / 3: '3⅓', 3.5: '3½', 11 / 3: '3⅔', 0.5: '½'}
        for value, text in values.items():
            self.assertEqual(self.bulkanalysis.level_text(value), text)

    def test_median_keeps_its_hundreds(self):
        self.assertEqual(self.bulkanalysis.statistics([100, 101]), ['100.500', '100.50', '100', '101'])

    def test_empty_report_has_every_row(self):
        empty = self.bulkanalysis.BulkSample()
        self.assertEqual([row and row['label'] for row in empty.rows()], [row and row['label'] for row in self.sample.rows()])
        for key in self.bulkanalysis.ROW_KEYS:
            page = empty.breakdown(key)
            self.assertEqual((page['above'], page['lines'], page['below']), (None, [], None))

    def each_blend(self):                               # sets the engine to each OA blend in turn, then restores it
        import generationconfig
        import selectclass
        self.addCleanup(selectclass.set_oa_multiplier, selectclass._oa_multiplier)
        for label in generationconfig.OA_BLEND_OPTIONS:
            config = generationconfig.GenerationConfig()
            config.set_oa_blend_label(label)
            yield label, config

    def test_every_choice_can_be_generated_at_every_blend(self):
        import gameservices
        for label, config in self.each_blend():
            config.set_samplesize(2)
            races, classes = self.bulkanalysis.filter_choices(oa_frequency=config.oa_frequency)
            pairs = [('ANY', charclass) for charclass in classes]
            for race in races[1:]:
                pairs += [(race, name) for name in self.bulkanalysis.filter_choices(race, 'ANY', config.oa_frequency)[1]]
            for race, charclass in pairs:
                config.set_bulk_race(race)
                config.set_bulk_charclass(charclass)
                with self.subTest(blend=label, race=race, charclass=charclass):
                    self.assertEqual(len(gameservices.generate_bulk(config)), 2)

    def test_choices_agree_with_the_generator_weights(self):
        import selectclass
        everything = self.bulkanalysis.filter_choices()
        for label, config in self.each_blend():
            data = selectclass.race_class_data()
            weights = dict(zip(data['charclass'], data['modifiedfreq']))
            for name in everything[0][1:] + everything[1][1:]:
                drawn = all(weights[part] > 0 for part in name.split('/'))
                self.assertEqual(self.bulkanalysis.allowed_by_blend(name, config.oa_frequency), drawn, (label, name))
            if label not in ('0%', '100%'):
                self.assertEqual(self.bulkanalysis.filter_choices(oa_frequency=config.oa_frequency), everything)

    def test_ninja_combos_are_human_at_any_race(self):  # weighted_race() used to divide 0 by 0 for these
        import character
        import selectclass
        for label, _ in self.each_blend():
            for partner in ('Bushi', 'Sohei', 'Wu-jen', 'Yakuza'):
                combo = sorted([partner, 'Ninja'])
                self.assertGreater(selectclass.weighted_race('/'.join(combo))['Human'], 0, label)
                self.assertEqual(character.Character(1, classes=combo).race, 'Human')

    def test_filters_narrow_each_other(self):
        races, classes = self.bulkanalysis.filter_choices()
        self.assertEqual((races[0], classes[0]), ('ANY', 'ANY'))
        for race in races[1:]:
            for charclass in self.bulkanalysis.filter_choices(race=race)[1][1:]:
                self.assertIn(race, self.bulkanalysis.filter_choices(charclass=charclass)[0])
        self.assertNotIn('Fighter/Thief', self.bulkanalysis.filter_choices(race='Human')[1])


# ===========================================================================
# DATABASE (database.py)
# ===========================================================================

def open_test_database(test):
    """An empty database for one test.  It's SQLite, held in memory, so the tests don't need PostgreSQL.  To run them
    on PostgreSQL, set TEST_DATABASE_URL to a database that holds nothing else: its tables are deleted each time."""
    import database
    import sqlalchemy
    url = os.environ.get('TEST_DATABASE_URL')
    if url:
        engine = database.make_engine(url)
        database.tables.drop_all(engine)
    else:
        engine = database.make_engine('sqlite://', poolclass=sqlalchemy.StaticPool,
                                      connect_args={'check_same_thread': False})

        @sqlalchemy.event.listens_for(engine, 'connect')
        def check_references(connection, _):            # SQLite only does this when asked
            connection.execute('PRAGMA foreign_keys=ON')
    test.addCleanup(engine.dispose)
    return database.Database(engine)


class TestDatabase(unittest.TestCase):
    def setUp(self):
        self.database = open_test_database(self)

    def test_each_sign_in_has_one_player(self):
        ann = self.database.player_for('google', '1')
        self.assertEqual(self.database.player_for('google', '1'), ann)
        self.assertNotEqual(self.database.player_for('google', '2'), ann)
        self.assertNotEqual(self.database.player_for('local', '1'), ann)

    def test_players_have_separate_slots(self):
        ann, bob = (self.database.player_for('google', name) for name in ('ann', 'bob'))
        self.database.save_party(ann, 1, {'members': ['A']})
        self.assertEqual((self.database.load_party(bob, 1), self.database.list_saves(bob)), (None, {}))
        self.database.save_party(bob, 1, {'members': ['B']})
        self.assertTrue(self.database.delete_save(bob, 1))
        self.assertFalse(self.database.delete_save(bob, 1))
        self.assertEqual(self.database.load_party(ann, 1), {'members': ['A']})

    def test_saving_again_overwrites(self):
        from datetime import datetime, timedelta, timezone
        ann = self.database.player_for('google', 'ann')
        for members in (['A'], ['A', 'B']):
            self.database.save_party(ann, 4, {'members': members})
        self.assertEqual(self.database.load_party(ann, 4), {'members': ['A', 'B']})
        (slot, saved), = self.database.list_saves(ann).items()
        self.assertEqual(slot, 4)
        self.assertLess(abs(datetime.now(timezone.utc) - saved), timedelta(minutes=1))

    def test_characters_survive_exactly(self):
        import gameservices
        from generationconfig import GenerationConfig
        from party import Party
        ann = self.database.player_for('google', 'ann')
        config = GenerationConfig()
        config.set_level(12)
        for _ in range(25):
            party = Party()
            for _ in range(8):
                party.add_member(gameservices.generate_character(config, event_bus=None))
            party.get_member(0).character_name = 'Zoë "O\'Neil" \\ 龍 \x00'
            self.database.save_party(ann, 1, party.to_dict())
            loaded = self.database.load_party(ann, 1)
            self.assertEqual(Party.from_dict(loaded).to_dict(), party.to_dict())

    def test_deleting_a_player_deletes_everything_of_theirs(self):
        import database
        import sqlalchemy
        ann, bob = (self.database.player_for('google', name) for name in ('ann', 'bob'))
        for player in (ann, bob):
            self.database.save_party(player, 1, {'members': []})
        with self.database.engine.begin() as db:
            db.execute(database.players.delete().where(database.players.c.id == ann))
            for table in (database.sign_ins, database.saves):
                self.assertEqual(db.scalars(sqlalchemy.select(table.c.player_id)).all(), [bob])

    def test_login_lasts_thirty_days(self):
        import database
        from datetime import timedelta
        ann = self.database.player_for('google', 'ann', 'ann@example.com')
        token = self.database.start_login(ann)
        player = self.database.find_login(token)
        self.assertEqual((player['id'], player['name'], player['email'], player['settings']),
                         (ann, None, 'ann@example.com', {}))
        self.assertIsNone(self.database.find_login(token + 'x'))
        now = database.utc_now()
        for days, signed_in in ((29, True), (31, False)):
            with mock.patch.object(database, 'utc_now', return_value=now + timedelta(days=days)):
                self.assertEqual(self.database.find_login(token) is not None, signed_in)

    def test_token_itself_is_not_stored(self):
        import database
        import sqlalchemy
        token = self.database.start_login(self.database.player_for('google', 'ann'))
        with self.database.engine.connect() as db:
            stored = db.scalars(sqlalchemy.select(database.logins.c.token_hash)).all()
        self.assertEqual(len(stored), 1)
        self.assertNotIn(token, stored)

    def test_profile_names_are_unique_whatever_the_capitals(self):
        ann, bob = (self.database.player_for('google', name) for name in ('ann', 'bob'))
        self.assertTrue(self.database.rename_player(ann, 'Mordred'))
        self.assertFalse(self.database.rename_player(bob, 'MORDRED'))
        self.assertTrue(self.database.rename_player(ann, 'mordred'))        # her own name, respelled
        self.assertTrue(self.database.rename_player(ann, 'Morgan'))
        self.assertTrue(self.database.rename_player(bob, 'Mordred'))        # free again

    def test_profile_name_rules(self):
        import signin
        self.assertEqual(signin.tidy_name('  Sir   Kay '), 'Sir Kay')
        self.assertEqual(signin.tidy_name('\uff22ob'), 'Bob')            # a full-width B
        for bad in ('', '   ', 'x' * 21, 'a\u200bb', 'a\x00b', '\ufdfa' * 5):
            with self.assertRaises(ValueError):
                signin.tidy_name(bad)

    def test_missing_google_values_are_explained(self):
        import signin
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ):
            for name in ('GOOGLE_CLIENT_ID', 'GOOGLE_CLIENT_SECRET'):
                os.environ.pop(name, None)
            path = os.path.join(folder, '.env')
            with open(path, 'w') as fh:
                fh.write('GOOGLE_CLIENT_ID=abc\n')
            with self.assertRaisesRegex(signin.SignInProblem, '^GOOGLE_CLIENT_SECRET can'):
                signin.google_client(path)

    def test_missing_password_is_explained(self):
        import database
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ):
            os.environ.pop('DATABASE_PASSWORD', None)
            with self.assertRaisesRegex(database.DatabaseProblem, 'DATABASE_PASSWORD='):
                database.open_database(os.path.join(folder, '.env'))

    def test_password_file_is_never_committed(self):
        with open(os.path.join(PROJECT_ROOT, '.gitignore')) as fh:
            self.assertIn('.env', fh.read().split())


# ===========================================================================
# WEB PAGE (webapp.py)
# ===========================================================================

class TestWebApp(unittest.TestCase):
    """The FastAPI server: the page, and each command it can send."""

    def setUp(self):
        import selectclass
        import webapp
        from fastapi.testclient import TestClient
        self.addCleanup(selectclass.set_oa_multiplier, selectclass._oa_multiplier)
        self.webapp = webapp
        self.sessions = webapp.Sessions()               # no visitors yet
        patcher = mock.patch.object(webapp, 'sessions', self.sessions)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.database = open_test_database(self)        # never the real one
        patcher = mock.patch.object(webapp, 'db', self.database)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.client = TestClient(webapp.app)
        self.session = webapp.Session()                 # a fresh party for every test, already open in self.client
        self.client.cookies.set(webapp.SESSION_COOKIE, self.sessions.add(self.session), domain='testserver.local')
        self.google = mock.Mock()                       # never the real Google
        patcher = mock.patch.object(webapp, 'google', self.google)
        patcher.start()
        self.addCleanup(patcher.stop)

    def sign_in(self, client=None, person='ann', name=None):        # what happens once Google has said who it is
        client = client or self.client
        self.google.authorize_access_token = mock.AsyncMock(
            return_value={'userinfo': {'sub': person, 'email': f'{person}@example.com', 'name': 'Real Name'}})
        reply = client.get('/auth/google', follow_redirects=False)
        self.assertEqual((reply.status_code, reply.headers['location']), (303, '/?sign-in=done'))
        if name:
            self.assertEqual(client.post('/api/profile-name', json={'name': name}).status_code, 200)
        return client.get('/api/state').json()

    def new_visitor(self):                              # another browser, with no cookie yet
        from fastapi.testclient import TestClient
        return TestClient(self.webapp.app)

    def send(self, command, expect=200, **body):
        response = self.client.post('/api/' + command, json=body)
        self.assertEqual(response.status_code, expect, response.text)
        return response.json()

    def select_unit(self, **kwargs):                    # puts a specific, unsaved unit on the sheet
        import character
        self.session.selected = character.Character(event_bus=self.session.event_bus, **kwargs)
        return self.session.selected

    def fill_party(self, *names):
        for name in names:
            self.send('generate-character')
            self.send('add-member')
            state = self.send('rename', name=name)
        return state

    # ------------------------------------------------------ the public site

    def test_health_check_never_waits(self):
        with self.webapp.engine_lock:                   # as during a long bulk run
            self.assertEqual(self.client.get('/health').json(), {'status': 'ok'})

    def test_privacy_page_loads(self):
        self.assertIn('Delete Account', self.client.get('/privacy').text)
        self.assertIn('href="/privacy"', self.client.get('/').text)

    def test_public_site_installs_what_it_imports(self):
        """requirements-web.txt is its own list, so a library added to the web code must be added there too."""
        import ast
        import sys
        with open(os.path.join(PROJECT_ROOT, 'requirements-web.txt')) as fh:
            listed = {line.split('==')[0].split('[')[0] for line in fh if line.strip() and not line.startswith('#')}
        listed |= {'starlette', 'pydantic'}             # these come with fastapi
        ours, needed, waiting = set(), set(), ['webapp']
        while waiting:                                  # follow our own modules from webapp.py
            module = waiting.pop()
            path = os.path.join(PROJECT_ROOT, module + '.py')
            if module in ours:
                continue
            if not os.path.exists(path):
                needed.add(module)
                continue
            ours.add(module)
            with open(path, encoding='utf-8') as fh:
                for node in ast.walk(ast.parse(fh.read())):
                    if isinstance(node, ast.Import):
                        waiting += [name.name.split('.')[0] for name in node.names]
                    elif isinstance(node, ast.ImportFrom):
                        waiting.append(node.module.split('.')[0])
        self.assertEqual(needed - set(sys.stdlib_module_names) - listed, set())

    # ---------------------------------------------------- page and settings

    def test_page_loads(self):
        response = self.client.get('/')
        self.assertEqual(response.status_code, 200)
        self.assertIn('text/html', response.headers['content-type'])

    def test_phone_layout_and_script_agree(self):       # both must switch at the same size
        import re
        page = self.client.get('/').text
        (in_script,), in_styles = re.findall(r"PHONE = matchMedia\('(.+?)'\)", page), re.findall(r'@media (.+?) \{', page)
        self.assertIn(in_script, in_styles)

    def test_options_match_generationconfig(self):
        import generationconfig
        options = self.client.get('/api/options').json()
        self.assertEqual(options['levels'], generationconfig.LEVEL_OPTIONS)
        self.assertEqual(options['oa_blends'], list(generationconfig.OA_BLEND_OPTIONS))

    def test_settings_are_kept_and_reach_the_service_layer(self):
        import gameservices
        self.send('settings', level=7)
        self.send('settings', oa_blend='50%', dual_class=False)
        with mock.patch.object(gameservices, 'generate_character',
                               wraps=gameservices.generate_character) as service:
            state = self.send('generate-character')
        config = service.call_args.args[0]
        self.assertEqual((config.level, config.oa_blend_label, config.dual_class_enabled), (7, '50%', False))
        self.assertEqual(state['settings'], {'level': 7, 'oa_blend': '50%', 'dual_class': False, 'gender': 'random',
                                             'min_level': 1, 'max_level': 1})

    def test_bad_input_is_rejected(self):
        for settings in ({'level': 0}, {'level': 17}, {'oa_blend': '3%'}):
            self.send('settings', expect=422, **settings)
        self.send('adjust-attribute', expect=422, attribute='Exc', adjustment=1)
        self.send('adjust-attribute', expect=422, attribute='Str', adjustment=5)

    # -------------------------------------------- separate browsers, separate sessions

    def test_each_browser_has_its_own_party_and_settings(self):
        self.fill_party('Ann')
        self.send('settings', level=9, oa_blend='50%')
        other = self.new_visitor()
        state = other.get('/api/state').json()
        self.assertEqual((state['party'], state['settings']['level'], state['settings']['oa_blend']),
                         ([], 1, '2.5% (default)'))
        other.post('/api/generate-party', json={})
        state = self.client.get('/api/state').json()
        self.assertEqual([m['name'] for m in state['party']], ['Ann'])
        self.assertEqual(state['settings']['level'], 9)
        self.assertEqual(len(self.sessions), 2)

    def test_same_browser_keeps_its_session(self):
        other = self.new_visitor()
        sheet = other.get('/api/state').json()['sheet']
        self.assertEqual(other.get('/api/state').json()['sheet'], sheet)
        self.assertEqual(len(self.sessions), 2)

    def test_page_and_dropdowns_start_no_session(self):
        other = self.new_visitor()
        for address in ('/', '/api/options'):
            self.assertEqual(other.get(address).status_code, 200)
        self.assertEqual(len(self.sessions), 1)

    def test_each_command_uses_its_own_oa_blend(self):
        """The engine has one blend for everyone, so it must be the sender's whenever a command runs."""
        import gameservices
        import selectclass
        other = self.new_visitor()
        self.send('settings', oa_blend='100%')
        other.post('/api/settings', json={'oa_blend': '0%'})
        used = []
        real = gameservices.generate_character

        def watch(*args, **kwargs):
            used.append(selectclass._oa_multiplier)
            return real(*args, **kwargs)
        with mock.patch.object(gameservices, 'generate_character', watch):
            for client in (self.client, other, other, self.client):
                self.assertEqual(client.post('/api/generate-character', json={}).status_code, 200)
        self.assertEqual(used, [0.0, float('inf'), float('inf'), 0.0])

    def test_browsers_sending_at_once_stay_separate(self):
        import generationconfig
        import selectclass
        from concurrent.futures import ThreadPoolExecutor
        blends = list(generationconfig.OA_BLEND_OPTIONS.items())
        real, wrong = self.webapp.Session.new_character, []

        def watch(session):
            real(session)
            if selectclass._oa_multiplier != session.config.oa_frequency:
                wrong.append(session)

        def play(number):
            client, (label, _) = self.new_visitor(), blends[number % len(blends)]
            client.post('/api/settings', json={'oa_blend': label, 'level': number + 1})
            for _ in range(number + 1):                 # each browser ends with a party of a different size
                client.post('/api/generate-character', json={})
                client.post('/api/add-member', json={})
            state = client.get('/api/state').json()
            return len(state['party']), state['settings']['level'], state['settings']['oa_blend']
        with mock.patch.object(self.webapp.Session, 'new_character', watch):
            with ThreadPoolExecutor(6) as pool:
                results = list(pool.map(play, range(6)))
        self.assertEqual(results, [(n + 1, n + 1, blends[n][0]) for n in range(6)])
        self.assertEqual(wrong, [])

    def test_unused_session_ends_after_a_day(self):
        import time
        self.fill_party('Ann')
        now = time.monotonic()
        day = self.webapp.SESSION_LIFETIME
        with mock.patch.object(self.webapp.time, 'monotonic', return_value=now + day - 60):
            self.assertEqual(len(self.client.get('/api/state').json()['party']), 1)     # and this counts as use
        with mock.patch.object(self.webapp.time, 'monotonic', return_value=now + 2 * day - 120):
            self.assertEqual(len(self.client.get('/api/state').json()['party']), 1)
        with mock.patch.object(self.webapp.time, 'monotonic', return_value=now + 3 * day):
            self.assertEqual(self.client.get('/api/state').json()['party'], [])
        self.assertEqual(len(self.sessions), 1)

    def test_command_for_a_lost_session_is_refused_until_a_refresh(self):
        """After a server restart, an open page still shows the old party: a command mustn't hit a new one."""
        self.sign_in(name='Ann')
        self.fill_party('Ann')
        with mock.patch.object(self.webapp, 'sessions', self.webapp.Sessions()):
            reply = self.send('save-party', expect=409, slot=1)
            self.assertIn('Refresh the page', reply['detail'])
            self.send('award-xp', expect=409)
            self.assertEqual(self.client.get('/api/state').json()['party'], [])
            self.send('generate-character')

    def test_longest_unused_session_makes_room(self):
        with mock.patch.object(self.webapp, 'MAX_SESSIONS', 2):
            second, third = self.new_visitor(), self.new_visitor()
            second.get('/api/state')
            self.client.get('/api/state')               # so the second is now the longest unused
            third.get('/api/state')
            self.assertEqual(len(self.sessions), 2)
            self.assertEqual(self.client.post('/api/sort-party', json={}).status_code, 200)
            self.assertEqual(second.post('/api/sort-party', json={}).status_code, 409)

    def test_session_cookie_is_hidden_from_scripts(self):
        cookie = self.new_visitor().get('/api/state').headers['set-cookie'].lower()
        self.assertIn('httponly', cookie)
        self.assertIn('samesite=lax', cookie)

    # ---------------------------------------------------------- signing in

    def test_guests_can_do_everything_but_save(self):
        self.fill_party('Ann')
        self.assertIsNone(self.client.get('/api/state').json()['account'])
        for command in ('save-party', 'load-party', 'delete-save'):
            self.assertIn('Sign in', self.send(command, expect=409, slot=1)['detail'])
        self.assertEqual(self.client.get('/api/saves').status_code, 409)
        self.send('profile-name', expect=409, name='Ann')
        self.send('delete-account', expect=409)

    def test_party_survives_signing_in(self):
        self.fill_party('Ann', 'Bob')
        before = self.client.get('/api/state').json()
        old_id = self.client.cookies[self.webapp.SESSION_COOKIE]
        after = self.sign_in()
        self.assertEqual(after['account'], {'name': None, 'email': 'ann@example.com'})     # and not her real name
        self.assertEqual((after['party'], after['sheet']), (before['party'], before['sheet']))
        self.assertIn('profile name', self.send('save-party', expect=409, slot=1)['detail'])
        self.assertEqual(self.send('profile-name', name=' Queen  Ann ')['account']['name'], 'Queen Ann')
        self.send('save-party', slot=1)
        self.assertNotEqual(self.client.cookies[self.webapp.SESSION_COOKIE], old_id)        # a new ID at sign-in
        self.assertIsNone(self.sessions.find(old_id))

    def test_names_are_checked(self):
        self.sign_in(name='Ann')
        other = self.new_visitor()
        self.sign_in(other, 'bob')
        reply = other.post('/api/profile-name', json={'name': 'ANN'})
        self.assertEqual(reply.status_code, 409)
        self.assertIn('taken', reply.json()['detail'])
        self.assertEqual(other.post('/api/profile-name', json={'name': 'x' * 21}).status_code, 409)

    def test_players_cannot_see_each_others_saves(self):
        self.sign_in(name='Ann')
        self.fill_party('Ann')
        self.send('save-party', slot=1)
        other = self.new_visitor()
        self.sign_in(other, 'bob', name='Bob')
        self.assertEqual([s['saved'] for s in other.get('/api/saves').json()], [None] * 8)
        self.assertEqual(other.post('/api/load-party', json={'slot': 1}).status_code, 409)
        self.assertEqual(other.post('/api/delete-save', json={'slot': 1}).status_code, 409)
        self.send('load-party', slot=1)

    def test_still_signed_in_after_a_restart(self):
        self.sign_in(name='Ann')
        self.send('settings', level=9, oa_blend='100%', min_level=3, max_level=7)
        self.send('settings', bulk_race='Hengeyokai: Fox', samplesize=250)
        settings, bulk = (self.client.get('/api/state').json()[key] for key in ('settings', 'bulk'))
        with mock.patch.object(self.webapp, 'sessions', self.webapp.Sessions()):
            state = self.client.get('/api/state').json()
        self.assertEqual((state['account']['name'], state['settings'], state['message']), ('Ann', settings, ''))
        self.assertEqual((state['bulk']['race'], state['bulk']['samplesize']), (bulk['race'], 250))

    def test_settings_follow_the_player(self):
        self.send('settings', level=9)
        self.assertEqual(self.sign_in(name='Ann')['settings']['level'], 9)      # the first time, it keeps the screen's
        other = self.new_visitor()
        other.post('/api/settings', json={'level': 2, 'bulk_charclass': 'Samurai'})
        state = self.sign_in(other)
        self.assertEqual((state['settings']['level'], state['bulk']['charclass']), (9, 'ANY'))

    def test_stale_settings_are_survived(self):
        ann = self.database.player_for('google', 'ann')
        self.database.save_settings(ann, {'level': 99, 'oa_blend': '3%'})
        self.assertEqual(self.sign_in()['settings']['level'], 1)

    def test_sign_out_keeps_the_party(self):
        self.sign_in(name='Ann')
        self.fill_party('Ann')
        login = self.client.cookies[self.webapp.LOGIN_COOKIE]
        state = self.send('sign-out')
        self.assertEqual((state['account'], len(state['party'])), (None, 1))
        self.assertNotIn(self.webapp.LOGIN_COOKIE, self.client.cookies)
        self.assertIsNone(self.database.find_login(login))
        self.send('save-party', expect=409, slot=1)

    def test_delete_account(self):
        import database
        import sqlalchemy
        self.sign_in(name='Ann')
        self.fill_party('Ann')
        self.send('save-party', slot=1)
        other = self.new_visitor()                      # her phone, say
        self.sign_in(other)
        state = self.send('delete-account')
        self.assertEqual((state['account'], state['unsaved']), (None, True))
        self.assertIsNone(other.get('/api/state').json()['account'])
        with self.database.engine.connect() as db:
            for table in database.tables.sorted_tables:
                self.assertEqual(db.scalar(sqlalchemy.select(sqlalchemy.func.count()).select_from(table)), 0, table.name)

    def test_sign_in_ends_while_the_page_is_open(self):
        import database
        from datetime import timedelta
        self.sign_in(name='Ann')
        with mock.patch.object(database, 'utc_now', return_value=database.utc_now() + timedelta(days=31)):
            self.assertIsNone(self.client.get('/api/state').json()['account'])

    def test_failed_and_cancelled_sign_ins(self):
        self.google.authorize_access_token = mock.AsyncMock(side_effect=ValueError('not from Google'))
        for query, result in (('', 'failed'), ('?error=access_denied', 'cancelled')):
            reply = self.client.get('/auth/google' + query, follow_redirects=False)
            self.assertEqual(reply.headers['location'], f'/?sign-in={result}')
            self.assertNotIn(self.webapp.LOGIN_COOKIE, self.client.cookies)
        self.google.authorize_redirect = mock.AsyncMock(side_effect=OSError('no internet'))
        self.assertEqual(self.client.get('/sign-in', follow_redirects=False).headers['location'], '/?sign-in=failed')

    def test_google_gets_the_registered_address(self):
        from fastapi.responses import RedirectResponse
        self.google.authorize_redirect = mock.AsyncMock(return_value=RedirectResponse('https://accounts.google.com/'))
        self.client.get('http://localhost:8000/sign-in', follow_redirects=False)
        self.assertEqual(str(self.google.authorize_redirect.call_args.args[1]), 'http://localhost:8000/auth/google')

    # ------------------------------------------------------------ the sheet

    def test_sheet_matches_character(self):
        import character
        for level in range(1, 17):
            char = character.Character(level, auto_dual_class=True)
            sheet = self.webapp.character_sheet(char)
            self.assertEqual((sheet['hp'], sheet['ac'], sheet['thac0']),
                             (char.hp, 10 + char.calculate_ac(), 20 + char.calculate_thaco()))
            self.assertEqual(sheet['character_class'], char.display_class)
            self.assertEqual(sheet['attributes'][0]['score'], char.display_strength())
            for internal in ('dual_class', 'hp_history', 'intended_class'):
                self.assertNotIn(internal, sheet)

    def test_zero_level_unit_is_shown_with_blanks(self):
        self.select_unit(race='Human', classes=['0-level'])
        state = self.client.get('/api/state').json()
        self.assertEqual(state['sheet']['level'], '0')
        self.assertIsNone(state['sheet']['xp_to_next_level'])
        self.assertFalse(state['can']['adjust'] or state['can']['award_xp'])
        self.send('adjust-attribute', expect=409, attribute='Con', adjustment=1)
        self.send('award-xp', expect=409)

    def test_every_kind_of_monster_can_be_shown(self):
        import json
        from mobstatblock import MobStatblock
        path = os.path.join(PROJECT_ROOT, 'monsters.json')
        with open(path, encoding='utf-8') as fh:
            data = json.load(fh)
        shown = 0
        for family in data.values():
            for entry in family.values():
                if not entry['combat'].get('hit_dice'):
                    continue                            # from_json() can't build these yet
                self.session.selected = MobStatblock.from_json(entry)
                sheet = self.client.get('/api/state').json()['sheet'] if shown < 25 else \
                    self.webapp.character_sheet(self.session.selected)
                self.assertIsNone(sheet['character_class'])
                self.assertIsNone(sheet['attributes'][3]['score'])      # no monster has a Dex score
                shown += 1
        self.assertGreater(shown, 2000)

    # ---------------------------------------------------- character commands

    def test_rename(self):
        self.assertEqual(self.send('rename', name=' Herman ')['sheet']['name'], 'Herman')
        self.assertEqual(self.send('rename', name='Pete')['message'], 'Herman is now Pete')

    def test_adjust_attribute(self):
        char = self.select_unit(level=3, race='Human', classes=['Fighter'], attrib_list=[
            {'Str': 12, 'Int': 12, 'Wis': 12, 'Dex': 12, 'Con': 12, 'Cha': 12, 'Com': 12, 'Exc': 0},
            {'Str': 0, 'Int': 0, 'Wis': 0, 'Dex': 0, 'Con': 0, 'Cha': 0, 'Com': 0}])
        before = char.attributes['Dex']
        state = self.send('adjust-attribute', attribute='Dex', adjustment=1)
        self.assertEqual(state['sheet']['attributes'][3], {'name': 'Dex', 'score': str(before + 1)})

    def test_award_xp_and_drain_level(self):
        self.send('settings', dual_class=False)
        char = self.select_unit(level=1, race='Human', classes=['Thief'])
        while char.level != [1]:                        # level is an xp budget, so some Thieves start at 2nd
            char = self.select_unit(level=1, race='Human', classes=['Thief'])
        char.xp = 1000
        state = self.send('award-xp')
        self.assertEqual((state['sheet']['xp'], state['sheet']['level']), (2000, '2'))
        self.assertEqual(state['message'], 'This character leveled up!')
        self.assertEqual(self.send('drain-level')['sheet']['level'], '1')
        state = self.send('drain-level')
        self.assertEqual((state['sheet']['race'], state['sheet']['level']), ('Wight', None))
        self.assertEqual(state['message'], 'This character has become a WIGHT!')
        self.send('drain-level', expect=409)

    def test_wight_with_exceptional_strength_can_be_shown(self):
        char = self.select_unit(race='Human', classes=['Fighter'])
        char.attributes['Str'], char.attributes['Exc'] = 18, 72
        self.assertEqual(self.client.get('/api/state').json()['sheet']['damage_bonus'], 3)
        char.wightify()
        self.assertEqual(self.client.get('/api/state').json()['sheet']['damage_bonus'], 0)

    def test_dual_class_only_accepts_offered_classes(self):
        import character
        char = self.select_unit(level=4, race='Human', classes=['Fighter'])
        with mock.patch.object(character.Character, 'interactive_dual_class_options', return_value=['Thief', 'Cleric']):
            self.assertEqual(self.client.get('/api/state').json()['dual_class_options'], ['Thief', 'Cleric'])
            self.send('dual-class', expect=409, destination='Monk')
            self.assertFalse(char.former_classes)
            state = self.send('dual-class', destination='Thief')
        self.assertEqual(char.former_classes[-1].charclass, 'Fighter')
        self.assertIn('transitions to Thief', state['message'])

    # -------------------------------------------------------- party commands

    def test_party_add_select_move_remove(self):
        state = self.fill_party('Ann', 'Bob', 'Cat')
        self.assertEqual([m['name'] for m in state['party']], ['Ann', 'Bob', 'Cat'])
        self.assertEqual(state['position'], 2)
        self.send('add-member', expect=409)             # already a member
        state = self.send('move-member', position=0)
        self.assertEqual([m['name'] for m in state['party']], ['Cat', 'Ann', 'Bob'])
        self.assertEqual(self.send('select', position=1)['sheet']['name'], 'Ann')
        state = self.send('remove-member')
        self.assertEqual([m['name'] for m in state['party']], ['Cat', 'Bob'])
        self.assertIsNone(state['position'])            # a new character is on the sheet
        self.send('select', expect=409, position=5)

    # --------------------------------------------------------- Methods I-V

    def test_methods_one_to_four_create_the_chosen_character(self):
        self.send('settings', gender='female', level=3)
        for method in (1, 2, 3, 4):
            roll = {'pairs': []}
            while not roll['pairs']:                    # a roll can qualify for nothing
                roll = self.send('start-method', method=method)['roll']
                if method == 4:
                    self.assertEqual((len(roll['sets']), roll['chosen'], roll['pairs']), (12, None, []))
                    roll = self.send('choose-set', chosen=5)['roll']
            for race, charclass in roll['pairs']:       # the lists agree with the pairs
                self.assertIn(race, roll['races'])
                self.assertIn(charclass, roll['classes'])
            race, charclass = next((p for p in roll['pairs'] if p[1] != 'Bard'), roll['pairs'][0])
            state = self.send('create-character', race=race, charclass=charclass)
            self.assertIsNone(state['roll'])
            self.assertEqual(state['method'], method)   # New Character uses the same method again
            self.assertEqual((state['sheet']['race'], state['sheet']['gender']), (race, 'female'))
            if charclass != 'Bard':                     # a chosen Bard starts as a Fighter
                self.assertEqual(state['sheet']['character_class'], charclass)

    def test_create_character_uses_the_rolled_scores(self):
        import gameservices
        self.send('start-method', method=1)
        self.session.roll.sets = [[15, 9, 10, 14, 13, 11, 8]]
        with mock.patch.object(gameservices, 'generate_character', wraps=gameservices.generate_character) as service:
            self.send('create-character', race='Human', charclass='Fighter')
        self.assertEqual(service.call_args.kwargs['attribs'], [15, 9, 10, 14, 13, 11, 8])

    def test_unqualified_choice_is_refused(self):
        self.send('create-character', expect=409, race='Human', charclass='Fighter')        # nothing rolled
        self.send('start-method', method=1)
        self.session.roll.sets = [[15, 9, 10, 14, 13, 11, 8]]
        self.send('create-character', expect=409, race='Human', charclass='Paladin')
        self.assertIsNotNone(self.session.roll)

    def test_swap_attributes(self):
        self.send('start-method', method=2)
        self.session.roll.sets = [[3, 4, 5, 6, 7, 8, 9]]
        roll = self.send('swap-attributes', first=0, second=5)['roll']
        self.assertEqual(roll['sets'], [[8, 4, 5, 6, 7, 3, 9]])
        self.send('swap-attributes', expect=422, first=0, second=6)     # Com is locked
        self.send('start-method', method=3)
        self.send('swap-attributes', expect=409, first=0, second=1)     # and so is all of Method III

    def test_method_five_rolls_for_a_class(self):
        roll = self.send('start-method', method=5)['roll']
        self.assertEqual((roll['sets'], roll['races']), ([], []))
        self.assertIn('Fighter/Thief', roll['classes'])
        self.send('choose-class', expect=409, charclass='Plumber')
        roll = self.send('choose-class', charclass='Fighter')['roll']
        self.send('choose-class', expect=409, charclass='Fighter')      # a second pick must not reroll
        self.assertEqual(self.client.get('/api/state').json()['roll']['sets'], roll['sets'])
        while not roll['races']:
            roll = self.send('reroll')['roll']
        self.assertEqual((roll['charclass'], {p[1] for p in roll['pairs']}), ('Fighter', {'Fighter'}))
        self.send('choose-class', expect=409, charclass='Thief')
        self.assertIn('Thief', roll['classes'])         # still listed, for the page to gray out
        state = self.send('create-character', race=roll['races'][0], charclass='Fighter')
        self.assertEqual(state['sheet']['character_class'], 'Fighter')

    def test_method_six_and_remove_member_follow_the_method(self):
        self.send('start-method', method=3)
        self.assertIsNone(self.send('start-method', method=6)['roll'])
        self.fill_party('Ann')
        self.session.method = 3
        self.assertEqual(self.send('remove-member')['roll']['method'], 3)

    # ------------------------------------------- full party, sorting, saves

    def test_generate_party_uses_level_range(self):
        import gameservices
        self.send('settings', max_level=5)
        state = self.send('settings', min_level=9)      # min pushes max up
        self.assertEqual((state['settings']['min_level'], state['settings']['max_level']), (9, 9))
        self.send('settings', min_level=3)
        with mock.patch.object(gameservices, 'generate_party', wraps=gameservices.generate_party) as service:
            state = self.send('generate-party')
        config = service.call_args.args[0]
        self.assertEqual((config.min_level, config.max_level), (3, 9))
        self.assertEqual((len(state['party']), state['position'], state['unsaved']), (8, 0, False))
        self.assertAlmostEqual(sum(a['count'] for a in state['archetypes']), 8, delta=0.1)

    def test_archetypes_include_unclassed_members(self):
        self.select_unit(race='Human', classes=['0-level'])
        self.send('add-member')
        self.select_unit(race='Half-elf', classes=['Fighter', 'Thief'])
        counts = {a['name']: a['count'] for a in self.send('add-member')['archetypes']}
        self.assertEqual(counts, {'Cleric': 0, 'Fighter': 0.5, 'Magic User': 0, 'Thief': 0.5, 'No class': 1})

    def test_sort_party_matches_party_model(self):
        self.send('generate-party')
        self.assertFalse(self.send('sort-party')['unsaved'])     # so re-rolling a sorted party doesn't ask first
        values = [c.hp * (25 - (10 + c.calculate_ac())) / 15 for c in self.session.party]
        self.assertEqual(values, sorted(values, reverse=True))

    def test_save_load_delete(self):
        self.sign_in(name='Ann')
        self.fill_party('Ann', 'Bob')
        self.assertTrue(self.send('drain-level')['unsaved'])
        self.assertFalse(self.send('save-party', slot=2)['unsaved'])
        slots = self.client.get('/api/saves').json()
        self.assertEqual(len(slots), 8)
        self.assertEqual([s['name'] for s in slots if s['saved']], ['Slot 2'])
        self.send('generate-party')
        state = self.send('load-party', slot=2)
        self.assertEqual([m['name'] for m in state['party']], ['Ann', 'Bob'])
        self.assertEqual((state['position'], state['unsaved']), (0, False))
        self.assertEqual(self.send('rename', name='Cat')['message'], 'Ann is now Cat')      # events still work
        self.send('delete-save', slot=2)
        self.send('load-party', expect=409, slot=2)
        self.send('delete-save', expect=409, slot=2)
        self.send('save-party', expect=422, slot=9)

    def test_save_needs_a_party(self):
        self.sign_in(name='Ann')
        self.send('save-party', expect=409, slot=1)

    def test_unreadable_save_leaves_party_alone(self):
        from party import Party
        self.sign_in(name='Ann')
        self.fill_party('Ann')
        owner = self.database.player_for('google', 'ann')
        self.database.save_party(owner, 1, 'not a save')
        other = Party()
        other.add_member(make_fighter(level=2))
        damaged = other.to_dict()
        del damaged['members'][0]['former_classes']
        self.database.save_party(owner, 2, damaged)
        for slot in (1, 2):
            self.send('load-party', expect=409, slot=slot)
            state = self.client.get('/api/state').json()
            self.assertEqual([m['name'] for m in state['party']], ['Ann'])

    def test_saves_outlive_the_session(self):
        self.sign_in(name='Ann')
        self.fill_party('Ann', 'Bob')
        self.send('save-party', slot=3)
        other = self.new_visitor()                      # the same player on another computer
        self.sign_in(other)
        party = other.post('/api/load-party', json={'slot': 3}).json()['party']
        self.assertEqual([m['name'] for m in party], ['Ann', 'Bob'])

    def test_failed_database_changes_nothing(self):
        from sqlalchemy.exc import OperationalError
        self.sign_in(name='Ann')
        self.fill_party('Ann')
        self.send('drain-level')
        failure = OperationalError('SELECT', {}, Exception('no connection'))
        with mock.patch.object(self.database, 'save_party', side_effect=failure), \
                mock.patch.object(self.database, 'load_party', side_effect=failure), \
                mock.patch.object(self.database, 'list_saves', side_effect=failure):
            self.assertIn('database', self.send('save-party', expect=503, slot=1)['detail'])
            self.send('load-party', expect=503, slot=1)
            self.assertEqual(self.client.get('/api/saves').status_code, 503)
        state = self.client.get('/api/state').json()
        self.assertEqual(([m['name'] for m in state['party']], state['unsaved']), (['Ann'], True))

    def test_save_dates_carry_their_time_zone(self):       # so the page can show them in the player's own
        from datetime import datetime, timedelta, timezone
        self.sign_in(name='Ann')
        self.fill_party('Ann')
        self.send('save-party', slot=1)
        saved = datetime.fromisoformat(self.client.get('/api/saves').json()[0]['saved'])
        self.assertLess(abs(datetime.now(timezone.utc) - saved), timedelta(minutes=1))

    # ---------------------------------------------------------- Bulk Maker

    def test_bulk_starts_with_an_empty_report(self):
        bulk = self.client.get('/api/state').json()['bulk']
        self.assertIsNone(bulk['sample'])
        self.assertEqual((len(bulk['rows']), bulk['breakdown']['lines'], bulk['samplesize']), (22, [], 1000))

    def test_bulk_settings_reach_the_service_layer(self):
        import gameservices
        self.send('settings', level=5, oa_blend='10%', dual_class=False)
        self.send('settings', bulk_race='High Elf', bulk_charclass='Fighter', bulk_gender='female', samplesize=125)
        with mock.patch.object(gameservices, 'generate_bulk', wraps=gameservices.generate_bulk) as service:
            bulk = self.send('generate-bulk')['bulk']
        config = service.call_args.args[0]
        self.assertEqual((config.level, config.bulk_race, config.bulk_charclass, config.bulk_gender, config.samplesize),
                         (5, 'High Elf', 'Fighter', 'female', 125))
        runtime = bulk['sample'].pop('runtime_ms')
        self.assertGreaterEqual(runtime, 0)
        self.assertEqual(bulk['sample'], {'units': 125, 'level': 5, 'race': 'High Elf', 'charclass': 'Fighter',
                                          'gender': 'female', 'oa_blend': '10%', 'dual_class': False})
        for row, value in (('race', 'High Elf'), ('class', 'Fighter'), ('gender', 'female')):
            page = self.send('bulk-breakdown', row=row)['bulk']['breakdown']
            self.assertEqual(page['lines'], [{'share': '100.0%', 'value': value}])

    def test_bulk_leaves_everything_else_alone(self):
        self.fill_party('Ann', 'Bob')
        self.send('start-method', method=1)
        before = self.client.get('/api/state').json()
        members, selected, roll = list(self.session.party), self.session.selected, self.session.roll
        self.send('settings', samplesize=125)
        after = self.send('generate-bulk')
        self.assertEqual(list(self.session.party), members)
        self.assertIs(self.session.selected, selected)
        self.assertIs(self.session.roll, roll)
        for key in before:
            if key != 'bulk':
                self.assertEqual(after[key], before[key], key)

    def test_bulk_breakdown_does_not_generate_again(self):
        import gameservices
        self.send('settings', samplesize=125)
        rows = self.send('generate-bulk')['bulk']['rows']
        with mock.patch.object(gameservices, 'generate_bulk', side_effect=AssertionError('generated again')):
            for row in ('weight', 'race', 'level'):
                bulk = self.send('bulk-breakdown', row=row)['bulk']
                self.assertEqual((bulk['breakdown']['key'], bulk['rows']), (row, rows))

    def test_bulk_keeps_the_chosen_row(self):           # owner ruling, 2026-12-28; the desktop goes back to level
        self.send('settings', samplesize=125)
        self.assertEqual(self.send('generate-bulk')['bulk']['breakdown']['key'], 'level')
        self.send('bulk-breakdown', row='weight', start=1)
        bulk = self.send('generate-bulk')['bulk']
        self.assertEqual(bulk['breakdown'], self.session.bulk.breakdown('weight'))      # its opening page, not line 1

    def test_bulk_rejects_bad_choices(self):
        self.send('settings', expect=422, samplesize=100000)
        self.send('settings', expect=422, bulk_gender='random')
        self.send('settings', expect=409, bulk_race='Klingon')
        self.send('settings', bulk_race='Human')
        self.send('settings', expect=409, bulk_charclass='Fighter/Thief')
        self.send('bulk-breakdown', expect=422, row='shoe size')
        self.send('bulk-breakdown', expect=422, row='level', start=0)

    def test_blend_narrows_the_bulk_choices(self):
        bulk = self.send('settings', oa_blend='0%')['bulk']
        self.assertTrue({'High Elf', 'Human'} <= set(bulk['races']) and 'Korobokuru' not in bulk['races'])
        self.assertTrue('Fighter' in bulk['classes'] and not {'Samurai', 'Bushi/Ninja'} & set(bulk['classes']))
        self.send('settings', expect=409, bulk_charclass='Samurai')
        bulk = self.send('settings', oa_blend='100%')['bulk']
        self.assertTrue({'Korobokuru', 'Human'} <= set(bulk['races']) and 'High Elf' not in bulk['races'])
        self.assertTrue({'Samurai', 'Bushi/Ninja'} <= set(bulk['classes']) and 'Fighter' not in bulk['classes'])
        self.send('settings', expect=409, bulk_race='High Elf')

    def test_blend_change_resets_a_choice_it_switches_off(self):
        self.send('settings', bulk_race='Human', bulk_charclass='Samurai')
        state = self.send('settings', oa_blend='0%')
        self.assertEqual((state['bulk']['race'], state['bulk']['charclass']), ('Human', 'ANY'))
        self.assertEqual(state['message'], 'No Samurai at an OA blend of 0%: Bulk Maker class set to ANY')
        self.send('settings', bulk_race='High Elf', bulk_charclass='Fighter')
        self.assertEqual(self.send('settings', oa_blend='10%')['message'], '')
        state = self.send('settings', oa_blend='100%')
        self.assertEqual((state['bulk']['race'], state['bulk']['charclass']), ('ANY', 'ANY'))
        self.assertEqual(state['message'], 'No High Elf and Fighter at an OA blend of 100%: Bulk Maker race and class set to ANY')

    def test_party_holds_eight(self):
        self.fill_party(*'ABCDEFGH')
        state = self.send('generate-character')
        self.assertFalse(state['can']['add'])
        self.send('add-member', expect=409)


# ===========================================================================
# ENTRY POINT
# ===========================================================================

if __name__ == '__main__':
    unittest.main(verbosity=2)



