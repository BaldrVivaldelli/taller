"""Lo que el taller sabe de quien lo usa: su nombre y dónde está su taller.

Cada cosa sale de una variable de entorno o, si no está, de un archivo de una
línea en `~/.config/taller/` (al lado del token):

    TALLER_NOMBRE   o   ~/.config/taller/nombre   cómo te llaman los agentes
    TALLER_URL      o   ~/.config/taller/url      tu taller, si no es el de esta máquina

Sin nombre, se usa el de la cuenta. Sin URL, el taller es el de esta máquina
(`taller bolsillo`, en http://localhost:8095) y no hay otro con el que
sincronizar.
"""
from __future__ import annotations

import os
import re
from pathlib import Path

LOCAL = "http://localhost:8095"      # el taller de esta máquina (`taller bolsillo`)


def carpeta() -> Path:
    return Path("~/.config/taller").expanduser()


def _ajuste(variable: str, archivo: str) -> str | None:
    valor = (os.environ.get(variable) or "").strip()
    if valor:
        return valor
    try:
        renglones = (carpeta() / archivo).read_text(encoding="utf-8").split("\n")
    except OSError:
        return None
    return renglones[0].strip() or None


def _de_la_cuenta() -> str:
    """El nombre de pila de la cuenta, si lo tiene; si no, el usuario."""
    try:
        import pwd
        cuenta = pwd.getpwuid(os.getuid())
        completo = cuenta.pw_gecos.split(",")[0].strip()
        nombre = completo.split()[0] if completo else cuenta.pw_name
    except (ImportError, KeyError, IndexError):       # otro sistema, o una cuenta sin entrada
        nombre = os.environ.get("USER") or os.environ.get("USERNAME") or "vos"
    return nombre if nombre != nombre.lower() else nombre[:1].upper() + nombre[1:]


def _limpio(texto: str | None) -> str:
    """Un nombre que entra en cualquier texto: letras, números, espacio, punto, guion y
    apóstrofo (va adentro de plantillas con llaves y de páginas)."""
    return re.sub(r"[^\w .'\-]", "", texto or "").strip()[:40].strip()


def nombre() -> str:
    return _limpio(_ajuste("TALLER_NOMBRE", "nombre")) or _limpio(_de_la_cuenta()) or "vos"


def url_de_casa() -> str | None:
    """El taller que no es el de esta máquina (el de casa), si hay uno dicho."""
    valor = _ajuste("TALLER_URL", "url")
    return valor.rstrip("/") if valor else None


def url() -> str:
    """Con qué taller habla el cliente: el de casa, o el de esta máquina."""
    return url_de_casa() or LOCAL


# Se leen una vez, al arrancar: un servicio que corre toma el nombre nuevo cuando se reinicia.
PERSONA = nombre()           # como se escribe: «Hablale a Rita»
FIRMA = PERSONA.lower()      # como firma lo que hace a mano: el autor de sus puntadas y sus notas
DONDE_VA = "@persona"        # en una plantilla, donde va el nombre


def con_nombre(texto: str) -> str:
    """Una plantilla, con el nombre de quien usa el taller donde dice «@persona»."""
    return texto.replace(DONDE_VA, PERSONA)
