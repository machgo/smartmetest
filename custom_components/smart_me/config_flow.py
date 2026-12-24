from __future__ import annotations

from typing import Any

import aiohttp
import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
)

from .const import (
    API_BASE_URL,
    CONF_APARTMENT_METER,
    CONF_GRID_METER,
    CONF_SCAN_INTERVAL,
    CONF_SOLAR_DIVISOR,
    CONF_SOLAR_METER,
    CONF_WALLBOX_METER,
    DEFAULT_SCAN_INTERVAL,
    DEFAULT_SOLAR_DIVISOR,
    DOMAIN,
    MAX_SCAN_INTERVAL,
    MIN_SCAN_INTERVAL,
)

STEP_USER_DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_USERNAME): str,
        vol.Required(CONF_PASSWORD): str,
    }
)


class SmartMeConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return SmartMeOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            try:
                session = async_get_clientsession(self.hass)
                async with session.get(
                    f"{API_BASE_URL}/Devices",
                    auth=aiohttp.BasicAuth(
                        user_input[CONF_USERNAME], user_input[CONF_PASSWORD]
                    ),
                    timeout=aiohttp.ClientTimeout(total=10),
                ) as response:
                    if response.status == 401:
                        errors["base"] = "invalid_auth"
                    elif not response.ok:
                        errors["base"] = "cannot_connect"
            except aiohttp.ClientError:
                errors["base"] = "cannot_connect"

            if not errors:
                await self.async_set_unique_id(user_input[CONF_USERNAME].lower())
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=user_input[CONF_USERNAME],
                    data=user_input,
                )

        return self.async_show_form(
            step_id="user",
            data_schema=STEP_USER_DATA_SCHEMA,
            errors=errors,
        )


class SmartMeOptionsFlow(OptionsFlow):
    """Options flow to configure shared solar / ZEV Energy Dashboard sensors."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        errors: dict[str, str] = {}

        coordinator = self.hass.data.get(DOMAIN, {}).get(self.config_entry.entry_id)
        devices: list[dict[str, Any]] = coordinator.data if coordinator else []

        meter_options: list[SelectOptionDict] = [
            SelectOptionDict(value="", label="— None —")
        ]
        for device in devices:
            dev_id = device.get("id")
            if not dev_id:
                continue
            name = device.get("name") or dev_id
            serial = device.get("serial")
            label = f"{name} ({serial})" if serial else str(name)
            meter_options.append(SelectOptionDict(value=str(dev_id), label=label))

        if user_input is not None:
            apt = user_input.get(CONF_APARTMENT_METER) or ""
            solar = user_input.get(CONF_SOLAR_METER) or ""
            grid = user_input.get(CONF_GRID_METER) or ""
            wallbox = user_input.get(CONF_WALLBOX_METER) or ""
            divisor = float(user_input.get(CONF_SOLAR_DIVISOR, DEFAULT_SOLAR_DIVISOR))
            scan_interval = int(
                user_input.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
            )

            selected = [m for m in (apt, solar, grid, wallbox) if m]
            if bool(apt) != bool(solar):
                errors["base"] = "missing_meter"
            elif (grid or wallbox) and not (apt and solar):
                errors["base"] = "missing_meter"
            elif len(selected) != len(set(selected)):
                errors["base"] = "duplicate_meter"

            if not errors:
                return self.async_create_entry(
                    title="",
                    data={
                        CONF_SCAN_INTERVAL: max(
                            MIN_SCAN_INTERVAL, min(MAX_SCAN_INTERVAL, scan_interval)
                        ),
                        CONF_APARTMENT_METER: apt or None,
                        CONF_SOLAR_METER: solar or None,
                        CONF_GRID_METER: grid or None,
                        CONF_WALLBOX_METER: wallbox or None,
                        CONF_SOLAR_DIVISOR: max(1.0, divisor),
                    },
                )

        current = self.config_entry.options
        current_scan_interval = int(
            current.get(CONF_SCAN_INTERVAL, DEFAULT_SCAN_INTERVAL)
        )
        current_apt = current.get(CONF_APARTMENT_METER) or ""
        current_solar = current.get(CONF_SOLAR_METER) or ""
        current_grid = current.get(CONF_GRID_METER) or ""
        current_wallbox = current.get(CONF_WALLBOX_METER) or ""
        current_divisor = float(
            current.get(CONF_SOLAR_DIVISOR, DEFAULT_SOLAR_DIVISOR)
        )

        # Ensure previously saved IDs remain valid options even if temporarily absent
        known_ids = {opt["value"] for opt in meter_options}
        for saved_id in (current_apt, current_solar, current_grid, current_wallbox):
            if saved_id and saved_id not in known_ids:
                meter_options.append(
                    SelectOptionDict(value=saved_id, label=f"{saved_id} (offline)")
                )
                known_ids.add(saved_id)

        meter_selector = SelectSelector(
            SelectSelectorConfig(
                options=meter_options,
                mode=SelectSelectorMode.DROPDOWN,
            )
        )

        schema = vol.Schema(
            {
                vol.Optional(
                    CONF_SCAN_INTERVAL, default=current_scan_interval
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=MIN_SCAN_INTERVAL,
                        max=MAX_SCAN_INTERVAL,
                        step=5,
                        unit_of_measurement="s",
                        mode=NumberSelectorMode.BOX,
                    )
                ),
                vol.Optional(
                    CONF_APARTMENT_METER, default=current_apt
                ): meter_selector,
                vol.Optional(
                    CONF_SOLAR_METER, default=current_solar
                ): meter_selector,
                vol.Optional(
                    CONF_GRID_METER, default=current_grid
                ): meter_selector,
                vol.Optional(
                    CONF_WALLBOX_METER, default=current_wallbox
                ): meter_selector,
                vol.Optional(
                    CONF_SOLAR_DIVISOR, default=current_divisor
                ): NumberSelector(
                    NumberSelectorConfig(
                        min=1,
                        max=1000,
                        step=0.1,
                        mode=NumberSelectorMode.BOX,
                    )
                ),
            }
        )

        return self.async_show_form(
            step_id="init",
            data_schema=schema,
            errors=errors,
        )
