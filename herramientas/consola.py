"""Salida de consola: UTF-8 cuando no hay una terminal delante."""
import sys


def preparar_salida() -> None:
    """Reconfigura stdout y stderr a UTF-8 si van a una tubería o a un archivo.

    Un agente que corre las herramientas desde Git Bash lee la salida por tubería;
    sin esto las tildes llegan en la página de códigos de Windows. Una terminal
    (isatty verdadero) no se toca. Es idempotente y no falla con flujos sin
    `reconfigure`.
    """
    for flujo in (sys.stdout, sys.stderr):
        try:
            if flujo.isatty():
                continue
            flujo.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            continue
