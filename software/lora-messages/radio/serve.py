"""Runs the radio page. One process has the receiver. Only the kit's own web server reaches it."""
import logging
import signal
import threading

from waitress import serve

from app import app, engine


def leave(*_):
    raise KeyboardInterrupt


if __name__ == "__main__":
    logging.basicConfig(level=logging.WARNING, format="%(name)s: %(message)s")
    logging.getLogger("kit-radio").setLevel(logging.INFO)
    signal.signal(signal.SIGTERM, leave)
    threading.Thread(target=engine.watch, daemon=True).start()
    try:
        serve(app, host="127.0.0.1", port=8092, trusted_proxy="127.0.0.1", trusted_proxy_headers={"x-forwarded-for"}, threads=48, connection_limit=160, channel_timeout=60, max_request_body_size=8192, outbuf_overflow=1 << 20, outbuf_high_watermark=1 << 18)
    finally:
        engine.stop()
