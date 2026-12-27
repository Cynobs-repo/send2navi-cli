# send2Navi CLI – Benutzeranleitung

**Version 0.2.1-6**  
Bluetooth-Dateiübertragung für Linux und kompatible Garmin-Navigationsgeräte

Mit send2Navi CLI kannst du im Terminal Dateien auf dein Garmin übertragen, vom Gerät herunterladen, Prüfsummen ermitteln und ganze Dateilisten automatisch verarbeiten. Das Programm verwendet einen Hintergrunddienst, der die Geräteauswahl speichert und bei Bedarf die Bluetooth-Verbindung wiederherstellt.

Entwickelt wurde es am Garmin DriveSmart 66. Andere Modelle und Firmware-Versionen können sich unterschiedlich verhalten.

## 1. Installation

Für Debian, Ubuntu und KDE neon gibt es ein fertiges Debian-Paket. Öffne ein Terminal im Verzeichnis, in dem das Paket liegt, und installiere es.

```bash
sudo apt install ./send2navi-cli_0.2.1-6_all.deb
```

Danach steht der Befehl `s2n` zur Verfügung. Prüfe bei Bedarf die Version.

```bash
s2n --version
```

Wenn du eine ältere Version aktualisierst, beende zuerst den Dienst mit `s2n daemon stop`, installiere das neue Paket und starte ihn bei Bedarf erneut.

Das Programm selbst wird als normaler Benutzer ausgeführt. Administratorrechte sind nur für die Paketinstallation erforderlich.

## 2. Bluetooth einrichten

Kopple das Navi zunächst über die Bluetooth-Einstellungen deines Linux-Systems, beispielsweise über die KDE-Systemeinstellungen. Beende gegebenenfalls andere Garmin-Programme, die denselben Bluetooth-Dienst verwenden.

Zeige die gefundenen Garmin-Geräte an.

```bash
s2n devices
```

Falls dein Gerät nicht in der Liste steht, kannst du nach Geräten suchen.

```bash
s2n devices --scan
```

Wähle die MAC-Adresse deines gekoppelten Navi aus. Ersetze die Platzhalteradresse durch die Adresse aus deiner Liste.

```bash
s2n select AA:BB:CC:DD:EE:FF
s2n status
```

Die Geräteauswahl bleibt gespeichert. Der Dienst startet bei Bedarf und versucht automatisch, eine Verbindung herzustellen. Mit `s2n status` siehst du den aktuellen Zustand.

## 3. Dateien prüfen, lesen und schreiben

Alle Pfade müssen vollständig angegeben werden. Numerische Laufwerkspräfixe wie `0:/` und `2:/` sowie absolute Pfade werden unverändert an das Navi übergeben. Ob der jeweilige Pfad existiert und aufgerufen werden darf, entscheidet das Gerät.

### Schnelltest

```bash
s2n test 0:/GPX/Current.gpx
```

Der Befehl öffnet und schließt die Datei unmittelbar und ermittelt dabei die Dateigröße. Ein fehlgeschlagener Test kann sowohl auf eine fehlende Datei als auch auf fehlenden Zugriff hinweisen.

### MD5-Prüfung

```bash
s2n md5 0:/GPX/Current.gpx
```

So vergleichst du die Prüfsumme mit einer lokalen Kopie.

```bash
s2n md5 0:/GPX/Current.gpx --file ./Current.gpx
```

Alternativ lässt sich eine bekannte MD5-Summe mit `--expect` vergleichen.

### Download

```bash
s2n get 0:/GPX/Current.gpx ./Current.gpx --fast
```

`--fast` fordert Datenblöcke bis 10 KiB an. Standardmäßig sind es 1 KiB. Das tatsächliche Limit hängt vom Gerät ab.

Bei einem Abbruch bleiben die empfangenen Daten als `.part` und die zugehörigen Metadaten als `.part.json` erhalten. Mit dem folgenden Befehl setzt du einen unterbrochenen Einzelauftrag fort.

```bash
s2n get 0:/GPX/Current.gpx ./Current.gpx --fast --resume
```

Der Download wird erst unter seinem fertigen Dateinamen gespeichert, wenn die MD5-Summe stimmt. Ein bereits vorhandenes Ziel wird nicht überschrieben. Bei einem normalen Einzel-Download muss der lokale Zielordner bereits existieren.

### Upload

```bash
s2n put ./MeineTour.gpx 0:/GPX/MeineTour.gpx
```

Mehrere lokale Dateien lassen sich auch gemeinsam in einen angegebenen Zielordner senden.

```bash
s2n send *.gpx --folder 0:/GPX --on-conflict abort
```

Falls du eine vorhandene Datei ersetzen möchtest, gibt es die Option `--overwrite`. Eine bereits existierende, lesbare Datei wird vor dem Überschreiben gesichert. Nach der Übertragung prüft das Programm Größe und MD5.

**Wichtig:** Systemdateien sind besonders empfindlich. Eine fehlerhafte Änderung kann das Navi unbrauchbar machen. Manche Gerätefehler unterscheiden nicht zuverlässig zwischen einer nicht vorhandenen und einer nicht lesbaren Datei. Lege daher bei wichtigen Daten eine eigene Sicherung an. Schreibaufträge werden nach Verbindungsfehlern nicht automatisch wiederholt.

## 4. Stapelverarbeitung

### Eine Liste mit Dateipfaden

Erstelle eine UTF-8-Textdatei namens `pfade.txt`. Jeder Eintrag steht in einer eigenen Zeile.

```text
0:/GPX/Current.gpx
0:/Garmin/GarminDevice.xml
```

Nun kannst du mit derselben Liste verschiedene Operationen ausführen.

| Befehl | Funktion |
| --- | --- |
| `s2n batch --test pfade.txt` | Jeden Pfad testen und seine Größe abfragen |
| `s2n batch --md5 pfade.txt` | MD5-Summen abfragen |
| `s2n batch --get pfade.txt --fast` | Alle Dateien herunterladen |

### Alle Dateien automatisch herunterladen

```bash
s2n batch --get pfade.txt --fast
```

Standardmäßig wird das Zielverzeichnis `Garmin_Download` im aktuellen Arbeitsverzeichnis angelegt. Der Aufbau der Garmin-Verzeichnisse bleibt erhalten.

| Garmin-Pfad | Lokaler Pfad |
| --- | --- |
| `0:/GPX/Current.gpx` | `Garmin_Download/0/GPX/Current.gpx` |
| `0:/Garmin/GarminDevice.xml` | `Garmin_Download/0/Garmin/GarminDevice.xml` |
| `2:/example/file.txt` | `Garmin_Download/2/example/file.txt` |
| `/example/file.txt` | `Garmin_Download/root/example/file.txt` |

Ein anderes Zielverzeichnis gibst du mit `-o` an.

```bash
s2n batch --get pfade.txt --fast -o ./Garmin_Backup
```

Unterbrochene Dateien werden bei einem erneuten Durchlauf automatisch mit passenden Metadaten fortgesetzt. Bereits vorhandene lokale Dateien werden als `skipped` übersprungen und nicht erneut per MD5 geprüft. Bei einzelnen Fehlern verarbeitet das Programm standardmäßig die nächste Zeile.

### Gemischte Aufträge

Du kannst auch verschiedene Befehle in eine Datei schreiben, zum Beispiel `auftraege.txt`.

```text
# Kommentare und Leerzeilen werden übersprungen
test 0:/GPX/Current.gpx
md5 0:/GPX/Current.gpx
get 0:/GPX/Current.gpx ./Current.gpx --fast --resume
md5 0:/GPX/Current.gpx --file ./Current.gpx
```

Den kompletten Stapel startest du so:

```bash
s2n batch auftraege.txt
```

Bei gemischten Aufträgen sind Pfade mit Leerzeichen in Anführungszeichen zu setzen. Eine reine Pfadliste benötigt dafür keine Anführungszeichen.

### Ergebnisse speichern

```bash
s2n batch --test pfade.txt > ergebnisse.jsonl
s2n batch --get pfade.txt --fast | tee download_ergebnisse.jsonl
```

Pro Auftrag wird ein JSON-Objekt ausgegeben, einschließlich des Erfolgs- oder Fehlerstatus. Die Fortschrittsanzeige und die Zusammenfassung erscheinen weiterhin im Terminal.

Mit `--fail-fast` kannst du den Stapel beim ersten Fehler abbrechen.

## 5. Weitere Funktionen

| Befehl | Funktion |
| --- | --- |
| `s2n status` | Verbindung und letzten Fehler anzeigen |
| `s2n log` | Letzte Dienstmeldungen anzeigen |
| `s2n daemon start` | Hintergrunddienst starten |
| `s2n daemon stop` | Hintergrunddienst beenden |
| `s2n xml` | GarminDevice.xml ausdrücklich abrufen |
| `s2n folders list` | Ordner-Vorlagen anzeigen |
| `s2n list --refresh` | Protokollierte Uploads prüfen |
| `s2n notify "Hallo"` | Testmeldung auf dem Navi senden |
| `s2n settings` | Gespeicherte Einstellungen anzeigen |
| `s2n --help` | Alle CLI-Befehle anzeigen |

Der Dienst wird bei Bedarf gestartet. Er wird nicht automatisch bei der Linux-Anmeldung gestartet. Die Voreinstellungen und Sicherungen liegen normalerweise unter `~/.local/share/send2navi-cli/`.

## 6. Fehler beheben

- Bei Verbindungsproblemen zuerst `s2n status` und `s2n log` aufrufen.
- Bei fehlenden Geräten Bluetooth-Pairing und die Liste mit `s2n devices` prüfen.
- Nach einem abgebrochenen Download denselben Batch-Befehl erneut ausführen.
- Bei Fehlern direkt nach einem Update den alten Dienst beenden und neu starten.
- Bei fehlenden Python-D-Bus-Modulen die Systemabhängigkeiten installieren und System-Python verwenden.

Die vollständige englische Befehlsreferenz liegt im Projekt unter `docs/CLI-reference.md`.

## 7. Aus dem Quellcode installieren

Wenn du das GitHub-Projekt selbst bauen willst, installiere die Systemabhängigkeiten.

```bash
sudo apt install python3 python3-dbus python3-gi gir1.2-glib-2.0 bluez
```

Im entpackten GitHub-Projekt kannst du das Programm unmittelbar mit `./s2n` aufrufen. Die Tests und das Paket lassen sich aus dem Projektordner erstellen.

```bash
/usr/bin/python3 -B -m unittest -v test_app
./build-deb.sh
```

Das gebaute Debian-Paket liegt danach im Ordner `dist/`.

Die automatisierten Tests verwenden simulierte Garmin-Protokollantworten. Die Bluetooth-Verbindung und die tatsächlichen Zugriffsrechte können nur am jeweiligen Gerät überprüft werden.

---

send2Navi CLI ist ein unabhängiges experimentelles Projekt unter der MIT-Lizenz. Es besteht keine Verbindung zum Hersteller Garmin.
