"""Las dos caras de un dibujo: leerlas al modelo y ponerlas al día desde él.

- croquis: un archivo de Excalidraw (JSON). Cada pieza con nombre es un
  elemento con id `taller:<nombre>` (y su texto, `taller:<nombre>:texto`); un
  grupo es un rectángulo punteado con su rótulo (`taller:<nombre>:rotulo`);
  una flecha, `taller:<desde>-><hasta>`. El grupo de una pieza se lee por
  dónde está: el grupo más chico que contiene su centro.
- plano: un archivo de draw.io (mxfile). Cada pieza con nombre es una celda
  con id `taller:<nombre>` y `taller=<nombre>` en su estilo; un grupo es un
  contenedor, y lo de adentro cuelga de él (con coordenadas relativas).

Una pieza puede llevar un vínculo (un link: la tarjeta de Jira de esa caja).
En el croquis es el `link` del elemento; en el plano, draw.io lo guarda
envolviendo la celda en un `<UserObject link=…>`. Al leer, cada celda envuelta
se aplana (la celda con su id y su etiqueta, y lo del envoltorio guardado en
`tallerobjeto`); al escribir se vuelve a envolver. Así todo lo demás trabaja con
celdas simples, y lo que alguien le agregó a mano a una celda (un tooltip, un
link) se conserva.

Poner al día es pieza por pieza: lo que tiene nombre se crea, se cambia o se
borra; lo dibujado a mano sin nombre no se toca. Un color, una forma o un
estilo que alguien cambió a mano se respeta mientras el trazo no diga otro.
"""
from __future__ import annotations

import base64
import copy
import json
import random
import re
import time
import xml.etree.ElementTree as ET
import zlib
from html import escape, unescape
from urllib.parse import unquote

from .dibujo import NOTA_COLOR, LETRA, Flecha, Modelo, Pieza, Rect, borde, colores, medir, relleno, tamano
from .acomodar import ROTULO

PREFIJO = "taller:"


# ================================================================ croquis (Excalidraw)

FORMA_EXCALIDRAW = {"caja": "rectangle", "rombo": "diamond", "círculo": "ellipse", "cilindro": "rectangle",
                    "nube": "ellipse", "persona": "ellipse", "texto": "rectangle"}


def croquis_vacio() -> dict:
    return {"type": "excalidraw", "version": 2, "source": "taller",
            "elements": [], "appState": {"viewBackgroundColor": "#ffffff", "gridSize": None}, "files": {}}


def leer_croquis(datos: bytes | str) -> tuple[dict, Modelo]:
    doc = json.loads(datos) if datos else croquis_vacio()
    modelo = Modelo()
    vivos = [e for e in doc.get("elements", []) if not e.get("isDeleted")]
    por_id = {e["id"]: e for e in vivos}
    nombrados: set[str] = set()
    for e in vivos:
        cd = e.get("customData") or {}
        nombre = cd.get("taller")
        if not nombre or e["id"] != PREFIJO + nombre or cd.get("tipo") == "flecha":
            continue
        texto_el = por_id.get(f"{PREFIJO}{nombre}:texto") or por_id.get(f"{PREFIJO}{nombre}:rotulo") \
            or (e if e["type"] == "text" else None)
        modelo.piezas[nombre] = Pieza(nombre, tipo=cd.get("tipo", "caja"), texto=_lo_que_dice(texto_el),
                                      forma=cd.get("forma", "caja"), color=cd.get("color"),
                                      lugar=Rect(e["x"], e["y"], e["width"], e["height"]), junto=cd.get("junto"),
                                      vinculo=e.get("link") or None, letra=(texto_el or {}).get("fontSize") or None,
                                      afuera=bool(texto_el) and texto_el["y"] >= e["y"] + e["height"] - 1)
        nombrados.add(e["id"])
        if texto_el:
            nombrados.add(texto_el["id"])
    for e in vivos:
        cd = e.get("customData") or {}
        if cd.get("tipo") == "flecha" and e["type"] == "arrow" and e["id"] == PREFIJO + f"{cd.get('desde')}->{cd.get('hasta')}":
            if cd.get("desde") in modelo.piezas and cd.get("hasta") in modelo.piezas:
                texto_el = por_id.get(e["id"] + ":texto")
                f = Flecha(cd["desde"], cd["hasta"], (texto_el or {}).get("originalText") or "",
                           doble=bool(e.get("startArrowhead")), punteada=e.get("strokeStyle") == "dashed")
                modelo.flechas[f.id] = f
                nombrados.add(e["id"])
                if texto_el:
                    nombrados.add(texto_el["id"])
    _grupos_por_lugar(modelo)
    for e in vivos:
        if e["id"] in nombrados or e.get("containerId") in nombrados:
            continue
        modelo.sueltos.append(_caja_de(e))
    return doc, modelo


def _lo_que_dice(texto_el: dict | None) -> str:
    """El texto de un elemento, sin los cortes que le puso el editor para que entre."""
    return (texto_el or {}).get("originalText") or (texto_el or {}).get("text") or ""


def _caja_de(e: dict) -> Rect:
    if e.get("points"):
        xs = [e["x"] + p[0] for p in e["points"]]
        ys = [e["y"] + p[1] for p in e["points"]]
        return Rect(min(xs), min(ys), max(xs) - min(xs) or 1, max(ys) - min(ys) or 1)
    return Rect(e["x"], e["y"], e.get("width", 1) or 1, e.get("height", 1) or 1)


def _grupos_por_lugar(modelo: Modelo) -> None:
    """En el croquis el grupo de cada pieza es el más chico que la contiene."""
    grupos = [p for p in modelo.piezas.values() if p.tipo == "grupo" and p.lugar]
    for p in modelo.piezas.values():
        if not p.lugar:
            continue
        cx, cy = p.lugar.cx, p.lugar.cy
        dentro = [g for g in grupos if g.id != p.id and g.lugar.contiene(cx, cy)
                  and g.lugar.area() > p.lugar.area()]
        p.en = min(dentro, key=lambda g: g.lugar.area()).id if dentro else None


def _nuevo_elemento(tipo: str, id: str, **campos) -> dict:
    base = {"id": id, "type": tipo, "x": 0, "y": 0, "width": 1, "height": 1, "angle": 0,
            "strokeColor": "#1e1e1e", "backgroundColor": "transparent", "fillStyle": "solid", "strokeWidth": 2,
            "strokeStyle": "solid", "roughness": 1, "opacity": 100, "groupIds": [], "frameId": None,
            "roundness": None, "seed": random.randint(1, 2**31 - 1), "version": 1,
            "versionNonce": random.randint(1, 2**31 - 1), "isDeleted": False, "boundElements": [],
            "updated": int(time.time() * 1000), "link": None, "locked": False}
    base.update(campos)
    return base


def _tocar(e: dict, **campos) -> None:
    """Cambia campos de un elemento; si algo cambió, sube su versión (así el editor sabe)."""
    cambio = False
    for k, v in campos.items():
        if e.get(k) != v:
            e[k] = v
            cambio = True
    if cambio:
        e["version"] = e.get("version", 1) + 1
        e["versionNonce"] = random.randint(1, 2**31 - 1)
        e["updated"] = int(time.time() * 1000)


def _texto_excalidraw(id: str, texto: str, contenedor: str | None, ancho_max: float | None,
                      tam: float | None = None) -> dict:
    letra = LETRA["croquis"]
    w, h, renglones = medir(texto, "croquis", ancho_max, tam)
    return _nuevo_elemento("text", id, text="\n".join(renglones), originalText=texto, fontSize=tam or letra["tam"],
                           fontFamily=5, textAlign="center" if contenedor else "left",
                           verticalAlign="middle" if contenedor else "top", containerId=contenedor,
                           autoResize=True, lineHeight=letra["interlineado"], width=round(w, 1), height=round(h, 1),
                           boundElements=None)


def poner_al_dia_croquis(doc: dict, modelo: Modelo, movidas: set[str]) -> dict:
    elementos: list[dict] = doc.setdefault("elements", [])
    por_id = {e["id"]: e for e in elementos}
    nuevos_fondo: list[dict] = []        # los grupos nuevos van atrás de todo
    nuevos: list[dict] = []
    vivos: set[str] = set()

    def asegurar(id: str, tipo: str, fondo: bool = False, **campos) -> dict:
        e = por_id.get(id)
        if e is None or e.get("isDeleted"):
            if e is not None:
                elementos.remove(e)
            e = _nuevo_elemento(tipo, id, **campos)
            por_id[id] = e
            (nuevos_fondo if fondo else nuevos).append(e)
        else:
            # el color que alguien puso a mano se respeta, salvo que el trazo cambie el color
            antes = (e.get("customData") or {}).get("color")
            despues = (campos.get("customData") or {}).get("color", antes)
            if antes == despues:
                campos = {k: v for k, v in campos.items() if k not in ("strokeColor", "backgroundColor")}
            if e["type"] != tipo:
                _tocar(e, type=tipo)
            _tocar(e, **campos)
        vivos.add(id)
        return e

    def hay(id: str) -> dict | None:
        e = por_id.get(id)
        return e if e is not None and not e.get("isDeleted") else None

    def texto_quieto(p: Pieza, tid: str) -> bool:
        """El texto de una pieza que no cambió de texto ni de tamaño: viaja con ella y queda como está, con
        la letra que tiene (la que vino del plano, o la que alguien eligió a mano). Va antes de poner la forma."""
        e, t = hay(PREFIJO + p.id), hay(tid)
        if not e or not t or p.letra is None or _lo_que_dice(t) != p.texto \
                or (e["width"], e["height"]) != (p.lugar.w, p.lugar.h):
            return False
        _tocar(t, x=t["x"] + p.lugar.x - e["x"], y=t["y"] + p.lugar.y - e["y"])
        vivos.add(tid)
        return True

    def datos_de_texto(tid: str, letra: float | None, **datos) -> dict:
        """Si el texto sigue con su letra, sigue sabiendo cuánto es de la del plano (`escala`, ver espejo.py)."""
        escala = ((hay(tid) or {}).get("customData") or {}).get("escala") if letra else None
        return {**datos, "escala": escala} if escala else datos

    for p in sorted(modelo.piezas.values(), key=lambda p: p.tipo != "grupo"):
        if not p.lugar:
            continue
        r = p.lugar
        datos = {"taller": p.id, "tipo": p.tipo, "forma": p.forma}
        if p.color:
            datos["color"] = p.color
        if p.junto:
            datos["junto"] = p.junto
        if p.tipo == "grupo":
            fondo, contorno = colores(p.color, "croquis") or ("transparent", "#868e96")
            tid = f"{PREFIJO}{p.id}:rotulo"
            quieto = texto_quieto(p, tid)
            e = asegurar(PREFIJO + p.id, "rectangle", fondo=True, x=r.x, y=r.y, width=r.w, height=r.h,
                         strokeStyle="dashed", backgroundColor=fondo if p.color else "transparent",
                         strokeColor=contorno, roundness={"type": 3}, customData=datos, fillStyle="solid",
                         link=p.vinculo)
            if quieto:
                continue
            t = _texto_excalidraw(tid, p.texto, None, r.w - 24, p.letra)
            asegurar(tid, "text", x=r.x + 14, y=r.y + (ROTULO["croquis"] - t["height"]) / 2 + 2,
                              text=t["text"], originalText=p.texto, width=t["width"], height=t["height"],
                              fontSize=t["fontSize"], fontFamily=5, textAlign="left", verticalAlign="top",
                              containerId=None, autoResize=True, lineHeight=t["lineHeight"], boundElements=None,
                              strokeColor="#495057",
                              customData=datos_de_texto(tid, p.letra, taller=p.id, rol="rotulo"))
            continue
        if p.tipo == "nota":
            fondo, contorno = colores(p.color, "croquis") or NOTA_COLOR["croquis"]
        else:
            fondo, contorno = colores(p.color, "croquis") or ("#ffffff", "#1e1e1e")
        tipo = FORMA_EXCALIDRAW.get(p.forma, "rectangle")
        campos = dict(x=r.x, y=r.y, width=r.w, height=r.h, customData=datos, link=p.vinculo,
                      roundness={"type": 3} if tipo == "rectangle" else {"type": 2})
        if p.forma == "texto":
            campos.update(strokeColor="transparent", backgroundColor="transparent")
        else:
            campos.update(backgroundColor=fondo, strokeColor=contorno)
        tid = f"{PREFIJO}{p.id}:texto"
        quieto = texto_quieto(p, tid)
        e = asegurar(PREFIJO + p.id, tipo, **campos)
        if quieto:
            continue
        # las cajas se guardan en números enteros: el pixel de más es para que el redondeo no corte un renglón
        hasta = r.w - 2 * relleno("croquis", p.letra)[0] + 1 if p.forma != "texto" else None
        t = _texto_excalidraw(tid, p.texto, e["id"], hasta, p.letra)
        asegurar(tid, "text", x=r.cx - t["width"] / 2, y=r.cy - t["height"] / 2, text=t["text"],
                 originalText=p.texto, width=t["width"], height=t["height"], fontSize=t["fontSize"], fontFamily=5,
                 textAlign="center", verticalAlign="middle", containerId=e["id"], autoResize=True,
                 lineHeight=t["lineHeight"], boundElements=None,
                 customData=datos_de_texto(tid, p.letra, taller=p.id, rol="texto"))
    # flechas
    for f in modelo.flechas.values():
        a, b = modelo.piezas.get(f.desde), modelo.piezas.get(f.hasta)
        if not (a and b and a.lugar and b.lugar):
            continue
        fid = PREFIJO + f.id
        previa = por_id.get(fid)
        recalcular = previa is None or previa.get("isDeleted") or f.desde in movidas or f.hasta in movidas
        datos = {"taller": f.id, "tipo": "flecha", "desde": f.desde, "hasta": f.hasta}
        campos = dict(customData=datos, strokeStyle="dashed" if f.punteada else "solid",
                      startArrowhead="arrow" if f.doble else None, endArrowhead="arrow",
                      startBinding={"elementId": PREFIJO + f.desde, "focus": 0, "gap": 6},
                      endBinding={"elementId": PREFIJO + f.hasta, "focus": 0, "gap": 6}, roundness={"type": 2})
        if recalcular:
            (x1, y1), (x2, y2) = borde(a, b.lugar.cx, b.lugar.cy), borde(b, a.lugar.cx, a.lugar.cy)
            campos.update(x=x1, y=y1, width=abs(x2 - x1), height=abs(y2 - y1), points=[[0, 0], [x2 - x1, y2 - y1]],
                          lastCommittedPoint=None)
        e = asegurar(fid, "arrow", **campos)
        if f.texto:
            tid = fid + ":texto"
            previo = hay(tid)
            if previo and not recalcular and _lo_que_dice(previo) == f.texto:
                vivos.add(tid)
                continue
            letra = previo["fontSize"] if previo and a.letra and b.letra else None
            px, py = e["x"] + e["points"][-1][0] / 2, e["y"] + e["points"][-1][1] / 2
            t = _texto_excalidraw(tid, f.texto, fid, 200, letra or 16)
            asegurar(tid, "text", x=px - t["width"] / 2, y=py - t["height"] / 2, text=t["text"],
                     originalText=f.texto, width=t["width"], height=t["height"], fontSize=t["fontSize"], fontFamily=5,
                     textAlign="center", verticalAlign="middle", containerId=fid, autoResize=True,
                     lineHeight=t["lineHeight"], boundElements=None,
                     customData=datos_de_texto(tid, letra, taller=f.id, rol="texto"))
    # lo que tenía nombre y ya no está: se borra (el editor entiende isDeleted)
    for e in elementos:
        cd = e.get("customData") or {}
        if e["id"].startswith(PREFIJO) and e["id"] not in vivos and not e.get("isDeleted") and cd.get("taller"):
            _tocar(e, isDeleted=True)
    elementos[:0] = nuevos_fondo
    elementos.extend(nuevos)
    # cada forma sabe qué le está pegado (texto y flechas)
    pegados: dict[str, list[dict]] = {}
    for e in elementos:
        if e.get("isDeleted"):
            continue
        if e.get("containerId"):
            pegados.setdefault(e["containerId"], []).append({"type": "text", "id": e["id"]})
        if e["type"] == "arrow":
            for lado in ("startBinding", "endBinding"):
                if e.get(lado) and e[lado].get("elementId"):
                    pegados.setdefault(e[lado]["elementId"], []).append({"type": "arrow", "id": e["id"]})
    for e in elementos:
        if e["id"].startswith(PREFIJO) and not e.get("isDeleted") and e["type"] != "text":
            previos = [b for b in (e.get("boundElements") or []) if not b["id"].startswith(PREFIJO)
                       and b["id"] in por_id and not por_id[b["id"]].get("isDeleted")]
            _tocar(e, boundElements=previos + pegados.get(e["id"], []))
    return doc


def croquis_a_bytes(doc: dict) -> bytes:
    return (json.dumps(doc, ensure_ascii=False, indent=1) + "\n").encode("utf-8")


# ================================================================ plano (draw.io)

ESTILO_FORMA = {
    "caja": "rounded=1;whiteSpace=wrap;html=1;arcSize=12;",
    "rombo": "rhombus;whiteSpace=wrap;html=1;",
    "círculo": "ellipse;whiteSpace=wrap;html=1;",
    "cilindro": "shape=cylinder3;whiteSpace=wrap;html=1;boundedLbl=1;backgroundOutline=1;size=12;",
    "nube": "ellipse;shape=cloud;whiteSpace=wrap;html=1;",
    "persona": "shape=umlActor;verticalLabelPosition=bottom;verticalAlign=top;html=1;outlineConnect=0;",
    "texto": "text;html=1;align=center;verticalAlign=middle;whiteSpace=wrap;strokeColor=none;fillColor=none;",
}
ESTILO_GRUPO = ("rounded=1;whiteSpace=wrap;html=1;container=1;collapsible=0;dashed=1;arcSize=4;"
                "verticalAlign=top;align=left;spacingLeft=12;spacingTop=6;fontStyle=1;fontColor=#555555;")
ESTILO_NOTA = "shape=note;whiteSpace=wrap;html=1;size=14;"
ESTILO_FLECHA = "edgeStyle=none;rounded=0;html=1;endArrow=classic;labelBackgroundColor=#ffffff;"
CLAVES_TALLER = ("taller", "tallertipo", "tallerforma", "tallercolor", "tallerjunto")
OBJETO = "tallerobjeto"     # en memoria: la celda venía envuelta (UserObject) y esto tenía el envoltorio
ENVOLTORIOS = ("UserObject", "object")


def plano_vacio() -> ET.Element:
    mxfile = ET.Element("mxfile", host="taller")
    diagrama = ET.SubElement(mxfile, "diagram", id="taller", name="Página 1")
    modelo = ET.SubElement(diagrama, "mxGraphModel", dx="1200", dy="800", grid="1", gridSize="10", guides="1",
                           tooltips="1", connect="1", arrows="1", fold="1", page="0", pageScale="1",
                           background="#ffffff", math="0", shadow="0")
    raiz = ET.SubElement(modelo, "root")
    ET.SubElement(raiz, "mxCell", id="0")
    ET.SubElement(raiz, "mxCell", id="1", parent="0")
    return mxfile


def _estilo(s: str) -> dict[str, str]:
    """El estilo de draw.io como diccionario (las palabras sueltas, como `rhombus`, quedan con valor '')."""
    fuera: dict[str, str] = {}
    for parte in (s or "").split(";"):
        if not parte:
            continue
        k, igual, v = parte.partition("=")
        fuera[k] = v if igual else ""
    return fuera


def _estilo_a_texto(d: dict[str, str]) -> str:
    return "".join(f"{k}={v};" if v != "" or k in CLAVES_TALLER else f"{k};" for k, v in d.items())


def _raiz_del_plano(mxfile: ET.Element) -> ET.Element:
    diagrama = mxfile.find("diagram")
    if diagrama is None:
        raise ValueError("el plano no tiene ninguna página")
    modelo = diagrama.find("mxGraphModel")
    if modelo is None:                     # comprimido: base64 + deflate crudo + URL
        crudo = (diagrama.text or "").strip()
        xml = unquote(zlib.decompress(base64.b64decode(crudo), -15).decode("utf-8"))
        modelo = ET.fromstring(xml)
        diagrama.text = None
        diagrama.append(modelo)
    raiz = modelo.find("root")
    if raiz is None:
        raiz = ET.SubElement(modelo, "root")
    _aplanar(raiz)
    return raiz


def _aplanar(raiz: ET.Element) -> None:
    """Cada `<UserObject id label …><mxCell …/></UserObject>` pasa a ser su celda, con
    el id y la etiqueta del envoltorio y lo demás del envoltorio en `tallerobjeto`."""
    for i, c in enumerate(list(raiz)):
        if c.tag not in ENVOLTORIOS:
            continue
        celda = c.find("mxCell")
        if celda is None:
            continue
        resto = {k: v for k, v in c.attrib.items() if k not in ("id", "label")}
        celda.set("id", c.get("id", ""))
        celda.set("value", c.get("label", ""))
        celda.set(OBJETO, json.dumps({"tag": c.tag, "attrs": resto}, ensure_ascii=False, sort_keys=True))
        raiz[i] = celda


def _envolver(raiz: ET.Element) -> None:
    """Lo inverso de _aplanar, para guardar: draw.io quiere el envoltorio."""
    for i, c in enumerate(list(raiz)):
        objeto = c.get(OBJETO)
        if c.tag != "mxCell" or objeto is None:
            continue
        d = json.loads(objeto)
        del c.attrib[OBJETO]
        envoltorio = ET.Element(d.get("tag") or "UserObject",
                                {"label": c.attrib.pop("value", ""), **d.get("attrs", {}), "id": c.attrib.pop("id", "")})
        envoltorio.append(c)
        raiz[i] = envoltorio


def vinculo_de(c: ET.Element | None) -> str | None:
    """El link de una celda (el de draw.io, que vive en su envoltorio)."""
    objeto = c.get(OBJETO) if c is not None else None
    return (json.loads(objeto).get("attrs", {}).get("link") or None) if objeto else None


def poner_vinculo(c: ET.Element, url: str | None) -> None:
    objeto = c.get(OBJETO)
    d = json.loads(objeto) if objeto else {"tag": "UserObject", "attrs": {}}
    if url:
        d.setdefault("attrs", {})["link"] = url
    else:
        d.setdefault("attrs", {}).pop("link", None)
    if d["attrs"]:
        c.set(OBJETO, json.dumps(d, ensure_ascii=False, sort_keys=True))
    elif objeto is not None:
        del c.attrib[OBJETO]


def _texto_de_etiqueta(valor: str) -> str:
    v = re.sub(r"<br\s*/?>|</div>\s*<div>|</p>\s*<p>", "\n", valor or "", flags=re.I)
    v = re.sub(r"<[^>]+>", "", v)
    return unescape(v).strip()


def _etiqueta(texto: str) -> str:
    return escape(texto, quote=False).replace("\n", "<br>")


def leer_plano(datos: bytes | str) -> tuple[ET.Element, Modelo]:
    mxfile = ET.fromstring(datos) if datos else plano_vacio()
    if mxfile.tag == "mxGraphModel":            # un modelo suelto: se envuelve
        envuelto = plano_vacio()
        d = envuelto.find("diagram")
        d.remove(d.find("mxGraphModel"))
        d.append(mxfile)
        mxfile = envuelto
    raiz = _raiz_del_plano(mxfile)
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

    modelo = Modelo()
    nombrados = set()
    for c in raiz:
        e = _estilo(c.get("style", ""))
        nombre = e.get("taller")
        if not nombre or c.get("id") != PREFIJO + nombre:
            continue
        if c.get("vertex") == "1":
            padre = celdas.get(c.get("parent"))
            en = None
            if padre is not None:
                pe = _estilo(padre.get("style", ""))
                if pe.get("taller") and padre.get("id") == PREFIJO + pe["taller"]:
                    en = pe["taller"]
            p = Pieza(nombre, tipo=e.get("tallertipo", "caja"), texto=_texto_de_etiqueta(c.get("value", "")),
                      forma=e.get("tallerforma", "caja"), color=e.get("tallercolor") or None,
                      en=en, lugar=lugar(c), junto=e.get("tallerjunto") or None, vinculo=vinculo_de(c))
            if p.forma == "persona" and p.lugar:          # el lugar incluye su nombre, abajo
                w, h = tamano(p, "plano")                  # el inverso de lo que hace escribir
                p.lugar = Rect(p.lugar.cx - w / 2, p.lugar.y, w, h)
            modelo.piezas[nombre] = p
            nombrados.add(c.get("id"))
    for c in raiz:
        e = _estilo(c.get("style", ""))
        if c.get("edge") == "1" and e.get("taller") and c.get("id") == PREFIJO + e["taller"]:
            desde = (c.get("source") or "").removeprefix(PREFIJO)
            hasta = (c.get("target") or "").removeprefix(PREFIJO)
            if desde in modelo.piezas and hasta in modelo.piezas:
                f = Flecha(desde, hasta, _texto_de_etiqueta(c.get("value", "")),
                           doble=e.get("startArrow", "none") not in ("none", ""), punteada=e.get("dashed") == "1")
                modelo.flechas[f.id] = f
                nombrados.add(c.get("id"))
    for c in raiz:
        if c.get("id") in nombrados or c.get("vertex") != "1":
            continue
        r = lugar(c)
        padre = celdas.get(c.get("parent"))
        if r and (padre is None or padre.get("id") not in nombrados):
            modelo.sueltos.append(r)
    return mxfile, modelo


def poner_al_dia_plano(mxfile: ET.Element, modelo: Modelo, movidas: set[str]) -> ET.Element:
    raiz = _raiz_del_plano(mxfile)
    celdas = {c.get("id"): c for c in raiz}
    vivos = {"0", "1"}
    # primero los grupos de afuera hacia adentro, así el padre existe antes que el hijo
    orden = sorted((p for p in modelo.piezas.values() if p.lugar), key=lambda p: len(modelo.ancestros(p.id)))
    for p in orden:
        cid = PREFIJO + p.id
        c = celdas.get(cid)
        nueva = c is None
        if nueva:
            c = ET.SubElement(raiz, "mxCell", id=cid, vertex="1")
            celdas[cid] = c
        padre_id = PREFIJO + p.en if p.en and modelo.piezas.get(p.en) and modelo.piezas[p.en].lugar else "1"
        c.set("parent", padre_id)
        c.set("value", _etiqueta(p.texto))
        # el estilo: el de la forma si es nueva o si el trazo la cambió; lo demás, lo que haya
        previo = _estilo(c.get("style", ""))
        if nueva or previo.get("tallerforma", "caja") != p.forma or previo.get("tallertipo", "caja") != p.tipo:
            base = ESTILO_GRUPO if p.tipo == "grupo" else ESTILO_NOTA if p.tipo == "nota" else ESTILO_FORMA[p.forma]
            estilo = _estilo(base)
            estilo["fontSize"] = "14" if p.tipo != "grupo" else "13"
        else:
            estilo = previo
        par = colores(p.color, "plano")
        if p.tipo == "nota" and not par and nueva:
            par = NOTA_COLOR["plano"]
        if par and (nueva or previo.get("tallercolor", "") != (p.color or "")):
            estilo["fillColor"], estilo["strokeColor"] = par
        if p.tipo == "grupo" and not p.color and nueva:
            estilo["fillColor"], estilo["strokeColor"] = "none", "#999999"
        for k in CLAVES_TALLER:
            estilo.pop(k, None)
        estilo["taller"] = p.id
        estilo["tallertipo"] = p.tipo
        estilo["tallerforma"] = p.forma
        if p.color:
            estilo["tallercolor"] = p.color
        if p.junto:
            estilo["tallerjunto"] = p.junto
        c.set("style", _estilo_a_texto(estilo))
        poner_vinculo(c, p.vinculo)
        g = c.find("mxGeometry")
        if g is None:
            g = ET.SubElement(c, "mxGeometry", attrib={"as": "geometry"})
        ox, oy = 0.0, 0.0
        if padre_id != "1":
            pr = modelo.piezas[p.en].lugar
            ox, oy = pr.x, pr.y
        x, y, w, h = p.lugar.x - ox, p.lugar.y - oy, p.lugar.w, p.lugar.h
        if p.forma == "persona" and p.tipo == "caja":
            x, w, h = x + (w - 40) / 2, 40, 70
        for k, v in (("x", x), ("y", y), ("width", w), ("height", h)):
            g.set(k, _num(v))
        vivos.add(cid)
    for f in modelo.flechas.values():
        a, b = modelo.piezas.get(f.desde), modelo.piezas.get(f.hasta)
        if not (a and b and a.lugar and b.lugar):
            continue
        cid = PREFIJO + f.id
        c = celdas.get(cid)
        nueva = c is None
        if nueva:
            c = ET.SubElement(raiz, "mxCell", id=cid, edge="1", parent="1")
            ET.SubElement(c, "mxGeometry", relative="1", attrib={"as": "geometry"})
            celdas[cid] = c
        c.set("source", PREFIJO + f.desde)
        c.set("target", PREFIJO + f.hasta)
        c.set("value", _etiqueta(f.texto))
        estilo = _estilo(ESTILO_FLECHA) if nueva else _estilo(c.get("style", ""))
        estilo["dashed"] = "1" if f.punteada else "0"
        estilo["startArrow"] = "classic" if f.doble else "none"
        estilo["fontSize"] = estilo.get("fontSize", "12")
        estilo["taller"] = f.id
        c.set("style", _estilo_a_texto(estilo))
        vivos.add(cid)
    # lo que tenía nombre y ya no está; lo que colgaba de un grupo borrado pasa a su abuelo
    for c in list(raiz):
        cid = c.get("id") or ""
        if cid.startswith(PREFIJO) and cid not in vivos and _estilo(c.get("style", "")).get("taller"):
            for hijo in raiz:
                if hijo.get("parent") == cid:
                    hijo.set("parent", c.get("parent") or "1")
            raiz.remove(c)
    # draw.io quiere al padre antes que al hijo
    _ordenar_padres(raiz)
    return mxfile


def _ordenar_padres(raiz: ET.Element) -> None:
    celdas = list(raiz)
    por_id = {c.get("id"): c for c in celdas}
    hecho, fuera = set(), []

    def poner(c: ET.Element) -> None:
        if c.get("id") in hecho:
            return
        padre = por_id.get(c.get("parent"))
        if padre is not None and padre is not c:
            poner(padre)
        hecho.add(c.get("id"))
        fuera.append(c)
    for c in celdas:
        if c.get("edge") != "1":
            poner(c)
    for c in celdas:
        if c.get("edge") == "1":
            poner(c)
    for c in celdas:
        raiz.remove(c)
    raiz.extend(fuera)


def _num(v: float) -> str:
    return str(int(round(v))) if abs(v - round(v)) < 0.05 else f"{v:.1f}"


def plano_a_bytes(mxfile: ET.Element) -> bytes:
    mxfile = copy.deepcopy(mxfile)               # el que llega sigue aplanado para quien lo use después
    for modelo in mxfile.iter("mxGraphModel"):
        raiz = modelo.find("root")
        if raiz is not None:
            _envolver(raiz)
    ET.indent(mxfile, space="  ")
    return ET.tostring(mxfile, encoding="utf-8", xml_declaration=False) + b"\n"


# ================================================================ las dos juntas

def leer(cara: str, datos: bytes | None):
    return leer_croquis(datos) if cara == "croquis" else leer_plano(datos)


def escribir(cara: str, doc, modelo: Modelo, movidas: set[str]) -> bytes:
    if cara == "croquis":
        return croquis_a_bytes(poner_al_dia_croquis(doc, modelo, movidas))
    return plano_a_bytes(poner_al_dia_plano(doc, modelo, movidas))


# ================================================================ juntar dos manos

def fusionar_croquis(actual: bytes, entrante: bytes) -> bytes:
    """Lo que había (lo dibujó otro mientras tanto) y lo que llega, juntos por
    elemento: gana la versión más alta de cada uno (a igual versión, lo que
    llega). Excalidraw sube la versión de un elemento con cada cambio."""
    a, e = json.loads(actual), json.loads(entrante)
    por_id: dict[str, dict] = {}
    for x in a.get("elements", []):
        por_id[x["id"]] = x
    for x in e.get("elements", []):
        y = por_id.get(x["id"])
        if y is None or x.get("version", 0) >= y.get("version", 0):
            por_id[x["id"]] = x
    orden = [x["id"] for x in e.get("elements", [])]
    vistos = set(orden)
    orden += [x["id"] for x in a.get("elements", []) if x["id"] not in vistos]
    e["elements"] = [por_id[i] for i in orden]
    e["files"] = {**(a.get("files") or {}), **(e.get("files") or {})}
    return croquis_a_bytes(e)


def fusionar_plano(base: bytes | None, actual: bytes, entrante: bytes) -> bytes:
    """Tres manos, celda por celda: `base` es de donde partió quien guarda,
    `actual` lo que hay (otro dibujó mientras tanto), `entrante` lo que llega.
    Lo que solo cambió el otro se queda; lo que cambiaron los dos, gana lo que
    llega. Sin base, gana lo que llega (lo de antes queda en el hilo)."""
    if not base:
        return entrante
    def celdas(datos: bytes):
        mxfile, _ = leer_plano(datos)
        raiz = _raiz_del_plano(mxfile)
        return mxfile, raiz, {c.get("id"): c for c in raiz}
    _, _, b = celdas(base)
    _, _, s = celdas(actual)
    mxfile, raiz, u = celdas(entrante)
    firma = lambda c: ET.tostring(c)  # noqa: E731
    for cid, celda in s.items():
        previa = b.get(cid)
        if previa is None:
            if cid not in u:                         # la agregó el otro
                raiz.append(celda)
        elif firma(celda) != firma(previa) and cid in u and firma(u[cid]) == firma(previa):
            raiz.remove(u[cid])                      # la cambió solo el otro
            raiz.append(celda)
    for cid, previa in b.items():
        if cid not in s and cid in u and firma(u[cid]) == firma(previa):
            raiz.remove(u[cid])                      # la borró el otro y acá no se tocó
    _ordenar_padres(raiz)
    return plano_a_bytes(mxfile)
