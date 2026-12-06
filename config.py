"""Configuración del proyecto: lee .env y expone rutas según el modo (demo | reproducible)."""
from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

RAIZ = Path(__file__).resolve().parent
load_dotenv(RAIZ / ".env")

MODOS_VALIDOS = ("reproducible", "demo")

MODO = os.getenv("MODO", "reproducible").strip()
if MODO not in MODOS_VALIDOS:
    raise SystemExit(f"MODO inválido en .env: {MODO!r}. Usa uno de {MODOS_VALIDOS}.")

LLM_URL = os.getenv("LLM_URL", "").strip().rstrip("/")
LLM_MODELO = os.getenv("LLM_MODELO", "").strip()
LLM_TOKEN = os.getenv("LLM_TOKEN", "").strip() or None
LLM_TEMPERATURA = float(os.getenv("LLM_TEMPERATURA", "0.2"))
LLM_TIMEOUT_S = float(os.getenv("LLM_TIMEOUT_S", "600"))
# Tope de tokens generados (razonamiento + respuesta). Con 6000 se truncaron 3/30 lotes (razonamiento de hasta 5.874).
LLM_MAX_TOKENS = int(os.getenv("LLM_MAX_TOKENS", "16000"))

PIHOLE_CONTENEDOR_REAL = os.getenv("PIHOLE_CONTENEDOR_REAL", "").strip() or None

# Todo lo generado va a resultados/<modo>/ (fuera de git). Demo y reproducible nunca comparten carpetas: las
# comparaciones del modo reproducible no se mezclan con datos reales.
DIR_RESULTADOS = RAIZ / "resultados" / MODO
DIR_DB = DIR_RESULTADOS / "db"                            # copias de pihole-FTL.db
DIR_EVENTOS = DIR_RESULTADOS / "eventos_vpn"              # eventos de la VPN (simulados; solo reproducible)
DIR_CLASIFICACIONES = DIR_RESULTADOS / "clasificaciones"  # salida de clasificar.py
DIR_EVALUACIONES = DIR_RESULTADOS / "evaluaciones"        # evaluar.py, comparar.py, calificaciones
DIR_REPORTES = DIR_RESULTADOS / "reportes"                # reporte.py (.md + .json)
DIR_REGISTROS = DIR_RESULTADOS / "registros"              # respuestas crudas del modelo (JSONL, inmutables)

if MODO == "demo":
    PIHOLE_DB = None  # en demo se usa la copia más reciente en DIR_DB (pihole-FTL-<ts>.db)
else:
    _db = os.getenv("PIHOLE_DB", "").strip()
    PIHOLE_DB = (RAIZ / _db).resolve() if _db else DIR_DB / "pihole-FTL.db"

DIR_PROMPTS = RAIZ / "prompts"
DIR_CASOS = RAIZ / "casos"


def exigir_llm() -> None:
    """Falla con mensaje claro si falta la configuración del modelo."""
    faltan = [n for n, v in (("LLM_URL", LLM_URL), ("LLM_MODELO", LLM_MODELO)) if not v]
    if faltan:
        raise SystemExit(f"Falta configurar en .env: {', '.join(faltan)}")


if __name__ == "__main__":
    print(f"MODO={MODO}\nLLM_URL={LLM_URL or '(vacío)'}\nLLM_MODELO={LLM_MODELO or '(vacío)'}")
    print(f"DIR_RESULTADOS={DIR_RESULTADOS}\nPIHOLE_DB={PIHOLE_DB}")
