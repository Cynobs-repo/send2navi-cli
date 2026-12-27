def remote(value):
    name = value.strip().replace('\\', '/').removeprefix('0:/').lstrip('/')
    name = name.removeprefix('appdata/')
    if (any(part in ('', '.', '..') for part in name.split('/')) or ':' in name
            or any(ord(c) < 32 for c in name) or len(name.encode()) > 1024):
        raise ValueError('Ungültiger Gerätepfad')
    return '0:/' + name

