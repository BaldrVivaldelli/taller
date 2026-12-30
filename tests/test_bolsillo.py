"""El bolsillo: el taller de la laptop y su vuelta con el de casa. Dos talleres
de verdad: el de casa detrás de un cliente de prueba (sin red) y el bolsillo
hablándole por sus puertas HTTP de siempre."""
import json

import pytest
from starlette.testclient import TestClient

from taller.bolsillo import Bolsillo, SinCasa
from taller.puertas import Taller

from test_dibujos import PintorDePrueba
from test_taller import TOKEN


class BolsilloDePrueba(Bolsillo):
    """El bolsillo, pero los pedidos a casa van al cliente de prueba."""

    def __init__(self, dibujos, casa: TestClient | None):
        super().__init__(dibujos, "https://taller.example", TOKEN)
        self.cliente = casa

    def _pedir(self, metodo, ruta, cuerpo=None, espera=30):
        if self.cliente is None:
            raise SinCasa("no llego a casa (sin red)")
        r = self.cliente.request(metodo, ruta, json=cuerpo)
        return r.status_code, {k.lower(): v for k, v in r.headers.items()}, r.content


@pytest.fixture
def dos(tmp_path):
    casa = Taller(tmp_path / "casa", TOKEN, "https://taller.example", ["taller.example"],
                  pintor=PintorDePrueba())
    laptop = Taller(tmp_path / "laptop", TOKEN, "http://localhost:8095", ["localhost"], pintor=PintorDePrueba())
    with TestClient(casa.app(), base_url="http://127.0.0.1:8095") as c:
        c.headers["Authorization"] = f"Bearer {TOKEN}"
        laptop.bolsillo = BolsilloDePrueba(laptop.dibujos, c)
        yield casa, laptop, c


def _piezas(taller, nombre, cara):
    return set(taller.dibujos.modelo(nombre, cara).piezas)


def _iguales(casa, laptop, nombre):
    for cara in ("croquis", "plano"):
        assert casa.dibujos.leer_bytes(nombre, cara) == laptop.dibujos.leer_bytes(nombre, cara), cara


def test_lo_de_casa_baja_al_bolsillo_y_la_segunda_vuelta_no_hace_nada(dos):
    casa, laptop, _ = dos
    casa.dibujos.dibujar("hoja", "plano", 'caja a: "A"', "claude", "")
    v = laptop.bolsillo.sincronizar()
    assert sorted(v.bajados) == ["hoja (croquis)", "hoja (plano)"] and not v.subidos
    _iguales(casa, laptop, "hoja")
    assert laptop.bolsillo.sin_subir() == []
    v = laptop.bolsillo.sincronizar()
    assert v.contar() == "todo igual"


def test_lo_dibujado_en_el_bolsillo_sube_con_su_nota(dos):
    casa, laptop, _ = dos
    casa.dibujos.dibujar("hoja", "plano", 'caja a: "A"', "claude", "")
    laptop.bolsillo.sincronizar()
    laptop.dibujos.dibujar("hoja", "croquis", 'caja b: "B"', "claude", "de viaje")
    assert laptop.bolsillo.sin_subir() == ["hoja"]
    v = laptop.bolsillo.sincronizar()
    assert "hoja (croquis)" in v.subidos
    assert _piezas(casa, "hoja", "plano") == {"a", "b"}            # y por el espejo de casa, en el plano
    _iguales(casa, laptop, "hoja")
    assert casa.dibujos.ultima("hoja", "croquis").nota == "desde la laptop (el bolsillo)"
    assert laptop.bolsillo.sin_subir() == []


def test_si_cambian_los_dos_lados_se_juntan(dos):
    casa, laptop, _ = dos
    casa.dibujos.dibujar("hoja", "plano", 'caja a: "A"', "claude", "")
    laptop.bolsillo.sincronizar()
    casa.dibujos.dibujar("hoja", "plano", 'caja c: "de casa"', "claude", "")       # en casa, a la tarde
    laptop.dibujos.dibujar("hoja", "croquis", 'caja d: "de afuera"', "claude", "")  # lejos de casa
    v = laptop.bolsillo.sincronizar()
    assert v.juntados or v.subidos
    for taller in (casa, laptop):
        for cara in ("croquis", "plano"):
            assert {"a", "c", "d"} <= _piezas(taller, "hoja", cara), (taller is casa, cara)
    _iguales(casa, laptop, "hoja")


def test_un_dibujo_nuevo_del_bolsillo_aparece_en_casa(dos):
    casa, laptop, c = dos
    laptop.dibujos.dibujar("viaje", "plano", 'caja x: "hecho de viaje"', "claude", "")
    laptop.bolsillo.sincronizar()
    assert "viaje" in c.get("/dibujos/lista").json()
    assert _piezas(casa, "viaje", "plano") == {"x"} and _piezas(casa, "viaje", "croquis") == {"x"}
    _iguales(casa, laptop, "viaje")


def test_sin_casa_no_se_rompe_nada(tmp_path):
    laptop = Taller(tmp_path, TOKEN, "http://localhost:8095", ["localhost"], pintor=PintorDePrueba())
    b = BolsilloDePrueba(laptop.dibujos, None)
    laptop.dibujos.dibujar("hoja", "plano", 'caja a: "A"', "claude", "")
    assert b.llega() is False
    with pytest.raises(SinCasa):
        b.sincronizar()
    assert b.sin_subir() == ["hoja"]


def test_las_paginas_del_bolsillo(dos):
    casa, laptop, c = dos
    assert "no tiene otro con el que sincronizar" in c.get("/bolsillo", headers={"Accept": "text/html"}).text
    assert c.get("/dibujos/lista").json() == {}
    laptop.dibujos.dibujar("hoja", "plano", 'caja a: "A"', "claude", "")
    with TestClient(laptop.app(), base_url="http://localhost:8095") as l:
        l.headers["Authorization"] = f"Bearer {TOKEN}"
        pagina = l.get("/bolsillo", headers={"Accept": "text/html"}).text
        assert "Esperan subir" in pagina and "hoja" in pagina and "Sincronizar ahora" in pagina
        assert "Estás en el" in l.get("/dibujos", headers={"Accept": "text/html"}).text
        assert l.get("/confluence/de/hoja").json()["bolsillo"] is True
        r = l.post("/bolsillo/ya", follow_redirects=False)
        assert r.status_code == 303
    assert _piezas(casa, "hoja", "plano") == {"a"}


def test_una_base_que_no_es_un_sha_junta_sin_base(dos):
    casa, laptop, c = dos
    casa.dibujos.dibujar("hoja", "plano", 'caja a: "A"', "claude", "")
    otro = Taller(laptop.mesa.raiz.parent / "otro", TOKEN, "http://x", ["x"], pintor=PintorDePrueba())
    otro.dibujos.dibujar("hoja", "plano", 'caja z: "Z"', "claude", "")
    r = c.post("/d/hoja/plano", json={"datos": otro.dibujos.leer_bytes("hoja", "plano").decode(),
                                       "base": "../../etc/passwd"})
    assert r.status_code == 200 and r.json()["fusionado"] is True
    assert {"a", "z"} <= _piezas(casa, "hoja", "plano")
