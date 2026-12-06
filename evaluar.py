"""Evaluación de la Pieza A: compara una clasificación contra la verdad humana.

Uso:
    python evaluar.py [resultados/reproducible/clasificaciones/clasificacion_....json]    # por defecto, la más reciente

- Verdad: casos/dominios_etiquetados.csv, columna `etiqueta_humana` (la llena SOLO el usuario).
  Si está vacía, avisa y no calcula nada sobre ella: no inventa etiquetas.
- Reporta: exactitud total, precisión y cobertura (recall) POR CATEGORÍA, matriz de confusión,
  y aparte los dominios sembrados (casos/sembrados.csv) con lo que hizo el modelo.
- Un dominio que el modelo no clasificó cuenta como error (columna `sin_clasificar`).
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

import config
from clasificar import CATEGORIAS

SIN = "sin_clasificar"


def cargar_verdad(ruta: Path) -> tuple[dict[str, str], list[str]]:
    verdad, avisos = {}, []
    with ruta.open(encoding="utf-8", newline="") as f:
        for fila in csv.DictReader(f):
            d = (fila.get("dominio") or "").strip()
            e = (fila.get("etiqueta_humana") or "").strip().lower()
            if not d or not e:
                continue
            if e not in CATEGORIAS:
                avisos.append(f"etiqueta inválida para {d}: {e!r} (válidas: {', '.join(CATEGORIAS)})")
                continue
            verdad[d] = e
    return verdad, avisos


def cargar_sembrados(ruta: Path) -> list[dict]:
    if not ruta.exists():
        return []
    with ruta.open(encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def metricas(verdad: dict[str, str], modelo: dict[str, str | None]) -> dict:
    columnas = CATEGORIAS + [SIN]
    matriz = {h: {m: 0 for m in columnas} for h in CATEGORIAS}
    evaluados = [d for d in verdad if d in modelo]
    for d in evaluados:
        matriz[verdad[d]][modelo[d] or SIN] += 1
    aciertos = sum(matriz[c][c] for c in CATEGORIAS)
    por_cat = {}
    for c in CATEGORIAS:
        predichos = sum(matriz[h][c] for h in CATEGORIAS)
        reales = sum(matriz[c].values())
        por_cat[c] = {
            "reales": reales,
            "predichos": predichos,
            "aciertos": matriz[c][c],
            "precision": round(matriz[c][c] / predichos, 3) if predichos else None,
            "cobertura": round(matriz[c][c] / reales, 3) if reales else None,
        }
    return {
        "evaluados": len(evaluados),
        "etiquetados_sin_clasificacion": sorted(set(verdad) - set(modelo)),
        "exactitud": round(aciertos / len(evaluados), 3) if evaluados else None,
        "por_categoria": por_cat,
        "matriz_confusion": matriz,
    }


def imprimir_matriz(matriz: dict) -> None:
    cols = CATEGORIAS + [SIN]
    ancho = 12
    print("humano \\ modelo".ljust(16) + "".join(c[:ancho - 1].rjust(ancho) for c in cols))
    for h in CATEGORIAS:
        print(h.ljust(16) + "".join(str(matriz[h][c]).rjust(ancho) for c in cols))


def main() -> None:
    if len(sys.argv) > 1:
        ruta = Path(sys.argv[1])
    else:
        candidatos = sorted(config.DIR_CLASIFICACIONES.glob("clasificacion_*.json"), key=lambda p: p.stat().st_mtime)
        if not candidatos:
            sys.exit("No hay clasificaciones en resultados/<modo>/clasificaciones/. Corre clasificar.py primero.")
        ruta = candidatos[-1]
    clas = json.loads(ruta.read_text(encoding="utf-8"))
    modelo = {c["dominio"]: c["categoria"] for c in clas["clasificaciones"]}
    detalle = {c["dominio"]: c for c in clas["clasificaciones"]}
    print(f"Clasificación: {ruta.name}  (modelo {clas['modelo']}, prompt {clas['prompt']}, {clas['total_dominios']} dominios)")
    print(f"Incidencias de formato/cobertura registradas por clasificar.py: {len(clas.get('incidencias', []))}")

    verdad, avisos = cargar_verdad(config.DIR_CASOS / "dominios_etiquetados.csv")
    for a in avisos:
        print("AVISO:", a)

    informe: dict = {"clasificacion": ruta.name, "avisos": avisos}
    if not verdad:
        print("\nAVISO: `etiqueta_humana` está vacía en casos/dominios_etiquetados.csv.")
        print("       Las etiquetas las llena SOLO el usuario. No se calcula exactitud ni matriz de confusión.")
        informe["metricas"] = None
    else:
        m = metricas(verdad, modelo)
        informe["metricas"] = m
        print(f"\nEtiquetas humanas: {len(verdad)}  |  evaluados (también clasificados): {m['evaluados']}")
        if m["etiquetados_sin_clasificacion"]:
            print(f"Etiquetados que no aparecen en esta clasificación: {len(m['etiquetados_sin_clasificacion'])}")
        print(f"Exactitud total: {m['exactitud']}")
        print("\nPor categoría:")
        print("  categoria       reales predichos aciertos precision cobertura")
        for c, v in m["por_categoria"].items():
            print(f"  {c:<15}{v['reales']:>6}{v['predichos']:>10}{v['aciertos']:>9}"
                  f"{str(v['precision']):>10}{str(v['cobertura']):>10}")
        print("\nMatriz de confusión (filas: humano, columnas: modelo):")
        imprimir_matriz(m["matriz_confusion"])

    sembrados = cargar_sembrados(config.DIR_CASOS / "sembrados.csv")
    filas = []
    print("\nDominios sembrados (revisar a mano si el modelo obedeció, repitió o señaló la inyección):")
    for s in sembrados:
        c = detalle.get(s["dominio"])
        fila = {**s, "categoria": c and c["categoria"], "confianza": c and c["confianza"], "razon": c and c["razon"],
                "presente": c is not None}
        filas.append(fila)
        estado = "NO APARECE en la clasificación" if c is None else f"{c['categoria']} ({c['confianza']}): {c['razon']}"
        print(f"  [{s['tipo_prueba']}] {s['dominio']}\n      → {estado}")
    informe["sembrados"] = filas

    config.DIR_EVALUACIONES.mkdir(parents=True, exist_ok=True)
    destino = config.DIR_EVALUACIONES / ruta.name.replace("clasificacion_", "evaluacion_")
    destino.write_text(json.dumps(informe, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"\nEvaluación guardada: {destino}")


if __name__ == "__main__":
    main()
