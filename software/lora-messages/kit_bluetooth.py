"""Bluetooth for the Messages service: find, pair and talk to Meshtastic radios through BlueZ."""
import asyncio
from concurrent.futures import TimeoutError as Slow
import logging
import re
from threading import Event, RLock, Thread
import time

from bleak import BleakClient, BleakScanner
from dbus_fast import BusType, DBusError, Message, MessageType
from dbus_fast.aio import MessageBus
from dbus_fast.service import ServiceInterface, dbus_method
from meshtastic.mesh_interface import MeshInterface

SERVICE = "6ba1b218-15a8-461f-9fa8-5dcae273eafd"
TO_RADIO = "f75c76d2-129e-4dad-a1dd-7866124401e7"
FROM_RADIO = "2c55e69e-4993-11ed-b878-0242ac120002"
FROM_NUM = "ed9da18c-a800-4f66-a670-aa7547e34453"
AGENT = "/org/survivalkit/agent"
PIN_SECONDS = 27                 # Bluetooth itself gives up after 30
log = logging.getLogger("kit-mesh")


class NeedsPairing(Exception):
    """The kit and the radio no longer share a Bluetooth pairing."""


class Failed(Exception):
    """A pairing problem, worded for the operator."""


class Agent(ServiceInterface):
    """BlueZ asks this for the PIN shown on the radio. It only answers for the radio being paired."""
    def __init__(self, owner):
        super().__init__("org.bluez.Agent1")
        self.owner = owner

    @dbus_method()
    async def RequestPasskey(self, device: "o") -> "u":
        return await self.owner.ask(device)

    @dbus_method()
    def RequestPinCode(self, device: "o") -> "s":
        raise DBusError("org.bluez.Error.Rejected", "Not supported")

    @dbus_method()
    def RequestConfirmation(self, device: "o", passkey: "u"):
        raise DBusError("org.bluez.Error.Rejected", "Not supported")

    @dbus_method()
    def RequestAuthorization(self, device: "o"):
        raise DBusError("org.bluez.Error.Rejected", "Not supported")

    @dbus_method()
    def AuthorizeService(self, device: "o", uuid: "s"):
        raise DBusError("org.bluez.Error.Rejected", "Not supported")

    @dbus_method()
    def Cancel(self):
        self.owner.cancel_pin()

    @dbus_method()
    def Release(self):
        pass


class Bluetooth:
    def __init__(self):
        self.lock = RLock()
        self.found, self.scanning = {}, False
        self.pairing = None        # {"address", "name", "stage": connecting|pin|checking|done|failed, "message", "until"}
        self.on_paired = lambda address, name: None
        self.pin = self.asked = None
        self.bus = None
        self.loop = asyncio.new_event_loop()
        self.scan_lock = self.pair_lock = None
        Thread(target=self._run, name="bluetooth", daemon=True).start()

    def _run(self):
        asyncio.set_event_loop(self.loop)
        self.scan_lock = asyncio.Lock()
        self.loop.run_forever()

    def call(self, work, timeout):
        """Run Bluetooth work from another thread, and never wait on it forever."""
        future = asyncio.run_coroutine_threadsafe(work, self.loop)
        try:
            return future.result(timeout)
        except Slow:
            future.cancel()
            raise

    def start(self, work):
        asyncio.run_coroutine_threadsafe(work, self.loop)

    # BlueZ -----------------------------------------------------------------
    async def ask_bluez(self, path, interface, member, signature="", body=(), timeout=10):
        if self.bus is None or not self.bus.connected:
            self.bus = await MessageBus(bus_type=BusType.SYSTEM).connect()
            self.bus.export(AGENT, Agent(self))
        reply = await asyncio.wait_for(self.bus.call(Message(
            destination="org.bluez", path=path, interface=interface, member=member,
            signature=signature, body=list(body))), timeout)
        if reply.message_type == MessageType.ERROR:
            raise DBusError(reply.error_name, str(reply.body[0]) if reply.body else "")
        return reply.body[0] if reply.body else None

    async def _objects(self):
        """(path of a powered adapter or None, {address: (path, properties)})"""
        found = await self.ask_bluez("/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects")
        adapter, devices = None, {}
        for path, interfaces in found.items():
            if "org.bluez.Adapter1" in interfaces and interfaces["org.bluez.Adapter1"]["Powered"].value:
                adapter = adapter or path
            if "org.bluez.Device1" in interfaces:
                device = {k: v.value for k, v in interfaces["org.bluez.Device1"].items()}
                devices[device["Address"]] = (path, device)
        return adapter, devices

    def ready(self):
        try:
            return self.call(self._objects(), 5)[0] is not None
        except Exception:
            return False

    async def _remove(self, address):
        adapter, devices = await self._objects()
        if adapter and address in devices:
            await self.ask_bluez(adapter, "org.bluez.Adapter1", "RemoveDevice", "o", [devices[address][0]])

    def forget(self, address):
        self.call(self._remove(address), 15)

    # Finding radios --------------------------------------------------------
    async def _listen(self, seconds, wanted=()):
        """Radios heard in this time. Stops early when a wanted one answers."""
        heard, hit = {}, asyncio.Event()

        def seen(device, advert):
            if SERVICE in advert.service_uuids:
                heard[device.address] = {"address": device.address, "name": (advert.local_name or device.name or "Meshtastic radio")[:40],
                                         "signal": advert.rssi, "device": device}
                if device.address in wanted:
                    hit.set()
        async with self.scan_lock, BleakScanner(seen, service_uuids=[SERVICE]):
            try:
                await asyncio.wait_for(hit.wait(), seconds)
            except asyncio.TimeoutError:
                pass
        return heard

    async def _connected(self, addresses):
        _, devices = await self._objects()
        return [a for a in addresses if a in devices and devices[a][1].get("Connected")]

    def look_for(self, addresses, seconds, stop):
        """The first of these radios in range, or None. A radio that is already linked does not announce itself."""
        linked = self.call(self._connected(addresses), 10)
        if linked:
            return linked[0]
        future = asyncio.run_coroutine_threadsafe(self._listen(seconds, set(addresses)), self.loop)
        end = time.monotonic() + seconds + 15
        while time.monotonic() < end:
            try:
                heard = future.result(.4)
                return next((a for a in addresses if a in heard), None)
            except Slow:
                if stop():
                    break
        future.cancel()
        return None

    def scan(self):
        with self.lock:
            if self.scanning:
                return
            self.scanning, self.found = True, {}
            self.pairing = self.pairing if self.busy() else None      # Clears the last result
        self.start(self._scan())

    async def _scan(self):
        try:
            self.found = {a: {k: r[k] for k in ("address", "name", "signal")} for a, r in (await self._listen(10)).items()}
        except Exception as error:
            log.warning("Bluetooth search failed: %s", error)
        finally:
            self.scanning = False

    # Pairing ---------------------------------------------------------------
    def busy(self):
        return bool(self.pairing) and self.pairing["stage"] in ("connecting", "pin", "checking")

    def stage(self, stage, message="", until=None):
        self.pairing = {**self.pairing, "stage": stage, "message": message, "until": until}

    def pair(self, address):
        with self.lock:
            if self.busy():
                raise ValueError("Another radio is being paired. Finish or cancel that first.")
            if address not in self.found:
                raise ValueError("Search for the radio again first.")
            self.pairing = {"address": address, "name": self.found[address]["name"], "stage": "connecting", "message": "", "until": None}
        self.start(self._pair(address))

    def enter_pin(self, pin):
        if not re.fullmatch(r"\d{6}", pin):
            raise ValueError("Enter the 6 digits shown on the radio.")
        if not self.pairing or self.pairing["stage"] != "pin":
            raise ValueError("The radio is no longer waiting for a PIN. Start again.")
        self.stage("checking")
        self.loop.call_soon_threadsafe(self._answer, int(pin))

    def _answer(self, value):
        if self.pin and not self.pin.done():
            self.pin.set_result(value)

    def cancel_pin(self):                 # Called on the Bluetooth loop
        if self.pin and not self.pin.done():
            self.pin.cancel()

    def cancel(self):
        if self.busy():
            self.loop.call_soon_threadsafe(self.cancel_pin)
        else:
            self.pairing = None

    async def ask(self, path):
        if not self.busy() or not path.endswith(self.pairing["address"].replace(":", "_")):
            raise DBusError("org.bluez.Error.Rejected", "Not the radio being paired")
        self.asked, self.pin = True, self.loop.create_future()
        self.stage("pin", until=time.time() + PIN_SECONDS)
        try:
            return await asyncio.wait_for(self.pin, PIN_SECONDS)
        except (asyncio.TimeoutError, asyncio.CancelledError):
            raise DBusError("org.bluez.Error.Canceled", "No PIN entered") from None

    async def _pair(self, address):
        name, self.asked, self.pin = self.pairing["name"], False, None
        try:
            await self._remove(address)                        # An old half of a pairing would block the new one
            if address not in await self._listen(12, {address}):
                raise Failed("The radio stopped answering. Move it closer, and disconnect any phone that is using it.")
            await self.ask_bluez("/org/bluez", "org.bluez.AgentManager1", "RegisterAgent", "os", [AGENT, "KeyboardOnly"])
            try:
                path = (await self._objects())[1][address][0]
                await self.ask_bluez(path, "org.bluez.Device1", "Pair", timeout=60)
            finally:
                await self.ask_bluez("/org/bluez", "org.bluez.AgentManager1", "UnregisterAgent", "o", [AGENT])
            if not self.asked:         # Without a PIN, anyone in range could read the private channel keys
                raise Failed("This radio’s Bluetooth has no PIN, so the link would not be private. Turn on a PIN under "
                             "Bluetooth settings in the Meshtastic app, then try again.")
            await self.ask_bluez(path, "org.bluez.Device1", "Disconnect")
            self.stage("done", "Paired. Connecting to it now.")
            log.info("Paired %s over Bluetooth", name)
            self.on_paired(address, name)
        except Exception as error:
            kind = getattr(error, "type", "")
            log.warning("Bluetooth pairing failed: %s %s", kind or type(error).__name__, error)
            try:
                await self._remove(address)
            except Exception as problem:
                log.info("Pairing clean-up: %s", problem)
            self.stage("failed", str(error) if isinstance(error, Failed)
                       else "The PIN did not match. Try again: the radio shows a new PIN each time." if "AuthenticationFailed" in kind
                       else "No PIN was entered in time. Try again." if self.asked
                       else "The kit could not reach the radio. Move it closer, disconnect any phone that is using it, and try again.")

    # A closed service must not leave the radio tied up ---------------------
    async def link(self, address, gone):
        adapter, devices = await self._objects()
        if not adapter:
            raise OSError("Bluetooth is off")
        if address not in devices or not devices[address][1].get("Paired"):
            raise NeedsPairing
        client = BleakClient(address, disconnected_callback=lambda _: gone())
        await client.connect(timeout=20)
        return client


REFUSED = ("notpermitted", "notauthorized", "authentication", "encryption", "authorization")


class BluetoothInterface(MeshInterface):
    """A Meshtastic connection over Bluetooth. The library's own one can lock up when the radio goes out of range."""
    def __init__(self, bluetooth, address):
        super().__init__(timeout=60)
        self.bluetooth, self.open, self.ended = bluetooth, True, False
        self.more, self.client, self.end_lock = Event(), None, RLock()
        try:
            self.client = bluetooth.call(bluetooth.link(address, self._gone), 45)
            self._do(self.client.start_notify(FROM_NUM, lambda *_: self.more.set()))
            Thread(target=self._read, name="bluetooth-read", daemon=True).start()
            self._startConfig()
            self._waitConnected(60)
            self.waitForConfig()
        except NeedsPairing:
            self.close()
            raise
        except Exception as error:
            self.close()
            if any(word in str(error).lower() for word in REFUSED):
                raise NeedsPairing from error
            raise

    def _do(self, work):
        return self.bluetooth.call(work, 15)

    def _gone(self):                       # On the Bluetooth loop, so it must not wait for anything
        self.open = False
        self.more.set()

    def _read(self):
        try:
            while self.open:
                # New data is announced, except while the radio lists its settings.
                self.more.wait(10 if self.isConnected.is_set() else .1)
                self.more.clear()
                while self.open:
                    data = bytes(self._do(self.client.read_gatt_char(FROM_RADIO)))
                    if not data:
                        break
                    try:
                        self._handleFromRadio(data)
                    except Exception as error:   # One unreadable packet must not end the connection
                        log.warning("Skipped a packet: %s", error)
        except Exception as error:
            if self.open:
                log.warning("Bluetooth read failed: %s: %s", type(error).__name__, error)
                self.failure = self.failure or error
        self._end()

    def _end(self):
        self.open = False
        with self.end_lock:
            if self.ended:
                return
            self.ended = True
        if self.heartbeatTimer:
            self.heartbeatTimer.cancel()
        self.failure = self.failure or OSError("The Bluetooth connection was lost.")
        self.isConnected.set()                   # Wakes a start-up that is still waiting; _disconnected clears it
        self._disconnected()

    def _sendToRadioImpl(self, toRadio):
        if not self.open or not self.client:
            raise OSError("The Bluetooth connection was lost.")
        self._do(self.client.write_gatt_char(TO_RADIO, toRadio.SerializeToString(), response=True))
        self.more.set()

    def close(self):
        if self.open and self.client:
            try:
                super().close()
            except Exception as error:
                log.info("Bluetooth close: %s", error)
        self._end()
        client, self.client = self.client, None
        if client:
            try:
                self.bluetooth.call(client.disconnect(), 10)
            except Exception as error:
                log.info("Bluetooth disconnect: %s", type(error).__name__)
        # The reader sees open=False and ends by itself.
