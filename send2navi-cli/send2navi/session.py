"""One persistent SPK session. All requests run on one worker thread."""
from pathlib import Path
import time
import re
import secrets
import queue
from . import protocol as p
from .features import NAMES, extract
from .transfer import read_remote
from .benchmark import EXPERIMENTAL_BLOCK
from .remote_control import destination_frame, cancel_frame, spl_destination_frame
from .device_control import (notification_frame, remove_notification_frame, handshake_frame)
from .smart_proto import TestMessage, proto_notification
from .notification_history import NotificationHistory, SENT, REMOVED


INFO_TIMEOUT = 300


class Cancelled(Exception):
    pass


class Session:
    def __init__(self, transport, cancel, log, notification_history=None):
        self.transport, self.cancel, self.log = transport, cancel, log
        self.counter = 1
        self.last_info = None
        self.smart_handshake_sent = False
        self.notification_history = notification_history if notification_history is not None else NotificationHistory(log=log)
        self.last_notification = None
        self.last_notification_method = None
        self.notification_uid = secrets.randbelow(0xffffffff)+1

    def check(self):
        if self.cancel.is_set():
            raise Cancelled("Vorgang abgebrochen")

    def connect(self):
        self.transport.open()
        self.check()
        self.transport.send('request_response', p.frame(p.device_info(int(time.time()))))
        reply = self.transport.receive('request_response', 15)
        device = p.info_reply(reply)
        if not device:
            raise ConnectionError('Keine gültige DriveSmart-Antwort')
        try:
            self.log('Funktionen · ' + ', '.join(NAMES.get(i, str(i)) for i in sorted(extract(p.frame(reply)))))
        except ValueError:
            self.log('Funktionsliste nicht lesbar')
        self.cancel.wait(2)
        self.check()
        return ' · '.join(device)

    def close(self):
        self.transport.close()

    def exchange(self, _local_id, kind, body, *, timeout=20):
        # The original reader numbers requests per file. Use a session-wide ID.
        if kind != p.CLOSE:
            self.check()
        self.counter += 1
        rid = self.counter
        info = kind == p.FILE_INFO
        if info:
            path = p.field_value(p.fields(body), 1, 2).decode('utf-8', 'replace')
            self.log(f'Prüfe · {path}')
        started = time.monotonic()
        try:
            self.transport.send('request_response', p.request_frame(rid, kind, body))
            deadline = started + (INFO_TIMEOUT if info else timeout)
            report = 10
            while True:
                now = time.monotonic()
                remaining = deadline - now
                if info and self.cancel.is_set():
                    # The pending reply could arrive after cancellation.
                    self.transport.stop.set()
                    raise Cancelled(f'Prüfung abgebrochen · {path} · Bitte neu verbinden.')
                if remaining <= 0:
                    raise TimeoutError('Zeitüberschreitung')
                if info and now - started >= report:
                    self.log(f'Warte seit {int(now-started)} s auf FileInfo · {path}')
                    report += 10
                try:
                    payload = self.transport.receive('request_response', min(1,remaining) if info else remaining)
                except TimeoutError:
                    # Only poll the receive queue. Never resend the request.
                    if not info or self.transport.stop.is_set():
                        raise
                    continue
                if p.field_value(p.fields(payload), 1, 0) == rid:
                    break
        except OSError as exc:
            self.transport.stop.set()
            if info:
                elapsed = time.monotonic() - started
                message = f'FileInfo · {path} · nach {elapsed:.1f} s · {exc}'
                if isinstance(exc, TimeoutError):
                    raise TimeoutError(message) from exc
                raise ConnectionError(message) from exc
            raise
        items = p.matching_response(payload, rid, kind)
        if kind == p.FILE_INFO:
            self.last_info = p.decode_info(items)
        return items

    def info(self, path):
        start = time.monotonic()
        result = self.exchange(None, p.FILE_INFO, p.blob(1, path.encode()))
        digest, stamp = p.decode_info(result)
        if not re.fullmatch('[a-fA-F0-9]{32}', digest or ''):
            raise ValueError('FileInfo ohne gültige Prüfsumme')
        self.log(f'FileInfo · {path} · {(time.monotonic()-start)*1000:.0f} ms')
        return digest.lower(), stamp

    def file_size(self, path, *, timeout=20):
        """Read the Open response and close immediately, without FileInfo/blocks."""
        start = time.monotonic()
        self.log(f'Größe abfragen · {path}')
        try:
            opened = self.exchange(None, p.OPEN, p.open_read_body(path), timeout=timeout)
        except (p.DeviceError, Cancelled):
            raise
        except Exception as exc:
            self.transport.stop.set()
            raise ConnectionError(f'Öffnen · {path} · {exc}') from exc
        handle = p.field_value(opened, 1, 0)
        if handle is None or not 0 <= handle <= 0xffffffff:
            self.transport.stop.set()
            raise ValueError(f'Öffnen · {path} · Ungültiges Lesehandle')
        try:
            amount = p.field_value(opened, 2, 0)
            offset = p.field_value(opened, 4, 0)
            if amount is None or not 0 <= amount < 1 << 63 or offset not in (0, None):
                raise ValueError(f'Öffnen · {path} · Ungültige Größe oder Startposition')
        finally:
            # CLOSE is allowed even if cancellation was requested during OPEN.
            try:
                closed = self.exchange(None, p.CLOSE, p.vint(1, handle), timeout=timeout)
                if p.field_value(closed, 1, 0) != handle:
                    raise ValueError('Falsches Lesehandle in Close-Antwort')
            except Exception as exc:
                self.transport.stop.set()
                raise ConnectionError(f'Schließen · {path} · {exc}') from exc
        self.log(f'Größe · {path} · {amount:,} Bytes · {(time.monotonic()-start)*1000:.0f} ms')
        return amount

    def navigate(self,lat,lon,name,address=''):
        self.check()
        self.transport.send('notification',destination_frame(lat,lon,name,address))
        self.log('SetDestination gesendet · Wirkung am Navi prüfen (keine Bestätigung erwartet)')

    def navigate_spl(self,lat,lon,name):
        self.check()
        self.transport.send('notification',spl_destination_frame(lat,lon,name))
        self.log('SPL POST /new-route gesendet · SplServerResponse im Mitschnitt prüfen')
        self.log('Ob Ziel übernommen oder Route gestartet wurde, am Navi prüfen.')

    def cancel_navigation(self):
        self.check()
        self.transport.send('notification',cancel_frame())
        self.log('CancelRoute gesendet · Wirkung am Navi prüfen (keine Bestätigung erwartet)')

    def smart_handshake(self):
        self.check()
        self.transport.send('notification',handshake_frame())
        self.smart_handshake_sent=True
        self.log('Smart-Notification-Handshake gesendet · HTTP-Status im Mitschnitt prüfen')

    def smart_notification(self,title,message,category):
        self.check()
        if not self.smart_handshake_sent:
            raise ValueError('Zuerst Smart Notifications initialisieren.')
        uid=self.notification_history.available_uid(self.notification_uid)
        packet=notification_frame(uid,title,message,category)
        self.notification_uid=uid%0xffffffff+1
        self.notification_history.add(uid,category,'spl',title,message)
        self.transport.send('notification',packet)
        self.notification_history.status(uid,SENT)
        self.last_notification=(uid,category)
        self.last_notification_method='spl'
        self.log(f'Smart Notification · UID {uid} · gesendet, Anzeige am Navi prüfen')

    def smart_notification_proto(self,title,message,category,*,timeout=15):
        self.check()
        uid=self.notification_history.available_uid(self.notification_uid)
        test=TestMessage(uid,title,message,category)
        self.notification_uid=uid%0xffffffff+1
        replies=0
        # Subscribe before transmission so immediate device requests are
        # never lost. All sends still execute on the normal Jobs worker.
        with self.transport.watch_notifications() as incoming:
            self.notification_history.add(uid,category,'proto',title,message)
            self.transport.send('notification',test.packet)
            self.notification_history.status(uid,SENT)
            self.last_notification=(uid,category)
            self.last_notification_method='proto'
            self.log(f'Protobuf Smart Notification · UID {uid} · warte bis {timeout:g}s auf Attribute-Anfragen')
            deadline=time.monotonic()+timeout
            while time.monotonic()<deadline:
                self.check()
                if getattr(self.transport,'stop',None) is not None and self.transport.stop.is_set():
                    raise ConnectionError('Bluetooth-Verbindung beendet')
                try:
                    body=incoming.get(timeout=min(.25,max(0,deadline-time.monotonic())))
                except queue.Empty:
                    continue
                for packet,label in test.replies(body):
                    self.check()
                    self.transport.send('notification',packet)
                    replies+=1
                    self.log('Protobuf-Antwort · '+label)
            if replies:
                self.log(f'{replies} passende Attributanfragen beantwortet · Anzeige am Navi prüfen')
            else:
                self.log('Keine passende Attributanfrage vom Navi empfangen · nur lokale Sendebestätigung')
        return replies

    def remove_last_notification(self):
        self.check()
        if self.last_notification is None:
            raise ValueError('In dieser Sitzung wurde noch keine Testmeldung gesendet.')
        self.remove_notifications([self.last_notification[0]])

    def remove_notifications(self, ids):
        self.check()
        # Validate all UIDs before transmitting any command.
        records=self.notification_history.get_many(ids)
        for record in records:
            self.check()
            packet=(proto_notification(record.uid,record.category,event=2) if record.method=='proto'
                    else remove_notification_frame(record.uid,record.category))
            self.transport.send('notification',packet)
            self.notification_history.status(record.uid,REMOVED)
            self.log(f'Testmeldung · UID {record.uid} · Entfernen angefordert (keine Gerätebestätigung)')
        return len(records)

    def forget_notifications(self, ids):
        self.check()
        self.notification_history.forget(ids)
        self.log('Meldungs-IDs nur lokal verworfen · kein Löschbefehl an das Navi gesendet')

    def download(self, path, dest, progress,fast=False, experimental=False, resume_mac=None):
        self.last_info = None
        size, digest = read_remote(path, Path(dest), EXPERIMENTAL_BLOCK if experimental else 10240 if fast else 1024, 8 << 30,
                                   self.exchange, self.log, progress=progress, experimental=experimental,resume_mac=resume_mac)
        return size, digest, self.last_info[1]
