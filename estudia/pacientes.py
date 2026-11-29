"""Pacientes: alta (PRD #2 §6.2), prospectos, reglas de contacto, segmentos de alto valor, progreso de tratamientos,
directorio paginado y baja lógica del sistema."""
import math
import re
from collections import defaultdict
from datetime import date, datetime

from . import clock, config, permisos
from .lifecycle import ALIVE

CELULAR_INVALIDO = "Celular no válido"


def normalizar_celular(raw, pais: str = "CO") -> str | None:
    """El único normalizador de celulares (R8). Un celular colombiano de 10 dígitos que empieza por 3 (con o sin 57) pasa a
    `+573XXXXXXXXX`; un número con `+` es E.164 (8 a 15 dígitos, sin 0 inicial); lo demás no es válido (None).
    Los dígitos del resultado son los mismos con los que se de-duplican los prospectos
    (`regexp_replace(celular, '\\D', '', 'g')`)."""
    if raw is None:
        return None
    texto = str(raw).strip()
    if re.fullmatch(r"\d+\.0", texto):  # '3001234567.0' (Excel)
        texto = texto[:-2]
    digitos = "".join(ch for ch in texto if ch.isdigit())
    if not digitos:
        return None
    if texto.startswith("+"):
        if digitos.startswith("57"):
            return "+" + digitos if len(digitos) == 12 and digitos[2] == "3" else None
        return "+" + digitos if 8 <= len(digitos) <= 15 and digitos[0] != "0" else None
    if pais == "CO":
        if len(digitos) == 10 and digitos[0] == "3":
            return "+57" + digitos
        if len(digitos) == 12 and digitos.startswith("573"):
            return "+" + digitos
    return None


class DocumentoExistente(Exception):
    pass


class DatosInvalidos(Exception):
    pass


def create(conn, nombres: str, apellidos: str, documento: str, celular: str, consentimiento: bool) -> int:
    nombres, apellidos, documento = nombres.strip(), apellidos.strip(), "".join(ch for ch in documento if ch.isdigit())
    phone = normalizar_celular(celular)
    if not nombres or not documento:
        raise DatosInvalidos("Faltan los nombres o el documento")
    if not phone:
        raise DatosInvalidos(CELULAR_INVALIDO)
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


# ----------------------------------------------------------------- prospectos (docs/adr/0010-prospectos-sin-documento.md)

def es_prospecto(p: dict) -> bool:
    return p.get("etapa") == "prospecto"


def _digitos_candidatos(celular: str | None) -> list[str]:
    """Los dígitos con que puede estar guardado ese celular: tal cual lo escribieron, normalizado y, si es colombiano,
    sin el 57 (los prospectos guardan lo que escribieron)."""
    crudo = "".join(ch for ch in (celular or "") if ch.isdigit())
    norm = "".join(ch for ch in (normalizar_celular(celular) or "") if ch.isdigit())
    return sorted({d for d in (crudo, norm, norm[2:] if norm.startswith("57") else "") if d})


def buscar_por_contacto(conn, correo: str | None, celular: str | None) -> tuple[dict | None, bool]:
    """La persona que ya tiene ese correo (sin importar mayúsculas) o, si no, ese WhatsApp (por sus dígitos). Devuelve
    (paciente, por_correo). Entre los que comparten celular (un hogar) se prefiere al responsable, no al familiar."""
    if correo:
        p = conn.execute("select * from paciente where lower(correo)=lower(%s) order by (responsable_id is null) desc, id "
                         "limit 1", (correo,)).fetchone()
        if p:
            return p, True
    candidatos = _digitos_candidatos(celular)
    if candidatos:
        p = conn.execute("select * from paciente where regexp_replace(celular, '\\D', '', 'g') = any(%s) "
                         "order by (responsable_id is null) desc, id limit 1", (candidatos,)).fetchone()
        if p:
            return p, False
    return None, False


def atender_solicitud(conn, *, nombre: str, correo: str | None, celular: str | None) -> tuple[int, bool]:
    """El paciente al que se asocia una solicitud del sitio: el que ya existe con ese correo o WhatsApp (un paciente con
    documento no cambia de etapa ni de datos) o un prospecto nuevo, con el segmento internacional y sin autorización de mensajes automáticos (no la dio). Devuelve
    (paciente_id, por_correo). Nunca se completan los datos de quien ya existe: así quien escribe con el correo o el WhatsApp
    de otra persona no puede cambiárselos."""
    existente, por_correo = buscar_por_contacto(conn, correo, celular)
    if existente:
        return existente["id"], por_correo
    from . import config
    now = clock.now(conn)
    pid = conn.execute(
        "insert into paciente(nombres, apellidos, correo, celular, etapa, consentimiento_en, consentimiento_version, creado_en, "
        "internacional, segmento_origen, segmento_marcado_en, acepta_mensajes, celular_estado) "
        "values (%s,'',%s,%s,'prospecto',%s,%s,%s,true,'sitio_web',%s,false,%s) "
        "returning id", (nombre, correo or None, celular or None, now, config.get(conn, "consentimiento_version"), now, now,
                         "invalido" if celular and not normalizar_celular(celular) else "sin_verificar")
    ).fetchone()["id"]
    return pid, bool(correo)


def completar_documento(conn, paciente_id: int, documento: str, celular: str | None = None) -> dict | None:
    """La recepción le pone el documento (y, si hace falta, el celular) a un prospecto: pasa a paciente. None si no existe;
    DocumentoExistente si otro paciente del negocio ya tiene ese documento."""
    p = conn.execute("select * from paciente where id=%s", (paciente_id,)).fetchone()
    if p is None:
        return None
    if not es_prospecto(p):
        raise DatosInvalidos("Esa persona ya es paciente")
    documento = "".join(ch for ch in documento if ch.isdigit())
    if not documento:
        raise DatosInvalidos("Escribe el documento")
    phone, estado = p["celular"], None
    if celular and celular.strip():
        phone = normalizar_celular(celular)
        if phone is None:
            raise DatosInvalidos(CELULAR_INVALIDO)
        estado = "sin_verificar"
    if conn.execute("select 1 from paciente where documento=%s and id<>%s", (documento, paciente_id)).fetchone():
        raise DocumentoExistente("Ya existe un paciente con ese documento")
    if not phone:
        raise DatosInvalidos("Para atenderlo en la clínica hace falta su celular")
    return conn.execute(
        "update paciente set documento=%s, celular=%s, etapa='paciente', celular_estado=coalesce(%s, celular_estado) "
        "where id=%s returning id, etapa, documento, celular", (documento, phone, estado, paciente_id)).fetchone()


# ----------------------------------------------------------------- no contactar (docs/prd-respuestas-clinica.md, R6)

MOTIVOS_NO_CONTACTAR = ("queja", "cobro", "fallecido", "otro")
ETIQUETA_NO_CONTACTAR = {"queja": "Queja activa", "cobro": "Cobro jurídico", "fallecido": "Fallecido", "otro": "No contactar"}
# Fragmento para las consultas que arman listas de trabajo o envíos automáticos (alias `p` de `paciente`).
SQL_CONTACTABLE = "p.no_contactar is null and p.activo"
SQL_NO_FALLECIDO = "p.no_contactar is distinct from 'fallecido'"


def contactable(conn, paciente_id: int) -> bool:
    """¿Se le puede escribir o llamar por iniciativa de la clínica? Gancho para recuperación, controles, planes y ofertas."""
    r = conn.execute("select no_contactar, activo from paciente where id=%s", (paciente_id,)).fetchone()
    return r is not None and r["no_contactar"] is None and r["activo"]


def bloquea_mensaje(p: dict, directo: bool) -> bool:
    """`fallecido` no recibe nada; con otra marca solo salen las respuestas directas a lo que la persona acaba de hacer."""
    motivo = p.get("no_contactar")
    return motivo == "fallecido" or (motivo is not None and not directo)


def celular_usable(p: dict) -> bool:
    return bool(p.get("celular")) and p.get("celular_estado", "sin_verificar") in ("sin_verificar", "valido")


def no_contactar(conn, paciente_id: int, motivo: str, nota: str | None, usuario_id: int | None) -> dict | None:
    """Marca al paciente como "No contactar". Cierra como `anulado` sus casos de seguimiento abiertos. None si no existe."""
    if motivo not in MOTIVOS_NO_CONTACTAR:
        raise DatosInvalidos("Elige un motivo válido")
    nota = (nota or "").strip()[:200] or None
    now = clock.now(conn)
    r = conn.execute(
        "update paciente set no_contactar=%s, no_contactar_en=%s, no_contactar_por=%s, no_contactar_nota=%s where id=%s "
        "returning id, no_contactar, no_contactar_en, no_contactar_nota", (motivo, now, usuario_id, nota, paciente_id)).fetchone()
    if r is None:
        return None
    conn.execute("update caso_seguimiento set estado='anulado', cerrado_en=%s, cerrado_por=%s "
                 "where paciente_id=%s and estado='abierto'", (now, usuario_id, paciente_id))
    return r


def quitar_no_contactar(conn, paciente_id: int) -> dict | None:
    return conn.execute(
        "update paciente set no_contactar=null, no_contactar_en=null, no_contactar_por=null, no_contactar_nota=null "
        "where id=%s returning id, no_contactar, no_contactar_en, no_contactar_nota", (paciente_id,)).fetchone()


# ----------------------------------------------------------------- celular utilizable (docs/prd-respuestas-clinica.md, R8)

def hogar_del_celular(conn, paciente_id: int) -> list[int]:
    from . import familia
    return familia.hogar(conn, paciente_id)[1]


def cambiar_celular(conn, paciente_id: int, celular: str) -> dict | None:
    """La recepción corrige el celular. Se normaliza (DatosInvalidos si no sirve); queda `sin_verificar` y lo hereda el hogar que
    compartía el número anterior. None si el paciente no existe."""
    nuevo = normalizar_celular(celular)
    if nuevo is None:
        raise DatosInvalidos(CELULAR_INVALIDO)
    p = conn.execute("select celular from paciente where id=%s", (paciente_id,)).fetchone()
    if p is None:
        return None
    ids = hogar_del_celular(conn, paciente_id)
    conn.execute("update paciente set celular=%s, celular_estado='sin_verificar' where id=%s or "
                 "(id = any(%s) and celular is not distinct from %s)", (nuevo, paciente_id, ids, p["celular"]))
    return conn.execute("select id, celular, celular_estado from paciente where id=%s", (paciente_id,)).fetchone()


def marcar_celular(conn, paciente_id: int, estado: str) -> dict | None:
    """Fija el estado del celular para el hogar que lo comparte: `valido` (responde por WhatsApp o ya está en un chat),
    `sin_whatsapp` (el canal dice que no es usuario) o `invalido`."""
    assert estado in ("valido", "invalido", "sin_whatsapp", "sin_verificar")
    p = conn.execute("select celular from paciente where id=%s", (paciente_id,)).fetchone()
    if p is None:
        return None
    ids = hogar_del_celular(conn, paciente_id)
    conn.execute("update paciente set celular_estado=%s where id=%s or (id = any(%s) and celular is not distinct from %s)",
                 (estado, paciente_id, ids, p["celular"]))
    return conn.execute("select id, celular, celular_estado from paciente where id=%s", (paciente_id,)).fetchone()


COLORES = ("verde", "amarillo", "rojo", "perdido")
ETIQUETA_SEMAFORO = {"verde": "Al día", "amarillo": "Atención", "rojo": "Sin reagendar", "perdido": "Perdido", "prospecto": "Prospecto"}

_VIVA = ("c.estado in ('programada','confirmada','no_confirmada') and "
         "(case when c.rango is null then c.dia >= (%(ahora)s::timestamptz at time zone %(tz)s)::date "
         "else upper(c.rango) > %(ahora)s::timestamptz end)")

_SEMAFORO_SQL = f"""
with p as (select id, etapa from paciente where id = any(%(ids)s)),
viva as (select distinct c.paciente_id from cita c where c.paciente_id = any(%(ids)s) and {_VIVA}),
ultima as (  -- la última cita real: la reprogramada la reemplaza otra, y la viva futura no cuenta como pasada
  select distinct on (c.paciente_id) c.paciente_id, c.estado,
         (c.estado in ('programada','confirmada','no_confirmada')) as sin_cerrar,
         exists(select 1 from cancelacion x where x.cita_id = c.id and x.canal = 'clinica') as por_la_clinica
  from cita c
  where c.paciente_id = any(%(ids)s) and c.estado <> 'reprogramada' and not ({_VIVA})
  order by c.paciente_id, c.dia desc, lower(c.rango) desc nulls last, c.id desc
),
atendida as (select paciente_id, max(dia) as dia from cita where paciente_id = any(%(ids)s) and estado = 'atendida' group by 1),
perdida as (select paciente_id, max(dia) as dia from cita
            where paciente_id = any(%(ids)s) and estado in ('cancelada','no_asistio') group by 1),
cambios as (select paciente_id, count(*) as n from cita
            where paciente_id = any(%(ids)s) and estado = 'reprogramada'
              and dia >= (%(ahora)s::timestamptz at time zone %(tz)s)::date - 365 group by 1),
por_confirmar as (select distinct paciente_id from cita
                  where paciente_id = any(%(ids)s) and estado = 'no_confirmada' and rango is not null
                    and lower(rango) > %(ahora)s::timestamptz and lower(rango) <= %(ahora)s::timestamptz + interval '48 hours')
select p.id,
  case
    when p.etapa = 'prospecto' then 'prospecto'
    when not exists(select 1 from viva v where v.paciente_id = p.id) and (
         (a.dia is not null and a.dia < (%(ahora)s::timestamptz at time zone %(tz)s)::date - %(perdido)s)
         or (a.dia is null and pe.dia is not null
             and pe.dia < (%(ahora)s::timestamptz at time zone %(tz)s)::date - %(perdido)s)) then 'perdido'
    when not exists(select 1 from viva v where v.paciente_id = p.id) and u.paciente_id is not null and (
         u.estado = 'no_asistio' or (u.estado = 'cancelada' and not u.por_la_clinica) or u.sin_cerrar) then 'rojo'
    when coalesce(cb.n, 0) >= %(umbral)s or pc.paciente_id is not null then 'amarillo'
    else 'verde'
  end as semaforo
from p
left join ultima u on u.paciente_id = p.id
left join atendida a on a.paciente_id = p.id
left join perdida pe on pe.paciente_id = p.id
left join cambios cb on cb.paciente_id = p.id
left join por_confirmar pc on pc.paciente_id = p.id
"""


def semaforo(conn, ids) -> dict[int, str]:
    """El color de cada paciente (R5), calculado al vuelo y nunca guardado. Primera regla que cumple: `perdido` (sin cita
    viva y más de `dias_perdido` sin venir), `rojo` (su última cita fue una cancelación del paciente, una inasistencia o
    una cita pasada sin cerrar, y no tiene cita viva), `amarillo` (`umbral_cambios_fecha` cambios de fecha en 12 meses o
    una cita viva sin confirmar a menos de 48 h) y `verde`. Un prospecto es «prospecto»: no tiene citas."""
    ids = sorted({int(i) for i in ids})
    if not ids:
        return {}
    filas = conn.execute(_SEMAFORO_SQL, {
        "ids": ids, "ahora": clock.now(conn), "tz": str(clock.TZ), "perdido": config.get(conn, "dias_perdido"),
        "umbral": config.get(conn, "umbral_cambios_fecha")}).fetchall()
    return {f["id"]: f["semaforo"] for f in filas}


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
    total_etapas = caso.get("total_etapas") or total_etapas  # cada tipo de caso tiene su cadencia (plan: 2)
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

    filtro_cs = "and cs.paciente_id = any(%(ids)s)" if paciente_ids is not None else ""
    # Solo los casos vivos de esos pacientes: los intentos y las tareas se buscan para ellos, no en toda la tabla.
    casos = conn.execute(
        f"""
        with vivos as (
            select cs.id from caso_seguimiento cs
            where (cs.estado = 'abierto' or (cs.estado = 'agotado' and cs.escalado)) {filtro_cs}
        ),
        intento_agg as (
            select caso_id, count(*) as intentos_count  -- automáticos y llamadas: todos cuentan (R7)
            from intento
            where caso_id in (select id from vivos)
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
              and (datos->>'caso_id')::bigint in (select id from vivos)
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
        where cs.id in (select id from vivos)
        order by cs.escalado desc, (cs.estado = 'abierto') desc, cs.abierto_en asc
        """,
        {"ids": paciente_ids},
    ).fetchall()

    from . import followup

    por_tipo: dict[str, int] = {}
    for cs in casos:
        if cs["tipo"] not in por_tipo:
            por_tipo[cs["tipo"]] = followup.max_intentos(conn, cs["tipo"])
        cs["total_etapas"] = por_tipo[cs["tipo"]]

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
    """Baja lógica reversible: saca al paciente de flujos activos, cierra casos abiertos y anula ofertas pendientes.
    Con citas vivas futuras no se da de baja (DatosInvalidos): quedarían ocupando el espacio sin que nadie las confirme
    ni le lleguen recordatorios; primero se cancelan. Dar de baja a quien ya lo está no cambia quién ni cuándo."""
    from . import slots

    now = clock.now(conn)
    if citas_futuras(conn, paciente_id):
        raise DatosInvalidos("Tiene citas por venir: cancélalas antes de darlo de baja")
    row = conn.execute(
        "update paciente set activo=false, baja_sistema_en=coalesce(baja_sistema_en, %s), "
        "baja_sistema_por=case when activo then %s else baja_sistema_por end "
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


def citas_futuras(conn, paciente_id: int) -> int:
    """Cuántas citas vivas por venir tiene el paciente."""
    return conn.execute("select count(*) as n from cita where paciente_id=%s and estado = any(%s) and rango is not null "
                        "and lower(rango) > %s", (paciente_id, list(ALIVE), clock.now(conn))).fetchone()["n"]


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


# Señales ligeras de cada paciente para el directorio, calculadas en una sola consulta. Reproduce las reglas de
# `_cargar_contexto_tratamientos`: las citas de un tratamiento son las suyas más, si es el tratamiento principal de
# ese profesional, las del mismo profesional sin tratamiento desde que se generó.
_SQL_SENALES_DIRECTORIO = """
with tr as (
    select t.id, t.paciente_id, t.profesional_id, t.estado, t.generado_en,
           row_number() over (partition by t.paciente_id, t.profesional_id
                              order by (t.estado = 'activo') desc, t.generado_en desc, t.id desc) = 1 as primario
    from tratamiento t
),
riesgo as (
    select tr.paciente_id
    from tr
    left join cita c on c.paciente_id = tr.paciente_id
         and (c.tratamiento_id = tr.id
              or (tr.primario and c.tratamiento_id is null and c.profesional_id = tr.profesional_id
                  and c.dia >= tr.generado_en))
    where tr.estado = 'activo'
    group by tr.id, tr.paciente_id
    having count(*) filter (where c.estado = any(%(alive)s) and c.rango is not null and lower(c.rango) > %(ahora)s) = 0
       and max(c.dia) filter (where c.dia <= %(hoy)s and not (c.estado = any(%(alive)s) and c.rango is not null
                                                              and lower(c.rango) > %(ahora)s)) < %(hoy)s - %(umbral)s
),
trat as (
    select paciente_id,
           count(*) as n,
           bool_or(estado = 'activo') as activo,
           bool_or(estado = 'finalizado') as finalizado,
           array_agg(distinct profesional_id) as pros
    from tratamiento group by paciente_id
),
cit as (
    select paciente_id,
           min(lower(rango)) filter (where estado = any(%(alive)s) and rango is not null and lower(rango) > %(ahora)s)
               as proxima_cita,
           max(dia) filter (where dia <= %(hoy)s and not (estado = any(%(alive)s) and rango is not null
                                                          and lower(rango) > %(ahora)s)) as ultima_cita,
           array_agg(distinct profesional_id) as pros
    from cita group by paciente_id
)
select p.id, p.nombres, p.apellidos, p.documento, p.celular, p.correo, p.acepta_mensajes, p.activo, p.baja_sistema_en,
       p.etapa, p.no_contactar, p.internacional, p.deportista, p.responsable_id,
       trim(coalesce(r.nombres, '') || ' ' || coalesce(r.apellidos, '')) as responsable_nombre,
       exists (select 1 from caso_seguimiento cs where cs.paciente_id = p.id
               and (cs.estado = 'abierto' or (cs.estado = 'agotado' and cs.escalado))) as en_seguimiento,
       -- A quien no se contacta no se le busca para recuperarlo (igual que `recovery.at_risk`).
       p.no_contactar is null and exists (select 1 from riesgo where riesgo.paciente_id = p.id) as en_riesgo,
       coalesce(trat.n, 0) as n_tratamientos,
       coalesce(trat.activo, false) as tiene_activo,
       coalesce(trat.finalizado, false) as tiene_finalizado,
       coalesce(trat.pros, '{}') || coalesce(cit.pros, '{}') as profesionales,
       cit.proxima_cita, cit.ultima_cita
from paciente p
left join paciente r on r.id = p.responsable_id
left join trat on trat.paciente_id = p.id
left join cit on cit.paciente_id = p.id
"""


def _estado_operativo(r: dict) -> str:
    if not r["activo"]:
        return "baja"
    if r["en_seguimiento"]:
        return "en_seguimiento"
    if r["en_riesgo"]:
        return "en_riesgo"
    if not r["acepta_mensajes"]:
        return "baja"
    if r["proxima_cita"] is not None:
        return "con_cita"
    if r["tiene_activo"]:
        return "al_dia"
    if r["n_tratamientos"] and r["tiene_finalizado"]:
        return "finalizado"
    return "sin_plan"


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
    semaforo_filtro: str | None = None,
    pagina: int = 1,
    por_pagina: int = 20,
) -> dict:
    """Directorio paginado de pacientes con segmentos, estado operativo, progreso de tratamiento y resumen global.

    Dos pasos para que no crezca con el número de citas: una consulta trae señales ligeras de todos los pacientes
    (sirven para contar, filtrar y ordenar) y el progreso de tratamientos se calcula solo para los de la página."""
    from .bandejas import _sin_tildes

    ahora = clock.now(conn)
    hoy = ahora.date()
    umbral = int(config.get(conn, "dias_riesgo"))
    filas = [dict(r) for r in conn.execute(
        _SQL_SENALES_DIRECTORIO, {"alive": list(ALIVE), "ahora": ahora, "hoy": hoy, "umbral": umbral}).fetchall()]
    for r in filas:
        r["estado_operativo"] = _estado_operativo(r)
        r["dias_sin_cita"] = max(0, (hoy - r["ultima_cita"]).days) if r["ultima_cita"] is not None else None

    activos = [r for r in filas if r["activo"]]
    bajas_sistema = len(filas) - len(activos)
    dados_de_baja_msg = sum(1 for r in activos if not r["acepta_mensajes"])
    resumen = {
        "todos": len(activos),
        "alto_valor": sum(1 for r in activos if r["internacional"] or r["deportista"]),
        "internacionales": sum(1 for r in activos if r["internacional"]),
        "deportistas": sum(1 for r in activos if r["deportista"]),
        "regulares": sum(1 for r in activos if not r["internacional"] and not r["deportista"]),
        "en_riesgo": sum(1 for r in activos if r["en_riesgo"]),
        "en_seguimiento": sum(1 for r in activos if r["en_seguimiento"]),
        "con_cita_proxima": sum(1 for r in activos if r["proxima_cita"] is not None),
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
            filtrados = [r for r in filas if not r["activo"] or not r["acepta_mensajes"]]
    else:
        filtrados = activos

    if q and q.strip():
        palabras = _sin_tildes(q).split()[:6]
        filtrados = [
            r for r in filtrados
            if all(w in _sin_tildes(f"{r['nombres']} {r['apellidos']}") or w in (r["documento"] or "").lower()
                   or w in (r["celular"] or "").lower() or w in (r["correo"] or "").lower() for w in palabras)
        ]

    por_segmento = {
        "alto_valor": lambda r: r["internacional"] or r["deportista"],
        "internacional": lambda r: r["internacional"],
        "deportista": lambda r: r["deportista"],
        "regular": lambda r: not r["internacional"] and not r["deportista"],
    }
    if segmento in por_segmento:
        filtrados = [r for r in filtrados if por_segmento[segmento](r)]

    por_estado = {
        "con_cita_proxima": lambda r: r["proxima_cita"] is not None,
        "en_seguimiento": lambda r: r["en_seguimiento"],
        "en_riesgo": lambda r: r["en_riesgo"],
        "tratamiento_activo": lambda r: r["tiene_activo"],
        "finalizado": lambda r: r["n_tratamientos"] and not r["tiene_activo"] and r["tiene_finalizado"],
        "sin_tratamiento": lambda r: not r["n_tratamientos"],
        "dados_de_baja": lambda r: not r["acepta_mensajes"],
    }
    if estado in por_estado:
        filtrados = [r for r in filtrados if por_estado[estado](r)]

    if profesional_id is not None:
        filtrados = [r for r in filtrados if profesional_id in r["profesionales"]]

    if semaforo_filtro:  # el color se calcula solo para los que quedan tras los demás filtros
        colores = semaforo(conn, [r["id"] for r in filtrados])
        filtrados = [r for r in filtrados if colores.get(r["id"]) == semaforo_filtro]

    def nombre(r):
        return (_sin_tildes(r["apellidos"]), _sin_tildes(r["nombres"]), r["id"])

    if orden == "nombre":
        filtrados.sort(key=nombre)
    elif orden == "dias_sin_cita":
        filtrados.sort(key=lambda r: (r["dias_sin_cita"] is None, -(r["dias_sin_cita"] or 0), *nombre(r)))
    elif orden == "proxima_cita":
        filtrados.sort(key=lambda r: (r["proxima_cita"] is None,
                                      r["proxima_cita"].timestamp() if r["proxima_cita"] else 0, *nombre(r)))
    elif vista == "bajas":
        filtrados.sort(key=lambda r: (r["activo"], r["baja_sistema_en"] is None,
                                      -r["baja_sistema_en"].timestamp() if r["baja_sistema_en"] else 0, *nombre(r)))
    else:  # prioridad
        filtrados.sort(key=lambda r: (not (r["internacional"] or r["deportista"]),
                                      _URGENCIA_OPERATIVA.get(r["estado_operativo"], 9), *nombre(r)))

    total = len(filtrados)
    total_paginas = max(1, math.ceil(total / por_pagina))
    pagina = min(pagina, total_paginas)
    pagina_filas = filtrados[(pagina - 1) * por_pagina: pagina * por_pagina]
    return {
        "items": _detalle_directorio(conn, pagina_filas, profesional_id, ahora),
        "total": total,
        "pagina": pagina,
        "por_pagina": por_pagina,
        "total_paginas": total_paginas,
        "resumen": resumen,
    }


def _detalle_directorio(conn, filas: list[dict], profesional_id: int | None, ahora: datetime) -> list[dict]:
    """Progreso, siguiente etapa, cambios de fecha y semáforo solo de los pacientes de la página."""
    ids = [r["id"] for r in filas]
    if not ids:
        return []
    progreso_por_p, citas_por_p, casos_por_p, _, total_etapas = _cargar_contexto_tratamientos(conn, ids, ahora)
    colores = semaforo(conn, ids)
    items = []
    for r in filas:
        pid = r["id"]
        casos_p = casos_por_p.get(pid, [])
        principal = _elegir_tratamiento_principal(progreso_por_p.get(pid, []), profesional_id)
        siguiente = principal["siguiente_etapa"] if principal else None
        if casos_p and (siguiente is None or siguiente["tipo"] not in ("escalado", "caso_abierto")):
            siguiente = _etapa_desde_caso(casos_p[0], ahora, total_etapas)
        elif siguiente is None and r["proxima_cita"] is not None:
            siguiente = _etapa_proxima_cita(r["proxima_cita"], ahora)
        items.append({
            **{k: r[k] for k in ("id", "nombres", "apellidos", "documento", "celular", "acepta_mensajes", "activo",
                                 "baja_sistema_en", "etapa", "no_contactar", "internacional", "deportista",
                                 "estado_operativo")},
            "semaforo": colores.get(pid),
            "segmento": etiqueta_segmento(r["internacional"], r["deportista"]),
            "responsable": ({"id": r["responsable_id"], "nombre": r["responsable_nombre"]}
                            if r["responsable_id"] is not None else None),
            "cambios_fecha": sum(1 for c in citas_por_p.get(pid, []) if c["estado"] == "reprogramada"),
            "tratamiento": _resumen_tratamiento(principal),
            "siguiente_etapa": siguiente,
        })
    return items


def crear_tratamiento(
    conn,
    paciente_id: int,
    profesional_id: int,
    *,
    tipo: str = "tratamiento",
    sesiones_previstas: int | None = None,
) -> dict:
    p = conn.execute("select etapa from paciente where id=%s", (paciente_id,)).fetchone()
    if p is None:
        raise permisos.NoExiste("No existe ese paciente")
    if p["etapa"] == "prospecto":
        raise DatosInvalidos("Un prospecto no tiene tratamientos: pásalo a paciente primero")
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
    fila = conn.execute(
        "update tratamiento set sesiones_previstas=%s, estado=%s where id=%s "
        "returning id, paciente_id, profesional_id, tipo, sesiones_previstas, estado, generado_en",
        (nuevas_sesiones, nuevo_estado, tratamiento_id),
    ).fetchone()
    if nuevo_estado != "activo":  # un tratamiento cerrado ya no tiene siguiente paso que perseguir
        casos = conn.execute(
            "update caso_seguimiento set estado='anulado', escalado=false, cerrado_en=coalesce(cerrado_en, %s) "
            "where tratamiento_id=%s and (estado='abierto' or (estado='agotado' and escalado)) returning id",
            (clock.now(conn), tratamiento_id)).fetchall()
        if casos:
            conn.execute("delete from tarea_programada where tipo in ('intento_seguimiento', 'agotar_caso') "
                         "and estado='pendiente' and (datos->>'caso_id')::bigint = any(%s)", ([c["id"] for c in casos],))
    return fila
