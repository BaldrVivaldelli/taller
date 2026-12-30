"""El trazo: cómo dibuja un agente en el taller.

Un texto corto, una orden por renglón, con piezas que tienen nombre:

    grupo servidor: "Servidor (Linux)"
    caja proxy: "Proxy" en servidor
    flecha laptop -> proxy: "https"

Cada trazo es un cambio sobre lo que ya hay: una caja que ya existe se
cambia (texto, forma, grupo, color), una nueva se agrega. Si algo está mal
vuelven todos los errores juntos, con su renglón y cómo arreglarlo, y el
dibujo queda como estaba. La guía entera está en `trazo.md`.
"""
from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field

from .dibujo import COLORES, FORMAS, Flecha, Modelo, Pieza

ID = r"[^\W\d][\w\-]*"
TEXTO = r'"((?:[^"\\]|\\.)*)"'
VERBOS = ("caja", "grupo", "nota", "flecha", "quitar", "dirección", "acomodar")

_PIEZA = re.compile(rf"^(caja|grupo|nota)\s+({ID})(?:\s*:\s*|\s+|$)(.*?)\s*$")
_CON_TEXTO = re.compile(rf"^{TEXTO}\s*(.*)$")
_FLECHA = re.compile(rf"^flecha\s+({ID})\s*(->|<->|→|↔)\s*({ID})\s*(?::\s*(.*?))?\s*$")
_QUITAR = re.compile(rf"^quitar\s+({ID})(?:\s*(->|<->|→|↔)\s*({ID}))?\s*$")
_DIRECCION = re.compile(r"^direcci[oó]n\s*:\s*(\S+)\s*$")
_ACOMODAR = re.compile(r"^acomodar\s*:\s*(\S+)\s*$")
_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")
_VINCULO = re.compile(r"^https?://[^\s\"'<>]+$")


@dataclass
class Error:
    linea: int
    mensaje: str
    arreglo: str = ""

    def __str__(self) -> str:
        return f"renglón {self.linea}: {self.mensaje}" + (f"\n  arreglo: {self.arreglo}" if self.arreglo else "")


class ErroresDeTrazo(Exception):
    def __init__(self, errores: list[Error]):
        super().__init__("\n".join(str(e) for e in errores))
        self.errores = errores


@dataclass
class Orden:
    linea: int
    verbo: str
    id: str = ""
    texto: str | None = None
    forma: str | None = None
    en: str | None = None           # "" = afuera de todo grupo
    color: str | None = None
    junto: str | None = None
    desde: str = ""
    hasta: str = ""
    doble: bool = False
    punteada: bool | None = None
    valor: str = ""
    vinculo: str | None = None      # "" = sacarle el vínculo


@dataclass
class Cambios:
    """Lo que hizo un trazo: para contarlo y para saber qué acomodar."""
    nuevas: list[str] = field(default_factory=list)
    cambiadas: list[str] = field(default_factory=list)
    movidas: list[str] = field(default_factory=list)       # cambiaron de grupo: hay que darles lugar
    agrandadas: list[str] = field(default_factory=list)    # el texto nuevo no entra en su tamaño
    quitadas: list[str] = field(default_factory=list)
    flechas_nuevas: list[str] = field(default_factory=list)
    flechas_quitadas: list[str] = field(default_factory=list)
    acomodar_todo: bool = False

    def contar(self) -> str:
        partes = []
        for nombre, lista in (("nuevas", self.nuevas), ("cambiadas", self.cambiadas), ("quitadas", self.quitadas),
                              ("flechas nuevas", self.flechas_nuevas), ("flechas quitadas", self.flechas_quitadas)):
            if lista:
                partes.append(f"{nombre}: {', '.join(lista)}")
        if self.acomodar_todo:
            partes.append("acomodado de nuevo entero")
        return "; ".join(partes) or "nada cambió"


def _desescapar(s: str) -> str:
    return re.sub(r"\\(.)", lambda m: "\n" if m.group(1) == "n" else m.group(1), s)


def _parecido(palabra: str, opciones) -> str:
    cerca = difflib.get_close_matches(palabra, list(opciones), n=1, cutoff=0.6)
    return cerca[0] if cerca else ""


def leer(texto: str) -> list[Orden]:
    """Las órdenes del trazo, o ErroresDeTrazo con todos los renglones que no se entienden."""
    ordenes, errores = [], []
    for n, crudo in enumerate(texto.splitlines(), 1):
        linea = crudo.strip()
        if not linea or linea.startswith("#"):
            continue
        try:
            ordenes.append(_orden(n, linea))
        except ValueError as e:
            mensaje, _, arreglo = str(e).partition("|")
            errores.append(Error(n, mensaje, arreglo))
    if errores:
        raise ErroresDeTrazo(errores)
    return ordenes


def _orden(n: int, linea: str) -> Orden:
    verbo = linea.split()[0].rstrip(":")
    if m := _PIEZA.match(linea):
        o = Orden(n, m.group(1), id=m.group(2))
        resto = m.group(3) or ""
        if resto:
            t = _CON_TEXTO.match(resto)
            if t:
                o.texto, resto = _desescapar(t.group(1)), t.group(2)
            elif resto.startswith(("«", "“", "'")):
                raise ValueError(f"el texto va entre comillas dobles rectas|{o.verbo} {o.id}: \"...\"")
            elif not re.match(r"^(forma|en|afuera|color|junto|v[ií]nculo|sin)\b", resto):
                raise ValueError(f"el texto de {o.id} va entre comillas|{o.verbo} {o.id}: \"{resto}\"")
        _atributos(o, resto)
        return o
    if m := _FLECHA.match(linea):
        o = Orden(n, "flecha", desde=m.group(1), hasta=m.group(3), doble=m.group(2) in ("<->", "↔"))
        resto = m.group(4) or ""
        t = _CON_TEXTO.match(resto)
        if t:
            o.texto, resto = _desescapar(t.group(1)), t.group(2)
        resto = resto.strip()
        if resto == "punteada":
            o.punteada = True
        elif resto == "llena":
            o.punteada = False
        elif resto:
            if not t and not resto.startswith(("punteada", "llena")):
                raise ValueError(f"el texto de la flecha va entre comillas|flecha {o.desde} -> {o.hasta}: \"{resto}\"")
            raise ValueError(f"no entiendo «{resto}» en una flecha|al final solo puede ir «punteada» (o «llena»)")
        return o
    if m := _QUITAR.match(linea):
        if m.group(3):
            return Orden(n, "quitar-flecha", desde=m.group(1), hasta=m.group(3))
        return Orden(n, "quitar", id=m.group(1))
    if m := _DIRECCION.match(linea):
        valor = m.group(1)
        if valor not in ("derecha", "abajo"):
            raise ValueError(f"la dirección es «derecha» o «abajo», no «{valor}»|dirección: derecha")
        return Orden(n, "dirección", valor=valor)
    if m := _ACOMODAR.match(linea):
        if m.group(1) != "todo":
            raise ValueError("acomodar solo sabe «todo»|acomodar: todo")
        return Orden(n, "acomodar", valor="todo")
    if verbo in ("caja", "grupo", "nota"):
        raise ValueError(f"después de «{verbo}» va un nombre (letras, números, - y _, empezando con letra)"
                         f"|{verbo} mi-pieza: \"El texto\"")
    if verbo == "flecha":
        raise ValueError("una flecha une dos piezas por su nombre|flecha origen -> destino: \"opcional\"")
    if verbo == "quitar":
        raise ValueError("quitar lleva el nombre de una pieza, o dos con una flecha|quitar fotos   o   quitar proxy -> fotos")
    sugerido = _parecido(verbo, VERBOS)
    raise ValueError(f"no conozco «{verbo}»|" + (f"¿quisiste decir «{sugerido}»?" if sugerido else
                                               "los renglones empiezan con: " + ", ".join(VERBOS)))


def _atributos(o: Orden, resto: str) -> None:
    palabras = resto.split()
    i = 0
    while i < len(palabras):
        p = palabras[i]
        siguiente = palabras[i + 1] if i + 1 < len(palabras) else ""
        if p == "forma":
            if siguiente not in FORMAS:
                sug = _parecido(siguiente, FORMAS)
                raise ValueError(f"no conozco la forma «{siguiente}»|" +
                                 (f"forma {sug}" if sug else "formas: " + ", ".join(FORMAS)))
            if o.verbo != "caja":
                raise ValueError(f"solo las cajas tienen forma|caja {o.id}: ... forma {siguiente}")
            o.forma, i = siguiente, i + 2
        elif p == "en":
            if not re.fullmatch(ID, siguiente):
                raise ValueError("después de «en» va el nombre de un grupo|... en mi-grupo")
            o.en, i = siguiente, i + 2
        elif p == "afuera":
            o.en, i = "", i + 1
        elif p == "color":
            if siguiente not in COLORES and not _COLOR.match(siguiente):
                sug = _parecido(siguiente, COLORES)
                raise ValueError(f"no conozco el color «{siguiente}»|" +
                                 (f"color {sug}" if sug else "colores: " + ", ".join(COLORES) + " o #RRGGBB"))
            o.color, i = siguiente.lower(), i + 2
        elif p in ("vínculo", "vinculo"):
            if not _VINCULO.match(siguiente):
                raise ValueError("después de «vínculo» va un link entero, sin espacios|vínculo https://…")
            o.vinculo, i = siguiente, i + 2
        elif p == "sin" and siguiente in ("vínculo", "vinculo"):
            o.vinculo, i = "", i + 2
        elif p == "junto" and siguiente == "a" and i + 2 < len(palabras):
            if o.verbo != "nota":
                raise ValueError("«junto a» es para las notas|nota idea: \"...\" junto a fotos")
            o.junto, i = palabras[i + 2], i + 3
        else:
            raise ValueError(f"no entiendo «{' '.join(palabras[i:])}»|"
                             "después del texto puede ir: forma X, en GRUPO, afuera, color X, vínculo LINK, "
                             "sin vínculo (y en notas: junto a X)")


def aplicar(modelo: Modelo, ordenes: list[Orden]) -> Cambios:
    """Aplica las órdenes al modelo, o ErroresDeTrazo sin tocarlo.

    Primero valida todo contra lo que va a quedar (el orden de los renglones
    no importa: una flecha puede nombrar una caja de más abajo), después cambia."""
    errores: list[Error] = []
    nuevas_ids = {}
    for o in ordenes:
        if o.verbo in ("caja", "grupo", "nota"):
            previo = modelo.piezas.get(o.id)
            if previo and previo.tipo != o.verbo:
                errores.append(Error(o.linea, f"«{o.id}» ya es un {previo.tipo}",
                                     f"usá otro nombre, o «quitar {o.id}» antes"))
            elif o.id in nuevas_ids and nuevas_ids[o.id] != o.verbo:
                errores.append(Error(o.linea, f"«{o.id}» aparece como {nuevas_ids[o.id]} y como {o.verbo}",
                                     "un nombre, una pieza"))
            nuevas_ids.setdefault(o.id, o.verbo)
            if not previo and o.texto is None and o.verbo != "grupo":
                errores.append(Error(o.linea, f"«{o.id}» es nueva y no tiene texto",
                                     f'{o.verbo} {o.id}: "Lo que dice"'))
    quitadas = {o.id for o in ordenes if o.verbo == "quitar"}
    existe = lambda i: (i in modelo.piezas or i in nuevas_ids) and i not in quitadas  # noqa: E731
    tipo_de = lambda i: nuevas_ids.get(i) or (modelo.piezas[i].tipo if i in modelo.piezas else None)  # noqa: E731
    todos = set(modelo.piezas) | set(nuevas_ids)

    def falta(linea: int, nombre: str, que: str = "pieza") -> None:
        sug = _parecido(nombre, todos)
        errores.append(Error(linea, f"no hay ninguna {que} «{nombre}»",
                             f"¿quisiste decir «{sug}»?" if sug else
                             (f'definila: grupo {nombre}: "..."' if que == "grupo" else f'definila: caja {nombre}: "..."')))

    padres: dict[str, str | None] = {i: p.en for i, p in modelo.piezas.items()}
    for o in ordenes:
        if o.verbo in ("caja", "grupo", "nota"):
            if o.en:
                if not existe(o.en):
                    falta(o.linea, o.en, "grupo")
                elif tipo_de(o.en) != "grupo":
                    errores.append(Error(o.linea, f"«{o.en}» es una {tipo_de(o.en)}, no un grupo",
                                         f"las piezas van en grupos: grupo {o.en}-grupo: \"...\""))
                elif o.en == o.id:
                    errores.append(Error(o.linea, f"«{o.id}» no puede estar en sí mismo", "sacá el «en»"))
            if o.en is not None:
                padres[o.id] = o.en or None
            if o.junto and not existe(o.junto):
                falta(o.linea, o.junto)
        elif o.verbo == "flecha":
            for extremo in (o.desde, o.hasta):
                if not existe(extremo):
                    falta(o.linea, extremo)
            if o.desde == o.hasta:
                errores.append(Error(o.linea, "una flecha va de una pieza a otra", "elegí dos piezas distintas"))
        elif o.verbo == "quitar":
            if o.id not in modelo.piezas and o.id not in nuevas_ids:
                falta(o.linea, o.id)
        elif o.verbo == "quitar-flecha":
            if not modelo.flecha_entre(o.desde, o.hasta):
                errores.append(Error(o.linea, f"no hay ninguna flecha entre «{o.desde}» y «{o.hasta}»",
                                     "las flechas que hay las dice leer_dibujo"))
    # un grupo no puede terminar adentro de sí mismo dando la vuelta
    for o in ordenes:
        if o.verbo == "grupo" and o.en:
            visto, cadena = {o.id}, o.en
            while cadena and cadena not in visto:
                visto.add(cadena)
                cadena = padres.get(cadena)
            if cadena == o.id:
                errores.append(Error(o.linea, f"«{o.id}» quedaría adentro de sí mismo (dando la vuelta por «{o.en}»)",
                                     "revisá qué grupo va en cuál"))
    if errores:
        raise ErroresDeTrazo(sorted(errores, key=lambda e: e.linea))
    return _cambiar(modelo, ordenes)


def _cambiar(modelo: Modelo, ordenes: list[Orden]) -> Cambios:
    c = Cambios()
    for o in ordenes:
        if o.verbo == "dirección":
            modelo.direccion = o.valor
        elif o.verbo == "acomodar":
            c.acomodar_todo = True
        elif o.verbo in ("caja", "grupo", "nota"):
            p = modelo.piezas.get(o.id)
            if p is None:
                p = Pieza(o.id, tipo=o.verbo, texto=o.texto or "", forma=o.forma or "caja",
                          color=o.color, en=o.en or None, junto=o.junto, vinculo=o.vinculo or None)
                modelo.piezas[o.id] = p
                c.nuevas.append(o.id)
                continue
            cambio = False
            if o.texto is not None and o.texto != p.texto:
                p.texto, cambio = o.texto, True
                c.agrandadas.append(o.id)
            if o.forma and o.forma != p.forma:
                p.forma, cambio = o.forma, True
                c.agrandadas.append(o.id)
            if o.color and o.color != p.color:
                p.color, cambio = o.color, True
            if o.en is not None and (o.en or None) != p.en:
                p.en, cambio = o.en or None, True
                c.movidas.append(o.id)
            if o.junto:
                p.junto = o.junto
            if o.vinculo is not None and (o.vinculo or None) != p.vinculo:
                p.vinculo, cambio = o.vinculo or None, True
            if cambio and o.id not in c.nuevas:
                c.cambiadas.append(o.id)
        elif o.verbo == "flecha":
            previa = modelo.flecha_entre(o.desde, o.hasta)
            if previa:
                if o.texto is not None:
                    previa.texto = o.texto
                if o.punteada is not None:
                    previa.punteada = o.punteada
                if o.doble:
                    previa.doble = True
                c.cambiadas.append(previa.id)
            else:
                f = Flecha(o.desde, o.hasta, o.texto or "", o.doble, bool(o.punteada))
                modelo.flechas[f.id] = f
                c.flechas_nuevas.append(f.id)
        elif o.verbo == "quitar":
            p = modelo.piezas.pop(o.id, None)
            if p is None:
                continue
            c.quitadas.append(o.id)
            for h in modelo.piezas.values():          # lo de adentro de un grupo quitado pasa al de afuera
                if h.en == o.id:
                    h.en = p.en
            for fid in [fid for fid, f in modelo.flechas.items() if o.id in (f.desde, f.hasta)]:
                del modelo.flechas[fid]
                c.flechas_quitadas.append(fid)
        elif o.verbo == "quitar-flecha":
            f = modelo.flecha_entre(o.desde, o.hasta)
            if f:
                del modelo.flechas[f.id]
                c.flechas_quitadas.append(f.id)
    # una nota nueva «junto a» algo, sin grupo dicho, va en el grupo de ese algo
    afuera = {o.id for o in ordenes if o.verbo == "nota" and o.en is not None}
    for i in c.nuevas:
        p = modelo.piezas.get(i)
        if p and p.tipo == "nota" and p.junto and i not in afuera and p.junto in modelo.piezas:
            p.en = modelo.piezas[p.junto].en
    return c
