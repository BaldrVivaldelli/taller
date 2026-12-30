"""La mesa de dibujo: donde viven los dibujos del taller y sus puntadas.

Un dibujo tiene un nombre y hasta dos caras, cada una su archivo y su
historia: el croquis (`<nombre>.excalidraw`) y el plano (`<nombre>.drawio`).
Cada cambio es una puntada (quién, por qué, cuándo) como las de las tramas,
en la misma tabla, con `que` = la cara. Cada versión pintada guarda su
imagen y su revisión, para no pintarla dos veces.
"""
from __future__ import annotations

import json
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from . import acomodar, caras, espejo, ojos, trazo
from .dibujo import CARAS, Modelo
from .mesa import NOMBRE, Mesa, Puntada, Rechazo, _escribir_atomico, sha256

EXTENSION = {"croquis": ".excalidraw", "plano": ".drawio"}

ESQUEMA = """
create table if not exists vistas (
  cara text not null,
  nombre text not null,
  n integer not null,          -- la puntada pintada
  png text not null,           -- sha256 del PNG en objetos
  revision text not null,      -- json: lista de avisos
  fecha real not null,
  primary key (cara, nombre, n)
);
create table if not exists ajustes_de_dibujo (
  nombre text primary key,
  direccion text not null default 'derecha'   -- hacia dónde se acomoda: derecha o abajo
);
create table if not exists espejados (
  nombre text primary key,      -- los dibujos cuyas dos caras ya se juntaron una vez
  fecha real not null
);
"""


LETRA_AL_DIA = 1        # el user_version de una mesa cuyos croquis ya tienen la letra a la medida de sus cajas
NOTA_A_MANO = "a mano"
JUNTAR_S = 120          # guardados de la misma mano con menos de esto entre sí son una sola puntada


@dataclass
class AMano:
    """Lo que devuelve un guardado desde un editor."""
    puntada: Puntada
    datos: bytes
    fusionado: bool


@dataclass
class Trazado:
    """Lo que devuelve una puntada de dibujo."""
    puntada: Puntada
    cambios: trazo.Cambios
    modelo: Modelo
    avisos: list[str]


class Dibujos:
    def __init__(self, mesa: Mesa):
        self.mesa = mesa
        self.carpeta = mesa.raiz / "dibujos"
        self.carpeta.mkdir(parents=True, exist_ok=True)
        with mesa._lock:
            mesa._db.executescript(ESQUEMA)
        # quién guardó último cada cara (un id por pestaña abierta; None = un agente):
        # así una página no se recarga con lo que ella misma guardó
        self.origenes: dict[tuple[str, str], str | None] = {}
        self.al_cambiar = lambda nombre: None         # la réplica de Drive se cuelga acá

    # ------------------------------------------------------------ archivos

    def ruta(self, nombre: str, cara: str) -> Path:
        if cara not in CARAS:
            raise Rechazo(f"la cara es «croquis» (Excalidraw, a mano) o «plano» (draw.io, prolijo), no «{cara}»")
        if not NOMBRE.match(nombre):
            raise Rechazo(f"«{nombre}» no sirve como nombre de dibujo: letras, números, - y _ (sin barras ni extensión)")
        return self.carpeta / f"{nombre}{EXTENSION[cara]}"

    def caras(self, nombre: str) -> list[str]:
        return [c for c in CARAS if self.ruta(nombre, c).is_file()]

    def existe(self, nombre: str) -> bool:
        return bool(self.caras(nombre))

    def leer_bytes(self, nombre: str, cara: str) -> bytes | None:
        r = self.ruta(nombre, cara)
        return r.read_bytes() if r.is_file() else None

    def modelo(self, nombre: str, cara: str) -> Modelo:
        _, m = caras.leer(cara, self.leer_bytes(nombre, cara))
        m.direccion = self.direccion(nombre)
        return m

    def direccion(self, nombre: str) -> str:
        with self.mesa._lock:
            fila = self.mesa._db.execute("select direccion from ajustes_de_dibujo where nombre = ?", (nombre,)).fetchone()
        return fila[0] if fila else "derecha"

    def nombres(self) -> list[str]:
        return sorted({p.stem for p in self.carpeta.iterdir() if p.suffix in EXTENSION.values()})

    # ------------------------------------------------------------ puntadas

    def dibujar(self, nombre: str, cara: str, texto: str, autor: str, nota: str) -> Trazado:
        """Una puntada de trazo: o entra entera o no cambia nada (ErroresDeTrazo, Rechazo)."""
        ruta = self.ruta(nombre, cara)
        ordenes = trazo.leer(texto)
        if not ordenes:
            raise Rechazo("el trazo está vacío: escribí al menos una pieza (la guía la da guia_de_dibujo)")
        with self.mesa._lock:
            previo = ruta.read_bytes() if ruta.is_file() else None
            try:
                doc, modelo = caras.leer(cara, previo)
            except (ValueError, KeyError) as e:
                raise Rechazo(f"no pude leer el {cara} que hay: {e}") from e
            fila = self.mesa._db.execute("select direccion from ajustes_de_dibujo where nombre = ?", (nombre,)).fetchone()
            modelo.direccion = fila[0] if fila else "derecha"
            antes = modelo.direccion
            cambios = trazo.aplicar(modelo, ordenes)
            movidas = acomodar.acomodar(modelo, cambios, cara)
            datos = caras.escribir(cara, doc, modelo, movidas)
            self._espejar_una_vez(nombre)
            puntada = self._guardar(nombre, cara, datos, autor, nota or cambios.contar())
            self.origenes[(nombre, cara)] = None
            self._reflejar(nombre, cara, previo, datos, autor, nota or cambios.contar())
            if modelo.direccion != antes:
                self.mesa._db.execute("insert or replace into ajustes_de_dibujo (nombre, direccion) values (?, ?)",
                                      (nombre, modelo.direccion))
                self.mesa._db.commit()
        return Trazado(puntada, cambios, modelo, ojos.revisar(modelo, cara))

    def guardar(self, nombre: str, cara: str, datos: bytes, autor: str, nota: str) -> Puntada:
        """Una cara entera tal como llega (la guarda un editor): tiene que leerse."""
        self.ruta(nombre, cara)
        try:
            caras.leer(cara, datos)
        except (ValueError, KeyError) as e:
            raise Rechazo(f"eso no es un {cara} que el taller sepa leer: {e}") from e
        with self.mesa._lock:
            ruta = self.ruta(nombre, cara)
            previo = ruta.read_bytes() if ruta.is_file() else None
            p = self._guardar(nombre, cara, datos, autor, nota)
            self._reflejar(nombre, cara, previo, datos, autor, nota)
            return p

    def guardar_a_mano(self, nombre: str, cara: str, datos: bytes, base: str | None, autor: str,
                       origen: str | None = None, nota: str = NOTA_A_MANO) -> AMano:
        """Lo que manda un editor de la página mientras alguien dibuja.

        Si desde `base` (la versión de la que partió) otro dibujó, se juntan las
        dos manos (el croquis por elemento, el plano celda por celda). Los
        guardados seguidos de la misma persona, con menos de dos minutos entre
        uno y otro, son una sola puntada que crece: la historia no se llena de
        borradores."""
        ruta = self.ruta(nombre, cara)
        try:
            caras.leer(cara, datos)
        except (ValueError, KeyError, ET.ParseError) as e:
            raise Rechazo(f"eso no es un {cara} que el taller sepa leer: {e}") from e
        with self.mesa._lock:
            self._espejar_una_vez(nombre)
            actual = ruta.read_bytes() if ruta.is_file() else None
            fusionado = False
            if actual is not None and base and sha256(actual) != base:
                if cara == "croquis":
                    datos = caras.fusionar_croquis(actual, datos)
                else:
                    # una base que no es un sha o que no está (el bolsillo la primera vez): se junta contra
                    # un plano vacío, o sea que queda todo lo de los dos lados (nada se borra)
                    previa = self.mesa.objetos / base if re.fullmatch(r"[0-9a-f]{64}", base) else None
                    previa = previa.read_bytes() if previa and previa.is_file() else \
                        caras.plano_a_bytes(caras.plano_vacio())
                    datos = caras.fusionar_plano(previa, actual, datos)
                fusionado = True
            ultima = self._a_mano(nombre, cara, datos, autor, nota)
            self.origenes[(nombre, cara)] = origen
            self._reflejar(nombre, cara, actual, datos, autor, nota)
        return AMano(ultima, datos, fusionado)

    def _a_mano(self, nombre: str, cara: str, datos: bytes, autor: str, nota: str) -> Puntada:
        """Escribe la cara; si la última puntada es de la misma mano, con la misma
        nota y de hace menos de dos minutos, la puntada crece en vez de sumar otra."""
        ruta = self.ruta(nombre, cara)
        sha = sha256(datos)
        ultima = self.mesa._ultima(cara, nombre)
        autor = (autor or "").strip() or "anónimo"
        if ultima and ultima.sha == sha and ruta.is_file():
            return ultima
        self.al_cambiar(nombre)
        self.mesa.guardar_objeto(datos)
        _escribir_atomico(ruta, datos)
        ahora = time.time()
        if ultima and ultima.autor == autor and ultima.nota == nota and ahora - ultima.fecha < JUNTAR_S:
            self.mesa._db.execute("update puntadas set sha = ?, fecha = ? where que = ? and nombre = ? and n = ?",
                                  (sha, ahora, cara, nombre, ultima.n))
            self.mesa._db.execute("delete from vistas where cara = ? and nombre = ? and n = ?", (cara, nombre, ultima.n))
            self.mesa._db.commit()
            return Puntada(cara, nombre, ultima.n, sha, autor, nota, ahora)
        return self.mesa._puntada(cara, nombre, sha, autor, nota)

    # ------------------------------------------------------------ el espejo

    def _reflejar(self, nombre: str, cara: str, antes: bytes | None, despues: bytes, autor: str, nota: str) -> None:
        """Lleva a la otra cara lo que cambió en esta (con el lock tomado)."""
        otra = "plano" if cara == "croquis" else "croquis"
        ruta = self.ruta(nombre, otra)
        actual = ruta.read_bytes() if ruta.is_file() else None
        try:
            nuevo = espejo.reflejar(cara, antes, despues, actual)
        except (ValueError, KeyError, TypeError, ET.ParseError):
            return                       # una cara que no se puede reflejar no frena el guardado de la otra
        if nuevo is None:
            return
        self._a_mano(nombre, otra, nuevo, autor, f"{nota} (desde el {cara})" if nota else f"desde el {cara}")
        self.origenes[(nombre, otra)] = None

    def _espejar_una_vez(self, nombre: str) -> None:
        """La primera vez, las dos caras se juntan: cada una recibe lo que le falta
        de la otra (nada se borra). Un dibujo con una sola cara estrena la otra."""
        if self.mesa._db.execute("select 1 from espejados where nombre = ?", (nombre,)).fetchone():
            return
        hay = {c: self.ruta(nombre, c).read_bytes() for c in CARAS if self.ruta(nombre, c).is_file()}
        if hay:
            for cara in CARAS:
                otra = "plano" if cara == "croquis" else "croquis"
                if cara not in hay:
                    continue
                actual = self.ruta(nombre, otra).read_bytes() if self.ruta(nombre, otra).is_file() else None
                try:
                    nuevo = espejo.reflejar(cara, espejo.lo_que_ya_tiene(cara, hay[cara], actual), hay[cara], actual)
                except (ValueError, KeyError, TypeError, ET.ParseError):
                    continue
                if nuevo is not None:
                    self._guardar(nombre, otra, nuevo, "taller", f"lo que faltaba del {cara}")
                    self.origenes[(nombre, otra)] = None
        self.mesa._db.execute("insert or replace into espejados (nombre, fecha) values (?, ?)", (nombre, time.time()))
        self.mesa._db.commit()

    def espejar(self, nombre: str) -> None:
        with self.mesa._lock:
            self._espejar_una_vez(nombre)

    def poner_la_letra(self) -> list[str]:
        """Una sola vez por mesa: pone a la medida de sus cajas los textos de los croquis de antes (ver
        `espejo.con_la_letra_del_plano`). No es un dibujo de nadie, es lo que el espejo tendría que haber
        hecho: queda en la última puntada, con su autor y su fecha, y la versión anterior sigue en objetos.
        Sus imágenes se vuelven a pintar, también las que mostraban piezas borradas."""
        hechos = []
        with self.mesa._lock, self.mesa._db as db:
            if db.execute("pragma user_version").fetchone()[0] >= LETRA_AL_DIA:
                return hechos
            for nombre in self.nombres():
                ultima = self.mesa._ultima("croquis", nombre)
                croquis, plano = self.leer_bytes(nombre, "croquis"), self.leer_bytes(nombre, "plano")
                if ultima is None or not croquis:
                    continue
                db.execute("delete from vistas where cara = 'croquis' and nombre = ? and n = ?", (nombre, ultima.n))
                try:
                    nuevo = espejo.con_la_letra_del_plano(croquis, plano) if plano else None
                except Exception:  # noqa: BLE001  (que un dibujo raro no frene a los demás: queda como estaba)
                    continue
                if nuevo is not None:
                    sha = self.mesa.guardar_objeto(nuevo)
                    _escribir_atomico(self.ruta(nombre, "croquis"), nuevo)
                    db.execute("update puntadas set sha = ? where que = 'croquis' and nombre = ? and n = ?",
                               (sha, nombre, ultima.n))
                    hechos.append(nombre)
            db.execute(f"pragma user_version = {LETRA_AL_DIA}")
        return hechos

    def _guardar(self, nombre: str, cara: str, datos: bytes, autor: str, nota: str) -> Puntada:
        self.al_cambiar(nombre)
        ruta = self.ruta(nombre, cara)
        sha = sha256(datos)
        ultima = self.mesa._ultima(cara, nombre)
        if ultima and ultima.sha == sha and ruta.is_file():
            return ultima
        self.mesa.guardar_objeto(datos)
        _escribir_atomico(ruta, datos)
        return self.mesa._puntada(cara, nombre, sha, (autor or "").strip() or "anónimo", nota or "")

    def puntadas_desde(self, desde: float) -> list[Puntada]:
        """Las puntadas de dibujo después de `desde` (para avisar en vivo)."""
        with self.mesa._lock:
            filas = self.mesa._db.execute(
                "select que, nombre, n, sha, autor, nota, fecha from puntadas where que in ('croquis', 'plano') "
                "and fecha > ? order by fecha", (desde,)).fetchall()
        return [Puntada(*f) for f in filas]

    def historia(self, nombre: str, cara: str, cuantas: int = 20) -> list[Puntada]:
        return self.mesa.historia(cara, nombre, cuantas)

    def ultima(self, nombre: str, cara: str) -> Puntada | None:
        h = self.historia(nombre, cara, 1)
        return h[0] if h else None

    # ------------------------------------------------------------ vistas (lo pintado)

    def vista(self, nombre: str, cara: str, n: int) -> tuple[Path, list[str]] | None:
        with self.mesa._lock:
            fila = self.mesa._db.execute("select png, revision from vistas where cara = ? and nombre = ? and n = ?",
                                         (cara, nombre, n)).fetchone()
        if not fila:
            return None
        try:
            return self.mesa.objeto(fila[0]), json.loads(fila[1])
        except Rechazo:
            return None

    def guardar_vista(self, nombre: str, cara: str, n: int, png: bytes, avisos: list[str]) -> Path:
        sha = self.mesa.guardar_objeto(png)
        with self.mesa._lock:
            self.mesa._db.execute("insert or replace into vistas (cara, nombre, n, png, revision, fecha) "
                                  "values (?, ?, ?, ?, ?, ?)", (cara, nombre, n, sha, json.dumps(avisos), time.time()))
            self.mesa._db.commit()
        return self.mesa.objeto(sha)

    def ultima_vista(self, nombre: str, cara: str) -> tuple[int, Path] | None:
        """La imagen más nueva que haya de esa cara (puede ser de una puntada anterior)."""
        with self.mesa._lock:
            fila = self.mesa._db.execute("select n, png from vistas where cara = ? and nombre = ? order by n desc "
                                         "limit 1", (cara, nombre)).fetchone()
        if not fila:
            return None
        try:
            return fila[0], self.mesa.objeto(fila[1])
        except Rechazo:
            return None

    # ------------------------------------------------------------ para leer

    def listar(self) -> list[dict]:
        filas = []
        for nombre in self.nombres():
            fila = {"nombre": nombre, "caras": {}}
            for cara in self.caras(nombre):
                u = self.ultima(nombre, cara)
                m = self.modelo(nombre, cara)
                fila["caras"][cara] = {"ultima": u, "piezas": len(m.piezas), "flechas": len(m.flechas),
                                       "sueltos": len(m.sueltos)}
            fila["notas"] = len(self.mesa.notas(nombre, abiertas=True, que="dibujo"))
            filas.append(fila)
        return filas

    def describir(self, nombre: str, cara: str) -> str:
        """Una cara para un agente: sus piezas como trazo, con dónde está cada una."""
        m = self.modelo(nombre, cara)
        lineas = [f"# {cara} de «{nombre}» · dirección: {m.direccion}"]
        if m.piezas or m.flechas:
            lineas.append(m.como_trazo())
            lineas.append("# dónde está cada pieza (x, y, ancho × alto)")
            for p in m.piezas.values():
                if p.lugar:
                    r = p.lugar
                    lineas.append(f"#   {p.id}: {round(r.x)}, {round(r.y)}, {round(r.w)} × {round(r.h)}")
        if m.sueltos:
            lineas.append(f"# además hay {len(m.sueltos)} cosa(s) dibujada(s) a mano sin nombre: se respetan y se esquivan")
        return "\n".join(lineas)
