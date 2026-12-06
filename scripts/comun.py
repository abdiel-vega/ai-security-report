"""Funciones compartidas por instalar.py y modo.py.

Solo usa la biblioteca estándar: corre con el Python del sistema, antes de que exista el .venv.

Con contenedores que NO son de este proyecto (el Pi-hole real del modo demo) solo se usan `ps` (listar nombres)
y `cp` (copiar la base de datos hacia afuera). Nunca se detienen, inspeccionan ni modifican.
"""
from __future__ import annotations

import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
ENV = RAIZ / ".env"
ENV_EJEMPLO = RAIZ / ".env.example"
EN_WINDOWS = os.name == "nt"
PY_MIN = (3, 10)

CONTENEDOR_PIHOLE = "rn-pihole"
CONTENEDOR_GENERADOR = "rn-generador"
NOMBRE_DB = "pihole-FTL.db"

# Que los mensajes salgan en orden con la salida de podman/docker.
sys.stdout.reconfigure(line_buffering=True)


# ------------------------------------------------------------------------------------------- consola

def titulo(texto: str) -> None:
    print(f"\n=== {texto} ===")


def ok(texto: str) -> None:
    print(f"  [ok] {texto}")


def aviso(texto: str) -> None:
    print(f"  [!]  {texto}")


def error(texto: str) -> None:
    print(f"  [x]  {texto}")


def preguntar(texto: str, defecto: str = "") -> str:
    sufijo = f" [{defecto}]" if defecto else ""
    try:
        r = input(f"  {texto}{sufijo}: ").strip()
    except EOFError:  # sin más entrada (p. ej. stdin cerrado): no quedarse en un bucle de preguntas
        raise SystemExit("\nSe terminó la entrada antes de completar las preguntas. Cancelado.")
    return r or defecto


def preguntar_si(texto: str, defecto: bool = True) -> bool:
    op = "S/n" if defecto else "s/N"
    while True:
        r = preguntar(f"{texto} ({op})").lower()
        if not r:
            return defecto
        if r in ("s", "si", "sí", "y", "yes"):
            return True
        if r in ("n", "no"):
            return False


def elegir(texto: str, opciones: list[tuple[str, str]], defecto: str) -> str:
    """opciones = [(valor, descripción)]. Devuelve el valor elegido (por número o por valor)."""
    print(f"  {texto}")
    for i, (valor, desc) in enumerate(opciones, 1):
        marca = "  <- actual/recomendado" if valor == defecto else ""
        print(f"    {i}) {desc}{marca}")
    valores = [v for v, _ in opciones]
    while True:
        r = preguntar("Elige un número", str(valores.index(defecto) + 1) if defecto in valores else "")
        if r.isdigit() and 1 <= int(r) <= len(opciones):
            return valores[int(r) - 1]
        if r in valores:
            return r


# ------------------------------------------------------------------------------------------- .env

def leer_env(ruta: Path = ENV) -> dict[str, str]:
    """Lee KEY=valor (sin comentarios en línea). Igual que python-dotenv para este archivo sencillo."""
    valores: dict[str, str] = {}
    if not ruta.exists():
        return valores
    for linea in ruta.read_text(encoding="utf-8").splitlines():
        linea = linea.strip()
        if not linea or linea.startswith("#") or "=" not in linea:
            continue
        clave, valor = linea.split("=", 1)
        if " #" in valor:
            valor = valor.split(" #", 1)[0]
        valores[clave.strip()] = valor.strip().strip('"').strip("'")
    return valores


def _linea_env(clave: str, valor: str, comentario: str | None) -> str:
    base = f"{clave}={valor}"
    return f"{base:<28} # {comentario}" if comentario else base


def escribir_env(valores: dict[str, str]) -> None:
    """Escribe .env a partir de .env.example (conserva sus comentarios). Respalda el .env anterior en .env.bak."""
    if ENV.exists():
        shutil.copy2(ENV, RAIZ / ".env.bak")
    pendientes = dict(valores)
    salida = []
    for linea in ENV_EJEMPLO.read_text(encoding="utf-8").splitlines():
        s = linea.strip()
        if s and not s.startswith("#") and "=" in s:
            clave, resto = s.split("=", 1)
            clave = clave.strip()
            comentario = resto.split("#", 1)[1].strip() if "#" in resto else None
            if clave in pendientes:
                salida.append(_linea_env(clave, pendientes.pop(clave), comentario))
                continue
        salida.append(linea)
    for clave, valor in pendientes.items():
        salida.append(f"{clave}={valor}")
    ENV.write_text("\n".join(salida) + "\n", encoding="utf-8")


def poner_en_env(clave: str, valor: str) -> None:
    """Cambia una sola clave de .env sin tocar el resto (la agrega al final si no existe)."""
    lineas = ENV.read_text(encoding="utf-8").splitlines() if ENV.exists() else []
    for i, linea in enumerate(lineas):
        s = linea.strip()
        if not s.startswith("#") and s.split("=", 1)[0].strip() == clave:
            resto = s.split("=", 1)[1] if "=" in s else ""
            comentario = resto.split("#", 1)[1].strip() if "#" in resto else None
            lineas[i] = _linea_env(clave, valor, comentario)
            break
    else:
        lineas.append(f"{clave}={valor}")
    ENV.write_text("\n".join(lineas) + "\n", encoding="utf-8")


# ------------------------------------------------------------------------------------------- Python / venv

def python_venv() -> Path:
    return RAIZ / ".venv" / ("Scripts/python.exe" if EN_WINDOWS else "bin/python")


def comando_python() -> str:
    """Cómo se invoca el Python del proyecto en este sistema (para mostrarle al usuario)."""
    return r".venv\Scripts\python" if EN_WINDOWS else ".venv/bin/python"


def comando_script(nombre: str) -> str:
    return rf".\{nombre}.ps1" if EN_WINDOWS else f"./{nombre}.sh"


# ------------------------------------------------------------------------------------------- contenedores

def correr(cmd: list[str], *, capturar: bool = True, timeout: float | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=capturar, text=True, timeout=timeout, cwd=RAIZ)


def _funciona(cmd: list[str]) -> bool:
    try:
        return correr(cmd, timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def detectar_motor() -> str | None:
    """'podman' o 'docker' (el primero que responda), o None."""
    for motor in ("podman", "docker"):
        if shutil.which(motor) and _funciona([motor, "version"]):
            return motor
    return None


def detectar_compose(motor: str | None) -> list[str] | None:
    """El comando de compose disponible para ese motor."""
    candidatos = {
        "podman": [["podman-compose"], ["podman", "compose"]],
        "docker": [["docker", "compose"], ["docker-compose"]],
    }.get(motor or "", [])
    for cmd in candidatos:
        if shutil.which(cmd[0]) and _funciona(cmd + ["version"]):
            return cmd
    return None


def contenedores(motor: str) -> list[str]:
    """Nombres de los contenedores en marcha (solo `ps`)."""
    r = correr([motor, "ps", "--format", "{{.Names}}"])
    return [n.strip() for n in r.stdout.splitlines() if n.strip()] if r.returncode == 0 else []


def contar_consultas(ruta_db: Path, sql: str = "SELECT count(*) FROM queries") -> int:
    """Consultas en una copia de pihole-FTL.db (la abre en una copia temporal, junto con -wal y -shm)."""
    with tempfile.TemporaryDirectory() as tmp:
        destino = Path(tmp) / NOMBRE_DB
        shutil.copy2(ruta_db, destino)
        for s in ("-wal", "-shm"):
            if Path(f"{ruta_db}{s}").exists():
                shutil.copy2(f"{ruta_db}{s}", f"{destino}{s}")
        con = sqlite3.connect(destino)
        try:
            return con.execute(sql).fetchone()[0]
        except sqlite3.DatabaseError:
            return 0
        finally:
            con.close()


def contar_dominios(ruta_db: Path) -> int:
    """Dominios distintos, sin las búsquedas inversas (PTR), como los cuenta fuentes/pihole_db.py."""
    return contar_consultas(ruta_db, "SELECT count(DISTINCT domain) FROM queries "
                                     "WHERE domain NOT LIKE '%.in-addr.arpa' AND domain NOT LIKE '%.ip6.arpa'")


def _copiar_db(motor: str, contenedor: str, destino: Path) -> None:
    """`<motor> cp` de pihole-FTL.db (+ -wal y -shm si existen) desde el contenedor hacia afuera."""
    destino.parent.mkdir(parents=True, exist_ok=True)
    for s in ("", "-wal", "-shm"):
        Path(f"{destino}{s}").unlink(missing_ok=True)
    r = correr([motor, "cp", f"{contenedor}:/etc/pihole/{NOMBRE_DB}", str(destino)])
    if r.returncode != 0:
        raise RuntimeError(f"No se pudo copiar la base de datos de {contenedor}: {r.stderr.strip()}")
    for s in ("-wal", "-shm"):
        correr([motor, "cp", f"{contenedor}:/etc/pihole/{NOMBRE_DB}{s}", f"{destino}{s}"])


def dominios_de_prueba() -> int:
    lineas = (RAIZ / "generador" / "dominios.txt").read_text(encoding="utf-8").splitlines()
    return sum(1 for l in lineas if l.strip() and not l.strip().startswith("#"))


def generar_datos_reproducibles(motor: str, compose: list[str]) -> Path:
    """Levanta rn-pihole + rn-generador, espera a que el generador termine, copia la DB y lo baja todo.

    Cada corrida empieza con el volumen vacío (`down -v` antes y después): mismas consultas siempre.
    Solo toca lo de este proyecto (proyecto de compose "rn", contenedores rn-*).
    """
    destino = RAIZ / "resultados" / "reproducible" / "db" / NOMBRE_DB
    esperados = dominios_de_prueba()
    print("  Limpiando restos de una corrida anterior (solo contenedores rn-*)...")
    correr(compose + ["down", "-v"])
    try:
        print("  Levantando rn-pihole y rn-generador (la primera vez descarga imágenes; puede tardar)...")
        r = correr(compose + ["up", "-d", "--build"], capturar=False)
        if r.returncode != 0:
            raise RuntimeError("Falló `compose up`. Revisa el mensaje de arriba.")
        print(f"  Esperando a que rn-generador consulte {esperados} dominios (normalmente 1-3 minutos)...")
        r = correr([motor, "wait", CONTENEDOR_GENERADOR], timeout=900)
        codigo = (r.stdout.strip().splitlines() or ["?"])[-1]
        if r.returncode != 0 or codigo != "0":
            logs = correr([motor, "logs", "--tail", "10", CONTENEDOR_GENERADOR]).stdout
            raise RuntimeError(f"rn-generador terminó con error (código {codigo}).\n{logs}")
        ok("Generador terminado.")
        # Pi-hole escribe las consultas a disco cada 10 s (FTLCONF_database_DBinterval): esperar y verificar.
        for intento in range(6):
            time.sleep(15 if intento == 0 else 10)
            _copiar_db(motor, CONTENEDOR_PIHOLE, destino)
            n = contar_dominios(destino)
            if n >= esperados:
                ok(f"Base de datos copiada: {n} dominios, {contar_consultas(destino)} consultas -> "
                   f"{destino.relative_to(RAIZ)}")
                return destino
            print(f"  Pi-hole aún no escribe todas las consultas ({n}/{esperados} dominios); esperando...")
        raise RuntimeError(f"Pi-hole solo registró {n} de {esperados} dominios.")
    finally:
        print("  Bajando los contenedores del proyecto y borrando su volumen...")
        correr(compose + ["down", "-v"])


def copiar_db_real(motor: str, contenedor: str) -> Path:
    """Modo demo: COPIA la DB del Pi-hole real (solo `cp` hacia afuera; el contenedor no se toca)."""
    marca = datetime.now().strftime("%Y%m%dT%H%M%S")
    destino = RAIZ / "resultados" / "demo" / "db" / f"pihole-FTL-{marca}.db"
    _copiar_db(motor, contenedor, destino)
    ok(f"Copiada: {contar_consultas(destino)} consultas -> {destino.relative_to(RAIZ)}")
    return destino


# ------------------------------------------------------------------------------------------- modelo

def _get_json(url: str, token: str | None, timeout: float = 10):
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"} if token else {})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def modelos_disponibles(url: str, token: str | None = None) -> list[str]:
    """Lista los modelos del servidor (API compatible con OpenAI). Lanza OSError si no responde."""
    datos = _get_json(f"{url}/models", token)
    return [m.get("id") for m in datos.get("data", []) if m.get("id")]


def contexto_lmstudio(url: str, modelo: str, token: str | None = None) -> int | None:
    """Contexto cargado según la API propia de LM Studio. None si no es LM Studio o el modelo no está cargado."""
    try:
        datos = _get_json(f"{url.removesuffix('/v1')}/api/v0/models", token)
    except (OSError, ValueError):
        return None
    for m in datos.get("data", []):
        if m.get("id") == modelo:
            return m.get("loaded_context_length")
    return None


def probar_respuesta(url: str, modelo: str, token: str | None = None) -> float:
    """Pide una respuesta muy corta. Devuelve los segundos que tardó. Lanza OSError si falla."""
    cuerpo = json.dumps({
        "model": modelo, "max_tokens": 50, "stream": False,
        "messages": [{"role": "user", "content": "Responde solo: OK"}],
    }).encode("utf-8")
    cab = {"Content-Type": "application/json"}
    if token:
        cab["Authorization"] = f"Bearer {token}"
    t0 = time.monotonic()
    with urllib.request.urlopen(urllib.request.Request(f"{url}/chat/completions", cuerpo, cab), timeout=300) as r:
        r.read()
    return time.monotonic() - t0


# ------------------------------------------------------------------------------------------- varios

def zona_horaria_local() -> str:
    """Zona IANA del sistema si se puede saber (Linux/macOS); si no, UTC."""
    if os.environ.get("TZ"):
        return os.environ["TZ"].lstrip(":")
    try:
        destino = os.path.realpath("/etc/localtime")
        if "zoneinfo/" in destino:
            return destino.split("zoneinfo/", 1)[1]
    except OSError:
        pass
    return "UTC"


def requisito_python() -> None:
    if sys.version_info < PY_MIN:
        sys.exit(f"Se necesita Python {PY_MIN[0]}.{PY_MIN[1]} o más reciente (tienes {sys.version.split()[0]}).")
