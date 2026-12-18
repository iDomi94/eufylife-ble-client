"""Config flow for the EufyLife integration."""

from __future__ import annotations

from typing import Any
import uuid

import voluptuous as vol

from homeassistant.components import bluetooth
from homeassistant.components.bluetooth import (
    BluetoothServiceInfoBleak,
    async_discovered_service_info,
)
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_ADDRESS, CONF_MODEL, CONF_NAME
from homeassistant.core import callback
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
)
from homeassistant.util import dt as dt_util

from .const import CONF_PERSONS, CONF_TOLERANCE, DEFAULT_TOLERANCE_KG, DOMAIN
from .eufylife_ble_client import MODEL_TO_NAME
from .measurement import Sex, format_birthdate, parse_birthdate


class EufyLifeConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for EufyLife."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Persons and assignment settings."""
        return EufyLifeOptionsFlow()

    def __init__(self) -> None:
        """Initialize the config flow."""
        self._discovery_info: BluetoothServiceInfoBleak | None = None
        self._discovered_devices: dict[str, str] = {}

    async def async_step_bluetooth(
        self, discovery_info: BluetoothServiceInfoBleak
    ) -> ConfigFlowResult:
        """Handle the bluetooth discovery step."""
        await self.async_set_unique_id(discovery_info.address)
        self._abort_if_unique_id_configured()

        if discovery_info.name not in MODEL_TO_NAME:
            return self.async_abort(reason="not_supported")

        self._discovery_info = discovery_info
        return await self.async_step_bluetooth_confirm()

    async def async_step_bluetooth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Confirm discovery."""
        assert self._discovery_info is not None
        discovery_info = self._discovery_info

        model_name = MODEL_TO_NAME.get(discovery_info.name)
        assert model_name is not None

        if user_input is not None:
            return self.async_create_entry(
                title=model_name, data={CONF_MODEL: discovery_info.name}
            )

        self._set_confirm_only()
        placeholders = {"name": model_name}
        self.context["title_placeholders"] = placeholders
        return self.async_show_form(
            step_id="bluetooth_confirm", description_placeholders=placeholders
        )

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the user step to pick discovered device."""
        if user_input is not None:
            address = user_input[CONF_ADDRESS]
            await self.async_set_unique_id(address, raise_on_progress=False)
            self._abort_if_unique_id_configured()

            model = self._discovered_devices[address]
            return self.async_create_entry(
                title=MODEL_TO_NAME[model],
                data={CONF_MODEL: model},
            )

        # The scale's name ("eufy T9130") often only arrives in the scan
        # response, so ask the proxies for an active scan where HA offers it.
        request_active_scan = getattr(bluetooth, "async_request_active_scan", None)
        if request_active_scan is not None:
            await request_active_scan(self.hass)

        current_addresses = self._async_current_ids()
        for discovery_info in async_discovered_service_info(self.hass, False):
            address = discovery_info.address
            if (
                address in current_addresses
                or address in self._discovered_devices
                or discovery_info.name not in MODEL_TO_NAME
            ):
                continue
            self._discovered_devices[address] = discovery_info.name

        if not self._discovered_devices:
            return self.async_abort(reason="no_devices_found")

        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {vol.Required(CONF_ADDRESS): vol.In(self._discovered_devices)}
            ),
        )


CONF_PERSON = "person"
CONF_HEIGHT = "height_cm"
CONF_BIRTHDATE = "birthdate"
CONF_SEX = "sex"
CONF_START_WEIGHT = "start_weight_kg"


def _number(minimum: float, maximum: float, step: float, unit: str) -> NumberSelector:
    return NumberSelector(
        NumberSelectorConfig(
            min=minimum,
            max=maximum,
            step=step,
            unit_of_measurement=unit,
            mode=NumberSelectorMode.BOX,
        )
    )


def _person_schema(defaults: dict[str, Any]) -> vol.Schema:
    def default(key: str) -> dict[str, Any]:
        return {"default": defaults[key]} if key in defaults else {}

    return vol.Schema(
        {
            vol.Required(CONF_NAME, **default(CONF_NAME)): TextSelector(),
            vol.Required(CONF_HEIGHT, **default(CONF_HEIGHT)): _number(
                50, 250, 1, "cm"
            ),
            vol.Required(CONF_BIRTHDATE, **default(CONF_BIRTHDATE)): TextSelector(),
            vol.Required(CONF_SEX, **default(CONF_SEX)): SelectSelector(
                SelectSelectorConfig(
                    options=[sex.value for sex in Sex],
                    translation_key=CONF_SEX,
                    mode=SelectSelectorMode.LIST,
                )
            ),
            vol.Required(CONF_START_WEIGHT, **default(CONF_START_WEIGHT)): _number(
                2, 250, 0.1, "kg"
            ),
        }
    )


def _validate_person(
    user_input: dict[str, Any], persons: list[dict[str, Any]], own_id: str | None
) -> tuple[dict[str, Any], dict[str, str]]:
    """Check the form; return the person data to store and the errors."""
    errors: dict[str, str] = {}
    if any(
        p[CONF_NAME] == user_input[CONF_NAME] and p["id"] != own_id for p in persons
    ):
        errors[CONF_NAME] = "name_exists"
    born = parse_birthdate(user_input[CONF_BIRTHDATE], dt_util.now().date())
    if born is None:
        errors[CONF_BIRTHDATE] = "invalid_birthdate"
        return user_input, errors
    return {**user_input, CONF_BIRTHDATE: born.isoformat()}, errors


def _form_defaults(person: dict[str, Any]) -> dict[str, Any]:
    """Stored person -> form defaults (date of birth as 01.06.1990)."""
    return {**person, CONF_BIRTHDATE: format_birthdate(person[CONF_BIRTHDATE])}


class EufyLifeOptionsFlow(OptionsFlow):
    """Manage the persons the scale assigns weighings to."""

    def __init__(self) -> None:
        self._person_id: str | None = None

    @property
    def _persons(self) -> list[dict[str, Any]]:
        return list(self.config_entry.options.get(CONF_PERSONS, []))

    def _save(self, persons: list[dict[str, Any]] | None = None, **changes: Any) -> ConfigFlowResult:
        options = dict(self.config_entry.options)
        if persons is not None:
            options[CONF_PERSONS] = persons
        options.update(changes)
        return self.async_create_entry(data=options)

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        menu = ["add_person"]
        if self._persons:
            menu += ["select_person", "remove_person"]
        menu.append("settings")
        return self.async_show_menu(step_id="init", menu_options=menu)

    async def async_step_add_person(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            person, errors = _validate_person(user_input, self._persons, None)
            if not errors:
                return self._save(self._persons + [{"id": uuid.uuid4().hex, **person}])
        return self.async_show_form(
            step_id="add_person",
            data_schema=_person_schema(user_input or {}),
            errors=errors,
        )

    def _person_choice(self) -> vol.Schema:
        return vol.Schema(
            {
                vol.Required(CONF_PERSON): SelectSelector(
                    SelectSelectorConfig(
                        options=[
                            {"value": p["id"], "label": p[CONF_NAME]}
                            for p in self._persons
                        ]
                    )
                )
            }
        )

    async def async_step_select_person(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            self._person_id = user_input[CONF_PERSON]
            return await self.async_step_edit_person()
        return self.async_show_form(
            step_id="select_person", data_schema=self._person_choice()
        )

    async def async_step_edit_person(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        persons = self._persons
        index = next(i for i, p in enumerate(persons) if p["id"] == self._person_id)
        errors: dict[str, str] = {}
        if user_input is not None:
            person, errors = _validate_person(user_input, persons, self._person_id)
            if not errors:
                persons[index] = {**persons[index], **person}
                return self._save(persons)
        return self.async_show_form(
            step_id="edit_person",
            data_schema=_person_schema(user_input or _form_defaults(persons[index])),
            errors=errors,
            description_placeholders={"name": persons[index][CONF_NAME]},
        )

    async def async_step_remove_person(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self._save(
                [p for p in self._persons if p["id"] != user_input[CONF_PERSON]]
            )
        return self.async_show_form(
            step_id="remove_person", data_schema=self._person_choice()
        )

    async def async_step_settings(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        if user_input is not None:
            return self._save(**user_input)
        return self.async_show_form(
            step_id="settings",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_TOLERANCE,
                        default=self.config_entry.options.get(
                            CONF_TOLERANCE, DEFAULT_TOLERANCE_KG
                        ),
                    ): _number(0.5, 20, 0.5, "kg"),
                }
            ),
        )
