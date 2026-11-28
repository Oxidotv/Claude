# ArGON Ingest · Unificación de archivos en Rocky + app de envío para macOS

*Borrador v0.1 · 2026-11-28*

## 1. Situación actual (revisión del código de ArGON en Base44)

Hoy conviven **tres** formas de meter archivos:

| Forma | Qué archivos | Dónde quedan |
|---|---|---|
| **A. Ruta escrita a mano** de un archivo que alguien copió antes al servidor | Proxy de imagen (`media_proxy_path`), audio de diálogo (`audio_path`), PDF del cast (`cast_sheet_path`) | Rocky. El operador tiene que copiarlo y escribir la ruta exacta |
| **B. Subida a la nube de Base44** (`UploadPrivateFile`) | **SRT de subtítulos** (`UploadSrtDialog`) y **PDF de cue sheets** (`PdfCueImport`) | Almacenamiento privado de Base44, **en Internet** |
| **C. Lectura en el navegador** (se interpreta y no se guarda el archivo) | EDL, créditos (XLSX/CSV/DOCX/TXT), cast (FDX/PDF), hojas de actores (PDF), cue sheets (XLSX/CSV) | **En ningún sitio**: se guardan los datos extraídos, pero el archivo original se pierde |

Lo generado por Rocky (thumbnails, clips, transcripción, visión, caras, screening) ya vive en
el servidor, y el navegador lo lee **por la red local** (`thumb_base_url`, `vision_base_url`,
`cast_base_url` → `https://192.168.2.2/...`).

**Problemas:**
- Los originales del tipo C no se conservan, y para el CPP hacen falta.
- Los del tipo B salen a Internet.
- Los del tipo A dependen de copiar a mano y de escribir rutas sin errores.
- No hay una vista de qué falta.

## 2. Principio

> **Todo archivo del proyecto vive en Rocky, en la carpeta del proyecto.**
> ArGON (Base44) solo guarda datos, rutas relativas, hashes y estados. Ningún archivo
> sube a Internet.

Es el mismo principio que ya sigue el worker. Además, la carpeta del proyecto en Rocky es
el **origen natural del CPP**: cuando el proyecto se cierra, todo lo necesario ya está junto.

## 3. Carpeta del proyecto en Rocky

```
/mnt/media/<server_folder>/                (p. ej. 35DIAS)
  00-INBOX/        llegadas externas (Media Shuttle) antes de clasificar
  01-PICTURE/      proxy, DSM, textless, IMF, DCP, HDR-SDR
  02-COLOR-KIT/    pipeline, CLF/CDL/AMF, fotogramas de referencia
  03-SOUND/        printmaster, stems, M&E, Atmos, idiomas, AD, directo
  04-SUBS/<idioma>/  SRT/IMSC1/DCST, FN, SDH
  05-DOCS/         EDL/AAF, CCSL, créditos, cast sheet, cue sheets, guion, reportes
  06-LEGAL/        (acceso restringido)
  07-PROMO/
  90-WORK/         generado por Rocky (thumbs, clips, transcript, vision, faces, screening)
  99-CPP/          paquetes CPP construidos
  MANIFEST.json    packing list vivo del proyecto (lo mantiene Rocky)
```

La estructura sigue las tres specs de entrega (imagen, sonido, complementarios). Los nombres
van sin espacios ni guiones bajos.

## 4. Packing list (manifiesto) del proyecto

ArGON genera la **lista de lo esperado** para cada proyecto y versión a partir de:
- las checklists de las specs;
- los destinos de la versión (por ejemplo, Atmos solo si la obra lo tiene);
- lo que ArGON ya sabe: idiomas de subtítulos, versiones, etc.

Cada elemento tiene un estado:

`falta → enviando → recibido (hash verificado) → QC ok / QC con avisos / rechazado`

Rocky actualiza los estados. El packing list se ve igual en la app de Mac y en ArGON.

## 5. App local para macOS: "ArGON Ingest"

### 5.1 Qué hace el operador
1. **Abrir el proyecto:** elige obra y versión de la lista (viene de ArGON a través de Rocky).
2. **Añadir archivos:** arrastra archivos o carpetas. La app propone en qué casilla del
   packing list va cada uno (por nombre, extensión y metadatos) y el operador confirma.
3. **Enviar al servidor:** un botón.
   - La app calcula el **SHA‑256 en el Mac**, sube por la **red local** a Rocky con subidas
     reanudables, y Rocky recalcula el hash y lo compara.
   - Si coinciden, el archivo queda **recibido** en la subcarpeta correcta y con el nombre
     normalizado.
4. **Packing list:** pantalla con lo **enviado**, **pendiente** y **faltante**, el progreso
   y el resultado de QC. Se puede exportar en PDF como memo de entrega.

### 5.2 Arquitectura

```
 Mac (ArGON Ingest) ──LAN──► Rocky: servicio "ingest" ──Internet (solo datos)──► ArGON (Base44)
   · SHA-256 local          · recibe (subida reanudable)   · funciones con X-Worker-Key
   · subida reanudable      · verifica hash, ordena         · proyectos, manifiesto, estados
   · packing list           · actualiza MANIFEST.json       · lanza QC / jobs existentes
```

- **La app de Mac solo habla con Rocky, por la red local.** No necesita salir a Internet ni
  guardar credenciales de Base44. Rocky ya tiene la clave del worker y es el único que habla
  con ArGON.
- **Subidas reanudables (protocolo tus):** si se corta la red o se cierra el Mac, la subida
  continúa donde se quedó. Es clave para másters de cientos de GB.
- **Identidad del operador:** inicia sesión en la app con su usuario de ArGON y Rocky
  verifica ese usuario. Así cada envío queda firmado ("enviado por …") igual que ya pasa con
  `requested_by` en los jobs.
- **Tecnología propuesta:** **SwiftUI nativo** (arrastrar desde Finder, hash y subida en
  segundo plano, poco consumo). Se compila y firma en un Mac con Xcode; desde aquí se puede
  escribir el código, pero no compilarlo. La alternativa es Electron o Tauri, que reutiliza
  web pero pesa más.

## 6. Cambios en ArGON (Base44)

| Cambio | Detalle |
|---|---|
| **Nuevas funciones con clave del worker** | `ingestProjects` (lista de proyectos y versiones para la app), `ingestManifest` (packing list esperado), `ingestReport` (Rocky informa de archivos recibidos y verificados) |
| **Nueva entidad `ProjectFile`** | `project_id`, `version_id`, `slot` (casilla del packing list), `rel_path`, `size`, `sha256`, `status`, `uploaded_by`, `received_at`, `qc` |
| **Sustituir la forma B** | `UploadSrtDialog` y `PdfCueImport` dejan de subir a Base44: eligen un archivo que ya está en Rocky (lista de `ProjectFile`) y lo leen por la red local, como ya se hace con visión y cast |
| **Sustituir la forma A** | `media_proxy_path`, `audio_path` y `cast_sheet_path` se rellenan solos al recibir el archivo en su casilla (se puede seguir corrigiendo a mano) |
| **Forma C** | Los importadores (EDL, créditos, cast, cue sheets) siguen interpretando en el navegador, pero leen el archivo **desde Rocky**, y el original queda guardado en `05-DOCS/` |
| **Vista "Packing list"** | En el proyecto, la misma lista que ve la app de Mac |

## 7. Cambios en Rocky
- Servicio **ingest** en la red local (HTTPS + tus), con estas tareas: recibir, verificar
  SHA‑256, mover a la casilla, actualizar `MANIFEST.json` y llamar a `ingestReport`.
- Servir por la red local la lectura de los archivos del proyecto (como ya sirve thumbs y
  visión), para que el navegador lea SRT, EDL, PDF, etc. sin subirlos a Internet.

## 8. Plan por fases (cuidando los créditos de Base44)

**Nota sobre créditos:** los cambios que hago editando el código de ArGON directamente **no
consumen créditos del constructor de IA de Base44**. Solo los consume pedir cambios al chat
del constructor. La app de Mac y el servicio de Rocky viven fuera de Base44.

| Fase | Qué | Dónde |
|---|---|---|
| 1 | ✅ Estructura de carpetas + `MANIFEST.json` + servicio ingest (recibir, verificar, ordenar, bandeja Media Shuttle, rescan, fixity) — `rocky-ingest/`, probado con tusd real | Rocky |
| 2 | ✅ App macOS v1 escrita (`argon-ingest-mac/`, SwiftUI): abrir proyecto, arrastrar, sugerir casilla/idioma, SHA‑256, subida tus reanudable, packing list, exportar CSV. Compilada en Mac (universal), 6/6 pruebas, extremo a extremo OK contra tusd + rocky-ingest. **Pendiente: prueba contra el Rocky real** | Mac |
| 3 | ✅ Entidad `ProjectFile` + funciones `ingestProjects`, `ingestManifest`, `ingestReport` + pestaña **Files** (packing list) — hecho en ArGON el 2026-11-28, con punto de restauración | ArGON (edición directa) |
| 4 | Migrar SRT y cue sheets PDF a "archivo en Rocky"; autocompletar rutas; guardar originales de los importadores | ArGON (edición directa) |
| 5 | Conectar el packing list con `audio_qc`, `picture_qc`, `ancillary_qc` y con el CPP | ArGON + Rocky |

## 9. Envíos desde fuera de la oficina (clientes, socio en USA)

**Regla: nunca dar VPN a externos.** Una VPN les daría acceso a la red interna de OXIDO, y
la transferencia TCP a larga distancia es lenta: con mucha latencia, una sola conexión TCP
usa una fracción pequeña del ancho de banda disponible.

| Quién | Cómo envía | Dónde aterriza |
|---|---|---|
| **Operadores de OXIDO** (en la oficina) | App **ArGON Ingest** por la red local | Directo a la casilla del proyecto en Rocky |
| **Clientes / proveedores externos** | **Media Shuttle** (Signiant): portal web de envío con transferencia acelerada (UDP) y formulario (código de proyecto, versión, tipo de entrega) | Carpeta de llegada en Rocky/QNAP (`00-INBOX/<proyecto>/`) |
| **Socio en USA** (envíos recurrentes, sistema a sistema) | Media Shuttle o **Signiant Jet** (automatizado entre servidores) | Igual. También sirve para replicar la copia de preservación fuera del edificio |

**Integración con ArGON:**
1. Media Shuttle entrega en `00-INBOX/` de Rocky. Con almacenamiento on‑premise, la media va
   del remitente a nuestro servidor; Signiant solo coordina. *Verificarlo en la demo con
   Signiant.*
2. Rocky vigila la carpeta de llegada y, por cada entrega:
   - lee el código de proyecto (del formulario o del nombre);
   - compara con el `CHECKSUMS.sha256` que exigen las specs;
   - coloca cada archivo en su casilla del packing list;
   - informa a ArGON con `ingestReport` (origen = "Media Shuttle · <remitente>").
3. El packing list se ve igual en ArGON y en la app de Mac, sin importar por dónde entró el
   archivo.

**Velocidad orientativa:** 1 TB tarda unas 2,5 h a 1 Gbps reales y unas 25 h a 100 Mbps. El
cuello de botella suele ser **la conexión de subida del remitente y la de bajada de OXIDO**.
La transferencia acelerada de Media Shuttle aprovecha casi todo el ancho de banda incluso a
larga distancia, cosa que una subida HTTP o SMB por VPN no consigue.

**Alternativas a valorar:** IBM Aspera y FileCatalyst (aceleradas, similares a Signiant).
Los servicios que **guardan en su nube** (p. ej. MASV, WeTransfer) van contra la regla de
no tener media en la nube y quedan descartados como canal estándar.

## 10. Decisiones (2026-11-28)
1. **Operadores:** envían desde la oficina. **Externos:** por Media Shuttle (o equivalente
   acelerado) hacia una carpeta de llegada en Rocky. Sin VPN para externos.
2. **Los Mac que usan ArGON tienen conexión con Rocky** (red local). La app de Mac habla con
   Rocky por HTTPS.
3. **Xcode:** se puede avanzar sin cuenta.
   - Xcode es gratuito.
   - La cuenta de **Apple Developer** (de pago) solo hace falta para **firmar y notarizar**
     la app y distribuirla sin avisos. Para uso interno basta un Apple ID gratuito
     ("Personal Team") o abrir la app autorizándola manualmente.
   - Mientras tanto se avanza en todo lo que no necesita Mac: el servicio ingest de Rocky
     (Linux), las funciones de ArGON y el código de la app.
4. **Migración:** los SRT y PDF de cue sheets ya subidos a Base44 **se migran a Rocky** con
   un job `migrate_cloud_files`:
   - Rocky los descarga con URL firmada a la carpeta del proyecto;
   - verifica el hash;
   - ArGON cambia la referencia a la ruta en Rocky;
   - después se borran de Base44 (*confirmar que la API permite borrar archivos privados*).

## 11. Tecnología propuesta para el servicio ingest de Rocky
- **tusd** (servidor oficial del protocolo tus, binario en Go, maduro) para recibir las
  subidas reanudables desde la app de Mac.
- **Servicio de hooks en Python** que, al terminar cada subida:
  - verifica el SHA‑256;
  - mueve el archivo a su casilla con el nombre normalizado;
  - actualiza `MANIFEST.json`;
  - llama a `ingestReport`.

  El mismo servicio vigila `00-INBOX/` para lo que llega por Media Shuttle.
- Servicio systemd en Rocky Linux, detrás del HTTPS que ya sirve thumbs y visión.
