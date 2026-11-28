#!/bin/bash
# Compila ArGON Ingest y crea "build/ArGON Ingest.app" (Apple Silicon + Intel).
# Requiere Xcode (o las Command Line Tools) en un Mac. No necesita cuenta de Apple Developer:
# la app se firma "ad hoc" para uso interno. Para distribuirla sin avisos hace falta firmar y
# notarizar con una cuenta de Apple Developer (ver README).
set -euo pipefail
cd "$(dirname "$0")/.."

swift build -c release --arch arm64 --arch x86_64
BIN="$(swift build -c release --arch arm64 --arch x86_64 --show-bin-path)/ArgonIngest"

APP="build/ArGON Ingest.app"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$BIN" "$APP/Contents/MacOS/ArgonIngest"
cp Resources/Info.plist "$APP/Contents/Info.plist"

# Firma ad hoc (uso interno). Con cuenta de desarrollador: --sign "Developer ID Application: ..."
codesign --force --deep --options runtime --sign - "$APP"

echo "Listo: $APP"
echo "Primera apertura en otro Mac: clic derecho › Abrir (o Ajustes del Sistema › Privacidad y seguridad › Abrir igualmente)."
