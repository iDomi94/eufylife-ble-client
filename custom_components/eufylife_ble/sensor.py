"""Support for EufyLife sensors."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.bluetooth import async_address_present
from homeassistant.components.sensor import (
    RestoreSensor,
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    UnitOfEnergy,
    UnitOfMass,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM

from .const import DOMAIN, signal_person_update
from .coordinator import PersonResult
from .eufylife_ble_client import MODEL_TO_NAME, EufyLifeBLEState
from .measurement import Person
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

    for person in data.coordinator.persons:
        entities.extend(
            EufyLifePersonSensorEntity(entry.entry_id, data, person, description)
            for description in PERSON_SENSORS
            if description.needs is None
            or getattr(data.client, description.needs)
        )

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
    """A sensor that keeps the last complete measurement, also over restarts."""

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
        """Handle state update."""
        state = self._data.client.state
        if state is not None:
            value = self._value_from_state(state)
            if value is not None:
                self._attr_native_value = value

        super()._handle_state_update(*args)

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


@dataclass(frozen=True, kw_only=True)
class PersonSensorDescription(SensorEntityDescription):
    """A sensor of a person; value_fn returns None to keep the last value."""

    value_fn: Callable[[PersonResult], float | int | datetime | None]
    # Client property the sensor needs, e.g. "supports_impedance".
    needs: str | None = None


def _kg(key: str, value_fn, needs: str | None = None) -> PersonSensorDescription:
    return PersonSensorDescription(
        key=key,
        translation_key=key,
        native_unit_of_measurement=UnitOfMass.KILOGRAMS,
        device_class=SensorDeviceClass.WEIGHT,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=value_fn,
        needs=needs,
    )


def _pct(key: str, value_fn) -> PersonSensorDescription:
    return PersonSensorDescription(
        key=key,
        translation_key=key,
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=value_fn,
        needs="supports_impedance",
    )


PERSON_SENSORS: tuple[PersonSensorDescription, ...] = (
    _kg("weight", lambda r: r.measurement.weight_kg),
    PersonSensorDescription(
        key="impedance",
        translation_key="impedance",
        native_unit_of_measurement="Ω",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=lambda r: r.measurement.impedance_ohm,
        needs="supports_impedance",
    ),
    PersonSensorDescription(
        key="heart_rate",
        translation_key="heart_rate",
        native_unit_of_measurement="bpm",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda r: r.measurement.heart_rate,
        needs="supports_heart_rate",
    ),
    PersonSensorDescription(
        key="bmi",
        translation_key="bmi",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=lambda r: r.composition.bmi,
    ),
    PersonSensorDescription(
        key="bmr",
        translation_key="bmr",
        native_unit_of_measurement=UnitOfEnergy.KILO_CALORIE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        value_fn=lambda r: r.composition.bmr,
    ),
    PersonSensorDescription(
        key="visceral_fat",
        translation_key="visceral_fat",
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=lambda r: r.composition.visceral_fat,
    ),
    _pct("body_fat", lambda r: r.composition.body_fat_pct),
    _pct("water", lambda r: r.composition.water_pct),
    _kg("lean_body_mass", lambda r: r.composition.lean_body_mass_kg, "supports_impedance"),
    _kg("muscle_mass", lambda r: r.composition.muscle_mass_kg, "supports_impedance"),
    _kg("bone_mass", lambda r: r.composition.bone_mass_kg, "supports_impedance"),
    PersonSensorDescription(
        key="last_measurement",
        translation_key="last_measurement",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda r: r.measurement.timestamp,
    ),
)


class EufyLifePersonSensorEntity(RestoreSensor):
    """A value of the last measurement assigned to one person."""

    _attr_has_entity_name = True
    _attr_should_poll = False
    entity_description: PersonSensorDescription

    def __init__(
        self,
        entry_id: str,
        data: EufyLifeData,
        person: Person,
        description: PersonSensorDescription,
    ) -> None:
        self.entity_description = description
        self._entry_id = entry_id
        self._person_id = person.id
        self._attr_unique_id = f"{data.address}_{person.id}_{description.key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{entry_id}_{person.id}")},
            name=person.name,
            manufacturer="eufy",
            model=f"{MODEL_TO_NAME[data.model]} – Person",
            via_device=(DOMAIN, data.address),
        )

    @callback
    def _handle_result(self, result: PersonResult) -> None:
        value = self.entity_description.value_fn(result)
        if value is not None:
            self._attr_native_value = value
            self.async_write_ha_state()

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        last_state = await self.async_get_last_state()
        last_sensor_data = await self.async_get_last_sensor_data()
        if last_state and last_sensor_data and last_state.state not in IGNORED_STATES:
            self._attr_native_value = last_sensor_data.native_value
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                signal_person_update(self._entry_id, self._person_id),
                self._handle_result,
            )
        )
