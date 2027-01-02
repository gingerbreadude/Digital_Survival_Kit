"""Checks receiver settings, and turns them into the command that receives a station. Knows nothing about the web server."""
import math

MIN_HZ, MAX_HZ = 500_000, 1_766_000_000
MODES = {"fm", "wbfm", "am", "usb", "lsb"}
NARROW_BANDWIDTHS = (6000, 8000, 12000, 12500, 24000, 48000)
WIDE_BANDWIDTHS = (100000, 150000, 170000, 200000, 250000)
DEFAULT_BANDWIDTH = {mode: 170000 if mode == "wbfm" else 24000 for mode in MODES}
RATE = 32000                # Of all sound: one rate, so a new station never needs a new stream


def number(value, low, high, name):
    try:
        value = float(value)
    except (ValueError, TypeError, OverflowError):
        raise ValueError(f"{name} must be a number.") from None
    if not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f"{name} must be between {low:,} and {high:,}.")
    return value


def settings(data):
    if not isinstance(data, dict):
        raise ValueError("Receiver settings must be an object.")
    mode = data.get("mode", "fm")
    if not isinstance(mode, str) or mode not in MODES:
        raise ValueError("Choose narrow FM, broadcast FM, AM, upper or lower sideband.")
    gain, bandwidth = data.get("gain", "auto"), data.get("bandwidth", "default")
    if bandwidth != "default":
        bandwidth = number(bandwidth, *((75000, 300000) if mode == "wbfm" else (6000, 96000)), "Bandwidth in Hz")
        if not bandwidth.is_integer():
            raise ValueError("Bandwidth must be a whole number of Hz.")
        bandwidth = int(bandwidth)
    return {"frequency": round(number(data.get("frequency"), MIN_HZ, MAX_HZ, "Frequency in Hz")), "mode": mode,
            "gain": "auto" if gain == "auto" else number(gain, 0, 49.6, "Gain"), "squelch": round(number(data.get("squelch", 0), 0, 32768, "Squelch")),
            "ppm": round(number(data.get("ppm", 0), -200, 200, "Frequency correction")), "bandwidth": bandwidth}


def native_rate(config):
    return DEFAULT_BANDWIDTH[config["mode"]] if config["bandwidth"] == "default" else config["bandwidth"]


def radio_command(config, program="rtl_fm"):
    rate = str(native_rate(config))
    # -r equal to the channel's own rate skips rtl_fm's rough resampler: FFmpeg converts it properly afterwards
    # stdbuf: rtl_fm otherwise keeps sound back until it has 8 KB, up to 0.7 seconds of it on a narrow channel
    args = ["stdbuf", "-o0", program, "-d", "0", "-f", str(config["frequency"]), "-M", config["mode"], "-r", rate, "-p", str(config["ppm"])]
    if config["mode"] != "wbfm":
        args += ["-s", rate, "-l", str(config["squelch"])]
    elif config["bandwidth"] != "default":
        args += ["-s", rate]                        # After -M, which sets its own rate. This keeps the broadcast de-emphasis
    if config["gain"] != "auto":
        args += ["-g", str(config["gain"])]
    return args + ["-"]
