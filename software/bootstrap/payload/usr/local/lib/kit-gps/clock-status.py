import csv
import json
import math
import os
from pathlib import Path
import subprocess
import tempfile
import time
from kit_time_zone import gps_timezone

directory = Path("/run/kit-clock")


def chrony(command):
    output = subprocess.check_output(
        ["/usr/bin/chronyc", "-c", "-n", command], timeout=2, text=True
    )
    return list(csv.reader(output.splitlines()))


while True:
    try:
        tracking = chrony("tracking")[0]
        offset = float(tracking[5])
        result = {
            "stratum": int(tracking[2]),
            "offset": offset if math.isfinite(offset) else None,
            "leap": tracking[-1],
            "sources": [
                {"mode": row[0], "state": row[1], "name": row[2], "reach": row[5]}
                for row in chrony("sources") if len(row) >= 6
            ],
        }
    except (subprocess.SubprocessError, OSError, ValueError, IndexError):
        result = {"stratum": 0, "offset": None, "leap": "Unavailable", "sources": []}
    result["time"] = round(time.time() * 1000)
    result["gps_zone"] = gps_timezone()
    with tempfile.NamedTemporaryFile(mode="w", dir=directory, delete=False) as output:
        json.dump(result, output, allow_nan=False)
        os.fchmod(output.fileno(), 0o644)
    os.replace(output.name, directory / "status.json")
    time.sleep(2)

