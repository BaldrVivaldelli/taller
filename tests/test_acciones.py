"""Las acciones de afuera: el taller las revisa, hace solo las permitidas y las deshace."""
import time

import pytest
from starlette.testclient import TestClient

from taller import acciones
from taller.acciones import Afuera, NoSePudo, revisar
from taller.aguja_charla import charla_md, pedido_md
from taller.puertas import Taller
from test_taller import TOKEN
from test_vidriera import GALLETA

AGUJA = {"Authorization": f"Bearer {TOKEN}"}
SITIO = "https://ejemplo.atlassian.net"
JUAN = "712020:0e1d2c3b-4a59-6877-8695-a4b3c2d1e0f9"
YO = "712020:f0e1d2c3-b4a5-9687-7869-5a4b3c2d1e0f"


class AtlassianDeMentira:
    """Lo justo del MCP de Atlassian: tarjetas, permisos de contenido y personas."""

    def __init__(self, jira=True):
        self.jira = jira
        self.llamadas: list[tuple[str, dict]] = []
        self.tarjetas = {"AA-7": {"summary": "Viejo", "description": "antes", "labels": [], "assignee": None}}
        self.permisos: dict[str, dict[str, str]] = {"9001": {YO: "update"}}
        self.estados = {"9001": "VIEW_RESTRICTED"}
        self.n = 40

    def conectado(self):
        return True

    def con_jira(self):
        return self.jira

    def sitio(self):
        return SITIO

    def _cloud(self):
        return "nube"

    def llamar(self, herramienta, **args):
        nombre = args.get("name", herramienta)
        entradas = args.get("inputs", args)
        self.llamadas.append((nombre, entradas))
        if "Jira" in nombre and not self.jira:
            raise Exception(f'el MCP de Atlassian respondió 403: Insufficient scope for "{nombre}". Re-authorize')
        if nombre == "atlassianUserInfo":
            return {"accountId": YO}
        if nombre == "createJiraIssue":
            self.n += 1
            clave = f"{entradas['projectKey']}-{self.n}"
            self.tarjetas[clave] = {"summary": entradas["summary"], "assignee": None}
            return {"issue": {"id": "100", "key": clave, "self": f"{SITIO}/rest/api/3/issue/100"}}
        if nombre == "getJiraIssue":
            return {"key": entradas["issueIdOrKey"], "fields": dict(self.tarjetas[entradas["issueIdOrKey"]])}
        if nombre == "editJiraIssue":
            self.tarjetas[entradas["issueIdOrKey"]].update(entradas["fields"])
            return {"key": entradas["issueIdOrKey"]}
        if nombre in ("lookupJiraAccountId", "listJiraIssueAssignableUsers"):
            gente = [{"accountId": JUAN, "displayName": "Juan Pérez", "emailAddress": "juan@example.com", "active": True},
                     {"accountId": "712020:ffff", "displayName": "Juana Paz", "active": True}]
            q = entradas["query"].lower()
            return {"users": [g for g in gente if q in g["displayName"].lower() or q in g.get("emailAddress", "")]}
        if nombre == "searchConfluence":            # la búsqueda de personas de Confluence (CQL type = user)
            assert entradas["cql"].startswith("type = user")
            return {"results": [{"user": {"accountId": JUAN, "displayName": "Juan Pérez", "accountType": "atlassian",
                                          "email": "juan@example.com"}}]}
        if nombre == "getConfluenceContentPermissions":
            quien = entradas["principal-id"]
            op = self.permisos.get(entradas["contentId"], {}).get(quien)
            return {"results": [{"operation": op, "principal": {"principalType": "user", "principalId": quien}}]
                    if op else [], "_links": {}}
        if nombre == "addConfluenceContentPermissions":
            for g in entradas["permissions"]:
                for p in g["principals"]:
                    self.permisos.setdefault(entradas["contentId"], {})[p["principalId"]] = g["operation"]
            return {}
        if nombre == "removeConfluenceContentPermissions":
            self.permisos.get(entradas["contentId"], {}).pop(entradas["principal-id"], None)
            return {}
        if nombre == "getConfluenceContentRestrictionState":
            return {"state": self.estados[entradas["contentId"]]}
        if nombre == "setConfluenceContentRestrictionState":
            self.estados[entradas["contentId"]] = entradas["state"]
            return {}
        if nombre in ("createJiraIssueRemoteIssueLink", "addOrEditJiraIssueComment"):
            return {"id": "1"}
        raise AssertionError(f"el taller llamó a algo que no debía: {nombre}")

    def nombres(self):
        return [n for n, _ in self.llamadas]


class DriveDeMentira:
    def __init__(self):
        self.permisos: dict[str, dict] = {}
        self.n = 0

    def conectado(self):
        return True

    def permiso_de(self, archivo, email):
        return next(({"id": i, "role": p["role"]} for i, p in self.permisos.items() if p["email"] == email), None)

    def compartir(self, archivo, email, rol):
        self.n += 1
        self.permisos[f"p{self.n}"] = {"email": email, "role": rol}
        return {"id": f"p{self.n}", "role": rol}

    def cambiar_permiso(self, archivo, permiso, rol):
        self.permisos[permiso]["role"] = rol

    def sacar_permiso(self, archivo, permiso):
        self.permisos.pop(permiso)


CASA = 'caja laptop: "Laptop"\ncaja router: "Router"\nflecha laptop -> router'


@pytest.fixture
def taller(tmp_path):
    t = Taller(tmp_path / "taller", TOKEN, "https://taller.example", ["taller.example"])
    t.confluence, t.drive = AtlassianDeMentira(), DriveDeMentira()
    t.dibujos.dibujar("casa", "plano", CASA, "rita", "la casa")
    with t.mesa._lock:          # la pizarra y el plano en Drive, como si ya estuvieran puestos
        t.mesa._db.execute("insert into en_confluence (nombre, pizarra, url, donde, titulo, privada, estado, fecha) "
                           "values ('casa', '9001', ?, '', 'casa', 1, 'al día', 0)", (f"{SITIO}/wiki/x/9001",))
        t.mesa._db.execute("insert into en_drive (nombre, archivo, estado, fecha) values ('casa', 'f1', 'al día', 0)")
        t.mesa._db.commit()
    return t


@pytest.fixture
def c(taller):
    with TestClient(taller.app(), base_url="http://127.0.0.1:8095") as cliente:
        yield cliente


PROPUESTA = [
    {"sistema": "jira", "accion": "crear", "caja": "router", "que": "la historia del router",
     "datos": {"proyecto": "aa", "tipo": "Historia", "resumen": "Alta del router", "descripcion": "Con *wifi*."},
     "por_que": "sale de la caja router"},
    {"sistema": "confluence", "accion": "acceso", "que": "Juan edita la pizarra",
     "datos": {"pagina": "pizarra", "persona": "juan@example.com", "nivel": "editar"}},
    {"sistema": "drive", "accion": "compartir", "que": "compartirlo con Juan",
     "datos": {"persona": "juan@example.com", "rol": "lector"}},
    {"sistema": "jira", "accion": "rol", "que": "hacer admin a Juan", "datos": {"proyecto": "AA"}},
]


def proponer(c, taller, propuesta=PROPUESTA):
    m = c.post("/charla/de/casa", json={"texto": "haceme la historia y dale acceso a Juan", "cara": "plano"},
               headers=GALLETA).json()
    c.get("/charla/siguiente?aguja=a1&puede=kiro-cli&espera=0", headers=AGUJA)
    r = c.post(f"/charla/turnos/{m['id']}/mensaje", headers=AGUJA,
               json={"tipo": "acciones", "texto": "Para esto hay que hacer algo afuera:",
                     "datos": {"acciones": propuesta}})
    assert r.status_code == 200
    return r.json()


def esperar(c, id, hasta=lambda a: a["estado"] not in ("haciendo", "deshaciendo")):
    for _ in range(200):
        m = next(x for x in c.get("/charla/de/casa", headers=GALLETA).json()["mensajes"] if x["id"] == id)
        if all(hasta(a) for a in m["datos"]["acciones"]):
            return m
        time.sleep(0.02)
    raise AssertionError("las acciones no terminaron")


# ------------------------------------------------------------------ revisar

def test_revisar_cuenta_cada_accion_con_las_palabras_del_taller():
    r = revisar(PROPUESTA[0], "casa", {"router": "caja"})
    assert r.problema is None and r.datos["proyecto"] == "AA"
    assert r.describe == "Crear Historia en AA: «Alta del router», enganchada a la caja «router»"
    assert r.detalle == "Con *wifi*." and r.se_deshace is False
    assert revisar(PROPUESTA[1], "casa").describe == "juan@example.com puede editar la pizarra de «casa»"
    assert revisar(PROPUESTA[2], "casa").describe == "Compartir el plano de «casa» en Drive con juan@example.com (lector)"


@pytest.mark.parametrize("propuesta, problema", [
    ({"sistema": "jira", "accion": "crear", "datos": {"proyecto": "AA", "tipo": "Historia", "resumen": "x"},
      "caja": "nada"}, "no hay ninguna caja «nada»"),
    ({"sistema": "jira", "accion": "crear", "datos": {"tipo": "Historia", "resumen": "x"}}, "falta el proyecto"),
    ({"sistema": "jira", "accion": "rol", "datos": {}}, "configuración del proyecto"),
    ({"sistema": "jira", "accion": "editar", "datos": {"clave": "AA-1"}}, "no dice qué cambiar"),
    ({"sistema": "jira", "accion": "asignar", "datos": {"clave": "nada", "persona": "x"}}, "no es la clave"),
    ({"sistema": "confluence", "accion": "acceso", "datos": {"persona": "x", "nivel": "admin"}}, "ver, editar o quitar"),
    ({"sistema": "confluence", "accion": "acceso", "datos": {"pagina": "mi página", "persona": "x", "nivel": "ver"}},
     "con su link"),
    ({"sistema": "drive", "accion": "compartir", "datos": {"persona": "Juan", "rol": "lector"}}, "con un email"),
    ({"sistema": "slack", "accion": "mandar", "datos": {}}, "no sabe hacer cosas en «slack»"),
])
def test_lo_que_no_se_puede_hacer_asi_queda_con_su_porque(propuesta, problema):
    r = revisar(propuesta, "casa", {"router": "caja"})
    assert problema in r.problema and r.publica()["estado"] == "imposible"


# ------------------------------------------------------------------ permitir

def test_solo_se_hace_lo_marcado_y_la_tarjeta_queda_enganchada_a_su_caja(taller, c):
    m = proponer(c, taller)
    estados = [a["estado"] for a in m["datos"]["acciones"]]
    assert estados == ["propuesta", "propuesta", "propuesta", "imposible"] and m["estado"] == "propuesta"
    r = c.post(f"/charla/acciones/{m['id']}/permitir", json={"indices": [0, 1, 3]}, headers=GALLETA)
    assert r.status_code == 200 and r.json()["estado"] == "decidida"
    hecho = esperar(c, m["id"])
    a = hecho["datos"]["acciones"]
    assert [x["estado"] for x in a] == ["hecha", "hecha", "no", "imposible"]     # Drive no estaba marcada
    assert a[0]["resultado"]["clave"] == "AA-41" and a[0]["resultado"]["url"] == f"{SITIO}/browse/AA-41"
    assert a[0]["resultado"]["caja"] == "router" and a[0]["resultado"]["pizarra"] is True
    assert a[1]["resultado"]["texto"] == "Juan Pérez: sin acceso propio → puede editar en la pizarra de «casa»"
    assert a[0]["se_puede_deshacer"] is False and a[1]["se_puede_deshacer"] is True
    assert not any(k.startswith("_") for x in a for k in x)                      # lo privado no sale
    gc = taller.confluence
    assert gc.permisos["9001"][JUAN] == "update" and taller.drive.permisos == {}
    crear = next(e for n, e in gc.llamadas if n == "createJiraIssue")
    assert crear["projectKey"] == "AA" and crear["summary"] == "Alta del router" and crear["issueType"] == "Historia"
    # la tarjeta, enganchada a su caja en las dos caras
    for cara in ("plano", "croquis"):
        assert taller.dibujos.modelo("casa", cara).piezas["router"].vinculo == f"{SITIO}/browse/AA-41"
    assert taller.dibujos.ultima("casa", "plano").autor == "taller (permiso)"
    # una propuesta se decide una vez
    assert c.post(f"/charla/acciones/{m['id']}/permitir", json={"indices": [2]}, headers=GALLETA).status_code == 409
    assert c.post(f"/charla/acciones/{m['id']}/permitir", json={"indices": [2]},
                  headers={**GALLETA, "Origin": "https://otro.sitio"}).status_code == 403


def test_deshacer_vuelve_el_acceso_a_como_estaba(taller, c):
    m = proponer(c, taller)
    c.post(f"/charla/acciones/{m['id']}/permitir", json={"indices": [1, 2]}, headers=GALLETA)
    esperar(c, m["id"])
    assert taller.drive.permisos == {"p1": {"email": "juan@example.com", "role": "reader"}}
    assert c.post(f"/charla/acciones/{m['id']}/1/deshacer", headers=GALLETA).status_code == 200
    assert c.post(f"/charla/acciones/{m['id']}/2/deshacer", headers=GALLETA).status_code == 200
    a = esperar(c, m["id"])["datos"]["acciones"]
    assert [x["estado"] for x in a[1:3]] == ["deshecha", "deshecha"]
    assert JUAN not in taller.confluence.permisos["9001"] and taller.drive.permisos == {}
    assert c.post(f"/charla/acciones/{m['id']}/1/deshacer", headers=GALLETA).status_code == 409   # ya está
    assert c.post(f"/charla/acciones/{m['id']}/0/deshacer", headers=GALLETA).status_code == 409   # no se hizo


def test_no_deja_todo_sin_hacer(taller, c):
    m = proponer(c, taller)
    r = c.post(f"/charla/acciones/{m['id']}/no", headers=GALLETA).json()
    assert [a["estado"] for a in r["datos"]["acciones"]] == ["no", "no", "no", "imposible"]
    assert taller.confluence.llamadas == [] and r["estado"] == "decidida"


def test_sin_el_permiso_de_jira_falla_con_como_arreglarlo_y_lo_demas_se_hace(taller, c):
    taller.confluence.jira = False
    m = proponer(c, taller)
    d = c.get("/charla/de/casa", headers=GALLETA).json()["afuera"]
    assert d["jira"] is False and d["confluence"] is True and "taller atlassian conectar" in d["problemas"]["jira"]
    c.post(f"/charla/acciones/{m['id']}/permitir", json={"indices": [0, 1]}, headers=GALLETA)
    a = esperar(c, m["id"])["datos"]["acciones"]
    assert a[0]["estado"] == "falló" and "taller atlassian conectar" in a[0]["error"]
    assert a[1]["estado"] == "hecha"          # la persona se busca entre los usuarios de Confluence… o falla claro
    assert "createJiraIssue" not in taller.confluence.nombres()


def test_una_persona_ambigua_no_se_adivina(taller):
    afuera = Afuera(taller)
    with pytest.raises(NoSePudo, match="2 personas"):
        afuera.cuenta("ju")
    assert afuera.cuenta("juan@example.com") == (JUAN, "Juan Pérez")
    assert afuera.cuenta("yo") == (YO, "vos")


def test_editar_y_asignar_se_deshacen(taller, c):
    m = proponer(c, taller, [
        {"sistema": "jira", "accion": "editar", "que": "renombrar", "datos": {"clave": "AA-7", "resumen": "Nuevo"}},
        {"sistema": "jira", "accion": "asignar", "que": "a Juan", "datos": {"clave": "AA-7", "persona": "Juan Pérez"}},
        {"sistema": "confluence", "accion": "restringir", "que": "abrirla",
         "datos": {"pagina": "pizarra", "estado": "solo-ver"}}])
    c.post(f"/charla/acciones/{m['id']}/permitir", json={"indices": [0, 1, 2]}, headers=GALLETA)
    a = esperar(c, m["id"])["datos"]["acciones"]
    assert [x["estado"] for x in a] == ["hecha", "hecha", "hecha"]
    gc = taller.confluence
    assert gc.tarjetas["AA-7"]["summary"] == "Nuevo" and gc.tarjetas["AA-7"]["assignee"] == {"accountId": JUAN}
    assert gc.estados["9001"] == "EDIT_RESTRICTED"
    for i in (0, 1, 2):
        c.post(f"/charla/acciones/{m['id']}/{i}/deshacer", headers=GALLETA)
    esperar(c, m["id"])
    assert gc.tarjetas["AA-7"]["summary"] == "Viejo" and gc.tarjetas["AA-7"]["assignee"] is None
    assert gc.estados["9001"] == "VIEW_RESTRICTED"


# ------------------------------------------------------------------ corregir, y lo que ve Kiro

def test_corregir_deja_la_propuesta_sin_hacer_y_kiro_ve_que_corregir(taller, c):
    m = proponer(c, taller)
    r = c.post("/charla/de/casa", json={"texto": "el proyecto es BB", "corrige": m["id"]}, headers=GALLETA)
    assert r.status_code == 200 and r.json()["datos"]["corrige"] == m["id"]
    p = next(x for x in c.get("/charla/de/casa", headers=GALLETA).json()["mensajes"] if x["id"] == m["id"])
    assert p["estado"] == "corregida" and [a["estado"] for a in p["datos"]["acciones"]][:3] == ["no", "no", "no"]
    assert c.post(f"/charla/acciones/{m['id']}/permitir", json={"indices": [0]}, headers=GALLETA).status_code == 409
    e = c.get("/charla/siguiente?aguja=a1&puede=kiro-cli&espera=0", headers=AGUJA).json()
    assert "Crear Historia en AA" in pedido_md(e) and "corrijas" in pedido_md(e)
    assert "las acciones que el taller sabe hacer" in e["acciones"].lower()
    assert e["afuera"]["pizarra"] == f"{SITIO}/wiki/x/9001" and e["afuera"]["jira"] is True
    md = charla_md("casa", e["historia"])
    assert "Crear Historia en AA" in md and "Rita no la permitió" in md and "pidió corregirlas" in md


def test_kiro_ve_como_termino_cada_accion(taller, c):
    m = proponer(c, taller)
    c.post(f"/charla/acciones/{m['id']}/permitir", json={"indices": [0]}, headers=GALLETA)
    esperar(c, m["id"])
    c.post("/charla/de/casa", json={"texto": "¿y ahora?"}, headers=GALLETA)
    e = c.get("/charla/siguiente?aguja=a1&puede=kiro-cli&espera=0", headers=AGUJA).json()
    md = charla_md("casa", e["historia"])
    assert f"hecha: Creé AA-41 ({SITIO}/browse/AA-41)" in md
    assert "no se podía hacer así" in md
    assert f"vínculo {SITIO}/browse/AA-41" in e["trazo"]
