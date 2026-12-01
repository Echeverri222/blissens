"""Trabajador: llama al ciclo de tareas cada pocos segundos."""
import signal
import time

from . import db, tasks


def _terminar(_senal, _marco) -> None:
    raise SystemExit(0)  # SIGTERM por defecto mata sin correr los `finally`: así sí se cierra el pool


def main(interval: float = 3.0) -> None:
    print("Trabajador activo: ciclo cada", interval, "s")
    signal.signal(signal.SIGTERM, _terminar)
    try:
        while True:
            try:
                tasks.cycle()
            except Exception as e:  # el trabajador no se cae: la falla queda visible en el panel
                print("Error en el ciclo:", e)
            time.sleep(interval)
    finally:
        db.cerrar_pools()  # Ctrl+C o SIGTERM (ver `_terminar`): el pool se cierra limpio


if __name__ == "__main__":
    main()
