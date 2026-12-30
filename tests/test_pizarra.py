"""La pizarra: la tercera cara, en Confluence. El plano pasado al SVG de las
pizarras, la vista, el parche que la reescribe y la réplica (contra un
Confluence de mentira: sin red)."""
import json
import re
import xml.etree.ElementTree as ET
from itertools import combinations

import pytest
from starlette.testclient import TestClient

from taller import pizarra
from taller.confluence import Pizarras, SinConfluence, huella, parche
from taller.dibujos import Dibujos
from taller.mesa import Mesa
from taller.puertas import Taller

from test_dibujos import CASA, PintorDePrueba
from test_taller import TOKEN, llamar, texto


def _plano(tmp_path, trazo_texto: str = CASA) -> bytes:
    d = Dibujos(Mesa(tmp_path / "m"))
    d.dibujar("casa", "plano", trazo_texto, "claude", "")
    return d.leer_bytes("casa", "plano")


def test_el_plano_pasa_a_las_piezas_de_una_pizarra(tmp_path):
    p = pizarra.desde_plano(_plano(tmp_path))
    por_id = {e.id: e for e in p.elementos}
    assert por_id["casa"].tipo == "seccion" and por_id["servidor"].en == "casa" and por_id["gpu"].en == "casa"
    assert por_id["proxy"].tipo == "forma" and por_id["proxy"].en == "servidor"
    assert por_id["modelos"].forma == "database"                   # el cilindro
    assert por_id["laptop"].tipo == "elipse"                      # la persona: Confluence no tiene muñeco
    assert por_id["idea"].tipo == "nota"
    flechas = {(c.desde, c.hasta): c for c in p.conectores}
    assert flechas[("laptop", "proxy")].texto == "https"
    assert ("taller", "gpu") not in flechas                       # a un grupo no va: las pizarras unen formas
    assert any("sin una caja en cada punta" in a for a in p.avisos)


def test_con_las_medidas_de_confluence_nada_se_pisa(tmp_path):
    p = pizarra.desde_plano(_plano(tmp_path))
    por_id = {e.id: e for e in p.elementos}
    assert {por_id[i].lugar.w for i in ("proxy", "fotos", "taller")} == {220}       # Confluence las deja así
    assert por_id["idea"].lugar.w == pytest.approx(144.31, abs=0.05)
    assert pizarra._choques(p, {e.id: e.lugar for e in p.elementos}) == 0
    for e in p.elementos:                                         # lo de adentro, adentro de su sección
        if e.en:
            assert por_id[e.en].lugar.contiene_rect(e.lugar), e.id


def test_el_svg_cumple_lo_que_pide_confluence(tmp_path):
    svg = pizarra.desde_plano(_plano(tmp_path)).svg()
    raiz = ET.fromstring(svg)
    assert {"width", "height", "viewBox"} <= set(raiz.attrib)
    ids = [el.get("id") for el in raiz.iter() if el.get("id")]
    assert len(ids) == len(set(ids)) and all(re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", i) for i in ids)
    for el in raiz.iter():
        etiqueta = el.tag.rsplit("}", 1)[-1]
        if etiqueta == "text":
            assert el.get("x") and el.get("y") and el.findall("{http://www.w3.org/2000/svg}tspan")
        if etiqueta == "rect" and el.get("data-type") != "section":
            assert all(el.get(k) for k in ("x", "y", "width", "height", "fill"))
        for ref in ("belongs-to", "begins-at", "ends-at"):
            if el.get(ref):
                assert el.get(ref) in ids, (el.get("id"), ref)
        if el.get("data-type") == "connector":
            assert el.get("start-anchor") in ("left", "right", "top", "bottom")
        assert (el.get("fill") or "#000").lower() not in ("#ffffff", "#fff") or etiqueta != "rect"
    assert "<style" not in svg and "foreignObject" not in svg and "rotate(" not in svg


def test_la_vista_es_un_svg_que_el_navegador_muestra_con_los_colores_de_confluence(tmp_path):
    p = pizarra.desde_plano(_plano(tmp_path, 'caja a: "A" color azul\nnota n: "una nota"'))
    vista = p.vista()
    ET.fromstring(vista)
    assert "#cfe1fd" in vista and "#cce0ff" not in vista          # el azul como lo muestra Confluence
    assert "data-type" not in vista


def test_los_colores_van_a_la_familia_de_la_paleta():
    assert pizarra.familia("azul") == "azul"
    assert pizarra.familia("#dae8fc") == "azul"                    # el azul de siempre de draw.io
    assert pizarra.familia("#a5d8ff") == "azul"                    # el del croquis
    assert pizarra.familia("#ffffff") is None and pizarra.familia("none") is None
    assert pizarra.familia("#e9ecef") == "gris"


def test_el_parche_borra_todo_y_pone_lo_nuevo_antes_del_cierre():
    numerado = '1<svg width="1" height="1" viewBox="0 0 1 1">\n2  <rect id="a"/>\n3  <rect id="b"/>\n4</svg>'
    nuevo = '<svg viewBox="0 0 9 9" width="9" height="9"><rect id="x"/></svg>'
    p = parche(numerado, nuevo)
    assert '<delete_svg from="2" to="3"></delete_svg>' in p
    assert '<insert_svg line="4">\n<rect id="x"/>\n</insert_svg>' in p
    assert p.startswith("<todo_list>")
    vacio = parche('1<svg width="1" height="1" viewBox="0 0 1 1">\n2</svg>', nuevo)
    assert "delete_svg" not in vacio and '<insert_svg line="2">' in vacio


def test_la_huella_no_mira_numeros_ni_orden_pero_si_un_color():
    a = '1<svg>\n2  <rect id="a" x="1" fill="#fff"/>\n3  <text id="t"><tspan>hola</tspan></text>\n4</svg>'
    b = '1<svg>\n2  <text id="t"><tspan>hola</tspan></text>\n3  <rect id="a" x="1" fill="#fff"/>\n4</svg>'
    assert huella(a) == huella(b)
    assert huella(a) != huella(a.replace("#fff", "#000"))
    assert huella(a) != huella(a.replace("hola", "chau"))


class ConfluenceDeMentira:
    """Guarda cada pizarra como la manda el taller, numerada como la devuelve Confluence."""

    def __init__(self):
        self.pizarras: dict[str, str] = {}
        self.creadas = self.reescritas = 0

    def conectado(self) -> bool:
        return True

    def crear_pizarra(self, donde, titulo, svg, privada):
        self.creadas += 1
        i = f"wb-{self.creadas}"
        self.pizarras[i] = svg
        return i, f"https://mi-sitio.atlassian.net/wiki/spaces/~yo/whiteboard/{i}"

    def leer_pizarra(self, i, formato="svg"):
        if i not in self.pizarras:
            raise SinConfluence("la pizarra no está en Confluence (¿la borraron?)")
        return "\n".join(f"{n}{l}" for n, l in enumerate(self.pizarras[i].strip().splitlines(), 1))

    def reescribir_pizarra(self, i, numerado, svg):
        assert numerado == self.leer_pizarra(i)                    # el parche va contra lo que hay
        self.reescritas += 1
        self.pizarras[i] = svg


def test_la_replica_crea_la_pizarra_la_reescribe_y_no_pisa_lo_de_otro(tmp_path):
    d = Dibujos(Mesa(tmp_path))
    nube = ConfluenceDeMentira()
    r = Pizarras(nube, d)
    r.QUIETO_S = 0
    d.dibujar("hoja", "plano", 'caja a: "A"', "claude", "")
    r.poner("hoja", "", "La hoja", True)
    r.una_vuelta("hoja")                                           # la primera vez: se crea
    e = r.estado("hoja")
    assert e.pizarra == "wb-1" and e.estado == "al día" and e.privada and e.titulo == "La hoja"
    assert 'id="a"' in nube.pizarras["wb-1"]
    r.una_vuelta("hoja")
    assert nube.reescritas == 0                                    # nada nuevo: no se toca
    d.dibujar("hoja", "croquis", 'caja b: "B"', "claude", "")     # en el croquis: por el espejo llega al plano
    r.una_vuelta("hoja")
    assert nube.reescritas == 1 and 'id="b"' in nube.pizarras["wb-1"]
    nube.pizarras["wb-1"] = nube.pizarras["wb-1"].replace("#f1f2f4", "#ffd2cc")    # alguien la pinta allá
    d.dibujar("hoja", "plano", 'caja c: "C"', "claude", "")
    r.una_vuelta("hoja")
    e = r.estado("hoja")
    assert e.estado == "cambiada en Confluence" and nube.reescritas == 1 and 'id="c"' not in nube.pizarras["wb-1"]
    r.pisar("hoja")                                                # quien dibuja dice «pisar»
    r.una_vuelta("hoja")
    assert r.estado("hoja").estado == "al día" and 'id="c"' in nube.pizarras["wb-1"] and not r.estado("hoja").pisar


def test_una_pizarra_borrada_en_confluence_se_avisa(tmp_path):
    d = Dibujos(Mesa(tmp_path))
    nube = ConfluenceDeMentira()
    r = Pizarras(nube, d)
    r.QUIETO_S = 0
    d.dibujar("hoja", "plano", 'caja a: "A"', "claude", "")
    r.poner("hoja")
    r.una_vuelta("hoja")
    del nube.pizarras["wb-1"]
    d.dibujar("hoja", "plano", 'caja b: "B"', "claude", "")
    with pytest.raises(SinConfluence, match="borraron"):
        r.una_vuelta("hoja")


def test_el_titulo_de_una_pizarra_tiene_hasta_60_letras(tmp_path):
    d = Dibujos(Mesa(tmp_path))
    r = Pizarras(ConfluenceDeMentira(), d)
    d.dibujar("hoja", "plano", 'caja a: "A"', "claude", "")
    with pytest.raises(SinConfluence, match="60"):
        r.poner("hoja", titulo="x" * 61)


def test_la_pestana_pizarra_su_vista_y_su_panel(tmp_path):
    taller = Taller(tmp_path, TOKEN, "https://taller.example", ["taller.example"], pintor=PintorDePrueba())
    taller.dibujos.dibujar("casa", "plano", CASA, "claude", "")
    with TestClient(taller.app(), base_url="http://127.0.0.1:8095") as c:
        c.headers["Authorization"] = f"Bearer {TOKEN}"
        pagina = c.get("/d/casa?cara=pizarra").text
        assert "Pizarra" in pagina and "/d/casa/pizarra.svg" in pagina and "/confluence/de/casa" in pagina
        assert 'class="pestana activa" href="/d/casa?cara=pizarra"' in pagina
        vista = c.get("/d/casa/pizarra.svg")
        assert vista.status_code == 200 and vista.headers["content-type"].startswith("image/svg+xml")
        ET.fromstring(vista.text)
        panel = c.get("/confluence/de/casa").json()
        assert panel["conectado"] is False and panel["en_confluence"] is False and panel["plano"]
        assert any("sin una caja en cada punta" in a for a in panel["avisos"])
        r = c.post("/confluence/de/casa", json={"accion": "poner"})
        assert "taller confluence conectar" in r.json()["error"]
        assert "taller confluence conectar" in c.get("/confluence", headers={"Accept": "text/html"}).text
        assert c.post("/confluence/llave", json={"cliente": "x"}).status_code == 400
        assert "taller confluence conectar" in texto(llamar(c, "en_confluence", nombre="casa"))


def test_el_sitio_sale_de_lo_que_devuelve_atlassian(tmp_path):
    from taller.confluence import Confluence
    c = Confluence(tmp_path)
    respuestas = {
        "atlassianUserInfo": {"accountId": "712020:abc"},
        "getAccessibleAtlassianResources": {"resources": [
            {"cloudId": "otro", "url": "https://otro.atlassian.net", "products": [{"id": "jira"}]},
            {"cloudId": "nube-1", "url": "https://mi-sitio.atlassian.net",
             "products": [{"id": "jira"}, {"id": "confluence", "access": "read-write"}]}]}}
    c.llamar = lambda herramienta, **a: respuestas[herramienta]
    c.guardar_llave({"cliente": "x", "token_url": "https://auth.atlassian.com/oauth/token", "renovacion": "r"})
    assert c._cloud() == "nube-1" and c.sitio() == "https://mi-sitio.atlassian.net" and c.cuenta() == "712020:abc"
    # una llave que quedó guardada sin sitio (la de antes del arreglo): lo busca cuando hace falta
    d = c._leer()
    d.pop("cloud")
    c._escribir(d)
    assert c._cloud() == "nube-1" and c._leer()["cloud"] == "nube-1"


RESPUESTAS_DE_ATLASSIAN = {      # la forma de lo que devuelve el MCP de Atlassian; todos los datos son inventados
    ("executeRead", "listConfluenceSpaces", "global"): {"results": [
        {"id": "2001", "key": "ING", "name": "Ingeniería", "homepageId": "2002", "type": "global"},
        {"id": "2003", "key": "DOC", "name": "documentación", "homepageId": "2004", "type": "global"}],
        "_links": {"next": "/wiki/api/v2/spaces?limit=250&type=global&cursor=SIGUE"}},
    ("executeRead", "listConfluenceSpaces", "global", "SIGUE"): {"results": [
        {"id": "2005", "key": "LAB", "name": "Laboratorio", "homepageId": "2006", "type": "global"}], "_links": {}},
    ("executeRead", "listConfluenceSpaces", "knowledge_base"): {"results": [
        {"id": "2007", "key": "GUIAS", "name": "Guías", "homepageId": "2008", "type": "knowledge_base"}], "_links": {}},
    ("executeRead", "listConfluenceSpaces", "collaboration"): {"results": [], "_links": {}},
    ("executeRead", "getConfluencePersonalSpace"): {"accountId": "x", "personalSpace": {
        "id": 3001, "key": "~yo", "name": "Rita Ejemplo", "type": "personal"}},
    ("executeRead", "getConfluenceSpace", "~yo"): {"id": "3001", "key": "~yo", "name": "Rita Ejemplo",
                                                   "homepageId": "3002", "type": "personal"},
    ("searchConfluence", "favoritos"): {"results": [
        {"space": {"key": "GUIAS", "name": "Guías"}, "entityType": "space", "url": "/spaces/GUIAS"},
        {"space": {"key": "~yo", "name": "Rita Ejemplo"}, "entityType": "space", "url": "/spaces/~yo"}]},
    ("executeRead", "getConfluenceContentDescendants", "3002"): {"results": [
        {"id": "4001", "type": "folder", "title": "bosquejos", "childPosition": 2},
        {"id": "4002", "type": "folder", "title": "arquitectura", "childPosition": 1},
        {"id": "4003", "type": "whiteboard", "title": "una pizarra (prueba)", "childPosition": 3}], "_links": {}},
    ("searchConfluence", "titulo"): {"results": [
        {"content": {"id": "5001", "type": "folder", "title": "Planos"}, "title": "Planos",
         "url": "/spaces/ING/folder/5001", "resultGlobalContainer": {"title": "Ingeniería"}},
        {"content": {"id": "2006", "type": "page", "title": "Laboratorio"}, "title": "Laboratorio",
         "url": "/spaces/LAB/overview", "resultGlobalContainer": {"title": "Laboratorio"}}]},
}


def _confluence_de_mentira(tmp_path):
    from taller.confluence import Confluence
    c = Confluence(tmp_path)
    c._escribir({"cliente": "x", "token_url": "https://t", "renovacion": "r", "cloud": "nube-1",
                 "sitio": "https://mi-sitio.atlassian.net"})
    pedidos = []

    def llamar(herramienta, **a):
        pedidos.append((herramienta, a))
        if herramienta == "searchConfluence":
            return RESPUESTAS_DE_ATLASSIAN[("searchConfluence", "favoritos" if "favouriteSpaces" in a["cql"] else "titulo")]
        entradas = a.get("inputs", {})
        clave = tuple(x for x in (herramienta, a.get("name"), entradas.get("type") or entradas.get("spaceIdOrKey")
                                  or entradas.get("contentId"), entradas.get("cursor")) if x)
        return {"data": RESPUESTAS_DE_ATLASSIAN[clave]}
    c.llamar = llamar
    return c, pedidos


def test_el_explorador_arranca_con_tu_espacio_tus_favoritos_y_todos(tmp_path):
    c, pedidos = _confluence_de_mentira(tmp_path)
    r = c.para_empezar()
    assert r["personal"] == {"id": "3001", "clave": "~yo", "nombre": "Rita Ejemplo", "inicio": "3002",
                             "tipo": "personal", "url": "/spaces/~yo"}
    assert [e["clave"] for e in r["favoritos"]] == ["GUIAS"]                    # el personal no se repite
    assert [e["nombre"] for e in r["todos"]] == ["documentación", "Guías", "Ingeniería", "Laboratorio"]
    antes = len(pedidos)
    c.espacios()
    assert len(pedidos) == antes                                             # la lista queda guardada un rato


def test_el_explorador_abre_carpetas_y_busca(tmp_path):
    c, _ = _confluence_de_mentira(tmp_path)
    hijos = c.hijos("3002", "~yo")
    assert [(h["titulo"], h["url"]) for h in hijos] == [("arquitectura", "/spaces/~yo/folder/4002"),
                                                         ("bosquejos", "/spaces/~yo/folder/4001")]
    r = c.buscar("orat")
    assert r[0]["tipo"] == "espacio" and r[0]["clave"] == "LAB"               # el espacio, por un pedazo del nombre
    assert {x["url"] for x in r[1:]} == {"/spaces/ING/folder/5001", "/spaces/LAB/overview"}
    assert c.buscar("   ") == []
    assert c.destino("") == {"spaceId": "3001"}                               # tu espacio personal
    assert c.destino("https://mi-sitio.atlassian.net/wiki/spaces/~yo/overview") == {"spaceId": "3001"}
    # lo elegido en el explorador es un destino que se entiende
    assert c.destino("https://mi-sitio.atlassian.net/wiki/spaces/~yo/folder/4002") == {
        "parentContentUrl": "https://mi-sitio.atlassian.net/wiki/spaces/~yo/folder/4002"}


def test_las_puertas_del_explorador_sin_conexion(tmp_path):
    taller = Taller(tmp_path, TOKEN, "https://taller.example", ["taller.example"], pintor=PintorDePrueba())
    with TestClient(taller.app(), base_url="http://127.0.0.1:8095") as c:
        c.headers["Authorization"] = f"Bearer {TOKEN}"
        assert "taller confluence conectar" in c.get("/confluence/explorar").json()["error"]
        assert c.get("/confluence/explorar/hijos?id=abc&espacio=x").status_code == 400
        (tmp_path / "c").mkdir()
        falso, _ = _confluence_de_mentira(tmp_path / "c")
        taller.confluence._escribir(falso._leer())
        taller.confluence.llamar = falso.llamar
        assert c.get("/confluence/explorar/hijos?id=3002&espacio=~yo").json()[0]["titulo"] == "arquitectura"
        assert c.get("/confluence/explorar/buscar?q=orat").json()[0]["clave"] == "LAB"


def test_cada_cosa_del_svg_tiene_id_porque_al_reescribir_confluence_lo_pide(tmp_path):
    raiz = ET.fromstring(pizarra.desde_plano(_plano(tmp_path)).svg())
    sin_id = [el.tag for el in raiz.iter() if el.tag.rsplit("}", 1)[-1] in
              ("rect", "text", "polygon", "polyline", "ellipse", "line", "path", "circle") and not el.get("id")]
    assert sin_id == []


def test_un_rechazo_de_confluence_sin_marca_de_error_es_un_error(tmp_path):
    from taller.confluence import Confluence
    c = Confluence(tmp_path)
    c._iniciar = lambda: None
    c._sesion = "s"
    c._rpc = lambda *a, **k: {"result": {"content": [{"type": "text", "text": json.dumps({"data": {
        "ok": False, "reason": "validation_failed", "guidance": "<polygon> must include an id"}})}]}}
    with pytest.raises(SinConfluence, match="validation_failed"):
        c.llamar("updateConfluenceContent")
