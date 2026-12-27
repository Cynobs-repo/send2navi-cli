"""Small JSON client over a private Unix-domain socket."""
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import json
from .app_model import data_home, VERSION

class Client:
    def __init__(self,home=None):
        self.home=Path(home or data_home())

    def request(self,op,**args):
        with socket.socket(socket.AF_UNIX,socket.SOCK_STREAM) as sock:
            sock.settimeout(3)
            sock.connect(str(self.home/'control.sock'))
            sock.sendall(json.dumps({'op':op,**args},ensure_ascii=False).encode()+b'\n')
            with sock.makefile('rb') as f:
                line=f.readline(8<<20)
        if not line:
            raise ConnectionError('Hintergrunddienst hat nicht geantwortet.')
        reply=json.loads(line)
        if not reply['ok']:
            raise RuntimeError(reply['error'])
        return reply['result']

    def ensure(self):
        try:
            s=self.request('status')
        except OSError:
            self.home.mkdir(mode=0o700,parents=True,exist_ok=True)
            script=Path(__file__).resolve().parents[1]/'start.py'
            with os.fdopen(os.open(self.home/'daemon.log',os.O_WRONLY|os.O_CREAT|os.O_APPEND,0o600),'ab') as log:
                subprocess.Popen([sys.executable,str(script),'--home',str(self.home),'daemon','run'],
                                 stdin=subprocess.DEVNULL,stdout=log,stderr=log,
                                 start_new_session=True,close_fds=True)
            deadline=time.monotonic()+7
            while time.monotonic()<deadline:
                try:
                    s=self.request('status')
                    break
                except OSError:
                    time.sleep(.15)
            else:
                raise RuntimeError(f'Hintergrunddienst startet nicht. Siehe {self.home}/daemon.log')
        if s.get('version')!=VERSION:
            raise RuntimeError('Andere send2Navi-Version läuft. Dienst zuerst mit daemon stop beenden.')
        return s

    def wait_online(self, timeout=60):
        start=time.monotonic()
        old=None
        while True:
            status=self.request('status')
            if status['online']:
                return status
            if not status['config']['device']:
                raise RuntimeError('Zuerst Garmin wählen: devices / select.')
            if time.monotonic()-start>=timeout:
                raise RuntimeError(status['detail'])
            if status['detail']!=old:
                print(status['detail'],file=sys.stderr)
                old=status['detail']
            time.sleep(.5)

    def job(self,op,progress=None,**args):
        ident=self.request(op,**args)['id']
        old=None
        while True:
            reply=self.request('job',id=ident)
            if reply['state']=='done':
                return reply['result']
            if reply['state']=='error':
                raise RuntimeError(reply['error'])
            if progress:
                p=self.request('status')['progress']
                if p!=old:
                    progress(p)
                    old=p
            time.sleep(.25)
