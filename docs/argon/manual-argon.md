# Manual de procesos de ArGON · Preservación digital OXIDO

*Versión 0.1 · 2026-11-28*

Este manual reúne **los procedimientos operativos** de ArGON. Cada capítulo dice qué hacer,
quién lo hace y dónde queda registrado. El detalle técnico está en los documentos enlazados.

| Documento | Para qué |
|---|---|
| `memoria-workflow-cpp.md` | Flujo completo del CPP, registro de decisiones y pendientes |
| `diseno-modulo-cpp.md` | Diseño técnico: entidades, trabajos de Rocky, almacenamiento y color |
| `protocolo-sonido.md` | Protocolo de sonido (fundamentos y reglas del Perfil OXIDO) |
| `entregas/OXIDO-Sound-Delivery-Spec-v0.1.pdf` | **Documento para enviar a los estudios de sonido** |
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
*(Detalle: `diseno-modulo-cpp.md` §9 y `memoria-workflow-cpp.md` paso 1.)*
1. Solicitar al laboratorio o sala de color el máster (DCP/IMF/secuencias) y el **kit de
   reconstrucción de color**:
   - pipeline y espacio de trabajo;
   - output transforms;
   - LMT (CLF), CDL y AMF;
   - display de referencia;
   - fotogramas de referencia.
2. Registrar el `ColorPipeline` de cada versión.
3. Sin el kit mínimo, ArGON no permite construir el CPP.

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

## Capítulo 5 · Construcción y validación del CPP
1. Con imagen, color y sonido aprobados, pulsar **Crear CPP** en la versión. Rocky ejecuta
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
