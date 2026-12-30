"""El bolsillo: el taller en la laptop, para cuando no se llega a casa.

Donde la red de casa no llega (de viaje, en otra red), los dibujos se siguen
haciendo en un taller que corre en la laptop (`taller bolsillo`, en http://localhost:8095),
con su propia mesa en `~/.local/share/taller/bolsillo`: los mismos editores
(se sirven desde el taller, sin pedir nada afuera), el mismo trazo y el mismo
MCP. Un hilo prueba cada pocos minutos si llega al taller de casa; cuando
llega, sincroniza los dibujos:

1. Cada cara que cambió en el bolsillo desde la última vuelta sube a casa con
   la versión de la que partió (`base`). Si allá también cambió, el taller de
   casa junta las dos manos (el croquis por elemento, el plano celda por
   celda), lo mismo que con dos pestañas abiertas a la vez.
2. Después, lo de casa baja al bolsillo tal cual (las dos caras, que allá ya
   están parejas), y esa versión queda como la base de la próxima vuelta. Si
   en el medio alguien dibujó en el bolsillo, esa cara espera a la próxima.

Las tramas no viajan: se tejen con el telar de casa. La pizarra de Confluence
la pone al día el taller de casa, después de la vuelta.

Sin un taller de casa (nadie dijo dónde está: ni `--casa`, ni TALLER_URL, ni
~/.config/taller/url) no hay bolsillo: el taller de la laptop es el taller.
"""
from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from urllib.parse import quote

from .dibujo import CARAS
from .dibujos import EXTENSION
from .mesa import sha256

ESQUEMA = """
create table if not exists bolsillo (
  nombre text not null,
  cara text not null,
  base text not null,          -- sha de la cara que quedó igual en casa y en el bolsillo
  primary key (nombre, cara)
);
"""
NOTA = "desde la laptop (el bolsillo)"


class SinCasa(Exception):
    """No se llega al taller de casa, o respondió algo raro."""


@dataclass
class Vuelta:
    fecha: float
    subidos: list[str] = field(default_factory=list)
    juntados: list[str] = field(default_factory=list)
    bajados: list[str] = field(default_factory=list)
    esperan: list[str] = field(default_factory=list)      # caras que cambiaron acá durante la vuelta
    error: str | None = None

    def contar(self) -> str:
        if self.error:
            return self.error
        partes = [f"{len(x)} {que}" for x, que in ((self.subidos, "subidas"), (self.juntados, "juntadas con lo de casa"),
                                                    (self.bajados, "bajadas")) if x]
        return ", ".join(partes) or "todo igual"


class Bolsillo:
    CADA_S = 180              # cada cuánto se prueba si se llega a casa

    def __init__(self, dibujos, casa: str, token: str):
        self.dibujos = dibujos
        self.casa = casa.rstrip("/")
        self.token = token
        with dibujos.mesa._lock:
            dibujos.mesa._db.executescript(ESQUEMA)
        self.ultima: Vuelta | None = None          # la última vuelta que llegó a casa
        self.ultimo_intento: float | None = None
        self.no_llega: str | None = None
        self._despertar = threading.Event()
        self._hilo: threading.Thread | None = None
        self._vuelta = threading.Lock()

    # ------------------------------------------------------------ hablar con casa

    def _pedir(self, metodo: str, ruta: str, cuerpo: dict | None = None, espera: float = 30) -> tuple[int, dict, bytes]:
        datos = json.dumps(cuerpo).encode() if cuerpo is not None else None
        req = urllib.request.Request(self.casa + ruta, data=datos, method=metodo, headers={
            "Authorization": f"Bearer {self.token}", "User-Agent": "taller-bolsillo",
            **({"Content-Type": "application/json"} if datos else {})})
        try:
            with urllib.request.urlopen(req, timeout=espera) as r:
                return r.status, {k.lower(): v for k, v in r.headers.items()}, r.read()
        except urllib.error.HTTPError as e:
            return e.code, {k.lower(): v for k, v in e.headers.items()}, e.read()
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise SinCasa(f"no llego a casa ({getattr(e, 'reason', e)})") from e

    def llega(self) -> bool:
        try:
            return self._pedir("GET", "/salud", espera=5)[0] == 200
        except SinCasa:
            return False

    def en_casa(self) -> dict[str, dict[str, str]]:
        st, _, crudo = self._pedir("GET", "/dibujos/lista")
        if st == 404:
            raise SinCasa("el taller de casa no sabe sincronizar todavía: desplegalo (make desplegar)")
        if st != 200:
            raise SinCasa(f"el taller de casa respondió {st} a la lista de dibujos")
        return json.loads(crudo)

    def bajar(self, nombre: str, cara: str) -> tuple[bytes, str] | None:
        st, cabeza, crudo = self._pedir("GET", f"/d/{quote(nombre)}/{quote(nombre + EXTENSION[cara])}")
        if st == 404:
            return None
        if st != 200:
            raise SinCasa(f"el taller de casa respondió {st} al bajar «{nombre}» ({cara})")
        return crudo, cabeza.get("x-taller-sha") or sha256(crudo)

    def subir(self, nombre: str, cara: str, datos: bytes, base: str | None) -> dict:
        st, _, crudo = self._pedir("POST", f"/d/{quote(nombre)}/{cara}",
                                   {"datos": datos.decode("utf-8"), "base": base, "origen": "bolsillo", "nota": NOTA},
                                   espera=60)
        if st != 200:
            raise SinCasa(f"el taller de casa no guardó «{nombre}» ({cara}): {st} {crudo[:200].decode('utf-8', 'replace')}")
        return json.loads(crudo)

    # ------------------------------------------------------------ las bases

    def base(self, nombre: str, cara: str) -> str | None:
        with self.dibujos.mesa._lock:
            f = self.dibujos.mesa._db.execute("select base from bolsillo where nombre = ? and cara = ?",
                                              (nombre, cara)).fetchone()
        return f[0] if f else None

    def _poner_base(self, nombre: str, cara: str, sha: str) -> None:
        self.dibujos.mesa._db.execute("insert or replace into bolsillo (nombre, cara, base) values (?, ?, ?)",
                                      (nombre, cara, sha))
        self.dibujos.mesa._db.commit()

    def sin_subir(self) -> list[str]:
        """Los dibujos que cambiaron en el bolsillo desde la última vuelta."""
        fuera = []
        for nombre in self.dibujos.nombres():
            for cara in CARAS:
                datos = self.dibujos.leer_bytes(nombre, cara)
                if datos is not None and sha256(datos) != self.base(nombre, cara):
                    fuera.append(nombre)
                    break
        return fuera

    # ------------------------------------------------------------ la vuelta

    def sincronizar(self) -> Vuelta:
        with self._vuelta:
            self.ultimo_intento = time.time()
            v = Vuelta(time.time())
            casa = self.en_casa()
            for nombre in sorted(set(self.dibujos.nombres()) | set(casa)):
                self._uno(nombre, casa.get(nombre, {}), v)
            self.ultima, self.no_llega = v, None
            return v

    def _uno(self, nombre: str, remotas: dict[str, str], v: Vuelta) -> None:
        locales = {c: self.dibujos.leer_bytes(nombre, c) for c in CARAS}
        shas = {c: sha256(d) for c, d in locales.items() if d is not None}
        bases = {c: self.base(nombre, c) for c in CARAS}
        if all(shas.get(c) == bases[c] == remotas.get(c) for c in CARAS if c in shas or c in remotas):
            return                                                # igual en los dos lados
        # 1. lo que cambió acá sube, con la versión de la que partió
        subido: dict[str, str] = {}
        for cara in CARAS:
            if cara not in shas or shas[cara] == bases[cara]:
                continue
            ahora = self.bajar(nombre, cara)
            if ahora and ahora[1] == shas[cara]:                  # allá ya está igual
                continue
            base = bases[cara] or ("-" if ahora else None)          # sin base y con algo allá: que se junten
            r = self.subir(nombre, cara, locales[cara], base)
            subido[cara] = shas[cara]
            (v.juntados if r.get("fusionado") else v.subidos).append(f"{nombre} ({cara})")
        # 2. lo de casa baja tal cual, y queda de base
        bajadas = 0
        for cara in CARAS:
            ahora = self.bajar(nombre, cara)
            if ahora is None:
                continue
            datos, sha = ahora
            with self.dibujos.mesa._lock:
                actual = self.dibujos.leer_bytes(nombre, cara)
                sha_actual = sha256(actual) if actual is not None else None
                if sha_actual == sha:
                    self._poner_base(nombre, cara, sha)
                    continue
                if sha_actual is not None and sha_actual != subido.get(cara, bases[cara]):
                    v.esperan.append(f"{nombre} ({cara})")         # alguien dibuja acá ahora: la próxima vuelta
                    continue
                self.dibujos._guardar(nombre, cara, datos, "casa", "desde el taller de casa")
                self.dibujos.origenes[(nombre, cara)] = None
                self._poner_base(nombre, cara, sha)
                bajadas += 1
                if cara not in subido:
                    v.bajados.append(f"{nombre} ({cara})")
        if bajadas:                       # las dos caras vinieron parejas de casa: no hace falta juntarlas acá
            with self.dibujos.mesa._lock:
                self.dibujos.mesa._db.execute("insert or replace into espejados (nombre, fecha) values (?, ?)",
                                              (nombre, time.time()))
                self.dibujos.mesa._db.commit()

    # ------------------------------------------------------------ el hilo

    def arrancar(self) -> None:
        if self._hilo is None:
            self._hilo = threading.Thread(target=self._andar, name="taller-bolsillo", daemon=True)
            self._hilo.start()

    def despertar(self) -> None:
        self._despertar.set()

    def _andar(self) -> None:
        while True:
            try:
                if self.llega():
                    self.sincronizar()
                else:
                    self.ultimo_intento = time.time()
                    self.no_llega = "no llego a casa: sigo probando"
            except SinCasa as e:
                self.no_llega = str(e)
            except Exception as e:  # noqa: BLE001  (que un dibujo raro no frene la vuelta de los demás)
                self.no_llega = f"{type(e).__name__}: {e}"
            self._despertar.wait(self.CADA_S)
            self._despertar.clear()
