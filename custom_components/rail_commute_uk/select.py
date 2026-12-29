"""Ticket selectors."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import (
    CONF_NAMES,
    CONF_OFF_PEAK,
    CONF_SPLITS,
    CONF_TICKET,
    OFF_PEAK_NONE,
    TICKET_ANY,
)
from .coordinator import RailCommuteConfigEntry, RailCommuteCoordinator
from .entity import RailCommuteEntity
from .restrictions import OFF_PEAK

PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: RailCommuteConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the selectors."""
    coordinator = entry.runtime_data
    names = entry.data[CONF_NAMES]
    async_add_entities(
        [
            OptionSelect(
                coordinator,
                CONF_TICKET,
                {
                    crs: f"Split at {names.get(crs, crs)}"
                    for crs in entry.data[CONF_SPLITS]
                }
                | {TICKET_ANY: "Any train"},
            ),
            OptionSelect(
                coordinator,
                CONF_OFF_PEAK,
                {OFF_PEAK_NONE: "No time limits"}
                | {code: f"Off-peak {code}" for code in OFF_PEAK},
            ),
        ]
    )


class OptionSelect(RailCommuteEntity, SelectEntity):
    """A choice about the ticket, which decides which trains count."""

    def __init__(
        self, coordinator: RailCommuteCoordinator, key: str, labels: dict[str, str]
    ) -> None:
        """Initialise the selector."""
        super().__init__(coordinator, key)
        self._key = key
        self._labels = labels
        self._attr_options = list(labels.values())

    @property
    def available(self) -> bool:
        """Stay usable when the feed is down."""
        return True

    @property
    def current_option(self) -> str:
        """Return the choice in use."""
        return self._labels[getattr(self.coordinator, self._key)]

    async def async_select_option(self, option: str) -> None:
        """Change the choice."""
        value = next(key for key, label in self._labels.items() if label == option)
        await self.coordinator.async_set_option(self._key, value)
