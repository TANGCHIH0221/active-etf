"""Versioned exchange calendar; unknown years never pretend to be verified sessions."""
import datetime as dt
import json
from pathlib import Path

DEFAULT_PATH = Path(__file__).resolve().parents[1] / 'data' / 'trading_calendar.json'


_current = None


def use_calendar(calendar):
    """Make a freshly refreshed calendar visible to every caller before it is saved."""
    global _current
    _current = calendar


def load_calendar(path=DEFAULT_PATH):
    if _current is not None and path == DEFAULT_PATH:
        return _current
    return json.loads(Path(path).read_text())


def valid_date(value):
    try:
        return dt.date.fromisoformat(value).isoformat() == value
    except (ValueError, TypeError):
        return False


def covered(start, end, calendar):
    return (calendar.get('coverage_start', '') <= start <= end <= calendar.get('coverage_end', ''))


def sessions(start, end, calendar=None):
    calendar = calendar or load_calendar()
    if not covered(start, end, calendar):
        return None
    closed, opened = set(calendar['closed_dates']), set(calendar.get('open_dates', []))
    day, last = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
    out = []
    while day <= last:
        iso = day.isoformat()
        if iso in opened or (day.weekday() < 5 and iso not in closed):
            out.append(iso)
        day += dt.timedelta(days=1)
    return out


def adjacent(start, end, calendar=None):
    days = sessions(start, end, calendar)
    return days == [start, end]


def is_session(day, calendar=None):
    """Weekday rule is the fallback outside verified coverage (probing only, never labels)."""
    calendar = calendar or load_calendar()
    iso = day.isoformat()
    if iso in calendar.get('open_dates', []):
        return True
    return day.weekday() < 5 and iso not in calendar['closed_dates']


def next_session(day, calendar=None):
    calendar = calendar or load_calendar()
    day += dt.timedelta(days=1)
    while not is_session(day, calendar):
        day += dt.timedelta(days=1)
    return day


def recent_sessions(day, n, calendar=None):
    """The n latest sessions up to and including day, newest first."""
    calendar = calendar or load_calendar()
    out = []
    while len(out) < n:
        if is_session(day, calendar):
            out.append(day)
        day -= dt.timedelta(days=1)
    return out


def _iso(roc):
    return '{}-{}-{}'.format(int(roc[:-4]) + 1911, roc[-4:-2], roc[-2:])


def extend_from_schedule(calendar, rows):
    """Append the year right after coverage from the TWSE holidaySchedule feed.

    Rows named 開始交易日／最後交易日 are open sessions; every other row is a closure.
    Returns a new calendar, or the same object when nothing changes. A partial feed
    (no Lunar New Year or National Day) is ignored rather than trusted.
    """
    year = int(calendar['coverage_end'][:4]) + 1
    closed = set()
    for row in rows:
        date, name = str(row.get('Date') or ''), row.get('Name') or ''
        if not (date.isdigit() and len(date) == 7):
            return calendar
        if '開始交易' in name or '最後交易' in name:
            continue
        iso = _iso(date)
        if iso[:4] == str(year) and dt.date.fromisoformat(iso).weekday() < 5:
            closed.add(iso)
    if not any('春節' in (r.get('Name') or '') for r in rows) or \
            not any('國慶' in (r.get('Name') or '') for r in rows) or len(closed) < 10:
        return calendar
    return {**calendar, 'coverage_end': '{}-12-31'.format(year),
            'closed_dates': sorted(set(calendar['closed_dates']) | closed)}


def close_untraded(calendar, traded):
    """Record ad-hoc closures (typhoons) from the exchange's own list of traded days.

    Only days strictly between two traded days can be judged; the newest edge may
    simply not be published yet.
    """
    traded = sorted(set(traded))
    if len(traded) < 2:
        return calendar
    expected = sessions(traded[0], traded[-1], calendar)
    missing = sorted(set(expected or []) - set(traded))
    # 臨時休市一次頂多一兩天;一口氣缺很多天是來源不完整,不能當成休市。
    if not missing or len(missing) > 3:
        return calendar
    notes = [{'date': d, 'reason': '證交所當月成交資料無此日（臨時休市）',
              'source': 'https://openapi.twse.com.tw/v1/exchangeReport/FMTQIK'} for d in missing]
    return {**calendar, 'closed_dates': sorted(set(calendar['closed_dates']) | set(missing)),
            'exceptional_closures': calendar.get('exceptional_closures', []) + notes}
