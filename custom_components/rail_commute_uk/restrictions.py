"""Off-peak and railcard time limits. No Home Assistant imports, no I/O.

The rules are copied from National Rail's validity pages, which change now and
then. CHECKED is the date they were last compared with the source.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta

from .planner import LONDON, Call, Journey, codes

CHECKED = "2026-12-29"
RAILCARD_URL = (
    "https://www.network-railcard.co.uk/about-the-railcard/using-your-railcard"
)
RAILCARD_MINIMUM_FARE = 13

# Restrictions start for trains timed after 04:29.
DAY_START = time(4, 30)
RAILCARD_START = time(10, 0)

_EVENING_LIST = frozenset(
    "16:00 16:03 16:05 16:12 16:23 16:30 16:33 16:36 16:48 16:50 16:58 "
    "17:00 17:03 17:05 17:18 17:20 17:30 17:32 17:34 17:36 17:48 17:50 17:57 "
    "18:01 18:03 18:08 18:18 18:20 18:23 18:30 18:34 18:36 18:48 18:57 19:00".split()
)


@dataclass(frozen=True, slots=True)
class OffPeakCode:
    """The time limits behind a restriction code."""

    code: str
    # Earliest departure towards London from the station where the ticket starts.
    earliest: time | None = None
    earliest_at: dict[str, time] = field(default_factory=dict)
    # Earliest arrival in, and departure from, the London terminal.
    london_arrival: time | None = None
    london_departure: time = time(9, 30)
    # Evening trains from London: a list of GWR trains, or every GWR train
    # after 16:00 and before 19:01.
    evening_trains: frozenset[str] | None = None
    # Dates when National Rail lifts the limits.
    lifted: tuple[tuple[date, date], ...] = ()

    @property
    def url(self) -> str:
        """Return the page that sets out the code."""
        return (
            f"https://www.nationalrail.co.uk/ticket-types/validity/{self.code.lower()}/"
        )

    def earliest_from(self, crs: str) -> time | None:
        """Return the earliest departure from a station."""
        return self.earliest_at.get(crs, self.earliest)


_CHRISTMAS = (
    (date(2026, 12, 24), date(2026, 12, 24)),
    (date(2026, 12, 28), date(2027, 1, 1)),
)

OFF_PEAK = {
    "C4": OffPeakCode("C4", london_arrival=time(10), london_departure=time(10)),
    "FO": OffPeakCode(
        "FO",
        earliest_at={
            "MAI": time(8, 44),
            "RDG": time(9, 15),
            "THA": time(9, 15),
            "THE": time(9, 15),
            "TLH": time(9, 25),
            "TWY": time(9, 11),
        },
        london_arrival=time(10),
        evening_trains=_EVENING_LIST,
        lifted=_CHRISTMAS,
    ),
    "O9": OffPeakCode(
        "O9",
        earliest=time(9, 30),
        earliest_at={
            "RDG": time(9, 31),
            "TWY": time(9, 11),
            "MAI": time(9, 19),
        },
        evening_trains=_EVENING_LIST | {"19:04", "19:06"},
        lifted=_CHRISTMAS,
    ),
}


def _easter(year: int) -> date:
    """Return Easter Sunday (anonymous Gregorian algorithm)."""
    a, b, c = year % 19, year // 100, year % 100
    d, e = divmod(b, 4)
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = (a + 11 * h + 22 * m) // 451
    month, day = divmod(h + m - 7 * n + 114, 31)
    return date(year, month, day + 1)


def is_bank_holiday(day: date) -> bool:
    """Return whether a day is a regular bank holiday in England."""
    easter = _easter(day.year)
    if day in (easter - timedelta(days=2), easter + timedelta(days=1)):
        return True
    if day.weekday() == 0 and (
        (day.month == 5 and (day.day <= 7 or day.day >= 25))
        or (day.month == 8 and day.day >= 25)
    ):
        return True
    # Holidays at a weekend move to the next free weekday.
    year = day.year
    new_year = date(year, 1, 1)
    while new_year.weekday() >= 5:
        new_year += timedelta(days=1)
    christmas = {25, 26}
    weekday = date(year, 12, 25).weekday()
    if weekday == 4:  # Friday, Saturday
        christmas = {25, 28}
    elif weekday == 5:  # Saturday, Sunday
        christmas = {27, 28}
    elif weekday == 6:  # Sunday, Monday
        christmas = {26, 27}
    return day == new_year or (day.month == 12 and day.day in christmas)


def limits_apply(day: date) -> bool:
    """Return whether weekday time limits apply on a day."""
    return day.weekday() < 5 and not is_bank_holiday(day)


def code_applies(code: OffPeakCode, day: date) -> bool:
    """Return whether an off-peak code restricts anything on a day."""
    return limits_apply(day) and not any(
        start <= day <= end for start, end in code.lifted
    )


def _departure_from(journey: Journey, crs: str) -> datetime:
    """Return the timetabled departure from the ticket's first station."""
    paths: list[tuple[Call, ...]] = [
        path
        for service in (journey.first, journey.second)
        if service
        for path in service.portions
    ]
    for path in reversed(paths):
        for call in path:
            if call.crs in codes(crs):
                return call.scheduled
    return journey.first.scheduled


def check_off_peak(
    code: OffPeakCode, journey: Journey, *, to_london: bool, ticket_from: str | None
) -> str | None:
    """Return why an off-peak ticket is not valid, or None if it is.

    ticket_from is the split station, or None for a through ticket.
    """
    start = journey.first.scheduled.astimezone(LONDON)
    if not code_applies(code, start.date()) or start.time() < DAY_START:
        return None
    label = f"Off-peak {code.code}"

    if to_london:
        if ticket_from:
            start = _departure_from(journey, ticket_from).astimezone(LONDON)
        earliest = code.earliest_from(ticket_from or journey.origin)
        if earliest and start.time() < earliest:
            return f"{label}: not valid before {earliest:%H:%M}"
        arrival = journey.arrival_scheduled.astimezone(LONDON).time()
        if code.london_arrival and arrival < code.london_arrival:
            return f"{label}: reaches London before {code.london_arrival:%H:%M}"
        return None

    leaves = start.time()
    if leaves < code.london_departure:
        return f"{label}: not valid before {code.london_departure:%H:%M}"
    if "great western" in journey.first.operator.lower():
        if code.evening_trains is None:
            blocked = time(16) < leaves < time(19, 1)
        else:
            blocked = f"{leaves:%H:%M}" in code.evening_trains
        if blocked:
            return f"{label}: evening peak train"
    return None


def check_railcard(journey: Journey) -> str | None:
    """Return why a Network Railcard discount is not valid, or None if it is."""
    start = journey.first.scheduled.astimezone(LONDON)
    if limits_apply(start.date()) and DAY_START <= start.time() < RAILCARD_START:
        return "Network Railcard: not valid before 10:00"
    return None


def make_rule(
    code: OffPeakCode | None,
    railcard: bool,
    *,
    to_london: bool,
    ticket_from: str | None,
) -> Callable[[Journey], str | None] | None:
    """Combine the time limits into one check."""
    if code is None and not railcard:
        return None

    def rule(journey: Journey) -> str | None:
        reason = None
        if code:
            reason = check_off_peak(
                code, journey, to_london=to_london, ticket_from=ticket_from
            )
        if reason is None and railcard:
            reason = check_railcard(journey)
        return reason

    return rule


def describe(
    code: OffPeakCode | None,
    railcard: bool,
    *,
    split_name: str | None,
    start_crs: str,
    start_name: str,
) -> list[str]:
    """Describe the limits in plain words."""
    rules: list[str] = []
    if split_name:
        rules.append(f"Your train must call at {split_name}")
    if code:
        earliest = code.earliest_from(start_crs)
        morning = []
        if earliest:
            morning.append(f"leaving {start_name} before {earliest:%H:%M}")
        if code.london_arrival:
            morning.append(f"reaching London before {code.london_arrival:%H:%M}")
        rules.append("Going in: not valid " + " or ".join(morning))
        evening = (
            "GWR trains leaving Paddington between 16:01 and 19:00"
            if code.evening_trains is None
            else f"{len(code.evening_trains)} named GWR trains from Paddington between "
            f"{min(code.evening_trains)} and {max(code.evening_trains)}"
        )
        rules.append(
            f"Coming home: not valid before {code.london_departure:%H:%M}, or on {evening}"
        )
    if railcard:
        rules.append(
            "Network Railcard: not valid before 10:00, and a "
            f"£{RAILCARD_MINIMUM_FARE} minimum fare per ticket"
        )
    if code or railcard:
        rules.append("Time limits are for Monday to Friday, not bank holidays")
    return rules or ["Valid on any train"]
