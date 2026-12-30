"""La letra de las dos caras: el texto que viene del plano entra en las cajas del croquis, y vuelve igual."""
import json
import xml.etree.ElementTree as ET

import pytest

from taller import caras, espejo, ojos
from taller.dibujo import hueco, medir
from taller.dibujos import Dibujos
from taller.mesa import Mesa, sha256

from test_bolsillo import dos  # noqa: F401  (los dos talleres: el de casa y el de la laptop)

HOJA = '''
grupo carpinteria: "La carpintería"
caja pedido: "Pedido del cliente:\\nqué quiere y para cuándo,\\ncon todas las medidas." en carpinteria
caja corte: "Corta la madera según\\nla plantilla y la deja lista." en carpinteria color verde
caja hay: "¿Hay madera\\nde esa medida?" forma rombo en carpinteria
caja deposito: "Depósito:\\nlo que hay y dónde está." forma cilindro en carpinteria
caja aserradero: "El aserradero, que\\nmanda lo que falta" forma nube
caja sello: "Sale con su sello" forma círculo
caja ana: "Ana, la dueña" forma persona
nota viernes: "Los viernes no se corta:\\nse ordena y se limpia." junto a corte
flecha ana -> pedido: "encarga"
flecha pedido -> hay
flecha hay -> corte: "sí"
flecha hay -> aserradero: "no, hay que pedir" punteada
flecha deposito -> corte
flecha corte -> sello
'''


@pytest.fixture
def d(tmp_path):
    return Dibujos(Mesa(tmp_path))


def vivos(datos: bytes) -> dict[str, dict]:
    return espejo._vivos_croquis(datos)


def croquis(d, nombre="hoja") -> dict[str, dict]:
    return vivos(d.leer_bytes(nombre, "croquis"))


def letra_del_plano(d, celda: str, nombre="hoja") -> str:
    return caras._estilo(espejo._celdas_plano(d.leer_bytes(nombre, "plano"))[celda].get("style"))["fontSize"]


def que_dice_el_plano(d, nombre="hoja") -> dict[str, tuple[str, str]]:
    celdas = espejo._celdas_plano(d.leer_bytes(nombre, "plano"))
    return {i: (c.get("value"), letra_del_plano(d, i, nombre)) for i, c in celdas.items() if c.get("value")}


def entra(t: dict, forma: dict) -> bool:
    w, h = hueco({"ellipse": "círculo", "diamond": "rombo"}.get(forma["type"], "caja"), forma["width"], forma["height"])
    return t["width"] <= w and t["height"] <= h


def en_formas(elementos: dict[str, dict]) -> dict[str, tuple[dict, dict]]:
    """El texto pegado de cada forma (no el de las flechas), con su forma."""
    pares = ((e, elementos.get(e.get("containerId") or "")) for e in elementos.values() if e["type"] == "text")
    return {f["id"].removeprefix("taller:"): (t, f) for t, f in pares if f and f["type"] != "arrow"}


# ------------------------------------------------------------------ del plano al croquis

def test_lo_que_viene_del_plano_entra_en_sus_cajas(d):
    d.dibujar("hoja", "plano", HOJA, "ana", "")
    textos = en_formas(croquis(d))
    persona, forma = textos.pop("ana")
    assert len(textos) == 7
    for nombre, (t, f) in textos.items():
        assert entra(t, f), nombre
        assert 14 * 0.7 <= t["fontSize"] <= 14, nombre
        assert t["text"] == t["originalText"], nombre                          # ni un renglón más que en el plano
    assert persona["y"] >= forma["y"] + forma["height"]                        # el nombre va abajo, como allá
    assert not [a for a in ojos.revisar(d.modelo("hoja", "croquis"), "croquis") if "no entra" in a]


def test_un_texto_que_no_entra_ni_en_el_plano_va_con_su_letra():
    largo = "un texto larguísimo que no puede entrar de ninguna manera en una caja tan chica " * 3
    mxfile = caras.plano_vacio()
    raiz = caras._raiz_del_plano(mxfile)
    c = ET.SubElement(raiz, "mxCell", id="a", value=largo, vertex="1", parent="1", style="whiteSpace=wrap;html=1;fontSize=14;")
    ET.SubElement(c, "mxGeometry", x="0", y="0", width="120", height="60", attrib={"as": "geometry"})
    t, _ = en_formas(vivos(espejo.reflejar("plano", None, caras.plano_a_bytes(mxfile), None)))["a"]
    assert t["fontSize"] == 14


# ------------------------------------------------------------------ ida y vuelta

def test_la_letra_que_alguien_cambia_a_mano_llega_a_la_otra_cara_con_su_escala(d):
    d.dibujar("hoja", "plano", 'caja mesa: "La mesa"\ncaja silla: "La silla"\nflecha mesa -> silla', "ana", "")
    antes = d.leer_bytes("hoja", "croquis")
    doc = json.loads(antes)
    por_id = {e["id"]: e for e in doc["elements"]}
    por_id["taller:mesa:texto"]["fontSize"] = 28                                # la agranda
    copia = [{**por_id["taller:silla"], "id": "copia", "customData": None, "x": 900},
             {**por_id["taller:silla:texto"], "id": "copia-texto", "containerId": "copia", "x": 930}]
    doc["elements"] += copia                                                     # y duplica la otra
    d.guardar_a_mano("hoja", "croquis", caras.croquis_a_bytes(doc), sha256(antes), "ana")
    assert letra_del_plano(d, "taller:mesa") == "28"
    assert letra_del_plano(d, "copia") == letra_del_plano(d, "taller:silla") == "14"


def test_lo_que_nace_en_el_croquis_conserva_su_letra_cuando_cambia_en_el_plano(d):
    d.dibujar("hoja", "croquis", 'caja mesa: "La mesa del fondo"', "ana", "")
    assert letra_del_plano(d, "taller:mesa") == "14"
    d.dibujar("hoja", "plano", 'caja mesa: "La mesa de al lado"', "ana", "")
    t, f = en_formas(croquis(d))["mesa"]
    assert (t["text"], t["fontSize"]) == ("La mesa de al lado", 20) and entra(t, f)


def test_mover_una_caja_en_el_plano_lleva_su_texto_como_esta(d):
    d.dibujar("hoja", "croquis", 'caja mesa: "La mesa"\ncaja silla: "La silla"', "ana", "")
    antes = d.leer_bytes("hoja", "croquis")
    doc = json.loads(antes)
    t = next(e for e in doc["elements"] if e["id"] == "taller:mesa:texto")
    t.update(textAlign="left", x=t["x"] - 7, version=t["version"] + 1)            # alineado a mano
    d.guardar_a_mano("hoja", "croquis", caras.croquis_a_bytes(doc), sha256(antes), "ana")
    plano = d.leer_bytes("hoja", "plano")
    mxfile, _ = caras.leer_plano(plano)
    g = next(c for c in caras._raiz_del_plano(mxfile) if c.get("id") == "taller:mesa").find("mxGeometry")
    g.set("x", str(float(g.get("x")) + 50))
    d.guardar_a_mano("hoja", "plano", caras.plano_a_bytes(mxfile), sha256(plano), "ana")
    ahora = croquis(d)["taller:mesa:texto"]
    assert (ahora["textAlign"], ahora["x"], ahora["fontSize"]) == ("left", t["x"] + 50, 20)


# ------------------------------------------------------------------ un trazo en el croquis

def test_un_trazo_en_el_croquis_respeta_la_letra_de_lo_que_ya_estaba(d):
    d.dibujar("hoja", "plano", HOJA, "ana", "")
    antes = croquis(d)
    plano = que_dice_el_plano(d)
    d.dibujar("hoja", "croquis", 'caja cola: "La cola\\nde carpintero"\nflecha cola -> sello', "ana", "")
    ahora = croquis(d)
    campos = ("text", "fontSize", "width", "height", "customData")
    for i, e in antes.items():
        if e["type"] == "text":
            assert {k: ahora[i][k] for k in campos} == {k: e[k] for k in campos}, i
    assert en_formas(ahora)["cola"][0]["fontSize"] == 20                          # lo nuevo, con la del croquis
    assert not [a for a in ojos.revisar(d.modelo("hoja", "croquis"), "croquis") if "no entra" in a]
    escrito = que_dice_el_plano(d)
    assert {i: escrito[i] for i in plano} == plano                                # y el plano dice lo mismo, igual de grande

    d.dibujar("hoja", "croquis", 'caja corte: "Corta, lija y\\nencera la madera\\nantes de armar el mueble"', "ana", "")
    t, f = en_formas(croquis(d))["corte"]
    assert t["fontSize"] == en_formas(antes)["corte"][0]["fontSize"] and entra(t, f)      # pareja con sus vecinas
    assert letra_del_plano(d, "taller:corte") == "14"

    d.dibujar("hoja", "croquis", "acomodar: todo", "ana", "")
    textos = en_formas(croquis(d))
    assert {t["fontSize"] for t, _ in textos.values()} == {20} and all(entra(t, f) for t, f in textos.values())
    assert letra_del_plano(d, "taller:corte") == "14"


@pytest.mark.parametrize("nace,otra", [("plano", "croquis"), ("croquis", "plano")])
def test_un_texto_sin_caja_es_uno_solo_y_no_se_pierde(d, nace, otra):
    d.dibujar("hoja", nace, 'caja titulo: "Cómo se arma una mesa" forma texto\ncaja mesa: "La mesa"', "ana", "")
    for cara, dice in ((otra, "Cómo se arma una silla"), (nace, "Cómo se arma un estante")):
        d.dibujar("hoja", cara, 'caja martillo: "El martillo"', "ana", "")         # otra cosa: el título no se toca
        d.dibujar("hoja", cara, f'caja titulo: "{dice}"', "ana", "")
        assert {d.modelo("hoja", c).piezas["titulo"].texto for c in ("croquis", "plano")} == {dice}
        textos = [e["text"] for e in croquis(d).values() if e["type"] == "text" and e["id"].startswith("taller:titulo")]
        assert textos == [dice]                                                   # en un renglón, y sin otro encima


# ------------------------------------------------------------------ los dibujos de antes

def como_antes(datos: bytes, solo: set[str] | None = None) -> bytes:
    """El croquis que hacía el espejo con la regla vieja: la letra del plano × 1,4, a lo ancho de la caja."""
    doc = json.loads(datos)
    por_id = {e["id"]: e for e in doc["elements"]}
    for t in doc["elements"]:
        f = por_id.get(t.get("containerId") or "")
        if t["type"] != "text" or (solo and (not f or f["id"] not in solo)):
            continue
        cd = t["customData"]
        tam = round(t["fontSize"] / cd.pop("escala", 1.4) * 1.4)
        if f and f["type"] != "arrow":
            w, h, renglones = medir(t["originalText"], "croquis", max(20, f["width"] - 20), tam)
            t.update(fontSize=tam, width=w, height=h, text="\n".join(renglones),
                     x=f["x"] + (f["width"] - w) / 2, y=f["y"] + (f["height"] - h) / 2)
        else:
            t["fontSize"] = tam
    return caras.croquis_a_bytes(doc)


def poner_viejo(d, nombre: str, datos: bytes) -> None:
    """Deja ese croquis en la última puntada, pintado con el pintor de antes."""
    d.ruta(nombre, "croquis").write_bytes(datos)
    sha = d.mesa.guardar_objeto(datos)
    d.mesa._db.execute("update puntadas set sha = ? where que = 'croquis' and nombre = ?", (sha, nombre))
    d.guardar_vista(nombre, "croquis", d.ultima(nombre, "croquis").n, b"PNG", [])


def test_los_croquis_de_antes_se_corrigen_una_sola_vez(d):
    d.dibujar("hoja", "plano", HOJA, "ana", "la carpintería")
    bien = croquis(d)
    viejo = como_antes(d.leer_bytes("hoja", "croquis"))
    poner_viejo(d, "hoja", viejo)
    assert not all(entra(t, f) for t, f in en_formas(vivos(viejo)).values())
    plano, puntada = d.leer_bytes("hoja", "plano"), d.ultima("hoja", "croquis")

    assert d.poner_la_letra() == ["hoja"]
    ahora = croquis(d)
    campos = ("text", "fontSize", "customData")
    assert {i: [e.get(k) for k in campos] for i, e in ahora.items()} == {i: [e.get(k) for k in campos] for i, e in bien.items()}
    assert d.leer_bytes("hoja", "plano") == plano
    p = d.ultima("hoja", "croquis")                                              # no es una puntada de nadie
    assert (p.n, p.autor, p.nota, p.fecha) == (puntada.n, puntada.autor, puntada.nota, puntada.fecha)
    assert p.sha == sha256(d.leer_bytes("hoja", "croquis")) and d.mesa.objeto(puntada.sha).read_bytes() == viejo
    assert d.vista("hoja", "croquis", p.n) is None                               # se vuelve a pintar
    assert d.poner_la_letra() == []


def test_en_un_croquis_hecho_a_mano_solo_se_toca_lo_que_se_sale(d):
    d.dibujar("hoja", "croquis", 'caja a: "La mesa"\ncaja b: "La silla"\ncaja c: "El estante"\ncaja e: "Una caja con lugar"', "ana", "")
    d.dibujar("hoja", "plano", 'caja largo: "Un texto que en el plano\\nentra justo en su caja,\\ny en el croquis se salía"', "ana", "")
    viejo = json.loads(como_antes(d.leer_bytes("hoja", "croquis"), {"taller:largo"}))
    por_id = {e["id"]: e for e in viejo["elements"]}
    por_id["taller:a:texto"]["fontSize"] = 36                                    # esta letra la eligió alguien
    por_id["taller:a:texto"]["width"] = 400
    # y a esta se le agrandó la caja después de cortar el texto
    por_id["taller:e:texto"].update(text="Una\ncaja con\nlugar", height=75)
    poner_viejo(d, "hoja", caras.croquis_a_bytes(viejo))
    antes = croquis(d)
    assert d.poner_la_letra() == ["hoja"]
    ahora = croquis(d)
    assert {i for i in antes if antes[i] != ahora[i]} == {"taller:largo:texto", "taller:e:texto"}
    textos = en_formas(ahora)
    assert entra(*textos["largo"]) and 14 <= textos["largo"][0]["fontSize"] < 20  # la más grande que entra
    assert (textos["e"][0]["text"], textos["e"][0]["fontSize"]) == ("Una caja con lugar", 20)


def test_un_croquis_que_no_se_puede_leer_no_frena_a_los_demas(d):
    d.dibujar("hoja", "plano", HOJA, "ana", "")
    poner_viejo(d, "hoja", como_antes(d.leer_bytes("hoja", "croquis")))
    d.dibujar("a-medias", "plano", HOJA, "ana", "")
    poner_viejo(d, "a-medias", b"{ esto no es un croquis")
    assert d.poner_la_letra() == ["hoja"]


def test_lo_que_se_corrige_en_casa_baja_solo_al_bolsillo(dos):  # noqa: F811
    casa, laptop, _ = dos
    casa.dibujos.dibujar("hoja", "plano", HOJA, "ana", "")
    poner_viejo(casa.dibujos, "hoja", como_antes(casa.dibujos.leer_bytes("hoja", "croquis")))
    laptop.bolsillo.sincronizar()
    assert casa.dibujos.poner_la_letra() == ["hoja"]
    v = laptop.bolsillo.sincronizar()
    assert v.bajados == ["hoja (croquis)"] and not v.subidos and not v.juntados
    assert laptop.dibujos.leer_bytes("hoja", "croquis") == casa.dibujos.leer_bytes("hoja", "croquis")
    assert laptop.bolsillo.sincronizar().contar() == "todo igual"
