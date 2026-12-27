"""Small persistent model and GarminDevice.xml destination extraction."""
import json
import os
from pathlib import Path
import re
import tempfile
import xml.etree.ElementTree as ET
from .manage import target

VERSION = '0.2.1-cli6'
AUTO = 'Automatisch'
XML_PATH = '0:/Garmin/GarminDevice.xml'
MAX_XML = 8 * 1024 * 1024
MAC = re.compile(r'(?:[0-9A-F]{2}:){5}[0-9A-F]{2}')
DEFAULTS = dict(device=None, ever_connected=False, notifications=True,
                duration=3, notify_upload=False, autosend=False,
                auto_folder=AUTO, batch=False, language='auto', theme='clam', checks='first')

def data_home():
    return Path(os.environ.get('XDG_DATA_HOME') or Path.home()/'.local/share')/'send2navi-cli'

def load_json(path, defaults):
    try:
        raw = json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError:
        raw = {}
    if not isinstance(raw, dict):
        raise ValueError(f'Ungültige Konfiguration: {path}')
    return {**defaults, **raw}

def save_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    tmp = None
    try:
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent, delete=False) as f:
            tmp = Path(f.name)
            json.dump(value, f, ensure_ascii=False, indent=2)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)

def folder_path(value):
    value = str(value).strip().replace('\\', '/').rstrip('/')
    if value.startswith('0:'):
        value = value[2:]
    value = value.lstrip('/')
    if value.casefold().startswith('appdata/'):
        value = value[8:]
    if value.casefold() == 'appdata':
        value = ''
    if not value:
        raise ValueError('Bitte einen Unterordner angeben.')
    if any(part.startswith('.') for part in value.split('/')):
        raise ValueError('Versteckte Ordner / .System werden in send2Navi nicht unterstützt.')
    # Same validation as the established writer, including length and traversal.
    target('0:/' + value + '/test.txt')
    return '0:/' + value

def filename(value):
    if not isinstance(value, str) or not value or '/' in value or '\\' in value or value.startswith('.'):
        raise ValueError('Bitte einen gültigen Dateinamen ohne Pfad angeben.')
    target('0:/GPX/'+value)
    return value

def file_target(folder, name):
    path = target(folder_path(folder)+'/'+filename(name))
    if path.casefold() == XML_PATH.casefold():
        raise ValueError('GarminDevice.xml darf nicht verändert werden.')
    return path

def extensions(s):
    if isinstance(s, list):
        s = ','.join(s)
    return sorted({part.lower().lstrip('.') for part in re.split(r'[,;\s]+', s or '')
                   if re.fullmatch(r'\.?[A-Za-z0-9]{1,16}', part)})

def local_tag(element):
    return element.tag.rsplit('}',1)[-1]

def read_xml(path):
    raw = Path(path).read_bytes()
    if len(raw) > MAX_XML:
        raise ValueError('GarminDevice.xml zu groß')
    if b'<!DOCTYPE' in raw.upper() or b'<!ENTITY' in raw.upper():
        raise ValueError('XML mit DTD/Entities wird nicht akzeptiert')
    root = ET.fromstring(raw)
    if local_tag(root) != 'Device':
        raise ValueError('Keine GarminDevice.xml (Device fehlt)')
    return root

def xml_inventory(path):
    """Preserve every declared Path for subsequent research, including
    output-only and hidden folders; this is never an upload allowlist."""
    root=read_xml(path)
    return sorted({node.text.strip() for node in root.iter()
                 if local_tag(node)=='Path' and node.text and node.text.strip()},
                 key=str.casefold)

def parse_xml(path):
    """Extract upload destination paths, incl. locations without fixed FileName.
    Output-only definitions are not offered for writing. Unknown direction is
    retained as a candidate; XML is not a live filesystem listing.
    """
    root=read_xml(path)
    found = {}
    parents = {child:parent for parent in root.iter() for child in parent}
    for node in root.iter():
        path_node = node.find('{*}Path')
        if path_node is None or not path_node.text or not path_node.text.strip():
            continue
        try:
            folder = folder_path(path_node.text)
        except ValueError:
            continue
        # Garmin normally stores TransferDirection alongside Location in File.
        context = node
        while context is not None and local_tag(context) not in ('File','DataType'):
            context = parents.get(context)
        context = context if context is not None else node
        direction = (context.findtext('{*}TransferDirection') or node.findtext('{*}TransferDirection') or '').strip().lower()
        if direction == 'outputfromunit':
            continue
        ext = []
        for element in (node, context):
            for child in element.findall('{*}FileExtension'):
                ext += extensions(child.text)
            for child in element.findall('{*}FileName'):
                if child.text:
                    ext += extensions(Path(child.text).suffix)
        # Some XML variants put extension hints on the surrounding DataType.
        if not ext:
            ancestor = context
            while ancestor is not None and local_tag(ancestor) != 'DataType':
                ancestor = parents.get(ancestor)
            if ancestor is not None:
                for child in ancestor.findall('{*}FileExtension'):
                    ext += extensions(child.text)
        key = folder.casefold()
        row = found.setdefault(key, {'path':folder,'extensions':[], 'source':'XML'})
        row['extensions'] = sorted(set(row['extensions']+ext))
    return sorted(found.values(), key=lambda r:r['path'].casefold())

def profile_defaults():
    return {'custom':[], 'hidden':[], 'uploads':{}, 'checked':None, 'verified':[]}

def merged_rules(xml, profile):
    hidden = set(profile['hidden'])
    rules = {r['path'].casefold():r.copy() for r in xml if r['path'].casefold() not in hidden}
    for r in profile['custom']:
        rules[r['path'].casefold()] = {**r,'source':'Eigene Vorlage'}
    return sorted(rules.values(),key=lambda r:r['path'].casefold())

def infer_folder(name, rules):
    ext = Path(name).suffix.lower().lstrip('.')
    matches = [r['path'] for r in rules if ext and ext in r['extensions']]
    if len(matches) == 1:
        return matches[0]
    # Prefer conventional root folders only if the XML/custom rules actually
    # list them for the extension. Never guess a path not in the rules.
    conventional = {'gpx':'0:/GPX','gpi':'0:/POI','srf':'0:/Vehicle','vpm':'0:/Voice','kmtf':'0:/Themes/Map'}
    candidate = conventional.get(ext,'').casefold()
    return next((p for p in matches if p.casefold()==candidate),None)
