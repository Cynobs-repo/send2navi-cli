"""Small, read-only throughput samples. No file writes or retries."""
import hashlib
import time
from dataclasses import dataclass
from . import protocol as p

SAFE_BLOCK = 1024
FAST_BLOCK = 10240
EXPERIMENTAL_BLOCK = 22000
SAMPLE_BYTES = 128 * 1024


def block_limit(requested, advertised, experimental=False):
    if requested not in (1024, 4096, 10240, 22000):
        raise ValueError('Unbekannte Blockgröße')
    if experimental and requested == EXPERIMENTAL_BLOCK:
        return requested
    # The device reports field 3. Treat it as a ceiling in normal mode.
    return min(requested, advertised) if advertised else min(requested, SAFE_BLOCK)


def read_block(send, handle, pos, wanted):
    reply = send(p.BLOCK, p.read_block_body(handle, pos, wanted))
    h, offset, actual = [p.field_value(reply, k, 0) for k in (1, 2, 4)]
    data = p.field_value(reply, 3, 2)
    if h != handle or offset != pos:
        raise ValueError(f'Block handle/offset mismatch: got {h!r}/{offset!r}, expected {handle}/{pos}')
    if data is None or actual != len(data) or not 0 < actual <= wanted:
        raise ValueError(f'Invalid block length: declared={actual!r}, actual={len(data) if data is not None else None}, requested={wanted}')
    return data


@dataclass
class BlockStats:
    count: int = 0
    received: int = 0
    requested: int = 0
    maximum: int = 0
    short: int = 0
    seconds: float = 0.0

    def add(self, wanted, actual, seconds):
        self.count += 1
        self.requested += wanted
        self.received += actual
        self.maximum = max(self.maximum, actual)
        self.short += actual < wanted
        self.seconds += seconds

    @property
    def rate(self):
        return self.received / max(.000001, self.seconds)

    def report(self):
        mean = self.received / self.count if self.count else 0
        wait = self.seconds / self.count if self.count else 0
        return (f'{self.count} Blöcke · {self.received} Bytes in {self.seconds:.2f} s · '
                f'{self.rate/1024:.2f} KiB/s · Ø Antwort {mean:.0f} B, max {self.maximum} B · '
                f'{self.short} kürzere Antworten · Ø {wait*1000:.0f} ms je Antwort')


