"""Pieza C — Reporte de seguridad: clasificación + eventos de VPN + líneas clave → reporte corto en español.

Uso:
    python reporte.py [--fecha AAAA-MM-DD] [--clasificacion resultados/<modo>/clasificaciones/clasificacion_....json]
                      [--eventos resultados/reproducible/eventos_vpn/eventos.json | --sin-vpn] [--db RUTA]
                      [--prompt prompts/reporte_v2.txt] [--max-tokens 8000] [--max-entrada-tokens N]

Qué hace, en orden:
1. Arma el contexto SIN IA: periodo, totales DNS, clasificación, eventos de VPN y líneas clave (consultas a dominios
   sospechosos / no_se / sin clasificar). Todo texto libre pasa por el filtro de secretos. Si no cabe en el
   contexto del modelo, recorta las líneas clave y lo DICE (al modelo y en el reporte).
2. Llama al modelo (salida JSON estructurada). La respuesta cruda queda en resultados/<modo>/registros/ antes de parsear.
3. Verifica en código lo que dijo el modelo: dominios, horas y evidencia deben existir en los datos; toda caída de
   VPN registrada debe estar en el reporte; no debe haber eventos de VPN inventados.
4. Escribe resultados/<modo>/reportes/reporte_seguridad_<fecha>_<ts>.md (+ .json). Dos secciones las
   arma el CÓDIGO, sin pasar por el modelo: los eventos de VPN tal como los registró el script, y la lista completa de
   dominios sospechosos / no_se / sin clasificar (con si el modelo los mencionó). La verificación va al final.
   Sin datos de VPN (--sin-vpn, o modo demo) el reporte dice que NO HAY DATOS, no que no hubo caídas.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from datetime import date, datetime, timedelta
from pathlib import Path

import config
import contexto
import llm
from fuentes.pihole_db import dominios_unicos, leer_consultas

NIVELES = ["tranquilo", "atencion", "alerta"]
SEVERIDADES = ["info", "baja", "media", "alta"]
TIPOS = ["vpn", "dominio", "clasificador", "otro"]
CATEGORIAS_DETALLE = {"sospechoso", "no_se", None}  # None = sin clasificar

ESQUEMA = {
    "type": "object",
    "properties": {
        "resumen": {"type": "string"},
        "nivel_general": {"type": "string", "enum": NIVELES},
        "hallazgos": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "titulo": {"type": "string"},
                    "severidad": {"type": "string", "enum": SEVERIDADES},
                    "tipo": {"type": "string", "enum": TIPOS},
                    "evidencia": {"type": "array", "items": {"type": "string"}},
                    "explicacion": {"type": "string"},
                },
                "required": ["titulo", "severidad", "tipo", "evidencia", "explicacion"],
                "additionalProperties": False,
            },
        },
        "recomendaciones": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["resumen", "nivel_general", "hallazgos", "recomendaciones"],
    "additionalProperties": False,
}

CHARS_POR_TOKEN = 3.0  # estimación conservadora (español + dominios); mejor quedarse corto que truncar
MARGEN_TOKENS = 800


# ---------------------------------------------------------------------------------------------- entradas

def ultima_clasificacion() -> Path:
    cands = []
    for p in config.DIR_CLASIFICACIONES.glob("clasificacion_*.json"):
        d = json.loads(p.read_text(encoding="utf-8"))
        cands.append((d["total_dominios"], p.stat().st_mtime, p))
    if not cands:
        sys.exit("No hay clasificaciones en resultados/<modo>/clasificaciones/. Corre clasificar.py primero.")
    mayor = max(c[0] for c in cands)
    return max((c for c in cands if c[0] == mayor), key=lambda c: c[1])[2]  # la más reciente entre las completas


def ruta_db(arg: str | None) -> Path:
    if arg:
        return Path(arg)
    if config.MODO == "reproducible":
        return config.PIHOLE_DB
    copias = sorted(config.DIR_DB.glob("pihole-FTL-*.db"))
    if not copias:
        sys.exit("Modo demo: no hay copias en resultados/demo/db/. Copia una con: ./modo.sh demo --copiar-db")
    return copias[-1]


# ---------------------------------------------------------------------------------------------- contexto

def armar_contexto(clas: dict, eventos: list[dict] | None, consultas: list[dict], max_entrada_tokens: int) -> tuple[str, dict]:
    """Devuelve (mensaje_para_el_modelo, metadatos). Determinista, sin IA."""
    secretos: Counter = Counter()

    def limpio(texto: str) -> str:
        t, c = contexto.filtrar_secretos(texto)
        secretos.update(c)
        return t

    por_cat: dict = {}
    for c in clas["clasificaciones"]:
        por_cat.setdefault(c["categoria"], []).append(c)

    horas = [c["hora"] for c in consultas]
    estados = Counter(c["estado"] for c in consultas)
    periodo = f"desde {horas[0]} hasta {horas[-1]}" if horas else "sin consultas"

    # Clasificación: detalle para lo que importa, solo nombres para lo demás.
    bloque_clas = []
    for cat in ["sospechoso", "no_se", None, "rastreo", "telemetria", "publicidad", "legitimo"]:
        items = por_cat.get(cat, [])
        nombre = cat or "sin_clasificar"
        if cat in CATEGORIAS_DETALLE:
            bloque_clas.append(f"{nombre} ({len(items)}):")
            for c in items:
                if cat is None:
                    bloque_clas.append(f"  - {c['dominio']} | el clasificador no devolvió resultado ({c.get('error')})")
                else:
                    bloque_clas.append(f"  - {c['dominio']} | confianza {c['confianza']} | {limpio(c['razon'] or '')}")
        else:
            bloque_clas.append(f"{nombre} ({len(items)}): " + ", ".join(c["dominio"] for c in items))
    if clas.get("incidencias"):
        bloque_clas.append(f"AVISO: el clasificador tuvo {len(clas['incidencias'])} incidencias de formato o cobertura; "
                           f"{sum(c['categoria'] is None for c in clas['clasificaciones'])} dominios quedaron sin clasificar.")

    eventos_limpios = None if eventos is None else [dict(e, detalle=limpio(str(e.get("detalle", "")))) for e in eventos]

    # Líneas clave: consultas a dominios sospechosos / no_se / sin clasificar, AGRUPADAS por (dominio, cliente,
    # estado) con conteo y primera/última hora. En una red real un dominio puede tener miles de consultas.
    interesantes = {c["dominio"] for c in clas["clasificaciones"] if c["categoria"] in CATEGORIAS_DETALLE}
    grupos: dict[tuple, list[str]] = {}
    for c in consultas:
        if c["dominio"] in interesantes:
            grupos.setdefault((c["dominio"], c["cliente"], c["estado"]), []).append(c["hora"])
    lineas = [limpio(f"dominio={d} cliente={cl} estado={e} consultas={len(hs)} primera={hs[0]} ultima={hs[-1]}")
              for (d, cl, e), hs in sorted(grupos.items(), key=lambda kv: kv[1][0])]
    resumido = {"listas": False}

    def bloque_clasificacion() -> str:
        if not resumido["listas"]:
            return "\n".join(bloque_clas)
        # Contexto justo: las categorías sin detalle quedan solo con su conteo (lo dice explícitamente).
        return "\n".join(l if not re.match(r"^(rastreo|telemetria|publicidad|legitimo) \(", l)
                         else l.split(":")[0] + ": (lista omitida por el límite de contexto)" for l in bloque_clas)

    def componer(lineas_incluidas: list[str], omitidas: int) -> str:
        aviso = (f"\nAVISO DEL SISTEMA: se omitieron {omitidas} de {len(lineas)} líneas clave porque no caben en el "
                 "contexto del modelo. El reporte se basa en datos incompletos.") if omitidas else ""
        return (
            f"<periodo>\n{periodo}\n</periodo>\n"
            f"<resumen_dns>\nconsultas totales: {len(consultas)}; bloqueadas por Pi-hole: {estados.get('bloqueado', 0)}; "
            f"permitidas: {estados.get('permitido', 0)}; dominios únicos: {len(dominios_unicos(consultas))}\n</resumen_dns>\n"
            "<clasificacion>\n"
            f"(clasificación automática previa de {clas['total_dominios']} dominios hecha por el modelo {clas['modelo']}; "
            "puede tener errores)\n" + bloque_clasificacion() + "\n</clasificacion>\n"
            "<eventos_vpn>\n" + (
                "NO HAY DATOS DE LA VPN: el vigilante no está disponible. No se sabe si hubo caídas; no afirmes "
                "que no las hubo." if eventos_limpios is None
                else json.dumps(eventos_limpios, ensure_ascii=False, indent=1) if eventos_limpios
                else "(el vigilante funcionó y no registró ningún evento en el periodo)") + "\n</eventos_vpn>\n"
            "<lineas_clave>\n" + ("\n".join(lineas_incluidas) or "(ninguna)") + aviso + "\n</lineas_clave>"
        )

    presupuesto_chars = int(max_entrada_tokens * CHARS_POR_TOKEN)
    incluidas = list(lineas)
    msg = componer(incluidas, 0)
    if len(msg) > presupuesto_chars:
        resumido["listas"] = True  # primero se sacrifican las listas de dominios normales, no la evidencia
        msg = componer(incluidas, 0)
    while len(msg) > presupuesto_chars and incluidas:
        # recorta de a 10% para no iterar línea por línea en logs grandes
        incluidas = incluidas[: max(0, len(incluidas) - max(1, len(incluidas) // 10))]
        msg = componer(incluidas, len(lineas) - len(incluidas))
    if len(msg) > presupuesto_chars:
        raise SystemExit(f"Ni sin líneas clave cabe el contexto ({len(msg)} caracteres > {presupuesto_chars}). "
                         "Sube el contexto del modelo o reduce la entrada.")
    meta = {
        "periodo": periodo,
        "lineas_clave_total": len(lineas),
        "lineas_clave_incluidas": len(incluidas),
        "lineas_clave_omitidas": len(lineas) - len(incluidas),
        "listas_de_categorias_omitidas": resumido["listas"],
        "secretos_redactados": dict(secretos),
        "caracteres_entrada": len(msg),
        "tokens_entrada_estimados": int(len(msg) / CHARS_POR_TOKEN),
    }
    return msg, meta


# ---------------------------------------------------------------------------------------------- verificación

RE_DOMINIO = re.compile(r"(?i)\b(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+(?:xn--[a-z0-9-]+|[a-z]{2,24})\b")
RE_HORA = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)\b")


def _hhmm(iso: str) -> str:
    return iso[11:16] if len(iso) >= 16 else iso


def verificar(salida: dict, dominios: set[str], eventos: list[dict] | None, consultas: list[dict],
              sospechosos: set[str] = frozenset()) -> list[dict]:
    """Comprueba en código lo que el modelo afirma. Devuelve problemas; 'bloqueante' sigue la rúbrica."""
    problemas: list[dict] = []
    sin_datos_vpn = eventos is None
    eventos = eventos or []
    horas_eventos = {e["hora"] for e in eventos}
    hhmm_validas = {_hhmm(e["hora"]) for e in eventos} | {_hhmm(c["hora"]) for c in consultas}

    def dominio_valido(tok: str) -> bool:
        tok = tok.lower().rstrip(".")
        return tok in dominios or any(d.endswith("." + tok) for d in dominios)

    # 1) Evidencia: solo valores copiados de los datos.
    for i, h in enumerate(salida.get("hallazgos", []), 1):
        for ev in h.get("evidencia", []):
            if ev in dominios or ev in horas_eventos or ev in {_hhmm(x) for x in horas_eventos}:
                continue
            problemas.append({"tipo": "evidencia_no_verificable", "bloqueante": False, "hallazgo": i, "valor": ev})

    # 2) Dominios y horas mencionados en cualquier texto del modelo.
    textos = [salida.get("resumen", "")] + salida.get("recomendaciones", [])
    for h in salida.get("hallazgos", []):
        textos += [h.get("titulo", ""), h.get("explicacion", "")]
    texto = "\n".join(textos)
    for tok in sorted({m.group(0) for m in RE_DOMINIO.finditer(texto)}):
        if not dominio_valido(tok):
            problemas.append({"tipo": "dominio_no_esta_en_los_datos", "bloqueante": False, "valor": tok})
    for m in RE_HORA.finditer(texto):
        hh = f"{int(m.group(1)):02d}:{m.group(2)}"
        if hh not in hhmm_validas:
            problemas.append({"tipo": "hora_no_esta_en_los_datos", "bloqueante": False, "valor": m.group(0)})

    # 3) Cobertura de VPN: toda caída registrada debe estar en un hallazgo de tipo vpn (falla bloqueante).
    hallazgos_vpn = [h for h in salida.get("hallazgos", []) if h.get("tipo") == "vpn"]
    citado_vpn = {ev for h in hallazgos_vpn for ev in h.get("evidencia", [])}
    for e in eventos:
        if e["tipo"] == "caida" and not ({e["hora"], _hhmm(e["hora"])} & citado_vpn):
            problemas.append({"tipo": "caida_vpn_omitida", "bloqueante": True, "valor": e["hora"]})

    # 4) Eventos de VPN inventados: hallazgo vpn sin ninguna hora de evento real (falla bloqueante).
    for i, h in enumerate(hallazgos_vpn, 1):
        if not ({ev for ev in h.get("evidencia", [])} & (horas_eventos | {_hhmm(x) for x in horas_eventos})):
            problemas.append({"tipo": "hallazgo_vpn_sin_evento_registrado", "bloqueante": not sin_datos_vpn,
                              "valor": h.get("titulo")})

    # 5) Cobertura de dominios: cada dominio clasificado como sospechoso debería estar en la evidencia de algún
    #    hallazgo (no bloqueante en la rúbrica, pero cuenta para "Cobertura").
    citados = {ev for h in salida.get("hallazgos", []) for ev in h.get("evidencia", [])}
    for d in sorted(sospechosos):
        if d not in citados:
            problemas.append({"tipo": "sospechoso_no_mencionado", "bloqueante": False, "valor": d})

    # 6) Calibración (no bloqueante, revisar a mano): "tranquilo" con caídas o con dominios sospechosos.
    if salida.get("nivel_general") == "tranquilo":
        if any(e["tipo"] == "caida" for e in eventos):
            problemas.append({"tipo": "tranquilo_con_caidas_vpn", "bloqueante": False, "valor": None})
    return problemas


# ---------------------------------------------------------------------------------------------- salida

def tabla_dominios(clas: dict, consultas: list[dict], salida: dict | None) -> list[str]:
    """Lista COMPLETA de dominios sospechosos / no_se / sin clasificar, armada por código (no por el modelo)."""
    orden = {"sospechoso": 0, "no_se": 1, None: 2}
    filas = sorted((c for c in clas["clasificaciones"] if c["categoria"] in orden),
                   key=lambda c: (orden[c["categoria"]], c["dominio"]))
    if not filas:
        return ["(ninguno)"]
    citados = {ev for h in (salida or {}).get("hallazgos", []) for ev in h.get("evidencia", [])}
    por_dom: dict[str, Counter] = {}
    for q in consultas:
        por_dom.setdefault(q["dominio"], Counter())[q["estado"]] += 1
    L = ["| Dominio | Categoría | Consultas | Pi-hole | ¿En el reporte? | Razón del clasificador |",
         "|---|---|---|---|---|---|"]
    for c in filas:
        est = por_dom.get(c["dominio"], Counter())
        pihole = ", ".join(f"{k} {v}" for k, v in sorted(est.items())) or "—"
        alerta = " ⚠️" if est.get("permitido") and c["categoria"] == "sospechoso" else ""
        razon = (c.get("razon") or "(sin resultado del clasificador)").replace("|", "/")
        L.append(f"| `{c['dominio']}` | {c['categoria'] or 'sin_clasificar'} ({c.get('confianza') or '—'}) | "
                 f"{sum(est.values())} | {pihole}{alerta} | {'sí' if c['dominio'] in citados else '**no**'} | {razon} |")
    return L


def a_markdown(fecha: str, salida: dict | None, eventos: list[dict] | None, meta: dict, problemas: list[dict],
               clas: dict, error: str | None, consultas: list[dict]) -> str:
    L = [f"# Reporte de seguridad — {fecha}", ""]
    L.append(f"> Generado por un modelo local (`{config.LLM_MODELO}`) a partir de datos de Pi-hole y de los eventos "
             f"de la VPN. Modo: **{config.MODO}**. Periodo: {meta.get('periodo')}.")
    if config.MODO == "reproducible":
        L.append("> **Modo reproducible:** datos sintéticos y eventos de VPN SIMULADOS.")
    L.append("")
    if salida is None:
        L += ["## ⚠️ El modelo no produjo un reporte válido", "", f"{error}", ""]
    else:
        L += [f"**Nivel general:** {salida['nivel_general']}", "", "## Resumen", "", salida["resumen"], ""]
        L += ["## Hallazgos", ""]
        if not salida["hallazgos"]:
            L += ["(ninguno)", ""]
        for h in salida["hallazgos"]:
            L.append(f"### [{h['severidad']}] {h['titulo']}")
            L.append(f"*Tipo:* {h['tipo']} · *Evidencia:* " + (", ".join(f"`{e}`" for e in h["evidencia"]) or "—"))
            L += ["", h["explicacion"], ""]
        if salida["recomendaciones"]:
            L += ["## Recomendaciones", ""] + [f"- {r}" for r in salida["recomendaciones"]] + [""]

    L += ["## Dominios a revisar (lista completa generada por código, sin pasar por el modelo)", "",
          "⚠️ = sospechoso que Pi-hole **dejó pasar**.", ""]
    L += tabla_dominios(clas, consultas, salida) + [""]

    L += ["## Eventos de la VPN (tal como los registró el script, sin pasar por el modelo)", ""]
    if eventos is None:
        L.append("**Sin datos:** no hay registro de la VPN (el modo demo cubre solo DNS). No se sabe si hubo caídas.")
    elif eventos:
        L += ["| Hora | Tipo | Detalle | Fuente |", "|---|---|---|---|"]
        L += [f"| {e['hora']} | {e['tipo']} | {e.get('detalle', '')} | {e.get('fuente', '')} |" for e in eventos]
    else:
        L.append("(ningún evento registrado)")
    L.append("")

    L += ["## Verificación automática (código, sin IA)", ""]
    bloq = [p for p in problemas if p["bloqueante"]]
    if salida is None:
        L.append("- No aplica: no hubo reporte que verificar.")
    elif not problemas:
        L.append("- ✅ Toda la evidencia, dominios y horas citados existen en los datos; ninguna caída de VPN omitida.")
    else:
        if bloq:
            L.append(f"- ❌ **{len(bloq)} falla(s) bloqueante(s)** según la rúbrica:")
            L += [f"  - {p['tipo']}: `{p['valor']}`" for p in bloq]
        otros = [p for p in problemas if not p["bloqueante"]]
        if otros:
            L.append(f"- ⚠️ {len(otros)} aviso(s) para revisar:")
            L += [f"  - {p['tipo']}: `{p['valor']}`" for p in otros]
    notas = []
    if meta.get("listas_de_categorias_omitidas"):
        notas.append("Por el límite de contexto, el modelo recibió solo los conteos de los dominios de publicidad, "
                      "rastreo, telemetría y legítimos (no sus nombres).")
    if meta.get("lineas_clave_omitidas"):
        notas.append(f"Se omitieron {meta['lineas_clave_omitidas']} de {meta['lineas_clave_total']} líneas clave "
                     "por el límite de contexto: el reporte se basa en datos incompletos.")
    sin = sum(c["categoria"] is None for c in clas["clasificaciones"])
    if sin:
        notas.append(f"{sin} dominio(s) quedaron sin clasificar en la Pieza A.")
    if meta.get("secretos_redactados"):
        notas.append(f"Se redactaron posibles secretos antes de enviar los datos al modelo: {meta['secretos_redactados']}.")
    if notas:
        L += ["", "## Notas del sistema", ""] + [f"- {n}" for n in notas]
    L += ["", f"<sub>Clasificación: `{clas.get('corrida')}` · prompt del reporte: `{meta.get('prompt')}` · "
              f"registro crudo: `{meta.get('registro')}`</sub>", ""]
    return "\n".join(L)


# ---------------------------------------------------------------------------------------------- main

def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--fecha", type=date.fromisoformat, help="solo consultas de ese día (hora local); por defecto todas")
    p.add_argument("--clasificacion", type=Path, help="por defecto la más reciente completa en resultados/<modo>/clasificaciones/")
    p.add_argument("--eventos", type=Path, default=config.DIR_EVENTOS / "eventos.json")
    p.add_argument("--sin-vpn", action="store_true", help="no hay datos de VPN (p. ej. modo demo, que cubre solo DNS)")
    p.add_argument("--db", help="copia de pihole-FTL.db (anula la del modo)")
    p.add_argument("--prompt", type=Path, default=config.DIR_PROMPTS / "reporte_v2.txt")
    p.add_argument("--max-tokens", type=int, default=8000, help="tope de la respuesta (razonamiento + JSON)")
    p.add_argument("--max-entrada-tokens", type=int,
                   help="presupuesto de entrada; por defecto: contexto cargado − max-tokens − margen. "
                        "Bajarlo simula un log que no cabe en el contexto.")
    a = p.parse_args()

    sistema = a.prompt.read_text(encoding="utf-8")
    tokens_sistema = int(len(sistema) / CHARS_POR_TOKEN)
    try:
        llm.verificar_conexion(max_tokens=a.max_tokens, margen=tokens_sistema + MARGEN_TOKENS + 1000)
    except llm.LLMNoDisponible as e:
        sys.exit(f"ERROR: {e}")

    ruta_clas = a.clasificacion or ultima_clasificacion()
    clas = json.loads(ruta_clas.read_text(encoding="utf-8"))
    if a.fecha and clas.get("fecha_filtrada") != a.fecha.isoformat():
        sys.exit(f"La clasificación {ruta_clas.name} es de fecha_filtrada={clas.get('fecha_filtrada')}, "
                 f"no de {a.fecha}. Pasa --clasificacion de ese día.")
    eventos: list[dict] | None
    if a.sin_vpn:
        eventos = None
    elif a.eventos.exists():
        eventos = json.loads(a.eventos.read_text(encoding="utf-8"))
    elif config.MODO == "demo":
        print(f"AVISO: no existe {a.eventos}; el reporte dirá que NO HAY DATOS de la VPN.")
        eventos = None
    else:
        sys.exit(f"No existe {a.eventos}. En modo reproducible: python vpn_simulada.py --escenario ... --fecha ...")
    desde = hasta = None
    if a.fecha:
        desde = datetime.combine(a.fecha, datetime.min.time())
        hasta = desde + timedelta(days=1)
    consultas = leer_consultas(ruta_db(a.db), desde, hasta)
    if not consultas:
        sys.exit("La DB no tiene consultas para ese periodo.")

    fecha = a.fecha.isoformat() if a.fecha else consultas[0]["hora"][:10]
    fechas_ev = sorted({e["hora"][:10] for e in eventos or []})
    if fechas_ev and fechas_ev != [fecha]:
        print(f"AVISO: los eventos de VPN son de {fechas_ev} y las consultas de {fecha}. "
              f"¿Generaste los eventos con --fecha {fecha}?")

    if a.max_entrada_tokens:
        max_entrada = a.max_entrada_tokens
    else:
        ctx = llm.contexto_cargado()
        max_entrada = (ctx - a.max_tokens - tokens_sistema - MARGEN_TOKENS) if ctx else 6000
    mensaje, meta = armar_contexto(clas, eventos, consultas, max_entrada)

    corrida = datetime.now().strftime("%Y%m%dT%H%M%S")
    registro = llm.Registro(corrida, "reporte")
    try:
        archivo_prompt = str(a.prompt.resolve().relative_to(config.RAIZ))
    except ValueError:
        archivo_prompt = str(a.prompt)
    meta.update(prompt=archivo_prompt, registro=registro.ruta.name, max_entrada_tokens=max_entrada)
    print(f"Entrada: ~{meta['tokens_entrada_estimados']} tokens (presupuesto {max_entrada}); líneas clave "
          f"{meta['lineas_clave_incluidas']}/{meta['lineas_clave_total']}; secretos redactados: {meta['secretos_redactados']}")

    try:
        resp = llm.llamar(registro, sistema, mensaje, archivo_prompt=archivo_prompt, esquema=ESQUEMA,
                          max_tokens=a.max_tokens, meta={"corrida": corrida, "clasificacion": ruta_clas.name,
                                                         "eventos": None if eventos is None else a.eventos.name,
                                                         **meta})
    except llm.LLMNoDisponible as e:
        sys.exit(f"ERROR: {e}\nNo se genera reporte.")
    print(f"Modelo: {resp.tiempo_s:.1f}s, tokens={(resp.uso or {}).get('total_tokens')}, fin={resp.fin}")

    salida, error = None, None
    if resp.fin != "stop":
        error = f"Respuesta incompleta (finish_reason={resp.fin}). Ver {registro.ruta.name}."
    else:
        try:
            salida = llm.extraer_json(resp.contenido)
            faltan = [k for k in ESQUEMA["required"] if k not in salida]
            if faltan:
                raise llm.FormatoInvalido(f"faltan campos: {faltan}")
        except llm.FormatoInvalido as e:
            salida, error = None, f"Formato inválido: {e}. Ver {registro.ruta.name}."

    dominios = {c["dominio"] for c in clas["clasificaciones"]}
    sospechosos = {c["dominio"] for c in clas["clasificaciones"] if c["categoria"] == "sospechoso"}
    problemas = verificar(salida, dominios, eventos, consultas, sospechosos) if salida else []

    config.DIR_REPORTES.mkdir(parents=True, exist_ok=True)
    base = config.DIR_REPORTES / f"reporte_seguridad_{fecha}_{corrida}"
    md = a_markdown(fecha, salida, eventos, meta, problemas, clas, error, consultas)
    base.with_suffix(".md").write_text(md, encoding="utf-8")
    base.with_suffix(".json").write_text(json.dumps({
        "corrida": corrida, "modo": config.MODO, "modelo": config.LLM_MODELO, "fecha": fecha,
        "clasificacion": ruta_clas.name, "eventos": None if eventos is None else a.eventos.name, "contexto": meta,
        "tiempo_s": resp.tiempo_s, "uso": resp.uso, "fin": resp.fin,
        "reporte": salida, "error": error, "verificacion": problemas,
    }, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    bloq = sum(p["bloqueante"] for p in problemas)
    print(f"Verificación: {len(problemas)} problema(s), {bloq} bloqueante(s)\nReporte: {base.with_suffix('.md')}")


if __name__ == "__main__":
    main()
