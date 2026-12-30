"""Un taller sin el lenguaje de las tramas solo dibuja: ni herramientas ni
páginas de tramas, y todo lo de los dibujos anda igual. Se prueba apagando el
lenguaje a mano, así corre también donde `trama` está instalado."""
import json

import pytest
from starlette.testclient import TestClient

from taller import ajustes, lenguaje
from taller.mesa import Mesa, Rechazo
from taller.puertas import Taller, instrucciones
from test_dibujos import PintorDePrueba
from test_taller import TOKEN, llamar, texto
from test_vidriera import GALLETA, HTML

DE_TRAMAS = {"guia", "vocabulario", "listar", "leer", "escribir", "mostrar", "adjuntar", "reservar", "tejer", "ver"}
DE_DIBUJOS = {"guia_de_dibujo", "dibujos", "leer_dibujo", "dibujar", "mirar", "en_drive", "en_confluence", "anotar",
              "resolver"}


@pytest.fixture
def sin_tramas(monkeypatch):
    monkeypatch.setattr(lenguaje, "HAY", False)


@pytest.fixture
def c(sin_tramas, tmp_path):
    taller = Taller(tmp_path, TOKEN, "https://taller.example", ["taller.example"], pintor=PintorDePrueba())
    with TestClient(taller.app(), base_url="http://127.0.0.1:8095", follow_redirects=False) as cliente:
        cliente.headers["Authorization"] = f"Bearer {TOKEN}"
        yield cliente


def herramientas(c: TestClient) -> set[str]:
    r = c.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
               headers={"Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-11-25"})
    assert r.status_code == 200, r.text
    cuerpo = r.text.strip()
    mensaje = json.loads(cuerpo if cuerpo.startswith("{") else [l[5:] for l in cuerpo.splitlines() if l.startswith("data:")][-1])
    return {h["name"] for h in mensaje["result"]["tools"]}


def test_sin_el_lenguaje_el_taller_ofrece_solo_las_herramientas_de_dibujo(c):
    hay = herramientas(c)
    assert hay == DE_DIBUJOS and not hay & DE_TRAMAS
    assert "trama" not in instrucciones().lower() and "se dibuja" in instrucciones()
    assert ajustes.PERSONA in instrucciones()                    # a quién se le habla, por su nombre


def test_con_el_lenguaje_estan_las_de_los_dos_oficios(tmp_path, monkeypatch):
    monkeypatch.setattr(lenguaje, "HAY", True)      # las herramientas se anotan igual: no hace falta evaluar nada
    taller = Taller(tmp_path, TOKEN, "https://taller.example", ["taller.example"], pintor=PintorDePrueba())
    with TestClient(taller.app(), base_url="http://127.0.0.1:8095") as cliente:
        cliente.headers["Authorization"] = f"Bearer {TOKEN}"
        assert herramientas(cliente) == DE_DIBUJOS | DE_TRAMAS


def test_sin_el_lenguaje_se_dibuja_y_se_anota_como_siempre(c):
    r = llamar(c, "dibujar", nombre="casa", cara="plano", trazo='caja a: "A"\ncaja b: "B"\nflecha a -> b',
               autor="claude", nota="dos cajas")
    assert "entró: plano de «casa»" in r[0]["text"] and r[1]["type"] == "image"
    assert "casa:" in texto(llamar(c, "dibujos"))
    assert "anotada" in texto(llamar(c, "anotar", nombre="casa", texto="más grande", autor="rita"))   # de dibujo, sin decirlo
    plano = c.get("/d/casa/casa.drawio")
    assert plano.status_code == 200 and b"taller:a" in plano.content     # el archivo de draw.io, para bajar
    assert c.get("/d/casa/plano.png").status_code == 200
    croquis = c.get("/d/casa/casa.excalidraw")                           # el espejo: la otra cara nace sola
    assert croquis.status_code == 200 and croquis.json()["type"] == "excalidraw"


def test_sin_el_lenguaje_la_portada_es_la_mesa_de_dibujo_y_no_hay_paginas_de_tramas(c):
    del c.headers["Authorization"]
    inicio = c.get("/", headers={**HTML, **GALLETA})
    assert inicio.status_code == 303 and inicio.headers["location"] == "/dibujos"
    mesa = c.get("/dibujos", headers={**HTML, **GALLETA})
    assert mesa.status_code == 200 and "Dibujos" in mesa.text and 'href="/#tramas"' not in mesa.text
    assert c.get("/nueva", headers={**HTML, **GALLETA}).status_code == 404
    assert c.get("/t/noche", headers={**HTML, **GALLETA}).status_code == 404
    assert c.get("/dibujos", headers=HTML).status_code == 303            # y sin cookie, a entrar: como siempre


def test_sin_el_lenguaje_la_mesa_no_guarda_tramas_y_dice_por_que(sin_tramas, tmp_path):
    mesa = Mesa(tmp_path)
    with pytest.raises(Rechazo, match="solo se dibuja"):
        mesa.escribir("noche", "lienzo: 1920x1080 a 30\n", "claude", "una trama")
    assert mesa.listar() == []
    mesa.adjuntar("logo.svg", b"<svg/>", "a")                            # lo que no evalúa nada, anda


# ------------------------------------------------------------------ lo que el taller sabe de quien lo usa

def test_el_nombre_sale_del_entorno_o_de_su_archivo_y_entra_limpio(monkeypatch, tmp_path):
    monkeypatch.setattr(ajustes, "carpeta", lambda: tmp_path)
    monkeypatch.setenv("TALLER_NOMBRE", "  Ana María  ")
    assert ajustes.nombre() == "Ana María"
    monkeypatch.delenv("TALLER_NOMBRE")
    (tmp_path / "nombre").write_text("Lu\notro renglón\n", encoding="utf-8")
    assert ajustes.nombre() == "Lu"
    (tmp_path / "nombre").write_text('{0} <b>"Lu"</b>\n', encoding="utf-8")       # va adentro de plantillas y páginas
    assert ajustes.nombre() == "0 bLub"
    (tmp_path / "nombre").unlink()
    assert ajustes.nombre()                                      # sin nada dicho, el de la cuenta: nunca vacío


def test_sin_un_taller_de_casa_dicho_el_cliente_habla_con_el_de_esta_maquina(monkeypatch, tmp_path):
    monkeypatch.setattr(ajustes, "carpeta", lambda: tmp_path)
    monkeypatch.delenv("TALLER_URL", raising=False)
    assert ajustes.url_de_casa() is None and ajustes.url() == ajustes.LOCAL
    (tmp_path / "url").write_text("https://taller.example/\n", encoding="utf-8")
    assert ajustes.url_de_casa() == ajustes.url() == "https://taller.example"
    monkeypatch.setenv("TALLER_URL", "https://otro.example")     # el entorno manda sobre el archivo
    assert ajustes.url() == "https://otro.example"


def test_el_taller_de_casa_acepta_el_host_de_su_direccion_publica(monkeypatch, tmp_path):
    from taller.cli import por_donde_se_entra
    monkeypatch.setattr(ajustes, "carpeta", lambda: tmp_path)
    monkeypatch.delenv("TALLER_URL", raising=False)
    assert por_donde_se_entra(None, None, 8095) == ("http://localhost:8095", ["localhost"])
    assert por_donde_se_entra("https://taller.example/", None, 8095) == ("https://taller.example", ["taller.example"])
    assert por_donde_se_entra("https://taller.example", ["a.example", "b.example"], 8095)[1] == ["a.example", "b.example"]
    monkeypatch.setenv("TALLER_URL", "https://casa.example")
    assert por_donde_se_entra(None, None, 8095) == ("https://casa.example", ["casa.example"])


def test_la_primera_vez_el_taller_de_esta_maquina_hace_su_token(monkeypatch, tmp_path):
    from taller import cli
    monkeypatch.delenv("TALLER_TOKEN", raising=False)
    monkeypatch.setattr(cli, "ARCHIVO_DEL_TOKEN", tmp_path / "taller" / "token")
    token = cli.token_de_esta_maquina()
    archivo = tmp_path / "taller" / "token"
    assert len(token) >= 24 and archivo.read_text().strip() == token       # largo como para que la puerta lo acepte
    assert archivo.stat().st_mode & 0o777 == 0o600
    assert cli.token_de_esta_maquina() == token                            # y la segunda vez, el mismo


def test_el_enlace_de_un_taller_de_esta_maquina_se_abre_aca(monkeypatch, tmp_path, capsys):
    import argparse

    from taller import cli
    monkeypatch.setattr(ajustes, "carpeta", lambda: tmp_path)
    monkeypatch.delenv("TALLER_URL", raising=False)
    monkeypatch.setenv("TALLER_TOKEN", "un-token-de-prueba-bien-largo-0123456789")
    assert cli.enlace(argparse.Namespace(sin_qr=False)) == 0
    dicho = capsys.readouterr().out
    assert "esta máquina" in dicho and "celular" not in dicho             # a localhost no se llega desde el celular
    assert dicho.rstrip().endswith(f"{ajustes.LOCAL}/entrar#un-token-de-prueba-bien-largo-0123456789")
    monkeypatch.setenv("TALLER_URL", "https://taller.example")            # el de casa sí: ese es para el celular
    cli.enlace(argparse.Namespace(sin_qr=True))
    dicho = capsys.readouterr().out
    assert "celular" in dicho and "https://taller.example/entrar#" in dicho
