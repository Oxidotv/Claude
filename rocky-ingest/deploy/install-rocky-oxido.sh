#!/bin/bash
# Instalación de ArGON Ingest en el Rocky de OXIDO (192.168.2.2). Ejecutar UNA vez:
#     sudo bash ~/argon-ingest/deploy/install-rocky-oxido.sh
#
# Qué hace (y nada más):
#   1. Copia el servicio a /opt/argon-ingest y la configuración a /etc/argon-ingest.env
#      (las claves ya fueron generadas en ~/argon-ingest/argon-ingest.env; no se muestran).
#   2. Crea dos servicios systemd que corren como el usuario "ia":
#        argon-ingest  (API local 127.0.0.1:8790 + bandeja de Media Shuttle)
#        argon-tusd    (subidas reanudables 127.0.0.1:8080)
#   3. Añade a Caddy DOS rutas solo para la red local: /files/ (subidas) y /ingest/ (API).
#      Hace copia del Caddyfile, valida antes de recargar y, si algo falla, restaura la copia.
# No toca ccsl-worker, ni sus claves, ni las rutas existentes de Caddy (thumbs, cast, vision…).
#
# Para deshacerlo:  sudo bash ~/argon-ingest/deploy/install-rocky-oxido.sh --uninstall
set -euo pipefail

SRC=/home/ia/argon-ingest
DEST=/opt/argon-ingest
ENV=/etc/argon-ingest.env
CADDY=/etc/caddy/Caddyfile
UPLOADS=/mnt/ccsl_data/projects/.tus-uploads
MARK="# >>> ArGON Ingest"
END="# <<< ArGON Ingest"

[ "$(id -u)" = 0 ] || { echo "Ejecuta con sudo"; exit 1; }

if [ "${1:-}" = "--uninstall" ]; then
  systemctl disable --now argon-tusd argon-ingest 2>/dev/null || true
  rm -f /etc/systemd/system/argon-tusd.service /etc/systemd/system/argon-ingest.service
  systemctl daemon-reload
  if grep -q "$MARK" "$CADDY"; then
    cp -a "$CADDY" "$CADDY.antes-quitar-ingest"
    sed -i "/$MARK/,/$END/d" "$CADDY"
    caddy validate --config "$CADDY" --adapter caddyfile && systemctl reload caddy
  fi
  echo "ArGON Ingest desinstalado. Archivos de proyecto y /opt/argon-ingest se conservan."
  exit 0
fi

echo "== 1. Copiando servicio y configuración"
install -d -m 755 "$DEST" "$DEST/bin"
rm -rf "$DEST/argon_ingest"
cp -r "$SRC/argon_ingest" "$DEST/"
install -m 755 "$SRC/bin/tusd" "$DEST/bin/tusd"
install -m 600 -o root -g root "$SRC/argon-ingest.env" "$ENV"
restorecon -R "$DEST" "$ENV" 2>/dev/null || true
install -d -m 750 -o ia -g ia "$UPLOADS"

echo "== 2. Servicios systemd"
cat > /etc/systemd/system/argon-ingest.service <<'UNIT'
[Unit]
Description=ArGON Ingest (OXIDO) - recepción de archivos de proyecto (API local + bandeja Media Shuttle)
After=network-online.target remote-fs.target
Wants=network-online.target
RequiresMountsFor=/mnt/ccsl_data

[Service]
Type=simple
User=ia
Group=ia
EnvironmentFile=/etc/argon-ingest.env
WorkingDirectory=/opt/argon-ingest
ExecStart=/usr/bin/python3 -m argon_ingest serve
Restart=on-failure
RestartSec=5
UMask=0022
NoNewPrivileges=yes
PrivateTmp=yes

[Install]
WantedBy=multi-user.target
UNIT

cat > /etc/systemd/system/argon-tusd.service <<'UNIT'
[Unit]
Description=ArGON Ingest (OXIDO) - subidas reanudables (tusd)
After=argon-ingest.service
Requires=argon-ingest.service
RequiresMountsFor=/mnt/ccsl_data

[Service]
Type=simple
User=ia
Group=ia
ExecStart=/opt/argon-ingest/bin/tusd -host 127.0.0.1 -port 8080 -base-path /files/ \
  -upload-dir /mnt/ccsl_data/projects/.tus-uploads -behind-proxy \
  -hooks-http http://127.0.0.1:8790/hooks/tusd -hooks-enabled-events pre-create,post-finish \
  -hooks-http-forward-headers Authorization
Restart=on-failure
RestartSec=5
UMask=0022
NoNewPrivileges=yes
PrivateTmp=yes

[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable --now argon-ingest argon-tusd

echo "== 3. Caddy: rutas /files/ y /ingest/ (solo red local)"
if ! grep -q "$MARK" "$CADDY"; then
  BACKUP="$CADDY.antes-ingest-$(date +%Y%m%d-%H%M%S)"
  cp -a "$CADDY" "$BACKUP"
  python3 - "$CADDY" "$MARK" "$END" <<'PY'
import sys
path, mark, end = sys.argv[1:4]
text = open(path).read()
anchor = "respond @outside 403\n"
if anchor not in text:
    sys.exit("No encuentro la regla de red local en el Caddyfile; no se modifica.")
block = f"""
		{mark}: subidas desde la app de Mac (solo red local; va ANTES de la regla de solo lectura)
		handle /files/* {{
			reverse_proxy 127.0.0.1:8080 {{
				flush_interval -1
				transport http {{
					read_timeout 1h
					write_timeout 1h
				}}
			}}
		}}
		handle_path /ingest/* {{
			reverse_proxy 127.0.0.1:8790
		}}
		{end}
"""
open(path, "w").write(text.replace(anchor, anchor + block, 1))
PY
  if caddy validate --config "$CADDY" --adapter caddyfile >/dev/null 2>&1; then
    systemctl reload caddy
    echo "Caddy recargado (copia de seguridad: $BACKUP)"
  else
    cp -a "$BACKUP" "$CADDY"
    echo "La validación de Caddy falló: se restauró la copia. Detalle:"
    caddy validate --config "$BACKUP" --adapter caddyfile || true
    exit 1
  fi
else
  echo "Caddy ya tenía las rutas de ArGON Ingest"
fi

echo "== 4. Comprobación"
sleep 2
systemctl is-active argon-ingest argon-tusd caddy
curl -sk -o /dev/null -w "health: %{http_code}\n" https://192.168.2.2/ingest/health
echo "Listo. Token para la app de Mac: está en $ENV (ARGON_INGEST_TOKEN)."
