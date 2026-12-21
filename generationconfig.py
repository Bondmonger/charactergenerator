"""Headless generation configuration — Phase 2 of the headless refactor.

Owns every generation knob previously scattered across widget-held state in
characterinterface.py (self.level, self.gender, self.minmaxlevel,
self.bulk_attributes, dual_class_var, oa_freq_var).  Domain generators and
the service layer consume a GenerationConfig; UI widgets merely read and
write it.  No tkinter, no UI imports.

Design rulings (project owner, this session):
  * level is a SINGLE global value shared by individual generation
    (Methods I-VI / reroll) and bulk generation.  It follows the user
    between screens.  It remains an XP budget, not a target level.
  * dual_class_enabled is a single global toggle meaning "generation and
    leveling logic MAY take eligible units dual-class."  It governs
    creation-time simulation in all automated contexts and (Phase 4)
    probabilistic promotion on interactive level events.  It never gates
    the manual dual-class action, which is always available on eligible
    units.
  * oa_frequency stores the canonical multiplier float; display labels are
    presentation-side lookups (OA_BLEND_OPTIONS).  Setting it goes through
    selectclass.set_oa_multiplier() so the cache-invalidation cascade
    fires (see selectclass.py commentary — never write _oa_multiplier
    directly).
"""

import selectclass


# ---------------------------------------------------------------------------
# OA blend presentation table
#
# Canonical label -> multiplier mapping for the "OA blend:" control.
# Implements the pending label fix from the project brief: endpoints are
# plain "0%" / "100%" (no "only" language), ordered 0% first, 100% last.
# The middle options are unchanged.  Multiplier semantics are defined in
# selectclass.py: float('inf') suppresses OA entirely, 0.0 suppresses
# non-OA entirely, 39.0 yields the default ~2.5% OA share.
# ---------------------------------------------------------------------------

OA_BLEND_OPTIONS = {
    "0%":             float('inf'),
    "1%":             99.0,
    "2.5% (default)": 39.0,
    "10%":            9.0,
    "50%":            1.0,
    "100%":           0.0,
}

OA_BLEND_ROW_LABEL = "OA blend:"

DEFAULT_OA_LABEL = "2.5% (default)"

LEVEL_OPTIONS = list(range(1, 17))          # shared by every level dropdown
SAMPLESIZE_OPTIONS = [125, 250, 500, 1000, 2000, 4000, 8000, 16000]
GENDER_OPTIONS = ["random", "male", "female"]


class GenerationConfig:
    """Single owner of all generation knobs.  One instance per session."""

    def __init__(self):
        self.level = 1                      # global XP-budget level (individual + bulk)
        self.gender = "random"              # individual generation gender
        self.min_level = 1                  # party generation range
        self.max_level = 1
        self.dual_class_enabled = True      # global "may go dual-class" flag
        # bulk-only filters
        self.bulk_race = "ANY"
        self.bulk_charclass = "ANY"
        self.bulk_gender = "ANY"
        self.samplesize = 1000
        # OA blend — mirror of the engine value; authoritative copy lives in
        # selectclass and is kept in sync via set_oa_frequency()
        self._oa_frequency = OA_BLEND_OPTIONS[DEFAULT_OA_LABEL]

    # ------------------------------------------------------------------ level

    def set_level(self, level) -> None:
        self.level = int(level)

    def set_min_level(self, level) -> None:     # clamp logic relocated from
        self.min_level = int(level)             # minlevelset()/maxlevelset()
        if self.max_level < self.min_level:
            self.max_level = self.min_level

    def set_max_level(self, level) -> None:
        self.max_level = int(level)
        if self.min_level > self.max_level:
            self.min_level = self.max_level

    # -------------------------------------------------------------- OA blend

    @property
    def oa_frequency(self) -> float:
        return self._oa_frequency

    def set_oa_frequency(self, value: float) -> None:
        """Set the OA multiplier and sync the selectclass engine value."""
        self._oa_frequency = float(value)
        selectclass.set_oa_multiplier(self._oa_frequency)

    def set_oa_blend_label(self, label: str) -> None:
        """Set OA frequency from a display label (dropdown pathway)."""
        if label not in OA_BLEND_OPTIONS:
            raise ValueError(f"Unknown OA blend label: {label!r}")
        self.set_oa_frequency(OA_BLEND_OPTIONS[label])

    @property
    def oa_blend_label(self) -> str:
        """Display label for the current OA frequency."""
        for label, value in OA_BLEND_OPTIONS.items():
            if value == self._oa_frequency:
                return label
        return f"custom ({self._oa_frequency})"

    # ----------------------------------------------------------- bulk filters

    def set_bulk_race(self, race: str) -> None:
        self.bulk_race = race

    def set_bulk_charclass(self, charclass: str) -> None:
        self.bulk_charclass = charclass

    def set_bulk_gender(self, gender: str) -> None:
        self.bulk_gender = gender

    def set_samplesize(self, samplesize) -> None:
        self.samplesize = int(samplesize)

    # -------------------------------------------------------- resolved values
    # The "ANY" sentinel translation previously inlined in bulk_outcome().

    @property
    def resolved_bulk_race(self) -> str:
        return '' if self.bulk_race == "ANY" else self.bulk_race

    @property
    def resolved_bulk_gender(self) -> str:
        return "random" if self.bulk_gender == "ANY" else self.bulk_gender

    @property
    def resolved_bulk_classes(self) -> list:
        if self.bulk_charclass == "ANY":
            return []
        return selectclass.string_to_list(self.bulk_charclass, "/")
