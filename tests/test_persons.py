"""Collecting a weighing, assigning it to a person, body composition."""

from datetime import date, datetime, timedelta, timezone

from eufylife_ble.body_composition import compute
from eufylife_ble.measurement import (
    Assignment,
    MeasurementCollector,
    Person,
    Sex,
    assign_person,
    format_birthdate,
    parse_birthdate,
)

T0 = datetime(2026, 12, 18, 7, 0, tzinfo=timezone.utc)


def person(pid, weight, sex=Sex.MALE, height=180, born=date(1990, 6, 1)):
    return Person(pid, pid.title(), height, born, sex, weight)


# --- collector ------------------------------------------------------------

def test_collector_merges_final_packets_with_hr_on():
    c = MeasurementCollector()
    assert c.add(79.0, None, None, None, T0) is None                 # live
    assert c.add(80.0, 80.0, 512.3, None, T0) is None                # 0x65
    assert c.add(80.0, 80.0, None, 72, T0 + timedelta(seconds=1)) is None  # 0xA5
    m = c.finish()
    assert (m.weight_kg, m.impedance_ohm, m.heart_rate) == (80.0, 512.3, 72)
    assert m.timestamp == T0
    assert c.finish() is None


def test_collector_next_person_ends_weighing():
    c = MeasurementCollector()
    c.add(80.0, 80.0, 500.0, None, T0)
    m = c.add(55.2, None, None, None, T0)   # live weight again: someone else
    assert m.weight_kg == 80.0 and not c.pending


def test_collector_different_final_weight_ends_weighing():
    c = MeasurementCollector()
    c.add(80.0, 80.0, 500.0, None, T0)
    m = c.add(55.0, 55.0, 600.0, None, T0)
    assert m.weight_kg == 80.0 and m.impedance_ohm == 500.0
    assert c.finish().weight_kg == 55.0


def test_collector_ignores_live_without_pending():
    c = MeasurementCollector()
    assert c.add(30.0, None, None, None, T0) is None
    assert not c.pending


# --- assignment -----------------------------------------------------------

def test_assign_nearest_within_tolerance():
    persons = [person("anna", 62.0, Sex.FEMALE), person("ben", 80.0)]
    r = assign_person(persons, {}, 79.1, 3.0)
    assert r.result is Assignment.MATCHED and r.person.id == "ben"


def test_assign_uses_learned_weight():
    persons = [person("anna", 62.0, Sex.FEMALE), person("ben", 80.0)]
    # Ben lost weight over time; the start weight alone would not match.
    r = assign_person(persons, {"ben": 74.5}, 73.0, 3.0)
    assert r.person.id == "ben"


def test_assign_no_match_and_no_persons():
    persons = [person("anna", 62.0, Sex.FEMALE), person("ben", 80.0)]
    assert assign_person(persons, {}, 70.5, 3.0).result is Assignment.NO_MATCH
    assert assign_person([], {}, 70.5, 3.0).result is Assignment.NO_PERSONS


def test_assign_ambiguous():
    persons = [person("anna", 70.0, Sex.FEMALE), person("ben", 71.0)]
    r = assign_person(persons, {}, 70.5, 3.0)
    assert r.result is Assignment.AMBIGUOUS
    assert sorted(r.candidates) == ["Anna", "Ben"]


def test_age():
    p = person("ben", 80, born=date(1990, 12, 19))
    assert p.age(date(2026, 12, 18)) == 35
    assert p.age(date(2026, 12, 19)) == 36


def test_person_from_options_dict():
    p = Person.from_dict({"id": "x", "name": "Ben", "height_cm": 180.0,
                          "birthdate": "1990-06-01", "sex": "male", "start_weight_kg": 80})
    assert p.sex is Sex.MALE and p.birthdate == date(1990, 6, 1)


# --- body composition -------------------------------------------------------

def test_composition_male_reference():
    """Hand-computed with the bodymiscale (Zepp Life) formulas."""
    c = compute(77.95, 180, 36, Sex.MALE, 666.7)
    # LBM = 16.3044*1.8 + 24.944 + 12.226 - 4.53356 - 1.9512
    assert c.lean_body_mass_kg == 60.03
    assert c.body_fat_pct == 24.0          # (1 - (60.03-0.8)/77.95) * 100
    assert c.bmi == 24.1
    assert c.bmr == round(877.8 + 77.95 * 14.916 - 180 * 0.726 - 36 * 8.976)
    assert 50 < c.water_pct < 56
    assert 2 < c.bone_mass_kg < 4
    expected_muscle = 77.95 * (1 - c.body_fat_pct / 100) - c.bone_mass_kg
    assert abs(c.muscle_mass_kg - expected_muscle) < 0.1


def test_composition_without_impedance_only_weight_based():
    c = compute(62.0, 168, 30, Sex.FEMALE, None)
    assert c.bmi == 22.0
    assert c.body_fat_pct is None and c.muscle_mass_kg is None


def test_composition_female_in_plausible_range():
    c = compute(62.0, 168, 30, Sex.FEMALE, 550.0)
    assert 20 < c.body_fat_pct < 40
    assert 45 < c.water_pct < 60


def test_parse_birthdate():
    today = date(2026, 12, 18)
    assert parse_birthdate("01.06.1990", today) == date(1990, 6, 1)
    assert parse_birthdate(" 1.6.1990 ", today) == date(1990, 6, 1)
    assert parse_birthdate("1990-06-01", today) == date(1990, 6, 1)
    for bad in ("31.02.1990", "1990", "01.06.90x", "", "19.12.2026", "01.01.1899"):
        assert parse_birthdate(bad, today) is None, bad
    assert format_birthdate("1990-06-01") == "01.06.1990"
