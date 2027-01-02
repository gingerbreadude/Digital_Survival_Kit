"""Reads samples at one frequency after another, for scans. A program of its own, so that a stuck receiver cannot hold up the page.

It writes RTL0 once the dongle is open. Then each line "frequency settle count" on its input gets `count` bytes
on its output. It closes the dongle properly when its input ends or it is told to stop. rtl_tcp does not: it has
to be forced, and a dongle that is cut off in the middle can hang until it is unplugged."""
import ctypes
import os
import signal
import sys


def main(rate, ppm):
    stopping = []
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    signal.signal(signal.SIGTERM, lambda *_: stopping.append(1))
    signal.siginterrupt(signal.SIGTERM, True)
    lib = ctypes.CDLL(os.environ.get("KIT_RTLSDR", "librtlsdr.so.0"))
    if not lib.rtlsdr_get_device_count():
        sys.exit("No supported devices found.")
    dongle = ctypes.c_void_p()
    code = lib.rtlsdr_open(ctypes.byref(dongle), 0)
    if code < 0:
        sys.exit(f"The dongle did not open ({code}).")
    try:
        lib.rtlsdr_set_sample_rate(dongle, ctypes.c_uint32(rate))
        lib.rtlsdr_set_tuner_gain_mode(dongle, 0)       # Automatic gain
        if ppm:
            lib.rtlsdr_set_freq_correction(dongle, ppm)
        os.write(1, b"RTL0")
        waiting = b""
        while not stopping:
            while b"\n" not in waiting:
                got = read_input(stopping)
                if not got:
                    return
                waiting += got
            line, waiting = waiting.split(b"\n", 1)
            frequency, settle, count = map(int, line.split())
            if lib.rtlsdr_set_center_freq(dongle, ctypes.c_uint32(frequency)) < 0:
                sys.exit("The receiver does not tune to that frequency.")
            lib.rtlsdr_reset_buffer(dongle)             # Nothing from before the change
            size = -(-(settle + count) // 16384) * 16384
            samples, have = ctypes.create_string_buffer(size), ctypes.c_int(0)
            code = lib.rtlsdr_read_sync(dongle, samples, size, ctypes.byref(have))
            if code < 0 or have.value < settle + count:
                sys.exit(f"The dongle stopped answering ({code}).")
            view = memoryview(samples)[settle:settle + count]
            while view and not stopping:
                try:
                    view = view[os.write(1, view):]
                except InterruptedError:
                    pass
    except BrokenPipeError:
        pass
    finally:
        lib.rtlsdr_close(dongle)


def read_input(stopping):
    """The next part of the input, or nothing when it is time to stop."""
    import select
    while not stopping:
        if select.select([0], [], [], .2)[0]:
            return os.read(0, 4096)
    return b""


if __name__ == "__main__":
    main(int(sys.argv[1]), int(sys.argv[2]))
