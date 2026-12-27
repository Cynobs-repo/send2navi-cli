# send2Navi CLI

A lightweight Linux command-line tool for transferring and inspecting files on compatible Garmin navigation devices over Bluetooth.

**0.2.1-6** · Linux / BlueZ · Python 3.10+ · MIT

[German user guide](docs/README.de.md) · [Command reference](docs/CLI-reference.md) · [Changelog](CHANGELOG.md)

## Why send2Navi CLI?

Keep a persistent connection to your Garmin and work from a terminal or shell script. There is no graphical interface or mandatory desktop application.

- Select a paired device once and let the user daemon reconnect as needed.
- Upload and download files using explicit device paths.
- Probe a path for its file size, or request and compare the device's MD5 checksum.
- Resume interrupted downloads with matching device/file metadata.
- Process a list of paths or mixed commands in sequence, with JSON Lines results.
- Download whole lists while preserving their remote directory structure.

The project was developed around the **Garmin DriveSmart 66**. Other Garmin models and firmware versions may expose different functionality. Compatibility is determined by the device and its protocol support. This is an independent, experimental project with no affiliation with Garmin. The existing CLI help and several diagnostic messages are in German. The command names and JSON field names are English.

> Work with your own paired device. Back up important data first. Writes to system locations can make a navigation device unusable. Device permissions and firmware constraints still apply.

## Installation

### Option A — Debian package

On Debian-family Linux distributions, including Ubuntu and KDE neon, download the matching package from the repository's Releases area (when published), then install from the directory containing it.

```bash
sudo apt install ./send2navi-cli_0.2.1-6_all.deb
s2n --version
```

The package declares the system dependencies. Its executable is installed as `s2n`.

When updating an existing installation, stop the running daemon first.

```bash
s2n daemon stop
sudo apt install ./send2navi-cli_0.2.1-6_all.deb
```

### Option B — Run from source

Install the native Linux dependencies.

```bash
sudo apt install python3 python3-dbus python3-gi gir1.2-glib-2.0 bluez
```

Run the following commands in the extracted or cloned repository directory.

```bash
./s2n --version
./s2n --help
```

Use the system Python interpreter so that the distribution's D-Bus bindings are available. All examples below use the installed `s2n` command. In the source checkout, use `./s2n` instead.

Run file operations as a normal user. Only system package installation requires elevated privileges.

## Connect your Garmin

1. Enable Bluetooth on Linux and on the Garmin.
2. Pair the device using the operating system's Bluetooth settings, such as KDE Plasma's Bluetooth settings.
3. List the available Garmin devices.

   ```bash
   s2n devices
   ```

   You can scan for nearby devices with the following command.

   ```bash
   s2n devices --scan
   ```

4. Select the paired Garmin using the MAC address returned by the command. The address below is a placeholder.

   ```bash
   s2n select AA:BB:CC:DD:EE:FF
   s2n status
   ```

The daemon remembers the selection and connects in the background. Subsequent file commands wait for the connection if necessary.

If multiple Bluetooth adapters are available, use `--adapter <local-adapter-MAC>` with `select`. Stop any other Garmin desktop tool using the same Bluetooth service before starting a separate session.

## Quick start

| Task | Command |
| --- | --- |
| Connection status | `s2n status` |
| Probe a file and get its size | `s2n test 0:/GPX/Current.gpx` |
| Request device MD5 | `s2n md5 0:/GPX/Current.gpx` |
| Download a GPX file | `s2n get 0:/GPX/Current.gpx ./Current.gpx` |
| Compare MD5 with a local file | `s2n md5 0:/GPX/Current.gpx --file ./Current.gpx` |
| Upload a local GPX file | `s2n put ./MyTrip.gpx 0:/GPX/MyTrip.gpx` |
| Download every path in a list | `s2n batch --get paths.txt --fast` |
| Last daemon messages | `s2n log` |

### Probe a path

```bash
s2n test 0:/GPX/Current.gpx
```

The command opens and immediately closes the remote file and returns its size. It does not read the file contents, and an error may mean that the file is absent or that access is unavailable.

### Download and verify

```bash
s2n get 0:/GPX/Current.gpx ./Current.gpx --fast --resume
s2n md5 0:/GPX/Current.gpx --file ./Current.gpx
```

The complete download is published at the requested destination only after the checksum verification succeeds. The daemon keeps partial data and metadata when a connection breaks. The next attempt can resume from the last completed block if the device, file size and MD5 still match.

The target directory must already exist for an explicit `get` command. A completed local file is never silently overwritten.

### Upload a file

```bash
s2n put ./MyTrip.gpx 0:/GPX/MyTrip.gpx
```

For several local files, specify a full remote target directory.

```bash
s2n send *.gpx --folder 0:/GPX --on-conflict abort
```

Use `--overwrite` only when you intend to replace existing data. The program attempts a backup of an existing readable target before writing, and verifies the uploaded file's size and MD5. Some device errors do not reliably distinguish missing files from unreadable files, so do not depend on the existence probe as your only backup.

## Batch processing

Batch jobs run one at a time on the same user daemon. The command accepts either a plain list of remote file paths or a file containing individual commands.

### Plain path list

Create a UTF-8 text file called `paths.txt` containing one path per line.

```text
0:/GPX/Current.gpx
0:/Garmin/GarminDevice.xml
```

Choose the operation you want to perform.

```bash
s2n batch --test paths.txt
s2n batch --md5 paths.txt
s2n batch --get paths.txt --fast
```

The download mode automatically creates local folders and separates different device volumes. For example, `0:/GPX/Current.gpx` is saved as `Garmin_Download/0/GPX/Current.gpx`. An accepted absolute path without a volume prefix is stored below `Garmin_Download/root/`.

Use this command to choose a different destination.

```bash
s2n batch --get paths.txt --fast -o ./Garmin_Backup
```

Rerun the same command after an interruption. Partial files with matching metadata are resumed. Existing completed files are marked `skipped` with no further checksum validation or overwrite. The batch also rejects symbolic links within its local destination tree.

### Mixed commands

Create a text file called `jobs.txt`.

```text
# An optional comment
test 0:/GPX/Current.gpx
md5 0:/GPX/Current.gpx
get 0:/GPX/Current.gpx ./Current.gpx --fast --resume
md5 0:/GPX/Current.gpx --file ./Current.gpx
```

Run the batch file with this command.

```bash
s2n batch jobs.txt
```

Quote local or remote paths containing spaces in mixed-command files. In plain path lists, each line is already a literal path and does not require quoting.

### Save and process results

Batch mode writes one JSON object per operation to standard output. Progress and the final summary use standard error.

```bash
s2n batch --test paths.txt > checks.jsonl
s2n batch --get paths.txt --fast | tee downloads.jsonl
```

Use the following option to stop on the first failure.

```bash
s2n batch --get paths.txt --fail-fast
```

You can also supply a plain list through standard input.

```bash
s2n batch --test - < paths.txt
```

See the [command reference](docs/CLI-reference.md) for all options and exit codes.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| No Garmin listed | Device pairing, Bluetooth power and `s2n devices --scan`. |
| Connection drops | `s2n status` and `s2n log` show the state and last errors. |
| Interrupted download | Rerun with `--resume`, or rerun the same `batch --get` command. |
| Path probe fails | Check that the exact path is supported by your model and firmware. |
| Old daemon still running after an update | Run `s2n daemon stop`, then `s2n daemon start`. |
| Python D-Bus bindings missing | Install the system dependencies and use `/usr/bin/python3`. |

For additional help and the full command list, use `s2n --help` or `s2n <command> --help`.

## Build and test

From the repository directory, run the simulated-device unit tests and build a package.

```bash
/usr/bin/python3 -B -m unittest -v test_app
./build-deb.sh
```

The package is written to `dist/send2navi-cli_0.2.1-6_all.deb`. Building requires `dpkg-deb` and does not require root privileges. Continuous integration is configured to perform the same tests and produce a package artifact on GitHub Actions. See the [release checklist](docs/PUBLISHING.md) if you are publishing your own GitHub repository.

Tests use a simulated Garmin peer and protocol messages. Real Bluetooth connectivity and compatibility with other firmware require separate hardware testing.

## License and credits

The original MIT license and copyright notice are retained in [LICENSE](LICENSE). Contributions are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md).

Garmin and DriveSmart are trademarks of their respective owner.
