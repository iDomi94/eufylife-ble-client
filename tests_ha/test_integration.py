"""End to end: advertisements from a non-connectable proxy to person sensors."""

from datetime import timedelta
import time

from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData
from habluetooth import BluetoothServiceInfoBleak
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
    async_fire_time_changed,
)

from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.util import dt as dt_util

DOMAIN = "eufylife_ble"
ADDRESS = "BC:01:02:03:04:05"
PERSONS = [
    {"id": "ben", "name": "Ben", "height_cm": 180.0, "birthdate": "1990-06-01",
     "sex": "male", "start_weight_kg": 78.0},
    {"id": "anna", "name": "Anna", "height_cm": 168.0, "birthdate": "1994-02-10",
     "sex": "female", "start_weight_kg": 62.0},
]


def packet(flags: int, kg: float, impedance: float = 0.0, heart_rate: int = 0,
           counter: int = 0) -> bytes:
    data = bytearray(bytes.fromhex("0102030405") + bytes(14))
    data[6] = counter
    data[10] = flags
    data[12:14] = round(kg * 100).to_bytes(2, "little")
    data[15] = heart_rate
    data[17:19] = round(impedance * 10).to_bytes(2, "little")
    return bytes(data)


def inject(hass: HomeAssistant, manufacturer_data: dict[int, bytes]) -> None:
    """Feed one advertisement as a Shelly proxy delivers it: not connectable."""
    adv = AdvertisementData(
        local_name="eufy T9130",
        manufacturer_data=manufacturer_data,
        service_data={},
        service_uuids=[],
        tx_power=None,
        rssi=-66,
        platform_data=(),
    )
    info = BluetoothServiceInfoBleak(
        name="eufy T9130",
        address=ADDRESS,
        rssi=-66,
        manufacturer_data=manufacturer_data,
        service_data={},
        service_uuids=[],
        source="AA:BB:CC:00:00:01",
        device=BLEDevice(ADDRESS, "eufy T9130", None),
        advertisement=adv,
        connectable=False,
        time=time.monotonic(),
        tx_power=None,
    )
    bluetooth.async_get_advertisement_callback(hass)(info)


async def setup_entry(hass: HomeAssistant, persons=PERSONS) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=ADDRESS,
        data={"model": "eufy T9130"},
        options={"persons": persons, "tolerance_kg": 3.0},
        title="Smart Scale C20",
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    return entry


async def weigh(hass: HomeAssistant, kg: float, impedance: float, key: int = 0xBC47,
                counter: int = 1) -> None:
    inject(hass, {key: packet(0x01, kg - 0.4, counter=counter)})
    inject(hass, {key: packet(0x01, kg, counter=counter + 1)})
    inject(hass, {key: packet(0x35, kg, impedance=impedance, counter=counter + 2)})
    await hass.async_block_till_done()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=6))
    await hass.async_block_till_done()


@pytest.mark.usefixtures("enable_bluetooth")
async def test_weighing_is_assigned_and_computed(hass: HomeAssistant) -> None:
    await setup_entry(hass)
    events = async_capture_events(hass, f"{DOMAIN}_measurement")

    inject(hass, {0xBC40: packet(0x00, 0.0)})  # first advertisement only primes
    await weigh(hass, 77.95, 666.7)

    # Scale sensors (through the non-connectable proxy)
    assert hass.states.get("sensor.smart_scale_c20_weight").state == "77.95"
    assert hass.states.get("sensor.smart_scale_c20_impedance").state == "666.7"
    assert hass.states.get("sensor.smart_scale_c20_real_time_weight").state != "unavailable"

    # Person sensors
    assert hass.states.get("sensor.ben_weight").state == "77.95"
    assert hass.states.get("sensor.ben_impedance").state == "666.7"
    assert float(hass.states.get("sensor.ben_body_fat").state) == pytest.approx(24.0, abs=0.5)
    assert float(hass.states.get("sensor.ben_muscle_mass").state) > 50
    assert hass.states.get("sensor.ben_bmi").state == "24.1"
    assert hass.states.get("sensor.anna_weight").state == "unknown"

    assert len(events) == 1
    assert events[0].data["person"] == "Ben"
    assert events[0].data["assignment"] == "matched"
    assert events[0].data["impedance"] == 666.7


@pytest.mark.usefixtures("enable_bluetooth")
async def test_two_people_and_unknown_weight(hass: HomeAssistant) -> None:
    await setup_entry(hass)
    events = async_capture_events(hass, f"{DOMAIN}_measurement")
    inject(hass, {0xBC40: packet(0x00, 0.0)})

    await weigh(hass, 61.3, 540.0, key=0xBC49, counter=10)
    await weigh(hass, 70.0, 600.0, key=0xBC4A, counter=20)

    assert hass.states.get("sensor.anna_weight").state == "61.3"
    assert hass.states.get("sensor.ben_weight").state == "unknown"
    assert [e.data["assignment"] for e in events] == ["matched", "no_match"]
    assert events[1].data["person"] is None
    assert events[1].data["weight"] == 70.0


@pytest.mark.usefixtures("enable_bluetooth")
async def test_options_flow_adds_person_and_reloads(hass: HomeAssistant) -> None:
    entry = await setup_entry(hass, persons=[])
    assert hass.states.get("sensor.carla_weight") is None

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.MENU
    assert result["menu_options"] == ["add_person", "settings"]

    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "add_person"}
    )
    assert result["type"] is FlowResultType.FORM
    carla = {"name": "Carla", "height_cm": 165, "sex": "female", "start_weight_kg": 58.5}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {**carla, "birthdate": "31.02.2000"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"birthdate": "invalid_birthdate"}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {**carla, "birthdate": "31.01.2000"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()

    persons = entry.options["persons"]
    assert [p["name"] for p in persons] == ["Carla"]
    assert persons[0]["birthdate"] == "2000-01-31"
    assert hass.states.get("sensor.carla_weight") is not None

    # Removing the person removes its device again.
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "remove_person"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"person": persons[0]["id"]}
    )
    await hass.async_block_till_done()
    assert entry.options["persons"] == []
    from homeassistant.helpers import device_registry as dr
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert [d.name for d in devices] == ["Smart Scale C20"]


@pytest.mark.usefixtures("enable_bluetooth")
async def test_options_flow_edit_shows_typed_date(hass: HomeAssistant) -> None:
    entry = await setup_entry(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "select_person"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"person": "ben"}
    )
    assert result["step_id"] == "edit_person"
    defaults = {str(k): k.default() for k in result["data_schema"].schema if callable(k.default)}
    assert defaults["birthdate"] == "01.06.1990"

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {"name": "Ben", "height_cm": 181, "birthdate": "1.6.1990",
         "sex": "male", "start_weight_kg": 78.0},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    ben = next(p for p in entry.options["persons"] if p["id"] == "ben")
    assert (ben["height_cm"], ben["birthdate"]) == (181, "1990-06-01")
