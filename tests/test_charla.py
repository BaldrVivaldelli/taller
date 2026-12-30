"""La charla: lo que la aguja propone y Rita contesta, en qué fase anda una
trama, la página para contestar, el material reservado, los bocetos y las
piezas sueltas de la aguja (saberes, letras, dibujos, veredicto)."""
import json

import pytest
from starlette.testclient import TestClient

from taller.aguja import leer_bocetos, letras_md, revisar_dibujo, saberes, veredicto
from taller.mesa import RESERVADO, Rechazo, sha_reservado
from taller.propuestas import Propuestas
from taller.puertas import Taller
from test_taller import NOCHE, TOKEN, sembrar
from test_vidriera import GALLETA, HTML

ORIGEN = {"Origin": "http://127.0.0.1:8095"}


@pytest.fixture
def taller(tmp_path):
    t = Taller(tmp_path, TOKEN, "https://taller.example", ["taller.example"])
    sembrar(t.mesa)
    return t


@pytest.fixture
def web(taller):
    with TestClient(taller.app(), base_url="http://127.0.0.1:8095", follow_redirects=False) as c:
        c.headers.update(GALLETA)
        yield c


# ------------------------------------------------------------------ las fases

def test_la_fase_sale_de_la_charla(tmp_path):
    p = Propuestas(tmp_path)
    assert p.fase("x", [1])["fase"] == "entender"                       # sin encargo
    e = p.proponer("x", "m1", "encargo", "## Lo que se tiene que ver\n- algo", [1])
    assert p.esperando("x").id == e.id and p.fase("x", [1])["fase"] == "entender"   # todavía no aprobado
    with pytest.raises(ValueError):
        p.proponer("x", "m1", "pregunta", "¿otra?", [1])                  # una sola esperando por trama
    p.contestar(e.id, "aprobada")
    f = p.fase("x", [1])
    assert f["fase"] == "bocetos" and "algo" in f["encargo"]
    b = p.proponer("x", "m2", "bocetos", json.dumps([{"letra": "a", "texto": "t a"}, {"letra": "b", "texto": "t b"}]), [1])
    with pytest.raises(ValueError):
        p.contestar(b.id, "elegida", "z")                                 # no hay boceto z
    p.contestar(b.id, "elegida", "b")
    f = p.fase("x", [1])
    assert f["fase"] == "escribir" and f["elegido"]["texto"] == "t b" and f["elegido_cuando"]
    assert p.fase("x", [1, 2])["fase"] == "entender"                    # una nota nueva: entender otra vez
    p.proponer("x", "m3", "encargo", e.texto, [1, 2], cambia=False, estado="aprobada")
    assert p.fase("x", [1, 2])["fase"] == "escribir"                    # siguió el mismo: sin bocetos nuevos


def test_si_rita_no_quiere_ningun_boceto_se_bocetea_de_nuevo(tmp_path):
    p = Propuestas(tmp_path)
    e = p.proponer("x", None, "encargo", "el encargo", [1])
    p.contestar(e.id, "aprobada")
    b = p.proponer("x", None, "bocetos", json.dumps([{"letra": "a", "texto": "t"}]), [1])
    p.contestar(b.id, "corregida", "ninguno: más grande")
    p.proponer("x", None, "encargo", "el encargo", [1, 2], cambia=False, estado="aprobada")
    assert p.fase("x", [1, 2])["fase"] == "bocetos"


@pytest.mark.con_tramas
def test_una_correccion_del_encargo_es_una_nota_y_vuelve_a_entender(web, taller):
    taller.mesa.anotar("noche", "un faro gigante", "rita (web)")
    pr = taller.propuestas.proponer("noche", None, "encargo", "## Lo que se tiene que ver\n- **el faro** grande", [1])
    pagina = web.get("/t/noche", headers=HTML).text
    assert "La aguja entendió esto" in pagina and "<strong>el faro</strong>" in pagina and "<li>" in pagina
    assert "te espera: un encargo para aprobar" in web.get("/", headers=HTML).text
    r = web.post(f"/propuestas/{pr.id}/corregir", data={"texto": "que sea  violeta"}, headers=ORIGEN)
    assert r.status_code == 303
    assert taller.propuestas.propuesta(pr.id).estado == "corregida"
    assert [n.texto for n in taller.mesa.notas("noche", abiertas=True)][0] == "que sea violeta"
    assert taller.fase("noche")["fase"] == "entender"
    pagina = web.get("/t/noche", headers=HTML).text
    assert "La aguja entendió esto" not in pagina and "la aguja propuso el encargo · lo corregiste" in pagina


@pytest.mark.con_tramas
def test_desde_la_pagina_se_aprueba_se_elige_y_se_contesta(web, taller):
    e = taller.propuestas.proponer("noche", None, "encargo", "el encargo", [])
    assert web.post(f"/propuestas/{e.id}/aprobar", headers={"Origin": "https://otro"}).status_code == 403
    assert web.post(f"/propuestas/{e.id}/elegir", data={"letra": "a"}, headers=ORIGEN).headers["location"].startswith(
        "/t/noche?hecho=eso%20no")
    web.post(f"/propuestas/{e.id}/aprobar", headers=ORIGEN)
    assert taller.propuestas.propuesta(e.id).estado == "aprobada"

    t = taller.cola.encolar("noche", "boceto", {}, "prueba")
    b = taller.propuestas.proponer("noche", None, "bocetos", json.dumps(
        [{"letra": l, "titulo": f"camino {l}", "idea": "una idea", "texto": "x", "trabajo": t.id} for l in "abc"]), [])
    pagina = web.get("/t/noche", headers=HTML).text
    assert "Tres caminos" in pagina and f"/trabajos/{t.id}/hoja.png" in pagina and "camino c" in pagina
    web.post(f"/propuestas/{b.id}/elegir", data={"letra": "c"}, headers=ORIGEN)
    assert taller.propuestas.propuesta(b.id).respuesta == "c"

    q = taller.propuestas.proponer("noche", None, "pregunta", "¿De día o de noche?", [])
    assert "La aguja te pregunta" in web.get("/t/noche", headers=HTML).text
    web.post(f"/propuestas/{q.id}/responder", data={"texto": "de noche"}, headers=ORIGEN)
    assert taller.propuestas.propuesta(q.id).respuesta == "de noche"
    assert "contestaste: de noche" in web.get("/t/noche", headers=HTML).text


@pytest.mark.con_tramas
def test_la_aguja_deja_propuestas_por_http_y_un_encargo_aprobado_solo_si_no_cambia(taller):
    taller.mesa.anotar("noche", "más lento", "rita (web)")
    m = taller.tomar_mano("a", ["claude"])
    with TestClient(taller.app(), base_url="http://127.0.0.1:8095") as c:
        c.headers["Authorization"] = f"Bearer {TOKEN}"
        assert c.post(f"/manos/{m.id}/propuesta", json={"tipo": "encargo", "texto": "x", "notas": [1],
                                                        "estado": "aprobada"}).status_code == 409
        r = c.post(f"/manos/{m.id}/propuesta", json={"tipo": "encargo", "texto": "x", "notas": [1], "cambia": False,
                                                     "estado": "aprobada"})
        assert r.status_code == 200 and r.json()["estado"] == "aprobada"
        assert c.get(f"/manos/{m.id}/fase").json()["fase"] == "escribir"
        assert c.post("/manos/nada/propuesta", json={"tipo": "pregunta", "texto": "x"}).status_code == 404
        e = c.get("/aguja/siguiente?aguja=b&puede=claude&espera=0")
        assert e.status_code == 204                                       # noche la tiene la mano de a


@pytest.mark.con_tramas
def test_el_encargo_de_una_mano_trae_la_charla_entera_y_las_letras(taller):
    taller.mesa.anotar("noche", "más lento", "rita (web)")
    n = taller.mesa.notas("noche")[0]
    taller.mesa.resolver(n.id, "claude (aguja)", "a 1 vuelta")
    taller.mesa.anotar("noche", "y el faro más grande", "rita (web)")
    q = taller.propuestas.proponer("noche", None, "pregunta", "¿cuánto?", [])
    taller.propuestas.contestar(q.id, "respondida", "el doble")
    with TestClient(taller.app(), base_url="http://127.0.0.1:8095") as c:
        c.headers["Authorization"] = f"Bearer {TOKEN}"
        assert c.post("/obrero/fuentes", json={"fuentes": ["C059", "URW Gothic", "C059"]}).json() == {"fuentes": 2}
        e = c.get("/aguja/siguiente?aguja=a&puede=claude&espera=0").json()
    assert [x["que"] for x in e["charla"]] == ["nota", "nota", "pregunta"]
    assert e["charla"][0]["respuesta"] == "claude (aguja): a 1 vuelta" and e["charla"][2]["respuesta"] == "el doble"
    assert e["fuentes"] == ["C059", "URW Gothic"] and e["fase"]["fase"] == "entender"
    assert e["ultima_puntada"]


# ------------------------------------------------------------------ material reservado

@pytest.mark.con_tramas
def test_el_material_reservado_vive_en_el_telar_y_la_mesa_guarda_su_sello(taller):
    sha = "ab" * 32
    p = taller.mesa.reservar("marca-logo.svg", sha, "rita")
    datos = (taller.mesa.carpeta / "marca-logo.svg").read_bytes()
    assert datos.startswith(RESERVADO) and sha_reservado(datos) == sha and p.n == 1
    assert taller.mesa.reservados() == ["marca-logo.svg"]
    with pytest.raises(Rechazo):
        taller.mesa.reservar("x.svg", "no-es-un-sha", "rita")
    texto = NOCHE.replace("adjunto faro: faro.svg", "adjunto faro: marca-logo.svg")
    taller.mesa.escribir("marca", texto, "rita", "con el logo reservado")    # evalúa: el sello existe
    archivos = taller.mesa.instantanea("marca")
    assert sha_reservado(taller.mesa.objeto(archivos["marca-logo.svg"]).read_bytes()) == sha


# ------------------------------------------------------------------ bocetos

@pytest.mark.con_tramas
def test_un_boceto_se_teje_sin_tocar_la_trama_y_sin_video(taller):
    taller.mesa.anotar("noche", "otra cosa", "rita (web)")
    m = taller.tomar_mano("a", ["claude"])
    antes = taller.mesa.leer("noche")
    with TestClient(taller.app(), base_url="http://127.0.0.1:8095") as c:
        c.headers["Authorization"] = f"Bearer {TOKEN}"
        mal = c.post(f"/manos/{m.id}/boceto", json={"letra": "a", "texto": "trama 1\ncapa x:\n  nada:\n"}).json()
        assert "errores" in mal
        bien = c.post(f"/manos/{m.id}/boceto", json={"letra": "b", "texto": antes.replace("36 px", "60 px")}).json()
    t = taller.cola.trabajo(bien["trabajo"])
    assert t.modo == "boceto" and "60 px" in taller.mesa.objeto(t.archivos["noche.trama"]).read_text()
    assert taller.mesa.leer("noche") == antes and "faro.svg" in t.archivos and "invierno.trama" in t.archivos
    tomado = taller.cola.tomar("o")
    carpeta = taller.cola.carpeta(tomado.id)
    carpeta.mkdir(parents=True)
    (carpeta / "hoja.png").write_bytes(b"x")
    with pytest.raises(ValueError):
        taller.cola.terminar(tomado.id)                                   # falta tejido.png
    (carpeta / "tejido.png").write_bytes(b"x")
    assert taller.cola.terminar(tomado.id).estado == "listo"              # sin tejido.mp4
    assert taller.cola.recientes() == []                                  # un boceto no se cuelga en la vidriera


# ------------------------------------------------------------------ piezas de la aguja

def test_los_saberes_entran_por_sus_palabras(tmp_path):
    (tmp_path / "puerto.md").write_text("palabras: puerto, faro sur\n# Faro Sur\nel azul")
    (tmp_path / "otra.md").write_text("palabras: nieve\n# Nieves")
    (tmp_path / "sin.md").write_text("# sin palabras: no entra nunca")
    assert saberes(tmp_path, ["Faro-Sur-Mecha", "mezclar FARO SUR con un anime"]) == {"puerto": "# Faro Sur\nel azul"}
    assert saberes(tmp_path, ["puertas"]) == {}                            # palabra entera
    assert set(saberes(tmp_path, ["nieve en el puerto"])) == {"puerto", "otra"}
    assert saberes(tmp_path / "no-existe", ["puerto"]) == {}


def test_las_letras_dicen_como_se_nombran():
    md = letras_md(["C059", "URW Gothic"], ["faro.svg", "Anton-Regular.ttf", "marca.otf"], ["marca.otf"])
    assert "- URW Gothic" in md and "- Anton-Regular.ttf" in md and "faro.svg" not in md
    assert "- marca.otf (reservada" in md
    assert "usar letras" not in md                       # la biblioteca de letras se nombra solo si está en la mesa
    assert "usar letras" in letras_md([], [], [], ["noche", "letras"])


def test_leer_bocetos(tmp_path):
    r = tmp_path / "BOCETOS.md"
    r.write_text("# Bocetos\n\n## a) El taladro\nGira y\nperfora.\n\n## B) Letra\nGrande.\n### c) Espiral\n")
    assert leer_bocetos(r) == {"a": ("El taladro", "Gira y perfora."), "b": ("Letra", "Grande."), "c": ("Espiral", "")}
    assert leer_bocetos(tmp_path / "no") == {}


def test_el_veredicto_del_ojo():
    assert veredicto("veredicto: va\nbien") is True
    assert veredicto("  Veredicto: NO VA\nmal") is False
    assert veredicto("veredicto: vamos") is None and veredicto("el farol se ve") is None


@pytest.mark.parametrize("svg, problema", [
    ('<svg xmlns="http://www.w3.org/2000/svg"><path d="M0 0L1 1"/></svg>', None),
    ('<svg xmlns="http://www.w3.org/2000/svg"><defs><linearGradient id="g"/></defs><rect fill="url(#g)"/></svg>', None),
    ('<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>', "script"),
    ('<svg xmlns="http://www.w3.org/2000/svg"><image href="x.png"/></svg>', "image"),
    ('<svg xmlns="http://www.w3.org/2000/svg"><rect fill="url(http://afuera/x)"/></svg>', "afuera"),
    ('<svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"><a xlink:href="file:///etc/passwd"/></svg>', "afuera"),
    ('<svg', "no es un SVG"),
    ('<html/>', "no empieza con <svg>"),
])
def test_un_dibujo_es_solo_formas(tmp_path, svg, problema):
    r = tmp_path / "x-dibujo.svg"
    r.write_text(svg)
    resultado = revisar_dibujo(r)
    assert (resultado is None) if problema is None else (problema in resultado)
