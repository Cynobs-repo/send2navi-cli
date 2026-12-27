send2Navi CLI 0.2.1-cli6 für Linux mit BlueZ
GarminDevice.xml nur bei Bedarf mit s2n xml laden. s2n log zeigt die letzten Ereignisse.
Als normaler Benutzer ausführen. Gerät vorher mit BlueZ koppeln.
Die Desktop-Version vollständig beenden, auch deren Dienst.
CLI-Profil und Sicherungen unter ~/.local/share/send2navi-cli/
Der Dienst startet bei Bedarf, merkt sich die Auswahl und verbindet erneut.
Kein automatischer Start bei der Anmeldung. Status startet den Dienst ebenfalls.
s2n devices
s2n select AA:BB:CC:DD:EE:FF
s2n status
s2n test 0:/GPX/Current.gpx
s2n get 0:/GPX/Current.gpx ./Kopie.gpx --fast
s2n md5 0:/GPX/Current.gpx --file ./Kopie.gpx
s2n put ./Tour.gpx 0:/GPX/Urlaub.gpx
s2n daemon stop
test, md5, get und put akzeptieren vollständige Pfade mit numerischem Laufwerk (z. B. 2:/var/garmin/datei) oder absolute Pfade (/etc/fstab). Pfade werden unverändert an das Navi gesendet.
Ob das Garmin den Pfad unterstützt und Zugriff erlaubt, entscheidet das Gerät.
send --folder akzeptiert vollständige Zielordner unabhängig von Vorlagen. Ohne vollständigen Ordner bleiben automatische Zuordnung und Vorlagen wie bisher.
delete ist weiterhin nur für eigene protokollierte Uploads verfügbar. Exakte Schreibweise des Pfades verwenden.
Keine Platzhalter. Leerzeichen mit Anführungszeichen schützen.
get benötigt ein neues Ziel. Bei Verbindungsverlust setzt der Dienst am letzten vollständigen Block fort.
--retries N (Standard 32, 0 deaktiviert), Abbruch nach drei Fehlern ohne Fortschritt.
Mit --resume können .part und .part.json aus dieser Version weiterverwendet werden.
Bei veränderter Größe, MD5 oder Geräte-ID wird die Wiederaufnahme verweigert.
Alte .part-Dateien ohne Metadaten bleiben unangetastet; ein neues Ziel wählen.
Nur ein vollständiger MD5-geprüfter Download wird als Zieldatei abgelegt.
put und send prüfen Größe und MD5. --overwrite sichert zuvor lesbare bestehende Dateien.
Beim Schreiben in Systemverzeichnisse kann eine falsche Datei das Gerät unbrauchbar machen.
Falls das Gerät das Ziel nicht zum Lesen öffnen kann, ist ein vorhandenes Ziel möglicherweise nicht erkennbar.
Schreibvorgänge werden bei Verbindungsverlust nicht automatisch wiederholt.
Bei Verbindungsabbruch Ziel prüfen. Strg+C beendet nur den Client.
test fragt nur die Größe ab. Ein Fehler kann auch fehlenden Zugriff bedeuten.
md5 ohne Option zeigt die Gerätesumme, --expect vergleicht mit 32 Hexzeichen.
Exit 0 Erfolg, 1 Fehler, 2 Syntax, 3 MD5 abweichend, 4 put-Ziel vorhanden.
Stapelverarbeitung:
  s2n batch auftraege.txt
  s2n batch --fail-fast auftraege.txt
  s2n batch --test pfade.txt > ergebnisse.jsonl
  s2n batch --md5 pfade.txt > md5.jsonl
  s2n batch --get pfade.txt --fast > download.jsonl
  s2n batch --get pfade.txt --fast --output-dir ./Garmin_Backup
  s2n batch --test - < pfade.txt
Gemischte UTF-8-Textdatei, je Zeile ein Befehl, optional mit s2n davor:
  # Kommentar
  test 2:/var/garmin/appdata/Garmin/GarminDevice.xml
  md5 0:/GPX/Current.gpx
  get 0:/GPX/Current.gpx ./Kopie.gpx --fast
  put "./Meine Tour.gpx" 0:/GPX/Tour.gpx
  md5 0:/GPX/Tour.gpx --file "./Meine Tour.gpx"
Bei --test, --md5 und --get steht je Zeile nur der vollständige Pfad (Leerzeichen im Pfad sind erlaubt).
Mit --get werden lokale Unterordner automatisch erstellt. Das Standardziel ist ./Garmin_Download.
Beispiel: 2:/etc/fstab -> Garmin_Download/2/etc/fstab; /etc/fstab -> Garmin_Download/root/etc/fstab.
Bereits vorhandene lokale Dateien werden als "skipped" gemeldet und nicht erneut geprüft oder überschrieben.
Teildateien mit gültigen Metadaten werden automatisch fortgesetzt. Derselbe Befehl kann erneut ausgeführt werden.
--get unterstützt --fast, --retries N (Standard 32) und -o/--output-dir VERZEICHNIS.
Ein symbolischer Link unter dem Zielverzeichnis wird nicht als Downloadziel verwendet.
Gemischte Befehle mit Leerzeichen in Dateinamen in Anführungszeichen setzen.
Kommentare beginnen mit #; Zeilen mit # am Anfang und Leerzeilen werden übersprungen.
Lokale relative Pfade beziehen sich auf das aktuelle Arbeitsverzeichnis.
Ausgabe: pro Auftrag ein JSON-Objekt auf einer Zeile, Fortschritt und Zusammenfassung auf stderr.
Ein Fehler beendet den Stapel nur mit --fail-fast; ein Gerätewechsel beendet ihn immer.
Exit 0 wenn alle Aufträge erfolgreich oder übersprungen waren, sonst 1; pro Zeile der ursprüngliche Exitcode.
Mehrere lokale Dateien in denselben Zielordner:
  s2n send *.gpx --folder 2:/var/garmin/appdata/GPX --on-conflict abort
Weitere Befehle mit s2n --help und s2n BEFEHL --help.
Quellcode und Test unter /usr/lib/send2navi-cli, Test mit python3 -m unittest test_app.AppTests.test_cli
