"""Local IDs of notifications created by send2Navi, isolated per device.

Only protocol metadata persists; user-provided title and message stay in RAM.
An unacknowledged removal remains in the list and may be retried.
"""
from dataclasses import dataclass, replace
import json
import os
from pathlib import Path
import tempfile
import threading
import time

from .device_control import CATEGORIES

ATTEMPT = 'Sendeversuch'
SENT = 'Gesendet'
REMOVED = 'Entfernen angefordert'


@dataclass(frozen=True)
class Entry:
    uid: int
    category: int
    method: str
    created: int
    status: str
    title: str = ''
    preview: str = ''


class NotificationHistory:
    def __init__(self, path=None, log=lambda _: None):
        self.path = Path(path) if path is not None else None
        self.log = log
        self.lock = threading.RLock()
        self.entries = {}
        if self.path is not None:
            try:
                raw = json.loads(self.path.read_text(encoding='utf-8'))
                if raw['version'] != 1 or not isinstance(raw['entries'], list):
                    raise ValueError('Unbekanntes Format')
                loaded = {}
                for row in raw['entries']:
                    item = Entry(*(row[key] for key in ('uid','category','method','created','status')))
                    if (type(item.uid) is not int or not 1 <= item.uid <= 0xffffffff
                            or type(item.category) is not int or item.category not in CATEGORIES.values()
                            or item.method not in ('proto','spl')
                            or type(item.created) is not int or not 0 <= item.created <= 253402300799
                            or item.status not in (ATTEMPT,SENT,REMOVED)
                            or item.uid in loaded):
                        raise ValueError('Ungültiger Eintrag')
                    loaded[item.uid] = item
                self.entries = loaded
            except FileNotFoundError:
                pass
            except (OSError, ValueError, TypeError, KeyError) as exc:
                self.log(f'Meldungsliste nicht lesbar · {exc} · nur RAM, Originaldatei bleibt unverändert')
                self.path = None

    def snapshot(self):
        with self.lock:
            return tuple(self.entries.values())

    def available_uid(self, candidate):
        with self.lock:
            for _ in range(len(self.entries)+1):
                if candidate not in self.entries:
                    return candidate
                candidate = candidate % 0xffffffff + 1
        raise RuntimeError('Keine freie Meldungs-ID')

    def get_many(self, ids):
        with self.lock:
            try:
                return tuple(self.entries[uid] for uid in dict.fromkeys(ids))
            except KeyError:
                raise ValueError('Unbekannte eigene Meldungs-ID. Kein Befehl gesendet.') from None

    def add(self, uid, category, method, title, message):
        with self.lock:
            if uid in self.entries:
                raise ValueError('Meldungs-ID bereits vergeben')
            preview = ' '.join(message.split())
            self.entries[uid] = Entry(uid,category,method,int(time.time()),ATTEMPT,title,
                                      preview[:100]+('…' if len(preview)>100 else ''))
            self._save()

    def status(self, uid, status):
        with self.lock:
            self.entries[uid] = replace(self.entries[uid],status=status)
            self._save()

    def forget(self, ids):
        with self.lock:
            for item in self.get_many(ids):
                del self.entries[item.uid]
            self._save()

    def _save(self):
        if self.path is None:
            return
        temp = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            data = {'version':1,'entries':[
                {key:getattr(e,key) for key in ('uid','category','method','created','status')}
                for e in self.entries.values()]}
            with tempfile.NamedTemporaryFile(mode='w',encoding='utf-8',dir=self.path.parent,
                                             prefix='.sent-notifications-',delete=False) as out:
                temp = Path(out.name)
                json.dump(data,out,ensure_ascii=False,indent=2)
                out.flush()
                os.fsync(out.fileno())
            os.replace(temp,self.path)
        except OSError as exc:
            self.log(f'Meldungsliste nicht gespeichert · {exc} · aktuelle IDs im RAM')
        finally:
            if temp is not None:
                try:
                    temp.unlink(missing_ok=True)
                except OSError:
                    pass
