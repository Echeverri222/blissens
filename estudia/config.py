"""Configuración guardada en la base, con valores por defecto (PRD §6.9)."""
import json
from datetime import time

DEFAULTS = {
    "recordatorios_horas": [48, 24],
    "umbral_tardia_horas": 24,
    "cadencia_seguimiento_dias": [3, 7, 15],
    "cadencia_plan_dias": [3, 7],       # plan entregado (R14): acompañamiento a los 3 y 7 días
    "dias_hasta_agotar": 7,
    "vigencia_oferta_min": 30,
    "antelacion_minima_cupo_horas": 2,
    "max_ofertas_por_cupo": 5,
    "max_ofertas_paciente_semana": 2,
    "dias_riesgo": 30,
    "dias_perdido": 60,                 # semáforo (R5): sin cita viva y sin venir en tantos días = «perdido»
    "umbral_cambios_fecha": 3,          # semáforo (R5): tantos cambios de fecha en 12 meses = amarillo
    "horizonte_dias": 60,
    "antelacion_minima_agendar_horas": 2,
    "paso_min": 30,
    "ventana_envio": ["07:00", "20:00"],
    "vigencia_enlace_dias": 30,
    "reintentos_tarea": 3,
    "agrupar_avisos_min": 5,            # espera para juntar en un mensaje las citas que un hogar agenda seguidas
    "direccion": "Blissens Odontología, Calle 00 # 00-00, Bogotá",
    "termino_negocio": "la clínica",
    "texto_consentimiento": "Autorizo a {nombre} a tratar mis datos personales para gestionar mis citas y enviarme mensajes\n"
                            "      sobre ellas (Ley 1581 de 2012). Puedo pedir la baja respondiendo BAJA.",
    "consentimiento_version": "1",
    "version_plantillas": 2,            # catálogo de plantillas que tiene el negocio (2 = en usted, R9)
    "demo_mode": True,
    "reloj_desfase_seg": 0,
    "ultimo_diario": None,
    "sesion_horas": 12,
    "sesion_max_horas": 24,
    "retencion_mensajes_dias": None,    # None = no se borra nada (por defecto)
    "retencion_auditoria_dias": None,
    "retencion_sesiones_dias": None,
    "retencion_tareas_dias": None,
    "max_intentos_login": 5,
    "bloqueo_login_min": 15,
    # Metas de los indicadores: {"inasistencia": {"max": 0.15}, "asistencia": {"min": 0.8}, ...}; cada clave es opcional.
    "metas_indicadores": {},
    # Asistente (docs/prd-asistente.md, D4). Con la clave de la API puesta, cada negocio lo enciende por separado.
    "asistente_equipo": False,                 # el equipo del negocio puede usar el asistente
    "asistente_pacientes": False,              # los pacientes del negocio pueden usarlo
    "asistente_mensajes_dia_usuario": 200,     # mensajes por usuario del equipo y día
    "asistente_mensajes_dia_paciente": 20,     # mensajes por hogar y día
    "asistente_tokens_dia": 2_000_000,         # tokens de entrada + salida por negocio y día
    "retencion_asistente_dias": 30,            # las conversaciones más viejas las borra la depuración diaria
    # Asistente del sitio público (perfil `visitante`): anónimo, sin datos personales y con su propio presupuesto.
    "asistente_visitantes": False,             # el sitio público muestra el cuadro de texto del asistente
    "asistente_mensajes_dia_visitante": 15,    # mensajes por visitante y día
    "asistente_tokens_dia_visitante": 300_000, # tokens por negocio y día, contados solo sobre conversaciones de visitantes
    "retencion_asistente_visitante_dias": 7,   # las conversaciones de visitantes se borran antes que las demás
    # Solicitudes del sitio web: a quién avisar por correo de cada una (None = a nadie; solo se ven en Bandejas) y en
    # cuántas horas se le promete respuesta a quien la envía.
    "correo_avisos_solicitudes": None,
    "plazo_respuesta_solicitud_horas": 24,
    # Número de WhatsApp de la clínica para el enlace «Escríbanos por WhatsApp» del sitio (R22); None = no se muestra.
    # La landing no abre la base: allí se lee de WHATSAPP_PUBLICO (entorno); la confirmación de solicitud usa esta clave.
    "whatsapp_publico": None,
}


def plataforma(key):
    """Valores de la plataforma (sesión e ingreso): no son de un negocio porque el usuario no lo es."""
    return DEFAULTS[key]


def get(conn, key):
    row = conn.execute("select valor from configuracion where clave=%s", (key,)).fetchone()
    return row["valor"] if row else DEFAULTS[key]


def get_varios(conn, *keys) -> dict:
    """Varias claves en una sola consulta (cada `get` es un viaje a la base)."""
    filas = {r["clave"]: r["valor"] for r in conn.execute(
        "select clave, valor from configuracion where clave = any(%s)", (list(keys),)).fetchall()}
    return {k: filas[k] if k in filas else DEFAULTS[k] for k in keys}


def set_(conn, key, value):
    conn.execute(
        "insert into configuracion(clave, valor) values (%s, %s) "
        "on conflict (negocio_id, clave) do update set valor = excluded.valor",
        (key, json.dumps(value)),
    )


def effective(conn) -> dict:
    out = dict(DEFAULTS)
    for r in conn.execute("select clave, valor from configuracion"):
        out[r["clave"]] = r["valor"]
    return out


def parse_hhmm(s: str) -> time:
    h, m = s.split(":")
    return time(int(h), int(m))
