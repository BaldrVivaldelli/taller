"""El taller guarda lo que evalúa, teje lo que se pidió y no deja entrar sin token."""
import json
import sqlite3
import time
from collections import Counter
from itertools import product
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from taller import lenguaje
from taller.cola import OBLIGATORIOS, Cola
from taller.lenguaje import ErroresDeTrama
from taller.mesa import Mesa, Rechazo
from taller.puertas import Taller

# los ejemplos son los de trama: sin el lenguaje no hay, y lo que los usa se saltea (`con_tramas`)
EJEMPLOS = Path(lenguaje.trama.__file__).resolve().parents[2] / "ejemplos" if lenguaje.HAY else Path("sin-trama")
# el ejemplo trae su letra en una carpeta; en la mesa no hay carpetas y el adjunto va por su nombre
NOCHE = ((EJEMPLOS / "noche.trama").read_text().replace("letras/C059-Roman.otf", "C059-Roman.otf")
         if lenguaje.HAY else "")
TOKEN = "un-token-de-prueba-bien-largo-0123456789"


def sembrar(mesa: Mesa) -> None:
    """Las tramas de ejemplo, en la mesa. Sin el lenguaje la mesa queda vacía: lo
    que no es de las tramas (el token, la cookie, los orígenes) se prueba igual."""
    if not lenguaje.HAY:
        return
    mesa.adjuntar("faro.svg", (EJEMPLOS / "faro.svg").read_bytes(), "prueba")
    mesa.adjuntar("C059-Roman.otf", (EJEMPLOS / "letras" / "C059-Roman.otf").read_bytes(), "prueba")
    mesa.escribir("invierno", (EJEMPLOS / "invierno.trama").read_text(), "prueba", "la biblioteca")
    mesa.escribir("noche", NOCHE, "prueba", "el ejemplo")


# ------------------------------------------------------------------ mesa

@pytest.mark.con_tramas
def test_una_puntada_valida_entra_y_la_misma_otra_vez_no_suma(tmp_path):
    mesa = Mesa(tmp_path)
    sembrar(mesa)
    texto = mesa.leer("noche")
    _, p = mesa.escribir("noche", texto, "otro", "nada cambió")
    assert p.n == 1 and p.autor == "prueba"
    _, p2 = mesa.escribir("noche", texto.replace("140", "160"), "claude", "más nieve")
    assert (p2.n, p2.autor, p2.nota) == (2, "claude", "más nieve")
    assert [x.n for x in mesa.historia("trama", "noche")] == [2, 1]
    assert (mesa.objetos / p.sha).read_text() == texto      # la versión vieja sigue en objetos


@pytest.mark.con_tramas
def test_una_trama_que_no_evalua_no_entra_y_dice_la_linea(tmp_path):
    mesa = Mesa(tmp_path)
    sembrar(mesa)
    antes = mesa.leer("noche")
    with pytest.raises(ErroresDeTrama) as e:
        mesa.escribir("noche", antes.replace("gradiente:", "gradiante:"), "kiro", "un error")
    assert any("línea" in str(err) for err in e.value.errores)
    assert mesa.leer("noche") == antes and len(mesa.historia("trama", "noche")) == 1


@pytest.mark.con_tramas
def test_usar_y_adjuntos_resuelven_en_la_mesa_y_la_instantanea_los_nombra(tmp_path):
    mesa = Mesa(tmp_path)
    sembrar(mesa)
    foto = mesa.instantanea("noche")
    assert set(foto) == {"noche.trama", "invierno.trama", "faro.svg", "C059-Roman.otf"}
    assert all((mesa.objetos / sha).is_file() for sha in foto.values())


def test_un_adjunto_distinto_con_el_mismo_nombre_pide_reemplazar(tmp_path):
    mesa = Mesa(tmp_path)
    mesa.adjuntar("logo.svg", b"<svg/>", "a")
    with pytest.raises(Rechazo, match="reemplazar"):
        mesa.adjuntar("logo.svg", b"<svg></svg>", "b")
    assert mesa.adjuntar("logo.svg", b"<svg></svg>", "b", reemplazar=True).n == 2


@pytest.mark.parametrize("nombre", ["../afuera", "a/b", "", ".oculta"])
def test_un_nombre_con_barras_o_vacio_no_sale_de_la_mesa(tmp_path, nombre):
    with pytest.raises(Rechazo):
        Mesa(tmp_path).ruta(nombre)


# ------------------------------------------------------------------ cola

def test_la_cola_da_de_a_uno_el_mas_viejo_y_recupera_lo_abandonado(tmp_path):
    cola = Cola(tmp_path, abandono_s=60)
    a = cola.encolar("noche", "vista", {"noche.trama": "0" * 64}, "claude")
    b = cola.encolar("noche", "master", {"noche.trama": "0" * 64}, "kiro")
    assert cola.tomar("gpu").id == a.id
    assert cola.delante(b.id) == 1
    assert cola.tomar("gpu-2").id == b.id                    # otro obrero toma el siguiente
    assert cola.tomar("gpu-3") is None
    with pytest.raises(ValueError, match="faltan"):
        cola.terminar(a.id, revision={})
    cola._db.execute("update trabajos set tomado = ? where id = ?", (time.time() - 120, b.id))
    assert cola.tomar("gpu-nueva").id == b.id                 # el obrero se fue: vuelve a la cola


def test_un_trabajo_que_hace_caer_al_telar_no_traba_a_los_demas(tmp_path):
    cola = Cola(tmp_path)
    pesado = cola.encolar("pesado", "vista", {"pesado.trama": "0" * 64}, "claude")
    otro = cola.encolar("otro", "vista", {"otro.trama": "0" * 64}, "claude")
    assert [cola.tomar("gpu").id for _ in range(3)] == [pesado.id] * 3      # cae tejiendo, lo levantan y pide de nuevo
    assert cola.tomar("gpu").id == otro.id                                 # a la cuarta ya no: sigue con el que espera
    t = cola.trabajo(pesado.id)
    assert (t.estado, t.intentos) == ("falló", 3) and "3 veces" in t.error and t.terminado
    assert cola.terminados_desde(0)[0].id == pesado.id                     # el que espera el resultado se entera


def test_todo_lo_pedido_termina_contestado_caiga_cuando_caiga_el_telar(tmp_path):
    """Lo que revisa el modelo de Blood, acá en la cola de verdad: dos pedidos y
    todas las maneras de entregar o caerse. Cada uno sale tejido, o fallado si
    el telar cayó tres veces con ese; nunca teje dos a la vez."""
    for n, vueltas in enumerate(product((False, True), repeat=6)):
        cola = Cola(tmp_path / str(n))
        pedidos = [cola.encolar(nombre, "vista", {}, "prueba").id for nombre in ("a", "b")]
        caidas = Counter()
        for cae in vueltas:
            t = cola.tomar("gpu")
            if t is None:
                break
            assert [p.id for p in cola.activos() if p.estado == "tejiendo"] == [t.id]
            if cae:
                caidas[t.id] += 1
                continue
            cola.carpeta(t.id).mkdir(parents=True, exist_ok=True)
            for archivo in OBLIGATORIOS["vista"]:
                (cola.carpeta(t.id) / archivo).write_bytes(b"x")
            cola.terminar(t.id, revision={})
        assert cola.tomar("gpu") is None, vueltas
        assert [cola.trabajo(id).estado for id in pedidos] == ["falló" if caidas[id] == 3 else "listo" for id in pedidos], vueltas


def test_una_cola_de_antes_del_tope_sigue_sirviendo(tmp_path):
    vieja = sqlite3.connect(tmp_path / "taller.db")
    vieja.execute("create table trabajos (id text primary key, trama text not null, modo text not null, archivos text not null, "
                  "autor text not null, estado text not null, creado real not null, tomado real, terminado real, obrero text, "
                  "error text, revision text)")
    vieja.execute("insert into trabajos (id, trama, modo, archivos, autor, estado, creado, tomado, obrero) "
                  "values ('viejo-1', 'noche', 'vista', '{}', 'rita', 'tejiendo', 1, 2, 'gpu')")
    vieja.commit()
    vieja.close()
    assert Cola(tmp_path).trabajo("viejo-1").intentos == 0
    cola = Cola(tmp_path)                                                  # y abrirla otra vez no molesta
    assert [cola.tomar("gpu").intentos for _ in range(3)] == [1, 2, 3]
    assert cola.tomar("gpu") is None and cola.trabajo("viejo-1").estado == "falló"


# ------------------------------------------------------------------ puertas

@pytest.fixture
def cliente(tmp_path):
    taller = Taller(tmp_path, TOKEN, "https://taller.example", ["taller.example"])
    sembrar(taller.mesa)
    with TestClient(taller.app(), base_url="http://127.0.0.1:8095") as c:
        c.headers["Authorization"] = f"Bearer {TOKEN}"
        yield c


def llamar(c: TestClient, herramienta: str, **args) -> list[dict]:
    r = c.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                             "params": {"name": herramienta, "arguments": args}},
               headers={"Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-11-25"})
    assert r.status_code == 200, r.text
    cuerpo = r.text.strip()
    mensaje = json.loads(cuerpo if cuerpo.startswith("{") else [l[5:] for l in cuerpo.splitlines() if l.startswith("data:")][-1])
    assert "result" in mensaje, mensaje
    return mensaje["result"]["content"]


def texto(contenido: list[dict]) -> str:
    return "\n".join(c["text"] for c in contenido if c["type"] == "text")


def test_sin_token_no_se_entra_salvo_a_salud(cliente):
    assert cliente.get("/salud", headers={"Authorization": ""}).text == "bien"
    assert cliente.get("/cola/siguiente?espera=0", headers={"Authorization": "Bearer otro"}).status_code == 401
    assert cliente.post("/mcp", json={}, headers={"Authorization": ""}).status_code == 401


def test_detras_del_proxy_acepta_su_host_y_rechaza_otro(cliente):
    cuerpo = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "listar", "arguments": {}}}
    h = {"Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-11-25"}
    assert cliente.post("/mcp", json=cuerpo, headers={**h, "Host": "taller.example"}).status_code == 200
    assert cliente.post("/mcp", json=cuerpo, headers={**h, "Host": "malo.example"}).status_code in (400, 421)


@pytest.mark.con_tramas
def test_por_mcp_se_escribe_se_teje_y_se_ve_con_la_hoja(cliente, tmp_path):
    assert "noche" in texto(llamar(cliente, "listar"))
    mal = texto(llamar(cliente, "escribir", nombre="noche", texto="trama 1\ncapa x:\n  nada: 1\n", autor="kiro", nota="roto"))
    assert mal.startswith("no entró")
    encolado = texto(llamar(cliente, "tejer", nombre="noche", modo="vista", autor="claude"))
    id = encolado.split("trabajo ")[1].split(" ")[0]

    # el obrero: toma, baja lo que nombra el trabajo, sube el tejido y termina
    t = cliente.get("/cola/siguiente?espera=0&obrero=prueba").json()
    assert t["id"] == id and set(t["archivos"]) == {"noche.trama", "invierno.trama", "faro.svg", "C059-Roman.otf"}
    assert cliente.get(f"/objetos/{t['archivos']['faro.svg']}").content == (EJEMPLOS / "faro.svg").read_bytes()
    png = (EJEMPLOS.parent / "ejemplos" / "faro.svg").read_bytes()      # cualquier contenido sirve de prueba
    for archivo in ("tejido.mp4", "tejido.png", "hoja.png"):
        assert cliente.put(f"/trabajos/{id}/{archivo}", content=png).status_code == 200
    revision = {"contraste": [{"capa": "mensaje", "minimo": 9.5, "en": 0.25, "umbral": 4.5, "ok": True}],
                "costura": {"razon": 1.02, "ok": True}}
    assert cliente.post(f"/trabajos/{id}/fin", json={"revision": revision}).status_code == 200

    visto = llamar(cliente, "ver", trabajo=id, espera=0)
    assert "9.5:1" in texto(visto) and "cierra" in texto(visto)
    assert any(c["type"] == "image" for c in visto)
    assert cliente.get(f"/tramas/noche/ultimo?modo=vista").json()["id"] == id


def test_subir_pone_cada_trama_despues_de_lo_que_usa(tmp_path):
    from taller.cli import en_orden_de_uso
    for nombre, texto in {"a": "trama 1\nusar b\n", "b": "trama 1\nusar c\n# una capa: en un comentario\n", "c": "trama 1\n"}.items():
        (tmp_path / f"{nombre}.trama").write_text(texto)
    orden = en_orden_de_uso([tmp_path / "a.trama", tmp_path / "b.trama", tmp_path / "c.trama"])
    assert [r.stem for r in orden] == ["c", "b", "a"]


def test_un_obrero_que_vuelve_a_pedir_recupera_lo_que_quedo_a_su_nombre(tmp_path):
    # se reinició (o la respuesta se perdió con la conexión): lo suyo vuelve ya, sin esperar el abandono
    cola = Cola(tmp_path, abandono_s=3600)
    a = cola.encolar("noche", "master", {"noche.trama": "0" * 64}, "claude")
    assert cola.tomar("gpu").id == a.id
    otra = cola.tomar("otra-maquina")
    assert otra is None                                        # lo de gpu no se lo lleva otro obrero
    assert cola.tomar("gpu").id == a.id                        # gpu pide de nuevo: es suyo, de una vida anterior
    assert cola.trabajo(a.id).estado == "tejiendo"
