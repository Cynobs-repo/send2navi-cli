# Preparing a GitHub release

This source tree is ready for a new repository. It does not contain a Git remote, a repository account, device data or generated packages.

## Repository setup

Create an empty repository on your own GitHub account, for example `send2navi-cli`. The English README and the MIT license are already included. Avoid initializing a separate README or license on the remote if the local content will be pushed as the first commit.

From the extracted project directory, initialize and push the source.

```bash
git init -b main
git add .
git commit -m "Initial send2Navi CLI 0.2.1-6 release"
git remote add origin https://github.com/YOUR-USERNAME/send2navi-cli.git
git push -u origin main
```

Replace YOUR-USERNAME with your GitHub account name. Keep git authentication local to your machine. Check that the README, license, tests and hidden `.github` directory appear in the repository.

You can use the following repository description.

> Lightweight Linux CLI and Bluetooth daemon for Garmin navigation devices, with verified file transfers, resumable downloads and batch jobs.

Suggested repository topics include `garmin`, `linux`, `bluetooth`, `python`, `cli`, `batch-processing`.

## Package release

1. Run the tests and package build.

   ```bash
   /usr/bin/python3 -B -m unittest -v test_app
   ./build-deb.sh
   ```

2. Check the package metadata and checksum.

   ```bash
   dpkg-deb --info dist/send2navi-cli_0.2.1-6_all.deb
   sha256sum dist/send2navi-cli_0.2.1-6_all.deb
   ```

3. Create a GitHub release with a tag such as `v0.2.1-6` and the matching changelog entry. Attach the Debian package as a release asset. GitHub generates source-code ZIP and tar archives automatically.

The CI workflow runs the simulated tests, creates a Debian package and uploads it as an Actions artifact. It does not automatically publish a release or alter repository settings.

The Debian maintainer contact is inherited from the earlier package (`Simon <simon@localhost>`). Replace the local placeholder with a real public project contact if you want to publish that metadata. Keep the original copyright notice in the MIT license.
