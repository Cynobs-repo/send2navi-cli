"""Experimental, explicit SPK navigation commands.

Field numbers are from the device Notification serializer in the Drive APP.
Coordinates are signed int32, interpreted as Garmin semicircles.
No application-level acknowledgment is assumed.
"""
import math
from urllib.parse import quote
from . import protocol as p

SPL_CLIENT_REQUEST = 124
SET_DESTINATION = 126
CANCEL_ROUTE = 127
SCALE = (2**31) / 180.0


def semicircles(value, latitude=False):
    value=float(value)
    limit=90 if latitude else 180
    if not math.isfinite(value) or not -limit <= value <= limit:
        raise ValueError(f'Koordinate außerhalb ±{limit}°')
    if value==180:
        value=-180
    return int(value*SCALE)


def signed32(value):
    # Protobuf int32 encodes negative values as sign-extended varints.
    if not (0 <= value <= 0xffffffff or 0xffffffff80000000 <= value < 2**64):
        raise ValueError('Kein int32')
    value &= 0xffffffff
    return value - 2**32 if value >= 2**31 else value


def int32(field,value):
    if not -2**31 <= value < 2**31:
        raise ValueError('int32 außerhalb des Wertebereichs')
    return p.vint(field,value & (2**64-1))


def coordinate_body(lat,lon):
    return int32(1,semicircles(lat,True))+int32(2,semicircles(lon))


def read_coordinates(body):
    parts=list(p.fields(body))
    lat=p.field_value(parts,1,0)
    lon=p.field_value(parts,2,0)
    if lat is None or lon is None:
        raise ValueError('Koordinaten unvollständig')
    lat,lon=signed32(lat)/SCALE,signed32(lon)/SCALE
    if not -90 <= lat <= 90:
        raise ValueError('Ungültiger Breitengrad')
    return lat,lon


def destination_frame(lat,lon,name,address=''):
    if not name.strip() or any(ord(c)<32 for c in name+address):
        raise ValueError('Zielname erforderlich; keine Steuerzeichen')
    name=name.strip()
    if len(name.encode('utf-8'))>256 or len(address.encode('utf-8'))>512:
        raise ValueError('Zielname oder Adresse zu lang')
    body=p.blob(1,coordinate_body(lat,lon))+p.blob(2,name.encode())+p.blob(3,address.encode())
    return p.frame(p.blob(SET_DESTINATION,body))


def cancel_frame():
    return p.frame(p.blob(CANCEL_ROUTE,b''))


def spl_destination_frame(lat,lon,name):
    """Single-point /new-route request using the SPL wire format."""
    # Keep the same coordinate, name and control-character validation.
    destination_frame(lat,lon,name)
    body=(f'lat={semicircles(lat,True)}&lon={semicircles(lon)}'
          '&name='+quote(name.strip(),safe='')+'\r\n').encode('ascii')
    http=(f'POST /new-route HTTP/1.1\r\nHost: gps-device\r\n'
          f'content-length: {len(body)}\r\n\r\n').encode('ascii')+body
    return p.frame(p.blob(SPL_CLIENT_REQUEST,p.blob(1,http)))
