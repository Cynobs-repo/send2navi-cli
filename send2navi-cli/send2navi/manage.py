"""Experimental SPK file management. No implicit retries of mutations."""
import re
from . import protocol as p
from .catalog import remote


def target(name):
    if not name.startswith('0:/') or name != remote(name) or any(
            part != part.strip() or part.endswith('.') or any(c in part for c in '*?"<>|')
            for part in name[3:].split('/')):
        raise ValueError('Vollständigen Dateipfad ohne Platzhalter angeben, z. B. 0:/GPX/Test.gpx')
    return name


def read_target(name):
    """Validate a literal remote read path without rewriting volume or directory."""
    if not isinstance(name,str):
        raise ValueError('Gerätepfad muss Text sein.')
    match=re.fullmatch(r'(?:[0-9]+:)?/(.+)', name)
    if (match is None or len(name.encode('utf-8'))>1024
            or any(ord(c)<32 or ord(c)==127 or c in '\x5c*?"<>|' for c in name)
            or any(part in ('','.','..') for part in match.group(1).split('/'))):
        raise ValueError('Vollständigen Dateipfad angeben, z. B. 0:/GPX/Test.gpx, 2:/var/garmin/datei oder /etc/fstab.')
    return name


def send_stream(session, path, stream, length, progress, check_size=False):
    exchange = session.exchange
    opened = exchange(None,p.OPEN,p.open_write_body(path,length))
    h = p.field_value(opened,1,0)
    if h is None or h > 0xffffffff:
        session.transport.stop.set()
        raise ValueError('Ungültiges Schreibhandle')
    try:
        if check_size and p.field_value(opened,2,0) != length:
            raise ValueError("GPX-Größe nicht bestätigt.")
        if p.field_value(opened,4,0) not in (0,None):
            raise ValueError('Unerwartete Startposition')
        pos = 0
        while pos < length:
            data = stream.read(min(1024,length-pos))
            if not data:
                raise ValueError('Quelldatei wurde gekürzt')
            ack = exchange(None,p.BLOCK,p.write_block_body(h,pos,data))
            if tuple(p.field_value(ack,i,0) for i in (1,2,4)) != (h,pos,len(data)):
                raise ValueError(f'Block ab Byte {pos} nicht bestätigt. Antwortfelder {[(n,v if w==0 else len(v)) for n,w,v in ack]}')
            pos += len(data)
            progress(pos,length)
    finally:
        if not session.transport.stop.is_set():
            try:
                reply = exchange(None,p.CLOSE,p.vint(1,h))
                if p.field_value(reply,1,0) != h:
                    raise ValueError('Schreibhandle nicht bestätigt')
            except Exception:
                session.transport.stop.set()
                raise


