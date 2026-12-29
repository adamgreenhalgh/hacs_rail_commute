"""Sensors."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
)
from homeassistant.const import UnitOfTime
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import CONF_CHANGE, CONF_HOME, CONF_NAMES, TICKET_ANY
from .coordinator import RailCommuteConfigEntry, RailCommuteCoordinator
from .entity import DIRECTIONS, DirectionEntity, RailCommuteEntity
from .planner import LONDON, Journey
from .restrictions import (
    CHECKED,
    OFF_PEAK,
    RAILCARD_URL,
    code_applies,
    describe,
    limits_apply,
)

PARALLEL_UPDATES = 0
MAX_JOURNEYS = 6


def clock(value: datetime) -> str:
    """Format as UK local time."""
    return value.astimezone(LONDON).strftime("%H:%M")


@dataclass(frozen=True, kw_only=True)
class DirectionSensorDescription(SensorEntityDescription):
    """Describes a direction sensor."""

    value: Callable[[DirectionSensor], datetime | str | int | None]


def _leave_by_journey(sensor: DirectionSensor) -> Journey | None:
    now = dt_util.utcnow()
    return next(
        (item for item in sensor.plan.journeys if sensor.leave_by(item) >= now), None
    )


def _leave_by(sensor: DirectionSensor) -> datetime | None:
    journey = _leave_by_journey(sensor)
    return sensor.leave_by(journey) if journey else None


SENSORS = (
    DirectionSensorDescription(
        key="next_train",
        device_class=SensorDeviceClass.TIMESTAMP,
        value=lambda sensor: sensor.journey and sensor.journey.departure,
    ),
    DirectionSensorDescription(
        key="leave_by",
        device_class=SensorDeviceClass.TIMESTAMP,
        value=_leave_by,
    ),
    DirectionSensorDescription(
        key="arrival",
        device_class=SensorDeviceClass.TIMESTAMP,
        value=lambda sensor: sensor.journey and sensor.arrival(sensor.journey),
    ),
    DirectionSensorDescription(
        key="platform",
        value=lambda sensor: sensor.journey and sensor.journey.first.platform,
    ),
    DirectionSensorDescription(
        key="route",
        value=lambda sensor: sensor.journey and sensor.route(sensor.journey),
    ),
    DirectionSensorDescription(
        key="delay",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.MINUTES,
        value=lambda sensor: sensor.journey and sensor.journey.delay,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RailCommuteConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors."""
    coordinator = entry.runtime_data
    async_add_entities(
        [
            *(
                DirectionSensor(coordinator, direction, description)
                for direction in DIRECTIONS
                for description in SENSORS
            ),
            ElizabethSensor(coordinator, "elizabeth_line"),
            TicketRulesSensor(coordinator, "ticket_rules"),
        ]
    )


class DirectionSensor(DirectionEntity, SensorEntity):
    """A sensor about the next journey in one direction."""

    entity_description: DirectionSensorDescription
    _unrecorded_attributes = frozenset({"journeys", "skipped"})

    def __init__(
        self,
        coordinator: RailCommuteCoordinator,
        direction: str,
        description: DirectionSensorDescription,
    ) -> None:
        """Initialise the sensor."""
        super().__init__(coordinator, direction, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> datetime | str | int | None:
        """Return the state."""
        return self.entity_description.value(self)

    def route(self, journey: Journey) -> str:
        """Describe the route."""
        if journey.second is None:
            return "Direct"
        data = self.coordinator.config_entry.data
        change = data[CONF_NAMES].get(data[CONF_CHANGE], data[CONF_CHANGE])
        return f"Change at {change} ({journey.change_minutes} min)"

    def _describe(self, journey: Journey) -> dict[str, Any]:
        first, second = journey.first, journey.second
        details: dict[str, Any] = {
            "scheduled": clock(first.scheduled),
            "expected": "Delayed" if first.uncertain else clock(first.expected),
            "platform": first.platform,
            "operator": first.operator,
            "destination": first.destination,
            "coaches": first.length,
            "leave_by": clock(self.leave_by(journey)),
            "arrival": clock(self.arrival(journey)),
            "delay": journey.delay,
            "delay_reason": first.reason,
            "route": self.route(journey),
        }
        if second:
            details |= {
                "change_arrival": clock(journey.change_arrival or second.expected),
                "connection": clock(second.expected),
                "connection_platform": second.platform,
                "connection_operator": second.operator,
            }
        if journey.missed:
            details["missed_connection"] = clock(journey.missed.scheduled)
        return details

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return the list of trains."""
        key = self.entity_description.key
        if key == "leave_by":
            journey = _leave_by_journey(self)
            return {"train": clock(journey.first.scheduled) if journey else None}
        if key != "next_train":
            return None
        return {
            "journeys": [
                self._describe(item) for item in self.plan.journeys[:MAX_JOURNEYS]
            ],
            "skipped": [
                {
                    "scheduled": clock(item.service.scheduled),
                    "destination": item.service.destination,
                    "reason": item.reason,
                }
                for item in self.plan.skipped[:MAX_JOURNEYS]
            ],
        }


class ElizabethSensor(RailCommuteEntity, SensorEntity):
    """The Elizabeth line status."""

    @property
    def available(self) -> bool:
        """Return whether TfL answered."""
        return super().available and self.coordinator.data.elizabeth is not None

    @property
    def native_value(self) -> str | None:
        """Return the state."""
        status = self.coordinator.data.elizabeth
        return status.description if status else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the reason for any disruption."""
        status = self.coordinator.data.elizabeth
        return {"reason": status.reason if status else None}


class TicketRulesSensor(RailCommuteEntity, SensorEntity):
    """What the chosen ticket allows."""

    @property
    def available(self) -> bool:
        """The rules do not depend on the feed."""
        return True

    @property
    def native_value(self) -> str:
        """Summarise the ticket."""
        coordinator = self.coordinator
        names = coordinator.config_entry.data[CONF_NAMES]
        ticket = coordinator.ticket
        parts = [
            "Any train" if ticket == TICKET_ANY else f"Split at {names[ticket]}",
        ]
        if coordinator.off_peak_code in OFF_PEAK:
            parts.append(f"off-peak {coordinator.off_peak_code}")
        if coordinator.railcard:
            parts.append("Network Railcard")
        return ", ".join(parts)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Set out the rules and where they come from."""
        coordinator = self.coordinator
        data = coordinator.config_entry.data
        split = None if coordinator.ticket == TICKET_ANY else coordinator.ticket
        start = split or data[CONF_HOME]
        code = OFF_PEAK.get(coordinator.off_peak_code)
        today = dt_util.utcnow().astimezone(LONDON).date()
        return {
            "rules": describe(
                code,
                coordinator.railcard,
                split_name=data[CONF_NAMES].get(split),
                start_crs=start,
                start_name=data[CONF_NAMES].get(start, start),
            ),
            "off_peak_limits_today": bool(code and code_applies(code, today)),
            "railcard_limits_today": coordinator.railcard and limits_apply(today),
            "sources": [
                *([code.url] if code else []),
                *([RAILCARD_URL] if coordinator.railcard else []),
            ],
            "rules_checked": CHECKED,
        }
