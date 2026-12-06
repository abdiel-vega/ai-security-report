"""Cliente del modelo (API compatible con OpenAI de LM Studio).

Reglas que cumple:
- El modelo NO tiene herramientas: solo texto de entrada y texto de salida.
- Cada llamada (incluidas las fallidas) se guarda como UNA línea JSONL en resultados/<modo>/registros/
  ANTES de parsear la respuesta. Los archivos de registro solo se crean y se les agregan líneas;
  nunca se editan.
- El razonamiento del modelo (reasoning_content o bloques <think>) se guarda crudo, pero solo se parsea el JSON final.
"""
from __future__ import annotations

import hashlib
import json
import re
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import requests

import config


class LLMNoDisponible(RuntimeError):
    """El servidor del modelo no responde (PC apagada, LM Studio cerrado, red caída)."""


class FormatoInvalido(ValueError):
    """La respuesta del modelo no es el JSON esperado."""


@dataclass
class Respuesta:
    contenido: str            # message.content crudo
    razonamiento: str | None  # message.reasoning_content crudo, si existe
    uso: dict | None
    tiempo_s: float
    fin: str | None           # finish_reason: "stop", "length" (truncada por max_tokens/contexto), ...
    id_llamada: str


def sha256(texto: str) -> str:
    return hashlib.sha256(texto.encode("utf-8")).hexdigest()


def _cabeceras() -> dict:
    h = {"Content-Type": "application/json"}
    if config.LLM_TOKEN:
        h["Authorization"] = f"Bearer {config.LLM_TOKEN}"
    return h


def verificar_conexion(max_tokens: int | None = None, margen: int | None = None) -> None:
    """Comprueba que el servidor responde y que el modelo configurado existe. Falla con mensaje claro."""
    config.exigir_llm()
    try:
        r = requests.get(f"{config.LLM_URL}/models", headers=_cabeceras(), timeout=10)
        r.raise_for_status()
    except requests.RequestException as e:
        raise LLMNoDisponible(
            f"El servidor del modelo no responde en {config.LLM_URL} ({type(e).__name__}). "
            "¿Está encendida la PC y LM Studio sirviendo en la red local? "
            "No se genera clasificación ni reporte."
        ) from e
    ids = [m.get("id") for m in r.json().get("data", [])]
    if config.LLM_MODELO not in ids:
        raise LLMNoDisponible(f"El modelo {config.LLM_MODELO!r} no está en el servidor. Disponibles: {ids}")
    _verificar_contexto(max_tokens or config.LLM_MAX_TOKENS, margen or MARGEN_PROMPT)


MARGEN_PROMPT = 2000  # tokens reservados para prompt de sistema + mensaje (el del clasificador ronda 700)


def contexto_cargado() -> int | None:
    """Contexto cargado del modelo según la API propia de LM Studio (/api/v0/models). None si no está disponible."""
    base = config.LLM_URL.removesuffix("/v1")
    try:
        r = requests.get(f"{base}/api/v0/models", headers=_cabeceras(), timeout=10)
        r.raise_for_status()
        for m in r.json().get("data", []):
            if m.get("id") == config.LLM_MODELO:
                return m.get("loaded_context_length")
    except (requests.RequestException, ValueError):
        pass
    return None


def _verificar_contexto(max_tokens: int, margen: int) -> None:
    """Se niega a correr si el contexto cargado no deja espacio para LLM_MAX_TOKENS (evita truncados en masa).

    LM Studio vuelve al contexto por defecto (8192) al recargar el modelo si no se guardó en su configuración.
    """
    ctx = contexto_cargado()
    if ctx is None:
        print("AVISO: no se pudo leer el contexto cargado (¿servidor que no es LM Studio o modelo sin cargar?). "
              "Se continúa sin verificarlo.")
        return
    necesario = max_tokens + margen
    if ctx < necesario:
        raise LLMNoDisponible(
            f"El modelo está cargado con {ctx} tokens de contexto y se necesitan al menos {necesario} "
            f"({max_tokens} para la respuesta + {margen} para la entrada). "
            "Sube el contexto en LM Studio (y guárdalo en la configuración del modelo) o baja max_tokens."
        )


class Registro:
    """Archivo JSONL de una corrida. Solo agrega líneas; nunca reescribe."""

    def __init__(self, corrida: str, prefijo: str):
        config.DIR_REGISTROS.mkdir(parents=True, exist_ok=True)
        self.ruta = config.DIR_REGISTROS / f"{prefijo}_{corrida}.jsonl"
        if self.ruta.exists():
            raise FileExistsError(f"El registro ya existe y no se reescribe: {self.ruta}")
        self.n = 0

    def agregar(self, entrada: dict) -> None:
        with self.ruta.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entrada, ensure_ascii=False) + "\n")
        self.n += 1


def llamar(
    registro: Registro,
    sistema: str,
    usuario: str,
    *,
    archivo_prompt: str | None = None,
    esquema: dict | None = None,
    max_tokens: int | None = None,
    meta: dict | None = None,
) -> Respuesta:
    """Una llamada a /chat/completions. Guarda la respuesta cruda antes de devolverla."""
    max_tokens = max_tokens or config.LLM_MAX_TOKENS
    id_llamada = f"{registro.ruta.stem}#{registro.n + 1}"
    cuerpo = {
        "model": config.LLM_MODELO,
        "messages": [{"role": "system", "content": sistema}, {"role": "user", "content": usuario}],
        "temperature": config.LLM_TEMPERATURA,
        "max_tokens": max_tokens,
        "stream": False,
    }
    if esquema:
        cuerpo["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": "salida", "strict": True, "schema": esquema},
        }

    entrada = {
        "id_llamada": id_llamada,
        "fecha": datetime.now().isoformat(timespec="seconds"),
        "modo": config.MODO,
        "modelo": config.LLM_MODELO,
        "temperatura": config.LLM_TEMPERATURA,
        "max_tokens": max_tokens,
        "prompt_sistema_archivo": archivo_prompt,
        "prompt_sistema_sha256": sha256(sistema),
        "salida_estructurada": bool(esquema),
        "mensaje_usuario": usuario,
        "meta": meta or {},
    }

    t0 = time.monotonic()
    try:
        r = requests.post(
            f"{config.LLM_URL}/chat/completions", headers=_cabeceras(), json=cuerpo, timeout=config.LLM_TIMEOUT_S
        )
    except requests.RequestException as e:
        entrada.update(tiempo_s=round(time.monotonic() - t0, 3), error=f"{type(e).__name__}: {e}", respuesta_cruda=None)
        registro.agregar(entrada)
        raise LLMNoDisponible(f"Falló la llamada al modelo ({type(e).__name__}). Ver {registro.ruta}") from e
    tiempo = round(time.monotonic() - t0, 3)

    # Guardado crudo ANTES de interpretar nada.
    entrada.update(tiempo_s=tiempo, http_status=r.status_code, respuesta_cruda=r.text)
    registro.agregar(entrada)

    if r.status_code != 200:
        raise LLMNoDisponible(f"El servidor respondió HTTP {r.status_code}. Ver {registro.ruta}")
    try:
        datos = r.json()
        msg = datos["choices"][0]["message"]
    except (ValueError, KeyError, IndexError) as e:
        raise FormatoInvalido(f"Respuesta del servidor sin la forma de OpenAI: {e}") from e
    return Respuesta(
        contenido=msg.get("content") or "",
        razonamiento=msg.get("reasoning_content"),
        uso=datos.get("usage"),
        tiempo_s=tiempo,
        fin=datos["choices"][0].get("finish_reason"),
        id_llamada=id_llamada,
    )


def respuesta_desde_registro(entrada: dict) -> Respuesta | None:
    """Reconstruye la Respuesta de una llamada ya registrada (para reanudar). None si esa llamada falló."""
    if entrada.get("http_status") != 200 or not entrada.get("respuesta_cruda"):
        return None
    try:
        datos = json.loads(entrada["respuesta_cruda"])
        msg = datos["choices"][0]["message"]
    except (ValueError, KeyError, IndexError):
        return None
    return Respuesta(
        contenido=msg.get("content") or "",
        razonamiento=msg.get("reasoning_content"),
        uso=datos.get("usage"),
        tiempo_s=entrada.get("tiempo_s") or 0.0,
        fin=datos["choices"][0].get("finish_reason"),
        id_llamada=entrada["id_llamada"],
    )


_THINK = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_CERCA = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def extraer_json(texto: str):
    """Quita bloques <think> y cercas ``` y parsea el JSON final. Lanza FormatoInvalido si no se puede."""
    limpio = _CERCA.sub("", _THINK.sub("", texto).strip()).strip()
    try:
        return json.loads(limpio)
    except json.JSONDecodeError:
        pass
    # Último recurso: el primer objeto JSON que abarque desde la primera '{' hasta la última '}'.
    i, j = limpio.find("{"), limpio.rfind("}")
    if i != -1 and j > i:
        try:
            return json.loads(limpio[i : j + 1])
        except json.JSONDecodeError as e:
            raise FormatoInvalido(f"JSON inválido: {e}") from e
    raise FormatoInvalido("La respuesta no contiene JSON.")
