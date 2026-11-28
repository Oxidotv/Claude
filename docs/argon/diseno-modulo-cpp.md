# ArGON · Diseño del módulo CPP Package (EN 17650 + CaPPuSChIno)

*2026-11-28 · Borrador para revisión*

## 1. Punto de partida (lo que ya existe en ArGON)

ArGON (app Base44 `6af495c77205808389eabdd8`, TanStack Start) ya separa dos papeles:

- **Base44** guarda los metadatos y gestiona la interfaz y la cola de trabajos.
- **Rocky** (el servidor on‑premise de la oficina) procesa todo lo que toca media.

El contrato con el worker ya está construido y probado:

| Pieza | Dónde | Qué hace |
|---|---|---|
| `WorkerJob` | `base44/entities/WorkerJob.jsonc` | Cola: `type`, `status` (queued→running→done/failed/cancelled), `params`, `progress`, `result` |
| `createWorkerJob` | función de backend | El usuario encola un trabajo. El trabajo lleva solo rutas y datos técnicos |
| `workerPull` | función de backend | Rocky pide trabajo (`X-Worker-Key` = secreto `CCSL_WORKER_KEY`). El reclamo es atómico |
| `workerProgress` | función de backend | Latido y % de avance. Sin latido en 15 min, el trabajo se marca como fallido |
| `workerFinish` | función de backend | Rocky cierra el trabajo y devuelve solo **claves/rutas relativas**, nunca contenido |

Las reglas de diseño que ya sigue ArGON encajan con la preservación:
- La conexión siempre la abre el worker, nunca la app.
- La media y los textos nunca salen de la oficina.
- Base44 solo guarda rutas relativas del servidor (`mediaKey`, con protección contra `..`).

En la barra lateral, **CPP Package**, **Fixity**, **Provenance**, **Inventory** y **Storage**
ya aparecen como "Coming soon".

**Conclusión:** el CPP no requiere arquitectura nueva. Se añaden tipos de trabajo al mismo
contrato y el trabajo pesado lo hace Rocky.

## 2. Reparto de responsabilidades

| Base44 (ArGON) | Rocky (worker) |
|---|---|
| Obra (`Work`), versión (`WorkVersion`), cast, créditos, música y subtítulos, que son la fuente del descMD EBUCore | Lee la media desde el almacenamiento local, NAS o LTO |
| Botón "Crear CPP" / "Validar" / "Verificar fixity" | Ejecuta **cenpackager** (Python + mediainfo): estructura del paquete, METS, techMD EBUCore y SHA‑256 |
| Exporta el descMD de obra y variante como JSON o XML (generado en una función de backend, porque es texto pequeño) | Ejecuta **CaPPuSChIno** (Docker/Podman, Saxon + SchXslt) sobre cada XML y genera el informe SVRL |
| Guarda el estado, el resumen de validación, el árbol de subpaquetes y las rutas | Guarda el SVRL en `checkerReports/` y el evento PREMIS en `digiProvMD` |
| Muestra los fallos de validación por regla | Recalcula periódicamente los SHA‑256 del paquete contra los packing lists |

## 3. Cambios en Base44

### 3.1 Nuevos tipos de `WorkerJob.type`
- `cpp_build`: crea o actualiza el CPP de una versión.
  `params: { work_id, version_id, cpp_root, package_name, sources: [{ path, subpackage_type }], descmd_work_key, descmd_variant_key }`
  `result: { cpp_key, subpackages: [{ type, uuid, files, bytes }], total_bytes }`
- `cpp_validate`: ejecuta CaPPuSChIno sobre un CPP existente.
  `params: { cpp_key, profile: "cst" | "strict" }`
  `result: { valid, failed_asserts, report_key, files: [{ type, path, failed }] }`
- `fixity`: verificación de integridad.
  `params: { cpp_key }`
  `result: { checked, mismatched: [paths], missing: [paths], seconds }`

`workerPull` ya acepta cualquier tipo que pida el worker. Hay que ampliar
`missingData`, `createWorkerJob` y `workerFinish` para estos tres tipos.

### 3.2 Nuevas entidades
- **`CppPackage`**: `work_id`, `version_id`, `package_name` (Título + ISAN; ver §7 sobre el guion bajo), `cpp_key`
  (ruta relativa en Rocky), `state` (draft|built|valid|invalid|archived),
  `profile`, `last_validation_at`, `last_fixity_at`, `fixity_ok`, `subpackages[]`,
  `total_bytes`, `storage_locations[]` (LTO‑045, NAS…).
- **`CppEvent`** (procedencia/PREMIS resumido): `package_id`, `type` (ingest|validation|
  fixity|migration|replication), `outcome`, `job_id`, `agent` (worker_id/usuario), `at`,
  `report_key`.
- **`Work`**: añadir `isan` / `eidr` (en el CPP, el nombre del paquete lleva el ISAN).

### 3.3 Interfaz
Activar **CPP Package** y **Fixity** en `SidebarNav.jsx`:
- Lista de paquetes por obra.
- Detalle de cada paquete: árbol de subpaquetes, estado de validación (aserciones fallidas
  agrupadas por fichero) e historial de `CppEvent`.
- Botones que encolan `cpp_build`, `cpp_validate` y `fixity`.

## 4. Cambios en Rocky (worker)

1. Instalar `mediainfo`, Python 3 con `lxml` y `python-magic`, y **cenpackager** (MIT,
   gitlab.com/cen-pt457/cenpackager).
2. Construir la imagen de **CaPPuSChIno** (MIT, gitlab.com/cst-cpp/cappuschino), fijando
   la versión (`/opt/cappuschino/VERSION`), y ejecutarla con Podman:
   `podman run -v <cpp>:/mnt cappuschino -t preservationPackingList preservationPackingList.xml`
3. Añadir al worker actual los manejadores de `cpp_build`, `cpp_validate` y `fixity`, con el
   mismo bucle pull → progress → finish que los trabajos existentes.
4. Programar `fixity` con un timer de systemd que encole trabajos o los procese directamente.

## 5. Flujo de punta a punta
1. El usuario abre una obra/versión y pulsa **Crear CPP**. ArGON valida que haya ISAN y
   rutas de media, crea el `CppPackage` (draft) y encola `cpp_build`.
2. Rocky hace `workerPull`, descarga el descMD que ArGON genera desde sus entidades y ejecuta
   cenpackager:
   - `-c` crea el paquete;
   - `-a` añade cada fuente (DCP/IMF como `componentizedPackage`, secuencias como
     `imagePackage`, WAV como `soundPackage`, subtítulos como `timedTextPackage`, y
     guiones y contratos como `extraPackage`).
3. Rocky encadena `cpp_validate`, que ejecuta CaPPuSChIno sobre todos los XML, y guarda el
   SVRL dentro del CPP.
4. Rocky llama a `workerFinish` con las rutas y el resumen. ArGON pasa el paquete a
   `valid`/`invalid` y crea los `CppEvent`.
5. A partir de ahí, `fixity` periódico. Cualquier discrepancia marca `fixity_ok = false`
   y genera una alerta.

## 6. Decisiones abiertas
- **Perfil de validación por defecto:** el perfil CST (playlists opcionales, cast y créditos
  obligatorios) o la norma estricta. Recomiendo **CST**, porque coincide con lo que ArGON ya
  captura (cast y créditos).
- **Dónde viven los CPP:** en Rocky, en un NAS o directamente en LTO (LTFS).
- **Construcción:** el CPP puede generarse con cenpackager (Python) o con un empaquetador
  propio. Recomiendo **cenpackager** primero, porque es la referencia oficial y su licencia
  es MIT.
- **Norma oficial:** hay que comprar EN 17650 y CEN/TR 17862 para cerrar los detalles de
  conformidad.

## 7. Lo que aporta el informe CST/VDM "Rapport du projet CPP-XSD" (2 jul. 2024)

**Autores:** CST (Hans-Nikolas Locher, redactor de la EN 17650 y convenor del TC 36/WG 4;
Widad Amara) y el laboratorio VDM (Yan Rocheteau, Daniel Borenstein, ex CNC, enlace con las
filmotecas en el CEN/TC 457). Validado en un entorno real con StudioCanal.

### Hechos que afectan a ArGON
1. **Dos niveles de validación**, ambos necesarios: XSD (METS/EBUCore/PREMIS) y Schematron
   (CaPPuSChIno), porque la norma añade restricciones propias que el XSD no detecta. Ejemplo
   del informe: `formatName="container_Format"` pasa el XSD de EBUCore, pero Schematron
   lo rechaza (Table 55 exige `containerFormat`).
   → `cpp_validate` debe ejecutar **las dos** validaciones.
2. **Perfiles de formatos.** Con el perfil "conservación a largo plazo", la lista de formatos
   es **cerrada**: DCP; IMF App #2e, #4, #5; secuencias DPX/TIFF/EXR; ficheros de sonido;
   subtítulos DC, STL e IMSC.1. Con los demás perfiles, la lista es abierta (ficheros ProRes,
   etc.).
   → ArGON debe avisar antes de `cpp_build` si una fuente no está permitida en el perfil
   elegido.
3. **Identificación según EN 15744** (conjunto mínimo de metadatos de obra cinematográfica),
   en EBUCore descriptivo, para la obra y para cada versión. EN 15907 amplía ese conjunto.
   → `Work`/`WorkVersion` deben cubrir los campos de EN 15744.
4. **El mapeo de metadatos es el núcleo del trabajo.** VDM lo resolvió con una tabla
   campo → XPath EBUCore → obligatorio/opcional → valores permitidos, partiendo de su MAM
   (mediaspot). → ArGON necesita **su propia tabla de mapeo** (entidades ArGON → descMD
   obra/variante y techMD), y para eso hace falta el texto de la norma.
5. **El guion bajo en el nombre de la carpeta raíz está prohibido** (cláusula 6.3.2). La CST
   lo considera un error y propone permitirlo. → En ArGON, `package_name` **sin `_`**
   mientras la norma no cambie (cenpackager usa `Titulo_ISAN` en su ejemplo, y eso
   incumple la norma estricta).
6. **PREMIS:** el informe trae dos ejemplos.
   - Mínimo: conservar el nombre original del fichero (`premis:originalName`).
   - Completo: escaneo de una bobina, con entidad intelectual → representación física
     (soporte triacetato, metros, número de bobinas) → representación digital
     (`imagePackage_<uuid>`), evento `digitization` y agentes (software, laboratorio,
     operador).
   → Es el modelo para `CppEvent` y para `digiProvMD`.
7. **Erratas de la norma**, recogidas en el anexo 1 como enmiendas propuestas a AFNOR:
   - XPath con `/` sobrante en 8.3.4.2;
   - XPath de `ancillaryData`/`data` sin `mets:div` en 8.4.4.8 y 8.4.4.9;
   - título erróneo en 8.4.4.1 (es `<metsHdr>`, no `<mets>`);
   - Table 9 y Table 11: ancillary, playlist y checker reports deberían ser 0..1;
   - Table 41: falta `<format>` en Image Package;
   - Table 48: `normalPlayTime` y `editUnitNumber` son excluyentes;
   - Table 63: la errata `componetizedType`;
   - Table 36: cast y credits deberían ser obligatorios.
   → Son exactamente las desviaciones del **perfil CST**; refuerzan elegirlo por defecto.
8. **Herramienta "todo en uno" pendiente:** la CST anuncia que juntará XSD y Schematron en
   una sola herramienta open source (al estilo de Photon de Netflix para IMF), y también un
   registro de metadatos operado por la CST con apoyo del CNC.
   → Hay que vigilar el GitLab `cst-cpp`.

### ¿Sustituye a la norma?
No. El informe explica el *cómo* y las erratas, pero no contiene las tablas de campos de
EBUCore descriptivo (obra/variante) ni la lista completa de restricciones. Para el mapeo del
punto 4 siguen haciendo falta **EN 17650** y **CEN/TR 17862**, y conviene también **EN 15744**.

## 8. Almacenamiento (decisión: QNAP + LTO‑8/9)

| Pieza | Papel | Notas |
|---|---|---|
| **NAS QNAP** (montado en Rocky por NFS, idealmente a 10 GbE) | Zona de trabajo: aquí cenpackager crea el CPP y CaPPuSChIno lo valida | Tamaño orientativo: con 8 bahías en RAID 6 caben varios proyectos a la vez (un largo en DPX 4K ocupa unos 8–10 TB, en 2K unos 2–3 TB, un DCP o IMF entre cientos de GB y 1 TB) |
| **Unidad LTO‑9** (conectada a Rocky por SAS) | Copia de preservación en **LTFS**, con dos cintas por paquete (A y B) | LTO‑9 tiene 18 TB nativos y lee y escribe también cintas LTO‑8, lo que permite reutilizar cinta LTO‑8. Las cintas LTO‑9 nuevas pasan una calibración inicial (de minutos a unas 2 h) |
| **Cinta B o socio de USA** | Copia fuera del edificio | Regla 3‑2‑1 |

### Nuevos tipos de trabajo para Rocky
- `lto_write`: escribe el CPP validado en las cintas A y B (LTFS) y después **relee la cinta
  y compara los SHA‑256** con los packing lists. El paquete solo se marca como `archived`
  cuando las dos cintas coinciden.
- `fixity` sobre LTO: periódico (por ejemplo, anual), porque exige leer la cinta entera.
- Cuando el paquete está `archived` y verificado en las dos cintas, la copia del QNAP se puede
  liberar o mantener según la política de cada cliente.

### Inventario
`CppPackage.storage_locations[]` = `[{ medium: "LTO-9", barcode, copy: "A"|"B", site,
written_at, verified_at }]`. Se puede reutilizar el modelo de la entidad `Archival` de la app
Oxido (tipo LTO, LTFS/TAR, identificadores, cajón, empresa de archivo).

### Obsolescencia
Las unidades LTO leen solo una o dos generaciones anteriores. Según lo anunciado, LTO‑10 rompe
la compatibilidad con cintas anteriores (hay que confirmarlo con el fabricante). Por eso hace
falta un plan de **migración de cintas cada 1–2 generaciones**, que es lo que gestionaría el
módulo "Obsolescence" de ArGON. Cada migración queda registrada como evento PREMIS
`migration`.

## 9. Gestión de color y reconstrucción (inspirado en ADSM)

**Objetivo:** que dentro de 20 o más años se pueda **reconstruir el color tal como se aprobó**
y volver a sacarlo para pantallas que hoy no existen. Se toma la idea del Academy Digital
Source Master (IMF App #5 / ACES), que pide obligatoriamente la información de color, y se
lleva a todo el CPP, sea cual sea el flujo de color del proyecto.

### 9.1 Qué se guarda ("kit de reconstrucción de color")

| Elemento | Formato recomendado | Para qué |
|---|---|---|
| **Espacio de trabajo y pipeline** | Ficha de texto + EBUCore techMD (primarios, transferencia, matriz) | Saber en qué espacio estaba el máster (ACES AP0/AP1, P3‑D65, Rec.709, Rec.2020/PQ…) |
| **Transformaciones de entrada (IDT)** | ID ACES + fichero si es propio | Pasar del material de cámara a ACES |
| **Transformaciones de salida (ODT/Output Transform)** | ID ACES (ACESAuthoringInformation, como exige ADSM) | Reproducir cada versión aprobada (cine P3, HDR PQ, SDR 709) |
| **Look (LMT)** | **CLF** (Common LUT Format, Academy) o CTL | El look creativo global, separado de la salida |
| **Metadatos de pipeline ACES** | **AMF** (ACES Metadata File) por versión o por plano | Enlaza IDT, LMT y ODT con versiones de ACES. Es la evolución de lo que planteaba ADSM |
| **Corrección por plano** | **ASC CDL** (.cdl/.ccc) y/o EDL con CDL | Rehacer el etalonaje primario aunque cambie el software |
| **LUTs de show/set** | CLF (preferido); .cube solo como copia de compatibilidad | LUTs de rodaje y de dailies |
| **Proyecto de etalonaje** | Export nativo (p. ej. DaVinci .drp/.dra) **solo como complemento** | Útil a corto plazo; no es un formato de preservación |
| **Display de referencia** | Ficha: monitor/proyector, primarios, punto blanco, luminancia, metadatos HDR (ST 2086, MaxCLL/MaxFALL) | Saber con qué se aprobó el color |
| **Fotogramas de referencia** | TIFF/EXR de planos clave, en el espacio de trabajo **y** renderizados con cada ODT | Comprobar visualmente que la reconstrucción coincide |
| **Cartas de color / test patterns** | EXR/DPX de la carta en cada salida | Calibrar y verificar en el futuro |

### 9.2 Dónde va dentro del CPP
- Si el máster es **IMF App #5 (ACES)**, entra como `componentizedPackage`, y la información
  ACES viaja en su CPL. Es el caso ADSM.
- El **kit de color** va en un `extraPackage` dedicado (por ejemplo, `colorPipeline`) con
  AMF, CLF, CDL, fichas y fotogramas de referencia. Si la norma no admite algún formato en el
  perfil restringido, va en `ancillaryData`.
- En el **techMD EBUCore** de cada subpaquete de imagen: primarios, transferencia, matriz y
  profundidad de bits. mediainfo ya lo extrae.
- En **PREMIS**: un evento de "color grading/approval" con el agente (colorista, supervisor)
  y la fecha, ligado a cada versión.

### 9.3 Cambios en ArGON
- Nueva entidad **`ColorPipeline`** (una por `WorkVersion`) con estos campos:
  - `workflow` (ACES | Resolve Color Managed | Rec709 directo…);
  - `aces_version`, `working_space`, `idt[]`, `output_transforms[]`, `lmt_keys[]`,
    `amf_keys[]`, `cdl_key`;
  - `reference_display`, `hdr_metadata`, `reference_frames[]`, `colorist`, `approved_by`,
    `approved_at`.

  Como en el resto de ArGON, **solo se guardan rutas relativas** del servidor, nunca los
  ficheros.
- **Comprobación en el paso 1 (ingesta):** con el perfil "Preservación OXIDO", el paquete no
  se construye si falta el kit mínimo: workflow, output transform(s), LMT o CDL, display de
  referencia y fotogramas de referencia.
- **Trabajo de Rocky `color_refs`** (opcional): genera los fotogramas de referencia
  aplicando cada output transform a planos clave (OpenColorIO/ACES), para no depender de la
  sala de color.

### 9.4 Perfil OXIDO
Esta sección es la primera regla propia del **Perfil OXIDO**: *"Todo CPP conforme al perfil
OXIDO incluye el kit de reconstrucción de color de cada versión"*. Va más allá de la
EN 17650 (que no lo exige) sin romperla. Se puede validar con una regla Schematron adicional
sobre el packing list.
