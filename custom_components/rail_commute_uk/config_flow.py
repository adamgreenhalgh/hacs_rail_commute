"""Config flow."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_API_KEY
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import RailAuthError, RailError, RailRequestError, fetch_board
from .const import (
    CONF_CHANGE,
    CONF_HOME,
    CONF_LONDON,
    CONF_MIN_CHANGE,
    CONF_NAMES,
    CONF_ONWARD,
    CONF_ONWARD_NAME,
    CONF_SPLITS,
    CONF_WALK,
    DEFAULT_MIN_CHANGE,
    DEFAULT_ONWARD,
    DEFAULT_WALK,
    DOMAIN,
)

API_KEY_SELECTOR = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))
USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_API_KEY): API_KEY_SELECTOR,
        vol.Required(CONF_HOME): str,
        vol.Required(CONF_CHANGE): str,
        vol.Required(CONF_LONDON): str,
        vol.Optional(CONF_SPLITS): str,
        vol.Required(CONF_ONWARD_NAME): str,
    }
)


def _minutes(low: int, high: int) -> vol.All:
    return vol.All(
        NumberSelector(
            NumberSelectorConfig(
                min=low,
                max=high,
                step=1,
                mode=NumberSelectorMode.BOX,
                unit_of_measurement="min",
            )
        ),
        vol.Coerce(int),
    )


OPTIONS_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_WALK, default=DEFAULT_WALK): _minutes(0, 90),
        vol.Required(CONF_MIN_CHANGE, default=DEFAULT_MIN_CHANGE): _minutes(1, 60),
        vol.Required(CONF_ONWARD, default=DEFAULT_ONWARD): _minutes(0, 90),
    }
)


class RailCommuteConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle setup."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: Any) -> RailCommuteOptionsFlow:
        """Return the options flow."""
        return RailCommuteOptionsFlow()

    async def _names(
        self, api_key: str, stations: list[str]
    ) -> tuple[dict[str, str], str | None]:
        """Look up station names, which also checks the key and the codes."""
        session = async_get_clientsession(self.hass)
        names: dict[str, str] = {}
        for crs in stations:
            try:
                board = await fetch_board(session, api_key, crs)
            except RailAuthError:
                return names, "invalid_auth"
            except RailRequestError:
                return names, "invalid_station"
            except RailError:
                return names, "cannot_connect"
            if not (name := board.get("locationName")):
                return names, "invalid_station"
            names[crs] = str(name).removeprefix("London ")
        return names, None

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the key and the route."""
        errors: dict[str, str] = {}
        if user_input is not None:
            data: dict[str, Any] = {
                **user_input,
                CONF_API_KEY: user_input[CONF_API_KEY].strip(),
            }
            for key in (CONF_HOME, CONF_CHANGE, CONF_LONDON):
                data[key] = data[key].strip().upper()
            data[CONF_SPLITS] = list(
                dict.fromkeys(
                    re.findall(r"[^\s,]+", user_input.get(CONF_SPLITS, "").upper())
                )
            )
            route = [data[CONF_HOME], data[CONF_CHANGE], data[CONF_LONDON]]
            stations = list(dict.fromkeys([*route, *data[CONF_SPLITS]]))
            if any(not re.fullmatch(r"[A-Z]{3}", crs) for crs in stations):
                errors["base"] = "invalid_station"
            elif len(set(route)) < 3:
                errors["base"] = "same_station"
            else:
                await self.async_set_unique_id("_".join(route))
                self._abort_if_unique_id_configured()
                names, error = await self._names(data[CONF_API_KEY], stations)
                if error:
                    errors["base"] = error
                else:
                    data[CONF_NAMES] = names
                    return self.async_create_entry(
                        title=f"{names[route[0]]} to {data[CONF_ONWARD_NAME]}",
                        data=data,
                    )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(USER_SCHEMA, user_input),
            errors=errors,
            description_placeholders={"url": "https://raildata.org.uk"},
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Handle a rejected key."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for a new key."""
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()
        if user_input is not None:
            api_key = user_input[CONF_API_KEY].strip()
            _, error = await self._names(api_key, [entry.data[CONF_HOME]])
            if error is None:
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_API_KEY: api_key}
                )
            errors["base"] = error
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_API_KEY): API_KEY_SELECTOR}),
            errors=errors,
        )


class RailCommuteOptionsFlow(OptionsFlowWithReload):
    """Handle timings."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the timings."""
        if user_input is not None:
            return self.async_create_entry(
                data={**self.config_entry.options, **user_input}
            )
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                OPTIONS_SCHEMA, self.config_entry.options
            ),
        )
