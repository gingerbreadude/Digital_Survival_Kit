from functools import lru_cache
import json
import math
from pathlib import Path
import time

from timezonefinder import TimezoneFinder

finder=TimezoneFinder()


@lru_cache(maxsize=128)
def zone_at(latitude, longitude):
    return finder.timezone_at(lat=latitude,lng=longitude)


def gps_timezone(path=Path("/run/kit-gps/position.json"),now=None):
    try:
        current=time.time() if now is None else now
        age=current-path.stat().st_mtime
        fix=json.loads(path.read_text())
        lat,lon=fix.get("lat"),fix.get("lon")
        valid=all(isinstance(value,(int,float)) and not isinstance(value,bool) and math.isfinite(value)
                  for value in (lat,lon))
        if not -2<=age<=10 or not valid or not (-90<=lat<=90 and -180<=lon<=180) or fix.get("mode",0)<2:
            return None
        return zone_at(round(lat,5),round(lon,5))
    except (OSError,ValueError,TypeError):
        return None

