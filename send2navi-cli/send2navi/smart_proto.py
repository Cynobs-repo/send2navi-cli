"""Experimental native protobuf smart notification exchange.

The message tags, attribute IDs and field shapes were identified in the
Garmin Drive app serializers. Direction matters: app Notification field 120
is SplServerResponse, device Notification field 120 is SmartNotification.
No phone data is used; only the explicitly entered test notification is served.
"""
from datetime import datetime
from . import protocol as p
from .device_control import APP_ID, APP_NAME, CATEGORIES, validate_text

NOTIFICATION = 120
NOTIFICATION_ATTR_RESPONSE = 121
APP_ATTR_RESPONSE = 122
NOTIFICATION_ATTR_REQUEST = 116
APP_ATTR_REQUEST = 117
ATTRIBUTE_NAMES = {0:'App-ID',1:'Titel',2:'Untertitel',3:'Nachricht',4:'Nachrichtengröße',
                   5:'Datum',6:'Positive Aktion',7:'Negative Aktion'}

def proto_notification(uid,category,event=0):
    if type(uid) is not int or not 1<=uid<=0xffffffff:
        raise ValueError('Ungültige Meldungs-ID')
    if type(category) is not int or category not in CATEGORIES.values() or event not in (0,2):
        raise ValueError('Ungültige Meldungskategorie oder Ereignis')
    # Event ID, flags, category ID, category count, notification UID.
    # Explicit default-valued fields match the originating app.
    return p.frame(p.blob(NOTIFICATION,p.vint(1,event)+p.vint(2,0)+p.vint(3,category)
                          +p.vint(4,1 if event==0 else 0)+p.vint(5,uid)))

def attribute_pair(kind,value):
    return p.blob(2,p.vint(1,kind)+p.blob(2,value))

class TestMessage:
    def __init__(self,uid,title,text,category,timestamp=None):
        self.uid=uid
        self.title,self.text=validate_text(title,text)
        self.category=category
        self.timestamp=timestamp or datetime.now().strftime('%Y%m%dT%H%M%S')
        # Validate before sending.
        self.packet=proto_notification(uid,category)

    def notification_attributes(self,body):
        fields=list(p.fields(body))
        uid=p.field_value(fields,1,0)
        if uid!=self.uid:
            return None
        values={0:APP_ID,1:self.title,2:'',3:self.text,
                4:str(len(self.text.encode('utf-8'))),5:self.timestamp,6:'',7:''}
        names=[]
        result=p.vint(1,self.uid)
        for tag,wire,value in fields:
            if tag!=2 or wire!=2:
                continue
            params=list(p.fields(value))
            kind=p.field_value(params,1,0)
            limit=p.field_value(params,2,0)
            if kind not in values:
                continue
            data=values[kind].encode('utf-8')
            # Length is the optional ANCS max size for text attributes.
            # Do not shorten the app identifier, which is an exact key.
            if limit is not None and kind in (1,2,3):
                data=data[:limit].decode('utf-8','ignore').encode('utf-8')
            result+=attribute_pair(kind,data)
            names.append(ATTRIBUTE_NAMES[kind])
        if not names:
            return None
        return p.frame(p.blob(NOTIFICATION_ATTR_RESPONSE,result)), 'Meldungsattribute · '+', '.join(names)

    def app_attributes(self,body):
        fields=list(p.fields(body))
        if p.field_value(fields,1,2)!=APP_ID.encode('utf-8'):
            return None
        requested=[]
        for tag,wire,value in fields:
            if tag!=2:
                continue
            if wire==0:
                requested.append(value)
            elif wire==2:
                # Also tolerate packed enum encoding.
                pos=0
                while pos<len(value):
                    n,pos=p.read_varint(value,pos)
                    requested.append(n)
        if 0 not in requested:
            return None
        result=p.blob(1,APP_ID.encode('utf-8'))+attribute_pair(0,APP_NAME.encode('utf-8'))
        return p.frame(p.blob(APP_ATTR_RESPONSE,result)), 'App-Attribute · Anzeigename'

    def replies(self,payload):
        """Respond only to matching requests for this locally entered test message."""
        if len(payload)>65536:
            return []
        try:
            parts=list(p.fields(payload))
        except ValueError:
            return []
        out=[]
        for number,wire,body in parts:
            if wire!=2 or number not in (NOTIFICATION_ATTR_REQUEST,APP_ATTR_REQUEST):
                continue
            try:
                reply=(self.notification_attributes(body) if number==NOTIFICATION_ATTR_REQUEST
                       else self.app_attributes(body))
            except ValueError:
                continue
            if reply:
                out.append(reply)
        return out
