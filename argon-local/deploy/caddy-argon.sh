#!/bin/bash
# Añade a Caddy el sitio de ArGON local en https://192.168.2.2:8443 (solo red local).
set -euo pipefail
CF=/etc/caddy/Caddyfile
STAMP=$(date +%Y%m%d-%H%M%S)
if grep -q "ArGON local (fase 1)" $CF; then
  echo "El sitio de ArGON ya está en el Caddyfile"
else
  cp -a $CF $CF.antes-argon-$STAMP
  cat >> $CF <<'EOF'

# >>> ArGON local (fase 1): la app y la API compatible con Base44. Solo red local.
https://192.168.2.2:8443 {
	tls internal

	route {
		@outside not remote_ip 192.168.2.0/24 10.10.10.0/24 127.0.0.1/8
		respond @outside 403

		# Estas cabeceras solo las pone Caddy: se quitan las que mande el visitante.
		request_header -Base44-Service-Authorization
		request_header -Base44-Api-Url
		request_header -Base44-App-Id
		request_header -Base44-State
		request_header -X-Data-Env

		handle /api/apps/* {
			reverse_proxy 127.0.0.1:8800
		}
		handle {
			request_header Base44-App-Id 6af495c77205808389eabdd8
			request_header Base44-Api-Url http://127.0.0.1:8800
			reverse_proxy 127.0.0.1:3000
		}
	}

	header {
		X-Content-Type-Options nosniff
		Referrer-Policy same-origin
		X-Frame-Options SAMEORIGIN
		-Server
	}
}
# <<< ArGON local
EOF
fi
echo "== Validar"
caddy validate --config $CF --adapter caddyfile 2>&1 | tail -2
echo "== Firewall: puerto 8443"
firewall-cmd -q --permanent --add-port=8443/tcp && firewall-cmd -q --reload
firewall-cmd --list-ports
echo "== Recargar Caddy"
systemctl reload caddy
sleep 2
systemctl is-active caddy
echo "LISTO. Deshacer: cp $CF.antes-argon-$STAMP $CF && systemctl reload caddy"
