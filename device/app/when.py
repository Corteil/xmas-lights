"""Dates, local time, sunrise and sunset. All times are seconds since 1970 UTC,
and days are counted from 1970-01-01, so the board's own clock is not used."""
from math import acos, cos, pi, sin, tan

DAY = 86400


def day_number(y, m, d):
    y -= m <= 2
    era = y // 400
    yoe = y - era * 400
    doy = (153 * (m + (-3 if m > 2 else 9)) + 2) // 5 + d - 1
    return era * 146097 + yoe * 365 + yoe // 4 - yoe // 100 + doy - 719468


def date(day):
    """(year, month, day) of a day number."""
    z = day + 719468
    era = z // 146097
    doe = z - era * 146097
    yoe = (doe - doe // 1460 + doe // 36524 - doe // 146096) // 365
    doy = doe - (365 * yoe + yoe // 4 - yoe // 100)
    mp = (5 * doy + 2) // 153
    m = mp + (3 if mp < 10 else -9)
    return yoe + era * 400 + (m <= 2), m, doy - (153 * mp + 2) // 5 + 1


def weekday(day):
    """0 is Monday."""
    return (day + 3) % 7


def _last_sunday(y, m):
    d = day_number(y, m, 31)
    return d - (weekday(d) + 1) % 7


def offset(utc, place):
    """Minutes to add to UTC for local time, summer time included."""
    shifts = place.get("shifts")
    if shifts:
        now = shifts[0][1]
        for start, minutes in shifts:
            if start > utc:
                break
            now = minutes
        return now
    # No place set: the United Kingdom.
    y = date(utc // DAY)[0]
    return 60 if _last_sunday(y, 3) * DAY + 3600 <= utc < _last_sunday(y, 10) * DAY + 3600 else 0


def local_day(utc, place):
    return (utc + offset(utc, place) * 60) // DAY


def local_to_utc(day, minutes, place):
    guess = day * DAY + minutes * 60
    utc = guess - offset(guess, place) * 60
    return guess - offset(utc, place) * 60


def sun(day, place, setting):
    """Sunset (or sunrise) on a local day. None if the sun does not do that."""
    y, m, d = date(day)
    g = 2 * pi / 365 * (day - day_number(y, 1, 1))
    equation = 229.18 * (0.000075 + 0.001868 * cos(g) - 0.032077 * sin(g)
                         - 0.014615 * cos(2 * g) - 0.040849 * sin(2 * g))
    tilt = (0.006918 - 0.399912 * cos(g) + 0.070257 * sin(g) - 0.006758 * cos(2 * g)
            + 0.000907 * sin(2 * g) - 0.002697 * cos(3 * g) + 0.00148 * sin(3 * g))
    lat = place["lat"] * pi / 180
    x = cos(90.833 * pi / 180) / (cos(lat) * cos(tilt)) - tan(lat) * tan(tilt)
    if not -1 <= x <= 1:
        return None
    half = acos(x) * 180 / pi
    if not setting:
        half = -half
    return day * DAY + int((720 - 4 * (place["lon"] - half) - equation) * 60)
