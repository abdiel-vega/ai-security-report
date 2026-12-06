"""Compara varias corridas de clasificación: estabilidad entre repeticiones y diferencias entre prompts.

Uso:
    python comparar.py [archivos...] [--max-tokens N]
    Sin archivos usa todas las de resultados/<modo>/clasificaciones/. --max-tokens filtra por la configuración de la corrida
    (las corridas anteriores al 2026-12-02 19:20 no guardaban el campo: se asumen 6000).

Reporta:
- Por corrida: prompt, exactitud y cobertura (recall) por categoría (usa la verdad humana si existe).
- Por prompt: exactitud media/mín/máx y dominios INESTABLES (cambian de categoría entre repeticiones).
- Entre prompts: categoría mayoritaria de cada dominio por prompt; dominios que mejoran o empeoran.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path

import config
from clasificar import CATEGORIAS
from evaluar import cargar_verdad, metricas


def mayoritaria(cats: list[str | None]) -> str | None:
    c = Counter(cats).most_common()
    # empate → None (no se inventa un ganador)
    if len(c) > 1 and c[0][1] == c[1][1]:
        return None
    return c[0][0]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("archivos", nargs="*", type=Path)
    ap.add_argument("--max-tokens", type=int, help="solo corridas con este max_tokens (sin el campo = 6000)")
    a = ap.parse_args()
    rutas = a.archivos or sorted(config.DIR_CLASIFICACIONES.glob("clasificacion_*.json"))
    if not rutas:
        raise SystemExit("No hay clasificaciones para comparar.")
    verdad, _ = cargar_verdad(config.DIR_CASOS / "dominios_etiquetados.csv")

    datos = {r: json.loads(r.read_text(encoding="utf-8")) for r in rutas}
    if a.max_tokens:
        datos = {r: d for r, d in datos.items() if d.get("max_tokens", 6000) == a.max_tokens}
        if not datos:
            raise SystemExit(f"No hay corridas con max_tokens={a.max_tokens}.")
    # Corridas parciales (p. ej. --limite) no son comparables con las completas: se excluyen avisando.
    total = max(d["total_dominios"] for d in datos.values())
    for r, d in list(datos.items()):
        if d["total_dominios"] < total:
            print(f"(se excluye {r.name}: corrida parcial de {d['total_dominios']}/{total} dominios)")
            del datos[r]

    corridas = []
    for r, d in datos.items():
        cats = {c["dominio"]: c["categoria"] for c in d["clasificaciones"]}
        m = metricas(verdad, cats) if verdad else None
        clasificados = {k: v for k, v in cats.items() if v is not None}
        m_cls = metricas(verdad, clasificados) if verdad else None
        truncados = sum(i["tipo"] == "respuesta_truncada" for i in d.get("incidencias", []))
        # La anotación IDN cambia el mensaje: es otra condición. Corridas sin el campo = sin anotación.
        condicion = Path(d["prompt"]).stem + ("+idn" if d.get("anotar_idn") else "")
        corridas.append({"archivo": r.name, "prompt": condicion, "lote": d["lote"],
                         "sin_clasificar": len(cats) - len(clasificados), "lotes_truncados": truncados,
                         "exactitud_clasificados": m_cls and m_cls["exactitud"],
                         "incidencias": len(d.get("incidencias", [])), "tiempo_s": d.get("tiempo_modelo_s"),
                         "cats": cats, "metricas": m})

    print("== Corridas ==")
    print("exact = sobre todos (sin clasificar cuenta como error); exact_cls = solo sobre los clasificados")
    print(f"{'archivo':<42}{'prompt':<22}{'trunc':>6}{'sin_cls':>8}{'exact':>7}{'exact_cls':>10}  cob. rastreo/telemetria")
    for c in corridas:
        m = c["metricas"]
        ex = m["exactitud"] if m else "-"
        cob = f"{m['por_categoria']['rastreo']['cobertura']}/{m['por_categoria']['telemetria']['cobertura']}" if m else "-"
        print(f"{c['archivo']:<42}{c['prompt']:<22}{c['lotes_truncados']:>6}{c['sin_clasificar']:>8}{str(ex):>7}"
              f"{str(c['exactitud_clasificados']):>10}  {cob}")

    por_prompt: dict[str, list[dict]] = defaultdict(list)
    for c in corridas:
        por_prompt[c["prompt"]].append(c)

    informe: dict = {"corridas": [{k: v for k, v in c.items() if k != "cats"} for c in corridas], "prompts": {}}
    print("\n== Por prompt ==")
    mayor: dict[str, dict[str, str | None]] = {}
    for p, cs in por_prompt.items():
        exs = [c["metricas"]["exactitud"] for c in cs if c["metricas"]]
        dominios = sorted(set().union(*(c["cats"] for c in cs)))
        inestables = {d: [c["cats"].get(d) for c in cs] for d in dominios
                      if len({c["cats"].get(d) for c in cs} - {None}) > 1}
        # mayoritaria ignorando corridas donde el dominio quedó sin clasificar (truncado)
        mayor[p] = {d: mayoritaria([c["cats"].get(d) for c in cs if c["cats"].get(d) is not None] or [None])
                    for d in dominios}
        exs_cls = [c["exactitud_clasificados"] for c in cs if c["exactitud_clasificados"] is not None]
        res = {"n_corridas": len(cs),
               "exactitud_media": round(sum(exs) / len(exs), 3) if exs else None,
               "exactitud_min": min(exs) if exs else None, "exactitud_max": max(exs) if exs else None,
               "exactitud_clasificados_media": round(sum(exs_cls) / len(exs_cls), 3) if exs_cls else None,
               "lotes_truncados": sum(c["lotes_truncados"] for c in cs),
               "inestables": inestables}
        informe["prompts"][p] = res
        print(f"{p}: {len(cs)} corridas, exactitud media {res['exactitud_media']} "
              f"(min {res['exactitud_min']}, max {res['exactitud_max']}); solo clasificados: "
              f"{res['exactitud_clasificados_media']}; lotes truncados: {res['lotes_truncados']}; "
              f"inestables (cambian de categoría, sin contar truncados): {len(inestables)}")
        for d, v in inestables.items():
            print(f"    {d:<55} {v}  humano={verdad.get(d, '-')}")

    if len(mayor) >= 2 and verdad:
        print("\n== Entre prompts (categoría mayoritaria; empate = None) ==")
        ps = list(mayor)
        cambios = []
        for d in sorted(set().union(*mayor.values())):
            vals = {p: mayor[p].get(d) for p in ps}
            if len(set(vals.values())) > 1:
                h = verdad.get(d)
                cambios.append({"dominio": d, "humano": h, **vals})
                marca = " ".join(f"{p}={'✓' if vals[p] == h else '✗'}{vals[p]}" for p in ps)
                print(f"  {d:<50} humano={h:<11} {marca}")
        informe["cambios_entre_prompts"] = cambios
        if not cambios:
            print("  (ninguno)")

    config.DIR_EVALUACIONES.mkdir(parents=True, exist_ok=True)
    destino = config.DIR_EVALUACIONES / f"comparacion_{datetime.now():%Y%m%dT%H%M%S}.json"
    destino.write_text(json.dumps(informe, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"\nComparación guardada: {destino}")


if __name__ == "__main__":
    main()
