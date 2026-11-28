"""Pacientes: alta, segmentos de alto valor, progreso de tratamientos y directorio paginado."""
import math
from collections import defaultdict
from datetime import date, datetime

from . import clock, config, permisos
from .lifecycle import ALIVE


class DocumentoExistente(Exception):
    pass


class DatosInvalidos(Exception):
    pass


def create(conn, nombres: str, apellidos: str, documento: str, celular: str, consentimiento: bool) -> int:
    from .data import normalize_phone

    nombres, apellidos, documento = nombres.strip(), apellidos.strip(), "".join(ch for ch in documento if ch.isdigit())
    phone = normalize_phone(celular)
    if not nombres or not documento:
        raise DatosInvalidos("Faltan los nombres o el documento")
    if not phone:
        raise DatosInvalidos("El celular debe tener 10 dígitos y empezar por 3")
    if not consentimiento:
        raise DatosInvalidos("Se necesita la autorización del paciente para tratar sus datos")
    if conn.execute("select 1 from paciente where documento=%s", (documento,)).fetchone():
        raise DocumentoExistente("Ya existe un paciente con ese documento")
    now = clock.now(conn)
    return conn.execute(
        "insert into paciente(nombres, apellidos, documento, celular, consentimiento_en, creado_en) "
        "values (%s,%s,%s,%s,%s,%s) returning id", (nombres, apellidos, documento, phone, now, now)).fetchone()["id"]


def marcar_segmentos(conn, paciente_id: int, internacional: bool, deportista: bool, usuario_id: int | None) -> dict:
    """La recepción marca o desmarca los segmentos de alto valor (internacional, deportista). Su decisión manda: la
    importación ya no la cambia. Devuelve las marcas como quedaron."""
    return conn.execute(
        "update paciente set internacional=%s, deportista=%s, segmento_origen='recepcion', segmento_marcado_en=%s, "
        "segmento_marcado_por=%s where id=%s returning internacional, deportista, segmento_origen, segmento_marcado_en",
        (internacional, deportista, clock.now(conn), usuario_id, paciente_id)).fetchone()


def etiqueta_segmento(internacional: bool, deportista: bool) -> str:
    if internacional and deportista:
        return "ambos"
    if internacional:
        return "internacional"
    if deportista:
        return "deportista"
    return "regular"


def _resumen_citas(
    citas: list[dict], ahora: datetime
) -> tuple[list[datetime], datetime | None, date | None, int | None]:
    futuras = [
        c["rango"].lower
        for c in citas
        if c["estado"] in ALIVE and c["rango"] is not None and c["rango"].lower > ahora
    ]
    proxima_cita = min(futuras) if futuras else None
    hoy = ahora.date()
    pasadas = [
        c
        for c in citas
        if c["dia"] <= hoy
        and not (c["estado"] in ALIVE and c["rango"] is not None and c["rango"].lower > ahora)
    ]
    ultima_cita = max((c["dia"] for c in pasadas), default=None)
    dias_sin_cita = max(0, (hoy - ultima_cita).days) if ultima_cita is not None else None
    return futuras, proxima_cita, ultima_cita, dias_sin_cita


def _etapa_desde_caso(caso: dict, ahora: datetime, total_etapas: int) -> dict:
    raw_etapa = int(caso["intentos_count"] or 0)
    etapa_actual = min(raw_etapa, total_etapas) if total_etapas > 0 else raw_etapa
    if caso["escalado"] or caso["estado"] == "agotado":
        return {
            "tipo": "escalado",
            "etiqueta": "Requiere llamada de recepción",
            "fecha_objetivo": None,
            "faltan_horas": None,
            "faltan_dias": None,
            "atrasado_dias": None,
            "etapa_actual": etapa_actual,
            "total_etapas": total_etapas,
            "caso_id": caso["id"],
        }
    ejecutar_en = caso["tarea_ejecutar_en"]
    if ejecutar_en is not None:
        diff_h = max(0, round((ejecutar_en - ahora).total_seconds() / 3600))
        if caso["tarea_tipo"] == "intento_seguimiento":
            datos = caso["tarea_datos"] or {}
            num = int(datos.get("numero", etapa_actual + 1))
            etiqueta = f"Intento {num} de {total_etapas}"
        else:
            etiqueta = "Escalamiento a llamada"
        return {
            "tipo": "caso_abierto",
            "etiqueta": etiqueta,
            "fecha_objetivo": ejecutar_en,
            "faltan_horas": diff_h,
            "faltan_dias": diff_h // 24,
            "atrasado_dias": None,
            "etapa_actual": etapa_actual,
            "total_etapas": total_etapas,
            "caso_id": caso["id"],
        }
    return {
        "tipo": "caso_abierto",
        "etiqueta": f"Seguimiento abierto ({etapa_actual} de {total_etapas})",
        "fecha_objetivo": None,
        "faltan_horas": None,
        "faltan_dias": None,
        "atrasado_dias": None,
        "etapa_actual": etapa_actual,
        "total_etapas": total_etapas,
        "caso_id": caso["id"],
    }


def _etapa_proxima_cita(proxima_cita: datetime, ahora: datetime) -> dict:
    diff_h = max(0, round((proxima_cita - ahora).total_seconds() / 3600))
    return {
        "tipo": "proxima_cita",
        "etiqueta": "Próxima cita agendada",
        "fecha_objetivo": proxima_cita,
        "faltan_horas": diff_h,
        "faltan_dias": diff_h // 24,
        "atrasado_dias": None,
        "etapa_actual": None,
        "total_etapas": None,
        "caso_id": None,
    }


def _calcular_siguiente_etapa(
    trat: dict,
    caso: dict | None,
    proxima_cita: datetime | None,
    ultima_cita: date | None,
    ahora: datetime,
    umbral: int,
    total_etapas: int,
) -> dict | None:
    if caso is not None:
        return _etapa_desde_caso(caso, ahora, total_etapas)
    if proxima_cita is not None:
        return _etapa_proxima_cita(proxima_cita, ahora)
    if trat["estado"] == "activo" and ultima_cita is not None:
        dias_sin = (ahora.date() - ultima_cita).days
        if dias_sin > umbral:
            return {
                "tipo": "en_riesgo",
                "etiqueta": f"{dias_sin} días sin cita",
                "fecha_objetivo": None,
                "faltan_horas": None,
                "faltan_dias": None,
                "atrasado_dias": None,
                "etapa_actual": None,
                "total_etapas": None,
                "caso_id": None,
            }
        restan = max(0, umbral - dias_sin)
        return {
            "tipo": "proximo_seguimiento",
            "etiqueta": "Seguimiento de continuidad",
            "fecha_objetivo": None,
            "faltan_horas": None,
            "faltan_dias": restan,
            "atrasado_dias": None,
            "etapa_actual": None,
            "total_etapas": None,
            "caso_id": None,
        }
    if trat["estado"] == "finalizado":
        return {
            "tipo": "finalizado",
            "etiqueta": "Tratamiento finalizado",
            "fecha_objetivo": None,
            "faltan_horas": None,
            "faltan_dias": None,
            "atrasado_dias": None,
            "etapa_actual": None,
            "total_etapas": None,
            "caso_id": None,
        }
    return None


def _cargar_contexto_tratamientos(conn, paciente_ids: list[int] | None, ahora: datetime):
    umbral = int(config.get(conn, "dias_riesgo"))
    total_etapas = len(config.get(conn, "cadencia_seguimiento_dias"))

    filtro_t = "where t.paciente_id = any(%s)" if paciente_ids is not None else ""
    args_t = (paciente_ids,) if paciente_ids is not None else ()
    tratamientos = conn.execute(
        f"select t.id, t.paciente_id, t.profesional_id, t.tipo, t.sesiones_previstas, t.estado, t.generado_en, "
        f"pr.nombre as profesional, pr.especialidad "
        f"from tratamiento t join profesional pr on pr.id = t.profesional_id {filtro_t} "
        f"order by (t.estado = 'activo') desc, t.generado_en desc, t.id desc",
        args_t,
    ).fetchall()

    filtro_c = "where c.paciente_id = any(%s)" if paciente_ids is not None else ""
    citas = conn.execute(
        f"select c.id, c.paciente_id, c.profesional_id, c.tratamiento_id, c.dia, c.rango, c.estado, "
        f"s.nombre as servicio "
        f"from cita c join servicio s on s.id = c.servicio_id {filtro_c}",
        args_t,
    ).fetchall()

    filtro_cs = "and cs.paciente_id = any(%s)" if paciente_ids is not None else ""
    casos = conn.execute(
        f"""
        with intento_agg as (
            select caso_id, count(*) as intentos_count
            from intento
            where canal = 'automatico'
            group by caso_id
        ),
        tarea_agg as (
            select distinct on ((datos->>'caso_id'))
                   (datos->>'caso_id') as caso_id_txt,
                   tipo as tarea_tipo,
                   ejecutar_en as tarea_ejecutar_en,
                   datos as tarea_datos
            from tarea_programada
            where estado = 'pendiente'
              and tipo in ('intento_seguimiento', 'agotar_caso')
              and (datos->>'caso_id') is not null
            order by (datos->>'caso_id'), ejecutar_en asc
        )
        select cs.id, cs.tipo, cs.paciente_id, cs.cita_id, cs.tratamiento_id, cs.estado, cs.escalado, cs.abierto_en,
               coalesce(ia.intentos_count, 0) as intentos_count,
               case when cs.estado = 'abierto' then ta.tarea_tipo end as tarea_tipo,
               case when cs.estado = 'abierto' then ta.tarea_ejecutar_en end as tarea_ejecutar_en,
               case when cs.estado = 'abierto' then ta.tarea_datos end as tarea_datos
        from caso_seguimiento cs
        left join intento_agg ia on ia.caso_id = cs.id
        left join tarea_agg ta on ta.caso_id_txt = cs.id::text
        where (cs.estado = 'abierto' or (cs.estado = 'agotado' and cs.escalado))
          {filtro_cs}
        order by cs.escalado desc, (cs.estado = 'abierto') desc, cs.abierto_en asc
        """,
        args_t,
    ).fetchall()

    trats_por_p: dict[int, list[dict]] = defaultdict(list)
    for t in tratamientos:
        trats_por_p[t["paciente_id"]].append(t)

    citas_por_p: dict[int, list[dict]] = defaultdict(list)
    for c in citas:
        citas_por_p[c["paciente_id"]].append(c)

    casos_por_p: dict[int, list[dict]] = defaultdict(list)
    for cs in casos:
        casos_por_p[cs["paciente_id"]].append(cs)

    progreso_por_p: dict[int, list[dict]] = {}
    for pid, trats_p in trats_por_p.items():
        citas_p = citas_por_p.get(pid, [])
        casos_p = casos_por_p.get(pid, [])
        primario_por_pro: dict[int, int] = {}
        for t in trats_p:
            primario_por_pro.setdefault(t["profesional_id"], t["id"])

        items_p = []
        for idx, t in enumerate(trats_p):
            directas = [c for c in citas_p if c["tratamiento_id"] == t["id"]]
            sin_tid = (
                [
                    c
                    for c in citas_p
                    if c["tratamiento_id"] is None
                    and c["profesional_id"] == t["profesional_id"]
                    and c["dia"] >= t["generado_en"]
                ]
                if primario_por_pro.get(t["profesional_id"]) == t["id"]
                else []
            )
            citas_t = directas + sin_tid
            cita_ids_t = {c["id"] for c in citas_t}

            sesiones_atendidas = sum(1 for c in citas_t if c["estado"] == "atendida")
            previstas = t["sesiones_previstas"]
            porcentaje = (
                min(100, round(sesiones_atendidas * 100 / previstas))
                if (previstas is not None and previstas > 0)
                else None
            )

            futuras, proxima_cita, ultima_cita, dias_sin_cita = _resumen_citas(citas_t, ahora)

            if citas_t:
                ultima_por_fecha = max(citas_t, key=lambda c: (c["dia"], c["id"]))
                nombre_trat = ultima_por_fecha["servicio"]
            else:
                nombre_trat = t["especialidad"] or "Plan de tratamiento"

            caso_t = next((cs for cs in casos_p if cs["tratamiento_id"] == t["id"]), None)
            if caso_t is None and cita_ids_t:
                caso_t = next((cs for cs in casos_p if cs["cita_id"] in cita_ids_t), None)
            if caso_t is None and idx == 0:
                caso_t = next(
                    (cs for cs in casos_p if cs["tratamiento_id"] is None and cs["tipo"] == "tratamiento_a_medias"),
                    None,
                )

            siguiente = _calcular_siguiente_etapa(t, caso_t, proxima_cita, ultima_cita, ahora, umbral, total_etapas)
            items_p.append({
                "id": t["id"],
                "tipo": t["tipo"],
                "nombre": nombre_trat,
                "profesional_id": t["profesional_id"],
                "profesional": t["profesional"],
                "estado": t["estado"],
                "generado_en": t["generado_en"],
                "sesiones_atendidas": sesiones_atendidas,
                "sesiones_previstas": previstas,
                "porcentaje": porcentaje,
                "citas_futuras": len(futuras),
                "cancelaciones": sum(1 for c in citas_t if c["estado"] == "cancelada"),
                "inasistencias": sum(1 for c in citas_t if c["estado"] == "no_asistio"),
                "ultima_cita": ultima_cita,
                "proxima_cita": proxima_cita,
                "dias_sin_cita": dias_sin_cita,
                "siguiente_etapa": siguiente,
            })
        progreso_por_p[pid] = items_p

    return progreso_por_p, citas_por_p, casos_por_p, umbral, total_etapas


def progreso_tratamientos(conn, paciente_id: int, ahora: datetime | None = None) -> list[dict]:
    """Devuelve los tratamientos del paciente con progreso de sesiones y siguiente etapa de seguimiento."""
    ahora = ahora or clock.now(conn)
    progreso, _, _, _, _ = _cargar_contexto_tratamientos(conn, [paciente_id], ahora)
    return progreso.get(paciente_id, [])


_PRIORIDAD_ETAPA = {
    "escalado": 0,
    "caso_abierto": 1,
    "en_riesgo": 2,
    "proxima_cita": 3,
    "proximo_seguimiento": 4,
    "finalizado": 5,
}
_URGENCIA_OPERATIVA = {
    "en_riesgo": 0,
    "en_seguimiento": 1,
    "con_cita": 2,
    "al_dia": 3,
    "baja": 4,
    "sin_plan": 5,
    "finalizado": 6,
}


def _elegir_tratamiento_principal(trats: list[dict], profesional_id: int | None = None) -> dict | None:
    if not trats:
        return None
    candidatos = [t for t in trats if t["profesional_id"] == profesional_id] if profesional_id is not None else []
    pool = candidatos or trats
    return min(
        pool,
        key=lambda t: (
            0 if t["estado"] == "activo" else 1,
            _PRIORIDAD_ETAPA.get(t["siguiente_etapa"]["tipo"], 9) if t["siguiente_etapa"] else 8,
            -t["generado_en"].toordinal(),
            -t["id"],
        ),
    )


def _resumen_tratamiento(t: dict | None) -> dict | None:
    if t is None:
        return None
    return {
        "id": t["id"],
        "tipo": t["tipo"],
        "nombre": t["nombre"],
        "profesional_id": t["profesional_id"],
        "profesional": t["profesional"],
        "estado": t["estado"],
        "sesiones_atendidas": t["sesiones_atendidas"],
        "sesiones_previstas": t["sesiones_previstas"],
        "porcentaje": t["porcentaje"],
        "ultima_cita": t["ultima_cita"],
        "proxima_cita": t["proxima_cita"],
        "dias_sin_cita": t["dias_sin_cita"],
    }


def dar_de_baja(conn, paciente_id: int, usuario_id: int | None) -> dict | None:
    """Baja lógica reversible: saca al paciente de flujos activos, cierra casos abiertos y anula ofertas pendientes."""
    from . import slots

    now = clock.now(conn)
    row = conn.execute(
        "update paciente set activo=false, baja_sistema_en=coalesce(baja_sistema_en, %s), baja_sistema_por=%s "
        "where id=%s returning activo, baja_sistema_en",
        (now, usuario_id, paciente_id),
    ).fetchone()
    if row is None:
        return None
    conn.execute(
        "update caso_seguimiento set estado='anulado', escalado=false, "
        "cerrado_en=coalesce(cerrado_en, %s), cerrado_por=coalesce(cerrado_por, %s) "
        "where paciente_id=%s and (estado='abierto' or (estado='agotado' and escalado))",
        (now, usuario_id, paciente_id),
    )
    cupos = conn.execute(
        "update oferta_adelanto o set estado='anulada', respondida_en=%s "
        "from cita c where c.id = o.cita_id and c.paciente_id=%s and o.estado='pendiente' "
        "returning o.cupo_id",
        (now, paciente_id),
    ).fetchall()
    for cupo_id in {r["cupo_id"] for r in cupos}:
        slots.next_offer(conn, cupo_id)
    return {"activo": False, "baja_sistema_en": row["baja_sistema_en"]}


def reactivar(conn, paciente_id: int, usuario_id: int | None = None) -> dict | None:
    """Revierte la baja lógica del sistema dejando al paciente nuevamente activo."""
    row = conn.execute(
        "update paciente set activo=true, baja_sistema_en=null, baja_sistema_por=null "
        "where id=%s returning activo, baja_sistema_en",
        (paciente_id,),
    ).fetchone()
    if row is None:
        return None
    return {"activo": True, "baja_sistema_en": None}


def listar_directorio(
    conn,
    *,
    q: str | None = None,
    segmento: str = "todos",
    estado: str = "todos",
    profesional_id: int | None = None,
    orden: str = "prioridad",
    vista: str = "activos",
    subtipo_baja: str = "todos",
    pagina: int = 1,
    por_pagina: int = 20,
) -> dict:
    """Directorio paginado de pacientes con segmentos, estado operativo, progreso de tratamiento y resumen global."""
    from .bandejas import _sin_tildes

    ahora = clock.now(conn)
    pacientes_rows = conn.execute(
        "select p.id, p.nombres, p.apellidos, p.documento, p.celular, p.acepta_mensajes, "
        "p.activo, p.baja_sistema_en, "
        "p.internacional, p.deportista, p.responsable_id, "
        "trim(coalesce(r.nombres, '') || ' ' || coalesce(r.apellidos, '')) as responsable_nombre "
        "from paciente p left join paciente r on r.id = p.responsable_id"
    ).fetchall()

    progreso_por_p, citas_por_p, casos_por_p, umbral, total_etapas = _cargar_contexto_tratamientos(conn, None, ahora)

    filas = []
    for p in pacientes_rows:
        pid = p["id"]
        trats_p = progreso_por_p.get(pid, [])
        citas_p = citas_por_p.get(pid, [])
        casos_p = casos_por_p.get(pid, [])

        _, proxima_cita_p, _, dias_sin_p = _resumen_citas(citas_p, ahora)

        tiene_seguimiento = bool(casos_p)
        tiene_cita_proxima = proxima_cita_p is not None
        en_riesgo = any(
            t["estado"] == "activo"
            and t["citas_futuras"] == 0
            and t["ultima_cita"] is not None
            and (ahora.date() - t["ultima_cita"]).days > umbral
            for t in trats_p
        )
        tiene_activo = any(t["estado"] == "activo" for t in trats_p)
        solo_finalizados = bool(trats_p) and not tiene_activo and any(t["estado"] == "finalizado" for t in trats_p)
        sin_tratamiento = len(trats_p) == 0

        if not p["activo"]:
            estado_operativo = "baja"
        elif tiene_seguimiento:
            estado_operativo = "en_seguimiento"
        elif en_riesgo:
            estado_operativo = "en_riesgo"
        elif not p["acepta_mensajes"]:
            estado_operativo = "baja"
        elif tiene_cita_proxima:
            estado_operativo = "con_cita"
        elif tiene_activo:
            estado_operativo = "al_dia"
        elif solo_finalizados:
            estado_operativo = "finalizado"
        else:
            estado_operativo = "sin_plan"

        trat_principal = _elegir_tratamiento_principal(trats_p, profesional_id)
        siguiente = trat_principal["siguiente_etapa"] if trat_principal else None
        if casos_p and (siguiente is None or siguiente["tipo"] not in ("escalado", "caso_abierto")):
            siguiente = _etapa_desde_caso(casos_p[0], ahora, total_etapas)
        elif siguiente is None and proxima_cita_p is not None:
            siguiente = _etapa_proxima_cita(proxima_cita_p, ahora)

        pros_paciente = {t["profesional_id"] for t in trats_p} | {c["profesional_id"] for c in citas_p}
        filas.append({
            "id": pid,
            "nombres": p["nombres"],
            "apellidos": p["apellidos"],
            "documento": p["documento"],
            "celular": p["celular"],
            "acepta_mensajes": p["acepta_mensajes"],
            "activo": p["activo"],
            "baja_sistema_en": p["baja_sistema_en"],
            "internacional": p["internacional"],
            "deportista": p["deportista"],
            "segmento": etiqueta_segmento(p["internacional"], p["deportista"]),
            "responsable": (
                {"id": p["responsable_id"], "nombre": p["responsable_nombre"]}
                if p["responsable_id"] is not None
                else None
            ),
            "estado_operativo": estado_operativo,
            "cambios_fecha": sum(1 for c in citas_p if c["estado"] == "reprogramada"),
            "tratamiento": _resumen_tratamiento(trat_principal),
            "siguiente_etapa": siguiente,
            "_en_riesgo": en_riesgo,
            "_en_seguimiento": tiene_seguimiento,
            "_con_cita_proxima": tiene_cita_proxima,
            "_tiene_activo": tiene_activo,
            "_finalizado": solo_finalizados,
            "_sin_tratamiento": sin_tratamiento,
            "_profesionales": pros_paciente,
            "_dias_sin_cita": (
                trat_principal["dias_sin_cita"]
                if trat_principal and trat_principal["dias_sin_cita"] is not None
                else dias_sin_p
            ),
            "_proxima_cita": proxima_cita_p,
        })

    activos = [r for r in filas if r["activo"]]
    bajas_sistema = sum(1 for r in filas if not r["activo"])
    dados_de_baja_msg = sum(1 for r in activos if not r["acepta_mensajes"])
    resumen = {
        "todos": len(activos),
        "alto_valor": sum(1 for r in activos if r["internacional"] or r["deportista"]),
        "internacionales": sum(1 for r in activos if r["internacional"]),
        "deportistas": sum(1 for r in activos if r["deportista"]),
        "regulares": sum(1 for r in activos if not r["internacional"] and not r["deportista"]),
        "en_riesgo": sum(1 for r in activos if r["_en_riesgo"]),
        "en_seguimiento": sum(1 for r in activos if r["_en_seguimiento"]),
        "con_cita_proxima": sum(1 for r in activos if r["_con_cita_proxima"]),
        "dados_de_baja": dados_de_baja_msg,
        "bajas_sistema": bajas_sistema,
        "total_bajas": bajas_sistema + dados_de_baja_msg,
    }

    if vista == "bajas":
        if subtipo_baja == "sistema":
            filtrados = [r for r in filas if not r["activo"]]
        elif subtipo_baja == "mensajes":
            filtrados = [r for r in filas if r["activo"] and not r["acepta_mensajes"]]
        else:
            filtrados = [r for r in filas if (not r["activo"]) or (not r["acepta_mensajes"])]
    else:
        filtrados = list(activos)

    if q and q.strip():
        palabras = _sin_tildes(q).split()[:6]
        if palabras:
            filtrados = [
                r
                for r in filtrados
                if all(
                    w in _sin_tildes(f"{r['nombres']} {r['apellidos']}")
                    or w in (r["documento"] or "").lower()
                    or w in (r["celular"] or "").lower()
                    for w in palabras
                )
            ]

    if segmento == "alto_valor":
        filtrados = [r for r in filtrados if r["internacional"] or r["deportista"]]
    elif segmento == "internacional":
        filtrados = [r for r in filtrados if r["internacional"]]
    elif segmento == "deportista":
        filtrados = [r for r in filtrados if r["deportista"]]
    elif segmento == "regular":
        filtrados = [r for r in filtrados if not r["internacional"] and not r["deportista"]]

    if estado == "con_cita_proxima":
        filtrados = [r for r in filtrados if r["_con_cita_proxima"]]
    elif estado == "en_seguimiento":
        filtrados = [r for r in filtrados if r["_en_seguimiento"]]
    elif estado == "en_riesgo":
        filtrados = [r for r in filtrados if r["_en_riesgo"]]
    elif estado == "tratamiento_activo":
        filtrados = [r for r in filtrados if r["_tiene_activo"]]
    elif estado == "finalizado":
        filtrados = [r for r in filtrados if r["_finalizado"]]
    elif estado == "sin_tratamiento":
        filtrados = [r for r in filtrados if r["_sin_tratamiento"]]
    elif estado == "dados_de_baja":
        filtrados = [r for r in filtrados if not r["acepta_mensajes"]]

    if profesional_id is not None:
        filtrados = [r for r in filtrados if profesional_id in r["_profesionales"]]

    if orden == "nombre":
        filtrados.sort(key=lambda r: (_sin_tildes(r["apellidos"]), _sin_tildes(r["nombres"]), r["id"]))
    elif orden == "dias_sin_cita":
        filtrados.sort(
            key=lambda r: (
                0 if r["_dias_sin_cita"] is not None else 1,
                -(r["_dias_sin_cita"] or 0),
                _sin_tildes(r["apellidos"]),
                _sin_tildes(r["nombres"]),
                r["id"],
            )
        )
    elif orden == "proxima_cita":
        filtrados.sort(
            key=lambda r: (
                0 if r["_proxima_cita"] is not None else 1,
                r["_proxima_cita"].timestamp() if r["_proxima_cita"] is not None else 0,
                _sin_tildes(r["apellidos"]),
                _sin_tildes(r["nombres"]),
                r["id"],
            )
        )
    elif vista == "bajas":
        filtrados.sort(
            key=lambda r: (
                0 if not r["activo"] else 1,
                0 if r["baja_sistema_en"] is not None else 1,
                -(r["baja_sistema_en"].timestamp()) if r["baja_sistema_en"] is not None else 0,
                _sin_tildes(r["apellidos"]),
                _sin_tildes(r["nombres"]),
                r["id"],
            )
        )
    else:  # prioridad
        filtrados.sort(
            key=lambda r: (
                0 if (r["internacional"] or r["deportista"]) else 1,
                _URGENCIA_OPERATIVA.get(r["estado_operativo"], 9),
                _sin_tildes(r["apellidos"]),
                _sin_tildes(r["nombres"]),
                r["id"],
            )
        )

    total = len(filtrados)
    total_paginas = max(1, math.ceil(total / por_pagina))
    pagina = min(pagina, total_paginas)
    inicio = (pagina - 1) * por_pagina
    pagina_items = [
        {k: v for k, v in r.items() if not k.startswith("_")}
        for r in filtrados[inicio : inicio + por_pagina]
    ]
    return {
        "items": pagina_items,
        "total": total,
        "pagina": pagina,
        "por_pagina": por_pagina,
        "total_paginas": total_paginas,
        "resumen": resumen,
    }


def crear_tratamiento(
    conn,
    paciente_id: int,
    profesional_id: int,
    *,
    tipo: str = "tratamiento",
    sesiones_previstas: int | None = None,
) -> dict:
    if not conn.execute("select 1 from paciente where id=%s", (paciente_id,)).fetchone():
        raise permisos.NoExiste("No existe ese paciente")
    if not conn.execute("select 1 from profesional where id=%s and activo", (profesional_id,)).fetchone():
        raise permisos.NoExiste("No existe ese profesional activo")
    if tipo not in ("diagnostico", "tratamiento"):
        raise DatosInvalidos("Tipo de tratamiento inválido")
    if sesiones_previstas is not None and sesiones_previstas < 1:
        raise DatosInvalidos("Las sesiones previstas deben ser al menos 1")
    hoy = clock.now(conn).date()
    return conn.execute(
        "insert into tratamiento(paciente_id, profesional_id, tipo, sesiones_previstas, estado, generado_en) "
        "values (%s,%s,%s,%s,'activo',%s) "
        "returning id, paciente_id, profesional_id, tipo, sesiones_previstas, estado, generado_en",
        (paciente_id, profesional_id, tipo, sesiones_previstas, hoy),
    ).fetchone()


def actualizar_tratamiento(
    conn,
    tratamiento_id: int,
    *,
    sesiones_previstas: int | None = None,
    actualizar_sesiones: bool = False,
    estado: str | None = None,
) -> dict:
    actual = conn.execute(
        "select id, paciente_id, profesional_id, tipo, sesiones_previstas, estado, generado_en "
        "from tratamiento where id=%s",
        (tratamiento_id,),
    ).fetchone()
    if actual is None:
        raise permisos.NoExiste("No existe ese tratamiento")
    nuevo_estado = actual["estado"] if estado is None else estado
    if nuevo_estado not in ("activo", "finalizado", "abandonado"):
        raise DatosInvalidos("Estado de tratamiento inválido")
    nuevas_sesiones = sesiones_previstas if actualizar_sesiones else actual["sesiones_previstas"]
    if nuevas_sesiones is not None and nuevas_sesiones < 1:
        raise DatosInvalidos("Las sesiones previstas deben ser al menos 1")
    return conn.execute(
        "update tratamiento set sesiones_previstas=%s, estado=%s where id=%s "
        "returning id, paciente_id, profesional_id, tipo, sesiones_previstas, estado, generado_en",
        (nuevas_sesiones, nuevo_estado, tratamiento_id),
    ).fetchone()
