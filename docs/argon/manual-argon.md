# Manual de procesos de ArGON · Preservación digital OXIDO

*Versión 0.1 · 2026-11-28*

Este manual reúne **los procedimientos operativos** de ArGON. Cada capítulo dice qué hacer,
quién lo hace y dónde queda registrado. El detalle técnico está en los documentos enlazados.

| Documento | Para qué |
|---|---|
| `memoria-workflow-cpp.md` | Flujo completo del CPP, registro de decisiones y pendientes |
| `diseno-modulo-cpp.md` | Diseño técnico: entidades, trabajos de Rocky, almacenamiento y color |
| `protocolo-sonido.md` | Protocolo de sonido (fundamentos y reglas del Perfil OXIDO) |
| `entregas/OXIDO-Picture-Delivery-Spec-v0.1.pdf` | **Para enviar a laboratorios, salas de color, VFX y finishing** |
| `entregas/OXIDO-Sound-Delivery-Spec-v0.1.pdf` | **Para enviar a los estudios de sonido** |
| `entregas/OXIDO-Ancillary-Delivery-Spec-v0.1.pdf` | **Para enviar a productoras y casas de subtitulado (subtítulos, reportes, legales, promo)** |
| `investigacion-cpp-en17650.md` | Investigación de la norma, cenpackager y CaPPuSChIno |

---

## Capítulo 1 · Roles

| Rol | Responsabilidades en ArGON |
|---|---|
| **Coordinador de entregas** | Envía las especificaciones a los proveedores, recibe el material y registra las entregas |
| **Operador de preservación** | Ingesta en el QNAP, lanza los trabajos (QC, CPP, LTO) y corrige los fallos |
| **Supervisor / QC** | Revisa los informes y aprueba (imagen, color y sonido) |
| **Administrador** | Configura perfiles, rutas del servidor y usuarios |

## Capítulo 2 · Alta de la obra y de sus versiones
1. **Works › Nueva obra:** título, título original, año, director, productora,
   **ISAN/EIDR**.
2. Crear cada **versión**: Theatrical, OTT, Internacional, TV…
3. Asignar el **código corto** de la obra (p. ej. `MIPELI`). Lo usan las nomenclaturas de
   entrega.
4. Indicar los **destinos** de cada versión (cine, plataforma OTT, TV, distribuidor), porque
   determinan el loudness y los formatos.

## Capítulo 3 · Entrega y recepción de imagen y color
*(Spec para proveedores: `entregas/OXIDO-Picture-Delivery-Spec-v0.1.pdf`. Detalle técnico: `diseno-modulo-cpp.md` §9.)*

### 3.1 Antes del finishing
1. Enviar la **OXIDO Picture Delivery Spec** con:
   - el código de la obra y las versiones;
   - los destinos (cine, OTT, TV) y sus specs vigentes;
   - si habrá HDR / Dolby Vision y si el flujo es ACES.
2. Firmar la hoja de aceptación (sección 10 de la spec).

### 3.2 Recepción
1. Entrega en la estructura `01-DSM … 11-DOCS` con `CHECKSUMS.sha256`. Copiar al QNAP
   verificando los checksums.
2. Registrar en ArGON los masters de la versión y el **`ColorPipeline`** (kit de color).
3. Lanzar **`picture_qc`** (Rocky). Comprueba:
   - formato, resolución, bits, espacio de color y fps;
   - secuencia sin huecos ni duplicados;
   - número de cuadros coherente con el CCSL y el sonido;
   - negros y flashes, niveles y metadatos HDR;
   - validación IMF (Photon) y DCP (ClairMeta);
   - textless contra el máster;
   - fotogramas de referencia de color;
   - checksums.

### 3.3 Checklist mínima por versión
- [ ] Máster fuente sin compresión (DPX/TIFF/EXR)
- [ ] Textless con lista de eventos
- [ ] IMF App #2E (o #5 si es ACES)
- [ ] DCP SMPTE sin cifrar (si hay cine)
- [ ] HDR + metadatos / SDR derivado (si existen)
- [ ] Kit de reconstrucción de color completo
- [ ] EDL/AAF/XML de conformado, lista de VFX e informe de QC del laboratorio
- [ ] `picture_qc` aprobado y color aprobado (colorista / DF / director)

## Capítulo 4 · Entrega y recepción de sonido

### 4.1 Antes de la mezcla
1. Enviar al estudio de sonido la **OXIDO Sound Delivery Spec** (PDF) junto con:
   - el código de la obra y los nombres de las versiones;
   - los **destinos y sus especificaciones vigentes** (plataformas OTT, TV, cine);
   - si la obra tendrá **Dolby Atmos**. Cuando lo haya, se exige siempre ADM BWF, el
     *master file set*, los re‑renders y los datos de renderizado.
2. Firmar la hoja de aceptación (sección 11 de la spec). Cualquier desviación se acuerda por
   escrito **antes** de la entrega.

### 4.2 Recepción
1. El estudio entrega en la estructura `01-PRINTMASTER … 11-DOCS` con `CHECKSUMS.sha256`.
2. El operador copia la entrega al QNAP, verificando los checksums al copiar.
3. En ArGON, en la versión correspondiente, registrar cada **entregable de sonido**
   (`SoundDeliverable`): tipo, idioma, formato, layout, TC, ficha de monitoreo y loudness.
4. Lanzar **`audio_qc`** (Rocky). Comprueba formato, duración/TC, loudness y True Peak,
   canales, fase, suma de stems, M&E sin diálogo e integridad.

### 4.3 Resultado del QC
- **Aceptado:** el supervisor de sonido u OXIDO aprueba, y queda registrado quién y cuándo.
- **Avisos:** revisión **manual** obligatoria (p. ej. posible voz en el M&E). Se documenta la
  decisión.
- **Rechazado:** se envía el informe de QC al estudio, que reenvía **solo los ficheros
  afectados**.

### 4.4 Checklist mínima por versión (Perfil OXIDO, reglas S1–S4)
- [ ] Printmaster en cada formato entregado (5.1 / 7.1 / 2.0)
- [ ] Stems DME (+ Foley si va aparte)
- [ ] M&E completo (5.1 y 2.0)
- [ ] Diálogo limpio
- [ ] Atmos, si existe: ADM BWF + master file set + re‑renders (7.1.4/7.1/5.1/2.0) +
      datos de renderizado
- [ ] Doblajes, audiodescripción y alternativas, si existen
- [ ] Ficha de monitoreo y loudness por mezcla
- [ ] Cue sheet musical y licencias (desde el módulo de Música de ArGON)
- [ ] `audio_qc` aprobado

## Capítulo 4b · Subtítulos, reportes y materiales complementarios
*(Spec para proveedores: `entregas/OXIDO-Ancillary-Delivery-Spec-v0.1.pdf`.)*

1. Enviar la **OXIDO Ancillary Delivery Spec** a la productora y a la casa de subtitulado o
   accesibilidad.
2. **Desde ArGON** (fuente válida): CCSL, cast, créditos, cue sheet musical y subtítulos
   revisados con las reglas de QC de ArGON. Exportarlos en PDF/A + XLSX/CSV.
3. **Recibir del proveedor:**
   - subtítulos por idioma (IMSC1; FN, SDH/CC y DCST si aplican);
   - lista de diálogos, informes de QC, EDL/AAF;
   - reportes de rodaje y guion;
   - documentación legal, ficha y sinopsis, key art, stills y tráiler;
   - memo de entrega con checksums.
4. Lanzar **`ancillary_qc`**. Comprueba:
   - inventario contra el memo;
   - PDF/A válido (veraPDF), TTML válido;
   - sincronía y reglas de los subtítulos;
   - coherencia de versión entre CCSL, diálogos, créditos y cue sheet;
   - checksums.
5. Los documentos **legales** se marcan como de acceso restringido.

### Checklist mínima por versión
- [ ] Subtítulos por idioma entregado (+ FN, SDH/CC si aplica)
- [ ] CCSL, lista de diálogos, créditos, cast y cue sheet (ArGON)
- [ ] Informes de QC de imagen, sonido y subtítulos
- [ ] EDL/AAF/XML final y lista de VFX
- [ ] Cadena de titularidad y licencias de música (y de archivo si existe)
- [ ] Ficha de la obra (EN 15744) y sinopsis
- [ ] Memo de entrega con checksums
- [ ] `ancillary_qc` aprobado

## Capítulo 5 · Construcción y validación del CPP
1. Con imagen y color, sonido y complementarios aprobados (capítulos 3, 4 y 4b), pulsar **Crear CPP** en la versión. Rocky ejecuta
   `cpp_build`.
2. Rocky ejecuta **`cpp_validate`** (XSD + CaPPuSChIno, perfil CST).
3. Revisar los fallos por fichero y regla. Corregir y volver a construir.
4. El supervisor **aprueba** el paquete.

## Capítulo 6 · Resguardo en LTO
1. Lanzar **`lto_write`**: dos cintas LTO‑9 (A y B) en LTFS, con verificación de lectura.
2. Registrar los códigos de barras y las ubicaciones: la cinta A en la bóveda de OXIDO; la
   B fuera del edificio o con el socio.
3. El paquete pasa a `archived`.

## Capítulo 7 · Mantenimiento
- **Fixity:** QNAP mensual; LTO anual. Una discrepancia genera una alerta y se restaura
  desde la otra copia.
- **Migración:** cada 1–2 generaciones LTO, registrada como evento `migration`.
- **Acceso:** restaurar el CPP o generar entregas derivadas (DCP/IMF/mezclas por destino) a
  partir de las playlists.

## Capítulo 8 · Control de versiones del manual
| Versión | Fecha | Cambios |
|---|---|---|
| 0.1 | 2026-11-28 | Primera versión: alta, imagen/color, sonido (con Atmos y destinos OTT/tradicionales), CPP, LTO y mantenimiento |
| 0.2 | 2026-11-28 | Specs de imagen y de complementarios; capítulos 3 y 4b; QC `picture_qc` y `ancillary_qc` |
| 0.3 | 2026-11-28 | Apéndice A: glosario de términos |

---

## Apéndice A · Glosario de términos

Términos usados en este manual, en las specs de entrega y en los documentos de diseño, por
orden alfabético. Entre paréntesis, la norma o fuente de referencia.

| Término | Definición |
|---|---|
| **2-pop** | Pitido de un cuadro situado 2 segundos antes del primer cuadro de acción. Sirve para comprobar la sincronía entre imagen y sonido |
| **AAF** | *Advanced Authoring Format*. Formato de intercambio de proyectos de edición y mezcla (pistas, cortes, automatizaciones) entre programas |
| **ACES** | *Academy Color Encoding System*. Sistema de gestión de color de la Academy, con espacios de trabajo AP0/AP1 y transformaciones estandarizadas (SMPTE ST 2065) |
| **ADM / ADM BWF** | *Audio Definition Model* (ITU‑R BS.2076). Metadatos que describen objetos y canales de una mezcla inmersiva. Un ADM BWF es un WAV con esos metadatos: el formato abierto para preservar Atmos |
| **ADSM** | *Academy Digital Source Master*. Propuesta de la Academy de un máster de archivo basado en IMF App #5 + ACES |
| **AIP / SIP / DIP** | Paquetes del modelo OAIS: de **archivo**, de **ingesta** y de **difusión**. El CPP funciona como SIP y, con los eventos de preservación, como AIP |
| **AMF** | *ACES Metadata File*. XML que registra qué transformaciones ACES (IDT, LMT, ODT) se aplicaron a una versión o a un plano |
| **ancillaryData** | Carpeta del CPP para datos auxiliares (documentos sueltos, informes) |
| **ArGON** | Plataforma de OXIDO (en Base44) para la gestión y preservación de obras: CCSL, cast, créditos, música, subtítulos y paquetes CPP |
| **ASC CDL** | *Color Decision List* de la American Society of Cinematographers. Corrección primaria de color (slope, offset, power, saturación) en un formato que no depende del software |
| **Atmos (Dolby Atmos)** | Formato de sonido inmersivo basado en canales fijos (*beds*) y objetos con posición en el espacio |
| **audio_qc / picture_qc / ancillary_qc** | Trabajos de control de calidad automático que ejecuta Rocky al recibir sonido, imagen o complementarios |
| **Base44** | Plataforma en la nube donde corre ArGON (interfaz, datos y funciones). No almacena media |
| **BCP‑47** | Norma de códigos de idioma y región (es‑MX, es‑ES, pt‑BR, en‑US) |
| **bext** | Bloque de metadatos de un Broadcast WAV: descripción, originador, fecha, timecode y loudness |
| **BWF** | *Broadcast Wave Format* (EBU Tech 3285). WAV con metadatos profesionales. Formato estándar de entrega de sonido |
| **CaPPuSChIno** | Validador de la CST (licencia MIT) que comprueba con Schematron las reglas de la EN 17650 en los XML del CPP |
| **CCSL** | *Combined Continuity & Spotting List*. Documento plano a plano con TC, descripción, diálogos, subtítulos, música y créditos. Lo genera ArGON |
| **CEA‑608/708** | Normas de closed captions para televisión en EE. UU. (fichero SCC como derivado) |
| **cenpackager** | Software de referencia del CEN (licencia MIT) que construye el CPP |
| **CEN / CEN/TC 457** | Comité Europeo de Normalización y su comité técnico de preservación de cine digital, autor de la EN 17650 |
| **CHECKSUMS.sha256** | Fichero que acompaña a cada entrega con el SHA‑256 de cada fichero |
| **CLF** | *Common LUT Format* (Academy). Formato XML abierto para LUTs y transformaciones de color |
| **Closed captions (CC)** | Subtítulos para personas sordas que el espectador puede activar o desactivar, típicos de la TV de EE. UU. |
| **componentizedPackage** | Subpaquete del CPP para paquetes compuestos como un DCP o un IMF |
| **CPL** | *Composition Playlist*. XML de un DCP o IMF que indica qué pistas se reproducen y en qué orden |
| **CPP** | *Cinema Preservation Package* (EN 17650:2022). Paquete normalizado que reúne una obra, sus versiones, metadatos, procedencia e integridad |
| **CST** | Commission Supérieure Technique de l'Image et du Son (Francia). Autora de CaPPuSChIno y del informe CPP‑XSD |
| **Cue sheet** | Lista de las músicas de la obra con títulos, autores, editoriales, usos y duraciones |
| **DCP** | *Digital Cinema Package* (SMPTE ST 429). Paquete de proyección en sala |
| **DCST** | *D‑Cinema Subtitle* (SMPTE ST 428‑7). Subtítulos en formato de cine digital |
| **descMD / techMD / digiProvMD** | Ficheros de metadatos del CPP: **descriptivos** (EBUCore), **técnicos** (EBUCore) y de **procedencia** (PREMIS) |
| **Dialog‑gated** | Medición de loudness que solo tiene en cuenta los tramos con diálogo (la usan algunas plataformas) |
| **DME (stems)** | Submezclas de **D**iálogo, **M**úsica y **E**fectos que, sumadas, reproducen la mezcla final |
| **Dolby Vision** | Formato HDR con metadatos dinámicos por plano (XML) |
| **DPX** | Formato de secuencia de imágenes (un fichero por cuadro), estándar en cine, de 10 o 16 bit |
| **DSM** | *Digital Source Master*. Máster de imagen final, etalonado y conformado, en máxima calidad y sin compresión |
| **E&O** | Seguro de *Errors & Omissions* que exigen algunos distribuidores |
| **EBU R128** | Norma europea de loudness para TV: −23 LUFS integrado |
| **EBUCore** | Esquema de metadatos audiovisuales de la EBU. Se usa en el CPP para metadatos técnicos y descriptivos |
| **EDL** | *Edit Decision List* (CMX 3600). Lista de cortes con timecodes |
| **EIDR** | *Entertainment Identifier Registry*. Identificador único de obras y versiones que usan los estudios y plataformas de EE. UU. |
| **EN 15744 / EN 15907** | Normas europeas de identificación de obras cinematográficas: conjunto mínimo de metadatos y conjunto ampliado |
| **EN 17650** | Norma europea (2022) que define el Cinema Preservation Package |
| **EPK** | *Electronic Press Kit*. Material de prensa: entrevistas, making‑of, notas |
| **EXR (OpenEXR)** | Formato de imagen de alto rango dinámico en coma flotante. Contenedor de archivo ACES (SMPTE ST 2065‑4) |
| **extraPackage** | Subpaquete del CPP para material complementario (documentos, guiones, kit de color, sesiones) |
| **Fixity** | Verificación periódica de integridad: se recalculan los hashes y se comparan con los guardados |
| **Forced narratives (FN)** | Subtítulos que siempre se muestran: diálogos en otro idioma o textos en pantalla |
| **HDR / SDR** | Alto / estándar rango dinámico. HDR suele ser Rec.2020 PQ; SDR, Rec.709 |
| **IAB** | *Immersive Audio Bitstream* (SMPTE ST 2098‑2). Sonido inmersivo dentro de DCP o IMF |
| **IDT / ODT / Output Transform** | Transformaciones ACES de **entrada** (cámara a ACES) y de **salida** (ACES a una pantalla concreta) |
| **IMF** | *Interoperable Master Format* (SMPTE ST 2067). Formato de máster de intercambio. Aplicaciones: #2E (estudio), #4 (cinema mezzanine), #5 (ACES) |
| **imagePackage** | Subpaquete del CPP para secuencias de imagen (DPX, TIFF, EXR) |
| **IMSC1 (TTML)** | Perfil de subtítulos del W3C basado en XML. Formato abierto recomendado para preservar subtítulos |
| **ISAN** | *International Standard Audiovisual Number*. Identificador internacional de obras audiovisuales |
| **iXML** | Metadatos de grabación (escena, toma, pistas) en los WAV de sonido directo |
| **Kit de reconstrucción (color / sonido)** | Conjunto de transformaciones, fichas y referencias que permite reproducir en el futuro el color o la mezcla tal como se aprobaron (regla del Perfil OXIDO) |
| **KDM** | *Key Delivery Message*. Llave para reproducir un DCP cifrado. Las copias de archivo se guardan sin cifrar |
| **Leq(m)** | Medida de nivel sonoro usada en cine |
| **LMT** | *Look Modification Transform*. Transformación ACES que aplica el look creativo global |
| **LoC** | *Library of Congress* (EE. UU.). Agencia gestora de PREMIS; publica recomendaciones de formatos |
| **Loudness (LUFS / LKFS)** | Sonoridad percibida medida según ITU‑R BS.1770. LUFS y LKFS son la misma unidad |
| **LRA** | *Loudness Range*. Rango dinámico de sonoridad, en LU |
| **LTFS** | *Linear Tape File System*. Formato de cinta LTO que permite ver y copiar ficheros como en un disco |
| **LTO (LTO‑8/9)** | Cintas magnéticas de datos para archivo. LTO‑9: 18 TB nativos por cinta, lee y escribe LTO‑8 |
| **LUT** | *Look‑Up Table*. Tabla que transforma valores de color |
| **M&E** | *Music & Effects*. Mezcla completa sin diálogo que permite doblar la obra |
| **mediainfo** | Herramienta que extrae metadatos técnicos de ficheros de media. La usa cenpackager |
| **METS** | Esquema XML de estructura de objetos digitales. En el CPP describe el paquete y los hashes de cada fichero |
| **OAIS** | *Open Archival Information System* (ISO 14721). Modelo de referencia de un archivo digital |
| **OCF** | *Original Camera Files*. Ficheros originales de cámara (ARRIRAW, R3D, X‑OCN…) |
| **Packing list** | Inventario METS del CPP: `preservationPackingList.xml` (raíz) y `packingList.xml` (por subpaquete) |
| **PDF/A** | Versión de PDF para archivo a largo plazo (ISO 19005) |
| **Perfil CST** | Variante de validación de CaPPuSChIno que corrige erratas de la EN 17650 (playlists opcionales; cast y créditos obligatorios) |
| **Perfil OXIDO** | Reglas propias de OXIDO, encima de la EN 17650, sin romperla: kit de color, reglas de sonido S1–S4 y formatos abiertos obligatorios |
| **Photon / ClairMeta** | Validadores de código abierto para IMF (Photon, de Netflix) y para DCP (ClairMeta) |
| **Playlist (CPP)** | Fichero que indica qué subpaquetes (imagen, sonido, subtítulos) componen cada versión |
| **PREMIS** | Diccionario de metadatos de preservación (gestionado por la LoC). En el CPP registra la procedencia: eventos, agentes y objetos |
| **Printmaster (PM)** | Mezcla final completa de una versión en un formato de canales |
| **QNAP** | NAS de OXIDO. Zona de trabajo donde Rocky construye y valida los CPP |
| **Re‑render** | Mezcla de canales fijos (7.1.4, 7.1, 5.1, 2.0) derivada de una mezcla inmersiva |
| **Regla 3‑2‑1** | Tres copias, en dos soportes distintos, y una de ellas fuera del edificio |
| **RF64 / BW64** | Extensiones de WAV para ficheros de más de 4 GB (EBU Tech 3306 / ITU‑R BS.2088) |
| **Rocky** | Servidor on‑premise de OXIDO donde corre el worker de ArGON: procesa media, construye y valida CPP, y escribe LTO |
| **Schematron** | Lenguaje de reglas para validar XML (ISO/IEC 19757‑3). Lo usa CaPPuSChIno |
| **SDH** | *Subtitles for the Deaf and Hard of hearing*. Subtítulos para personas sordas, con efectos y hablantes |
| **SHA‑256** | Función hash que genera una "huella" única de cada fichero para verificar su integridad |
| **soundPackage** | Subpaquete del CPP para ficheros de sonido |
| **ST 2086 / MaxCLL / MaxFALL** | Metadatos HDR estáticos: características del display de masterización y luminancias máximas del contenido |
| **SVRL** | *Schematron Validation Report Language*. Informe de resultados de la validación de CaPPuSChIno |
| **Textless** | Fondos limpios de los planos que llevan texto en pantalla, para crear versiones en otros idiomas |
| **timedTextPackage** | Subpaquete del CPP para subtítulos |
| **TC (timecode)** | Código de tiempo hh:mm:ss:ff que identifica cada cuadro |
| **Transmittal (memo de entrega)** | Documento del proveedor que lista lo entregado, con versiones y checksums |
| **True Peak (dBTP)** | Pico real de la señal de audio, incluidos los picos entre muestras |
| **VDM** | Laboratorio francés que probó la fabricación de CPP con StudioCanal (informe CPP‑XSD) |
| **Versión** | Cada corte de la obra registrado en ArGON (Theatrical, OTT, Internacional, TV…) |
| **WorkerJob** | Trabajo en cola que ArGON encarga a Rocky (thumbnails, transcripción, `cpp_build`, `lto_write`…) |
| **XSD** | *XML Schema Definition*. Esquema que valida la estructura de un XML (primer nivel de validación del CPP) |
