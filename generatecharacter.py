from bisect import bisect_right
from functools import lru_cache
import random
import datalocus


def roll(a):  # rolls a single die of "a" sides
    return random.randrange(1, a + 1)


def display_classes(ch_classes, dual_class=None):
    """Convert class list to a displayable string.

    Single / multiclass: sorted alphabetically, slash-separated.
        ['Fighter', 'Thief'] -> 'Fighter/Thief'

    Dual-class: reverse-chronological (destination first), pipe-separated.
    Original class gets an asterisk when still inactive (pre-crossover).
        active classes=['Thief'], original='Fighter', pre-crossover -> 'Thief|Fighter*'
        active classes=['Thief','Fighter'], original='Fighter', post -> 'Thief|Fighter'
    """
    if dual_class is None:
        return '/'.join(sorted(ch_classes))
    destination = dual_class['destination']
    original    = dual_class['original']
    crossed     = original in ch_classes        # post-crossover: original reinserted
    orig_label  = original if crossed else original + '*'
    return '{}|{}'  .format(destination, orig_label)


def display_level(levels, dual_class=None):
    """Convert level list to a displayable string.

    Single / multiclass: slash-separated, order matches classes list.
        [4, 5] -> '4/5'

    Dual-class: pipe-separated, destination level first.
        [6, 5] where classes=['Thief','Fighter'] -> '6|5'
    """
    if dual_class is None:
        return '/'.join(str(lv) for lv in levels)
    # levels list is [destination_level, original_level] post-crossover,
    # or [destination_level] pre-crossover (original level lives in dual_class dict).
    dest_level = levels[0]
    orig_level = dual_class['original_level']
    return '{}|{}'  .format(dest_level, orig_level)


# regarding attributes.py, here are some improvements we could make down the road
#   a) switch the csv calls to serialized calls (pickle or json)
#   b) we could flatten out a lot of these nested conditionals via zip re-ordering
#   c) upgrade the RNG
#   d) a longitudinal analysis tool (hit points per level per class, for instance)
#
# 1) need a mechanism to prevent 0-hp leveling events with negative constitution, except do we though? I kinda like it
#       Barbarian max wis isn't coded in anywhere (unnecessary?)
# 2) strict by-level character generation
# 3) INTERFACE
#   COMPLETE [attribute methods III, IV & V]
#   COMPLETE [universal path to main menu]
#   COMPLETE [path to method screen from character sheet]
#   COMPLETE [character sheet ADD button made context sensitive]
#   COMPLETE [all-purpose re-roll button]
#   COMPLETE [add racial bonus info to the header]
#   COMPLETE [collapse frame/label names in header routines]
#   COMPLETE [need level/gender dropdowns for all methods]
#   COMPLETE [bug: name-level hps aren't removed (or awarded?) on the first level lost/gained]
#   COMPLETE [replace FOR loops with comprehensions]
#   COMPLETE [view party in methods screen]
#   COMPLETE [convert character sheet party names to buttons]
#   COMPLETE [add a level button in method V]
#   COMPLETE [separate name() and add() methods]
#   COMPLETE [the party member buttons made inactive during name() and order() events]
#   COMPLETE [char_sheet hotkeys only active when char_sheet is active]
#   COMPLETE [add weightedness to the multi-class determination]
#   COMPLETE [get selectclass.py to run faster]
#   COMPLETE [make the race-to-class determination reversible (class-to-race)]
#   COMPLETE [get csv checks going at a higher level so in-memory version can be preserved during bulk events}
#   COMPLETE [level range routines for full party & bulk generation]
#   COMPLETE [determine primary display method for full party generation]
#   COMPLETE [deal with 0-level units (currently throwing an error on level checks)]
#   COMPLETE [bulk generation method VI]
#   COMPLETE [need to pack bulk frame and label(s)]
#   COMPLETE [result fields (means, medians, etc)]
#   COMPLETE [right align and background colors in results fields]
#   COMPLETE [rounding in results field]
#   COMPLETE [create a method for generating vulgar fractions]
#   COMPLETE [class & race breakouts, cluster min results]
#   COMPLETE [for hp, age, height and weight, let's have it cluster values at the top and bottom (< 3, > 16)]
#   COMPLETE [void out the two blank buttons in bulk_buttons()]
#   COMPLETE [need to refresh bulk_outcome on result button clicks]
#   COMPLETE [fixed high elf median weight value / bad rstrip on round numbers]
#   COMPLETE [pop out the string tool from self.element_count() (it's now called from the parent)]
#   COMPLETE [pop out the clustering routine (same, though we now need access to the full element count)]
#   COMPLETE [pass sorted dictionaries back to the parent]
#   COMPLETE [pass forward the current center point]
#   COMPLETE [update the clustering method to accept variable center-points]
#   COMPLETE [build placeholder clustering buttons / assign button method(s)]
#   COMPLETE [add expansion/navigation to clustered results]
#   COMPLETE [remove case sensitivity from hotkeys]
#   COMPLETE [implement create_main_menu method in all locations]
#   COMPLETE [remove_party_member isn't working properly with multi-unit parties in methods I through V]
#   COMPLETE [add path from character sheet to party and vice versa]
#   COMPLETE [add file management functionality]
#   COMPLETE [add a reorder button to the view party screen in bulk party gen]
#   COMPLETE [confirmation window on quit / escape_function()]
#   COMPLETE [display selected class in method V]
#   COMPLETE [display method (I through VI) in interim screens]
#   COMPLETE [pop out the legend in the party comp pie chart to make the fonts match]
#   COMPLETE [Alignment (a prerequisite for evaluating valid dual-class combinations)]
#   COMPLETE [catalog all the different frame and label parameters (for pop-out)]
#   COMPLETE [pop out global UI/UX settings]
#   COMPLETE [catalog all locations where display_text[0] is updated]
#   COMPLETE [convert messaging out to an event-driven system (added-to-party, level up, level down, wight)]
#   COMPLETE [introduce event system]
#   COMPLETE [extract Party into a domain class]
#   COMPLETE [replace display_text[0] with log system]
#   COMPLETE [get wights working, ideally circumventing the rest of the create character steps]
#   COMPLETE [standardize the 'size' field, converting to letter size (S/M/L), height/length, weight]
#   COMPLETE [MM stat blocks: convert mutations to emit events / make Tkinter reactive]
#   COMPLETE [stat blocks from MM, MM2 and FF]
#   COMPLETE [dual-classing: settle on logic for storing legacy xp]
#   COMPLETE [dual-classing: settle on logic for storing legacy hp]
#   COMPLETE [define character sheet method/button for dual-classing]
#   COMPLETE [establish logic for dual-classing in NPCs]
#   COMPLETE [insert dual-classing toggle in bulk unit generator and party maker]
#   COMPLETE [remove monsters.json destroyer from test.py (TearDown())]
#   COMPLETE [destination picker: dual-class buttons in char sheet need to allow for class choice]
#   CANCELED [thief-acrobat (as prestige class, similar to knights, option for mid-level thieves)]
#   COMPLETE [review new methods in character.py code]
#   COMPLETE [module schema]
#   COMPLETE [0-level units - fix age calculations (under 10 y/o)]
#   COMPLETE [0-level units - establish default attribute blocks]
#   COMPLETE [refactor character.py's calculate_level() method]
#   COMPLETE [fix auto-dual-classing toggle placement in bulk, party maker and character sheet]
#   COMPLETE [Bard eligibility and implementation]
#   COMPLETE [on/off toggle for OA/UA and frequency slider for OA]
#   COMPLETE [psionic eligibility / calculate psionic strength]
#   COMPLETE [ test the new "headless" code]
# 6) figure out storage/equipment fields
#   a)	csv all armor
#   b)  csv all weapons
#   c)  currency
#   d)	weapon proficiencies
# 7) special abilities
#   a)	csv all spells
#   b)  logic for spells per level
#   c)	race/class abilities (including multi-attack)
#   d)	thief-like abilities
#   e)	psionics
#   f)	nonlethal melee
#   g)	miscellaneous ability/resistance definitions
#   h)	languages
# 8) combat engine
#   a) melee weapons
#   d) missile weapons
#   e) martial arts

def clip_surplus_dict(race, attrs, excess):  # nips the tops off attributes above racial maximum
    ord_attrs, rac_max = ['Str', 'Int', 'Wis', 'Dex', 'Con', 'Cha', 'Com'], datalocus.racial_maximums(race)
    temp_excess = dict(zip(ord_attrs, rac_max))
    temp_excess['Wis'] = 25
    for k, v in temp_excess.items():
        temp_excess[k] = attrs[k] - temp_excess[k]
        if temp_excess[k] < 0:
            temp_excess[k] = 0
        attrs[k] -= temp_excess[k]      # trims attributes
        excess[k] += temp_excess[k]     # updates excess
    return


def bonus_check(cha_class, atts):                   # checks eligibility for 10% xp boost
    minimums = datalocus.xp_bonus_check(cha_class)  # min atts for 10% xp bonus / [-1, -1, 16, -1, -1, -1, -1]
    return all(att >= min_att for att, min_att in zip(atts, minimums) if min_att > 0)   # FALSE if any att is below min


def return_xp(ch_class):            # returns the complete list of xp thresholds for the input character class
    xpvalues = datalocus.return_xp(ch_class)
    return xpvalues[0][2:28]        # ['0', '1500', '3000', ...]


def next_xp(classes, levels, attrs, diff=0):                                            # returns impending thresholds
    xpvalues, number_of_classes, attrs_list = [], len(classes), list(attrs.values())
    for a in range(number_of_classes):                                                  # diff = -1 is most recent
        subsequent_threshold = int(return_xp(classes[a])[levels[a] + diff])             # diff = 0 is imminent threshold
        xpvalues.append(subsequent_threshold * number_of_classes)                       # diff = 1 is 2 levels up, etc
        if bonus_check(classes[a], attrs_list) is True:
            xpvalues[a] = xpvalues[a] * 10 / 11
    return xpvalues                                                                     # [7272.7, 12000]


# test_class = ['Fighter', 'Cleric']
# test_level = [2, 3]
# test_attrs = {'Str': 17,'Int': 7, 'Wis': 13, 'Dex': 10, 'Con': 14, 'Cha': 9, 'Com': 6}
# print(next_xp(test_class, test_level, test_attrs, -1))


def increment_xp(classes, levels, xp, atts):                    # increments levels until all xp are spent
    number_of_classes, attrs_list = len(classes), list(atts.values())
    thresholds = [return_xp(ch_class) for ch_class in classes]
    bonuses = [bonus_check(ch_class, attrs_list) for ch_class in classes]

    def impending(a):                                           # the same sum as next_xp(), for one class.  Thresholds
        threshold = int(thresholds[a][levels[a]]) * number_of_classes   # and bonuses can't change on the way up, so they're
        return threshold * 10 / 11 if bonuses[a] else threshold     # looked up once, not at every level

    temp = [impending(a) for a in range(number_of_classes)]
    while min(temp) <= xp:
        lowest = temp.index(min(temp))
        levels[lowest] += 1                                     # Modifies levels[]
        temp[lowest] = impending(lowest)
    return [min(temp), classes[temp.index(min(temp))]]          # ...and returns the impending level threshold


def flatten(hp_batches, divisor=None):                          # adds up the elements in nested HP list(s)
    temp = 0
    for hp_batch in hp_batches:
        for value in hp_batch:
            temp += value
    if divisor is None:
        divisor = len(hp_batches) - 1
    return round(temp / divisor)


def generate_level(attrs, ch_classes, race, xp, excess):        # creates and updates levels and xp thresholds
    levels, final = [], {}
    for a in range(len(ch_classes)):
        levels.append(0)
    clip_surplus_dict(race, attrs, excess)
    if ch_classes[0] == "0-level":
        final['next_level'] = ["not applicable", "0-level"]
    else:
        next_level = increment_xp(ch_classes, levels, xp, attrs)
        final['next_level'] = next_level
        final['level'] = levels
    return final


def pc_xp(level):                                               # returns a randomized xp value for a given level
    base, increments = datalocus.return_xp("MeanSum"), datalocus.return_xp("MeanDif")
    base, increments = base[0][1:28], increments[0][2:28]       # note the differing start points
    value = int(base[level]) + roll(int(increments[level]))     # this is to turn increments[level + 1] to [level]
    return value


@lru_cache(maxsize=1)
def _ageing_marks():                                            # the same MeanSum values impending_mean_xp() uses
    return tuple(int(mark) for mark in datalocus.return_xp("MeanSum")[0][2:28])


def ageing_marks_passed(career_xp):                             # a character ages a year at each mark it passes
    return bisect_right(_ageing_marks(), career_xp)


def impending_mean_xp(xp):                                      # returns the subsequent mean xp threshold (an integer)
    base = datalocus.return_xp("MeanSum")                       # these values are used to increment age in character.py
    base = base[0][2:28]
    for a in base:
        if xp < int(a):
            return a


# not in use
# character_dict = {'Race': [], 'Class': [], 'hp': [], 'Str': [], 'Int': [], 'Wis': [], 'Dex': [], 'Con': [], 'Cha': [],
#                   'Com': []}


# def make_character(gender, race, xp, ch_classes):
#     bundled_atts = attributes.methodvi(race, ch_classes)
#     final = generate_level(bundled_atts, ch_classes, race, xp)
#     final['hp'] = hitpoints.generate_hp(final['classes'], final['levels'], final['attributes'][4])
#     final['size'] = heightweight.size(race, gender)
#     display_attributes(final)
#     character_dict['Race'].append(final['race'])
#     character_dict['Class'].append(final['display_classes'])
#     character_dict['hp'].append([flatten(final['hp'])])
#     character_dict['Str'].append(final['attributes'][0])
#     character_dict['Int'].append(final['attributes'][1])
#     character_dict['Wis'].append(final['attributes'][2])
#     character_dict['Dex'].append(final['attributes'][3])
#     character_dict['Con'].append(final['attributes'][4])
#     character_dict['Cha'].append(final['attributes'][5])
#     character_dict['Com'].append(final['attributes'][6])
#     return final


# make_character("male", "Mountain Dwarf", pc_xp(4), ["Fighter", "Cleric"])


# for individuals in range(10):
#     race = selectclass.random_race()
#     make_character("male", race, pc_xp(3), selectclass.random_class(race))


# print("Str: "+str(round(sum(character_dict['Str'])/len(character_dict['Str']), 2)))
# print("Int: "+str(round(sum(character_dict['Int'])/len(character_dict['Int']), 2)))
# print("Wis: "+str(round(sum(character_dict['Wis'])/len(character_dict['Wis']), 2)))
# print("Dex: "+str(round(sum(character_dict['Dex'])/len(character_dict['Dex']), 2)))
# print("Con: "+str(round(sum(character_dict['Con'])/len(character_dict['Con']), 2)))
# print("Cha: "+str(round(sum(character_dict['Cha'])/len(character_dict['Cha']), 2)))
# print("Com: "+str(round(sum(character_dict['Com'])/len(character_dict['Com']), 2)))