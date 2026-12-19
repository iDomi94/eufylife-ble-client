"""End to end: advertisements from a non-connectable proxy to the scale sensors."""

import time

from bleak.backends.device import BLEDevice
from bleak.backends.scanner import AdvertisementData
from habluetooth import BluetoothServiceInfoBleak
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
)

from homeassistant.components import bluetooth
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant

DOMAIN = "eufylife_ble"
ADDRESS = "BC:01:02:03:04:05"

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


async def setup_entry(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        unique_id=ADDRESS,
        data={"model": "eufy T9130"},
        title="Smart Scale C20",
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    return entry


async def send(hass: HomeAssistant, key: int, data: bytes) -> None:
    inject(hass, {key: data})
    await hass.async_block_till_done()


@pytest.mark.usefixtures("enable_bluetooth")
async def test_weighing_through_non_connectable_proxy(hass: HomeAssistant) -> None:
    await setup_entry(hass)
    await send(hass, 0xBC40, packet(0x00, 0.0))  # first advertisement only primes

    await send(hass, 0xBC49, packet(0x01, 76.05, counter=1))
    assert hass.states.get("sensor.smart_scale_c20_real_time_weight").state == "76.05"
    assert hass.states.get("sensor.smart_scale_c20_weight").state == "unknown"

    await send(hass, 0xBC47, packet(0x35, 77.95, impedance=666.7, counter=2))
    assert hass.states.get("sensor.smart_scale_c20_weight").state == "77.95"
    assert hass.states.get("sensor.smart_scale_c20_impedance").state == "666.7"

    await send(hass, 0xBC4A, packet(0xA5, 77.95, heart_rate=71, counter=3))
    assert hass.states.get("sensor.smart_scale_c20_heart_rate").state == "71"


@pytest.mark.usefixtures("enable_bluetooth")
async def test_value_sensors_report_only_new_values(hass: HomeAssistant) -> None:
    """last_reported of impedance/heart rate must mean "measured now"."""
    await setup_entry(hass)
    await send(hass, 0xBC40, packet(0x00, 0.0))
    await send(hass, 0xBC47, packet(0x35, 77.95, impedance=666.7, counter=1))
    impedance = hass.states.get("sensor.smart_scale_c20_impedance")

    # Next weighing without impedance (e.g. with socks): live + final only.
    await send(hass, 0xBC49, packet(0x01, 61.0, counter=2))
    await send(hass, 0xBC4A, packet(0x05, 61.2, counter=3))
    assert hass.states.get("sensor.smart_scale_c20_weight").state == "61.2"
    after = hass.states.get("sensor.smart_scale_c20_impedance")
    assert after.state == "666.7"
    assert after.last_reported == impedance.last_reported


@pytest.mark.usefixtures("enable_bluetooth")
async def test_leftover_person_devices_are_removed(hass: HomeAssistant) -> None:
    from homeassistant.helpers import device_registry as dr

    entry = MockConfigEntry(
        domain=DOMAIN, unique_id=ADDRESS, data={"model": "eufy T9130"},
        title="Smart Scale C20",
    )
    entry.add_to_hass(hass)
    registry = dr.async_get(hass)
    registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, f"{entry.entry_id}_ben")},
        name="Ben",
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    names = [d.name for d in dr.async_entries_for_config_entry(registry, entry.entry_id)]
    assert names == ["Smart Scale C20"]
