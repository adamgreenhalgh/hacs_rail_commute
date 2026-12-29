"""Shared entity code."""

from __future__ import annotations

from datetime import datetime, timedelta

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import (
    CONF_ONWARD,
    CONF_WALK,
    DEFAULT_ONWARD,
    DEFAULT_WALK,
    DOMAIN,
)
from .coordinator import RailCommuteCoordinator
from .planner import Journey, Plan

TO_WORK = "to_work"
TO_HOME = "to_home"
DIRECTIONS = (TO_WORK, TO_HOME)


class RailCommuteEntity(CoordinatorEntity[RailCommuteCoordinator]):
    """An entity for the commute as a whole."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: RailCommuteCoordinator, key: str) -> None:
        """Initialise the entity."""
        super().__init__(coordinator)
        entry_id = coordinator.config_entry.entry_id
        self._attr_unique_id = f"{entry_id}_{key}"
        self._attr_translation_key = key
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry_id)},
            name="Rail commute",
            entry_type=DeviceEntryType.SERVICE,
        )


class DirectionEntity(RailCommuteEntity):
    """An entity for one direction."""

    def __init__(
        self, coordinator: RailCommuteCoordinator, direction: str, key: str
    ) -> None:
        """Initialise the entity."""
        super().__init__(coordinator, key)
        entry_id = coordinator.config_entry.entry_id
        self._direction = direction
        self._attr_unique_id = f"{entry_id}_{direction}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{entry_id}_{direction}")},
            translation_key=direction,
            entry_type=DeviceEntryType.SERVICE,
        )

    @property
    def plan(self) -> Plan:
        """Return the plan for this direction."""
        return getattr(self.coordinator.data, self._direction)

    @property
    def journey(self) -> Journey | None:
        """Return the next journey."""
        return self.plan.journeys[0] if self.plan.journeys else None

    def _option(self, key: str, default: int) -> timedelta:
        return timedelta(
            minutes=self.coordinator.config_entry.options.get(key, default)
        )

    def leave_by(self, journey: Journey) -> datetime:
        """Return when to leave home, or the onward station when returning."""
        if self._direction == TO_WORK:
            return journey.departure - self._option(CONF_WALK, DEFAULT_WALK)
        return journey.departure - self._option(CONF_ONWARD, DEFAULT_ONWARD)

    def arrival(self, journey: Journey) -> datetime:
        """Return the arrival at the onward station, or the home station."""
        if self._direction == TO_WORK:
            return journey.arrival + self._option(CONF_ONWARD, DEFAULT_ONWARD)
        return journey.arrival
