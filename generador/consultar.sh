#!/bin/sh
# Espera a que rn-pihole responda y luego consulta cada dominio de dominios.txt una vez. Termina al acabar.
set -u
SERVIDOR="${SERVIDOR:-rn-pihole}"
LISTA="${LISTA:-/app/dominios.txt}"
ESPERA_MAX="${ESPERA_MAX:-180}"

echo "Esperando a $SERVIDOR (máx ${ESPERA_MAX}s)..."
t=0
until dig +time=2 +tries=1 @"$SERVIDOR" pi.hole >/dev/null 2>&1; do
  t=$((t + 3))
  if [ "$t" -ge "$ESPERA_MAX" ]; then echo "ERROR: $SERVIDOR no respondió" >&2; exit 1; fi
  sleep 3
done
echo "$SERVIDOR listo tras ~${t}s."

n=0
grep -vE '^\s*(#|$)' "$LISTA" | while read -r dominio; do
  r=$(dig +time=3 +tries=1 +short @"$SERVIDOR" "$dominio" A 2>&1 | head -1)
  printf '%-60s %s\n' "$dominio" "${r:-(sin respuesta / NXDOMAIN)}"
done
echo "Generador terminó: $(grep -cvE '^\s*(#|$)' "$LISTA") dominios consultados."
