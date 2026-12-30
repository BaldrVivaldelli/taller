"""Las manos: lo que la aguja está cosiendo, o cosió.

La aguja (`taller aguja`, en la laptop, con Baldr detrás) viene a buscar
trabajo como el obrero viene a tejer. Su trabajo es el cuaderno: una trama con
notas abiertas, o una trama pedida que todavía no tiene texto. Tomarla abre una
mano: qué trama, qué notas atiende, qué agente escribe y en qué paso anda, para
que la página lo muestre.

Una mano termina lista (las notas quedan resueltas), trabada (las notas siguen
abiertas) o en espera: dejó una propuesta (un encargo, unos
bocetos, una pregunta; ver `propuestas`) y la trama sigue cuando la contesten. Una trama trabada no se vuelve a tomar hasta que tenga una nota
abierta que esa mano no intentó: si no, la aguja reintentaría lo mismo para
siempre. Una mano que nadie
toca hace rato, o que figura a nombre de una aguja que volvió a pedir trabajo
(se reinició), se suelta y la trama vuelve a estar disponible.
"""
from __future__ import annotations

import json
import secrets
import sqlite3
import threading
import time
from dataclasses import asdict, dataclass
from pathlib import Path

AGENTES = {"claude": "Claude", "codex": "Codex", "kiro-cli": "Kiro"}

ESQUEMA = """
create table if not exists manos (
  id text primary key,
  trama text not null,
  notas text not null,        -- json: los ids de las notas que atiende
  quien text not null,        -- el agente que escribe: claude, codex, kiro-cli
  aguja text not null,        -- qué aguja la tomó
  estado text not null,       -- cosiendo, lista, trabada, espera, soltada
  paso text,                  -- en qué anda, en una línea, para la página
  tomada real not null,
  cambiada real not null,
  terminada real,
  resumen text,
  error text
);
create index if not exists manos_trama on manos (trama, tomada);
create index if not exists manos_estado on manos (estado);
"""

COLUMNAS = "id, trama, notas, quien, aguja, estado, paso, tomada, cambiada, terminada, resumen, error"


def nombre_del_agente(quien: str) -> str:
    return AGENTES.get(quien, quien)


@dataclass
class Mano:
    id: str
    trama: str
    notas: list[int]
    quien: str
    aguja: str
    estado: str
    paso: str | None
    tomada: float
    cambiada: float
    terminada: float | None = None
    resumen: str | None = None
    error: str | None = None

    def publica(self) -> dict:
        return asdict(self)


def _mano(fila) -> Mano:
    m = Mano(*fila)
    m.notas = json.loads(m.notas)
    return m


class Manos:
    def __init__(self, raiz: Path, abandono_s: float = 60 * 60):
        self.abandono_s = abandono_s        # una ronda de un agente tarda minutos; una hora sin noticias es que se fue
        self._db = sqlite3.connect(Path(raiz) / "taller.db", check_same_thread=False)
        self._db.executescript(ESQUEMA)
        self._lock = threading.Lock()

    def soltar_viejas(self, aguja: str) -> None:
        """Lo que figura cosiendo a nombre de esta aguja es de una vida anterior
        (pide trabajo, así que no está cosiendo nada); lo que nadie toca hace
        abandono_s, de una aguja que no volvió."""
        ahora = time.time()
        with self._lock:
            self._db.execute("update manos set estado = 'soltada', cambiada = ?, terminada = ?, "
                             "error = 'la aguja la dejó a medias' "
                             "where estado = 'cosiendo' and (aguja = ? or cambiada < ?)",
                             (ahora, ahora, aguja, ahora - self.abandono_s))
            self._db.commit()

    def abrir(self, trama: str, notas: list[int], quien: str, aguja: str) -> Mano:
        ahora = time.time()
        m = Mano(id=time.strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(3), trama=trama, notas=notas, quien=quien,
                 aguja=aguja, estado="cosiendo", paso="tomada", tomada=ahora, cambiada=ahora)
        with self._lock:
            self._db.execute(f"insert into manos ({COLUMNAS}) values (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                             (m.id, m.trama, json.dumps(m.notas), m.quien, m.aguja, m.estado, m.paso, m.tomada,
                              m.cambiada, None, None, None))
            self._db.commit()
        return m

    def ocupadas(self) -> set[str]:
        with self._lock:
            return {f[0] for f in self._db.execute("select trama from manos where estado = 'cosiendo'")}

    def trabadas(self) -> dict[str, set[int]]:
        """Cada trama cuya última mano terminó trabada, con las notas que intentó."""
        with self._lock:
            filas = self._db.execute(
                "select trama, estado, notas from manos m where tomada = "
                "(select max(tomada) from manos m2 where m2.trama = m.trama and m2.estado != 'soltada')").fetchall()
        return {t: set(json.loads(notas)) for t, estado, notas in filas if estado == "trabada"}

    def paso(self, id: str, texto: str) -> Mano:
        with self._lock:
            cur = self._db.execute("update manos set paso = ?, cambiada = ? where id = ? and estado = 'cosiendo'",
                                   (" ".join(texto.split())[:300], time.time(), id))
            self._db.commit()
        if not cur.rowcount:
            raise ValueError(f"la mano {id} está «{self.mano(id).estado}», no cosiendo")   # KeyError si no existe
        return self.mano(id)

    def terminar(self, id: str, estado: str, resumen: str = "", error: str = "") -> Mano:
        if estado not in ("lista", "trabada", "espera"):
            raise ValueError("una mano termina «lista», «trabada» o «espera»")
        ahora = time.time()
        with self._lock:
            cur = self._db.execute("update manos set estado = ?, paso = null, cambiada = ?, terminada = ?, resumen = ?, "
                                   "error = ? where id = ? and estado = 'cosiendo'",
                                   (estado, ahora, ahora, resumen.strip()[:2000] or None, error.strip()[:4000] or None, id))
            self._db.commit()
        if not cur.rowcount:
            raise ValueError(f"la mano {id} está «{self.mano(id).estado}», no cosiendo")   # KeyError si no existe
        return self.mano(id)

    def mano(self, id: str) -> Mano:
        with self._lock:
            fila = self._db.execute(f"select {COLUMNAS} from manos where id = ?", (id,)).fetchone()
        if fila is None:
            raise KeyError(f"no hay ninguna mano {id}")
        return _mano(fila)

    def activas(self) -> list[Mano]:
        with self._lock:
            filas = self._db.execute(f"select {COLUMNAS} from manos where estado = 'cosiendo' order by tomada").fetchall()
        return [_mano(f) for f in filas]

    def ultima(self, trama: str) -> Mano | None:
        with self._lock:
            fila = self._db.execute(f"select {COLUMNAS} from manos where trama = ? and estado != 'soltada' "
                                    "order by tomada desc limit 1", (trama,)).fetchone()
        return _mano(fila) if fila else None

    def cambiadas_desde(self, desde: float) -> list[Mano]:
        with self._lock:
            filas = self._db.execute(f"select {COLUMNAS} from manos where cambiada > ? order by cambiada",
                                     (desde,)).fetchall()
        return [_mano(f) for f in filas]
