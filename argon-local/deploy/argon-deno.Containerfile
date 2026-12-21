# Deno + poppler (pdftotext/pdftoppm) para argon-api: la extracción de PDFs con la IA local.
FROM docker.io/denoland/deno:2.5.6
RUN apt-get update && apt-get install -y --no-install-recommends poppler-utils \
 && rm -rf /var/lib/apt/lists/*
