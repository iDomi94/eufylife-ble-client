"""The EufyLife integration (fork with Smart Scale C20 support)."""

from __future__ import annotations

from homeassistant.components import bluetooth
from homeassistant.components.bluetooth.match import (
    ADDRESS,
    CONNECTABLE,
    BluetoothCallbackMatcher,
)
from homeassistant.const import CONF_MODEL, EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr

from .const import CONF_PERSONS, DOMAIN
from .coordinator import MeasurementCoordinator
from .eufylife_ble_client import EufyLifeBLEDevice
from .models import EufyLifeConfigEntry, EufyLifeData

PLATFORMS: list[Platform] = [Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: EufyLifeConfigEntry) -> bool:
    """Set up EufyLife device from a config entry."""
    address = entry.unique_id
    assert address is not None

    model = entry.data[CONF_MODEL]
    client = EufyLifeBLEDevice(model=model)

    coordinator = MeasurementCoordinator(hass, entry.entry_id, address, dict(entry.options))
    await coordinator.async_load()
    entry.async_on_unload(client.register_callback(coordinator.handle_state))
    entry.async_on_unload(coordinator.async_stop)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    _remove_stale_person_devices(hass, entry)

    @callback
    def _async_update_ble(
        service_info: bluetooth.BluetoothServiceInfoBleak,
        change: bluetooth.BluetoothChange,
    ) -> None:
        """Update from a ble callback."""
        client.set_ble_device_and_advertisement_data(
            service_info.device, service_info.advertisement
        )
        if not client.advertisement_data_contains_state:
            hass.async_create_task(client.connect())

    entry.async_on_unload(
        bluetooth.async_register_callback(
            hass,
            _async_update_ble,
            # Scales that only advertise need no connection: also accept
            # advertisements from non-connectable proxies (e.g. Shelly).
            # Without CONNECTABLE, HA defaults to True and drops them.
            BluetoothCallbackMatcher(
                {
                    ADDRESS: address,
                    CONNECTABLE: not client.advertisement_data_contains_state,
                }
            ),
            bluetooth.BluetoothScanningMode.ACTIVE,
        )
    )

    entry.runtime_data = EufyLifeData(address, model, client, coordinator)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    async def _async_stop(event: Event) -> None:
        """Close the connection."""
        await client.stop()

    entry.async_on_unload(
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _async_stop)
    )
    return True


async def async_unload_entry(hass: HomeAssistant, entry: EufyLifeConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


async def _async_options_updated(hass: HomeAssistant, entry: EufyLifeConfigEntry) -> None:
    """Persons or settings changed: rebuild the entities."""
    await hass.config_entries.async_reload(entry.entry_id)


def person_device_identifier(entry_id: str, person_id: str) -> tuple[str, str]:
    return (DOMAIN, f"{entry_id}_{person_id}")


def _remove_stale_person_devices(hass: HomeAssistant, entry: EufyLifeConfigEntry) -> None:
    """Remove the devices of persons that were deleted in the options."""
    wanted = {
        person_device_identifier(entry.entry_id, p["id"])
        for p in entry.options.get(CONF_PERSONS, [])
    }
    registry = dr.async_get(hass)
    for device in dr.async_entries_for_config_entry(registry, entry.entry_id):
        person_ids = {
            i for i in device.identifiers
            if i[0] == DOMAIN and i[1].startswith(f"{entry.entry_id}_")
        }
        if person_ids and not person_ids & wanted:
            registry.async_remove_device(device.id)
