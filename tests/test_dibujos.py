"""El taller dibuja: el trazo, el acomodador, las dos caras, los ojos y las puertas."""
import base64
import json
import zlib
from pathlib import Path
from urllib.parse import quote

import pytest
from starlette.testclient import TestClient

from taller import acomodar, caras, ojos, trazo
from taller.dibujo import Rect
from taller.dibujos import Dibujos
from taller.mesa import Mesa, Rechazo
from taller.pintar import NoPinta, Pintor, buscar_chromium
from taller.puertas import EDITORES, Taller
from taller.trazo import ErroresDeTrazo

from test_taller import TOKEN, llamar, texto

CASA = '''
grupo casa: "Casa (red privada)"
grupo servidor: "Servidor (Linux)" en casa
caja proxy: "Proxy\\n*.casa.example" en servidor
caja fotos: "fotos" en servidor
caja taller: "taller" en servidor
caja dns: "DNS de casa" en servidor
grupo gpu: "gpu (el telar)" en casa
caja laptop: "Laptop" forma persona
caja modelos: "Modelos (locales)" en gpu forma cilindro
flecha laptop -> proxy: "https"
flecha proxy -> fotos
flecha proxy -> taller
flecha taller -> gpu: "el obrero teje" punteada
nota idea: "todo privado por la VPN" junto a proxy
'''
PNG = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")


def dibujar(cara: str, texto_trazo: str, datos: bytes | None = None):
    doc, modelo = caras.leer(cara, datos)
    c = trazo.aplicar(modelo, trazo.leer(texto_trazo))
    movidas = acomodar.acomodar(modelo, c, cara)
    return caras.escribir(cara, doc, modelo, movidas), modelo, c


# ------------------------------------------------------------------ el trazo

def test_los_errores_del_trazo_vienen_todos_con_renglon_y_arreglo():
    with pytest.raises(ErroresDeTrazo) as e:
        trazo.leer('caja a: "A"\ncaj b: "B"\ncaja c: C\ncaja d: "D" forma rombito\nflecha a -> \n')
    errores = {x.linea: x for x in e.value.errores}
    assert set(errores) == {2, 3, 4, 5}
    assert "caja" in errores[2].arreglo                       # ¿quisiste decir «caja»?
    assert errores[3].arreglo == 'caja c: "C"'                # el texto va entre comillas
    assert "rombo" in errores[4].arreglo


def test_las_referencias_se_validan_contra_lo_que_va_a_quedar():
    _, modelo = caras.leer("croquis", None)
    with pytest.raises(ErroresDeTrazo) as e:
        trazo.aplicar(modelo, trazo.leer('caja a: "A" en grupito\ncaja b: "B"\nflecha a -> bb\nflecha b -> c\n'
                                          'caja c: "C"\ncaja x: "X" en b'))
    mensajes = [str(x) for x in e.value.errores]
    assert any("grupito" in m for m in mensajes)
    assert any("«bb»" in m and "«b»" in m for m in mensajes)            # sugiere el nombre parecido
    assert any("es una caja, no un grupo" in m for m in mensajes)
    assert not any("«c»" in m and "no hay" in m for m in mensajes)       # c se define más abajo: vale
    assert modelo.piezas == {}                                          # nada cambió


def test_un_grupo_no_puede_quedar_adentro_de_si_mismo():
    _, modelo = caras.leer("plano", None)
    trazo.aplicar(modelo, trazo.leer('grupo a: "A"\ngrupo b: "B" en a'))
    with pytest.raises(ErroresDeTrazo, match="adentro de sí mismo"):
        trazo.aplicar(modelo, trazo.leer("grupo a en b"))


# ------------------------------------------------------------------ las caras

@pytest.mark.parametrize("cara", ["croquis", "plano"])
def test_un_dibujo_nuevo_sale_acomodado_y_sin_nada_que_se_pise(cara):
    datos, modelo, c = dibujar(cara, CASA)
    assert len(c.nuevas) == 10 and len(c.flechas_nuevas) == 4
    assert ojos.revisar(modelo, cara) == []
    assert all(modelo.piezas[h].lugar for h in modelo.piezas)
    # lo de adentro de un grupo queda adentro
    m = modelo.piezas["servidor"].lugar
    assert m.contiene_rect(modelo.piezas["fotos"].lugar)
    assert modelo.piezas["casa"].lugar.contiene_rect(m)


@pytest.mark.parametrize("cara", ["croquis", "plano"])
def test_lo_que_se_escribe_se_vuelve_a_leer_igual(cara):
    datos, modelo, _ = dibujar(cara, CASA)
    _, leido = caras.leer(cara, datos)
    assert set(leido.piezas) == set(modelo.piezas)
    for i, p in modelo.piezas.items():
        q = leido.piezas[i]
        assert (q.tipo, q.texto, q.forma, q.en) == (p.tipo, p.texto, p.forma, p.en), i
    assert set(leido.flechas) == set(modelo.flechas)
    assert leido.flechas["taller->gpu"].punteada and leido.flechas["laptop->proxy"].texto == "https"
    assert leido.sueltos == []
    assert leido.como_trazo().count("\n") == len(modelo.piezas) + len(modelo.flechas) - 1


@pytest.mark.parametrize("cara", ["croquis", "plano"])
def test_sumar_piezas_no_mueve_lo_que_estaba_y_lo_nuevo_no_pisa_nada(cara):
    datos, antes, _ = dibujar(cara, CASA)
    quietas = {i: (antes.piezas[i].lugar.x, antes.piezas[i].lugar.y)
               for i in ("proxy", "fotos", "taller", "dns", "laptop")}
    datos2, despues, c = dibujar(cara, 'caja cine: "cine (la sala)" en servidor\ncaja panel: "Panel web" en servidor\n'
                                       'flecha proxy -> cine\nflecha panel -> modelos: "consultas"\n'
                                       'caja tele: "Tele (Chromecast)" forma rombo\nflecha cine -> tele', datos)
    assert c.nuevas == ["cine", "panel", "tele"]
    for i, (x, y) in quietas.items():
        assert (despues.piezas[i].lugar.x, despues.piezas[i].lugar.y) == (x, y), i
    assert ojos.revisar(despues, cara) == []


def test_lo_movido_a_mano_se_respeta_y_lo_dibujado_sin_nombre_se_esquiva():
    datos, _, _ = dibujar("croquis", 'caja a: "A"\ncaja b: "B"\nflecha a -> b')
    doc = json.loads(datos)
    a = next(e for e in doc["elements"] if e["id"] == "taller:a")
    a["x"] += 37                                      # Rita la corrió a mano
    garabato = {"id": "mio", "type": "rectangle", "x": a["x"] + 400, "y": a["y"], "width": 200, "height": 120,
                "isDeleted": False, "strokeColor": "#000"}
    doc["elements"].append(garabato)
    datos2, modelo, _ = dibujar("croquis", 'caja c: "C"\nflecha a -> c', json.dumps(doc).encode())
    assert modelo.piezas["a"].lugar.x == a["x"]
    assert not modelo.piezas["c"].lugar.corta(Rect(garabato["x"], garabato["y"], 200, 120))
    elementos = {e["id"]: e for e in json.loads(datos2)["elements"]}
    assert elementos["mio"] == garabato               # lo suyo no se toca


def test_quitar_un_grupo_deja_lo_suyo_en_el_de_afuera_y_borra_sus_flechas():
    datos, _, _ = dibujar("plano", 'grupo g: "G"\ncaja a: "A" en g\ncaja b: "B"\nflecha a -> b\nflecha g -> b')
    datos2, modelo, c = dibujar("plano", "quitar g", datos)
    assert c.quitadas == ["g"] and c.flechas_quitadas == ["g->b"]
    assert modelo.piezas["a"].en is None
    _, leido = caras.leer("plano", datos2)
    assert set(leido.piezas) == {"a", "b"} and set(leido.flechas) == {"a->b"}
    assert leido.piezas["a"].en is None


def test_el_color_puesto_a_mano_se_respeta_hasta_que_el_trazo_diga_otro():
    datos, _, _ = dibujar("croquis", 'caja a: "A"')
    doc = json.loads(datos)
    a = next(e for e in doc["elements"] if e["id"] == "taller:a")
    a["backgroundColor"] = "#123456"
    datos2, _, _ = dibujar("croquis", 'caja a: "A con otro texto"', json.dumps(doc).encode())
    assert next(e for e in json.loads(datos2)["elements"] if e["id"] == "taller:a")["backgroundColor"] == "#123456"
    datos3, _, _ = dibujar("croquis", "caja a color verde", datos2)
    assert next(e for e in json.loads(datos3)["elements"] if e["id"] == "taller:a")["backgroundColor"] == "#b2f2bb"


def test_un_plano_comprimido_por_drawio_se_lee():
    datos, _, _ = dibujar("plano", 'caja a: "A"\ncaja b: "B"\nflecha a -> b')
    modelo_xml = datos.decode().split("<diagram", 1)[1].split(">", 1)[1].rsplit("</diagram>", 1)[0].strip()
    comprimido = zlib.compressobj(9, zlib.DEFLATED, -15)
    crudo = comprimido.compress(quote(modelo_xml).encode()) + comprimido.flush()
    archivo = f'<mxfile><diagram id="x" name="p">{base64.b64encode(crudo).decode()}</diagram></mxfile>'
    _, leido = caras.leer("plano", archivo.encode())
    assert set(leido.piezas) == {"a", "b"} and set(leido.flechas) == {"a->b"}


def test_la_revision_ve_lo_que_se_pisa_y_el_texto_que_no_entra():
    _, modelo, _ = dibujar("plano", 'caja a: "A"\ncaja b: "B"')
    modelo.piezas["b"].lugar = Rect(modelo.piezas["a"].lugar.x + 10, modelo.piezas["a"].lugar.y + 10, 120, 60)
    modelo.piezas["a"].texto = "un texto larguísimo que no puede entrar de ninguna manera en una caja tan chica " * 2
    avisos = ojos.revisar(modelo, "plano")
    assert "«a» y «b» se pisan" in avisos
    assert any(a.startswith("el texto de «a» no entra") for a in avisos)


# ------------------------------------------------------------------ la mesa de dibujo

def test_cada_puntada_de_dibujo_queda_en_el_hilo_y_la_misma_otra_vez_no_suma(tmp_path):
    d = Dibujos(Mesa(tmp_path))
    t = d.dibujar("casa", "plano", CASA, "claude", "la casa")
    assert (t.puntada.n, t.puntada.autor, t.puntada.que) == (1, "claude", "plano")
    assert d.caras("casa") == ["croquis", "plano"] and d.nombres() == ["casa"]     # el espejo estrena el croquis
    otra = d.dibujar("casa", "plano", 'caja fotos: "fotos"', "claude", "nada")
    assert otra.puntada.n == 1                         # nada cambió: no es una puntada
    d.dibujar("casa", "plano", "dirección: abajo\nacomodar: todo", "claude", "para abajo")
    assert d.direccion("casa") == "abajo" and d.ultima("casa", "plano").n == 2
    with pytest.raises(Rechazo):
        d.dibujar("../x", "plano", CASA, "claude", "")
    with pytest.raises(Rechazo):
        d.dibujar("casa", "lienzo", CASA, "claude", "")
    with pytest.raises(ErroresDeTrazo):
        d.dibujar("casa", "plano", "caja", "claude", "")
    assert d.ultima("casa", "plano").n == 2


def test_las_notas_de_dibujo_no_se_mezclan_con_las_de_las_tramas(tmp_path):
    mesa = Mesa(tmp_path)
    mesa.anotar("casa", "sumale la gpu", "rita", que="dibujo")
    assert mesa.abiertas() == [] and mesa.abiertas_por_trama() == {}
    assert [n.texto for n in mesa.abiertas("dibujo")] == ["sumale la gpu"]
    assert mesa.notas("casa", que="dibujo")[0].que == "dibujo"


# ------------------------------------------------------------------ las puertas

class PintorDePrueba:
    def __init__(self):
        self.pedidos = []

    async def pintar(self, cara, datos):
        self.pedidos.append(cara)
        return PNG


class PintorRoto:
    async def pintar(self, cara, datos):
        raise NoPinta("no hay Chromium")


@pytest.fixture
def con_pintor(tmp_path):
    pintor = PintorDePrueba()
    taller = Taller(tmp_path, TOKEN, "https://taller.example", ["taller.example"], pintor=pintor)
    with TestClient(taller.app(), base_url="http://127.0.0.1:8095") as c:
        c.headers["Authorization"] = f"Bearer {TOKEN}"
        yield c, pintor


def test_por_mcp_se_dibuja_y_vuelve_la_imagen_con_la_revision(con_pintor):
    c, pintor = con_pintor
    assert "el trazo" in texto(llamar(c, "guia_de_dibujo")).lower()
    r = llamar(c, "dibujar", nombre="casa", cara="croquis", trazo=CASA, autor="claude", nota="la casa")
    assert r[0]["type"] == "text" and "entró: croquis de «casa»" in r[0]["text"]
    assert "todo en orden" in r[0]["text"]
    assert r[1]["type"] == "image" and base64.b64decode(r[1]["data"]) == PNG
    assert r[1]["mimeType"] == "image/png"             # dicho: un agente no adivina qué es por los bytes
    mal = texto(llamar(c, "dibujar", nombre="casa", cara="croquis", trazo="caja x en nada", autor="claude"))
    assert "no entró" in mal and "renglón 1" in mal
    llamar(c, "mirar", nombre="casa", cara="croquis")
    assert pintor.pedidos == ["croquis"]               # la misma puntada no se pinta dos veces
    leido = texto(llamar(c, "leer_dibujo", nombre="casa"))
    assert 'caja fotos: "fotos" en servidor' in leido and "#1" in leido
    assert "casa: croquis: 10 piezas, 4 flechas" in texto(llamar(c, "dibujos"))
    assert "anotada" in texto(llamar(c, "anotar", nombre="casa", texto="más grande", autor="rita", que="dibujo"))
    assert "no hay ningún dibujo" in texto(llamar(c, "anotar", nombre="otra", texto="x", autor="a", que="dibujo"))


def test_sin_pintor_se_dibuja_igual_y_se_avisa(tmp_path):
    taller = Taller(tmp_path, TOKEN, "https://taller.example", ["taller.example"], pintor=PintorRoto())
    with TestClient(taller.app(), base_url="http://127.0.0.1:8095") as c:
        c.headers["Authorization"] = f"Bearer {TOKEN}"
        r = llamar(c, "dibujar", nombre="casa", cara="plano", trazo='caja a: "A"', autor="claude")
        assert len(r) == 1 and "no pude pintarlo" in r[0]["text"] and "entró" in r[0]["text"]


def test_las_paginas_de_los_dibujos(con_pintor):
    c, _ = con_pintor
    llamar(c, "dibujar", nombre="casa", cara="plano", trazo=CASA, autor="claude", nota="la casa")
    html = {"Accept": "text/html"}
    assert "casa" in c.get("/dibujos", headers=html).text
    pagina = c.get("/d/casa/hilo", headers=html).text
    assert "Bajar casa.drawio" in pagina and "Bajar casa.excalidraw" in pagina
    assert c.get("/d/casa/plano.png").content == PNG
    archivo = c.get("/d/casa/casa.drawio")
    assert archivo.status_code == 200 and b"taller:fotos" in archivo.content
    assert c.get("/d/casa/croquis.png").status_code == 200                # el espejo le dio croquis
    assert "No hay ningún dibujo" in c.get("/d/nada/hilo", headers=html).text
    assert c.get("/d/casa/plano.png", headers={"Authorization": ""}).status_code == 401


def test_los_editores_se_sirven_sin_token_y_sin_salirse_de_su_carpeta(tmp_path):
    editores = tmp_path / "editores"
    (editores / "croquis").mkdir(parents=True)
    (editores / "pintar.html").write_text("<p>pintor</p>")
    (tmp_path / "secreto.txt").write_text("no")
    taller = Taller(tmp_path / "datos", TOKEN, "https://taller.example", ["taller.example"],
                    editores=editores, pintor=PintorDePrueba())
    with TestClient(taller.app(), base_url="http://127.0.0.1:8095") as c:
        r = c.get("/editores/pintar.html")
        assert r.status_code == 200 and "pintor" in r.text
        assert "default-src 'self'" in r.headers["content-security-policy"]
        assert c.get("/editores/../secreto.txt").status_code in (401, 404)
        assert c.get("/editores/%2e%2e/secreto.txt").status_code == 404


# ------------------------------------------------------------------ el pintor de verdad

@pytest.mark.skipif(not buscar_chromium() or not (EDITORES / "pintar.html").is_file(),
                    reason="hace falta Chromium y los editores armados (make editores)")
def test_el_pintor_pinta_las_dos_caras_con_los_editores_de_casa(tmp_path):
    import asyncio
    import threading

    import uvicorn
    taller = Taller(tmp_path, TOKEN, "https://taller.example", ["taller.example"],
                    local="http://127.0.0.1:8197")
    servidor = uvicorn.Server(uvicorn.Config(taller.app(), host="127.0.0.1", port=8197, log_level="warning"))
    hilo = threading.Thread(target=servidor.run, daemon=True)
    hilo.start()
    try:
        async def pintar_las_dos():
            fuera = {}
            for cara in ("croquis", "plano"):
                datos, _, _ = dibujar(cara, CASA)
                fuera[cara] = await taller.pintor.pintar(cara, datos)
                if cara == "croquis":         # lo borrado sigue en el archivo, pero no en la imagen
                    doc = json.loads(datos)
                    doc["elements"].append({**doc["elements"][0], "id": "borrado", "x": 3000, "isDeleted": True})
                    assert await taller.pintor.pintar(cara, json.dumps(doc).encode()) == fuera[cara]
            return fuera
        import time
        while not servidor.started:
            time.sleep(0.05)
        pngs = asyncio.run(pintar_las_dos())
        for cara, png in pngs.items():
            assert png.startswith(b"\x89PNG") and len(png) > 20_000, cara
    finally:
        taller.pintor.cerrar()
        servidor.should_exit = True
        hilo.join(10)


CASA_ENTERA = CASA.replace('nota idea: "todo privado por la VPN" junto a proxy\n', '') + '''
caja cine: "cine" en servidor
caja panel: "Panel web" en servidor
caja obrero: "obrero del telar" en gpu
caja celu: "Celular" forma persona
flecha celu -> proxy
flecha proxy -> cine
flecha proxy -> panel
flecha panel -> modelos: "consultas"
flecha obrero -> taller: "pide trabajo" punteada
'''


@pytest.mark.parametrize("cara", ["croquis", "plano"])
def test_con_flechas_que_entran_y_salen_de_los_grupos_tampoco_queda_nada_cruzado(cara):
    # lo que recibe de afuera va primero, y si algo se cruza se prueba dar vuelta cada grupo
    _, modelo, _ = dibujar(cara, CASA_ENTERA.replace("flecha taller -> gpu: \"el obrero teje\" punteada\n", ""))
    assert ojos.revisar(modelo, cara) == []


# ------------------------------------------------------------------ a mano (ronda 2)

def test_lo_que_se_guarda_seguido_a_mano_es_una_sola_puntada_que_crece(tmp_path):
    d = Dibujos(Mesa(tmp_path))
    datos, _, _ = dibujar("croquis", 'caja a: "A"')
    r1 = d.guardar_a_mano("hoja", "croquis", datos, None, "rita", "pestaña-1")
    doc = json.loads(datos)
    doc["elements"].append({"id": "mio", "type": "rectangle", "x": 400, "y": 0, "width": 50, "height": 50, "version": 1})
    r2 = d.guardar_a_mano("hoja", "croquis", caras.croquis_a_bytes(doc), r1.puntada.sha, "rita", "pestaña-1")
    assert r2.puntada.n == r1.puntada.n == 1 and r2.puntada.sha != r1.puntada.sha and not r2.fusionado
    assert d.origenes[("hoja", "croquis")] == "pestaña-1"
    # un agente en el medio corta la sentada: lo próximo a mano es otra puntada
    d.dibujar("hoja", "croquis", 'caja b: "B"', "claude", "")
    assert d.origenes[("hoja", "croquis")] is None
    with pytest.raises(Rechazo):
        d.guardar_a_mano("hoja", "croquis", b"esto no es json", None, "rita")


def test_si_otro_dibujo_en_el_medio_el_croquis_junta_las_dos_manos(tmp_path):
    d = Dibujos(Mesa(tmp_path))
    datos, _, _ = dibujar("croquis", 'caja a: "A"')
    base = d.guardar_a_mano("hoja", "croquis", datos, None, "rita").puntada.sha
    d.dibujar("hoja", "croquis", 'caja b: "B"', "claude", "mientras tanto")       # el agente
    mio = json.loads(datos)
    mio["elements"].append({"id": "mio", "type": "ellipse", "x": 0, "y": 300, "width": 50, "height": 50, "version": 1})
    r = d.guardar_a_mano("hoja", "croquis", caras.croquis_a_bytes(mio), base, "rita")
    assert r.fusionado
    ids = {e["id"] for e in json.loads(r.datos)["elements"] if not e.get("isDeleted")}
    assert {"taller:a", "taller:b", "mio"} <= ids


def test_si_otro_dibujo_en_el_medio_el_plano_junta_celda_por_celda(tmp_path):
    d = Dibujos(Mesa(tmp_path))
    datos, _, _ = dibujar("plano", 'caja a: "A"\ncaja c: "C"')
    base = d.guardar_a_mano("hoja", "plano", datos, None, "rita").puntada.sha
    d.dibujar("hoja", "plano", 'caja b: "B"\ncaja c: "C cambiada por el agente"', "claude", "mientras tanto")
    # a mano, desde la base: se cambió el texto de a y se agregó una celda propia
    mio = datos.decode().replace('value="A"', 'value="A a mano"').replace(
        '</root>', '<mxCell id="propia" value="mía" vertex="1" parent="1"><mxGeometry x="0" y="400" width="80" '
                   'height="40" as="geometry"/></mxCell></root>')
    r = d.guardar_a_mano("hoja", "plano", mio.encode(), base, "rita")
    assert r.fusionado
    _, m = caras.leer("plano", r.datos)
    assert m.piezas["a"].texto == "A a mano"                    # lo mío
    assert m.piezas["b"].texto == "B"                           # lo que agregó el agente
    assert m.piezas["c"].texto == "C cambiada por el agente"    # lo que solo cambió el agente
    assert b'id="propia"' in r.datos


def test_la_pagina_de_un_dibujo_es_el_editor_y_guarda_lo_dibujado(con_pintor):
    c, _ = con_pintor
    html = {"Accept": "text/html"}
    llamar(c, "dibujar", nombre="casa", cara="plano", trazo='caja a: "A"', autor="claude")
    editor = c.get("/d/casa?cara=plano", headers=html)
    assert editor.status_code == 200 and 'id="plano"' in editor.text and "default-src 'self'" in \
        editor.headers["content-security-policy"]
    assert 'id="croquis"' in c.get("/d/casa?cara=croquis", headers=html).text
    assert "la historia" in c.get("/d/casa/hilo", headers=html).text
    archivo = c.get("/d/casa/casa.drawio")
    sha = archivo.headers["x-taller-sha"]
    nuevo = archivo.text.replace('value="A"', 'value="A cambiada a mano"')
    r = c.post("/d/casa/plano", json={"datos": nuevo, "base": sha, "origen": "x"})
    assert r.status_code == 200 and r.json()["n"] == 2 and not r.json()["fusionado"]
    assert "A cambiada a mano" in c.get("/d/casa/casa.drawio").text
    assert c.post("/d/casa/plano", json={"datos": "<roto", "base": ""}).status_code == 400
    assert c.post("/d/casa/plano", json={"datos": nuevo}, headers={"Origin": "https://otro.example"}).status_code == 403
    # un dibujo nuevo: el formulario lleva al editor vacío, con un nombre libre
    r = c.get("/dibujos/nuevo?nombre=casa&cara=croquis", headers=html, follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/d/casa-2?cara=croquis"
    assert 'id="croquis"' in c.get("/d/otra-hoja", headers=html).text



# ------------------------------------------------------------------ el espejo: un dibujo, dos caras

from taller import espejo


def _elemento(id, tipo, x, y, w=120, h=60, **mas):
    base = {"id": id, "type": tipo, "x": x, "y": y, "width": w, "height": h, "angle": 0, "strokeColor": "#1e1e1e",
            "backgroundColor": "transparent", "fillStyle": "solid", "strokeWidth": 2, "strokeStyle": "solid",
            "roughness": 1, "opacity": 100, "groupIds": [], "frameId": None, "roundness": None, "seed": 1,
            "version": 1, "versionNonce": 1, "isDeleted": False, "boundElements": [], "updated": 1, "link": None,
            "locked": False}
    base.update(mas)
    return base


def test_lo_que_se_dibuja_a_mano_en_el_croquis_aparece_en_el_plano():
    antes = caras.croquis_a_bytes(caras.croquis_vacio())
    doc = caras.croquis_vacio()
    doc["elements"] = [
        _elemento("r1", "rectangle", 0, 0, backgroundColor="#ffc9c9", roundness={"type": 3}),
        _elemento("t1", "text", 10, 20, text="hola", originalText="hola", fontSize=28, containerId="r1"),
        _elemento("e1", "ellipse", 300, 0),
        _elemento("f1", "arrow", 120, 30, w=180, h=0, points=[[0, 0], [180, 0]], endArrowhead="arrow",
                  startBinding={"elementId": "r1", "focus": 0, "gap": 4}, endBinding={"elementId": "e1", "focus": 0, "gap": 4}),
        _elemento("s1", "text", 0, 200, text="suelto", originalText="suelto", fontSize=20, containerId=None),
        _elemento("m1", "freedraw", 0, 300, points=[[0, 0], [10, 5], [30, 2]]),
    ]
    plano = espejo.reflejar("croquis", antes, caras.croquis_a_bytes(doc), None)
    celdas = {c.get("id"): c for c in caras._raiz_del_plano(caras.leer_plano(plano)[0])}
    assert celdas["r1"].get("value") == "hola" and "fillColor=#ffc9c9" in celdas["r1"].get("style")
    assert "fontSize=20" in celdas["r1"].get("style")                     # 28 / 1,4
    assert celdas["e1"].get("style").startswith("ellipse")
    assert (celdas["f1"].get("edge"), celdas["f1"].get("source"), celdas["f1"].get("target")) == ("1", "r1", "e1")
    assert celdas["s1"].get("value") == "suelto" and celdas["s1"].get("style").startswith("text")
    assert "shape=image" in celdas["m1"].get("style") and "data:image/svg+xml," in celdas["m1"].get("style")
    assert "t1" not in celdas                                             # el texto pegado es la etiqueta


def test_lo_que_se_dibuja_en_el_plano_aparece_en_el_croquis_y_un_contenedor_lleva_lo_suyo():
    datos, _, _ = dibujar("plano", 'grupo g: "G"\ncaja a: "A" en g\ncaja b: "B"\nflecha a -> b')
    croquis = espejo.reflejar("plano", None, datos, None)
    _, m = caras.leer("croquis", croquis)
    assert set(m.piezas) == {"g", "a", "b"} and set(m.flechas) == {"a->b"} and m.piezas["a"].en == "g"
    # en el plano: un rombo nuevo a mano y el grupo corrido 100 a la derecha (a viaja con él)
    mxfile, _ = caras.leer_plano(datos)
    raiz = caras._raiz_del_plano(mxfile)
    import xml.etree.ElementTree as ET
    rombo = ET.SubElement(raiz, "mxCell", id="x9", value="¿sí?", style="rhombus;whiteSpace=wrap;html=1;", vertex="1", parent="1")
    ET.SubElement(rombo, "mxGeometry", x="0", y="500", width="80", height="80", attrib={"as": "geometry"})
    g = next(c for c in raiz if c.get("id") == "taller:g").find("mxGeometry")
    g.set("x", str(float(g.get("x")) + 100))
    despues = caras.plano_a_bytes(mxfile)
    croquis2 = espejo.reflejar("plano", datos, despues, croquis)
    vivos = {e["id"]: e for e in json.loads(croquis2)["elements"] if not e.get("isDeleted")}
    assert vivos["x9"]["type"] == "diamond" and any(e.get("containerId") == "x9" and e["text"] == "¿sí?" for e in vivos.values())
    a_antes = {e["id"]: e for e in json.loads(croquis)["elements"]}["taller:a"]
    assert vivos["taller:a"]["x"] == a_antes["x"] + 100 and vivos["taller:a"]["version"] > a_antes["version"]


def test_borrar_en_una_cara_borra_en_la_otra_y_mover_no_pisa_los_colores_propios():
    datos, _, _ = dibujar("croquis", 'caja a: "A"\ncaja b: "B"\nflecha a -> b')
    plano = espejo.reflejar("croquis", None, datos, None)
    # en el plano, a se pinta de verde a mano
    mxfile, _ = caras.leer_plano(plano)
    raiz = caras._raiz_del_plano(mxfile)
    a = next(c for c in raiz if c.get("id") == "taller:a")
    a.set("style", a.get("style") + "fillColor=#00ff00;")
    plano = caras.plano_a_bytes(mxfile)
    # en el croquis, a se mueve y b se borra
    doc = json.loads(datos)
    for e in doc["elements"]:
        if e["id"] == "taller:a":
            e["x"] += 50
            e["version"] += 1
    doc["elements"] = [e for e in doc["elements"] if e["id"] not in ("taller:b", "taller:b:texto")]
    plano2 = espejo.reflejar("croquis", datos, caras.croquis_a_bytes(doc), plano)
    celdas = {c.get("id"): c for c in caras._raiz_del_plano(caras.leer_plano(plano2)[0])}
    assert "taller:b" not in celdas
    assert "target" not in celdas["taller:a->b"].attrib                      # la flecha queda, suelta, como en Excalidraw
    assert "fillColor=#00ff00" in celdas["taller:a"].get("style")          # el verde del plano se queda
    assert espejo.reflejar("croquis", datos, datos, plano) is None          # nada cambió: nada que llevar


def test_un_dibujo_siempre_tiene_sus_dos_caras_y_la_primera_vez_se_juntan(tmp_path):
    d = Dibujos(Mesa(tmp_path))
    d.dibujar("hoja", "croquis", 'caja a: "A"', "claude", "")
    assert d.caras("hoja") == ["croquis", "plano"]
    assert set(d.modelo("hoja", "plano").piezas) == {"a"}                  # el agente dibujó una, quedan las dos
    # a mano en el plano: una caja propia; aparece en el croquis
    archivo = d.leer_bytes("hoja", "plano").decode().replace(
        "</root>", '<mxCell id="mia" value="mía" style="rounded=0;whiteSpace=wrap;html=1;" vertex="1" parent="1">'
                   '<mxGeometry x="0" y="300" width="80" height="40" as="geometry"/></mxCell></root>')
    d.guardar_a_mano("hoja", "plano", archivo.encode(), None, "rita")
    vivos = {e["id"] for e in json.loads(d.leer_bytes("hoja", "croquis"))["elements"] if not e.get("isDeleted")}
    assert "mia" in vivos and "taller:a" in vivos
    # dos caras dibujadas por separado (antes del espejo) se juntan sin perder nada
    m2 = Mesa(tmp_path / "otra")
    viejo = Dibujos(m2)
    c_datos, _, _ = dibujar("croquis", 'caja solo-croquis: "C"')
    p_datos, _, _ = dibujar("plano", 'caja solo-plano: "P"')
    (viejo.carpeta / "vieja.excalidraw").write_bytes(c_datos)
    (viejo.carpeta / "vieja.drawio").write_bytes(p_datos)
    viejo.espejar("vieja")
    assert set(viejo.modelo("vieja", "croquis").piezas) == {"solo-croquis", "solo-plano"}
    assert set(viejo.modelo("vieja", "plano").piezas) == {"solo-croquis", "solo-plano"}



def test_lo_que_un_editor_reescribe_al_guardar_no_es_un_cambio():
    """Excalidraw sube versiones al cargar y draw.io reescribe estilos y atributos:
    eso no se lleva a la otra cara (moveria lo que nadie tocó)."""
    datos, _, _ = dibujar("croquis", CASA)
    doc = json.loads(datos)
    for e in doc["elements"]:
        e["version"] += 3
        e["versionNonce"] += 7
    assert espejo.reflejar("croquis", datos, caras.croquis_a_bytes(doc), None) is None
    plano, _, _ = dibujar("plano", CASA)
    mxfile, _ = caras.leer_plano(plano)
    for c in caras._raiz_del_plano(mxfile):
        if c.get("style"):
            partes = [x for x in c.get("style").split(";") if x]
            c.set("style", ";".join(reversed(partes)) + ";")      # mismo estilo, otro orden
    assert espejo.reflejar("plano", plano, caras.plano_a_bytes(mxfile), None) is None


# ------------------------------------------------------------------ Drive (con un Drive de mentira)

import hashlib

from taller.drive import Drive, Replica, SinDrive


class DriveDeMentira:
    def __init__(self):
        self.archivos: dict[str, dict] = {}
        self.subidas = 0

    def conectado(self):
        return True

    def _meta(self, i):
        a = self.archivos[i]
        return {"id": i, "md5Checksum": hashlib.md5(a["datos"]).hexdigest(), "trashed": a.get("trashed", False),
                "lastModifyingUser": {"displayName": a.get("quien", "Rita")}}

    def crear(self, nombre, datos):
        i = f"id-{len(self.archivos) + 1}"
        self.archivos[i] = {"nombre": nombre, "datos": datos}
        self.subidas += 1
        return self._meta(i)

    def actualizar(self, i, datos):
        self.archivos[i].update(datos=datos, quien="Rita")
        self.subidas += 1
        return self._meta(i)

    def mirar(self, i):
        return self._meta(i)

    def bajar(self, i):
        return self.archivos[i]["datos"]

    def otro_guarda(self, i, datos, quien):
        self.archivos[i].update(datos=datos, quien=quien)


def _con_celda(plano: bytes, id: str, texto: str, y: int) -> bytes:
    return plano.decode().replace("</root>", f'<mxCell id="{id}" value="{texto}" style="rounded=0;whiteSpace=wrap;html=1;" '
                                  f'vertex="1" parent="1"><mxGeometry x="0" y="{y}" width="80" height="40" '
                                  f'as="geometry"/></mxCell></root>').encode()


def test_la_replica_sube_lo_de_aca_y_trae_lo_que_otros_cambian_en_drive(tmp_path):
    d = Dibujos(Mesa(tmp_path))
    nube = DriveDeMentira()
    r = Replica(nube, d)
    r.QUIETO_S = 0
    d.dibujar("hoja", "plano", 'caja a: "A"', "claude", "")
    r._poner("hoja", estado="esperando")
    r.una_vuelta("hoja")                                           # la primera vez: se crea en Drive
    e = r.estado("hoja")
    assert e.archivo == "id-1" and e.estado == "al día" and nube.archivos["id-1"]["datos"] == d.leer_bytes("hoja", "plano")
    assert e.link == "https://app.diagrams.net/#Gid-1"
    # cambia acá: se sube
    d.dibujar("hoja", "plano", 'caja b: "B"', "claude", "")
    r.una_vuelta("hoja")
    assert nube.archivos["id-1"]["datos"] == d.leer_bytes("hoja", "plano") and nube.subidas == 2
    r.una_vuelta("hoja")
    assert nube.subidas == 2                                        # nada nuevo: nada se sube
    # alguien guarda en Drive con draw.io: vuelve al plano y al croquis
    nube.otro_guarda("id-1", _con_celda(nube.bajar("id-1"), "deotro", "de Ana", 300), "Ana")
    r.una_vuelta("hoja")
    assert b'id="deotro"' in d.leer_bytes("hoja", "plano")
    assert any(e["id"] == "deotro" for e in json.loads(d.leer_bytes("hoja", "croquis"))["elements"])
    assert d.ultima("hoja", "plano").autor == "Ana (en Drive)"
    assert nube.subidas == 2                                        # lo traído no se vuelve a subir


def test_si_cambian_aca_y_en_drive_a_la_vez_se_juntan_y_vuelve_lo_junto(tmp_path):
    d = Dibujos(Mesa(tmp_path))
    nube = DriveDeMentira()
    r = Replica(nube, d)
    r.QUIETO_S = 0
    d.dibujar("hoja", "plano", 'caja a: "A"', "claude", "")
    r._poner("hoja", estado="esperando")
    r.una_vuelta("hoja")
    nube.otro_guarda("id-1", _con_celda(nube.bajar("id-1"), "deana", "de Ana", 300), "Ana")
    d.dibujar("hoja", "plano", 'caja mia: "mía"', "claude", "")     # acá, mientras tanto
    r.una_vuelta("hoja")
    plano = d.leer_bytes("hoja", "plano")
    assert b'id="deana"' in plano and b"taller:mia" in plano
    assert nube.bajar("id-1") == plano                              # lo junto quedó en los dos lados


def test_un_archivo_en_la_papelera_de_drive_se_avisa(tmp_path):
    d = Dibujos(Mesa(tmp_path))
    nube = DriveDeMentira()
    r = Replica(nube, d)
    d.dibujar("hoja", "plano", 'caja a: "A"', "claude", "")
    r._poner("hoja", estado="esperando")
    r.una_vuelta("hoja")
    nube.archivos["id-1"]["trashed"] = True
    r.una_vuelta("hoja")
    assert r.estado("hoja").estado == "error" and "papelera" in r.estado("hoja").error


def test_drive_pide_una_llave_valida_y_la_vuelta_de_google_no_necesita_cookie(tmp_path):
    dr = Drive(tmp_path, "https://taller.example")
    with pytest.raises(SinDrive):
        dr.guardar_cliente("cualquier-cosa", "secreto-largo-123")
    dr.guardar_cliente("123-abc.apps.googleusercontent.com", "un-secreto-de-google")
    assert dr.configurado() and not dr.conectado()
    assert oct((tmp_path / "drive.json").stat().st_mode & 0o777) == "0o600"
    url = dr.url_de_permiso()
    assert "drive.file" in url and "redirect_uri=https%3A%2F%2Ftaller.example%2Fdrive%2Fvuelta" in url
    with pytest.raises(SinDrive, match="ya se usó o venció"):
        dr.vuelta("un-codigo", "un-state-inventado")
    taller = Taller(tmp_path / "t", TOKEN, "https://taller.example", ["taller.example"], pintor=PintorDePrueba())
    with TestClient(taller.app(), base_url="http://127.0.0.1:8095") as c:
        r = c.get("/drive/vuelta?code=x&state=inventado")              # sin token ni cookie
        assert r.status_code == 200 and "ya se usó o venció" in r.text
        c.headers["Authorization"] = f"Bearer {TOKEN}"
        assert "ID de cliente" in c.get("/drive", headers={"Accept": "text/html"}).text
        assert c.get("/drive/de/nada").json()["conectado"] is False
