"""Static ZOGO Home tool declarations."""

from __future__ import annotations

from typing import Final

HOME_TOOL_NAMES: Final[frozenset[str]] = frozenset(
    {
        "home_incident_get",
        "home_readings_collect",
        "home_sensors_get_status",
        "home_devices_list_capabilities",
        "home_containment_precheck",
        "home_readback_collect",
        "home_valve_close",
    }
)

HOME_READ_TOOL_NAMES: Final[frozenset[str]] = frozenset(
    {
        "home_incident_get",
        "home_readings_collect",
        "home_sensors_get_status",
        "home_devices_list_capabilities",
        "home_containment_precheck",
        "home_readback_collect",
    }
)
