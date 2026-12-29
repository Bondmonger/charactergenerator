import random
import attributes
import hitpoints
import agevalues
import heightweight
import charalign
import generatecharacter
import selectclass
import datalocus
from dataclasses import asdict, dataclass
from enum import Enum
import copy
import json
import os
import psionics
# import time


class CharacterEventType(Enum):                         # events emitted by Character operations
    CHARACTER_RENAMED, XP_AWARDED, LEVEL_CHANGED = "character_renamed", "xp_awarded", "level_changed"
    ATTRIBUTE_CHANGED, AGE_CHANGED, CHARACTER_TRANSFORMED = "attribute_changed", "age_changed", "character_transformed"
    PSIONIC_CHANGED = "psionic_changed"                 # emitted when psionic_strength changes
    DUAL_CLASS_ELIGIBLE = "dual_class_eligible"         # emitted on level-up when interactive dual-class options exist


def roll(b):  # rolls a single die of "b" sides
    return random.randrange(1, b + 1)


@dataclass
class FormerClass:
    """A class that a dual-class character has stopped advancing, frozen as it was on the day the character left it.

    Character.former_classes lists them in the order they were left: [] for most characters, [Fighter] for a
    Thief|Fighter, [Fighter, Thief] for a Bard."""
    charclass: str
    level: int
    xp: int
    hp_rolls: list          # one roll per level
    con: int                # the total con bonus on those rolls when it was left


# ---------------------------------------------------------------------------
# Saved characters
# ---------------------------------------------------------------------------
# to_dict() writes every field a character has; from_dict() accepts only the fields below, each of the right kind.
# A new field on Character must be added here (test.py checks), and if older saves would then be wrong or incomplete,
# raise SAVE_VERSION and have from_dict() bring the older version up to date.
# ---------------------------------------------------------------------------

SAVE_VERSION = 1


def _whole(value):                                      # JSON's true and false would otherwise pass as 1 and 0
    return isinstance(value, int) and not isinstance(value, bool)


def _text(value):
    return isinstance(value, str)


def _list_of(check):
    return lambda value: isinstance(value, list) and all(check(item) for item in value)


def _table_of(check):
    return lambda value: isinstance(value, dict) and all(_text(key) and check(item) for key, item in value.items())


def _exactly(*checks):                                  # a list with one item for each check, in order
    return lambda value: (isinstance(value, list) and len(value) == len(checks)
                          and all(check(item) for check, item in zip(checks, value)))


def _optional(check):
    return lambda value: value is None or check(value)


_COMMON_FIELDS = {                                      # every unit has these
    'character_name': _text, 'race': _text, 'classes': _list_of(_text), 'alignment': _text, 'gender': _text,
    'attributes': _table_of(_whole), 'excess': _table_of(_whole), 'xp': _whole, 'level': _list_of(_whole), 'hp': _whole,
    'age': _exactly(_whole, _text, _text, _table_of(_whole), _whole), 'size': _list_of(_whole), 'display_class': _text,
}
_CLASSED_FIELDS = {                                     # every unit with a class has these too; others may
    'next_level': _exactly(_whole, _text), 'display_level': _text, 'hp_history': _list_of(_list_of(_whole)),
    'psionic_roll': _whole, 'psionic_strength': _whole, 'intended_class': _optional(_text),
    'former_classes': _list_of(lambda value: isinstance(value, dict)),
}
_MOB_FIELDS = dict.fromkeys(('ac', 'thac0', 'hit_dice', 'movement', 'mob_data'), lambda value: True)    # from monsters.json
_FORMER_FIELDS = {'charclass': _text, 'level': _whole, 'xp': _whole, 'hp_rolls': _list_of(_whole), 'con': _whole}


def _check_fields(data, allowed, required):             # raises ValueError at the first thing that's wrong
    if not isinstance(data, dict):
        raise ValueError('this is not a saved character')
    for name in required:
        if name not in data:
            raise ValueError(f'{name} is missing')
    for name, value in data.items():
        if name not in allowed:
            raise ValueError(f"{name} isn't a field this version knows")
        if not allowed[name](value):
            raise ValueError(f"{name} can't be {str(value)[:60]!r}")


class Character:
    def __init__(self, level=1, race='', gender='random', classes=(), attrib_list=(), event_bus=None,
                 auto_dual_class=False):
        # start = time.time()
        self.event_bus = event_bus                      # optional EventBus for domain event emission
        self.former_classes = []                        # FormerClass records, oldest first; empty unless dual-class
        self.intended_class = None                      # 'Bard' for bard-track chars only; else None
        self.character_name = ''
        # print("classes: ", classes)
        if len(classes) == 0:         # if everything is empty, roll class first so rolled Bards are intercepted too
            race = race if len(race) > 0 else selectclass.random_race()
            classes = selectclass.random_class(race)
        _designated_bard = (list(classes) == ['Bard'])  # captured before anything mutates classes
        if _designated_bard:
            # Bard is not in the race/class CSV — must be Human or Half-elf. Use the Fighter weighted race distribution,
            # filtered to eligible races, so that Human/Half-elf ratio reflects the same proportions as bulk_maker.
            if len(race) > 0:
                self.race = race
            else:
                bard_race_weights = selectclass.weighted_race('Fighter')
                eligible = {r: w for r, w in bard_race_weights.items()
                            if r in ('Human', 'Half-elf')}
                self.race = random.choices(list(eligible.keys()),
                                           weights=list(eligible.values()), k=1)[0]
            self.classes = ['Fighter']
        else:
            self.race = selectclass.race_from_class(classes) if len(race) == 0 else race            # 'Gray Elf'
            self.classes = selectclass.random_class(self.race) if len(classes) == 0 else list(classes)  # ['Fighter', 'Thief']
        intended_classes = self.classes[:]          # snapshot before methodvi can mutate self.classes via _demotion
        self.alignment = self.calculate_alignment(['Bard'] if _designated_bard else None)
        # Designated bards: roll attributes against Bard minimums (Str15 Int12 Wis15 Dex15 Con10 Cha15).
        # self.classes is already ['Fighter'] but methodvi must see ['Bard'] to target the right minimums.
        methodvi_classes = ['Bard'] if _designated_bard else self.classes
        # print("race: ", self.race, "   classes: ", self.classes, "   methodvi_classes: ", methodvi_classes)  # noisy but convenient — restore when needed
        self.attributes = attributes.methodvi(self.race, methodvi_classes) if len(attrib_list) == 0 else attrib_list
        self.excess, self.attributes = self.attributes.pop(1), self.attributes[0]   # excess = same format as attributes
        self.gender = heightweight.random_gender() if gender == "random" else gender            # female
        if self.classes[0] == '0-level':    # these units throw an error when AC/THAC0/movement are calculated
            self.age = agevalues.generate_age(self.race, intended_classes, level)
            for k in self.attributes:       # set all attributes to 10 pending monsters.json integration
                self.attributes[k] = 10
            self.attributes['Exc'] = 0
            self.display_class, self.xp, self.level, self.hp = '0-level', 0, [0], 5
            self.size = heightweight.size(self.race, self.gender)
            self.psionic_roll     = 0       # 0-level units are never psionic
            self.psionic_strength = 0
            return
        self.age = agevalues.generate_age(self.race, self.classes, level)
        for k, v in self.attributes.items():
            self.attributes[k] = self.attributes[k] + self.age[3][k]
        # Bard interception, path (a) only: a designated Bard (rolled or chosen) is flagged here and
        # its eligibility is re-checked at each transition point. A plain Fighter who qualifies for
        # Bard is NOT flagged at creation; path (b) is decided level by level in the dual-class check.
        if _designated_bard:
            self.intended_class = 'Bard'
        self.display_class = generatecharacter.display_classes(self.classes)
        self.xp = generatecharacter.pc_xp(level)                                    # generates xp from mean
        self.level = generatecharacter.generate_level(self.attributes, self.classes, self.race, self.xp, self.excess)
        self.level, next_level_raw = self.level['level'], self.level.pop('next_level')
        self.next_level = [int(next_level_raw[0]), next_level_raw[1]]
        self.display_level = generatecharacter.display_level(self.level)
        self.hp_history = hitpoints.generate_hp(self.classes, self.level, self.attributes['Con'])
        self.psionic_roll     = 0           # must be set before modify_age() — age adj can touch Int/Wis/Cha,
        self.psionic_strength = 0           # which fires _recompute_psionics() before __init__ completes
        self.modify_age(0)  # this is to factor in modifiers from the age increments in generate_level()
        self.size = heightweight.size(self.race, self.gender)
        self.hp = generatecharacter.flatten(self.hp_history)
        if auto_dual_class:
            self._apply_auto_dual_class(max(self.level), self.xp)
        psionics.check_and_apply(self)      # final check on fully-resolved attributes; no event on creation
        return

    def change_attribute(self, attr: str, adjustment: int) -> None:  # public domain wrapper for modify_attribute
        old_value = self.attributes[attr]
        self.modify_attribute(attr, adjustment)
        if self.event_bus:
            self.event_bus.emit(CharacterEventType.ATTRIBUTE_CHANGED, {
                'character': self, 'name': self.character_name,
                'attr': attr, 'old_value': old_value, 'new_value': self.attributes[attr]})

    def rename(self, new_name: str) -> None:            # renames character and emits CHARACTER_RENAMED event
        old_name = self.character_name
        self.character_name = new_name
        if self.event_bus:
            self.event_bus.emit(CharacterEventType.CHARACTER_RENAMED, {
                'character': self, 'old_name': old_name, 'new_name': new_name})

    def award_xp(self, amount: int) -> str:             # awards xp, recalculates level, emits events
        self.modify_xp(amount)
        message = self.calculate_level(0)
        if self.event_bus:
            self.event_bus.emit(CharacterEventType.XP_AWARDED, {
                'character': self, 'name': self.character_name, 'amount': amount, 'total_xp': self.xp})
            if message:
                self.event_bus.emit(CharacterEventType.LEVEL_CHANGED, {
                    'character': self, 'name': self.character_name, 'message': message, 'level': self.level})
                # Phase 4 decision pattern: eligibility is announced as an event;
                # the choice arrives later as a separate choose_dual_class()
                # command (services layer / future WebSocket message).
                options = self.interactive_dual_class_options()
                if options:
                    self.event_bus.emit(CharacterEventType.DUAL_CLASS_ELIGIBLE, {
                        'character': self, 'name': self.character_name,
                        'options': options, 'level': self.level})
        return message

    def _flatten(self) -> int:      # wrapper preventing multiclass HP halving (for dual-class characters)
        divisor = 1 if self.former_classes else None
        return generatecharacter.flatten(self.hp_history, divisor)

    def drain_level(self) -> str:                       # drains one level and emits LEVEL_CHANGED event
        message = self.calculate_level(-1)
        if self.event_bus and message:
            self.event_bus.emit(CharacterEventType.LEVEL_CHANGED, {
                'character': self, 'name': self.character_name, 'message': message, 'level': self.level})
        return message

    def display_strength(self):                                     # calculates a displayable strength
        archetypes = []
        for character_class in self.classes:
            archetypes.append(datalocus.archetype(character_class))
        if self.attributes['Str'] == 18 and self.attributes['Exc'] > 0 and "Fighter" in archetypes:
            displaystr = str(self.attributes['Str']) + '/' + str(self.attributes['Exc'])[-2:].zfill(2)
        else:
            displaystr = str(self.attributes['Str'])
        return displaystr

    def modify_str(self, adjustment):
        max_strength = datalocus.racial_maximums(self.race)[0]     # used at the end
        self.attributes['Str'] += adjustment
        if self.attributes['Str'] > 17:
            max_racial_str = datalocus.exceptional_str(self.race)
            while self.attributes['Str'] > 18:                      # converts strength above 18 into excess points
                self.attributes['Str'] -= 1
                self.excess['Str'] += 1
            self.attributes['Exc'] += self.excess['Str'] * 10       # dumps excess points into exc. strength (*10)
            self.excess['Str'] = 0                                  # tares excess to zero
            if self.attributes['Exc'] > max_racial_str:
                while self.attributes['Exc'] > max_racial_str + 9:
                    self.excess['Str'] += 1
                    self.attributes['Exc'] -= 10
                self.attributes['Exc'] = max_racial_str             # reduces exc. strength to racial max (if necessary)
            if self.attributes['Exc'] > 100:
                while self.attributes['Exc'] > 100:
                    self.attributes['Str'] += 1
                    self.attributes['Exc'] -= 10
                self.attributes['Exc'] = 100                        # converts +00 percentile scores into 19+ strength
        if self.attributes['Str'] > max_strength:                   # for low max strength races (halfling, drow, etc)
            self.excess['Str'] += self.attributes['Str'] - max_strength
            self.attributes['Str'] = max_strength
        return

    def modify_con(self, adjustment):
        max_constitution = datalocus.racial_maximums(self.race)[4]
        self.attributes['Con'] += self.excess['Con'] + adjustment
        self.excess['Con'] = 0                                                          # tares excess to zero
        if self.attributes['Con'] > max_constitution:
            self.excess['Con'] += self.attributes['Con'] - max_constitution
            self.attributes['Con'] = max_constitution
        if self.former_classes:
            self._recompute_dual_class_con()
        else:
            hpcalcs = [datalocus.call_hp(c) for c in self.classes]
            roll_lists_copy = [list(h) for h in self.hp_history[:-1]]
            hitpoints.con_bonus(roll_lists_copy, hpcalcs, self.attributes['Con'])
            self.hp_history[-1] = roll_lists_copy[-1]
        self.hp = self._flatten()
        return

    def _is_bard(self) -> bool:                             # a full Bard: Fighter, then Thief, then Bard
        return len(self.former_classes) > 1

    def _recompute_dual_class_con(self):                    # recomputes trailing con bonus list for dual-class chars
        """The active class earns its con bonus (or penalty) only on levels past the class it left most recently.
        A single former class follows the character's current Con; a Bard's Fighter and Thief bonuses stay as they were
        when it became a Bard."""
        bonus = datalocus.con_hpbonus(self.attributes['Con'])

        def _class_con(ch_class, absolute_level):
            hpcalcs = datalocus.call_hp(ch_class)           # hpcalcs[1] is 1st level hid dice (Ranger, Monk)
            cap = hpcalcs[6]                                # max con bonus for this class
            temp = cap if bonus > cap else bonus
            temp *= hpcalcs[7]                              # barbarian x2 rate (1 for all others)
            raw_mult = hpcalcs[1] + absolute_level - 1      # effective dice count at this level
            multiplier = min(raw_mult, hpcalcs[4])          # cap at name level threshold
            return temp * multiplier
        active, level, last = self.classes[0], self.level[0], self.former_classes[-1]
        if level > last.level:
            active_con = _class_con(active, level) - _class_con(active, last.level)     # negative at low con
        else:                                               # no con at or below the former level (without this check,
            active_con = 0                                  # a con PENALTY comes out as a bonus: -1 - -9 = +8)
        if self._is_bard():
            former_con = [former.con for former in reversed(self.former_classes)]
        else:
            former_con = [_class_con(last.charclass, last.level)]
        self.hp_history[-1] = [active_con] + former_con

    def modify_wis(self, adjustment):
        max_wisdom = 25                                                                 # removes Wis max in all cases
        self.attributes['Wis'] += self.excess['Wis'] + adjustment
        self.excess['Wis'] = 0                                                          # tares excess to zero
        if self.attributes['Wis'] > max_wisdom:
            self.excess['Wis'] += self.attributes['Wis'] - max_wisdom
            self.attributes['Wis'] = max_wisdom
        return

    def modify_cha(self, adjustment):
        starting_modifier = datalocus.comeliness_bonus(self.attributes['Cha'])
        max_charisma = datalocus.racial_maximums(self.race)[5]
        self.attributes['Cha'] += self.excess['Cha'] + adjustment
        self.excess['Cha'] = 0                                                          # tares excess to zero
        if self.attributes['Cha'] > max_charisma:
            self.excess['Cha'] += self.attributes['Cha'] - max_charisma
            self.attributes['Cha'] = max_charisma
        end_modifier = datalocus.comeliness_bonus(self.attributes['Cha'])
        self.attributes['Com'] += end_modifier - starting_modifier
        return

    def modify_other_att(self, adjustment, attribute):
        ord_attrs = ['Str', 'Int', 'Wis', 'Dex', 'Con', 'Cha', 'Com']
        max_att = datalocus.racial_maximums(self.race)[ord_attrs.index(attribute)]      # racial max by attr index pos.
        self.attributes[attribute] += self.excess[attribute] + adjustment
        self.excess[attribute] = 0                                                      # tares excess to zero
        if self.attributes[attribute] > max_att:
            self.excess[attribute] += self.attributes[attribute] - max_att
            self.attributes[attribute] = max_att
        return

    def modify_attribute(self, attr, adjustment):
        if self.excess[attr] > 0 > adjustment:
            while adjustment < 0:
                self.excess[attr] -= 1
                adjustment += 1
            if adjustment == 0:
                return
        if attr == 'Str':                           # because of exceptional strength
            self.modify_str(adjustment)
        if attr == 'Con':                           # because it may trigger an hp adjustment
            self.modify_con(adjustment)
        if attr == 'Wis':                           # because it is uncapped (unlike other attributes)
            self.modify_wis(adjustment)
        if attr == 'Cha':                           # because it may trigger a comeliness adjustment
            self.modify_cha(adjustment)
        if attr in ['Int', 'Dex', 'Com']:           # no special considerations
            self.modify_other_att(adjustment, attr)
        self.calculate_level()
        self._refresh_next_level()
        if attr in ('Int', 'Wis', 'Cha'):           # qualifying attrs: recheck psionic eligibility
            self._recompute_psionics()
        return

    def _recompute_psionics(self) -> None:          # recomputes psionic strength after a qualifying attr changes
        old_strength = self.psionic_strength
        changed = psionics.check_and_apply(self)
        if changed and self.event_bus:
            self.event_bus.emit(CharacterEventType.PSIONIC_CHANGED, {
                'character': self, 'name': self.character_name,
                'old_strength': old_strength, 'new_strength': self.psionic_strength})

    def modify_age(self, adjustment):
        starting_category, starting_atts, atts_mod = self.age[1], [], []
        ord_attrs = ['Str', 'Int', 'Wis', 'Dex', 'Con', 'Cha', 'Com']
        self.age[0] += adjustment                                   # updates age number
        self.age[1] = datalocus.age_cat(self.race, self.age[0])[0]  # updates age category
        if starting_category != self.age[1]:
            for attrs in range(7):
                starting_atts.append(datalocus.age_adj(starting_category)[attrs])
                atts_mod.append(datalocus.age_adj(self.age[1])[attrs] - starting_atts[attrs])
            attrs_mod_dict = dict(zip(ord_attrs, atts_mod))
            for k, v in attrs_mod_dict.items():
                self.modify_attribute(k, v)
            if self.age[0] > self.age[4]:
                self.age[1] = "dead"
            if self.event_bus:
                self.event_bus.emit(CharacterEventType.AGE_CHANGED, {
                    'character': self, 'name': self.character_name,
                    'old_category': starting_category, 'new_category': self.age[1],
                    'age': self.age[0]})
        return

    def career_xp(self) -> int:
        """All the xp this character has earned: the active class's, plus whatever is frozen with earlier classes.
        Only ageing uses it (owner ruling, 2026-12-28); levels only ever count the active class's xp."""
        return self.xp + sum(former.xp for former in self.former_classes)

    def modify_xp(self, adjustment):
        career_xp = self.career_xp()                    # so a new class doesn't pass the early marks a second time
        if career_xp + adjustment >= int(generatecharacter.impending_mean_xp(career_xp)):
            self.modify_age(1)
        self.xp += adjustment
        return

    def wightify(self):                         # important - self.movement is the check used to flag non-classed units
        from mobstatblock import MobStatblock   # note that preserved_height converts feet (in monsters.json) to inches
        preserved_height, preserved_weight, preserved_int, preserved_wis = \
            self.size[0], self.size[1], self.attributes['Int'], self.attributes['Wis']
        monsters_path = os.path.join(os.path.dirname(__file__), 'monsters.json')
        with open(monsters_path, encoding='utf-8') as f:
            mob_data = json.load(f)
        entry = mob_data['Wight']['Wight']
        MobStatblock.apply_to(self, entry)
        self.size[0], self.size[1], self.attributes['Int'], self.attributes['Wis'] = \
            preserved_height, preserved_weight, preserved_int, preserved_wis
        message = "This character has become a WIGHT!"
        if self.event_bus:
            self.event_bus.emit(CharacterEventType.CHARACTER_TRANSFORMED,
                                {'character': self, 'name': self.character_name,
                                 'message': message, 'transformation': 'wight'})
        return message

    # ------------------------------------------------------------------
    # Dual-class helpers
    # ------------------------------------------------------------------

    def interactive_dual_class_options(self) -> list:
        """Return the dual-class destinations open to this character now, or [] if none.  A non-empty list is both
        the eligibility check and the picker's contents.  The rules are in selectclass.dual_class_decision()."""
        return selectclass.dual_class_decision(self).options

    def _scores_when(self, career_xp: int, final_xp: int) -> dict:
        """A generated character's scores back when it had earned this much xp.  Its age is set for its whole budget
        (final_xp) and never changes here; this only looks back, for the dual-class checks along the way."""
        years_ago = generatecharacter.ageing_marks_passed(final_xp) - generatecharacter.ageing_marks_passed(career_xp)
        then = datalocus.age_cat(self.race, self.age[0] - years_ago)[0]
        now = datalocus.age_cat(self.race, self.age[0])[0]
        if then == now:
            return self.attributes
        scores, caps = dict(self.attributes), datalocus.racial_maximums(self.race)
        for i, attr in enumerate(('Str', 'Int', 'Wis', 'Dex', 'Con', 'Cha', 'Com')):
            uncapped = scores[attr] + self.excess[attr] + datalocus.age_adj(then)[i] - datalocus.age_adj(now)[i]
            scores[attr] = uncapped if attr == 'Wis' else min(uncapped, caps[i])        # Wis has no racial cap
        return scores

    def _apply_auto_dual_class(self, final_level: int, total_xp: int) -> None:     # probability for generated NPCs to be dual-class
        if len(self.classes) != 1:                                  # only fires for single-class units
            return
        original_class = self.classes[0]
        attrs_list = list(self.attributes.values())

        def _adj(raw, has_bonus):                                   # applies 10/11 if class has bonus, else identity
            return int(int(raw) * 10 / 11) if has_bonus else int(raw)

        # ---- Walk levels 2..final_level; the first transition to fire wins ------
        # The rules and odds are in selectclass.dual_class_decision().  Each check uses the character's scores at the
        # age it was then (owner ruling, 2026-12-28).  A budget that stops short of the Bard window never fires it.
        table, has_bonus = generatecharacter.return_xp(original_class), generatecharacter.bonus_check(original_class, attrs_list)
        transition_level, destination = None, None
        for lvl in range(2, final_level + 1):
            scores = self._scores_when(_adj(table[lvl - 1], has_bonus), total_xp)
            destination = selectclass.dual_class_decision(self, lvl, scores).roll()
            if destination is not None:
                transition_level = lvl
                break
        if destination is None:
            return
        self.level = [transition_level]                             # captures unit state ahead of HP history freeze
        self.hp_history = (
            hitpoints.generate_hp([original_class], [transition_level], self.attributes['Con']))

        def _overhang(floor, ceil):                                 # lands 1-10% into the level
            return floor + int((ceil - floor) * random.randint(1, 10) / 100)

        def _leg_xp(ch_class, level, budget):                       # xp frozen with a class left at this level
            table, has_bonus = generatecharacter.return_xp(ch_class), generatecharacter.bonus_check(ch_class, attrs_list)
            return min(budget, _overhang(_adj(table[level - 1], has_bonus), _adj(table[level], has_bonus)))

        # One xp budget pays for the whole career: each class left behind freezes what it spent, and whatever
        # remains goes to the next class, which starts at 1st level (owner ruling, 2026-12-23).
        # REQUIRED: self.xp must be set before each initiate_dual_class() call, which freezes whatever it holds.
        self.xp = _leg_xp(original_class, transition_level, total_xp)
        remaining_xp = total_xp - self.xp
        self.initiate_dual_class(destination)                       # starts at 0 xp; 'Bard' means Thief, on the track

        # ---- Bard track: second transition (Thief → Bard) --------------------
        # Fires at Thief 5-8, only at levels the remaining xp can pay for.
        if self.intended_class == 'Bard':
            thief_table = generatecharacter.return_xp('Thief')
            thief_bonus = generatecharacter.bonus_check('Thief', attrs_list)
            for lvl in range(5, 9):
                thief_xp = _adj(thief_table[lvl - 1], thief_bonus)
                if remaining_xp < thief_xp:
                    break                                           # never reaches this level: stays a Thief
                scores = self._scores_when(self.career_xp() + thief_xp, total_xp)
                if selectclass.dual_class_decision(self, lvl, scores).roll() == 'Bard':
                    self.xp = _leg_xp('Thief', lvl, remaining_xp)
                    remaining_xp -= self.xp
                    self.calculate_level(0, uncapped=True)          # resolves Thief level and hp before the freeze
                    self.initiate_dual_class('Bard')
                    break

        # ---- The last class gets everything that's left -----------------------
        self.xp = remaining_xp
        self.calculate_level(0, uncapped=True)
        self._refresh_display()
        self.hp = self._flatten()

    def initiate_dual_class(self, destination: str, starting_xp: int = 0) -> None:
        # XP rule (owner, 2026-12-21): self.xp at the moment of transition is frozen with the class being left,
        # and the new class starts at 0. Earlier classes' xp never count toward the new class.
        # ---- Bard-track entry intercept (stage 1 → 2) -------------------------
        # Bard is a career path, not a base class: choosing 'Bard' from a
        # single-class state means "enter the bard track," which is
        # intended_class = 'Bard' with an actual destination of Thief.
        # (Relocated from the UI layer — this translation is a domain rule,
        # mirroring the NPC-side interception in selectclass.)
        if destination == 'Bard' and not self.former_classes:
            self.intended_class = 'Bard'
            destination = 'Thief'
        # A Thief on the Bard track may leave before or after its Fighter levels wake up; all others need one class.
        finishes_bard_track = destination == 'Bard' and self.intended_class == 'Bard' and bool(self.former_classes)
        if not finishes_bard_track and len(self.classes) != 1:
            raise ValueError("initiate_dual_class() requires exactly one active class.")
        rolls, con_bonuses = self.hp_history[:-1], self.hp_history[-1]      # both run from newest class to oldest
        for former, con in zip(reversed(self.former_classes), con_bonuses[1:]):
            former.con = con                                                # locks in what it's worth today
        self.former_classes.append(FormerClass(self.classes[0], self.level[0], self.xp, rolls[0][:], con_bonuses[0]))
        self.xp, self.classes, self.level = starting_xp, [destination], [1]
        # The new class starts with a 0 roll and no con bonus.  Bards accrue from 2nd level, others from the level after
        # the one they left; see _rebuild_hp_rolls().
        self.hp_history = [[0], *self._former_rolls(), [0] + con_bonuses]
        self.hp = self._flatten()
        self._refresh_display()
        self._refresh_next_level()

    def _former_rolls(self) -> list:                        # copies of the frozen hp rolls, most recent class first
        return [former.hp_rolls[:] for former in reversed(self.former_classes)]

    def _refresh_display(self) -> None:
        self.display_class = generatecharacter.display_classes(self.classes[:], self.former_classes)
        self.display_level = generatecharacter.display_level(self.level, self.former_classes)

    def _refresh_next_level(self) -> None:                  # a dual-class character's xp only counts for its active class
        classes = self.classes[:1] if self.former_classes else self.classes
        next_level_raw = generatecharacter.generate_level(
            self.attributes, classes, self.race, self.xp, self.excess).pop('next_level')
        self.next_level = [int(next_level_raw[0]), next_level_raw[1]]

    def _detect_crossover(self) -> bool:                    # True when the former class's abilities should wake up
        return (len(self.former_classes) == 1               # never for a Bard, which stays plain 'Bard'
                and len(self.classes) == 1                  # not already awake
                and self.level[0] > self.former_classes[0].level)

    def _apply_crossover(self) -> None:                     # reinserts the former class at its frozen level
        former = self.former_classes[0]
        self.classes.append(former.charclass)
        self.level.append(former.level)
        self._recompute_dual_class_con()                    # both classes live from current Con
        self.hp = self._flatten()
        self._refresh_display()

    def _detect_dormancy(self) -> bool:                     # True when a drain takes those abilities away again
        return (len(self.former_classes) == 1 and len(self.classes) > 1
                and self.level[0] <= self.former_classes[0].level)

    def _apply_dormancy(self) -> None:                      # owner ruling, 2026-12-29; waking up again works as before
        self.classes, self.level = self.classes[:1], self.level[:1]
        self._recompute_dual_class_con()
        self.hp = self._flatten()
        self._refresh_display()

    def _undo_dual_class(self) -> str:                      # a drain below 1st level returns to the class left last
        former = self.former_classes.pop()
        self.classes, self.level, self.xp = [former.charclass], [former.level], former.xp
        if self.former_classes:                             # a drained Bard is a Thief|Fighter again
            self.hp_history = [former.hp_rolls[:], *self._former_rolls(), [former.con, self.former_classes[-1].con]]
            self._recompute_dual_class_con()                # con may have changed while a Bard
            if self._detect_crossover():                    # the Fighter is awake only if the Thief had passed it
                self._apply_crossover()
        else:                                               # rolls are restored as frozen; con uses current Con
            self.hp_history = [former.hp_rolls[:]]
            hitpoints.con_bonus(self.hp_history, [datalocus.call_hp(former.charclass)], self.attributes['Con'])
        self.hp = self._flatten()
        self._refresh_display()
        self._refresh_next_level()
        levels = [(former.charclass, former.level)] + [(past.charclass, past.level) for past in self.former_classes]
        return '{} reverts to {}'.format(self.character_name, '|'.join('{} {}'.format(*pair) for pair in levels))

    def calculate_level(self, adj=0, uncapped=False):           # adj is either -1 or 0 / also updates hit points
        if self.former_classes and adj < 0 and self.level[0] + adj < 1:
            return self._undo_dual_class()          # Dual-classed units drained to zero revert to origin class
        if not self.former_classes and max(self.level) + adj < 1:       # normal wight guard
            return self.wightify()
        result = self._resolve_xp_and_level(adj, uncapped)
        if result is None:
            return ''                               # XP within current level band — no level change
        hp_calcs, number_of_classes, current_xp_floor, current_xp_ceiling = result
        message = self._rebuild_hp_rolls(hp_calcs, number_of_classes, current_xp_floor, current_xp_ceiling)
        self._rebuild_con_bonus(hp_calcs, number_of_classes)
        if "Ninja" in self.classes:                                 # ninjas require a special exception for con bonus
            for b in range(number_of_classes):
                self.hp_history[number_of_classes][b] *= 2
        self.hp = self._flatten()
        self.display_level = generatecharacter.display_level(self.level, self.former_classes)
        if self._detect_crossover():
            self._apply_crossover()
        elif self._detect_dormancy():
            self._apply_dormancy()
        return message

    def _resolve_xp_and_level(self, adj, uncapped):                     # resolves xp, level and next_level
        if self.former_classes:             # Dual-classed units earn XP as if single class (full xp)
            nxp_classes, nxp_levels = [self.classes[0]], [self.level[0]]
        else:
            nxp_classes, nxp_levels = self.classes, self.level
        current_xp_floor = max(generatecharacter.next_xp(nxp_classes, nxp_levels, self.attributes, -1))
        current_xp_ceiling = min(generatecharacter.next_xp(nxp_classes, nxp_levels, self.attributes))
        if adj < 0:                                             # if the adjustment is negative...
            if self.former_classes:
                drain_levels = [self.level[0] + adj]            # destination level shifted by -1
                upper_thr = generatecharacter.next_xp(nxp_classes, drain_levels, self.attributes)[0]
                drain_levels[0] -= 1                            # one further for the lower bound
                lower_threshold = generatecharacter.next_xp(nxp_classes, drain_levels, self.attributes)[0]
            else:
                upper_thr = max(generatecharacter.next_xp(self.classes, self.level, self.attributes, adj))
                ind_pos = generatecharacter.next_xp(self.classes, self.level, self.attributes, adj).index(upper_thr)
                lower_threshold = generatecharacter.next_xp(self.classes, self.level, self.attributes, adj - 1)[ind_pos]
            self.xp = int((lower_threshold + upper_thr) / 2)    # ...sets xp to midpoint of destination level
        if current_xp_floor <= self.xp < current_xp_ceiling:
            return None                                         # no level change
        hp_calcs, number_of_classes = [], len(self.level)
        level_before = self.level[:]                            # snapshot pre-award level for cap check below
        for ch_cl in range(number_of_classes):                  # recalculates level(s) from scratch...
            self.level[ch_cl] = 0                               # ...and populates hp_calcs list
            hp_calcs.append(datalocus.call_hp(self.classes[ch_cl]))
        if self.former_classes:     # if dual-class, pass a separate list and write the result after resolution
            xp_classes, xp_levels = [self.classes[0]], [self.level[0]]
        else:
            xp_classes, xp_levels = self.classes, self.level
        self.next_level = generatecharacter.increment_xp(xp_classes, xp_levels, self.xp, self.attributes)
        self.next_level[0] = int(self.next_level[0])            # increment_xp may return float from bonus adjustment
        if self.former_classes:
            self.level[0] = xp_levels[0]                        # write resolved destination level back to self.level
        if self.former_classes and number_of_classes > 1:       # the former class stays at its frozen level
            self.level[1] = self.former_classes[-1].level
        if not uncapped and adj >= 0:                           # caps interactive level-ups at +1 per award_xp() call
            for ch_cl in range(number_of_classes):              # uncapped=True is only for bulk units
                if self.level[ch_cl] > level_before[ch_cl] + 1:     # if XP jumps more than 1 level, clamp to threshold
                    trim = generatecharacter.next_xp(xp_classes, level_before[:len(xp_classes)], self.attributes, 1)[0]
                    self.xp = int(trim) - 1                     # re-runs XP calc so level/next_level are consistent
                    for reset in range(len(xp_classes)):
                        xp_levels[reset] = 0
                    self.next_level = generatecharacter.increment_xp(
                        xp_classes, xp_levels, self.xp, self.attributes)
                    self.next_level[0] = int(self.next_level[0])
                    if self.former_classes:
                        self.level[0] = xp_levels[0]            # write resolved level back after cap re-run
                    if self.former_classes and number_of_classes > 1:
                        self.level[1] = self.former_classes[-1].level
                    break                                       # only one class can trigger per award
        return hp_calcs, number_of_classes, current_xp_floor, current_xp_ceiling

    def _rebuild_hp_rolls(self, hp_calcs, number_of_classes, current_xp_floor, current_xp_ceiling):
        message = ''
        if self.xp < current_xp_floor:                          # if xp are lower than the current floor...
            for ch_cl in range(number_of_classes):              # ...trims off hp
                self.hp_history[ch_cl] = self.hp_history[ch_cl][0:self.level[ch_cl]]
                message = '{} lost one level!'.format(self.character_name)
        if self.xp >= current_xp_ceiling:                       # if xp are greater than the current ceiling...
            for ch_cl in range(number_of_classes):              # ...calculates additional hp
                if self.former_classes and ch_cl > 0:
                    pass                                        # a former class never gains another roll
                elif self.former_classes:
                    # Zeros until the new class passes the one it left, then real rolls.  Bards are the exception: they
                    # accrue from 2nd level, whatever level they were as a Thief.
                    zero_levels = 1 if self._is_bard() else self.former_classes[-1].level
                    current_len = len(self.hp_history[ch_cl])
                    for slot in range(current_len, self.level[ch_cl]):      # slot is 0-indexed; slot 0 = level 1
                        if slot < zero_levels:
                            self.hp_history[ch_cl].append(0)
                        else:
                            hitpoints.hp_compute_mid(hp_calcs[ch_cl], self.hp_history[ch_cl],
                                                     slot + 1, len(self.hp_history[ch_cl]))
                            hitpoints.hp_compute_top(hp_calcs[ch_cl], self.hp_history[ch_cl], slot + 1)
                else:
                    hitpoints.hp_compute_mid(hp_calcs[ch_cl], self.hp_history[ch_cl], self.level[ch_cl],
                                             len(self.hp_history[ch_cl]))
                    hitpoints.hp_compute_top(hp_calcs[ch_cl], self.hp_history[ch_cl], self.level[ch_cl])
                message = '{} leveled up!'.format(self.character_name)
        return message

    def _rebuild_con_bonus(self, hp_calcs, number_of_classes):      # reattaches and recalculates trailing con bonus
        if self.former_classes:                                     # [active rolls, former rolls..., con list]
            self.hp_history = [self.hp_history[0], *self._former_rolls(), self.hp_history[-1]]
            self._recompute_dual_class_con()
        else:                                                       # standard path
            self.hp_history = self.hp_history[0:number_of_classes]
            hitpoints.con_bonus(self.hp_history, hp_calcs, self.attributes['Con'])

    def calculate_ac(self):                                 # calculates AC from dex_multiplier() and class_ac()
        if hasattr(self, 'ac'):                             # mob units: ac set directly, skip calculation
            return self.ac - 10                             # display is 10 + calculate_ac(), so AC 5 → returns -5
        dex_ac, class_defense = datalocus.dex_acbonus(self.attributes['Dex']) * self.dex_multiplier(), 0
        if "Monk" in self.classes or "Oriental Monk" in self.classes or "Kensai" in self.classes:
            class_defense = datalocus.class_ac(tuple(self.classes), tuple(self.level))
        final = dex_ac - class_defense
        return final

    def dex_multiplier(self):                               # this is strictly for monks (x0) and barbs (x2)
        multiplier = datalocus.dex_acmultiplier(tuple(self.classes))
        return multiplier

    def str_damage_bonus(self):                             # calculates damage bonus from str
        display, multiplier = self.display_strength(), self.str_multiplier()
        bonus = datalocus.str_damagebonus(self.attributes['Str'], self.attributes['Exc'], display, multiplier)
        return bonus

    def str_multiplier(self):
        multiplier = datalocus.str_multiplier(tuple(self.classes))
        return multiplier

    def class_thaco(self):                                  # returns class and level modifier for thaco
        classes, levels = tuple(self.classes), tuple(self.level)
        if self._is_bard() or (self.former_classes and max(self.level) > self.former_classes[-1].level):
            classes += tuple(former.charclass for former in self.former_classes)    # former classes count at their
            levels += tuple(former.level for former in self.former_classes)         # frozen levels, once awake
        thaco = datalocus.base_thaco(classes, levels)
        return thaco                                        # (tuple['Fighter', 'Thief'], tuple[3, 4]) returns a 2

    def calculate_thaco(self):                              # combines class and strength modifiers
        if hasattr(self, 'thac0'):                          # mob units: thac0 set directly, skip calculation
            return self.thac0 - 20                          # display = 20 + calculate_thaco(), so THAC0 15 returns -5
        display, multiplier = self.display_strength(), self.str_multiplier()
        bonus = datalocus.str_thacobonus(self.attributes['Str'], self.attributes['Exc'], display, multiplier)
        final = -(self.class_thaco() + bonus)
        return final

    def class_movement(self):                               # calculates movement for non-armored characters
        if hasattr(self, 'movement'):
            return self.movement
        else:
            result = datalocus.race_class_movement(self.race, tuple(self.classes))      # race modifier & transpose
            class_modifier = datalocus.class_level_movement(tuple(self.level), tuple(result[1]))    # level modifier
            mv_rate = int(0.5 + (result[0][self.gender == 'female'] * class_modifier / 12))
            return mv_rate                                      # returned value is a rounded race_mod * class_mod

    def to_dict(self) -> dict:                       # everything but the event bus, in plain types that JSON can hold
        data = {name: copy.deepcopy(value) for name, value in vars(self).items() if name != 'event_bus'}
        if 'former_classes' in data:
            data['former_classes'] = [asdict(former) for former in data['former_classes']]
        return {'version': SAVE_VERSION, **data}

    @classmethod
    def from_dict(cls, data: dict, event_bus=None):
        """Rebuild a character from to_dict().  Saved data isn't trusted: anything missing, unknown or of the wrong kind
        raises ValueError, and no code from the save is ever run."""
        data = copy.deepcopy(data)
        version = data.pop('version', None) if isinstance(data, dict) else None
        if version != SAVE_VERSION:
            raise ValueError(f"this character was saved as version {version!r}, and this program reads {SAVE_VERSION}")
        classed = data.get('classes') != ['0-level']            # 0-level units, wights and other monsters have fewer
        _check_fields(data, {**_COMMON_FIELDS, **_CLASSED_FIELDS, **_MOB_FIELDS},
                      [*_COMMON_FIELDS, *_CLASSED_FIELDS] if classed else _COMMON_FIELDS)
        for former in data.get('former_classes', []):
            _check_fields(former, _FORMER_FIELDS, _FORMER_FIELDS)
        if 'former_classes' in data:
            data['former_classes'] = [FormerClass(**former) for former in data['former_classes']]
        if classed:
            cls._check_consistency(data)
        char = cls.__new__(cls)                                 # skips __init__, which would roll a new character
        char.event_bus = event_bus
        vars(char).update(data)
        return char

    @staticmethod
    def _check_consistency(data) -> None:                       # parts that are each fine but don't belong together
        classes, former = data['classes'], data['former_classes']
        known = set(selectclass.race_class_data()['charclass'])         # the names in attributemins.csv
        for name in [data['race'], *classes, *(record.charclass for record in former)]:
            if name not in known:
                raise ValueError(f"{name[:60]!r} isn't a race or class")
        if not classes or len(data['level']) != len(classes):
            raise ValueError('there must be one level for each class')
        rolls = 1 + len(former) if former else len(classes)     # one list of hp rolls for each class, then the con list
        if len(data['hp_history']) != rolls + 1 or len(data['hp_history'][-1]) != rolls:
            raise ValueError("the hit points don't match the classes")

    def calculate_alignment(self, classes=None):    # classes override: designated Bards roll as Bard
        classes = self.classes if classes is None else classes
        result = datalocus.race_class_alignment(self.race, tuple(classes))
        alignment = charalign.get_random_weighted_alignment(result[0], result[1])
        return alignment



# some_dude = Character(level=5, race="Halfling", classes=['Fighter', 'Thief'],
#                       attrib_list=[{'Str': 1, 'Int': 13, 'Wis': 9, 'Dex': 15, 'Con': 18, 'Cha': 11, 'Com': 4},
#                                    {'Str': 0, 'Int': 0, 'Wis': 0, 'Dex': 0, 'Con': 0, 'Cha': 0, 'Com': 0}])
# print(some_dude.__dict__)
#   output fields as of 11/6/22
#                   'character_name':   '',
#                   'race':             'Halfling',
#                   'classes':          ['Fighter', 'Thief']
#                   'display_class':    'display_class': 'Fighter/Thief',
#                   'attributes':       {'Str': 15, 'Int': 13, 'Wis': 9, 'Dex': 15, 'Con': 19, 'Cha': 11, 'Com': 4},
#                   'excess':           {'Str': 0, 'Int': 0, 'Wis': 0, 'Dex': 0, 'Con': 0, 'Cha': 0, 'Com': 0},
#                   'gender':           'male'
#                   'age':              [54, 'mature', '68', {'Str': 1, 'Int': 0, 'Wis': 0, 'Dex': 0, 'Con': 1, \
#                                       'Cha': 0, 'Com': 0, 'Exc': 0}, 143],
#                   'xp':               20135,
#                   'level':            [4, 5],
#                   'display_level':    '4/5',
#                   'next_level':       [36000, 'Fighter'],
#                   'hp':               36
#                   'hp_history':       [[10, 6, 2, 1], [5, 1, 4, 6, 6], [20, 10]],
#                   'size':             [33, 59]


# ident = {}
# for a in range(10):
#     temp = 'p' + str(a+1).zfill(2)
#     ident[temp] = temp
#     ident[temp] = Character(7)
#     # ident[temp].modify_age(5)
#     ident[temp].display_attributes()
#     ident[temp].class_movement()
    # print(ident[temp].calculate_ac())
    # if ident[temp][]
    # print(ident[temp].__dict__, "\n")
    # ident[temp].modify_xp(10000)
    # ident[temp].calculate_level(0)
    # ident[temp].display_attributes()

# print('p01')
# print(list(ident.keys()))
# print(ident['p01'].hp)

    # ident[a].modify_age(1)
    # print(ident[a].__dict__)
    # ident[a].modify_attribute('Cha', +4)
    # print(ident[a].excess["Str"])

# print(ident[2].__dict__)
# print(p2.__dict__)