"""Unit normalization and conversion between 3ds Max and Rhino UnitSystem."""

from __future__ import annotations

from typing import Dict

import rhino3dm as r3d

# Exact SI/imperial factors converting 1 unit of <key> into millimeters.
UNIT_SCALE_TO_MM: Dict[str, float] = {
    "Millimeters": 1.0,
    "Centimeters": 10.0,
    "Decimeters": 100.0,
    "Meters": 1000.0,
    "Kilometers": 1_000_000.0,
    "Inches": 25.4,
    "Feet": 304.8,
    "Yards": 914.4,
    "Miles": 1_609_344.0,
}

# Aliases returned by MAXScript units.SystemType / units.DisplayType
_UNIT_ALIASES: Dict[str, str] = {
    "mm": "Millimeters",
    "millimeter": "Millimeters",
    "millimeters": "Millimeters",
    "cm": "Centimeters",
    "centimeter": "Centimeters",
    "centimeters": "Centimeters",
    "dm": "Decimeters",
    "decimeter": "Decimeters",
    "decimeters": "Decimeters",
    "m": "Meters",
    "meter": "Meters",
    "meters": "Meters",
    "km": "Kilometers",
    "kilometer": "Kilometers",
    "kilometers": "Kilometers",
    "in": "Inches",
    "inch": "Inches",
    "inches": "Inches",
    "ft": "Feet",
    "foot": "Feet",
    "feet": "Feet",
    "yd": "Yards",
    "yard": "Yards",
    "yards": "Yards",
    "mi": "Miles",
    "mile": "Miles",
    "miles": "Miles",
}


def normalize_unit_name(unit_name: str) -> str:
    """Normalize a 3ds Max/Rhino unit label into canonical TitleCase name."""
    cleaned = str(unit_name).strip().lstrip("#").lower()
    if cleaned in _UNIT_ALIASES:
        return _UNIT_ALIASES[cleaned]
    for canonical in UNIT_SCALE_TO_MM:
        if canonical.lower() == cleaned:
            return canonical
    raise ValueError(f"Unsupported unit system: {unit_name!r}")


def get_unit_scale_factor(source_units: str, target_units: str) -> float:
    """Return scale multiplier to convert coordinates from source_units to target_units."""
    src = normalize_unit_name(source_units)
    dst = normalize_unit_name(target_units)
    return UNIT_SCALE_TO_MM[src] / UNIT_SCALE_TO_MM[dst]


def to_rhino_unit_system(unit_name: str) -> r3d.UnitSystem:
    """Map canonical unit name to rhino3dm.UnitSystem enum."""
    canonical = normalize_unit_name(unit_name)
    mapping = {
        "Millimeters": r3d.UnitSystem.Millimeters,
        "Centimeters": r3d.UnitSystem.Centimeters,
        "Decimeters": r3d.UnitSystem.Decimeters,
        "Meters": r3d.UnitSystem.Meters,
        "Kilometers": r3d.UnitSystem.Kilometers,
        "Inches": r3d.UnitSystem.Inches,
        "Feet": r3d.UnitSystem.Feet,
        "Yards": r3d.UnitSystem.Yards,
        "Miles": r3d.UnitSystem.Miles,
    }
    return mapping[canonical]


def default_tolerance_for_units(unit_name: str) -> float:
    """Return a sensible Rhino ModelAbsoluteTolerance for the given unit."""
    canonical = normalize_unit_name(unit_name)
    if canonical == "Millimeters":
        return 0.01
    if canonical == "Centimeters":
        return 0.001
    if canonical == "Meters":
        return 0.0001
    if canonical == "Inches":
        return 0.001
    if canonical == "Feet":
        return 0.0001
    return 0.01
