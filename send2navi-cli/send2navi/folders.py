"""Read-only evidence for upload destinations. A failed file OPEN is ambiguous."""
from pathlib import Path
from .app_model import read_xml, folder_path, file_target
from .protocol import DeviceError


def child_paths(xml, uploads):
    """Prefer previously uploaded files, then declared names and standard files."""
    children = {}
    def add(folder, name):
        try:
            path = file_target(folder, name)
        except ValueError:
            return
        children.setdefault(folder.casefold(), {})[path.casefold()] = path

    for row in sorted(uploads, key=lambda x:x.get('time',0), reverse=True):
        add(*row['path'].rsplit('/',1))
    for node in read_xml(xml).iter():
        raw = node.findtext('{*}Path')
        if not raw:
            continue
        try:
            folder = folder_path(raw)
        except ValueError:
            continue
        for child in node.findall('{*}FileName'):
            if child.text:
                add(folder, child.text.strip())
    add('0:/GPX', 'Current.gpx')
    # This file is protected from uploads, but can be used as read evidence.
    children.setdefault('0:/garmin', {})['xml'] = '0:/Garmin/GarminDevice.xml'
    return {k:list(v.values())[:2] for k,v in children.items()}


def check(session, folder, children, log):
    for path in children.get(folder.casefold(), []):
        try:
            session.file_size(path, timeout=4)
            return 'confirmed'
        except DeviceError as exc:
            log(f'{path} · {exc}')
    try:
        session.file_size(folder, timeout=4)
        return 'confirmed'
    except DeviceError as exc:
        log(f'{folder} · {exc}')
        message = str(exc).casefold()
        if 'is a directory' in message:
            return 'confirmed'
        if any(s in message for s in ('no such directory','directory does not exist',
                                       'folder not found','directory not found')):
            return 'missing'
        return 'unknown'


def annotate(rows, profile):
    verified = set(profile['verified'])
    absent = set(profile.get('missing_folders', []))
    return [dict(row, source='XML' if row['path'] in verified else 'XML · ungeprüft')
            for row in rows if row['path'] not in absent]


def compare(root, folders):
    """Look up only named components, preserving case on Linux backup copies."""
    cache = {}
    def directory(parts):
        parent = Path(root)
        for part in parts:
            if parent not in cache:
                cache[parent] = {p.name.casefold():p for p in parent.iterdir()}
            item = cache[parent].get(part.casefold())
            if item is None:
                return False
            if item.is_symlink():
                raise ValueError(str(item))
            if not item.is_dir():
                return False
            parent = item
        return True
    if not directory(['Garmin']) or not directory(['GPX']):
        raise ValueError('Speicherwurzel mit Garmin und GPX wählen.')
    return [path for path in folders if not directory(folder_path(path)[3:].split('/'))]
