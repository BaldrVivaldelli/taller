"""La charla: lo que la aguja propone y lo que la persona contesta.

El cuaderno era de una sola voz: la persona anota, un agente escribe. Pero una
trama nueva no se adivina: primero hay que entender qué se pidió, después
elegir un camino, y a veces preguntar. Cada una de esas cosas es una
propuesta que espera respuesta:

- un **encargo**: lo que el agente entendió del pedido, con la lista de lo
  que se tiene que ver. La persona lo aprueba o lo corrige. Todo lo que viene
  después se juzga contra el encargo aprobado;
- unos **bocetos**: tres caminos distintos para el mismo encargo. La persona
  elige uno (o ninguno, y dice por qué);
- una **pregunta**: lo que el agente no puede decidir solo.

Mientras una propuesta espera, la aguja no toca esa trama. Las notas siguen
abiertas hasta que la trama queda hecha: la charla es el camino, no el final.

En qué anda una trama (su fase) sale de la charla:

- entender: hay notas que el encargo aprobado todavía no tuvo en cuenta (o no
  hay encargo);
- bocetos: el último encargo que cambió algo todavía no tiene bocetos (o
  la persona no quiso ninguno de los que hubo);
- escribir: lo demás; si hay un boceto elegido, se parte de él.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from .ajustes import PERSONA

TIPOS = ("encargo", "bocetos", "pregunta")
RESPUESTAS = {"encargo": ("aprobada", "corregida"), "bocetos": ("elegida", "corregida"),
              "pregunta": ("respondida",)}

ESQUEMA = """
create table if not exists propuestas (
  id integer primary key,
  trama text not null,
  mano text,                  -- la mano que la propuso
  tipo text not null,         -- encargo, bocetos, pregunta
  texto text not null,        -- el encargo o la pregunta (markdown), o los bocetos (json)
  notas text not null,        -- json: las notas que tuvo en cuenta
  cambia integer not null default 1,   -- un encargo que cambia lo acordado; si no, el vigente sigue
  estado text not null,       -- esperando, aprobada, corregida, elegida, respondida
  respuesta text,             -- lo que contestó la persona (la corrección, la letra elegida, la respuesta)
  fecha real not null,
  respondida real
);
create index if not exists propuestas_trama on propuestas (trama, id);
"""

COLUMNAS = "id, trama, mano, tipo, texto, notas, cambia, estado, respuesta, fecha, respondida"


@dataclass
class Propuesta:
    id: int
    trama: str
    mano: str | None
    tipo: str
    texto: str
    notas: list[int]
    cambia: bool
    estado: str
    respuesta: str | None
    fecha: float
    respondida: float | None = None

    @property
    def bocetos(self) -> list[dict]:
        """Los bocetos de una propuesta de bocetos: letra, título, idea, texto y trabajo."""
        return json.loads(self.texto) if self.tipo == "bocetos" else []

    def elegido(self) -> dict | None:
        if self.tipo != "bocetos" or self.estado != "elegida":
            return None
        return next((b for b in self.bocetos if b.get("letra") == self.respuesta), None)

    def publica(self) -> dict:
        d = asdict(self)
        if self.tipo == "bocetos":
            d["bocetos"] = self.bocetos
        return d


def _propuesta(fila) -> Propuesta:
    p = Propuesta(*fila)
    p.notas = json.loads(p.notas)
    p.cambia = bool(p.cambia)
    return p


class Propuestas:
    def __init__(self, raiz: Path):
        self._db = sqlite3.connect(Path(raiz) / "taller.db", check_same_thread=False)
        self._db.executescript(ESQUEMA)
        self._lock = threading.Lock()

    def proponer(self, trama: str, mano: str | None, tipo: str, texto: str, notas: list[int],
                 cambia: bool = True, estado: str = "esperando", respuesta: str | None = None) -> Propuesta:
        if tipo not in TIPOS:
            raise ValueError(f"una propuesta es {', '.join(TIPOS)}, no «{tipo}»")
        if not texto.strip():
            raise ValueError("la propuesta está vacía")
        if tipo == "bocetos":
            bocetos = json.loads(texto)
            if not isinstance(bocetos, list) or not bocetos or not all(isinstance(b, dict) and b.get("letra") for b in bocetos):
                raise ValueError("los bocetos van como una lista de {letra, titulo, idea, texto, trabajo}")
        ahora = time.time()
        with self._lock:
            if estado == "esperando" and self._esperando(trama):
                raise ValueError(f"«{trama}» ya tiene una propuesta esperando a {PERSONA}")
            cur = self._db.execute(
                f"insert into propuestas ({COLUMNAS}) values (null, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (trama, mano, tipo, texto.strip(), json.dumps(sorted(set(notas))), int(cambia), estado, respuesta,
                 ahora, None if estado == "esperando" else ahora))
            self._db.commit()
            return self._una(cur.lastrowid)

    def contestar(self, id: int, estado: str, respuesta: str = "") -> Propuesta:
        with self._lock:
            p = self._una(id)
            if p is None:
                raise KeyError(f"no hay ninguna propuesta {id}")
            if p.estado != "esperando":
                raise ValueError(f"la propuesta {id} ya está {p.estado}")
            if estado not in RESPUESTAS[p.tipo]:
                raise ValueError(f"a un/a {p.tipo} se le contesta {' o '.join(RESPUESTAS[p.tipo])}")
            if p.tipo == "bocetos" and estado == "elegida" and respuesta not in {b["letra"] for b in p.bocetos}:
                raise ValueError(f"no hay ningún boceto «{respuesta}»")
            self._db.execute("update propuestas set estado = ?, respuesta = ?, respondida = ? where id = ?",
                             (estado, (respuesta or "").strip() or None, time.time(), id))
            self._db.commit()
            return self._una(id)

    def propuesta(self, id: int) -> Propuesta:
        with self._lock:
            p = self._una(id)
        if p is None:
            raise KeyError(f"no hay ninguna propuesta {id}")
        return p

    def de_trama(self, trama: str, cuantas: int = 100) -> list[Propuesta]:
        """La charla de una trama, de la más nueva a la más vieja."""
        with self._lock:
            filas = self._db.execute(f"select {COLUMNAS} from propuestas where trama = ? order by id desc limit ?",
                                     (trama, cuantas)).fetchall()
        return [_propuesta(f) for f in filas]

    def esperando(self, trama: str) -> Propuesta | None:
        with self._lock:
            return self._esperando(trama)

    def esperando_todas(self) -> list[Propuesta]:
        with self._lock:
            filas = self._db.execute(f"select {COLUMNAS} from propuestas where estado = 'esperando' order by id").fetchall()
        return [_propuesta(f) for f in filas]

    def cambiadas_desde(self, desde: float) -> list[Propuesta]:
        with self._lock:
            filas = self._db.execute(f"select {COLUMNAS} from propuestas where max(fecha, coalesce(respondida, 0)) > ? "
                                     "order by id", (desde,)).fetchall()
        return [_propuesta(f) for f in filas]

    def fase(self, trama: str, abiertas: list[int]) -> dict:
        """En qué anda la trama según su charla (ver el docstring del módulo)."""
        charla = self.de_trama(trama)
        encargo = next((p for p in charla if p.tipo == "encargo" and p.estado == "aprobada"), None)
        base = next((p for p in charla if p.tipo == "encargo" and p.estado == "aprobada" and p.cambia), None)
        bocetos = next((p for p in charla if p.tipo == "bocetos" and base is not None and p.id > base.id), None)
        if encargo is None or set(abiertas) - set(encargo.notas):
            fase = "entender"
        elif base is not None and (bocetos is None or bocetos.estado == "corregida"):
            fase = "bocetos"
        else:
            fase = "escribir"
        elegido = bocetos.elegido() if bocetos else None
        return {"fase": fase,
                "encargo": encargo.texto if encargo else None,
                "encargo_id": encargo.id if encargo else None,
                "elegido": elegido,
                "elegido_cuando": bocetos.respondida if elegido else None}

    def _esperando(self, trama: str) -> Propuesta | None:
        fila = self._db.execute(f"select {COLUMNAS} from propuestas where trama = ? and estado = 'esperando' "
                                "order by id desc limit 1", (trama,)).fetchone()
        return _propuesta(fila) if fila else None

    def _una(self, id: int) -> Propuesta | None:
        fila = self._db.execute(f"select {COLUMNAS} from propuestas where id = ?", (id,)).fetchone()
        return _propuesta(fila) if fila else None
