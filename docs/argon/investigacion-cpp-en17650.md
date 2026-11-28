# Argon · Investigación: CaPPuChIno = Cinema Preservation Package (EN 17650)

*Fecha: 2026-11-28 · Estado: borrador de investigación*

## 1. Qué es "CaPPuChIno"

No existe públicamente un protocolo llamado "CaPPuChIno". Las mayúsculas del nombre forman
**C-PP**, y el protocolo de preservación desarrollado por instituciones europeas es el
**CPP — Cinema Preservation Package**, definido en la norma europea **EN 17650:2022**.
Este documento parte de que CaPPuChIno es el nombre interno de Argon para el CPP.
*(Pendiente de confirmar con el equipo.)*

## 2. El estándar europeo

| Documento | Qué contiene |
|---|---|
| **EN 17650:2022** — *A framework for digital preservation of cinematographic works – The Cinema Preservation Package* | Estructura, sintaxis y restricciones del CPP |
| **CEN/TR 17862:2022** — *Guideline for the implementation of the CPP* | Guía de implementación con ejemplos de METS, EBUCore y playlists |
| **cenpackager** (gitlab.com/cen-pt457/cenpackager) | Software de referencia, Python 3, licencia **MIT** |

- **Quién lo hizo:** el comité técnico CEN/TC 457 *Preservation of digital cinema movies*
  y el Project Team PT 457. En las fuentes aparecen vinculados Fraunhofer (Alemania, con
  publicaciones sobre el CPP), la Deutsche Kinemathek (Alemania, que organizó un evento
  sobre el CPP) y la CST (Commission Supérieure Technique, Francia, que publicó en 2024 un
  informe sobre los esquemas XSD del CPP). La lista exacta de miembros del comité está
  pendiente de verificar. El trabajo se basa en la Recomendación europea de
  2005 sobre patrimonio cinematográfico.
- **Estado:** el TC 457 quedó inactivo tras publicar la norma en 2022. El software de
  referencia sigue recibiendo arreglos menores: el último commit es de mayo de 2025.
- **Encaje con OAIS:** el CPP está pensado como **SIP** (Submission Information Package)
  para un archivo conforme a OAIS (ISO 14721). También sirve como formato autocontenido
  para intercambiar obras entre archivos.
- **Normas de metadatos que usa:** **METS** para la estructura y los inventarios,
  **EBUCore** para los metadatos técnicos y descriptivos, y **PREMIS** para la procedencia.
  Las playlists siguen el formato **SMPTE ST 2067-3** (el CPL de IMF) con una extensión
  propia del CPP: `urn:cen.eu:en17650:2022:ns:playlist`.

## 3. Estructura de un CPP (extraída del código de referencia)

```
<Titulo>_<ISAN>/                         # p. ej. MiFilm_ISAN0000-0001-8947-0000-8-0000-0000-D
├── preservationPackingList.xml          # METS raíz: inventario y hashes de todo el paquete
├── metadata/
│   ├── descMD_<cppUUID>_0000.xml        # descriptivo (EBUCore), versionado _0000, _0001…
│   └── digiProvMD_<cppUUID>_0000.xml    # procedencia (PREMIS)
├── playlists/playlist_<uuid>.xml        # cómo se ensamblan las versiones (CPL 2067-3 + ext. CPP)
├── checkerReports/checkerReportsList.xml# informes de QC/validación
├── ancillaryData/                       # documentos sueltos (PDF…)
└── <tipo>Package_<uuid>/                # subpaquetes (sólo en la raíz)
    ├── packingList.xml                  # METS del subpaquete
    ├── data/                            # esencia
    ├── metadata/techMD_<uuid>_0000.xml  # técnico EBUCore (generado con mediainfo)
    │            digiProvMD_<uuid>_….xml
    └── ancillaryData/
```

**Tipos de subpaquete:** `imagePackage` (secuencias DPX/TIFF/JPEG 2000), `soundPackage` (WAV),
`timedTextPackage` (subtítulos), `audiovisualPackage` (contenedores como MOV/MXF),
`componentizedPackage` (un DCP o IMF entero, que se añade a partir de su PKL) y
`extraPackage` (guiones, fotos, documentos).

**Integridad:** se calcula un **SHA-256** por cada fichero y se guarda en los atributos METS
`CHECKSUMTYPE`/`CHECKSUM`, en dos niveles: el `packingList.xml` de cada subpaquete y el
`preservationPackingList.xml` raíz. **Versionado:** los ficheros de metadatos llevan un
sufijo incremental (`_0000`, `_0001`…). Además, cada vez que se actualiza un subpaquete se
recalculan sus hashes y se valida contra el esquema XSD.

**Operaciones de cenpackager:** `-c` crea un paquete, `-a <fuente> -t <tipo>` añade un
subpaquete, `-u <subpaquete>` lo actualiza y `-f` fuerza la operación sin validar el esquema.
Depende de `mediainfo`, `lxml` y `python-magic`.

## 4. Propuesta de integración en Argon

1. **Adoptar el CPP como formato canónico de ingesta y de intercambio** de Argon, es decir,
   como su SIP. El modelo interno de proyecto se mapea 1:1 a la estructura de arriba.
2. **Módulo `argon-cpp`:** un empaquetador y validador propio que sea compatible con
   cenpackager. La opción por defecto es reutilizar cenpackager (licencia MIT) como
   biblioteca o como oráculo de pruebas, en vez de reescribirlo todo.
   - Validación contra los XSD que trae el repositorio: `mets.xsd`, `ebucore.xsd`,
     `playlist.xsd`, `st2067_3_2016`, `checker_report.xsd`.
   - Fixity periódico: recalcular los SHA-256 y comparar con los packing lists.
   - Escribir eventos PREMIS (ingesta, migración, verificación) en `digiProvMD`.
3. **Ciclo OAIS completo:** CPP (SIP) → AIP (el CPP más los eventos de preservación y la
   replicación en varias ubicaciones) → DIP (playlists o exportación DCP/IMF/proxy).
4. **Más allá del máster final** (el valor diferencial para proyectos cinematográficos):
   usar `extraPackage` y `ancillaryData` para guiones, contratos, EDL, LUTs y stills, y
   playlists para cada versión (VO, doblajes, cortes).
5. **Identificadores:** ISAN (o EIDR) en el nombre del paquete y UUID en cada componente.

## 5. Riesgos y huecos

- La norma EN 17650 es de pago y no la he leído. Este análisis sale del código de
  referencia y de resúmenes públicos. Hay que comprar la norma y el TR 17862 antes de
  certificar la conformidad.
- El comité está inactivo, así que Argon dependería de un estándar sin mantenimiento
  activo. A cambio, el estándar es estable y se apoya en METS, EBUCore, PREMIS y SMPTE, que
  sí están vivos.
- No he podido leer el informe CST CPP-XSD 2024 ni los artículos de IS&T y SMPTE porque el
  entorno no tiene acceso a esos dominios. Son las siguientes lecturas recomendadas.

## Fuentes

- EN 17650:2022 — https://standards.iteh.ai/catalog/standards/cen/cd05d0f8-88aa-46e7-957d-28b4e638cb68/en-17650-2022
- CEN/TR 17862:2022 — https://standards.iteh.ai/catalog/standards/cen/151d64f0-54b0-43be-86cb-4a35cb89d3dd/cen-tr-17862-2022
- cenpackager (código analizado) — https://gitlab.com/cen-pt457/cenpackager
- EU Rolling Plan, Preservation of digital cinema — https://interoperable-europe.ec.europa.eu/collection/rolling-plan-ict-standardisation/preservation-digital-cinema-rp2024
- SMPTE Motion Imaging Journal, "EN17650 – The New Standard…" — https://journal.smpte.org/periodicals/SMPTE%20Motion%20Imaging%20Journal/133/2/22/
- IS&T Archiving 2021 — https://library.imaging.org/archiving/articles/18/1/art00010
- CST, Rapport Projet CPP-XSD (2024) — https://cst.fr/wp-content/uploads/2024/07/Rapport_Projet_CPP-XSD_2024-07-02.pdf
- Deutsche Kinemathek, evento CEN Preservation Package — https://deutsche-kinemathek.de/en/visit/calendar/digital-film-archiving-%e2%80%93-cen-preservation-package
