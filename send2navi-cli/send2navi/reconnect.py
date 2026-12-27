"""Per-device Linux reconnect guard. No Bluetooth dependencies.

The Garmin display notification is not observable via this protocol. The wait
is a conservative local policy, not a measured firmware timeout.
"""
import fcntl
import json
import math
import os
import re
from pathlib import Path
import tempfile
import time


def default_state_dir():
    root = os.environ.get('XDG_STATE_HOME')
    return (Path(root) if root and Path(root).is_absolute()
            else Path.home() / '.local' / 'state') / 'send2navi'


def boot_id():
    try:
        return Path('/proc/sys/kernel/random/boot_id').read_text().strip() or None
    except OSError:
        return None


class ReconnectGuard:
    def __init__(self, mac, *, cooldown=60, state_dir=None, log=print,
                 clock=time.monotonic, sleep=time.sleep, boot=None):
        if not math.isfinite(cooldown) or not 0 <= cooldown <= 300:
            raise ValueError('Wiederverbindungspause muss 0–300 Sekunden betragen')
        if not re.fullmatch(r'(?:[0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}', mac):
            raise ValueError('Ungültige Bluetooth-MAC')
        self.cooldown = cooldown
        self.root = Path(state_dir) if state_dir is not None else default_state_dir()
        self.key = mac.upper().replace(':', '-')
        self.path = self.root / (self.key + '.json')
        self.lock_path = self.root / (self.key + '.lock')
        self.log, self.clock, self.sleep = log, clock, sleep
        self.boot = boot if boot is not None else boot_id()
        self.lock = None
        self.active = False

    def _write(self, state):
        data = {'version': 1, 'state': state, 'boot_id': self.boot,
                'monotonic': self.clock(), 'unix_time': time.time()}
        tmp = None
        try:
            with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8',
                                             dir=self.root, delete=False) as f:
                tmp = Path(f.name)
                json.dump(data, f)
                f.write('\n')
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)

    def _load(self):
        try:
            data = json.loads(self.path.read_text(encoding='utf-8'))
        except FileNotFoundError:
            return None
        except (ValueError, UnicodeError):
            return {}  # Invalid state: conservative delay, never silently bypass.
        return data if isinstance(data, dict) else {}

    def acquire(self):
        """Lock, wait without touching Bluetooth, then persist an active marker."""
        if self.lock is not None:
            raise RuntimeError('Wiederverbindungssperre bereits geöffnet')
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.lock = self.lock_path.open('a+b')
        try:
            try:
                fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise RuntimeError('Für dieses Garmin läuft bereits eine Sitzung') from exc
            previous = self._load()
            if previous is not None:
                now = self.clock()
                stamp = previous.get('monotonic')
                valid = (previous.get('version') == 1 and previous.get('state') == 'cooldown'
                         and self.boot is not None and previous.get('boot_id') == self.boot
                         and isinstance(stamp, (int, float)) and math.isfinite(stamp)
                         and 0 <= stamp <= now)
                if not valid:
                    self._write('cooldown')  # Crash, reboot or corrupt file: fresh delay.
                    stamp = self.clock()
                remaining = max(0, self.cooldown - (now-stamp)) if valid else self.cooldown
                if remaining > 0:
                    self.log(f'Garmin-Sitzungsabbau: noch ca. {math.ceil(remaining)} s warten (vor Bluetooth-Aufbau).')
                    end = self.clock() + remaining
                    while (left := end-self.clock()) > 0:
                        self.sleep(min(1, left))
            self._write('active')
            self.active = True
        except BaseException:
            self.release()
            raise

    def finish(self, *, connected):
        """Run after local socket/BlueZ cleanup, including failed sessions."""
        try:
            if self.active:
                if connected:
                    self._write('cooldown')
                    self.log('Lokale SPK-Sitzung beendet.')
                else:
                    self.path.unlink(missing_ok=True)
        finally:
            self.active = False
            self.release()

    def release(self):
        if self.lock is not None:
            self.lock.close()  # releases flock, including on process exit
            self.lock = None
