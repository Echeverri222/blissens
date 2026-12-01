"""Modelo de mentira para medir la latencia del asistente en local (`ASISTENTE_PROVEEDOR=falso`). No usa red ni clave.

    ClienteFalso().beta.messages.create(**peticion) -> BetaMessage (el mismo objeto del SDK que lee el bucle de `conversacion`)

Qué hace:
- Espera `ASISTENTE_FALSO_DEMORA_MS` (por defecto 4000) como lo haría un modelo real y respeta `timeout`: si la demora lo
  supera, espera el `timeout` y lanza `TimeoutError`, que el bucle cuenta como tiempo agotado (resultado `fallo:tiempo`) y
  responde con la frase fija del perfil.
- Responde con un texto fijo que dice que es el modelo falso. Si el último texto de la persona menciona «agenda» llama
  primero a `agenda` (hoy) y, con el resultado, responde; si menciona «busca» o «paciente», lo mismo con `buscar_pacientes`.
  Solo llama herramientas que vengan en la petición. Nunca repite lo que escribió la persona.
- Simula el caché de prompts de Anthropic a partir de la petición recibida (`CacheSimulado`) y lo informa en `usage`, para ver
  si la colocación de los `cache_control` consigue aciertos entre mensajes.

Se niega a existir en producción.
"""
import hashlib
import json
import re
import threading
import time
import uuid
from datetime import date
from types import SimpleNamespace

from anthropic.types.beta import BetaMessage

from .. import settings

TTL_CACHE_S = 300.0  # el caché «efímero» de Anthropic vive 5 minutos, y se renueva cada vez que se lee
RETROCESO = 20       # bloques que mira hacia atrás cada punto de corte buscando algo ya escrito
DISPAROS = (("agenda", "agenda"), ("buscar_pacientes", "busca"), ("buscar_pacientes", "paciente"))


def _tokens(bloque) -> int:
    """Aproximación: 4 caracteres por token. Solo sirve para comparar, no para facturar."""
    return max(1, len(json.dumps(bloque, ensure_ascii=False, sort_keys=True)) // 4)


def _bloques(peticion: dict) -> list[dict]:
    """La petición como la lista de bloques en el orden en que Anthropic arma el prefijo: herramientas, sistema, mensajes."""
    out = [dict(t) for t in peticion.get("tools") or []]
    sistema = peticion.get("system")
    if isinstance(sistema, str):
        out.append({"type": "text", "text": sistema})
    else:
        out += [dict(b) for b in sistema or []]
    for m in peticion.get("messages") or []:
        contenido = m["content"]
        for b in [{"type": "text", "text": contenido}] if isinstance(contenido, str) else contenido:
            out.append({**b, "_rol": m["role"]})  # el rol hace parte del prefijo
    return out


class CacheSimulado:
    """Caché de prompts de Anthropic, aproximado.

    Qué emula: el prefijo acumulado (herramientas, sistema, mensajes, bloque a bloque) se parte en puntos de corte, que son los
    bloques con `cache_control` y, si la petición lo trae en la raíz, el último bloque. En cada petición se busca el prefijo más
    largo ya escrito: cada punto de corte mira hasta `RETROCESO` bloques hacia atrás. Lo encontrado se lee (`leidos`); lo que va
    desde ahí hasta el último punto de corte se escribe (`escritos`) y se guarda 5 minutos; el resto es `entrada` normal.
    Qué NO emula: el mínimo de tokens cacheables, el caché por organización ni los cobros. Los tokens son largo/4.
    """

    def __init__(self, ttl: float = TTL_CACHE_S, reloj=time.monotonic):
        self.ttl, self.reloj, self._vigentes, self._cierre = ttl, reloj, {}, threading.Lock()

    def reiniciar(self) -> None:
        with self._cierre:
            self._vigentes.clear()

    def contar(self, peticion: dict) -> dict:
        """`{entrada, leidos, escritos}` en tokens aproximados, y deja escritos los prefijos de esta petición."""
        bloques = _bloques(peticion)
        raiz = bool(peticion.get("cache_control"))
        corte = [i for i, b in enumerate(bloques) if "cache_control" in b]
        if raiz and bloques and (len(bloques) - 1) not in corte:
            corte.append(len(bloques) - 1)
        huella, acumulado, hashes, tokens = hashlib.sha256(str(peticion.get("model")).encode()), 0, [], []
        for b in bloques:
            limpio = {k: v for k, v in b.items() if k != "cache_control"}
            huella.update(json.dumps(limpio, ensure_ascii=False, sort_keys=True).encode())
            acumulado += _tokens(limpio)
            hashes.append(huella.hexdigest())
            tokens.append(acumulado)
        total = acumulado
        if not corte:
            return {"entrada": total, "leidos": 0, "escritos": 0}
        ahora = self.reloj()
        with self._cierre:
            self._vigentes = {h: t for h, t in self._vigentes.items() if t > ahora}
            acierto = -1
            for c in corte:
                for j in range(c, max(-1, c - RETROCESO - 1), -1):
                    if hashes[j] in self._vigentes:
                        acierto = max(acierto, j)
                        break
            ultimo = max(corte)
            leidos = tokens[acierto] if acierto >= 0 else 0
            escritos = tokens[ultimo] - leidos
            for h in [hashes[c] for c in corte] + ([hashes[acierto]] if acierto >= 0 else []):
                self._vigentes[h] = ahora + self.ttl
        return {"entrada": total - tokens[ultimo], "leidos": leidos, "escritos": escritos}


CACHE = CacheSimulado()  # el del proceso: lo comparten todas las conversaciones del servidor


def _mensaje(bloques: list[dict], parada: str, uso: dict, salida: int, modelo: str) -> BetaMessage:
    return BetaMessage.model_validate({
        "id": f"msg_falso_{uuid.uuid4().hex[:8]}", "type": "message", "role": "assistant", "model": modelo, "content": bloques,
        "stop_reason": parada, "stop_sequence": None,
        "usage": {"input_tokens": uso["entrada"], "output_tokens": salida, "cache_read_input_tokens": uso["leidos"],
                  "cache_creation_input_tokens": uso["escritos"]}})


def _ultimo_turno(mensajes: list[dict]) -> list[dict]:
    contenido = mensajes[-1]["content"] if mensajes else []
    return [{"type": "text", "text": contenido}] if isinstance(contenido, str) else contenido


class ClienteFalso:
    """Lo que el bucle usa del cliente de la API: `.beta.messages.create(**kwargs)`."""

    def __init__(self, demora_ms: int | None = None, cache: CacheSimulado | None = None):
        if settings.ENTORNO != "local":
            raise RuntimeError(f"El modelo falso del asistente solo existe en local (ENTORNO={settings.ENTORNO}).")
        self.demora_s = (settings.ASISTENTE_FALSO_DEMORA_MS if demora_ms is None else demora_ms) / 1000
        self.cache = CACHE if cache is None else cache
        self.peticiones = 0
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._crear))

    def _crear(self, **kw) -> BetaMessage:
        self.peticiones += 1
        limite = kw.get("timeout")
        if limite is not None and self.demora_s > limite:
            time.sleep(max(0.0, limite))
            raise TimeoutError("el modelo falso tardó más que el timeout")
        time.sleep(self.demora_s)
        uso = self.cache.contar(kw)
        modelo = kw.get("model", "modelo-falso")
        turno = _ultimo_turno(kw.get("messages") or [])
        pensar = {"type": "thinking", "thinking": "", "signature": "firma-del-modelo-falso"}
        if any(b.get("type") == "tool_result" for b in turno):
            texto = "Listo: consulté lo pedido (respuesta del modelo falso, sin datos reales interpretados)."
            return _mensaje([pensar, {"type": "text", "text": texto}], "end_turn", uso, _tokens(texto), modelo)
        uso_herramienta = self._herramienta(kw, turno)
        if uso_herramienta:
            return _mensaje([pensar, uso_herramienta], "tool_use", uso, _tokens(uso_herramienta), modelo)
        texto = "Hola, soy el modelo falso del asistente: respondo sin consultar nada, solo para medir tiempos."
        return _mensaje([pensar, {"type": "text", "text": texto}], "end_turn", uso, _tokens(texto), modelo)

    @staticmethod
    def _herramienta(kw: dict, turno: list[dict]) -> dict | None:
        """La llamada a herramienta que pide el último texto de la persona, si menciona alguna palabra de `DISPAROS`."""
        disponibles = {t["name"] for t in kw.get("tools") or []}
        textos = [b["text"] for b in turno if b.get("type") == "text"]
        if not textos:
            return None
        pedido = textos[-1].lower()
        for nombre, palabra in DISPAROS:
            if palabra in pedido and nombre in disponibles:
                if nombre == "agenda":
                    marco = next((t for t in textos if "<contexto>" in t), "")
                    m = re.search(r"\d{4}-\d{2}-\d{2}", marco)
                    hoy = m.group(0) if m else date.today().isoformat()
                    entrada = {"desde": hoy, "hasta": hoy}
                else:
                    entrada = {"q": "a"}
                return {"type": "tool_use", "id": f"toolu_falso_{uuid.uuid4().hex[:8]}", "name": nombre, "input": entrada}
        return None
