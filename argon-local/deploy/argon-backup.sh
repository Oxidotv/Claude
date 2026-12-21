#!/bin/bash
# ArGON en Rocky: copia diaria de la base de datos y de los archivos privados.
# La base vive en el SSD (/mnt/argon_ssd); la copia va al disco de datos (/mnt/ccsl_data).
# Guarda 30 días. Cada copia se verifica (pg_restore --list) antes de darla por buena.
set -euo pipefail
DEST=/mnt/ccsl_data/backups/argon
KEEP_DAYS=30
STAMP=$(date +%Y%m%d-%H%M)
mkdir -p "$DEST/db" "$DEST/files"

tmp="$DEST/db/.argon-$STAMP.dump"
podman exec argon-db sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > "$tmp"
podman exec -i argon-db pg_restore --list < "$tmp" > /dev/null
mv "$tmp" "$DEST/db/argon-$STAMP.dump"
sha256sum "$DEST/db/argon-$STAMP.dump" | sed "s|$DEST/db/||" > "$DEST/db/argon-$STAMP.dump.sha256"

# Archivos privados (SRT, cue sheets): espejo con copia de lo que cambie o se borre.
rsync -a --delete --backup --backup-dir="$DEST/files-changed/$STAMP" /mnt/argon_ssd/files/ "$DEST/files/current/"

find "$DEST/db" -name 'argon-*.dump*' -mtime +$KEEP_DAYS -delete
find "$DEST/files-changed" -mindepth 1 -maxdepth 1 -type d -mtime +$KEEP_DAYS -exec rm -rf {} + 2>/dev/null || true
echo "copia $STAMP: $(du -h "$DEST/db/argon-$STAMP.dump" | cut -f1)"
