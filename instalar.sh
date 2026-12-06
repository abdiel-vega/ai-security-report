#!/usr/bin/env sh
# Atajo para Linux/macOS: busca Python 3.10+ y corre scripts/instalar.py con los mismos argumentos.
cd "$(dirname "$0")" || exit 1
for py in .venv/bin/python python3 python; do
  if command -v "$py" >/dev/null 2>&1 && "$py" -c 'import sys; sys.exit(sys.version_info < (3, 10))' 2>/dev/null; then
    exec "$py" scripts/instalar.py "$@"
  fi
done
echo "ERROR: se necesita Python 3.10 o más reciente (ver README, paso 1)." >&2
exit 1
