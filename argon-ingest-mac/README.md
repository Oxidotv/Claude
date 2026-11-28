# ArGON Ingest para macOS

App de los operadores de OXIDO para enviar los archivos de un proyecto al servidor **Rocky** por
la red de la oficina. La media **nunca sale a Internet**: la app solo habla con Rocky, y Rocky
es quien informa a ArGON. Diseño: `../docs/argon/diseno-argon-ingest.md`. Servidor:
`../rocky-ingest/`.

## Qué hace
1. **Abrir el proyecto:** lista de proyectos de ArGON con carpeta en Rocky, con buscador y
   selector de versión (o "Toda la obra").
2. **Añadir archivos:** arrastrar archivos o carpetas, o usar el botón "Añadir…".
   - La app **propone la casilla** del packing list según el nombre, la extensión y las
     carpetas de las specs OXIDO (`01-PRINTMASTER`, `04-EDIT-LISTS`, etc.).
   - Para subtítulos y doblajes propone también el **idioma** (`es-MX`, `pt-BR`…).
   - El operador lo revisa y lo corrige antes de enviar.
3. **Enviar al servidor** (⌘↩):
   - calcula el **SHA‑256 en el Mac**;
   - **no reenvía** lo que Rocky ya tiene con el mismo contenido;
   - sube con el protocolo **tus**: si se corta la red o se cierra la app, la siguiente vez
     **continúa donde se quedó**.

   Rocky recalcula el SHA‑256. Si no coincide, rechaza el archivo.
4. **Packing list:**
   - qué casillas están recibidas, cuáles faltan (las obligatorias, en rojo) y qué quedó
     pendiente en la bandeja de Media Shuttle;
   - cada archivo con quién lo envió, su tamaño y su hash;
   - se puede **exportar a CSV** como memo de entrega.

## Estructura
| Carpeta | Contenido |
|---|---|
| `Sources/ArgonIngestCore` | Lógica sin interfaz: modelos del contrato de Rocky, cliente de la API, cliente **tus** con reanudación, SHA‑256 (CryptoKit), sugerencia de casilla e idioma |
| `Sources/ArgonIngest` | Interfaz SwiftUI (macOS 13+), ajustes (token en el **Llavero**) |
| `Tests/ArgonIngestCoreTests` | Pruebas de la lógica |
| `Resources/Info.plist` | Identificador `tv.oxido.argon-ingest`, permiso de **red local** (macOS 15 lo pide) |
| `scripts/build-app.sh` | Crea `build/ArGON Ingest.app` (universal) y la firma ad hoc |

## Compilar (en un Mac)
Requisitos: macOS 13 o superior y Xcode 15 o superior (gratuito en la App Store). **No hace
falta cuenta de Apple Developer** para uso interno.

```bash
cd argon-ingest-mac
swift test                 # pruebas de la lógica
./scripts/build-app.sh     # crea build/ArGON Ingest.app
open "build/ArGON Ingest.app"
```
También se puede abrir la carpeta en Xcode (File › Open…) y ejecutar el esquema `ArgonIngest`.

**Distribución a los Mac de los operadores:**
- **Sin cuenta de desarrollador:** copiar la `.app`. La primera vez hay que abrirla con clic
  derecho › Abrir.
- **Con cuenta de Apple Developer:** firmar con "Developer ID Application" y notarizar, para
  que se abra sin avisos.

## Primera configuración (Ajustes, ⌘,)
- **Servidor:** `https://192.168.2.2/` (el HTTPS de Rocky en la red local).
- **Token de ingesta:** `ARGON_INGEST_TOKEN` de `/etc/argon-ingest.env` en Rocky.
- **Tu email:** queda como "enviado por" en ArGON.
- **Aceptar el certificado propio de la red:** solo se acepta para ese servidor.

## Estado
- Código escrito el 2026-11-28. **No se ha compilado todavía:** el entorno donde se escribió
  no tiene compilador de Swift. Hay que hacer la primera compilación y prueba en un Mac con
  Xcode.
- El protocolo y el servidor sí están probados de extremo a extremo con tusd real (ver
  `../rocky-ingest/README.md`). El cliente tus de la app sigue exactamente esa secuencia:
  `POST` (crear), `HEAD` (reanudar) y `PATCH` por trozos de 64 MB.
