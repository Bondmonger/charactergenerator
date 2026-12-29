"""Bulk Test statistics: what a sample of generated characters looks like.

Both programs use this: the desktop's Bulk Test (characterinterface.py) and the web version's Bulk Maker (webapp.py).
Each only decides how to draw it.  No tkinter, no web code.

A BulkSample keeps counts and statistics, not the characters themselves.  Every unit generated is counted,
0-level units and wights included (owner ruling: anomalies to display, never errors).
"""

from collections import Counter
from functools import lru_cache

import numpy as np

import selectclass

ANY = 'ANY'
GENDERS = [ANY, 'male', 'female']
PAGE_LINES = 22                                         # lines in a breakdown, as on the desktop
PAGE_STEP = 20                                          # its first and last lines may be FEWER / GREATER THAN

# key, label, unit shown after the statistics, True if the breakdown sorts by share instead of by value.
# None is a blank line.
ROWS = [
    ('level', 'level:', '', False),
    ('hp', 'hitpoints:', '', False),
    ('ac', 'armor class:', '', False),
    ('thac0', 'thac0:', '', False),
    ('movement', 'movement rate:', '"', False),
    ('age', 'age:', '', False),
    ('height', 'height:', '"', False),
    ('weight', 'weight:', '', False),
    ('psionics', 'psionic strength:', '', True),        # statistics for psionic units; breaks down psionic or not
    None,
    ('Str', 'strength:', '', False),
    ('Int', 'intelligence:', '', False),
    ('Wis', 'wisdom:', '', False),
    ('Dex', 'dexterity:', '', False),
    ('Con', 'constitution:', '', False),
    ('Cha', 'charisma:', '', False),
    ('Com', 'comeliness:', '', False),
    None,
    ('class', 'class breakout', '', True),
    ('race', 'race breakout', '', True),
    ('gender', 'gender breakout', '', True),
    ('alignment', 'alignment breakout', '', True),
]
ROW_KEYS = [row[0] for row in ROWS if row is not None]
BREAKOUTS = ('class', 'race', 'gender', 'alignment')    # words, not numbers: no statistics
_LABELS = {row[0]: row[1] for row in ROWS if row is not None}
_BY_SHARE = {row[0]: row[3] for row in ROWS if row is not None}


# ===========================================================================
# FILTERS
# ===========================================================================

@lru_cache(maxsize=1)
def _sources():                                         # {'High Elf': 'PH', 'Samurai': 'OA', ...}
    data = selectclass.race_class_data()
    return dict(zip(data['charclass'], data['source']))


def allowed_by_blend(name, oa_frequency):
    """False for a race or class ('Fighter' or 'Fighter/Thief') that this OA blend switches off.

    Only the extremes do that: 0% (infinity) removes everything from OA, and 100% (0) everything else.
    Human belongs to both.  This mirrors selectclass.race_class_data(), and test.py checks that they agree."""
    if name in (ANY, 'Human'):
        return True
    from_oa = ['OA' == _sources()[part] for part in name.split('/')]
    if oa_frequency == float('inf'):
        return not any(from_oa)
    return all(from_oa) if oa_frequency == 0 else True


@lru_cache(maxsize=2000)
def filter_choices(race=ANY, charclass=ANY, oa_frequency=1.0):
    """Return (races, classes) for the two dropdowns.  Each starts with ANY and is narrowed by the other,
    and by the OA blend at 0% and 100% (owner ruling, 2026-12-27).  Every choice left can be generated."""
    def eligible(other):
        checker = selectclass.IsEligible()
        if other == ANY:
            checker.eligible([18] * 6)
        else:
            checker.filtered_eligibility([18] * 6, other)
        return checker

    def allowed(names):
        return [ANY] + [name for name in names if allowed_by_blend(name, oa_frequency)]
    return allowed(eligible(charclass).eligible_races), allowed(eligible(race).eligible_classes)


def reset_switched_off(config):
    """Set the bulk race and class back to ANY if the OA blend switches them off, so the sample can be generated.
    Returns what was dropped, such as [('race', 'High Elf')]."""
    dropped = []
    if not allowed_by_blend(config.bulk_race, config.oa_frequency):
        dropped.append(('race', config.bulk_race))
        config.set_bulk_race(ANY)
    if not allowed_by_blend(config.bulk_charclass, config.oa_frequency):
        dropped.append(('class', config.bulk_charclass))
        config.set_bulk_charclass(ANY)
    return dropped


# ===========================================================================
# FORMATTING
# ===========================================================================

def level_text(value):
    """An average level as the desktop shows it: 3.33 is 3⅓, 3.5 is 3½, 3.67 is 3⅔."""
    whole, excess = int(value), value % 1
    fraction = '' if excess == 0 else '⅓' if excess < 0.4 else '½' if excess < 0.6 else '⅔'
    return fraction if fraction and not whole else f'{whole}{fraction}'


def _number_text(value):                                # whole numbers plain, anything else to two places
    return str(int(value)) if value % 1 == 0 else f'{value:.2f}'


def statistics(values):
    """Return [mean, median, minimum, maximum] as text, or four Nones if there is nothing to measure."""
    if not values:
        return [None] * 4
    return [f'{np.mean(values):.3f}'] + [_number_text(value) for value in
                                         (float(np.median(values)), min(values), max(values))]


def page_bounds(start, count, delta=0):
    """Return the first and last line of a page, counting from 1: (25, 78, 15) gives (40, 61)."""
    start = start + delta if start > -delta else 1
    if start + PAGE_LINES - 1 > count:
        start = count - PAGE_LINES + 1
    start = max(start, 1)
    return start, min(start + PAGE_LINES - 1, count)


# ===========================================================================
# THE SAMPLE
# ===========================================================================

def _measure(char):                                     # one unit's value for every row
    values = {
        'level': sum(char.level) / len(char.level), 'hp': char.hp, 'ac': 10 + char.calculate_ac(),
        'thac0': 20 + char.calculate_thaco(), 'movement': char.class_movement(), 'age': char.age[0],
        'height': char.size[0], 'weight': char.size[1],
        'psionics': getattr(char, 'psionic_strength', 0), 'class': char.display_class or '-',
        'race': char.race, 'gender': char.gender, 'alignment': char.alignment,
    }
    values.update((name, char.attributes.get(name)) for name in ('Str', 'Int', 'Wis', 'Dex', 'Con', 'Cha', 'Com'))
    return values


class BulkSample:
    """The statistics for one sample.  With no characters it is an empty report: every row, no values."""

    def __init__(self, characters=()):
        measured = [_measure(char) for char in characters]
        self.size = len(measured)
        columns = {key: [unit[key] for unit in measured] for key in ROW_KEYS}
        measurements = {key: [v for v in values if v is not None]
                        for key, values in columns.items() if key not in BREAKOUTS}
        measurements['psionics'] = [strength for strength in columns['psionics'] if strength > 0]
        self._statistics = {key: statistics(values) for key, values in measurements.items()}
        columns['psionics'] = ['psionic' if strength > 0 else 'non-psionic' for strength in columns['psionics']]
        self._lines = {key: self._count(key, values) for key, values in columns.items()}

    @staticmethod
    def _count(key, values):
        """Return [(text, units), ...], sorted by value or, for breakouts and psionics, by share."""
        counts = Counter(values)                        # a missing value (None) is counted too, last
        lines = sorted(counts.items(), key=lambda item: (item[0] is None, item[0] if item[0] is not None else 0))
        if _BY_SHARE[key]:
            lines.sort(key=lambda item: item[1], reverse=True)
        text = level_text if key == 'level' else str
        return [('-' if value is None else text(value), units) for value, units in lines]

    def rows(self):
        """The left side of the report: 22 rows, with None for a blank line."""
        report = []
        for row in ROWS:
            if row is None:
                report.append(None)
                continue
            key, label, unit, _ = row
            values = self._statistics.get(key)          # None for the breakouts, which have no statistics
            report.append({'key': key, 'label': label, 'statistics': None if values is None else
                           [None if value is None else value + unit for value in values]})
        return report

    def breakdown(self, key, start=None):
        """The right side: up to 22 lines of one row's values and their shares, from line `start`.

        With no start it opens at the top if sorted by share, otherwise in the middle.
        'above' and 'below' are the OTHER or FEWER / GREATER THAN lines that take the place of the page's
        first and last lines when there is more to see.  Each carries the start of the page it leads to."""
        lines, count = self._lines[key], len(self._lines[key])
        by_share = _BY_SHARE[key]
        if start is None:
            start = 1 if by_share else count // 2 - 10
        first, last = page_bounds(start, count)

        def share(units):
            return f'{100 * units / self.size:.1f}%'

        shown = [{'share': share(units), 'value': value} for value, units in lines[first - 1:last]]
        above = below = None
        if first > 1:
            above = {'share': share(sum(units for _, units in lines[:first])),
                     'label': 'OTHER' if by_share else f'FEWER THAN {lines[first][0]}',
                     'start': page_bounds(first, count, -PAGE_STEP)[0]}
            shown = shown[1:]
        if last < count:
            below = {'share': share(sum(units for _, units in lines[last - 1:])),
                     'label': 'OTHER' if by_share else f'GREATER THAN {lines[last - 2][0]}',
                     'start': page_bounds(first, count, PAGE_STEP)[0]}
            shown = shown[:-1]
        return {'key': key, 'label': _LABELS[key], 'above': above, 'lines': shown, 'below': below}
