"""Configuración del servicio. Se lee de variables de entorno (en Rocky: /etc/argon-ingest.env,
cargado por systemd). Nunca se guardan claves en el repositorio."""

import os
from dataclasses import dataclass


@dataclass
class Config:
    # Base de las funciones de backend de ArGON, p. ej. https://<dominio-argon>/functions
    # El nombre de la función se añade al final: <base>/ingestReport
    argon_functions_url: str = ""
    # Misma clave que ya usa el worker (secreto CCSL_WORKER_KEY en ArGON). Cabecera X-Worker-Key.
    worker_key: str = ""
    # Raíz de las carpetas de proyecto en Rocky: <media_root>/<server_folder>/...
    media_root: str = "/mnt/media"
    # Token compartido de la red local para la app de Mac (Authorization: Bearer ...).
    ingest_token: str = ""
    # Dónde escucha la API local (detrás del HTTPS de Rocky).
    listen_host: str = "127.0.0.1"
    listen_port: int = 8790
    # Segundos sin cambios para dar por terminada una entrega de Media Shuttle.
    inbox_settle_seconds: int = 120
    inbox_poll_seconds: int = 60
    # Mapa server_folder -> project_id cuando no se puede pedir a ArGON (pruebas/offline).
    request_timeout: int = 60
    # API local de ArGON en Rocky (argon-api): valida la sesión de quien sube desde el navegador
    # o desde la app de Mac. Vacío = solo se acepta el token de ingesta.
    argon_local_api: str = ""
    argon_app_id: str = ""
    # ArGON en Base44 (nube): sus sesiones solo pueden LEER subtítulos de 04-SUBS, y solo
    # desde estas páginas (el navegador del operador en la red de la oficina).
    argon_cloud_api: str = "https://base44.app"
    argon_cloud_origins: tuple = ("https://oqc.base44.app",)

    @classmethod
    def from_env(cls) -> "Config":
        env = os.environ.get
        return cls(
            argon_functions_url=env("ARGON_FUNCTIONS_URL", "").rstrip("/"),
            worker_key=env("ARGON_WORKER_KEY", ""),
            media_root=env("ARGON_MEDIA_ROOT", "/mnt/media"),
            ingest_token=env("ARGON_INGEST_TOKEN", ""),
            listen_host=env("ARGON_INGEST_HOST", "127.0.0.1"),
            listen_port=int(env("ARGON_INGEST_PORT", "8790")),
            inbox_settle_seconds=int(env("ARGON_INBOX_SETTLE", "120")),
            inbox_poll_seconds=int(env("ARGON_INBOX_POLL", "60")),
            request_timeout=int(env("ARGON_REQUEST_TIMEOUT", "60")),
            argon_local_api=env("ARGON_LOCAL_API", "").rstrip("/"),
            argon_app_id=env("ARGON_APP_ID", ""),
            argon_cloud_api=env("ARGON_CLOUD_API", "https://base44.app").rstrip("/"),
            argon_cloud_origins=tuple(o.strip().rstrip("/") for o in env("ARGON_CLOUD_ORIGINS", "https://oqc.base44.app").split(",") if o.strip()),
        )
