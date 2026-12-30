"""La mesa: donde viven las tramas, sus bibliotecas y sus adjuntos.

Es una carpeta, como la que usás en la laptop: todo junto, así `usar invierno`
y `adjunto faro: faro.svg` resuelven igual que allá. Cada cosa que entra se
guarda además por su sha256 en `objetos/`, y nunca se borra: un trabajo
encolado nombra sus archivos por sha, así se teje exactamente lo que se pidió
aunque alguien cambie la trama mientras espera.

Cada cambio es una puntada: qué (trama o adjunto), quién, por qué y cuándo.
Una trama que no evalúa no entra: los errores vuelven con su línea y su
arreglo, como en `trama validar`.
"""
from __future__ import annotations

import hashlib
import os
import re
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from . import lenguaje
from .lenguaje import ErroresDeTrama, Tejido, evaluar, evaluar_archivo

# Un adjunto reservado (el material de una marca) vive solo en el telar: en la
# mesa queda un sello con su sha, y el obrero lo cambia por el archivo de verdad,
# que se copió a la máquina del telar desde la laptop (`taller reservar`). Ni la
# mesa ni los agentes lo ven nunca.
RESERVADO = b"reservado por el taller: vive en el telar\n"


def sello_de_reserva(archivo: str, sha: str) -> bytes:
    return RESERVADO + f"sha256: {sha}\narchivo: {archivo}\n".encode()


def sha_reservado(datos: bytes) -> str | None:
    """El sha del archivo de verdad, si `datos` es un sello de reserva."""
    if not datos.startswith(RESERVADO):
        return None
    m = re.search(rb"^sha256: ([0-9a-f]{64})$", datos, re.M)
    return m.group(1).decode() if m else None


NOMBRE = re.compile(r"^\w[\w\- ]{0,63}$")                  # una trama: sin barras ni extensión
ARCHIVO = re.compile(r"^\w[\w\- .]{0,127}\.\w{1,8}$")     # un adjunto: con extensión, sin barras

ESQUEMA = """
create table if not exists puntadas (
  id integer primary key,
  que text not null,          -- 'trama' o 'adjunto'
  nombre text not null,       -- la trama (sin .trama) o el archivo
  n integer not null,         -- la versión de ese nombre, desde 1
  sha text not null,
  autor text not null,
  nota text not null,
  fecha real not null
);
create index if not exists puntadas_nombre on puntadas (que, nombre, n);
create table if not exists notas (
  id integer primary key,
  trama text not null,
  texto text not null,
  autor text not null,
  fecha real not null,
  resuelta real,              -- cuándo, o null si sigue abierta
  resuelta_por text,
  como text,                  -- qué se hizo, en una línea
  para text,                  -- qué agente pidió quien anotó (claude, codex, kiro-cli), o null
  que text not null default 'trama'   -- de qué es la nota: una 'trama' o un 'dibujo'
);
create index if not exists notas_trama on notas (trama, resuelta);
"""


@dataclass
class Nota:
    id: int
    trama: str
    texto: str
    autor: str
    fecha: float
    resuelta: float | None = None
    resuelta_por: str | None = None
    como: str | None = None
    para: str | None = None
    que: str = "trama"

    def __str__(self) -> str:
        cuando = time.strftime("%Y-%m-%d %H:%M", time.localtime(self.fecha))
        estado = (f" → resuelta por {self.resuelta_por}: {self.como}" if self.resuelta else "")
        return f"nota {self.id} ({cuando}, {self.autor}): {self.texto}{estado}"


NOTA = "id, trama, texto, autor, fecha, resuelta, resuelta_por, como, para, que"


@dataclass
class Puntada:
    que: str
    nombre: str
    n: int
    sha: str
    autor: str
    nota: str
    fecha: float

    def __str__(self) -> str:
        cuando = time.strftime("%Y-%m-%d %H:%M", time.localtime(self.fecha))
        return f"#{self.n} {cuando} · {self.autor}: {self.nota or '(sin nota)'} · {self.sha[:12]}"


class Rechazo(Exception):
    """Lo que se pidió no entra a la mesa; el mensaje dice por qué y qué hacer."""


def _con_lenguaje() -> None:
    """Lo que sigue evalúa una trama: sin el lenguaje, no se puede."""
    if not lenguaje.HAY:
        raise Rechazo(lenguaje.SIN_LENGUAJE)


def sha256(datos: bytes) -> str:
    return hashlib.sha256(datos).hexdigest()


def _escribir_atomico(ruta: Path, datos: bytes) -> None:
    tmp = ruta.with_name(f".{ruta.name}.{os.getpid()}.tmp")
    tmp.write_bytes(datos)
    os.replace(tmp, ruta)


class Mesa:
    def __init__(self, raiz: Path):
        self.raiz = Path(raiz)
        self.carpeta = self.raiz / "mesa"
        self.objetos = self.raiz / "objetos"
        for d in (self.carpeta, self.objetos):
            d.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(self.raiz / "taller.db", check_same_thread=False)
        self._db.executescript(ESQUEMA)
        columnas = {c[1] for c in self._db.execute("pragma table_info(notas)")}
        if "para" not in columnas:
            self._db.execute("alter table notas add column para text")     # mesas de antes de la aguja
        if "que" not in columnas:                                          # mesas de antes de los dibujos
            self._db.execute("alter table notas add column que text not null default 'trama'")
        self._db.commit()
        self._lock = threading.Lock()

    # ------------------------------------------------------------ objetos

    def guardar_objeto(self, datos: bytes) -> str:
        sha = sha256(datos)
        ruta = self.objetos / sha
        if not ruta.exists():
            _escribir_atomico(ruta, datos)
        return sha

    def objeto(self, sha: str) -> Path:
        if not re.fullmatch(r"[0-9a-f]{64}", sha):
            raise Rechazo(f"«{sha}» no es un sha256")
        ruta = self.objetos / sha
        if not ruta.is_file():
            raise Rechazo(f"no hay ningún objeto {sha[:12]} en el taller")
        return ruta

    # ------------------------------------------------------------ tramas

    def ruta(self, nombre: str) -> Path:
        nombre = nombre.removesuffix(".trama")
        if not NOMBRE.match(nombre):
            raise Rechazo(f"«{nombre}» no sirve como nombre de trama: letras, números, - y _ (sin barras ni extensión)")
        return self.carpeta / f"{nombre}.trama"

    def existe(self, nombre: str) -> bool:
        return self.ruta(nombre).is_file()

    def leer(self, nombre: str) -> str:
        ruta = self.ruta(nombre)
        if not ruta.is_file():
            raise Rechazo(f"no hay ninguna trama «{nombre}» en la mesa; `listar` dice cuáles hay")
        return ruta.read_text(encoding="utf-8")

    def evaluar(self, nombre: str) -> Tejido:
        """El tejido de la trama tal como está en la mesa (con sus bibliotecas y adjuntos de acá)."""
        _con_lenguaje()
        self.leer(nombre)
        return evaluar_archivo(self.ruta(nombre))

    def escribir(self, nombre: str, texto: str, autor: str, nota: str) -> tuple[Tejido, Puntada]:
        """Una puntada nueva si la trama evalúa bien; si no, ErroresDeTrama y la
        mesa queda como estaba. El mismo texto otra vez no es una puntada."""
        _con_lenguaje()
        ruta = self.ruta(nombre)
        autor = (autor or "").strip() or "anónimo"
        if not texto.endswith("\n"):
            texto += "\n"
        tejido = evaluar(texto, origen=ruta)            # resuelve usar y adjuntos desde la mesa
        datos = texto.encode("utf-8")
        with self._lock:
            ultima = self._ultima("trama", ruta.stem)
            sha = sha256(datos)
            if ultima and ultima.sha == sha and ruta.is_file():
                return tejido, ultima
            self.guardar_objeto(datos)
            _escribir_atomico(ruta, datos)
            puntada = self._puntada("trama", ruta.stem, sha, autor, nota)
        return tejido, puntada

    def listar(self) -> list[dict]:
        filas = []
        for ruta in sorted(self.carpeta.glob("*.trama")):
            ultima = self._ultima("trama", ruta.stem)
            try:
                estado = evaluar_archivo(ruta).resumen() if lenguaje.HAY else "sin evaluar: falta el lenguaje de las tramas"
            except ErroresDeTrama as e:
                estado = f"{len(e.errores)} error(es): {e.errores[0]}"
            filas.append({"nombre": ruta.stem, "estado": estado, "ultima": str(ultima) if ultima else None})
        return filas

    # ------------------------------------------------------------ adjuntos

    def adjuntos(self) -> list[str]:
        return sorted(p.name for p in self.carpeta.iterdir()
                      if p.is_file() and p.suffix != ".trama" and not p.name.startswith("."))

    def reservados(self) -> list[str]:
        """Los adjuntos que viven solo en el telar (la mesa tiene su sello)."""
        fuera = []
        for nombre in self.adjuntos():
            with (self.carpeta / nombre).open("rb") as f:
                if f.read(len(RESERVADO)) == RESERVADO:
                    fuera.append(nombre)
        return fuera

    def reservar(self, archivo: str, sha: str, autor: str, nota: str = "") -> Puntada:
        if not re.fullmatch(r"[0-9a-f]{64}", sha):
            raise Rechazo(f"«{sha}» no es un sha256")
        return self.adjuntar(archivo, sello_de_reserva(archivo, sha), autor, nota or "reservado: vive en el telar",
                             reemplazar=True)

    def adjuntar(self, archivo: str, datos: bytes, autor: str, nota: str = "", reemplazar: bool = False) -> Puntada:
        if not ARCHIVO.match(archivo) or archivo.endswith(".trama"):
            raise Rechazo(f"«{archivo}» no sirve como adjunto: un nombre con extensión, sin barras (las tramas van con `escribir`)")
        ruta = self.carpeta / archivo
        sha = sha256(datos)
        with self._lock:
            if ruta.is_file() and sha256(ruta.read_bytes()) != sha and not reemplazar:
                raise Rechazo(f"ya hay un «{archivo}» distinto en la mesa; usá otro nombre, o reemplazar=true "
                              "(las tramas selladas con el anterior van a avisar)")
            ultima = self._ultima("adjunto", archivo)
            if ultima and ultima.sha == sha and ruta.is_file():
                return ultima
            self.guardar_objeto(datos)
            _escribir_atomico(ruta, datos)
            return self._puntada("adjunto", archivo, sha, (autor or "").strip() or "anónimo", nota)

    # ------------------------------------------------------------ puntadas

    def historia(self, que: str, nombre: str, cuantas: int = 20) -> list[Puntada]:
        with self._lock:
            filas = self._db.execute(
                "select que, nombre, n, sha, autor, nota, fecha from puntadas where que = ? and nombre = ? "
                "order by n desc limit ?", (que, nombre, cuantas)).fetchall()
        return [Puntada(*f) for f in filas]

    def _ultima(self, que: str, nombre: str) -> Puntada | None:
        fila = self._db.execute(
            "select que, nombre, n, sha, autor, nota, fecha from puntadas where que = ? and nombre = ? "
            "order by n desc limit 1", (que, nombre)).fetchone()
        return Puntada(*fila) if fila else None

    def _puntada(self, que: str, nombre: str, sha: str, autor: str, nota: str) -> Puntada:
        ultima = self._ultima(que, nombre)
        p = Puntada(que, nombre, (ultima.n if ultima else 0) + 1, sha, autor, nota.strip(), time.time())
        self._db.execute("insert into puntadas (que, nombre, n, sha, autor, nota, fecha) values (?, ?, ?, ?, ?, ?, ?)",
                         (p.que, p.nombre, p.n, p.sha, p.autor, p.nota, p.fecha))
        self._db.commit()
        return p

    # ------------------------------------------------------------ el cuaderno

    def anotar(self, trama: str, texto: str, autor: str, para: str | None = None, nueva: bool = False,
               que: str = "trama") -> Nota:
        """Una nota para la próxima mano que abra la trama (o el dibujo, con
        que='dibujo'): un pedido, no un cambio. Con nueva, la trama puede no
        existir todavía: la nota es el pedido de escribirla. para: qué agente
        pidió quien anota, si pidió alguno. Si un dibujo existe lo mira quien llama."""
        nombre = self._nombre(trama, que)
        if que == "trama" and not nueva and not self.existe(nombre):
            raise Rechazo(f"no hay ninguna trama «{nombre}» en la mesa")
        texto = " ".join(texto.split())
        if not texto:
            raise Rechazo("la nota está vacía")
        if len(texto) > 2000:
            raise Rechazo("la nota es muy larga: una idea por nota, hasta 2000 caracteres")
        with self._lock:
            cur = self._db.execute("insert into notas (trama, texto, autor, fecha, para, que) values (?, ?, ?, ?, ?, ?)",
                                   (nombre, texto, (autor or "").strip() or "anónimo", time.time(),
                                    (para or "").strip() or None, que))
            self._db.commit()
            return self._nota(cur.lastrowid)

    def _nombre(self, nombre: str, que: str) -> str:
        if que == "trama":
            return self.ruta(nombre).stem
        if que != "dibujo":
            raise Rechazo(f"una nota es de una «trama» o de un «dibujo», no de «{que}»")
        if not NOMBRE.match(nombre):
            raise Rechazo(f"«{nombre}» no sirve como nombre de dibujo")
        return nombre

    def notas(self, trama: str, abiertas: bool = False, cuantas: int = 50, que: str = "trama") -> list[Nota]:
        nombre = self._nombre(trama, que)
        filtro = " and resuelta is null" if abiertas else ""
        with self._lock:
            filas = self._db.execute(f"select {NOTA} from notas where trama = ? and que = ?{filtro} "
                                     "order by id desc limit ?", (nombre, que, cuantas)).fetchall()
        return [Nota(*f) for f in filas]

    def resolver(self, id: int, autor: str, como: str) -> Nota:
        with self._lock:
            n = self._nota(id)
            if n is None:
                raise Rechazo(f"no hay ninguna nota {id}")
            if n.resuelta:
                raise Rechazo(f"la nota {id} ya la resolvió {n.resuelta_por}: {n.como}")
            self._db.execute("update notas set resuelta = ?, resuelta_por = ?, como = ? where id = ?",
                             (time.time(), (autor or "").strip() or "anónimo", " ".join((como or "").split()), id))
            self._db.commit()
            return self._nota(id)

    def abiertas(self, que: str = "trama") -> list[Nota]:
        """Las notas abiertas de las tramas (o de los dibujos), de la más vieja a la más nueva."""
        with self._lock:
            filas = self._db.execute(f"select {NOTA} from notas where resuelta is null and que = ? order by id",
                                     (que,)).fetchall()
        return [Nota(*f) for f in filas]

    def pedidas(self) -> list[str]:
        """Las tramas que alguien pidió y todavía no tienen texto."""
        return sorted(t for t in self.abiertas_por_trama() if not self.existe(t))

    def nombre_libre(self, texto: str) -> str:
        """Un nombre para una trama pedida sin nombre: sus primeras palabras."""
        palabras = re.findall(r"\w+", texto.lower())
        base = "-".join(palabras[:4])[:40].strip("-_") or "pedida"
        nombre, n = base, 2
        while self.existe(nombre) or nombre in self.abiertas_por_trama():
            nombre, n = f"{base}-{n}", n + 1
        return nombre

    def abiertas_por_trama(self) -> dict[str, int]:
        with self._lock:
            return dict(self._db.execute("select trama, count(*) from notas where resuelta is null and que = 'trama' "
                                         "group by trama"))

    def _nota(self, id: int) -> Nota | None:
        fila = self._db.execute(f"select {NOTA} from notas where id = ?", (id,)).fetchone()
        return Nota(*fila) if fila else None

    # ------------------------------------------------------------ lo que se teje

    def instantanea_de_texto(self, nombre: str, texto: str) -> dict[str, str]:
        """Como `instantanea`, pero de un texto que no está en la mesa (un boceto):
        se evalúa como si fuera la trama `nombre`, sin tocarla."""
        _con_lenguaje()
        ruta = self.ruta(nombre)
        if not texto.endswith("\n"):
            texto += "\n"
        tejido = evaluar(texto, origen=ruta)
        archivos = {ruta.name: self.guardar_objeto(texto.encode("utf-8"))}
        for p in [*tejido.bibliotecas, *(a.ruta for a in tejido.adjuntos.values())]:
            p = Path(p).resolve()
            if p.parent != self.carpeta.resolve():
                raise Rechazo(f"la trama nombra {p}, que no está en la mesa; subilo como adjunto")
            archivos[p.name] = self.guardar_objeto(p.read_bytes())
        return archivos

    def instantanea(self, nombre: str) -> dict[str, str]:
        """Los archivos de los que depende la trama, por nombre en la mesa y sha:
        lo que un trabajo necesita para tejerse igual más tarde."""
        tejido = self.evaluar(nombre)
        archivos: dict[str, str] = {}
        for p in tejido.fuentes():
            p = Path(p).resolve()
            if p.parent != self.carpeta.resolve():
                raise Rechazo(f"la trama nombra {p}, que no está en la mesa; subilo como adjunto")
            datos = p.read_bytes()
            archivos[p.name] = self.guardar_objeto(datos)
        return archivos
