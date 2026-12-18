"""Collect one weighing and assign it to a person (no Home Assistant imports)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum

# Final packets of one weighing differ by at most this much.
SAME_WEIGHING_KG = 0.5
# Two persons this close to each other's distance: ask instead of guessing.
AMBIGUOUS_MARGIN_KG = 0.5


@dataclass
class Measurement:
    """One complete weighing."""

    weight_kg: float
    timestamp: datetime
    impedance_ohm: float | None = None
    heart_rate: int | None = None


class MeasurementCollector:
    """Merge the final packets of one weighing into one measurement.

    The scale sends the final weight several times; impedance and heart rate
    come in some of these packets (C20: 0x65 with impedance, 0xA5 with heart
    rate, or 0x35/0x25 with impedance when heart rate is off). A weighing ends
    when the caller calls finish() after a quiet period, when the live weight
    shows up again (next person) or when a different final weight arrives.
    """

    def __init__(self) -> None:
        self._current: Measurement | None = None

    @property
    def pending(self) -> bool:
        return self._current is not None

    def add(
        self,
        weight_kg: float | None,
        final_weight_kg: float | None,
        impedance_ohm: float | None,
        heart_rate: int | None,
        now: datetime,
    ) -> Measurement | None:
        """Feed one client state; return a measurement that this state ended."""
        if final_weight_kg is None:
            if weight_kg is not None and self._current is not None:
                return self.finish()
            return None

        finished = None
        if (
            self._current is not None
            and abs(self._current.weight_kg - final_weight_kg) > SAME_WEIGHING_KG
        ):
            finished = self.finish()

        if self._current is None:
            self._current = Measurement(final_weight_kg, now)
        current = self._current
        current.weight_kg = final_weight_kg
        if impedance_ohm is not None:
            current.impedance_ohm = impedance_ohm
        if heart_rate is not None:
            current.heart_rate = heart_rate
        return finished

    def finish(self) -> Measurement | None:
        current, self._current = self._current, None
        return current


class Sex(StrEnum):
    MALE = "male"
    FEMALE = "female"


@dataclass
class Person:
    """A person as stored in the config entry options."""

    id: str
    name: str
    height_cm: float
    birthdate: date
    sex: Sex
    start_weight_kg: float

    def age(self, on: date) -> int:
        before_birthday = (on.month, on.day) < (self.birthdate.month, self.birthdate.day)
        return on.year - self.birthdate.year - before_birthday

    @classmethod
    def from_dict(cls, data: dict) -> Person:
        return cls(
            id=data["id"],
            name=data["name"],
            height_cm=float(data["height_cm"]),
            birthdate=date.fromisoformat(data["birthdate"]),
            sex=Sex(data["sex"]),
            start_weight_kg=float(data["start_weight_kg"]),
        )


def parse_birthdate(text: str, today: date) -> date | None:
    """Parse a typed date of birth: 1.6.1990, 01.06.1990 or 1990-06-01."""
    text = text.strip()
    try:
        if "." in text:
            day, month, year = (int(part) for part in text.split("."))
            born = date(year, month, day)
        else:
            born = date.fromisoformat(text)
    except ValueError:
        return None
    if born.year < 1900 or born > today:
        return None
    return born


def format_birthdate(iso: str) -> str:
    """ISO date as stored -> 01.06.1990 for the form."""
    return date.fromisoformat(iso).strftime("%d.%m.%Y")


class Assignment(StrEnum):
    MATCHED = "matched"
    NO_PERSONS = "no_persons"
    NO_MATCH = "no_match"
    AMBIGUOUS = "ambiguous"


@dataclass
class AssignmentResult:
    result: Assignment
    person: Person | None = None
    candidates: list[str] = field(default_factory=list)


def assign_person(
    persons: list[Person],
    last_weights: dict[str, float],
    weight_kg: float,
    tolerance_kg: float,
) -> AssignmentResult:
    """Pick the person whose last weight is nearest, within the tolerance.

    last_weights holds the last assigned weight per person id; persons without
    one are compared with their start weight. Two persons about equally near
    give AMBIGUOUS rather than a guess.
    """
    if not persons:
        return AssignmentResult(Assignment.NO_PERSONS)

    within = sorted(
        (
            (abs(last_weights.get(p.id, p.start_weight_kg) - weight_kg), p)
            for p in persons
            if abs(last_weights.get(p.id, p.start_weight_kg) - weight_kg)
            <= tolerance_kg
        ),
        key=lambda item: item[0],
    )
    if not within:
        return AssignmentResult(Assignment.NO_MATCH)
    if len(within) > 1 and within[1][0] - within[0][0] < AMBIGUOUS_MARGIN_KG:
        return AssignmentResult(
            Assignment.AMBIGUOUS, candidates=[p.name for _, p in within]
        )
    return AssignmentResult(Assignment.MATCHED, within[0][1])
