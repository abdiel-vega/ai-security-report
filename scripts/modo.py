"""Muestra o cambia el modo del proyecto (reproducible | demo) y deja listos sus datos.

Uso:
  ./modo.sh                              # muestra el modo actual y si tiene lo que necesita
  ./modo.sh reproducible                 # cambia a reproducible (si no hay datos de prueba, ofrece generarlos)
  ./modo.sh reproducible --regenerar     # vuelve a generar la base de datos de prueba
  ./modo.sh demo                         # cambia a demo (si no hay copia del Pi-hole real, ofrece hacerla)
  ./modo.sh demo --copiar-db             # copia de nuevo la base de datos del Pi-hole real (datos del día)
Windows: .\\modo.ps1 con los mismos argumentos.

Solo cambia la línea MODO= de .env; el resto de la configuración se queda igual.
Los resultados de cada modo van a carpetas separadas: resultados/reproducible/ y resultados/demo/.
"""
from __future__ import annotations

import argparse
import subprocess
import sys

from comun import (ENV, RAIZ, aviso, comando_script, contar_consultas, contenedores, copiar_db_real,
                   detectar_compose, detectar_motor, error, generar_datos_reproducibles, leer_env, ok,
                   poner_en_env, preguntar, preguntar_si, python_venv, requisito_python, titulo)

DB_REPRODUCIBLE = RAIZ / "resultados" / "reproducible" / "db" / "pihole-FTL.db"
DIR_DB_DEMO = RAIZ / "resultados" / "demo" / "db"


def estado(env: dict) -> bool:
    """Imprime el estado del modo actual. Devuelve True si tiene todo lo necesario."""
    modo = env.get("MODO", "reproducible")
    titulo(f"Modo actual: {modo}")
    listo = True
    if not python_venv().exists():
        error(f"Falta el entorno de Python. Corre {comando_script('instalar')}")
        listo = False
    if not env.get("LLM_URL") or not env.get("LLM_MODELO") or "IP_PC" in env.get("LLM_URL", ""):
        error(f"Falta configurar el modelo en .env. Corre {comando_script('instalar')}")
        listo = False
    else:
        ok(f"Modelo: {env['LLM_MODELO']} en {env['LLM_URL']}")
    if modo == "reproducible":
        if DB_REPRODUCIBLE.exists():
            ok(f"Datos de prueba: {contar_consultas(DB_REPRODUCIBLE)} consultas en {DB_REPRODUCIBLE.relative_to(RAIZ)}")
        else:
            error(f"No hay datos de prueba. Genera con: {comando_script('modo')} reproducible --regenerar")
            listo = False
    else:
        if env.get("PIHOLE_CONTENEDOR_REAL"):
            ok(f"Pi-hole real: contenedor {env['PIHOLE_CONTENEDOR_REAL']}")
        else:
            error("Falta PIHOLE_CONTENEDOR_REAL en .env.")
            listo = False
        copias = sorted(DIR_DB_DEMO.glob("pihole-FTL-*.db"))
        if copias:
            ok(f"Copia más reciente de la base de datos: {copias[-1].relative_to(RAIZ)}")
        else:
            error(f"No hay copia de la base de datos real. Copia con: {comando_script('modo')} demo --copiar-db")
            listo = False
    print(f"  Resultados de este modo: resultados/{modo}/")
    return listo


def preparar_reproducible(forzar: bool) -> None:
    if DB_REPRODUCIBLE.exists() and not forzar:
        return
    if not forzar and not preguntar_si("No hay datos de prueba. ¿Generarlos ahora? (~3-5 min)"):
        return
    motor = detectar_motor()
    compose = detectar_compose(motor)
    if not (motor and compose):
        sys.exit("  Se necesita Podman o Docker con compose (README, paso 1).")
    try:
        generar_datos_reproducibles(motor, compose)
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as e:
        sys.exit(f"  [x]  {e}")


def preparar_demo(env: dict, forzar: bool) -> None:
    motor = detectar_motor()
    nombre = env.get("PIHOLE_CONTENEDOR_REAL", "")
    if not nombre:
        if motor:
            print(f"  Contenedores en marcha: {', '.join(contenedores(motor)) or '(ninguno)'}")
        nombre = preguntar("Nombre del contenedor de tu Pi-hole real")
        if not nombre:
            sys.exit("  El modo demo necesita el contenedor del Pi-hole real.")
        poner_en_env("PIHOLE_CONTENEDOR_REAL", nombre)
    hay_copia = any(DIR_DB_DEMO.glob("pihole-FTL-*.db"))
    if hay_copia and not forzar:
        return
    if not forzar and not preguntar_si("No hay copia de la base de datos real. ¿Copiarla ahora? (solo copia)"):
        return
    if not motor:
        sys.exit("  Se necesita Podman o Docker para copiar la base de datos.")
    if nombre not in contenedores(motor):
        sys.exit(f"  No hay un contenedor en marcha llamado {nombre!r}. Revisa PIHOLE_CONTENEDOR_REAL en .env.")
    try:
        copiar_db_real(motor, nombre)
    except (RuntimeError, OSError) as e:
        sys.exit(f"  [x]  {e}")


def main() -> None:
    requisito_python()
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("modo", nargs="?", choices=("reproducible", "demo"), help="modo al que cambiar")
    p.add_argument("--regenerar", action="store_true", help="reproducible: vuelve a generar la base de datos de prueba")
    p.add_argument("--copiar-db", action="store_true", help="demo: copia de nuevo la base de datos del Pi-hole real")
    a = p.parse_args()
    if not ENV.exists():
        sys.exit(f"No existe .env. Corre primero {comando_script('instalar')}")
    if a.regenerar and a.modo != "reproducible":
        sys.exit("--regenerar va con: reproducible")
    if a.copiar_db and a.modo != "demo":
        sys.exit("--copiar-db va con: demo")

    if a.modo:
        anterior = leer_env().get("MODO", "reproducible")
        if anterior != a.modo:
            poner_en_env("MODO", a.modo)
            print(f"Modo cambiado: {anterior} -> {a.modo}")
        if a.modo == "reproducible":
            preparar_reproducible(a.regenerar)
        else:
            preparar_demo(leer_env(), a.copiar_db)
    sys.exit(0 if estado(leer_env()) else 1)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("\nCancelado.")
