#!/usr/bin/env python3
"""send2Navi shell entry point."""
import argparse
import json
import logging
from pathlib import Path
import sys
from send2navi.app_client import Client
from send2navi.app_model import AUTO, VERSION, data_home
from send2navi.devices import BlueZDevices

def progress(p):
    if not p: return
    extra = f" · {p['speed']/1024:.1f} KiB/s · {p['eta']:.0f} s" if p.get('speed') else ''
    print(f"{p['phase']} {p['done']}/{p['total']}{extra}",file=sys.stderr)

def output(obj):
    print(json.dumps(obj,ensure_ascii=False,indent=2))

def parser():
    p=argparse.ArgumentParser(description='send2Navi · Bluetooth-Shell')
    p.add_argument('--version',action='version',version=VERSION)
    p.add_argument('--home',type=Path,default=data_home(),help='Alternatives Datenverzeichnis (vor dem Unterbefehl)')
    sub=p.add_subparsers(dest='cmd')
    for cmd,desc in [('get','Datei herunterladen und prüfen'),('put','Datei an vollständigen Zielpfad schreiben'),('test','Schnelltest per Open/Close'),('md5','Geräte-MD5 anzeigen oder vergleichen')]:
        q=sub.add_parser(cmd,help=desc)
        if cmd=='put':
            q.add_argument('local',type=Path)
            q.add_argument('--overwrite',action='store_true')
        q.add_argument('remote',help='Vollständiger Gerätepfad, z. B. 0:/GPX/Test.gpx oder 2:/var/garmin/datei')
        q.add_argument('--wait',type=float,default=60)
        if cmd=='get':
            q.add_argument('local',type=Path)
            q.add_argument('--fast',action='store_true',help='10 KiB statt 1 KiB je Block')
            q.add_argument('--resume',action='store_true',help='Vorhandene Teil-Datei mit Metadaten fortsetzen')
            q.add_argument('--retries',type=int,default=32,help='Maximale Wiederverbindungen (0–100, Standard 32)')
        if cmd=='md5':
            g=q.add_mutually_exclusive_group()
            g.add_argument('--file',type=Path)
            g.add_argument('--expect')
    batch=sub.add_parser('batch',help='Dateiaufträge oder Pfadliste nacheinander ausführen')
    batch.add_argument('file',help='UTF-8-Textdatei oder - für stdin')
    modes=batch.add_mutually_exclusive_group()
    modes.add_argument('--test',action='store_true',help='Eine Zeile pro Dateipfad, jeweils Schnelltest')
    modes.add_argument('--md5',action='store_true',help='Eine Zeile pro Dateipfad, jeweils MD5')
    modes.add_argument('--get',action='store_true',help='Eine Zeile pro Dateipfad, komplett herunterladen')
    batch.add_argument('-o','--output-dir',type=Path,help='Zielverzeichnis für --get (Standard Garmin_Download)')
    batch.add_argument('--fast',action='store_true',help='Schnellere Blöcke bei --get')
    batch.add_argument('--retries',type=int,help='Maximale Wiederverbindungen bei --get (Standard 32)')
    batch.add_argument('--fail-fast',action='store_true',help='Beim ersten Fehler abbrechen')
    batch.add_argument('--wait',type=float,default=60,help='Wartezeit auf Verbindung je Auftrag (Sekunden)')
    sub.add_parser('log',help='Letzte Dienstmeldungen')
    sub.add_parser('status',help='Verbindungsstatus und aktuelle Aktivität')
    daemon=sub.add_parser('daemon',help='Hintergrunddienst verwalten')
    daemon.add_argument('action',choices=['start','stop','run'])
    dev=sub.add_parser('devices',help='Bluetooth-Adapter und bekannte Garmin-Geräte')
    dev.add_argument('--scan',action='store_true')
    sel=sub.add_parser('select',help='Gekoppeltes Garmin dauerhaft auswählen')
    sel.add_argument('mac')
    sel.add_argument('--adapter',help='Lokale Adapter-MAC (bei mehreren Adaptern)')
    send=sub.add_parser('send',help='Eine oder mehrere Dateien übertragen')
    send.add_argument('files',nargs='+',type=Path)
    send.add_argument('--folder',default=AUTO,help='Vollständiger Zielordner oder Vorlage; Standard automatisch')
    send.add_argument('--name',help='Anderer Dateiname (nur bei einer Datei)')
    send.add_argument('--overwrite',action='store_true',help='Vorhandenes Ziel nach Sicherung überschreiben')
    send.add_argument('--on-conflict',choices=['ask','abort','rename'],default='ask')
    send.add_argument('--wait',type=float,default=60,help='Max. Wartezeit auf Verbindung in Sekunden')
    ls=sub.add_parser('list',help='Eigene Upload-Liste')
    ls.add_argument('--refresh',action='store_true',help='Vorhandensein am Garmin prüfen')
    rem=sub.add_parser('delete',help='Eigene übertragene Dateien löschen')
    rem.add_argument('paths',nargs='+')
    rem.add_argument('--yes',action='store_true')
    sub.add_parser('xml',help='GarminDevice.xml neu abrufen')
    folders=sub.add_parser('folders',help='Ordner-Vorlagen verwalten')
    folders.add_argument('action',choices=['list','inventory','add','remove','reset'],nargs='?',default='list')
    folders.add_argument('path',nargs='?')
    folders.add_argument('--ext',default='',help='Endungen, z. B. gpx,gpi')
    opts=sub.add_parser('settings',help='Einstellungen lesen/ändern')
    opts.add_argument('--notifications',choices=['on','off'])
    opts.add_argument('--notify-upload',choices=['on','off'])
    opts.add_argument('--duration',type=int)
    opts.add_argument('--autosend',choices=['on','off'])
    opts.add_argument('--auto-folder')
    opts.add_argument('--batch',choices=['on','off'])
    note=sub.add_parser('notify',help='Eigene zeitbegrenzte Testmeldung')
    note.add_argument('message')
    note.add_argument('--title',default='send2Navi')
    return p

class DeviceChanged(RuntimeError):
    pass

def execute_file(a,client,expected_mac=None):
    """The same implementation is used by single commands and batches."""
    from send2navi.manage import read_target
    import hashlib,re,math
    if not math.isfinite(a.wait) or a.wait<0:
        raise ValueError('Wartezeit muss endlich und nicht negativ sein.')
    path=read_target(a.remote)
    expected=None
    args={'path':path}
    if a.cmd=='md5':
        expected=a.expect
        if a.file:
            h=hashlib.md5()
            with a.file.open('rb') as f:
                for block in iter(lambda:f.read(1048576),b''):
                    h.update(block)
            expected=h.hexdigest()
        if expected is not None and not re.fullmatch('[a-fA-F0-9]{32}',expected):
            raise ValueError('MD5 muss 32 Hex-Zeichen enthalten.')
    if a.cmd=='get':
        args.update(dest=str(a.local.absolute()),fast=a.fast,resume=a.resume,retries=a.retries)
    if a.cmd=='put':
        if not a.local.is_file():
            raise ValueError('Lokale Datei nicht gefunden oder keine normale Datei.')
        args.update(source=str(a.local.resolve()),overwrite=a.overwrite)
    st=client.wait_online(a.wait)
    mac=st['profile_mac']
    if expected_mac is not None and mac!=expected_mac:
        raise DeviceChanged('Garmin wurde gewechselt; Stapel abgebrochen.')
    result=client.job(a.cmd,progress,mac=mac,**args)
    if expected: result['match']=expected.lower()==result['md5']
    code=4 if result.get('collision') else (3 if result.get('match') is False else 0)
    return result,code

def batch_get_destination(path,root):
    """Preserve volume and path hierarchy inside the selected local directory."""
    from send2navi.manage import read_target
    path=read_target(path)
    if path.startswith('/'):
        volume,relative='root',path[1:]
    else:
        volume,relative=path.split(':/',1)
    dest=root
    for part in (volume,*relative.split('/')):
        dest=dest/part
        if dest.is_symlink():
            raise ValueError(f'Symbolischer Link im lokalen Zielpfad: {dest}')
    return dest

def run_batch(a,client,p):
    import contextlib,io,shlex,math
    if not math.isfinite(a.wait) or a.wait<0:
        raise ValueError('Wartezeit muss endlich und nicht negativ sein.')
    if not a.get and (a.output_dir is not None or a.fast or a.retries is not None):
        raise ValueError('--output-dir, --fast und --retries sind nur mit batch --get möglich.')
    retries=32 if a.retries is None else a.retries
    if not 0<=retries<=100:
        raise ValueError('Wiederholungen müssen zwischen 0 und 100 liegen.')
    root=(a.output_dir or Path('Garmin_Download')).expanduser().resolve() if a.get else None
    source=contextlib.nullcontext(sys.stdin) if a.file=='-' else open(a.file,encoding='utf-8-sig')
    ok=failed=skipped=0
    expected_mac=None
    with source as f:
        for line_no,line in enumerate(f,1):
            line=line.strip()
            if not line or line.startswith('#'):
                continue
            row={'line':line_no,'status':'error','exit_code':1}
            stop=False
            try:
                if a.get:
                    row.update(command='get',path=line)
                    dest=batch_get_destination(line,root)
                    row['local']=str(dest)
                    if dest.exists():
                        if not dest.is_file():
                            raise ValueError(f'Lokales Ziel ist keine normale Datei: {dest}')
                        row.update(status='skipped',exit_code=0,reason='Lokale Datei bereits vorhanden')
                        skipped+=1
                        print(json.dumps(row,ensure_ascii=False),flush=True)
                        continue
                    dest.parent.mkdir(parents=True,exist_ok=True)
                    words=['get',line,str(dest),'--resume','--retries',str(retries)]
                    if a.fast:
                        words.append('--fast')
                elif a.test or a.md5:
                    words=['test' if a.test else 'md5',line]
                else:
                    words=shlex.split(line,comments=True,posix=True)
                    if words and words[0]=='s2n':
                        words=words[1:]
                if not words:
                    continue
                row['command']=words[0]
                if words[0] not in ('test','md5','get','put'):
                    raise ValueError('Im Stapel sind test, md5, get und put erlaubt.')
                if any(w in ('--help','-h') for w in words[1:]):
                    raise ValueError('Hilfe ist kein Stapelauftrag.')
                # Capture parser diagnostics without polluting standard JSONL output.
                errors=io.StringIO()
                try:
                    with contextlib.redirect_stderr(errors):
                        parsed=p.parse_args([words[0],'--wait',str(a.wait),*words[1:]])
                except SystemExit as exc:
                    row['exit_code']=2
                    raise ValueError(errors.getvalue().strip() or 'Ungültige Befehlssyntax') from exc
                row['path']=parsed.remote
                if expected_mac is None:
                    st=client.ensure()
                    selected=st['config']['device']
                    if not selected:
                        raise DeviceChanged('Zuerst Garmin wählen: devices / select.')
                    expected_mac=selected['mac']
                result,code=execute_file(parsed,client,expected_mac)
                row.update(status='ok' if code==0 else 'error',exit_code=code,result=result)
            except Exception as exc:
                row['error']=str(exc)
                stop=isinstance(exc,DeviceChanged)
            if row['exit_code']==0:
                ok+=1
            else:
                failed+=1
            print(json.dumps(row,ensure_ascii=False),flush=True)
            if stop or (a.fail_fast and row['exit_code']!=0):
                break
    more=f', {skipped} übersprungen' if a.get else ''
    print(f'Stapel: {ok} erfolgreich, {failed} fehlgeschlagen{more}.',file=sys.stderr)
    return 1 if failed else 0

def main():
    import os
    if os.geteuid()==0 and not any(a in sys.argv for a in ('-h','--help','--version')):
        raise RuntimeError('send2Navi als normaler Benutzer starten / Run as a regular user.')
    p=parser()
    a=p.parse_args()
    client=Client(a.home.resolve())
    if not a.cmd:
        return p.print_help()
    if a.cmd=='batch':
        sys.exit(run_batch(a,client,p))
    if a.cmd in ('get','put','test','md5'):
        client.ensure()
        result,code=execute_file(a,client)
        output(result)
        if code:
            sys.exit(code)
        return
    if a.cmd=='daemon' and a.action=='run':
        from send2navi.app_service import run
        logging.basicConfig(level=logging.INFO,format='%(asctime)s %(message)s')
        run(client.home)
        return
    if a.cmd=='devices' or a.cmd=='select':
        radio=BlueZDevices()
        adapters=[ad for ad in radio.adapters() if ad.powered]
        found=[]
        for ad in adapters:
            radio.select(ad.path)
            devices=radio.scan(10,lambda s: print(s,file=sys.stderr)) if getattr(a,'scan',False) else radio.list()
            found.extend((ad,d) for d in devices if d.garmin)
        if a.cmd=='devices':
            output([dict(adapter=ad.address,name=d.name,mac=d.address,paired=d.paired) for ad,d in found])
            return
        matches=[(ad,d) for ad,d in found if d.address==a.mac.upper() and d.paired and
                 (not a.adapter or ad.address==a.adapter.upper())]
        if len(matches)!=1:
            raise ValueError('Kein eindeutiges gekoppeltes Garmin. Über KDE koppeln und devices ausführen.')
        ad,d=matches[0]
        client.ensure()
        output(client.request('device',device={'mac':d.address,'adapter':ad.address,'name':d.name}))
        return
    if a.cmd=='daemon' and a.action=='stop':
        try:
            client.request('stop')
        except FileNotFoundError:
            print('Dienst läuft nicht.')
        except ConnectionRefusedError:
            print('Dienst läuft nicht.')
        else:
            print('Dienst wird beendet.')
        return
    st=client.ensure()
    if a.cmd=='daemon':
        print('Hintergrunddienst läuft.')
    elif a.cmd=='log':
        print('\n'.join(st['logs']))
    elif a.cmd=='status':
        output({k:st[k] for k in ('state','online','detail','label','xml_ready','last_error','progress')})
    elif a.cmd=='settings':
        changes={}
        for key in ('notifications','notify_upload','autosend','batch'):
            v=getattr(a,key)
            if v is not None:
                changes[key]=v=='on'
        for key in ('duration','auto_folder'):
            v=getattr(a,key)
            if v is not None:
                changes[key]=v
        output(client.request('configure',changes=changes) if changes else st['config'])
    elif a.cmd=='folders':
        if a.action=='list':
            output(st['rules'])
        elif a.action=='inventory':
            output(st['inventory'])
        elif a.action in ('add','remove'):
            if not a.path:
                raise ValueError('Ordnerpfad fehlt.')
            output(client.request('rule_'+a.action,path=a.path,extensions=a.ext))
        else:
            output(client.request('rule_reset',path='0:/GPX'))
    elif a.cmd=='list':
        if a.refresh:
            st=client.wait_online()
            result=client.job('refresh',progress,mac=st['profile_mac'])
            if result['errors']:
                print('\n'.join(result['errors']),file=sys.stderr)
        output(client.request('status')['uploads'])
    elif a.cmd=='send':
        if a.name and len(a.files)!=1:
            raise ValueError('--name nur für eine Datei.')
        st=client.wait_online(a.wait)
        for file in a.files:
            source=file.resolve()
            name=a.name or file.name
            overwrite=a.overwrite
            folder=a.folder
            n=1
            base=Path(name)
            while True:
                result=client.job('send',progress,source=str(source),folder=folder,name=name,
                                  overwrite=overwrite,mac=st['profile_mac'])
                if not result.get('collision'):
                    output(result)
                    break
                folder=result['path'].rsplit('/',1)[0]
                if not folder or folder.endswith(':'): folder+='/'
                policy=a.on_conflict
                if policy=='ask' and sys.stdin.isatty():
                    choice=input(f"{result['path']} existiert. (ü)berschreiben, (u)mbenennen, (a)bbrechen? ").strip().lower()
                    if choice in ('ü','ue','overwrite'):
                        overwrite=True
                        continue
                    if choice=='u':
                        name=input('Neuer Dateiname: ').strip()
                        if name:
                            overwrite=False
                            continue
                    policy='abort'
                if policy=='rename':
                    name=f'{base.stem}_{n}{base.suffix}'
                    n+=1
                    overwrite=False
                    if n<1000:
                        continue
                raise RuntimeError('Zieldatei vorhanden; keine Schreibaktion ausgeführt.')
    elif a.cmd=='delete':
        if not a.yes:
            if not sys.stdin.isatty() or input('Diese Uploads am Garmin löschen? [j/N] ').lower()!='j':
                raise ValueError('Löschen abgebrochen. Für Skripte --yes verwenden.')
        st=client.wait_online()
        output(client.job('delete',progress,paths=a.paths,mac=st['profile_mac']))
    elif a.cmd in ('xml','notify'):
        st=client.wait_online()
        args=dict(title=a.title,message=a.message) if a.cmd=='notify' else {}
        output(client.job(a.cmd,progress,mac=st['profile_mac'],**args))

if __name__=='__main__':
    try:
        main()
    except KeyboardInterrupt:
        print('\nClient beendet. Ein bereits gestarteter Schreibjob kann im Hintergrund weiterlaufen.',file=sys.stderr)
        sys.exit(130)
    except Exception as exc:
        print(f'Fehler: {exc}',file=sys.stderr)
        sys.exit(1)
