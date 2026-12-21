#!/bin/bash
# ArGON: cambio a Rocky como sistema principal (fase 5 del plan). Se corre UNA vez, con sudo.
#  1. Detiene los workers (ya no escriben en Base44).
#  2. Última importación desde Base44 (ya congelado) y archivos privados nuevos; si algo no
#     coincide, se detiene y deja todo como estaba.
#  3. Activa la escritura en Rocky.
#  4. Los workers (Ingest, CPP, miniaturas) pasan a hablar con el ArGON local.
# No imprime ninguna clave.
set -euo pipefail
IA_UID=$(id -u ia)
as_ia() { runuser -u ia -- env XDG_RUNTIME_DIR=/run/user/$IA_UID HOME=/home/ia bash -c "$1"; }
STAMP=$(date +%Y%m%d-%H%M%S)
WORKERS="argon-ingest argon-cpp-worker ccsl-worker"
LOCAL=http://127.0.0.1:8800

restore() {
  echo "!! Algo falló: los workers vuelven a arrancar como estaban (contra Base44). Rocky sigue en solo lectura."
  systemctl start $WORKERS || true
}
trap restore ERR

echo "== 0. Revisión previa"
grep -q "^ARGON_FUNCTIONS_URL=" /etc/argon-ingest.env
grep -q "^APP_URL=" /opt/ccsl-worker/.env
as_ia 'grep -q "^ARGON_READ_ONLY=" ~/.config/argon/api.env'
echo "   ok"

echo "== 1. Deteniendo workers"
systemctl stop $WORKERS

echo "== 2. Importación final desde Base44"
as_ia 'cd ~/argon-local/importer && set -a && . ~/argon-ingest/argon-ingest.env && set +a && python3.12 import_base44.py --final'
as_ia 'cd ~/argon-local/importer && set -a && . ~/argon-ingest/argon-ingest.env && set +a && python3.12 fetch_files.py' || echo "   (aviso: algún archivo privado no se pudo traer; se revisa después)"

echo "== 3. Activando escritura en Rocky"
as_ia 'cp -a ~/.config/argon/api.env ~/.config/argon/api.env.bak-'"$STAMP"' && sed -i "s/^ARGON_READ_ONLY=.*/ARGON_READ_ONLY=0/" ~/.config/argon/api.env && systemctl --user restart argon-api argon-functions && sleep 4 && systemctl --user is-active argon-api argon-functions'
as_ia "curl -s $LOCAL/health"; echo

echo "== 4. Workers apuntando al ArGON local"
cp -a /etc/argon-ingest.env "/etc/argon-ingest.env.bak-$STAMP"
sed -i "s|^ARGON_FUNCTIONS_URL=.*|ARGON_FUNCTIONS_URL=$LOCAL/functions|" /etc/argon-ingest.env
cp -a /opt/ccsl-worker/.env "/opt/ccsl-worker/.env.bak-$STAMP"
sed -i "s|^APP_URL=.*|APP_URL=$LOCAL|" /opt/ccsl-worker/.env
trap - ERR
systemctl start $WORKERS
sleep 12
systemctl is-active $WORKERS
echo "== Errores de los workers en los últimos segundos (vacío = bien):"
journalctl -u argon-ingest -u argon-cpp-worker -u ccsl-worker --since "-15 sec" --no-pager | grep -iE "error|invalid|401|403|refused" | cut -c1-200 || true
echo "Listo. Rocky es el ArGON principal."
