"""Streaming, verification and exclusive local publication."""
import hashlib
import json
import os
import re
import time
from .protocol import (FILE_INFO, OPEN, CLOSE, blob, vint, decode_info,
                       field_value, open_read_body)

from .benchmark import BlockStats, block_limit, read_block

def read_remote(name, dest, block_size, max_bytes, exchange, log=print, skip_fileinfo=False, progress=None, experimental=False, resume_mac=None):
    """Fetch one remote file using the confirmed SPK session.
    The destination is created exclusively. A .part file survives any error.
    Return only after a validated close acknowledgement and checksum comparison.
    """
    next_id = 2
    def send(kind, body):
        nonlocal next_id
        request_id = next_id
        next_id += 1
        return exchange(request_id, kind, body)

    expected_md5 = None
    if not skip_fileinfo:
        info = send(FILE_INFO, blob(1, name.encode('utf-8')))
        text, timestamp = decode_info(info)
        log(f'FileInfo: string={text!r}, int64={timestamp!r}')
        if text and re.fullmatch(r'[0-9a-fA-F]{32}', text):
            expected_md5 = text.lower()
            log(f'Remote MD5 candidate: {expected_md5}')
        if timestamp is not None and 0 < timestamp < 4102444800:
            try:
                log('Remote timestamp candidate: ' + time.strftime('%Y-%m-%d %H:%M:%S %Z', time.localtime(timestamp)))
            except (ValueError, OverflowError, OSError):
                pass

    if not skip_fileinfo and not expected_md5:
        raise ValueError('Keine gültige MD5 vom Gerät')
    if dest.exists():
        raise FileExistsError(f'Local destination already exists: {dest}')
    partial = dest.with_name(dest.name + '.part')
    meta = partial.with_name(partial.name+'.json')
    if resume_mac is None:
        if partial.exists() or partial.is_symlink():
            raise FileExistsError(f'Local partial file already exists: {partial}')
    elif partial.is_symlink() or meta.is_symlink():
        raise ValueError('Keine symbolischen Links für Teil-Dateien erlaubt.')
    elif partial.exists() and not meta.exists():
        raise ValueError(f'Teil-Datei ohne Wiederaufnahme-Metadaten: {partial}. Neues Ziel verwenden.')
    if resume_mac is not None and not expected_md5:
        raise ValueError('Wiederaufnahme erfordert Geräte-MD5.')
    handle = None
    size = None
    stats = BlockStats()
    digest = hashlib.md5()
    sha = hashlib.sha256()
    def close_read_handle(h):
        closed = send(CLOSE, vint(1, h))
        if field_value(closed, 1, 0) != h:
            raise ValueError(f'Closed response has incorrect handle: {closed!r}')
        log('Read handle closed and acknowledged.')
    try:
        opened = send(OPEN, open_read_body(name))
        log(f'Opened fields: {opened!r}')
        handle = field_value(opened, 1, 0)
        if handle is None or not 0 <= handle <= 0xffffffff:
            handle = None
            raise ValueError('Opened response missing a valid handle')
        size = field_value(opened, 2, 0)
        limit = field_value(opened, 3, 0)
        block_size = block_limit(block_size,limit,experimental)
        log(f'Download · Blockgröße bis {block_size} Bytes (Gerät meldet {limit})')
        offset = field_value(opened, 4, 0)
        if size is None or not 0 <= size <= max_bytes:
            raise ValueError(f'File size {size!r} outside configured limit {max_bytes} bytes')
        if offset not in (0, None):
            raise ValueError(f'Unexpected resume offset {offset}; this client starts at 0')
        log(f'Opened read-only: handle={handle}, size={size:,} bytes')
        pos = 0
        if resume_mac is not None:
            identity = {'mac':resume_mac,'path':name,'md5':expected_md5,'size':size}
            if meta.exists():
                if json.loads(meta.read_text(encoding='utf-8')) != identity:
                    raise ValueError('Gerätedatei, Größe oder MD5 hat sich geändert. Teil-Datei bleibt erhalten.')
            else:
                with meta.open('x',encoding='utf-8') as m:
                    json.dump(identity,m)
                    m.flush()
                    os.fsync(m.fileno())
            if partial.exists():
                with partial.open('rb') as previous:
                    for data in iter(lambda:previous.read(1024*1024),b''):
                        digest.update(data)
                        sha.update(data)
                        pos += len(data)
                if pos > size:
                    raise ValueError('Teil-Datei ist größer als die Gerätedatei.')
                log(f'Wiederaufnahme bei Byte {pos:,}')
        mode = 'ab' if resume_mac is not None and partial.exists() else 'xb'
        with partial.open(mode) as f:
            if progress:
                progress(pos,size)
            while pos < size:
                wanted = min(block_size, size - pos)
                started = time.monotonic()
                data = read_block(send,handle,pos,wanted)
                actual_len = len(data)
                stats.add(wanted,actual_len,time.monotonic()-started)
                f.write(data)
                digest.update(data)
                sha.update(data)
                pos += actual_len
                if progress:
                    progress(pos, size)
    except BaseException:
        if handle is not None:
            try:
                close_read_handle(handle)
            except Exception as exc:
                log(f'Could not close read handle after failure: {exc}')
        raise
    else:
        close_read_handle(handle)

    log('Downloadstatistik · '+stats.report())
    md5 = digest.hexdigest()
    log(f'Local MD5:    {md5}')
    log(f'Local SHA256: {sha.hexdigest()}')
    if expected_md5 is not None:
        if md5 != expected_md5:
            raise ValueError(f'MD5 mismatch (file may have changed during reading). Retained: {partial}')
        log('MD5 verified: exact match with FileInfo response.')
    else:
        log('No MD5 comparison available; byte count and protocol replies checked.')
    # Exclusive publication, even if an external process creates dest in the meantime.
    os.link(partial, dest)
    partial.unlink()
    if resume_mac is not None:
        meta.unlink(missing_ok=True)
    log(f'Saved: {dest.resolve()}')
    return size, md5


