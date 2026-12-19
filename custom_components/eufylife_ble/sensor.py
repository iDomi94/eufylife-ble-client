"""Support for EufyLife sensors."""

from __future__ import annotations

from typing import Any

from homeassistant.components.bluetooth import async_address_present
from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN, UnitOfMass
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM

from .const import DOMAIN
from .eufylife_ble_client import MODEL_TO_NAME, EufyLifeBLEState
from .models import EufyLifeConfigEntry, EufyLifeData

IGNORED_STATES = {STATE_UNAVAILABLE, STATE_UNKNOWN}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: EufyLifeConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the EufyLife sensors."""
    data = entry.runtime_data

    entities: list[SensorEntity] = [
        EufyLifeWeightSensorEntity(data),
        EufyLifeRealTimeWeightSensorEntity(data),
    ]

    if data.client.supports_heart_rate:
        entities.append(EufyLifeHeartRateSensorEntity(data))

    if data.client.supports_impedance:
        entities.append(EufyLifeImpedanceSensorEntity(data))

    async_add_entities(entities)


class EufyLifeSensorEntity(SensorEntity):
    """Representation of an EufyLife sensor."""

    _attr_has_entity_name = True
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, data: EufyLifeData) -> None:
        """Initialize the sensor entity."""
        self._data = data

        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, data.address)},
            name=MODEL_TO_NAME[data.model],
            manufacturer="eufy",
            model=MODEL_TO_NAME[data.model],
            model_id=data.model.removeprefix("eufy "),
            connections={(dr.CONNECTION_BLUETOOTH, data.address)},
        )

    @property
    def available(self) -> bool:
        """Determine if the entity is available."""
        if self._data.client.advertisement_data_contains_state:
            # If the device only uses advertisement data,
            # just check if the address is present.
            return async_address_present(
                self.hass, self._data.address, connectable=False
            )

        # If the device needs an active connection,
        # availability is based on whether it is connected.
        return self._data.client.is_connected

    @callback
    def _handle_state_update(self, *args: Any) -> None:
        """Handle state update."""
        self.async_write_ha_state()

    async def async_added_to_hass(self) -> None:
        """Register callback."""
        self.async_on_remove(
            self._data.client.register_callback(self._handle_state_update)
        )


class EufyLifeRealTimeWeightSensorEntity(EufyLifeSensorEntity):
    """Representation of an EufyLife real-time weight sensor."""

    _attr_translation_key = "real_time_weight"
    _attr_native_unit_of_measurement = UnitOfMass.KILOGRAMS
    _attr_device_class = SensorDeviceClass.WEIGHT

    def __init__(self, data: EufyLifeData) -> None:
        """Initialize the real-time weight sensor entity."""
        super().__init__(data)
        self._attr_unique_id = f"{data.address}_real_time_weight"

    @property
    def native_value(self) -> float | None:
        """Return the native value."""
        if self._data.client.state is not None:
            return self._data.client.state.weight_kg
        return None

    @property
    def suggested_unit_of_measurement(self) -> str | None:
        """Set the suggested unit based on the unit system."""
        if self.hass.config.units is US_CUSTOMARY_SYSTEM:
            return UnitOfMass.POUNDS

        return UnitOfMass.KILOGRAMS


class EufyLifeLastMeasurementSensorEntity(RestoreSensor, EufyLifeSensorEntity):
    """A sensor that keeps the last complete measurement, also over restarts.

    It writes its state only when the scale sent a new value for it, so its
    last_reported time says when it was measured (weight and impedance of one
    weighing can be matched by time, e.g. by Smart Scale Enhanced).
    """

    _key: str

    def __init__(self, data: EufyLifeData) -> None:
        """Initialize the sensor entity."""
        super().__init__(data)
        self._attr_unique_id = f"{data.address}_{self._key}"

    @property
    def available(self) -> bool:
        """Always available: the value is the last measurement."""
        return True

    def _value_from_state(self, state: EufyLifeBLEState) -> float | None:
        """Return the new value from the client state, None to keep the old."""
        raise NotImplementedError

    @callback
    def _handle_state_update(self, *args: Any) -> None:
        """Write the state only when this packet carries a value for it."""
        state = self._data.client.state
        if state is None:
            return
        value = self._value_from_state(state)
        if value is not None:
            self._attr_native_value = value
            self.async_write_ha_state()

    async def async_added_to_hass(self) -> None:
        """Restore state on startup."""
        await super().async_added_to_hass()

        last_state = await self.async_get_last_state()
        last_sensor_data = await self.async_get_last_sensor_data()

        if not last_state or not last_sensor_data or last_state.state in IGNORED_STATES:
            return

        self._attr_native_value = last_sensor_data.native_value


class EufyLifeWeightSensorEntity(EufyLifeLastMeasurementSensorEntity):
    """Representation of an EufyLife (final) weight sensor."""

    _key = "weight"
    _attr_translation_key = "weight"
    _attr_native_unit_of_measurement = UnitOfMass.KILOGRAMS
    _attr_device_class = SensorDeviceClass.WEIGHT

    @property
    def suggested_unit_of_measurement(self) -> str | None:
        """Set the suggested unit based on the unit system."""
        if self.hass.config.units is US_CUSTOMARY_SYSTEM:
            return UnitOfMass.POUNDS

        return UnitOfMass.KILOGRAMS

    def _value_from_state(self, state: EufyLifeBLEState) -> float | None:
        return state.final_weight_kg


class EufyLifeHeartRateSensorEntity(EufyLifeLastMeasurementSensorEntity):
    """Representation of an EufyLife heart rate sensor."""

    _key = "heart_rate"
    _attr_translation_key = "heart_rate"
    _attr_native_unit_of_measurement = "bpm"

    def _value_from_state(self, state: EufyLifeBLEState) -> float | None:
        return state.heart_rate


class EufyLifeImpedanceSensorEntity(EufyLifeLastMeasurementSensorEntity):
    """Representation of an EufyLife impedance sensor (C20)."""

    _key = "impedance"
    _attr_translation_key = "impedance"
    _attr_native_unit_of_measurement = "Ω"
    _attr_suggested_display_precision = 1

    def _value_from_state(self, state: EufyLifeBLEState) -> float | None:
        return state.impedance
