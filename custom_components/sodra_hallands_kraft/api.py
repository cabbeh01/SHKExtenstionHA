"""Async API client for Södra Hallands Kraft Mina Sidor."""

from __future__ import annotations

import copy
import json
import logging
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import aiohttp

from .const import (
    DEFAULT_RESOLUTION,
    MAX_HISTORY_POINTS,
    RESOLUTION_DAY,
    RESOLUTION_HOUR,
    RESOLUTION_SETTINGS,
)

_LOGGER = logging.getLogger(__name__)

STOCKHOLM_TZ = ZoneInfo("Europe/Stockholm")


class SHKError(Exception):
    """Base error for the SHK API."""


class SHKAuthenticationError(SHKError):
    """Raised when authentication fails or the session is invalid."""


class SHKConsumptionError(SHKError):
    """The portal failed to process a consumption request."""


class SHKDiscoveryError(SHKError):
    """The portal has no usable default electricity site."""


class SHKApi:
    """Talk to the SHK Mina Sidor portal using an aiohttp session."""

    BASE_URL = "https://portalshk.sodrahallandskraft.se"
    LOGIN_PAGE_URL = f"{BASE_URL}/default.aspx"
    AUTH_URL = f"{BASE_URL}/default.aspx/Authenticate"
    CONSUMPTION_URL = f"{BASE_URL}/Consumption/Consumption.aspx/GetConsumption"
    MODEL_URL = f"{CONSUMPTION_URL}ViewModelOnLoad"

    def __init__(
        self,
        session: aiohttp.ClientSession,
        username: str,
        password: str,
        *,
        payload_template: dict[str, Any] | None = None,
        resolution: str = DEFAULT_RESOLUTION,
        timeout: float = 30.0,
    ) -> None:
        self._session = session
        self._username = username
        self._password = password
        self._payload_template = parse_payload_input(payload_template or {})
        self.resolution = (
            resolution if resolution in RESOLUTION_SETTINGS else DEFAULT_RESOLUTION
        )
        self._timeout = aiohttp.ClientTimeout(total=timeout)
        self._authenticated = False

        meta = extract_site_metadata(self._payload_template)
        self.site_id = meta.get("site_id")
        self.service_id = meta.get("service_id")
        self.meter_id = meta.get("meter_id")
        self.customer_id = meta.get("customer_id")
        self.site_name = meta.get("site_name")

    @property
    def authenticated(self) -> bool:
        return self._authenticated

    async def authenticate(self) -> Any:
        """Authenticate and store session cookies on the client session."""
        self._authenticated = False
        self._session.cookie_jar.clear_domain("portalshk.sodrahallandskraft.se")
        headers = {
            "Accept": "application/json, text/javascript, */*; q=0.01",
            "Content-Type": "application/json; charset=utf-8",
            "X-Requested-With": "XMLHttpRequest",
            "Origin": self.BASE_URL,
            "Referer": self.LOGIN_PAGE_URL,
            "User-Agent": "HomeAssistant-SHK/0.1",
        }

        async with self._session.get(
            self.LOGIN_PAGE_URL,
            headers=headers,
            timeout=self._timeout,
        ) as response:
            response.raise_for_status()

        async with self._session.post(
            self.AUTH_URL,
            json={
                "user": self._username,
                "password": self._password,
                "captcha": "",
            },
            headers=headers,
            timeout=self._timeout,
        ) as response:
            response.raise_for_status()
            raw = await response.json(content_type=None)

        result = unwrap_aspnet_payload(raw)

        if result is False:
            self._authenticated = False
            raise SHKAuthenticationError("The portal reported that login failed.")

        if isinstance(result, dict):
            lowered = {str(k).lower(): v for k, v in result.items()}
            if lowered.get("success") is False or lowered.get("authenticated") is False:
                self._authenticated = False
                raise SHKAuthenticationError("The portal reported that login failed.")

        self._authenticated = True
        return result

    async def get_consumption(
        self,
        start: date,
        end: date,
        *,
        resolution: str = RESOLUTION_DAY,
    ) -> Any:
        """Fetch consumption for a date range, re-authenticating once on failure."""
        if not self._payload_template:
            raise SHKError(
                "No GetConsumption payload configured. Paste one from browser DevTools."
            )

        body = patch_consumption_template(
            self._payload_template,
            start=start,
            end=end,
            resolution=resolution,
        )
        refresh_model = False
        try:
            return await self._post_consumption(body)
        except SHKAuthenticationError:
            _LOGGER.debug("SHK session rejected, logging in again")
        except SHKConsumptionError:
            refresh_model = True
            _LOGGER.debug(
                "SHK HTTP 500, retrying %s from %s to %s after login",
                resolution, body["StartDate"], body["EndDate"],
            )

        await self.authenticate()
        if refresh_model:
            await self._refresh_consumption_model()
            body = patch_consumption_template(
                self._payload_template, start=start, end=end, resolution=resolution
            )
        return await self._post_consumption(body)

    async def async_update(self) -> dict[str, Any]:
        """Fetch and normalize the data Home Assistant sensors need."""
        if not self._authenticated:
            await self.authenticate()

        today = datetime.now(STOCKHOLM_TZ).date()
        yesterday = today - timedelta(days=1)
        month_start = today.replace(day=1)
        last_month_end = month_start - timedelta(days=1)
        last_month_start = last_month_end.replace(day=1)
        year_start = today.replace(month=1, day=1)

        # In January, include all of December without an extra portal request.
        daily = await self.get_consumption(
            min(year_start, last_month_start),
            today,
            resolution=RESOLUTION_DAY,
        )
        daily_points = extract_consumption_points(daily)
        compare = extract_compare_model(daily)

        today_kwh = sum_for_date(daily_points, today)
        yesterday_kwh = sum_for_date(daily_points, yesterday)
        month_kwh = sum_in_range(daily_points, month_start, today)
        last_month_kwh = sum_in_range(daily_points, last_month_start, last_month_end)
        total_kwh = sum_in_range(daily_points, year_start, today)

        selected = self.resolution
        settings = RESOLUTION_SETTINGS[selected]
        lookback = settings["lookback_days"]
        detail_start = (
            year_start if lookback is None else today - timedelta(days=lookback)
        )

        history_points = daily_points
        detail_points: list[dict[str, Any]] = []
        last_period_kwh: float | None = None
        last_period_at: datetime | None = None

        if selected != RESOLUTION_DAY:
            try:
                detail = await self.get_consumption(
                    detail_start,
                    today,
                    resolution=selected,
                )
                detail_points = extract_consumption_points(detail)
                if detail_points:
                    history_points = detail_points
                    latest = max(detail_points, key=lambda p: p["timestamp"])
                    last_period_kwh = latest["value"]
                    last_period_at = latest["timestamp"]
            except Exception:  # noqa: BLE001
                _LOGGER.debug(
                    "Detailed consumption (%s) not available",
                    selected,
                    exc_info=True,
                )
        else:
            # Optional hour fetch so last_hour can still populate when on daily history.
            try:
                hourly = await self.get_consumption(
                    yesterday,
                    today,
                    resolution=RESOLUTION_HOUR,
                )
                detail_points = extract_consumption_points(hourly)
                if detail_points:
                    latest = max(detail_points, key=lambda p: p["timestamp"])
                    last_period_kwh = latest["value"]
                    last_period_at = latest["timestamp"]
            except Exception:  # noqa: BLE001
                _LOGGER.debug("Hourly consumption not available", exc_info=True)

        return {
            "total": round(total_kwh, 3),
            "today": round(today_kwh, 3),
            "yesterday": round(yesterday_kwh, 3),
            "this_month": round(month_kwh, 3),
            "last_month": round(last_month_kwh, 3),
            "period_total": compare.get("curr_year_value"),
            "last_hour": None if last_period_kwh is None else round(last_period_kwh, 3),
            "last_hour_at": last_period_at.isoformat() if last_period_at else None,
            "meter_id": self.meter_id,
            "site_id": self.site_id,
            "service_id": self.service_id,
            "customer_id": self.customer_id,
            "site_name": self.site_name,
            "resolution": settings["label"],
            "last_updated": datetime.now(STOCKHOLM_TZ).isoformat(),
            "history": serialize_history(history_points),
            "history_daily": serialize_history(daily_points),
            "history_hourly": serialize_history(detail_points),
            "points": daily_points,
            "raw": daily,
        }

    def _consumption_headers(self) -> dict[str, str]:
        return {
            "Accept": "application/json, text/javascript, */*; q=0.01",
            "Content-Type": "application/json; charset=utf-8",
            "X-Requested-With": "XMLHttpRequest",
            "Origin": self.BASE_URL,
            "Referer": f"{self.BASE_URL}/consumption/consumption.aspx",
            "User-Agent": "HomeAssistant-SHK/0.1",
        }

    async def discover_payload(self) -> dict[str, Any]:
        """Load the signed-in portal's default electricity site."""
        async with self._session.post(
            self.MODEL_URL, headers=self._consumption_headers(), timeout=self._timeout
        ) as response:
            response.raise_for_status()
            view = unwrap_aspnet_payload(await response.json(content_type=None))
        model = view.get("ConsumptionModel") if isinstance(view, dict) else None
        if (
            not isinstance(model, dict)
            or not model.get("SiteId")
            or not model.get("CustomerId")
            or model.get("UtilityId") != "E"
            or model.get("TargetUnit") != "kWh"
            or model.get("IsProductionSelected")
        ):
            raise SHKDiscoveryError("No default electricity site available.")
        return {**model, "CompareType": "none", "selectedMeterServiceIds": "[]"}

    async def _refresh_consumption_model(self) -> None:
        """Recover stale form fields without switching to another default site."""
        try:
            model = await self.discover_payload()
        except (SHKError, aiohttp.ClientError, TimeoutError, ValueError):
            _LOGGER.debug("Could not refresh the portal model, keeping saved fields")
            return
        saved = self._payload_template
        if not self.site_id:
            return
        if any(
            saved.get(key) is None or str(saved[key]) != str(model.get(key))
            for key in ("SiteId", "CustomerId", "UtilityId")
        ):
            return
        meta = extract_site_metadata(model)
        if meta["service_id"] != self.service_id or meta["meter_id"] != self.meter_id:
            return
        if any(
            saved.get(key) != model.get(key)
            for key in ("IsProductionSelected", "ShowProduction", "TargetUnit")
        ):
            return
        self._payload_template = {
            **model,
            "CompareType": saved.get("CompareType") or "none",
            "selectedMeterServiceIds": saved.get("selectedMeterServiceIds", "[]"),
        }

    async def _post_consumption(self, request_body: dict[str, Any]) -> Any:
        async with self._session.post(
            self.CONSUMPTION_URL,
            json=normalize_consumption_body(request_body),
            headers=self._consumption_headers(),
            timeout=self._timeout,
        ) as response:
            if response.status in (401, 403):
                self._authenticated = False
                raise SHKAuthenticationError(
                    f"GetConsumption returned HTTP {response.status}"
                )
            if response.status == 500:
                # ASP.NET error bodies can include private request data.
                raise SHKConsumptionError(
                    f"GetConsumption returned HTTP 500 "
                    f"({request_body['Interval']}, {request_body['StartDate']} "
                    f"to {request_body['EndDate']}). Check consumption in Mina Sidor. "
                    "If it works there, refresh the GetConsumption payload "
                    "in the integration options."
                )
            response.raise_for_status()
            raw = await response.json(content_type=None)

        result = unwrap_aspnet_payload(raw)

        if result is False or result is None:
            self._authenticated = False
            raise SHKAuthenticationError("GetConsumption returned an empty/false payload")

        return result


def parse_payload_input(raw: str | dict[str, Any]) -> dict[str, Any]:
    """Keep the site fields accessible and retain the portal's meter selection."""
    if isinstance(raw, dict):
        value: Any = raw
    else:
        text = raw.strip()
        if not text:
            raise SHKError("Payload is empty.")
        try:
            value = json.loads(text)
        except json.JSONDecodeError as err:
            raise SHKError(f"Payload is not valid JSON: {err}") from err

    if not isinstance(value, dict):
        raise SHKError("Payload must be a JSON object.")

    if "data" in value:
        inner = value["data"]
        if isinstance(inner, str):
            try:
                inner = json.loads(inner)
            except json.JSONDecodeError as err:
                raise SHKError(f"Payload data field is not valid JSON: {err}") from err
        if not isinstance(inner, dict):
            raise SHKError("Payload data field must be a JSON object.")
        if "selectedMeterServiceIds" in value:
            return {**inner, "selectedMeterServiceIds": value["selectedMeterServiceIds"]}
        return inner

    return value


def extract_site_metadata(payload: dict[str, Any]) -> dict[str, str | None]:
    """Pull useful identifiers out of a captured GetConsumption body."""
    site_id = _as_str(payload.get("SiteId"))
    customer_id = _as_str(payload.get("CustomerId"))
    site_name = _as_str(payload.get("SiteName"))
    meter_id: str | None = None
    service_id: str | None = None

    node = payload.get("SelectedSiteGroupNode")
    if isinstance(node, dict):
        site_name = site_name or _as_str(node.get("SiteGroupName"))
        if not site_id:
            site_id = _as_str(node.get("SiteGroupId"))
        resolution = node.get("ConsumptionResolution")
        if isinstance(resolution, list) and resolution:
            first = resolution[0]
            if isinstance(first, dict):
                meter_id = _as_str(first.get("MeterId"))
                service_id = _as_str(first.get("ServiceId"))

    if not service_id:
        for key in (
            "SiteGroupDeliveryPointServices",
            "SiteGroupUtilityDeliveryPointServices",
        ):
            items = payload.get(key)
            if isinstance(items, list) and items and isinstance(items[0], dict):
                service_id = _as_str(items[0].get("DeliveryPointId"))
                if service_id:
                    break

    return {
        "site_id": site_id,
        "customer_id": customer_id,
        "site_name": site_name,
        "meter_id": meter_id,
        "service_id": service_id,
    }


def patch_consumption_template(
    template: dict[str, Any],
    *,
    start: date,
    end: date,
    resolution: str = RESOLUTION_DAY,
) -> dict[str, Any]:
    """Clone the captured body and patch date + resolution fields."""
    settings = RESOLUTION_SETTINGS.get(resolution, RESOLUTION_SETTINGS[RESOLUTION_DAY])
    body = copy.deepcopy(template)
    end_str = end.isoformat()
    body["StartDate"] = start.isoformat()
    body["EndDate"] = end_str
    body["DateInterval"] = end_str
    body["Interval"] = settings["interval"]
    body["IntervalEnum"] = settings["interval_enum"]
    body["Show15Min"] = settings["show_15min"]
    body["Loadoptions"] = ["Consumption"]
    body["GetConsumptionResolution"] = False
    body["IsPageLoad"] = False
    return body


def normalize_consumption_body(body: dict[str, Any]) -> dict[str, Any]:
    """Send both ASP.NET method arguments as JSON strings, as Mina Sidor expects."""
    data = parse_payload_input(body).copy()
    # Older config entries stored only the inner model. The portal sends
    # the string "[]" when no individual meters have been selected.
    meters = data.pop("selectedMeterServiceIds", "[]")
    if not isinstance(meters, str):
        meters = json.dumps(meters, ensure_ascii=False, separators=(",", ":"))
    return {
        "data": json.dumps(data, ensure_ascii=False, separators=(",", ":")),
        "selectedMeterServiceIds": meters,
    }


def unwrap_aspnet_payload(value: Any) -> Any:
    """Unwrap ASP.NET PageMethod responses that nest JSON inside {"d": ...}."""
    if isinstance(value, dict) and "d" in value:
        value = value["d"]

    for _ in range(3):
        if not isinstance(value, str):
            break
        stripped = value.strip()
        if not stripped:
            break
        try:
            value = json.loads(stripped)
        except (json.JSONDecodeError, TypeError):
            break

    return value


def serialize_history(
    points: list[dict[str, Any]],
    *,
    max_points: int = MAX_HISTORY_POINTS,
) -> list[dict[str, Any]]:
    """Convert internal points to HA/ApexCharts-friendly [{t, v}, ...] attrs.

    Only the newest points are kept so entity attributes stay under HA's
    recorder size limit (16 KiB).
    """
    if max_points > 0 and len(points) > max_points:
        points = points[-max_points:]

    history: list[dict[str, Any]] = []
    for point in points:
        timestamp = point["timestamp"]
        if hasattr(timestamp, "isoformat"):
            t_value = timestamp.isoformat()
        else:
            t_value = str(timestamp)
        history.append(
            {
                "t": t_value,
                "v": round(float(point["value"]), 3),
            }
        )
    return history


def extract_consumption_points(payload: Any) -> list[dict[str, Any]]:
    """Extract kWh points from a CGI ConsumptionViewModel response."""
    view = _as_consumption_view(payload)
    if view is not None:
        points = _extract_from_detailed_chart(view)
        if points:
            return points

    # Fallback for unexpected shapes.
    points: list[dict[str, Any]] = []
    _walk_for_points(payload, points)
    return _dedupe_points(points)


def extract_compare_model(payload: Any) -> dict[str, float | None]:
    """Read CompareModel totals when present."""
    view = _as_consumption_view(payload)
    if view is None:
        return {"curr_year_value": None, "last_year_value": None}

    compare = view.get("CompareModel")
    if not isinstance(compare, dict):
        return {"curr_year_value": None, "last_year_value": None}

    return {
        "curr_year_value": _as_float(compare.get("CurrYearValue")),
        "last_year_value": _as_float(compare.get("LastYearValue")),
    }


def _as_consumption_view(payload: Any) -> dict[str, Any] | None:
    """Normalize to the unwrapped ConsumptionViewModel object."""
    if not isinstance(payload, dict):
        return None

    if "DetailedConsumptionChart" in payload:
        return payload

    # Some callers may pass the still-wrapped {"d": {...}} form.
    inner = payload.get("d")
    if isinstance(inner, dict) and "DetailedConsumptionChart" in inner:
        return inner

    return None


def _extract_from_detailed_chart(view: dict[str, Any]) -> list[dict[str, Any]]:
    """Parse DetailedConsumptionChart.SeriesList[].data[] chart points."""
    chart = view.get("DetailedConsumptionChart")
    if not isinstance(chart, dict):
        return []

    series_list = chart.get("SeriesList")
    if not isinstance(series_list, list):
        return []

    # Prefer the electricity series (id "E"), otherwise take the first with data.
    candidates = [s for s in series_list if isinstance(s, dict)]
    preferred = [s for s in candidates if str(s.get("id", "")).upper() == "E"]
    ordered = preferred + [s for s in candidates if s not in preferred]

    points: list[dict[str, Any]] = []
    for series in ordered:
        data = series.get("data")
        if not isinstance(data, list):
            continue
        for item in data:
            if not isinstance(item, dict):
                continue
            parsed = _parse_chart_point(item)
            if parsed is not None:
                points.append(parsed)
        if points:
            break

    return _dedupe_points(points)


def _parse_chart_point(item: dict[str, Any]) -> dict[str, Any] | None:
    """Parse one DetailedConsumptionChart data point: {y, dateInterval, date}."""
    numeric = _as_float(item.get("y"))
    if numeric is None:
        return None

    # dateInterval is a clean "YYYY-MM-DD" (or datetime) string from the portal.
    timestamp = _parse_timestamp(
        item.get("dateInterval") or item.get("date") or item.get("Date")
    )
    if timestamp is None:
        return None

    return {"timestamp": timestamp, "value": numeric}


def _dedupe_points(points: list[dict[str, Any]]) -> list[dict[str, Any]]:
    unique: dict[tuple[str, float], dict[str, Any]] = {}
    for point in points:
        key = (point["timestamp"].isoformat(), float(point["value"]))
        unique[key] = point
    return sorted(unique.values(), key=lambda p: p["timestamp"])


def _walk_for_points(node: Any, out: list[dict[str, Any]]) -> None:
    if isinstance(node, list):
        if node and all(isinstance(item, dict) for item in node):
            parsed = [_parse_chart_point(item) for item in node]
            if any(item is not None for item in parsed):
                out.extend(item for item in parsed if item is not None)
                return
        for item in node:
            _walk_for_points(item, out)
        return

    if isinstance(node, dict):
        for key in ("SeriesList", "data", "Series", "Data"):
            if key in node:
                _walk_for_points(node[key], out)
        for value in node.values():
            if isinstance(value, (dict, list)):
                _walk_for_points(value, out)


def _as_float(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        return float(str(value).replace(",", "."))
    except (TypeError, ValueError):
        return None


def _parse_timestamp(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=STOCKHOLM_TZ)

    if isinstance(value, (int, float)):
        ts = float(value)
        if ts > 1_000_000_000_000:
            ts /= 1000.0
        return datetime.fromtimestamp(ts, tz=STOCKHOLM_TZ)

    text = str(value).strip()
    if not text:
        return None

    aspnet = _parse_aspnet_date(text)
    if aspnet is not None:
        return aspnet

    text = text.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        for fmt in (
            "%Y-%m-%d",
            "%Y-%m-%d %H:%M:%S",
            "%Y-%m-%dT%H:%M:%S",
        ):
            try:
                parsed = datetime.strptime(text, fmt)
                break
            except ValueError:
                continue
        else:
            return None

    return parsed if parsed.tzinfo else parsed.replace(tzinfo=STOCKHOLM_TZ)


def sum_for_date(points: list[dict[str, Any]], day: date) -> float:
    return sum(
        p["value"]
        for p in points
        if p["timestamp"].astimezone(STOCKHOLM_TZ).date() == day
    )


def sum_in_range(
    points: list[dict[str, Any]],
    start: date,
    end: date,
) -> float:
    total = 0.0
    for point in points:
        day = point["timestamp"].astimezone(STOCKHOLM_TZ).date()
        if start <= day <= end:
            total += point["value"]
    return total


def _as_str(value: Any) -> str | None:
    if value is None or value == "":
        return None
    return str(value)


def _parse_aspnet_date(text: str) -> datetime | None:
    """Parse /Date(milliseconds)/ including JSON-escaped \\/Date(...)\\/."""
    cleaned = text.replace("\\/", "/")
    if not (cleaned.startswith("/Date(") and cleaned.endswith(")/")):
        return None
    try:
        millis = int(cleaned[6:-2].split("+", 1)[0].split("-", 1)[0])
    except ValueError:
        return None
    return datetime.fromtimestamp(millis / 1000.0, tz=STOCKHOLM_TZ)
