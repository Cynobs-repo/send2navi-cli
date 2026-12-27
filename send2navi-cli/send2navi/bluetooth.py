"""Linux dual-RFCOMM transport. One session, no automatic payload retries.
GLib owns the BlueZ profile in a dedicated thread. No DBus dependency until open.
"""
import os
from contextlib import contextmanager
import queue
import socket
import threading
import time
from .protocol import StreamFrames, field_value, fields
from .reconnect import ReconnectGuard

UUID = 'b074e11b-2dc1-4202-8b7d-13e17f78f0d1'
PATH = '/org/example/GarminRequestResponse'
IFACE = 'org.bluez.Profile1'

class BluetoothTransport:
    def __init__(self, mac, *, connect_timeout=90, retry_delay=5,
                 disconnect_on_exit=False, cooldown=0, state_dir=None, adapter=None, log=lambda _: None, capture=None):
        self.mac = mac.upper()
        self.adapter = adapter  # (BlueZ adapter path, local Bluetooth address) or None
        self.connect_timeout = connect_timeout
        self.retry_delay = retry_delay
        self.disconnect_on_exit = disconnect_on_exit
        self.log = log
        self.capture = capture
        self.guard = ReconnectGuard(self.mac, cooldown=cooldown, state_dir=state_dir, log=log)
        self.stop = threading.Event()
        self.registered = threading.Event()
        self.lock = threading.Lock()
        self.live = {}
        self.rx = {role: queue.Queue(256) for role in ('notification','request_response')}
        self.notification_watch = None
        self.workers = []
        self.error = None
        self.opened_at = time.monotonic()
        self.received_bytes = {role:0 for role in self.rx}
        self.loop = None
        self.owner = None
        self.closed = False
        self.ever_connected = False

    def _peer_matches(self, device):
        path=str(device)
        return (path.split('/')[-1].upper()==('dev_'+self.mac.replace(':','_')).upper()
                and (self.adapter is None or path.rsplit('/',1)[0]==self.adapter[0]))

    def _fail(self, exc, role=None):
        with self.lock:
            if self.stop.is_set():
                return
            self.error = ConnectionError(f'{role}: {type(exc).__name__}: {exc}') if role else exc
            self.stop.set()
            elapsed = time.monotonic()-self.opened_at
            counts = dict(self.received_bytes)
        self.log(f'Bluetooth-Abbruch nach {elapsed:.1f} s · {self.error} · RX-Bytes {counts}')

    def _launch(self, fn, *args):
        t = threading.Thread(target=fn, args=args, daemon=True)
        self.workers.append(t)
        t.start()

    def _reader(self, sock, role):
        parser = StreamFrames()
        try:
            sock.settimeout(1)
            with self.lock:
                if self.stop.is_set() or role in self.live:
                    return
                self.live[role] = sock
                self.ever_connected = True
            self.log(f'{role}: bereit')
            while not self.stop.is_set():
                try:
                    data = sock.recv(65536)
                except socket.timeout:
                    continue
                if not data:
                    raise ConnectionError(f'{role}: Verbindung beendet')
                with self.lock:
                    self.received_bytes[role] += len(data)
                for msg in parser.feed(data):
                    self._observe(role,'RX',msg)
                    if role == 'notification':
                        self._watch_message(msg)
                    if role == 'request_response':
                        # Notifications without a response ID cannot satisfy exchange().
                        # Keep malformed frames on the existing response/error path.
                        try:
                            rid=field_value(fields(msg),1,0)
                        except ValueError:
                            rid=1
                        if rid is not None:
                            self.rx[role].put_nowait(msg)
        except (OSError, ValueError, queue.Full) as exc:
            self._fail(exc,role)
        finally:
            with self.lock:
                if self.live.get(role) is sock:
                    self.live.pop(role)
            sock.close()

    @contextmanager
    def watch_notifications(self):
        """Bounded temporary queue, only while an explicit test is running."""
        q=queue.Queue(64)
        with self.lock:
            if self.notification_watch is not None:
                raise RuntimeError('Ein Notification-Test läuft bereits.')
            self.notification_watch=q
        try:
            yield q
        finally:
            with self.lock:
                if self.notification_watch is q:
                    self.notification_watch=None

    def _watch_message(self,msg):
        if len(msg)>65536:
            return
        with self.lock:
            q=self.notification_watch
        if q is None:
            return
        # The monitor still sees every frame. Only attribute requests need
        # to reach the worker queue; unrelated traffic is not retained here.
        try:
            if not any(n in (116,117) and w==2 for n,w,_ in fields(msg)):
                return
            q.put_nowait(msg)
        except ValueError:
            pass
        except queue.Full:
            self.log('Notification-Test: Attributanfrage wegen voller Testqueue verworfen')

    def _profile_main(self):
        bus = manager = profile = None
        registered = False
        try:
            import dbus
            import dbus.service
            from dbus.mainloop.glib import DBusGMainLoop
            from gi.repository import GLib
            DBusGMainLoop(set_as_default=True)
            bus = dbus.SystemBus(private=True)
            self.loop = GLib.MainLoop()
            self.glib = GLib
            owner = self
            class Profile(dbus.service.Object):
                @dbus.service.method(IFACE, in_signature='', out_signature='')
                def Release(self):
                    owner._fail(ConnectionError('BlueZ hat das Profil freigegeben'))
                    owner.loop.quit()
                @dbus.service.method(IFACE, in_signature='oha{sv}', out_signature='')
                def NewConnection(self, device, fd, properties):
                    raw = fd.take()
                    if not owner._peer_matches(device):
                        os.close(raw)
                        raise dbus.exceptions.DBusException('Unexpected peer', name='org.bluez.Error.Rejected')
                    try:
                        sock = socket.socket(fileno=raw)
                    except BaseException:
                        os.close(raw); raise
                    owner.ever_connected = True
                    owner._launch(owner._reader, sock, 'request_response')
                @dbus.service.method(IFACE, in_signature='o', out_signature='')
                def RequestDisconnection(self, device):
                    if owner._peer_matches(device):
                        owner._fail(ConnectionError('BlueZ fordert Trennung an'))
            manager = dbus.Interface(bus.get_object('org.bluez','/org/bluez'), 'org.bluez.ProfileManager1')
            profile = Profile(bus, PATH)
            manager.RegisterProfile(PATH, UUID, dbus.Dictionary({
                'Name':'com.garmin.gecko.request_response', 'Role':'server',
                'Channel':dbus.UInt16(22), 'RequireAuthentication':dbus.Boolean(True),
                'RequireAuthorization':dbus.Boolean(False)}, signature='sv'), timeout=15)
            registered = True
            self.registered.set()
            def check_stop():
                if self.stop.is_set():
                    self.loop.quit()
                    return True
                return True
            watchdog = GLib.timeout_add(200, check_stop)
            if not self.stop.is_set():
                self.loop.run()
            GLib.source_remove(watchdog)
        except Exception as exc:
            self._fail(exc)
        finally:
            self.registered.set()
            self.stop.set()
            with self.lock:
                for sock in self.live.values():
                    try: sock.shutdown(socket.SHUT_RDWR)
                    except OSError: pass
            if registered:
                try: manager.UnregisterProfile(PATH, timeout=15)
                except Exception as exc: self.log(f'Unregister: {exc}')
            if bus is not None and registered and self.ever_connected and self.disconnect_on_exit:
                try:
                    om = dbus.Interface(bus.get_object('org.bluez','/'), 'org.freedesktop.DBus.ObjectManager')
                    paths = [p for p, it in om.GetManagedObjects(timeout=10).items()
                             if str(it.get('org.bluez.Device1',{}).get('Address','')).upper()==self.mac and self._peer_matches(p)]
                    if len(paths)!=1:
                        self.log('Disconnect übersprungen: Gerät nicht eindeutig')
                    else:
                        dev = dbus.Interface(bus.get_object('org.bluez',paths[0]), 'org.bluez.Device1')
                        dev.Disconnect(timeout=15)
                        self.log('BlueZ Disconnect abgeschlossen; Garmin kann verzögert reagieren.')
                except Exception as exc: self.log(f'Disconnect: {exc}')
            if profile is not None:
                try: profile.remove_from_connection()
                except Exception: pass
            if bus is not None:
                bus.close()

    def _check(self):
        if self.stop.is_set():
            raise ConnectionError(f'Sitzung beendet: {self.error or "lokal geschlossen"}') from self.error

    def open(self):
        if self.owner is not None or self.closed:
            raise RuntimeError('Transport nur einmal verwendbar')
        try:
            self.guard.acquire()
            deadline = time.monotonic()+self.connect_timeout
            self.owner = threading.Thread(target=self._profile_main, daemon=True)
            self.owner.start()
            if not self.registered.wait(min(20,self.connect_timeout)):
                raise TimeoutError('BlueZ-Profil nicht registriert')
            self._check()
            self.stop.wait(2)
            for attempt in range(6):
                if time.monotonic() >= deadline:
                    raise TimeoutError("Zeit für Verbindungsaufbau abgelaufen")
                self._check()
                sock = socket.socket(socket.AF_BLUETOOTH,socket.SOCK_STREAM,socket.BTPROTO_RFCOMM)
                try:
                    sock.settimeout(min(10,max(.1,deadline-time.monotonic())))
                    self.log('Verbinde Notification-Kanal 7')
                    if self.adapter is not None:
                        sock.bind((self.adapter[1],0))
                    sock.connect((self.mac,7))
                except OSError as exc:
                    sock.close()
                    if exc.errno not in (112,110,113,111,None): raise
                    self.log(f'Verbindung nicht bereit: {exc}')
                    self.stop.wait(min(self.retry_delay,max(0,deadline-time.monotonic())))
                    continue
                self.ever_connected = True
                self._launch(self._reader,sock,'notification')
                break
            else:
                raise TimeoutError('RFCOMM-Verbindung nicht möglich')
            stable = None
            while time.monotonic()<deadline:
                self._check()
                with self.lock:
                    both = len(self.live)==2
                if both:
                    stable = stable or time.monotonic()
                    if time.monotonic()-stable>=1:
                        return
                else: stable=None
                self.stop.wait(.05)
            raise TimeoutError('Rückkanal nicht bereit')
        except BaseException:
            self.close(); raise

    def _observe(self,role,direction,payload):
        if self.capture is not None:
            # Capture must never interrupt the protocol.
            try:
                self.capture.observe(role,direction,payload)
            except Exception:
                pass

    def send(self, role, data):
        self._check()
        with self.lock: sock=self.live.get(role)
        if sock is None: raise ConnectionError(f'{role} fehlt')
        try:
            sock.sendall(data)
        except OSError as exc:
            self._fail(exc,role+' TX')
            raise ConnectionError(str(self.error or exc)) from exc
        # All existing session writes contain complete length-prefixed frames.
        if self.capture is not None and self.capture.active:
            try:
                for msg in StreamFrames().feed(data):
                    self._observe(role,'TX',msg)
            except ValueError:
                pass

    def receive(self, role, timeout):
        deadline = time.monotonic()+timeout
        while time.monotonic()<deadline:
            self._check()
            try: return self.rx[role].get(timeout=min(.2,max(0,deadline-time.monotonic())))
            except queue.Empty: pass
        raise TimeoutError(f'Keine Antwort auf {role}')

    def close(self):
        if self.closed: return
        self.closed=True
        self.stop.set()
        with self.lock:
            for sock in self.live.values():
                try: sock.shutdown(socket.SHUT_RDWR)
                except OSError: pass
        if self.owner is not None:
            self.owner.join(timeout=45)
            if self.owner.is_alive(): self.log('WARNUNG: BlueZ-Aufräumthread noch aktiv')
        for t in self.workers: t.join(timeout=2)
        self.guard.finish(connected=self.ever_connected or (self.owner is not None and self.owner.is_alive()))
