"""Corre `manage.py` con los settings REALES de cada proyecto, en un proceso aparte.

La suite usa `tests/django_settings.py` (la mezcla de los tres, con SQLite y el
storage simple), así que lo que sólo falla con la configuración de producción no
se ve desde ahí. No necesita Postgres: apunta a un puerto cerrado.
"""

import os
import subprocess
import sys
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
PROYECTOS = {
    "el-taller": "el_taller",
    "la-gerencia": "la_gerencia",
    "la-recepcion": "la_recepcion",
}


def correr(proyecto: str, *args: str) -> subprocess.CompletedProcess:
    entorno = {
        **os.environ,
        "DJANGO_SETTINGS_MODULE": f"{PROYECTOS[proyecto]}.settings",
        "DESPACHO_ENV": "production",
        "POSTGRES_DB": "x", "POSTGRES_USER": "x", "POSTGRES_PASSWORD": "x",
        "POSTGRES_HOST": "127.0.0.1", "POSTGRES_PORT": "1",
        # La Gerencia toma de El Taller las apps que su Dockerfile copia.
        "PYTHONPATH": os.pathsep.join([str(RAIZ), str(RAIZ / proyecto), str(RAIZ / "el-taller")]),
    }
    return subprocess.run(
        [sys.executable, *args], cwd=RAIZ / proyecto, env=entorno,
        capture_output=True, text=True, timeout=300,
    )
