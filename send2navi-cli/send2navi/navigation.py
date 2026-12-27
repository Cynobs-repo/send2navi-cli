"""Navigation requests share the serial SPK worker with file uploads."""
from io import BytesIO
from pathlib import Path
import secrets
import time
import xml.etree.ElementTree as ET
from .remote_control import destination_frame
from .manage import send_stream

LIMIT = 512 * 1024


def point(lat, lon, name):
    try:
        lat, lon = (float(str(x).strip().replace(',', '.')) for x in (lat, lon))
    except ValueError:
        raise ValueError('Bitte Dezimalgrad eingeben.') from None
    name = name.strip() or f'{lat:.6f}, {lon:.6f}'
    destination_frame(lat, lon, name)
    return dict(lat=lat, lon=lon, name=name)


def read_route(source):
    path = Path(source)
    if not path.is_file() or path.suffix.lower() != '.gpx':
        raise ValueError('Bitte eine GPX-Datei wählen.')
    with path.open('rb') as f:
        data = f.read(LIMIT + 1)
    if not 0 < len(data) <= LIMIT:
        raise ValueError('GPX muss zwischen 1 Byte und 512 KiB groß sein.')
    if b'\x00' in data or b'<!DOCTYPE' in data.upper() or b'<!ENTITY' in data.upper():
        raise ValueError('GPX ohne DTD in UTF-8 verwenden.')
    try:
        root = ET.fromstring(data)
    except (ET.ParseError, LookupError, ValueError):
        raise ValueError('Ungültige GPX-Datei.') from None
    routes = root.findall('{*}rte')
    if root.tag.split('}')[-1] != 'gpx' or not routes:
        raise ValueError('GPX enthält keine Route (rte).')
    for route in routes:
        points = route.findall('{*}rtept')
        if len(points) < 2:
            raise ValueError('Mindestens zwei Routenpunkte erforderlich.')
        for pt in points:
            point(pt.get('lat'), pt.get('lon'), '')
    return data


def send_navigation(session, req, meter):
    if req['op'] == 'point':
        data = point(req['lat'], req['lon'], req['name'])
        method = session.navigate_spl if req.get('spl', True) else session.navigate
        method(**data)
        return {'sent': True}
    raw = read_route(req['source'])
    name = 'RE_BT_' + time.strftime('%Y%m%d_%H%M%S') + '_' + secrets.token_hex(4) + '.gpx'
    meter('Sende Route', 0, len(raw))
    try:
        send_stream(session, name, BytesIO(raw), len(raw),
                    lambda n, t: meter('Sende Route', n, t), check_size=True)
    except Exception:
        session.transport.stop.set()
        raise
    return {'size': len(raw), 'name': name}
