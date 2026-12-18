"""Turn scale states into per-person measurements."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime
import logging
from typing import Any

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .body_composition import BodyComposition, compute
from .const import (
    CONF_PERSONS,
    CONF_TOLERANCE,
    DEFAULT_TOLERANCE_KG,
    DOMAIN,
    EVENT_MEASUREMENT,
    MEASUREMENT_QUIET_SECONDS,
    signal_person_update,
)
from .eufylife_ble_client import EufyLifeBLEState
from .measurement import (
    Assignment,
    Measurement,
    MeasurementCollector,
    Person,
    assign_person,
)

_LOGGER = logging.getLogger(__name__)

STORAGE_VERSION = 1


@dataclass
class PersonResult:
    """The last measurement of a person, as the person sensors show it."""

    measurement: Measurement
    composition: BodyComposition


class MeasurementCoordinator:
    """Collect weighings from the scale, assign them and publish them."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry_id: str,
        address: str,
        options: dict[str, Any],
    ) -> None:
        self.hass = hass
        self.entry_id = entry_id
        self.address = address
        self.persons = [Person.from_dict(p) for p in options.get(CONF_PERSONS, [])]
        self.tolerance = float(options.get(CONF_TOLERANCE, DEFAULT_TOLERANCE_KG))
        self._collector = MeasurementCollector()
        self._cancel_timer: CALLBACK_TYPE | None = None
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry_id}"
        )
        # person id -> {"weight": last assigned kg, "start": start weight it was based on}
        self._last: dict[str, dict[str, float]] = {}

    async def async_load(self) -> None:
        data = await self._store.async_load() or {}
        stored = data.get("last", {})
        for person in self.persons:
            entry = stored.get(person.id)
            # A changed start weight in the options resets the learned weight.
            if entry and entry.get("start") == person.start_weight_kg:
                self._last[person.id] = entry

    @property
    def last_weights(self) -> dict[str, float]:
        return {pid: entry["weight"] for pid, entry in self._last.items()}

    @callback
    def handle_state(self, state: EufyLifeBLEState) -> None:
        """Client callback: one more state of the scale."""
        finished = self._collector.add(
            state.weight_kg,
            state.final_weight_kg,
            state.impedance,
            state.heart_rate,
            dt_util.utcnow(),
        )
        if finished is not None:
            self._process(finished)
        if self._collector.pending:
            self._restart_timer()

    def _restart_timer(self) -> None:
        if self._cancel_timer is not None:
            self._cancel_timer()
        self._cancel_timer = async_call_later(
            self.hass, MEASUREMENT_QUIET_SECONDS, self._timer_fired
        )

    @callback
    def _timer_fired(self, _now: datetime) -> None:
        self._cancel_timer = None
        if (finished := self._collector.finish()) is not None:
            self._process(finished)

    @callback
    def async_stop(self) -> None:
        if self._cancel_timer is not None:
            self._cancel_timer()
            self._cancel_timer = None

    def _process(self, measurement: Measurement) -> None:
        result = assign_person(
            self.persons, self.last_weights, measurement.weight_kg, self.tolerance
        )
        _LOGGER.debug("Measurement %s -> %s", measurement, result)

        event: dict[str, Any] = {
            "address": self.address,
            "assignment": result.result.value,
            "person_id": None,
            "person": None,
            "candidates": result.candidates,
            "weight": measurement.weight_kg,
            "impedance": measurement.impedance_ohm,
            "heart_rate": measurement.heart_rate,
            "timestamp": measurement.timestamp.isoformat(),
        }

        if result.result is Assignment.MATCHED and result.person is not None:
            person = result.person
            composition = compute(
                measurement.weight_kg,
                person.height_cm,
                person.age(dt_util.as_local(measurement.timestamp).date()),
                person.sex,
                measurement.impedance_ohm,
            )
            self._last[person.id] = {
                "weight": measurement.weight_kg,
                "start": person.start_weight_kg,
            }
            self._store.async_delay_save(lambda: {"last": self._last}, 1)
            event.update(person_id=person.id, person=person.name, **asdict(composition))
            async_dispatcher_send(
                self.hass,
                signal_person_update(self.entry_id, person.id),
                PersonResult(measurement, composition),
            )

        self.hass.bus.async_fire(EVENT_MEASUREMENT, event)
