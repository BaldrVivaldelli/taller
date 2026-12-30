"""Los vínculos: una pieza lleva un link (la tarjeta de su caja), en las dos caras."""
import json
import xml.etree.ElementTree as ET

import pytest

from taller import acomodar, caras, espejo, trazo
from taller.dibujos import Dibujos
from taller.mesa import Mesa
from taller.trazo import ErroresDeTrazo

TARJETA = "https://ejemplo.atlassian.net/browse/AA-41"


def dibujar(cara, texto_trazo, datos=None):
    doc, modelo = caras.leer(cara, datos)
    c = trazo.aplicar(modelo, trazo.leer(texto_trazo))
    movidas = acomodar.acomodar(modelo, c, cara)
    return caras.escribir(cara, doc, modelo, movidas), modelo, c


def test_el_trazo_pone_y_saca_un_vinculo():
    datos, modelo, _ = dibujar("plano", f'caja login: "Login" vínculo {TARJETA}\ncaja api: "API"')
    assert modelo.piezas["login"].vinculo == TARJETA
    assert f"vínculo {TARJETA}" in modelo.como_trazo()
    _, modelo2, c = dibujar("plano", "caja login sin vínculo", datos)
    assert modelo2.piezas["login"].vinculo is None and c.cambiadas == ["login"]
    _, modelo3, _ = dibujar("plano", f"caja api vinculo {TARJETA}", datos)      # sin tilde también
    assert modelo3.piezas["api"].vinculo == TARJETA


def test_un_vinculo_que_no_es_un_link_vuelve_con_su_arreglo():
    with pytest.raises(ErroresDeTrazo) as e:
        trazo.leer('caja a: "A" vínculo AA-41')
    assert "link entero" in str(e.value) and "renglón 1" in str(e.value)


def test_en_el_croquis_es_el_link_del_elemento():
    datos, _, _ = dibujar("croquis", f'caja login: "Login" vínculo {TARJETA}')
    el = next(e for e in json.loads(datos)["elements"] if e["id"] == "taller:login")
    assert el["link"] == TARJETA
    _, modelo = caras.leer("croquis", datos)
    assert modelo.piezas["login"].vinculo == TARJETA


def test_en_el_plano_la_celda_va_envuelta_como_la_guarda_drawio():
    datos, _, _ = dibujar("plano", f'grupo back: "Back"\ncaja login: "Login" en back vínculo {TARJETA}')
    raiz = ET.fromstring(datos).find("diagram/mxGraphModel/root")
    objeto = raiz.find("UserObject")
    assert objeto is not None and objeto.get("id") == "taller:login" and objeto.get("link") == TARJETA
    assert objeto.get("label") == "Login"
    celda = objeto.find("mxCell")
    assert celda.get("id") is None and celda.get("parent") == "taller:back" and "taller=login" in celda.get("style")
    assert "tallerobjeto" not in datos.decode()                       # lo de adentro nunca sale al archivo
    # sin vínculo vuelve a ser una celda simple
    datos2, _, _ = dibujar("plano", "caja login sin vínculo", datos)
    raiz2 = ET.fromstring(datos2).find("diagram/mxGraphModel/root")
    assert raiz2.find("UserObject") is None and raiz2.find("mxCell[@id='taller:login']") is not None


def test_lo_que_drawio_le_agrego_a_mano_a_una_celda_se_conserva():
    datos, _, _ = dibujar("plano", 'caja login: "Login"\ncaja api: "API"')
    # draw.io: alguien le puso un tooltip a la caja → la celda pasa a estar envuelta
    mxfile = ET.fromstring(datos)
    raiz = mxfile.find("diagram/mxGraphModel/root")
    celda = raiz.find("mxCell[@id='taller:login']")
    i = list(raiz).index(celda)
    envoltorio = ET.Element("UserObject", {"label": celda.attrib.pop("value"), "tooltip": "la puerta",
                                           "id": celda.attrib.pop("id")})
    envoltorio.append(celda)
    raiz[i] = envoltorio
    a_mano = ET.tostring(mxfile)
    _, modelo = caras.leer("plano", a_mano)
    assert modelo.piezas["login"].texto == "Login"                    # el taller la sigue viendo
    datos2, modelo2, _ = dibujar("plano", f'caja login: "Login nuevo" vínculo {TARJETA}', a_mano)
    objeto = ET.fromstring(datos2).find("diagram/mxGraphModel/root/UserObject")
    assert objeto.get("tooltip") == "la puerta" and objeto.get("link") == TARJETA
    assert objeto.get("label") == "Login nuevo"
    datos3, _, _ = dibujar("plano", "caja login sin vínculo", datos2)
    objeto = ET.fromstring(datos3).find("diagram/mxGraphModel/root/UserObject")
    assert objeto is not None and objeto.get("tooltip") == "la puerta" and objeto.get("link") is None


def test_el_espejo_lleva_el_vinculo_de_una_cara_a_la_otra():
    plano, _, _ = dibujar("plano", 'caja login: "Login"')
    croquis = espejo.reflejar("plano", None, plano, None)
    plano2, _, _ = dibujar("plano", f"caja login vínculo {TARJETA}", plano)
    croquis2 = espejo.reflejar("plano", plano, plano2, croquis)
    assert caras.leer("croquis", croquis2)[1].piezas["login"].vinculo == TARJETA
    # y de vuelta: se lo saca en el croquis
    doc, modelo = caras.leer("croquis", croquis2)
    el = next(e for e in doc["elements"] if e["id"] == "taller:login")
    el["link"], el["version"] = None, el["version"] + 1
    croquis3 = caras.croquis_a_bytes(doc)
    plano3 = espejo.reflejar("croquis", croquis2, croquis3, plano2)
    assert caras.leer("plano", plano3)[1].piezas["login"].vinculo is None


def test_juntar_dos_manos_con_celdas_envueltas(tmp_path):
    base, _, _ = dibujar("plano", 'caja login: "Login"\ncaja api: "API"')
    otro, _, _ = dibujar("plano", f"caja login vínculo {TARJETA}", base)       # el taller puso el vínculo
    yo, _, _ = dibujar("plano", 'caja api: "API v2"', base)                    # mientras, alguien cambió api
    junto = caras.fusionar_plano(base, otro, yo)
    m = caras.leer("plano", junto)[1]
    assert m.piezas["login"].vinculo == TARJETA and m.piezas["api"].texto == "API v2"


def test_la_mesa_lleva_el_vinculo_a_las_dos_caras(tmp_path):
    d = Dibujos(Mesa(tmp_path))
    d.dibujar("tienda", "plano", 'caja login: "Login"', "rita", "")
    d.dibujar("tienda", "plano", f"caja login vínculo {TARJETA}", "taller", "AA-41 enganchada")
    assert d.modelo("tienda", "plano").piezas["login"].vinculo == TARJETA
    assert d.modelo("tienda", "croquis").piezas["login"].vinculo == TARJETA
    assert f"vínculo {TARJETA}" in d.describir("tienda", "plano")
