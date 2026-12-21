# ArGON Local · Plan de migración de Base44 a Rocky, con la ingesta integrada

*Borrador v0.2 · 2026-12-21 · añade el portal de clientes (§7) y las decisiones de la fase 0*

## 1. Decisión

ArGON deja Base44 y pasa a ser una **app instalada en Rocky**. Se usa desde la **app ArGON para
Mac** (o, si hace falta, desde el navegador) en cualquier Mac de la red de OXIDO y, desde fuera,
solo por VPN. La **ingesta** deja de ser un
servicio aparte que habla con la nube: forma parte del mismo sistema y escribe directamente en
la misma base de datos.

Motivos:
- **Nada en la nube:** hoy los archivos ya están en Rocky, pero los metadatos (derechos y
  contratos, inventario de cintas, paquetes CPP, historial) viven en Base44.
- **Preservación:** el catálogo del archivo no puede depender de que un servicio externo siga
  existiendo, con el mismo precio y las mismas reglas.
- **Un solo sistema:** ingesta, fixity, CPP y QC trabajan sobre los discos y la base de datos
  locales, sin consultar a la nube cada pocos segundos.
- **Se aprovecha lo que existe:** las pantallas (React) y las funciones (TypeScript para Deno)
  se mantienen; se sustituye solo la capa que hoy da Base44.

**App ArGON para Mac (decidido el 2026-12-21, a petición del usuario).** Una app nativa de
macOS (Swift, WKWebView) que muestra las mismas pantallas que sirve Rocky: ícono en el Dock,
ventana propia, sin navegador. No se reescribe la interfaz en Swift: cada mejora en Rocky llega
sola a todas las Macs. La app solo abre la dirección de Rocky (no navega a otros sitios), guarda
la sesión en su propio almacén y puede sumar lo que un navegador no da bien: menú y atajos de
macOS, notificaciones de trabajos terminados y arrastrar archivos para la ingesta. Se firma y
notariza con la cuenta de desarrollador de OXIDO. Se construye cuando Rocky ya sirva la app
(fase 1). **ArGON Ingest para Mac se mantiene** para másters grandes (ver §5) y podría fundirse
con esta app más adelante.

## 2. Qué hay hoy en Base44 (medido el 2026-12-21)

| Parte | Tamaño |
|---|---|
| Entidades (tablas) | 23: CastMember, CcslProject, CcslShot, CcslVersion, CppEvent, CppPackage, CreditCard, DeleteJob, DeliveryProfile, DialogueSpeaker, FormatRisk, InventoryItem, InventoryMovement, MusicCue, MusicSourceDoc, ProjectFile, RightsRecord, StorageSite, SubtitleTrack, User, Work, WorkVersion, WorkerJob |
| Funciones de backend | 34 (Deno/TypeScript, ~4 900 líneas) |
| Frontend | 50 rutas, ~33 000 líneas (React 19 + TanStack) |
| Servicios de Base44 que usamos | Usuarios y login, base de datos con reglas de acceso (RLS), funciones, y 2 subidas de archivos a su nube (SRT y PDF de cue sheets) |

## 3. Arquitectura en Rocky

```
 Mac (navegador) ──HTTPS LAN──► Caddy (argon.oxido.local, certificado interno)
                                   ├─ /           app web (build estático de React)
                                   ├─ /api        argon-api (Deno): entidades, funciones, login
                                   ├─ /files      lectura de archivos del proyecto (solo LAN)
                                   └─ /upload     tusd (subidas reanudables)
                                          │
                     PostgreSQL ◄─────────┤
                     (datos de ArGON)     │
                                          ▼
                     argon-workers: ingesta (rocky-ingest), fixity, CPP,
                     thumbnails/visión/transcripción, QC
                                          │
                     /mnt/media/<proyecto>/  (00-INBOX … 99-CPP, MANIFEST.json)
```

- Todo corre en contenedores **Podman** (nativo en Rocky Linux), con un `compose` versionado
  en este repositorio.
- **Cola de trabajos en PostgreSQL** (tabla `WorkerJob` + `LISTEN/NOTIFY`): los workers dejan
  de consultar por HTTP con la clave del worker. Desaparecen `workerPull`, `workerProgress`,
  `workerFinish`, `workerShotUpdates`, `ingestProjects`, `ingestManifest` e `ingestReport` como
  puertas de entrada desde fuera; su lógica pasa a ser código interno.
- **Ninguna salida a Internet** necesaria para funcionar. La única salida prevista es opcional y
  solo hacia fuera: la publicación al portal de clientes (§7).

## 4. Cómo se migra el código sin reescribirlo

**Capa de compatibilidad (`@argon/client`)**: una librería con la misma forma que el SDK de
Base44, `entities.X.list / filter / get / create / update / delete / bulkCreate / bulkUpdate /
deleteMany`, `functions.invoke`, `auth.me` y `asServiceRole`. Las pantallas y las funciones
cambian solo la línea del import.

| Pieza | Cómo |
|---|---|
| **Entidades** | Una tabla por entidad: `id`, `created_date`, `updated_date`, `created_by`, `data jsonb`, más columnas indexadas para lo que se filtra mucho (`project_id`, `version_id`, `status`). Los `.jsonc` actuales se usan como esquema y se validan al guardar |
| **Reglas de acceso (RLS)** | La API aplica las mismas reglas que declaran los `.jsonc` (p. ej. Rights solo admins, "Solo admins editan"). Pruebas automáticas que comparan, entidad por entidad, lo que puede hacer un admin y un usuario |
| **Funciones** | Las 34 se cargan en argon-api con el mismo `entry.ts`; `createClientFromRequest` devuelve la capa de compatibilidad |
| **Login** | Usuarios locales con contraseña (argon2id) + **MFA obligatorio** (TOTP); roles admin y user, como hoy. Sesión en cookie segura |
| **Subidas a la nube** | `UploadPrivateFile` / `CreateFileSignedUrl` desaparecen: SRT y PDF se guardan en la carpeta del proyecto (`04-SUBS`, `05-DOCS`) |

## 5. Ingesta integrada

| Quién | Cómo envía | Qué pasa |
|---|---|---|
| Operador, archivos normales (subtítulos, docs, EDL, audio) | **Desde ArGON en el navegador:** en el packing list del proyecto, arrastra los archivos a su casilla | Subida reanudable (tus) a Rocky → Rocky calcula SHA‑256 → archivo en su carpeta → `ProjectFile` recibido → QC |
| Operador, másters de cientos de GB | **ArGON Ingest (Mac)**, que ya existe: calcula el SHA‑256 en el Mac y Rocky lo comprueba | Igual, con verificación de extremo a extremo |
| Copia directa por red (SMB) | El operador copia a `00-INBOX/<proyecto>/` | El vigilante de la bandeja lo detecta, calcula el hash y lo propone para su casilla |
| Externos (clientes, socio USA) | Media Shuttle / Signiant → `00-INBOX` | Igual que SMB. Sin VPN para externos |

Lo que gana la ingesta al estar dentro:
- Los importadores (EDL, créditos, cast, cue sheets, SRT) leen el **original ya guardado** en
  Rocky y lo dejan enlazado; no se pierde ningún archivo.
- Las rutas (`media_proxy_path`, `audio_path`, `cast_sheet_path`) se rellenan solas al recibir.
- El packing list, la fixity, el inventario y el paquete CPP leen la misma tabla `ProjectFile`.

## 6. Datos: exportación desde Base44

1. Exportar las 23 entidades (con su `id`, fechas y autor originales) a JSON, en Rocky.
2. Descargar los archivos que hoy están en la nube de Base44 (SRT y PDF de cue sheets) a la
   carpeta de su proyecto y actualizar las referencias.
3. Importar en PostgreSQL y **comprobar**: número de registros por entidad, y una suma de
   control del contenido de cada uno.
4. Usuarios: se crean de nuevo en local (las contraseñas de Base44 no se pueden exportar); cada
   persona activa su MFA en el primer login.

## 7. Portal de clientes (client.oxido.tv)

Los clientes **nunca entran a ArGON**. Lo que OXIDO quiere que vean se publica en el portal
**client.oxido.tv** (app CLIENT en Base44), que se queda en la nube: es una página pública con
su propio login y MFA, y así Rocky no se abre a Internet.

En el portal, cada proyecto tendrá las pestañas **SET**, **DI**, **DELIVERABLES** y **ARCHIVAL**.
ArGON alimenta **ARCHIVAL**.

**Cómo publica ArGON.** Con el mismo patrón que ya usa el portal para "Data en set"
(`receiveFromODM`):

| Lado | Pieza |
|---|---|
| Portal (CLIENT) | Función `receiveFromArgon`: envío servidor a servidor con cabecera `X-Oxido-Sync-Key` contra un secreto propio (`ARGON_CLIENT_SYNC_KEY`), `action: "publish_archival"`. Busca el proyecto por `oi_project_id`, sanea con una lista blanca y guarda en `Project.archival_data`. **Nunca crea proyectos** |
| ArGON | Cada proyecto guarda su `oi_project_id`. Botón **Publicar al portal** (solo admins) con vista previa de lo que verá el cliente. Nada se publica solo. Cada publicación queda en **Provenance** (qué se envió, quién y cuándo) |
| Red | Solo HTTPS **saliente** de Rocky a client.oxido.tv. Nada entra a Rocky desde el portal |

La publicación es una función de ArGON: funciona igual mientras ArGON siga en Base44 y después
en Rocky (las funciones se conservan, §4). Por eso puede construirse **antes** de la migración.

**Qué se publica.** Por decidir. Candidatos:
- Estado del paquete de preservación (CPP): construido, validado o archivado, con fecha.
- Copias verificadas: "2 copias LTO verificadas en 2 sitios distintos", sin nombres de bóvedas
  ni códigos de barras.
- Última comprobación de integridad (fixity): fecha y resultado.
- Lista de entregables archivados, sin rutas.

**Lo que nunca sale de ArGON:** rutas, checksums, contratos y derechos, ubicaciones exactas e
inventario interno. ARCHIVAL no repite las copias LTO de los rushes, que ya publica "Data en set"
(pestaña SET): ARCHIVAL es el archivo final de la obra.

## 8. Seguridad y copias

- Acceso solo desde la LAN de OXIDO; desde fuera, **WireGuard** solo para personal de OXIDO.
- **Copia de la base de datos:** `pg_dump` cada noche en Rocky + copia a la segunda ubicación
  + en LTO con el resto del archivo. **Prueba de restauración** mensual.
- **SAI** en Rocky y apagado limpio de PostgreSQL al cortarse la luz.
- La propia base de datos de ArGON se trata como parte del archivo: entra en el registro de
  Obsolescence y Storage.

## 9. Fases

| Fase | Qué | Resultado |
|---|---|---|
| **0. Preparar Rocky** | Revisar sistema, discos, red, Podman; nombre `argon.oxido.local`; certificado interno | Rocky listo para servir ArGON |
| **1. Base** | PostgreSQL + argon-api + capa de compatibilidad + login con MFA; importar una copia de los datos | ArGON local funcionando **en paralelo** con Base44, solo lectura |
| **2. Funciones** | Las 34 funciones + pruebas de RLS | ArGON local completo para probar con datos reales |
| **3. Ingesta** | rocky-ingest dentro del sistema; subida desde el navegador; packing list y lecturas desde Rocky | Ingesta integrada |
| **4. Workers** | Cola en PostgreSQL; CPP, fixity, visión, transcripción, QC apuntando a local | Sin clave del worker ni consultas a la nube |
| **5. Cambio** | Congelar Base44 (solo lectura), exportación final, importar, verificar, cambiar | ArGON en Rocky en producción |
| **6. Cierre de ArGON en Base44** | 30 días en solo lectura como respaldo; exportación final archivada; baja | Los datos de ArGON fuera de la nube. El portal de clientes sigue en Base44 (§7) |

Hasta la fase 5, Base44 sigue siendo el sistema de trabajo; no se pierde nada si una fase se
retrasa.

La **publicación al portal** (§7) no depende de ninguna fase: se puede construir mientras ArGON
siga en Base44 y pasa a Rocky con el resto de las funciones en la fase 2.

## 10. Decisiones

**Resueltas (2026-12-21)**
- **¿Usa ArGON alguien de fuera de OXIDO?** No. Los clientes ven lo que se publica en el portal
  client.oxido.tv (§7), sin acceso a ArGON ni a la red interna.
- **Datos de Rocky (fase 0):** Rocky Linux 9.9, i9‑9900K (16 hilos), 62 GB de RAM,
  RTX 4000 SFF Ada (20 GB). Sistema 70 GB (44 % tras la limpieza), datos `/mnt/ccsl_data`
  2,8 TB. Tiene Podman, Python 3.12, Java 17, ffmpeg 7.1, git; sin unidad LTO.
- **Discos de Rocky:** sistema (SSD ADATA, 70 GB) y `/home` (130 GB) solo para programas y
  código; **base de datos** en `/mnt/argon_ssd` (SSD Kingston 240 GB, XFS, antes un Windows
  viejo, borrado el 2026-12-21); **archivos de proyectos, CPP y copias** en `/mnt/ccsl_data`
  (HDD 2,8 TB). Nada que crezca con el uso va al disco del sistema.
- **Fase 1 iniciada (2026-12-21):** PostgreSQL 17 en Podman sin root (`argon-db`, servicio de
  usuario de `ia` con linger, solo `127.0.0.1:5432`, datos en `/mnt/argon_ssd/pg`). Código de
  ArGON clonado en `~/src/argon` con una llave de solo lectura (deploy key).
- **Corrección a §2/§4:** la app actual ya no es una SPA: es **TanStack Start** (React 19 con
  render en servidor, lógica en `src/lib/*.js`) más 34 funciones Deno en `base44/functions`.
  Repo propio: `Oxidotv/argon`. En Rocky corre con Node; la capa de compatibilidad cubre las
  operaciones de entidades, el login y las subidas que usa el código.
- **Acceso para el desarrollo:** sesión local de Claude Code en la Mac mini, cableada a Rocky
  (192.168.2.2), con SSH por llave como `ia`.

**Pendientes**
- **Qué se publica en ARCHIVAL** y si el cliente lo ve por defecto o proyecto por proyecto.
- **Contenido de las pestañas DI y DELIVERABLES** del portal, por si también salen de ArGON.
