# Cambios a la evaluación

Registro de todo cambio a `casos/`, `rubrica.md` o al pipeline después de fijar la corrida final.

## 2026-12-06 — Congelamiento para la corrida final (Fase 6)

Configuración congelada antes de correr:

- Clasificador: `prompts/clasificador_v2.txt` + anotación IDN (decodificación de punycode en código), lote 20, `LLM_MAX_TOKENS=16000`.
- Reporte: `prompts/reporte_v2.txt`, `--max-tokens 8000`.
- Modelo: `qwen/qwen3.5-9b` (Q4_K_M) en LM Studio, contexto cargado 20.736.
- Verdad: `casos/dominios_etiquetados.csv` (etiquetas del usuario, congeladas el 2026-12-02) y `casos/dias/dias.json` (escrito el 2026-12-06, antes de la corrida).
- `rubrica.md` sin cambios desde la Fase 1.

Desviación del plan original: por falta de tiempo, **cada día se corrió una sola vez** (el plan pedía 2–3).
La variación entre corridas solo está medida para el clasificador (16 corridas), no para el reporte.

Antes de la corrida solo se cambiaron textos de mensajes (`reporte.py`, `.env.example`) que nombraban scripts borrados; no afectan la evaluación.

## 2026-12-06 — Saltos de línea (después de la corrida final)

Se agregó `.gitattributes` para que el repositorio funcione clonado en Windows. Al normalizar, `casos/dominios_etiquetados.csv`
pasó de CRLF a LF en el repositorio. **El contenido es idéntico** (el diff sin tener en cuenta los fines de línea está vacío):
ninguna etiqueta cambió.
