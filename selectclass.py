import random
import pandas as pd
import csv
import datalocus
from functools import lru_cache
from typing import NamedTuple, Optional
import os
import sys


def get_resource_path(filename):
    """Gets the correct path for a resource file whether running as script or frozen exe"""
    if getattr(sys, 'frozen', False):
        base_path = sys._MEIPASS
    else:
        base_path = os.path.dirname(os.path.abspath(__file__))
    return os.path.join(base_path, filename)


def min_merger(_minimums):                                      # used by combinator()
    final = []
    for att in range(6):
        temp = []
        for minimum_set in _minimums:
            temp.append(minimum_set[att])
        final.append(max(temp))
    return final


def string_to_list(string, stringpartition):    # accepts a single string and converts it to a list
    return list(string.split(stringpartition))


def list_to_string(list_of_classes):            # accepts a list of lists, like [[Fighter, Thief], [Cleric], ...]
    string_version = []
    for element in list_of_classes:             # this also folds each string_term into a tuple (for later sorting)
        string_term = ''
        for term in element:
            string_term = string_term + term + '/'
        string_term = string_term.rstrip('/')
        string_version.append(tuple([string_term]))
    return string_version


@lru_cache(maxsize=5)
def combinator():
    races_and_classes, final, output = [], [], []
    with open(get_resource_path('attributemins.csv')) as mins:
        for row in csv.reader(mins):
            if row[71] != '-' and row[71] != 'classes':         # eliminates class rows and header (we only want races)
                temp_race = row[0]                              # assigns persistent race value for upcoming FOR loop
                class_list = string_to_list(row[71], ', ')      # converts classes-permitted-by-race STRING to LIST...
                for a in class_list:
                    carrier_list = [temp_race]
                    carrier_list.extend(string_to_list(a, '/'))
                    races_and_classes.append(carrier_list)      # ...and adds it to the permissible combos list
    for permissible_combo in races_and_classes:                 # permissible combo: ['High Elf', 'Fighter', 'Thief']
        collected_mins, racial_bonus = [], []
        for a, race_cl in enumerate(permissible_combo):
            minimums_list = datalocus.minimums(race_cl)         # assigns minimums and bonuses
            racial_bonus = datalocus.racial_attribute_bonus(race_cl) if a == 0 else racial_bonus
            collected_mins.append(minimums_list)                # appends minimum_list(s) to temporary list
        combinated = min_merger(collected_mins)                 # merges minimums / max value at each position
        combin_bonus = [x - y for x, y in zip(combinated, racial_bonus)]
        final.append(combin_bonus)                              # collects the modified minimums in final
    output.append(races_and_classes)
    output.append(final)                                        # returns minimums - racial_bonus
    return output


@lru_cache(maxsize=5)
def other_combinator():
    races_and_classes, final, output = [], [], []
    source_list, frequency_list, multifreq_list, class_dict = [], [], [], {}
    with open(get_resource_path('attributemins.csv')) as mins:
        for row in csv.reader(mins):
            if row[71] != '-':                              # looking only at races (passing classes to ELSE)
                temp_race = row[0]                          # assigns persistent race value for upcoming FOR loop
                class_list = string_to_list(row[71], ', ')  # separates permissible class STRING to LIST
                for a in class_list[1:]:                    # skips the header...
                    carrier_list = [temp_race]
                    carrier_list.extend(string_to_list(a, '/'))
                    races_and_classes.append(carrier_list)  # ...and converts each character class STRING to LIST
                    source_list.append(row[70])
                    frequency_list.append(row[73])
                    multifreq_list.append(row[74])
            else:
                class_dict[row[0]] = [row[70], row[73]]     # populates class_dict with sources & frequencies
    perm_prob, perm_source = [], []
    for a, permissible_combo in enumerate(races_and_classes):
        collected_mins, racial_bonus = [], []               # permissible combo: ['High Elf', 'Fighter', 'Thief']
        for b, race_cl in enumerate(permissible_combo):
            minimums_list = datalocus.minimums(race_cl)     # assigns minimums and bonuses
            racial_bonus = datalocus.racial_attribute_bonus(race_cl) if b == 0 else racial_bonus
            collected_mins.append(minimums_list)            # appends minimum_list(s) to temporary list
        combinated = min_merger(collected_mins)             # merges minimums / max value at each position
        combin_bonus = [x - y for x, y in zip(combinated, racial_bonus)]
        final.append(combin_bonus)                          # collects the modified minimums in final
        temp_prob, temp_source = [frequency_list[a]], [source_list[a]]
        for b in races_and_classes[a][1:]:                  # we already placed the races in the temp LISTS
            temp_source.append(class_dict[b][0])            # this goes back to the class_dict we made in the...
            temp_prob.append(class_dict[b][1])              # ...first FOR loop
        perm_source.append(temp_source)
        perm_prob.append(temp_prob)
    output.append(races_and_classes)                        # [['Aquatic Elf', 'Fighter'], ['Aquatic Elf', 'Thief'],
    output.append(final)                                    # [[9, 8, 5, 6, 8, 8], [5, 8, 3, 8, 7, 8], [9, 8, 5, 8,
    output.append(multifreq_list)                           # ['0.85', '0.85', '0.85', '0', '0', '0.85', '0.85',
    output.append(perm_source)                              # [['PH', 'PH'], ['PH', 'PH'], ['PH', 'PH', 'PH'],
    output.append(perm_prob)                                # [['1', '84'], ['1', '26'], ['1', '84', '26'], ['18',
    return output


class IsEligible:
    def __init__(self):
        temp_elig = combinator()
        self.complete_race_class_list = temp_elig[0]
        self.minimums = temp_elig[1]
        self.combined_eligibility = []
        self.eligible_races, self.eligible_classes, self.eligible_races_classes = [], [], []
        return

    def check_eligibility(self, attribs):               # attribs is an ordered LIST of attrs [8, 14, 8, 11, 15, 9]
        eligibility_check = []
        for a, min_attribs in enumerate(self.minimums):
            for b in range(6):
                if attribs[b] < min_attribs[b]:
                    eligibility_check.append(False)     # assigns FALSE if a minimum is not met
                    break
                if b == 5:
                    eligibility_check.append(True)      # assigns TRUE if all minimums are met
        self.combined_eligibility = eligibility_check   # adds eligibility check to the IsEligible object

    def eligible(self, attribs):                        # attribs is an ordered LIST of attrs [8, 14, 8, 11, 15, 9]
        self.check_eligibility(attribs)
        temp_output, clashes, rashes = [], [], []
        for a, bool_value in enumerate(self.combined_eligibility):
            if bool_value:
                temp_output.append(self.complete_race_class_list[a])
        for a in temp_output:
            tempo = tuple(a)
            rashes.append(tempo[:1])
            clashes.append(tempo[1:])
        # print('temp_output:', temp_output, '\n')    # this is our randomized value here and in filtered_elig
        clashes, rashes = list_to_string(list(set(clashes))), list(set(rashes))
        clashes.sort(), rashes.sort()
        class_output, race_output = [], []
        for a in clashes:
            class_output.append(a[0])
        for a in rashes:
            race_output.append(a[0])
        self.eligible_races = race_output
        self.eligible_classes = class_output
        self.eligible_races_classes = temp_output

    def filtered_eligibility(self, attribs, race_class_input):
        self.check_eligibility(attribs)
        temp_bool_insert = self.combined_eligibility[:]
        stringed_race_class = []
        for a in self.complete_race_class_list:
            temp_race_class, string_term = [a[0]], ''
            for b in range(len(a[1:])):
                string_term = string_term + a[b+1] + '/'
            string_term = string_term.rstrip('/')
            temp_race_class.append(string_term)
            stringed_race_class.append(temp_race_class)
        for bool_a in range(len(self.combined_eligibility)):
            if self.combined_eligibility[bool_a]:
                if race_class_input not in stringed_race_class[bool_a]:
                    temp_bool_insert[bool_a] = False
        temp_output, clashes, rashes = [], [], []           # from here on out it's identical to eligible_output()...
        for a in range(len(self.combined_eligibility)):
            if temp_bool_insert[a]:                         # ...except we're looking at the temp_bool_insert
                temp_output.append(self.complete_race_class_list[a])
        for a in temp_output:
            tempo = tuple(a)
            rashes.append(tempo[:1])
            clashes.append(tempo[1:])
        clashes, rashes = list_to_string(list(set(clashes))), list(set(rashes))
        clashes.sort(), rashes.sort()
        class_output, race_output = [], []
        for a in clashes:
            class_output.append(a[0])
        for a in rashes:
            race_output.append(a[0])
        self.eligible_races = race_output
        self.eligible_classes = class_output
        self.eligible_races_classes = temp_output

    def random_from_elig_rc(self):
        if len(self.eligible_races_classes) == 0:
            print("there are no eligible classes / 0-level output")  # should we randomize race for these?
            return
        else:
            rand_index = random.randrange(len(self.eligible_races_classes))
            return self.eligible_races_classes[rand_index]


# test_chump = list_o_classes()
# print('test chump: ', test_chump)


# DATAFRAME BASICS
#
# LOAD DATA INTO DATAFRAME:
# some_df = pd.read_csv("filename.csv")
#
# PARE DOWN TO SELECTED COLUMNS (BY COLUMN NUMBER):
# desired_columns = [0, 1, 2, 3, 4, 5, 6, 10, 26, 27, 28, 29, 30, 31, 32, 70, 71, 73, 74]
# pared_df = some_df[some_df.columns[desired_columns]]
#
# PARE DOWN TO SELECTED COLUMNS (BY COLUMN NAME):
# desired_columns = ['charclass', 'weightedprob', 'source']
# pared_df = some_df[desired_columns]                   # NOTE - THAT LIST IS INSIDE TWO SETS OF SQUARE BRACKETS HERE
#
# ADD A (DUPLICATE) COLUMN
# some_df['new_column'] = some_df['original_column']
#
# CONDITIONALLY MODIFY A COLUMN
# mask = some_df['conditional_column'] == 'trigger_value'
# some_df.loc[mask, 'replaced_value'] = min_df['replacement_value'] * 39
#
# PARE DOWN TO SELECTED ROWS (BY CELL VALUE):
# sliced_df = some_df[some_df['header_value'] == "-"]
#       OR
# sliced_df = some_df[some_df['header_value'] < 10]
#
# PLUCK A SINGLE VALUE FROM A DATAFRAME
# checked_value = corresponding_value_argument          # TERM (R0W) BEING SEARCHED FOR
# single_value = some_df.set_index('checked_column').loc[checked_value, 'result_column']
#
# CONVERT SELECTED COLUMN ELEMENTS INTO A LIST
# column_list = list(some_df.loc[some_df['checked_column'] == "-"]['column_grabbed'])
#
# CONVERT TWO COLUMNS INTO A DICT
# column_dict = dict(zip(some_df.column_header_1, race_df.column_header_2))
#

# ---------------------------------------------------------------------------
# OA frequency multiplier
# ---------------------------------------------------------------------------
# Controls how often Oriental Adventures races and classes appear during
# random generation relative to PH/UA content.
#
# Interpretation: non-OA entries receive weightedprob * _oa_multiplier,
# while OA entries keep their raw weightedprob.  At the default of 39 that
# gives OA entries roughly 1/40 (≈2.5%) of the total pool.
#
# Special sentinels:
#   _oa_multiplier == 0          → OA + Human only  (non-OA suppressed)
#   _oa_multiplier == float('inf') → non-OA + Human only  (OA suppressed)
#
# Human is always included regardless of direction, because it is the one
# race that exists in both PH and OA settings.
#
# Never modify _oa_multiplier directly; always call set_oa_multiplier() so
# that the full cache-invalidation cascade fires.
# ---------------------------------------------------------------------------

_oa_multiplier: float = 39.0    # default ≈ 2.5 %

def set_oa_multiplier(value: float) -> None:
    """Set the OA frequency multiplier and invalidate all dependent caches.

    Always call this instead of writing _oa_multiplier directly.  The full
    downstream cache chain is cleared so the next generation call picks up
    the new value cleanly.
    """
    global _oa_multiplier
    _oa_multiplier = value
    race_class_data.cache_clear()
    race_only_data.cache_clear()
    race_weights.cache_clear()
    weighted_multi.cache_clear()
    multiclass_prob.cache_clear()
    weighted_class.cache_clear()
    class_denominators.cache_clear()
    weighted_race.cache_clear()


@lru_cache(maxsize=10)
def race_class_data():
    min_df = pd.read_csv(get_resource_path("attributemins.csv"))    # loads the csv data into memory
    min_cols = [0, 1, 2, 3, 4, 5, 6, 10, 26, 27, 28, 29, 30, 31, 32, 70, 71, 73, 74]
    min_df = min_df[min_df.columns[min_cols]]           # creates a dataframe using only the specified columns
    min_df['modifiedfreq'] = min_df['weightedprob']     # creates a new column, 'modifiedfreq'
    is_oa    = min_df['source'] == 'OA'
    is_human = min_df['charclass'] == 'Human'
    if _oa_multiplier == 0:                             # OA + Human only: suppress all non-OA except Human
        min_df.loc[~is_oa & ~is_human, 'modifiedfreq'] = 0
    elif _oa_multiplier == float('inf'):                # non-OA + Human only: suppress all OA except Human
        min_df.loc[is_oa & ~is_human, 'modifiedfreq'] = 0
    else:                                               # normal case: scale non-OA entries upward
        min_df.loc[~is_oa, 'modifiedfreq'] = min_df['weightedprob'] * _oa_multiplier
    return min_df


@lru_cache(maxsize=10)
def race_only_data():
    min_df = race_class_data()
    return min_df[min_df['hum_base'] == "-"]  # creates a dataframe slice of races only


@lru_cache(maxsize=10)
def race_weights():                 # returns (('Aquatic Elf', ...), (39.0, ...)): every race and its weight
    race_df = race_only_data()      # cached because every random unit needs it, and pandas is slow
    return tuple(race_df['charclass']), tuple(race_df['modifiedfreq'])


def random_race():                  # returns a random race from weighted array
    races, weights = race_weights()
    return random.choices(races, weights=weights, k=1)[0]


@lru_cache(maxsize=30)              # accepts "Fighter/Magic User/Thief"
def weighted_multi(multiclass):     # returns 1,820.0 (which is mean probability * 39)
    min_df, multiclass, temp_list = race_class_data(), string_to_list(multiclass, "/"), []
    for ch_class in multiclass:
        temp_list.append(min_df.set_index('charclass').loc[ch_class, 'modifiedfreq'])
    return sum(temp_list)/len(temp_list)


@lru_cache(maxsize=150)             # accepts 'High Elf'
def multiclass_prob(race):          # returns 0.85
    min_df = race_class_data()
    return min_df.set_index('charclass').loc[race, 'multiprob']


@lru_cache(maxsize=150)             # accepts 'High Elf'
def weighted_class(race):           # returns {'single': {'Acrobat': 78.0, 'Assassin': 78.0, ...}, ...
    min_df = race_class_data()      # ... 'multiclass': {'Fighter/Magic User': 2223.0, ...}, 'multiclass_prob': 0.85}
    classlist = list(min_df.loc[min_df['charclass'] == race]['classes'])
    classlist, multi_class, single_class = string_to_list(classlist[0], ', '), [], []
    for a in classlist:
        multi_class.append(a) if "/" in a else single_class.append(a)
    multi_prob, single_dict, temp_df = min_df.set_index('charclass').loc[race, 'multiprob'], {}, min_df.copy()
    temp_df = temp_df[temp_df['hum_base'] != "-"]   # OTHERWISE IT INEXPLICABLY ADDS HENGEYOKAI: MONKEY AS CLASS OPTION
    temp_df['eligible'] = temp_df['charclass'].apply(lambda x: any([k in x for k in single_class]))     # boolean elig.
    temp_df = temp_df.loc[temp_df['eligible'], ['charclass', 'modifiedfreq']]
    single_dict, multi_dict = dict(temp_df.values), {}
    ninja_freq = min_df.set_index('charclass').loc['Ninja', 'modifiedfreq'] / 4
    for multiclass in multi_class:
        if race == 'Human' and 'Ninja' in multiclass:  # ninja combos bypass multiprob;
            single_dict[multiclass] = ninja_freq        # compete directly in single pool, equal share
        else:
            multi_dict[multiclass] = weighted_multi(multiclass)
    return {"single": single_dict, "multiclass": multi_dict, "multiclass_prob": multi_prob}


def random_class(race_is):                              # accepts 'High Elf', returns ['Fighter', 'Magic User']
    multi_rand, proportions = random.uniform(0, 1), weighted_class(race_is)
    single = {k: v for k, v in proportions["single"].items() if v > 0}
    multi = {k: v for k, v in proportions["multiclass"].items() if v > 0}
    if multi_rand > proportions["multiclass_prob"] or not multi:  # single-class, or no valid multi options
        final = random.choices(list(single.keys()), weights=single.values(), k=1)
    else:                                               # otherwise select from the proportional multi-dict
        final = random.choices(list(multi.keys()), weights=multi.values(), k=1)
    return string_to_list(final[0], "/")


@lru_cache(maxsize=150)
def class_denominators(race_is):                            # accepts 'Half-elf'
    proportions = weighted_class(race_is)                   # returns {'single': 7566.0, 'multi': 16009.5}
    return {'single': sum(proportions['single'].values()), 'multi': sum(proportions['multiclass'].values())}


@lru_cache(maxsize=150)
def return_eligible_races(ch_class):                        # accepts 'Illusionist'
    eligibility_object = IsEligible()                       # returns ['Gnome', 'Human']
    eligibility_object.filtered_eligibility((18, 18, 18, 18, 18, 18, 18), ch_class)
    return eligibility_object.eligible_races                # ...eligible_classes will return classes with a race input


@lru_cache(maxsize=150)
def weighted_race(ch_class):                                # accepts 'Illusionist'
    race_list, race_df, multi = return_eligible_races(ch_class), race_only_data(), "/" in ch_class
    if 'Ninja' in ch_class:         # weighted_class() puts Human's ninja combos in the single pool, so weigh them there
        multi = False               # (only Humans can take them, and Human's multiclass pool is empty: 0 / 0)
    race_dict = dict(zip(race_df.charclass, race_df.modifiedfreq))
    final_dict = {k: race_dict[k]
                  * (multiclass_prob(k) if multi else 1 - multiclass_prob(k))
                  / (class_denominators(k)['multi'] if multi else class_denominators(k)['single'])
                  for k in race_list}
    return final_dict                                       # returns {'Gnome': 0.12, 'Human': 1.6875001300578034}


def race_from_class(ch_class=''):                           # accepts 'Fighter/Illusionist', returns 'Gnome'
    display_class = list_to_string([ch_class])
    if len(ch_class) == 0:
        return random_race()
    else:
        multi_rand, prop = random.uniform(0, 1), weighted_race(display_class[0][0])
        return random.choices(list(prop.keys()), weights=prop.values(), k=1)[0]


@lru_cache(maxsize=200)
def _dual_class_attr_minimums(original: str, destination: str) -> dict:     # returns per-attribute minimums for combo
    # print(f"[DEBUG] computing mins for {original} -> {destination}")
    ord_attrs, orig_mins = ['Str', 'Int', 'Wis', 'Dex', 'Con', 'Cha', 'Com'], datalocus.minimums(original)
    dest_mins = datalocus.minimums(destination)         # rule 1: merges class minimums
    base = [max(o, d) for o, d in zip(orig_mins, dest_mins)]
    result = dict(zip(ord_attrs, base))
    # print(f"[DEBUG] base merged: {result}")
    for attr in datalocus.primary_attrs(original):      # rule 2: starting class primaries >= 15
        result[attr] = max(result[attr], 15)
    # print(f"[DEBUG] after origin primaries: {result}")
    for attr in datalocus.primary_attrs(destination):   # rule 3: destination class primaries >= 17
        result[attr] = max(result[attr], 17)
    # print(f"[DEBUG] final: {result}")
    return result                                       # returns dict keyed by attribute name {'Str': 15, 'Int': 9,...}


def dual_class_eligible(original: str, destination: str, attributes: dict, alignment: str,
                        race: str) -> bool:                                 # normal dual-classing only; Bard track rules
                                                                            # live in bard_eligible() / bard_track_eligible()
    # print(f"[DEBUG] alignment='{alignment}'")
    # print(f"[DEBUG] dest_permitted={datalocus.class_alignment_restrictions(destination)}")
    if race not in ('Human', 'Half-elf'):                                   # either Human or Half-elf
        return False
    if race == 'Half-elf':                                                  # Half-elves dual-class only via the Bard track
        return False
    if not datalocus.primary_attrs(original):                               # origin class must have a primary attribute
        return False
    if not datalocus.primary_attrs(destination):                            # destination must have a primary attribute
        return False
    if destination not in datalocus.dual_class_destinations(original):      # destination must be legal given origin
        return False
    # print(f"[DEBUG] passed race/primary gates")
    # print(f"[DEBUG] destinations for {original}: {datalocus.dual_class_destinations(original)}")
    # print(f"[DEBUG] {destination} in destinations: {destination in datalocus.dual_class_destinations(original)}")
    minimums = _dual_class_attr_minimums(original, destination)
    for attr, minimum in minimums.items():                                  # attribute meet minimums for both classes
        if attributes.get(attr, 0) < minimum:
            return False
    orig_permitted = set(datalocus.class_alignment_restrictions(original))  # alignment legal for both classes
    dest_permitted = set(datalocus.class_alignment_restrictions(destination))
    if alignment not in orig_permitted:
        return False
    if alignment not in dest_permitted:
        return False
    return True


BARD_TRACK_ALIGNMENTS = set(datalocus.class_alignment_restrictions('Bard'))


def bard_track_eligible(original: str, attributes: dict, alignment: str,
                        race: str, level: int) -> bool:
    """Return True if a character qualifies to enter the bard career path.

    Gates: Human or Half-elf, partially-neutral alignment, Bard attribute
    minimums, Fighter level 5–7 (first transition window).
    Used by dual_class_decision(), below.
    """
    if original != 'Fighter':
        return False
    if race not in ('Human', 'Half-elf'):
        return False
    if alignment not in BARD_TRACK_ALIGNMENTS:
        return False
    if not bard_eligible(attributes):
        return False
    if not (5 <= level <= 7):
        return False
    return True


def dual_class_options(original: str, attributes: dict,     # returns all valid destination classes for a given origin
                       alignment: str, race: str) -> list:
    # print(f"[DEBUG] dual_class_destinations('{original}')={datalocus.dual_class_destinations(original)}")
    return [dest for dest in datalocus.dual_class_destinations(original)    # empty list means no valid options
            if dual_class_eligible(original, dest, attributes, alignment, race)]


def dual_class_transition_prob(ch_class: str, level: int) -> float:     # returns NPC per-level transition probability
    probs = datalocus.dual_class_probs(ch_class)
    if not probs or level < 1 or level > len(probs):
        return 0.0                                                      # returns a zero for level 1 or 'out of range'
    return probs[level - 1]


_ATTR_KEYS = ('Str', 'Int', 'Wis', 'Dex', 'Con', 'Cha', 'Com')


def bard_mins() -> dict:
    """Return Bard attribute minimums as a dict, sourced from attributemins.csv via datalocus."""
    return dict(zip(_ATTR_KEYS, datalocus.minimums('Bard')))


def bard_eligible(attributes: dict) -> bool:
    """Return True if attributes meet all Bard career-path minimums.

    Used at character creation (to decide whether a Fighter can be on the
    bard track) and again at each transition point (Fighter->Thief,
    Thief->Bard).  Bard minimums are the sole eligibility gate for both
    transitions -- normal dual-class destination minimums do not apply.
    Minimums are sourced from attributemins.csv (columns B:H for 'Bard').
    """
    return all(attributes.get(attr, 0) >= minimum
               for attr, minimum in bard_mins().items())


# ---------------------------------------------------------------------------
# The dual-class decision
# ---------------------------------------------------------------------------
# The one place that says what a character may become at a given level, and how likely it is.  The picker shows
# decision.options; automatic promotion and generation call decision.roll().  Spec: claude/bard-track-spec.md
# ---------------------------------------------------------------------------

FIGHTER_TO_BARD_ODDS = {5: 0.60, 6: 0.60, 7: 1.0}               # entering the Bard track, by Fighter level
THIEF_TO_BARD_ODDS = {5: 0.50, 6: 0.50, 7: 0.50, 8: 1.0}        # finishing it, by Thief level


class DualClassDecision(NamedTuple):
    normal: tuple = ()              # ordinary destinations, such as ('Cleric', 'Thief'); never includes Bard
    normal_odds: float = 0.0        # the chance that one of them is taken at this level
    bard: bool = False              # True if the Bard track can be entered, or finished, at this level
    bard_odds: float = 0.0          # the chance of that, if no ordinary destination was taken first

    @property
    def options(self) -> list:      # what the picker offers; an empty list means not eligible
        return list(self.normal) + (['Bard'] if self.bard else [])

    def roll(self) -> Optional[str]:                            # a destination, or None to stay put
        if self.normal and self.normal_odds > 0 and random.random() < self.normal_odds:
            return random.choice(self.normal)                   # (1) closes the Bard path
        if self.bard and random.random() < self.bard_odds:      # (2) a separate roll
            return 'Bard'
        return None


def dual_class_decision(char, level=None, attributes=None) -> DualClassDecision:
    """Return what char may become at this level, with these scores (its own, unless others are given).

    A designated Bard is only ever offered Bard.  One who misses the minimums gets no option at that level and is
    checked again at the next, until the window closes (owner ruling, 2026-12-28)."""
    level = int(char.level[0]) if level is None else level      # the active class's; a former class is listed second
    attributes = char.attributes if attributes is None else attributes
    committed = char.intended_class == 'Bard'
    if char.former_classes:                                     # only a Bard-track Thief can change class again
        if (committed and len(char.former_classes) == 1 and 'Thief' in char.classes
                and level in THIEF_TO_BARD_ODDS and bard_eligible(attributes)):
            return DualClassDecision(bard=True, bard_odds=THIEF_TO_BARD_ODDS[level])
        return DualClassDecision()
    if len(char.classes) != 1 or level < 2:
        return DualClassDecision()
    original = char.classes[0]
    normal = () if committed else tuple(dual_class_options(original, attributes, char.alignment, char.race))
    bard = bard_track_eligible(original, attributes, char.alignment, char.race, level)
    return DualClassDecision(normal, dual_class_transition_prob(original, level) if normal else 0.0,
                             bard, FIGHTER_TO_BARD_ODDS[level] if bard else 0.0)


# char_classes = ()
# print(race_from_class(char_classes))

# NOT IN USE (generates a list of all permissible race/class combinations)
def list_o_classes():
    races_and_classes = []
    with open(get_resource_path('attributemins.csv')) as mins:
        for row in csv.reader(mins):
            if row[71] != '-' and row[71] != 'classes':         # eliminates class rows and header (we only want races)
                temp_race = row[0]                              # assigns persistent race value for upcoming FOR loop
                class_list = string_to_list(row[71], ', ')      # converts classes-permitted-by-race STRING to LIST...
                for a in class_list:
                    carrier_list = [temp_race]
                    carrier_list.extend(string_to_list(a, '/'))
                    races_and_classes.append(carrier_list)      # ...and adds it to the permissible combos list
    return races_and_classes                                    # [['Aquatic Elf', 'Fighter'], ['Aquatic Elf', Thief'],.


# NOT IN USE (this is the original version of weighted_class())
@lru_cache(maxsize=150)         # min_df has 19 fields: charclass, hum_base, source, classes, weightedprob & multiprob
def single_class_dicts(race):   # charclass is race and class, hum_base separates r/c, classes is pre-race eligible...
    min_df = race_class_data()  # ...wp = human: 360, mp = elf: 0.85 (plus rac/cla minimums and racial bonuses
    classlist = list(min_df.loc[min_df['charclass'] == race]['classes'])    # grabs cs 'classes' field for current race
    classlist, multi_class, single_class = string_to_list(classlist[0], ', '), [], []   # converts cs string to list
    for a in classlist:
        multi_class.append(a) if "/" in a else single_class.append(a)       # parses classes into multi- and single-
    multi_prob, single_dict, multi_dict = min_df.set_index('charclass').loc[race, 'multiprob'], {}, {}
    for ch_class in single_class:
        single_dict[ch_class] = min_df.set_index('charclass').loc[ch_class, 'modifiedfreq']
    for mu_class in multi_class:
        multi_dict[mu_class] = weighted_multi(mu_class)
    return {"single": single_dict, "multiclass": multi_dict, "multiclass_prob": multi_prob}
