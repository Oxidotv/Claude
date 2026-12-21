# ArGON · Memoria del proceso de preservación CPP

*Documento vivo · Última actualización: 2026-11-28*
*Documentos relacionados: `manual-argon.md` (manual operativo) · `investigacion-cpp-en17650.md` (investigación) · `diseno-modulo-cpp.md` (diseño técnico) · `protocolo-sonido.md` + `entregas/OXIDO-Sound-Delivery-Spec-v0.1.pdf` (sonido)*

---

## 1. Propósito

Este documento registra **cómo preserva OXIDO una obra cinematográfica con ArGON**: qué pasos
se siguen, quién hace cada uno, en qué sistema y qué evidencia queda. Es la referencia operativa
del proceso y el registro de las decisiones tomadas.

## 2. Glosario mínimo

| Término | Significado |
|---|---|
| **CPP** | *Cinema Preservation Package*: paquete de preservación definido por la norma europea **EN 17650:2022** |
| **Subpaquete** | Cada componente del CPP: `imagePackage` (DPX/TIFF/EXR), `soundPackage` (WAV), `timedTextPackage` (subtítulos), `audiovisualPackage` (MXF/MOV), `componentizedPackage` (DCP/IMF), `extraPackage` (documentos) |
| **descMD / techMD / digiProvMD** | Metadatos descriptivos (EBUCore), técnicos (EBUCore) y de procedencia (PREMIS) |
| **Packing list** | Inventario METS con el SHA‑256 de cada fichero: `preservationPackingList.xml` (raíz) y `packingList.xml` (por subpaquete) |
| **cenpackager** | Software de referencia del CEN (MIT) que **construye** el CPP |
| **CaPPuSChIno** | Validador Schematron de la CST (MIT) que **comprueba** las reglas de la norma |
| **SVRL** | Informe de validación que genera CaPPuSChIno |
| **Fixity** | Verificación periódica de integridad: se recalculan los SHA‑256 y se comparan con los packing lists |
| **Rocky** | Servidor on‑premise de OXIDO donde corre el worker de ArGON |
| **LTFS** | Formato de cinta LTO que guarda una carpeta tal cual |

## 3. Actores y sistemas

| Actor / sistema | Papel |
|---|---|
| **ArGON (Base44)** | Catálogo de obras y versiones, metadatos, cola de trabajos, interfaz e historial. **Nunca guarda media** |
| **Rocky (worker)** | Ejecuta los trabajos pesados: empaquetar, validar, calcular hashes y escribir y verificar LTO |
| **QNAP** | Zona de trabajo: aquí vive el CPP mientras se construye y valida |
| **LTO‑9 (LTFS)** | Copias de preservación A y B |
| **Operador de preservación** | Prepara el material, lanza los trabajos y revisa los fallos |
| **Supervisor / QC** | Aprueba el paquete antes de pasarlo a cinta |
| **Socio externo (opcional, USA)** | Verificación independiente y/o custodia de la copia fuera del edificio |

## 4. Workflow de punta a punta

```
 [0 Alta] → [1 Ingesta] → [2 Metadatos] → [3 Build] → [4 Validación] → [5 Aprobación]
                                               ↑              │ falla
                                               └── corrección ┘
 → [6 Escritura LTO A+B] → [7 Verificación de lectura] → [8 Archivado] → [9 Fixity periódico]
                                                                       → [10 Migración / acceso]
```

### Paso 0 · Alta de la obra (ArGON)
- **Quién:** operador.
- **Qué:** crear `Work` (título, título original, año, director, productora) y sus
  `WorkVersion` (Theatrical, OTT, Internacional…).
- **Requisito CPP:** identificador **ISAN** y/o **EIDR**, y los campos mínimos de **EN 15744**.
- **Salida:** la obra existe en ArGON. Sin identificador no se puede crear el paquete.

### Paso 1 · Ingesta del material (QNAP)
- **Quién:** operador.
- **Qué:** copiar al QNAP las fuentes de la versión: DCP/IMF, secuencias DPX/TIFF/EXR, stems
  WAV, subtítulos, y documentos como guion, contratos, EDL o LUTs.
- **Control:** hash de origen a destino al copiar, y anotar la procedencia (de dónde viene
  cada fuente).
- **Comprobación de perfil:** ArGON avisa si una fuente **no está permitida** en el perfil
  "conservación a largo plazo" (por ejemplo, un ProRes suelto).
- **Kit de color (perfil OXIDO):** reunir el pipeline de color, los output transforms,
  el LMT (CLF), los CDL, el AMF, la ficha del display de referencia y los fotogramas de
  referencia. Sin este kit no se construye el paquete. Ver `diseno-modulo-cpp.md` §9.
- **Sonido (perfil OXIDO):** recibir printmaster, stems DME, M&E, diálogo y, si existen,
  Atmos (ADM BWF), doblajes, audiodescripción y sonido directo, según la *OXIDO Sound
  Delivery Spec*. Rocky ejecuta `audio_qc` (formato, duración/TC, loudness, suma de stems,
  M&E sin diálogo). Ver `protocolo-sonido.md`.
- **Salida:** rutas de cada fuente registradas en ArGON, con su tipo de subpaquete.

### Paso 2 · Metadatos descriptivos (ArGON)
- **Quién:** operador, con datos que ArGON ya tiene: cast, créditos, música, subtítulos y
  versiones.
- **Qué:** ArGON genera el **descMD de obra** y el **descMD de variante** (EBUCore) según la
  tabla de mapeo ArGON → EN 17650.
- **Perfil CST:** **cast y créditos obligatorios**.
- **Salida:** XML descriptivos listos para que Rocky los descargue.

### Paso 3 · Construcción del CPP (Rocky · trabajo `cpp_build`)
- **Quién:** el operador pulsa **Crear CPP**; Rocky lo ejecuta.
- **Qué:** cenpackager hace lo siguiente:
  - `-c` crea la carpeta raíz, con **nombre sin guion bajo** (cláusula 6.3.2);
  - `-a` añade cada fuente como subpaquete y genera su techMD con mediainfo;
  - calcula el **SHA‑256** de cada fichero y escribe los packing lists METS;
  - incorpora el descMD y el digiProvMD (PREMIS, con el evento `ingestion`).
- **Salida:** CPP completo en el QNAP. En ArGON, `CppPackage.state = built`.

### Paso 4 · Validación (Rocky · trabajo `cpp_validate`)
- **Qué:** dos niveles, obligatorios los dos.
  1. **XSD:** METS, EBUCore, PREMIS y playlist.
  2. **Schematron (CaPPuSChIno):** las aproximadamente 305 reglas de la EN 17650, con el
     **perfil CST** por defecto.
- **Salida:** informe SVRL guardado en `checkerReports/` dentro del CPP. ArGON muestra los
  fallos agrupados por fichero y regla.
  - Sin fallos: `state = valid`.
  - Con fallos: `state = invalid`, se corrige y se vuelve al paso 2 o 3.
- **Evidencia:** evento PREMIS `validation` y `CppEvent`.

### Paso 5 · Aprobación (ArGON)
- **Quién:** supervisor/QC.
- **Qué:** revisar el informe y el contenido (versión correcta, pistas completas) y aprobar.
- **Opcional:** el socio externo valida a distancia con **solo los XML**, que pesan kilobytes,
  y su informe se añade a `checkerReports/`.
- **Salida:** `CppPackage` aprobado, con quién lo aprobó y cuándo.

### Paso 6 · Escritura en LTO (Rocky · trabajo `lto_write`)
- **Qué:** escribir el CPP en **dos cintas LTO‑9 (A y B) en LTFS**.
- **Nota:** las cintas LTO‑9 nuevas pasan una calibración inicial, de minutos a unas 2 h.
- **Salida:** códigos de barras de las cintas asociados al paquete.

### Paso 7 · Verificación de lectura (Rocky, dentro de `lto_write`)
- **Qué:** **releer cada cinta** y comparar todos los SHA‑256 con los packing lists.
- **Regla:** si una cinta no coincide, se reescribe. **Nunca** se archiva con una sola copia
  verificada.
- **Evidencia:** evento PREMIS `fixity check` por cinta.

### Paso 8 · Archivado y custodia
- **Qué:** `state = archived`.
  - La cinta A va a la bóveda de OXIDO.
  - La cinta B se guarda **fuera del edificio**, en otra sede o con el socio en USA.
  - Se registran las ubicaciones en `storage_locations`.
- **QNAP:** la copia de trabajo se libera o se conserva según el acuerdo con el cliente.
- **Regla 3‑2‑1:** tres copias, dos soportes, una fuera del edificio.

### Paso 9 · Fixity periódico (Rocky · trabajo `fixity`)
- **Frecuencia:** el QNAP mensual o semanal, si conserva la copia; las cintas LTO anual,
  porque exige leerlas enteras.
- **Resultado:** cualquier discrepancia pone `fixity_ok = false` y genera una alerta. Se
  restaura desde la otra copia.

### Paso 10 · Migración y acceso
- **Migración:** cada 1–2 generaciones de LTO (LTO‑10 rompería la compatibilidad, pendiente
  de confirmar). Se copia, se verifica y se registra el evento PREMIS `migration` (módulo
  "Obsolescence").
- **Acceso:** se restaura el CPP o se extrae una versión (DIP: DCP, IMF o proxy) a partir de
  sus playlists.

## 5. Estados del paquete

`draft → built → valid | invalid → approved → archived`
- `invalid` vuelve a `built` tras corregir.
- `archived` puede marcar `fixity_ok = false`, lo que dispara restaurar y reverificar.

## 6. Evidencia que queda de cada paquete

| Evidencia | Dónde |
|---|---|
| SHA‑256 de cada fichero | `preservationPackingList.xml` y `packingList.xml` (dentro del CPP) |
| Informes de validación (propios y de terceros) | `checkerReports/` (dentro del CPP) |
| Historial de procedencia | `digiProvMD` PREMIS (dentro del CPP) y `CppEvent` (ArGON) |
| Ubicación de cada copia | `CppPackage.storage_locations` (ArGON) |
| Quién hizo, aprobó y verificó cada paso | `CppEvent.agent` (ArGON) |

## 7. Registro de decisiones

| # | Fecha | Decisión | Motivo |
|---|---|---|---|
| D1 | 2026-11-28 | Usar como base la **EN 17650 (CPP)**, no un formato propio | Ver §8 |
| D2 | 2026-11-28 | El trabajo pesado se hace en **Rocky**; Base44 solo guarda metadatos y estado | Base44 corre en Workers: no admite binarios, Python ni Java, ni ficheros de varios TB. Se reutiliza el contrato de worker que ArGON ya tiene |
| D3 | 2026-11-28 | Construir con **cenpackager** y validar con **CaPPuSChIno** | Son las herramientas de referencia, con licencia MIT |
| D4 | 2026-11-28 | **Perfil CST** por defecto | Corrige erratas documentadas de la norma (informe CST/VDM 2024) y coincide con los datos que ArGON ya captura |
| D5 | 2026-11-28 | Almacenamiento: **QNAP** como zona de trabajo y **2× LTO‑9 LTFS** como preservación | Regla 3‑2‑1, coste por TB y longevidad |
| D6 | 2026-11-28 | Validación externa (socio en USA) **opcional** | La norma no la exige; aporta confianza y una copia fuera del edificio |
| D8 | 2026-11-28 | Incluir un **kit de reconstrucción de color** (ACES/AMF/CLF/CDL, display de referencia, fotogramas de referencia) como regla del Perfil OXIDO | Tomado de ADSM: que el color aprobado se pueda reconstruir a futuro |
| D9 | 2026-11-28 | **Protocolo de sonido**: BWF 48/24, printmaster + DME + M&E obligatorios, kit de reconstrucción sonora, ADM BWF para inmersivo y QC automático | Equilibrar el rigor de imagen y sonido; el M&E y los stems permiten doblajes y remezclas futuras |
| D10 | 2026-11-28 | **Tres specs de entrega** (imagen + color, sonido, complementarios) con la misma estructura: formato técnico, entregables obligatorios y condicionales, nomenclatura sin guion bajo, `CHECKSUMS.sha256`, QC de recepción (`picture_qc`, `audio_qc`, `ancillary_qc`) y hoja de aceptación | El CPP solo es tan completo como lo que se recibe; las specs fijan la entrega desde el origen. Formatos abiertos obligatorios (PDF/A, CSV/XML, TIFF, IMSC1) |
| D11 | 2026-11-28 | **Todo archivo del proyecto vive en Rocky** (carpeta del proyecto + packing list). Nada se sube a la nube de Base44. App macOS "ArGON Ingest" para enviar por la red local con verificación SHA‑256 | Hoy hay tres flujos mezclados (rutas a mano, subidas a Base44, lecturas en el navegador que no guardan el original). Unificar reduce errores, evita que salga media a Internet y deja la carpeta lista para el CPP. Ver `diseno-argon-ingest.md` |
| D12 | 2026-12-21 | **Módulo Inventory = soportes físicos** (LTO, discos, película, video) con ubicación, custodio, contenido y cadena de custodia. Admite **lotes** sin códigos de barras que se desglosan después. Las cintas grabadas por el worker CPP entran solas. Regla: **solo se importan datos del mismo proyecto que existe en ArGON**. Una primera importación trajo 6 registros de *Archival* de Oxido de otros proyectos (Sky 2, ADENTRO) y se retiraron de ArGON el mismo día; Oxido no tiene registros de archivo de 35 Días | Unifica en ArGON el control físico del archivo. Los registros de Oxido eran órdenes de archivo (p. ej. 34 cintas por orden), no cintas individuales |
| D7 | pendiente | Comprar EN 17650, CEN/TR 17862 y EN 15744 | Hacen falta para la tabla de mapeo de metadatos |

## 8. ¿Versión propia o norma europea? (análisis de D1)

**Recomendación: basarse en la EN 17650 y publicar un "Perfil OXIDO / ArGON" encima de ella,
no inventar un formato propio.**

1. **"Europeo" solo de nombre.** Las piezas del CPP son estándares internacionales, varios
   de ellos estadounidenses: **METS** y **PREMIS** los mantiene la Library of Congress de
   EE. UU.; DCP e IMF son normas **SMPTE**, organismo con sede en EE. UU.; EBUCore es
   internacional. La EN 17650 solo define cómo combinarlas.
2. **Un formato propio va contra la preservación.** Si solo ArGON sabe leerlo, dentro de
   20 años nadie podrá abrirlo sin ArGON. Un formato normalizado sí se puede abrir sin
   depender de vosotros, y eso es lo que paga el cliente.
3. **Interoperabilidad comercial.** Las coproducciones con España y Francia (Ibermedia,
   ventas internacionales), las filmotecas europeas y los estudios con sede europea, como
   StudioCanal, ya conocen el CPP. Hablar ese idioma abre la puerta.
4. **Herramientas gratuitas y ya probadas.** cenpackager y CaPPuSChIno (MIT) y la experiencia
   de VDM con StudioCanal. Partir de cero costaría años de trabajo y no aportaría credibilidad.
5. **La ventaja no se pierde, se traslada.** Ser de los primeros en el continente americano
   que implementan la EN 17650 de forma operativa *es* la diferenciación. Lo propio de OXIDO
   está en:
   - el **perfil OXIDO**: subconjunto documentado y restricciones extra, como hacen los
     perfiles de aplicación de IMF;
   - **identificadores americanos**: **EIDR** (el que usan los estudios y plataformas de
     EE. UU.) junto con ISAN;
   - **documentación y metadatos en español e inglés**;
   - **ArGON** como herramienta: CCSL, cast, créditos y música alimentan el CPP
     automáticamente, algo que otros no tienen;
   - el **servicio**: custodia en LTO, fixity y validación cruzada con el socio de USA.
6. **Margen dentro de la norma.** Lo que la norma no cubre va en `extraPackage`,
   `ancillaryData` o en perfiles no restringidos, sin romper la conformidad.
7. **Influir en la próxima revisión.** La CST tiene erratas listas para la revisión. OXIDO
   puede sumarse con propuestas desde América, por ejemplo soporte de EIDR o metadatos
   en español.

**Cuándo tendría sentido algo propio:** solo para lo que el CPP no cubre (por ejemplo, el
inventario de producción previo a la preservación) y siempre **exportable** al CPP.

> **Verificación (2026-11-28)** de las referencias americanas:
> - **Library of Congress (LoC):**
>   - Es la **agencia gestora de PREMIS**, que la EN 17650 usa para la procedencia.
>   - Su **Recommended Formats Statement** (2025‑2026) recoge la obra cinematográfica final
>     y lista **IMF (SMPTE)** como formato preferido para vídeo en fichero.
>   - La LoC orienta qué *formatos* son preferibles, pero **no define un paquete de
>     preservación de obra** equivalente al CPP.
>   - Pendiente de confirmar en la fuente oficial: que la LoC mantiene también METS.
> - **Academy, *The Digital Dilemma*:**
>   - El informe de 2007 (Science and Technology Council) concluyó que *no existe un formato
>     o proceso de máster digital de archivo con la longevidad del fotoquímico*.
>   - *Digital Dilemma 2* (con el NDIIPP de la LoC) se centró en cineastas independientes,
>     documentalistas y archivos sin ánimo de lucro.
>   - Son **diagnósticos**, no formatos.
> - **Academy Digital Source Master (ADSM):**
>   - Es la respuesta práctica de la Academy: un máster de archivo basado en **IMF
>     Application #5 / ACES (SMPTE ST 2067‑50)**, con más restricciones (información ACES
>     obligatoria, LMT y metadatos sidecar).
>   - Es lo más cercano en EE. UU., pero **cubre el máster de imagen, no la obra completa**
>     con documentación, procedencia y versiones como el CPP.
>   - Las fuentes son de 2018–2019 y no he confirmado su estado actual.
>   - **Encaja dentro del CPP**: un IMF App #5 entra como `componentizedPackage`.
> - **EN 17650 en América:** no he encontrado implementaciones públicas en EE. UU., México,
>   Brasil, Canadá ni Argentina. La norma sí se vende en EE. UU. a través de **ANSI**
>   (edición DIN).
>
> **Conclusión:** la premisa se sostiene con matices. En América existen diagnósticos (LoC y
> la Academy) y un máster de imagen de archivo (ADSM/IMF), pero **no hay un paquete de
> preservación de obra completa en uso**. Argumento comercial preciso: *"primer servicio
> operativo en América de preservación conforme a EN 17650, compatible con IMF/ADSM"*.

## 9. Pendientes

- [ ] Comprar EN 17650, CEN/TR 17862 y EN 15744 (D7).
- [ ] Tabla de mapeo ArGON → EBUCore descMD (obra/variante) y techMD.
- [x] Entidades `CppPackage` y `CppEvent`, y campos ISAN/EIDR en `Work` (2026-12-21).
- [x] Tipos de trabajo `cpp_build`, `cpp_validate`, `lto_write` y `fixity` en ArGON (funciones `cppPackage`, `cppJob`, `workerPull`/`workerFinish`) y en Rocky (`rocky-ingest/argon_ingest/cpp_worker.py`); pantallas **CPP Package** y **Fixity** (2026-12-21). Pendiente: probar con cenpackager y CaPPuSChIno reales en Rocky.
- [x] Módulo **Inventory** (soportes físicos, movimientos, lotes) (2026-12-21).
- [x] Módulo **Provenance**: línea de tiempo de sólo lectura por proyecto (archivos en Rocky, versiones, eventos CPP, movimientos de soportes y trabajos terminados de Rocky), con filtros, CSV e informe de procedencia imprimible/PDF. Función `provenance`; no crea datos nuevos (2026-12-21).
- [x] Módulo **Rights** (entidad `RightsRecord`, función `rights`, sólo admins leen y editan): cadena de titularidad y licencias (música, archivo, talento, distribución…), territorios ISO, medios, plazo o perpetuidad, exclusividad, restricciones y crédito obligatorio; avisos a 180/90 días del vencimiento; cobertura de cues de música por licencias vigentes. Los contratos firmados quedan en Rocky (`06-LEGAL`) y ArGON sólo guarda la ruta. Los derechos aparecen en Provenance sólo para admins (2026-12-21).
- [x] Módulo **Obsolescence** (entidad `FormatRisk`, función `obsolescence`, edición sólo admins): registro de soportes y formatos con estado (current/watch/migrate/obsolete), riesgo, edad máxima por soporte, reemplazo y acción; valores por defecto de OXIDO (LTO‑9 actual, LTO‑8 vigilar, LTO‑7 migrar, LTO‑6 o anterior obsoleto; discos/SSD 5 años; cinta de video crítica; DPX/EXR/TIFF/BWF/IMF/PDF/A bajos; ProRes, raw de cámara, Office, Final Draft y AAF a vigilar). Cruza el registro con Inventory (plan de migración) y con los archivos en Rocky por extensión; revisión anual de cada entrada (2026-12-21). Pendiente: confirmar la compatibilidad de lectura de LTO‑10 antes de comprar unidades.
- [x] Módulo **Storage** (entidad `StorageSite`, función `storage`, edición sólo admins): sitios (NAS, servidor, bóveda, almacén externo, socio) con papel en el archivo (copia de trabajo, LTO A, LTO B), ciudad, custodio, capacidad, posiciones, rango ambiental (por defecto 16–25 °C y 20–50 % HR para cinta) y lecturas/inspecciones. Comprueba que las dos copias LTO verificadas de cada paquete estén en sitios distintos (y avisa si comparten ciudad), usando el sitio actual de cada cinta en Inventory; lista los sitios escritos en Inventory que no están registrados (2026-12-21). Pendiente: dar de alta QNAP, bóveda OXIDO y el sitio de la copia B.
- [x] Limpieza de ArGON (2026-12-21): se quitaron 38 dependencias npm sin uso (Stripe, three.js, Leaflet, Quill, jsPDF, html2canvas, moment, lodash, framer-motion, recharts, @tanstack/ai, zod y componentes Radix no usados), 28 componentes de interfaz y 3 archivos muertos. Las 11 pantallas de proyecto se movieron de los archivos de ruta `project.*` (que sólo redirigen a Reports) a `src/components/pages/`, porque Reports las importaba desde rutas y eso metía todo en el bundle principal. El logo del Excel se carga sólo al exportar. Bundle principal: 409 KB → 186 KB gzip. Las funciones `worker*` e `ingest*` no tienen llamadas en la app porque las usa Rocky: se conservan.
- [ ] Instalar en Rocky mediainfo, cenpackager, CaPPuSChIno (Podman) y LTFS, y conectar la
      unidad LTO‑9 por SAS.
- [ ] Dimensionar el QNAP y montarlo en Rocky (NFS a 10 GbE).
- [ ] Definir el acuerdo con el socio de USA: validación remota y/o custodia de la cinta B.
- [ ] Redactar el "Perfil OXIDO" v0.1 (primera regla: kit de color, D8).
- [ ] Entidad `ColorPipeline` en ArGON y trabajo `color_refs` en Rocky.
- [ ] Entidad `SoundDeliverable`, trabajo `audio_qc` y "OXIDO Sound Delivery Spec" (D9).
- [ ] Trabajos `picture_qc` y `ancillary_qc`; versión en inglés de las tres specs (D10).
- [ ] Seguir el GitLab `cst-cpp`, donde está anunciada una herramienta todo en uno y un
      registro de metadatos.
