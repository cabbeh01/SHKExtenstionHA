"""Sensor platform for Södra Hallands Kraft."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import UnitOfEnergy
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DEFAULT_NAME, DOMAIN, UNRECORDED_ATTRIBUTES
from .coordinator import SHKDataUpdateCoordinator


@dataclass(frozen=True, kw_only=True)
class SHKSensorEntityDescription(SensorEntityDescription):
    """Describes an SHK sensor."""

    value_fn: Callable[[dict[str, Any]], float | None]
    attr_fn: Callable[[dict[str, Any]], dict[str, Any]] | None = None


SENSORS: tuple[SHKSensorEntityDescription, ...] = (
    SHKSensorEntityDescription(
        key="energy_consumption",
        translation_key="energy_consumption",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL_INCREASING,
        value_fn=lambda data: data.get("total"),
        attr_fn=lambda data: {
            "last_updated": data.get("last_updated"),
            "meter_id": data.get("meter_id"),
            "site_id": data.get("site_id"),
            "service_id": data.get("service_id"),
            "customer_id": data.get("customer_id"),
            "site_name": data.get("site_name"),
            "resolution": data.get("resolution"),
            # Single history series for ApexCharts (capped + unrecorded).
            "history": data.get("history") or [],
        },
    ),
    SHKSensorEntityDescription(
        key="energy_consumption_total",
        translation_key="energy_consumption_total",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        value_fn=lambda data: data.get("total"),
    ),
    SHKSensorEntityDescription(
        key="energy_consumption_today",
        translation_key="energy_consumption_today",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        value_fn=lambda data: data.get("today"),
    ),
    SHKSensorEntityDescription(
        key="energy_consumption_yesterday",
        translation_key="energy_consumption_yesterday",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        value_fn=lambda data: data.get("yesterday"),
    ),
    SHKSensorEntityDescription(
        key="energy_consumption_this_month",
        translation_key="energy_consumption_this_month",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        value_fn=lambda data: data.get("this_month"),
    ),
    SHKSensorEntityDescription(
        key="energy_consumption_last_month",
        translation_key="energy_consumption_last_month",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        value_fn=lambda data: data.get("last_month"),
    ),
    SHKSensorEntityDescription(
        key="last_hour",
        translation_key="last_hour",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        device_class=SensorDeviceClass.ENERGY,
        state_class=SensorStateClass.TOTAL,
        value_fn=lambda data: data.get("last_hour"),
        attr_fn=lambda data: {
            "last_updated": data.get("last_hour_at") or data.get("last_updated"),
            "meter_id": data.get("meter_id"),
            "resolution": data.get("resolution"),
        },
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up SHK sensors from a config entry."""
    coordinator: SHKDataUpdateCoordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities(
        SHKSensor(coordinator, entry, description) for description in SENSORS
    )


class SHKSensor(CoordinatorEntity[SHKDataUpdateCoordinator], SensorEntity):
    """Representation of an SHK consumption sensor."""

    entity_description: SHKSensorEntityDescription
    _attr_has_entity_name = True
    _unrecorded_attributes = UNRECORDED_ATTRIBUTES

    def __init__(
        self,
        coordinator: SHKDataUpdateCoordinator,
        entry: ConfigEntry,
        description: SHKSensorEntityDescription,
    ) -> None:
        super().__init__(coordinator)
        self.entity_description = description
        self._attr_unique_id = f"{entry.entry_id}_{description.key}"
        site_name = entry.data.get("site_name") or entry.title or DEFAULT_NAME
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry.entry_id)},
            "name": site_name,
            "manufacturer": "Södra Hallands Kraft",
            "model": "Mina Sidor",
        }

    @property
    def native_value(self) -> float | None:
        if not self.coordinator.data:
            return None
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        if not self.coordinator.data or not self.entity_description.attr_fn:
            return None
        return self.entity_description.attr_fn(self.coordinator.data)

    @property
    def available(self) -> bool:
        if self.entity_description.key == "last_hour":
            return (
                super().available
                and self.coordinator.data is not None
                and self.coordinator.data.get("last_hour") is not None
            )
        return super().available
