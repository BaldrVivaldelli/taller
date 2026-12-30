"""El lenguaje de las tramas (el paquete `trama`), si está.

El taller tiene dos oficios. Los dibujos andan solos. Las tramas necesitan su
lenguaje, que es un paquete aparte. Se busca, en este orden:

1. donde diga `TALLER_TRAMA` (la carpeta de un checkout de trama);
2. el paquete `trama` instalado;
3. un checkout puesto al lado de este (`../trama`), si el taller corre desde
   su propio checkout.

Si no hay ninguno, o `TALLER_TRAMA=no`, las tramas quedan apagadas (ni
herramientas, ni páginas) y todo lo demás sigue igual.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

SIN_LENGUAJE = ("este taller no tiene el lenguaje de las tramas (falta el paquete `trama`): "
                "acá solo se dibuja")
APAGADO = ("no", "0", "ninguna", "ninguno")


def _traer():
    """El paquete `trama`, si es el del lenguaje (podría haber otro con ese nombre)."""
    try:
        import trama
        from trama import ErroresDeTrama, Tejido, evaluar, evaluar_archivo, vocabulario  # noqa: F401
    except ImportError:
        for nombre in [n for n in sys.modules if n == "trama" or n.startswith("trama.")]:
            del sys.modules[nombre]
        return None
    return trama


def _traer_de(raiz: Path):
    """El lenguaje desde un checkout de trama (`raiz/src/trama`)."""
    fuente = raiz.expanduser() / "src"
    if not (fuente / "trama" / "__init__.py").is_file():
        return None
    sys.path.insert(0, str(fuente))
    modulo = _traer()
    if modulo is None:
        sys.path.remove(str(fuente))
    return modulo


def _cargar():
    dicho = (os.environ.get("TALLER_TRAMA") or "").strip()
    if dicho.lower() in APAGADO:
        return None
    if dicho:
        return _traer_de(Path(dicho))
    modulo = _traer()
    if modulo is not None:
        return modulo
    este = Path(__file__).resolve().parents[2]          # el checkout del taller, si corre desde uno
    if (este / "pyproject.toml").is_file():
        return _traer_de(este.parent / "trama")
    return None


trama = _cargar()
HAY = trama is not None

if HAY:
    from trama import ErroresDeTrama, Tejido, evaluar, evaluar_archivo, vocabulario
else:
    Tejido = None
    vocabulario = None

    class ErroresDeTrama(Exception):
        """Sin el lenguaje no hay trama que evaluar: esto nunca se levanta."""
        errores: list = []

    def evaluar(*_, **__):
        raise RuntimeError(SIN_LENGUAJE)

    def evaluar_archivo(*_, **__):
        raise RuntimeError(SIN_LENGUAJE)
