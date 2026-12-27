"""German source strings, language catalogs shipped alongside the program."""
import json
import os
from pathlib import Path

ROOT = Path(__file__).with_name('locales')
CATALOGS = {p.stem: json.loads(p.read_text(encoding='utf8')) for p in sorted(ROOT.glob('*.json'))}
MESSAGES = {}


def select(code):
    global MESSAGES
    if code == 'auto':
        value = next((os.getenv(k) for k in ('LC_ALL', 'LC_MESSAGES', 'LANG') if os.getenv(k)), 'en')
        code = value.split('.')[0].replace('-', '_').split('_')[0].lower()
    MESSAGES = CATALOGS.get(code, CATALOGS['en'])['messages']


def tr(message):
    return MESSAGES.get(message, message)


def diagnostic(message):
    if message in MESSAGES:
        return tr(message)
    for prefix in ('Nicht verbunden · ', 'Prüfe ', 'Suche ', 'Keine lesbare Datei: ', 'Nur Dateien werden unterstützt: '):
        if message.startswith(prefix):
            return tr(prefix) + tr(message[len(prefix):])
    return message
