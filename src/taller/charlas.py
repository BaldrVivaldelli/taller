"""La charla de un dibujo: hablarle a Baldr desde la página.

Quien usa el taller escribe en el panel de un dibujo. El mensaje es un **turno** que queda
esperando hasta que la aguja (en la laptop, con Baldr detrás) lo toma y se lo
pasa a un agente (Kiro). El agente piensa solo con archivos: el dibujo escrito
como trazo, lo hablado y la guía del trazo. Deja su respuesta y, si hace
falta, un trazo para dibujar, una pregunta con opciones o acciones de afuera
que propone. La aguja sube todo acá: el taller aplica el trazo (es una puntada
más, que se deshace desde la historia) y la página lo muestra en vivo.

Nada de afuera lo hace el agente: las acciones (Jira, accesos de Confluence,
Drive) las propone, el taller las revisa (`acciones.py`) y las muestra como un
pedido de permiso; solo hace las que la persona marca y permite, con sus propias
llaves, y anota cómo deshacerlas. El agente nunca tiene en la mano
herramientas que escriban afuera.

Además de la charla de cada dibujo está la charla general (la de la mesa de
dibujo, `dibujo` vacío): ahí el agente ve todos los dibujos y puede dibujar en
uno nuevo o en uno que existe. Un pedido puede llevar las piezas que la persona
eligió en el dibujo (`elegidas`), y cada respuesta lo que gastó (`gasto`).

Un turno pasa por espera → pensando (la aguja lo tomó; su paso, en una línea)
→ listo, parado (alguien tocó «Parar») o falló. Lo que dice Baldr cuelga del
turno que contesta (`turno`). Por dibujo se piensa un turno a la vez, en orden.
"""
from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import quote

from .acciones import CATALOGO
from .ajustes import FIRMA
from .mesa import NOMBRE, Rechazo

GUIA_DE_DIBUJO = Path(__file__).with_name("trazo.md")
AGENTE = "kiro-cli"                  # quién piensa la charla
CARAS_DIBUJABLES = ("croquis", "plano")
TIPOS_DE_BALDR = ("respuesta", "pregunta", "acciones", "aviso")
MAX_TEXTO = 8000
CORTO = {"claude": "claude", "codex": "codex", "kiro-cli": "kiro"}

ESQUEMA = """
create table if not exists charla (
  id integer primary key autoincrement,
  dibujo text not null,
  quien text not null,          -- quien usa el taller (su nombre, en minúsculas) o baldr
  tipo text not null,           -- pedido (de la persona); respuesta, pregunta, acciones, aviso (de Baldr)
  texto text not null,
  datos text not null,          -- json: la cara que miraba, la pregunta que contesta, las opciones, lo dibujado…
  turno integer,                -- lo de Baldr: el pedido que contesta
  estado text,                  -- pedido: espera, pensando, listo, parado, falló; pregunta: abierta, contestada;
                                --   acciones: propuesta, decidida, corregida
  paso text,                    -- en qué anda el turno, en una línea
  aguja text,
  agente text,                  -- quién piensa: kiro-cli
  error text,
  fecha real not null,
  cambiado real not null
);
create index if not exists charla_dibujo on charla (dibujo, id);
create index if not exists charla_estado on charla (tipo, estado);
create index if not exists charla_cambiado on charla (cambiado);
"""

COLUMNAS = "id, dibujo, quien, tipo, texto, datos, turno, estado, paso, aguja, agente, error, fecha, cambiado"


class Parado(Exception):
    """El turno ya no está pensando (lo pararon, o se soltó)."""


@dataclass
class Mensaje:
    id: int
    dibujo: str
    quien: str
    tipo: str
    texto: str
    datos: dict = field(default_factory=dict)
    turno: int | None = None
    estado: str | None = None
    paso: str | None = None
    aguja: str | None = None
    agente: str | None = None
    error: str | None = None
    fecha: float = 0.0
    cambiado: float = 0.0

    def publica(self) -> dict:
        """Lo que ven la página y el agente: sin lo privado (cómo deshacer, que lleva cuentas)."""
        d = asdict(self)
        if isinstance(d["datos"].get("acciones"), list):
            d["datos"] = {**d["datos"], "acciones": [{k: v for k, v in a.items() if not k.startswith("_")}
                                                     | {"se_puede_deshacer": bool(a.get("_deshacer"))}
                                                     for a in d["datos"]["acciones"]]}
        return d


def _mensaje(fila) -> Mensaje:
    m = Mensaje(*fila)
    m.datos = json.loads(m.datos or "{}")
    return m


class Charlas:
    def __init__(self, raiz: Path, abandono_s: float = 20 * 60):
        self.abandono_s = abandono_s        # una respuesta tarda segundos o minutos; veinte sin noticias es que se fue
        self._db = sqlite3.connect(Path(raiz) / "taller.db", check_same_thread=False)
        self._db.executescript(ESQUEMA)
        self._lock = threading.Lock()

    # ---------------------------------------------------------------- leer

    def _uno(self, id: int) -> Mensaje | None:
        fila = self._db.execute(f"select {COLUMNAS} from charla where id = ?", (id,)).fetchone()
        return _mensaje(fila) if fila else None

    def mensaje(self, id: int) -> Mensaje:
        with self._lock:
            m = self._uno(id)
        if m is None:
            raise KeyError(f"no hay ningún mensaje {id} en la charla")
        return m

    def mensajes(self, dibujo: str, cuantos: int = 200) -> list[Mensaje]:
        with self._lock:
            filas = self._db.execute(f"select {COLUMNAS} from charla where dibujo = ? order by id desc limit ?",
                                     (dibujo, cuantos)).fetchall()
        return [_mensaje(f) for f in reversed(filas)]

    def gasto_desde(self, desde: float) -> dict:
        """Lo que gastaron las respuestas desde `desde` (todas las charlas)."""
        with self._lock:
            filas = self._db.execute("select datos from charla where tipo = 'respuesta' and fecha >= ?",
                                     (desde,)).fetchall()
        creditos, respuestas, sabidos = 0.0, 0, 0
        for (d,) in filas:
            g = json.loads(d or "{}").get("gasto") or {}
            respuestas += 1
            if isinstance(g.get("creditos"), (int, float)):
                creditos += g["creditos"]
                sabidos += 1
        return {"creditos": round(creditos, 3), "respuestas": respuestas, "con_creditos": sabidos}

    def cambiados_desde(self, desde: float) -> list[Mensaje]:
        with self._lock:
            filas = self._db.execute(f"select {COLUMNAS} from charla where cambiado > ? order by cambiado",
                                     (desde,)).fetchall()
        return [_mensaje(f) for f in filas]

    # ---------------------------------------------------------------- la persona

    def escribir(self, dibujo: str, texto: str, cara: str = "", responde: int | None = None,
                 agente: str = AGENTE, corrige: int | None = None, elegidas: list | None = None) -> Mensaje:
        """Un mensaje de quien usa el taller: un turno que espera a la aguja. Si contesta una
        pregunta de Baldr, la pregunta queda contestada con este texto; si corrige
        unas acciones propuestas, esas quedan sin hacer (corregidas)."""
        texto = (texto or "").strip()
        if not texto:
            raise ValueError("el mensaje está vacío")
        if len(texto) > MAX_TEXTO:
            raise ValueError(f"el mensaje es muy largo ({len(texto)} letras; hasta {MAX_TEXTO})")
        if dibujo and not NOMBRE.match(dibujo):           # vacío: la charla general
            raise ValueError(f"«{dibujo}» no es un nombre de dibujo")
        datos: dict = {"cara": cara} if cara else {}
        elegidas = [" ".join(str(x).split())[:80] for x in (elegidas or []) if str(x).strip()][:30]
        if elegidas and dibujo:
            datos["elegidas"] = elegidas
        ahora = time.time()
        with self._lock:
            if responde is not None:
                p = self._uno(responde)
                if p is None or p.dibujo != dibujo or p.tipo != "pregunta":
                    raise ValueError(f"no hay ninguna pregunta {responde} en la charla de «{dibujo}»")
                if p.estado == "abierta":
                    p.datos["respuesta"] = texto
                    self._db.execute("update charla set estado = 'contestada', datos = ?, cambiado = ? where id = ?",
                                     (json.dumps(p.datos), ahora, p.id))
                datos["responde"] = responde
            if corrige is not None:
                p = self._uno(corrige)
                if p is None or p.dibujo != dibujo or p.tipo != "acciones":
                    raise ValueError(f"no hay ninguna propuesta {corrige} en la charla de «{dibujo}»")
                if p.estado == "propuesta":
                    for x in p.datos.get("acciones", []):
                        if x.get("estado") == "propuesta":
                            x["estado"] = "no"
                    self._db.execute("update charla set estado = 'corregida', datos = ?, cambiado = ? where id = ?",
                                     (json.dumps(p.datos), ahora, p.id))
                datos["corrige"] = corrige
            cur = self._db.execute(
                f"insert into charla ({COLUMNAS}) values (null, ?, ?, 'pedido', ?, ?, null, 'espera', null, "
                "null, ?, null, ?, ?)", (dibujo, FIRMA, texto, json.dumps(datos), agente, ahora, ahora))
            self._db.commit()
            return self._uno(cur.lastrowid)

    def parar(self, turno: int) -> Mensaje:
        """«Parar»: el turno no sigue; lo que traiga la aguja después se descarta."""
        with self._lock:
            m = self._uno(turno)
            if m is None or m.tipo != "pedido":
                raise KeyError(f"no hay ningún pedido {turno}")
            if m.estado in ("espera", "pensando"):
                self._db.execute("update charla set estado = 'parado', paso = null, cambiado = ? where id = ?",
                                 (time.time(), turno))
                self._db.commit()
            return self._uno(turno)

    # ---------------------------------------------------------------- la aguja

    def _soltar_viejos(self, aguja: str) -> None:
        """Lo que figura pensando a nombre de esta aguja es de una vida anterior
        (vuelve a pedir, así que no está pensando nada); lo que nadie toca hace
        abandono_s, de una aguja que no volvió. No se reintenta solo: podría
        dibujar dos veces; se vuelve a mandar a mano, si hace falta."""
        ahora = time.time()
        self._db.execute("update charla set estado = 'falló', paso = null, cambiado = ?, "
                         "error = 'la aguja se cortó a mitad de camino; mandalo de nuevo' "
                         "where tipo = 'pedido' and estado = 'pensando' and (aguja = ? or cambiado < ?)",
                         (ahora, aguja, ahora - self.abandono_s))

    def tomar(self, aguja: str, puede: list[str]) -> Mensaje | None:
        """El pedido que espera hace más, de un dibujo que no esté pensando otro."""
        if not puede:
            return None
        with self._lock:
            self._soltar_viejos(aguja)
            ocupados = {f[0] for f in self._db.execute(
                "select distinct dibujo from charla where tipo = 'pedido' and estado = 'pensando'")}
            for fila in self._db.execute(f"select {COLUMNAS} from charla where tipo = 'pedido' and estado = 'espera' "
                                         "order by id").fetchall():
                m = _mensaje(fila)
                if m.dibujo in ocupados or m.agente not in puede:
                    continue
                self._db.execute("update charla set estado = 'pensando', aguja = ?, paso = 'la aguja lo tomó', "
                                 "cambiado = ? where id = ?", (aguja, time.time(), m.id))
                self._db.commit()
                return self._uno(m.id)
            self._db.commit()
        return None

    def _pensando(self, turno: int) -> Mensaje:
        m = self._uno(turno)
        if m is None or m.tipo != "pedido":
            raise KeyError(f"no hay ningún pedido {turno}")
        if m.estado != "pensando":
            raise Parado(f"el pedido {turno} está «{m.estado}»")
        return m

    def paso(self, turno: int, texto: str) -> Mensaje:
        with self._lock:
            self._pensando(turno)
            self._db.execute("update charla set paso = ?, cambiado = ? where id = ?",
                             (texto.strip()[:300], time.time(), turno))
            self._db.commit()
            return self._uno(turno)

    def contestar(self, turno: int, tipo: str, texto: str, datos: dict | None = None) -> Mensaje:
        """Lo que dice Baldr sobre un turno que todavía está pensando."""
        if tipo not in TIPOS_DE_BALDR:
            raise ValueError(f"«{tipo}» no es algo que diga Baldr ({', '.join(TIPOS_DE_BALDR)})")
        texto = (texto or "").strip()[:20000]
        ahora = time.time()
        with self._lock:
            pedido = self._pensando(turno)
            estado = "abierta" if tipo == "pregunta" else "propuesta" if tipo == "acciones" else None
            cur = self._db.execute(
                f"insert into charla ({COLUMNAS}) values (null, ?, 'baldr', ?, ?, ?, ?, ?, null, ?, ?, null, ?, ?)",
                (pedido.dibujo, tipo, texto, json.dumps(datos or {}), turno, estado, pedido.aguja, pedido.agente,
                 ahora, ahora))
            self._db.execute("update charla set cambiado = ? where id = ?", (ahora, turno))
            self._db.commit()
            return self._uno(cur.lastrowid)

    def terminar(self, turno: int, estado: str, error: str = "") -> Mensaje:
        if estado not in ("listo", "falló"):
            raise ValueError(f"un turno termina listo o falló, no «{estado}»")
        with self._lock:
            self._pensando(turno)
            self._db.execute("update charla set estado = ?, paso = null, error = ?, cambiado = ? where id = ?",
                             (estado, error.strip()[:2000] or None, time.time(), turno))
            self._db.commit()
            return self._uno(turno)


    # ---------------------------------------------------------------- las acciones

    def _acciones(self, id: int) -> Mensaje:
        m = self._uno(id)
        if m is None or m.tipo != "acciones":
            raise KeyError(f"no hay ninguna propuesta {id}")
        return m

    def _guardar_datos(self, m: Mensaje, estado: str | None = None) -> None:
        if estado:
            m.estado = estado
        self._db.execute("update charla set datos = ?, estado = ?, cambiado = ? where id = ?",
                         (json.dumps(m.datos), m.estado, time.time(), m.id))
        self._db.commit()

    def decidir(self, id: int, permitidas: list[int]) -> tuple[Mensaje, list[int]]:
        """«Permitir las marcadas»: las marcadas pasan a hacerse, las demás quedan sin hacer.
        Una propuesta se decide una sola vez (un doble clic no hace nada dos veces)."""
        with self._lock:
            m = self._acciones(id)
            if m.estado != "propuesta":
                raise ValueError(f"esa propuesta ya está {m.estado}")
            hacer = []
            for i, a in enumerate(m.datos.get("acciones", [])):
                if a.get("estado") != "propuesta":
                    continue
                if i in permitidas:
                    a["estado"] = "haciendo"
                    hacer.append(i)
                else:
                    a["estado"] = "no"
            self._guardar_datos(m, "decidida")
            return self._uno(id), hacer

    def accion(self, id: int, i: int) -> dict:
        with self._lock:
            acciones = self._acciones(id).datos.get("acciones", [])
            if not 0 <= i < len(acciones):
                raise KeyError(f"la propuesta {id} no tiene una acción {i}")
            return dict(acciones[i])

    def marcar(self, id: int, i: int, **campos) -> Mensaje:
        """Cómo quedó una acción (hecha, falló, deshecha…), con su resultado."""
        with self._lock:
            m = self._acciones(id)
            a = m.datos["acciones"][i]
            for k, v in campos.items():
                if v is None:
                    a.pop(k, None)
                else:
                    a[k] = v
            self._guardar_datos(m)
            return self._uno(id)

    def para_deshacer(self, id: int, i: int) -> dict:
        """La acción hecha que se va a deshacer (y queda «deshaciendo», para no hacerlo dos veces)."""
        with self._lock:
            m = self._acciones(id)
            acciones = m.datos.get("acciones", [])
            if not 0 <= i < len(acciones):
                raise KeyError(f"la propuesta {id} no tiene una acción {i}")
            a = acciones[i]
            if a.get("estado") != "hecha" or not a.get("_deshacer"):
                raise ValueError("esa acción no se puede deshacer")
            a["estado"] = "deshaciendo"
            self._guardar_datos(m)
            return dict(a)


# ==================================================================== el encargo


def destino_de(dibujos, nombre: str, cara: str) -> str:
    """La cara donde se dibuja lo que conteste el agente: la que se está mirando
    (la pizarra sale del plano); si esa todavía no existe y la otra sí, la otra
    (el espejo la lleva después)."""
    quiere = cara if cara in CARAS_DIBUJABLES else "plano"
    hay = dibujos.caras(nombre)
    if hay and quiere not in hay:
        return hay[0]
    return quiere


def encargo(taller, m: Mensaje) -> dict:
    """Todo lo que la aguja necesita para un turno, de una vez."""
    dibujos = taller.dibujos
    cara = m.datos.get("cara", "")
    historia = [x.publica() for x in taller.charlas.mensajes(m.dibujo, 60) if x.id < m.id]
    comun = {"tipo": "charla", "turno": m.publica(), "dibujo": m.dibujo, "cara": cara, "historia": historia,
             "guia": GUIA_DE_DIBUJO.read_text(encoding="utf-8"), "acciones": CATALOGO,
             "afuera": afuera_de(taller, m.dibujo)}
    if not m.dibujo:                     # la charla general: todos los dibujos, los más nuevos primero
        return {**comun, "destino": "", "caras": [], "trazo": "", "dibujos": todos_los_dibujos(dibujos),
                "url": f"{taller.url}/dibujos"}
    destino = destino_de(dibujos, m.dibujo, cara)
    hay = dibujos.caras(m.dibujo)
    trazo = dibujos.describir(m.dibujo, destino) if destino in hay else ""
    return {**comun, "destino": destino, "caras": hay, "trazo": trazo, "url": f"{taller.url}/d/{quote(m.dibujo)}"}


def todos_los_dibujos(dibujos, cuantos: int = 40) -> list[dict]:
    filas = []
    for nombre in dibujos.nombres():
        caras = dibujos.caras(nombre)
        fecha = max((u.fecha for c in caras if (u := dibujos.ultima(nombre, c))), default=0)
        filas.append((fecha, nombre, caras))
    filas.sort(reverse=True)
    fuera = []
    for _, nombre, caras in filas[:cuantos]:
        cara = "plano" if "plano" in caras else caras[0] if caras else None
        trazo = "\n".join(dibujos.describir(nombre, cara).splitlines()[:80]) if cara else ""
        fuera.append({"nombre": nombre, "caras": caras, "trazo": trazo})
    return fuera


def afuera_de(taller, dibujo: str) -> dict:
    """Qué se puede hacer afuera ahora, y dónde está este dibujo afuera (para el agente y la página)."""
    estado = taller.afuera.estado()
    pizarra = taller.pizarras.estado(dibujo) if dibujo else None
    en_drive = taller.replica.estado(dibujo) if dibujo else None
    return {**estado, "pizarra": pizarra.url if pizarra and pizarra.url else None,
            "en_drive": en_drive.link if en_drive and en_drive.archivo else None}


def piezas_de(dibujos, nombre: str) -> dict[str, str] | None:
    """Las piezas con nombre del dibujo (nombre → tipo), de la cara que haya; None en la charla general."""
    if not nombre:
        return None
    for cara in dibujos.caras(nombre):
        return {i: p.tipo for i, p in dibujos.modelo(nombre, cara).piezas.items()}
    return {}


# ==================================================================== las puertas


def montar_charlas(taller) -> None:
    from starlette.requests import Request
    from starlette.responses import JSONResponse, PlainTextResponse, Response

    from . import ojos
    from .acciones import NoSePudo, revisar
    from .trazo import ErroresDeTrazo
    from .vidriera import mismo_origen

    mcp, charlas = taller.mcp, taller.charlas

    def laptop() -> dict:
        atentas = taller.agujas_atentas()
        return {"atenta": bool(atentas), "puede": sorted({p for a in atentas.values() for p in a["puede"]})}

    async def cuerpo(request: Request) -> dict:
        try:
            datos = await request.json()
        except ValueError:
            return {}
        return datos if isinstance(datos, dict) else {}

    # ------------------------------------------------------------ la página

    async def una_charla(request: Request, nombre: str) -> Response:
        if request.method == "POST":
            if not mismo_origen(request):
                return PlainTextResponse("otro origen", status_code=403)
            d = await cuerpo(request)
            responde, corrige = d.get("responde"), d.get("corrige")
            elegidas = d.get("elegidas") if isinstance(d.get("elegidas"), list) else None
            try:
                m = charlas.escribir(nombre, str(d.get("texto", "")), str(d.get("cara", ""))[:20],
                                     int(responde) if responde not in (None, "") else None,
                                     corrige=int(corrige) if corrige not in (None, "") else None, elegidas=elegidas)
            except (ValueError, TypeError) as e:
                return JSONResponse({"error": str(e)}, status_code=400)
            return JSONResponse(m.publica())
        if nombre and not NOMBRE.match(nombre):
            return JSONResponse({"error": f"«{nombre}» no es un nombre de dibujo"}, status_code=400)
        afuera = await asyncio.to_thread(afuera_de, taller, nombre)
        hoy = time.mktime(time.localtime()[:3] + (0, 0, 0, 0, 0, -1))
        return JSONResponse({"mensajes": [m.publica() for m in charlas.mensajes(nombre)], "laptop": laptop(),
                             "agente": AGENTE, "afuera": afuera, "gasto_hoy": charlas.gasto_desde(hoy)})

    @mcp.custom_route("/charla/de/{nombre}", methods=["GET", "POST"])
    async def charla_de(request: Request) -> Response:
        return await una_charla(request, request.path_params["nombre"])

    @mcp.custom_route("/charla/general", methods=["GET", "POST"])
    async def charla_general(request: Request) -> Response:
        """La charla de la mesa de dibujo: la que no es de ningún dibujo."""
        return await una_charla(request, "")

    @mcp.custom_route("/charla/turnos/{id}/parar", methods=["POST"])
    async def charla_parar(request: Request) -> Response:
        if not mismo_origen(request):
            return PlainTextResponse("otro origen", status_code=403)
        try:
            return JSONResponse(charlas.parar(int(request.path_params["id"])).publica())
        except (KeyError, ValueError) as e:
            return JSONResponse({"error": str(e)}, status_code=404)

    # ------------------------------------------------------------ la aguja

    @mcp.custom_route("/charla/siguiente", methods=["GET"])
    async def charla_siguiente(request: Request) -> Response:
        aguja = request.query_params.get("aguja", "aguja")
        puede = [p for p in request.query_params.get("puede", "").split(",") if p]
        fin = time.monotonic() + min(float(request.query_params.get("espera", "30")), 60)
        while True:
            taller.vio_aguja(aguja, sorted(set(puede) | set(taller.agujas.get(aguja, {}).get("puede", []))))
            if await request.is_disconnected():
                return Response(status_code=204)
            m = charlas.tomar(aguja, puede)
            if m is not None:
                return JSONResponse(encargo(taller, m))
            if time.monotonic() >= fin:
                return Response(status_code=204)
            await asyncio.sleep(0.5)

    def turno_de(request: Request) -> int:
        return int(request.path_params["id"])

    @mcp.custom_route("/charla/turnos/{id}", methods=["GET"])
    async def charla_turno(request: Request) -> Response:
        try:
            return JSONResponse(charlas.mensaje(turno_de(request)).publica())
        except (KeyError, ValueError) as e:
            return JSONResponse({"error": str(e)}, status_code=404)

    def respuesta_de(hacer) -> Response:
        try:
            return JSONResponse(hacer().publica())
        except KeyError as e:
            return JSONResponse({"error": str(e)}, status_code=404)
        except Parado as e:
            return JSONResponse({"error": str(e), "parado": True}, status_code=409)
        except ValueError as e:
            return JSONResponse({"error": str(e)}, status_code=400)

    @mcp.custom_route("/charla/turnos/{id}/paso", methods=["POST"])
    async def charla_paso(request: Request) -> Response:
        d = await cuerpo(request)
        return respuesta_de(lambda: charlas.paso(turno_de(request), str(d.get("paso", ""))))

    @mcp.custom_route("/charla/turnos/{id}/mensaje", methods=["POST"])
    async def charla_mensaje(request: Request) -> Response:
        d = await cuerpo(request)
        datos = d.get("datos") if isinstance(d.get("datos"), dict) else {}
        tipo = str(d.get("tipo", ""))
        if tipo == "acciones":
            # el taller revisa cada acción contra lo que sabe hacer y la cuenta con sus palabras;
            # lo que diga el agente de «se deshace» no cuenta: lo sabe el taller
            try:
                pedido = charlas.mensaje(turno_de(request))
            except (KeyError, ValueError) as e:
                return JSONResponse({"error": str(e)}, status_code=404)
            piezas = await asyncio.to_thread(piezas_de, taller.dibujos, pedido.dibujo)
            propuestas = [x for x in (datos.get("acciones") or []) if isinstance(x, dict)][:20]
            datos = {"acciones": [revisar(x, pedido.dibujo, piezas).publica() for x in propuestas]}
        return respuesta_de(lambda: charlas.contestar(turno_de(request), tipo, str(d.get("texto", "")), datos))

    @mcp.custom_route("/charla/turnos/{id}/fin", methods=["POST"])
    async def charla_fin(request: Request) -> Response:
        d = await cuerpo(request)
        return respuesta_de(lambda: charlas.terminar(turno_de(request), str(d.get("estado", "")),
                                                     str(d.get("error") or "")))

    @mcp.custom_route("/charla/turnos/{id}/dibujo", methods=["POST"])
    async def charla_dibujo(request: Request) -> Response:
        """El trazo del agente, como una puntada más (de «kiro (charla)»)."""
        d = await cuerpo(request)
        cara, trazo, nota = str(d.get("cara", "")), str(d.get("trazo", "")), str(d.get("nota", ""))[:200]
        try:
            m = charlas.mensaje(turno_de(request))
            if m.tipo != "pedido" or m.estado != "pensando":
                return JSONResponse({"error": f"el pedido {m.id} está «{m.estado}»", "parado": True}, status_code=409)
        except (KeyError, ValueError) as e:
            return JSONResponse({"error": str(e)}, status_code=404)
        if cara not in CARAS_DIBUJABLES:
            return JSONResponse({"ok": False, "errores": f"«{cara}» no es una cara que se dibuje (croquis o plano)"})
        nombre = m.dibujo
        if not nombre:                   # la charla general: el agente dice en qué dibujo (nuevo o que existe)
            nombre = "-".join(str(d.get("nombre", "")).split())
            if not NOMBRE.match(nombre):
                return JSONResponse({"ok": False, "errores": f"«{nombre}» no sirve como nombre de dibujo: letras, "
                                                             "números, - y _"})
        autor = f"{CORTO.get(m.agente or '', m.agente or 'baldr')} (charla)"
        try:
            t = await asyncio.to_thread(taller.dibujos.dibujar, nombre, cara, trazo, autor, nota)
        except ErroresDeTrazo as e:
            return JSONResponse({"ok": False, "errores": str(e)})
        except Rechazo as e:
            return JSONResponse({"ok": False, "errores": str(e)})
        return JSONResponse({"ok": True, "cara": cara, "puntada": t.puntada.n, "cambios": t.cambios.contar(),
                             "revision": ojos.describir(t.avisos, cara), "nombre": nombre})

    # ------------------------------------------------------------ las acciones (la página)

    def hacer(id: int, indices: list[int], dibujo: str) -> None:
        """Una por una, en orden, con las llaves del taller (en su hilo: la página no espera)."""
        with taller.haciendo_afuera:
            for i in indices:
                a = charlas.accion(id, i)
                try:
                    resultado, deshacer = taller.afuera.hacer(a, dibujo)
                    charlas.marcar(id, i, estado="hecha", resultado=resultado, error=None, _deshacer=deshacer)
                except NoSePudo as e:
                    charlas.marcar(id, i, estado="falló", error=str(e))
                except Exception as e:  # noqa: BLE001  (una que falla no frena a las demás)
                    charlas.marcar(id, i, estado="falló", error=f"{type(e).__name__}: {e}"[:600])

    def deshacer(id: int, i: int, dibujo: str) -> None:
        with taller.haciendo_afuera:
            a = charlas.accion(id, i)
            try:
                r = taller.afuera.deshacer(a, dibujo)
                charlas.marcar(id, i, estado="deshecha", deshecha=r, _deshacer=None, error=None)
            except Exception as e:  # noqa: BLE001
                charlas.marcar(id, i, estado="hecha", error=f"no se pudo deshacer: {e}"[:600])

    @mcp.custom_route("/charla/acciones/{id}/permitir", methods=["POST"])
    async def acciones_permitir(request: Request) -> Response:
        if not mismo_origen(request):
            return PlainTextResponse("otro origen", status_code=403)
        d = await cuerpo(request)
        try:
            indices = [int(i) for i in d.get("indices", [])]
            m, hacer_estas = charlas.decidir(int(request.path_params["id"]), indices)
        except KeyError as e:
            return JSONResponse({"error": str(e)}, status_code=404)
        except (ValueError, TypeError) as e:
            return JSONResponse({"error": str(e)}, status_code=409)
        if hacer_estas:
            threading.Thread(target=hacer, args=(m.id, hacer_estas, m.dibujo), name=f"acciones {m.id}",
                             daemon=True).start()
        return JSONResponse(m.publica())

    @mcp.custom_route("/charla/acciones/{id}/no", methods=["POST"])
    async def acciones_no(request: Request) -> Response:
        if not mismo_origen(request):
            return PlainTextResponse("otro origen", status_code=403)
        try:
            m, _ = charlas.decidir(int(request.path_params["id"]), [])
        except KeyError as e:
            return JSONResponse({"error": str(e)}, status_code=404)
        except (ValueError, TypeError) as e:
            return JSONResponse({"error": str(e)}, status_code=409)
        return JSONResponse(m.publica())

    @mcp.custom_route("/charla/acciones/{id}/{i}/deshacer", methods=["POST"])
    async def acciones_deshacer(request: Request) -> Response:
        if not mismo_origen(request):
            return PlainTextResponse("otro origen", status_code=403)
        try:
            id, i = int(request.path_params["id"]), int(request.path_params["i"])
            charlas.para_deshacer(id, i)
            m = charlas.mensaje(id)
        except KeyError as e:
            return JSONResponse({"error": str(e)}, status_code=404)
        except (ValueError, TypeError) as e:
            return JSONResponse({"error": str(e)}, status_code=409)
        threading.Thread(target=deshacer, args=(id, i, m.dibujo), name=f"deshacer {id}.{i}", daemon=True).start()
        return JSONResponse(charlas.mensaje(id).publica())
