#!/bin/bash
# ArGON en Caddy, paso 2: sin HTTP/3 (UDP) en :8443; SELinux solo permite ese puerto por TCP.
set -euo pipefail
CF=/etc/caddy/Caddyfile
if ! grep -q "servers :8443" $CF; then
  cp -a $CF $CF.antes-argon-h3-$(date +%Y%m%d-%H%M%S)
  sed -i 's/^\tskip_install_trust$/\tskip_install_trust\n\n\t# ArGON local: HTTP\/1.1 y HTTP\/2 en :8443 (SELinux no permite UDP en ese puerto)\n\tservers :8443 {\n\t\tprotocols h1 h2\n\t}/' $CF
fi
sed -n 4,13p $CF
caddy validate --config $CF --adapter caddyfile 2>&1 | tail -1
systemctl reload caddy || systemctl restart caddy
sleep 2
systemctl is-active caddy
ss -ltn | grep -E ':443 |:8443 ' || true
echo LISTO
