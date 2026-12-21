# ArGON Ingest · servicio de Rocky

Recibe los archivos de los proyectos de ArGON y los deja **en Rocky**, en la carpeta del
proyecto, verificados con SHA‑256. Solo los datos (rutas, tamaños, hashes y estados) viajan a
ArGON. Diseño completo: `../docs/argon/diseno-argon-ingest.md`.

```
Mac (ArGON Ingest) ──LAN, tus──► nginx ─► tusd ─hooks─► argon-ingest ──datos──► ArGON (Base44)
Media Shuttle ──────────────► <proyecto>/00-INBOX/ ──────► argon-ingest ──datos──► ArGON
```

Solo usa la librería estándar de Python (≥ 3.9; Rocky Linux 9 trae 3.9). La única pieza
externa es **tusd** (binario oficial del protocolo tus).

## Qué hace
| Entrada | Proceso | Resultado |
|---|---|---|
| Subida desde la app de Mac (tus, reanudable) | `pre-create`: valida el token y los metadatos (proyecto, casilla, nombre, SHA‑256, operador). `post-finish`: recalcula el SHA‑256 y lo compara | Archivo en `<proyecto>/<carpeta de la casilla>/<nombre normalizado>`; `MANIFEST.json` actualizado; `ingestReport` a ArGON |
| Entrega de Media Shuttle en `<proyecto>/00-INBOX/<entrega>/` | Espera a que esté estable, lee `CHECKSUMS.sha256`, clasifica por las carpetas de las specs OXIDO (`01-PRINTMASTER`, `01-SUBTITLES/<idioma>`, `04-EDIT-LISTS`…) | Igual. Lo que no se puede clasificar o no viene en los checksums queda **pendiente** en `MANIFEST.json` (`inbox_pending`). Una entrega completa pasa a `00-INBOX/_done/` |
| Archivos copiados a mano en las carpetas de las casillas | `rescan` | Se registran con `source = manual` |
| Fixity | `verify` | Marca en ArGON los archivos que faltan (`missing_on_disk`) o no coinciden (`rejected`) |

Reglas:
- **Nombres:** sin espacios ni guiones bajos (cláusula 6.3.2 de la EN 17650).
- **Subtítulos y doblajes:** van a `<carpeta>/<idioma BCP‑47>/`.
- **Duplicados:** si el contenido es idéntico, no se duplica. Si llega el mismo nombre con
  otro contenido, se guarda como `-v2`, `-v3`…
- **Hash incorrecto:** el archivo va a `00-INBOX/_rejected/` y no se informa a ArGON.

Las casillas, sus carpetas y si son por idioma vienen de ArGON
(`base44/shared/ingest.ts`, función `ingestManifest`). El catálogo vive en un solo sitio.

## Instalación en Rocky
```bash
sudo useradd --system --home /opt/argon-ingest --shell /sbin/nologin argon
sudo mkdir -p /opt/argon-ingest /mnt/media/.tus-uploads
sudo cp -r argon_ingest /opt/argon-ingest/
sudo chown -R argon:argon /opt/argon-ingest /mnt/media/.tus-uploads
# El usuario argon necesita escribir en las carpetas de proyecto de /mnt/media.

# tusd v2 (binario oficial): https://github.com/tus/tusd/releases
sudo install -m 755 tusd /usr/local/bin/tusd

sudo cp deploy/argon-ingest.env.example /etc/argon-ingest.env
sudo chmod 600 /etc/argon-ingest.env     # rellenar URL, clave del worker y token
sudo cp deploy/argon-ingest.service deploy/tusd.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now argon-ingest tusd
# nginx: añadir deploy/nginx-argon-ingest.conf al server HTTPS de la red local y recargar.
```

Comandos útiles (con las variables de `/etc/argon-ingest.env` cargadas):
```bash
python3 -m argon_ingest projects             # proyectos de ArGON con carpeta en Rocky
python3 -m argon_ingest init <project_id>    # crea la estructura de carpetas
python3 -m argon_ingest rescan <project_id>  # registra archivos copiados a mano en las casillas
# Archivos que YA están en Rocky en otra ruta (p. ej. el proxy de antes): sin volver a enviarlos
python3 -m argon_ingest adopt <project_id> picture_proxy /mnt/media/35D/35D_PROXY_TC.mov --link
python3 -m argon_ingest adopt <project_id> subs /mnt/media/35D/subs/*.srt --lang es-MX
python3 -m argon_ingest verify <project_id>  # fixity
python3 -m argon_ingest inbox --once         # procesa ya las entregas de Media Shuttle
```

## Contrato para la app de Mac
URL base en la red local, p. ej. `https://192.168.2.2`. Cabecera en todas las llamadas:
`Authorization: Bearer <ARGON_INGEST_TOKEN>`.

| Llamada | Respuesta |
|---|---|
| `GET /ingest/api/projects` | `{ ok, projects: [{ id, title, server_folder, fps, start_tc, versions: [{ id, version_number, label, state }] }] }` |
| `GET /ingest/api/projects/<id>/manifest` | `{ ok, project, summary, slots: [{ id, group, label, folder, level, multiple, per_language, exts, state, files: [...] }], inbox_pending }` |
| `POST /files/` (protocolo **tus 1.0**, después `PATCH`) | Subida reanudable. `Upload-Metadata`: `project_id`, `slot`, `filename`, `sha256` (calculado en el Mac), `operator`, opcionales `language` y `version_id` |

Después de una subida, la app vuelve a pedir el manifest para ver el archivo como
**recibido**. Si el hash no coincide, el archivo no aparece en el manifest y queda en
`_rejected/` en Rocky.

## Pruebas
```bash
python3 -m unittest discover -s tests -v
```
Prueba de extremo a extremo hecha con tusd v2.6.0:
- un token inválido se rechaza con 401;
- una subida en dos trozos (reanudación) llega completa;
- el archivo se coloca en su casilla y se informa a ArGON;
- la carpeta temporal de tusd queda limpia.

## Pendiente
- `migrate_cloud_files`: migrar los SRT y PDF de cue sheets que hoy están en Base44
  (fase 4).
- App de Mac (fase 2): `../argon-ingest-mac/`.

## Worker CPP (módulo CPP Package de ArGON)

`python3 -m argon_ingest cpp-worker` (servicio `deploy/argon-cpp-worker.service`) ejecuta los
trabajos que ArGON encola desde **CPP Package** y **Fixity**, con el mismo contrato que el worker
de media: `workerPull` → `workerProgress` (latido cada 4 min) → `workerFinish`.

| Trabajo | Qué hace en Rocky | Resultado para ArGON |
|---|---|---|
| `cpp_build` | Comprueba que todas las fuentes existen; aparta la versión anterior en `99-CPP/.previous/`; `cenpackager -c`; añade los subpaquetes (DCP/IMF por su PKL, secuencias de imagen por carpeta, sonido/subtítulos/audiovisual archivo a archivo, extras juntos en un solo `extraPackage`); guarda los datos de la obra en `99-CPP/<paquete>.argon-work.json` | `cpp_key`, subpaquetes (tipo, uuid, archivos, bytes), tamaño total |
| `cpp_validate` | XSD con `xmllint` (si está instalado) + CaPPuSChIno sobre cada XML con reglas (packing lists, descMD, techMD por tipo). Guarda cada SVRL en `99-CPP/<paquete>.reports/<fecha>/` (fuera del paquete, para no alterar sus hashes) | válido sí/no, aserciones fallidas, avisos, ruta del informe, fallos por archivo |
| `lto_write` | Por cada copia (A, B…): la cinta tiene que estar montada en LTFS en `ARGON_LTO_MOUNT_TEMPLATE`; copia el paquete y **relee cada archivo comparando el SHA-256** con los packing lists | por copia: escrita, verificada o el error. ArGON marca el paquete como *archivado* con dos copias verificadas |
| `fixity` | Recalcula los SHA-256 de la copia de Rocky o de una cinta montada y los compara con los packing lists METS | archivos comprobados, distintos y ausentes |

Pruebas: `tests/test_cpp_worker.py` (con cenpackager y CaPPuSChIno simulados).

**A verificar en el Rocky real** (no se pudo ejecutar el software de terceros en este entorno):
- que `cenpackager -a <carpeta> -t imagePackage` acepta una carpeta con la secuencia de imagen, y
  `-a <carpeta> -t extraPackage` una carpeta de extras;
- que la imagen de CaPPuSChIno recibe la ruta del XML relativa a `/mnt` (`-t <tipo> <ruta>`).
Ambos comandos se ajustan en `/etc/argon-ingest.env` sin tocar el código.
