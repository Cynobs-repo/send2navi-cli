"""Garmin notification messages."""
from datetime import datetime
from urllib.parse import quote
from . import protocol as p

SPL = 124
CATEGORIES = {'Allgemein':0, 'Nachricht':4, 'Erinnerung / Kalender':5, 'E-Mail':6}
APP_ID = 'org.send2navi.desktop'
APP_NAME = 'send2Navi'

def spl_frame(path,body):
    if path not in ('/smart-notification-handshake','/smart-notification-data'):
        raise ValueError('Unbekannter SPL-Befehl')
    http=(f'POST {path} HTTP/1.1\r\nHost: gps-device\r\n'
          f'content-length: {len(body)}\r\n\r\n').encode('ascii')+body
    return p.frame(p.blob(SPL,p.blob(1,http)))

def handshake_frame():
    return spl_frame('/smart-notification-handshake',b'')

def _fields_frame(fields):
    # The SPL serializer emits one URI-encoded key/value pair per CRLF,
    # without a trailing separator (unlike /new-route).
    body='\r\n'.join(f'{key}={quote(str(value),safe="")}' for key,value in fields).encode('ascii')
    return spl_frame('/smart-notification-data',body)

def _identity(uid,category):
    if type(uid) is not int or not 1<=uid<=0xffffffff:
        raise ValueError('Ungültige Meldungs-ID')
    if type(category) is not int or category not in CATEGORIES.values():
        raise ValueError('Unbekannte Meldungskategorie')

def validate_text(title,message):
    title=title.strip()
    message=message.strip()
    if not title or not message:
        raise ValueError('Titel und Nachricht sind erforderlich.')
    if len(title.encode('utf-8'))>128 or len(message.encode('utf-8'))>768:
        raise ValueError('Titel (128 UTF-8-Bytes) oder Nachricht (768 UTF-8-Bytes) zu lang.')
    if any(ord(c)<32 and c!='\n' for c in title+message) or '\n' in title:
        raise ValueError('Ungültige Steuerzeichen im Text.')
    return title,message

def notification_frame(uid,title,message,category=0,timestamp=None):
    _identity(uid,category)
    title,message=validate_text(title,message)
    timestamp=datetime.now().strftime('%Y%m%dT%H%M%S') if timestamp is None else timestamp
    if not isinstance(timestamp,str) or len(timestamp)!=15 or timestamp[8]!='T' or not (timestamp[:8]+timestamp[9:]).isascii() or not (timestamp[:8]+timestamp[9:]).isdigit():
        raise ValueError('Ungültiger Zeitstempel')
    return _fields_frame([('uid',uid),('title',title),('message',message),
                          ('category',category),('app-id',APP_ID),
                          ('app-display-name',APP_NAME),('timestamp',timestamp),
                          ('event-id',0),('event-flags',0)])

def remove_notification_frame(uid,category=0):
    _identity(uid,category)
    return _fields_frame([('uid',uid),('category',category),('event-id',2),('event-flags',0)])

