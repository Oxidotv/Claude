"""Uso:
  python3 -m argon_ingest serve                 API local + vigilancia de 00-INBOX
  python3 -m argon_ingest projects              lista los proyectos con carpeta en Rocky
  python3 -m argon_ingest inbox [--once]        procesa las entregas de Media Shuttle
  python3 -m argon_ingest init <project_id>     crea la estructura de carpetas del proyecto
  python3 -m argon_ingest rescan <project_id>   registra archivos copiados a mano
  python3 -m argon_ingest verify <project_id>   fixity: recalcula los SHA-256 del proyecto
"""

import json
import logging
import sys
import threading
import time

from .api import serve
from .argon import ArgonClient
from .config import Config
from .processor import Ingest

log = logging.getLogger("argon_ingest")


def inbox_loop(ingest, config, once=False):
    while True:
        for project_id in list(ingest.projects(refresh=True)):
            try:
                for result in ingest.process_inbox(project_id):
                    log.info("inbox %s: %s", project_id, result)
            except Exception:  # noqa: BLE001 - un proyecto con problemas no detiene a los demás
                log.exception("inbox failed for %s", project_id)
        if once:
            return
        time.sleep(config.inbox_poll_seconds)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    if not argv:
        print(__doc__)
        return 2
    config = Config.from_env()
    ingest = Ingest(config, ArgonClient(config.argon_functions_url, config.worker_key, config.request_timeout))
    command = argv[0]
    if command == "serve":
        threading.Thread(target=inbox_loop, args=(ingest, config), daemon=True).start()
        serve(ingest, config)
    elif command == "projects":
        print(json.dumps(list(ingest.projects(refresh=True).values()), indent=2, ensure_ascii=False))
    elif command == "inbox":
        inbox_loop(ingest, config, once="--once" in argv)
    elif command in ("init", "rescan", "verify") and len(argv) > 1:
        result = getattr(ingest, command)(argv[1])
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
