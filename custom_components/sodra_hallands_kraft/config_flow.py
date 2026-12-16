"""Config flow for Södra Hallands Kraft."""

from __future__ import annotations

from typing import Any

import aiohttp
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import FlowResult
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.selector import SelectSelector, SelectSelectorConfig

from .api import (
    SHKApi,
    SHKAuthenticationError,
    SHKDiscoveryError,
    SHKError,
    extract_site_metadata,
    parse_payload_input,
)
from .const import (
    CONF_CUSTOMER_ID,
    CONF_METER_ID,
    CONF_PAYLOAD,
    CONF_RESOLUTION,
    CONF_SERVICE_ID,
    CONF_SITE_ID,
    CONF_SITE_NAME,
    DEFAULT_NAME,
    DEFAULT_RESOLUTION,
    DOMAIN,
    RESOLUTION_OPTIONS,
)

STEP_USER_DATA_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_USERNAME): str,
        vol.Required(CONF_PASSWORD): str,
        vol.Optional(CONF_PAYLOAD): str,
        vol.Required(CONF_RESOLUTION, default=DEFAULT_RESOLUTION): SelectSelector(
            SelectSelectorConfig(
                options=RESOLUTION_OPTIONS,
                mode="dropdown",
                translation_key=CONF_RESOLUTION,
            )
        ),
    }
)


async def _validate_input(
    hass: HomeAssistant,
    data: dict[str, Any],
) -> dict[str, Any]:
    """Use a manual override or discover the default site after login."""
    raw = data.get(CONF_PAYLOAD)
    payload = parse_payload_input(raw) if raw else None
    if payload is not None and not extract_site_metadata(payload).get("site_id"):
        raise SHKError("Payload is missing SiteId.")
    discovered = await _check_login(hass, data, discover=payload is None)
    if payload is None:
        assert discovered is not None
        payload = discovered
    meta = extract_site_metadata(payload)
    title = meta.get("site_name") or DEFAULT_NAME
    return {
        "title": title,
        CONF_PAYLOAD: payload,
        CONF_SITE_ID: meta.get("site_id"),
        CONF_SERVICE_ID: meta.get("service_id"),
        CONF_METER_ID: meta.get("meter_id"),
        CONF_CUSTOMER_ID: meta.get("customer_id"),
        CONF_SITE_NAME: meta.get("site_name"),
    }


async def _check_login(
    hass: HomeAssistant, data: dict[str, Any], *, discover: bool = False
) -> dict[str, Any] | None:
    """Validate login without changing the running integration's cookies."""
    session = async_create_clientsession(hass, auto_cleanup=False)
    try:
        api = SHKApi(session, data[CONF_USERNAME], data[CONF_PASSWORD])
        await api.authenticate()
        if discover:
            return await api.discover_payload()
        return None
    finally:
        session.detach()


class ConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for Södra Hallands Kraft."""

    VERSION = 1

    async def async_step_user(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> FlowResult:
        errors: dict[str, str] = {}

        if user_input is not None:
            cleaned = {
                CONF_USERNAME: user_input[CONF_USERNAME].strip(),
                CONF_PASSWORD: user_input[CONF_PASSWORD],
                CONF_PAYLOAD: (user_input.get(CONF_PAYLOAD) or "").strip(),
                CONF_RESOLUTION: user_input.get(CONF_RESOLUTION, DEFAULT_RESOLUTION),
            }

            await self.async_set_unique_id(cleaned[CONF_USERNAME].lower())
            self._abort_if_unique_id_configured()

            try:
                info = await _validate_input(self.hass, cleaned)
            except SHKAuthenticationError:
                errors["base"] = "invalid_auth"
            except SHKDiscoveryError:
                errors["base"] = "discovery_failed"
            except SHKError:
                errors["base"] = "invalid_payload"
            except (aiohttp.ClientError, TimeoutError, ValueError):
                errors["base"] = "cannot_connect"
            else:
                entry_data = {
                    CONF_USERNAME: cleaned[CONF_USERNAME],
                    CONF_PASSWORD: cleaned[CONF_PASSWORD],
                    CONF_PAYLOAD: info[CONF_PAYLOAD],
                    CONF_SITE_ID: info.get(CONF_SITE_ID),
                    CONF_SERVICE_ID: info.get(CONF_SERVICE_ID),
                    CONF_METER_ID: info.get(CONF_METER_ID),
                    CONF_CUSTOMER_ID: info.get(CONF_CUSTOMER_ID),
                    CONF_SITE_NAME: info.get(CONF_SITE_NAME),
                    CONF_RESOLUTION: cleaned[CONF_RESOLUTION],
                }
                return self.async_create_entry(
                    title=info["title"],
                    data=entry_data,
                    options={CONF_RESOLUTION: cleaned[CONF_RESOLUTION]},
                )

        return self.async_show_form(
            step_id="user",
            data_schema=STEP_USER_DATA_SCHEMA,
            errors=errors,
        )

    async def async_step_reauth(
        self,
        entry_data: dict[str, Any],
    ) -> FlowResult:
        """Handle reauthentication when the portal rejects credentials."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> FlowResult:
        errors: dict[str, str] = {}
        entry = self.hass.config_entries.async_get_entry(self.context["entry_id"])
        assert entry is not None

        if user_input is not None:
            data = {
                **entry.data,
                CONF_USERNAME: user_input[CONF_USERNAME].strip(),
                CONF_PASSWORD: user_input[CONF_PASSWORD],
            }
            try:
                await _check_login(self.hass, data)
            except SHKAuthenticationError:
                errors["base"] = "invalid_auth"
            except Exception:  # noqa: BLE001
                errors["base"] = "cannot_connect"
            else:
                return self.async_update_reload_and_abort(
                    entry,
                    data=data,
                    reason="reauth_successful",
                )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_USERNAME,
                        default=entry.data.get(CONF_USERNAME, ""),
                    ): str,
                    vol.Required(CONF_PASSWORD): str,
                }
            ),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> OptionsFlowHandler:
        return OptionsFlowHandler()


class OptionsFlowHandler(config_entries.OptionsFlow):
    """Allow changing resolution and replacing the GetConsumption payload."""

    async def async_step_init(
        self,
        user_input: dict[str, Any] | None = None,
    ) -> FlowResult:
        errors: dict[str, str] = {}
        current_resolution = self.config_entry.options.get(
            CONF_RESOLUTION,
            self.config_entry.data.get(CONF_RESOLUTION, DEFAULT_RESOLUTION),
        )

        if user_input is not None:
            resolution = user_input.get(CONF_RESOLUTION, DEFAULT_RESOLUTION)
            options = {CONF_RESOLUTION: resolution}
            new_data = {**self.config_entry.data, CONF_RESOLUTION: resolution}

            payload_raw = (user_input.get(CONF_PAYLOAD) or "").strip()
            if payload_raw:
                try:
                    payload = parse_payload_input(payload_raw)
                    meta = extract_site_metadata(payload)
                    if not meta.get("site_id"):
                        raise SHKError("Payload is missing SiteId.")
                except SHKError:
                    errors["base"] = "invalid_payload"
                else:
                    new_data.update(
                        {
                            CONF_PAYLOAD: payload,
                            CONF_SITE_ID: meta.get("site_id"),
                            CONF_SERVICE_ID: meta.get("service_id"),
                            CONF_METER_ID: meta.get("meter_id"),
                            CONF_CUSTOMER_ID: meta.get("customer_id"),
                            CONF_SITE_NAME: meta.get("site_name"),
                        }
                    )
                    self.hass.config_entries.async_update_entry(
                        self.config_entry,
                        data=new_data,
                        options=options,
                        title=meta.get("site_name") or self.config_entry.title,
                    )
                    return self.async_create_entry(title="", data=options)
            else:
                self.hass.config_entries.async_update_entry(
                    self.config_entry,
                    data=new_data,
                    options=options,
                )
                return self.async_create_entry(title="", data=options)

        return self.async_show_form(
            step_id="init",
            data_schema=vol.Schema(
                {
                    vol.Required(
                        CONF_RESOLUTION,
                        default=current_resolution,
                    ): SelectSelector(
                        SelectSelectorConfig(
                            options=RESOLUTION_OPTIONS,
                            mode="dropdown",
                            translation_key=CONF_RESOLUTION,
                        )
                    ),
                    vol.Optional(CONF_PAYLOAD, default=""): str,
                }
            ),
            errors=errors,
        )
