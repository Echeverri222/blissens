"""Conexiones a PostgreSQL. Las funciones de dominio reciben `conn` y no hacen commit.

El negocio activo (y el usuario) son ajustes de la CONEXIÓN (`app.negocio_id`, `app.usuario_id`) que las políticas de
seguridad por filas (RLS) leen; el código de dominio no menciona `negocio_id` (PRD #4, D2 y D3). Sin negocio activo,
las lecturas devuelven cero filas y las escrituras fallan.
"""
import atexit
import contextvars
import logging
import os
import sys
import threading
import time
import traceback
import weakref
from contextlib import contextmanager, suppress

import psycopg
from psycopg.pq import TransactionStatus
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool, PoolTimeout, TooManyRequests

from . import settings

log = logging.getLogger(__name__)
# Lo que lanza el pool cuando no hay cupo: espera agotada o cola llena (`DB_POOL_COLA`). Quien pueda, responde con algo fijo;
# la web lo traduce a 503 (estudia/api/comun.py).
SIN_CUPO = (PoolTimeout, TooManyRequests)
TZNAME = "America/Bogota"  # valor por defecto del producto; cada negocio tiene la suya en `negocio.zona_horaria`
POR_DEFECTO = object()
_ids: dict[tuple[str, str], int] = {}
# Zona horaria de cada negocio, en memoria y por (url, negocio) como `_ids`: con ella `fijar` cabe en UNA sentencia. Vence a los
# 5 min: si alguien cambia la zona en la base desde OTRO proceso, este la sigue usando hasta ese vencimiento (el cambio hecho
# desde este mismo proceso debe llamar a `olvidar_zonas`). Las pruebas y el alta de negocios también la vacían.
_ZONAS_VIGENCIA_S = 300.0
_zonas: dict[tuple[str, int], tuple[str, float]] = {}


class Medidor:
    """Cuenta las conexiones abiertas y las sentencias ejecutadas mientras está activo (ver `medir`). Solo para instrumentar."""
    __slots__ = ("conexiones", "consultas")

    def __init__(self):
        self.conexiones = 0
        self.consultas = 0


_medidor: contextvars.ContextVar[Medidor | None] = contextvars.ContextVar("medidor_db", default=None)


@contextmanager
def medir():
    """Mide lo que abre y ejecuta ESTE hilo (contexto) dentro del bloque. Lo que corra en otro hilo no se cuenta: el
    ejecutor del modelo no toca la base, y las herramientas corren en el hilo de quien conversa."""
    m = Medidor()
    token = _medidor.set(m)
    try:
        yield m
    finally:
        _medidor.reset(token)


class _CursorMedido(psycopg.Cursor):
    """Cuenta cada `execute` (también los de `conn.execute`, que pasan por aquí) cuando hay un medidor activo."""

    def execute(self, *args, **kwargs):
        m = _medidor.get()
        if m is not None:
            m.consultas += 1
        return super().execute(*args, **kwargs)


_SQL_FIJAR = "select set_config('app.negocio_id', %s, false), set_config('app.usuario_id', %s, false), set_config('timezone', %s, false)"


def _fijar_ajustes(conn, negocio: str, usuario: str, zona: str) -> None:
    """Fija los tres ajustes de sesión en UNA sentencia. Fuera de una transacción usa autocommit (sin COMMIT aparte: otro
    viaje menos); dentro de una, confirma como siempre, o un rollback posterior los desharía (son ajustes de sesión que
    PostgreSQL trata como transaccionales)."""
    if conn.info.transaction_status == TransactionStatus.IDLE and not conn.autocommit:
        conn.autocommit = True
        try:
            conn.execute(_SQL_FIJAR, (negocio, usuario, zona))
        finally:
            with suppress(Exception):  # en una conexión muerta, esto taparía el error real de arriba
                conn.autocommit = False
    else:
        conn.execute(_SQL_FIJAR, (negocio, usuario, zona))
        conn.commit()
    conn._zona = zona  # `clock.tz` la lee de aquí en vez de preguntarle a la base en cada `clock.now`


def _preparar(conn) -> None:
    """Deja la conexión como recién abierta: sin negocio ni usuario (RLS no devuelve filas), zona por defecto y sin los
    modos que un uso anterior haya puesto. Se llama al crearla y, sobre todo, cada vez que VUELVE al pool: lo que lee RLS
    nunca pasa de un uso al siguiente. Si falla, el pool descarta la conexión."""
    conn.autocommit = False  # un uso anterior pudo dejarlo en True; `_fijar_ajustes` lo enciende solo un instante
    conn.read_only = None
    conn.deferrable = None
    conn.isolation_level = None
    _fijar_ajustes(conn, "", "", TZNAME)
    conn._devuelta = time.monotonic()


_SIN_PROBAR_S = 30  # más tiempo quieta que esto y se prueba antes de entregarla


def _probar(conn) -> None:
    """Antes de entregar una conexión que pasó un rato quieta, un viaje vacío para saber si sigue viva: el intermediario de
    Supabase y la red cierran las inactivas, y sin esto la primera consulta tras la pausa fallaría. Si falla, el pool la
    descarta y entrega otra. Con tráfico seguido no cuesta nada."""
    if time.monotonic() - getattr(conn, "_devuelta", 0.0) > _SIN_PROBAR_S:
        ConnectionPool.check_connection(conn)


_tomadas: "weakref.WeakSet[psycopg.Connection]" = weakref.WeakSet()  # las físicas que alguien tiene ahora (ver `en_uso`)

# Detector de tomas ANIDADAS (ADR 0011): un hilo que pide una conexión del pool mientras ya tiene otra se queda esperando una
# segunda que, con varias peticiones a la vez, nadie va a devolver (cada una retiene una y espera otra: bloqueo del pool hasta
# `DB_POOL_ESPERA_S`). Solo cuentan las tomas hechas desde código de la aplicación (`estudia/`, o `request_conn`): las que
# hacen las pruebas desde sus fixtures retienen conexiones a propósito. Con `DB_DETECTAR_ANIDADAS=1` (lo activa tests/conftest.py)
# la toma anidada lanza `TomaAnidada`; con `=log`, solo deja el rastro en stderr; sin la variable, no hace nada ni cuesta nada.
_DETECTAR = os.environ.get("DB_DETECTAR_ANIDADAS", "")
_AQUI = os.path.dirname(os.path.abspath(__file__)) + os.sep
# Cuenta por HILO, no por petición: un `ContextVar` no sirve porque starlette corre cada paso de una petición (la parte previa
# al `yield` de la dependencia, el endpoint, el cierre) con `anyio.to_thread.run_sync`, que COPIA el contexto: lo que fija un paso
# no lo ve el siguiente. Por hilo basta para pruebas secuenciales (un TestClient a la vez), que es donde se activa; con peticiones
# simultáneas y hilos reutilizados puede dar un falso positivo, por eso NO se activa en producción.
_hilo = threading.local()  # .propias: lista con un contador [n] por cada toma de la aplicación viva en este hilo
anidadas: list[str] = []  # rastros de las tomas anidadas vistas (para pruebas y diagnóstico)


class TomaAnidada(RuntimeError):
    """Un hilo pidió una conexión del pool teniendo ya otra de la aplicación sin devolver."""


def _desde_la_aplicacion(forzada: bool) -> bool:
    if forzada:
        return True
    f = sys._getframe(2)
    while f is not None:
        ruta = f.f_code.co_filename
        if ruta.startswith(_AQUI) and not ruta.endswith(os.sep + "db.py"):
            return True
        f = f.f_back
    return False


def _contar_toma(forzada: bool) -> list | None:
    """Registra una toma de la aplicación en este hilo y devuelve su ficha (se anula al devolverla), o None si no cuenta."""
    if not _DETECTAR or not _desde_la_aplicacion(forzada):
        return None
    propias = getattr(_hilo, "propias", None)
    if propias is None:
        propias = _hilo.propias = []
    propias[:] = [f for f in propias if f[0]]  # las que otro hilo devolvió ya están anuladas
    if propias:
        rastro = "".join(traceback.format_stack(limit=12)[:-2])
        anidadas.append(rastro)
        if _DETECTAR != "log":
            raise TomaAnidada("toma anidada del pool: este hilo ya tiene una conexión de la aplicación sin devolver\n" + rastro)
        print("DB_DETECTAR_ANIDADAS: toma anidada\n" + rastro, file=sys.stderr)
    ficha = [True]
    propias.append(ficha)
    return ficha


def _soltar_toma(ficha: list | None) -> None:
    if ficha is not None and ficha[0]:
        ficha[0] = False
        propias = getattr(_hilo, "propias", None)  # puede ser otro hilo quien devuelve: su ficha queda anulada y se poda luego
        if propias is not None:
            propias[:] = [f for f in propias if f[0]]

_ABIERTA = (TransactionStatus.INTRANS, TransactionStatus.INERROR)


class _Manejo:
    """Lo que `connect` entrega: un manejador PROPIO de cada toma que delega todo en la conexión física del pool. Al devolverla
    (`close()` o salir de un `with`) el manejador queda invalidado: cualquier uso posterior falla como una conexión cerrada, y un
    segundo `close()` no hace nada. Así un manejador viejo nunca toca la conexión física que el pool ya entregó a otra persona
    (sus consultas, su commit/rollback o su cierre). `isinstance(m, psycopg.Connection)` sigue siendo verdadero."""
    __slots__ = ("_conn", "_vivo", "_ficha", "_final", "_url", "__weakref__")

    def __init__(self, conn, ficha=None, url=""):
        object.__setattr__(self, "_url", url)
        object.__setattr__(self, "_conn", conn)
        object.__setattr__(self, "_vivo", True)
        object.__setattr__(self, "_ficha", ficha)
        # Aviso, NO devolución: un manejador que se pierde sin `close()` solo deja una línea en el registro. Devolver aquí la
        # conexión física sería inseguro: `__getattr__` entrega cursores y métodos de la física que no mantienen vivo al manejador,
        # así que el GC podría devolverla mientras un cursor suyo sigue en uso y otra petición (otro negocio) la recibiría.
        # Perder un cupo es mejor que compartir una conexión. `finalize` corre a lo sumo una vez y no al apagar el intérprete.
        final = weakref.finalize(self, _avisar_olvidada, ficha, _origen())
        final.atexit = False
        object.__setattr__(self, "_final", final)

    @property
    def __class__(self):  # para `isinstance(m, psycopg.Connection)`
        return psycopg.Connection

    def _fisica(self):
        if not self._vivo:
            raise psycopg.OperationalError("the connection is closed")
        return self._conn

    def __getattr__(self, nombre):  # solo lo que no está definido aquí
        if not self._vivo:
            if nombre == "closed":
                return True
            if nombre.startswith("_"):  # `getattr(conn, "_zona", None)` y similares: como un objeto sin ese atributo
                raise AttributeError(nombre)
        return getattr(self._fisica(), nombre)

    def __setattr__(self, nombre, valor):
        setattr(self._fisica(), nombre, valor)

    def close(self) -> None:
        """Devuelve la conexión al pool; cerrar dos veces no hace nada."""
        if not self._vivo:
            return
        object.__setattr__(self, "_vivo", False)
        self._final.detach()  # ya se devuelve aquí: el finalizador no debe devolverla otra vez
        _devolver(self._conn, self._ficha)

    def __enter__(self):
        self._fisica()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        if not self._vivo:
            return
        try:
            self._conn.__exit__(exc_type, exc_val, exc_tb)  # confirma o deshace; con pool no la cierra por sí solo
        finally:
            self.close()


def _origen() -> str:
    """Quién tomó la conexión (los primeros marcos fuera de este archivo), para el aviso de un manejador olvidado."""
    marcos, f = [], sys._getframe(2)
    while f is not None and len(marcos) < 4:
        ruta = f.f_code.co_filename
        if not ruta.endswith(os.sep + "db.py"):
            marcos.append(f"{os.path.basename(ruta)}:{f.f_lineno} {f.f_code.co_name}")
        f = f.f_back
    return " <- ".join(marcos)


def _avisar_olvidada(ficha, origen: str) -> None:
    """Finalizador de un `_Manejo` recogido sin `close()`: es un fallo de quien lo usó. NO devuelve la conexión al pool (ver
    `_Manejo.__init__`): el cupo queda perdido hasta reiniciar, y esta línea dice quién lo tomó. Solo deja de contar para el detector."""
    with suppress(Exception):  # puede correr en cualquier hilo y con el intérprete a medio apagar
        _soltar_toma(ficha)
        log.warning("conexión del pool tomada y nunca devuelta (se pierde su cupo): %s", origen)


def _devolver(conn, ficha=None) -> None:
    """Devuelve la conexión física: deja de contar como tomada y, si quedó con una transacción abierta o rota, se deshace aquí
    sin ruido (el pool avisaría con un WARNING por cada una). `_preparar` la limpia después."""
    _soltar_toma(ficha)
    _tomadas.discard(conn)
    if conn.info.transaction_status in _ABIERTA:
        try:
            conn.rollback()
        except Exception:
            pass  # rota: el pool la descarta
    pool = getattr(conn, "_pool", None)
    if pool is not None:
        # `putconn` y no `conn.close()`: una conexión rota ya está marcada como cerrada y `close()` saldría sin devolverla,
        # así que el pool la seguiría contando y nunca abriría otra. `putconn` descarta la rota y repone el cupo.
        pool.putconn(conn)
    else:
        conn.close()


class _Pool(ConnectionPool):
    def _close_connection(self, conn) -> None:
        """El cierre REAL (descartar una conexión vieja, rota o al apagar), distinto del `close()` de quien la usa."""
        conn._pool = None
        psycopg.Connection.close(conn)


_pools: dict[str, ConnectionPool] = {}
_cerrojo = threading.Lock()


def _pool(url: str) -> ConnectionPool:
    """El pool de esa URL, creado al primer uso. Pequeño a propósito: el intermediario de Supabase (modo sesión, plan gratuito)
    tiene pocas conexiones. `close_returns`: `conn.close()` (y salir de un `with`) devuelve la conexión al pool, y el
    código de dominio no cambia."""
    p = _pools.get(url)
    if p is None:
        with _cerrojo:
            p = _pools.get(url)
            if p is None:
                p = _Pool(
                    url, min_size=settings.DB_POOL_MIN, max_size=max(settings.DB_POOL_MAX, settings.DB_POOL_MIN),
                    timeout=settings.DB_POOL_ESPERA_S, max_waiting=settings.DB_POOL_COLA, open=False, close_returns=True, configure=_preparar, reset=_preparar, check=_probar,
                    kwargs={"row_factory": dict_row, "cursor_factory": _CursorMedido, "keepalives": 1, "keepalives_idle": 30})
                p.open()
                _pools[url] = p
    return p


def cerrar_pools() -> None:
    """Cierra los pools (apagado de la web y del trabajador). Se pueden volver a abrir: el siguiente `connect` los crea."""
    with _cerrojo:
        pools = list(_pools.values())
        _pools.clear()
    for p in pools:
        p.close()


atexit.register(cerrar_pools)


def en_uso() -> int:
    """Cuántas conexiones de los pools están tomadas ahora (nadie las devolvió). Para vigilar que ninguna se retenga mientras
    se espera al modelo (D2)."""
    return len(_tomadas)


def en_uso_tras_devolver(base: int, espera_s: float = 2.0) -> int:
    """`en_uso`, esperando a que lo devuelto termine de limpiarse: el pool restablece cada conexión en un hilo suyo, y hasta
    entonces sigue contando. Para pruebas."""
    limite = time.monotonic() + espera_s
    while en_uso() > base and time.monotonic() < limite:
        time.sleep(0.005)
    return en_uso()


def olvidar_zonas() -> None:
    _zonas.clear()


def _abrir(url: str) -> psycopg.Connection:
    """Conexión NUEVA, fuera del pool: solo para el rol de administración."""
    m = _medidor.get()
    if m is not None:
        m.conexiones += 1
    conn = psycopg.connect(url, row_factory=dict_row, cursor_factory=_CursorMedido)
    conn.execute("select set_config('timezone', %s, false)", (TZNAME,))
    conn.commit()
    return conn


def _tomar(url: str, espera_s: float | None = None, forzada: bool = False) -> psycopg.Connection:
    """Una conexión del pool (cuenta como conexión del medidor), con manejador propio. Llega limpia: `_preparar` corrió al
    devolverla. `espera_s` acota lo que espera si el pool está agotado (por defecto, `DB_POOL_ESPERA_S`)."""
    ficha = _contar_toma(forzada)  # antes de esperar: una toma anidada se señala aunque el pool aún tenga cupo
    try:
        m = _medidor.get()
        if m is not None:
            m.conexiones += 1
        conn = _pool(url).getconn(timeout=espera_s)
    except BaseException:
        _soltar_toma(ficha)
        raise
    _tomadas.add(conn)
    return _Manejo(conn, ficha, url)


def connect_admin(url: str | None = None) -> psycopg.Connection:
    """Conexión del dueño del esquema: migraciones y comandos del operador. Se salta RLS; no usar en rutas web."""
    return _abrir(url or settings.DATABASE_URL_ADMIN)


def negocio_id_de(conn, nombre_corto: str) -> int | None:
    r = conn.execute("select id from negocio_de_nombre(%s)", (nombre_corto,)).fetchone()
    conn.rollback()
    return r["id"] if r else None


def fijar(conn, negocio_id: int | None, usuario_id: int | None = None) -> None:
    """Fija negocio y usuario activos y la zona horaria del negocio, en una sola sentencia cuando ya se conoce la zona."""
    neg = "" if negocio_id is None else str(negocio_id)
    usr = "" if usuario_id is None else str(usuario_id)
    if negocio_id is None:
        _fijar_ajustes(conn, neg, usr, TZNAME)
        return
    url = getattr(conn, "_url", None)
    clave = (url, negocio_id) if url else None  # las conexiones de admin no tienen URL del pool: sin caché, no se mezclan bases
    hit = _zonas.get(clave) if clave else None
    if hit is not None and hit[1] > time.monotonic():
        _fijar_ajustes(conn, neg, usr, hit[0])
        return
    # Primera vez de este negocio: se fija primero para que RLS deje leer su fila, y luego se aplica su zona.
    _fijar_ajustes(conn, neg, usr, TZNAME)
    r = conn.execute("select zona_horaria from negocio where id=%s", (negocio_id,)).fetchone()
    if r and clave:
        _zonas[clave] = (r["zona_horaria"], time.monotonic() + _ZONAS_VIGENCIA_S)
    _fijar_ajustes(conn, neg, usr, r["zona_horaria"] if r else TZNAME)


def connect(url: str | None = None, negocio=POR_DEFECTO, usuario_id: int | None = None, *,
            espera_s: float | None = None) -> psycopg.Connection:
    """Conexión del rol de aplicación con su negocio activo.

    `negocio`: nombre corto o id; por defecto, el negocio por defecto; `None` abre la conexión sin negocio (falla cerrado).
    `espera_s`: lo máximo que espera un cupo del pool agotado (por defecto, `DB_POOL_ESPERA_S`); al vencer, `PoolTimeout`.
    """
    return _conectar(url, negocio, usuario_id, espera_s, False)


def _conectar(url, negocio, usuario_id, espera_s, forzada) -> psycopg.Connection:
    url = url or settings.DATABASE_URL
    conn = _tomar(url, espera_s, forzada)
    try:
        if negocio is None:
            return conn
        if negocio is POR_DEFECTO:
            negocio = settings.NEGOCIO_POR_DEFECTO
        if isinstance(negocio, str):
            clave = (url, negocio)
            if clave not in _ids:
                nid = negocio_id_de(conn, negocio)
                if nid is None:
                    raise LookupError(f"No existe el negocio '{negocio}'")
                _ids[clave] = nid
            negocio = _ids[clave]
        fijar(conn, negocio, usuario_id)
        return conn
    except BaseException:
        conn.close()  # cualquier fallo antes de entregarla: vuelve al pool, o los cupos se perderían uno a uno
        raise


def sin_contexto(url: str | None = None) -> psycopg.Connection:
    return connect(url, negocio=None)


def request_conn():
    """Conexión por petición web, sin negocio: el negocio sale de la sesión o de la ruta y se fija después."""
    conn = _conectar(None, None, None, None, True)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
