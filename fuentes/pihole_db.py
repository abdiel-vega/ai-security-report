"""Lee consultas DNS desde una COPIA de pihole-FTL.db, siempre en modo solo lectura.

Nunca abre la DB viva: primero la copia (con su -wal/-shm si existen) a un directorio temporal
y la abre con `file:...?mode=ro`, para no bloquear a Pi-hole.

Uso:
    python -m fuentes.pihole_db [ruta_db]      # resumen: consultas y dominios únicos
"""
from __future__ import annotations

import shutil
import sqlite3
import sys
import tempfile
from collections import Counter
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Iterator

# Códigos de estado de Pi-hole v6 (columna `status` de la vista `queries`).
ESTADOS_BLOQUEADO = {1, 4, 5, 6, 7, 8, 9, 10, 11, 15, 16, 18}
ESTADOS_PERMITIDO = {2, 3, 12, 13, 14, 17}


def estado_legible(codigo: int) -> str:
    if codigo in ESTADOS_BLOQUEADO:
        return "bloqueado"
    if codigo in ESTADOS_PERMITIDO:
        return "permitido"
    return "desconocido"


@contextmanager
def abrir_copia(ruta_db: str | Path) -> Iterator[sqlite3.Connection]:
    """Copia la DB (y sus archivos WAL) a un temporal y la abre en solo lectura."""
    origen = Path(ruta_db)
    if not origen.is_file():
        raise FileNotFoundError(f"No existe la DB de Pi-hole: {origen}")
    with tempfile.TemporaryDirectory(prefix="rn-pihole-") as tmp:
        destino = Path(tmp) / origen.name
        for sufijo in ("", "-wal", "-shm"):
            f = origen.with_name(origen.name + sufijo)
            if f.exists():
                shutil.copy2(f, destino.with_name(destino.name + sufijo))
        con = sqlite3.connect(f"file:{destino}?mode=ro", uri=True)
        try:
            yield con
        finally:
            con.close()


def leer_consultas(ruta_db: str | Path, desde: datetime | None = None, hasta: datetime | None = None) -> list[dict]:
    """Devuelve solo lo necesario: hora, dominio, cliente, estado."""
    sql = "SELECT timestamp, domain, client, status FROM queries"
    cond, params = [], []
    if desde:
        cond.append("timestamp >= ?"); params.append(desde.timestamp())
    if hasta:
        cond.append("timestamp < ?"); params.append(hasta.timestamp())
    if cond:
        sql += " WHERE " + " AND ".join(cond)
    sql += " ORDER BY timestamp"
    with abrir_copia(ruta_db) as con:
        filas = con.execute(sql, params).fetchall()
    return [
        {
            "hora": datetime.fromtimestamp(ts).isoformat(timespec="seconds"),
            "dominio": dominio,
            "cliente": cliente,
            "estado": estado_legible(status),
        }
        for ts, dominio, cliente, status in filas
    ]


SUFIJOS_PTR = (".in-addr.arpa", ".ip6.arpa")


def dominios_unicos(consultas: list[dict], excluir_ptr: bool = True) -> list[str]:
    """Dominios únicos en orden de primera aparición.

    Por defecto excluye búsquedas inversas (PTR, *.in-addr.arpa / *.ip6.arpa): las hace el propio
    Pi-hole o el sistema y no son dominios que el modelo deba clasificar.
    """
    dominios = (c["dominio"] for c in consultas)
    if excluir_ptr:
        dominios = (d for d in dominios if not d.lower().endswith(SUFIJOS_PTR))
    return list(dict.fromkeys(dominios))


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    if len(sys.argv) > 1:
        ruta = Path(sys.argv[1])
    else:
        import config
        if config.PIHOLE_DB is None:
            raise SystemExit("En modo demo pasa la ruta de la copia en resultados/demo/db/ como argumento.")
        ruta = config.PIHOLE_DB
    cs = leer_consultas(ruta)
    print(f"{len(cs)} consultas, {len(dominios_unicos(cs))} dominios únicos")
    print("estados:", dict(Counter(c["estado"] for c in cs)))
