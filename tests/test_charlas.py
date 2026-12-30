"""La charla de un dibujo: los turnos, sus puertas (la página y la aguja) y la
aguja de punta a punta con un Baldr de mentira que escribe lo que escribiría Kiro."""
import threading
import time

import pytest
import uvicorn
from starlette.testclient import TestClient

from taller.aguja_charla import AGENTE, PERFIL, CharlaDeLaAguja, charla_md, leer_acciones, leer_pregunta
from taller.charlas import Charlas, Parado
from taller.cli import Cliente
from taller.puertas import Taller
from test_aguja import _puerto
from test_taller import TOKEN
from test_vidriera import GALLETA

CASA = 'caja laptop: "Laptop"\ncaja servidor: "Servidor"\nflecha laptop -> servidor: "vpn"\n'


# ------------------------------------------------------------------ los turnos

def test_un_turno_espera_se_piensa_y_termina_con_lo_que_dijo_baldr(tmp_path):
    c = Charlas(tmp_path)
    m = c.escribir("casa", "  ¿qué falta?  ", cara="plano")
    assert (m.quien, m.tipo, m.estado, m.texto, m.datos) == ("rita", "pedido", "espera", "¿qué falta?",
                                                             {"cara": "plano"})
    assert c.tomar("aguja-1", ["claude"]) is None                       # la charla la piensa Kiro
    t = c.tomar("aguja-1", ["kiro-cli"])
    assert (t.id, t.estado, t.aguja) == (m.id, "pensando", "aguja-1")
    c.paso(t.id, "pensando")
    r = c.contestar(t.id, "respuesta", "Falta el router.", {"dibujo": {"cara": "plano", "puntada": 2}})
    assert (r.quien, r.turno, r.dibujo) == ("baldr", t.id, "casa")
    assert c.terminar(t.id, "listo").estado == "listo"
    assert [x.tipo for x in c.mensajes("casa")] == ["pedido", "respuesta"]
    with pytest.raises(Parado):                                          # terminado: no se le agrega nada
        c.contestar(t.id, "respuesta", "otra cosa")


def test_por_dibujo_se_piensa_de_a_uno_y_en_orden(tmp_path):
    c = Charlas(tmp_path)
    a1, a2 = c.escribir("casa", "uno"), c.escribir("casa", "dos")
    b = c.escribir("faro", "otro dibujo")
    assert c.tomar("x", ["kiro-cli"]).id == a1.id
    assert c.tomar("y", ["kiro-cli"]).id == b.id                         # casa está pensando: sigue faro
    assert c.tomar("y", ["kiro-cli"]) is None
    c.terminar(a1.id, "listo")
    assert c.tomar("y", ["kiro-cli"]).id == a2.id


def test_parar_corta_el_turno_y_lo_que_llegue_despues_se_descarta(tmp_path):
    c = Charlas(tmp_path)
    m = c.escribir("casa", "dibujá algo")
    c.tomar("x", ["kiro-cli"])
    assert c.parar(m.id).estado == "parado"
    for hacer in (lambda: c.paso(m.id, "sigo"), lambda: c.contestar(m.id, "respuesta", "tarde"),
                  lambda: c.terminar(m.id, "listo")):
        with pytest.raises(Parado):
            hacer()
    assert [x.tipo for x in c.mensajes("casa")] == ["pedido"]


def test_lo_que_una_aguja_dejo_pensando_falla_cuando_vuelve_y_no_se_reintenta_solo(tmp_path):
    c = Charlas(tmp_path)
    m = c.escribir("casa", "uno")
    c.tomar("aguja-1", ["kiro-cli"])
    assert c.tomar("aguja-1", ["kiro-cli"]) is None                     # volvió: lo de antes falla, no se repite
    viejo = c.mensaje(m.id)
    assert viejo.estado == "falló" and "mandalo de nuevo" in viejo.error


def test_contestar_una_pregunta_la_cierra_y_el_pedido_dice_a_cual_contesta(tmp_path):
    c = Charlas(tmp_path)
    m = c.escribir("casa", "haceme las historias")
    c.tomar("x", ["kiro-cli"])
    p = c.contestar(m.id, "pregunta", "¿En qué proyecto?", {"opciones": ["WEB", "API"]})
    assert p.estado == "abierta"
    c.terminar(m.id, "listo")
    r = c.escribir("casa", "API", responde=p.id)
    assert r.datos["responde"] == p.id
    assert c.mensaje(p.id).estado == "contestada" and c.mensaje(p.id).datos["respuesta"] == "API"
    with pytest.raises(ValueError):
        c.escribir("faro", "API", responde=p.id)                         # la pregunta es de otro dibujo


@pytest.mark.parametrize("nombre, texto", [("casa", "   "), ("../casa", "hola"), ("casa", "x" * 9000)])
def test_un_mensaje_vacio_largo_o_de_un_nombre_raro_no_entra(tmp_path, nombre, texto):
    with pytest.raises(ValueError):
        Charlas(tmp_path).escribir(nombre, texto)


# ------------------------------------------------------------------ las puertas

@pytest.fixture
def taller(tmp_path):
    return Taller(tmp_path / "taller", TOKEN, "https://taller.example", ["taller.example"])


@pytest.fixture
def c(taller):
    with TestClient(taller.app(), base_url="http://127.0.0.1:8095") as cliente:
        yield cliente


def test_la_pagina_escribe_y_lee_la_charla_y_otro_origen_no_entra(taller, c):
    r = c.post("/charla/de/casa", json={"texto": "hola", "cara": "croquis"}, headers=GALLETA)
    assert r.status_code == 200 and r.json()["estado"] == "espera"
    r = c.post("/charla/de/casa", json={"texto": "hola"}, headers={**GALLETA, "Origin": "https://otro.sitio"})
    assert r.status_code == 403
    assert c.post("/charla/de/casa", json={"texto": " "}, headers=GALLETA).status_code == 400
    d = c.get("/charla/de/casa", headers=GALLETA).json()
    assert [m["texto"] for m in d["mensajes"]] == ["hola"]
    assert d["laptop"] == {"atenta": False, "puede": []} and d["agente"] == AGENTE
    assert c.get("/charla/de/casa").status_code == 401                  # sin galleta ni token, nada


def test_la_aguja_toma_el_turno_con_todo_lo_que_hace_falta_y_dibuja(taller, c):
    taller.dibujos.dibujar("casa", "plano", CASA, "rita", "la casa")
    m = c.post("/charla/de/casa", json={"texto": "agregá el router", "cara": "pizarra"}, headers=GALLETA).json()
    aguja = {"Authorization": f"Bearer {TOKEN}"}
    e = c.get(f"/charla/siguiente?aguja=a1&puede={AGENTE}&espera=0", headers=aguja).json()
    assert e["tipo"] == "charla" and e["turno"]["id"] == m["id"]
    assert e["destino"] == "plano"                                        # la pizarra sale del plano
    assert "caja laptop" in e["trazo"] and "El trazo" in e["guia"]
    assert c.get("/charla/de/casa", headers=GALLETA).json()["laptop"] == {"atenta": True, "puede": [AGENTE]}

    mal = c.post(f"/charla/turnos/{m['id']}/dibujo", json={"cara": "plano", "trazo": "cajita x"}, headers=aguja).json()
    assert mal["ok"] is False and mal["errores"]
    bien = c.post(f"/charla/turnos/{m['id']}/dibujo", headers=aguja,
                  json={"cara": "plano", "trazo": 'caja router: "Router"\nflecha router -> servidor', "nota": "el router"})
    assert bien.json()["ok"] is True
    ultima = taller.dibujos.ultima("casa", "plano")
    assert ultima.autor == "kiro (charla)" and ultima.nota == "el router"

    assert c.post(f"/charla/turnos/{m['id']}/mensaje", headers=aguja,
                  json={"tipo": "respuesta", "texto": "Listo, agregué el router."}).status_code == 200
    assert c.post(f"/charla/turnos/{m['id']}/fin", json={"estado": "listo"}, headers=aguja).status_code == 200
    assert c.post(f"/charla/turnos/{m['id']}/mensaje", headers=aguja,
                  json={"tipo": "respuesta", "texto": "tarde"}).status_code == 409


def test_parar_desde_la_pagina_le_da_409_a_la_aguja(taller, c):
    m = c.post("/charla/de/casa", json={"texto": "pensá mucho"}, headers=GALLETA).json()
    aguja = {"Authorization": f"Bearer {TOKEN}"}
    c.get(f"/charla/siguiente?aguja=a1&puede={AGENTE}&espera=0", headers=aguja)
    assert c.post(f"/charla/turnos/{m['id']}/parar", headers=GALLETA).json()["estado"] == "parado"
    r = c.post(f"/charla/turnos/{m['id']}/paso", json={"paso": "sigo"}, headers=aguja)
    assert r.status_code == 409 and r.json()["parado"] is True
    assert c.post(f"/charla/turnos/{m['id']}/dibujo", json={"cara": "plano", "trazo": CASA},
                  headers=aguja).status_code == 409
    assert not taller.dibujos.existe("casa")


def test_los_cambios_de_la_charla_llegan_a_los_eventos(taller):
    desde = time.time() - 1
    m = taller.charlas.escribir("casa", "hola")
    assert [(x.id, x.dibujo) for x in taller.charlas.cambiados_desde(desde)] == [(m.id, "casa")]


# ------------------------------------------------------------------ la aguja, de punta a punta

class KiroDeMentira:
    """Cada vuelta escribe los archivos del guion (None no toca nada) y anota lo que vio."""

    def __init__(self, guion: list, parar_en: int | None = None):
        self.guion, self.vueltas, self.parar_en = list(guion), [], parar_en

    def agentes(self):
        return [AGENTE]

    def confia(self, espacio):
        return True

    def delegar(self, espacio, tarea, criterios, archivos, contexto, agente, herramientas="", espera_s=0,
                perfil="", parar=None):
        leer = {p.name: p.read_text() for p in espacio.iterdir() if p.is_file()}
        self.vueltas.append({"tarea": tarea, "agente": agente, "perfil": perfil, "archivos": archivos, "leyo": leer})
        if self.parar_en == len(self.vueltas):
            assert parar is not None and parar() is True
            from taller.aguja import Parado as ParadoDeLaAguja
            raise ParadoDeLaAguja("Rita lo paró")
        for nombre, contenido in (self.guion.pop(0) or {}).items():
            (espacio / nombre).write_text(contenido)
        return {"ok": True, "structured": True, "final_report": {"status": "implemented", "summary": "hecho"}}


@pytest.fixture
def en_vivo(taller):
    puerto = _puerto()
    servidor = uvicorn.Server(uvicorn.Config(taller.app(), host="127.0.0.1", port=puerto, log_level="warning"))
    hilo = threading.Thread(target=servidor.run, daemon=True)
    hilo.start()
    while not servidor.started:
        time.sleep(0.02)
    yield taller, Cliente(f"http://127.0.0.1:{puerto}", TOKEN)
    servidor.should_exit = True
    hilo.join(5)


def charlar(en_vivo, tmp_path, guion, texto="explicame la casa", cara="plano", **kw):
    taller, cliente = en_vivo
    kiro = KiroDeMentira(guion, **kw)
    aguja = CharlaDeLaAguja(cliente, kiro, "prueba", tmp_path / "charla", log=lambda t: None)
    assert aguja.lista() is None
    m = taller.charlas.escribir("casa", texto, cara=cara)
    encargo = aguja.siguiente(espera=0)
    assert encargo and encargo["turno"]["id"] == m.id
    return aguja.atender(encargo), kiro, taller.charlas.mensajes("casa"), m


def test_kiro_contesta_y_dibuja_en_el_plano_abierto(en_vivo, tmp_path):
    taller, _ = en_vivo
    taller.dibujos.dibujar("casa", "plano", CASA, "rita", "la casa")
    fin, kiro, mensajes, m = charlar(en_vivo, tmp_path, [{
        "RESPUESTA.md": "La laptop entra por **la VPN**; te agregué el router.",
        "CAMBIOS.trazo": 'caja router: "Router"\nflecha laptop -> router'}])
    assert fin == "listo"
    v = kiro.vueltas[0]
    assert (v["agente"], v["perfil"]) == (AGENTE, PERFIL)
    assert "explicame la casa" in v["leyo"]["PEDIDO.md"] and "el plano" in v["leyo"]["PEDIDO.md"]
    assert "caja laptop" in v["leyo"]["DIBUJO.trazo"] and "El trazo" in v["leyo"]["GUIA-DE-DIBUJO.md"]
    assert "en el plano que tiene abierto" in v["tarea"]
    respuesta = mensajes[-1]
    assert respuesta.tipo == "respuesta" and "VPN" in respuesta.texto
    assert respuesta.datos["dibujo"]["cara"] == "plano"
    assert taller.dibujos.ultima("casa", "plano").autor == "kiro (charla)"
    assert "router" in taller.dibujos.describir("casa", "plano")
    assert taller.charlas.mensaje(m.id).estado == "listo"


def test_un_trazo_que_no_entra_se_corrige_una_vez(en_vivo, tmp_path):
    taller, _ = en_vivo
    fin, kiro, mensajes, _ = charlar(en_vivo, tmp_path, [
        {"RESPUESTA.md": "Ahí va.", "CAMBIOS.trazo": "cajita mal"},
        {"CAMBIOS.trazo": 'caja nas: "NAS"'}], cara="croquis")
    assert fin == "listo" and len(kiro.vueltas) == 2
    assert "ERRORES-DEL-TRAZO.md" in kiro.vueltas[1]["leyo"]
    assert mensajes[-1].datos["dibujo"]["cara"] == "croquis"
    assert "nas" in taller.dibujos.describir("casa", "croquis")


def test_si_el_trazo_sigue_sin_entrar_contesta_igual_y_dice_que_no_dibujo(en_vivo, tmp_path):
    taller, _ = en_vivo
    fin, _, mensajes, _ = charlar(en_vivo, tmp_path, [
        {"RESPUESTA.md": "Ahí va.", "CAMBIOS.trazo": "cajita mal"}, {"CAMBIOS.trazo": "sigue mal"}])
    assert fin == "listo"
    assert mensajes[-1].texto == "Ahí va." and mensajes[-1].datos["no_dibujo"]["errores"]
    assert not taller.dibujos.existe("casa")


def test_pregunta_y_acciones_llegan_como_mensajes_propios(en_vivo, tmp_path):
    fin, _, mensajes, _ = charlar(en_vivo, tmp_path, [{
        "RESPUESTA.md": "Antes necesito saber el proyecto.",
        "PREGUNTA.json": '{"pregunta": "¿En qué proyecto?", "opciones": ["WEB", "API", "", "APP", "MAS"]}',
        "ACCIONES.json": '[{"sistema": "Jira", "accion": "crear", "que": "Crear la historia Alta", '
                         '"datos": {"proyecto": "WEB"}, "se_deshace": false}, {"sin": "que"}]'}],
        texto="haceme las historias")
    assert fin == "listo"
    tipos = [m.tipo for m in mensajes]
    assert tipos == ["pedido", "respuesta", "pregunta", "acciones"]
    assert mensajes[2].datos["opciones"] == ["WEB", "API", "APP", "MAS"] and mensajes[2].estado == "abierta"
    # el taller la revisa: sin tipo ni título no se puede hacer, y queda a la vista sin casilla
    [a] = mensajes[3].datos["acciones"]
    assert (a["sistema"], a["accion"], a["que"]) == ("jira", "crear", "Crear la historia Alta")
    assert a["estado"] == "imposible" and "tipo de tarjeta" in a["problema"] and mensajes[3].estado == "propuesta"


def test_parar_mientras_piensa_corta_a_kiro_y_no_sube_nada(en_vivo, tmp_path):
    taller, cliente = en_vivo
    kiro = KiroDeMentira([], parar_en=1)
    aguja = CharlaDeLaAguja(cliente, kiro, "prueba", tmp_path / "charla", log=lambda t: None)
    m = taller.charlas.escribir("casa", "pensá mucho")
    encargo = aguja.siguiente(espera=0)
    taller.charlas.parar(m.id)
    assert aguja.atender(encargo) == "parado"
    assert [x.tipo for x in taller.charlas.mensajes("casa")] == ["pedido"]
    assert taller.charlas.mensaje(m.id).estado == "parado"


def test_si_kiro_no_deja_nada_el_turno_falla_con_el_porque(en_vivo, tmp_path):
    taller, _ = en_vivo
    fin, _, _, m = charlar(en_vivo, tmp_path, [None])
    assert fin == "falló"
    assert "no dejó ninguna respuesta" in taller.charlas.mensaje(m.id).error


def test_la_charla_para_kiro_trae_lo_hablado_y_las_respuestas_a_sus_preguntas():
    historia = [{"id": 1, "quien": "rita", "tipo": "pedido", "texto": "historias", "estado": "listo", "datos": {}},
                {"id": 2, "quien": "baldr", "tipo": "pregunta", "texto": "¿Proyecto?", "estado": "contestada",
                 "datos": {"opciones": ["WEB", "API"], "respuesta": "API"}},
                {"id": 3, "quien": "baldr", "tipo": "respuesta", "texto": "Dibujé el flujo", "estado": None,
                 "datos": {"dibujo": {"cara": "plano", "puntada": 3}}},
                {"id": 4, "quien": "rita", "tipo": "pedido", "texto": "otra", "estado": "parado", "datos": {}}]
    md = charla_md("casa", historia)
    assert "**Baldr preguntó:** ¿Proyecto? (opciones: WEB / API) → Rita contestó: API" in md
    assert "(y lo dibujó en el plano)" in md and "lo paró" in md
    md = charla_md("casa", [{"id": 5, "quien": "baldr", "tipo": "acciones", "texto": "afuera", "estado": None,
                             "datos": {"acciones": [{"sistema": "confluence", "que": "Dar edición a Juan"}]}}])
    assert "[confluence] Dar edición a Juan" in md


def test_pregunta_y_acciones_mal_escritas_no_rompen_nada(tmp_path):
    (tmp_path / "P.json").write_text("{no es json")
    (tmp_path / "A.json").write_text('{"acciones": [{"que": "x", "datos": "no es dict"}]}')
    assert leer_pregunta(tmp_path / "P.json") is None and leer_pregunta(tmp_path / "nada.json") is None
    assert leer_acciones(tmp_path / "A.json")[0]["datos"] == {}


@pytest.mark.parametrize("cara", ["croquis", "plano", "pizarra"])
def test_las_tres_caras_tienen_la_charla_y_los_scripts_con_su_huella(taller, c, cara):
    taller.dibujos.dibujar("casa", "plano", CASA, "rita", "la casa")
    html = c.get(f"/d/casa?cara={cara}", headers={**GALLETA, "Accept": "text/html"}).text
    assert 'id="charla"' in html and 'id="charla-boton"' in html and 'data-cara="' + cara + '"' in html
    assert "/editores/charla.js?v=" in html
    if cara != "pizarra":
        assert ("/editores/plano.js?v=" if cara == "plano" else "/editores/croquis/editor.js?v=") in html
    if cara == "plano":                 # draw.io con la interfaz simple, y la piel que la viste
        assert "&amp;ui=simple" in html and "/editores/piel.js?v=" in html and 'data-piel="/editores/piel.css?v=' in html


def test_la_aguja_atiende_la_charla_de_casa_y_la_del_bolsillo_cada_una_en_su_carpeta(tmp_path):
    from taller.aguja import Aguja
    casa = Cliente("https://taller.example", TOKEN)
    aguja = Aguja(casa, KiroDeMentira([]), tmp_path / "e", nombre="a", espacio_charla=tmp_path / "c",
                  bolsillo="http://localhost:8095", espacio_bolsillo=tmp_path / "b")
    charlas = aguja.charlas()
    assert [(c.cliente.url, c.espacio.name, c.donde) for c in charlas] == [
        ("https://taller.example", "c", ""), ("http://localhost:8095", "b", "bolsillo")]
    assert charlas[1].cliente.token == TOKEN
    assert len(Aguja(casa, KiroDeMentira([]), tmp_path / "e", bolsillo=None).charlas()) == 1
    assert Aguja(casa, KiroDeMentira([]), tmp_path / "e", charla=False).charlas() == []
    # el bolsillo mismo no se atiende dos veces
    assert len(Aguja(Cliente("http://localhost:8095", TOKEN), KiroDeMentira([]), tmp_path / "e",
                     bolsillo="http://localhost:8095").charlas()) == 1
