"""Small unit conversion boundary for the MVP.

The solver never stores display units. All values entering the solver are
converted to SI base units: N, m, kg, Pa, rad.
"""

from __future__ import annotations

import re
from typing import Any


class UnitError(ValueError):
    """Raised when a quantity cannot be converted to SI."""


UNIT_FACTORS: dict[str, float] = {
    "": 1.0,
    "1": 1.0,
    "N": 1.0,
    "kN": 1_000.0,
    "MN": 1_000_000.0,
    "m": 1.0,
    "cm": 1e-2,
    "mm": 1e-3,
    "rad": 1.0,
    "deg": 3.141592653589793 / 180.0,
    "Pa": 1.0,
    "kPa": 1_000.0,
    "MPa": 1_000_000.0,
    "GPa": 1_000_000_000.0,
    "N/mm^2": 1e6,
    "MN*m": 1e6,
    "N*m": 1.0,
    "kN*m": 1_000.0,
    "N/m": 1.0,
    "kN/m": 1_000.0,
    "MN/m": 1_000_000.0,
    "N/mm": 1_000.0,
    "N*m/m": 1.0,
    "kN*m/m": 1_000.0,
    "m^2": 1.0,
    "cm^2": 1e-4,
    "mm^2": 1e-6,
    "m^3": 1.0,
    "cm^3": 1e-6,
    "mm^3": 1e-9,
    "m^4": 1.0,
    "cm^4": 1e-8,
    "mm^4": 1e-12,
}

UNIT_DIMENSIONS: dict[str, str] = {
    "": "dimensionless",
    "1": "dimensionless",
    "N": "force",
    "kN": "force",
    "MN": "force",
    "m": "length",
    "cm": "length",
    "mm": "length",
    "rad": "angle",
    "deg": "angle",
    "Pa": "pressure",
    "kPa": "pressure",
    "MPa": "pressure",
    "GPa": "pressure",
    "N/mm^2": "pressure",
    "MN*m": "moment",
    "N*m": "moment",
    "kN*m": "moment",
    "N/m": "force_per_length",
    "kN/m": "force_per_length",
    "MN/m": "force_per_length",
    "N/mm": "force_per_length",
    "N*m/m": "moment_per_length",
    "kN*m/m": "moment_per_length",
    "m^2": "area",
    "cm^2": "area",
    "mm^2": "area",
    "m^3": "volume",
    "cm^3": "volume",
    "mm^3": "volume",
    "m^4": "inertia",
    "cm^4": "inertia",
    "mm^4": "inertia",
}

_QUANTITY_RE = re.compile(
    r"^\s*(?P<value>[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?)"
    r"(?:\s*(?P<unit>[^\r\n]+?))?\s*$"
)


def to_si(quantity: Any, *, default_unit: str = "") -> float:
    """Convert a JSON-friendly quantity to an SI float.

    Accepted forms:
    - `12.5`: already SI, unless `default_unit` is provided.
    - `"12.5 kN"`: string with value and unit.
    - `{"value": 12.5, "unit": "kN"}`: explicit object form.
    """

    if isinstance(quantity, bool):
        raise UnitError("Boolean values are not valid physical quantities.")

    if isinstance(quantity, (int, float)):
        return float(quantity) * factor(default_unit)

    if isinstance(quantity, str):
        match = _QUANTITY_RE.match(quantity)
        if not match:
            raise UnitError(f"Invalid quantity string: {quantity!r}")
        unit = match.group("unit") or default_unit
        return float(match.group("value")) * _quantity_factor(unit, default_unit)

    if isinstance(quantity, dict):
        if "value" not in quantity:
            raise UnitError(f"Quantity object is missing 'value': {quantity!r}")
        raw_value = quantity["value"]
        if isinstance(raw_value, (dict, bool)):
            raise UnitError(f"Invalid quantity value in object: {quantity!r}")
        raw_unit = quantity.get("unit")
        unit = default_unit if raw_unit is None else str(raw_unit)
        conversion = _quantity_factor(unit, default_unit)
        if isinstance(raw_value, (int, float)):
            return float(raw_value) * conversion
        if isinstance(raw_value, str):
            match = _QUANTITY_RE.match(raw_value)
            if not match:
                raise UnitError(f"Invalid quantity string: {raw_value!r}")
            inner_unit = match.group("unit")
            if inner_unit:
                if raw_unit is not None and normalize_unit(inner_unit) != normalize_unit(unit):
                    raise UnitError(f"Conflicting units in quantity object: {inner_unit!r} vs {unit!r}.")
                return float(match.group("value")) * _quantity_factor(inner_unit, default_unit)
            return float(match.group("value")) * conversion
        raise UnitError(f"Unsupported quantity value type: {type(raw_value).__name__}")

    raise UnitError(f"Unsupported quantity type: {type(quantity).__name__}")


def _quantity_factor(unit: str, expected_unit: str) -> float:
    conversion = factor(unit)
    normalized = normalize_unit(unit)
    expected = normalize_unit(expected_unit)
    if expected and normalized != expected:
        actual_dimension = UNIT_DIMENSIONS[normalized]
        expected_dimension = UNIT_DIMENSIONS[expected]
        if actual_dimension != expected_dimension:
            raise UnitError(
                f"Incompatible unit dimension: {normalized!r} is {actual_dimension}, "
                f"expected {expected_dimension} for {expected!r}."
            )
    return conversion


def factor(unit: str) -> float:
    normalized = normalize_unit(unit)
    try:
        return UNIT_FACTORS[normalized]
    except KeyError as exc:
        raise UnitError(f"Unsupported unit: {unit!r}") from exc


def normalize_unit(unit: str) -> str:
    cleaned = "".join(unit.split()).translate(str.maketrans({"²": "^2", "³": "^3", "⁴": "^4", "·": "*", "⋅": "*"}))
    return re.sub(r"^(m|cm|mm)([234])$", r"\1^\2", cleaned)


def from_si(value: float, unit: str) -> float:
    """Convert an SI value to a display unit."""

    return float(value) / factor(unit)

