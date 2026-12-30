"""La pizarra: la tercera cara de un dibujo, una pizarra de Confluence.

El croquis y el plano se dibujan en el taller; la pizarra no. Es una pizarra
de Confluence (whiteboard) que sale del plano, y el plano ya tiene todo: lo
del trazo y, por el espejo, lo dibujado a mano en el croquis. Se escribe en el
SVG que entiende Confluence (`data-type`, `belongs-to`, `begins-at`…: la guía
de Atlassian para `createConfluenceWhiteboard`) y, aparte, una vista para el
navegador que se ve como va a quedar allá.

Lo que hace Confluence con lo que recibe (medido el 01/12/2026 con pizarras de
prueba, leyendo lo que guardó y su PNG):

- las formas (`process`, `database`) quedan de 220×160 y los rombos de
  260×190, centrados donde estaban; el texto adentro va de corrido (junta
  los renglones) en un ancho de 176 (208 en el rombo);
- las notas (sticky) quedan de 144 de ancho y crecen para abajo con el texto;
- la elipse conserva su ancho y crece de alto si el texto no entra;
- las formas de arquitectura (`cloud`, `user`) no existen en estas pizarras:
  la nube y la persona van como elipses;
- los colores van a su paleta (el más parecido) y algunos se pierden: el
  naranja claro queda blanco y el borde gris oscuro queda azul;
- si dos cosas se pisan, Confluence las corre a su manera.

Por eso el taller agranda las distancias del plano lo justo para que, con esas
medidas, nada se pise: así no corre nada y la vista es lo que se va a ver.

- caja → forma (`process`), rombo → `decision`, cilindro → `database`;
  círculo, nube y persona → elipse; texto → texto suelto; nota → sticky;
  grupo (contenedor) → sección; flecha → conector con su rótulo.
- Lo que la pizarra no tiene (trazos a mano, imágenes, líneas sin cajas en
  las puntas) no va: queda en los avisos.
"""
from __future__ import annotations

import colorsys
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from itertools import combinations
from xml.sax.saxutils import escape, quoteattr

from . import caras
from .dibujo import Rect, ancho_de

MARGEN = 100                      # dónde empieza el dibujo en la pizarra
TINTA = "#172b4d"                 # el texto (Confluence no tiene negro puro)
LINEA = "#5e6c84"                 # los conectores (Confluence los muestra #758195)
LINEA_SE_VE = "#758195"
LETRA = 15.47                     # la letra de Confluence en formas, notas y textos
RENGLON = 21.5
FORMA = (220, 160)
ROMBO = (260, 190)
NOTA = 144.31
TEXTO_EN = {"process": 176, "database": 176, "decision": 208}
AIRE = 48                         # la distancia mínima entre dos cosas
RELLENO_SECCION = 40              # de la sección a lo que tiene adentro
FUENTE = ("Atlassian Sans, ui-sans-serif, -apple-system, BlinkMacSystemFont, 'Segoe UI', Ubuntu, "
          "'Helvetica Neue', sans-serif")

# Las familias: (relleno, borde) que se mandan para formas y notas, y el relleno
# de las secciones. Son colores de la paleta de Atlassian que Confluence acepta.
FAMILIAS = {
    "gris":     ("#f1f2f4", "#758195", "#f1f2f4"),
    "azul":     ("#cce0ff", "#0055cc", "#e9f2ff"),
    "turquesa": ("#c8f4f9", "#206b74", "#e3fafc"),
    "verde":    ("#c7f8e3", "#216e4e", "#dffcf0"),
    "lima":     ("#d3f1a7", "#4c6b1f", "#efffd6"),
    "amarillo": ("#ffefae", "#7f5f01", "#fff7d6"),
    "naranja":  ("#fec176", "#db6e00", "#fff7d6"),   # el naranja claro, Confluence lo deja blanco
    "rojo":     ("#ffd2cc", "#ae2a19", "#ffedeb"),
    "rosa":     ("#fdd0ec", "#943d73", "#ffecf8"),
    "violeta":  ("#dfd8fd", "#5e4db2", "#f3f0ff"),
}
# Cómo los muestra Confluence (lo que guardó en las pruebas); lo que no está, igual.
SE_VE = {"#cce0ff": "#cfe1fd", "#0055cc": "#1558bc", "#c8f4f9": "#c6edfb", "#206b74": "#206a83",
         "#c7f8e3": "#baf3db", "#ffefae": "#fce4a6", "#fec176": "#fbd779", "#db6e00": "#e06c00",
         "#ffd2cc": "#ffd5d2", "#ae2a19": "#ae2e24", "#dfd8fd": "#eed7fc", "#5e4db2": "#803fa5",
         "#f1f2f4": "#f0f1f2", "#758195": "#7d818a", "#e9f2ff": "#e9f2fe", "#fff7d6": "#fff5db"}
# los rellenos de siempre de draw.io (los del plano del taller y los de su paleta)
DE_DRAWIO = {"#dae8fc": "azul", "#d5e8d4": "verde", "#fff2cc": "amarillo", "#ffe6cc": "naranja",
             "#f8cecc": "rojo", "#e1d5e7": "violeta", "#f5f5f5": "gris", "#fce4ec": "rosa"}
TONOS = (("rojo", 0), ("naranja", 30), ("amarillo", 50), ("lima", 85), ("verde", 150), ("turquesa", 185),
         ("azul", 215), ("violeta", 260), ("rosa", 325), ("rojo", 360))


def se_ve(color: str) -> str:
    return SE_VE.get(color, color)


def familia(color: str | None) -> str | None:
    """La familia de la pizarra para un color del plano (un nombre del taller o #RRGGBB); None = sin color."""
    if not color:
        return None
    color = color.strip().lower()
    if color in FAMILIAS:
        return color
    if color in DE_DRAWIO:
        return DE_DRAWIO[color]
    m = re.fullmatch(r"#([0-9a-f]{6})", color)
    if not m:
        return None
    r, g, b = (int(m.group(1)[i:i + 2], 16) / 255 for i in (0, 2, 4))
    h, s, v = colorsys.rgb_to_hsv(r, g, b)
    if v > 0.97 and s < 0.04:            # blanco: sin color
        return None
    if s < 0.12:
        return "gris"
    grados = h * 360
    return min(TONOS, key=lambda t: abs(t[1] - grados))[0]


@dataclass
class Elemento:
    id: str
    tipo: str                         # forma | elipse | nota | seccion | texto
    lugar: Rect
    texto: str = ""
    forma: str = "process"            # el data-shape de las formas
    familia: str | None = None
    en: str | None = None             # la sección que lo contiene (su id en la pizarra)

    @property
    def relleno(self) -> str:
        fam = FAMILIAS[self.familia or ("amarillo" if self.tipo == "nota" else "gris")]
        return fam[2] if self.tipo == "seccion" else fam[0]

    @property
    def borde(self) -> str:
        return FAMILIAS[self.familia or "gris"][1]

    @property
    def parrafo(self) -> str:
        """El texto de corrido, como lo deja Confluence en formas y notas."""
        return " ".join(_renglones(self.texto))


@dataclass
class Conector:
    id: str
    desde: str
    hasta: str
    texto: str
    puntos: list[tuple[float, float]]
    sale: str                         # left | right | top | bottom
    entra: str
    fin: bool = True                  # punta en el destino
    inicio: bool = False              # punta también en el origen


@dataclass
class Pizarra:
    elementos: list[Elemento] = field(default_factory=list)
    conectores: list[Conector] = field(default_factory=list)
    avisos: list[str] = field(default_factory=list)
    ancho: float = 0
    alto: float = 0
    escala: tuple[float, float] = (1.0, 1.0)

    def svg(self) -> str:
        return para_confluence(self)

    def vista(self) -> str:
        return para_el_navegador(self)


# ================================================================ leer el plano

def _id(cid: str, usados: set[str]) -> str:
    """Un id de la pizarra para una celda del plano: letras, números, - y _, y que empiece con letra."""
    base = re.sub(r"[^A-Za-z0-9_-]+", "-", cid.removeprefix(caras.PREFIJO)).strip("-") or "pieza"
    if not base[0].isalpha():
        base = f"c-{base}"
    nuevo, n = base, 2
    while nuevo in usados:
        nuevo, n = f"{base}-{n}", n + 1
    usados.add(nuevo)
    return nuevo


def _clase(e: dict[str, str]) -> tuple[str, str] | None:
    """(tipo, forma) de una celda según su estilo; None si la pizarra no la tiene."""
    forma = e.get("shape", "")
    if e.get("tallertipo") == "grupo" or e.get("container") == "1" or "swimlane" in e or forma == "swimlane":
        return "seccion", ""
    if e.get("tallertipo") == "nota" or forma == "note":
        return "nota", ""
    if e.get("tallerforma") == "texto" or "text" in e:
        return "texto", ""
    if forma == "image" or "image" in e or forma in ("line", "partialRectangle") or "line" in e:
        return None
    if "rhombus" in e or forma == "rhombus":
        return "forma", "decision"
    if forma.startswith("cylinder") or "cylinder" in e:
        return "forma", "database"
    if forma == "umlActor" or e.get("tallerforma") == "persona":
        return "elipse", "persona"
    if "ellipse" in e or forma in ("ellipse", "cloud") or "doubleEllipse" in e:
        return "elipse", ""
    return "forma", "process"


def desde_plano(datos: bytes | str) -> Pizarra:
    """La pizarra que corresponde a un plano (draw.io)."""
    mxfile = ET.fromstring(datos)
    if mxfile.tag == "mxGraphModel":
        envuelto = caras.plano_vacio()
        d = envuelto.find("diagram")
        d.remove(d.find("mxGraphModel"))
        d.append(mxfile)
        mxfile = envuelto
    raiz = caras._raiz_del_plano(mxfile)
    celdas = {c.get("id"): c for c in raiz}
    absoluto: dict[str, Rect] = {}

    def lugar(c: ET.Element) -> Rect | None:
        cid = c.get("id")
        if cid in absoluto:
            return absoluto[cid]
        g = c.find("mxGeometry")
        if g is None or c.get("vertex") != "1":
            return None
        x, y = float(g.get("x", 0)), float(g.get("y", 0))
        padre = celdas.get(c.get("parent"))
        if padre is not None and padre.get("vertex") == "1":
            pr = lugar(padre)
            if pr:
                x, y = x + pr.x, y + pr.y
        absoluto[cid] = Rect(x, y, float(g.get("width", 0)), float(g.get("height", 0)))
        return absoluto[cid]

    p = Pizarra()
    usados: set[str] = set()
    ids: dict[str, str] = {}                 # id de la celda -> id en la pizarra
    rotulos: dict[str, list[str]] = {}       # rótulos de flecha que draw.io guarda como celda hija
    fuera = {"trazo": 0, "linea": 0}
    for c in raiz:
        if c.get("vertex") != "1":
            continue
        padre = celdas.get(c.get("parent"))
        e = caras._estilo(c.get("style", ""))
        texto = caras._texto_de_etiqueta(c.get("value", ""))
        if padre is not None and padre.get("edge") == "1":          # el rótulo de una flecha
            if texto:
                rotulos.setdefault(padre.get("id"), []).append(texto)
            continue
        clase = _clase(e)
        r = lugar(c)
        if clase is None or r is None or r.w <= 0 or r.h <= 0:
            fuera["trazo"] += 1
            continue
        tipo, forma = clase
        if tipo == "texto" and not texto:
            continue
        el = Elemento(_id(c.get("id"), usados), tipo, r, texto, forma,
                      familia(e.get("tallercolor") or e.get("fillColor")))
        ids[c.get("id")] = el.id
        p.elementos.append(el)
    por_id = {el.id: el for el in p.elementos}
    # la sección de cada uno: el contenedor del que cuelga en el plano
    for c in raiz:
        mio = ids.get(c.get("id"))
        if not mio:
            continue
        padre = c.get("parent")
        while padre and padre not in ids and padre in celdas and celdas[padre].get("vertex") == "1":
            padre = celdas[padre].get("parent")
        if padre in ids and por_id[ids[padre]].tipo == "seccion":
            por_id[mio].en = ids[padre]
    for c in raiz:
        if c.get("edge") != "1":
            continue
        a, b = ids.get(c.get("source") or ""), ids.get(c.get("target") or "")
        if not a or not b or a == b or por_id[a].tipo == "seccion" or por_id[b].tipo == "seccion":
            fuera["linea"] += 1
            continue
        e = caras._estilo(c.get("style", ""))
        texto = " ".join([caras._texto_de_etiqueta(c.get("value", "")), *rotulos.get(c.get("id"), [])]).strip()
        p.conectores.append(Conector(_id(c.get("id"), usados), a, b, texto, [], "right", "left",
                                     fin=e.get("endArrow", "classic") not in ("none",),
                                     inicio=e.get("startArrow", "none") not in ("none", "")))
    _acomodar(p)
    if fuera["trazo"]:
        p.avisos.append(f"{fuera['trazo']} cosa(s) dibujada(s) a mano (trazos o imágenes) no van a la pizarra")
    if fuera["linea"]:
        p.avisos.append(f"{fuera['linea']} línea(s) sin una caja en cada punta no van a la pizarra")
    for e in p.elementos:
        if e.tipo == "forma" and len(partir(e.parrafo, TEXTO_EN[e.forma])) * RENGLON > FORMA[1] - 24:
            p.avisos.append(f"el texto de «{e.id}» es largo para una forma de Confluence: puede no entrar")
    return p


# ================================================================ acomodar

def _medida(e: Elemento) -> tuple[float, float]:
    """El tamaño que le va a dar Confluence (las secciones se miden después, por lo que tienen)."""
    if e.tipo == "forma":
        return ROMBO if e.forma == "decision" else FORMA
    if e.tipo == "nota":
        return NOTA, max(NOTA, round(len(partir(e.parrafo, NOTA - 14.7)) * RENGLON + 50, 1))
    if e.tipo == "elipse":
        w = max(e.lugar.w, 110.0)
        if e.forma == "persona":
            w = max(110.0, min(w, 160.0))
        h = max(e.lugar.h, len(partir(e.parrafo, w * 0.8)) * RENGLON + 50)
        return round(w), round(max(h, w if e.forma == "persona" else 0))
    if e.tipo == "texto":
        renglones = _renglones(e.texto)
        return (round(max(ancho_de(r, "helvetica", LETRA) for r in renglones) + 16),
                round(len(renglones) * RENGLON + 8))
    return e.lugar.w, e.lugar.h


def _hondura(e: Elemento, por_id: dict[str, Elemento]) -> int:
    n, en, vistos = 0, e.en, set()
    while en and en in por_id and en not in vistos:
        vistos.add(en)
        n, en = n + 1, por_id[en].en
    return n


def _ubicar(p: Pizarra, centros: dict[str, tuple[float, float]], medidas: dict[str, tuple[float, float]],
            sx: float, sy: float) -> dict[str, Rect]:
    """Dónde queda cada cosa con las distancias del plano multiplicadas por (sx, sy)."""
    por_id = {e.id: e for e in p.elementos}
    lugares: dict[str, Rect] = {}
    for e in p.elementos:
        if e.tipo == "seccion":
            continue
        cx, cy = centros[e.id]
        w, h = medidas[e.id]
        lugares[e.id] = Rect(cx * sx - w / 2, cy * sy - h / 2, w, h)
    # las secciones, de adentro hacia afuera: lo que tienen más el relleno
    for s in sorted((e for e in p.elementos if e.tipo == "seccion"), key=lambda e: -_hondura(e, por_id)):
        hijos = [lugares[e.id] for e in p.elementos if e.en == s.id and e.id in lugares]
        if hijos:
            caja = hijos[0]
            for h in hijos[1:]:
                caja = caja.union(h)
            lugares[s.id] = Rect(caja.x - RELLENO_SECCION, caja.y - RELLENO_SECCION,
                                 caja.w + 2 * RELLENO_SECCION, caja.h + 2 * RELLENO_SECCION)
        else:
            cx, cy = centros[s.id]
            w, h = s.lugar.w * sx, s.lugar.h * sy
            lugares[s.id] = Rect(cx * sx - w / 2, cy * sy - h / 2, w, h)
    return lugares


def _choques(p: Pizarra, lugares: dict[str, Rect]) -> int:
    """Cuántos pares se pisan (sin contar una sección con lo que tiene adentro)."""
    por_id = {e.id: e for e in p.elementos}
    adentro = {e.id: set() for e in p.elementos}
    for e in p.elementos:
        en, vistos = e.en, set()
        while en and en in por_id and en not in vistos:
            vistos.add(en)
            adentro[en].add(e.id)
            en = por_id[en].en

    def con_rotulo(e: Elemento) -> Rect:             # el título de la sección va arriba, afuera
        r = lugares[e.id]
        return Rect(r.x, r.y - 30, r.w, r.h + 30) if e.tipo == "seccion" else r
    n = 0
    for a, b in combinations(p.elementos, 2):
        if b.id in adentro[a.id] or a.id in adentro[b.id]:
            continue
        if con_rotulo(a).corta(con_rotulo(b), AIRE / 2):
            n += 1
    return n


def _acomodar(p: Pizarra) -> None:
    """Da a cada cosa la medida de Confluence, separa lo justo para que nada se pise
    (las distancias del plano por un factor en cada eje, el menor que alcance) y
    traza los conectores en ángulo recto."""
    if not p.elementos:
        p.ancho, p.alto = 2 * MARGEN, 2 * MARGEN
        return
    centros = {e.id: (e.lugar.cx, e.lugar.cy) for e in p.elementos}
    medidas = {e.id: _medida(e) for e in p.elementos}
    sueltos = [e for e in p.elementos if e.tipo != "seccion"]
    # para cada par, qué factor alcanza en x o en y para separarlos
    pares = []
    for a, b in combinations(sueltos, 2):
        dx = abs(centros[a.id][0] - centros[b.id][0])
        dy = abs(centros[a.id][1] - centros[b.id][1])
        nx = (medidas[a.id][0] + medidas[b.id][0]) / 2 + AIRE
        ny = (medidas[a.id][1] + medidas[b.id][1]) / 2 + AIRE
        if dx * 4 < nx and dy * 4 < ny:          # se pisaban ya en el plano: que los corra Confluence
            continue
        pares.append((nx / dx if dx else float("inf"), ny / dy if dy else float("inf")))
    pasos = [round(1 + i * 0.1, 2) for i in range(31)]                 # 1.0 … 4.0
    mejor = (4.0, 4.0)
    for sx in pasos:
        for sy in pasos:
            if sx * sy >= mejor[0] * mejor[1] + 1e-9:
                continue
            if all(sx >= fx or sy >= fy for fx, fy in pares):
                mejor = (sx, sy)
    sx, sy = mejor
    lugares = _ubicar(p, centros, medidas, sx, sy)
    for _ in range(12):                          # las secciones también necesitan su lugar
        if not _choques(p, lugares) or sx * sy >= 16:
            break
        sx, sy = sx * 1.12, sy * 1.12
        lugares = _ubicar(p, centros, medidas, sx, sy)
    p.escala = (round(sx, 2), round(sy, 2))
    x0 = min(r.x for r in lugares.values())
    y0 = min(r.y for r in lugares.values()) - 30                       # el título de una sección
    for e in p.elementos:
        r = lugares[e.id]
        e.lugar = Rect(round(r.x - x0 + MARGEN, 1), round(r.y - y0 + MARGEN, 1), round(r.w, 1), round(r.h, 1))
    p.ancho = round(max(e.lugar.x2 for e in p.elementos) + MARGEN)
    p.alto = round(max(e.lugar.y2 for e in p.elementos) + MARGEN)
    por_id = {e.id: e for e in p.elementos}
    for c in p.conectores:
        c.sale, c.entra, c.puntos = _ruta(por_id[c.desde].lugar, por_id[c.hasta].lugar)


def _ruta(a: Rect, b: Rect) -> tuple[str, str, list[tuple[float, float]]]:
    """De un borde de `a` al de enfrente de `b`, en ángulo recto."""
    dx, dy = b.cx - a.cx, b.cy - a.cy
    if abs(dx) >= abs(dy):
        sale, entra = ("right", "left") if dx >= 0 else ("left", "right")
        x1, x2 = (a.x2, b.x) if dx >= 0 else (a.x, b.x2)
        y1, y2 = a.cy, b.cy
        m = round((x1 + x2) / 2, 1)
        puntos = [(x1, y1), (x2, y1)] if abs(y1 - y2) < 1 else [(x1, y1), (m, y1), (m, y2), (x2, y2)]
    else:
        sale, entra = ("bottom", "top") if dy >= 0 else ("top", "bottom")
        y1, y2 = (a.y2, b.y) if dy >= 0 else (a.y, b.y2)
        x1, x2 = a.cx, b.cx
        m = round((y1 + y2) / 2, 1)
        puntos = [(x1, y1), (x1, y2)] if abs(x1 - x2) < 1 else [(x1, y1), (x1, m), (x2, m), (x2, y2)]
    return sale, entra, [(round(x, 1), round(y, 1)) for x, y in puntos]


def _medio(puntos: list[tuple[float, float]]) -> tuple[float, float]:
    """El punto a mitad de camino de una línea quebrada."""
    tramos = [(a, b, abs(b[0] - a[0]) + abs(b[1] - a[1])) for a, b in zip(puntos, puntos[1:])]
    falta = sum(t[2] for t in tramos) / 2
    for a, b, largo in tramos:
        if falta <= largo and largo:
            f = falta / largo
            return round(a[0] + (b[0] - a[0]) * f, 1), round(a[1] + (b[1] - a[1]) * f, 1)
        falta -= largo
    return puntos[-1]


def _orden(p: Pizarra) -> list[Elemento]:
    """Las secciones primero (de afuera hacia adentro), después lo demás: el padre antes que el hijo."""
    por_id = {e.id: e for e in p.elementos}
    return sorted(p.elementos, key=lambda e: (e.tipo != "seccion", _hondura(e, por_id)))


def _num(v: float) -> str:
    return str(int(v)) if float(v).is_integer() else f"{v:.2f}".rstrip("0").rstrip(".")


def _attrs(**a) -> str:
    return " ".join(f"{k.replace('_', '-')}={quoteattr(_num(v) if isinstance(v, (int, float)) else str(v))}"
                    for k, v in a.items() if v is not None)


def _renglones(texto: str) -> list[str]:
    return [r.strip() for r in texto.split("\n") if r.strip()]


def partir(texto: str, ancho: float, tam: float = LETRA) -> list[str]:
    """El texto de corrido partido para que entre en `ancho` (como lo parte Confluence, más o menos)."""
    palabras = " ".join(_renglones(texto)).split()
    renglones, actual = [], ""
    for palabra in palabras:
        prueba = f"{actual} {palabra}" if actual else palabra
        if actual and ancho_de(prueba, "helvetica", tam) > ancho:
            renglones.append(actual)
            actual = palabra
        else:
            actual = prueba
    if actual:
        renglones.append(actual)
    return renglones


# ================================================================ para Confluence

def para_confluence(p: Pizarra) -> str:
    """El SVG para crear (o reescribir) la pizarra en Confluence."""
    con_hijos = {e.en for e in p.elementos if e.en}
    lineas = [f'<svg {_attrs(viewBox=f"0 0 {_num(p.ancho)} {_num(p.alto)}", width=p.ancho, height=p.alto)} '
              f'xmlns="http://www.w3.org/2000/svg" font-family={quoteattr(FUENTE)}>',
              '<defs><marker id="punta" markerWidth="10" markerHeight="7" refX="10" refY="3.5" '
              f'orient="auto-start-reverse" fill="{LINEA}"><polygon id="punta-forma" points="0 0, 10 3.5, 0 7"/>'
              '</marker></defs>']                  # al reescribir, Confluence pide id hasta en la punta
    for e in _orden(p):
        r = e.lugar
        dueno = {"belongs_to": e.en} if e.en else {}
        if e.tipo == "seccion":
            titulo = e.parrafo
            if e.id in con_hijos or not titulo:
                lineas.append(f"<rect {_attrs(id=e.id, x=r.x, y=r.y, width=r.w, height=r.h, fill=e.relleno, data_type='section', data_title=titulo or None, **dueno)} />")
            else:
                lineas.append(f"<rect {_attrs(id=e.id, x=r.x, y=r.y, width=r.w, height=r.h, fill=e.relleno, data_type='section', **dueno)} />")
                lineas.append(f"<text {_attrs(id=f'{e.id}-texto', belongs_to=e.id, x=r.x + 20, y=r.y + 35, font_size='18px', font_weight='bold', fill=TINTA)}>"
                              f"<tspan {_attrs(x=r.x + 20, dy=0)}>{escape(titulo)}</tspan></text>")
            continue
        if e.tipo == "nota":
            lineas.append(f"<rect {_attrs(id=e.id, x=r.x, y=r.y, width=r.w, height=r.h, fill=e.relleno, data_type='sticky', **dueno)} />")
            lineas.append(f"<text {_attrs(id=f'{e.id}-texto', belongs_to=e.id, x=r.cx, y=r.cy, font_size=f'{LETRA}px', text_anchor='middle', fill=TINTA)}>"
                          f"<tspan {_attrs(x=r.cx, dy=0)}>{escape(e.parrafo)}</tspan></text>")
            continue
        if e.tipo == "texto":
            cuerpo = "".join(f"<tspan {_attrs(x=r.x, dy=0 if i == 0 else 22)}>{escape(t)}</tspan>"
                             for i, t in enumerate(_renglones(e.texto)))
            lineas.append(f"<text {_attrs(id=e.id, data_type='text', x=r.x, y=r.y + 20, width=r.w, font_size=f'{LETRA}px', fill=TINTA, **dueno)}>{cuerpo}</text>")
            continue
        if e.tipo == "elipse":
            lineas.append(f"<ellipse {_attrs(id=e.id, cx=r.cx, cy=r.cy, rx=r.w / 2, ry=r.h / 2, fill=e.relleno, stroke=e.borde, **dueno)} />")
        else:
            lineas.append(f"<rect {_attrs(id=e.id, data_type='shape', data_shape=e.forma, x=r.x, y=r.y, width=r.w, height=r.h, fill=e.relleno, stroke=e.borde, **dueno)} />")
        if e.parrafo:
            lineas.append(f"<text {_attrs(id=f'{e.id}-texto', belongs_to=e.id, x=r.cx, y=r.cy, fill=TINTA)}>"
                          f"<tspan {_attrs(x=r.cx, y=r.cy, font_size=LETRA, text_anchor='middle', dominant_baseline='central')}>"
                          f"{escape(e.parrafo)}</tspan></text>")
    for c in p.conectores:
        puntos = " ".join(f"{_num(x)},{_num(y)}" for x, y in c.puntos)
        puntas = {"marker_end": "url(#punta)" if c.fin else None,
                  "marker_start": "url(#punta)" if c.inicio else None}
        lineas.append(f"<polyline {_attrs(id=c.id, data_type='connector', begins_at=c.desde, ends_at=c.hasta, start_anchor=c.sale, end_anchor=c.entra, points=puntos, stroke=LINEA, stroke_width=2, fill='none', **puntas)} />")
        if c.texto:
            mx, my = _medio(c.puntos)
            lineas.append(f"<text {_attrs(id=f'{c.id}-rotulo', data_type='pathLabel', belongs_to=c.id, data_proportion='0.5', x=mx, y=my, font_size=13, fill=TINTA)}>"
                          f"<tspan {_attrs(x=mx, y=my, dominant_baseline='central')}>{escape(c.texto)}</tspan></text>")
    lineas.append("</svg>")
    return "\n".join(lineas) + "\n"


# ================================================================ para el navegador

def para_el_navegador(p: Pizarra) -> str:
    """Cómo va a quedar en Confluence, en un SVG que cualquier navegador muestra."""
    s = [f'<svg xmlns="http://www.w3.org/2000/svg" {_attrs(viewBox=f"0 0 {_num(p.ancho)} {_num(p.alto)}", width=p.ancho, height=p.alto)} '
         f'font-family={quoteattr(FUENTE)}>',
         '<defs><marker id="punta" markerWidth="12" markerHeight="12" refX="10" refY="6" orient="auto-start-reverse" '
         f'markerUnits="userSpaceOnUse"><path d="M2,2 L10,6 L2,10" fill="none" stroke="{LINEA_SE_VE}" stroke-width="2"/></marker>'
         '<filter id="sombra" x="-10%" y="-10%" width="130%" height="130%"><feDropShadow dx="0" dy="2" '
         'stdDeviation="2" flood-color="#091e42" flood-opacity="0.18"/></filter></defs>',
         f'<rect x="0" y="0" width="{_num(p.ancho)}" height="{_num(p.alto)}" fill="#ffffff"/>']

    def texto_en(lineas: list[str], cx: float, cy: float, ancla: str = "middle", x: float | None = None) -> None:
        y = cy - (len(lineas) - 1) * RENGLON / 2
        for i, l in enumerate(lineas):
            s.append(f"<text {_attrs(x=cx if x is None else x, y=round(y + i * RENGLON, 1), font_size=LETRA, fill=TINTA, text_anchor=ancla, dominant_baseline='central')}>{escape(l)}</text>")

    for e in _orden(p):
        r = e.lugar
        relleno, borde = se_ve(e.relleno), se_ve(e.borde)
        if e.tipo == "seccion":
            s.append(f"<rect {_attrs(x=r.x, y=r.y, width=r.w, height=r.h, rx=6, fill=relleno, filter='url(#sombra)' if relleno != '#ffffff' else None, stroke='#dcdfe4' if relleno == '#ffffff' else None)} />")
            if e.parrafo:
                ancho = ancho_de(e.parrafo, "helvetica", 14) + 12
                s.append(f"<rect {_attrs(x=r.x, y=r.y - 28, width=ancho, height=22, rx=4, fill='#c3d6fb' if e.familia in (None, 'azul', 'gris') else se_ve(FAMILIAS[e.familia][0]))} />")
                s.append(f"<text {_attrs(x=r.x + 6, y=r.y - 17, font_size=14, fill='#44546f', font_weight='bold', dominant_baseline='central')}>{escape(e.parrafo)}</text>")
            continue
        if e.tipo == "nota":
            s.append(f"<rect {_attrs(x=r.x, y=r.y, width=r.w, height=r.h, fill=relleno, filter='url(#sombra)')} />")
            texto_en(partir(e.parrafo, NOTA - 14.7), r.cx, r.cy)
            continue
        if e.tipo == "texto":
            for i, l in enumerate(_renglones(e.texto)):
                s.append(f"<text {_attrs(x=r.x, y=r.y + 18 + i * 22, font_size=LETRA, fill=TINTA)}>{escape(l)}</text>")
            continue
        trazo = {"fill": relleno, "stroke": borde, "stroke_width": 2.5}
        if e.tipo == "elipse":
            s.append(f"<ellipse {_attrs(cx=r.cx, cy=r.cy, rx=r.w / 2, ry=r.h / 2, **trazo)} />")
            ancho_texto = r.w * 0.8
        elif e.forma == "decision":
            puntos = f"{_num(r.cx)},{_num(r.y)} {_num(r.x2)},{_num(r.cy)} {_num(r.cx)},{_num(r.y2)} {_num(r.x)},{_num(r.cy)}"
            s.append(f"<polygon {_attrs(points=puntos, stroke_linejoin='round', **trazo)} />")
            ancho_texto = TEXTO_EN["decision"] * 0.6
        elif e.forma == "database":
            t = 25
            s.append(f"<path {_attrs(d=f'M{_num(r.x)},{_num(r.y + t)} v{_num(r.h - 2 * t)} a{_num(r.w / 2)},{t} 0 0 0 {_num(r.w)},0 v{_num(-(r.h - 2 * t))} a{_num(r.w / 2)},{t} 0 0 0 {_num(-r.w)},0 a{_num(r.w / 2)},{t} 0 0 0 {_num(r.w)},0', **trazo)} />")
            ancho_texto = TEXTO_EN["database"]
        else:
            s.append(f"<rect {_attrs(x=r.x, y=r.y, width=r.w, height=r.h, rx=4, **trazo)} />")
            ancho_texto = TEXTO_EN["process"]
        if e.parrafo:
            texto_en(partir(e.parrafo, ancho_texto), r.cx, r.cy + (8 if e.forma == "database" else 0))
    for c in p.conectores:
        puntos = " ".join(f"{_num(x)},{_num(y)}" for x, y in c.puntos)
        s.append(f"<polyline {_attrs(points=puntos, fill='none', stroke=LINEA_SE_VE, stroke_width=2, stroke_linejoin='round', marker_end='url(#punta)' if c.fin else None, marker_start='url(#punta)' if c.inicio else None)} />")
        if c.texto:
            mx, my = _medio(c.puntos)
            ancho = ancho_de(c.texto, "helvetica", LETRA) + 10
            s.append(f"<rect {_attrs(x=mx - ancho / 2, y=my - 11, width=ancho, height=22, fill='#ffffff')} />")
            s.append(f"<text {_attrs(x=mx, y=my, font_size=LETRA, fill=TINTA, text_anchor='middle', dominant_baseline='central')}>{escape(c.texto)}</text>")
    s.append("</svg>")
    return "\n".join(s) + "\n"
