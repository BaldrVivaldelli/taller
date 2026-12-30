"""La cola: los trabajos que esperan al telar.

Hay una sola GPU, así que un obrero toma de a un trabajo, el más viejo. Un
trabajo nombra la trama y la instantánea exacta de sus archivos (nombre →
sha256), así se teje lo que se pidió aunque la mesa cambie mientras espera.
Si un obrero toma un trabajo y no vuelve (se apagó su máquina), al rato el
trabajo vuelve a la cola. Hasta tres veces: uno que hace caer al telar siempre
es también el más viejo, y sin ese tope lo volvería a tomar una y otra vez y
los demás no saldrían nunca. (Todos los órdenes posibles, revisados con Blood:
`cola_tests.blood`, en github.com/BaldrVivaldelli/modelos-blood.)
"""
from __future__ import annotations

import json
import secrets
import sqlite3
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path

MODOS = ("vista", "master", "boceto")
# Lo que un tejido entrega: el video y su miniatura, la hoja de contacto y cuatro
# cuadros grandes (t = 0, ¼, ½, ¾) para quien juzga. Un boceto no tiene video.
CUADROS = tuple(f"cuadro-{i}.png" for i in range(4))
ARCHIVOS_DE_TEJIDO = ("tejido.mp4", "tejido.png", "hoja.png", *CUADROS)
OBLIGATORIOS = {"vista": ("tejido.mp4", "tejido.png", "hoja.png"), "master": ("tejido.mp4", "tejido.png", "hoja.png"),
                "boceto": ("tejido.png", "hoja.png")}

ESQUEMA = """
create table if not exists trabajos (
  id text primary key,
  trama text not null,
  modo text not null,
  archivos text not null,     -- json: nombre en la mesa -> sha256
  autor text not null,
  estado text not null,       -- en cola, tejiendo, listo, falló
  creado real not null,
  tomado real,
  terminado real,
  obrero text,
  error text,
  revision text,              -- json que arma el telar
  intentos integer not null default 0   -- cuántas veces lo tomó un obrero
);
create index if not exists trabajos_estado on trabajos (estado, creado);
"""


@dataclass
class Trabajo:
    id: str
    trama: str
    modo: str
    archivos: dict[str, str]
    autor: str
    estado: str
    creado: float
    tomado: float | None = None
    terminado: float | None = None
    obrero: str | None = None
    error: str | None = None
    revision: dict | None = None
    intentos: int = 0

    def para_el_obrero(self) -> dict:
        return {"id": self.id, "trama": self.trama, "modo": self.modo, "archivos": self.archivos}

    def publico(self) -> dict:
        return asdict(self)


def _trabajo(fila) -> Trabajo:
    t = Trabajo(*fila)
    t.archivos = json.loads(t.archivos)
    t.revision = json.loads(t.revision) if t.revision else None
    return t


COLUMNAS = "id, trama, modo, archivos, autor, estado, creado, tomado, terminado, obrero, error, revision, intentos"


class Cola:
    def __init__(self, raiz: Path, abandono_s: float = 20 * 60, tope: int = 3):
        self.raiz = Path(raiz)
        self.tejidos = self.raiz / "tejidos"
        self.tejidos.mkdir(parents=True, exist_ok=True)
        self.abandono_s = abandono_s             # un master tarda ~1 min; 20 es que el obrero se fue
        self.tope = tope                         # cuántas veces se toma un trabajo que no vuelve
        self._db = sqlite3.connect(self.raiz / "taller.db", check_same_thread=False)
        self._db.executescript(ESQUEMA)
        if "intentos" not in {c[1] for c in self._db.execute("pragma table_info(trabajos)")}:
            self._db.execute("alter table trabajos add column intentos integer not null default 0")   # colas de antes del tope
        self._db.commit()
        self._lock = threading.Lock()

    def encolar(self, trama: str, modo: str, archivos: dict[str, str], autor: str) -> Trabajo:
        if modo not in MODOS:
            raise ValueError(f"el modo es {', '.join(MODOS)}, no «{modo}»")
        t = Trabajo(id=time.strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(3), trama=trama, modo=modo,
                    archivos=archivos, autor=(autor or "").strip() or "anónimo", estado="en cola", creado=time.time())
        with self._lock:
            self._db.execute(f"insert into trabajos ({COLUMNAS}) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                             (t.id, t.trama, t.modo, json.dumps(t.archivos), t.autor, t.estado, t.creado,
                              None, None, None, None, None, 0))
            self._db.commit()
        return t

    def tomar(self, obrero: str) -> Trabajo | None:
        """El trabajo más viejo en cola, ya marcado como tejiendo; o nada.

        Un obrero teje de a uno: si pide trabajo, no está tejiendo nada, y lo
        que figure a su nombre es de una vida anterior (se reinició, o una
        respuesta se perdió con la conexión) y vuelve a la cola ya, sin esperar
        el abandono. Lo de obreros que no vuelven, vuelve a los abandono_s. Lo
        que ya se tomó `tope` veces no vuelve más: queda fallado."""
        ahora = time.time()
        no_volvio = "estado = 'tejiendo' and (tomado < ? or obrero = ?)"
        with self._lock:
            self._db.execute(f"update trabajos set estado = 'falló', terminado = ?, error = ? where {no_volvio} and intentos >= ?",
                             (ahora, f"el telar lo empezó {self.tope} veces y ninguna lo terminó: puede que este tejido "
                                     "lo haga caer. Los demás siguen; para probar de nuevo, pedilo otra vez",
                              ahora - self.abandono_s, obrero, self.tope))
            self._db.execute(f"update trabajos set estado = 'en cola', tomado = null, obrero = null where {no_volvio}",
                             (ahora - self.abandono_s, obrero))
            fila = self._db.execute(f"select {COLUMNAS} from trabajos where estado = 'en cola' "
                                    "order by creado limit 1").fetchone()
            if fila is None:
                self._db.commit()
                return None
            self._db.execute("update trabajos set estado = 'tejiendo', tomado = ?, obrero = ?, intentos = intentos + 1 "
                             "where id = ?", (ahora, obrero, fila[0]))
            self._db.commit()
        t = _trabajo(fila)
        t.estado, t.tomado, t.obrero, t.intentos = "tejiendo", ahora, obrero, t.intentos + 1
        return t

    def terminar(self, id: str, revision: dict | None = None, error: str | None = None) -> Trabajo:
        t = self.trabajo(id)
        if t.estado != "tejiendo":
            raise ValueError(f"el trabajo {id} está «{t.estado}», no tejiendo")
        if error is None:
            faltan = [a for a in OBLIGATORIOS[t.modo] if not (self.carpeta(id) / a).is_file()]
            if faltan:
                raise ValueError(f"al trabajo {id} le faltan {', '.join(faltan)}: subilos antes de terminarlo")
        estado = "falló" if error is not None else "listo"
        with self._lock:
            self._db.execute("update trabajos set estado = ?, terminado = ?, error = ?, revision = ? where id = ?",
                             (estado, time.time(), error, json.dumps(revision) if revision else None, id))
            self._db.commit()
        return self.trabajo(id)

    def trabajo(self, id: str) -> Trabajo:
        with self._lock:
            fila = self._db.execute(f"select {COLUMNAS} from trabajos where id = ?", (id,)).fetchone()
        if fila is None:
            raise KeyError(f"no hay ningún trabajo {id}")
        return _trabajo(fila)

    def delante(self, id: str) -> int:
        """Cuántos trabajos hay antes que este (los que se tejen ahora cuentan)."""
        t = self.trabajo(id)
        with self._lock:
            return self._db.execute("select count(*) from trabajos where (estado = 'en cola' and creado < ?) "
                                    "or estado = 'tejiendo'", (t.creado,)).fetchone()[0] - (t.estado == "tejiendo")

    def ultimo(self, trama: str, modo: str) -> Trabajo | None:
        with self._lock:
            fila = self._db.execute(f"select {COLUMNAS} from trabajos where trama = ? and modo = ? and estado = 'listo' "
                                    "order by terminado desc limit 1", (trama, modo)).fetchone()
        return _trabajo(fila) if fila else None

    def activos(self) -> list[Trabajo]:
        """Lo que está en el telar o esperándolo, en orden."""
        with self._lock:
            filas = self._db.execute(f"select {COLUMNAS} from trabajos where estado in ('tejiendo', 'en cola') "
                                     "order by estado = 'en cola', creado").fetchall()
        return [_trabajo(f) for f in filas]

    def recientes(self, cuantos: int = 12, modo: str | None = "vista") -> list[Trabajo]:
        """Las últimas piezas terminadas: la última de cada trama, la más nueva primero."""
        with self._lock:
            filas = self._db.execute(
                f"select {COLUMNAS} from trabajos where estado = 'listo' and (? is null or modo = ?) "
                "and terminado = (select max(terminado) from trabajos t2 where t2.trama = trabajos.trama "
                "and t2.estado = 'listo' and (? is null or t2.modo = ?)) order by terminado desc limit ?",
                (modo, modo, modo, modo, cuantos)).fetchall()
        return [_trabajo(f) for f in filas]

    def de_trama(self, trama: str) -> list[Trabajo]:
        with self._lock:
            filas = self._db.execute(f"select {COLUMNAS} from trabajos where trama = ? order by creado desc",
                                     (trama,)).fetchall()
        return [_trabajo(f) for f in filas]

    def terminados_desde(self, desde: float) -> list[Trabajo]:
        with self._lock:
            filas = self._db.execute(f"select {COLUMNAS} from trabajos where terminado > ? order by terminado",
                                     (desde,)).fetchall()
        return [_trabajo(f) for f in filas]

    def carpeta(self, id: str) -> Path:
        if not id.replace("-", "").isalnum():
            raise KeyError(f"«{id}» no es un trabajo")
        return self.tejidos / id
