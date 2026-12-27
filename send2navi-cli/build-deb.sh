#!/bin/sh
# Build the Debian package without root privileges.
set -eu
project_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
output_dir=${1:-"$project_dir/dist"}
mkdir -p "$output_dir"
output_dir=$(CDPATH= cd -- "$output_dir" && pwd)
stage=$(mktemp -d)
chmod 0755 "$stage"
trap 'rm -rf -- "$stage"' EXIT HUP INT TERM
install -d "$stage/DEBIAN" "$stage/usr/bin" "$stage/usr/lib/send2navi-cli" "$stage/usr/share/doc/send2navi-cli"
install -m 0644 "$project_dir/packaging/control" "$stage/DEBIAN/control"
install -m 0755 "$project_dir/packaging/s2n" "$stage/usr/bin/s2n"
install -m 0755 "$project_dir/start.py" "$stage/usr/lib/send2navi-cli/start.py"
install -m 0644 "$project_dir/LICENSE" "$project_dir/README.txt" "$project_dir/test_app.py" "$stage/usr/lib/send2navi-cli/"
cp -R "$project_dir/send2navi" "$stage/usr/lib/send2navi-cli/"
find "$stage" -type d -name __pycache__ -prune -exec rm -rf {} +
find "$stage" -type f \( -name '*.pyc' -o -name '*.pyo' \) -delete
install -m 0644 "$project_dir/README.md" "$project_dir/CHANGELOG.md" "$project_dir/LICENSE" "$stage/usr/share/doc/send2navi-cli/"
install -m 0644 "$project_dir/docs/README.de.md" "$project_dir/docs/CLI-reference.md" "$stage/usr/share/doc/send2navi-cli/"
version=$(awk -F ': ' '$1 == "Version" { print $2 }' "$project_dir/packaging/control")
architecture=$(awk -F ': ' '$1 == "Architecture" { print $2 }' "$project_dir/packaging/control")
package="$output_dir/send2navi-cli_${version}_${architecture}.deb"
dpkg-deb --root-owner-group --build "$stage" "$package"
printf '%s\n' "$package"
