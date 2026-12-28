"""B3 session-aware schedule for Itaú fractional quote collection.

The 2027 17:00 São Paulo close during United States daylight saving time is a
provisional operational assumption. Review it against B3's published 2027
trading-hours circular before extending the timetable beyond this calendar.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
import pendulum
from airflow.timetables.base import DagRunInfo, DataInterval, TimeRestriction, Timetable

from include.config import DEFAULT_TIME_ZONE
from include.market_calendar import is_trading_day


COLLECTION_DELAY = timedelta(minutes=20)
NORMAL_OPEN_TIME = time(hour=10)
NORMAL_CLOSE_TIME = time(hour=18)
US_DST_CLOSE_TIME = time(hour=17)
ASH_WEDNESDAY_2027 = date(2027, 2, 10)
ASH_WEDNESDAY_OPEN_TIME = time(hour=13)


def _us_daylight_saving_range(year: int) -> tuple[date, date]:
    """Return the inclusive United States daylight-saving date range."""
    march_first = date(year, 3, 1)
    second_sunday_march = march_first + timedelta(days=(6 - march_first.weekday()) % 7 + 7)
    november_first = date(year, 11, 1)
    first_sunday_november = november_first + timedelta(days=(6 - november_first.weekday()) % 7)
    return second_sunday_march, first_sunday_november


def _session_open_time(session_day: date) -> time:
    """Return the B3 equities opening time for a checked session date."""
    if session_day == ASH_WEDNESDAY_2027:
        return ASH_WEDNESDAY_OPEN_TIME

    return NORMAL_OPEN_TIME


def _session_close_time(session_day: date) -> time:
    """Return the B3 equities closing time for a checked session date.

    B3's 2026 November circular supports the 18:00 close. The 17:00 close
    during the 2027 United States daylight-saving period is provisional.
    """
    dst_start, dst_end = _us_daylight_saving_range(session_day.year)
    if dst_start <= session_day <= dst_end:
        return US_DST_CLOSE_TIME

    return NORMAL_CLOSE_TIME


def collection_instants(session_day: date) -> tuple[pendulum.DateTime, pendulum.DateTime]:
    """Return the post-open and post-close collection instants for one B3 session."""
    if not is_trading_day(session_day):
        raise ValueError(f"{session_day.isoformat()} is not a B3 equities trading session")

    def collection_instant(session_time: time) -> pendulum.DateTime:
        return pendulum.datetime(
            session_day.year, session_day.month, session_day.day,
            session_time.hour, session_time.minute, tz=DEFAULT_TIME_ZONE,
        ) + COLLECTION_DELAY

    return collection_instant(_session_open_time(session_day)), collection_instant(_session_close_time(session_day))


def _next_collection_instant(after: datetime) -> pendulum.DateTime:
    """Return the first checked collection instant strictly after ``after``.

    ``is_trading_day`` raises when the calendar has no verified year, causing
    scheduling to fail closed rather than guess a B3 holiday schedule.
    """
    local_after = pendulum.instance(after).in_timezone(DEFAULT_TIME_ZONE)
    session_day = local_after.date()

    while True:
        if is_trading_day(session_day):
            for instant in collection_instants(session_day):
                if instant > local_after:
                    return instant

        session_day += timedelta(days=1)


class B3FractionalQuoteTimetable(Timetable):
    """Schedule quote collections 20 minutes after each supported B3 session boundary."""

    description = "B3 session: 20 minutes after open and close (São Paulo)"

    def infer_manual_data_interval(self, *, run_after: datetime) -> DataInterval:
        """Use the manual trigger timestamp as an exact data interval."""
        return DataInterval.exact(run_after)


    def next_dagrun_info(
        self,
        *,
        last_automated_data_interval: DataInterval | None,
        restriction: TimeRestriction,
    ) -> DagRunInfo | None:
        """Return the next B3 collection instant within Airflow's restrictions."""
        if last_automated_data_interval is None:
            if restriction.earliest is None:
                return None

            after = restriction.earliest
        else:
            after = last_automated_data_interval.end

        if not restriction.catchup:
            after = max(after, pendulum.now(DEFAULT_TIME_ZONE))

        next_instant = _next_collection_instant(after)
        if restriction.latest is not None and next_instant > restriction.latest:
            return None

        return DagRunInfo.exact(next_instant)
