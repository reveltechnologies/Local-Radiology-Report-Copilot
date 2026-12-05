"""Finding measurements in text and loading their plausibility limits."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass
from pathlib import Path

from core.lexicon import word_key

DEFAULT_LIMITS = Path(__file__).with_name("limits.toml")

_NUM = r"\d+(?:[.,]\d+)?"
_MEASUREMENT_RE = re.compile(
    rf"(?<![\w.,\-−])(?P<sign>[-−])?(?P<nums>{_NUM}(?:\s*[x×*]\s*{_NUM})*)\s*"
    r"(?P<unit>mm|cm|ml|cc|hu)(?!\w)",
    re.IGNORECASE,
)
_UNITS = {"mm": "mm", "cm": "cm", "ml": "ml", "cc": "ml", "hu": "hu"}

# quantity -> (unit name in messages, {unit: factor to the base unit})
QUANTITIES: dict[str, tuple[str, dict[str, float]]] = {
    "length": ("mm", {"mm": 1.0, "cm": 10.0}),
    "volume": ("ml", {"ml": 1.0}),
    "density": ("HU", {"hu": 1.0}),
}
_LIMIT_KEYS = {"id", "name", "quantity", "min", "max", "requires", "verified"}


@dataclass(frozen=True, slots=True)
class Measurement:
    start: int
    end: int
    values: tuple[float, ...]
    unit: str  # mm, cm, ml or hu

    @property
    def quantity(self) -> str:
        return next(q for q, (_, units) in QUANTITIES.items() if self.unit in units)


@dataclass(frozen=True, slots=True)
class Limit:
    id: str
    name: str
    quantity: str
    min: float | None
    max: float | None
    requires: tuple[tuple[str, ...], ...]  # each inner tuple: alternative word stems
    verified: bool

    def allows(self, value: float) -> bool:
        return (self.min is None or value >= self.min) and (self.max is None or value <= self.max)


def find_measurements(text: str, start: int = 0, end: int | None = None) -> list[Measurement]:
    found = []
    for m in _MEASUREMENT_RE.finditer(text, start, len(text) if end is None else end):
        values = [float(v.replace(",", ".")) for v in re.findall(_NUM, m.group("nums"))]
        if m.group("sign"):
            values[0] = -values[0]
        found.append(Measurement(m.start(), m.end(), tuple(values), _UNITS[m.group("unit").lower()]))
    return found


def load_limits(path: Path = DEFAULT_LIMITS) -> tuple[Limit, ...]:
    with open(path, "rb") as f:
        data = tomllib.load(f)
    items = data.get("limit", [])
    if not isinstance(items, list):
        raise ValueError(f"{path.name}: 'limit' must be an array of tables")
    limits = []
    for number, item in enumerate(items, start=1):
        where = f"{path.name}: limit {number}"
        if not isinstance(item, dict):
            raise ValueError(f"{where}: must be a table")
        unknown = set(item) - _LIMIT_KEYS
        if unknown:
            raise ValueError(f"{where}: unknown keys {sorted(unknown)}")
        limit_id = item.get("id")
        if not isinstance(limit_id, str) or not limit_id:
            raise ValueError(f"{where}: 'id' is required")
        quantity = item.get("quantity")
        if quantity not in QUANTITIES:
            raise ValueError(f"{where}: 'quantity' must be one of {sorted(QUANTITIES)}")
        low, high = item.get("min"), item.get("max")
        for value in (low, high):
            if value is not None and (isinstance(value, bool) or not isinstance(value, int | float)):
                raise ValueError(f"{where}: 'min' and 'max' must be numbers")
        if low is None and high is None:
            raise ValueError(f"{where}: give 'min', 'max' or both")
        if low is not None and high is not None and low > high:
            raise ValueError(f"{where}: 'min' is greater than 'max'")
        requires = item.get("requires", [])
        if not isinstance(requires, list) or not all(isinstance(r, str) and r for r in requires):
            raise ValueError(f"{where}: 'requires' must be a list of words")
        verified = item.get("verified", False)
        if not isinstance(verified, bool):
            raise ValueError(f"{where}: 'verified' must be true or false")
        limits.append(
            Limit(
                id=limit_id,
                name=str(item.get("name", limit_id)),
                quantity=quantity,
                min=None if low is None else float(low),
                max=None if high is None else float(high),
                requires=tuple(tuple(word_key(w) for w in r.split("|")) for r in requires),
                verified=verified,
            )
        )
    return tuple(limits)
