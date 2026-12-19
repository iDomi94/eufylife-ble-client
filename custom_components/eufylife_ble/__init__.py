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

from .const import DOMAIN
from .eufylife_ble_client import EufyLifeBLEDevice
from .models import EufyLifeConfigEntry, EufyLifeData

PLATFORMS: list[Platform] = [Platform.SENSOR]


async def async_setup_entry(hass: HomeAssistant, entry: EufyLifeConfigEntry) -> bool:
    """Set up EufyLife device from a config entry."""
    address = entry.unique_id
    assert address is not None

    model = entry.data[CONF_MODEL]
    client = EufyLifeBLEDevice(model=model)

    _remove_person_devices(hass, entry)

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

    entry.runtime_data = EufyLifeData(address, model, client)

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


def _remove_person_devices(hass: HomeAssistant, entry: EufyLifeConfigEntry) -> None:
    """Remove person devices left by versions 2026.12.2/3 of this fork.

    Persons and body composition moved to the Smart Scale Enhanced integration.
    """
    registry = dr.async_get(hass)
    for device in dr.async_entries_for_config_entry(registry, entry.entry_id):
        if any(
            domain == DOMAIN and ident.startswith(f"{entry.entry_id}_")
            for domain, ident in device.identifiers
        ):
            registry.async_remove_device(device.id)
