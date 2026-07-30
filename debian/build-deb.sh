#!/bin/sh
# Reproducible native package builder for Ubuntu 24.04 / Linux Mint 22.x.
set -eu

ROOT=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
VERSION=1.97
ARCH=all
BUILD_DIR=${BUILD_DIR:-"$ROOT/build/deb-root"}
OUTPUT_DIR=${OUTPUT_DIR:-"$ROOT/dist"}
SOURCE_DATE_EPOCH=${SOURCE_DATE_EPOCH:-1753880400}
export SOURCE_DATE_EPOCH

rm -rf "$BUILD_DIR"
mkdir -p "$BUILD_DIR/DEBIAN" \
    "$BUILD_DIR/usr/bin" \
    "$BUILD_DIR/usr/lib/python3/dist-packages" \
    "$BUILD_DIR/usr/share/applications" \
    "$BUILD_DIR/usr/share/icons/hicolor/scalable/apps" \
    "$BUILD_DIR/usr/share/remarkable" \
    "$BUILD_DIR/usr/share/doc/remarkable" \
    "$OUTPUT_DIR"

install -m 0644 "$ROOT/debian/control" "$BUILD_DIR/DEBIAN/control"
install -m 0755 "$ROOT/debian/postinst" "$ROOT/debian/postrm" "$BUILD_DIR/DEBIAN/"
install -m 0755 "$ROOT/bin/remarkable" "$BUILD_DIR/usr/bin/remarkable"
cp -a "$ROOT/remarkable" "$ROOT/remarkable_lib" \
    "$BUILD_DIR/usr/lib/python3/dist-packages/"
find "$BUILD_DIR/usr/lib/python3/dist-packages" -type d -name __pycache__ -prune -exec rm -rf '{}' +
cp -a "$ROOT/data/media" "$ROOT/data/ui" "$BUILD_DIR/usr/share/remarkable/"
find "$BUILD_DIR" -type d -exec chmod 0755 '{}' +
find "$BUILD_DIR" -type f -exec chmod 0644 '{}' +
chmod 0755 "$BUILD_DIR/usr/bin/remarkable" "$BUILD_DIR/DEBIAN/postinst" "$BUILD_DIR/DEBIAN/postrm"
install -m 0644 "$ROOT/remarkable.desktop" "$BUILD_DIR/usr/share/applications/remarkable.desktop"
cp -a "$ROOT/data/icons/hicolor/." "$BUILD_DIR/usr/share/icons/hicolor/"
install -m 0644 "$ROOT/data/media/remarkable.svg" \
    "$BUILD_DIR/usr/share/icons/hicolor/scalable/apps/remarkable.svg"
install -m 0644 "$ROOT/LICENSE" "$BUILD_DIR/usr/share/doc/remarkable/copyright"
gzip -n -9 -c "$ROOT/debian/changelog" > "$BUILD_DIR/usr/share/doc/remarkable/changelog.gz"

# Make archive metadata deterministic.
find "$BUILD_DIR" -print0 | xargs -0 touch --no-dereference --date="@$SOURCE_DATE_EPOCH"
dpkg-deb --root-owner-group --build "$BUILD_DIR" "$OUTPUT_DIR/remarkable_${VERSION}_${ARCH}.deb"
