"""Las pruebas corren con una persona de mentira: el taller toma su nombre al
cargarse (`taller.ajustes`), así que se dice antes de importar nada suyo. Y sin
un taller de casa: lo que haya en la máquina de quien corre las pruebas no cuenta.

Las pruebas de las tramas necesitan su lenguaje (el paquete `trama`, que va
aparte): sin él se saltean, y las de los dibujos corren igual. Llevan la marca
`con_tramas`; `TALLER_TRAMA=no pytest` corre el taller que solo dibuja."""
import os

import pytest

os.environ["TALLER_NOMBRE"] = "Rita"
os.environ.pop("TALLER_URL", None)

from taller import lenguaje  # noqa: E402  (después de decir el nombre)


def pytest_configure(config):
    config.addinivalue_line("markers", "con_tramas: la prueba necesita el lenguaje de las tramas (el paquete `trama`)")


def pytest_collection_modifyitems(config, items):
    if lenguaje.HAY:
        return
    saltear = pytest.mark.skip(reason="sin el lenguaje de las tramas (falta el paquete `trama`)")
    for item in items:
        if "con_tramas" in item.keywords:
            item.add_marker(saltear)
