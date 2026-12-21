"""Uso:
  python3 -m argon_ingest serve                 API local + vigilancia de 00-INBOX
  python3 -m argon_ingest projects              lista los proyectos con carpeta en Rocky
  python3 -m argon_ingest inbox [--once]        procesa las entregas de Media Shuttle
  python3 -m argon_ingest init <project_id>     crea la estructura de carpetas del proyecto
  python3 -m argon_ingest rescan <project_id>   registra archivos copiados a mano
  python3 -m argon_ingest verify <project_id>   fixity: recalcula los SHA-256 del proyecto
  python3 -m argon_ingest cpp-worker [--once]   ejecuta los trabajos CPP (build, validate, LTO, fixity)
  python3 -m argon_ingest adopt <project_id> <slot> <archivo>... [--link] [--lang es-MX]
        registra archivos que YA están en Rocky sin volver a enviarlos. Los mueve a su casilla;
        con --link deja el original donde está (enlace duro, sin ocupar espacio extra).
        Ej.: adopt <id> picture_proxy /mnt/media/35D/35D_PROXY_TC.mov --link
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
    prepared = set()
    while True:
        for project_id in list(ingest.projects(refresh=True)):
            # Proyecto nuevo en ArGON (con carpeta): se crea solo su estructura de carpetas.
            if project_id not in prepared:
                try:
                    created = ingest.init(project_id)
                    if created:
                        log.info("folders %s: created %s", project_id, ", ".join(created))
                    prepared.add(project_id)
                except Exception:  # noqa: BLE001 - se reintenta en la siguiente vuelta
                    log.exception("folders failed for %s", project_id)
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
    if command == "cpp-worker":
        from .cpp_worker import CppSettings, CppWorker
        worker = CppWorker(config, CppSettings.from_env(), ingest.argon)
        if "--once" in argv:
            worker.run_once()
        else:
            worker.run_forever()
        return 0
    if command == "serve":
        threading.Thread(target=inbox_loop, args=(ingest, config), daemon=True).start()
        serve(ingest, config)
    elif command == "projects":
        print(json.dumps(list(ingest.projects(refresh=True).values()), indent=2, ensure_ascii=False))
    elif command == "inbox":
        inbox_loop(ingest, config, once="--once" in argv)
    elif command == "adopt" and len(argv) > 3:
        args = argv[1:]
        link = "--link" in args
        language = ""
        if "--lang" in args:
            index = args.index("--lang")
            language = args[index + 1] if index + 1 < len(args) else ""
            del args[index:index + 2]
        args = [arg for arg in args if arg != "--link"]
        result = ingest.adopt(args[0], args[1], args[2:], link=link, language=language)
        print(json.dumps(result, indent=2, ensure_ascii=False))
    elif command in ("init", "rescan", "verify") and len(argv) > 1:
        result = getattr(ingest, command)(argv[1])
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print(__doc__)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
