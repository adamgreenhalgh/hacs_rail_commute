"""Board parsing and journey planning. No Home Assistant imports, no I/O."""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

LONDON = ZoneInfo("Europe/London")
_TIME = re.compile(r"^(\d{1,2}):(\d{2})")

# The Elizabeth line platforms have their own codes at some stations.
ALIASES = {
    "PAD": frozenset({"PAD", "PDX"}),
    "LST": frozenset({"LST", "LSX"}),
}

# Stay on a direct train unless changing saves at least this much.
DIRECT_PREFERENCE = timedelta(minutes=5)


def codes(crs: str) -> frozenset[str]:
    """Return every code that means the given station."""
    return ALIASES.get(crs, frozenset({crs}))


@dataclass(frozen=True, slots=True)
class Call:
    """A stop on a train's route."""

    crs: str
    scheduled: datetime
    expected: datetime
    cancelled: bool


@dataclass(frozen=True, slots=True)
class Service:
    """A train leaving a station."""

    service_id: str
    operator: str
    destination: str
    platform: str | None
    length: int | None
    scheduled: datetime
    expected: datetime
    cancelled: bool
    # True when the feed says "Delayed" without giving an estimate.
    uncertain: bool
    reason: str | None
    portions: tuple[tuple[Call, ...], ...]

    def path_to(self, crs: str) -> tuple[Call, ...] | None:
        """Return the calls up to and including a station, or None."""
        wanted = codes(crs)
        for portion in self.portions:
            for index, call in enumerate(portion):
                if call.crs in wanted:
                    return portion[: index + 1]
        return None


@dataclass(frozen=True, slots=True)
class Journey:
    """A usable journey: one train, or two with a change."""

    first: Service
    arrival_scheduled: datetime
    arrival: datetime
    second: Service | None = None
    change_arrival: datetime | None = None
    missed: Service | None = None
    # Code of the station the journey starts from.
    origin: str = ""

    @property
    def departure(self) -> datetime:
        """Return the expected departure."""
        return self.first.expected

    @property
    def change_minutes(self) -> int | None:
        """Return the time available to change trains."""
        if self.second is None or self.change_arrival is None:
            return None
        return minutes(self.second.expected - self.change_arrival)

    @property
    def delay(self) -> int:
        """Return how late the journey is expected to arrive, in minutes."""
        return max(0, minutes(self.arrival - self.arrival_scheduled))

    @property
    def uncertain(self) -> bool:
        """Return whether a train is delayed with no estimate."""
        return self.first.uncertain or bool(self.second and self.second.uncertain)


# Returns why a ticket is not valid for a journey, or None if it is.
type Rule = Callable[[Journey], str | None]


@dataclass(frozen=True, slots=True)
class Skipped:
    """A train that was left out, and why."""

    service: Service
    kind: str
    reason: str


@dataclass(slots=True)
class Plan:
    """The result of planning one direction."""

    journeys: list[Journey] = field(default_factory=list)
    skipped: list[Skipped] = field(default_factory=list)


def minutes(delta: timedelta) -> int:
    """Return whole minutes."""
    return round(delta.total_seconds() / 60)


def resolve(text: str | None, reference: datetime) -> datetime | None:
    """Turn HH:MM into the UTC time closest to the reference."""
    if not text or not (match := _TIME.match(text.strip())):
        return None
    local = reference.astimezone(LONDON)
    candidates = [
        (local + timedelta(days=day))
        .replace(
            hour=int(match[1]) % 24,
            minute=int(match[2]),
            second=0,
            microsecond=0,
            fold=fold,
        )
        .astimezone(UTC)
        for day in (-1, 0, 1)
        for fold in (0, 1)
    ]
    return min(candidates, key=lambda item: abs(item - reference))


def _parse_calls(
    raw: list[dict[str, Any]], start: datetime, delay: timedelta
) -> tuple[Call, ...]:
    calls: list[Call] = []
    previous = start
    for point in raw:
        scheduled = resolve(point.get("st"), previous)
        if scheduled is None:
            continue
        previous = scheduled
        live = str(point.get("et") or point.get("at") or "").strip()
        if live.lower() == "on time":
            expected = scheduled
        else:
            expected = resolve(live, scheduled + delay) or scheduled + delay
        calls.append(
            Call(
                crs=str(point.get("crs") or "").upper(),
                scheduled=scheduled,
                expected=expected,
                cancelled=bool(point.get("isCancelled")) or live.lower() == "cancelled",
            )
        )
    return tuple(calls)


def parse_board(board: dict[str, Any], now: datetime) -> list[Service]:
    """Parse a GetDepBoardWithDetails response."""
    now = now.astimezone(UTC)
    services: list[Service] = []
    for raw in board.get("trainServices") or []:
        scheduled = resolve(raw.get("std"), now)
        if scheduled is None:
            continue
        live = str(raw.get("etd") or "").strip()
        uncertain = live.lower() == "delayed"
        expected = resolve(live, scheduled) or scheduled
        if uncertain:
            expected = max(scheduled, now)

        parsed = [
            _parse_calls(
                portion.get("callingPoint") or [], scheduled, expected - scheduled
            )
            for portion in raw.get("subsequentCallingPoints") or []
        ]
        # Trains that divide list the second half separately, starting where
        # it splits off. Put the shared stops back in front.
        portions: list[tuple[Call, ...]] = []
        for index, calls in enumerate(parsed):
            if index and calls:
                shared: list[Call] = []
                for call in parsed[0]:
                    if call.crs == calls[0].crs:
                        break
                    shared.append(call)
                else:
                    shared = []
                calls = (*shared, *calls)
            portions.append(calls)

        cancelled = bool(raw.get("isCancelled")) or live.lower() == "cancelled"
        reason = raw.get("cancelReason") if cancelled else raw.get("delayReason")
        services.append(
            Service(
                service_id=str(raw.get("serviceID") or raw.get("serviceId") or ""),
                operator=str(raw.get("operator") or ""),
                destination=" & ".join(
                    str(item.get("locationName") or "")
                    for item in raw.get("destination") or []
                ),
                platform=raw.get("platform") or None,
                length=raw.get("length") or None,
                scheduled=scheduled,
                expected=expected,
                cancelled=cancelled,
                uncertain=uncertain,
                reason=reason or None,
                portions=tuple(portions),
            )
        )
    return services


def merge(services: Iterable[Service]) -> list[Service]:
    """Remove duplicates from overlapping pages and sort by departure."""
    unique = {
        (item.service_id or item.destination, item.scheduled): item for item in services
    }
    return sorted(unique.values(), key=lambda item: item.expected)


def _calls_at(path: tuple[Call, ...] | None, crs: str) -> bool:
    return any(call.crs in codes(crs) and not call.cancelled for call in path or ())


def _as_timetabled(service: Service) -> Service:
    """Return the service as if everything were running to time."""
    return replace(
        service,
        expected=service.scheduled,
        cancelled=False,
        uncertain=False,
        portions=tuple(
            tuple(
                replace(call, expected=call.scheduled, cancelled=False)
                for call in portion
            )
            for portion in service.portions
        ),
    )


def _best(
    first: Service,
    connections: list[Service],
    change: str,
    destination: str,
    split: str | None,
    min_change: timedelta,
    rule: Rule | None,
    origin: str,
) -> Journey | None:
    """Return the best journey that starts on the given train."""
    if first.cancelled:
        return None

    direct: Journey | None = None
    through = first.path_to(destination)
    if (
        through
        and not through[-1].cancelled
        and (split is None or _calls_at(through, split))
    ):
        direct = Journey(
            first, through[-1].scheduled, through[-1].expected, origin=origin
        )
        if rule and rule(direct):
            direct = None

    best: Journey | None = None
    to_change = first.path_to(change)
    if to_change and not to_change[-1].cancelled:
        arrival = to_change[-1].expected
        for second in connections:
            if second.cancelled or second.expected < arrival + min_change:
                continue
            onward = second.path_to(destination)
            if not onward or onward[-1].cancelled:
                continue
            if (
                through
                and through[-1].scheduled == onward[-1].scheduled
                and first.destination == second.destination
            ):
                continue  # The same train, seen from the next station.
            if (
                split is not None
                and split not in codes(change)
                and not _calls_at(to_change, split)
                and not _calls_at(onward, split)
            ):
                continue
            candidate = Journey(
                first,
                onward[-1].scheduled,
                onward[-1].expected,
                second,
                arrival,
                origin=origin,
            )
            if rule and rule(candidate):
                continue
            if best is None or candidate.arrival < best.arrival:
                best = candidate

    if direct and best:
        return best if best.arrival + DIRECT_PREFERENCE <= direct.arrival else direct
    return direct or best


def _with_timetable(
    journey: Journey,
    connections: list[Service],
    change: str,
    destination: str,
    split: str | None,
    min_change: timedelta,
    rule: Rule | None,
    origin: str,
) -> Journey:
    """Compare a journey with the timetable to find its delay and lost changes."""
    planned = _best(
        _as_timetabled(journey.first),
        [_as_timetabled(item) for item in connections],
        change,
        destination,
        split,
        min_change,
        rule,
        origin,
    )
    if planned is None:
        return journey
    missed = None
    if planned.second is not None:
        original = next(
            item
            for item in connections
            if item.service_id == planned.second.service_id
            and item.scheduled == planned.second.scheduled
        )
        to_change = journey.first.path_to(change)
        if to_change and (
            original.cancelled
            or original.expected < to_change[-1].expected + min_change
        ):
            missed = original
    return replace(
        journey,
        arrival_scheduled=min(planned.arrival, journey.arrival_scheduled),
        missed=missed,
    )


def make_plan(
    departures: list[Service],
    connections: list[Service],
    *,
    change: str,
    destination: str,
    split: str | None,
    split_name: str | None,
    min_change: timedelta,
    now: datetime,
    rule: Rule | None = None,
    origin: str = "",
) -> Plan:
    """Work out which trains are worth catching with the chosen ticket."""
    plan = Plan()
    found: list[Journey] = []
    for service in departures:
        if service.expected < now - timedelta(minutes=1):
            continue

        def best(
            with_split: str | None, with_rule: Rule | None, train: Service = service
        ) -> Journey | None:
            return _best(
                train,
                connections,
                change,
                destination,
                with_split,
                min_change,
                with_rule,
                origin,
            )

        if journey := best(split, rule):
            found.append(
                _with_timetable(
                    journey,
                    connections,
                    change,
                    destination,
                    split,
                    min_change,
                    rule,
                    origin,
                )
            )
        elif service.cancelled:
            plan.skipped.append(
                Skipped(service, "cancelled", service.reason or "Cancelled")
            )
        elif rule and (blocked := best(split, None)):
            plan.skipped.append(
                Skipped(service, "time", rule(blocked) or "Not valid at this time")
            )
        elif split and best(None, None):
            plan.skipped.append(
                Skipped(service, "ticket", f"Does not call at {split_name or split}")
            )

    # Drop a train if a later one gets there no later.
    earliest: datetime | None = None
    for journey in sorted(
        found,
        key=lambda item: (item.departure, -item.arrival.timestamp()),
        reverse=True,
    ):
        if earliest is not None and journey.arrival >= earliest:
            plan.skipped.append(
                Skipped(journey.first, "overtaken", "A later train arrives no later")
            )
            continue
        earliest = journey.arrival
        plan.journeys.append(journey)
    plan.journeys.reverse()
    plan.skipped.sort(key=lambda item: item.service.expected)
    return plan
