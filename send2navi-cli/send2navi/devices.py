"""BlueZ device management, independent of the Garmin RFCOMM session.
GUI pairing uses an application-scoped agent; never changes the default agent.
Only explicit user actions mutate BlueZ state.
"""
from .i18n import tr
from dataclasses import dataclass
import re
import time

BLUEZ = 'org.bluez'
ADAPTER = BLUEZ + '.Adapter1'
DEVICE = BLUEZ + '.Device1'
PROPS = 'org.freedesktop.DBus.Properties'
NOTIFICATION_UUID = '1c1edfa7-0657-451f-bae0-187bfbb969b6'

@dataclass(frozen=True)
class BluetoothAdapter:
    path: str
    address: str
    name: str
    powered: bool

    @property
    def label(self):
        return f"{self.name} ({self.path.rsplit('/', 1)[-1]}) · {(tr('ein') if self.powered else tr('aus'))}"


def parse_adapters(objects):
    return sorted([BluetoothAdapter(str(path),str(p.get('Address','')).upper(),str(p.get('Alias') or p.get('Name') or 'Bluetooth'),bool(p.get('Powered'))) for path,i in objects.items() if (p:=i.get(ADAPTER)) is not None],key=lambda a:a.path)


@dataclass(frozen=True)
class BluetoothDevice:
    address: str
    name: str
    paired: bool
    trusted: bool
    connected: bool
    garmin: bool
    path: str

    @property
    def label(self):
        # Full MAC remains internal unless the GUI needs to distinguish duplicate names.
        state = tr('gekoppelt') if self.paired else tr('nicht gekoppelt')
        return f'{self.name} · {state}'


def parse_devices(objects, adapter):
    devices = []
    for path, interfaces in objects.items():
        p = interfaces.get(DEVICE)
        if p is None or str(p.get('Adapter', '')) != str(adapter):
            continue
        address = str(p.get('Address', '')).upper()
        if not re.fullmatch(r'(?:[0-9A-F]{2}:){5}[0-9A-F]{2}', address):
            continue
        # Garmin SPK uses classic RFCOMM, not random-address LE devices.
        if str(p.get('AddressType', 'public')) == 'random':
            continue
        name = str(p.get('Alias') or p.get('Name') or tr('Unbekanntes Gerät'))
        raw_name = str(p.get('Name', ''))
        garmin = any(s in (name+' '+raw_name).casefold() for s in ('garmin', 'drivesmart')) or NOTIFICATION_UUID in {str(u).lower() for u in p.get('UUIDs', [])}
        devices.append(BluetoothDevice(address, name, bool(p.get('Paired')), bool(p.get('Trusted')), bool(p.get('Connected')), garmin, str(path)))
    return sorted(devices, key=lambda d: (not d.garmin, not d.paired, d.name.casefold(), d.address))


class BlueZDevices:
    def __init__(self, *, dbus_module=None, sleep=time.sleep):
        self._dbus = dbus_module
        self.sleep = sleep
        self.adapter_path = None

    def _open(self, pairing=False):
        if self._dbus is None:
            try:
                import dbus
            except ImportError as exc:
                raise RuntimeError(tr('Python-D-Bus-Bindings fehlen. System-Python verwenden; Installationshinweise siehe README.')) from exc
            self._dbus = dbus
        if pairing:
            from dbus.mainloop.glib import DBusGMainLoop
            return self._dbus.SystemBus(private=True, mainloop=DBusGMainLoop())
        return self._dbus.SystemBus(private=True)

    def _iface(self, bus, path, interface):
        return self._dbus.Interface(bus.get_object(BLUEZ, path), interface)

    def _objects(self, bus):
        return self._iface(bus, '/', 'org.freedesktop.DBus.ObjectManager').GetManagedObjects(timeout=10)

    def _adapter(self, objects):
        if self.adapter_path is not None:
            p=objects.get(self.adapter_path,{}).get(ADAPTER)
            if p is None: raise RuntimeError(tr('Ausgewählter Adapter nicht verfügbar. Liste aktualisieren.'))
            if not p.get('Powered'): raise RuntimeError(tr('Ausgewählter Adapter ausgeschaltet. Bitte einschalten.'))
            return self.adapter_path
        adapters = [str(path) for path, i in objects.items() if i.get(ADAPTER, {}).get('Powered')]
        if not adapters:
            raise RuntimeError(tr('Kein eingeschalteter Bluetooth-Adapter. Bitte Bluetooth einschalten.'))
        if len(adapters) != 1:
            raise RuntimeError(tr('Mehrere aktive Bluetooth-Adapter. Bitte einen Adapter auswählen.'))
        return adapters[0]

    def adapters(self):
        bus=self._open()
        try: return parse_adapters(self._objects(bus))
        finally: bus.close()

    def select(self,path):
        self.adapter_path=path

    def power_on(self):
        bus=self._open()
        try:
            if self.adapter_path not in {a.path for a in parse_adapters(self._objects(bus))}:
                raise RuntimeError(tr('Kein Adapter ausgewählt'))
            self._iface(bus,self.adapter_path,PROPS).Set(ADAPTER,'Powered',self._dbus.Boolean(True),timeout=10)
        finally: bus.close()

    def list(self):
        bus = self._open()
        try:
            objects = self._objects(bus)
            return parse_devices(objects, self._adapter(objects))
        finally:
            bus.close()

    def scan(self, seconds=12, log=lambda _: None):
        bus = self._open()
        started = False
        try:
            path = self._adapter(self._objects(bus))
            adapter = self._iface(bus, path, ADAPTER)
            adapter.SetDiscoveryFilter(self._dbus.Dictionary({'Transport':'bredr'}, signature='sv'), timeout=10)
            adapter.StartDiscovery(timeout=10)
            started = True
            log(f"{tr('Suche klassische Bluetooth-Geräte (')}{seconds} s) …")
            self.sleep(seconds)
            return parse_devices(self._objects(bus), path)
        finally:
            if started:
                try: adapter.StopDiscovery(timeout=10)
                except Exception as exc: log(f"{tr('Suche beenden: ')}{exc}")
            bus.close()

    def visible(self):
        bus = self._open()
        try:
            path = self._adapter(self._objects(bus))
            props = self._iface(bus, path, PROPS)
            props.Set(ADAPTER, 'DiscoverableTimeout', self._dbus.UInt32(120), timeout=10)
            props.Set(ADAPTER, 'Discoverable', self._dbus.Boolean(True), timeout=10)
        finally:
            bus.close()

    def pair(self, address, trust=False, log=lambda _: None, prompt=None):
        bus = self._open(pairing=True) if prompt is not None else self._open()
        try:
            objects = self._objects(bus)
            path = self._adapter(objects)
            matches = [d for d in parse_devices(objects, path) if d.address == address.upper()]
            if len(matches) != 1:
                raise RuntimeError(tr('Gerät nicht mehr eindeutig verfügbar. Bitte erneut suchen.'))
            selected = matches[0]
            if not selected.paired:
                log(tr('Kopplung läuft. PIN/Bestätigung am Garmin und im Kopplungsdialog beachten.'))
                try:
                    if prompt is None:
                        self._iface(bus, selected.path, DEVICE).Pair(timeout=90)
                    else:
                        from .pairing import pair_on_bus
                        pair_on_bus(bus, selected.path, selected.name, prompt)
                except Exception as exc:
                    # No own default agent; a desktop agent handles PIN prompts.
                    raise RuntimeError(f"{tr('Kopplung fehlgeschlagen: ')}{exc}{tr('. Garmin in den Kopplungsmodus versetzen; ggf. über die Bluetooth-Systemeinstellungen koppeln und Liste aktualisieren.')}") from exc
            objects = self._objects(bus)
            devices = parse_devices(objects, path)
            current = next((d for d in devices if d.address == selected.address), None)
            if current is None or not current.paired:
                raise RuntimeError(tr('BlueZ meldet das Gerät noch nicht als gekoppelt.'))
            if trust and not current.trusted:
                self._iface(bus, current.path, PROPS).Set(DEVICE, 'Trusted', self._dbus.Boolean(True), timeout=10)
                devices = parse_devices(self._objects(bus), path)
            return devices
        finally:
            bus.close()
