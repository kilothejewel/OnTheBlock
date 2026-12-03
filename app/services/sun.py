"""
Sunset for a city on a date, worked out locally (no API, no cost).

Outdoor Slots must end an hour before sunset (#92). Until the weather ticket
(#114) brings Open-Meteo's sunset, this is the planner's source. It uses
NOAA's solar equations, which are within a few minutes of published times
at South African latitudes; the planner keeps an hour's margin anyway.
"""

import math
from datetime import date, datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from app.core.cities import City

# The Sun's centre is this far below the horizon at sunset (refraction + the Sun's radius).
_SUNSET_ZENITH = math.radians(90.833)


def _event(city: City, on: date, setting: bool) -> time:
    gamma = 2 * math.pi / 365 * (on.timetuple().tm_yday - 1)
    eqtime = 229.18 * (
        0.000075 + 0.001868 * math.cos(gamma) - 0.032077 * math.sin(gamma)
        - 0.014615 * math.cos(2 * gamma) - 0.040849 * math.sin(2 * gamma)
    )
    decl = (
        0.006918 - 0.399912 * math.cos(gamma) + 0.070257 * math.sin(gamma)
        - 0.006758 * math.cos(2 * gamma) + 0.000907 * math.sin(2 * gamma)
        - 0.002697 * math.cos(3 * gamma) + 0.00148 * math.sin(3 * gamma)
    )
    lat = math.radians(city.lat)
    cos_ha = math.cos(_SUNSET_ZENITH) / (math.cos(lat) * math.cos(decl)) - math.tan(lat) * math.tan(decl)
    hour_angle = math.degrees(math.acos(max(-1.0, min(1.0, cos_ha))))
    if not setting:
        hour_angle = -hour_angle
    minutes_utc = 720 - 4 * (city.lng - hour_angle) - eqtime  # longitude positive east
    at_utc = datetime(on.year, on.month, on.day, tzinfo=timezone.utc) + timedelta(minutes=round(minutes_utc))
    return at_utc.astimezone(ZoneInfo(city.timezone)).time().replace(second=0, microsecond=0)


def sunset(city: City, on: date) -> time:
    """The city's local sunset time on that date, to the minute."""
    return _event(city, on, setting=True)


def sunrise(city: City, on: date) -> time:
    """The city's local sunrise time on that date, to the minute."""
    return _event(city, on, setting=False)
