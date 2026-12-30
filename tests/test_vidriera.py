"""La página: se entra una vez, se mira, se anota y se pide; nada sin la cookie o el token."""
import json

import pytest
from starlette.testclient import TestClient

from taller import lenguaje
from taller.mesa import Mesa, Rechazo
from taller.puertas import COOKIE, Taller, valor_de_cookie
from test_taller import TOKEN, llamar, sembrar, texto

GALLETA = {"Cookie": f"{COOKIE}={valor_de_cookie(TOKEN)}"}
HTML = {"Accept": "text/html"}


@pytest.fixture
def taller(tmp_path):
    t = Taller(tmp_path, TOKEN, "https://taller.example", ["taller.example"])
    sembrar(t.mesa)
    return t


@pytest.fixture
def web(taller):
    with TestClient(taller.app(), base_url="http://127.0.0.1:8095", follow_redirects=False) as c:
        yield c


# ------------------------------------------------------------------ el cuaderno

@pytest.mark.con_tramas
def test_una_nota_queda_abierta_hasta_que_alguien_la_resuelve(tmp_path):
    mesa = Mesa(tmp_path)
    sembrar(mesa)
    n = mesa.anotar("noche", "  más   lento,\n por favor ", "rita (web)")
    assert n.texto == "más lento, por favor" and n.resuelta is None
    assert mesa.abiertas_por_trama() == {"noche": 1}
    r = mesa.resolver(n.id, "claude", "deriva a media vuelta por período")
    assert r.resuelta and r.resuelta_por == "claude"
    assert mesa.notas("noche", abiertas=True) == [] and mesa.abiertas_por_trama() == {}
    with pytest.raises(Rechazo, match="ya la resolvió"):
        mesa.resolver(n.id, "kiro", "otra vez")


@pytest.mark.parametrize("trama, nota", [("no-existe", "algo"), ("noche", "   ")])
def test_no_se_anota_en_una_trama_que_no_existe_ni_una_nota_vacia(tmp_path, trama, nota):
    mesa = Mesa(tmp_path)
    sembrar(mesa)
    with pytest.raises(Rechazo):
        mesa.anotar(trama, nota, "a")


@pytest.mark.con_tramas
def test_los_agentes_ven_las_notas_en_leer_y_listar_y_las_resuelven(taller):
    with TestClient(taller.app(), base_url="http://127.0.0.1:8095") as c:
        c.headers["Authorization"] = f"Bearer {TOKEN}"
        assert texto(llamar(c, "anotar", nombre="noche", texto="el mensaje más grande", autor="kiro")).startswith("anotada")
        assert "1 nota(s) abierta(s)" in texto(llamar(c, "listar"))  # el texto para agentes
        leido = texto(llamar(c, "leer", nombre="noche"))
        assert "notas abiertas en el cuaderno" in leido and "el mensaje más grande" in leido
        id = taller.mesa.notas("noche")[0].id
        assert texto(llamar(c, "resolver", nota=id, autor="claude", como="48 px")).startswith("resuelta")
        assert "(ninguna)" in texto(llamar(c, "leer", nombre="noche"))


# ------------------------------------------------------------------ entrar

def test_un_navegador_sin_cookie_va_a_entrar_y_una_api_sin_token_recibe_401(web):
    r = web.get("/", headers=HTML)
    assert r.status_code == 303 and r.headers["location"] == "/entrar"
    assert web.get("/entrar").status_code == 200
    assert web.get("/cola/siguiente?espera=0").status_code == 401


def test_con_el_token_se_entra_y_queda_una_cookie_que_no_es_el_token(web):
    malo = web.post("/entrar", data={"token": "otro"})
    assert malo.status_code == 303 and malo.headers["location"].startswith("/entrar?hecho=")
    bueno = web.post("/entrar", data={"token": TOKEN})
    assert bueno.status_code == 303 and bueno.headers["location"] == "/"
    galleta = bueno.headers["set-cookie"]
    assert galleta.startswith(f"{COOKIE}={valor_de_cookie(TOKEN)};") and TOKEN not in galleta
    for atributo in ("HttpOnly", "Secure", "SameSite=strict", "Path=/"):
        assert atributo.lower() in galleta.lower()
    # con la cookie se entra: a la vidriera, o a la mesa de dibujo si este taller no tiene tramas
    assert web.get("/", headers={**HTML, **GALLETA}).status_code == (200 if lenguaje.HAY else 303)
    assert web.get("/dibujos", headers={**HTML, **GALLETA}).status_code == 200


# ------------------------------------------------------------------ mirar y pedir

@pytest.mark.con_tramas
def test_la_vidriera_y_el_hilo_muestran_lo_que_hay(web):
    inicio = web.get("/", headers=GALLETA).text
    assert "En el telar" in inicio and "El telar está quieto." in inicio and 'href="/t/noche"' in inicio
    hilo = web.get("/t/noche", headers=GALLETA).text
    assert "Cuaderno" in hilo and "#1" in hilo and "el ejemplo" in hilo and "noche de invierno" in hilo
    assert "Todavía no hay ninguna vista tejida." in hilo


@pytest.mark.con_tramas
def test_desde_la_pagina_se_anota_y_se_pide_una_vista(web, taller):
    r = web.post("/t/noche/notas", data={"texto": "el rojo no se ve"}, headers=GALLETA)
    assert r.status_code == 303 and "anotado" in r.headers["location"].replace("%20", " ")
    (n,) = taller.mesa.notas("noche")
    assert n.autor == "rita (web)" and n.texto == "el rojo no se ve"
    r = web.post("/t/noche/tejer", headers=GALLETA)
    assert r.status_code == 303
    (t,) = taller.cola.activos()
    assert (t.trama, t.modo, t.autor) == ("noche", "vista", "rita (web)")
    assert "En el telar" in web.get("/", headers=GALLETA).text and "pedida por rita (web)" in web.get("/", headers=GALLETA).text


@pytest.mark.con_tramas
def test_un_post_desde_otro_sitio_no_pasa_aunque_lleve_la_cookie(web, taller):
    r = web.post("/t/noche/notas", data={"texto": "x"}, headers={**GALLETA, "Origin": "https://malo.example"})
    assert r.status_code == 403 and taller.mesa.notas("noche") == []


@pytest.mark.con_tramas
def test_mandar_al_telon_un_tejido_listo_lo_publica_para_la_vidriera(web, taller):
    t = taller.cola.encolar("noche", "vista", taller.mesa.instantanea("noche"), "claude")
    assert web.post(f"/trabajos/{t.id}/al-telon", headers=GALLETA).status_code == 303
    assert taller.pedidos == []                                   # no estaba listo: nada que mostrar
    taller.cola.tomar("gpu")
    carpeta = taller.cola.carpeta(t.id)
    carpeta.mkdir(parents=True)
    for archivo in ("tejido.mp4", "tejido.png", "hoja.png"):
        (carpeta / archivo).write_bytes(b"x")
    taller.cola.terminar(t.id, revision={"contraste": [], "costura": {"razon": 1.0, "ok": True}})
    r = web.post(f"/trabajos/{t.id}/al-telon", headers=GALLETA)
    assert r.status_code == 303 and r.headers["location"].startswith("/t/noche")
    ((_, datos),) = taller.pedidos
    assert datos["id"] == t.id and datos["modo"] == "vista"
    hilo = web.get("/t/noche", headers=GALLETA).text
    assert f'/trabajos/{t.id}/tejido.mp4' in hilo and "Mandar a mi telón" in hilo and "el loop cierra" in hilo
    assert json.dumps(datos)                                      # lo que viaja por /eventos


# ------------------------------------------------------------------ el trasluz

AL_TRASLUZ = {"dicho": "vida de la escena: cambia el 1.5 % de la imagen → se nota\n"
                       "pulso: cada 2 s las zonas quietas saltan 0.90 niveles → SE NOTA (falla del telar, no de la trama)",
              "fallas": {"trama": [], "telar": ["pulso"]}}


def test_el_trasluz_se_dice_con_la_revision_y_sus_fallas_van_por_quien_las_arregla():
    from taller.aguja import revision_mala
    from taller.puertas import describir_revision, fallas_del_trasluz
    rev = {"contraste": [], "costura": {"razon": 1.0, "ok": True}, "trasluz": AL_TRASLUZ}
    dicho = describir_revision(rev)
    assert "al trasluz" in dicho and "SE NOTA (falla del telar, no de la trama)" in dicho
    assert fallas_del_trasluz(rev) == ["pulso"]
    assert fallas_del_trasluz(rev, "telar") == ["pulso"] and fallas_del_trasluz(rev, "trama") == []
    assert not revision_mala(rev)                                 # una falla del telar no se arregla en la trama
    foto = {**rev, "trasluz": {"dicho": "… → CASI UNA FOTO", "fallas": {"trama": ["vida"], "telar": []}}}
    assert revision_mala(foto) and fallas_del_trasluz(foto, "trama") == ["vida"]
    # una entrega de un telar de antes, sin trasluz, o uno que no se pudo medir: nada que marcar
    viejo = {"contraste": [], "costura": {"razon": 1.0, "ok": True}}
    assert fallas_del_trasluz(viejo) == [] and fallas_del_trasluz(None) == [] and "al trasluz" not in describir_revision(viejo)
    sin_medir = {**viejo, "trasluz": {"error": "no hay ffprobe", "dicho": "el trasluz no se pudo medir: no hay ffprobe",
                                      "fallas": {"trama": [], "telar": []}}}
    assert not revision_mala(sin_medir) and "no se pudo medir" in describir_revision(sin_medir)


def test_los_sellos_de_la_pagina_dicen_lo_que_vio_el_trasluz():
    from taller.vidriera import sellos
    base = {"contraste": [], "costura": {"razon": 1.0, "ok": True}}
    assert "pasa el trasluz" not in sellos(base)                  # sin trasluz no hay sello
    pasa = sellos({**base, "trasluz": {"dicho": "…", "fallas": {"trama": [], "telar": []}}})
    assert '<span class="sello ok">pasa el trasluz</span>' in pasa
    late = sellos({**base, "trasluz": AL_TRASLUZ})
    assert "late cada tanto" in late and "falla del telar" in late and "pasa el trasluz" not in late
    foto = sellos({**base, "trasluz": {"dicho": "…", "fallas": {"trama": ["vida"], "telar": []}}})
    assert "casi una foto" in foto and "lo arregla la trama" in foto
    sin_medir = sellos({**base, "trasluz": {"error": "x", "dicho": "…", "fallas": {"trama": [], "telar": []}}})
    assert "trasluz" not in sin_medir


def tejido_listo(taller, modo: str, trasluz: dict | None):
    t = taller.cola.encolar("noche", modo, taller.mesa.instantanea("noche"), "claude")
    taller.cola.tomar("gpu")
    carpeta = taller.cola.carpeta(t.id)
    carpeta.mkdir(parents=True, exist_ok=True)
    for archivo in ("tejido.mp4", "tejido.png", "hoja.png"):
        (carpeta / archivo).write_bytes(b"x")
    revision = {"contraste": [], "costura": {"razon": 1.0, "ok": True}}
    taller.cola.terminar(t.id, revision={**revision, "trasluz": trasluz} if trasluz else revision)
    return t


@pytest.mark.con_tramas
def test_la_pagina_de_una_trama_muestra_el_trasluz_de_su_ultima_vista(web, taller):
    tejido_listo(taller, "vista", AL_TRASLUZ)
    hilo = web.get("/t/noche", headers=GALLETA).text
    assert "late cada tanto" in hilo and "al trasluz" in hilo and "falla del telar, no de la trama" in hilo


# ------------------------------------------------------------------ la escucha

class ClienteDeMentira:
    """Un taller que manda los eventos que se le dan y después corta."""
    url = "http://taller.de.mentira"

    def __init__(self, eventos: list[tuple[str, dict]]):
        self.eventos = eventos

    def pedir(self, metodo, ruta, espera=60):
        import contextlib
        lineas = [f"{clave}: {valor}\n".encode() for evento, datos in self.eventos
                  for clave, valor in (("event", evento), ("data", json.dumps(datos)))]
        def flujo():
            yield from lineas
            raise KeyboardInterrupt
        return contextlib.nullcontext(flujo())


def escuchar_con(monkeypatch, eventos, masters=True):
    import argparse

    from taller import cli
    hecho = []
    monkeypatch.setattr(cli, "Cliente", lambda: ClienteDeMentira(eventos))
    monkeypatch.setattr(cli, "instalar_trabajo", lambda c, t: hecho.append(("instala", t["id"])))
    monkeypatch.setattr(cli, "traer_vista", lambda c, t: hecho.append(("trae", t["id"])) or t["id"])
    monkeypatch.setattr(cli, "cargar_en_telon", lambda ruta: hecho.append(("carga", ruta)))
    assert cli.escuchar(argparse.Namespace(masters=masters)) == 0
    return hecho


def test_la_escucha_no_instala_sola_un_master_que_no_pasa_el_trasluz(monkeypatch, capsys):
    base = {"trama": "noche", "estado": "listo", "autor": "claude"}
    hecho = escuchar_con(monkeypatch, [
        ("tejido", {**base, "id": "m1", "modo": "master", "no_pasa": ["pulso"]}),
        ("tejido", {**base, "id": "m2", "modo": "master", "no_pasa": []}),
        ("tejido", {**base, "id": "m3", "modo": "master"}),                       # de un taller de antes
        ("tejido", {**base, "id": "v1", "modo": "vista", "no_pasa": ["vida"]}),   # una vista es para mirarla
        ("mostrar", {**base, "id": "m1", "modo": "master"}),                      # «Mandar a mi telón»: a mano, sí
    ])
    assert hecho == [("instala", "m2"), ("instala", "m3"), ("trae", "v1"), ("carga", "v1"),
                     ("instala", "m1"), ("carga", None)]
    dicho = capsys.readouterr().out
    assert "el master de noche no pasa el trasluz (pulso): no lo instalo" in dicho


@pytest.mark.con_tramas
def test_los_eventos_dicen_que_medidas_del_trasluz_no_pasan(taller):
    import time

    from taller.puertas import fallas_del_trasluz
    desde = time.time() - 1
    tejido_listo(taller, "master", AL_TRASLUZ)
    tejido_listo(taller, "master", None)
    assert [fallas_del_trasluz(t.revision) for t in taller.cola.terminados_desde(desde)] == [["pulso"], []]
