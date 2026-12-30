"""Las dos puertas del taller sobre el mismo núcleo, en una sola app.

- MCP (streamable HTTP en /mcp): para cualquier agente. Escribe, adjunta,
  teje y mira. `ver` devuelve la hoja de contacto como imagen: los agentes
  no ven tu escritorio.
- HTTP: para el obrero (pide trabajo, baja objetos, sube el tejido), para
  la aguja (pide trabajo del cuaderno y cuenta en qué anda) y para la
  vidriera (eventos y descargas).

Todo pide `Authorization: Bearer <token>`, menos /salud.
"""
from __future__ import annotations

import asyncio
import hmac
import json
import threading
import time
from pathlib import Path

from mcp.server.mcpserver import Image, MCPServer
from mcp.server.transport_security import TransportSecuritySettings
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, PlainTextResponse, Response, StreamingResponse

from . import lenguaje, ojos
from .acciones import Afuera
from .ajustes import FIRMA, PERSONA
from .charlas import Charlas, montar_charlas
from .cola import ARCHIVOS_DE_TEJIDO, MODOS, Cola
from .dibujos import Dibujos
from .lenguaje import ErroresDeTrama
from .confluence import Confluence, Pizarras, SinConfluence
from .drive import Drive, Replica, SinDrive
from .manos import AGENTES, Mano, Manos, nombre_del_agente
from .mesa import Mesa, Rechazo
from .pintar import NoPinta, Pintor
from .propuestas import Propuestas
from .trazo import ErroresDeTrazo

GUIA_DE_DIBUJO = Path(__file__).with_name("trazo.md")
EDITORES = Path(__file__).resolve().parents[2] / "editores" / "dist"

DE_LAS_TRAMAS = f"""\
El taller guarda tramas: el lenguaje en texto de los fondos animados del
escritorio de {PERSONA} (telón). Una trama dice qué cuenta un loop y con qué;
el telar (una máquina con GPU) la teje.

Para trabajar: leé `guia` (el lenguaje) y `vocabulario` una vez; `listar` y
`leer` para ver lo que hay; `escribir` para una puntada (siempre con tu nombre
de autor y una nota del porqué; si la trama no evalúa, vuelven los errores
con línea y arreglo, y no se guarda); `adjuntar` para imágenes y fuentes;
`tejer` encola una vista (o el master) y `ver` te devuelve la hoja de contacto
y la revisión (contraste de los textos, costura del loop). Hablale a {PERSONA}
en castellano rioplatense, con vos.

El cuaderno: cada trama puede tener notas abiertas (las ves en `leer` y la
cuenta en `listar`). Son pedidos, casi siempre de {PERSONA} desde el celular
("más lento", "el rojo no se ve"). Si trabajás una trama con notas abiertas,
resolvelas con una puntada, tejé y mirá, y marcá cada una con `resolver`
diciendo qué hiciste. `anotar` deja una nota para la próxima mano.

La aguja (`taller aguja`, en la laptop) cose el cuaderno sola: toma las notas
abiertas y las tramas pedidas y un agente las escribe por Baldr. Si `listar`
dice que la aguja está cosiendo una trama, no la toques hasta que termine.

El taller también dibuja. """

DE_LOS_DIBUJOS = f"""\
Un dibujo tiene dos caras: el croquis (Excalidraw,
a mano, para pensar) y el plano (draw.io, prolijo, para que dure). Se dibuja
con un trazo: piezas con nombre (`caja`, `grupo`, `nota`, `flecha`) que el
taller acomoda solo, sin mover lo que ya estaba. Leé `guia_de_dibujo` una
vez; `dibujos` y `leer_dibujo` para ver lo que hay; `dibujar` para una
puntada, que te devuelve la imagen y la revisión (piezas que se pisan, texto
que no entra, flechas que pasan por encima de otra pieza): arreglá lo que
diga antes de mostrárselo a {PERSONA}. `mirar` te muestra una cara de nuevo.
Las notas de un dibujo van con `anotar(..., que="dibujo")`.
"""

SOLO_DIBUJOS = f"""\
En el taller se dibuja. Hablale a {PERSONA} en castellano rioplatense, con vos.

"""


def instrucciones() -> str:
    """Lo que lee un agente al conectarse: los dos oficios, o solo el dibujo si
    este taller no tiene el lenguaje de las tramas."""
    return (DE_LAS_TRAMAS if lenguaje.HAY else SOLO_DIBUJOS) + DE_LOS_DIBUJOS


def guia_del_lenguaje() -> str:
    readme = Path(lenguaje.trama.__file__).resolve().parents[2] / "README.md"
    return readme.read_text(encoding="utf-8") if readme.is_file() else "El README de trama no vino con esta instalación."


def _errores(e: ErroresDeTrama) -> str:
    return f"no entró: {len(e.errores)} error(es)\n" + "\n".join(f"  {err}" for err in e.errores)


def describir_revision(rev: dict | None) -> str:
    if not rev:
        return "sin revisión"
    partes = []
    for c in rev.get("contraste", []):
        marca = "bien" if c["ok"] else "BAJO"
        partes.append(f"contraste de «{c['capa']}»: {c['minimo']:.1f}:1 en el peor momento (t={c['en']:.2f}), "
                      f"pide {c['umbral']:.1f}:1 → {marca}")
    if not rev.get("contraste"):
        partes.append("sin textos que medir")
    co = rev.get("costura")
    if co:
        partes.append(f"costura del loop: el salto del último cuadro al primero es {co['razon']:.2f} veces el "
                      f"salto típico entre cuadros → {'cierra' if co['ok'] else 'SE NOTA'}")
    for c in rev.get("capas", []):
        p = c["presencia"] * 100
        nivel = c.get("nivel") or ("se ve" if c.get("ok", True) else "no se ve")
        partes.append(f"capa «{c['capa']}» ({c.get('forma', '')}): cambia el {p:.2f} % del cuadro en su mejor "
                      f"instante → {'NO SE VE' if nivel == 'no se ve' else nivel}")
    if (dicho := (rev.get("trasluz") or {}).get("dicho")):
        partes.append("al trasluz (lo tejido, mirado cuadro por cuadro):")
        partes += [f"  {linea}" for linea in dicho.splitlines()]
    return "\n".join(partes)


def fallas_del_trasluz(rev: dict | None, clase: str | None = None) -> list[str]:
    """Las medidas del trasluz que no pasan, como las entrega el telar (`telar/trasluz.py`): las de la trama
    (las arregla quien la escribe), las del telar (reescribir la trama no las arregla), o todas."""
    f = ((rev or {}).get("trasluz") or {}).get("fallas") or {}
    return [m for c in ("trama", "telar") if clase in (None, c) for m in f.get(c) or []]


class Taller:
    def __init__(self, raiz: Path, token: str, url_publica: str, hosts: list[str],
                 local: str = "http://127.0.0.1:8095", editores: Path | None = None, pintor: Pintor | None = None):
        self.mesa = Mesa(raiz)
        self.dibujos = Dibujos(self.mesa)
        self.drive = Drive(raiz, url_publica)
        self.replica = Replica(self.drive, self.dibujos)
        self.confluence = Confluence(raiz)
        self.pizarras = Pizarras(self.confluence, self.dibujos)
        self.afuera = Afuera(self)                 # las acciones que se permiten desde la charla
        self.haciendo_afuera = threading.Lock()    # de a una por vez
        self.dibujos.al_cambiar = lambda nombre: (self.replica.despertar(), self.pizarras.despertar())
        self.bolsillo = None              # en la laptop (`taller bolsillo`): la vuelta con el taller de casa
        self.editores = Path(editores or EDITORES)
        self.pintor = pintor or Pintor(f"{local.rstrip('/')}/editores/pintar.html")
        self.cola = Cola(raiz)
        self.manos = Manos(raiz)
        self.propuestas = Propuestas(raiz)
        self.charlas = Charlas(raiz)
        self.agujas: dict[str, dict] = {}                 # nombre -> {"puede": [...], "visto": t}
        self._fuentes = Path(raiz) / "fuentes.json"       # las letras que tiene el telar, según el obrero
        self._tomando = threading.Lock()
        self.token = token
        self.url = url_publica.rstrip("/")
        self.hosts = hosts
        self.pedidos: list[tuple[float, dict]] = []      # "mandalo a mi telón", para la vidriera que escucha
        self.mcp = self._armar_mcp()

    def al_telon(self, trabajo_id: str) -> dict:
        """Pide que la vidriera (taller escuchar, en la laptop) cargue este tejido."""
        t = self.cola.trabajo(trabajo_id)
        if t.estado != "listo":
            raise ValueError(f"el trabajo {t.id} está «{t.estado}»: todavía no hay nada que mostrar")
        datos = {"id": t.id, "trama": t.trama, "modo": t.modo, "estado": t.estado, "autor": t.autor}
        self.pedidos = [p for p in self.pedidos if p[0] > time.time() - 3600][-50:] + [(time.time(), datos)]
        return datos

    # ---------------------------------------------------------------- la aguja

    def vio_aguja(self, aguja: str, puede: list[str] | None = None) -> None:
        anterior = self.agujas.get(aguja, {})
        self.agujas[aguja] = {"puede": puede if puede is not None else anterior.get("puede", []), "visto": time.time()}

    def agujas_atentas(self, hace_s: float = 90) -> dict[str, dict]:
        """Las agujas que pidieron trabajo hace poco, o que están cosiendo."""
        cosiendo = {m.aguja for m in self.manos.activas()}
        return {n: a for n, a in self.agujas.items() if a["visto"] > time.time() - hace_s or n in cosiendo}

    def tomar_mano(self, aguja: str, puede: list[str]) -> Mano | None:
        """La trama del cuaderno que espera hace más, para esta aguja; o nada.

        Saltea las que otra mano está cosiendo y las trabadas sin nada anotado
        después. Escribe el agente que pidió la nota más nueva, si esta aguja
        lo tiene; si no, el primero que ofrece."""
        if not puede:
            return None
        with self._tomando:
            self.manos.soltar_viejas(aguja)
            ocupadas, trabadas = self.manos.ocupadas(), self.manos.trabadas()
            por_trama: dict[str, list] = {}
            for n in self.mesa.abiertas():
                por_trama.setdefault(n.trama, []).append(n)
            for trama, notas in sorted(por_trama.items(), key=lambda kv: kv[1][0].fecha):
                if trama in ocupadas or (trama in trabadas and {n.id for n in notas} <= trabadas[trama]):
                    continue
                if self.propuestas.esperando(trama):               # le toca a la persona
                    continue
                pedido = next((n.para for n in reversed(notas) if n.para in puede), None)
                return self.manos.abrir(trama, [n.id for n in notas], pedido or puede[0], aguja)
        return None

    def fase(self, trama: str) -> dict:
        abiertas = [n.id for n in self.mesa.notas(trama, abiertas=True)]
        return self.propuestas.fase(trama, abiertas)

    def charla(self, trama: str) -> list[dict]:
        """Lo conversado sobre una trama, en orden: las notas del cuaderno (también
        las resueltas, con qué se hizo) y lo que propuso la aguja, con su respuesta."""
        partes = [{"cuando": n.fecha, "quien": n.autor, "que": "nota", "id": n.id, "texto": n.texto,
                   "estado": "resuelta" if n.resuelta else "abierta",
                   "respuesta": (f"{n.resuelta_por}: {n.como}" if n.resuelta else None)}
                  for n in self.mesa.notas(trama, cuantas=200)]
        partes += [{"cuando": p.fecha, "quien": "la aguja", "que": p.tipo, "id": p.id,
                    "texto": p.texto if p.tipo != "bocetos" else
                    "\n".join(f"{b['letra']}) {b.get('titulo', '')}: {b.get('idea', '')}" for b in p.bocetos),
                    "estado": p.estado, "respuesta": p.respuesta}
                   for p in self.propuestas.de_trama(trama, 200)]
        return sorted(partes, key=lambda x: x["cuando"])

    def fuentes(self) -> list[str]:
        try:
            return json.loads(self._fuentes.read_text())
        except (OSError, ValueError):
            return []

    def encargo(self, m: Mano) -> dict:
        """Todo lo que la aguja necesita para coser una mano, de una vez."""
        mesa = self.mesa
        existe = mesa.existe(m.trama)
        notas = [n for n in mesa.notas(m.trama, abiertas=True) if n.id in m.notas]
        otras = {}
        for ruta in sorted(mesa.carpeta.glob("*.trama")):
            if ruta.stem != m.trama:
                otras[ruta.stem] = ruta.read_text(encoding="utf-8")
        return {"mano": m.publica(), "trama": m.trama, "existe": existe,
                "texto": mesa.leer(m.trama) if existe else "",
                "notas": [{"id": n.id, "texto": n.texto, "autor": n.autor, "fecha": n.fecha}
                          for n in sorted(notas, key=lambda n: n.id)],
                "otras": otras, "adjuntos": mesa.adjuntos(), "reservados": mesa.reservados(),
                "fase": self.fase(m.trama), "charla": self.charla(m.trama), "fuentes": self.fuentes(),
                "ultima_puntada": (h[0].fecha if (h := mesa.historia("trama", m.trama, 1)) else None)}

    # ---------------------------------------------------------------- MCP

    def _armar_mcp(self) -> MCPServer:
        mcp = MCPServer("taller", instructions=instrucciones())
        mesa, cola = self.mesa, self.cola
        con_tramas = lenguaje.HAY

        def de_tramas(**que):
            """Una herramienta de las tramas: existe solo si este taller tiene su lenguaje."""
            return mcp.tool(**que) if con_tramas else (lambda funcion: funcion)

        @de_tramas(description="El lenguaje de las tramas entero (el README de trama). Leelo antes de escribir.")
        def guia() -> str:
            return guia_del_lenguaje()

        @de_tramas(description="Las formas, atributos y valores exactos que entiende esta versión de trama.")
        def vocabulario() -> str:
            return lenguaje.vocabulario.describir()

        @de_tramas(description="Las tramas de la mesa, con su estado y su última puntada.")
        def listar() -> str:
            filas = mesa.listar()
            if not filas and not mesa.pedidas():
                return "la mesa está vacía"
            abiertas = mesa.abiertas_por_trama()
            cosiendo = {m.trama: m for m in self.manos.activas()}

            def aguja(nombre: str) -> str:
                m = cosiendo.get(nombre)
                if m:
                    return f" · la aguja la está cosiendo ({nombre_del_agente(m.quien)}, {m.paso})"
                pr = self.propuestas.esperando(nombre)
                return f" · espera a {PERSONA}: {pr.tipo} {pr.id}" if pr else ""
            return "\n".join([f"{f['nombre']}: {f['estado']}"
                               + (f" · {abiertas[f['nombre']]} nota(s) abierta(s)" if f["nombre"] in abiertas else "")
                               + aguja(f["nombre"])
                               + (f"\n  última: {f['ultima']}" if f["ultima"] else "")
                               for f in filas]
                              + [f"{n}: pedida, todavía sin texto · {abiertas[n]} nota(s) abierta(s){aguja(n)}"
                                 for n in mesa.pedidas()])

        @de_tramas(description="El texto de una trama y sus últimas puntadas (quién, por qué, cuándo).")
        def leer(nombre: str) -> str:
            try:
                texto = mesa.leer(nombre)
            except Rechazo as e:
                return str(e)
            historia = mesa.historia("trama", mesa.ruta(nombre).stem, 10)
            abiertas = mesa.notas(nombre, abiertas=True)
            return (texto + "\n--- puntadas\n" + ("\n".join(str(p) for p in historia) or "(llegó sin puntadas)")
                    + "\n--- notas abiertas en el cuaderno\n"
                    + ("\n".join(str(n) for n in reversed(abiertas)) or "(ninguna)"))

        @mcp.tool(description=("Deja una nota en el cuaderno de una trama (o de un dibujo, con que=\"dibujo\"): "
                               if con_tramas else "Deja una nota en el cuaderno de un dibujo: ")
                              + "un pedido para la próxima mano (no cambia nada).")
        def anotar(nombre: str, texto: str, autor: str, que: str = "trama" if con_tramas else "dibujo") -> str:
            try:
                if que == "dibujo" and not self.dibujos.existe(nombre):
                    return f"no hay ningún dibujo «{nombre}»; `dibujos` dice cuáles hay"
                return f"anotada: {mesa.anotar(nombre, texto, autor, que=que)}"
            except Rechazo as e:
                return str(e)

        @mcp.tool(description="Marca una nota del cuaderno como resuelta, diciendo en una línea qué se hizo "
                              "(después de la puntada que la resuelve).")
        def resolver(nota: int, autor: str, como: str) -> str:
            try:
                return f"resuelta: {mesa.resolver(nota, autor, como)}"
            except Rechazo as e:
                return str(e)

        @de_tramas(description="Una puntada: guarda la trama si evalúa bien. Si no, devuelve los errores con su "
                               "línea y su arreglo y la mesa queda como estaba. autor: quién sos (claude, kiro, "
                               f"baldr, {FIRMA}); nota: por qué el cambio, en una línea.")
        def escribir(nombre: str, texto: str, autor: str, nota: str) -> str:
            try:
                tejido, p = mesa.escribir(nombre, texto, autor, nota)
            except Rechazo as e:
                return str(e)
            except ErroresDeTrama as e:
                return _errores(e)
            return f"entró: puntada {p}\n{tejido.describir()}"

        @de_tramas(description="El tejido de una trama para leer: capas, atributos y leyes; con `en` (0 a 1), "
                               "además la fase de cada ley en ese punto de la vuelta.")
        def mostrar(nombre: str, en: float | None = None) -> str:
            try:
                tejido = mesa.evaluar(nombre)
            except Rechazo as e:
                return str(e)
            except ErroresDeTrama as e:
                return _errores(e)
            texto = tejido.describir()
            if en is not None:
                texto += f"\nen t = {en} de la vuelta:\n" + "\n".join(
                    f"  {c.nombre}: " + (", ".join(f"{k} {v:.3f}" for k, v in c.en(en)["fases"].items()) or "sin leyes")
                    for c in tejido.capas)
            return texto

        @de_tramas(description="Sube un adjunto (imagen, svg, fuente) a la mesa, en base64. Devuelve la línea "
                               "para la trama y su sha256. Si ya hay uno distinto con ese nombre, pide reemplazar.")
        def adjuntar(archivo: str, contenido_base64: str, autor: str, nota: str = "", reemplazar: bool = False) -> str:
            import base64
            import binascii
            try:
                datos = base64.b64decode(contenido_base64, validate=True)
            except (binascii.Error, ValueError):
                return "el contenido no es base64 válido"
            try:
                p = mesa.adjuntar(archivo, datos, autor, nota, reemplazar)
            except Rechazo as e:
                return str(e)
            base = archivo.rsplit(".", 1)[0]
            return (f"entró: {archivo} ({len(datos)} bytes), puntada {p}\n"
                    f"en la trama:\nadjunto {base}: {archivo}\n  sha256: {p.sha}")

        @de_tramas(description="Registra un adjunto reservado: el material de una marca que vive solo en el "
                               "telar (se copia a su máquina con `taller reservar`, desde la laptop). La mesa guarda "
                               "un sello con el nombre y el sha256; el archivo nunca pasa por acá.")
        def reservar(archivo: str, sha256: str, autor: str, nota: str = "") -> str:
            try:
                p = mesa.reservar(archivo, sha256, autor, nota)
            except Rechazo as e:
                return str(e)
            base = archivo.rsplit(".", 1)[0]
            return f"reservado: {archivo} (vive en el telar), puntada {p}\nen la trama:\nadjunto {base}: {archivo}"

        @de_tramas(description="Encola un tejido de la trama: «vista» (1280 de ancho a 30, unos segundos) o "
                               "«master» (el lienzo entero, un minuto o más). Devuelve el trabajo para `ver`.")
        def tejer(nombre: str, modo: str = "vista", autor: str = "") -> str:
            if modo not in ("vista", "master"):
                return "el modo es «vista» o «master»"
            try:
                archivos = mesa.instantanea(nombre)
            except Rechazo as e:
                return str(e)
            except ErroresDeTrama as e:
                return _errores(e)
            t = cola.encolar(mesa.ruta(nombre).stem, modo, archivos, autor)
            return f"encolado: trabajo {t.id} ({modo} de {t.trama}, {cola.delante(t.id)} antes); mirá el resultado con `ver`"

        @de_tramas(description="Espera (hasta `espera` segundos) a que un trabajo termine y devuelve la hoja de "
                               "contacto (8 cuadros de la vuelta) y la revisión: contraste de cada texto y costura "
                               "del loop.", structured_output=False)
        async def ver(trabajo: str, espera: int = 90) -> list:
            fin = time.monotonic() + max(0, min(espera, 600))
            while True:
                try:
                    t = cola.trabajo(trabajo)
                except KeyError as e:
                    return [str(e)]
                if t.estado in ("listo", "falló") or time.monotonic() >= fin:
                    break
                await asyncio.sleep(1)
            if t.estado == "falló":
                return [f"el trabajo {t.id} falló: {t.error}"]
            if t.estado != "listo":
                return [f"el trabajo {t.id} sigue {t.estado}" + (f" ({cola.delante(t.id)} antes)" if t.estado == "en cola" else "")
                        + "; volvé a `ver` en un rato"]
            segundos = (t.terminado or 0) - (t.tomado or 0)
            texto = (f"{t.modo} de {t.trama} lista en {segundos:.0f} s (trabajo {t.id})\n"
                     f"{describir_revision(t.revision)}\n"
                     f"video: {self.url}/trabajos/{t.id}/tejido.mp4")
            hoja = cola.carpeta(t.id) / "hoja.png"
            return [texto, Image(path=hoja)] if hoja.is_file() else [texto]

        # ------------------------------------------------------------ dibujos

        dibujos = self.dibujos

        @mcp.tool(description="Cómo se dibuja en el taller: el trazo entero (piezas con nombre, grupos, flechas, "
                              "notas) y las dos caras. Leelo antes de dibujar.")
        def guia_de_dibujo() -> str:
            return GUIA_DE_DIBUJO.read_text(encoding="utf-8")

        @mcp.tool(name="dibujos", description="Los dibujos del taller: sus caras (croquis, plano), cuántas piezas tienen, "
                              "su última puntada y sus notas abiertas.")
        def dibujos_() -> str:
            filas = dibujos.listar()
            if not filas:
                return "todavía no hay dibujos; `dibujar` hace el primero"
            lineas = []
            for f in filas:
                partes = []
                for cara, d in f["caras"].items():
                    partes.append(f"{cara}: {d['piezas']} piezas, {d['flechas']} flechas"
                                  + (f", {d['sueltos']} cosas a mano" if d["sueltos"] else "")
                                  + (f" · última {d['ultima']}" if d["ultima"] else ""))
                lineas.append(f"{f['nombre']}: " + " | ".join(partes)
                              + (f" · {f['notas']} nota(s) abierta(s)" if f["notas"] else ""))
            return "\n".join(lineas)

        @mcp.tool(description="Una cara de un dibujo para seguir dibujando: sus piezas escritas como trazo, dónde "
                              "está cada una, sus últimas puntadas y sus notas abiertas. cara: croquis o plano "
                              "(vacío: las que haya).")
        def leer_dibujo(nombre: str, cara: str = "") -> str:
            try:
                que_caras = [cara] if cara else dibujos.caras(nombre)
                if not que_caras:
                    return f"no hay ningún dibujo «{nombre}»; `dibujos` dice cuáles hay"
                partes = []
                for c in que_caras:
                    if not dibujos.ruta(nombre, c).is_file():
                        partes.append(f"# «{nombre}» no tiene {c} todavía")
                        continue
                    historia = dibujos.historia(nombre, c, 8)
                    partes.append(dibujos.describir(nombre, c) + "\n# puntadas\n"
                                  + ("\n".join(f"#   {p}" for p in historia) or "#   (ninguna)"))
                notas = mesa.notas(nombre, abiertas=True, que="dibujo")
                partes.append("# notas abiertas en el cuaderno\n" + ("\n".join(f"#   {n}" for n in reversed(notas))
                                                                      or "#   (ninguna)"))
                return "\n\n".join(partes)
            except Rechazo as e:
                return str(e)

        @mcp.tool(description="Una puntada de dibujo: aplica un trazo a una cara (croquis o plano) y devuelve la "
                              "imagen de cómo quedó y la revisión. Si el trazo tiene errores vuelven con su renglón "
                              "y su arreglo, y no cambia nada. Si el dibujo no existe, lo crea. autor: quién sos "
                              f"(claude, kiro, codex, {FIRMA}); nota: por qué, en una línea.", structured_output=False)
        async def dibujar(nombre: str, cara: str, trazo: str, autor: str, nota: str = "") -> list:
            try:
                t = await asyncio.to_thread(dibujos.dibujar, nombre, cara, trazo, autor, nota)
            except ErroresDeTrazo as e:
                return [f"el trazo no entró ({len(e.errores)} error(es)); el dibujo quedó como estaba:\n{e}"]
            except Rechazo as e:
                return [str(e)]
            texto = (f"entró: {cara} de «{nombre}», puntada {t.puntada}\n{t.cambios.contar()}\n"
                     f"{ojos.describir(t.avisos, cara)}\n"
                     f"para verlo: {self.url}/d/{nombre}")
            return await self._con_imagen(nombre, cara, t.puntada.n, t.avisos, texto)

        @mcp.tool(description=f"Pone un dibujo en el Drive de {PERSONA} (o lo saca, con poner=false): el plano queda "
                              "como <nombre>.drawio en la carpeta «Taller» y se mantiene igual en las dos direcciones; "
                              "otros lo editan con draw.io (app.diagrams.net). Devuelve el link para abrirlo.")
        def en_drive(nombre: str, poner: bool = True) -> str:
            try:
                if not poner:
                    self.replica.sacar(nombre)
                    return f"«{nombre}» ya no se replica en Drive (la copia que hay allá queda como estaba)"
                e = self.replica.poner(nombre)
            except SinDrive as error:
                return str(error)
            return (f"«{nombre}» va a Drive ({e.estado}); en unos segundos está en la carpeta Taller"
                    + (f": {e.link}" if e.link else ""))

        @mcp.tool(description="Pone un dibujo en Confluence como pizarra (whiteboard), la tercera cara: sale del plano "
                              "y se mantiene igual a él (o deja de replicarla, con poner=false). donde: vacío = el "
                              f"espacio personal de {PERSONA}; o el link de una página, carpeta o espacio de Confluence. "
                              f"privada=true: solo la ve {PERSONA} hasta que la comparta. Devuelve cómo está y el link.")
        def en_confluence(nombre: str, poner: bool = True, donde: str = "", titulo: str = "",
                          privada: bool = True) -> str:
            from .pizarra import desde_plano
            try:
                if not poner:
                    self.pizarras.sacar(nombre)
                    return f"«{nombre}» ya no se replica en Confluence (la pizarra que hay allá queda como estaba)"
                e = self.pizarras.poner(nombre, donde, titulo, privada)
            except SinConfluence as error:
                return str(error)
            plano = self.dibujos.leer_bytes(nombre, "plano")
            avisos = desde_plano(plano).avisos if plano else []
            return (f"«{nombre}» va a Confluence ({e.estado}{': ' + e.error if e.error else ''})"
                    + (f": {e.url}" if e.url else "; en unos segundos está")
                    + (f"\nla vista: {self.url}/d/{nombre}?cara=pizarra" )
                    + "".join(f"\naviso: {a}" for a in avisos))

        @mcp.tool(description="La imagen de una cara de un dibujo (la última puntada) con su revisión.",
                  structured_output=False)
        async def mirar(nombre: str, cara: str) -> list:
            try:
                if not dibujos.ruta(nombre, cara).is_file():
                    return [f"«{nombre}» no tiene {cara}; las caras que tiene: {', '.join(dibujos.caras(nombre)) or 'ninguna'}"]
                u = dibujos.ultima(nombre, cara)
                modelo = await asyncio.to_thread(dibujos.modelo, nombre, cara)
            except Rechazo as e:
                return [str(e)]
            avisos = ojos.revisar(modelo, cara)
            texto = (f"{cara} de «{nombre}»" + (f", puntada {u}" if u else "") + f"\n{ojos.describir(avisos, cara)}")
            return await self._con_imagen(nombre, cara, u.n if u else 0, avisos, texto)

        return mcp

    async def pintada(self, nombre: str, cara: str) -> Path | None:
        """La imagen de la última puntada de esa cara; si no está pintada, se pinta ahora."""
        u = self.dibujos.ultima(nombre, cara)
        if u is None or not self.dibujos.ruta(nombre, cara).is_file():
            return None
        vista = self.dibujos.vista(nombre, cara, u.n)
        if vista:
            return vista[0]
        try:
            png = await self.pintor.pintar(cara, self.dibujos.leer_bytes(nombre, cara) or b"")
        except NoPinta:
            previa = self.dibujos.ultima_vista(nombre, cara)
            return previa[1] if previa else None
        avisos = ojos.revisar(await asyncio.to_thread(self.dibujos.modelo, nombre, cara), cara)
        return self.dibujos.guardar_vista(nombre, cara, u.n, png, avisos)

    async def _con_imagen(self, nombre: str, cara: str, n: int, avisos: list[str], texto: str) -> list:
        """El texto y la imagen de esa puntada (pintada una sola vez); sin pintor, solo el texto."""
        vista = self.dibujos.vista(nombre, cara, n)
        if vista is None:
            try:
                png = await self.pintor.pintar(cara, self.dibujos.leer_bytes(nombre, cara) or b"")
            except NoPinta as e:
                return [texto + f"\n(no pude pintarlo: {e})"]
            ruta = self.dibujos.guardar_vista(nombre, cara, n, png, avisos)
        else:
            ruta = vista[0]
        return [texto, Image(path=ruta, format="png")]      # el objeto se guarda por su sha, sin extensión

    # ---------------------------------------------------------------- HTTP

    def app(self):
        mcp, mesa, cola = self.mcp, self.mesa, self.cola
        self.replica.arrancar()
        self.pizarras.arrancar()
        if self.bolsillo is not None:
            self.bolsillo.arrancar()

        @mcp.custom_route("/salud", methods=["GET"])
        async def salud(request: Request) -> Response:
            return PlainTextResponse("bien")

        @mcp.custom_route("/cola/siguiente", methods=["GET"])
        async def siguiente(request: Request) -> Response:
            obrero = request.query_params.get("obrero", "obrero")
            fin = time.monotonic() + min(float(request.query_params.get("espera", "30")), 60)
            while True:
                if await request.is_disconnected():          # el obrero se fue: no darle nada a nadie
                    return Response(status_code=204)
                t = cola.tomar(obrero)
                if t is not None:
                    return JSONResponse(t.para_el_obrero())
                if time.monotonic() >= fin:
                    return Response(status_code=204)
                await asyncio.sleep(0.5)

        @mcp.custom_route("/aguja/siguiente", methods=["GET"])
        async def aguja_siguiente(request: Request) -> Response:
            aguja = request.query_params.get("aguja", "aguja")
            puede = [p for p in request.query_params.get("puede", "").split(",") if p in AGENTES]
            fin = time.monotonic() + min(float(request.query_params.get("espera", "30")), 60)
            while True:
                self.vio_aguja(aguja, puede)
                if await request.is_disconnected():
                    return Response(status_code=204)
                m = self.tomar_mano(aguja, puede)
                if m is not None:
                    return JSONResponse(self.encargo(m))
                if time.monotonic() >= fin:
                    return Response(status_code=204)
                await asyncio.sleep(0.5)

        @mcp.custom_route("/manos/{id}/paso", methods=["POST"])
        async def mano_paso(request: Request) -> Response:
            cuerpo = await request.json()
            try:
                m = self.manos.paso(request.path_params["id"], str(cuerpo.get("paso", "")))
            except KeyError as e:
                return PlainTextResponse(str(e), status_code=404)
            except ValueError as e:
                return PlainTextResponse(str(e), status_code=409)
            self.vio_aguja(m.aguja)
            return JSONResponse(m.publica())

        @mcp.custom_route("/manos/{id}/fin", methods=["POST"])
        async def mano_fin(request: Request) -> Response:
            cuerpo = await request.json()
            try:
                m = self.manos.terminar(request.path_params["id"], str(cuerpo.get("estado", "")),
                                        str(cuerpo.get("resumen") or ""), str(cuerpo.get("error") or ""))
            except KeyError as e:
                return PlainTextResponse(str(e), status_code=404)
            except ValueError as e:
                return PlainTextResponse(str(e), status_code=409)
            self.vio_aguja(m.aguja)
            return JSONResponse(m.publica())

        @mcp.custom_route("/manos/{id}/propuesta", methods=["POST"])
        async def mano_propuesta(request: Request) -> Response:
            """La aguja le deja algo a la persona: un encargo, unos bocetos, una pregunta.
            Un encargo que no cambia lo acordado entra ya aprobado (sigue el vigente)."""
            cuerpo = await request.json()
            try:
                m = self.manos.mano(request.path_params["id"])
                estado = str(cuerpo.get("estado") or "esperando")
                cambia = bool(cuerpo.get("cambia", True))
                if estado != "esperando" and not (cuerpo.get("tipo") == "encargo" and estado == "aprobada" and not cambia):
                    raise ValueError("una propuesta espera su respuesta; solo un encargo que no cambia nada entra aprobado")
                pr = self.propuestas.proponer(m.trama, m.id, str(cuerpo.get("tipo", "")), str(cuerpo.get("texto", "")),
                                              [int(n) for n in cuerpo.get("notas", [])], cambia=cambia, estado=estado,
                                              respuesta="sigue el encargo vigente" if estado == "aprobada" else None)
            except KeyError as e:
                return PlainTextResponse(str(e), status_code=404)
            except (ValueError, TypeError) as e:
                return PlainTextResponse(str(e), status_code=409)
            self.vio_aguja(m.aguja)
            return JSONResponse(pr.publica())

        @mcp.custom_route("/manos/{id}/boceto", methods=["POST"])
        async def mano_boceto(request: Request) -> Response:
            """Un boceto de la aguja: se evalúa como la trama de la mano, sin tocarla, y
            se teje en modo boceto (los cuadros y la revisión, sin video)."""
            cuerpo = await request.json()
            try:
                m = self.manos.mano(request.path_params["id"])
            except KeyError as e:
                return PlainTextResponse(str(e), status_code=404)
            try:
                archivos = mesa.instantanea_de_texto(m.trama, str(cuerpo.get("texto", "")))
            except ErroresDeTrama as e:
                return JSONResponse({"errores": "\n".join(f"  {err}" for err in e.errores)})
            except Rechazo as e:
                return JSONResponse({"errores": str(e)})
            t = cola.encolar(m.trama, "boceto", archivos, str(cuerpo.get("autor") or m.quien))
            self.vio_aguja(m.aguja)
            return JSONResponse({"trabajo": t.id, "letra": cuerpo.get("letra")})

        @mcp.custom_route("/manos/{id}/fase", methods=["GET"])
        async def mano_fase(request: Request) -> Response:
            try:
                m = self.manos.mano(request.path_params["id"])
            except KeyError as e:
                return PlainTextResponse(str(e), status_code=404)
            return JSONResponse(self.fase(m.trama))

        @mcp.custom_route("/obrero/fuentes", methods=["POST"])
        async def obrero_fuentes(request: Request) -> Response:
            """El obrero cuenta qué letras tiene instaladas: son las que una trama puede nombrar."""
            cuerpo = await request.json()
            fuentes = sorted({str(f).strip() for f in cuerpo.get("fuentes", []) if str(f).strip()})[:2000]
            tmp = self._fuentes.with_name(".fuentes.json.llegando")
            tmp.write_text(json.dumps(fuentes, ensure_ascii=False))
            tmp.replace(self._fuentes)
            return JSONResponse({"fuentes": len(fuentes)})

        @mcp.custom_route("/objetos/{sha}", methods=["GET"])
        async def objeto(request: Request) -> Response:
            try:
                return FileResponse(mesa.objeto(request.path_params["sha"]))
            except Rechazo as e:
                return PlainTextResponse(str(e), status_code=404)

        @mcp.custom_route("/trabajos/{id}/{archivo}", methods=["GET", "PUT"])
        async def archivo_de_trabajo(request: Request) -> Response:
            id, archivo = request.path_params["id"], request.path_params["archivo"]
            if archivo not in ARCHIVOS_DE_TEJIDO:
                return PlainTextResponse(f"un tejido tiene {', '.join(ARCHIVOS_DE_TEJIDO)}", status_code=404)
            try:
                t = cola.trabajo(id)
            except KeyError as e:
                return PlainTextResponse(str(e), status_code=404)
            carpeta = cola.carpeta(t.id)
            ruta = carpeta / archivo
            if request.method == "GET":
                return FileResponse(ruta) if ruta.is_file() else PlainTextResponse("todavía no", status_code=404)
            if t.estado != "tejiendo":
                return PlainTextResponse(f"el trabajo está «{t.estado}»", status_code=409)
            carpeta.mkdir(parents=True, exist_ok=True)
            tmp = ruta.with_name(f".{archivo}.llegando")
            with tmp.open("wb") as f:
                async for trozo in request.stream():
                    f.write(trozo)
            tmp.replace(ruta)
            return PlainTextResponse("guardado")

        @mcp.custom_route("/trabajos/{id}/fin", methods=["POST"])
        async def fin_de_trabajo(request: Request) -> Response:
            cuerpo = await request.json()
            try:
                t = cola.terminar(request.path_params["id"], revision=cuerpo.get("revision"), error=cuerpo.get("error"))
            except KeyError as e:
                return PlainTextResponse(str(e), status_code=404)
            except ValueError as e:
                return PlainTextResponse(str(e), status_code=409)
            return JSONResponse(t.publico())

        @mcp.custom_route("/trabajos/{id}", methods=["GET"])
        async def ver_trabajo(request: Request) -> Response:
            try:
                return JSONResponse(cola.trabajo(request.path_params["id"]).publico())
            except KeyError as e:
                return PlainTextResponse(str(e), status_code=404)

        @mcp.custom_route("/tramas/{nombre}/ultimo", methods=["GET"])
        async def ultimo(request: Request) -> Response:
            modo = request.query_params.get("modo", "vista")
            t = cola.ultimo(request.path_params["nombre"], modo)
            return JSONResponse(t.publico()) if t else PlainTextResponse(f"no hay {modo} lista de esa trama", status_code=404)

        @mcp.custom_route("/editores/{ruta:path}", methods=["GET"])
        async def editores(request: Request) -> Response:
            base = self.editores.resolve()
            ruta = (base / request.path_params["ruta"]).resolve()
            if ruta.is_dir():
                ruta = ruta / "index.html"
            if not ruta.is_relative_to(base) or not ruta.is_file():
                return PlainTextResponse("no está (¿armaste los editores? make editores)", status_code=404)
            return FileResponse(ruta, headers={
                "Cache-Control": "public, max-age=3600",
                # nada de afuera: ni letras de un CDN ni servicios de draw.io
                "Content-Security-Policy": "default-src 'self' data: blob: 'unsafe-inline' 'unsafe-eval'; "
                                           "frame-ancestors 'self'"})

        @mcp.custom_route("/eventos", methods=["GET"])
        async def eventos(request: Request) -> Response:
            async def flujo():
                desde = desde_pedidos = desde_manos = desde_charla = desde_dibujos = desde_charlas = time.time()
                yield ": el taller escucha\n\n"
                while not await request.is_disconnected():
                    for t in cola.terminados_desde(desde):
                        desde = max(desde, t.terminado or desde)
                        datos = {"id": t.id, "trama": t.trama, "modo": t.modo, "estado": t.estado, "autor": t.autor,
                                 "no_pasa": fallas_del_trasluz(t.revision)}
                        yield f"event: tejido\ndata: {json.dumps(datos)}\n\n"
                    for m in self.manos.cambiadas_desde(desde_manos):
                        desde_manos = max(desde_manos, m.cambiada)
                        datos = {"id": m.id, "trama": m.trama, "estado": m.estado, "paso": m.paso, "quien": m.quien}
                        yield f"event: mano\ndata: {json.dumps(datos)}\n\n"
                    for pr in self.propuestas.cambiadas_desde(desde_charla):
                        desde_charla = max(desde_charla, pr.respondida or pr.fecha)
                        datos = {"id": pr.id, "trama": pr.trama, "tipo": pr.tipo, "estado": pr.estado}
                        yield f"event: propuesta\ndata: {json.dumps(datos)}\n\n"
                    for p in self.dibujos.puntadas_desde(desde_dibujos):
                        desde_dibujos = max(desde_dibujos, p.fecha)
                        datos = {"dibujo": p.nombre, "cara": p.que, "n": p.n, "autor": p.autor,
                                 "origen": self.dibujos.origenes.get((p.nombre, p.que))}
                        yield f"event: dibujo\ndata: {json.dumps(datos)}\n\n"
                    for c in self.charlas.cambiados_desde(desde_charlas):
                        desde_charlas = max(desde_charlas, c.cambiado)
                        datos = {"dibujo": c.dibujo, "id": c.id, "tipo": c.tipo, "estado": c.estado}
                        yield f"event: charla\ndata: {json.dumps(datos)}\n\n"
                    for cuando, datos in [p for p in self.pedidos if p[0] > desde_pedidos]:
                        desde_pedidos = max(desde_pedidos, cuando)
                        yield f"event: mostrar\ndata: {json.dumps(datos)}\n\n"
                    yield ": sigo\n\n" if int(time.time()) % 15 == 0 else ""
                    await asyncio.sleep(1)
            return StreamingResponse(flujo(), media_type="text/event-stream",
                                     headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

        from .vidriera import montar
        montar(self)
        montar_charlas(self)

        seguridad = TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=["127.0.0.1:*", "localhost:*", *self.hosts, *(f"{h}:*" for h in self.hosts)],
            allowed_origins=["http://127.0.0.1:*", "http://localhost:*", *(f"https://{h}" for h in self.hosts)],
        )
        return ConToken(mcp.streamable_http_app(transport_security=seguridad, stateless_http=True), self.token)


ABIERTAS = ("/salud", "/entrar", "/drive/vuelta")   # la vuelta de Google llega sin cookie (SameSite)
COOKIE = "taller"


def valor_de_cookie(token: str) -> str:
    """Lo que guarda el navegador: derivado del token, nunca el token mismo."""
    return hmac.new(token.encode(), b"la vidriera del taller", "sha256").hexdigest()


class ConToken:
    """Toda la app detrás del token (comparado en tiempo constante): por el
    encabezado Authorization (agentes, obrero, vidriera) o por la cookie que
    deja /entrar (el navegador). /salud y /entrar quedan abiertas; un navegador
    sin cookie va a /entrar."""

    def __init__(self, app, token: str):
        if len(token) < 24:
            raise ValueError("el token del taller tiene que tener al menos 24 caracteres")
        self.app = app
        self.esperado = f"Bearer {token}".encode()
        self.cookie = valor_de_cookie(token).encode()

    def _cookie(self, encabezados: dict) -> bytes:
        for parte in encabezados.get(b"cookie", b"").split(b";"):
            nombre, _, valor = parte.strip().partition(b"=")
            if nombre == COOKIE.encode():
                return valor
        return b""

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope.get("path") not in ABIERTAS \
                and not scope.get("path", "").startswith("/editores/"):
            h = dict(scope.get("headers") or [])
            if not (hmac.compare_digest(h.get(b"authorization", b""), self.esperado)
                    or hmac.compare_digest(self._cookie(h), self.cookie)):
                if scope.get("method") == "GET" and b"text/html" in h.get(b"accept", b""):
                    respuesta = Response(status_code=303, headers={"Location": "/entrar"})
                else:
                    respuesta = JSONResponse({"error": "falta el token del taller (Authorization: Bearer …)"},
                                             status_code=401)
                await respuesta(scope, receive, send)
                return
        await self.app(scope, receive, send)
