"""Mide cuánto tarda cada fase de un mensaje del asistente, sin API ni clave: usa el modelo falso (estudia/asistente/falso.py).

    uv run python scripts/medir_asistente.py [N] [--demora-ms 200] [--usuario X] [--url postgresql://...]

Pasa N mensajes (20 por defecto) por `conversar()` como auxiliar contra la base de DATABASE_URL (la del `.env`, o la que
pases con --url: directa, 5433, o detrás de Toxiproxy, 5434, ver `make dev-lento`). Los mensajes se mezclan en conversaciones
de cuatro: un saludo (sin herramientas), «agenda» (una herramienta), un seguimiento y «busca» (otra herramienta). Imprime p50 y
p95 de cada fase y de las conexiones y consultas por mensaje, y cuánto caché habría leído el modelo real (simulado).

Escribe en la base de DATABASE_URL: conversaciones y mensajes del asistente del usuario auxiliar (cuentan para el tope diario)
y los accesos de auditoría de las herramientas. Úsalo solo con la base local de demostración. Requiere el interruptor
`asistente_equipo` encendido: `make negocio ARGS="config blissens asistente_equipo true"`. Solo arranca con ENTORNO=local.
"""
import argparse
import statistics
import sys
from urllib.parse import urlparse

from estudia import config, db, logs, settings
from estudia.asistente import conversacion
from estudia.asistente.falso import CacheSimulado, ClienteFalso
from estudia.asistente.mcp import SinActor, actor_de

GUION = ["Hola, ¿qué tal?", "¿Qué hay en la agenda de hoy?", "Gracias, ¿algo más para tener en cuenta?", "Busca un paciente por nombre"]


def percentil(valores: list[float], p: int) -> float:
    v = sorted(valores)
    return v[min(len(v) - 1, round(p / 100 * (len(v) - 1)))] if v else 0.0


def resumen(nombre: str, valores: list[float]) -> str:
    return f"{nombre:<22}{percentil(valores, 50):>10.1f}{percentil(valores, 95):>10.1f}{statistics.fmean(valores) if valores else 0:>10.1f}"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="scripts/medir_asistente.py")
    ap.add_argument("n", nargs="?", type=int, default=20, help="mensajes a enviar (20)")
    ap.add_argument("--demora-ms", type=int, default=200, help="lo que tarda cada llamada del modelo falso (200)")
    ap.add_argument("--usuario", help="nombre de usuario de la auxiliar (por defecto, la primera activa)")
    ap.add_argument("--url", help="DATABASE_URL a usar (por defecto, la del entorno)")
    a = ap.parse_args(argv)
    if settings.ENTORNO != "local":
        print(f"Solo con ENTORNO=local (ENTORNO={settings.ENTORNO}).", file=sys.stderr)
        return 1
    if a.url:
        settings.DATABASE_URL = a.url
    host = urlparse(settings.DATABASE_URL).hostname  # escribe conversaciones y auditoría: nunca contra una base remota
    if host not in ("127.0.0.1", "localhost"):
        print(f"Se niega a escribir en una base que no es local (host: {host}). Usa 127.0.0.1 o localhost.", file=sys.stderr)
        return 1
    conn = db.connect(negocio=None)
    try:
        negocio_id = db.negocio_id_de(conn, settings.NEGOCIO_POR_DEFECTO)
    finally:
        conn.close()
    conn = db.connect()
    try:
        actor = actor_de(conn, negocio_id, "auxiliar", a.usuario)
        if not config.get(conn, "asistente_equipo"):
            print('El asistente del equipo está apagado: make negocio ARGS="config blissens asistente_equipo true"', file=sys.stderr)
            return 1
    except SinActor as e:
        print(str(e), file=sys.stderr)
        return 1
    finally:
        conn.close()

    cliente = ClienteFalso(a.demora_ms, cache=CacheSimulado())
    lineas: list[dict] = []
    logs.evento = lambda **campos: lineas.append(campos)  # la línea de `conversar` queda aquí, no en la salida estándar
    conversacion_id = None
    for i in range(a.n):
        if i % len(GUION) == 0:
            conversacion_id = None
        # cada texto es único: repetir uno exacto daría aciertos de caché que un mensaje real no tendría
        antes = len(lineas)
        r = conversacion.conversar(actor, f"{GUION[i % len(GUION)]} ({i})", conversacion_id, cliente=cliente)
        for x in lineas[antes:]:
            x["tipo"] = i % len(GUION)  # el tipo viaja con su línea: si un mensaje falla, los demás no cambian de grupo
        conversacion_id = r["conversacion_id"]
    ok = [x for x in lineas if x.get("resultado") == "ok"]
    if len(ok) != len(lineas):
        print(f"AVISO: {len(lineas) - len(ok)} de {len(lineas)} mensajes no terminaron en ok: "
              f"{sorted({x.get('resultado') for x in lineas} - {'ok'})}", file=sys.stderr)
    print(f"{len(ok)} mensajes ok · base: {settings.DATABASE_URL.split('@')[-1]} · modelo falso: {a.demora_ms} ms por llamada")
    print(f"{'ms por mensaje':<22}{'p50':>10}{'p95':>10}{'media':>10}")
    for nombre, f in [("total", lambda x: x["ms"]), ("inicio", lambda x: x["ms_inicio"]), ("precarga", lambda x: x["ms_precarga"]),
                      ("modelo (suma)", lambda x: sum(x["ms_modelo"])), ("herramientas", lambda x: x["ms_herramientas"]),
                      ("guardar", lambda x: x["ms_guardar"]),
                      ("sin modelo (total-modelo)", lambda x: x["ms"] - sum(x["ms_modelo"]))]:
        print(resumen(nombre, [f(x) for x in ok]))
    print(f"\n{'por mensaje':<22}{'p50':>10}{'p95':>10}{'media':>10}")
    for nombre, campo in [("conexiones", "conexiones"), ("consultas", "consultas"), ("tokens_entrada", "tokens_entrada")]:
        print(resumen(nombre, [x[campo] for x in ok]))
    print("\nCaché simulado (tokens aproximados, largo/4; p50 por tipo de mensaje):")
    tipos = ("1.º, sin herramientas", "2.º, con agenda", "3.º, sin herramientas", "4.º, con buscar_pacientes")
    for k, etiqueta in enumerate(tipos):
        grupo = [x for x in ok if x.get("tipo") == k]
        if grupo:
            print(f"  {etiqueta:<26} leídos {percentil([x['cache_leidos'] for x in grupo], 50):>8.0f}"
                  f" · escritos {percentil([x['cache_escritos'] for x in grupo], 50):>8.0f}  (n={len(grupo)})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
