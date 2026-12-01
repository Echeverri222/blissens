"""Latencia del asistente, etapa 0 (banco de pruebas): lo que se mide y las cotas que lo cuidan.

Sin API: un cliente falso entrega las respuestas. Las cotas de conexiones y consultas por mensaje son las de la fase 1 (pool,
una conexión para inicio + precarga y una por ronda de herramientas), medidas en el mundo de esta prueba sin margen: guardias
contra que crezcan, no objetivos. Antes de la fase 1: 7 y 8 conexiones, 63 y 74 consultas.
"""
import pytest

from estudia import db, logs, settings
from estudia.asistente import conversacion
from estudia.asistente.conversacion import conversar
from estudia.asistente.falso import CacheSimulado, ClienteFalso

from .test_asistente_conversacion import Falso, con_clave, llama, mundo, responde, usar  # noqa: F401  (fixtures y ayudas)

# Por mensaje de la auxiliar: 1 (inicio + precarga) + 1 por RONDA de herramientas (todas las de una ronda comparten una) + 1 (guardar).
CONEXIONES_SIN_HERRAMIENTAS = 2
CONEXIONES_UNA_HERRAMIENTA = 3
# Las consultas son las `execute` (incluidas las de `fijar` y las del pool al tomar una conexión; no cuentan commit ni rollback).
CONSULTAS_SIN_HERRAMIENTAS = 20
CONSULTAS_UNA_HERRAMIENTA = 27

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


def test_las_herramientas_de_una_ronda_comparten_una_conexion(mundo, lineas):
    cliente = Falso(llama(usar("agenda", {"desde": "2026-01-01"}), usar("servicios")), responde("Listo."))
    conversar(mundo.aux, "agenda y servicios", cliente=cliente)
    (x,) = lineas
    assert x["resultado"] == "ok" and x["herramientas"] == ["agenda", "servicios"]
    assert x["conexiones"] <= CONEXIONES_UNA_HERRAMIENTA  # inicio + precarga, las dos herramientas y guardar


def test_la_precarga_no_retiene_la_conexion_mientras_se_espera_al_modelo(mundo):
    base = db.en_uso()
    vistas = []
    cliente = Falso(responde("Hola."), al_llamar=lambda: vistas.append(db.en_uso_tras_devolver(base)))
    conversar(mundo.aux, "hola", cliente=cliente)
    assert vistas == [base]  # D2: al llamar al modelo no queda ninguna conexión tomada
    assert db.en_uso_tras_devolver(base) == base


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

def test_caché_simulado_el_seguimiento_lee_el_prefijo_fijo_y_el_historial(mundo, lineas):
    """Antes de la fase 2 el único `cache_control` iba en la raíz (último bloque, tras el <precargado> volátil) y el seguimiento leía 0.
    Ahora hay un corte tras herramientas + sistema y otro al final del historial guardado: el 2.º mensaje lee el prefijo fijo y,
    desde el 3.º, también los turnos anteriores. Dentro de un mismo mensaje, la segunda llamada sigue leyendo (corte de la raíz)."""
    cliente = ClienteFalso(0, cache=CacheSimulado())
    primero = conversar(mundo.aux, "agenda de hoy", cliente=cliente)               # herramienta: dos llamadas al modelo
    cid = primero["conversacion_id"]
    conversar(mundo.aux, "gracias", cid, cliente=cliente)                           # seguimiento: una llamada
    conversar(mundo.aux, "gracias otra vez", cid, cliente=cliente)                  # y otro más
    uno, dos, tres = lineas
    assert uno["herramientas"] == ["agenda"] and uno["cache_leidos"] > 0 and uno["cache_escritos"] > 0
    assert dos["cache_leidos"] > 0      # antes: 0
    assert tres["cache_leidos"] > dos["cache_leidos"]  # y desde el 3.º se lee además el historial
    assert dos["cache_escritos"] < uno["cache_escritos"] + dos["cache_leidos"]  # ya no reescribe el sistema ni las herramientas


def test_caché_simulado_otra_conversacion_del_mismo_perfil_lee_el_prefijo_fijo(mundo, lineas):
    """El corte tras herramientas + sistema es igual para todas las conversaciones del perfil: una conversación nueva lo lee."""
    cliente = ClienteFalso(0, cache=CacheSimulado())
    conversar(mundo.aux, "hola", cliente=cliente)
    conversar(mundo.aux, "buenas", cliente=cliente)  # sin conversacion_id: otra conversación
    uno, dos = lineas
    assert uno["cache_leidos"] == 0 and uno["cache_escritos"] > 0
    assert dos["cache_leidos"] > 0


def test_la_peticion_pone_los_cortes_antes_de_lo_volatil(mundo):
    """Sistema como bloque con `cache_control`; ningún bloque del <contexto>, el <precargado> ni el texto actual antes de un corte de
    historial; y el historial guardado (sin <precargado>) lleva el segundo corte en su último bloque."""
    falso = Falso(responde("Hola."), responde("Listo."))
    primero = conversar(mundo.aux, "hola", cliente=falso)
    conversar(mundo.aux, "gracias", primero["conversacion_id"], cliente=falso)
    p1, p2 = falso.peticiones
    assert p1["system"][-1]["cache_control"] == {"type": "ephemeral"} and p2["system"] == p1["system"]
    assert "2026" not in p2["system"][0]["text"]  # nada de fecha u hora en el sistema
    assert not any("cache_control" in b for m in p1["messages"] for b in m["content"])  # sin historial no hay segundo corte
    historial, actual = p2["messages"][:-1], p2["messages"][-1]
    assert historial[-1]["role"] == "assistant" and historial[-1]["content"][-1]["cache_control"] == {"type": "ephemeral"}
    assert [b for m in historial for b in m["content"] if "cache_control" in b] == [historial[-1]["content"][-1]]
    assert actual["content"][1]["text"].startswith("<precargado>") and not any("cache_control" in b for b in actual["content"])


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


def test_si_la_conexion_se_rompe_en_la_precarga_el_mensaje_se_responde(mundo, lineas, monkeypatch):
    import psycopg

    from .conftest import ADMIN
    original = conversacion.ejecutar
    cortada = []

    def rompe(actor, nombre, args=None, **kw):
        c = kw.get("conexion")
        if c is not None and not cortada:
            cortada.append(True)
            with psycopg.connect(ADMIN, autocommit=True) as admin:  # el servidor cierra la conexión prestada
                admin.execute("select pg_terminate_backend(%s)", (c.info.backend_pid,))
        return original(actor, nombre, args, **kw)
    monkeypatch.setattr(conversacion, "ejecutar", rompe)
    base = db.en_uso()
    r = conversar(mundo.aux, "hola", cliente=Falso(responde("Hola.")))
    assert cortada and r["respuesta"] == "Hola." and r["propuestas"] == []
    assert db.en_uso_tras_devolver(base) == base


def test_la_demora_del_modelo_falso_cae_a_4000_si_el_entorno_viene_vacio_o_invalido(monkeypatch):
    for valor, esperado in (("", 4000), ("  ", 4000), ("abc", 4000), ("250", 250)):
        monkeypatch.setenv("ASISTENTE_FALSO_DEMORA_MS", valor)
        assert settings._entero_o("ASISTENTE_FALSO_DEMORA_MS", 4000) == esperado, valor
    monkeypatch.delenv("ASISTENTE_FALSO_DEMORA_MS")
    assert settings._entero_o("ASISTENTE_FALSO_DEMORA_MS", 4000) == 4000


def test_medir_asistente_se_niega_a_escribir_en_una_base_que_no_es_local(capsys):
    import importlib.util
    from pathlib import Path

    ruta = Path(__file__).resolve().parent.parent / "scripts" / "medir_asistente.py"
    spec = importlib.util.spec_from_file_location("medir_asistente", ruta)
    medir = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(medir)
    anterior = settings.DATABASE_URL
    try:
        assert medir.main(["1", "--url", "postgresql://estudia_app:x@db.ejemplo.invalid:5432/estudia"]) == 1
    finally:
        settings.DATABASE_URL = anterior
    assert "no es local" in capsys.readouterr().err
