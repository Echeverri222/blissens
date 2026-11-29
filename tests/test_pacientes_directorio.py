"""Directorio paginado de pacientes, filtros por segmento, progreso de tratamientos y cuenta regresiva de seguimiento."""
from datetime import timedelta

from fastapi.testclient import TestClient

from estudia import agenda, bandejas, clock, data, followup, messaging, recovery, slots
from estudia.web.app import app

from .conftest import NOW, at, book, make_patient
from .test_api import API, mundo  # noqa: F401  (fixture)
from .test_recovery_tasks import treatment_with_last_visit


def _marcar(conn, pid: int, *, internacional: bool = False, deportista: bool = False) -> None:
    conn.execute("update paciente set internacional=%s, deportista=%s where id=%s", (internacional, deportista, pid))


def test_directorio_paginado_filtros_segmento_y_prioridad(mundo, conn):  # noqa: F811
    # Crear pacientes adicionales con distintos segmentos
    p_int = make_patient(conn, "Camila", "Internacional", doc="9001", celular="+13055550101")
    p_dep = make_patient(conn, "Mateo", "Deportista", doc="9002", celular="+573009990002")
    p_ambos = make_patient(conn, "Sofía", "Embajadora", doc="9003", celular="+13055550103")
    p_reg = make_patient(conn, "Carlos", "Regular", doc="9004", celular="+573009990004")
    _marcar(conn, p_int, internacional=True)
    _marcar(conn, p_dep, deportista=True)
    _marcar(conn, p_ambos, internacional=True, deportista=True)
    conn.commit()

    # Especialista no tiene acceso al directorio
    assert mundo.esp1.get(f"{API}/pacientes/directorio").status_code == 403

    # Listado general paginado (2 por página)
    r = mundo.aux.get(f"{API}/pacientes/directorio", params={"pagina": 1, "por_pagina": 2})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["pagina"] == 1 and body["por_pagina"] == 2
    assert body["total"] >= 6
    assert body["total_paginas"] >= 3
    assert len(body["items"]) == 2
    # Prioridad por defecto pone alto valor antes que regulares
    assert body["items"][0]["internacional"] or body["items"][0]["deportista"]
    assert body["resumen"]["internacionales"] >= 2
    assert body["resumen"]["deportistas"] >= 2
    assert body["resumen"]["alto_valor"] >= 3
    assert body["resumen"]["regulares"] >= 1

    # Filtro por segmento: deportista
    r_dep = mundo.aux.get(f"{API}/pacientes/directorio", params={"segmento": "deportista", "por_pagina": 50})
    assert r_dep.status_code == 200
    ids_dep = {x["id"] for x in r_dep.json()["items"]}
    assert {p_dep, p_ambos}.issubset(ids_dep)
    assert p_reg not in ids_dep and p_int not in ids_dep

    # Filtro por segmento: internacional
    r_int = mundo.aux.get(f"{API}/pacientes/directorio", params={"segmento": "internacional", "por_pagina": 50})
    ids_int = {x["id"] for x in r_int.json()["items"]}
    assert {p_int, p_ambos}.issubset(ids_int)
    assert p_reg not in ids_int and p_dep not in ids_int

    # Filtro por segmento: regular (muestra explícitamente segmento='regular')
    r_reg = mundo.aux.get(f"{API}/pacientes/directorio", params={"segmento": "regular", "por_pagina": 50})
    reg_items = r_reg.json()["items"]
    assert any(x["id"] == p_reg and x["segmento"] == "regular" for x in reg_items)
    assert all(not x["internacional"] and not x["deportista"] and x["segmento"] == "regular" for x in reg_items)

    # Búsqueda tolerante a tildes ("sofia" encuentra "Sofía Embajadora")
    r_q = mundo.aux.get(f"{API}/pacientes/directorio", params={"q": "sofia"})
    assert len(r_q.json()["items"]) == 1
    assert r_q.json()["items"][0]["id"] == p_ambos
    assert r_q.json()["items"][0]["segmento"] == "ambos"

    # Buscar rápido (/pacientes?q=) también devuelve marcas de segmento
    r_fast = mundo.aux.get(f"{API}/pacientes", params={"q": "sofia"})
    assert r_fast.status_code == 200
    assert r_fast.json()[0]["internacional"] is True and r_fast.json()[0]["deportista"] is True

    # Auditoría registrada
    assert conn.execute("select count(*) n from auditoria_acceso where accion='listar_pacientes'").fetchone()["n"] >= 1


def test_progreso_tratamiento_y_cuenta_regresiva_siguiente_etapa(mundo, conn):  # noqa: F811
    # Tratamiento con 6 sesiones previstas, 2 atendidas y última hace 35 días (en riesgo)
    pro, p_riesgo, tid = treatment_with_last_visit(conn, 35)
    conn.execute("update tratamiento set sesiones_previstas=6 where id=%s", (tid,))
    srv = conn.execute("select id from servicio order by id limit 1").fetchone()["id"]
    # Añadimos una segunda cita atendida al mismo tratamiento
    hace_50 = NOW - timedelta(days=50)
    conn.execute(
        "insert into cita(paciente_id, profesional_id, servicio_id, tratamiento_id, dia, rango, estado, origen) "
        "values (%s,%s,%s,%s,%s,tstzrange(%s,%s),'atendida','auxiliar')",
        (p_riesgo, pro, srv, tid, hace_50.date(), hace_50, hace_50 + timedelta(minutes=30)),
    )
    # Abrir caso de seguimiento (R7): no envía nada al abrir; el intento 1 sale a los 3 días
    caso_id = followup.open_case(conn, "tratamiento_a_medias", p_riesgo, tratamiento_id=tid)
    assert caso_id is not None
    conn.commit()

    # Ficha devuelve tratamientos con progreso y cuenta regresiva exacta desde tarea_programada
    r = mundo.aux.get(f"{API}/pacientes/{p_riesgo}")
    assert r.status_code == 200, r.text
    ficha = r.json()
    assert len(ficha["tratamientos"]) == 1
    t = ficha["tratamientos"][0]
    assert t["id"] == tid
    assert t["sesiones_atendidas"] == 2
    assert t["sesiones_previstas"] == 6
    assert t["porcentaje"] == 33
    assert t["siguiente_etapa"] is not None
    assert t["siguiente_etapa"]["tipo"] == "caso_abierto"
    assert t["siguiente_etapa"]["caso_id"] == caso_id
    assert t["siguiente_etapa"]["etapa_actual"] == 0
    assert t["siguiente_etapa"]["etiqueta"].startswith("Intento 1 de")
    assert t["siguiente_etapa"]["total_etapas"] >= 3
    # Faltan ~3 días (72h) para el intento 1
    assert t["siguiente_etapa"]["faltan_horas"] is not None
    assert 60 <= t["siguiente_etapa"]["faltan_horas"] <= 80

    # El caso dentro de ficha['casos'] también expone proxima_tarea_en y faltan_horas
    caso_out = next(c for c in ficha["casos"] if c["id"] == caso_id)
    assert caso_out["proxima_tarea_en"] is not None
    assert caso_out["faltan_horas"] is not None

    # En el directorio también aparece el progreso y la siguiente etapa, y responde al filtro en_seguimiento
    r_dir = mundo.aux.get(f"{API}/pacientes/directorio", params={"estado": "en_seguimiento", "por_pagina": 50})
    assert r_dir.status_code == 200
    fila = next((x for x in r_dir.json()["items"] if x["id"] == p_riesgo), None)
    assert fila is not None
    assert fila["tratamiento"]["sesiones_atendidas"] == 2
    assert fila["tratamiento"]["sesiones_previstas"] == 6
    assert fila["tratamiento"]["porcentaje"] == 33
    assert fila["siguiente_etapa"]["tipo"] == "caso_abierto"

    # Al avanzar el reloj 2 días, la cuenta regresiva baja proporcionalmente (~24h)
    clock.advance(timedelta(hours=48))
    conn.commit()
    r2 = mundo.aux.get(f"{API}/pacientes/{p_riesgo}")
    faltan_despues = r2.json()["tratamientos"][0]["siguiente_etapa"]["faltan_horas"]
    assert 15 <= faltan_despues <= 30


def test_crear_y_actualizar_tratamiento_y_alta_paciente_con_segmento(mundo, conn):  # noqa: F811
    # Crear paciente con segmento deportista desde POST /pacientes
    r_new = mundo.aux.post(f"{API}/pacientes", json={
        "nombres": "Valeria", "apellidos": "Velásquez", "documento": "77889900",
        "celular": "3007788990", "consentimiento": True, "internacional": False, "deportista": True,
    })
    assert r_new.status_code == 201, r_new.text
    pid = r_new.json()["paciente_id"]

    ficha0 = mundo.aux.get(f"{API}/pacientes/{pid}").json()
    assert ficha0["paciente"]["deportista"] is True and ficha0["paciente"]["internacional"] is False

    # Crear plan de tratamiento
    r_t = mundo.aux.post(f"{API}/pacientes/{pid}/tratamientos", json={
        "profesional_id": mundo.pro1, "sesiones_previstas": 8, "tipo": "tratamiento",
    })
    assert r_t.status_code == 201, r_t.text
    tid = r_t.json()["id"]

    # Actualizar sesiones previstas y estado
    r_upd = mundo.aux.put(f"{API}/tratamientos/{tid}", json={"sesiones_previstas": 10, "estado": "finalizado"})
    assert r_upd.status_code == 200, r_upd.text
    assert r_upd.json()["sesiones_previstas"] == 10 and r_upd.json()["estado"] == "finalizado"

    # Especialista no puede crear/actualizar tratamientos por esta ruta
    assert mundo.esp1.put(f"{API}/tratamientos/{tid}", json={"sesiones_previstas": 5, "estado": "activo"}).status_code == 403
    assert mundo.aux.put(f"{API}/tratamientos/999999", json={"sesiones_previstas": 5, "estado": "activo"}).status_code == 404


def test_seed_puebla_sesiones_previstas(conn):
    res = data.seed(conn, seed_value=42, patients=40)
    assert res["paciente"] >= 35
    total = conn.execute("select count(*) n from tratamiento").fetchone()["n"]
    con_sesiones = conn.execute("select count(*) n from tratamiento where sesiones_previstas is not null and sesiones_previstas > 0").fetchone()["n"]
    assert total > 0 and con_sesiones == total


def test_cita_futura_cancelada_no_da_dias_negativos_y_proximo_seguimiento_sin_horas(mundo, conn):  # noqa: F811
    pro, pid, tid = treatment_with_last_visit(conn, 10)
    srv = conn.execute("select id from servicio order by id limit 1").fetchone()["id"]
    futuro = NOW + timedelta(days=15)
    # Cita futura cancelada en el mismo tratamiento: no debe convertirse en ultima_cita ni dar dias_sin_cita negativo
    conn.execute(
        "insert into cita(paciente_id, profesional_id, servicio_id, tratamiento_id, dia, rango, estado, origen) "
        "values (%s,%s,%s,%s,%s,tstzrange(%s,%s),'cancelada','paciente')",
        (pid, pro, srv, tid, futuro.date(), futuro, futuro + timedelta(minutes=30)),
    )
    # Cita histórica anterior a generado_en de un segundo plan nuevo: el fallback sin_tid no debe absorberla
    p_hist = make_patient(conn, "Lucía", "Histórica", doc="9101", celular="+573001119101")
    hace_90 = NOW - timedelta(days=90)
    conn.execute(
        "insert into cita(paciente_id, profesional_id, servicio_id, tratamiento_id, dia, rango, estado, origen) "
        "values (%s,%s,%s,null,%s,tstzrange(%s,%s),'atendida','importacion')",
        (p_hist, mundo.pro1, srv, hace_90.date(), hace_90, hace_90 + timedelta(minutes=30)),
    )
    conn.execute(
        "insert into tratamiento(paciente_id, profesional_id, tipo, sesiones_previstas, estado, generado_en) "
        "values (%s,%s,'tratamiento',4,'activo',%s)",
        (p_hist, mundo.pro1, NOW.date()),
    )
    conn.commit()

    ficha = mundo.aux.get(f"{API}/pacientes/{pid}").json()
    t = ficha["tratamientos"][0]
    assert t["ultima_cita"] == (NOW - timedelta(days=10)).date().isoformat()
    assert t["dias_sin_cita"] == 10
    assert t["siguiente_etapa"]["tipo"] == "proximo_seguimiento"
    assert t["siguiente_etapa"]["faltan_dias"] == 20
    assert t["siguiente_etapa"]["faltan_horas"] is None

    ficha_hist = mundo.aux.get(f"{API}/pacientes/{p_hist}").json()
    assert ficha_hist["tratamientos"][0]["sesiones_atendidas"] == 0
    assert ficha_hist["tratamientos"][0]["ultima_cita"] is None


def test_pagina_fuera_de_rango_se_clampea_y_etapa_actual_no_pasa_del_total(mundo, conn):  # noqa: F811
    pro, pid, tid = treatment_with_last_visit(conn, 35)
    caso_id = followup.open_case(conn, "tratamiento_a_medias", pid, tratamiento_id=tid)
    assert caso_id is not None
    # Las llamadas cuentan como intentos (R7), pero etapa_actual nunca pasa del total de la cadencia
    for _ in range(5):
        followup.register_manual(conn, caso_id, "sin_respuesta", "No contestó")
    conn.commit()

    ficha = mundo.aux.get(f"{API}/pacientes/{pid}").json()
    etapa = ficha["tratamientos"][0]["siguiente_etapa"]
    assert etapa["etapa_actual"] == etapa["total_etapas"] == 3
    caso_out = next(c for c in ficha["casos"] if c["id"] == caso_id)
    assert caso_out["etapa_actual"] == 3

    # Página fuera de rango se clampea a total_paginas
    r = mundo.aux.get(f"{API}/pacientes/directorio", params={"pagina": 999, "por_pagina": 2})
    assert r.status_code == 200
    body = r.json()
    assert body["pagina"] == body["total_paginas"]
    assert len(body["items"]) >= 1

    # Caso agotado+escalado se cierra correctamente al registrar gestión manual con acepto
    followup.exhaust(conn, caso_id)
    followup.register_manual(conn, caso_id, "acepto", "Confirmó por teléfono")
    estado_final = conn.execute("select estado, escalado from caso_seguimiento where id=%s", (caso_id,)).fetchone()
    assert estado_final["estado"] == "reprogramado" and estado_final["escalado"] is False


def test_auditoria_editar_tratamiento_y_crear_paciente_guardan_paciente_id(mundo, conn):  # noqa: F811
    r_new = mundo.aux.post(f"{API}/pacientes", json={
        "nombres": "Elena", "apellidos": "Auditoría", "documento": "88776655",
        "celular": "3008877665", "consentimiento": True,
    })
    assert r_new.status_code == 201, r_new.text
    pid = r_new.json()["paciente_id"]

    r_t = mundo.aux.post(f"{API}/pacientes/{pid}/tratamientos", json={
        "profesional_id": mundo.pro1, "sesiones_previstas": 5, "tipo": "tratamiento",
    })
    assert r_t.status_code == 201, r_t.text
    tid = r_t.json()["id"]

    r_upd = mundo.aux.put(f"{API}/tratamientos/{tid}", json={"sesiones_previstas": 7, "estado": "activo"})
    assert r_upd.status_code == 200, r_upd.text

    aud_crear = conn.execute(
        "select paciente_id from auditoria_acceso where accion='crear_paciente' and paciente_id=%s", (pid,)
    ).fetchone()
    assert aud_crear is not None and aud_crear["paciente_id"] == pid

    aud_editar = conn.execute(
        "select paciente_id from auditoria_acceso where accion='editar_tratamiento' and paciente_id=%s", (pid,)
    ).fetchone()
    assert aud_editar is not None and aud_editar["paciente_id"] == pid


def test_dar_de_baja_excluye_de_flujos_activos_cierra_casos_y_anula_ofertas(mundo, conn):  # noqa: F811
    pro, p_baja, tid = treatment_with_last_visit(conn, 40)
    conn.execute("update paciente set nombres='Marcos', apellidos='BajaTest' where id=%s", (p_baja,))

    # Cita futura con otro profesional (viernes) + cupo liberado que le genera una oferta pendiente
    c_fut = book(conn, p_baja, mundo.pro1, at(4, "10:00"))
    cupo_id = slots.register_slot(conn, mundo.pro1, agenda.rng(at(2, "10:00"), 60), None, "cancelacion")
    assert cupo_id is not None
    oferta = conn.execute(
        "select id, estado from oferta_adelanto where cupo_id=%s and cita_id=%s", (cupo_id, c_fut)
    ).fetchone()
    assert oferta is not None and oferta["estado"] == "pendiente"
    # Abrir caso de seguimiento después de book() (que resuelve casos previos) para verificar que la baja lo anula
    caso_id = followup.open_case(conn, "tratamiento_a_medias", p_baja, tratamiento_id=tid)
    assert caso_id is not None
    conn.commit()

    # Especialista no puede dar de baja
    assert mundo.esp1.post(f"{API}/pacientes/{p_baja}/baja", json={}).status_code == 403

    # Con una cita por venir no se da de baja: quedaría ocupando el espacio sin recordatorios ni bandeja
    r = mundo.aux.post(f"{API}/pacientes/{p_baja}/baja", json={})
    assert r.status_code == 422 and "citas por venir" in r.json()["mensaje"], r.text
    assert conn.execute("select activo from paciente where id=%s", (p_baja,)).fetchone()["activo"] is True
    agenda.cancel(conn, c_fut, "auxiliar", "telefono")
    conn.commit()

    # Auxiliar da de baja lógica del sistema
    r = mundo.aux.post(f"{API}/pacientes/{p_baja}/baja", json={})
    assert r.status_code == 200, r.text
    assert r.json()["activo"] is False and r.json()["baja_sistema_en"] is not None

    # Sale del directorio activo y aparece en vista=bajas (subtipo_baja=sistema)
    dir_act = mundo.aux.get(f"{API}/pacientes/directorio", params={"por_pagina": 100}).json()
    assert all(x["id"] != p_baja for x in dir_act["items"])
    assert dir_act["resumen"]["bajas_sistema"] >= 1
    assert dir_act["resumen"]["total_bajas"] >= dir_act["resumen"]["bajas_sistema"]

    dir_bajas = mundo.aux.get(
        f"{API}/pacientes/directorio", params={"vista": "bajas", "subtipo_baja": "sistema", "por_pagina": 100}
    ).json()
    fila_baja = next((x for x in dir_bajas["items"] if x["id"] == p_baja), None)
    assert fila_baja is not None and fila_baja["activo"] is False and fila_baja["baja_sistema_en"] is not None

    # Excluido de reasignación (slots.candidates), riesgo, seguimientos y buscador rápido
    cupo = conn.execute("select * from cupo_liberado where id=%s", (cupo_id,)).fetchone()
    assert all(c["paciente_id"] != p_baja for c in slots.candidates(conn, cupo))
    assert all(x["paciente_id"] != p_baja for x in recovery.at_risk(conn))
    assert all(x["paciente_id"] != p_baja for x in bandejas.seguimientos(conn))
    assert all(x["id"] != p_baja for x in bandejas.find_patients(conn, "BajaTest"))

    # Caso abierto queda anulado y oferta pendiente queda anulada
    caso = conn.execute("select estado, escalado from caso_seguimiento where id=%s", (caso_id,)).fetchone()
    assert caso["estado"] == "anulado" and caso["escalado"] is False
    of_after = conn.execute("select estado from oferta_adelanto where id=%s", (oferta["id"],)).fetchone()
    assert of_after["estado"] == "anulada"

    # Mensajes automáticos no directos se omiten
    mid = messaging.send(conn, p_baja, "continuidad_tratamiento", {"caso_id": caso_id, "enlace": "http://ejemplo/p/1", "profesional": "la doctora Pérez"})
    assert conn.execute("select estado_entrega from mensaje where id=%s", (mid,)).fetchone()["estado_entrega"] == "omitido"

    # Auditoría registrada con paciente_id
    aud = conn.execute(
        "select paciente_id from auditoria_acceso where accion='dar_de_baja_paciente' and paciente_id=%s", (p_baja,)
    ).fetchone()
    assert aud is not None and aud["paciente_id"] == p_baja


def test_reactivar_paciente_manual_y_auto_al_identificar(mundo, conn):  # noqa: F811
    p1 = make_patient(conn, "Andrea", "Reactivable", doc="77001122", celular="+573007700112")
    p2 = make_patient(conn, "Bruno", "Autovuelve", doc="77112233", celular="+573007711223")
    conn.commit()

    # 404 para paciente inexistente
    assert mundo.aux.post(f"{API}/pacientes/999999/baja", json={}).status_code == 404
    assert mundo.aux.post(f"{API}/pacientes/999999/reactivar", json={}).status_code == 404

    # Dar de baja y reactivar manualmente a p1
    assert mundo.aux.post(f"{API}/pacientes/{p1}/baja", json={}).status_code == 200
    assert mundo.esp1.post(f"{API}/pacientes/{p1}/reactivar", json={}).status_code == 403
    r_re = mundo.aux.post(f"{API}/pacientes/{p1}/reactivar", json={})
    assert r_re.status_code == 200, r_re.text
    assert r_re.json() == {"activo": True, "baja_sistema_en": None}

    dir_act = mundo.aux.get(f"{API}/pacientes/directorio", params={"por_pagina": 100}).json()
    assert any(x["id"] == p1 and x["activo"] is True for x in dir_act["items"])
    aud_re = conn.execute(
        "select paciente_id from auditoria_acceso where accion='reactivar_paciente' and paciente_id=%s", (p1,)
    ).fetchone()
    assert aud_re is not None and aud_re["paciente_id"] == p1

    # Dar de baja a p2 y auto-reactivarlo al volver a identificarse en el portal público
    assert mundo.aux.post(f"{API}/pacientes/{p2}/baja", json={}).status_code == 200
    conn.commit()
    client = TestClient(app, follow_redirects=False)
    r_id = client.post("/agendar/identificar", data={"documento": "77112233", "celular": "3007711223"})
    assert r_id.status_code == 303 and r_id.headers["location"].startswith("/p/")

    p2_db = conn.execute("select activo, baja_sistema_en from paciente where id=%s", (p2,)).fetchone()
    assert p2_db["activo"] is True and p2_db["baja_sistema_en"] is None
    aud_auto = conn.execute(
        "select paciente_id from auditoria_acceso where accion='autoreactivar_paciente' and paciente_id=%s", (p2,)
    ).fetchone()
    assert aud_auto is not None and aud_auto["paciente_id"] == p2


def test_cerrar_tratamiento_anula_sus_seguimientos_y_tareas(mundo, conn):  # noqa: F811
    _, p, tid = treatment_with_last_visit(conn, 40)
    caso_id = followup.open_case(conn, "tratamiento_a_medias", p, tratamiento_id=tid)
    conn.commit()
    tareas = "select count(*) as n from tarea_programada where estado='pendiente' and (datos->>'caso_id')::bigint=%s"
    assert conn.execute(tareas, (caso_id,)).fetchone()["n"] > 0
    r = mundo.aux.put(f"{API}/tratamientos/{tid}", json={"estado": "abandonado"})
    assert r.status_code == 200, r.text
    assert conn.execute("select estado from caso_seguimiento where id=%s", (caso_id,)).fetchone()["estado"] == "anulado"
    assert conn.execute(tareas, (caso_id,)).fetchone()["n"] == 0


def test_directorio_no_contactar_no_sale_en_riesgo_y_busca_por_correo(mundo, conn):  # noqa: F811
    from estudia import pacientes

    _, p, _ = treatment_with_last_visit(conn, 40)
    conn.execute("update paciente set apellidos='RiesgoTest', correo='riesgo.test@ejemplo.com' where id=%s", (p,))
    conn.commit()
    fila = lambda: next(x for x in mundo.aux.get(f"{API}/pacientes/directorio",  # noqa: E731
                                                 params={"q": "riesgotest", "por_pagina": 100}).json()["items"] if x["id"] == p)
    assert fila()["estado_operativo"] == "en_riesgo"
    pacientes.no_contactar(conn, p, "fallecido", None, None)
    conn.commit()
    assert fila()["estado_operativo"] != "en_riesgo"
    # Buscar por correo, como en Agendar
    ids = [x["id"] for x in mundo.aux.get(f"{API}/pacientes/directorio", params={"q": "riesgo.test@ejemplo"}).json()["items"]]
    assert ids == [p]


def test_prospecto_no_tiene_tratamientos_y_baja_repetida_no_cambia_autor(mundo, conn):  # noqa: F811
    from estudia import pacientes

    prospecto = make_patient(conn, "Pro", "Specto")
    conn.execute("update paciente set etapa='prospecto', documento=null where id=%s", (prospecto,))
    conn.commit()
    r = mundo.aux.post(f"{API}/pacientes/{prospecto}/tratamientos", json={"profesional_id": mundo.pro1})
    assert r.status_code == 422, r.text

    p = make_patient(conn, "Baja", "Repetida")
    primero = conn.execute("select id from usuario order by id limit 1").fetchone()["id"]
    pacientes.dar_de_baja(conn, p, primero)
    antes = conn.execute("select baja_sistema_en, baja_sistema_por from paciente where id=%s", (p,)).fetchone()
    pacientes.dar_de_baja(conn, p, None)
    assert conn.execute("select baja_sistema_en, baja_sistema_por from paciente where id=%s", (p,)).fetchone() == antes


def test_buscar_pacientes_trae_dados_de_baja_marcados(mundo, conn):  # noqa: F811
    from estudia import pacientes

    p = make_patient(conn, "Vuelve", "BuscarBaja")
    pacientes.dar_de_baja(conn, p, None)
    conn.commit()
    filas = mundo.aux.get(f"{API}/pacientes", params={"q": "BuscarBaja"}).json()
    assert [(f["id"], f["activo"]) for f in filas] == [(p, False)]
