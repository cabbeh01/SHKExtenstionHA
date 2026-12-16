"""Offline SHK portal tests using fictional data and no Home Assistant runtime."""

import json
from datetime import date, datetime
from pathlib import Path
import sys
from types import ModuleType
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch

import shk_client

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "custom_components" / "sodra_hallands_kraft"
# Load the API and its relative imports without starting Home Assistant.
package = ModuleType("shk_test_component")
package.__path__ = [str(COMPONENT)]
sys.modules[package.__name__] = package
from shk_test_component import api

SITE = {
    "SiteId": "site-a",
    "CustomerId": "example",
    "UtilityId": "E",
    "TargetUnit": "kWh",
    "IsProductionSelected": False,
    "SelectedSiteGroupNode": {
        "ConsumptionResolution": [{"MeterId": "meter-a", "ServiceId": "service-a"}]
    },
}
PERIOD = (date(2026, 1, 1), date(2026, 3, 5))


def response(status=200, result=None):
    reply = MagicMock(status=status)
    reply.json = AsyncMock(return_value={"d": result})
    reply.__aenter__.return_value = reply
    return reply


class PortalTests(IsolatedAsyncioTestCase):
    def setUp(self):
        self.session = MagicMock()
        self.client = api.SHKApi(self.session, "user", "secret", payload_template=SITE)
        self.client.authenticate = AsyncMock()

    async def _update_on(self, day, readings):
        daily = {"DetailedConsumptionChart": {"SeriesList": [{"data": readings}]}}
        self.client.get_consumption = AsyncMock(side_effect=[daily, {}])

        class FixedClock(datetime):
            @classmethod
            def now(cls, tz=None):
                return cls(day.year, day.month, day.day, 0, 30, tzinfo=api.STOCKHOLM_TZ).astimezone(tz)

        with patch.object(api, "datetime", FixedClock):
            return await self.client.async_update()

    async def test_stockholm_new_year(self):
        readings = [
            {"dateInterval": "2025-12-01", "y": 6},
            {"dateInterval": "2025-12-31", "y": 17},
            {"dateInterval": "2026-01-01", "y": 3.5},
        ]
        result = await self._update_on(date(2026, 1, 1), readings)
        self.assertEqual(
            self.client.get_consumption.await_args_list[0].args,
            (date(2025, 12, 1), date(2026, 1, 1)),
        )
        self.assertEqual(result["last_month"], 23)
        self.assertEqual(result["yesterday"], 17)
        for key in ("today", "this_month", "total"):
            self.assertEqual(result[key], 3.5)

    async def test_previous_calendar_month_in_leap_year(self):
        readings = [
            {"dateInterval": "2024-01-31", "y": 10},
            {"dateInterval": "2024-02-01", "y": 2.25},
            {"dateInterval": "2024-02-29", "y": 3},
            {"dateInterval": "2024-03-01", "y": 4},
        ]
        result = await self._update_on(date(2024, 3, 15), readings)
        self.assertEqual(result["last_month"], 5.25)
        self.assertEqual(result["this_month"], 4)
        self.assertEqual(result["total"], 19.25)

    def test_request_format(self):
        for meters in ("[]", "[123]", [123]):
            body = {"data": json.dumps(SITE), "selectedMeterServiceIds": meters}
            parsed = api.parse_payload_input(json.dumps(body))
            sent = api.normalize_consumption_body(parsed)
            cli = shk_client.normalize_consumption_body(body)
            self.assertEqual(set(sent), {"data", "selectedMeterServiceIds"})
            self.assertEqual(set(cli), set(sent))
            for key in sent:
                self.assertEqual(json.loads(sent[key]), json.loads(cli[key]))
            self.assertEqual(json.loads(sent["data"]), SITE)
            self.assertEqual(json.loads(sent["selectedMeterServiceIds"]), [] if meters == "[]" else [123])
        self.assertEqual(api.normalize_consumption_body(SITE)["selectedMeterServiceIds"], "[]")

    async def test_default_site(self):
        self.session.post.return_value = response(result={"ConsumptionModel": SITE})
        model = await self.client.discover_payload()
        self.assertEqual(model["SiteId"], "site-a")
        self.assertEqual(model["CompareType"], "none")
        self.assertEqual(model["selectedMeterServiceIds"], "[]")
        self.assertNotIn("json", self.session.post.call_args.kwargs)

    async def test_invalid_default(self):
        for changes in ({"SiteId": None}, {"UtilityId": "W"}, {"IsProductionSelected": True}):
            self.session.post.return_value = response(result={"ConsumptionModel": SITE | changes})
            with self.assertRaises(api.SHKError):
                await self.client.discover_payload()

    async def test_recover_stale_model(self):
        model = SITE | {"MaxAllowedSeries": [1]}
        self.session.post.side_effect = [
            response(500), response(result={"ConsumptionModel": model}), response(result={"ok": True})
        ]
        await self.client.get_consumption(*PERIOD)
        self.client.authenticate.assert_awaited_once()
        data = json.loads(self.session.post.call_args.kwargs["json"]["data"])
        self.assertEqual(data["MaxAllowedSeries"], [1])
        self.assertEqual(data["StartDate"], "2026-01-01")
        self.assertEqual(data["EndDate"], "2026-03-05")

    async def test_do_not_switch_site_or_meter(self):
        for changes in ({"SiteId": "site-b"}, {"CustomerId": "other"}, {"SelectedSiteGroupNode": {}}):
            self.session.post.return_value = response(result={"ConsumptionModel": SITE | changes})
            await self.client._refresh_consumption_model()
            self.assertEqual(self.client._payload_template, SITE)

    async def test_repeated_failure_is_bounded_and_private(self):
        self.session.post.side_effect = [
            response(500), response(result=None), response(500, "secret")
        ]
        with self.assertRaises(api.SHKConsumptionError) as raised:
            await self.client.get_consumption(*PERIOD)
        self.assertEqual(self.session.post.call_count, 3)
        self.assertNotIn("secret", str(raised.exception))
        self.assertNotIn("site-a", str(raised.exception))

    async def test_expired_session(self):
        self.session.post.side_effect = [response(401), response(result={"ok": True})]
        self.assertEqual(await self.client.get_consumption(*PERIOD), {"ok": True})
        self.client.authenticate.assert_awaited_once()

    def test_translations(self):
        def keys(obj):
            return {k: keys(v) for k, v in obj.items()} if isinstance(obj, dict) else None

        strings = json.loads((COMPONENT / "strings.json").read_text(encoding="utf-8"))
        for lang in ("en", "sv"):
            path = COMPONENT / "translations" / f"{lang}.json"
            self.assertEqual(keys(strings), keys(json.loads(path.read_text(encoding="utf-8"))))
