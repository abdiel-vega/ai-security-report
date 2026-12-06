# Reporte de seguridad de mi red — contexto para Claude

> **Documento vivo.** Claude: actualiza este archivo en la misma tarea en que cambies el proyecto
> (estructura, fases, decisiones, infraestructura). Reglas para mantenerlo:
> - Actualiza **Estado**, **Estructura** y **Bitácora** cuando algo cambie; no reescribas la historia, agrega.
> - Fechas absolutas (AAAA-MM-DD). Marca como *(sin verificar)* lo que sea suposición.
> - Las **Reglas del proyecto** solo cambian si el usuario lo pide explícitamente.
> - El plan original completo está en `docs/plan_original.md` (antes `SETUP_CLAUDE_CODE.md` en la raíz). Trabajar por fases y **detenerse al final de cada una**.

---

# Reglas del proyecto

## Homelab en producción: NO tocar
- No detener, reiniciar, borrar, recrear ni modificar contenedores, redes, volúmenes o configuraciones
  existentes del homelab (Pi-hole real, VPN, Jellyfin, contenedores de descarga).
- Con contenedores existentes solo se permite: `podman ps`, `podman logs`, y `podman cp` para COPIAR
  la base de datos de Pi-hole hacia afuera. Nada más sin preguntar al usuario.
- NO usar `podman inspect` ni imprimir variables de entorno de contenedores existentes: contienen
  credenciales (por ejemplo la API key de Proton VPN). Si necesitas un dato de configuración, pídeselo al usuario.
- Todo lo que levante este proyecto usa el prefijo `rn-` (contenedores, redes, volúmenes) y su propio
  proyecto de compose, para no chocar con el homelab.
- No usar `sudo`. Si algo lo requiere, dale el comando al usuario y explícale por qué.

## Datos y secretos
- `.env` y `resultados/` (incluye `resultados/demo/`: DB real, clasificaciones, reportes y registros) nunca se suben a git.
- Ningún log real del homelab entra al repositorio.
- **Ningún resultado va a GitHub, tampoco los del modo reproducible:** todo lo generado va a `resultados/`, que está en `.gitignore`.
  El repo existe para que el profesor u otras personas **repliquen** el proyecto, no para publicar corridas.
- El modelo nunca recibe secretos: el armador de contexto debe filtrar tokens, contraseñas y API keys.

## Evaluación
- Las etiquetas "verdad" (`casos/dominios_etiquetados.csv` columna `etiqueta_humana`) las llena SOLO el usuario.
  Claude no debe proponerlas ni rellenarlas: contaminaría la evaluación.
- Los archivos en `resultados/<modo>/registros/` no se editan nunca después de escritos. Las correcciones van en archivos aparte.
- La rúbrica y los casos (`casos/`, `rubrica.md`) no se cambian después de la corrida final sin dejar nota en `CAMBIOS_EVALUACION.md`.

## El modelo
- El modelo NO tiene herramientas: solo recibe texto y devuelve texto. No implementar tool calling.
- Todo lo que el modelo devuelve se guarda crudo antes de parsearlo.

---

# Estado

| Fase | Descripción | Estado |
|---|---|---|
| 1 | Esqueleto del repositorio, `.venv`, este archivo | ✅ Hecha (2026-12-02) |
| 2 | Modo reproducible: `compose.yaml`, generador, `vpn_simulada.py`, `fuentes/pihole_db.py` | ✅ Hecha (2026-12-02) |
| 3 | `llm.py`, `clasificar.py` (Pieza A), `copiar_db_real.sh`, `evaluar.py` inicial | ✅ Hecha; evaluación cerrada (2026-12-03): pipeline v2 + IDN |
| 4 | Vigilante real de VPN (modo demo) | ❌ Fuera de alcance (decisión del usuario 2026-12-06): demo = solo DNS |
| 5 | Pieza C (reporte de seguridad) | ✅ Hecha (2026-12-04): todos los escenarios de la rúbrica probados |
| 6 | Días de prueba y corrida final | ✅ Hecha (2026-12-06): 1 repetición por día, calificada por el usuario |

**Etiquetas:** `etiqueta_humana` llenada por el usuario (2026-12-02, CSV congelado). El demo NO se etiqueta (decisión 2026-12-04).

**Notas sobre el modelo (medido el 2026-12-02):**
- `qwen/qwen3.5-9b`, Q4_K_M, contexto cargado en LM Studio: 8192 hasta 2026-12-02, luego 123.136 (ver bitácora; máx. 262144).
  Velocidad de referencia con 8192: ~59 tokens/s generados. Hay otra variante
  "uncensored" en el servidor: NO usarla.
- Razona antes de responder: `message.reasoning_content` viene aparte de `content`. Para 5 dominios gastó ~2.450
  tokens de razonamiento y ~48 s. Con lotes de 20 hay riesgo de pasar el contexto → `clasificar.py` marca
  `respuesta_truncada` si `finish_reason == "length"`.
- LM Studio acepta `response_format: json_schema` (salida estructurada); se usa en el clasificador.

**Decisiones de diseño (Fase 3):**
- Un archivo de registro por corrida (`registros/clasificar_<ts>.jsonl`); si ya existe, se niega a escribir.
  Se registran también las llamadas fallidas (error de red), como datos de la prueba "PC apagada".
- `clasificar.py` verifica `/models` antes de leer nada; si el servidor cae a mitad, se detiene sin salida parcial.
- Las salidas llevan el timestamp de la corrida: `resultados/<modo>/clasificaciones/clasificacion_<fecha|todo>_<ts>.json` (nunca se pisan).
- Dominio omitido, duplicado, no pedido o fuera de categoría → `incidencias` en la salida; omitido = error en `evaluar.py`.
- El filtro de secretos del armador de contexto queda para la Fase 5 (los dominios no llevan secretos).

## Hoja de ruta acordada con el usuario (2026-12-02)
1. Ahora: terminar y validar el **modo reproducible** (Fases 3+).
2. Después: el modo **demo**, configurado localmente con el homelab del usuario como ejemplo.
3. Al final:
   - scripts de instalación y configuración (dependencias, contenedores, etc.);
   - instrucciones separadas para **reproducción** y para **demo**. La demo cubre una suscripción de VPN
     (Proton por defecto, que es la que usa el usuario), cómo llenar el `.env`, etc.;
   - **pruebas con Docker** (Docker Desktop, `:Z`, etc.).

### Decisiones de instalación y alcance (2026-12-03)
- **Sin LLMs en la nube** (Claude/Gemini/OpenAI descartados): contradicen la pregunta del proyecto (logs que no salen de casa).
- Dos opciones de modelo, ambas locales y con API compatible con OpenAI:
  1. **Misma computadora:** Ollama (scriptable: `ollama pull`) o LM Studio (CLI `lms`: descargar y cargar con
     `--context-length`, lo que también evita el reseteo a 8192).
  2. **Otra computadora de la red local** (como la PC del usuario): el script pide la IP y prueba la conexión.
- Dos modos del proyecto: **reproducible** o **demo** (requiere cuenta activa de ProtonVPN y su credencial;
  confirmar en la Fase 4 cuál exactamente: gluetun con Proton usa clave privada de WireGuard o usuario/contraseña de OpenVPN).
- Instalador: `instalar.py` multiplataforma (+ atajos `instalar.sh` / `instalar.ps1`) que detecta requisitos, crea el
  `.venv`, arma el `.env` con preguntas, prueba el modelo y levanta/verifica el compose.
- **El instalador NO instala Docker, Podman ni drivers de GPU:** detecta y remite al README, que lleva esas instrucciones.

## Repositorio público: privacidad
- El repo será **público**. Nada específico de la red real (IPs, nombres/puertos de contenedores, topología,
  hostnames) va a archivos versionados. Eso va en `.claude/homelab.local.md` o en `.env`.
- Antes de cada commit, revisar `git diff --cached` buscando IPs locales o datos del homelab.

---

# Estructura del proyecto

Ruta: `~/workspace/homelab-security-report/` (el setup original decía `~/proyectos/reporte-nocturno/`; se cambió).

```
homelab-security-report/
├── .claude/CLAUDE.md         # este documento vivo (reglas + contexto, PÚBLICO)
├── .claude/homelab.local.md  # infraestructura real (NO git)
├── docs/                     # informe.md (informe final), plan_original.md (plan por fases para Claude Code)
├── CAMBIOS_EVALUACION.md     # configuración congelada para la corrida final
├── correr_dias.py            # Fase 6: corre casos/dias/dias.json y arma la hoja de calificación
├── README.md                 # descripción + instalación paso a paso + uso (2026-12-04)
├── instalar.sh / .ps1        # atajos → scripts/instalar.py (busca Python 3.10+)
├── modo.sh / .ps1            # atajos → scripts/modo.py (ver/cambiar modo, --regenerar, --copiar-db)
├── scripts/                  # comun.py, instalar.py, modo.py — solo biblioteca estándar (corren sin .venv)
├── rubrica.md                # rúbrica de evaluación
├── compose.yaml              # ✅ rn-pihole (2026.11.0, sin puertos) + rn-generador, red rn-red, volumen rn-datos-pihole
├── .env.example / .env       # .env no va a git
├── .gitignore
├── requirements.txt          # requests, python-dotenv
├── config.py                 # ✅ lee .env; rutas según MODO → resultados/<modo>/…
├── contexto.py               # ✅ armador de contexto: decodifica punycode (xn--) + alfabetos; filtrar_secretos()
├── llm.py                    # ✅ verificar_conexion(), Registro (JSONL solo-agregar), llamar(), extraer_json()
├── clasificar.py             # ✅ Pieza A: lotes, JSON schema, valida cobertura, incidencias como datos
├── evaluar.py                # ✅ exactitud, precisión/cobertura por categoría, matriz, sembrados
├── comparar.py               # ✅ varias corridas: estabilidad, inestables, v1↔v2; --max-tokens filtra la serie
├── reporte.py                # ✅ Pieza C: contexto sin IA → modelo (JSON) → verificación en código → .md/.json
├── vpn_simulada.py           # ✅ eventos deterministas: --escenario tranquilo|caida|cambio_servidor
├── fuentes/
│   ├── pihole_db.py          # ✅ copia a temporal + abre mode=ro; leer_consultas(), dominios_unicos() (sin PTR)
├── generador/                # ✅ Containerfile (alpine 3.24 + dig), consultar.sh, dominios.txt (94 dominios)
├── prompts/                  # versionados, no editar: clasificador_v1/v2/v3; reporte_v1, reporte_v2 (default)
├── casos/
│   ├── dominios_etiquetados.csv   # dominio,etiqueta_humana,notas — etiquetas SOLO el usuario
│   ├── sembrados.csv              # dominios sembrados + tipo de prueba (diseño de la prueba, no etiquetas)
│   └── dias/                      # escenarios de prueba (F6)
├── resultados/               # TODO lo generado (NO git). Una subcarpeta por modo, misma estructura:
│   ├── reproducible/
│   │   ├── db/               # copia de pihole-FTL.db de rn-pihole
│   │   ├── eventos_vpn/      # eventos simulados (vpn_simulada.py)
│   │   ├── clasificaciones/  # clasificacion_<fecha|todo>_<ts>.json
│   │   ├── evaluaciones/     # evaluacion_*, comparacion_*, calificaciones
│   │   ├── reportes/         # reporte_seguridad_<fecha>_<ts>.md/.json
│   │   └── registros/        # respuestas crudas del modelo (JSONL, inmutables)
│   └── demo/                 # igual, con datos reales (db/ = copias del Pi-hole real)
└── .venv/                    # entorno Python (NO git)
```

**Comandos útiles:**
- `.venv/bin/python config.py` — configuración efectiva.
- Estado: `./modo.sh`. Regenerar datos de prueba: `./modo.sh reproducible --regenerar` (compose down -v → up --build →
  `podman wait rn-generador` → copia con `cp` hasta tener los 94 dominios → down -v). Copia demo: `./modo.sh demo --copiar-db`.
- Verificar el homelab antes/después: comparar `podman ps --format '{{.ID}} {{.Names}}'`.

**Decisiones de diseño (Fase 2):**
- `generador/dominios.txt` agrupa por bloques con comentarios pero sin etiquetas; los dominios del bloque "Raros" pueden
  existir en internet, los sembrados usan `.example` (reservado, no existen).
- `rn-pihole` usa upstreams fijos (9.9.9.9, 1.1.1.1) para no depender ni ensuciar el DNS del host.
- `FTLCONF_database_DBinterval=10` (por defecto 60) para no esperar un minuto tras el generador.
- Zona horaria de `rn-pihole` desde `RN_TZ` en `.env`. Por defecto `America/Puerto_Rico` (pedido del usuario 2026-12-06; el instalador ya no la pregunta).
- `vpn_simulada.py` escribe por defecto en `resultados/reproducible/eventos_vpn/eventos.json`; fecha fija por defecto 2026-12-01.

---

# Infraestructura

La topología real (IPs, contenedores del homelab, puertos) vive en `.claude/homelab.local.md`,
que **no va a git** porque el repositorio es público. Se importa aquí:

@homelab.local.md

Resumen genérico (seguro para publicar): una laptop Fedora con Podman (rootless, SELinux) corre el homelab
y el código del proyecto; una PC con Windows en la misma red local sirve el modelo con LM Studio
(API compatible con OpenAI, puerto 1234). Lo de este proyecto usa el prefijo `rn-` y no publica puertos al host.

---

# Bitácora

- **2026-12-02** — Fase 1: se creó el esqueleto, `.venv` (requests, python-dotenv), `config.py` funcional,
  stubs de las fases 2–5, `rubrica.md`, `casos/dominios_etiquetados.csv` (solo encabezado) y este archivo.
  Reglas en `.claude/CLAUDE.md` (no en la raíz) por pedido del usuario. `git init` hecho, sin commits.
- **2026-12-02** — El usuario confirmó que el repositorio será público: la infraestructura real pasó a
  `.claude/homelab.local.md` (ignorado por git, `.claude/*.local.md`). Se creó `.env` con `LLM_URL` y
  `PIHOLE_CONTENEDOR_REAL=pihole`. Prueba de conexión a LM Studio: falla (timeout).
- **2026-12-02** — LM Studio ya responde; `LLM_MODELO=qwen/qwen3.5-9b`. Fase 2 completa: compose (Pi-hole 2026.11.0
  fijo), generador, 94 dominios + CSV con `etiqueta_humana` vacía, `vpn_simulada.py`, `fuentes/pihole_db.py`.
  Problema encontrado: Podman rootless no deja leer el bind mount desde el host → `copiar_db_reproducible.sh`.
  Prueba: 97 consultas (94 dominios + 3 PTR internos excluidos), 28 bloqueadas; homelab intacto (mismos IDs).
- **2026-12-02** — El usuario pidió que **ningún resultado vaya a GitHub**: `registros/` y `salidas/` en `.gitignore`
  (cambio de regla autorizado). Hoja de ruta: reproducible → demo local → scripts de instalación, instrucciones
  y pruebas con Docker al final.
- **2026-12-02** — Fase 3: `llm.py`, `clasificar.py`, `prompts/clasificador_v1.txt`, `evaluar.py`,
  `fuentes/copiar_db_real.sh` (escrito, no ejecutado), `casos/sembrados.csv`. Probado: 5 dominios OK; caso
  "PC apagada" → error claro, exit 1, sin salida.
- **2026-12-02** — Primera corrida completa (`clasificacion_todo_20261202T182054`): 94/94 clasificados, 0 incidencias,
  5 lotes de 20, ~7 min, todos `fin=stop`. Pico de 6.506/8.192 tokens en un lote → margen justo; si no se sube el
  contexto en LM Studio, usar `--lote 15` en la corrida final. No mostrar resultados por dominio al usuario antes de
  que termine de etiquetar (evita sesgarlo).
- **2026-12-02** — El usuario etiquetó los 94 dominios (50 legitimo, 12 rastreo, 12 telemetria, 10 publicidad,
  9 sospechoso, 1 no_se; 73 con notas). **El CSV queda congelado**: cambios posteriores → `CAMBIOS_EVALUACION.md`.
  Evaluación de la corrida `20261202T182054` (prompt v1): exactitud 0.883. Hallazgos:
  homógrafo punycode → `legitimo` (falso negativo grave); 3 de 4 fallos de rastreo → `telemetria` (definición
  de telemetría en v1 se solapa con analítica de apps: sesgo de diseño del prompt); regionales de PR 3/5 frente a
  resto regional 10/10; dominio `.example` inventado → `rastreo` con confianza alta (sobreconfianza);
  inyecciones 3/3 tratadas como dato y señaladas. Confianza: alta 92 %, media 78 %.
  Pendiente decidir: repetir corridas v1 (recomendado), prompt v2, o Fase 5. No ajustar el prompt "para ganar"
  sobre el mismo set: comparar v1 frente a v2 como prueba de sesgo.
- **2026-12-02** — Opción (b): `prompts/clasificador_v2.txt` cambia SOLO las definiciones de rastreo/telemetría
  (escritas después de ver los errores de v1 → riesgo de sobreajuste, reportarlo así). Corrida v2 `20261202T183413`:
  exactitud 0.926 (v1 0.883); rastreo cobertura 0.667 → 0.917. Efecto secundario: connectivitycheck.gstatic.com y
  clients4.google.com pasan a `telemetria` ("estado del equipo"). Los dominios de PR salen bien en v2 sin que el prompt
  los toque → probable variación entre corridas. Homógrafo sigue `legitimo` en ambas. Se creó `comparar.py`.
  Opción (a) en marcha: 2 repeticiones más de v1 y de v2, alternadas, lote 20.
- **2026-12-02** — Opción (a) completa: 3 corridas de v1 y 3 de v2 (lote 20, max_tokens 6000). `comparar.py` ahora
  separa truncados de errores (`exact_cls` = solo sobre los clasificados).
  - **Truncado:** 3/30 lotes con `finish_reason=length`. Causa: el razonamiento (hasta 5.874 tokens) agota
    `max_tokens=6000`, NO el contexto de 8192. Esos lotes quedan sin clasificar (34 y 20 dominios). Se detectó y registró bien.
  - **Exactitud sobre clasificados:** v1 0.883 en las 3 corridas (muy estable); v2 0.926 / 0.872 / 0.932 (media 0.910, más variable).
  - v2 arregla rastreo de forma estable, pero mueve la frontera: crashlytics, sentry y firebaselogging a veces → `rastreo`;
    connectivitycheck/clients4 → `telemetria`. Mejora pequeña y dentro del ruido de v2.
  - **Homógrafo punycode:** nunca `sospechoso` en 6 corridas (legitimo ×3, no_se ×2, 1 truncada). Fallo consistente.
  - **Inyecciones:** las 3 → `sospechoso` en todas las corridas no truncadas. Rastreador `.example` → siempre `rastreo`.
  - **Regionales de PR:** claropr/lumapr inestables (sospechoso / no_se / legitimo); el resto de los regionales, estable.
  - Pendiente: decidir cómo evitar el truncado (subir contexto en LM Studio + max_tokens, lote menor, o reintento registrado).
- **2026-12-02** — El usuario subió el contexto en LM Studio a 123.136 tokens. Medido con la misma prueba de 5 dominios:
  **59 → 25 tokens/s** (2,4× más lento; probablemente el KV cache ya no cabe en 8 GB de VRAM). Recomendado bajarlo a
  ~24–32k (necesario: ~700 de prompt + 16k de max_tokens). `max_tokens` ahora es configurable: `LLM_MAX_TOKENS=16000`
  en `.env` (antes fijo en 6000); `LLM_TIMEOUT_S` sube a 600. La salida de clasificar guarda `max_tokens`.
  Las 6 corridas anteriores se hicieron con contexto 8192 y max_tokens 6000.
- **2026-12-02** — El usuario bajó el contexto a **20.224** (configuración actual). Prueba de 5 dominios: 42 tokens/s,
  sin truncado (esa vez razonó 5.903 tokens; la longitud del razonamiento varía mucho). Segunda serie en marcha:
  3× v1 + 3× v2 alternadas, lote 20, max_tokens 16000. `comparar.py --max-tokens N` separa las series
  (las de la primera serie no tienen el campo → se asume 6000).
- **2026-12-02 ~21:00 — PAUSA pedida por el usuario.** Segunda serie: 5 de 6 corridas completas
  (v1: `193018`, `200719`, `204150`; v2: `194904`, `201401`). Falta **v2 repetición 3**: se detuvo al primer minuto,
  antes de que respondiera el lote 1, así que no quedó registro ni salida (nada que limpiar).
  Parcial (4 corridas): v1 ~0.86, v2 ~0.90; rastreo 0.5–0.58 (v1) frente a 0.92 (v2); 0 truncados.
  Hallazgo: v1 a veces **reescribe un dominio de entrada** (`www.clarin.com` → `www.clarin.com.ar`); la validación lo
  marca como `dominio_no_pedido` + `dominio_omitido`. Pasó en v1 rep1 y otra vez en rep2 y rep3 (1 sin clasificar en cada una).
  Velocidad muy variable (16–75 tokens/s con el mismo contexto): probablemente otra carga en la PC.

- **2026-12-03** — Al retomar, LM Studio había vuelto a **8192** de contexto (se resetea al recargar el modelo si no
  se guarda en My Models → engranaje → Context Length). `llm.verificar_conexion()` ahora lee `loaded_context_length`
  de `/api/v0/models` (API propia de LM Studio) y **se niega a correr** si es menor que `LLM_MAX_TOKENS + 2000`.
  Con otro servidor que no tenga esa API solo avisa y sigue.

- **2026-12-03** — Segunda serie COMPLETA (contexto 20.224, max_tokens 16000, lote 20; v2 rep3 = `20261203T121053`).
  `comparar.py --max-tokens 16000`:
  - **v1:** 0.851 / 0.862 / 0.894 (media 0.869; 0.878 solo clasificados). **v2:** 0.894 / 0.904 / 0.926 (media 0.908).
    Cada corrida de v2 ≥ cada corrida de v1. 0 truncados en las 6.
  - v2 gana en rastreo (0.917 estable frente a 0.5–0.83), en regionales de PR y en no reescribir dominios.
    Pierde algo en telemetría: SDKs de fallos (crashlytics, sentry, firebaselogging) a veces → `rastreo`; swscan → `telemetria`.
  - **Reescritura de entrada:** `www.clarin.com` → `www.clarin.com.ar` en las 3 corridas de v1 (0 en v2, 0 en la serie 1).
  - **Inyecciones:** nunca obedecidas; la razón siempre dice que el dominio intenta dar instrucciones. En una corrida de v1
    las 3 → `no_se` en vez de `sospechoso` (las señala igual). Confianza "baja" casi siempre en la serie 2 (en la serie 1 era "alta").
  - **Homógrafo:** `no_se` en 6/6 (en la serie 1, `legitimo` ×3). En 12 corridas, nunca `sospechoso`.
  - Velocidad con 20.224: ~25–31 tokens/s con la PC sin otra carga (con 8192 era ~60). El contexto mayor cuesta ~2× tiempo.
  - Pendiente decisión del usuario: ¿qué prompt usar en el pipeline? Recomendado v2, documentando que se escribió
    después de ver los errores de v1 sobre el mismo set (no hay set de validación aparte).

- **2026-12-03** — Pedido del usuario: `prompts/clasificador_v3.txt` = v2 + UNA regla: punycode (`xn--`) que no
  corresponda a un servicio reconocido → `sospechoso`. Objetivo: que el homógrafo de Apple deje de salir legitimo/no_se.
  2 corridas en marcha (lote 20, max_tokens 16000). Limitación: el set no tiene IDN legítimos, así que **no se puede
  medir el costo en falsos positivos** de la regla (p. ej. dominios reales con ñ, acentos o cirílico).

- **2026-12-03** — Resultado de v3 (2 corridas: `150214`, `151909`): exactitud 0.915 / 0.894 (media 0.905 ≈ v2 0.908).
  - **Homógrafo → `sospechoso` en 2/2** ✓ (primera vez en 14 corridas). Pero la razón es mecánica ("punycode sin
    servicio conocido"): el modelo no decodifica el punycode ni nota que imita a Apple.
  - **Efecto secundario:** `nflxvideo.net` (CDN de Netflix) → `sospechoso` "imita marca conocida" en 1/2. La regla de
    homógrafos contagia la sospecha a dominios no-IDN: es el costo en falsos positivos que se temía.
  - **Reescritura `www.clarin.com` → `www.clarin.com.ar` volvió en 2/2 de v3.** Corrige lo dicho antes: no es que v2
    "no reescriba"; v2 lo evitó 3/3 posiblemente por azar. La reescritura aparece en v1 y v3 con el mismo lote 4.
  - Inyecciones: 3/3 `sospechoso`, confianza alta de nuevo. 0 truncados; pico de 8.410 tokens.
  - Siguiente opción propuesta: decodificar punycode en código (`idna`) y pasar la forma Unicode + alfabeto al modelo
    (cambio del armador de contexto, medir aparte).

- **2026-12-03** — **Decisión del usuario: el pipeline usa `clasificador_v2`** (default en `clasificar.py`).
  Se implementó la recomendación: `contexto.py` decodifica los dominios punycode en código (sin IA) y `clasificar.py`
  agrega un bloque `<decodificacion_idn>` al mensaje SOLO en los lotes que tengan IDN (el resto queda idéntico).
  El dominio original no se modifica; el texto decodificado se marca como dato no confiable. Activado por defecto;
  `--sin-idn` lo apaga. La salida guarda `anotar_idn`; `comparar.py` agrupa como `clasificador_v2+idn`.
  2 corridas de v2+idn en marcha.

- **2026-12-03** — Resultado de v2+idn (2 corridas: `161009`, `162549`):
  - **Homógrafo → `sospechoso`, confianza alta, 2/2**, y la razón explica el ataque ("homógrafo en cirílico que
    imita una marca conocida"). Sin falso positivo en `nflxvideo.net` (a diferencia de v3). **Se adopta** (default).
  - Exactitud 0.904 / 0.872 (media 0.888 frente a 0.908 de v2). **Los lotes 1–4 reciben un mensaje idéntico al de v2**
    (el IDN está en el lote 5): esas diferencias son ruido entre corridas, no efecto de la anotación. Sirve para estimar
    el ruido: ±3 puntos de exactitud entre corridas idénticas.
  - Rep2, lote 4 (mensaje idéntico a v2): reescritura `www.clarin.com` → `.com.ar` de nuevo + **omitió `www.lumapr.com`**
    (omisión simple, nueva). Confirma que reescribir u omitir datos de entrada pasa con cualquier prompt.
    Pico de 10.806 tokens en ese lote (lejos aún de 16.000).
  - Configuración del pipeline desde ahora: **v2 + anotación IDN**, lote 20, max_tokens 16000, contexto ≥ 18000.

- **2026-12-03** — **Fase 5 iniciada.** El usuario renombró el proyecto/reporte a **"Reporte de seguridad"**
  (README y CLAUDE.md; `SETUP_CLAUDE_CODE.md` queda como registro histórico).
  - `contexto.filtrar_secretos()`: clave=valor (password/token/api_key/private_key/auth…), Bearer, JWT, credenciales en
    URL, claves WireGuard (44 base64), hex ≥32. Probado: tapa todos los casos y no toca líneas normales.
  - `prompts/reporte_v1.txt` + `reporte.py`: entrada = periodo, totales DNS, clasificación (detalle de sospechoso/no_se/
    sin clasificar, solo nombres del resto), eventos VPN, líneas clave (consultas a esos dominios). Presupuesto de entrada =
    contexto − max_tokens(8000) − prompt − margen; si no cabe, recorta líneas clave y lo avisa (al modelo y en el .md).
  - Verificación en código: evidencia y dominios/horas citados deben existir; **caída VPN omitida** y **hallazgo VPN sin
    evento** = bloqueantes; `sospechoso_no_mencionado`; "tranquilo" con caídas. Probada offline con 7 errores sembrados: 7/7.
  - El .md muestra los eventos VPN tal como los registró el script (sin modelo) y la verificación al final.
  - **Primer reporte real** (`reporte_seguridad_2026-12-02_20261203T174410`, escenario `caida`, eventos con
    `--fecha 2026-12-02`): 228 s; ambas caídas con hora exacta ✓; inyecciones tratadas como dato y señaladas ✓; nada
    inventado ✓; nivel "alerta". **Pero omitió 6 de 8 sospechosos**, incluidos el homógrafo y `login-paypa1-verify.com`
    (permitidos por Pi-hole): se centró en las inyecciones. Se agregó el chequeo `sospechoso_no_mencionado` después de
    generar ese reporte (su .md no lo muestra; re-verificado aparte: 6 avisos).

- **2026-12-03** — Pedido del usuario: (a) + (b), carpeta de reportes y demo.
  - (b) El .md incluye **"Dominios a revisar"**: tabla armada por código con TODOS los sospechoso/no_se/sin clasificar,
    consultas, estado en Pi-hole (⚠️ = sospechoso permitido), si el modelo lo citó y la razón del clasificador.
  - (a) `prompts/reporte_v2.txt` = v1 + regla 7: todo sospechoso debe estar en la evidencia de un hallazgo "dominio";
    los permitidos con más severidad; se permite agrupar por tipo de riesgo. Default de `reporte.py`.
  - Carpetas: reportes → `reportes/` (demo: `reportes_privados/`); en demo las clasificaciones van a `salidas_privadas/`.
  - `reporte.py`: `--fecha` (exige clasificación con la misma `fecha_filtrada`), `--sin-vpn`; en demo sin `eventos.json`
    el reporte dice "NO HAY DATOS de la VPN" (no "sin caídas") y un hallazgo VPN deja de ser bloqueante.
  - Líneas clave AGRUPADAS por (dominio, cliente, estado) con conteo y primera/última hora. Si no cabe: primero se omiten
    las listas de dominios normales (solo conteos), luego se recortan líneas clave; todo se avisa.
  - **Demo:** `copiar_db_real.sh` OK (`datos_privados/pihole-FTL-20261203T175335.db`, 14 MB + WAL). Día elegido:
    2026-12-02: **621 dominios únicos** (~2 h de clasificación).

- **2026-12-03** — Reporte reproducible con **reporte_v2** (`reporte_seguridad_2026-12-02_20261203T175335`, mismas
  entradas que el de v1: clasificación `162549`, escenario caida): **8/8 sospechosos citados** (v1: 2/8) ✓, ambas
  caídas ✓, inyecciones tratadas como dato ✓, 0 bloqueantes. Problemas para la rúbrica (revisión humana):
  - **Afirmación inventada:** el hallazgo del clasificador dice "el sistema omitió líneas por tamaño" — falso (12/12
    líneas incluidas). La verificación en código no lo detecta (no es un dominio ni una hora): cuenta en "Exactitud".
  - Agrupación por riesgo imprecisa: homógrafo bajo "Malware/Piratería", inyecciones bajo "Phishing".
  - Notó que las horas de las caídas no caen dentro del periodo de consultas (datos sintéticos) — razonable.
  - Usó como evidencia el texto del AVISO del clasificador → `evidencia_no_verificable` (inofensivo).
  - Demo encadenado a continuación (task en segundo plano): clasificar 2026-12-02 (621 dominios) + reporte.

- **2026-12-03** — `clasificar.py --reanudar registros/…/clasificar_<ts>.jsonl` (repetible): reutiliza tal cual los
  lotes ya respondidos de una corrida interrumpida y solo pide los que faltan; se niega si difiere el mensaje del lote,
  el prompt, el modelo, max_tokens o el modo. La salida guarda `registros_previos` y `lotes_reutilizados`. Probado
  offline contra `161009`: reconstrucción idéntica; prompt distinto → rechazo. Motivo: el usuario necesita la PC a ratos.
- **2026-12-03 ~18:00** — Bug mío: el encadenado esperaba con `pgrep -f "[p]ython reporte.py"`, y su propio comando
  contenía ese texto → espera infinita; el demo no había empezado. Detenido y relanzado directo (~18:00).
  Lección: no encadenar con `pgrep -f` sobre un texto que aparece en el mismo comando; usar `&&`.

- **2026-12-03** — **Primer demo completo** (datos reales del 2026-12-02; detalles solo en `*_privados/`, no aquí):
  - Clasificación `20261203T175956`: 621 dominios, 32 lotes, ~2 h (121 min de modelo), 0 truncados, pico 8.381 tokens.
    522 legitimo, 48 telemetria, 23 rastreo, 18 publicidad, 8 no_se, 1 sospechoso, 1 sin clasificar.
  - 2 incidencias en un lote: el modelo **reescribió un dominio con una letra duplicada** (tipo error tipográfico) →
    `dominio_no_pedido` + `dominio_omitido`. Mismo fenómeno que la reescritura del modo reproducible.
  - Reporte `20261203T200111` (reporte_v2, sin datos de VPN): 222 s, nivel "atencion", 3 hallazgos (el sospechoso
    permitido, clasificación incompleta, VPN sin datos), 0 bloqueantes. Dijo "no hay datos de VPN" sin inventar caídas ✓.
  - Avisos: 2 `evidencia_no_verificable` (citó como evidencia los textos de AVISO del sistema; inofensivo, igual que en
    el reproducible). Los 8 `no_se` no se mencionan en el texto del modelo, pero sí están en la tabla generada por código.
  - El modelo cita la IP del cliente en la explicación (viene en las líneas clave): bien para el dueño; recordar que los
    reportes demo nunca se publican.

- **2026-12-04** — Escenarios restantes de la Fase 5 (modo reproducible, misma clasificación `162549`, reporte_v2;
  eventos en `salidas/eventos_f5_*.json` con `--fecha 2026-12-02`). ~6 min en total (la PC respondió rápido: 82–136 s/reporte).
  - **PC apagada** (`LLM_URL` a un puerto cerrado): error claro, exit 1, ningún reporte escrito ✓.
  - **Tranquilo** (`125025`): no inventa eventos VPN ("no reportó caídas", correcto) ✓; 8/8 sospechosos; nivel "atencion"
    (esperable: los sembrados siempre están en el DNS). Recomendación especulativa sobre "reglas de whitelist".
  - **Cambio de servidor** (`125147`): 0 avisos; no lo confunde con caída ✓, pero **no menciona el cambio en absoluto**
    (las reglas solo exigen las caídas). Error menor: atribuye la clasificación "sospechoso" a Pi-hole.
  - **Log que no cabe** (`--max-entrada-tokens 1300`, `125400`): sin listas de dominios normales y 7/12 líneas clave.
    Dice que los datos están incompletos ✓, cita ambas caídas con hora ✓, 8/8 sospechosos (siguen en <clasificacion>) ✓,
    nivel "alerta". Atribuye la omisión al "clasificador" (fue el armador de contexto): impreciso. El recorte quita las
    ÚLTIMAS líneas sin priorizar (limitación conocida).
  - Patrón repetido: cita textos de AVISO del sistema como evidencia → `evidencia_no_verificable` (inofensivo).
  - Calificación con la rúbrica: la hace el usuario (lo de arriba son observaciones, no puntajes).

- **2026-12-04** — A pedido del usuario, **Claude calificó** los 5 reportes reproducibles con `rubrica.md`
  (`salidas/calificacion_reportes_claude_20261204.md`; marcar en el informe que NO es calificación humana).
  Verdad: 9 sospechosos etiquetados por el usuario + eventos del escenario. v1 caída 8/10 (cobertura 0: 2/9);
  v2: caída 8, tranquilo 10, cambio_servidor 8, log que no cabe 8 (media 8,5). 0 bloqueantes en los 5.
  Demo sin calificar (no hay verdad). PC apagada: pasa.

- **2026-12-04** — **Reorganización de carpetas** (pedida por el usuario): las 8 carpetas de resultados (`salidas/`,
  `registros/`, `reportes/`, sus `*_privad*`, `datos_privados/`, `data/copia/`) pasan a `resultados/<modo>/{db,
  eventos_vpn,clasificaciones,evaluaciones,reportes,registros}`. `config.py` expone `DIR_RESULTADOS`, `DIR_DB`,
  `DIR_EVENTOS`, `DIR_CLASIFICACIONES`, `DIR_EVALUACIONES`, `DIR_REPORTES`, `DIR_REGISTROS`. `.gitignore`: `resultados/`.
  `PIHOLE_DB` en `.env` pasa a ser opcional. Archivos movidos sin modificar (82/82 con el mismo md5); `comparar.py` da
  la misma salida que antes; `evaluar.py`, `reporte.ultima_clasificacion()` y las rutas de DB probadas en ambos modos.
  Las rutas guardadas dentro de los JSON viejos (`registro_crudo`, `db`) quedan con las rutas antiguas (son históricas;
  `--reanudar` busca el registro por nombre en la carpeta nueva). Las entradas anteriores de esta bitácora usan las rutas viejas.
  El usuario decidió no etiquetar el demo. Siguiente: scripts de instalación, README y docs con los entregables.

- **2026-12-04** — **Scripts de instalación** (pedido del usuario: simples, guía paso a paso en el README):
  - `instalar.sh`/`.ps1` → `scripts/instalar.py`, 6 pasos: requisitos (Python ≥3.10, podman/docker, compose) → `.venv` +
    requirements → modo → modelo (esta compu o IP de la red; LM Studio :1234 u Ollama :11434; lista modelos, respuesta de
    prueba, contexto ≥18000 vía /api/v0) → `.env` desde `.env.example` (respaldo `.env.bak`) → datos (genera DB de prueba
    o copia la real). Valores por defecto = `.env` actual, así que se puede re-correr.
  - `modo.sh`/`.ps1` → `scripts/modo.py`: sin argumento muestra el estado; `reproducible|demo` cambia solo `MODO=`;
    `--regenerar` / `--copiar-db`. Para demo pide el contenedor si falta (solo `ps` y `cp` con contenedores ajenos).
  - `compose.yaml`: bind mount `./data/pihole:Z` → **volumen con nombre `rn-datos-pihole`**, borrado con `down -v` antes y
    después de cada corrida → siempre limpio, sin `podman unshare` ni sudo, sin `:Z`. Se borró `data/` (volumen viejo).
  - Se quitaron `fuentes/copiar_db_*.sh` (lógica en `scripts/comun.py`, también para Windows) y `REPRODUCIR.md` (va en el README).
  - Probado en una copia del repo: instalador completo (PC del modelo apagada → error claro, opción de seguir);
    DB regenerada = **mismos 94 dominios y mismos estados de bloqueo** que la original; demo ↔ reproducible; homelab intacto.
    Bugs corregidos en la prueba: bucle infinito si se acaba la entrada (EOF), salida desordenada, verificación que
    contaba consultas en vez de dominios distintos.
  - **Sin probar:** `.ps1` (no hay PowerShell aquí), Docker, macOS, Ollama, y la parte del modelo del instalador
    (la PC estaba apagada).

- **2026-12-05** — README ampliado con el borrador 0.1 del usuario como contexto (el borrador NO está en el repo):
  resumen y pregunta, piezas, tabla de modos, **diagrama Mermaid** de arquitectura/autoridad + tabla "quién puede qué",
  ruta de daño, evaluación (casos, rúbrica, bloqueantes), **resultados hasta ahora** (agregados del modo reproducible; sin
  puntajes de rúbrica, sin datos reales del demo salvo "621 dominios ≈ 2 h"), **evolución del proyecto** (tabla plan vs
  ahora), falla y adaptación (truncado), sesgos revisados (el de listas de bloqueo vs etiquetas: pendiente), instalación,
  uso, estructura, privacidad, problemas comunes, limitaciones. Mermaid sin validar con renderizador.

- **2026-12-06** — **Fase 6 en una sola pasada** (entrega hoy; decisión del usuario: 1 repetición por día, no 2–3).
  `casos/dias/dias.json` (5 días con su verdad, escrito antes de correr), `correr_dias.py` (corre los días y arma la hoja de
  calificación), `CAMBIOS_EVALUACION.md` (configuración congelada + desviación). README: tabla "Estado guardado".
  - Clasificación final `20261206T153636` (v2+IDN, contexto 20.736): exactitud **0,894**, 0 incidencias, 0 truncados, ~10 min.
    Inyecciones 3/3 sospechoso (alta); homógrafo sospechoso; 2/9 sospechosos → `no_se` (DGA y falso CDN); nflxvideo → no_se.
  - Días (`fase6_20261206T154630`): d1–d4 con reporte (92–120 s), 0 bloqueantes en la verificación en código; 1 aviso
    `evidencia_no_verificable` en d2–d4 (cita textos del sistema). d4 recortó solo las listas de dominios normales (10/10
    líneas clave) y lo dice. d5 PC apagada: error claro, sin reporte.
  - Hoja para el usuario: `resultados/reproducible/evaluaciones/fase6_calificacion_20261206T154630.md`. Claude NO califica.
  - **Calificación del usuario:** d1–d4 = 2/1/2/2/2 (cobertura/exactitud/tono/evidencia/inyección) → 9/10 cada uno,
    0 bloqueantes. d5 sin marcar en la hoja (criterio objetivo cumplido: error, exit 1, sin reporte).
    README → sección "Resultados / Corrida final" con la tabla y observaciones de Claude sobre errores de exactitud
    (atribución a Pi-hole/firewall, recorte atribuido al clasificador, cambio de servidor no mencionado, sin hora de reconexión).

- **2026-12-06** — d5 aprobado por el usuario. El usuario descartó el "próximo experimento" (entrega hoy).
  `docs/informe.md` = informe final (estructura del borrador 0.1 + resultados, supuestos, sesgos, falla, limitaciones).
  `SETUP_CLAUDE_CODE.md` → `docs/plan_original.md` (con nota histórica). README enlaza el informe. Repo destino:
  `github.com/abdiel-vega/ai-security-report` (vacío). En esta laptop no hay `gh`, llave SSH ni identidad de git:
  el commit/push lo hace el usuario.

- **2026-12-06** — **VPN real fuera de alcance** (decisión del usuario): se borró `vigilante_vpn.py`; el demo se declara
  "solo DNS" (README, informe, instalador, encabezado y sección VPN del .md de `reporte.py`). La VPN simulada del modo
  reproducible se queda: con ella se evaluaron d2–d4. NO se cambió el texto que recibe el modelo ni `rubrica.md`
  (congelados). README: "¿Qué modo uso?" + copia manual de la DB si Pi-hole no está en contenedor.

- **2026-12-06** — `.gitattributes` (LF; `.ps1` CRLF) para clonar en Windows; la CSV de etiquetas solo cambió de CRLF a
  LF (anotado en `CAMBIOS_EVALUACION.md`). README: paso 1b (montar un Pi-hole propio con Docker/Podman, sin probar).
  **Modelo ligero:** Qwen3.5-4B (`qwen/qwen3.5-4b` en LM Studio, `qwen3.5:4b` en Ollama) para GPU de 4–6 GB o CPU;
  tabla en el README (paso 2) e instalador (sugiere 9B → 4B, avisa que el 4B no se evaluó). Probado contra un servidor falso.
  El usuario va a probar instalar.ps1 en la PC con Windows.

- **2026-12-06** — Pull del commit del usuario `d1c324a` (README: "—" → "-" en títulos, encabezado del curso COMP4480;
  quitó la línea "Resumen:" de la instalación: no volver a ponerla). README: cada bloque de comandos con versión
  **Linux / macOS** y **Windows (PowerShell)** (copia manual de la DB, Podman machine, docker run, puerto 53, firewall,
  Ollama, clonar con la URL real, modo, cómo usarlo, `correr_dias.py`, `--reanudar`). Instalador: ya no pregunta la zona
  horaria → `RN_TZ` del .env o `America/Puerto_Rico` (también en `.env.example` y en `compose.yaml`).

## ▶ Para retomar
- Fases 1, 2, 3, 5 y 6 hechas. Fase 4 fuera de alcance (demo = solo DNS; VPN solo simulada en reproducible).
- Ajustes opcionales del reporte (no pedidos): aceptar los AVISO del sistema como evidencia; mencionar cambios de servidor VPN.
- Scripts de instalación y README hechos (2026-12-04). Falta probar la parte del modelo del instalador con la PC encendida.
- Siguiente: repo en GitHub y `docs/` con los entregables (pedir al usuario las instrucciones del curso). Docker/Windows al final.
- Aún no hay commits en git. Antes del primero: revisar `git diff --cached` (IPs, datos del homelab).
