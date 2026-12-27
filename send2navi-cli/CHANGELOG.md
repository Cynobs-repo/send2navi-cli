# Changelog

## 0.2.1-6 (CLI version 0.2.1-cli6)

- Download a plain-text file list with `batch --get`.
- Preserve volume names and the remote directory structure in the local destination.
- Resume partial downloads automatically and skip existing local files.
- Keep per-item JSONL results and a separate summary.

## Earlier CLI revisions

- Persistent user daemon and reconnect handling over Bluetooth.
- Single-file read, write, size probe and device MD5 operations.
- Verified uploads and downloads.
- Literal complete device paths.
- Batch execution of file commands, size probes and MD5 requests.

This repository contains the complete 0.2.1-6 source snapshot. Packaging and public-facing documentation have been prepared without changing the existing CLI commands or Bluetooth protocol.
