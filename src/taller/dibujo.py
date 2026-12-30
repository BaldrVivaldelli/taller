"""Un dibujo del taller, sin formato: piezas con nombre, flechas entre ellas y
lo que alguien dibujó a mano sin nombre (que se respeta y se esquiva).

Las dos caras de un dibujo son dos archivos distintos (el croquis, de
Excalidraw; el plano, de draw.io), pero las dos se leen a este mismo modelo
y se escriben desde él: el trazo cambia el modelo, el acomodador le da lugar
a lo nuevo y cada cara se pone al día pieza por pieza (`caras.py`).
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from importlib import resources

CARAS = ("croquis", "plano")
TIPOS = ("caja", "grupo", "nota")
FORMAS = ("caja", "rombo", "círculo", "cilindro", "nube", "persona", "texto")

# Los colores con nombre: (relleno, borde) en cada cara. Excalidraw usa su
# paleta de fondo clara; draw.io, la suya de siempre (relleno pastel, borde fuerte).
COLORES = {
    "azul":     {"croquis": ("#a5d8ff", "#1971c2"), "plano": ("#dae8fc", "#6c8ebf")},
    "verde":    {"croquis": ("#b2f2bb", "#2f9e44"), "plano": ("#d5e8d4", "#82b366")},
    "amarillo": {"croquis": ("#ffec99", "#f08c00"), "plano": ("#fff2cc", "#d6b656")},
    "naranja":  {"croquis": ("#ffd8a8", "#e8590c"), "plano": ("#ffe6cc", "#d79b00")},
    "rojo":     {"croquis": ("#ffc9c9", "#e03131"), "plano": ("#f8cecc", "#b85450")},
    "violeta":  {"croquis": ("#d0bfff", "#6741d9"), "plano": ("#e1d5e7", "#9673a6")},
    "rosa":     {"croquis": ("#fcc2d7", "#c2255c"), "plano": ("#fce4ec", "#c2185b")},
    "gris":     {"croquis": ("#e9ecef", "#495057"), "plano": ("#f5f5f5", "#666666")},
}
NOTA_COLOR = {"croquis": ("#fff3bf", "#f08c00"), "plano": ("#fff2cc", "#d6b656")}


def colores(color: str | None, cara: str) -> tuple[str, str] | None:
    """(relleno, borde) de un color con nombre o #RRGGBB; None si no hay color."""
    if not color:
        return None
    if color.startswith("#"):
        return (color, "#1e1e1e" if cara == "croquis" else "#333333")
    return COLORES[color][cara]


@dataclass
class Rect:
    x: float
    y: float
    w: float
    h: float

    @property
    def cx(self) -> float:
        return self.x + self.w / 2

    @property
    def cy(self) -> float:
        return self.y + self.h / 2

    @property
    def x2(self) -> float:
        return self.x + self.w

    @property
    def y2(self) -> float:
        return self.y + self.h

    def corta(self, otro: "Rect", margen: float = 0) -> bool:
        return not (self.x2 + margen <= otro.x or otro.x2 + margen <= self.x
                    or self.y2 + margen <= otro.y or otro.y2 + margen <= self.y)

    def contiene(self, x: float, y: float) -> bool:
        return self.x <= x <= self.x2 and self.y <= y <= self.y2

    def contiene_rect(self, otro: "Rect") -> bool:
        return self.x <= otro.x and self.y <= otro.y and otro.x2 <= self.x2 and otro.y2 <= self.y2

    def area(self) -> float:
        return max(0.0, self.w) * max(0.0, self.h)

    def union(self, otro: "Rect") -> "Rect":
        x, y = min(self.x, otro.x), min(self.y, otro.y)
        return Rect(x, y, max(self.x2, otro.x2) - x, max(self.y2, otro.y2) - y)


@dataclass
class Pieza:
    id: str
    tipo: str = "caja"              # caja | grupo | nota
    texto: str = ""
    forma: str = "caja"
    color: str | None = None        # con nombre o #RRGGBB; None = el que ya tiene
    en: str | None = None           # el grupo que la contiene
    lugar: Rect | None = None       # absoluto; None = todavía sin lugar
    junto: str | None = None        # una nota, al lado de qué pieza
    vinculo: str | None = None      # un link (la tarjeta de Jira de esta caja, por ejemplo)
    letra: float | None = None      # en el croquis, con qué letra está escrita; None = la de siempre
    afuera: bool = False            # en el croquis, el nombre va abajo de la forma (como la persona del plano)

    def describir(self) -> str:
        partes = [f'{self.tipo} {self.id}: "{escapar(self.texto)}"']
        if self.tipo == "caja" and self.forma != "caja":
            partes.append(f"forma {self.forma}")
        if self.en:
            partes.append(f"en {self.en}")
        if self.color:
            partes.append(f"color {self.color}")
        if self.vinculo:
            partes.append(f"vínculo {self.vinculo}")
        return " ".join(partes)


@dataclass
class Flecha:
    desde: str
    hasta: str
    texto: str = ""
    doble: bool = False
    punteada: bool = False

    @property
    def id(self) -> str:
        return f"{self.desde}->{self.hasta}"

    def describir(self) -> str:
        s = f"flecha {self.desde} {'<->' if self.doble else '->'} {self.hasta}"
        if self.texto:
            s += f': "{escapar(self.texto)}"'
        return s + (" punteada" if self.punteada else "")


@dataclass
class Modelo:
    piezas: dict[str, Pieza] = field(default_factory=dict)
    flechas: dict[str, Flecha] = field(default_factory=dict)
    sueltos: list[Rect] = field(default_factory=list)   # lo dibujado a mano sin nombre
    direccion: str = "derecha"

    def hijos(self, grupo: str | None) -> list[Pieza]:
        return [p for p in self.piezas.values() if p.en == grupo]

    def ancestros(self, id: str) -> list[str]:
        """Los grupos que contienen a la pieza, del más cercano al de afuera."""
        vistos, fuera = set(), []
        p = self.piezas.get(id)
        while p and p.en and p.en not in vistos:
            vistos.add(p.en)
            fuera.append(p.en)
            p = self.piezas.get(p.en)
        return fuera

    def descendientes(self, grupo: str) -> list[str]:
        fuera, pendientes = [], [grupo]
        while pendientes:
            g = pendientes.pop()
            for h in self.hijos(g):
                fuera.append(h.id)
                if h.tipo == "grupo":
                    pendientes.append(h.id)
        return fuera

    def flecha_entre(self, a: str, b: str) -> Flecha | None:
        return self.flechas.get(f"{a}->{b}") or self.flechas.get(f"{b}->{a}")

    def como_trazo(self) -> str:
        """El dibujo escrito como un trazo: lo que un agente lee para seguir dibujando."""
        orden = sorted(self.piezas.values(), key=lambda p: (len(self.ancestros(p.id)), p.tipo != "grupo"))
        lineas = [p.describir() for p in orden] + [f.describir() for f in self.flechas.values()]
        return "\n".join(lineas)


def escapar(texto: str) -> str:
    return texto.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n")


# ---------------------------------------------------------------- medidas

_ANCHOS = json.loads(resources.files("taller").joinpath("anchos.json").read_text(encoding="utf-8"))

# Cómo se escribe el texto en cada cara: la letra, su tamaño y el interlineado.
LETRA = {
    "croquis": {"fuente": "excalifont", "tam": 20, "interlineado": 1.25, "relleno": (22, 16), "maximo": 260},
    "plano":   {"fuente": "helvetica", "tam": 14, "interlineado": 1.2, "relleno": (16, 12), "maximo": 220},
}


def ancho_de(texto: str, fuente: str, tam: float) -> float:
    tabla = _ANCHOS[fuente]
    promedio = tabla["n"]
    return sum(tabla.get(c, promedio) for c in texto) * tam


def partir(texto: str, cara: str, maximo: float | None = None, tam: float | None = None) -> list[str]:
    """Parte el texto en renglones que entren en `maximo` px (respeta los \\n)."""
    letra = LETRA[cara]
    tam = tam or letra["tam"]
    maximo = maximo or letra["maximo"] * tam / letra["tam"]
    renglones: list[str] = []
    for parrafo in texto.split("\n"):
        actual = ""
        for palabra in parrafo.split(" "):
            prueba = f"{actual} {palabra}" if actual else palabra
            if actual and ancho_de(prueba, letra["fuente"], tam) > maximo:
                renglones.append(actual)
                actual = palabra
            else:
                actual = prueba
        renglones.append(actual)
    return renglones


def medir(texto: str, cara: str, maximo: float | None = None,
          tam: float | None = None) -> tuple[float, float, list[str]]:
    """Ancho y alto del texto ya partido en renglones, y los renglones."""
    letra = LETRA[cara]
    tam = tam or letra["tam"]
    renglones = partir(texto, cara, maximo, tam)
    ancho = max((ancho_de(r, letra["fuente"], tam) for r in renglones), default=0)
    alto = len(renglones) * tam * letra["interlineado"]
    return ancho, alto, renglones


def relleno(cara: str, tam: float | None = None) -> tuple[float, float]:
    """El aire entre el texto y el borde de su caja, a la medida de la letra."""
    letra = LETRA[cara]
    k = (tam or letra["tam"]) / letra["tam"]
    return letra["relleno"][0] * k, letra["relleno"][1] * k


def hueco(forma: str, w: float, h: float) -> tuple[float, float]:
    """Lo que Excalidraw le deja al texto adentro de una forma: 5 px libres por
    lado, y en un óvalo o un rombo, el rectángulo que entra adentro."""
    if forma in ("círculo", "nube", "persona"):
        w, h = w * 0.5 ** 0.5, h * 0.5 ** 0.5
    elif forma == "rombo":
        w, h = w / 2, h / 2
    return w - 10, h - 10


def tamano(p: Pieza, cara: str) -> tuple[float, float]:
    """El tamaño que necesita una pieza (no un grupo) para que su texto entre."""
    ancho, alto, _ = medir(p.texto or " ", cara, tam=p.letra)
    rx, ry = relleno(cara, p.letra)
    w, h = max(120.0, ancho + 2 * rx), max(60.0, alto + 2 * ry)
    if p.tipo == "nota":
        return max(160.0, w), max(80.0, h)
    if p.forma == "rombo":                 # entra si a/w + b/h <= 1
        return round(2 * (ancho + rx)), round(2 * (alto + ry))
    if p.forma in ("círculo", "nube") or (p.forma == "persona" and cara == "croquis"):
        # entra si (a/w)² + (b/h)² <= 1 (en el croquis la persona es un círculo)
        f = 1.5 if p.forma == "nube" else 1.42
        return round(max(90.0, (ancho + 2 * rx) * f)), round(max(70.0, (alto + 2 * ry) * f))
    if p.forma == "cilindro":
        return round(w), round(h + 30)
    if p.forma == "persona":
        return round(max(60.0, ancho + 10)), round(70 + alto + 8)      # el muñeco y su nombre abajo
    if p.forma == "texto":
        return ancho + 8, alto + 8
    return round(w), round(h)


# ---------------------------------------------------------------- geometría

def borde(p: Pieza, hacia_x: float, hacia_y: float) -> tuple[float, float]:
    """Dónde sale una flecha del borde de la pieza, mirando hacia un punto."""
    r = p.lugar
    dx, dy = hacia_x - r.cx, hacia_y - r.cy
    if dx == 0 and dy == 0:
        return r.cx, r.cy
    rx, ry = r.w / 2, r.h / 2
    if p.forma in ("círculo", "nube", "persona"):
        t = 1 / ((dx / rx) ** 2 + (dy / ry) ** 2) ** 0.5
    elif p.forma == "rombo":
        t = 1 / (abs(dx) / rx + abs(dy) / ry)
    else:
        t = min(rx / abs(dx) if dx else float("inf"), ry / abs(dy) if dy else float("inf"))
    return round(r.cx + dx * t, 1), round(r.cy + dy * t, 1)


def _orientacion(a, b, c) -> float:
    return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])


def se_cortan(a1, a2, b1, b2) -> bool:
    d1, d2 = _orientacion(b1, b2, a1), _orientacion(b1, b2, a2)
    d3, d4 = _orientacion(a1, a2, b1), _orientacion(a1, a2, b2)
    return (d1 > 0) != (d2 > 0) and (d3 > 0) != (d4 > 0) and 0 not in (d1, d2, d3, d4)


def corta_rect(p1, p2, r: Rect, margen: float = 1) -> bool:
    """Si el tramo pasa por adentro del rectángulo (con margen > 0, rozar no cuenta)."""
    r = Rect(r.x + margen, r.y + margen, r.w - 2 * margen, r.h - 2 * margen)
    if r.w <= 0 or r.h <= 0:
        return False
    if r.contiene(*p1) or r.contiene(*p2):
        return True
    esquinas = [(r.x, r.y), (r.x2, r.y), (r.x2, r.y2), (r.x, r.y2)]
    return any(se_cortan(p1, p2, esquinas[i], esquinas[(i + 1) % 4]) for i in range(4))


def texto_que_no_entra(p: Pieza, cara: str) -> str:
    """Vacío si el texto entra en la pieza; si no, cuánto necesitaría."""
    rx, ry = relleno(cara, p.letra)
    w, h = p.lugar.w, p.lugar.h
    if cara == "croquis":                  # lo que deja Excalidraw, con la letra que tiene
        w, h = hueco(p.forma, w, h)
        a, b, _ = medir(p.texto, cara, max(10.0, w), p.letra)
        entra = a <= w + 1 and b <= h + 1
        necesita = tamano(p, cara) if p.forma in ("rombo", "círculo", "nube", "persona") else (a + 2 * rx, b + 2 * ry)
    elif p.forma in ("rombo", "círculo", "nube"):
        a, b, _ = medir(p.texto, cara)
        entra = (a / w + b / h <= 1.0) if p.forma == "rombo" else ((a / w) ** 2 + (b / h) ** 2 <= 1.0)
        necesita = tamano(p, cara)
    else:
        if p.forma == "cilindro":
            h -= 24
        a, b, _ = medir(p.texto, cara, max(10.0, w - rx))
        entra = a <= w - rx * 0.5 and b <= h - ry * 0.5
        necesita = (a + 2 * rx, b + 2 * ry)
    if entra:
        return ""
    return f"necesita unos {round(necesita[0])}×{round(necesita[1])} y tiene {round(p.lugar.w)}×{round(p.lugar.h)}"
