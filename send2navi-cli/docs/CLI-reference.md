# CLI command reference

Release 0.2.1-6 / CLI 0.2.1-cli6

Use `s2n --help` or `s2n <command> --help` for the installed parser's options. The program must run as a normal user.

## Connection and daemon

| Command | Description |
| --- | --- |
| `s2n devices` | List powered adapters' known Garmin devices and pairing status. |
| `s2n devices --scan` | Brief Bluetooth scan. Pair through the operating system beforehand. |
| `s2n select MAC [--adapter MAC]` | Save the selection of a paired Garmin and optionally its local adapter. |
| `s2n daemon start` | Start the user daemon if it is not running. |
| `s2n daemon stop` | Stop the daemon when no job is active. |
| `s2n daemon run` | Run the daemon in the foreground. |
| `s2n status` | Show connection state, current operation, progress and last error. Starts the daemon if necessary. |
| `s2n log` | Read recent daemon log messages. |

The default data directory is `$XDG_DATA_HOME/send2navi-cli` or `~/.local/share/send2navi-cli`. It contains the selection, configuration, per-device profiles, local control socket, backups and daemon log. The daemon is started on demand rather than automatically at login.

Use an alternative profile directory by placing `--home PATH` before the subcommand. Do not run competing sessions against the same physical device.

## Direct file commands

| Syntax | Result |
| --- | --- |
| `s2n test REMOTE [--wait SECONDS]` | Size probe (Open/Close). |
| `s2n md5 REMOTE [--file LOCAL or --expect HEX] [--wait SECONDS]` | Remote checksum, optionally compared with local file or 32 hexadecimal characters. |
| `s2n get REMOTE LOCAL [--fast] [--resume] [--retries N] [--wait SECONDS]` | Download a file and verify its integrity. |
| `s2n put LOCAL REMOTE [--overwrite] [--wait SECONDS]` | Upload one file to an exact path. |
| `s2n send FILES... [--folder FOLDER] [--name NAME] [--overwrite] [--on-conflict ask/abort/rename] [--wait SECONDS]` | Upload several files or rename a single file. |

Complete remote paths may use numeric volume prefixes such as `0:/` and `2:/`, or a literal absolute path such as `/example/file`. Such paths are transmitted as entered. No wildcard expansion, directory traversal components (`..`) or automatic remote directory enumeration is supported by the direct file commands. It is the device that decides whether a path exists and can be accessed.

For `send`, an explicitly specified full target directory does not require an XML-derived template. Omit `--folder` for the automatic folder rules. `--name` applies only to one file. Local shell globbing, such as `*.gpx`, is supported by the shell itself.

### Download recovery and verification

- The default request block size is 1 KiB. `--fast` requests up to 10 KiB, subject to the device's advertised limit.
- `--wait` controls how long a command waits for an online connection. It is not a per-file transfer timeout.
- `--retries` sets the number of reconnection attempts (0–100, default 32). After three consecutive interruptions without progress the download stops.
- Partial data is kept as `LOCAL.part`, with identity information under `LOCAL.part.json`.
- Use `--resume` to continue a previous attempt. Matching device address, remote path, size and MD5 are required. Older partial files without metadata are kept untouched.
- MD5 is used to detect transfer errors and compare files. It is not cryptographic proof of authenticity.

### Uploads and removal

Uploads are streamed from a local snapshot and checked against the remote size and MD5. Zero-byte uploads and files larger than 8 GiB are rejected by the current implementation.

When an existing readable target is detected, `--overwrite` requests replacement after backing up that target. Backups are created in the device profile's `Sicherungen` folder. There is no reliable backup for an unreadable target, and device errors can be ambiguous. Verify the destination yourself before changing important files.

An interrupted write is not automatically replayed. Inspect the remote result and the local backup before retrying. An interrupted foreground client can leave an already-started daemon job running.

## Batch commands

| Syntax | Behavior |
| --- | --- |
| `s2n batch FILE` | Execute one `test`, `md5`, `get` or `put` command per line. |
| `s2n batch --test FILE` | Probe each literal path in FILE. |
| `s2n batch --md5 FILE` | Request the checksum for each path. |
| `s2n batch --get FILE [-o DIR] [--fast] [--retries N]` | Download each path; preserve volume and directory structure. |
| `s2n batch --fail-fast FILE` | Stop on a failed item. Combine with any batch mode. |

All batch modes support `--wait SECONDS` (default 60). Mixed commands can supply their own `--wait`. Use `-` as FILE to read standard input.

Empty lines and lines beginning with `#` are ignored. In mixed-command mode, quote paths with spaces and use `#` outside quoted fields for comments. In path-list mode, spaces inside the path are literal. Relative local paths are resolved from the current working directory.

In download-list mode, `--output-dir` (short `-o`) defaults to `./Garmin_Download`. Volume `2:/` goes under `2/`; an unprefixed absolute path goes under `root/`. The mode automatically sets resume behavior and creates local directories. Existing regular files are skipped without checking their current MD5.

By default, the next item is processed after an error. A device-selection change aborts the batch. The daemon processes one file job at a time.

### Results and automation

Single direct file commands return formatted JSON. Batch mode produces one JSON object per line, with fields such as `line`, `command`, `path`, `status`, `exit_code`, and `result`, `reason` or `error` where applicable. Download-list mode includes the local path where it was determined.

A representative successful size test looks like this (illustrative values):

```json
{"line":1,"status":"ok","exit_code":0,"command":"test","path":"0:/GPX/Current.gpx","result":{"path":"0:/GPX/Current.gpx","size":42000}}
```

| Direct command/item exit | Meaning |
| --- | --- |
| 0 | Success (or skipped existing file in download-list mode). |
| 1 | Operation failed. |
| 2 | Invalid CLI syntax. |
| 3 | Compared MD5 checksums differ. |
| 4 | `put` target already exists, with no overwrite requested. |
| 130 | Interrupted foreground client. |

The final batch exit code is 0 if all processed items succeeded or were skipped, and 1 if any item failed. Per-item codes remain in the JSON Lines output.

## File inventory and folder rules

| Command | Description |
| --- | --- |
| `s2n xml` | Fetch GarminDevice.xml and update available folder templates. |
| `s2n folders list` | List destination templates. |
| `s2n folders inventory` | Show known device XML folder inventory. |
| `s2n folders add 0:/GPX --ext gpx` | Add or update a custom template. |
| `s2n folders remove 0:/GPX` | Remove or hide a template. |
| `s2n folders reset` | Restore XML-derived folder rules by removing custom overrides. |
| `s2n list [--refresh]` | Display CLI-recorded uploads. Refresh checks their presence. |
| `s2n delete REMOTE... [--yes]` | Delete only paths recorded as CLI uploads, after attempting a backup. |

## Notifications and settings

```bash
s2n settings
s2n settings --notifications on --duration 3
s2n notify "Transfer complete" --title "send2Navi"
s2n settings --notify-upload on
```

Notification duration is configurable from 1 to 60 seconds. Delivery and display depend on firmware support. Settings also expose legacy options for automatic folder mode and batch mode; the separate `s2n batch ...` command does not require enabling them.

## Compatibility and support

The implementation was developed for the DriveSmart 66 with Linux BlueZ. Other models require testing. The included automated tests use simulated protocol exchanges and do not claim physical Bluetooth validation.
