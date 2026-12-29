"""Disruption sensors."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DISRUPTION_DELAY
from .coordinator import RailCommuteConfigEntry
from .entity import DIRECTIONS, DirectionEntity
from .sensor import clock

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RailCommuteConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the binary sensors."""
    async_add_entities(
        DisruptionSensor(entry.runtime_data, direction, "disruption")
        for direction in DIRECTIONS
    )


class DisruptionSensor(DirectionEntity, BinarySensorEntity):
    """On when the next journey is not running as it should."""

    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    @property
    def reasons(self) -> list[str]:
        """Return what is wrong."""
        reasons: list[str] = []
        journey = self.journey
        if journey is None:
            # Waiting for off-peak to start is not a fault.
            if not any(item.kind == "time" for item in self.plan.skipped):
                reasons.append("No suitable trains found")
        else:
            if journey.uncertain:
                reasons.append("Delayed, with no estimate yet")
            elif journey.delay >= DISRUPTION_DELAY:
                reasons.append(f"Arriving {journey.delay} min late")
            if journey.missed:
                reasons.append(
                    f"The {clock(journey.missed.scheduled)} connection "
                    + ("is cancelled" if journey.missed.cancelled else "will be missed")
                )
        horizon = journey.departure + timedelta(minutes=30) if journey else None
        reasons.extend(
            f"The {clock(item.service.scheduled)} is cancelled"
            for item in self.plan.skipped
            if item.kind == "cancelled"
            and (horizon is None or item.service.expected <= horizon)
        )
        status = self.coordinator.data.elizabeth
        if status and not status.good:
            reasons.append(f"Elizabeth line: {status.description}")
        return reasons

    @property
    def is_on(self) -> bool:
        """Return whether there is a problem."""
        return bool(self.reasons)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the reasons."""
        return {"reasons": self.reasons}
