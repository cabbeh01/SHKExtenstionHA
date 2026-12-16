"""Constants for the Södra Hallands Kraft integration."""

from datetime import timedelta

DOMAIN = "sodra_hallands_kraft"

CONF_SITE_ID = "site_id"
CONF_SERVICE_ID = "service_id"
CONF_METER_ID = "meter_id"
CONF_CUSTOMER_ID = "customer_id"
CONF_SITE_NAME = "site_name"
CONF_PAYLOAD = "payload"
CONF_RESOLUTION = "resolution"

DEFAULT_NAME = "Södra Hallands Kraft"
DEFAULT_SCAN_INTERVAL = timedelta(hours=1)
DEFAULT_RESOLUTION = "day"

# Keep attribute payloads under HA recorder's 16 KiB limit (~50 B/point).
MAX_HISTORY_POINTS = 280

# Attributes that must stay available for ApexCharts but should not be recorded.
UNRECORDED_ATTRIBUTES = frozenset(
    {
        "history",
        "history_daily",
        "history_hourly",
    }
)

# Portal identifiers for electricity consumption.
UTILITY_ID_ELECTRICITY = "E"
TARGET_UNIT_KWH = "kWh"

INTERVAL_DAY = "DAY"
INTERVAL_HOUR = "HOUR"

# SHK portal resolution settings observed in DevTools:
# - day:  Interval=DAY,  IntervalEnum=3
# - hour: Interval=HOUR, IntervalEnum=4, Show15Min=true
# - 15min: Interval=HOUR, IntervalEnum=6, Show15Min=true
RESOLUTION_DAY = "day"
RESOLUTION_HOUR = "hour"
RESOLUTION_15MIN = "15min"

RESOLUTION_OPTIONS = [RESOLUTION_DAY, RESOLUTION_HOUR, RESOLUTION_15MIN]

RESOLUTION_SETTINGS: dict[str, dict] = {
    RESOLUTION_DAY: {
        "interval": INTERVAL_DAY,
        "interval_enum": 3,
        "show_15min": False,
        "lookback_days": None,  # year-to-date
        "label": "daily",
    },
    RESOLUTION_HOUR: {
        "interval": INTERVAL_HOUR,
        "interval_enum": 4,
        "show_15min": True,
        "lookback_days": 14,
        "label": "hourly",
    },
    RESOLUTION_15MIN: {
        "interval": INTERVAL_HOUR,
        "interval_enum": 6,
        "show_15min": True,
        "lookback_days": 3,
        "label": "15min",
    },
}
