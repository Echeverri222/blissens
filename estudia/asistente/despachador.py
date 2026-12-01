"""El despachador: la única manera de ejecutar una herramienta (PRD asistente, D1 y D2).

Comprueba el perfil, valida la entrada, abre UNA conexión por llamada con el negocio del actor, corre el manejador en una
transacción de solo lectura, deja el registro de acceso, confirma, cierra y recorta la salida. Los errores vuelven como datos
que el modelo puede leer: `{"error": {"codigo": ..., "mensaje": ...}}`.
"""
import contextlib
import logging
from collections.abc import Callable

import psycopg
from pydantic import ValidationError

from .. import agenda, db, familia, horario, lifecycle, permisos, privacidad
from .actor import Actor
from .base import CATALOGO, ErrorHerramienta
from .catalogo import herramientas_de  # noqa: F401  (importa las herramientas y llena el catálogo)
from .salida import SENSIBLES, SENSIBLES_PACIENTE, jsonable, recortar, sanear

log = logging.getLogger("estudia.asistente")

# Error de dominio -> código estable
CODIGOS = {
    permisos.SinPermiso: "sin_permiso",
    permisos.NoExiste: "no_existe",
    familia.NoEsDeLaFamilia: "no_existe",
    horario.BlockNotFound: "no_existe",
    agenda.SlotTaken: "espacio_ocupado",
    lifecycle.InvalidTransition: "accion_no_permitida",
    agenda.OutcomeTooEarly: "accion_no_permitida",
    horario.BlockConflict: "accion_no_permitida",
    horario.BlockInvalid: "datos_invalidos",
}


def _error(codigo: str, mensaje: str) -> dict:
    return {"error": {"codigo": codigo, "mensaje": mensaje}}


def _campos_invalidos(e: ValidationError) -> str:
    # Solo los nombres de los campos y el tipo de fallo: nunca el valor recibido.
    campos = sorted({".".join(str(p) for p in err["loc"]) or "entrada" for err in e.errors()})
    return f"Revisa los datos enviados ({', '.join(campos)})."


def _abrir(actor: Actor, conexion) -> psycopg.Connection:
    if isinstance(conexion, psycopg.Connection):  # prestada por quien llama (la precarga): ya tiene el negocio del actor
        return conexion
    if callable(conexion):
        return conexion(actor)
    return db.connect(conexion, negocio=actor.negocio_id, usuario_id=actor.usuario_id)


def ejecutar(actor: Actor, nombre: str, args: dict | None = None, *,
             conexion: str | Callable[[Actor], psycopg.Connection] | psycopg.Connection | None = None,
             lote: bool = False) -> dict:
    """Ejecuta una herramienta en nombre del actor. `conexion`: URL de la base, función `actor -> conexión` (pruebas) o una
    conexión ya abierta del actor, que se presta y NO se cierra (sin transacción abierta al llegar). Con `lote`, una herramienta sin
    auditoría deja abierta la transacción de solo lectura para la siguiente (quien llama confirma al final)."""
    h = CATALOGO.get(nombre)
    if h is None:
        return _error("no_existe", f"No existe la herramienta {nombre}.")
    if actor.perfil not in h.perfiles:
        return _error("sin_permiso", f"La herramienta {nombre} no está disponible para este perfil.")
    try:
        entrada = h.modelo_de(actor.perfil).model_validate(args or {})
    except ValidationError as e:
        return _error("datos_invalidos", _campos_invalidos(e))

    conn = _abrir(actor, conexion)
    prestada = conn is conexion
    lote = lote and prestada
    try:
        continua = lote and conn.info.transaction_status == psycopg.pq.TransactionStatus.INTRANS and conn.read_only is True
        if not continua:
            if conn.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
                conn.rollback()  # una conexión prestada con una transacción ajena (quizá de escritura) no se hereda
            conn.read_only = True  # un manejador no puede escribir aunque lo intentara (P2)
        try:
            salida = h.manejador(conn, actor, entrada)
        except ErrorHerramienta as e:
            conn.rollback()
            return _error(e.codigo, e.mensaje)
        except tuple(CODIGOS) as e:
            conn.rollback()
            return _error(next(c for t, c in CODIGOS.items() if isinstance(e, t)), str(e) or "No se pudo completar la operación.")
        if lote and not h.auditoria:
            pass  # la transacción de solo lectura sigue abierta para la siguiente herramienta
        else:
            conn.commit()
            conn.read_only = False
        if h.auditoria:
            # Los argumentos no se guardan, solo qué herramienta, para quién y sobre qué.
            privacidad.registrar(conn, actor.usuario_id, h.auditoria,
                                 actor.paciente_id if actor.perfil == "paciente" else getattr(entrada, "paciente_id", None),
                                 getattr(entrada, "cita_id", None), f"herramienta {nombre}")
            conn.commit()
    except Exception:
        log.exception("Falló la herramienta %s (perfil %s)", nombre, actor.perfil)
        if prestada:
            with contextlib.suppress(Exception):  # si la conexión se rompió, esto también falla: se responde igual
                conn.rollback()
        return _error("error_interno", "No se pudo completar la consulta.")
    finally:
        if not prestada:
            conn.close()
        elif not lote or conn.info.transaction_status != psycopg.pq.TransactionStatus.INTRANS:
            with contextlib.suppress(Exception):
                conn.read_only = None  # el manejador la dejó de solo lectura; quien la presta decide lo siguiente
    if actor.perfil != "operador":
        salida = sanear(jsonable(salida), SENSIBLES_PACIENTE if actor.perfil in ("paciente", "visitante") else SENSIBLES)
    else:
        salida = jsonable(salida)
    return recortar(salida)
