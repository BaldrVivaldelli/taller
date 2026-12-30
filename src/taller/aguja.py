"""La aguja: la pieza entre la página y Baldr.

El taller guarda, el telar teje, y la aguja cose: viene a buscar lo que quedó
en el cuaderno (una trama pedida, o notas abiertas) como el obrero viene a
buscar qué tejer, y se lo pasa a un agente por Baldr (`delegate_task`, por su
puerta MCP). El agente no toca el taller ni tiene su token: trabaja en una
carpeta con la trama, lo conversado y lo que hace falta saber, y solo puede
editar archivos (y buscar en la web). La aguja hace el resto.

Una trama no se adivina: se conversa. La mano hace lo que toca según la charla
(ver `propuestas`):

    entender → el agente escribe el ENCARGO (qué se pidió, qué quiere decir
               en imágenes, lo que se tiene que ver) y la persona lo aprueba;
    bocetos  → con un encargo nuevo, tres caminos distintos; la persona elige;
    escribir → rondas: el agente escribe (y dibuja lo que falta) → el taller
               valida → el telar teje una vista → la revisión mide contraste,
               costura y si cada capa se ve → el ojo (otro agente, que no lee
               la trama) mira los cuadros contra el encargo → si algo falla,
               otra ronda con lo que pasó.

En cualquier momento el agente puede preguntar en vez de adivinar: la mano
queda en espera hasta que la persona contesta en la página.
"""
from __future__ import annotations

import base64
import json
import os
import queue
import re
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import unicodedata
import urllib.error
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from .ajustes import PERSONA, con_nombre
from .manos import AGENTES, nombre_del_agente

ESPACIO = Path("~/.local/share/taller/aguja").expanduser()
OJO = Path("~/.local/share/taller/ojo").expanduser()
SABER = Path("~/.config/taller/saber").expanduser()
OFICIO = Path(__file__).with_name("oficio.md")
CORTO = {"claude": "claude", "codex": "codex", "kiro-cli": "kiro"}
WEB = "WebSearch,WebFetch"
LETRAS_DE_ARCHIVO = (".otf", ".ttf")
CUADROS = tuple(f"cuadro-{i}.png" for i in range(4))


class Parado(Exception):
    """Alguien paró lo que el agente estaba haciendo: lo que traiga se descarta."""


class Trabada(Exception):
    """La mano no puede seguir; el mensaje es lo que se ve en la página."""


@dataclass
class Fin:
    """Cómo terminó una mano: lista (notas resueltas) o en espera de una respuesta."""
    estado: str
    resumen: str
    vista: str | None = None


# ------------------------------------------------------------------ Baldr

class Baldr:
    """Baldr por sus puertas de siempre: la CLI para el estado y su servidor MCP
    (stdio) para delegar. Sin el SDK de MCP: es una conversación JSON-RPC de
    tres mensajes, y así el proceso hereda el entorno entero (credenciales de
    los agentes incluidas)."""

    def __init__(self, comando: str = "baldr-router", log: Path | None = None):
        self.comando = shutil.which(comando) or comando
        self.log = log

    @staticmethod
    def entorno() -> dict[str, str]:
        # Si la aguja corre dentro de una sesión de Claude Code o de un agente de
        # Baldr, sus variables no tienen que llegar a Baldr: lo frenarían por
        # reentrada o confundirían al Claude hijo.
        return {k: v for k, v in os.environ.items()
                if k != "CLAUDECODE" and not k.startswith(("CLAUDE_CODE_", "BALDR_ROUTER_"))}

    def _json(self, *args: str) -> dict:
        r = subprocess.run([self.comando, *args], capture_output=True, text=True, timeout=180, env=self.entorno())
        try:
            return json.loads(r.stdout)
        except json.JSONDecodeError:
            raise RuntimeError(f"baldr-router {' '.join(args)} no devolvió JSON: {(r.stderr or r.stdout).strip()[:300]}")

    def agentes(self) -> list[str]:
        """Los agentes que Baldr puede usar ahora: implementados, habilitados y con credencial."""
        d = self._json("provider-status")
        return [n for n, p in d.get("providers", {}).items()
                if n in AGENTES and p.get("ok") and p.get("enabled") is not False]

    def confia(self, espacio: Path) -> bool:
        return self._json("workspace-status", "--access", "write", str(espacio)).get("ok") is True

    def delegar(self, espacio: Path, tarea: str, criterios: str, archivos: list[str], contexto: str,
                agente: str, herramientas: str = "", espera_s: float = 45 * 60, perfil: str = "",
                parar=None) -> dict:
        """Una vuelta del agente. `perfil`: el perfil del lado del agente (Kiro: --agent).
        `parar`: se consulta cada pocos segundos; si dice que sí, se corta todo (Parado)."""
        argumentos = {"workspace_root": str(espacio), "task": tarea, "acceptance_criteria": criterios,
                      "relevant_files": archivos, "extra_context": contexto, "provider": agente}
        if herramientas:
            argumentos["tools"] = herramientas            # Claude: --allowed-tools (nadie aprueba permisos acá)
        if perfil:
            argumentos["agent"] = perfil
        errlog = self.log.open("ab") if self.log else subprocess.DEVNULL
        proc = subprocess.Popen([self.comando, "mcp"], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errlog,
                                env=self.entorno(), cwd=espacio, start_new_session=True)
        llegan: queue.Queue = queue.Queue()

        def leer():
            for linea in proc.stdout:
                llegan.put(linea)
            llegan.put(None)
        threading.Thread(target=leer, daemon=True).start()

        def mandar(mensaje: dict) -> None:
            proc.stdin.write(json.dumps(mensaje).encode() + b"\n")
            proc.stdin.flush()

        def esperar(id: int, hasta: float) -> dict:
            mirado = time.monotonic()
            while True:
                restante = hasta - time.monotonic()
                if restante <= 0:
                    raise TimeoutError(f"Baldr no contestó en {espera_s / 60:.0f} min")
                if parar is not None and time.monotonic() - mirado >= 3:
                    mirado = time.monotonic()
                    if parar():
                        raise Parado(f"{PERSONA} lo paró")
                try:
                    linea = llegan.get(timeout=min(restante, 3) if parar is not None else restante)
                except queue.Empty:
                    continue
                if linea is None:
                    raise ConnectionError("baldr-router mcp se cerró sin contestar")
                try:
                    m = json.loads(linea)
                except json.JSONDecodeError:
                    continue
                if "method" in m and "id" in m:              # un pedido de Baldr (ping): se contesta
                    mandar({"jsonrpc": "2.0", "id": m["id"], "result": {}} if m["method"] == "ping" else
                           {"jsonrpc": "2.0", "id": m["id"], "error": {"code": -32601, "message": "la aguja no sabe"}})
                elif m.get("id") == id:
                    return m

        try:
            mandar({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                    "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                               "clientInfo": {"name": "taller-aguja", "version": "0.2"}}})
            esperar(1, time.monotonic() + 120)
            mandar({"jsonrpc": "2.0", "method": "notifications/initialized"})
            mandar({"jsonrpc": "2.0", "id": 2, "method": "tools/call",
                    "params": {"name": "delegate_task", "arguments": argumentos}})
            respuesta = esperar(2, time.monotonic() + espera_s)
        finally:
            try:
                proc.stdin.close()
                proc.wait(timeout=1 if sys.exc_info()[0] is Parado else 10)
            except (subprocess.TimeoutExpired, OSError):
                try:
                    os.killpg(proc.pid, signal.SIGTERM)       # también el agente que Baldr lanzó
                except ProcessLookupError:
                    pass
            if errlog is not subprocess.DEVNULL:
                errlog.close()
        if "error" in respuesta:
            raise RuntimeError(f"Baldr: {respuesta['error'].get('message')}")
        resultado = respuesta["result"]
        textos = [c.get("text", "") for c in resultado.get("content", []) if c.get("type") == "text"]
        try:
            datos = json.loads(textos[0]) if textos else resultado.get("structuredContent") or {}
        except json.JSONDecodeError:
            datos = {"ok": False, "reason": textos[0]}
        if resultado.get("isError"):
            datos = {"ok": False, "reason": datos.get("reason") or " ".join(textos)}
        return datos


def informe(resultado: dict) -> dict:
    """El informe del agente dentro de lo que devuelve Baldr, esté donde esté."""
    for clave in ("final_report", "report", "structured_output", "result"):     # Baldr hoy: final_report
        if isinstance(resultado.get(clave), dict):
            return resultado[clave]
    return resultado


def resumen(resultado: dict) -> str:
    texto = str(informe(resultado).get("summary") or "").strip()
    return " ".join(texto.split())[:400]


def falla_de_baldr(resultado: dict) -> str | None:
    """Por qué Baldr no pudo correr al agente; None si corrió (bien o mal escrito, eso lo juzga el taller)."""
    if resultado.get("ok") is not False:
        return None
    error = resultado.get("error")
    detalle = (error.get("message") if isinstance(error, dict) else error) or resultado.get("reason") or "sin detalle"
    return str(detalle)[:1500]


# ------------------------------------------------------------------ lo que lee el agente

LEER = ("Leé antes que nada: {lista}. GUIA.md es el lenguaje entero y VOCABULARIO.md las formas y "
        "atributos exactos; LETRAS.md, las letras que hay.")

ENTENDER = con_nombre("""\
Antes de escribir nada, entendé qué pidió @persona para la trama «{trama}» (un fondo
animado en loop para su escritorio).

{leer}

Si el pedido nombra cosas que no conocés bien o que conviene mirar (una marca, una
obra, un estilo), buscalas en la web. A una obra se la reconoce por su estilo, por
cómo dibuja, más que por sus temas: la línea (contornos, grosor), las formas (filosas,
redondas), cómo usa el color (plano o degradé, sombras duras, cuán saturado), la
composición (perspectiva, escala, dónde pone el peso), cómo escribe un texto y cómo se
mueve (ritmo, cortes, impactos). Un motivo de la obra (una espiral, un taladro)
dibujado con el estilo de otra no la evoca. De una obra ajena no se copian personajes,
logos, emblemas, cuadros ni tipografías; su estilo sí se toma, con dibujos propios.

Después escribí ENCARGO.md, en castellano rioplatense, con estas secciones:

## Lo que pidió @persona
(resumido, fiel a sus palabras)
## Qué quiere decir en imágenes
(por cada referencia: su estilo, en esos términos, y sus motivos; y cómo se traduce
a un loop de fondo)
## La mezcla
(si hay más de una referencia: de cuál sale cada cosa (línea, formas, color,
composición, letra, movimiento) y por qué. Mezclar no es poner los motivos de una en
el estilo de la otra: cada una se tiene que reconocer por cómo se ve. El saber de una
marca son las reglas de sus piezas solas: en una mezcla su identidad no se toca (el
símbolo, sus colores), pero su estilo puede ceder. Si no está claro cuál lleva el
estilo, decí cuál recomendás y ponelo primero en «Lo que no sé». Con una sola
referencia: «una sola referencia».)
## La idea
(una o dos frases: el concepto del loop. Tiene que ser propio y concreto: «un
gradiente con partículas y un texto» no es una idea)
## Lo que se tiene que ver
(5 a 7 ítems concretos y verificables mirando cuadros: «un taladro en espiral que
ocupa un tercio del lienzo, arriba a la derecha, y gira», no «energía». Si hay mezcla,
también ítems del estilo de cada referencia, no solo de sus motivos: «todo lo dibujado
con contorno negro grueso y sombras duras»)
## Lo que no va
## Lo que no sé
(lo que quedó sin decidir; vacío si nada)

Si ENCARGO.md ya existe (lo que @persona aprobó antes) y lo nuevo cabe en él (un
ajuste: «más lento», «el rojo no se ve»), no lo cambies: dejalo exactamente como está.
Si hay algo que no podés decidir sin @persona y cambia todo, en vez de adivinar escribí
PREGUNTA.md con una sola pregunta corta (y, si sirve, de 2 a 4 opciones) y no escribas
ENCARGO.md. No escribas la trama todavía.
""")

BOCETOS = con_nombre("""\
@persona aprobó ENCARGO.md para la trama «{trama}». Ahora proponé tres caminos bien
distintos, para elegir uno: bocetos/a.trama, bocetos/b.trama y bocetos/c.trama, y
BOCETOS.md con un bloque por boceto:

## a) Un título corto
Una o dos líneas con la idea, para @persona.

{leer}

Los tres cumplen el encargo, pero no se parecen entre sí: cambiá el protagonista, la
composición, el movimiento y la letra (por ejemplo uno tipográfico, uno ilustrado
con dibujos propios y uno abstracto o geométrico; si el encargo pide otra cosa,
otros tres). Cada boceto es una trama entera que evalúa sola. Los dibujos (SVG)
van en la raíz de esta carpeta con el nombre de la trama adelante
({trama}-a-taladro.svg) y los bocetos los declaran así: adjunto taladro: {trama}-a-taladro.svg.
Del boceto elegido sale la trama.
{ronda}""")

ESCRIBIR = con_nombre("""\
{accion} la trama «{trama}»: el archivo {archivo} de esta carpeta. Es un fondo animado
en loop para el escritorio de @persona (una pantalla grande, que se mira de reojo durante horas).

El contrato es ENCARGO.md: lo que @persona aprobó. Cada ítem de «Lo que se tiene que
ver» tiene que VERSE en los cuadros tejidos. Después de tejer, otro agente (el ojo)
mira los cuadros sin leer tu trama y lo verifica punto por punto.

{leer}
{base}
Lo que el vocabulario no tiene, dibujalo: SVGs propios en esta carpeta, con el nombre
de la trama adelante ({trama}-taladro.svg), declarados en la trama como adjunto
(adjunto taladro: {trama}-taladro.svg). En la ronda siguiente ves cómo quedó cada uno
(el .png al lado). Las reglas de los dibujos están en OFICIO.md.

Si algo no se puede decidir sin @persona, escribí PREGUNTA.md con una pregunta corta
en vez de seguir.

Lo último que pidió en el cuaderno:
{notas}
{ronda}""")

CRITERIOS = {
    "entender": con_nombre("""\
- ENCARGO.md existe con sus siete secciones (o PREGUNTA.md, si no se podía decidir sin @persona).
- «Lo que se tiene que ver» tiene de 5 a 7 ítems concretos, verificables mirando cuadros.
- Si el pedido mezcla referencias, «La mezcla» dice de cuál sale cada cosa, y cada una se reconoce por su estilo en «Lo que se tiene que ver», no solo por sus motivos.
- No escribiste la trama ni cambiaste otros archivos.
- El summary de tu informe va en castellano rioplatense, en una línea: qué entendiste. @persona lo lee en el celular."""),
    "bocetos": """\
- bocetos/a.trama, b.trama y c.trama son tramas completas, distintas entre sí, y cada una cumple el encargo.
- BOCETOS.md tiene un título y una idea para cada una.
- Los dibujos, si hay, son SVG en la raíz con el nombre de la trama adelante.
- El summary de tu informe va en castellano rioplatense, en una línea: los tres caminos.""",
    "escribir": """\
- {archivo} es una trama completa que evalúa sin errores y cumple cada ítem de «Lo que se tiene que ver» de ENCARGO.md.
- Lo que la trama nombra se ve: ninguna capa de adorno que no se note.
- Los textos se leen (contraste) y el loop cierra sin que se note el salto.
- Cambiaste solamente {archivo} y tus dibujos ({trama}-*.svg).
- El summary de tu informe va en castellano rioplatense, en una línea: qué hiciste y por qué. Se muestra en la página como la nota de la puntada.""",
}

CONTEXTO = con_nombre("""\
- No podés correr comandos y no hace falta: el taller valida la trama, el telar teje una
  vista, la revisión mide el contraste de cada texto, la costura del loop y
  cuánto se ve cada capa, y el ojo mira. Si algo falla, recibís la tarea otra vez con lo
  que pasó en RONDA.md (y los cuadros: hoja.png y cuadro-0.png a cuadro-3.png).
- Podés buscar en la web (WebSearch, WebFetch) para entender una referencia.
- Otras tramas de la mesa, para leer o traer con `usar <nombre>`: {otras}.
- Adjuntos de la mesa (son los únicos que existen además de tus dibujos): {adjuntos}.{reservados}
- Hablá de @persona en tercera persona: lee tu summary desde el celular.""")

RESERVADOS = ("\n- Material reservado de una marca (vive solo en el telar: lo usás por nombre, no lo podés "
              "abrir ni copiar): {lista}.")

RONDA = {
    "errores": "La ronda anterior no entró al taller: la trama no evalúa. Corregí {archivo}.\n\n{detalle}",
    "vacia": "La ronda anterior dejó {archivo} vacío. Escribí la trama entera.",
    "dibujos": "Un dibujo no sirve como está. Corregilo (o no lo uses).\n\n{detalle}",
    "telar": "La trama entró pero el telar no pudo tejerla. Corregí {archivo} para que se pueda tejer.\n\n{detalle}",
    "revision": ("La vista se tejió pero la revisión marcó algo. Corregí {archivo}.\n\n{detalle}\n\n"
                 "hoja.png tiene 8 instantes de la vuelta (4x2, de izquierda a derecha y de arriba abajo); "
                 "cuadro-0.png a cuadro-3.png, cuatro instantes en grande."),
    "juicio": ("La vista se tejió y pasó la revisión, pero el ojo (que mira los cuadros contra ENCARGO.md "
               "sin leer tu trama) dice que no cumple. Esto escribió:\n\n{detalle}\n\nCorregí {archivo}. "
               "Mirá vos también hoja.png y cuadro-0.png a cuadro-3.png."),
    "bocetos": "Algunos bocetos no se pudieron tejer. Corregí solo esos.\n\n{detalle}",
}

OJO_TAREA = con_nombre("""\
Sos el ojo del taller. Otro agente escribió un fondo animado (un loop de escritorio)
para cumplir ENCARGO.md, lo que @persona aprobó. Vos no sabés cómo lo escribió y no
importa: juzgás solo lo que se ve.

1. Mirá cuadro-0.png a cuadro-3.png (cuatro instantes de la vuelta, a 1280 de ancho) y
   hoja.png (ocho instantes chicos, para ver el movimiento). REVISION.md tiene lo que se
   midió (contraste, costura, cuánto se ve cada capa).
2. Describí lo que ves, sin interpretar: formas, colores, dónde está cada cosa y de qué
   tamaño, qué cambia entre un instante y otro.
3. Para cada ítem de «Lo que se tiene que ver» del encargo decí sí, a medias o no, y por
   qué, señalando en qué cuadro. Revisá también «Lo que no va».
4. Escribí JUICIO.md: la primera línea exactamente «veredicto: va» o «veredicto: no va»;
   después lo que ves, los ítems uno por uno y, si no va, qué cambiar, concreto, para
   quien escribe.

Es «va» solo si cada ítem se ve. Un ítem «a medias» en lo principal del encargo es «no va».
""")

OJO_CRITERIOS = """\
- JUICIO.md existe y su primera línea es «veredicto: va» o «veredicto: no va».
- Cada ítem de «Lo que se tiene que ver» está juzgado, con el cuadro donde se ve (o no).
- No cambiaste ningún otro archivo.
- El summary va en castellano rioplatense, en una línea: el veredicto y por qué."""


def revision_mala(rev: dict | None) -> bool:
    """Lo que se arregla reescribiendo la trama. Del trasluz, sólo las fallas de la trama: las del telar (un
    pulso, un movimiento a tirones) no cambian por más rondas que se gasten."""
    if not rev:
        return False
    del_trasluz = ((rev.get("trasluz") or {}).get("fallas") or {}).get("trama")
    return (any(not c.get("ok") for c in rev.get("contraste", []))
            or not (rev.get("costura") or {}).get("ok", True)
            or any(not c.get("ok", True) for c in rev.get("capas", []))
            or bool(del_trasluz))


def _plano(texto: str) -> str:
    t = unicodedata.normalize("NFD", texto.lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


def saberes(carpeta: Path, textos: list[str]) -> dict[str, str]:
    """Los saberes (de marca, de oficio) que tocan a esta trama: cada archivo de
    `carpeta` empieza con «palabras: a, b, c» y entra si alguna aparece en lo pedido."""
    todo = _plano(" ".join(textos))
    hallados: dict[str, str] = {}
    for ruta in sorted(carpeta.glob("*.md")) if carpeta.is_dir() else []:
        texto = ruta.read_text(encoding="utf-8")
        primera, _, cuerpo = texto.partition("\n")
        if not primera.lower().startswith("palabras:"):
            continue
        palabras = [_plano(p.strip()) for p in primera.split(":", 1)[1].split(",") if p.strip()]
        if any(re.search(rf"(?<!\w){re.escape(p)}(?!\w)", todo) for p in palabras):
            hallados[ruta.stem] = cuerpo.lstrip()
    return hallados


def charla_md(trama: str, charla: list[dict]) -> str:
    lineas = [f"# La charla sobre «{trama}»", "",
              f"Todo lo conversado, de lo más viejo a lo más nuevo: las notas de {PERSONA} en el cuaderno y lo "
              "que la aguja le propuso, con lo que contestó.", ""]
    for c in charla:
        cuando = time.strftime("%d/%m %H:%M", time.localtime(c["cuando"]))
        cabeza = f"## {cuando} · {c['quien']} · {c['que']} {c['id']} ({c['estado']})"
        lineas += [cabeza, "", c["texto"].strip(), ""]
        if c.get("respuesta"):
            lineas += [f"→ {c['respuesta']}", ""]
    if not charla:
        lineas.append("(todavía nada)")
    return "\n".join(lineas) + "\n"


def letras_md(fuentes: list[str], adjuntos: list[str], reservados: list[str], otras=()) -> str:
    """Las letras que hay, para el agente. `otras`: las demás tramas de la mesa; si una es la
    biblioteca `letras`, se dice cómo usarla."""
    de_archivo = [a for a in adjuntos if a.lower().endswith(LETRAS_DE_ARCHIVO)]
    juntas = (" Las libres están juntas en la biblioteca `letras` (otras/letras.trama dice la voz "
              "de cada una): con `usar letras` se nombran directo." if "letras" in otras else "")
    lineas = ["# Las letras", "",
              "Una letra es una voz: elegila por lo que el texto tiene que decir, no por costumbre.", "",
              "## Instaladas en el telar", "",
              "Se nombran directo: `fuente: URW Gothic, 120 px`.", ""]
    lineas += [f"- {f}" for f in fuentes] or ["- (el telar todavía no dijo cuáles tiene)"]
    lineas += ["", "## En la mesa, como adjunto", "",
               "Se declaran y se nombran por el adjunto: `adjunto anton: Anton-Regular.ttf` y "
               "`fuente: anton, 160 px`." + juntas, ""]
    lineas += [f"- {a}" + (" (reservada de una marca: solo por nombre, con `usar` de su biblioteca)"
                            if a in reservados else "") for a in de_archivo] or ["- (ninguna)"]
    return "\n".join(lineas) + "\n"


def revisar_dibujo(ruta: Path) -> str | None:
    """Por qué un SVG del agente no sirve, o None. Un dibujo es un archivo
    cerrado: nada de scripts, objetos ajenos ni referencias afuera."""
    datos = ruta.read_bytes()
    if len(datos) > 512_000:
        return f"{ruta.name} pesa {len(datos) // 1024} KB; un dibujo va hasta 500 KB"
    try:
        raiz = ET.fromstring(datos)
    except ET.ParseError as e:
        return f"{ruta.name} no es un SVG que se pueda leer: {e}"
    if not raiz.tag.endswith("svg"):
        return f"{ruta.name} no empieza con <svg>"
    texto = datos.decode("utf-8", "replace").lower()
    for prohibido in ("<script", "<foreignobject", "<image", "<iframe", "<use href=\"http", "@import"):
        if prohibido in texto:
            return f"{ruta.name} tiene {prohibido.strip('<')}: un dibujo es solo formas"
    for ref in re.findall(r'(?:xlink:)?href\s*=\s*["\']([^"\']*)', texto) + re.findall(r"url\(\s*['\"]?([^)'\"]*)", texto):
        if ref and not ref.startswith("#"):
            return f"{ruta.name} apunta afuera ({ref[:60]}): todo va dentro del SVG"
    return None


def dibujar_vista_previa(ruta: Path) -> str | None:
    """El dibujo como PNG al lado, para que el agente lo vea en la ronda siguiente."""
    if shutil.which("rsvg-convert") is None:
        return None
    r = subprocess.run(["rsvg-convert", "-w", "1024", "-b", "#808080", "-o", str(ruta.with_suffix(".png")), str(ruta)],
                       capture_output=True, text=True, timeout=60)
    return None if r.returncode == 0 else f"{ruta.name}: rsvg no lo pudo dibujar: {r.stderr.strip()[:300]}"


def veredicto(juicio: str) -> bool | None:
    m = re.match(r"\s*veredicto:\s*(va|no va)\b", _plano(juicio))
    return None if not m else m.group(1) == "va"


# ------------------------------------------------------------------ la aguja

class Aguja:
    def __init__(self, cliente, baldr: Baldr, espacio: Path = ESPACIO, nombre: str | None = None,
                 con: str | None = None, rondas: int = 5, ojo: str | None = "claude", espacio_ojo: Path = OJO,
                 saber: Path = SABER, rondas_bocetos: int = 3, espera_telar_s: float = 20 * 60,
                 charla: bool = True, espacio_charla: Path | None = None, bolsillo: str | None = None,
                 espacio_bolsillo: Path | None = None):
        self.cliente = cliente
        self.con_charla = charla
        self.espacio_charla = espacio_charla
        self.bolsillo = bolsillo                 # la URL del bolsillo (el taller en la laptop), o None
        self.espacio_bolsillo = espacio_bolsillo
        self.baldr = baldr
        self.espacio = Path(espacio)
        self.espacio_ojo = Path(espacio_ojo)
        self.nombre = nombre or f"aguja@{socket.gethostname()}"
        self.con = con
        self.rondas = max(1, rondas)
        self.rondas_bocetos = max(1, rondas_bocetos)
        self.ojo = ojo
        self.saber = Path(saber)
        self.espera_telar_s = espera_telar_s
        self._agentes: list[str] = []
        self._agentes_visto = 0.0
        self._saberes: dict[str, str] = {}

    def log(self, texto: str) -> None:
        print(f"aguja: {texto}", flush=True)

    # ---------------------------------------------------------------- arrancar

    def agentes(self) -> list[str]:
        """Los que ofrece, el elegido primero; Baldr se consulta cada 10 minutos."""
        if time.monotonic() - self._agentes_visto > 600 or not self._agentes:
            hay = self.baldr.agentes()
            preferido = self.con if self.con in hay else ("claude" if "claude" in hay else None)
            self._agentes = ([preferido] if preferido else []) + [a for a in hay if a != preferido]
            self._agentes_visto = time.monotonic()
        return self._agentes

    def charlas(self) -> list:
        """Las charlas que atiende: la del taller de casa y, si hay, la del bolsillo."""
        if not self.con_charla:
            return []
        from .aguja_charla import ESPACIO, ESPACIO_BOLSILLO, CharlaDeLaAguja
        hay = [CharlaDeLaAguja(self.cliente, self.baldr, self.nombre, self.espacio_charla or ESPACIO, log=self.log)]
        if self.bolsillo and self.bolsillo.rstrip("/") != self.cliente.url.rstrip("/"):
            de_bolsillo = type(self.cliente)(self.bolsillo, self.cliente.token)
            hay.append(CharlaDeLaAguja(de_bolsillo, self.baldr, self.nombre,
                                       self.espacio_bolsillo or ESPACIO_BOLSILLO, log=self.log, donde="bolsillo"))
        return hay

    def preparar_espacio(self, espacio: Path | None = None) -> None:
        espacio = espacio or self.espacio
        espacio.mkdir(parents=True, exist_ok=True)
        if not (espacio / ".git").exists():
            self._git(espacio, "init", "-q")
        excluir = espacio / ".git" / "info" / "exclude"         # los cuadros no van a la historia: pesan
        if "*.png" not in (excluir.read_text() if excluir.exists() else ""):
            excluir.parent.mkdir(parents=True, exist_ok=True)
            with excluir.open("a") as f:
                f.write("\n*.png\n")

    def _git(self, espacio: Path, *args: str) -> None:
        subprocess.run(["git", "-c", "user.name=aguja", "-c", "user.email=aguja@taller", *args],
                       cwd=espacio, check=True, capture_output=True)

    def _vaciar(self, espacio: Path) -> None:
        self.preparar_espacio(espacio)
        for p in espacio.iterdir():
            if p.name != ".git":
                shutil.rmtree(p) if p.is_dir() else p.unlink()

    # ---------------------------------------------------------------- el taller

    def siguiente(self, espera: int = 30) -> dict | None:
        puede = ",".join(self.agentes())
        return self.cliente.json("GET", f"/aguja/siguiente?aguja={self.nombre}&puede={puede}&espera={espera}")

    def paso(self, mano: str, texto: str) -> None:
        self.log(texto)
        self.cliente.json("POST", f"/manos/{mano}/paso", {"paso": texto})

    def terminar(self, mano: str, estado: str, resumen: str = "", error: str = "") -> None:
        self.cliente.json("POST", f"/manos/{mano}/fin", {"estado": estado, "resumen": resumen, "error": error})

    def proponer(self, mano: str, tipo: str, texto: str, notas: list[int], cambia: bool = True,
                 estado: str = "esperando") -> dict:
        return self.cliente.json("POST", f"/manos/{mano}/propuesta",
                                 {"tipo": tipo, "texto": texto, "notas": notas, "cambia": cambia, "estado": estado})

    def esperar_trabajo(self, id: str) -> dict:
        fin = time.monotonic() + self.espera_telar_s
        while time.monotonic() < fin:
            t = self.cliente.json("GET", f"/trabajos/{id}")
            if t["estado"] in ("listo", "falló"):
                return t
            time.sleep(2)
        return {"estado": "falló", "id": id,
                "error": f"el telar no lo terminó en {self.espera_telar_s / 60:.0f} min (¿está prendida su máquina?)"}

    def tejer(self, trama: str, autor: str) -> dict:
        respuesta = self.cliente.llamar("tejer", nombre=trama, modo="vista", autor=autor)
        m = re.search(r"trabajo (\S+) \(", respuesta)
        if not m:
            return {"estado": "falló", "error": respuesta}
        return self.esperar_trabajo(m.group(1))

    def bajar_cuadros(self, trabajo: str, destino: Path) -> None:
        for archivo in ("hoja.png", *CUADROS):
            try:
                self.cliente.bajar(f"/trabajos/{trabajo}/{archivo}", destino / archivo)
            except (urllib.error.URLError, OSError):
                (destino / archivo).unlink(missing_ok=True)

    # ---------------------------------------------------------------- coser

    def correr(self, una_vez: bool = False) -> int:
        self.preparar_espacio()
        for espacio in [self.espacio] + ([self.espacio_ojo] if self.ojo else []):
            self.preparar_espacio(espacio)
            if not self.baldr.confia(espacio):
                self.log(f"Baldr no confía en {espacio}; una vez: baldr-router trust-workspace {espacio}")
                return 2
        if not self.agentes():
            self.log("Baldr no tiene ningún agente habilitado (baldr-router provider-status)")
            return 2
        for charla in self.charlas():           # la charla de los dibujos, en su hilo: no espera a las tramas
            charla.arrancar()
        self.log(f"atenta en {self.cliente.url} como {self.nombre}; escriben "
                 + ", ".join(nombre_del_agente(a) for a in self.agentes())
                 + (f"; mira {nombre_del_agente(self.ojo)}" if self.ojo else "; sin ojo"))
        ultimo_error, desde = None, 0.0
        while True:
            try:
                encargo = self.siguiente()
                if ultimo_error:
                    self.log("el taller volvió")
                ultimo_error = None
            except (urllib.error.URLError, TimeoutError, ConnectionError, RuntimeError, OSError) as e:
                if str(e) != ultimo_error or time.monotonic() - desde > 600:
                    self.log(f"no llego al taller ({e}); sigo intentando")
                    ultimo_error, desde = str(e), time.monotonic()
                time.sleep(10)
                continue
            if encargo:
                self.coser(encargo)
                if una_vez:
                    return 0

    def coser(self, encargo: dict) -> str:
        """Una mano entera; devuelve cómo terminó (lista, espera o trabada)."""
        mano, trama, quien = encargo["mano"]["id"], encargo["trama"], encargo["mano"]["quien"]
        self.log(f"tomo {trama} ({len(encargo['notas'])} nota(s), {encargo.get('fase', {}).get('fase', 'escribir')}) "
                 f"para {nombre_del_agente(quien)}")
        try:
            fin = self._coser(encargo)
        except (Trabada, Exception, SystemExit) as e:
            motivo = str(e) if isinstance(e, Trabada) else f"{type(e).__name__}: {e}"
            self.log(f"{trama} trabada: {motivo.splitlines()[0] if motivo else ''}")
            try:
                self.terminar(mano, "trabada", error=motivo)
            except Exception as e2:                      # el taller se cayó: la mano se suelta sola
                self.log(f"no pude avisar que se trabó ({e2})")
            return "trabada"
        if fin.estado == "espera":
            self.terminar(mano, "espera", resumen=fin.resumen)
            self.log(f"{trama} espera a {PERSONA}: {fin.resumen}")
            return "espera"
        autor = f"{CORTO.get(quien, quien)} (aguja)"
        como = f"{fin.resumen} (vista {fin.vista})" if fin.vista else fin.resumen
        for n in encargo["notas"]:
            try:
                self.cliente.llamar("resolver", nota=n["id"], autor=autor, como=como)
            except (Exception, SystemExit) as e:
                self.log(f"no pude resolver la nota {n['id']} ({e})")
        self.terminar(mano, "lista", resumen=fin.resumen)
        self.log(f"{trama} lista: {fin.resumen}")
        return "lista"

    def _coser(self, encargo: dict) -> Fin:
        mano = encargo["mano"]["id"]
        fase = encargo.get("fase") or {"fase": "escribir", "encargo": None, "elegido": None}
        if fase["fase"] == "entender":
            fin = self._entender(encargo, fase)
            if fin is not None:
                return fin
            fase = self.cliente.json("GET", f"/manos/{mano}/fase")
        if fase["fase"] == "bocetos":
            return self._bocetos(encargo, fase)
        return self._escribir(encargo, fase)

    # ---------------------------------------------------------------- la carpeta del agente

    def _preparar(self, encargo: dict, fase: dict, texto: str | None = None) -> str:
        """La carpeta del agente, desde cero: la trama, lo conversado y lo que hace falta saber."""
        self._vaciar(self.espacio)
        trama = encargo["trama"]
        archivo = f"{trama}.trama"
        (self.espacio / archivo).write_text(encargo["texto"] if texto is None else texto, encoding="utf-8")
        e = self.espacio
        (e / "GUIA.md").write_text(self.cliente.llamar("guia"), encoding="utf-8")
        (e / "VOCABULARIO.md").write_text(self.cliente.llamar("vocabulario"), encoding="utf-8")
        (e / "OFICIO.md").write_text(OFICIO.read_text(encoding="utf-8"), encoding="utf-8")
        (e / "CHARLA.md").write_text(charla_md(trama, encargo.get("charla", [])), encoding="utf-8")
        (e / "LETRAS.md").write_text(letras_md(encargo.get("fuentes", []), encargo["adjuntos"],
                                               encargo.get("reservados", []), encargo.get("otras", ())),
                                     encoding="utf-8")
        if fase.get("encargo"):
            (e / "ENCARGO.md").write_text(fase["encargo"].strip() + "\n", encoding="utf-8")
        pedido = [trama, encargo.get("texto", ""), *(c["texto"] for c in encargo.get("charla", []))]
        self._saberes = saberes(self.saber, pedido)
        for nombre, cuerpo in self._saberes.items():
            (e / f"SABER-{nombre}.md").write_text(cuerpo, encoding="utf-8")
        otras = e / "otras"
        otras.mkdir()
        for nombre, t in encargo["otras"].items():
            (otras / f"{nombre}.trama").write_text(t, encoding="utf-8")
        return archivo

    def _leer(self, *primero: str) -> str:
        lista = [*primero, "CHARLA.md", "OFICIO.md", *(f"SABER-{n}.md" for n in self._saberes),
                 "GUIA.md", "VOCABULARIO.md", "LETRAS.md"]
        return LEER.format(lista=", ".join(a for a in dict.fromkeys(lista) if (self.espacio / a).exists()))

    def _contexto(self, encargo: dict) -> str:
        reservados = encargo.get("reservados", [])
        return CONTEXTO.format(
            otras=", ".join(f"otras/{n}.trama" for n in encargo["otras"]) or "ninguna",
            adjuntos=", ".join(a for a in encargo["adjuntos"] if a not in reservados) or "ninguno",
            reservados=RESERVADOS.format(lista=", ".join(reservados)) if reservados else "")

    def _archivos(self, *extra: str) -> list[str]:
        base = ["ENCARGO.md", "CHARLA.md", "OFICIO.md", *(f"SABER-{n}.md" for n in self._saberes),
                "GUIA.md", "VOCABULARIO.md", "LETRAS.md", *extra]
        return [a for a in dict.fromkeys(base) if (self.espacio / a).exists()]

    def _delegar(self, encargo: dict, tarea: str, criterios: str, archivos: list[str]) -> str:
        """Una vuelta del agente; devuelve su summary."""
        quien = encargo["mano"]["quien"]
        self._git(self.espacio, "add", "-A")
        self._git(self.espacio, "commit", "-q", "--allow-empty", "-m", f"{encargo['trama']}: {tarea.splitlines()[0][:60]}")
        resultado = self.baldr.delegar(self.espacio, tarea, criterios, archivos, self._contexto(encargo), quien,
                                       herramientas=WEB)
        if (falla := falla_de_baldr(resultado)) is not None:
            raise Trabada(f"Baldr no pudo correr a {nombre_del_agente(quien)}: {falla}")
        return resumen(resultado)

    def _pregunta(self, encargo: dict) -> Fin | None:
        """Si el agente dejó una pregunta, va a la página y la mano espera."""
        ruta = self.espacio / "PREGUNTA.md"
        if not ruta.exists() or not ruta.read_text(encoding="utf-8").strip():
            return None
        texto = ruta.read_text(encoding="utf-8").strip()
        self.proponer(encargo["mano"]["id"], "pregunta", texto, [n["id"] for n in encargo["notas"]])
        primera = next((l.strip("# ").strip() for l in texto.splitlines() if l.strip()), texto)
        return Fin("espera", f"le preguntó a {PERSONA}: {primera[:200]}")

    # ---------------------------------------------------------------- entender

    def _entender(self, encargo: dict, fase: dict) -> Fin | None:
        mano, trama, quien = encargo["mano"]["id"], encargo["trama"], encargo["mano"]["quien"]
        self._preparar(encargo, fase)
        self.paso(mano, f"{nombre_del_agente(quien)} entiende el pedido")
        dijo = self._delegar(encargo, ENTENDER.format(trama=trama, leer=self._leer("ENCARGO.md")),
                             CRITERIOS["entender"], self._archivos())
        if (fin := self._pregunta(encargo)) is not None:
            return fin
        ruta = self.espacio / "ENCARGO.md"
        nuevo = ruta.read_text(encoding="utf-8").strip() if ruta.exists() else ""
        if not nuevo:
            raise Trabada(f"{nombre_del_agente(quien)} no escribió el encargo ({dijo or 'sin explicación'})")
        notas = [n["id"] for n in encargo["notas"]]
        vigente = (fase.get("encargo") or "").strip()
        if vigente and " ".join(nuevo.split()) == " ".join(vigente.split()):
            self.proponer(mano, "encargo", vigente, notas, cambia=False, estado="aprobada")
            self.paso(mano, "lo nuevo cabe en el encargo aprobado: sigue")
            return None
        self.proponer(mano, "encargo", nuevo, notas)
        return Fin("espera", dijo or f"dejó el encargo para que {PERSONA} lo apruebe")

    # ---------------------------------------------------------------- bocetos

    def _bocetos(self, encargo: dict, fase: dict) -> Fin:
        mano, trama, quien = encargo["mano"]["id"], encargo["trama"], encargo["mano"]["quien"]
        autor = f"{CORTO.get(quien, quien)} (aguja)"
        self._preparar(encargo, fase)
        (self.espacio / "bocetos").mkdir()
        letras = ("a", "b", "c")
        trabajos: dict[str, str] = {}
        problema = ""
        for ronda in range(1, self.rondas_bocetos + 1):
            if problema:
                (self.espacio / "RONDA.md").write_text(RONDA["bocetos"].format(detalle=problema) + "\n", encoding="utf-8")
            self.paso(mano, f"bocetos, ronda {ronda}: {nombre_del_agente(quien)} dibuja tres caminos")
            tarea = BOCETOS.format(trama=trama, leer=self._leer("ENCARGO.md"),
                                   ronda="\nLeé RONDA.md antes que nada.\n" if problema else "")
            dijo = self._delegar(encargo, tarea, CRITERIOS["bocetos"], self._archivos(*(["RONDA.md"] if problema else [])))
            if (fin := self._pregunta(encargo)) is not None:
                return fin
            fallas = []
            if (err := self._subir_dibujos(trama, autor)) is not None:
                problema = err
                continue
            for letra in letras:
                if letra in trabajos:
                    continue
                ruta = self.espacio / "bocetos" / f"{letra}.trama"
                if not ruta.exists() or not ruta.read_text(encoding="utf-8").strip():
                    fallas.append(f"bocetos/{letra}.trama: falta")
                    continue
                r = self.cliente.json("POST", f"/manos/{mano}/boceto",
                                      {"letra": letra, "texto": ruta.read_text(encoding="utf-8"), "autor": autor})
                if r.get("errores"):
                    fallas.append(f"bocetos/{letra}.trama no evalúa:\n{r['errores']}")
                else:
                    trabajos[letra] = r["trabajo"]
            self.paso(mano, f"bocetos, ronda {ronda}: el telar teje {len(trabajos)}")
            for letra, id in list(trabajos.items()):
                t = self.esperar_trabajo(id)
                if t.get("estado") != "listo":
                    fallas.append(f"bocetos/{letra}.trama no se pudo tejer: {t.get('error')}")
                    del trabajos[letra]
                elif revision_mala(t.get("revision")):
                    from .puertas import describir_revision
                    fallas.append(f"bocetos/{letra}.trama: la revisión marcó algo:\n{describir_revision(t.get('revision'))}")
                    del trabajos[letra]
            if not fallas:
                ideas = leer_bocetos(self.espacio / "BOCETOS.md")
                bocetos = [{"letra": l, "titulo": ideas.get(l, ("", ""))[0] or f"camino {l}",
                            "idea": ideas.get(l, ("", ""))[1], "trabajo": trabajos[l],
                            "texto": (self.espacio / "bocetos" / f"{l}.trama").read_text(encoding="utf-8")}
                           for l in letras]
                self.proponer(mano, "bocetos", json.dumps(bocetos, ensure_ascii=False), [n["id"] for n in encargo["notas"]])
                return Fin("espera", dijo or f"dejó tres bocetos para que {PERSONA} elija")
            problema = "\n\n".join(fallas)
        raise Trabada(f"Se terminaron las {self.rondas_bocetos} rondas de bocetos sin tres que se tejan.\n\n{problema}")

    # ---------------------------------------------------------------- dibujos

    def _subir_dibujos(self, trama: str, autor: str) -> str | None:
        """Los SVG del agente, revisados, a la vista previa y a la mesa; o por qué no."""
        problemas = []
        for ruta in sorted(self.espacio.glob("*.svg")):
            if not ruta.name.startswith(f"{trama}-"):
                problemas.append(f"{ruta.name}: los dibujos van con el nombre de la trama adelante ({trama}-{ruta.name})")
                continue
            if (err := revisar_dibujo(ruta)) or (err := dibujar_vista_previa(ruta)):
                problemas.append(err)
                continue
            r = self.cliente.llamar("adjuntar", archivo=ruta.name,
                                    contenido_base64=base64.b64encode(ruta.read_bytes()).decode(), autor=autor,
                                    nota=f"un dibujo para {trama}", reemplazar=True)
            if not r.startswith("entró"):
                problemas.append(f"{ruta.name}: el taller no lo tomó: {r}")
        return "\n".join(problemas) or None

    # ---------------------------------------------------------------- escribir

    def _escribir(self, encargo: dict, fase: dict) -> Fin:
        mano, trama, quien = encargo["mano"]["id"], encargo["trama"], encargo["mano"]["quien"]
        quien_dice = nombre_del_agente(quien)
        autor = f"{CORTO.get(quien, quien)} (aguja)"
        elegido = fase.get("elegido")
        desde_boceto = bool(elegido) and (not encargo["existe"]
                                          or (encargo.get("ultima_puntada") or 0) < (fase.get("elegido_cuando") or 0))
        archivo = self._preparar(encargo, fase, texto=elegido["texto"] if desde_boceto else None)
        if desde_boceto:
            accion = "Escribí"
            base = (f"\n{archivo} ya tiene el boceto que {PERSONA} eligió («{elegido.get('titulo', '')}»: "
                    f"{elegido.get('idea', '')}). Partí de ahí y llevalo a la trama terminada.\n")
        elif encargo["existe"]:
            accion, base = "Corregí", ""
        else:
            accion, base = "Escribí", ""
        notas = "\n".join(f"- {n['texto']}  ({n['autor']}, {time.strftime('%d/%m %H:%M', time.localtime(n['fecha']))})"
                          for n in encargo["notas"]) or "- (nada nuevo)"
        problema: tuple[str, str] | None = None
        guardado, resumen_bueno, vista = None, "", None
        bueno: tuple[str, str, str] | None = None        # (texto, vista, resumen) de la última que pasó la revisión
        rechazo = ""

        for ronda in range(1, self.rondas + 1):
            extra = []
            if problema:
                (self.espacio / "RONDA.md").write_text(
                    RONDA[problema[0]].format(archivo=archivo, detalle=problema[1]) + "\n", encoding="utf-8")
                extra.append("RONDA.md")
            extra += [a for a in ("JUICIO.md", "hoja.png", *CUADROS) if (self.espacio / a).exists()]
            extra += [p.name for p in sorted(self.espacio.glob(f"{trama}-*.png"))]
            self.paso(mano, f"ronda {ronda}: {quien_dice} escribe")
            tarea = ESCRIBIR.format(accion=accion, trama=trama, archivo=archivo, base=base, notas=notas,
                                    leer=self._leer("ENCARGO.md", archivo),
                                    ronda=f"\nRonda {ronda}: leé RONDA.md antes que nada.\n" if problema else "")
            dijo = self._delegar(encargo, tarea, CRITERIOS["escribir"].format(archivo=archivo, trama=trama),
                                 self._archivos(archivo, *extra))
            if (fin := self._pregunta(encargo)) is not None:
                return fin
            texto = (self.espacio / archivo).read_text(encoding="utf-8")
            if not texto.strip():
                problema = ("vacia", "")
                continue
            if (err := self._subir_dibujos(trama, autor)) is not None:
                problema = ("dibujos", err)
                continue

            self.paso(mano, f"ronda {ronda}: el taller la valida")
            respuesta = self.cliente.llamar("escribir", nombre=trama, texto=texto, autor=autor,
                                            nota=dijo or f"ronda {ronda} de la aguja")
            if not respuesta.startswith("entró"):
                problema = ("errores", respuesta)
                continue
            guardado = texto
            resumen_bueno = dijo or resumen_bueno

            self.paso(mano, f"ronda {ronda}: el telar teje una vista")
            t = self.tejer(trama, autor)
            if t.get("estado") != "listo":
                problema = ("telar", str(t.get("error") or "sin detalle"))
                continue
            vista = t["id"]
            self.bajar_cuadros(vista, self.espacio)
            from .puertas import describir_revision
            detalle = describir_revision(t.get("revision"))
            if revision_mala(t.get("revision")):
                problema = ("revision", detalle)
                continue
            bueno = (texto, vista, resumen_bueno or "escrita, tejida y revisada")
            if not self.ojo:
                return Fin("lista", bueno[2], vista)
            self.paso(mano, f"ronda {ronda}: el ojo ({nombre_del_agente(self.ojo)}) mira la vista")
            va, juicio = self._mirar(fase.get("encargo") or "", detalle)
            (self.espacio / "JUICIO.md").write_text(juicio + "\n", encoding="utf-8")
            if va:
                self.paso(mano, f"ronda {ronda}: el ojo dice que va")
                return Fin("lista", bueno[2], vista)
            rechazo = juicio
            self.paso(mano, f"ronda {ronda}: el ojo dice que no va; otra ronda")
            problema = ("juicio", juicio)

        if bueno is not None:
            # Una versión pasó la revisión y lo que vino después no anduvo: queda la buena.
            texto_bueno, vista_buena, resumen_b = bueno
            if (guardado or "").strip() != texto_bueno.strip():
                self.cliente.llamar("escribir", nombre=trama, texto=texto_bueno, autor=autor,
                                    nota="vuelve a la versión que pasó la revisión: el cambio de después no anduvo")
            if rechazo:
                # pasó la revisión, pero no el encargo: queda escrita y las notas siguen abiertas
                raise Trabada(f"Se terminaron las {self.rondas} rondas y el ojo sigue diciendo que no cumple el "
                              f"encargo. Quedó la última versión que pasó la revisión (vista {vista_buena}).\n\n"
                              f"Lo último que dijo el ojo:\n{rechazo}")
            return Fin("lista", resumen_b, vista_buena)
        raise Trabada(f"Se terminaron las {self.rondas} rondas sin una trama que pase.\n\nLo último:\n"
                      + (RONDA[problema[0]].format(archivo=archivo, detalle=problema[1]) if problema else ""))

    # ---------------------------------------------------------------- el ojo

    def _mirar(self, encargo_texto: str, revision: str) -> tuple[bool, str]:
        """Otro agente mira los cuadros contra el encargo, sin la trama: (va, juicio)."""
        ojo = self.espacio_ojo
        self._vaciar(ojo)
        (ojo / "ENCARGO.md").write_text(encargo_texto.strip() + "\n", encoding="utf-8")
        (ojo / "REVISION.md").write_text("# Lo que midió la revisión\n\n" + revision + "\n", encoding="utf-8")
        vistos = []
        for a in ("hoja.png", *CUADROS):
            if (self.espacio / a).exists():
                shutil.copyfile(self.espacio / a, ojo / a)
                vistos.append(a)
        if not vistos:
            raise Trabada("el ojo no tiene cuadros que mirar: el telar no los entregó")
        self._git(ojo, "add", "-A")
        self._git(ojo, "commit", "-q", "--allow-empty", "-m", "a mirar")
        resultado = self.baldr.delegar(ojo, OJO_TAREA, OJO_CRITERIOS, ["ENCARGO.md", "REVISION.md", *vistos],
                                       "- No podés correr comandos ni hace falta: solo mirar y escribir JUICIO.md.",
                                       self.ojo)
        if (falla := falla_de_baldr(resultado)) is not None:
            raise Trabada(f"Baldr no pudo correr al ojo ({nombre_del_agente(self.ojo)}): {falla}")
        ruta = ojo / "JUICIO.md"
        juicio = ruta.read_text(encoding="utf-8").strip() if ruta.exists() else ""
        va = veredicto(juicio)
        if va is None:
            raise Trabada("el ojo no dejó un juicio con «veredicto: va» o «veredicto: no va»"
                          + (f": {resumen(resultado)}" if resumen(resultado) else ""))
        return va, juicio


def leer_bocetos(ruta: Path) -> dict[str, tuple[str, str]]:
    """BOCETOS.md → {letra: (título, idea)}."""
    if not ruta.exists():
        return {}
    ideas: dict[str, tuple[str, str]] = {}
    letra, titulo, cuerpo = None, "", []
    for linea in ruta.read_text(encoding="utf-8").splitlines() + ["## z) fin"]:
        m = re.match(r"\s*#+\s*([abc])\)\s*(.*)", linea, re.I)
        if m or linea == "## z) fin":
            if letra:
                ideas[letra] = (titulo.strip(), " ".join(" ".join(cuerpo).split()))
            if m:
                letra, titulo, cuerpo = m.group(1).lower(), m.group(2), []
            continue
        if letra:
            cuerpo.append(linea.strip())
    return ideas
