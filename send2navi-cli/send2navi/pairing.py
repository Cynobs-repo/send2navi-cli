"""Application-scoped BlueZ agent; never becomes the system default.
Pair and agent share the same private bus connection. Tk is never called here.
"""
from .i18n import tr
from concurrent.futures import Future
from dataclasses import dataclass, field
import time

AGENT = 'org.bluez.Agent1'
PATH = '/org/example/GarminPairingAgent'

@dataclass
class Prompt:
    kind: str
    text: str
    answer: Future = field(default_factory=Future)


def validate_answer(kind, value):
    if kind == 'pin':
        if not isinstance(value, str) or not 1 <= len(value) <= 16 or not value.isascii():
            raise ValueError(tr('PIN: 1–16 ASCII-Zeichen erforderlich'))
        return value
    if kind == 'passkey':
        if not isinstance(value, str) or not value.isascii() or not value.isdigit() or not 1 <= len(value) <= 6:
            raise ValueError(tr('Passkey: 1–6 Ziffern erforderlich'))
        return int(value)
    if value is not True:
        raise ValueError(tr('Kopplung abgelehnt'))
    return None


def pair_on_bus(bus, device_path, name, notify):
    import dbus
    import dbus.service
    from gi.repository import GLib
    loop = GLib.MainLoop()
    manager = dbus.Interface(bus.get_object('org.bluez','/org/bluez'), 'org.bluez.AgentManager1')
    device = dbus.Interface(bus.get_object('org.bluez',device_path), 'org.bluez.Device1')
    sender = bus.get_name_owner('org.bluez')
    pending = []
    result = []
    timer = None
    registered = False
    def reject(message=tr('Kopplung abgebrochen')):
        return dbus.exceptions.DBusException(message,name='org.bluez.Error.Rejected')
    def check(peer, source):
        if str(source) != str(sender) or str(peer) != str(device_path):
            raise reject(tr('Nicht angefordertes Gerät'))
    def cancel_pending():
        for p, ok, err, deadline in pending[:]:
            p.answer.cancel(); err(reject()); pending.remove((p,ok,err,deadline))
        notify(None)
    def request(kind, text, peer, source, ok, err):
        try: check(peer,source)
        except Exception as exc: err(exc); return
        if pending: err(reject(tr('Bereits eine Anfrage offen'))); return
        p=Prompt(kind,text); pending.append((p,ok,err,time.monotonic()+55)); notify(p)
    def pump():
        for item in pending[:]:
            p,ok,err,deadline=item
            if not p.answer.done() and time.monotonic()<deadline: continue
            pending.remove(item)
            try:
                if not p.answer.done(): p.answer.cancel(); raise ValueError(tr('Zeitüberschreitung'))
                value=validate_answer(p.kind,p.answer.result())
                if p.kind=='passkey': ok(dbus.UInt32(value))
                elif p.kind=='pin': ok(value)
                else: ok()
            except Exception as exc: err(reject(str(exc)))
            notify(None)
        return True
    class Agent(dbus.service.Object):
        @dbus.service.method(AGENT,in_signature='',out_signature='',sender_keyword='source')
        def Release(self,source):
            if str(source)==str(sender): cancel_pending()
        @dbus.service.method(AGENT,in_signature='',out_signature='',sender_keyword='source')
        def Cancel(self,source):
            if str(source)==str(sender): cancel_pending()
        @dbus.service.method(AGENT,in_signature='o',out_signature='s',async_callbacks=('ok','err'),sender_keyword='source')
        def RequestPinCode(self,peer,ok,err,source):
            request('pin',f"{tr('PIN für ')}{name}{tr(' eingeben:')}",peer,source,ok,err)
        @dbus.service.method(AGENT,in_signature='o',out_signature='u',async_callbacks=('ok','err'),sender_keyword='source')
        def RequestPasskey(self,peer,ok,err,source):
            request('passkey',f"{tr('Numerischen Passkey für ')}{name}{tr(' eingeben:')}",peer,source,ok,err)
        @dbus.service.method(AGENT,in_signature='ou',out_signature='',async_callbacks=('ok','err'),sender_keyword='source')
        def RequestConfirmation(self,peer,key,ok,err,source):
            request('confirm',f"{tr('Stimmt die Nummer ')}{int(key):06d}{tr(' mit der Anzeige auf ')}{name}{tr(' überein?')}",peer,source,ok,err)
        @dbus.service.method(AGENT,in_signature='o',out_signature='',async_callbacks=('ok','err'),sender_keyword='source')
        def RequestAuthorization(self,peer,ok,err,source):
            request('confirm',f"{tr('Kopplung mit ')}{name}{tr(' erlauben?')}",peer,source,ok,err)
        @dbus.service.method(AGENT,in_signature='os',out_signature='',async_callbacks=('ok','err'),sender_keyword='source')
        def AuthorizeService(self,peer,uuid,ok,err,source):
            request('confirm',f"{tr('Dienst ')}{uuid}{tr(' auf ')}{name}{tr(' erlauben?')}",peer,source,ok,err)
        @dbus.service.method(AGENT,in_signature='os',out_signature='',sender_keyword='source')
        def DisplayPinCode(self,peer,pin,source):
            check(peer,source); notify(Prompt('display',f"{tr('PIN auf ')}{name}{tr(' eingeben: ')}{pin}"))
        @dbus.service.method(AGENT,in_signature='ouq',out_signature='',sender_keyword='source')
        def DisplayPasskey(self,peer,key,entered,source):
            check(peer,source); notify(Prompt('display',f"{tr('Passkey auf ')}{name}{tr(' eingeben: ')}{int(key):06d} ({int(entered)}{tr(' Ziffern eingegeben)')}"))
    agent=Agent(bus,PATH)
    def done(*args): result.append(None); loop.quit()
    def failed(exc): result.append(exc); loop.quit()
    try:
        manager.RegisterAgent(PATH,'KeyboardDisplay',timeout=10); registered=True
        timer=GLib.timeout_add(100,pump)
        device.Pair(reply_handler=done,error_handler=failed,timeout=90)
        if not result: loop.run()
        if result[0] is not None:
            try: device.CancelPairing(timeout=5)
            except Exception: pass
            raise result[0]
    finally:
        if timer is not None: GLib.source_remove(timer)
        cancel_pending()
        if registered:
            try: manager.UnregisterAgent(PATH,timeout=10)
            except Exception: pass
        agent.remove_from_connection()
