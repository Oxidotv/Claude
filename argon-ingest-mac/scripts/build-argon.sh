#!/bin/bash
# Compila ArGON para macOS y crea "build/ArGON.app" (Apple Silicon + Intel).
# Firma ad hoc para uso interno (sin cuenta de Apple Developer). Ver README.
set -euo pipefail
cd "$(dirname "$0")/.."

swift build -c release --arch arm64 --arch x86_64 --product ArgonApp
BIN="$(swift build -c release --arch arm64 --arch x86_64 --show-bin-path)/ArgonApp"

APP="build/ArGON.app"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$BIN" "$APP/Contents/MacOS/ArgonApp"
cp Resources/ArGON-Info.plist "$APP/Contents/Info.plist"

codesign --force --deep --options runtime --sign - "$APP"
echo "Listo: $APP"
