"""Validated rtl_fm settings, independent of the web server and hardware."""
import math

MIN_HZ, MAX_HZ = 500_000, 1_766_000_000
MODES = {"fm", "wbfm", "am", "usb", "lsb"}
NARROW_BANDWIDTHS = (6000, 8000, 12000, 12500, 24000, 48000)
WIDE_BANDWIDTHS = (100000, 150000, 170000, 200000, 250000)
DEFAULT_BANDWIDTH = {mode: 170000 if mode == "wbfm" else 24000 for mode in MODES}
AUDIO_RATES = (8000, 12000, 16000, 24000, 32000, 44100, 48000)


def number(value, low, high, name):
    try:
        value = float(value)
    except (ValueError, TypeError):
        raise ValueError(f"{name} must be a number")
    if not math.isfinite(value) or not low <= value <= high:
        raise ValueError(f"{name} must be between {low} and {high}")
    return value


def settings(data):
    if not isinstance(data, dict):
        raise ValueError("Receiver settings must be an object")
    mode = data.get("mode", "fm")
    if not isinstance(mode, str) or mode not in MODES:
        raise ValueError("Choose FM, wide FM, AM, USB or LSB")
    gain = data.get("gain", "auto")
    bandwidth = data.get("bandwidth", "default")
    if bandwidth != "default":
        low, high = (75000, 300000) if mode == "wbfm" else (6000, 96000)
        bandwidth = number(bandwidth, low, high, "Bandwidth (Hz)")
        if not bandwidth.is_integer():
            raise ValueError("Bandwidth must be a whole number of Hz")
        bandwidth = int(bandwidth)
    audio_rate = data.get("audio_rate", "default")
    if audio_rate != "default":
        audio_rate = number(audio_rate, 8000, 48000, "Audio sample rate")
        if audio_rate not in AUDIO_RATES:
            raise ValueError("Choose an offered audio sample rate")
        audio_rate = int(audio_rate)
    return dict(frequency=round(number(data.get("frequency"), MIN_HZ, MAX_HZ, "Frequency (Hz)")),
                mode=mode, gain="auto" if gain == "auto" else number(gain, 0, 49.6, "Gain"),
                squelch=round(number(data.get("squelch", 0), 0, 32768, "Squelch")),
                ppm=round(number(data.get("ppm", 0), -200, 200, "PPM correction")),
                bandwidth=bandwidth, audio_rate=audio_rate)


def native_rate(config):
    bandwidth = config.get("bandwidth", "default")
    return DEFAULT_BANDWIDTH[config["mode"]] if bandwidth == "default" else bandwidth


def radio_command(config):
    bandwidth = config.get("bandwidth", "default")
    channel_rate = native_rate(config)
    rate = 32000 if config["mode"] == "wbfm" else min(channel_rate, 24000)
    args = ["rtl_fm", "-d", "0", "-f", str(config["frequency"]), "-M", config["mode"],
            # Bypass RTL-FM's fractional boxcar resampler. FFmpeg handles the
            # native-to-audio rate conversion with proper anti-alias filtering.
            "-r", str(channel_rate), "-p", str(config["ppm"])]
    if config["mode"] != "wbfm":
        args += ["-s", str(channel_rate), "-l", str(config["squelch"])]
    elif bandwidth != "default":
        # rtl_fm processes arguments in order: -M wbfm resets its rate to 170k.
        # Put the manual channel rate AFTER -M, keeping broadcast de-emphasis.
        args += ["-s", str(channel_rate)]
    if config["gain"] != "auto":
        args += ["-g", str(config["gain"])]
    return args + ["-"], rate
