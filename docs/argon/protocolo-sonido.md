# ArGON · Protocolo de entrega y resguardo de sonido (Perfil OXIDO)

*Borrador v0.1 · 2026-11-28 · Complementa `diseno-modulo-cpp.md` y `memoria-workflow-cpp.md`*

> **Documento para proveedores:** `entregas/OXIDO-Sound-Delivery-Spec-v0.1.pdf`. **Procedimiento operativo:** `manual-argon.md`, capítulo 4.
> **Decisiones del 2026-11-28:** Atmos no siempre existe, pero cuando existe es obligatorio preservarlo (ADM BWF + master file set + re-renders + datos de render). Los destinos incluyen OTT y distribución tradicional (cine y TV): se preserva siempre la mezcla de mayor calidad y, además, las derivadas normalizadas por destino, cada una con su informe de loudness.

## 1. Principio

El sonido se preserva con el mismo rigor que la imagen. Hay que guardar:
1. **lo que se escucha**: las mezclas finales;
2. **lo que permite rehacerlo**: stems, M&E y sonido directo;
3. **cómo se escuchaba**: formato, monitoreo y loudness;
4. **quién y qué**: créditos, música y derechos.

Este documento tiene dos partes:
- la **especificación de entrega** que OXIDO pide al estudio de sonido (§2–§5);
- el **resguardo** dentro del CPP (§6–§8).

## 2. Formato técnico obligatorio

| Parámetro | Valor |
|---|---|
| Contenedor | **Broadcast WAV (BWF, EBU Tech 3285)** con chunk `bext`. Por encima de 4 GB: **RF64 / BW64** (EBU Tech 3306 / ITU‑R BS.2088) |
| Codificación | PCM lineal, **sin compresión** (nada de MP3/AAC/AC‑3 como máster) |
| Frecuencia / bits | **48 kHz / 24 bit** como mínimo (se aceptan 96 kHz si es el formato nativo de la mezcla) |
| Canales | **Un fichero mono por canal** (preferido) o multicanal intercalado con el orden declarado. Nunca canales sin etiquetar |
| Timecode | `bext:TimeReference` coherente con el TC de inicio de la imagen (p. ej. 01:00:00:00) y su frame rate |
| Duración | Igual a la imagen **al frame**, con cola incluida |
| Sincronía | Pop de sincronía (2‑pop) en la cola de inicio, o documentar que no lo lleva |
| Metadatos | `bext` (descripción, originador, fecha, versión de loudness). **iXML** para el sonido directo |

**Frame rate y velocidad:** declarar si la mezcla está a 23,976, 24 o 25 fps y si hay
*pull‑up/pull‑down* o *speed‑up* PAL. Es una fuente habitual de desincronización al
reconstruir.

## 3. Entregables

### 3.1 Obligatorios (por versión de la obra)
| # | Entregable | Contenido |
|---|---|---|
| A1 | **Printmaster / mezcla final** | Cada formato entregado: 5.1, 7.1, estéreo (LtRt o LoRo, especificado) |
| A2 | **Stems DME** | **D**iálogos, **M**úsica y **E**fectos (Foley incluido o en stem aparte), en el mismo formato de canales que la mezcla. La suma de los stems debe reproducir la mezcla (ver §5) |
| A3 | **M&E (Music & Effects) completo** | Sin diálogo y con *fill* de Foley/ambientes donde se quitó diálogo. Es el que permite doblar la obra a futuro |
| A4 | **Diálogo limpio (Dialogue stem)** | Para subtitulado, doblaje y restauración |
| A5 | **Documentación** | Track sheet, cue sheet musical, informe de loudness y hoja de monitoreo (§4) |

### 3.2 Si existen
| # | Entregable | Notas |
|---|---|---|
| B1 | **Mezcla inmersiva (Dolby Atmos u otra)** | Preferido: **ADM BWF** (ITU‑R BS.2076, formato abierto), más el *re‑render* 7.1.4/7.1/5.1. El *master file set* propietario (.atmos) solo como complemento. Si viene dentro de un DCP/IMF como **IAB** (SMPTE ST 2098‑2), se conserva además ese paquete |
| B2 | **Doblajes y versiones de idioma** | Mezcla completa por idioma, etiquetada con código **BCP‑47** (es‑MX, es‑ES, pt‑BR, en‑US…) |
| B3 | **Audiodescripción** | Mezcla completa y pista AD por separado |
| B4 | **Pistas opcionales / alternativas** | Música alternativa por derechos, versiones censuradas, etc. |
| B5 | **Sonido directo (production sound)** | WAV polifónicos originales con iXML y los **partes de sonido** del rodaje |
| B6 | **Sesión de mezcla** | Pro Tools (.ptx) consolidada + export **AAF**. **Solo como complemento**: no es un formato de preservación |
| B7 | **Stems de música y licencias** | Stems por cue cuando existan. Contratos/licencias de música (ver §7) |

## 4. "Kit de reconstrucción sonora"

Es el equivalente al kit de color. Por cada mezcla se documenta:

| Elemento | Para qué |
|---|---|
| **Layout de canales y orden** (L, R, C, LFE, Ls, Rs, Lss, Rss… / 7.1.4) | Volver a montar la mezcla sin adivinar |
| **Sala y monitoreo**: tipo de sala (cine / near‑field / home), nivel de referencia (p. ej. 85 dBC o 79 dBC según sala), curva X o plana | Saber cómo se aprobó |
| **Loudness medido**: integrado (LUFS/LKFS), **True Peak**, LRA, y Leq(m) para cine | Verificar y adaptar a futuras normas de entrega |
| **Norma objetivo**: cine, EBU R128 (−23 LUFS), ATSC A/85 (−24 LKFS) o especificación de la plataforma | Contexto de cada versión |
| **Renderer / herramientas**: versión del renderer Atmos, plug‑ins críticos | Reconstruir una mezcla inmersiva |
| **Mezcladores y estudio** | Procedencia (PREMIS) y créditos |
| **Fecha y aprobación** (director/supervisor de sonido) | Evento PREMIS "mix approval" |

## 5. Convención de nombres y estructura

Formato del nombre, **sin guion bajo** (por coherencia con la cláusula 6.3.2 de la EN 17650):

```
<OBRA>-<VERSION>-<IDIOMA>-<TIPO>-<FORMATO>-<CANAL>.wav
p.ej.  MIPELI-THEATRICAL-esMX-PM-51-L.wav
       MIPELI-THEATRICAL-esMX-DX-51-C.wav
       MIPELI-THEATRICAL-xx-ME-51-Ls.wav        (xx = sin idioma)
```

`TIPO` = PM (printmaster) · DX (diálogo) · MX (música) · FX (efectos) · FL (foley) ·
ME (M&E) · AD (audiodescripción) · OPT (opcional)

## 6. QC de recepción (Rocky · trabajo `audio_qc`)

Comprobaciones automáticas al recibir la entrega:
1. **Formato:** BWF/RF64, PCM, 48 kHz/24 bit, número de canales coherente con el layout
   declarado.
2. **Duración y TC:** cada fichero coincide con la duración de la versión al frame y con el
   TC de inicio.
3. **Loudness y picos:** medición integrada, True Peak y LRA, comparada con el informe
   entregado.
4. **Silencios y canales muertos:** canales sin señal donde debería haberla (p. ej. un LFE
   vacío).
5. **Fase y polaridad:** correlación estéreo y entre pares.
6. **Suma de stems:** DX + MX + FX (+ FL) comparado con el printmaster. El residuo debe
   quedar por debajo de un umbral.
7. **M&E:** no debe contener diálogo. Detección automática de voz, que marca para revisión
   **manual** (nunca rechaza sola).
8. **Hashes:** SHA‑256 de cada fichero al recibirlo.

El resultado va a ArGON como informe, y en el CPP a `checkerReports/`.

## 7. Integración con lo que ArGON ya tiene

ArGON ya gestiona **música** (`MusicCue`, `MusicSourceDoc`, cue sheets y créditos musicales),
**diálogo** (transcripción por Rocky a partir de `audio_path`) y **créditos/cast**. Por tanto:
- la **cue sheet** y las **licencias de música** salen de ArGON hacia el CPP (descMD y
  `extraPackage`, y en el futuro el módulo **Rights**);
- la **transcripción** y los subtítulos se asocian a la versión de idioma correspondiente;
- nueva entidad **`SoundDeliverable`** (por `WorkVersion`) con:
  - `type` (PM/DX/MX/FX/FL/ME/AD/OPT/ATMOS/DIRECT/SESSION), `language` (BCP‑47);
  - `format` (2.0/5.1/7.1/7.1.4/ADM), `channel_layout[]`, `sample_rate`, `bit_depth`;
  - `start_tc`, `fps`, `loudness { integrated, true_peak, lra, leqm, target }`;
  - `monitoring { room, ref_level, curve }`, `mixer`, `studio`, `approved_by`, `approved_at`;
  - `files[]` (rutas relativas) y `qc_status`.

## 8. Resguardo en el CPP

| Entregable | Subpaquete EN 17650 |
|---|---|
| Printmaster, stems, M&E, diálogo, AD, doblajes (WAV) | **`soundPackage`**, uno por mezcla/idioma, con techMD EBUCore (canales, frecuencia, bits, duración) |
| Atmos ADM BWF | `soundPackage` si el perfil lo admite; si no, `extraPackage` (**verificar en la norma**) |
| DCP/IMF con IAB | `componentizedPackage` (ya previsto) |
| Sonido directo + partes | `extraPackage` "productionSound" |
| Sesión Pro Tools/AAF, master file set .atmos | `extraPackage` "soundSession" (complemento) |
| Kit de reconstrucción sonora, informe de loudness, track sheet | `extraPackage` "soundPipeline" + `ancillaryData` |
| Relación entre stems y mezcla, y entre idiomas e imagen | **Playlists** del CPP (qué pistas se combinan con qué versión de imagen) |

**PREMIS:** eventos `mix approval`, `audio_qc` (validation), `ingestion` y `fixity`, con los
agentes correspondientes: estudio, mezclador, Rocky.

Después, todo sigue el mismo flujo que la imagen: validación (CaPPuSChIno), LTO A+B y fixity.

## 9. Reglas del Perfil OXIDO (sonido)
- **S1.** Toda versión conserva **printmaster + stems DME + M&E completo** en BWF 48/24.
- **S2.** Toda mezcla incluye el **kit de reconstrucción sonora** (§4) y la medición de
  loudness.
- **S3.** Toda mezcla inmersiva se conserva en un **formato abierto (ADM BWF)** además del
  propietario.
- **S4.** Ningún entregable sonoro entra al CPP sin superar `audio_qc` (con revisión manual
  documentada si hay avisos).

## 10. Pendientes
- [ ] Confirmar en la EN 17650 qué formatos de sonido admite el perfil restringido (ADM BWF,
      RF64).
- [ ] Definir los umbrales de QC (residuo de la suma de stems, tolerancias de loudness).
- [x] Redactar la **"OXIDO Sound Delivery Spec"** en PDF (v0.1, `entregas/`).
- [ ] Entidad `SoundDeliverable` y trabajo `audio_qc` en ArGON y en Rocky.
