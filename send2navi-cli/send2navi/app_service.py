"""One persistent SPK session; GUI and CLI use the same local daemon."""
import copy
import fcntl
import json
import logging
import os
from pathlib import Path
import queue
import re
import signal
import socketserver
import tempfile
import threading
import time
import uuid
from . import i18n, folders
from .navigation import send_navigation
from .bluetooth import BluetoothTransport
from .devices import BlueZDevices
from .session import Session
from .notification_history import NotificationHistory, SENT, REMOVED
from .smart_proto import TestMessage, proto_notification
from .transfer import read_remote
from .app_model import (AUTO, DEFAULTS, MAC, VERSION, XML_PATH, MAX_XML,
    data_home, load_json, save_json, profile_defaults, parse_xml, xml_inventory, merged_rules,
    folder_path, extensions, filename, file_target, infer_folder)
from .app_transfer import upload, remove, probe
from .manage import read_target

class Service:
    def __init__(self,home,*,transport_factory=BluetoothTransport,session_factory=Session,radio_factory=BlueZDevices):
        self.home=Path(home)
        self.home.mkdir(mode=0o700,parents=True,exist_ok=True)
        self.lock=threading.RLock()
        self.stop=threading.Event()
        self.wake=threading.Event()
        self.commands=queue.Queue()
        self.transport_factory=transport_factory
        self.session_factory=session_factory
        self.radio_factory=radio_factory
        self.cfg=load_json(self.home/'settings.json',DEFAULTS)
        i18n.select(self.cfg['language'])
        self.started = None
        self.profile=None
        self.profile_mac=None
        self.xml=[]
        self.inventory=[]
        self.xml_ok=False
        self.device=None
        self.session=None
        self.connecting=None
        self.cancel=threading.Event()
        self.state='offline'
        self.detail='Kein Garmin ausgewählt'
        self.label=''
        self.generation=0
        self.jobs={}
        self.active=None
        self.progress={'phase':'','done':0,'total':0}
        self.logs=[]
        self.last_error=''
        self.notified=False
        self.thread=threading.Thread(target=self.loop,name='Garmin-SPK',daemon=True)

    def log(self, msg):
        msg=str(msg)
        logging.info('%s',msg)
        with self.lock:
            self.logs=(self.logs+[time.strftime('%H:%M:%S')+' '+msg])[-100:]

    def set_state(self,state,detail):
        with self.lock:
            self.state,self.detail=state,detail

    def meter(self,phase,done,total):
        with self.lock:
            now = time.monotonic()
            if not done or phase != self.progress['phase'] or self.started is None:
                self.started = now
                self.start_bytes = done
            speed = eta = None
            if phase in ('Übertrage','Sende Route','Sichere vorhandene Datei','Sichere vor Löschen','Lade GarminDevice.xml') and total and done and now-self.started >= .15:
                speed = (done-self.start_bytes)/(now-self.started)
                eta = max(0,total-done)/speed if speed > 0 else None
                if speed <= 0: speed = None
            self.progress=dict(phase=phase,done=done,total=total,speed=speed,eta=eta)

    def profile_home(self):
        return self.home/'devices'/self.profile_mac.replace(':','-')

    def save_profile(self):
        save_json(self.profile_home()/'profile.json',self.profile)

    def load_profile(self,mac):
        with self.lock:
            self.profile_mac=mac
            self.profile_home().mkdir(parents=True,mode=0o700,exist_ok=True)
            self.profile=load_json(self.profile_home()/'profile.json',profile_defaults())
            # Linux paths can be case-sensitive; migrate the old folded keys.
            self.profile['uploads']={r['path']:r for r in self.profile['uploads'].values()}
            self.xml=[]
            self.inventory=[]
            self.xml_ok=False
            try:
                self.xml=folders.annotate(parse_xml(self.profile_home()/'GarminDevice.xml'),self.profile)
                self.inventory=xml_inventory(self.profile_home()/'GarminDevice.xml')
                self.xml_ok=True
            except FileNotFoundError:
                pass
            except Exception as exc:
                self.log(f'XML-Cache nicht verwendbar: {exc}')

    def rules(self):
        return merged_rules(self.xml,self.profile) if self.profile else []

    def status(self):
        with self.lock:
            return dict(version=VERSION,last_error=self.last_error,state=self.state,detail=self.detail,label=self.label,
                online=self.state=='online' and self.session is not None and not self.session.transport.stop.is_set(),
                generation=self.generation,profile_mac=self.profile_mac,
                config=copy.deepcopy(self.cfg),xml_ready=self.xml_ok,
                checked=self.profile.get("checked") if self.profile else None,
                rules=copy.deepcopy(self.rules()),inventory=self.inventory.copy(),uploads=copy.deepcopy(list(self.profile['uploads'].values())) if self.profile else [],
                active=self.active,progress=self.progress.copy(),logs=self.logs[-40:])

    def config(self, changes):
        if not isinstance(changes,dict) or not set(changes)<= {'notifications','duration','notify_upload','autosend','auto_folder','batch','checks','theme','language'}:
            raise ValueError('Unbekannte Einstellung')
        for k,v in changes.items():
            if k in ('notifications','notify_upload','autosend','batch') and type(v) is not bool:
                raise ValueError('Boolean erwartet')
            if k=='checks' and v not in ('manual','first','tab'):
                raise ValueError('Invalid check mode')
            if k=='language' and v!='auto' and v not in i18n.CATALOGS:
                raise ValueError('Invalid language')
            if k=='theme' and (not isinstance(v,str) or not 1<=len(v)<=80):
                raise ValueError('Invalid theme')
            if k=='duration' and (type(v) is not int or not 1<=v<=60):
                raise ValueError('Anzeigedauer: 1–60 Sekunden')
            if k=='auto_folder' and v!=AUTO:
                v=folder_path(v)
                if v.casefold() not in {r['path'].casefold() for r in self.rules()}:
                    raise ValueError('Zielordner nicht in den Vorlagen')
                changes[k]=v
        new={**self.cfg,**changes}
        # Mutually exclusive modes; explicit batch beats autosend only if selected.
        if changes.get('batch'):
            new['autosend']=False
        if changes.get('autosend'):
            new['batch']=False
        if new['batch'] and new['autosend']:
            raise ValueError('Batch und Autosend schließen sich aus.')
        save_json(self.home/'settings.json',new)
        self.cfg=new
        i18n.select(new['language'])
        return copy.deepcopy(new)

    def select_device(self,d):
        if self.active or self.state in ('initializing',):
            raise RuntimeError('Bitte laufenden Vorgang abwarten.')
        mac=str(d['mac']).upper()
        adapter=str(d['adapter']).upper()
        if not MAC.fullmatch(mac) or not MAC.fullmatch(adapter):
            raise ValueError('Ungültige Bluetooth-Adresse')
        d={'mac':mac,'adapter':adapter,'name':str(d.get('name','Garmin'))[:100]}
        if d==self.cfg['device']:
            self.wake.set()
            return d
        new={**self.cfg,'device':d}
        if not self.cfg['device'] or self.cfg['device']['mac']!=mac:
            new.update(ever_connected=False,auto_folder=AUTO,autosend=False)
            self.load_profile(mac)
        save_json(self.home/'settings.json',new)
        self.cfg=new
        self.state='offline'
        self.detail='Gerät wird gesucht …'
        if self.connecting:
            self.connecting.stop.set()
        if self.session:
            self.session.transport.stop.set()
        self.wake.set()
        return d

    def rule_change(self,op,req):
        if self.active or self.state=='initializing':
            raise RuntimeError('Bitte laufenden Vorgang abwarten.')
        if not self.profile:
            raise ValueError('Zuerst ein Garmin auswählen.')
        path=folder_path(req['path'])
        key=path.casefold()
        profile=copy.deepcopy(self.profile)
        profile['custom']=[r for r in profile['custom'] if r['path'].casefold()!=key]
        profile['hidden']=[r for r in profile['hidden'] if r!=key]
        if op=='rule_add':
            profile['custom'].append({'path':path,'extensions':extensions(req.get('extensions',''))})
        elif op=='rule_remove':
            profile['hidden'].append(key)
        elif op=='rule_reset':
            profile['custom']=[]
            profile['hidden']=[]
        save_json(self.profile_home()/'profile.json',profile)
        self.profile=profile
        if self.cfg['auto_folder']!=AUTO and self.cfg['auto_folder'].casefold() not in {r['path'].casefold() for r in self.rules()}:
            self.config({'auto_folder':AUTO,'autosend':False})
        return self.rules()

    def dispatch(self, req):
        op=req.get('op')
        with self.lock:
            if op=='status':
                return self.status()
            if op=='configure':
                return self.config(req['changes'])
            if op=='device':
                return self.select_device(req['device'])
            if op=='hide_folders':
                if self.active or self.state=='initializing' or not self.profile or req['mac']!=self.profile_mac:
                    raise RuntimeError('Bitte laufenden Vorgang abwarten.')
                paths=set(req['paths'])
                if not paths <= {r['path'] for r in self.xml}:
                    raise ValueError('Zielordner nicht in den Vorlagen')
                profile=copy.deepcopy(self.profile)
                profile['hidden']=sorted(set(profile['hidden']) | {v.casefold() for v in paths})
                save_json(self.profile_home()/'profile.json',profile)
                self.profile=profile
                if self.cfg['auto_folder'] in paths:
                    self.config({'auto_folder':AUTO,'autosend':False})
                return self.rules()
            if op in ('rule_add','rule_remove','rule_reset'):
                return self.rule_change(op,req)
            if op=='job':
                if req['id'] not in self.jobs:
                    raise ValueError('Job unbekannt (Dienst neu gestartet?)')
                return copy.deepcopy(self.jobs[req['id']])
            if op=='stop':
                if self.active or self.state=='initializing':
                    raise RuntimeError('Bitte laufenden Vorgang abwarten.')
                self.stop.set()
                if self.connecting:
                    self.connecting.stop.set()
                if self.session:
                    self.session.transport.stop.set()
                self.wake.set()
                return True
            if op not in ('get','test','md5','put','send','refresh','delete','xml','notify','point','route'):
                raise ValueError('Unbekannter Befehl')
            if not self.status()['online']:
                raise RuntimeError('Keine aktive SPK-Verbindung zum Garmin.')
            if self.active:
                raise RuntimeError('Ein anderer Vorgang läuft bereits.')
            # The GUI snapshots the selected device to prevent wrong-target sends
            # after a device switch between collision dialog and retry.
            if req.get('mac') and req['mac']!=self.profile_mac:
                raise RuntimeError('Garmin wurde gewechselt; Vorgang abgebrochen.')
            if op=='put':
                req={**req,'path':read_target(req['path'])}
                if not Path(req['source']).is_absolute():
                    raise ValueError('Absoluter lokaler Dateipfad erforderlich.')
            if op=='send':
                name=req.get('name') or Path(req['source']).name
                dest=req.get('folder',AUTO)
                if isinstance(dest,str) and re.match(r'^(?:[0-9]+:)?/',dest):
                    # An explicitly supplied full directory is literal; no template required.
                    if not isinstance(name,str) or '/' in name or not name:
                        raise ValueError('Dateiname ohne Verzeichnis erforderlich.')
                    path=read_target(dest.rstrip('/')+'/'+name)
                else:
                    name=filename(name)
                    if dest==AUTO:
                        dest=infer_folder(name,self.rules())
                        if not dest:
                            raise ValueError('Kein eindeutiger Zielordner für diese Endung. Vorlage wählen oder ergänzen.')
                    dest=folder_path(dest)
                    known=next((r['path'] for r in self.rules() if r['path'].casefold()==dest.casefold()),None)
                    if not known:
                        raise ValueError('Zielordner zuerst in den Vorlagen hinzufügen oder vollständigen Pfad angeben.')
                    path=file_target(known,name)
                req={**req,'path':path}
                if not Path(req['source']).is_absolute():
                    raise ValueError('Absoluter lokaler Dateipfad erforderlich.')
            if op=='delete':
                paths=req.get('paths',[])
                if not paths or any(p not in self.profile['uploads'] for p in paths):
                    raise ValueError('Nur Einträge der eigenen Upload-Liste können gelöscht werden.')
            jid=uuid.uuid4().hex
            if len(self.jobs)>=128:
                self.jobs.pop(next(iter(self.jobs)))
            self.jobs[jid]={'state':'pending'}
            self.active=jid
            self.meter('Warte …',0,0)
            self.commands.put((jid,req))
            self.wake.set()
            return {'id':jid}

    def sync_xml(self):
        home=self.profile_home()
        home.mkdir(parents=True,mode=0o700,exist_ok=True)
        self.meter('Lade GarminDevice.xml',0,0)
        with tempfile.TemporaryDirectory(dir=home) as tmp:
            dest=Path(tmp)/'GarminDevice.xml'
            read_remote(XML_PATH,dest,1024,MAX_XML,self.session.exchange,self.log,
                        progress=lambda n,t:self.meter('Lade GarminDevice.xml',n,t))
            candidates=parse_xml(dest)
            children=folders.child_paths(dest,self.profile['uploads'].values())
            verified, absent=[], []
            for i, row in enumerate(candidates):
                path=row['path']
                self.meter('Prüfe Ordner', i, len(candidates))
                result=folders.check(self.session,path,children,self.log)
                if result=='confirmed':
                    verified.append(path)
                elif result=='missing':
                    absent.append(path)
            inventory=xml_inventory(dest)
            os.replace(dest,home/'GarminDevice.xml')
            save_json(home/'device_folders.json',{'paths':inventory})
        with self.lock:
            self.profile.update(verified=verified,missing_folders=absent)
            rules=folders.annotate(candidates,self.profile)
            self.save_profile()
            self.xml=rules
            self.inventory=inventory
            self.xml_ok=True
            auto_folder=self.cfg['auto_folder']
            if auto_folder!=AUTO and auto_folder.casefold() not in {r['path'].casefold() for r in self.rules()}:
                self.config({'autosend':False,'auto_folder':AUTO})
        self.log(f'GarminDevice.xml gelesen: {len(rules)} mögliche Upload-Ordner')
        return {'folders':len(rules)}

    def timed_notification(self,title,message):
        """One UID, attribute replies, exact matching remove.
        Count display interval from the first notification attribute reply;
        the display itself cannot be observed by SPK.
        """
        with self.lock:
            enabled=self.cfg['notifications']
            duration=self.cfg['duration']
        if not enabled:
            return {'disabled':True}
        session=self.session
        history=session.notification_history
        uid=history.available_uid(session.notification_uid)
        session.notification_uid=uid%0xffffffff+1
        msg=TestMessage(uid,title,message,0)
        history.add(uid,0,'proto',title,message)
        shown=None
        try:
            with session.transport.watch_notifications() as incoming:
                session.transport.send('notification',msg.packet)
                history.status(uid,SENT)
                start=time.monotonic()
                # Allow up to 10 seconds for device attribute requests;
                # if none arrive, still remove the UID instead of leaving it.
                while not self.stop.is_set():
                    session.transport._check()
                    now=time.monotonic()
                    deadline=(shown+duration if shown is not None else start+max(10,duration))
                    if now>=deadline:
                        break
                    try:
                        body=incoming.get(timeout=min(.2,deadline-now))
                    except queue.Empty:
                        continue
                    for frame,label in msg.replies(body):
                        session.transport.send('notification',frame)
                        if label.startswith('Meldungsattribute') and shown is None:
                            shown=time.monotonic()
        finally:
            # Even an interrupted test attempts removal of its exact UID.
            if not session.transport.stop.is_set():
                session.remove_notifications([uid])
                history.forget([uid])
        self.log('Meldung: Entfernen angefordert; Anzeige nicht beobachtbar')
        return {'attributes':shown is not None,'duration':duration}

    def cleanup_notifications(self):
        history=self.session.notification_history
        pending=[entry.uid for entry in history.snapshot() if entry.status!=REMOVED]
        if pending:
            self.session.remove_notifications(pending)
        stale=[entry.uid for entry in history.snapshot()]
        if stale:
            history.forget(stale)

    def connect(self, device):
        mac=device['mac']
        with self.lock:
            if self.stop.is_set() or self.cfg['device']!=device:
                return
            if self.profile_mac!=mac:
                self.load_profile(mac)
            self.set_state('connecting','Suche '+device['name']+' …')
        radio=self.radio_factory()
        adapter=next((a for a in radio.adapters() if a.powered and a.address.upper()==device['adapter']),None)
        if not adapter:
            raise RuntimeError('Gespeicherter Bluetooth-Adapter nicht verfügbar / ausgeschaltet.')
        transport=self.transport_factory(mac,adapter=(adapter.path,adapter.address),
                                         connect_timeout=35,retry_delay=3,log=self.log)
        history=NotificationHistory(self.profile_home()/'sent_notifications.json',self.log)
        s=self.session_factory(transport,self.cancel,self.log,history)
        with self.lock:
            if self.stop.is_set() or self.cfg['device']!=device:
                return
            self.connecting=transport
        try:
            label=s.connect()
            with self.lock:
                if self.stop.is_set() or self.cfg['device']!=device:
                    raise ConnectionError('Geräteauswahl geändert')
                self.session=s
                self.connecting=None
                self.device=device
                self.label=label
                self.generation+=1
                new={**self.cfg,'ever_connected':True}
                save_json(self.home/'settings.json',new)
                self.cfg=new
                self.set_state('initializing','Verbunden · Initialisierung')
            self.notified=False
            try:
                self.cleanup_notifications()
            except Exception as exc:
                self.log(f'Alte eigene Meldung nicht entfernbar: {exc}')
            self.initialize()
        except BaseException:
            s.close()
            with self.lock:
                self.connecting=None
                if self.session is s:
                    self.session=None
            raise

    def initialize(self):
        self.set_state('initializing','Verbunden · Initialisierung')
        if self.session.transport.stop.is_set():
            raise ConnectionError(str(getattr(self.session.transport,'error',None) or 'Verbindung beendet'))
        self.meter('',0,0)
        self.set_state('online','Verbunden')

    def resumable_get(self, req, path, dest):
        retries=req.get('retries',32)
        if type(retries) is not int or not 0 <= retries <= 100:
            raise ValueError('Wiederholungen müssen zwischen 0 und 100 liegen.')
        partial=dest.with_name(dest.name+'.part')
        meta=partial.with_name(partial.name+'.json')
        if not req.get('resume',False) and any(p.exists() or p.is_symlink() for p in (partial,meta)):
            raise ValueError('Teil-Datei vorhanden. --resume nutzen oder neues Ziel wählen.')
        if partial.is_symlink() or meta.is_symlink():
            raise ValueError('Symbolische Links sind für Teil-Dateien nicht erlaubt.')
        if partial.exists() and not meta.exists():
            raise ValueError('Teil-Datei stammt aus einer älteren Version ohne Metadaten. Neues Ziel wählen.')
        device=copy.deepcopy(self.cfg['device'])
        last_pos=partial.stat().st_size if partial.exists() else 0
        stalled=0
        for attempt in range(retries+1):
            if self.stop.is_set() or self.cancel.is_set():
                raise RuntimeError('Download abgebrochen')
            if self.cfg['device']!=device:
                raise RuntimeError('Geräteauswahl geändert')
            try:
                if self.session is None or self.session.transport.stop.is_set():
                    self.disconnect()
                    self.meter(f'Wiederverbinden ({attempt}/{retries})',last_pos,0)
                    if self.stop.wait(2):
                        raise RuntimeError('Dienst beendet')
                    self.connect(device)
                    if self.session is None:
                        raise ConnectionError('Keine Verbindung')
                size,digest,_=self.session.download(path,dest,lambda n,t:self.meter('Übertrage',n,t),
                    fast=req.get('fast',False),resume_mac=device['mac'])
                return {'path':path,'size':size,'md5':digest,'local':str(dest),'reconnects':attempt}
            except (ConnectionError,TimeoutError) as exc:
                pos=partial.stat().st_size if partial.exists() else 0
                stalled=stalled+1 if pos<=last_pos else 0
                last_pos=pos
                self.last_error=f'{type(exc).__name__}: {exc}'
                self.log(f'Download unterbrochen bei Byte {pos:,} · {self.last_error}')
                if self.session is not None and not self.session.transport.stop.is_set():
                    # Retry only on a definite transport failure.
                    raise
                if attempt>=retries or stalled>=3 or self.stop.is_set():
                    raise
                self.meter(f'Wiederverbinden ({attempt+1}/{retries})',pos,0)
        raise RuntimeError('Download nicht abgeschlossen')

    def run_job(self,jid,req):
        op=req['op']
        try:
            if op!='get' and (self.session is None or self.session.transport.stop.is_set()):
                raise RuntimeError('Verbindung vor dem Vorgang verloren.')
            if op in ('get','md5','test'):
                path=read_target(req['path'])
                result={'path':path}
                if op=='test':
                    result['size']=self.session.file_size(path)
                elif op=='md5':
                    result['md5']=self.session.info(path)[0]
                else:
                    dest=Path(req['dest'])
                    if not dest.is_absolute() or dest.exists() or dest.is_symlink():
                        raise ValueError('Lokales Ziel muss ein neuer absoluter Dateipfad sein.')
                    result=self.resumable_get(req,path,dest)
            elif op in ('send','put'):
                result=upload(self.session,req['source'],req['path'],req.get('overwrite') is True,
                              self.profile_home(),self.meter)
                if not result.get('collision'):
                    with self.lock:
                        self.profile['uploads'][result['path']]=result
                        for row in self.xml:
                            if row['path']==req['path'].rsplit('/',1)[0] and row['path'] not in self.profile['verified']:
                                self.profile['verified'].append(row['path'])
                                row['source']='XML'
                        self.save_profile()
                    if self.cfg['notify_upload']:
                        try:
                            self.timed_notification('send2Navi',req['path'].rsplit('/',1)[1]+i18n.tr(' übertragen'))
                        except Exception as exc:
                            self.log(f'Upload bestätigt, Meldung fehlgeschlagen: {exc}')
            elif op in ('point','route'):
                result=send_navigation(self.session,req,self.meter)
            elif op=='refresh':
                missing=[]
                errors=[]
                rows=list(self.profile['uploads'].values())
                for i,row in enumerate(rows):
                    self.meter('Prüfe '+row['path'],i,len(rows))
                    try:
                        n=probe(self.session,row['path'])
                        with self.lock:
                            if n is None:
                                self.profile['uploads'].pop(row['path'],None)
                                missing.append(row['path'])
                            else:
                                row['device_size']=n
                                row['checked']=int(time.time())
                            self.save_profile()
                    except Exception as exc:
                        errors.append(row['path']+': '+str(exc))
                        if self.session.transport.stop.is_set():
                            break
                if not errors:
                    with self.lock:
                        self.profile['checked']=int(time.time())
                        self.save_profile()
                result={'missing':missing,'errors':errors}
            elif op=='delete':
                results=[]
                for path in req['paths']:
                    row=self.profile['uploads'][path]
                    path=read_target(row['path'])
                    results.append(remove(self.session,path,self.profile_home(),self.meter))
                    with self.lock:
                        self.profile['uploads'].pop(path,None)
                        self.save_profile()
                result={'deleted':results}
            elif op=='xml':
                result=self.sync_xml()
                self.set_state('online','Verbunden')
                if not self.notified:
                    self.notified=True
                    try:
                        self.timed_notification('send2Navi',i18n.tr('Verbindung steht'))
                    except Exception as exc:
                        self.log(f'Verbindungsmeldung: {exc}')
            else:
                result=self.timed_notification(req.get('title','send2Navi'),req.get('message','Testmeldung'))
            state={'state':'done','result':result}
        except Exception as exc:
            self.log(str(exc))
            self.last_error=f"{op} · {self.progress['done']}/{self.progress['total']} · {type(exc).__name__}: {exc}"
            state={'state':'error','error':self.last_error}
        with self.lock:
            self.jobs[jid]=state
            self.active=None
            self.meter('',0,0)

    def disconnect(self):
        with self.lock:
            session=self.session
            self.session=None
            self.label=''
            self.state='offline'
        if session:
            session.close()

    def loop(self):
        delay=0
        retry=0
        last_device=None
        while not self.stop.is_set():
            with self.lock:
                d=self.cfg['device']
                s=self.session
            if d!=last_device:
                delay=0
                retry=0
                last_device=d
            if s and (s.transport.stop.is_set() or self.device!=d):
                reason=getattr(s.transport,'error',None)
                if reason is not None:
                    self.last_error=f'{type(reason).__name__}: {reason}'
                    self.log(self.last_error)
                self.meter('',0,0)
                self.set_state('offline','Verbindung getrennt')
                self.disconnect()
                retry=time.monotonic()+2
                s=None
            # Resolve accepted jobs even if connection dropped before execution.
            try:
                jid,req=self.commands.get_nowait()
            except queue.Empty:
                pass
            else:
                self.run_job(jid,req)
                continue
            if not d:
                self.set_state('offline','Kein Garmin ausgewählt')
            elif s is None and time.monotonic()>=retry:
                try:
                    self.connect(d)
                    delay=0
                except Exception as exc:
                    self.log(f'Verbindungsversuch: {exc}')
                    self.set_state('offline','Nicht verbunden · '+str(exc))
                    delay=min(30,max(5,delay*2))
                    retry=time.monotonic()+delay
            self.wake.wait(.3)
            self.wake.clear()
        self.disconnect()

class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        self.request.settimeout(4)
        try:
            raw=self.rfile.readline(512*1024)
            if not raw or len(raw)>=512*1024:
                raise ValueError('Ungültige Anfrage')
            result=self.server.service.dispatch(json.loads(raw))
            reply={'ok':True,'result':result}
        except Exception as exc:
            reply={'ok':False,'error':str(exc)}
        try:
            self.wfile.write(json.dumps(reply,ensure_ascii=False).encode()+b'\n')
        except OSError:
            pass

class Server(socketserver.ThreadingUnixStreamServer):
    daemon_threads=True

def run(home=None):
    home=Path(home or data_home())
    os.umask(0o077)
    home.mkdir(mode=0o700,parents=True,exist_ok=True)
    with (home/'daemon.lock').open('a+b') as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            return
        socket_path=home/'control.sock'
        socket_path.unlink(missing_ok=True)
        service=Service(home)
        server=Server(str(socket_path),Handler)
        server.service=service
        os.chmod(socket_path,0o600)
        server.timeout=.4
        def shutdown(*_):
            service.stop.set()
            if service.connecting:
                service.connecting.stop.set()
            if service.session:
                service.session.transport.stop.set()
            service.wake.set()
        signal.signal(signal.SIGTERM,shutdown)
        signal.signal(signal.SIGINT,shutdown)
        service.thread.start()
        try:
            while not service.stop.is_set():
                server.handle_request()
        finally:
            shutdown()
            service.thread.join(timeout=100)
            server.server_close()
            socket_path.unlink(missing_ok=True)
