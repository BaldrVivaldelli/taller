"""La ronda 3 de la charla: las piezas elegidas, la charla general y lo que gastó cada respuesta."""
import pytest

from taller.acciones import revisar
from taller.aguja_charla import (CharlaDeLaAguja, creditos_de, dibujos_md, leer_destino, pedido_md)
from test_charlas import CASA, KiroDeMentira, c, en_vivo, taller  # noqa: F401  (los fixtures)
from test_taller import TOKEN
from test_vidriera import GALLETA


class KiroQueCobra(KiroDeMentira):
    """Como el de mentira, pero Baldr dice lo que gastó (como lo dice con Kiro 3.x)."""

    def __init__(self, guion, creditos):
        super().__init__(guion)
        self.creditos = list(creditos)

    def delegar(self, *a, **k):
        r = super().delegar(*a, **k)
        return {**r, "credits": self.creditos.pop(0)}


# ------------------------------------------------------------------ las piezas elegidas

def test_las_piezas_elegidas_van_con_el_pedido_y_kiro_las_ve(taller, c):  # noqa: F811
    taller.dibujos.dibujar("casa", "plano", CASA, "rita", "la casa")
    r = c.post("/charla/de/casa", headers=GALLETA,
               json={"texto": "¿qué hacen estas?", "cara": "plano", "elegidas": ["proxy", "fotos", " ", "«x» (a mano)"]})
    assert r.status_code == 200 and r.json()["datos"]["elegidas"] == ["proxy", "fotos", "«x» (a mano)"]
    e = c.get("/charla/siguiente?aguja=a1&puede=kiro-cli&espera=0", headers={"Authorization": f"Bearer {TOKEN}"}).json()
    assert "eligió estas piezas en el dibujo (habla de ellas): proxy, fotos, «x» (a mano)" in pedido_md(e)


def test_en_la_charla_general_no_hay_piezas_elegidas(taller):  # noqa: F811
    m = taller.charlas.escribir("", "hola", elegidas=["proxy"])
    assert "elegidas" not in m.datos


# ------------------------------------------------------------------ la charla general

def test_la_charla_general_se_escribe_y_se_lee_aparte(taller, c):  # noqa: F811
    assert c.post("/charla/general", json={"texto": "dibujame la cocina"}, headers=GALLETA).status_code == 200
    c.post("/charla/de/casa", json={"texto": "otra cosa"}, headers=GALLETA)
    d = c.get("/charla/general", headers=GALLETA).json()
    assert [m["texto"] for m in d["mensajes"]] == ["dibujame la cocina"] and d["mensajes"][0]["dibujo"] == ""
    assert d["afuera"]["pizarra"] is None
    assert c.post("/charla/general", json={"texto": "x"}, headers={**GALLETA, "Origin": "https://otro.sitio"}
                  ).status_code == 403
    pagina = c.get("/dibujos", headers=GALLETA).text
    assert 'id="charla"' in pagina and 'data-nombre=""' in pagina and "charla flotante" in pagina
    assert "/editores/charla.js?v=" in pagina


def test_kiro_dibuja_un_dibujo_nuevo_desde_la_charla_general(en_vivo, tmp_path):  # noqa: F811
    taller, cliente = en_vivo
    taller.dibujos.dibujar("casa", "plano", CASA, "rita", "la casa")
    kiro = KiroDeMentira([{"RESPUESTA.md": "Te armé la cocina.", "DIBUJO.json": '{"nombre": "la cocina", "cara": "croquis"}',
                           "CAMBIOS.trazo": 'caja horno: "Horno"\ncaja mesada: "Mesada"\nflecha mesada -> horno'}])
    aguja = CharlaDeLaAguja(cliente, kiro, "prueba", tmp_path / "charla", log=lambda t: None)
    m = taller.charlas.escribir("", "dibujame la cocina")
    encargo = aguja.siguiente(espera=0)
    assert encargo["turno"]["id"] == m.id and encargo["dibujo"] == "" and encargo["destino"] == ""
    assert [d["nombre"] for d in encargo["dibujos"]] == ["casa"] and "caja laptop" in encargo["dibujos"][0]["trazo"]
    assert aguja.atender(encargo) == "listo"
    leyo = kiro.vueltas[0]["leyo"]
    assert "DIBUJOS.md" in leyo and "DIBUJO.trazo" not in leyo and "## casa" in leyo["DIBUJOS.md"]
    assert "charla general" in kiro.vueltas[0]["tarea"] and "{{" not in kiro.vueltas[0]["tarea"]
    respuesta = taller.charlas.mensajes("")[-1]
    assert respuesta.datos["dibujo"]["nombre"] == "la-cocina" and respuesta.datos["dibujo"]["cara"] == "croquis"
    assert taller.dibujos.existe("la-cocina")
    assert set(taller.dibujos.modelo("la-cocina", "croquis").piezas) == {"horno", "mesada"}
    assert taller.dibujos.ultima("la-cocina", "croquis").autor == "kiro (charla)"


def test_un_trazo_sin_decir_donde_no_se_dibuja_en_la_general(en_vivo, tmp_path):  # noqa: F811
    taller, cliente = en_vivo
    kiro = KiroDeMentira([{"RESPUESTA.md": "Ahí va.", "CAMBIOS.trazo": 'caja x: "X"'}])
    aguja = CharlaDeLaAguja(cliente, kiro, "prueba", tmp_path / "charla", log=lambda t: None)
    taller.charlas.escribir("", "dibujá algo")
    assert aguja.atender(aguja.siguiente(espera=0)) == "listo"
    assert taller.dibujos.nombres() == [] and "dibujo" not in taller.charlas.mensajes("")[-1].datos


def test_en_la_general_lo_de_afuera_va_con_link():
    assert "con su link" in revisar({"sistema": "confluence", "accion": "acceso",
                                     "datos": {"pagina": "pizarra", "persona": "x", "nivel": "ver"}}, "").problema
    assert "no hay un plano" in revisar({"sistema": "drive", "accion": "compartir",
                                         "datos": {"persona": "a@b.com", "rol": "lector"}}, "").problema
    r = revisar({"sistema": "jira", "accion": "crear", "caja": "router",
                 "datos": {"proyecto": "AA", "tipo": "Tarea", "resumen": "x"}}, "")
    assert r.problema is None and r.caja is None


def test_dibujos_md_y_leer_destino(tmp_path):
    assert "Todavía no hay ninguno" in dibujos_md([])
    md = dibujos_md([{"nombre": "casa", "caras": ["plano"], "trazo": 'caja a: "A"'}])
    assert "## casa" in md and 'caja a: "A"' in md
    (tmp_path / "D.json").write_text('{"nombre": "mi  cocina", "cara": "pizarra"}')
    assert leer_destino(tmp_path / "D.json") == {"nombre": "mi-cocina", "cara": "plano"}
    (tmp_path / "D.json").write_text("[]")
    assert leer_destino(tmp_path / "D.json") is None and leer_destino(tmp_path / "nada.json") is None


# ------------------------------------------------------------------ lo que gastó

def test_cada_respuesta_dice_lo_que_gasto_y_el_dia_suma(en_vivo, tmp_path):  # noqa: F811
    taller, cliente = en_vivo
    taller.dibujos.dibujar("casa", "plano", CASA, "rita", "la casa")
    kiro = KiroQueCobra([{"RESPUESTA.md": "Ahí va.", "CAMBIOS.trazo": "cajita mal"}, {"CAMBIOS.trazo": 'caja nas: "NAS"'}],
                        [0.25, 0.1])
    aguja = CharlaDeLaAguja(cliente, kiro, "prueba", tmp_path / "charla", log=lambda t: None)
    taller.charlas.escribir("casa", "agregá el NAS", cara="plano")
    assert aguja.atender(aguja.siguiente(espera=0)) == "listo"
    gasto = taller.charlas.mensajes("casa")[-1].datos["gasto"]
    assert gasto["creditos"] == 0.35 and gasto["segundos"] >= 0          # las dos vueltas: pensar y corregir
    taller.charlas.escribir("", "hola")
    kiro2 = KiroQueCobra([{"RESPUESTA.md": "Hola."}], [0.05])
    CharlaDeLaAguja(cliente, kiro2, "prueba", tmp_path / "charla2", log=lambda t: None).correr(una_vez=True)
    hoy = cliente.json("GET", "/charla/general")["gasto_hoy"]
    assert hoy == {"creditos": 0.4, "respuestas": 2, "con_creditos": 2}


def test_sin_creditos_no_se_inventan(en_vivo, tmp_path):  # noqa: F811
    taller, cliente = en_vivo
    kiro = KiroDeMentira([{"RESPUESTA.md": "Hola."}])
    aguja = CharlaDeLaAguja(cliente, kiro, "prueba", tmp_path / "charla", log=lambda t: None)
    taller.charlas.escribir("casa", "hola")
    aguja.atender(aguja.siguiente(espera=0))
    assert taller.charlas.mensajes("casa")[-1].datos["gasto"]["creditos"] is None
    assert creditos_de({"credits": 0.5}) == 0.5 and creditos_de({"final_report": {"credits": 2}}) == 2.0
    assert creditos_de({"ok": True}) is None
