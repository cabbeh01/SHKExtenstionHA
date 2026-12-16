"""Exercise the integration in Home Assistant with fictional portal data."""

from pathlib import Path
from shutil import copytree
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase
from unittest.mock import patch

import aiohttp
from homeassistant import config_entries, loader
from homeassistant.core import HomeAssistant
from homeassistant.helpers import (
    area_registry,
    device_registry,
    entity,
    entity_registry,
    floor_registry,
    frame,
    issue_registry,
    label_registry,
    template,
    translation,
)
from homeassistant.setup import async_setup_component

from custom_components.sodra_hallands_kraft.api import SHKApi
from custom_components.sodra_hallands_kraft.const import DOMAIN


class IntegrationTests(IsolatedAsyncioTestCase):
    async def test_setup_options_and_unload(self):
        """Drive the real user flow, first refresh, options reload and unload."""
        directory = self.enterContext(TemporaryDirectory())
        hass = HomeAssistant(directory)
        hass.config.skip_pip = True
        # Make the repo's custom_components package visible to HA discovery.
        copytree(
            Path(__file__).resolve().parents[1] / "custom_components",
            Path(directory) / "custom_components",
        )
        loader.async_setup(hass)
        for module in (entity, frame, template, translation, device_registry):
            if hasattr(module, "async_setup"):
                module.async_setup(hass)
        hass.config_entries = config_entries.ConfigEntries(hass, {})
        await hass.config_entries.async_initialize()
        for registry in (
            area_registry,
            device_registry,
            entity_registry,
            issue_registry,
            floor_registry,
            label_registry,
        ):
            await registry.async_load(hass)
        self.assertTrue(await async_setup_component(hass, "sensor", {}))
        # Avoid network discovery and DNS during this offline test.
        connector = aiohttp.TCPConnector(resolver=aiohttp.ThreadedResolver())

        async def close_connector():
            # Older aiohttp versions return an awaitable from a regular method.
            await connector.close()

        self.addAsyncCleanup(close_connector)
        self.enterContext(
            patch(
                "homeassistant.helpers.aiohttp_client._async_get_connector",
                return_value=connector,
            )
        )
        self.addAsyncCleanup(hass.async_stop, force=True)
        self.enterContext(patch.object(SHKApi, "authenticate"))
        self.enterContext(
            patch.object(SHKApi, "discover_payload", return_value={"SiteId": "example"})
        )
        update = self.enterContext(
            patch.object(
                SHKApi,
                "async_update",
                return_value={
                    "total": 11,
                    "today": 1,
                    "yesterday": 2,
                    "this_month": 4,
                    "last_month": 7,
                    "last_hour": 0.1,
                },
            )
        )
        flow = hass.config_entries.flow
        form = await flow.async_init(DOMAIN, context={"source": "user"})
        result = await flow.async_configure(
            form["flow_id"],
            {"username": "test", "password": "example", "resolution": "day"},
        )
        entry = result["result"]
        await hass.async_block_till_done()
        self.assertEqual(entry.state, config_entries.ConfigEntryState.LOADED)
        self.assertCountEqual(
            [float(s.state) for s in hass.states.async_all("sensor")],
            [11, 11, 1, 2, 4, 7, 0.1],
        )
        options = hass.config_entries.options
        form = await options.async_init(entry.entry_id)
        await options.async_configure(form["flow_id"], {"resolution": "hour"})
        await hass.async_block_till_done()
        self.assertEqual(entry.state, config_entries.ConfigEntryState.LOADED)
        self.assertEqual(hass.data[DOMAIN][entry.entry_id].api.resolution, "hour")
        self.assertEqual(update.await_count, 2)
        self.assertTrue(await hass.config_entries.async_unload(entry.entry_id))
        self.assertNotIn(entry.entry_id, hass.data[DOMAIN])
