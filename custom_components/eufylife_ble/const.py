"""Constants for the EufyLife integration."""

DOMAIN = "eufylife_ble"

CONF_PERSONS = "persons"
CONF_TOLERANCE = "tolerance_kg"
DEFAULT_TOLERANCE_KG = 3.0

# Seconds without a new final packet after which a weighing is complete.
MEASUREMENT_QUIET_SECONDS = 5

EVENT_MEASUREMENT = f"{DOMAIN}_measurement"


def signal_person_update(entry_id: str, person_id: str) -> str:
    return f"{DOMAIN}_{entry_id}_{person_id}"
