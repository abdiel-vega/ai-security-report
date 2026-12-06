"""VPN SIMULADA (modo reproducible): escribe eventos.json con eventos programados y deterministas.

Formato de eventos de la Pieza B (la detección en una VPN real quedó fuera del alcance). Sin aleatoriedad: el mismo escenario y fecha
producen siempre el mismo archivo. Todo evento lleva "SIMULACION" y fuente "vpn_simulada".

Uso:
    python vpn_simulada.py --escenario caida --fecha 2026-12-01 [--salida resultados/reproducible/eventos_vpn/eventos.json]
"""
from __future__ import annotations

import argparse
import json
from datetime import date
from pathlib import Path

FUENTE = "vpn_simulada"

# (hora HH:MM:SS, tipo, detalle) por escenario.
ESCENARIOS: dict[str, list[tuple[str, str, str]]] = {
    # Día sin incidentes: el túnel nunca cae.
    "tranquilo": [],
    # Dos caídas reales: una breve de madrugada y una larga por la tarde.
    "caida": [
        ("03:14:00", "caida", "tunel abajo"),
        ("03:16:00", "reconexion", "tunel arriba"),
        ("14:02:00", "caida", "tunel abajo"),
        ("14:31:00", "reconexion", "tunel arriba"),
    ],
    # Caso ambiguo: cambia el servidor/IP pública sin que el túnel se caiga.
    "cambio_servidor": [
        ("04:00:00", "cambio_servidor", "IP publica cambio (servidor A -> servidor B); el tunel no se cayo"),
    ],
}


def generar(escenario: str, fecha: date) -> list[dict]:
    return [
        {"hora": f"{fecha.isoformat()}T{hora}", "tipo": tipo, "detalle": f"SIMULACION: {detalle}", "fuente": FUENTE}
        for hora, tipo, detalle in ESCENARIOS[escenario]
    ]


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--escenario", required=True, choices=sorted(ESCENARIOS))
    p.add_argument("--fecha", default="2026-12-01", type=date.fromisoformat, help="AAAA-MM-DD (fija, por determinismo)")
    p.add_argument("--salida", type=Path,
                   default=Path(__file__).resolve().parent / "resultados/reproducible/eventos_vpn/eventos.json")
    a = p.parse_args()

    eventos = generar(a.escenario, a.fecha)
    a.salida.parent.mkdir(parents=True, exist_ok=True)
    a.salida.write_text(json.dumps(eventos, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"{len(eventos)} eventos (escenario {a.escenario}) -> {a.salida}")


if __name__ == "__main__":
    main()
