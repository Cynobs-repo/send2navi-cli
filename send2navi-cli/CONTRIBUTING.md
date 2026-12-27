# Contributing

Please include your Garmin model, firmware version, Linux distribution and the output of `s2n --version` in compatibility reports.

## Local development

Run the simulated-device tests from the project directory.

```bash
/usr/bin/python3 -B -m unittest -v test_app
./build-deb.sh
```

The tests exercise the daemon's job handling and simulated protocol frames without a physical Garmin. Real Bluetooth and firmware-specific behavior require separate hardware testing.

Keep changes focused. Verify file-path handling, checksum checks and connection recovery when touching transfers. Writing to a navigation device may change its configuration or damage its software. Use disposable test files and appropriate backups on your own hardware.

Avoid committing local downloads, device addresses, logs, personal routes, Garmin firmware, maps or other private files. The repository should contain the CLI source, tests and documentation only.
