"""Shares the receiver with the kit's Messages service, which may be listening for LoRa packets with it.

The radio page always comes first: Messages lets go of the receiver as soon as this side asks, and carries on by
itself once this side is done or has crashed. Without the Messages service, nothing here has any effect."""
import os
import socket
import threading
import time

ADDRESS = "\0" + os.environ.get("KIT_SDR_SOCKET", "kit-sdr")


class Dongle:
    def __init__(self):
        self.lock, self.link, self.checked, self.known = threading.RLock(), None, 0, False

    @staticmethod
    def ask(word, seconds):
        link = socket.socket(socket.AF_UNIX)
        try:
            link.settimeout(seconds)
            link.connect(ADDRESS)
            link.sendall(word)
            return link, link.recv(16).strip()
        except OSError:
            link.close()
            raise

    def take(self):
        with self.lock:
            if self.link:
                return
            try:
                self.link, answer = self.ask(b'take\n', 9)
            except ConnectionRefusedError:
                return                                  # No Messages service, so nobody else uses the receiver
            except OSError:
                answer = b''
            if answer != b'yours':
                self.give()
                if answer == b'locked':
                    raise ValueError('An admin keeps this receiver on LoRa listening, so the radio cannot start now.')
                raise ValueError('The kit is using this receiver for LoRa messages and did not let go of it. Try again in a moment.')
            self.link.settimeout(None)
            self.checked = 0

    def give(self):
        with self.lock:
            if self.link:
                self.link.close()
                self.link, self.checked = None, 0

    def lora(self):
        """"listening" while Messages is listening with the receiver, "locked" if an admin keeps it there, else False."""
        with self.lock:
            if self.link:
                return False
            if time.monotonic() - self.checked > 2:
                try:
                    link, answer = self.ask(b'state\n', 1)
                    link.close()
                    self.known = answer.decode() if answer in (b'listening', b'locked') else False
                except OSError:
                    self.known = False
                self.checked = time.monotonic()
            return self.known
