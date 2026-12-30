"""El espejo: un dibujo, dos caras. Lo que se hace en una aparece en la otra.

Cuando una cara se guarda, se mira qué cambió en ella (contra su versión
anterior): elementos nuevos, cambiados o borrados. Solo eso se lleva a la otra
cara, elemento por elemento y con el mismo id en las dos (así cada uno sabe
quién es en la otra). De lo cambiado se lleva solo lo que cambió: si se movió
una caja en el plano, en el croquis se mueve, pero no toma los colores del
plano; lo propio de cada cara se respeta.

- croquis → plano: rectángulo, elipse y rombo son celdas con su forma; el
  texto pegado a una forma es su etiqueta; el texto suelto, una celda de
  texto; una flecha o línea, una arista (pegada a sus formas si lo está, con
  sus quiebres si no); un trazo a mano y una imagen, una imagen (SVG o la
  misma); un marco, un contenedor.
- plano → croquis: lo mismo al revés; las formas que Excalidraw no tiene
  (cilindro, nube, persona…) van como rectángulo, recordando su forma.

La letra: lo que nace en el croquis va al plano con la suya dividida por
`ESCALA` (20 es 14), y entra de sobra. Al revés no se multiplica: las cajas
del plano están hechas a la medida de su letra, así que en el croquis el
texto va con esa misma, y un poco más chica si con Excalifont (que es más
ancha que Helvetica) no entra. Cada texto que llega así se acuerda de cuánto
es su letra de la del plano (`customData.escala`): si alguien lo agranda o lo
duplica a mano, vuelve con la que corresponde.
"""
from __future__ import annotations

import base64
import json
import xml.etree.ElementTree as ET
from html import escape
from urllib.parse import quote, unquote

from . import caras
from .dibujo import Pieza, Rect, borde, hueco, medir, partir

ESCALA = 1.4                      # la letra de lo que nace en el croquis = la que tiene en el plano × esto
ACHICA = 0.7                      # hasta dónde se achica la letra del plano para que un texto entre
TEXTO = ":texto"
ROTULO = ":rotulo"


# ================================================================ qué cambió

def _vivos_croquis(datos: bytes | None) -> dict[str, dict]:
    if not datos:
        return {}
    return {e["id"]: e for e in json.loads(datos).get("elements", []) if not e.get("isDeleted")}


def _celdas_plano(datos: bytes | None) -> dict[str, ET.Element]:
    if not datos:
        return {}
    mxfile, _ = caras.leer_plano(datos)
    return {c.get("id"): c for c in caras._raiz_del_plano(mxfile) if c.get("id") not in ("0", "1")}


def _firma(c: ET.Element) -> bytes:
    return ET.tostring(c)


# ================================================================ croquis → plano

def _estilo_de_elemento(e: dict) -> dict[str, str]:
    """Lo que el plano entiende del aspecto de un elemento de Excalidraw."""
    fondo = e.get("backgroundColor") or "transparent"
    trazo = e.get("strokeColor") or "#1e1e1e"
    estilo = {
        "fillColor": "none" if fondo == "transparent" else fondo,
        "strokeColor": "none" if trazo == "transparent" else trazo,
        "dashed": "1" if e.get("strokeStyle") in ("dashed", "dotted") else "0",
        "strokeWidth": str(e.get("strokeWidth") or 1),
    }
    if e.get("strokeStyle") == "dotted":
        estilo["dashPattern"] = "1 4"
    if e.get("type") == "rectangle":
        estilo["rounded"] = "1" if e.get("roundness") else "0"
    return estilo


def _forma_de_elemento(e: dict) -> str:
    """El estilo base de la celda según el tipo de elemento (y su forma recordada)."""
    cd = e.get("customData") or {}
    if cd.get("tipo") == "grupo":
        return caras.ESTILO_GRUPO
    if cd.get("tipo") == "nota":
        return caras.ESTILO_NOTA
    if cd.get("forma") and cd.get("forma") in caras.ESTILO_FORMA:
        return caras.ESTILO_FORMA[cd["forma"]]
    return {"ellipse": "ellipse;whiteSpace=wrap;html=1;", "diamond": "rhombus;whiteSpace=wrap;html=1;",
            "text": "text;html=1;align=left;verticalAlign=top;whiteSpace=wrap;",
            "frame": caras.ESTILO_GRUPO}.get(e.get("type"), "rounded=1;whiteSpace=wrap;html=1;")


def _texto_pegado(vivos: dict[str, dict], contenedor: str) -> dict | None:
    for e in vivos.values():
        if e.get("type") == "text" and e.get("containerId") == contenedor:
            return e
    return None


def _svg_de_trazo(e: dict) -> str:
    """Un trazo a mano alzada como imagen SVG (el plano no tiene trazos libres)."""
    puntos = e.get("points") or [[0, 0]]
    xs, ys = [p[0] for p in puntos], [p[1] for p in puntos]
    x0, y0 = min(xs), min(ys)
    w, h = max(1, max(xs) - x0), max(1, max(ys) - y0)
    camino = " ".join(f"{'M' if i == 0 else 'L'}{p[0] - x0 + 4:.1f} {p[1] - y0 + 4:.1f}" for i, p in enumerate(puntos))
    color = e.get("strokeColor") or "#1e1e1e"
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w + 8:.0f}" height="{h + 8:.0f}">'
           f'<path d="{camino}" fill="none" stroke="{color}" stroke-width="{e.get("strokeWidth", 2) * 1.5}" '
           f'stroke-linecap="round" stroke-linejoin="round"/></svg>')
    return "data:image/svg+xml," + quote(svg, safe="")


def _absoluto(celdas: dict[str, ET.Element], cid: str | None) -> tuple[float, float]:
    """El origen absoluto de una celda contenedora (sus hijos van relativos a él)."""
    x = y = 0.0
    vistos = set()
    while cid and cid in celdas and cid not in vistos:
        vistos.add(cid)
        c = celdas[cid]
        g = c.find("mxGeometry")
        if c.get("vertex") != "1" or g is None:
            break
        x += float(g.get("x", 0))
        y += float(g.get("y", 0))
        cid = c.get("parent")
    return x, y


def croquis_a_plano(antes: bytes | None, despues: bytes, plano: bytes | None) -> bytes | None:
    """Lleva al plano lo que cambió en el croquis de `antes` a `despues`. None si no hay nada que llevar."""
    viejos, nuevos = _vivos_croquis(antes), _vivos_croquis(despues)
    tocados: set[str] = set()       # ids del plano que hay que poner al día
    borrados: set[str] = set()
    for i, e in nuevos.items():
        previo = viejos.get(i)
        if previo is not None and _huella_elemento(previo) == _huella_elemento(e):
            continue
        cd = e.get("customData") or {}
        if e.get("type") == "text" and e.get("containerId"):
            tocados.add(e["containerId"])
        elif cd.get("rol") == "rotulo" and i.endswith(ROTULO):
            tocados.add(i[: -len(ROTULO)])
        else:
            tocados.add(i)
    for i, e in viejos.items():
        if i not in nuevos:
            if e.get("type") == "text" and e.get("containerId"):
                tocados.add(e["containerId"])          # se le borró el texto: la etiqueta queda vacía
            elif not i.endswith(ROTULO):
                borrados.add(i)
    # una flecha que sigue viva pero estaba pegada a algo borrado se vuelve a trazar (queda suelta)
    for i, e in nuevos.items():
        if e.get("type") in ("arrow", "line") and any((e.get(lado) or {}).get("elementId") in borrados
                                                      for lado in ("startBinding", "endBinding")):
            tocados.add(i)
    tocados = {t for t in tocados if t in nuevos}
    if not tocados and not borrados:
        return None
    mxfile, _ = caras.leer_plano(plano)
    raiz = caras._raiz_del_plano(mxfile)
    celdas = {c.get("id"): c for c in raiz}

    def celda(i: str, arista: bool) -> tuple[ET.Element, bool]:
        c = celdas.get(i)
        if c is None:
            c = ET.SubElement(raiz, "mxCell", id=i, parent="1")
            c.set("edge" if arista else "vertex", "1")
            celdas[i] = c
            return c, True
        return c, False

    # primero las formas (las aristas se pegan a ellas)
    for i in sorted(tocados, key=lambda i: nuevos[i].get("type") in ("arrow", "line")):
        e = nuevos[i]
        previo = viejos.get(i)
        tipo = e.get("type")
        if tipo in ("arrow", "line"):
            _arista_desde_flecha(celda(i, True), e, previo, nuevos)
            continue
        c, nueva = celda(i, False)
        cd = e.get("customData") or {}
        estilo = caras._estilo(c.get("style", ""))
        if nueva or (previo and previo.get("type") != tipo):
            if tipo == "freedraw":
                base = {"shape": "image", "imageAspect": "0", "aspect": "fixed", "html": "1"}
            elif tipo == "image":
                base = {"shape": "image", "imageAspect": "0", "html": "1"}
            else:
                base = caras._estilo(_forma_de_elemento(e))
            estilo = {**base, **{k: v for k, v in estilo.items() if k.startswith("taller")}}
        if tipo == "freedraw":
            estilo["image"] = _svg_de_trazo(e)
        elif tipo == "image":
            archivo = (json.loads(despues).get("files") or {}).get(e.get("fileId") or "", {})
            if archivo.get("dataURL"):           # draw.io no admite «;» en un estilo: data:image/png,AAAA
                estilo["image"] = archivo["dataURL"].replace(";base64", "")
        elif tipo != "text":
            nuevo_aspecto = _estilo_de_elemento(e)
            viejo_aspecto = _estilo_de_elemento(previo) if previo else {}
            for k, v in nuevo_aspecto.items():
                if nueva or viejo_aspecto.get(k) != v:
                    estilo[k] = v
        if cd.get("taller"):
            estilo["taller"] = cd["taller"]
            for k, dk in (("tallertipo", "tipo"), ("tallerforma", "forma"), ("tallercolor", "color"), ("tallerjunto", "junto")):
                if cd.get(dk):
                    estilo[k] = cd[dk]
        # el texto: el pegado, el rótulo de un grupo, o el propio si es un texto suelto
        if tipo == "text":
            texto_el = e
        elif cd.get("tipo") == "grupo":
            texto_el = nuevos.get(i + ROTULO)
        else:
            texto_el = _texto_pegado(nuevos, i)
        if tipo == "frame":
            c.set("value", escape(e.get("name") or "", quote=False))
        else:
            c.set("value", caras._etiqueta((texto_el or {}).get("originalText") or (texto_el or {}).get("text") or ""))
        if texto_el and texto_el.get("fontSize"):
            texto_previo = (viejos.get(texto_el["id"]) or {}) if previo is not None else {}
            if nueva or texto_previo.get("fontSize") != texto_el.get("fontSize"):
                estilo["fontSize"] = str(max(8, round(texto_el["fontSize"] / _escala(texto_el))))
        if tipo == "text" and (nueva or not previo or previo.get("strokeColor") != e.get("strokeColor")):
            estilo["fontColor"] = e.get("strokeColor") or "#1e1e1e"
        c.set("style", caras._estilo_a_texto(estilo))
        if nueva or previo is None or (previo.get("link") or None) != (e.get("link") or None):
            caras.poner_vinculo(c, e.get("link") or None)
        if nueva or previo is None or _geo(previo) != _geo(e):
            _poner_geometria(c, celdas, e["x"], e["y"], e.get("width", 1), e.get("height", 1), not nueva)

    for i in borrados:
        c = celdas.pop(i, None)
        if c is not None:
            for hijo in raiz:
                if hijo.get("parent") == i:              # lo de adentro queda, donde estaba
                    g, gp = hijo.find("mxGeometry"), c.find("mxGeometry")
                    if g is not None and gp is not None and hijo.get("vertex") == "1":
                        g.set("x", caras._num(float(g.get("x", 0)) + float(gp.get("x", 0))))
                        g.set("y", caras._num(float(g.get("y", 0)) + float(gp.get("y", 0))))
                    hijo.set("parent", c.get("parent") or "1")
            raiz.remove(c)
            for arista in [a for a in raiz if a.get("edge") == "1" and i in (a.get("source"), a.get("target"))]:
                if arista.get("id") not in nuevos:
                    raiz.remove(arista)
    caras._ordenar_padres(raiz)
    return caras.plano_a_bytes(mxfile)


def _escala(texto_el: dict) -> float:
    """Cuántas veces la letra que tiene en el plano es la de este texto del croquis."""
    return (texto_el.get("customData") or {}).get("escala") or ESCALA


def _geo(e: dict) -> tuple:
    return tuple(round(float(e.get(k) or 0), 1) for k in ("x", "y", "width", "height"))


def _huella_elemento(e: dict) -> tuple:
    """Lo que importa de un elemento para la otra cara (sin versiones ni semillas).

    De una flecha pegada en sus dos puntas no importa por dónde exactamente
    pasa (cada editor la vuelve a trazar al cargar), sino a qué está pegada y
    cuántos quiebres tiene; de una suelta, sí sus puntos."""
    if e.get("type") in ("arrow", "line"):
        inicio, fin = (e.get("startBinding") or {}).get("elementId"), (e.get("endBinding") or {}).get("elementId")
        puntos = e.get("points") or []
        recorrido = len(puntos) if inicio and fin else json.dumps([[round(x) for x in p] for p in puntos]) + str(_geo(e)[:2])
        return (e.get("type"), inicio, fin, recorrido, e.get("strokeColor"), e.get("strokeStyle"),
                e.get("strokeWidth"), e.get("startArrowhead"), e.get("endArrowhead"))
    return (e.get("type"), _geo(e), e.get("text"), e.get("originalText"), e.get("fontSize"), e.get("containerId"),
            e.get("strokeColor"), e.get("backgroundColor"), e.get("strokeStyle"), e.get("strokeWidth"),
            bool(e.get("roundness")), json.dumps(e.get("points")), json.dumps((e.get("startBinding") or {}).get("elementId")),
            json.dumps((e.get("endBinding") or {}).get("elementId")), e.get("startArrowhead"), e.get("endArrowhead"),
            e.get("fileId"), e.get("name"), e.get("link") or None)


def _poner_geometria(c: ET.Element, celdas: dict[str, ET.Element], x: float, y: float, w: float, h: float,
                     compensar: bool) -> None:
    """Pone la celda en (x, y) absolutos. Si es un contenedor que se movió, lo
    de adentro se compensa para que quede donde está (en el croquis no se movió)."""
    g = c.find("mxGeometry")
    if g is None:
        g = ET.SubElement(c, "mxGeometry", attrib={"as": "geometry"})
    ox, oy = _absoluto(celdas, c.get("parent"))
    vx, vy = float(g.get("x", 0)), float(g.get("y", 0))
    nx, ny = x - ox, y - oy
    for k, v in (("x", nx), ("y", ny), ("width", max(1, w)), ("height", max(1, h))):
        g.set(k, caras._num(v))
    if compensar and (nx, ny) != (vx, vy):
        for hijo in celdas.values():
            hg = hijo.find("mxGeometry")
            if hijo.get("parent") == c.get("id") and hijo.get("vertex") == "1" and hg is not None:
                hg.set("x", caras._num(float(hg.get("x", 0)) - (nx - vx)))
                hg.set("y", caras._num(float(hg.get("y", 0)) - (ny - vy)))


def _arista_desde_flecha(par: tuple[ET.Element, bool], e: dict, previo: dict | None, vivos: dict[str, dict]) -> None:
    c, nueva = par
    estilo = caras._estilo(c.get("style", "")) if not nueva else caras._estilo(caras.ESTILO_FLECHA)
    estilo["endArrow"] = "classic" if e.get("endArrowhead") else "none"
    estilo["startArrow"] = "classic" if e.get("startArrowhead") else "none"
    aspecto = _estilo_de_elemento(e)
    viejo = _estilo_de_elemento(previo) if previo else {}
    for k in ("strokeColor", "dashed", "strokeWidth"):
        if nueva or viejo.get(k) != aspecto[k]:
            estilo[k] = aspecto[k]
    cd = e.get("customData") or {}
    if cd.get("taller"):
        estilo["taller"] = cd["taller"]
    texto = _texto_pegado(vivos, e["id"])
    c.set("value", caras._etiqueta((texto or {}).get("originalText") or ""))
    c.set("style", caras._estilo_a_texto(estilo))
    for lado, atributo in (("startBinding", "source"), ("endBinding", "target")):
        b = e.get(lado) or {}
        if b.get("elementId") in vivos:
            c.set(atributo, b["elementId"])
        elif atributo in c.attrib:
            del c.attrib[atributo]
    g = c.find("mxGeometry")
    if g is not None:
        c.remove(g)
    g = ET.SubElement(c, "mxGeometry", relative="1", attrib={"as": "geometry"})
    puntos = [(e["x"] + p[0], e["y"] + p[1]) for p in (e.get("points") or [[0, 0]])]
    if "source" not in c.attrib:
        ET.SubElement(g, "mxPoint", x=caras._num(puntos[0][0]), y=caras._num(puntos[0][1]), attrib={"as": "sourcePoint"})
    if "target" not in c.attrib:
        ET.SubElement(g, "mxPoint", x=caras._num(puntos[-1][0]), y=caras._num(puntos[-1][1]), attrib={"as": "targetPoint"})
    if len(puntos) > 2:
        arreglo = ET.SubElement(g, "Array", attrib={"as": "points"})
        for x, y in puntos[1:-1]:
            ET.SubElement(arreglo, "mxPoint", x=caras._num(x), y=caras._num(y))


# ================================================================ plano → croquis

TIPO_DE_FORMA = {"rhombus": "diamond", "ellipse": "ellipse", "doubleEllipse": "ellipse"}


def _tipo_de_celda(estilo: dict[str, str]) -> tuple[str, str]:
    """(tipo de Excalidraw, forma que se recuerda) de una celda del plano."""
    forma = estilo.get("tallerforma")
    if estilo.get("tallertipo") == "grupo" or estilo.get("container") == "1" or "swimlane" in estilo:
        return "rectangle", forma or "caja"
    if "text" in estilo and estilo.get("strokeColor", "none") == "none":
        # una pieza con nombre es, como en el croquis, una forma transparente con su texto pegado
        return "rectangle" if estilo.get("taller") else "text", forma or "texto"
    if estilo.get("shape") == "image" or "image" in estilo and estilo.get("image", "").startswith("data:"):
        return "image", "imagen"
    for clave, tipo in TIPO_DE_FORMA.items():
        if clave in estilo or estilo.get("shape") == clave:
            return tipo, forma or ("rombo" if tipo == "diamond" else "círculo")
    if estilo.get("shape") in ("cloud",):
        return "ellipse", forma or "nube"
    if estilo.get("shape") == "umlActor":
        return "ellipse", forma or "persona"
    if estilo.get("shape") in ("cylinder3", "cylinder"):
        return "rectangle", forma or "cilindro"
    return "rectangle", forma or "caja"


def _aspecto_de_celda(estilo: dict[str, str]) -> dict:
    relleno = estilo.get("fillColor", "#ffffff")
    trazo = estilo.get("strokeColor", "#1e1e1e")
    return {
        "backgroundColor": "transparent" if relleno in ("none", "") else relleno,
        "strokeColor": "transparent" if trazo == "none" else ("#1e1e1e" if trazo in ("", "default") else trazo),
        "strokeStyle": "dashed" if estilo.get("dashed") == "1" else "solid",
    }


def _que_entre(texto: str, letra: float, en_el_plano: float, forma: str, r: Rect) -> tuple[float, float, float, list[str]]:
    """Con qué letra (a lo sumo `letra`) entra el texto en su forma, y lo que ocupa así.

    Prefiere achicarla apenas antes que cortar más renglones que el plano. Si
    no entra ni achicada, va con la que se pidió: en el plano tampoco entra."""
    w, h = (max(1.0, v) for v in hueco(forma, r.w, r.h))
    cortes = len(partir(texto, "plano", max(1.0, r.w - 4), en_el_plano))
    for renglones, piso in ((cortes, letra * 0.85), (len(texto) + 1, en_el_plano * ACHICA)):
        tam = letra
        while tam >= piso:
            ancho, alto, partido = medir(texto, "croquis", w, tam)
            if ancho <= w and alto <= h and len(partido) <= renglones:
                return tam, ancho, alto, partido
            tam -= 0.5
    return letra, *medir(texto, "croquis", max(1.0, r.w - 10), letra)


def _texto_de_celda(i: str, texto: str, estilo: dict[str, str], forma: str, grupo: bool, r: Rect,
                    propia: bool = False) -> dict:
    """El texto de una celda como elemento del croquis: el nombre de un grupo, arriba; el de una
    figura que en el plano lo lleva abajo (una persona), abajo; el resto, adentro de su forma.
    Con `propia`, el texto nació en el croquis y conserva su letra."""
    letra, en_el_plano = _letra(estilo, propia)
    datos: dict = {"taller": estilo["taller"]} if estilo.get("taller") else {}
    if grupo:
        letra, ancho, alto, partido = _rotulo(texto, en_el_plano, r)
        campos = dict(x=r.x + 14, y=r.y + 8, textAlign="left", verticalAlign="top", containerId=None,
                      strokeColor="#495057")
    else:
        if estilo.get("verticalLabelPosition") == "bottom" and not propia:
            ancho, alto, partido = medir(texto, "croquis", float("inf"), letra)
            y = r.y2 + 4
        elif forma == "texto":                       # sin caja a la vista: no hace falta achicar nada
            ancho, alto, partido = medir(texto, "croquis", r.w * 1.12, letra)
            y = r.cy - alto / 2
        else:
            letra, ancho, alto, partido = _que_entre(texto, letra, en_el_plano, forma, r)
            y = r.cy - alto / 2
        campos = dict(x=r.cx - ancho / 2, y=y, textAlign="center", verticalAlign="middle", containerId=i)
    if grupo or datos:
        datos["rol"] = "rotulo" if grupo else "texto"
    if not propia:
        datos["escala"] = round(letra / en_el_plano, 3)
    return {**campos, "text": "\n".join(partido), "originalText": texto, "fontSize": _corto(letra), "fontFamily": 5,
            "autoResize": True, "lineHeight": 1.25, "width": ancho, "height": alto, "boundElements": None,
            "customData": datos or None}


def _rotulo(texto: str, en_el_plano: float, r: Rect) -> tuple[float, float, float, list[str]]:
    """El nombre de un grupo. En el plano va en negrita; acá, más grande mientras entre en un renglón."""
    ancho = max(1.0, r.w - 24)
    tam = round(en_el_plano * ESCALA)
    while tam > en_el_plano and len(partir(texto, "croquis", ancho, tam)) > 1:
        tam = max(en_el_plano, tam - 0.5)
    return tam, *medir(texto, "croquis", ancho, tam)


def _texto_suelto(texto: str, estilo: dict[str, str], r: Rect, datos: dict, propia: bool) -> dict:
    """Un texto sin forma. Uno que en el plano se parte a lo ancho de su celda acá también se parte
    (con lo que Excalifont tiene de más)."""
    letra, _ = _letra(estilo, propia)
    hasta = r.w * 1.12 if estilo.get("whiteSpace") == "wrap" and not propia else float("inf")
    ancho, alto, partido = medir(texto, "croquis", hasta, letra)
    if not propia:
        datos = {**datos, "escala": 1}
    return dict(text="\n".join(partido), originalText=texto, fontSize=_corto(letra), fontFamily=5, textAlign="left",
                verticalAlign="top", containerId=None, autoResize=True, lineHeight=1.25, width=max(r.w, ancho),
                height=max(r.h, alto), boundElements=None, strokeColor=estilo.get("fontColor", "#1e1e1e"),
                **({"customData": datos} if datos else {}))


def _letra(estilo: dict[str, str], propia: bool) -> tuple[float, float]:
    """La letra con que va al croquis el texto de una celda, y la que tiene en el plano."""
    en_el_plano = float(estilo.get("fontSize", 12))
    return (round(en_el_plano * ESCALA) if propia else en_el_plano), en_el_plano


def _corto(v: float) -> float:
    """14.0 → 14: como lo escribe Excalidraw."""
    return int(v) if v == int(v) else round(v, 2)


def _es_propia(texto_el: dict | None) -> bool:
    """Si este texto ya estaba en el croquis y no vino del plano: su letra es la del croquis."""
    return texto_el is not None and not texto_el.get("isDeleted") and "escala" not in (texto_el.get("customData") or {})


def plano_a_croquis(antes: bytes | None, despues: bytes, croquis: bytes | None) -> bytes | None:
    """Lleva al croquis lo que cambió en el plano de `antes` a `despues`. None si no hay nada que llevar."""
    viejas, nuevas = _celdas_plano(antes), _celdas_plano(despues)
    # draw.io reescribe el archivo entero al guardar: se compara lo que importa
    # (lugar absoluto, etiqueta, forma y aspecto), no el XML
    tocadas = {i for i, c in nuevas.items() if i not in viejas or _huella_celda(c, nuevas) != _huella_celda(viejas[i], viejas)}
    borradas = {i for i in viejas if i not in nuevas}
    # las aristas pegadas a algo que se movió se vuelven a trazar
    for i, c in nuevas.items():
        if c.get("edge") == "1" and (c.get("source") in tocadas or c.get("target") in tocadas):
            tocadas.add(i)
    if not tocadas and not borradas:
        return None
    doc = json.loads(croquis) if croquis else caras.croquis_vacio()
    elementos: list[dict] = doc.setdefault("elements", [])
    por_id = {e["id"]: e for e in elementos}
    lugares: dict[str, Rect] = {}

    def lugar(i: str) -> Rect | None:
        c = nuevas.get(i)
        if c is None or c.get("vertex") != "1":
            return None
        if i not in lugares:
            g = c.find("mxGeometry")
            ox, oy = _absoluto(nuevas, c.get("parent"))
            lugares[i] = Rect(float(g.get("x", 0)) + ox, float(g.get("y", 0)) + oy,
                              float(g.get("width", 1)), float(g.get("height", 1))) if g is not None else None
        return lugares[i]

    def poner(i: str, tipo: str, **campos) -> dict:
        e = por_id.get(i)
        if e is None or e.get("isDeleted"):
            if e is not None:
                elementos.remove(e)
            e = caras._nuevo_elemento(tipo, i, **campos)
            elementos.append(e)
            por_id[i] = e
        else:
            if e.get("type") != tipo:
                campos["type"] = tipo
            caras._tocar(e, **campos)
            e["version"] = e.get("version", 1) + 1          # que un editor abierto lo tome como más nuevo
        return e

    def borrar(i: str) -> None:
        e = por_id.get(i)
        if e is not None and not e.get("isDeleted"):
            caras._tocar(e, isDeleted=True)

    for i in sorted(tocadas, key=lambda i: nuevas[i].get("edge") == "1"):
        c = nuevas[i]
        previa = viejas.get(i)
        estilo = caras._estilo(c.get("style", ""))
        estilo_previo = caras._estilo(previa.get("style", "")) if previa is not None else {}
        texto = caras._texto_de_etiqueta(c.get("value", ""))
        if c.get("edge") == "1":
            _flecha_desde_arista(i, c, estilo, estilo_previo, texto, nuevas, lugar, poner, borrar, por_id)
            continue
        r = lugar(i)
        if r is None:
            continue
        tipo, forma = _tipo_de_celda(estilo)
        campos: dict = {"x": r.x, "y": r.y, "width": r.w, "height": r.h}
        if previa is not None and i in por_id and not por_id[i].get("isDeleted"):
            vieja = _huella_celda(previa, viejas)
            nueva_h = _huella_celda(c, nuevas)
            if vieja[4] == nueva_h[4]:                 # no se movió: se queda donde está en el croquis
                campos = {}
                r = Rect(por_id[i]["x"], por_id[i]["y"], por_id[i]["width"], por_id[i]["height"])
            if vieja[5] == nueva_h[5] and vieja[8] == nueva_h[8]:
                texto_igual = True
            else:
                texto_igual = False
        else:
            texto_igual = False
        aspecto, aspecto_previo = _aspecto_de_celda(estilo), _aspecto_de_celda(estilo_previo) if previa is not None else {}
        existe = i in por_id and not por_id[i].get("isDeleted")
        antes_en = Rect(*(por_id[i][k] for k in ("x", "y", "width", "height"))) if existe else None
        for k, v in aspecto.items():
            if not existe or aspecto_previo.get(k) != v:
                campos[k] = v
        vinculo = caras.vinculo_de(c)
        if not existe or previa is None or caras.vinculo_de(previa) != vinculo:
            campos["link"] = vinculo
        cd = dict((por_id.get(i) or {}).get("customData") or {})
        if estilo.get("taller"):
            cd.update({"taller": estilo["taller"], "tipo": estilo.get("tallertipo", "caja"), "forma": forma})
            if estilo.get("tallercolor"):
                cd["color"] = estilo["tallercolor"]
        elif forma not in ("caja", "texto", "imagen"):
            cd["forma"] = forma
        if cd:
            campos["customData"] = cd
        grupo = cd.get("tipo") == "grupo" or estilo.get("container") == "1"
        if tipo == "rectangle":
            campos["roundness"] = {"type": 3} if estilo.get("rounded") == "1" or grupo else None
        if tipo == "text":
            campos.update(_texto_suelto(texto, estilo, r, cd, _es_propia(por_id.get(i))))
            campos.pop("backgroundColor", None)
            poner(i, "text", **campos)
            continue
        if tipo == "image":
            imagen = estilo.get("image", "")
            if imagen.startswith("data:"):
                if ";base64," not in imagen and "," in imagen:      # draw.io guarda "data:image/png,AAAA"
                    cabeza, cuerpo = imagen.split(",", 1)
                    imagen = f"{cabeza};base64,{cuerpo}" if not cabeza.endswith("svg+xml") else \
                        "data:image/svg+xml;base64," + base64.b64encode(unquote(cuerpo).encode()).decode()
                archivo = f"plano-{i}"
                doc.setdefault("files", {})[archivo] = {"id": archivo, "mimeType": imagen[5:].split(";")[0],
                                                       "dataURL": imagen, "created": 0}
                campos.update(fileId=archivo, status="saved", scale=[1, 1])
                poner(i, "image", **campos)
                continue
            tipo = "rectangle"
        if grupo:
            campos.setdefault("strokeStyle", "dashed")
        poner(i, tipo, **campos)
        if texto_igual and "x" not in campos:        # ni se movió ni cambió su texto: el texto queda como está
            continue
        # su texto
        tid = i + (ROTULO if grupo else TEXTO)
        previo_txt = next((e for e in elementos if not e.get("isDeleted") and e.get("containerId") == i
                           and e.get("type") == "text"), None) if not grupo else por_id.get(tid)
        if previo_txt is not None:
            tid = previo_txt["id"]
        if not texto:
            if previo_txt is not None:
                borrar(tid)
            continue
        if texto_igual and previo_txt is not None and antes_en and (antes_en.w, antes_en.h) == (r.w, r.h):
            caras._tocar(previo_txt, x=previo_txt["x"] + r.x - antes_en.x, y=previo_txt["y"] + r.y - antes_en.y)
            continue                                 # solo se movió: su texto viaja con ella, como está
        poner(tid, "text", **_texto_de_celda(i, texto, estilo, forma, grupo, r, _es_propia(previo_txt)))
    for i in borradas:
        borrar(i)
        for e in elementos:
            if e.get("containerId") == i or e["id"] in (i + TEXTO, i + ROTULO):
                borrar(e["id"])
    _pegar(elementos)
    return caras.croquis_a_bytes(doc)


def _huella_celda(c: ET.Element, celdas: dict[str, ET.Element]) -> tuple:
    estilo = caras._estilo(c.get("style", ""))
    g = c.find("mxGeometry")
    if c.get("vertex") == "1" and g is not None:
        ox, oy = _absoluto(celdas, c.get("parent"))
        lugar = tuple(round(v, 1) for v in (float(g.get("x", 0)) + ox, float(g.get("y", 0)) + oy,
                                             float(g.get("width", 0)), float(g.get("height", 0))))
    elif g is not None:     # una arista: sus quiebres, y sus puntas solo si están sueltas
        arreglo = g.find("Array")
        quiebres = [(round(float(q.get("x", 0))), round(float(q.get("y", 0)))) for q in arreglo.findall("mxPoint")] \
            if arreglo is not None else []
        puntas = [(q.get("as"), round(float(q.get("x", 0))), round(float(q.get("y", 0)))) for q in g.findall("mxPoint")
                  if (q.get("as") == "sourcePoint" and not c.get("source")) or (q.get("as") == "targetPoint" and not c.get("target"))]
        lugar = (tuple(quiebres), tuple(puntas))
    else:
        lugar = ()
    return (c.get("vertex"), c.get("edge"), c.get("source"), c.get("target"), lugar,
            caras._texto_de_etiqueta(c.get("value", "")), _tipo_de_celda(estilo),
            tuple(sorted(_aspecto_de_celda(estilo).items())), estilo.get("fontSize"), estilo.get("image"),
            estilo.get("endArrow"), estilo.get("startArrow"), estilo.get("rounded"), caras.vinculo_de(c))


def _flecha_desde_arista(i, c, estilo, estilo_previo, texto, nuevas, lugar, poner, borrar, por_id) -> None:
    g = c.find("mxGeometry")
    quiebres = []
    origen = destino = None
    if g is not None:
        for p in g.findall("mxPoint"):
            if p.get("as") == "sourcePoint":
                origen = (float(p.get("x", 0)), float(p.get("y", 0)))
            elif p.get("as") == "targetPoint":
                destino = (float(p.get("x", 0)), float(p.get("y", 0)))
        arreglo = g.find("Array")
        if arreglo is not None:
            quiebres = [(float(p.get("x", 0)), float(p.get("y", 0))) for p in arreglo.findall("mxPoint")]
    fuente, blanco = lugar(c.get("source") or ""), lugar(c.get("target") or "")

    def forma(cid: str | None) -> str:
        celda = nuevas.get(cid or "")
        return _tipo_de_celda(caras._estilo(celda.get("style", "")))[1] if celda is not None else "caja"
    if fuente is not None:
        hacia = quiebres[0] if quiebres else ((blanco.cx, blanco.cy) if blanco else destino or (fuente.cx + 100, fuente.cy))
        origen = borde(Pieza("x", forma=forma(c.get("source")), lugar=fuente), *hacia)
    if blanco is not None:
        desde = quiebres[-1] if quiebres else ((fuente.cx, fuente.cy) if fuente else origen or (blanco.cx - 100, blanco.cy))
        destino = borde(Pieza("x", forma=forma(c.get("target")), lugar=blanco), *desde)
    if origen is None or destino is None:
        return
    puntos = [origen, *quiebres, destino]
    x0, y0 = puntos[0]
    rel = [[round(px - x0, 1), round(py - y0, 1)] for px, py in puntos]
    xs, ys = [p[0] for p in rel], [p[1] for p in rel]
    aspecto = _aspecto_de_celda(estilo)
    campos = dict(x=x0, y=y0, width=max(xs) - min(xs), height=max(ys) - min(ys), points=rel, lastCommittedPoint=None,
                  endArrowhead="arrow" if estilo.get("endArrow", "classic") not in ("none", "") else None,
                  startArrowhead="arrow" if estilo.get("startArrow", "none") not in ("none", "") else None,
                  startBinding={"elementId": c.get("source"), "focus": 0, "gap": 6} if fuente is not None else None,
                  endBinding={"elementId": c.get("target"), "focus": 0, "gap": 6} if blanco is not None else None,
                  roundness={"type": 2})
    previo = _aspecto_de_celda(estilo_previo) if estilo_previo else {}
    for k in ("strokeColor", "strokeStyle"):
        if i not in por_id or previo.get(k) != aspecto[k]:
            campos[k] = aspecto[k]
    if estilo.get("taller"):
        desde_, _, hasta_ = estilo["taller"].partition("->")
        campos["customData"] = {"taller": estilo["taller"], "tipo": "flecha", "desde": desde_, "hasta": hasta_}
    tipo = "arrow" if campos["endArrowhead"] or campos["startArrowhead"] or fuente is not None or blanco is not None else "line"
    poner(i, tipo, **campos)
    tid = i + TEXTO
    if texto:
        mx, my = puntos[len(puntos) // 2] if len(puntos) > 2 else ((origen[0] + destino[0]) / 2, (origen[1] + destino[1]) / 2)
        poner(tid, "text", **_texto_de_flecha(i, texto, estilo, mx, my, _es_propia(por_id.get(tid))))
    elif tid in por_id:
        borrar(tid)


def _texto_de_flecha(i: str, texto: str, estilo: dict[str, str], mx: float, my: float, propia: bool = False) -> dict:
    """La etiqueta de una arista como texto del croquis, centrada en (mx, my)."""
    letra, _ = _letra(estilo, propia)
    ancho, alto, partido = medir(texto, "croquis", float("inf"), letra)
    datos = {"taller": estilo["taller"], "rol": "texto"} if estilo.get("taller") else {}
    if not propia:
        datos["escala"] = 1
    return dict(x=mx - ancho / 2, y=my - alto / 2, text="\n".join(partido), originalText=texto, fontSize=_corto(letra),
                fontFamily=5, textAlign="center", verticalAlign="middle", containerId=i, autoResize=True,
                lineHeight=1.25, width=ancho, height=alto, boundElements=None, customData=datos or None)


def _pegar(elementos: list[dict]) -> None:
    """Cada forma sabe qué tiene pegado (su texto y sus flechas), como pide Excalidraw."""
    vivos = {e["id"]: e for e in elementos if not e.get("isDeleted")}
    pegados: dict[str, list[dict]] = {}
    for e in vivos.values():
        if e.get("containerId") in vivos:
            pegados.setdefault(e["containerId"], []).append({"type": "text", "id": e["id"]})
        if e.get("type") == "arrow":
            for lado in ("startBinding", "endBinding"):
                b = e.get(lado) or {}
                if b.get("elementId") in vivos:
                    pegados.setdefault(b["elementId"], []).append({"type": "arrow", "id": e["id"]})
    for e in vivos.values():
        if e.get("type") == "text":
            continue
        nuevo = pegados.get(e["id"], [])
        if (e.get("boundElements") or []) != nuevo:
            e["boundElements"] = nuevo


# ================================================================ lo de antes

def con_la_letra_del_plano(croquis: bytes, plano: bytes) -> bytes | None:
    """Un croquis espejado antes de esta regla, con sus textos a la medida de las cajas; None si no hay nada
    que cambiar.

    Antes la letra del plano se multiplicaba siempre por `ESCALA` y los textos se salían: se los reconoce
    porque tienen justo esa letra (con otra, alguien la eligió). Si se sale la mayoría, el dibujo vino del
    plano y van todos con la letra del plano, así queda parejo. Si no, nació en el croquis: solo se tocan
    los que se salen, con la letra más grande que entre."""
    doc = json.loads(croquis)
    vivos = {e["id"]: e for e in doc.get("elements", []) if not e.get("isDeleted")}
    en_formas, otros = [], []                        # (celda, su estilo, su texto, el elemento con el texto)
    for i, c in _celdas_plano(plano).items():
        estilo, texto, e = caras._estilo(c.get("style", "")), caras._texto_de_etiqueta(c.get("value", "")), vivos.get(i)
        if not texto or e is None or e.get("type") == "text":
            continue                                 # un texto suelto no tiene caja de la que salirse
        t = vivos.get(i + ROTULO) or _texto_pegado(vivos, i)
        if t is not None and _es_propia(t) and caras._lo_que_dice(t) == texto and t.get("fontSize") == _letra(estilo, True)[0]:
            (otros if t["id"].endswith(ROTULO) or e["type"] in ("arrow", "line") else en_formas).append((i, estilo, texto, t))

    def se_sale(i: str, estilo: dict[str, str], t: dict) -> bool:
        w, h = hueco(_tipo_de_celda(estilo)[1], vivos[i]["width"], vivos[i]["height"])
        return t["width"] > w + 1 or t["height"] > h + 1
    afuera = [x for x in en_formas if se_sale(x[0], x[1], x[3])]
    if not afuera:
        return None
    del_plano = len(afuera) * 2 > len(en_formas)
    for i, estilo, texto, t in en_formas + otros if del_plano else afuera:
        e = vivos[i]
        if e["type"] in ("arrow", "line"):
            campos = _texto_de_flecha(i, texto, estilo, t["x"] + t["width"] / 2, t["y"] + t["height"] / 2)
        else:
            campos = _texto_de_celda(i, texto, estilo, _tipo_de_celda(estilo)[1], t["id"].endswith(ROTULO),
                                     Rect(e["x"], e["y"], e["width"], e["height"]), propia=not del_plano)
        del campos["boundElements"]                  # lo que tenga pegado no cambia
        caras._tocar(t, **campos)
    return caras.croquis_a_bytes(doc)


# ================================================================ las dos

def reflejar(cara: str, antes: bytes | None, despues: bytes, otra: bytes | None) -> bytes | None:
    """La otra cara puesta al día con lo que cambió en `cara`; None si no cambia."""
    if cara == "croquis":
        return croquis_a_plano(antes, despues, otra)
    return plano_a_croquis(antes, despues, otra)


def lo_que_ya_tiene(cara: str, datos: bytes, otra: bytes | None) -> bytes:
    """`datos` sin lo que le falta a la otra cara: así reflejar(lo_que_ya_tiene, datos)
    lleva a la otra solo lo que no tiene (para juntar dos caras que se dibujaron por separado)."""
    if not otra:
        return b""
    if cara == "croquis":
        tiene = set(_celdas_plano(otra))
        doc = json.loads(datos)
        vivos = {e["id"]: e for e in doc.get("elements", []) if not e.get("isDeleted")}

        def presente(e: dict) -> bool:
            if e.get("type") == "text" and e.get("containerId"):
                return e["containerId"] in tiene
            if e["id"].endswith(ROTULO):
                return e["id"][: -len(ROTULO)] in tiene
            return e["id"] in tiene
        doc["elements"] = [e for e in vivos.values() if presente(e)]
        return caras.croquis_a_bytes(doc)
    tiene = {e["id"] for e in json.loads(otra).get("elements", []) if not e.get("isDeleted")}
    mxfile, _ = caras.leer_plano(datos)
    raiz = caras._raiz_del_plano(mxfile)
    for c in list(raiz):
        if c.get("id") not in ("0", "1") and c.get("id") not in tiene:
            raiz.remove(c)
    return caras.plano_a_bytes(mxfile)
