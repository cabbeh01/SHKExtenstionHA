"""DataUpdateCoordinator for Södra Hallands Kraft."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_create_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import SHKApi, SHKAuthenticationError, SHKError
from .const import (
    CONF_PAYLOAD,
    CONF_RESOLUTION,
    DEFAULT_NAME,
    DEFAULT_RESOLUTION,
    DEFAULT_SCAN_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)


class SHKDataUpdateCoordinator(DataUpdateCoordinator[dict[str, Any]]):
    """Fetch SHK consumption on a fixed interval."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.entry = entry
        resolution = entry.options.get(
            CONF_RESOLUTION,
            entry.data.get(CONF_RESOLUTION, DEFAULT_RESOLUTION),
        )
        self.api = SHKApi(
            # Keep portal login cookies private to this config entry.
            async_create_clientsession(hass),
            entry.data[CONF_USERNAME],
            entry.data[CONF_PASSWORD],
            payload_template=entry.data.get(CONF_PAYLOAD) or {},
            resolution=resolution,
        )
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=entry.title or DEFAULT_NAME,
            update_interval=DEFAULT_SCAN_INTERVAL,
        )

    async def _async_update_data(self) -> dict[str, Any]:
        try:
            return await self.api.async_update()
        except SHKAuthenticationError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except SHKError as err:
            raise UpdateFailed(str(err)) from err
        except Exception as err:  # noqa: BLE001
            raise UpdateFailed(f"Unexpected SHK error: {err}") from err
