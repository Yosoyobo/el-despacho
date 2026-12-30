"""Ningún proyecto tiene cambios de modelo sin su migración.

`makemigrations --check` salió sucio durante meses y nadie lo vio: el siguiente
`makemigrations` de quien fuera arrastraba cambios ajenos a su migración.
"""

import pytest

from tests._proyectos import PROYECTOS, correr


@pytest.mark.parametrize("proyecto", PROYECTOS)
def test_no_hay_migraciones_pendientes(proyecto):
    r = correr(proyecto, "manage.py", "makemigrations", "--check", "--dry-run")
    assert r.returncode == 0, f"{proyecto}: falta una migración\n{r.stdout}\n{r.stderr[-2000:]}"
