"""Network server: one process owns the receiver, with bounded client threads."""
from waitress import serve
from app import app, receiver
import signal


def stop_signal(signum, frame):
    raise KeyboardInterrupt()

if __name__ == '__main__':
    signal.signal(signal.SIGTERM, stop_signal)
    try:
        serve(app, host='0.0.0.0', port=8092, threads=40, connection_limit=128,
              channel_timeout=60, max_request_body_size=4096,
              outbuf_overflow=1048576, outbuf_high_watermark=2097152)
    finally:
        receiver.stop()
