"""La aguja: toma del cuaderno, un agente escribe por Baldr, el taller valida, el
telar teje, la revisión mira; termina lista con las notas resueltas, o trabada
sin reintentar lo mismo para siempre.

Sin Baldr ni GPU: el taller de verdad corre en un hilo, un obrero de mentira
"teje" (escribe los tres archivos y una revisión que depende de una marca en la
trama) y un Baldr de mentira escribe lo que le dicta cada test."""
import json
import socket
import sqlite3
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from starlette.testclient import TestClient

from taller.aguja import Aguja, falla_de_baldr, resumen
from taller.cola import CUADROS
from taller.cli import Cliente
from taller.mesa import Mesa
from taller.puertas import Taller
from test_taller import NOCHE, TOKEN, sembrar
from test_vidriera import GALLETA, HTML

BIEN = {"contraste": [{"capa": "mensaje", "minimo": 17.3, "umbral": 4.5, "ok": True, "en": 0.5}],
        "costura": {"razon": 1.0, "ok": True}}
MAL = {"contraste": [{"capa": "mensaje", "minimo": 1.6, "umbral": 4.5, "ok": False, "en": 0.25}],
       "costura": {"razon": 1.0, "ok": True}}


# ------------------------------------------------------------------ el cuaderno y las manos

@pytest.mark.con_tramas
def test_una_trama_nueva_se_pide_en_el_cuaderno_con_quien_la_escribe(tmp_path):
    mesa = Mesa(tmp_path)
    sembrar(mesa)
    n = mesa.anotar("lluvia", "lluvia sobre una ventana", "rita (web)", para="codex", nueva=True)
    assert (n.trama, n.para) == ("lluvia", "codex")
    assert mesa.pedidas() == ["lluvia"] and not mesa.existe("lluvia")
    assert mesa.nombre_libre("Lluvia sobre una ventana, de noche") == "lluvia-sobre-una-ventana"
    assert mesa.nombre_libre("noche") == "noche-2"            # noche ya existe
    assert mesa.adjuntos() == ["C059-Roman.otf", "faro.svg"]


def test_una_mesa_de_antes_de_la_aguja_gana_la_columna_para(tmp_path):
    db = sqlite3.connect(tmp_path / "taller.db")
    db.executescript("create table notas (id integer primary key, trama text not null, texto text not null, "
                     "autor text not null, fecha real not null, resuelta real, resuelta_por text, como text);"
                     "insert into notas (trama, texto, autor, fecha) values ('noche', 'vieja', 'a', 1);")
    db.commit()
    mesa = Mesa(tmp_path)
    assert mesa.notas("noche")[0].para is None


@pytest.fixture
def taller(tmp_path):
    t = Taller(tmp_path / "taller", TOKEN, "https://taller.example", ["taller.example"])
    sembrar(t.mesa)
    return t


@pytest.mark.con_tramas
def test_la_aguja_toma_lo_mas_viejo_y_escribe_quien_pidio_la_ultima_nota(taller):
    mesa = taller.mesa
    mesa.anotar("noche", "más lento", "rita (web)", para="kiro-cli")
    mesa.anotar("lluvia", "lluvia", "rita (web)", nueva=True)
    mesa.anotar("noche", "el texto más grande", "rita (web)", para="codex")
    m = taller.tomar_mano("aguja-1", ["claude", "codex"])
    assert (m.trama, m.quien, len(m.notas)) == ("noche", "codex", 2)
    m2 = taller.tomar_mano("aguja-2", ["claude"])               # noche está ocupada: sigue lluvia
    assert (m2.trama, m2.quien) == ("lluvia", "claude")
    assert taller.tomar_mano("aguja-3", ["claude"]) is None
    assert taller.tomar_mano("aguja-3", []) is None


@pytest.mark.con_tramas
def test_una_trabada_no_se_retoma_hasta_que_se_anota_algo_nuevo(taller):
    taller.mesa.anotar("noche", "más lento", "rita (web)")
    m = taller.tomar_mano("a", ["claude"])
    taller.manos.terminar(m.id, "trabada", error="no pasó la revisión")
    assert taller.tomar_mano("a", ["claude"]) is None
    time.sleep(0.01)
    taller.mesa.anotar("noche", "y que se lea el texto", "rita (web)")
    m2 = taller.tomar_mano("a", ["claude"])
    assert m2.trama == "noche" and len(m2.notas) == 2


@pytest.mark.con_tramas
def test_lo_que_una_aguja_dejo_a_medias_se_suelta_cuando_vuelve(taller):
    taller.mesa.anotar("noche", "más lento", "rita (web)")
    m = taller.tomar_mano("a", ["claude"])
    assert taller.tomar_mano("b", ["claude"]) is None           # la tiene a
    m2 = taller.tomar_mano("a", ["claude"])                     # a volvió a pedir: lo suyo era de antes
    assert m2.trama == "noche" and m2.id != m.id
    assert taller.manos.mano(m.id).estado == "soltada"


@pytest.mark.con_tramas
def test_la_puerta_de_la_aguja_da_el_encargo_entero_y_registra_los_pasos(taller):
    taller.mesa.anotar("lluvia", "lluvia sobre una ventana", "rita (web)", nueva=True)
    with TestClient(taller.app(), base_url="http://127.0.0.1:8095") as c:
        c.headers["Authorization"] = f"Bearer {TOKEN}"
        e = c.get("/aguja/siguiente?aguja=a&puede=claude,otra&espera=0").json()
        assert (e["trama"], e["existe"], e["texto"]) == ("lluvia", False, "")
        assert e["notas"][0]["texto"] == "lluvia sobre una ventana"
        assert set(e["otras"]) == {"noche", "invierno"} and e["adjuntos"] == ["C059-Roman.otf", "faro.svg"]
        assert taller.agujas["a"]["puede"] == ["claude"]           # lo que no es un agente conocido no entra
        assert c.get("/aguja/siguiente?aguja=b&puede=claude&espera=0").status_code == 204   # la tiene a
        id = e["mano"]["id"]
        assert c.post(f"/manos/{id}/paso", json={"paso": "ronda 1: Claude escribe"}).json()["paso"] == "ronda 1: Claude escribe"
        assert c.post(f"/manos/{id}/fin", json={"estado": "lista", "resumen": "listo"}).json()["estado"] == "lista"
        assert c.post(f"/manos/{id}/paso", json={"paso": "x"}).status_code == 409
        assert c.post("/manos/nada/fin", json={"estado": "lista"}).status_code == 404
        sin_token = TestClient(taller.app(), base_url="http://127.0.0.1:8095")
        assert sin_token.get("/aguja/siguiente?espera=0").status_code == 401


# ------------------------------------------------------------------ la página

@pytest.mark.con_tramas
def test_desde_la_pagina_se_pide_una_trama_nueva_y_se_ve_la_aguja(taller):
    with TestClient(taller.app(), base_url="http://127.0.0.1:8095", follow_redirects=False) as web:
        inicio = web.get("/", headers={**GALLETA, **HTML}).text
        assert "La aguja está dormida" in inicio and 'href="/nueva"' in inicio
        taller.vio_aguja("a", ["claude", "kiro-cli"])
        assert "La aguja está atenta" in web.get("/", headers={**GALLETA, **HTML}).text
        formulario = web.get("/nueva", headers={**GALLETA, **HTML}).text
        assert '<option value="claude">Claude</option><option value="kiro-cli">Kiro</option>' in formulario

        r = web.post("/nueva", data={"texto": "Lluvia sobre una ventana", "nombre": "", "para": "kiro-cli"},
                     headers={**GALLETA, "Origin": "http://127.0.0.1:8095"})
        assert r.status_code == 303 and r.headers["location"].startswith("/t/lluvia-sobre-una-ventana?")
        n = taller.mesa.notas("lluvia-sobre-una-ventana")[0]
        assert (n.autor, n.para) == ("rita (web)", "kiro-cli")
        pagina = web.get("/t/lluvia-sobre-una-ventana", headers={**GALLETA, **HTML}).text
        assert "Pedida: todavía no tiene texto" in pagina and "para Kiro" in pagina
        assert "pedida · espera a la aguja" in web.get("/", headers={**GALLETA, **HTML}).text

        # en una pedida también se anota, y la aguja se ve trabajando
        r = web.post("/t/lluvia-sobre-una-ventana/notas", data={"texto": "que sea de noche", "para": "claude"},
                     headers={**GALLETA, "Origin": "http://127.0.0.1:8095"})
        assert r.status_code == 303 and len(taller.mesa.notas("lluvia-sobre-una-ventana")) == 2
        m = taller.tomar_mano("a", ["claude"])
        taller.manos.paso(m.id, "ronda 1: el telar teje una vista")
        assert "Claude la está escribiendo" in web.get("/", headers={**GALLETA, **HTML}).text
        taller.manos.terminar(m.id, "trabada", error="la revisión marcó el contraste <bajo>")
        pagina = web.get("/t/lluvia-sobre-una-ventana", headers={**GALLETA, **HTML}).text
        assert "La aguja no pudo" in pagina and "contraste &lt;bajo&gt;" in pagina

        assert web.post("/nueva", data={"texto": "x"}, headers={**GALLETA, "Origin": "https://otro"}).status_code == 403
        assert web.get("/t/no-existe", headers={**GALLETA, **HTML}).status_code == 200   # el aviso de siempre


# ------------------------------------------------------------------ la aguja de punta a punta

PNG = b"\x89PNG de mentira"


# el trasluz como lo entrega el telar: las palabras y qué medidas no pasan, por quién las arregla
PASA = {"dicho": "vida de la escena: en un segundo, con la cámara quieta, cambia de forma visible el 1.5 % de la imagen → se nota",
        "fallas": {"trama": [], "telar": []}}
FOTO = {"dicho": "vida de la escena: en un segundo, con la cámara quieta, cambia de forma visible el 0.01 % de la imagen → "
                 "CASI UNA FOTO: tiene que verse algo que se mueva dentro de la escena",
        "fallas": {"trama": ["vida"], "telar": []}}
PULSO = {"dicho": PASA["dicho"] + "\npulso: cada 2 s las zonas quietas saltan 0.90 niveles de 255 → SE NOTA (falla del telar, no de la trama)",
         "fallas": {"trama": [], "telar": ["pulso"]}}


class Obrero(threading.Thread):
    """Teje de mentira: lo que entrega cada modo, y una revisión que depende de marcas en
    la trama: «# revision: mala» (contraste bajo), «# capa: invisible» (una capa que no se ve),
    «# trasluz: foto» (lo tejido casi no se mueve) o «# trasluz: pulso» (una falla del telar)."""

    def __init__(self, taller: Taller):
        super().__init__(daemon=True)
        self.taller, self.parar = taller, threading.Event()

    def run(self):
        cola, mesa = self.taller.cola, self.taller.mesa
        while not self.parar.is_set():
            t = cola.tomar("obrero-de-prueba")
            if t is None:
                time.sleep(0.05)
                continue
            carpeta = cola.carpeta(t.id)
            carpeta.mkdir(parents=True, exist_ok=True)
            for a in (("tejido.png", "hoja.png", *CUADROS) if t.modo == "boceto" else ("tejido.mp4", "tejido.png", "hoja.png", *CUADROS)):
                (carpeta / a).write_bytes(PNG)
            texto = mesa.objeto(t.archivos[f"{t.trama}.trama"]).read_text()
            rev = json.loads(json.dumps(MAL if "# revision: mala" in texto else BIEN))
            rev["capas"] = [{"capa": "fondo", "forma": "gradiente", "presencia": 0.98, "media": 0.98, "nivel": "se ve", "ok": True}]
            if "# capa: invisible" in texto:
                rev["capas"].append({"capa": "brasas", "forma": "partículas", "presencia": 0.0001, "media": 0.0001,
                                     "nivel": "no se ve", "ok": False})
            if t.modo != "boceto":
                rev["trasluz"] = json.loads(json.dumps(FOTO if "# trasluz: foto" in texto
                                                       else PULSO if "# trasluz: pulso" in texto else PASA))
            cola.terminar(t.id, revision=rev)


class BaldrDeMentira:
    """Cada vuelta de un agente hace lo que dice el guion:
    - un str: el texto de la trama;
    - un dict de archivos: {"ENCARGO.md": "...", "bocetos/a.trama": "...", "TRAMA": "..."} (None borra);
    - un dict con "ok": False: Baldr no pudo correr al agente;
    - None: no toca nada.
    Lo que ve cada vuelta queda en `rondas` (y las del ojo, aparte, en `ojos`)."""

    def __init__(self, guion: list, ojo: list | None = None):
        self.guion, self.ojo, self.rondas, self.ojos = list(guion), list(ojo or []), [], []

    def agentes(self):
        return ["claude", "codex"]

    def confia(self, espacio):
        return True

    def delegar(self, espacio, tarea, criterios, archivos, contexto, agente, herramientas=""):
        def leer(nombre):
            r = espacio / nombre
            return r.read_text() if r.exists() else ""
        visto = {"tarea": tarea, "agente": agente, "archivos": archivos, "herramientas": herramientas,
                 "contexto": contexto, "ronda": leer("RONDA.md"), "charla": leer("CHARLA.md"),
                 "encargo": leer("ENCARGO.md"), "letras": leer("LETRAS.md"),
                 "saberes": sorted(p.name for p in espacio.glob("SABER-*.md")),
                 "otras": sorted(p.name for p in (espacio / "otras").iterdir()) if (espacio / "otras").exists() else [],
                 "trama": next((p.read_text() for p in espacio.glob("*.trama")), None)}
        if espacio.name == "ojo":
            self.ojos.append(visto)
            paso = self.ojo.pop(0)
            if isinstance(paso, dict):
                return paso
            (espacio / "JUICIO.md").write_text(paso)
            return {"ok": True, "final_report": {"summary": paso.splitlines()[0]}}
        self.rondas.append(visto)
        paso = self.guion.pop(0)
        if isinstance(paso, dict) and paso.get("ok") is False:
            return paso
        if isinstance(paso, str):
            paso = {"TRAMA": paso}
        for nombre, contenido in (paso or {}).items():
            ruta = next(espacio.glob("*.trama")) if nombre == "TRAMA" else espacio / nombre
            if contenido is None:
                ruta.unlink(missing_ok=True)
            else:
                ruta.parent.mkdir(parents=True, exist_ok=True)
                ruta.write_text(contenido)
        return {"ok": True, "structured": True,         # la forma que devuelve Baldr de verdad
                "final_report": {"status": "implemented", "summary": f"ronda {len(self.rondas)} hecha"}}


def _puerto() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def en_vivo(taller):
    puerto = _puerto()
    servidor = uvicorn.Server(uvicorn.Config(taller.app(), host="127.0.0.1", port=puerto, log_level="warning"))
    hilo = threading.Thread(target=servidor.run, daemon=True)
    hilo.start()
    obrero = Obrero(taller)
    obrero.start()
    while not servidor.started:
        time.sleep(0.02)
    yield taller, Cliente(f"http://127.0.0.1:{puerto}", TOKEN)
    obrero.parar.set()
    servidor.should_exit = True
    hilo.join(5)


def coser(en_vivo, tmp_path, guion, ojo=None, baldr=None, **kw):
    taller, cliente = en_vivo
    baldr = baldr or BaldrDeMentira(guion, ojo)
    kw.setdefault("ojo", "claude" if ojo is not None else None)
    kw.setdefault("saber", tmp_path / "saber")
    aguja = Aguja(cliente, baldr, tmp_path / "espacio", nombre="prueba", espera_telar_s=20,
                  espacio_ojo=tmp_path / "ojo", **kw)
    encargo = aguja.siguiente(espera=0)
    assert encargo is not None, "la aguja no encontró nada que coser"
    return aguja.coser(encargo), baldr, encargo


ENCARGO = """## Lo que pidió Rita
Un farol en la nieve.
## Qué quiere decir en imágenes
Luz cálida en el frío.
## La idea
Un farol enorme, cortado por el borde, que ilumina la nevada.
## Lo que se tiene que ver
- el farol grande
- la nieve encendida cerca del farol
- el texto legible
## Lo que no va
- nada centrado
## Lo que no sé
"""


def acordado(taller, trama):
    """Un encargo aprobado que ya cubre las notas abiertas (sin bocetos pendientes): la mano va derecho a escribir."""
    notas = [n.id for n in taller.mesa.notas(trama, abiertas=True)]
    taller.propuestas.proponer(trama, None, "encargo", ENCARGO, notas, cambia=False, estado="aprobada")


@pytest.mark.con_tramas
def test_una_trama_pedida_se_entiende_se_boceta_se_elige_se_escribe_y_el_ojo_la_aprueba(en_vivo, tmp_path):
    taller, cliente = en_vivo
    taller.mesa.anotar("farol", "un farol en la nieve", "rita (web)", para="codex", nueva=True)

    # 1. entender: el agente escribe el encargo y la mano espera a Rita
    estado, baldr, _ = coser(en_vivo, tmp_path, [{"ENCARGO.md": ENCARGO}])
    assert estado == "espera"
    r = baldr.rondas[0]
    assert r["agente"] == "codex" and "entendé qué pidió Rita" in r["tarea"]
    assert r["herramientas"] == "WebSearch,WebFetch"
    assert "un farol en la nieve" in r["charla"] and r["otras"] == ["invierno.trama", "noche.trama"]
    pr = taller.propuestas.esperando("farol")
    assert pr.tipo == "encargo" and "farol grande" in pr.texto
    assert taller.manos.ultima("farol").estado == "espera"
    assert taller.mesa.notas("farol", abiertas=True)                 # las notas siguen abiertas
    assert taller.tomar_mano("prueba", ["claude"]) is None           # le toca a Rita

    # 2. Rita aprueba: la próxima mano boceta tres caminos
    taller.propuestas.contestar(pr.id, "aprobada")
    bocetos = {f"bocetos/{l}.trama": NOCHE.replace("noche de invierno", f"camino {l}") for l in "abc"}
    bocetos["BOCETOS.md"] = "## a) Faro gigante\nEl faro cortado.\n## b) Nevada\nLa nieve manda.\n## c) Letra\nEl texto es el loop.\n"
    estado, baldr, _ = coser(en_vivo, tmp_path, [bocetos])
    assert estado == "espera"
    assert "proponé tres caminos" in baldr.rondas[0]["tarea"] and "farol grande" in baldr.rondas[0]["encargo"]
    pr = taller.propuestas.esperando("farol")
    assert pr.tipo == "bocetos" and [b["letra"] for b in pr.bocetos] == ["a", "b", "c"]
    assert pr.bocetos[1]["titulo"] == "Nevada" and pr.bocetos[1]["idea"] == "La nieve manda."
    trabajos = [taller.cola.trabajo(b["trabajo"]) for b in pr.bocetos]
    assert {t.modo for t in trabajos} == {"boceto"} and {t.estado for t in trabajos} == {"listo"}
    assert not taller.mesa.existe("farol")                          # un boceto no es la trama

    # 3. Rita elige el b: la trama sale de ese boceto, se teje, y el ojo la mira
    taller.propuestas.contestar(pr.id, "elegida", "b")
    estado, baldr, _ = coser(en_vivo, tmp_path, [None], ojo=["veredicto: va\nse ve el farol, la nieve y el texto"])
    assert estado == "lista"
    assert "camino b" in baldr.rondas[0]["trama"] and "Nevada" in baldr.rondas[0]["tarea"]
    ojo = baldr.ojos[0]
    assert ojo["trama"] is None and "farol grande" in ojo["encargo"]       # el ojo no lee la trama
    assert "cuadro-0.png" in ojo["archivos"] and "hoja.png" in ojo["archivos"]
    assert "camino b" in taller.mesa.leer("farol")
    nota = taller.mesa.notas("farol")[0]
    assert nota.resuelta_por == "codex (aguja)"
    assert taller.manos.ultima("farol").estado == "lista"
    assert taller.fase("farol")["fase"] == "escribir"


@pytest.mark.con_tramas
def test_un_ajuste_que_cabe_en_el_encargo_no_espera_a_nadie(en_vivo, tmp_path):
    taller, _ = en_vivo
    taller.mesa.anotar("noche", "un farol en la nieve", "rita (web)")
    acordado(taller, "noche")
    taller.mesa.anotar("noche", "más lento", "rita (web)")           # nuevo: el encargo no lo cubre
    assert taller.fase("noche")["fase"] == "entender"
    estado, baldr, _ = coser(en_vivo, tmp_path, [None, NOCHE.replace("2 vueltas", "1 vuelta")],
                             ojo=["veredicto: va\ntodo se ve"])
    assert estado == "lista" and len(baldr.rondas) == 2                 # entendió (sin cambiar nada) y escribió
    assert baldr.rondas[0]["encargo"].strip() == ENCARGO.strip()
    charla = taller.propuestas.de_trama("noche")
    assert charla[0].estado == "aprobada" and not charla[0].cambia     # el encargo vigente siguió, sin preguntar
    assert taller.propuestas.esperando("noche") is None
    assert taller.mesa.notas("noche", abiertas=True) == []


def test_el_agente_puede_preguntar_y_la_respuesta_llega_a_la_proxima_mano(en_vivo, tmp_path):
    taller, _ = en_vivo
    taller.mesa.anotar("faro-nuevo", "un faro con los colores de la marca", "rita (web)", nueva=True)
    estado, _, _ = coser(en_vivo, tmp_path, [{"PREGUNTA.md": "¿Qué marca?\n- Faro Sur\n- otra"}])
    assert estado == "espera"
    pr = taller.propuestas.esperando("faro-nuevo")
    assert pr.tipo == "pregunta" and "¿Qué marca?" in pr.texto
    assert "le preguntó a Rita" in taller.manos.ultima("faro-nuevo").resumen
    taller.propuestas.contestar(pr.id, "respondida", "Faro Sur, la del puerto")
    estado, baldr, _ = coser(en_vivo, tmp_path, [{"ENCARGO.md": ENCARGO}])
    assert estado == "espera" and "Faro Sur, la del puerto" in baldr.rondas[0]["charla"]


@pytest.mark.con_tramas
def test_si_el_ojo_dice_que_no_va_otra_ronda_con_su_juicio(en_vivo, tmp_path):
    taller, _ = en_vivo
    taller.mesa.anotar("noche", "que el faro sea gigante", "rita (web)")
    acordado(taller, "noche")
    grande = NOCHE.replace("18 %", "60 %")
    estado, baldr, _ = coser(en_vivo, tmp_path, [NOCHE, grande],
                             ojo=["veredicto: no va\nel farol es chico (cuadro-1)", "veredicto: va\nahora sí"])
    assert estado == "lista" and len(baldr.rondas) == 2 and len(baldr.ojos) == 2
    assert "el ojo" in baldr.rondas[1]["ronda"] and "el farol es chico" in baldr.rondas[1]["ronda"]
    assert "JUICIO.md" in baldr.rondas[1]["archivos"]
    assert "60 %" in taller.mesa.leer("noche")


@pytest.mark.con_tramas
def test_si_el_ojo_nunca_aprueba_queda_trabada_con_la_mejor_version(en_vivo, tmp_path):
    taller, _ = en_vivo
    taller.mesa.anotar("noche", "que el faro sea gigante", "rita (web)")
    acordado(taller, "noche")
    bueno = NOCHE.replace("18 %", "30 %")
    estado, _, _ = coser(en_vivo, tmp_path, [bueno, bueno + "# revision: mala\n"], rondas=2,
                         ojo=["veredicto: no va\nsigue chico"])
    assert estado == "trabada"
    mano = taller.manos.ultima("noche")
    assert "el ojo sigue diciendo que no cumple" in mano.error and "sigue chico" in mano.error
    assert taller.mesa.leer("noche").strip() == bueno.strip()         # quedó la que pasó la revisión
    assert taller.mesa.notas("noche", abiertas=True)


@pytest.mark.con_tramas
def test_una_capa_que_no_se_ve_es_un_problema_de_la_revision(en_vivo, tmp_path):
    taller, _ = en_vivo
    taller.mesa.anotar("noche", "brasas", "rita (web)")
    acordado(taller, "noche")
    estado, baldr, _ = coser(en_vivo, tmp_path, [NOCHE + "# capa: invisible\n", NOCHE])
    assert estado == "lista"
    assert "NO SE VE" in baldr.rondas[1]["ronda"] and "brasas" in baldr.rondas[1]["ronda"]


@pytest.mark.con_tramas
def test_una_vista_que_al_trasluz_es_casi_una_foto_pide_otra_ronda(en_vivo, tmp_path):
    taller, _ = en_vivo
    taller.mesa.anotar("noche", "que se mueva algo", "rita (web)")
    acordado(taller, "noche")
    estado, baldr, _ = coser(en_vivo, tmp_path, [NOCHE + "# trasluz: foto\n", NOCHE])
    assert estado == "lista" and len(baldr.rondas) == 2
    assert "la revisión marcó" in baldr.rondas[1]["ronda"]
    assert "al trasluz" in baldr.rondas[1]["ronda"] and "CASI UNA FOTO" in baldr.rondas[1]["ronda"]
    assert taller.mesa.leer("noche").strip() == NOCHE.strip()


@pytest.mark.con_tramas
def test_una_falla_del_telar_no_le_gasta_rondas_a_la_aguja(en_vivo, tmp_path):
    # reescribir la trama no arregla un pulso: la trama está bien y queda lista en la primera ronda
    taller, _ = en_vivo
    taller.mesa.anotar("noche", "más nieve", "rita (web)")
    acordado(taller, "noche")
    con_pulso = NOCHE + "# trasluz: pulso\n"
    estado, baldr, _ = coser(en_vivo, tmp_path, [con_pulso, NOCHE], rondas=2)
    assert estado == "lista" and len(baldr.rondas) == 1
    assert taller.mesa.leer("noche").strip() == con_pulso.strip()
    assert taller.mesa.notas("noche", abiertas=True) == []


@pytest.mark.con_tramas
def test_si_no_evalua_o_la_revision_marca_algo_otra_ronda_con_lo_que_paso(en_vivo, tmp_path):
    taller, _ = en_vivo
    taller.mesa.anotar("noche", "que el texto se lea más", "rita (web)")
    acordado(taller, "noche")
    roto = NOCHE.replace("período: 48 s", "período: muchos")
    malo = NOCHE + "# revision: mala\n"
    estado, baldr, _ = coser(en_vivo, tmp_path, [roto, malo, NOCHE.replace("36 px", "48 px")])
    assert estado == "lista" and len(baldr.rondas) == 3
    assert "no evalúa" in baldr.rondas[1]["ronda"] and "período" in baldr.rondas[1]["ronda"]
    assert "Corregí la trama «noche»" in baldr.rondas[1]["tarea"]
    assert "la revisión marcó" in baldr.rondas[2]["ronda"] and "BAJO" in baldr.rondas[2]["ronda"]
    assert "48 px" in taller.mesa.leer("noche")
    assert taller.mesa.notas("noche", abiertas=True) == []


@pytest.mark.con_tramas
def test_sin_rondas_que_pasen_queda_trabada_y_las_notas_abiertas(en_vivo, tmp_path):
    taller, cliente = en_vivo
    taller.mesa.anotar("noche", "más contraste", "rita (web)")
    acordado(taller, "noche")
    malo = NOCHE + "# revision: mala\n"
    estado, baldr, _ = coser(en_vivo, tmp_path, [malo, malo], rondas=2)
    assert estado == "trabada"
    mano = taller.manos.ultima("noche")
    assert mano.estado == "trabada" and "2 rondas" in mano.error and "BAJO" in mano.error
    assert len(taller.mesa.notas("noche", abiertas=True)) == 1
    assert taller.tomar_mano("prueba", ["claude"]) is None          # no se reintenta sola


SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><path d="M1 1 L9 9" stroke="white"/></svg>'


@pytest.mark.con_tramas
def test_los_dibujos_del_agente_se_revisan_y_suben_a_la_mesa(en_vivo, tmp_path):
    taller, _ = en_vivo
    taller.mesa.anotar("noche", "un taladro", "rita (web)")
    acordado(taller, "noche")
    con_dibujo = NOCHE.replace("adjunto faro: faro.svg", "adjunto faro: noche-taladro.svg")
    malo = SVG.replace("<path", '<image href="https://afuera.example/x.png"/><path')
    estado, baldr, _ = coser(en_vivo, tmp_path, [
        {"TRAMA": con_dibujo, "noche-taladro.svg": malo},
        {"noche-taladro.svg": SVG, "taladro.svg": SVG},
        {"taladro.svg": None},
    ])
    assert estado == "lista" and len(baldr.rondas) == 3
    assert "image" in baldr.rondas[1]["ronda"]
    assert "con el nombre de la trama adelante" in baldr.rondas[2]["ronda"]
    assert (taller.mesa.carpeta / "noche-taladro.svg").read_text() == SVG
    assert "noche-taladro.svg" in taller.mesa.leer("noche")


@pytest.mark.con_tramas
def test_una_nota_que_llego_mientras_cosia_se_intenta_aunque_la_mano_se_trabe(taller):
    taller.mesa.anotar("noche", "más lento", "rita (web)")
    m = taller.tomar_mano("a", ["claude"])
    taller.mesa.anotar("noche", "y el texto más grande", "rita (web)")   # llega mientras cose
    taller.manos.terminar(m.id, "trabada", error="no pasó")
    m2 = taller.tomar_mano("a", ["claude"])
    assert m2 is not None and len(m2.notas) == 2


@pytest.mark.con_tramas
def test_los_agentes_por_mcp_ven_las_pedidas_y_lo_que_cose_la_aguja(taller):
    from test_taller import llamar, texto
    taller.mesa.anotar("lluvia", "lluvia", "rita (web)", nueva=True)
    taller.mesa.anotar("noche", "más lento", "rita (web)")
    m = taller.tomar_mano("a", ["kiro-cli"])
    taller.manos.paso(m.id, "ronda 1: Kiro escribe")
    taller.propuestas.proponer("noche", None, "pregunta", "¿más lento cuánto?", [])
    with TestClient(taller.app(), base_url="http://127.0.0.1:8095") as c:
        c.headers["Authorization"] = f"Bearer {TOKEN}"
        lista = texto(llamar(c, "listar"))
    assert ("lluvia: pedida, todavía sin texto · 1 nota(s) abierta(s) · la aguja la está cosiendo "
            "(Kiro, ronda 1: Kiro escribe)") in lista
    assert "1 nota(s) abierta(s) · espera a Rita: pregunta" in lista


@pytest.mark.con_tramas
def test_si_baldr_no_puede_correr_al_agente_queda_trabada_con_el_porque(en_vivo, tmp_path):
    taller, _ = en_vivo
    taller.mesa.anotar("noche", "más lento", "rita (web)", para="claude")
    falla = {"ok": False, "error": {"code": "provider_disabled", "message": "claude is disabled"}}
    estado, _, _ = coser(en_vivo, tmp_path, [falla])
    assert estado == "trabada"
    assert "Baldr no pudo correr a Claude: claude is disabled" in taller.manos.ultima("noche").error


def test_el_informe_de_baldr_se_lee_donde_venga():
    assert resumen({"ok": True, "structured": True, "final_report": {"summary": "  más\nlento  "}}) == "más lento"
    assert resumen({"report": {"summary": "x"}}) == "x"
    assert resumen({"structured_output": {"summary": "x"}}) == "x"
    assert resumen({}) == ""
    assert falla_de_baldr({"ok": True}) is None and falla_de_baldr({}) is None
    assert falla_de_baldr({"ok": False, "reason": "workspace_busy"}) == "workspace_busy"
