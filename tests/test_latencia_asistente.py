"""Latencia del asistente, etapa 0 (banco de pruebas): lo que se mide y las cotas que lo cuidan.

Sin API: un cliente falso entrega las respuestas. Las cotas de conexiones y consultas por mensaje son las ACTUALES (cada
herramienta de la precarga y cada llamada del modelo abre su propia conexión). La fase 1 las baja (objetivo: 2 conexiones por
mensaje); al bajarlas, estas cifras se actualizan junto con el cambio, nunca antes.
"""
import pytest

from estudia import logs, settings
from estudia.asistente import conversacion
from estudia.asistente.conversacion import conversar
from estudia.asistente.falso import CacheSimulado, ClienteFalso

from .test_asistente_conversacion import Falso, con_clave, llama, mundo, responde, usar  # noqa: F401  (fixtures y ayudas)

# Presupuesto ACTUAL por mensaje de la auxiliar: 1 (inicio) + 5 (precarga) + 1 por llamada a herramienta + 1 (guardar).
CONEXIONES_SIN_HERRAMIENTAS = 7
CONEXIONES_UNA_HERRAMIENTA = 8
# Las consultas son las `execute` (incluidas las de `_abrir` y `fijar` en cada conexión; no cuentan commit ni rollback), medidas
# hoy en el mundo de esta prueba, sin margen: es un guardia contra que crezcan, no un objetivo. La fase 1 las baja.
CONSULTAS_SIN_HERRAMIENTAS = 63
CONSULTAS_UNA_HERRAMIENTA = 74

CAMPOS_MS = ("ms_inicio", "ms_precarga", "ms_modelo", "ms_herramientas", "ms_guardar", "conexiones", "consultas")


@pytest.fixture
def lineas(monkeypatch):
    """Las líneas `evento="asistente"` que deja `conversar`."""
    out = []
    monkeypatch.setattr(logs, "evento", lambda **c: out.append(c) if c.get("evento") == "asistente" else None)
    return out


def test_sin_herramientas_cuenta_conexiones_y_consultas(mundo, lineas):
    r = conversar(mundo.aux, "hola", cliente=Falso(responde("Hola.")))
    assert r["respuesta"] == "Hola."
    (x,) = lineas
    assert x["resultado"] == "ok"
    assert x["conexiones"] <= CONEXIONES_SIN_HERRAMIENTAS
    assert x["consultas"] <= CONSULTAS_SIN_HERRAMIENTAS


def test_una_herramienta_cuenta_conexiones_y_consultas(mundo, lineas):
    cliente = Falso(llama(usar("agenda", {"desde": "2026-01-01"})), responde("Listo."))
    conversar(mundo.aux, "agenda", cliente=cliente)
    (x,) = lineas
    assert x["resultado"] == "ok" and x["herramientas"] == ["agenda"]
    assert x["conexiones"] <= CONEXIONES_UNA_HERRAMIENTA
    assert x["consultas"] <= CONSULTAS_UNA_HERRAMIENTA
    assert len(x["ms_modelo"]) == 2


def test_la_linea_del_registro_trae_el_desglose(mundo, lineas):
    conversar(mundo.aux, "hola", cliente=Falso(responde("Hola.")))
    (x,) = lineas
    for campo in CAMPOS_MS:
        assert campo in x, campo
    assert len(x["ms_modelo"]) == 1
    assert x["ms_inicio"] >= 0 and x["ms_precarga"] >= 0 and x["ms_guardar"] >= 0
    assert x["conexiones"] > 0 and x["consultas"] >= x["conexiones"]
    assert "hola" not in str(x).lower().replace("hola.", "")  # nada del texto de la persona


def test_un_fallo_tambien_deja_el_desglose(mundo, lineas):
    conversar(mundo.aux, "hola", cliente=Falso(RuntimeError("x")))
    (x,) = lineas
    assert x["resultado"].startswith("fallo:")
    for campo in CAMPOS_MS:
        assert campo in x, campo
    assert len(x["ms_modelo"]) == 1


# ------------------------------------------------------------------ el caché simulado y las peticiones reales

def test_caché_simulado_comportamiento_actual_el_seguimiento_no_lee_el_prefijo(mundo, lineas):
    """COMPORTAMIENTO ACTUAL (la fase 2 lo invierte): `cache_control` en la raíz marca el último bloque, que incluye el
    <precargado> del mensaje, el cual no se guarda en el historial. El siguiente mensaje diverge justo después del sistema y
    no lee nada del prefijo de herramientas + sistema. Dentro de un mismo mensaje, la segunda llamada sí lee."""
    cliente = ClienteFalso(0, cache=CacheSimulado())
    primero = conversar(mundo.aux, "agenda de hoy", cliente=cliente)           # herramienta: dos llamadas al modelo
    conversar(mundo.aux, "gracias", primero["conversacion_id"], cliente=cliente)  # seguimiento: una llamada
    uno, dos = lineas
    assert uno["herramientas"] == ["agenda"]
    assert uno["cache_leidos"] > 0      # la 2.ª llamada del mensaje lee lo que escribió la 1.ª
    assert uno["cache_escritos"] > 0
    assert dos["cache_leidos"] == 0     # el seguimiento no acierta con el prefijo
    assert dos["cache_escritos"] > 0    # y vuelve a escribir todo (sistema + herramientas incluidos)


def test_caché_simulado_acierta_con_un_prefijo_estable():
    c = CacheSimulado()
    base = {"model": "m", "tools": [{"name": "t", "input_schema": {}}], "system": "sistema largo " * 50,
            "cache_control": {"type": "ephemeral"}}
    p1 = {**base, "messages": [{"role": "user", "content": [{"type": "text", "text": "uno"}]}]}
    p2 = {**base, "messages": [{"role": "user", "content": [{"type": "text", "text": "uno"}]},
                               {"role": "assistant", "content": [{"type": "text", "text": "ok"}]},
                               {"role": "user", "content": [{"type": "text", "text": "dos"}]}]}
    a, b = c.contar(p1), c.contar(p2)
    assert a["leidos"] == 0 and a["escritos"] > 0
    assert b["leidos"] == a["escritos"] and b["entrada"] == 0  # todo lo anterior se lee; lo nuevo se escribe
    assert c.contar({**p2, "model": "otro"})["leidos"] == 0    # el caché es por modelo


def test_caché_simulado_vence_a_los_cinco_minutos():
    t = [0.0]
    c = CacheSimulado(reloj=lambda: t[0])
    p = {"model": "m", "system": "x" * 400, "messages": [{"role": "user", "content": "hola"}], "cache_control": {"type": "ephemeral"}}
    c.contar(p)
    t[0] = 299
    assert c.contar(p)["leidos"] > 0
    t[0] = 299 + 301
    assert c.contar(p)["leidos"] == 0


# ------------------------------------------------------------------ el modelo falso

def test_el_modelo_falso_responde_y_llama_herramientas(mundo):
    cliente = ClienteFalso(0, cache=CacheSimulado())
    r = conversar(mundo.aux, "¿qué hay en la agenda?", cliente=cliente)
    assert "falso" in r["respuesta"] and cliente.peticiones == 2
    r = conversar(mundo.aux, "hola", cliente=cliente)
    assert "falso" in r["respuesta"] and cliente.peticiones == 3


def test_el_modelo_falso_respeta_el_timeout():
    cliente = ClienteFalso(500)
    with pytest.raises(TimeoutError):
        cliente.beta.messages.create(model="m", messages=[{"role": "user", "content": "hola"}], timeout=0.01)


def test_el_modelo_falso_solo_existe_en_local(monkeypatch):
    monkeypatch.setattr(settings, "ENTORNO", "produccion")
    with pytest.raises(RuntimeError):
        ClienteFalso()
    monkeypatch.setattr(settings, "ASISTENTE_PROVEEDOR", "falso")
    assert settings.asistente_configurado() is False
    monkeypatch.setattr(settings, "ENTORNO", "demo")
    with pytest.raises(RuntimeError):
        ClienteFalso()
    assert settings.asistente_configurado() is False
    monkeypatch.setattr(settings, "ENTORNO", "local")
    assert settings.asistente_configurado() is True


def test_cliente_de_la_api_entrega_el_falso(monkeypatch):
    monkeypatch.setattr(settings, "ASISTENTE_PROVEEDOR", "falso")
    monkeypatch.setattr(conversacion, "_CLIENTE", None)
    assert isinstance(conversacion.cliente_de_la_api(), ClienteFalso)
