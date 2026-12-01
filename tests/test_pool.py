"""El pool de conexiones (estudia/db.py): una conexión reutilizada NUNCA conserva el negocio ni el usuario de su uso anterior.

Cada prueba usa un pool propio de UNA sola conexión (otra URL con `application_name`), así la reutilización está garantizada:
la segunda vez que se pide una conexión es, por fuerza, la misma de la primera.
"""
import psycopg
import pytest

from estudia import db, settings

from .conftest import ADMIN, URL, make_patient
from .test_aislamiento import negocio_b
from .test_asistente_conversacion import mundo  # noqa: F401  (la prueba del tiempo del mensaje lo usa)


@pytest.fixture
def pool_de_una(monkeypatch):
    url = URL + ("&" if "?" in URL else "?") + "application_name=prueba_pool"
    monkeypatch.setattr(settings, "DB_POOL_MIN", 1)
    monkeypatch.setattr(settings, "DB_POOL_MAX", 1)
    yield url
    p = db._pools.pop(url, None)
    if p is not None:
        p.close()


def ajustes(c) -> dict:
    return c.execute("select current_setting('app.negocio_id', true) n, current_setting('app.usuario_id', true) u, "
                     "current_setting('timezone') z, pg_backend_pid() pid, current_user r").fetchone()


def test_una_conexion_reutilizada_no_conserva_negocio_ni_usuario(conn, pool_de_una):
    make_patient(conn, doc="111")
    conn.commit()
    nb = negocio_b("tokio", "Asia/Tokyo")

    a = db.connect(pool_de_una, negocio=1, usuario_id=7)
    pid = ajustes(a)["pid"]
    assert (ajustes(a)["n"], ajustes(a)["u"]) == ("1", "7")
    assert a.execute("select count(*) n from paciente").fetchone()["n"] == 1
    a.close()

    sin = db.connect(pool_de_una, negocio=None)  # la misma conexión física, sin negocio
    x = ajustes(sin)
    assert x["pid"] == pid, "la prueba necesita la misma conexión física"
    assert (x["n"], x["u"]) == ("", ""), "el negocio o el usuario anterior pasaron a la conexión reutilizada"
    assert x["z"] == db.TZNAME and x["r"] == "estudia_app"
    assert sin.execute("select count(*) n from paciente").fetchone()["n"] == 0  # RLS cierra sin negocio activo
    sin.close()

    b = db.connect(pool_de_una, negocio=nb)  # otro negocio, sin usuario
    x = ajustes(b)
    assert x["pid"] == pid and (x["n"], x["u"]) == (str(nb), "") and x["z"] == "Asia/Tokyo"
    assert b.execute("select count(*) n from paciente").fetchone()["n"] == 0  # no ve los de A
    b.close()

    a2 = db.connect(pool_de_una, negocio=1)  # y la zona del negocio anterior tampoco se queda
    x = ajustes(a2)
    assert x["pid"] == pid and (x["n"], x["u"]) == ("1", "") and x["z"] == db.TZNAME
    a2.close()


def test_se_limpia_aunque_se_devuelva_con_la_transaccion_abierta_rota_o_en_solo_lectura(conn, pool_de_una):
    make_patient(conn, doc="222")
    conn.commit()
    a = db.connect(pool_de_una, negocio=1, usuario_id=9)
    pid = ajustes(a)["pid"]
    a.commit()
    a.read_only = True
    with pytest.raises(psycopg.errors.UndefinedTable):
        a.execute("select * from tabla_que_no_existe")  # la transacción queda rota (INERROR)
    a.close()

    sin = db.connect(pool_de_una, negocio=None)
    x = ajustes(sin)
    assert x["pid"] == pid and (x["n"], x["u"]) == ("", "")
    assert sin.read_only is None  # el modo de solo lectura tampoco pasa al siguiente
    assert sin.execute("select count(*) n from paciente").fetchone()["n"] == 0
    sin.execute("select 1")
    sin.commit()
    sin.close()


def test_el_contexto_with_tambien_devuelve_la_conexion_limpia(conn, pool_de_una):
    with db.connect(pool_de_una, negocio=1, usuario_id=3) as c:
        pid = ajustes(c)["pid"]
    with db.connect(pool_de_una, negocio=None) as c:
        x = ajustes(c)
        assert x["pid"] == pid and (x["n"], x["u"]) == ("", "")


def test_la_zona_del_negocio_se_guarda_en_memoria(conn, pool_de_una):
    db.olvidar_zonas()
    db.connect(pool_de_una, negocio=1).close()  # la primera vez lee la zona del negocio
    with db.medir() as m:
        c = db.connect(pool_de_una, negocio=1)  # zona ya conocida: una sola sentencia para fijar negocio, usuario y zona
        c.close()
    assert m.conexiones == 1 and m.consultas == 1, (m.conexiones, m.consultas)


def test_cerrar_pools_y_volver_a_abrirlos(conn, pool_de_una):
    db.connect(pool_de_una, negocio=None).close()
    db.cerrar_pools()
    assert db._pools == {}
    c = db.connect(pool_de_una, negocio=1)  # el siguiente connect abre otro pool
    assert ajustes(c)["n"] == "1"
    c.close()


def test_una_conexion_que_murio_quieta_se_reemplaza_antes_de_entregarla(conn, pool_de_una, monkeypatch):
    # El intermediario de Supabase cierra las conexiones inactivas: la que estaba quieta y murió no se entrega.
    a = db.connect(pool_de_una, negocio=1)
    pid = ajustes(a)["pid"]
    a.close()
    with psycopg.connect(ADMIN, autocommit=True) as admin:
        admin.execute("select pg_terminate_backend(%s)", (pid,))
    monkeypatch.setattr(db, "_SIN_PROBAR_S", -1)  # como si hubiera pasado el rato quieta

    b = db.connect(pool_de_una, negocio=1)
    x = ajustes(b)
    assert x["pid"] != pid and x["n"] == "1"
    b.close()


def test_un_fallo_al_fijar_el_negocio_devuelve_la_conexion_al_pool(conn, pool_de_una, monkeypatch):
    # Con un pool de UNA conexión, si el cupo se perdiera la siguiente toma esperaría y fallaría por tiempo.
    monkeypatch.setattr(settings, "DB_POOL_ESPERA_S", 1.0)

    def falla(*a, **k):
        raise RuntimeError("fallo al fijar")
    monkeypatch.setattr(db, "fijar", falla)
    base = db.en_uso()
    with pytest.raises(RuntimeError):
        db.connect(pool_de_una, negocio=1)
    monkeypatch.undo()
    assert db.en_uso_tras_devolver(base) == base
    db.connect(pool_de_una, negocio=None).close()  # el cupo volvió: no hay PoolTimeout
    with pytest.raises(LookupError):
        db.connect(pool_de_una, negocio="no-existe-este-negocio")
    db.connect(pool_de_una, negocio=None).close()


def test_un_manejador_ya_devuelto_no_toca_la_conexion_del_nuevo_titular(conn, pool_de_una):
    viejo = db.connect(pool_de_una, negocio=1, usuario_id=5)
    pid = ajustes(viejo)["pid"]
    viejo.close()
    nuevo = db.connect(pool_de_una, negocio=1, usuario_id=6)  # la misma conexión física
    assert ajustes(nuevo)["pid"] == pid
    nuevo.execute("select 1")  # transacción abierta del nuevo titular

    with pytest.raises(psycopg.OperationalError):
        viejo.execute("select 1")
    with pytest.raises(psycopg.OperationalError):
        viejo.commit()
    with pytest.raises(psycopg.OperationalError):
        viejo.read_only = True
    viejo.__exit__(None, None, None)  # no confirma ni deshace lo del otro
    viejo.close()  # un segundo close tardío no devuelve la conexión de otra persona
    assert viejo.closed
    assert nuevo.info.transaction_status == psycopg.pq.TransactionStatus.INTRANS
    assert ajustes(nuevo)["u"] == "6" and db.en_uso() >= 1
    nuevo.close()


def test_isinstance_y_with_siguen_funcionando_con_el_manejador(conn, pool_de_una):
    c = db.connect(pool_de_una, negocio=None)
    assert isinstance(c, psycopg.Connection)
    with c as dentro:
        assert dentro is c
        dentro.execute("select 1")
    with pytest.raises(psycopg.OperationalError):
        with c:
            pass


def test_devolver_con_la_transaccion_abierta_no_deja_aviso_ni_cuenta_como_tomada(conn, pool_de_una, caplog):
    base = db.en_uso()
    c = db.connect(pool_de_una, negocio=1)
    c.execute("select 1")  # transacción abierta al devolver
    with caplog.at_level("WARNING", logger="psycopg.pool"):
        c.close()
        assert db.en_uso() == base  # deja de contar al devolverla, sin esperar al pool
        db.connect(pool_de_una, negocio=None).close()
    assert not [r for r in caplog.records if "rolling back" in r.getMessage()]


def test_una_conexion_rota_deja_de_contar_como_tomada(conn, pool_de_una):
    base = db.en_uso()
    c = db.connect(pool_de_una, negocio=1)
    pid = ajustes(c)["pid"]
    with psycopg.connect(ADMIN, autocommit=True) as admin:
        admin.execute("select pg_terminate_backend(%s)", (pid,))
    c.close()  # rota: el pool la descarta
    assert db.en_uso() == base
    # y repone el cupo: con un pool de una sola conexión, la siguiente toma no se queda esperando
    otra = db.connect(pool_de_una, negocio=1, espera_s=5)
    assert ajustes(otra)["pid"] != pid
    otra.close()


def test_un_manejador_olvidado_solo_deja_un_aviso_y_no_devuelve_la_conexion(conn, pool_de_una, caplog):
    """Devolver al recogerlo el GC es inseguro (ver el siguiente): se avisa y el cupo se pierde, pero nadie más recibe la conexión."""
    import gc
    base = db.en_uso()
    c = db.connect(pool_de_una, negocio=1)
    c.execute("select 1")  # y además con una transacción abierta
    assert db.en_uso() == base + 1
    with caplog.at_level("WARNING", logger="estudia.db"):
        del c  # nadie llamó a close()
        gc.collect()
    avisos = [r.getMessage() for r in caplog.records if "nunca devuelta" in r.getMessage()]
    assert len(avisos) == 1 and "test_pool.py" in avisos[0], avisos  # dice quién la tomó
    with pytest.raises(db.SIN_CUPO):
        db.connect(pool_de_una, negocio=None, espera_s=0.3)  # no volvió al pool: el cupo está perdido, no compartido


def test_un_cursor_de_un_manejador_soltado_no_deja_que_otro_reciba_la_conexion(conn, pool_de_una, caplog):
    """`db.connect(...).execute(q).fetchall()` no guarda el manejador: el GC lo recoge con el cursor aún en uso."""
    import gc
    nb = negocio_b("osaka", "Asia/Tokyo")
    make_patient(conn, doc="333")
    conn.commit()
    cur = db.connect(pool_de_una, negocio=1).execute("select count(*) n from paciente")  # el manejador queda sin dueño
    gc.collect()
    with pytest.raises(db.SIN_CUPO):
        db.connect(pool_de_una, negocio=nb, espera_s=0.3)  # el otro negocio NO puede recibir la conexión del cursor vivo
    assert cur.fetchone()["n"] == 1  # y el cursor sigue sobre el negocio 1
    cur.connection.close()  # la prueba la devuelve a mano: su transacción abierta bloquearía el TRUNCATE de la limpieza


def test_el_finalizador_no_devuelve_dos_veces_un_manejador_cerrado(conn, pool_de_una):
    import gc
    a = db.connect(pool_de_una, negocio=1)
    pid = ajustes(a)["pid"]
    a.close()
    nuevo = db.connect(pool_de_una, negocio=1, usuario_id=9)  # la misma conexión física, ya de otro titular
    assert ajustes(nuevo)["pid"] == pid
    del a
    gc.collect()  # el finalizador de `a` no debe devolver la conexión del nuevo titular
    assert ajustes(nuevo)["u"] == "9" and not nuevo.closed
    nuevo.close()


def test_la_zona_horaria_en_memoria_va_por_url_y_negocio(conn, pool_de_una):
    db.olvidar_zonas()
    db.connect(URL, negocio=1).close()
    db.connect(pool_de_una, negocio=1).close()
    assert {k[1] for k in db._zonas} == {1}
    assert {k[0] for k in db._zonas} == {URL, pool_de_una}


def test_un_manejador_cerrado_responde_sin_atributo_a_lo_privado_y_el_reloj_cae_a_la_zona_por_defecto(conn, pool_de_una):
    from estudia import clock
    c = db.connect(pool_de_una, negocio=1)
    assert getattr(c, "_zona", None)  # viva: la zona que dejó `fijar`
    c.close()
    assert getattr(c, "_zona", None) is None  # antes lanzaba OperationalError
    assert clock.tz(c) == clock.TZ
    with pytest.raises(psycopg.OperationalError):
        c.execute("select 1")  # lo público sigue fallando como una conexión cerrada


def test_fijar_ajustes_no_tapa_el_error_real_en_una_conexion_muerta(conn, pool_de_una):
    c = db.connect(pool_de_una, negocio=1)
    pid = ajustes(c)["pid"]
    c.rollback()
    with psycopg.connect(ADMIN, autocommit=True) as admin:
        admin.execute("select pg_terminate_backend(%s)", (pid,))
    with pytest.raises(psycopg.OperationalError):
        db._fijar_ajustes(c._conn, "1", "", db.TZNAME)  # el error es el de la consulta, no el de restaurar autocommit
    c.close()


def test_una_conexion_devuelta_en_autocommit_llega_sin_el_al_siguiente(conn, pool_de_una):
    a = db.connect(pool_de_una, negocio=1)
    pid = ajustes(a)["pid"]
    a.commit()
    a.autocommit = True
    a.close()
    b = db.connect(pool_de_una, negocio=None)
    assert ajustes(b)["pid"] == pid and b.autocommit is False
    b.close()


def test_sin_cupo_en_la_cola_o_en_la_espera_el_pool_falla_rapido_y_la_web_responde_503(mundo, pool_de_una, monkeypatch):
    """Pool agotado: `PoolTimeout` (espera) y `TooManyRequests` (cola llena) salen como 503 reintentable, no como 500."""
    import threading
    import time

    from fastapi.testclient import TestClient

    from estudia.web.app import crear_app

    monkeypatch.setattr(settings, "DATABASE_URL", pool_de_una)
    monkeypatch.setattr(settings, "DB_POOL_ESPERA_S", 0.3)
    monkeypatch.setattr(settings, "DB_POOL_COLA", 1)
    app = crear_app("local")
    cliente = TestClient(app, raise_server_exceptions=False)
    retenida = db.connect(pool_de_una, negocio=None)  # el único cupo
    try:
        t = time.monotonic()
        r = cliente.get("/salud")  # espera 0.3 s y agota
        assert r.status_code == 503 and r.headers["retry-after"] and time.monotonic() - t < 3
        r = cliente.get("/api/v1/marca")  # ruta de la API: cuerpo con la forma de siempre
        assert r.status_code == 503 and r.json()["codigo"] == "servicio_ocupado"
        # un hilo ya espera (cola de 1): la siguiente toma falla AL INSTANTE
        espera = threading.Thread(target=lambda: pytest.raises(db.SIN_CUPO, db.connect, pool_de_una, negocio=None, espera_s=2.0))
        espera.start()
        time.sleep(0.3)
        t = time.monotonic()
        with pytest.raises(db.TooManyRequests):
            db.connect(pool_de_una, negocio=None, espera_s=5.0)
        assert time.monotonic() - t < 0.5
        r = cliente.get("/salud")
        assert r.status_code == 503 and time.monotonic() - t < 1.0
        espera.join(5)
    finally:
        retenida.close()
    # Con cupo, todo normal. La conexión devuelta se limpia en un hilo del pool, y los que se rindieron por tiempo siguen en su
    # cola (cuentan para `max_waiting`) hasta que ella vuelve: se reintenta unos instantes en vez de suponer que ya volvió.
    limite = time.monotonic() + 5
    while (estado := cliente.get("/salud").status_code) != 200 and time.monotonic() < limite:
        time.sleep(0.05)
    assert estado == 200


# ------------------------------------------------------------------ detector de tomas anidadas

def _en_estudia(url, anidada):
    """Toma una conexión (y otra anidada) desde una función compilada con un archivo de `estudia/`."""
    import os
    ruta = os.path.join(os.path.dirname(db.__file__), "falso_para_prueba.py")
    codigo = compile(
        "def f(db, url, anidada):\n"
        "    a = db.connect(url, negocio=None)\n"
        "    try:\n"
        "        if anidada:\n"
        "            db.connect(url, negocio=None).close()\n"
        "    finally:\n"
        "        a.close()\n", ruta, "exec")
    ambito = {}
    exec(codigo, ambito)
    ambito["f"](db, url, anidada)


def test_el_detector_lanza_ante_una_toma_anidada_de_la_aplicacion_y_no_ante_las_secuenciales(conn, pool_de_una):
    assert db._DETECTAR == "1"  # lo activa tests/conftest.py
    _en_estudia(pool_de_una, anidada=False)  # secuencial: bien
    with pytest.raises(db.TomaAnidada):
        _en_estudia(pool_de_una, anidada=True)
    db.connect(pool_de_una, negocio=None, espera_s=2.0).close()  # y no dejó el cupo tomado


def test_el_detector_ignora_lo_que_retienen_las_pruebas_y_las_conexiones_de_administracion(conn, pool_de_una):
    a = db.connect(pool_de_una, negocio=None)  # de un fixture (la pila no pasa por estudia/): no cuenta
    b = db.connect_admin(ADMIN)  # sin pool: no cuenta
    b.close()
    a.close()
    _en_estudia(pool_de_una, anidada=False)


def test_una_toma_devuelta_por_otro_hilo_no_cuenta_como_retenida_en_el_hilo_que_la_hizo(conn, pool_de_una, monkeypatch):
    """FastAPI puede abrir la conexión de una dependencia en un hilo y cerrarla en otro: eso no es una toma anidada."""
    import os
    import threading
    monkeypatch.setattr(settings, "DB_POOL_MAX", 2)  # un cupo para la primera y otro para la siguiente mientras la primera sigue viva
    ruta = os.path.join(os.path.dirname(db.__file__), "falso_para_prueba.py")
    ns = {}
    exec(compile("def f(db, url):\n    return db.connect(url, negocio=None)\n", ruta, "exec"), ns)
    tomada, devuelta, resultado = [], threading.Event(), []

    def hilo():
        tomada.append(ns["f"](db, pool_de_una))
        devuelta.wait(5)
        try:
            ns["f"](db, pool_de_una).close()  # ya nadie la retiene en este hilo
            resultado.append("bien")
        except db.TomaAnidada:
            resultado.append("anidada")

    t = threading.Thread(target=hilo)
    t.start()
    while not tomada:
        pass
    tomada[0].close()  # la devuelve el hilo principal
    devuelta.set()
    t.join(10)
    assert resultado == ["bien"]


def test_la_espera_de_un_cupo_dentro_de_un_mensaje_cuenta_para_el_limite_de_45_s(mundo, conn, pool_de_una, monkeypatch):
    """Con el pool agotado a mitad de un mensaje, la espera por la conexión de las herramientas se acota a lo que queda del
    tiempo (no a DB_POOL_ESPERA_S) y la anotación del fallo no suma otra espera completa: la respuesta fija sale pronto."""
    import time

    from estudia.asistente import conversacion

    from .test_asistente_conversacion import FALLO_STAFF, Falso, llama, responde, usar

    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "clave-falsa-de-prueba")
    monkeypatch.setattr(settings, "DATABASE_URL", pool_de_una)
    monkeypatch.setattr(settings, "DB_POOL_ESPERA_S", 30.0)
    monkeypatch.setattr(conversacion, "TIEMPO_MAXIMO_S", 1.0)
    monkeypatch.setattr(conversacion, "_ESPERA_FALLO_S", 0.5)
    retenida = []
    falso = Falso(llama(usar("servicios")), responde("no llega"),
                  al_llamar=lambda: retenida.append(db.connect(pool_de_una, negocio=None)) if not retenida else None)
    try:
        inicio = time.monotonic()
        r = conversacion.conversar(mundo.aux, "Hola", cliente=falso)
        total = time.monotonic() - inicio
    finally:
        for c in retenida:
            c.close()
    assert r["respuesta"] == FALLO_STAFF and r["conversacion_id"] is None
    assert total < 6.0, f"{total:.1f} s: la espera del pool no se acotó"


def test_sin_cupo_en_la_primera_conexion_del_mensaje_sale_la_respuesta_fija_y_el_registro(mundo, pool_de_una, monkeypatch):
    """La primera toma de `_conversar` no escapa como un 500 sin línea de registro: respuesta fija dentro del límite (D3)."""
    import time

    from estudia import logs
    from estudia.asistente import conversacion

    from .test_asistente_conversacion import FALLO_STAFF, Falso, responde

    monkeypatch.setattr(settings, "DATABASE_URL", pool_de_una)
    monkeypatch.setattr(settings, "DB_POOL_ESPERA_S", 0.4)
    eventos = []
    monkeypatch.setattr(logs, "evento", lambda **kw: eventos.append(kw))
    falso = Falso(responde("no llega"))
    retenida = db.connect(pool_de_una, negocio=None)
    try:
        t = time.monotonic()
        r = conversacion.conversar(mundo.aux, "Hola", cliente=falso)
        total = time.monotonic() - t
    finally:
        retenida.close()
    assert r["respuesta"] == FALLO_STAFF and r["conversacion_id"] is None and r["propuestas"] == []
    assert total < 3.0 and falso.peticiones == []  # no llegó al modelo
    assert [e["resultado"] for e in eventos if e.get("evento") == "asistente"] == ["fallo:pool"]


def test_estado_y_leer_sin_cupo_fallan_rapido_y_la_web_responde_503(mundo, pool_de_una, monkeypatch):
    import time

    from estudia.asistente import conversacion

    monkeypatch.setattr(settings, "DATABASE_URL", pool_de_una)
    monkeypatch.setattr(conversacion, "_ESPERA_LECTURA_S", 0.3)
    retenida = db.connect(pool_de_una, negocio=None)
    try:
        t = time.monotonic()
        with pytest.raises(db.SIN_CUPO):
            conversacion.estado(mundo.aux)
        with pytest.raises(db.SIN_CUPO):
            conversacion.leer(mundo.aux, 1)
        assert time.monotonic() - t < 3.0  # no esperan DB_POOL_ESPERA_S (15 s)
    finally:
        retenida.close()
    assert conversacion.estado(mundo.aux)["perfil"] == "auxiliar"  # con cupo, normal


def test_mcp_contexto_presta_una_conexion_con_el_usuario_del_actor(mundo, monkeypatch, capsys):
    """`--contexto` debe leer con el mismo negocio Y usuario que en producción (RLS lee `app.usuario_id`)."""
    from estudia.asistente import mcp
    vistos = []
    real = mcp.precarga
    monkeypatch.setattr(mcp, "precarga", lambda actor, hoy, *, conexion=None, **kw: (
        vistos.append((actor.usuario_id, conexion.execute("select current_setting('app.usuario_id', true) u").fetchone()["u"])),
        real(actor, hoy, conexion=conexion, **kw))[1])
    assert mcp.main(["--perfil", "auxiliar", "--usuario", "recepcion", "--contexto"]) == 0
    assert vistos and vistos[0][0] is not None and vistos[0][1] == str(vistos[0][0])
