"""Instalador del proyecto: prepara el entorno después de instalar las dependencias del README.

Pasos:
  1. Revisa los requisitos (Python, Podman o Docker, compose).
  2. Crea el entorno de Python (.venv) e instala requirements.txt.
  3. Pregunta el modo (reproducible o demo).
  4. Configura y prueba el modelo local (en esta computadora o en otra de la red).
  5. Escribe .env (respalda el anterior en .env.bak).
  6. Prepara los datos: reproducible -> genera la base de datos de prueba; demo -> copia la del Pi-hole real.

Se puede correr otra vez cuando quieras: propone como valores por defecto los del .env actual.
Uso: ./instalar.sh   (Windows: .\\instalar.ps1)
"""
from __future__ import annotations

import subprocess
import sys
import venv

from comun import (ENV, RAIZ, aviso, comando_python, comando_script, contenedores, contexto_lmstudio,
                   copiar_db_real, detectar_compose, detectar_motor, elegir, error, escribir_env,
                   generar_datos_reproducibles, leer_env, modelos_disponibles, ok, preguntar, preguntar_si,
                   probar_respuesta, python_venv, requisito_python, titulo)

# Modelos sugeridos, del preferido al ligero. El 9B es el evaluado; el 4B es para computadoras con menos
# capacidad (GPU de 4-6 GB o solo CPU) y NO se evaluó. Nombres en LM Studio y en Ollama.
MODELO_RECOMENDADO = {"lmstudio": "qwen/qwen3.5-9b", "ollama": "qwen3.5:9b"}
MODELO_LIGERO = {"lmstudio": "qwen/qwen3.5-4b", "ollama": "qwen3.5:4b"}
CONTEXTO_MINIMO = 18000                  # LLM_MAX_TOKENS (16000) + entrada (~2000)
PUERTOS = {"lmstudio": "1234", "ollama": "11434"}
ZONA_HORARIA = "America/Puerto_Rico"     # RN_TZ por defecto (UTC-4); se cambia a mano en .env


def paso_requisitos() -> tuple[str | None, list[str] | None]:
    titulo("1/6 Requisitos")
    requisito_python()
    ok(f"Python {sys.version.split()[0]}")
    motor = detectar_motor()
    if motor:
        ok(f"Motor de contenedores: {motor}")
    else:
        aviso("No se encontró Podman ni Docker. El modo reproducible los necesita; el demo también (para copiar la DB).")
    compose = detectar_compose(motor)
    if compose:
        ok(f"Compose: {' '.join(compose)}")
    elif motor:
        aviso(f"No se encontró compose para {motor}. El modo reproducible lo necesita (ver README, paso 1).")
    return motor, compose


def paso_venv() -> None:
    titulo("2/6 Entorno de Python (.venv)")
    py = python_venv()
    if not py.exists():
        print("  Creando .venv ...")
        try:
            venv.create(RAIZ / ".venv", with_pip=True)
        except Exception as e:  # p. ej. Debian/Ubuntu sin python3-venv
            sys.exit(f"  No se pudo crear .venv ({e}). En Debian/Ubuntu: sudo apt install python3-venv")
    print("  Instalando dependencias de requirements.txt ...")
    r = subprocess.run([str(py), "-m", "pip", "install", "-q", "--disable-pip-version-check", "-r",
                        str(RAIZ / "requirements.txt")], cwd=RAIZ)
    if r.returncode != 0:
        sys.exit("  Falló pip install. Revisa tu conexión a internet y vuelve a correr el instalador.")
    ok("Dependencias instaladas.")


def paso_modo(actual: dict) -> str:
    titulo("3/6 Modo")
    return elegir("¿Cómo vas a usar el proyecto?", [
        ("reproducible", "Reproducible: Pi-hole de prueba + consultas generadas + VPN simulada (no toca tu red)"),
        ("demo", "Demo: tu Pi-hole real (copia su base de datos; necesitas un Pi-hole en un contenedor)"),
    ], actual.get("MODO", "reproducible"))


def _url_por_defecto(actual: dict) -> tuple[str, str, str]:
    """(dónde, servidor, url) sugeridos a partir del .env actual."""
    url = actual.get("LLM_URL", "")
    if not url or "IP_PC" in url:
        return "local", "lmstudio", ""
    donde = "local" if any(h in url for h in ("localhost", "127.0.0.1")) else "red"
    servidor = "ollama" if ":11434" in url else "lmstudio"
    return donde, servidor, url


def paso_modelo(actual: dict) -> dict:
    titulo("4/6 Modelo local")
    donde_def, servidor_def, url_actual = _url_por_defecto(actual)
    token = actual.get("LLM_TOKEN") or None
    while True:
        donde = elegir("¿Dónde corre el modelo?", [
            ("local", "En esta misma computadora"),
            ("red", "En otra computadora de mi red local (por ejemplo, una PC con GPU)"),
        ], donde_def)
        servidor = elegir("¿Qué servidor usa?", [
            ("lmstudio", "LM Studio (puerto 1234)"),
            ("ollama", "Ollama (puerto 11434)"),
        ], servidor_def)
        if donde == "local":
            host = "localhost"
        else:
            ip_def = url_actual.split("//", 1)[1].split(":", 1)[0] if donde_def == "red" and url_actual else ""
            host = preguntar("IP de la otra computadora (ej. 192.168.1.20)", ip_def)
        puerto = preguntar("Puerto", PUERTOS[servidor])
        url = f"http://{host}:{puerto}/v1"
        print(f"  Probando {url} ...")
        try:
            modelos = modelos_disponibles(url, token)
            break
        except (OSError, ValueError) as e:
            error(f"No responde ({type(e).__name__}).")
            print("       Revisa que el servidor esté encendido y, si está en otra computadora, que acepte conexiones")
            print("       de la red y que el firewall deje pasar el puerto (README, paso 2).")
            if not preguntar_si("¿Intentar otra vez?"):
                aviso("Se guarda la configuración sin probar el modelo. Corre el instalador otra vez cuando esté listo.")
                return {"LLM_URL": url, "LLM_MODELO": actual.get("LLM_MODELO", "")}
            donde_def, servidor_def, url_actual = donde, servidor, url

    if not modelos:
        aviso("El servidor no tiene modelos. Descarga uno (README, paso 2) y vuelve a correr el instalador:")
        sugerir_modelos(servidor)
        return {"LLM_URL": url, "LLM_MODELO": ""}
    ok(f"Responde. Modelos: {', '.join(modelos)}")
    recomendado, ligero = MODELO_RECOMENDADO[servidor], MODELO_LIGERO[servidor]
    if recomendado not in modelos and ligero not in modelos:
        aviso("No está ninguno de los modelos sugeridos. Puedes usar otro, pero el proyecto se evaluó con el de 9B. Sugeridos:")
        sugerir_modelos(servidor)
    defecto = next((m for m in (actual.get("LLM_MODELO"), recomendado, ligero) if m in modelos), modelos[0])
    modelo = elegir("¿Qué modelo usar?", [(m, m) for m in modelos], defecto) if len(modelos) > 1 else modelos[0]
    if "uncensored" in modelo.lower():
        aviso("Ese modelo es una variante 'uncensored': el proyecto se evaluó con el modelo normal.")
    elif modelo == ligero:
        aviso("Qwen3.5-4B es la opción ligera y no se evaluó en el proyecto: espera más errores que con el de 9B.")

    if preguntar_si("¿Probar una respuesta corta del modelo? (si no está cargado, puede tardar en cargarlo)"):
        try:
            ok(f"El modelo respondió en {probar_respuesta(url, modelo, token):.0f} s.")
        except (OSError, ValueError) as e:
            error(f"No respondió ({type(e).__name__}: {e}).")

    ctx = contexto_lmstudio(url, modelo, token)
    if ctx is not None:
        if ctx >= CONTEXTO_MINIMO:
            ok(f"Contexto cargado: {ctx} tokens.")
        else:
            aviso(f"Contexto cargado: {ctx} tokens; se necesitan al menos {CONTEXTO_MINIMO}. En LM Studio: My Models ->")
            aviso("engranaje del modelo -> Context Length = 20000 o más, y recárgalo. Los scripts se niegan a correr si no.")
    elif servidor == "ollama":
        aviso("Ollama no informa el contexto. Asegúrate de iniciarlo con OLLAMA_CONTEXT_LENGTH=20480 (README, paso 2).")
    else:
        aviso("No se pudo leer el contexto (¿modelo sin cargar?). Debe ser de al menos 18000 tokens (README, paso 2).")
    return {"LLM_URL": url, "LLM_MODELO": modelo}


def sugerir_modelos(servidor: str) -> None:
    descargar = "Busca en LM Studio" if servidor == "lmstudio" else "ollama pull"
    print(f"       - GPU con 8 GB o más (recomendado): {descargar} {MODELO_RECOMENDADO[servidor].split('/')[-1]}")
    print(f"       - GPU con 4-6 GB o solo CPU (ligero, sin evaluar): {descargar} {MODELO_LIGERO[servidor].split('/')[-1]}")
    if servidor == "lmstudio":
        print("       En LM Studio elige la cuantización Q4_K_M.")


def paso_configuracion(modo: str, motor: str | None, actual: dict, modelo: dict) -> dict:
    titulo("5/6 Configuración (.env)")
    valores = {"MODO": modo, **modelo}
    for clave in ("LLM_TOKEN", "LLM_TEMPERATURA", "LLM_TIMEOUT_S", "LLM_MAX_TOKENS", "PIHOLE_CONTENEDOR_REAL"):
        if actual.get(clave):
            valores[clave] = actual[clave]
    # Zona horaria de rn-pihole: no se pregunta. Se conserva la del .env actual o se usa la por defecto;
    # se cambia a mano en .env (RN_TZ) si hace falta.
    valores["RN_TZ"] = actual.get("RN_TZ") or ZONA_HORARIA
    print(f"  Zona horaria: {valores['RN_TZ']} (cámbiala en .env, RN_TZ, si hace falta)")

    if modo == "demo":
        en_marcha = contenedores(motor) if motor else []
        sugerido = actual.get("PIHOLE_CONTENEDOR_REAL") or next((n for n in en_marcha if "pihole" in n.lower()
                                                                 and not n.startswith("rn-")), "")
        if en_marcha:
            print(f"  Contenedores en marcha: {', '.join(en_marcha)}")
        while True:
            nombre = preguntar("Nombre del contenedor de tu Pi-hole real", sugerido)
            if nombre and (nombre in en_marcha or not en_marcha):
                break
            error(f"No hay un contenedor en marcha llamado {nombre!r}.")
        valores["PIHOLE_CONTENEDOR_REAL"] = nombre
    habia = ENV.exists()
    escribir_env(valores)
    ok(".env escrito (el anterior quedó en .env.bak)." if habia else ".env escrito.")
    return valores


def paso_datos(modo: str, motor: str | None, compose: list[str] | None, valores: dict) -> None:
    titulo("6/6 Datos")
    if modo == "reproducible":
        if not (motor and compose):
            aviso("Sin Podman/Docker + compose no se pueden generar los datos de prueba. Instálalos y corre:")
            aviso(f"  {comando_script('modo')} reproducible --regenerar")
            return
        if preguntar_si("¿Generar ahora la base de datos de prueba? (levanta rn-pihole + rn-generador, ~3-5 min)"):
            try:
                generar_datos_reproducibles(motor, compose)
            except (RuntimeError, OSError, subprocess.TimeoutExpired) as e:
                error(str(e))
                aviso(f"Puedes reintentar con: {comando_script('modo')} reproducible --regenerar")
    else:
        if not motor:
            aviso("Sin Podman/Docker no se puede copiar la base de datos del Pi-hole real.")
            return
        if preguntar_si("¿Copiar ahora la base de datos de tu Pi-hole real? (solo copia; no lo modifica)"):
            try:
                copiar_db_real(motor, valores["PIHOLE_CONTENEDOR_REAL"])
            except (RuntimeError, OSError) as e:
                error(str(e))
        aviso("El modo demo cubre solo DNS: no incluye VPN, y el reporte dice 'sin datos de la VPN'.")


def resumen(modo: str) -> None:
    py = comando_python()
    titulo("Listo")
    print(f"  Modo: {modo}. Cambiar de modo: {comando_script('modo')} demo | {comando_script('modo')} reproducible")
    print("  Siguientes pasos (README, 'Cómo usarlo'):")
    if modo == "reproducible":
        print(f"    {py} vpn_simulada.py --escenario caida --fecha AAAA-MM-DD   # eventos simulados de la VPN")
        print(f"    {py} clasificar.py                     # Pieza A: clasifica los dominios")
        print(f"    {py} reporte.py                        # Pieza C: reporte de seguridad")
        print(f"    {py} evaluar.py                        # compara con las etiquetas humanas")
    else:
        print(f"    {py} clasificar.py --fecha AAAA-MM-DD")
        print(f"    {py} reporte.py --fecha AAAA-MM-DD")


def main() -> None:
    print("Instalador del proyecto 'Reporte de seguridad de mi red'. Enter acepta el valor entre corchetes.")
    actual = leer_env(ENV)
    motor, compose = paso_requisitos()
    paso_venv()
    modo = paso_modo(actual)
    modelo = paso_modelo(actual)
    valores = paso_configuracion(modo, motor, actual, modelo)
    paso_datos(modo, motor, compose, valores)
    resumen(modo)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit("\nCancelado.")
