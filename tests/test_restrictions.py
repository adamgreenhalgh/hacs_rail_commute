"""Ticket time limit tests."""

from datetime import UTC, date, datetime, timedelta

import pytest

from custom_components.rail_commute_uk.planner import Plan, make_plan, parse_board
from custom_components.rail_commute_uk.restrictions import (
    OFF_PEAK,
    code_applies,
    is_bank_holiday,
    make_rule,
)

from .conftest import board, train

MONDAY = datetime(2027, 1, 11, 8, 0, tzinfo=UTC)


def plan(
    trains: list,
    code: str | None,
    *,
    second: tuple = (),
    split: str | None = None,
    railcard: bool = False,
    home: bool = False,
    origin: str = "THE",
    now: datetime = MONDAY,
) -> Plan:
    return make_plan(
        parse_board(board("DID", *trains), now),
        parse_board(board("RDG", *second), now),
        change="RDG",
        destination="DID" if home else "PAD",
        split=split,
        split_name=split,
        min_change=timedelta(minutes=5),
        now=now,
        rule=make_rule(
            OFF_PEAK.get(code), railcard, to_london=not home, ticket_from=split
        ),
        origin="PAD" if home else origin,
    )


def direct(std: str, twyford: str, london: str) -> dict:
    return train(std, [("RDG", std), ("TWY", twyford), ("PAD", london)])


@pytest.mark.parametrize(
    ("code", "std", "twyford", "london", "split", "valid"),
    [
        ("C4", "09:00", "09:15", "09:59", None, False),
        ("C4", "09:00", "09:15", "10:00", None, True),
        ("FO", "09:14", "09:40", "10:10", None, False),
        ("FO", "09:15", "09:40", "10:10", None, True),
        ("O9", "09:29", "09:45", "10:10", None, False),
        ("O9", "09:30", "09:45", "10:10", None, True),
        # With a split, the clock is read where the London ticket starts.
        ("O9", "08:55", "09:10", "09:50", "TWY", False),
        ("O9", "08:56", "09:11", "09:50", "TWY", True),
        ("FO", "08:56", "09:11", "09:50", "TWY", False),
        ("FO", "08:56", "09:11", "10:00", "TWY", True),
    ],
)
def test_morning(
    code: str, std: str, twyford: str, london: str, split: str | None, valid: bool
) -> None:
    result = plan([direct(std, twyford, london)], code, split=split)
    assert bool(result.journeys) is valid
    if not valid:
        assert result.skipped[0].kind == "time"
        assert result.skipped[0].reason.startswith(f"Off-peak {code}")


@pytest.mark.parametrize(
    ("code", "std", "operator", "valid"),
    [
        ("C4", "16:00", "Great Western Railway", True),
        ("C4", "16:15", "Great Western Railway", False),
        ("C4", "19:00", "Great Western Railway", False),
        ("C4", "19:01", "Great Western Railway", True),
        ("C4", "17:20", "Elizabeth line", True),
        ("FO", "17:20", "Great Western Railway", False),
        ("FO", "17:21", "Great Western Railway", True),
        ("FO", "19:04", "Great Western Railway", True),
        ("O9", "19:04", "Great Western Railway", False),
    ],
)
def test_evening(code: str, std: str, operator: str, valid: bool) -> None:
    now = MONDAY.replace(hour=15, minute=50)
    raw = train(std, [("RDG", "20:00"), ("DID", "20:05")], dest="RDG")
    raw["operator"] = operator
    assert bool(plan([raw], code, home=True, now=now).journeys) is valid


def test_time_is_the_timetabled_one() -> None:
    late = direct("09:10", "09:35", "10:10") | {"etd": "09:40"}
    assert not plan([late], "FO").journeys


def test_connection_must_be_valid_too() -> None:
    first = train("09:25", [("RDG", "09:30")], dest="RDG")
    fast = train("09:36", [("PAD", "09:59")])
    slower = train("09:40", [("PAD", "10:05")])
    journey = plan([first], "FO", second=(fast, slower)).journeys[0]
    assert journey.second.scheduled.minute == 40


def test_railcard() -> None:
    early, later = direct("09:59", "10:10", "10:40"), direct("10:00", "10:11", "10:41")
    result = plan([early, later], None, railcard=True)
    assert [item.first.scheduled.hour for item in result.journeys] == [10]
    assert result.skipped[0].kind == "time"


def test_weekends_and_holidays_are_free() -> None:
    saturday = datetime(2027, 1, 16, 7, 0, tzinfo=UTC)
    assert plan([direct("07:30", "07:45", "08:10")], "C4", now=saturday).journeys
    assert not code_applies(OFF_PEAK["FO"], date(2026, 12, 29))
    assert code_applies(OFF_PEAK["C4"], date(2026, 12, 29))
    assert code_applies(OFF_PEAK["FO"], date(2027, 1, 4))


def test_bank_holidays() -> None:
    expected = {
        2026: ["01-01", "04-03", "04-06", "05-04", "05-25", "08-31", "12-25", "12-28"],
        2027: ["01-01", "03-26", "03-29", "05-03", "05-31", "08-30", "12-27", "12-28"],
        2028: ["01-03", "04-14", "04-17", "05-01", "05-29", "08-28", "12-25", "12-26"],
    }
    for year, days in expected.items():
        start = date(year, 1, 1)
        found = [
            f"{day:%m-%d}"
            for day in (start + timedelta(days=n) for n in range(366))
            if day.year == year and is_bank_holiday(day)
        ]
        assert found == days
