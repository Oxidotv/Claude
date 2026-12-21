#!/bin/bash
# Genera registry.ts con un import estático por función (Deno 2.5 se cae con import() dinámico de estos módulos).
# Correr en Rocky cada vez que cambie la lista de funciones: bash gen_registry.sh ~/src/argon/base44/functions
set -euo pipefail
SRC=${1:-$HOME/src/argon/base44/functions}
OUT=$(dirname "$0")/registry.ts
{
  echo "// Generado por gen_registry.sh — no editar."
  i=0; names=()
  for d in "$SRC"/*/; do
    n=$(basename "$d")
    [[ $n =~ ^[A-Za-z][A-Za-z0-9_]{0,63}$ && -f $d/entry.ts ]] || continue
    echo "import f$i from \"/src/base44/functions/$n/entry.ts\";"
    names+=("  \"$n\": f$i,"); i=$((i+1))
  done
  echo "export const functions: Record<string, (req: Request) => Promise<Response> | Response> = {"
  printf '%s\n' "${names[@]}"
  echo "};"
} > "$OUT"
echo "registry.ts: $i funciones"
