"""Reuse the writer, size probe and checksum verification."""
import hashlib
from pathlib import Path
import tempfile
import time
from . import protocol as p
from .manage import send_stream, read_target

MISSING = ('could not open file for reading','failed to open file for reading',
           'no such file','file not found')

def probe(session, path):
    try:
        return session.file_size(path)
    except p.DeviceError as exc:
        if any(s in str(exc).casefold() for s in MISSING):
            return None
        raise

def backup(session, path, home, progress):
    folder = home/'Sicherungen'
    folder.mkdir(mode=0o700,parents=True,exist_ok=True)
    dest = Path(tempfile.mkdtemp(prefix=time.strftime('%Y%m%d-%H%M%S-'),dir=folder))/path.rsplit('/',1)[1]
    session.download(path,dest,progress)
    return str(dest)

def upload(session, source, path, overwrite, home, progress):
    path = read_target(path)
    source = Path(source)
    if not source.is_file():
        raise ValueError('Lokale Datei nicht gefunden oder keine normale Datei.')
    progress('Prüfe Ziel',0,0)
    exists = probe(session,path)
    if exists is not None and not overwrite:
        return {'collision':True,'path':path,'size':exists}
    # Snapshot prevents source-file modifications during streaming.
    with tempfile.TemporaryFile(dir=home) as staged:
        digest = hashlib.md5()
        stage_file(source,staged,digest)
        length = staged.tell()
        if not 0 < length <= 8 << 30:
            raise ValueError('Dateigröße muss zwischen 1 Byte und 8 GiB liegen.')
        staged.seek(0)
        saved = None
        if exists is not None:
            progress('Sichere vorhandene Datei',0,0)
            saved = backup(session,path,home,lambda n,t:progress('Sichere vorhandene Datei',n,t))
        progress('Übertrage',0,length)
        try:
            send_stream(session,path,staged,length,lambda n,t:progress('Übertrage',n,t))
            progress('Prüfe Größe und MD5',length,length)
            if session.file_size(path)!=length or session.info(path)[0]!=digest.hexdigest():
                raise ValueError('Größe oder MD5 stimmt nicht überein.')
        except Exception as exc:
            note = f' Sicherung: {saved}' if saved else ''
            raise RuntimeError(f'{path}: {exc}. Zustand am Gerät ungeklärt; vor erneutem Senden prüfen.{note}') from exc
    return {'path':path,'size':length,'md5':digest.hexdigest(),'time':int(time.time()),'backup':saved}
    
def stage_file(source, staged, digest):
    with source.open('rb') as src:
        while data := src.read(1<<20):
            staged.write(data)
            if staged.tell()>8<<30:
                raise ValueError('Datei ist zu groß.')
            digest.update(data)

def remove(session,path,home,progress):
    progress('Prüfe Datei',0,0)
    if probe(session,path) is None:
        return {'path':path,'missing':True}
    saved = backup(session,path,home,lambda n,t:progress('Sichere vor Löschen',n,t))
    progress('Lösche und prüfe',0,0)
    try:
        session.exchange(None,p.DELETE,p.blob(1,path.encode()))
        if probe(session,path) is not None:
            raise ValueError('Datei lässt sich weiterhin öffnen.')
    except Exception as exc:
        raise RuntimeError(f'Löschen nicht bestätigt: {exc}. Sicherung: {saved}') from exc
    return {'path':path,'backup':saved}
