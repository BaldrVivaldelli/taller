"""Las acciones de afuera: lo que Baldr propone y la persona permite.

Kiro piensa la charla con archivos y nunca tiene en la mano nada que escriba
afuera. Lo que haga falta en Jira, Confluence o Drive lo propone como una lista
de acciones (ACCIONES.json). El taller:

1. **Revisa** cada una contra lo que sabe hacer (el catálogo de abajo): los
   datos que faltan, los que no tienen forma, la caja del dibujo que no existe.
   Lo que no sabe hacer queda a la vista, pero sin casilla.
2. **La cuenta con sus palabras**, armadas desde los datos que se van a usar
   («Crear Historia en AA: "Alta del router"»), no desde lo que escribió Kiro:
   lo que se aprueba es literalmente lo que se ejecuta.
3. **Hace solo las marcadas**, cuando la persona toca «Permitir», con sus propias
   llaves: la de Atlassian (`confluence.py`, el MCP de Atlassian) y la de Drive.
   Antes de cambiar un acceso o una tarjeta anota cómo estaba, para que
   «Deshacer» lo vuelva atrás. Nunca hay un «permitir siempre».

Una tarjeta creada con una `caja` queda enganchada a esa caja del dibujo como
vínculo (se ve en el croquis y en el plano); la próxima vez Kiro la ve en el
trazo y propone cambiar esa tarjeta en vez de crear otra.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Callable

from .ajustes import FIRMA, con_nombre

CLAVE_PROYECTO = re.compile(r"^[A-Z][A-Z0-9_]{1,19}$")
CLAVE_TARJETA = re.compile(r"^[A-Z][A-Z0-9_]{1,19}-\d{1,9}$")
EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
CUENTA = re.compile(r"^(?:[0-9a-f]{24}|\d{6}:[0-9a-f-]{36})$")      # un accountId de Atlassian
CONTENIDO = re.compile(r"/(?:pages|whiteboard|folder|database|blog|embed)/(?:[^/]+/)?(\d+)")
YO = ("yo", "me", FIRMA, "a mí", "a mi")

NIVELES = {"ver": "read", "editar": "update", "quitar": None}
ESTADOS = {"abierta": "OPEN", "solo-ver": "EDIT_RESTRICTED", "privada": "VIEW_RESTRICTED"}
QUE_ESTADO = {"OPEN": "la edita cualquiera del espacio",
              "EDIT_RESTRICTED": "la ve cualquiera del espacio y la editan solo los elegidos",
              "VIEW_RESTRICTED": "la ven y la editan solo los elegidos"}
ROLES = {"lector": "reader", "comentador": "commenter", "editor": "writer"}
QUE_NIVEL = {"read": "puede ver", "update": "puede editar", None: "sin acceso propio"}

SISTEMAS = ("jira", "confluence", "drive")
MAX_TEXTO = 30000

# lo que Kiro lee (ACCIONES-POSIBLES.md) para proponer acciones que el taller sepa hacer
CATALOGO = con_nombre("""# Las acciones que el taller sabe hacer

Lo de afuera no lo hacés vos: lo proponés en ACCIONES.json y @persona lo aprueba en la página. El taller hace
exactamente lo que dicen los `datos`, así que tienen que estar completos. Si te falta un dato (el proyecto de
Jira, quién es la persona, qué nivel de acceso), preguntalo con PREGUNTA.json en vez de inventarlo.

Cada acción es un objeto:

    {"sistema": "...", "accion": "...", "datos": {...}, "que": "en una línea, para @persona",
     "por_que": "por qué hace falta", "caja": "nombre-de-la-caja (opcional, solo para jira crear)"}

## Jira

- `crear`: una tarjeta nueva.
  `datos`: `proyecto` (la clave, como `AA`), `tipo` (`Historia`, `Tarea`, `Error`, `Epic`… como se llame en ese
  proyecto), `resumen` (el título), `descripcion` (markdown, opcional), `padre` (la clave de la épica o tarjeta
  madre, opcional), `etiquetas` (lista, opcional).
  Con `caja`, la tarjeta queda enganchada a esa caja del dibujo (un vínculo que se ve en el croquis y el plano).
- `editar`: cambiar una tarjeta que ya existe. `datos`: `clave` (como `AA-41`) y lo que cambia: `resumen`,
  `descripcion`, `etiquetas`.
- `asignar`: `datos`: `clave` y `persona` (nombre o email; `yo` es @persona; `nadie` la deja sin asignar).
- `comentar`: `datos`: `clave` y `texto` (markdown).

Si una caja de DIBUJO.trazo ya tiene `vínculo` a una tarjeta, esa caja ya tiene su tarjeta: proponé `editar` esa
clave en vez de `crear` otra.
Los roles de un proyecto de Jira no se pueden manejar desde el taller: decilo y que @persona lo haga a mano.

## Confluence

- `acceso`: quién puede ver o editar una página o pizarra. `datos`: `pagina` (`pizarra` = la pizarra de este
  dibujo, o el link de una página), `persona` (nombre o email), `nivel`: `ver`, `editar` o `quitar` (le saca el
  acceso propio).
- `restringir`: quién puede entrar en general. `datos`: `pagina` y `estado`: `abierta` (la edita cualquiera del
  espacio), `solo-ver` (la ve cualquiera del espacio, la editan los elegidos) o `privada` (solo los elegidos).

## Drive

- `compartir`: el plano de este dibujo en Drive. `datos`: `persona` (el email) y `rol`: `lector`, `comentador`
  o `editor`.
- `dejar`: dejar de compartirlo con alguien. `datos`: `persona` (el email).
""")


class NoSePudo(Exception):
    """La acción no se hizo (o no se deshizo): el porqué, para mostrárselo a la persona."""


# ==================================================================== revisar


@dataclass
class Revisada:
    sistema: str
    accion: str
    datos: dict
    que: str                         # lo que escribió Kiro
    por_que: str
    caja: str | None
    describe: str = ""               # lo que se va a hacer, en palabras del taller
    detalle: str = ""                # lo largo (una descripción de tarjeta), para desplegar
    se_deshace: bool = False
    problema: str | None = None      # por qué no se puede hacer (sin casilla)
    estado: str = "propuesta"        # propuesta | haciendo | hecha | falló | no | deshecha | imposible
    resultado: dict = field(default_factory=dict)
    error: str | None = None

    def publica(self) -> dict:
        d = {k: v for k, v in self.__dict__.items()}
        if self.problema:
            d["estado"] = "imposible"
        return d


def _texto(d: dict, clave: str, maximo: int = 255) -> str:
    v = d.get(clave)
    return " ".join(str(v).split())[:maximo] if v is not None else ""


def _largo(d: dict, clave: str) -> str:
    v = d.get(clave)
    return str(v).strip()[:MAX_TEXTO] if v is not None else ""


def _etiquetas(v) -> list[str]:
    if isinstance(v, str):
        v = v.split(",")
    if not isinstance(v, list):
        return []
    return [re.sub(r"\s+", "-", str(x).strip())[:100] for x in v if str(x).strip()][:20]


def _pagina(v: str) -> str:
    v = (v or "").strip()
    if v.lower() in ("pizarra", "la pizarra", ""):
        return "pizarra"
    return v


def que_pagina(pagina: str, dibujo: str) -> str:
    return f"la pizarra de «{dibujo}»" if pagina == "pizarra" else pagina


def revisar(propuesta: dict, dibujo: str, piezas: dict[str, str] | None = None) -> Revisada:
    """Una acción de Kiro, revisada: con sus datos limpios, contada con palabras del
    taller, y con `problema` si no se puede hacer así. `piezas` = nombre → tipo."""
    sistema = str(propuesta.get("sistema", "")).strip().lower()[:20]
    accion = str(propuesta.get("accion", "")).strip().lower()[:40]
    datos = propuesta.get("datos") if isinstance(propuesta.get("datos"), dict) else {}
    caja = str(propuesta.get("caja") or datos.get("caja") or "").strip() or None
    r = Revisada(sistema, accion, {}, str(propuesta.get("que", "")).strip()[:300],
                 str(propuesta.get("por_que", "")).strip()[:500], caja)

    def falta(que: str) -> Revisada:
        r.problema = que
        r.describe = r.describe or r.que or f"{sistema} {accion}"
        return r

    if sistema not in SISTEMAS:
        return falta(f"el taller no sabe hacer cosas en «{sistema or '?'}»: hacelo a mano")
    if not dibujo:                       # la charla general: no hay pizarra, ni plano en Drive, ni cajas
        if sistema == "drive":
            r.describe = r.que or "Compartir en Drive"
            return falta("en la charla general no hay un plano para compartir: pedilo en la charla del dibujo")
        if caja:
            r.caja = caja = None
    clave = _texto(datos, "clave", 40).upper()

    if sistema == "jira":
        if accion in ("rol", "roles", "permisos", "acceso"):
            return falta("los roles y permisos de un proyecto de Jira no se manejan desde el taller "
                         "(Atlassian no lo deja por esta vía): se hacen en la configuración del proyecto")
        if accion == "crear":
            proyecto = _texto(datos, "proyecto", 20).upper()
            tipo, resumen = _texto(datos, "tipo", 60), _texto(datos, "resumen")
            padre = _texto(datos, "padre", 40).upper()
            r.datos = {"proyecto": proyecto, "tipo": tipo, "resumen": resumen,
                       "descripcion": _largo(datos, "descripcion"), "padre": padre,
                       "etiquetas": _etiquetas(datos.get("etiquetas"))}
            r.describe = f"Crear {tipo or 'una tarjeta'} en {proyecto or '?'}: «{resumen}»" + \
                (f", hija de {padre}" if padre else "") + (f", enganchada a la caja «{caja}»" if caja else "")
            r.detalle = r.datos["descripcion"]
            if not CLAVE_PROYECTO.match(proyecto):
                return falta("falta el proyecto de Jira (su clave, como AA)")
            if not tipo:
                return falta("falta el tipo de tarjeta (Historia, Tarea, Error…)")
            if not resumen:
                return falta("falta el título de la tarjeta")
            if padre and not CLAVE_TARJETA.match(padre):
                return falta(f"«{padre}» no es la clave de una tarjeta")
            if caja and piezas is not None and caja not in piezas:
                return falta(f"no hay ninguna caja «{caja}» en el dibujo para engancharle la tarjeta")
            return r
        if not CLAVE_TARJETA.match(clave):
            r.describe = r.que or f"{accion} en Jira"
            return falta(f"falta la clave de la tarjeta (como AA-41)" if not clave else f"«{clave}» no es la clave de una tarjeta")
        if accion == "editar":
            cambios = {}
            if datos.get("resumen") is not None:
                cambios["resumen"] = _texto(datos, "resumen")
            if datos.get("descripcion") is not None:
                cambios["descripcion"] = _largo(datos, "descripcion")
            if datos.get("etiquetas") is not None:
                cambios["etiquetas"] = _etiquetas(datos.get("etiquetas"))
            r.datos = {"clave": clave, **cambios}
            partes = []
            if "resumen" in cambios:
                partes.append(f"el título a «{cambios['resumen']}»")
            if "descripcion" in cambios:
                partes.append("la descripción")
            if "etiquetas" in cambios:
                partes.append("las etiquetas a " + (", ".join(cambios["etiquetas"]) or "ninguna"))
            r.describe = f"Cambiar en {clave} " + " y ".join(partes) if partes else f"Cambiar {clave}"
            r.detalle = cambios.get("descripcion", "")
            r.se_deshace = True
            if not cambios or ("resumen" in cambios and not cambios["resumen"]):
                return falta("no dice qué cambiar (resumen, descripción o etiquetas)")
            return r
        if accion == "asignar":
            persona = _texto(datos, "persona", 120)
            r.datos = {"clave": clave, "persona": persona}
            r.describe = f"Dejar {clave} sin asignar" if persona.lower() in ("nadie", "ninguno") else \
                f"Asignar {clave} a {'vos' if persona.lower() in YO else persona}"
            r.se_deshace = True
            return falta("falta a quién asignarla") if not persona else r
        if accion == "comentar":
            texto = _largo(datos, "texto")
            r.datos = {"clave": clave, "texto": texto}
            r.describe = f"Comentar en {clave}: «{' '.join(texto.split())[:140]}{'…' if len(texto) > 140 else ''}»"
            r.detalle = texto if len(texto) > 140 else ""
            return falta("el comentario está vacío") if not texto else r
        return falta(f"el taller no sabe «{accion}» en Jira (sabe crear, editar, asignar y comentar)")

    if sistema == "confluence":
        pagina = _pagina(str(datos.get("pagina", "")))
        if accion == "acceso":
            persona, nivel = _texto(datos, "persona", 120), _texto(datos, "nivel", 20).lower()
            r.datos = {"pagina": pagina, "persona": persona, "nivel": nivel}
            quien = "vos" if persona.lower() in YO else persona
            r.describe = {"ver": f"{quien} puede ver {que_pagina(pagina, dibujo)}",
                          "editar": f"{quien} puede editar {que_pagina(pagina, dibujo)}",
                          "quitar": f"{quien} deja de tener acceso propio a {que_pagina(pagina, dibujo)}"
                          }.get(nivel, f"Acceso de {quien} a {que_pagina(pagina, dibujo)}")
            r.se_deshace = True
            if not persona:
                return falta("falta a quién darle el acceso")
            if nivel not in NIVELES:
                return falta("el nivel es ver, editar o quitar")
            if pagina != "pizarra" and not (CONTENIDO.search(pagina) or pagina.isdigit()):
                return falta("la página va como «pizarra» o con su link de Confluence")
            if pagina == "pizarra" and not dibujo:
                return falta("en la charla general la página va con su link de Confluence")
            return r
        if accion == "restringir":
            estado = _texto(datos, "estado", 20).lower()
            r.datos = {"pagina": pagina, "estado": estado}
            r.describe = (f"{que_pagina(pagina, dibujo)[0].upper()}{que_pagina(pagina, dibujo)[1:]}: "
                          f"{QUE_ESTADO.get(ESTADOS.get(estado, ''), estado)}")
            r.se_deshace = True
            if estado not in ESTADOS:
                return falta("el estado es abierta, solo-ver o privada")
            if pagina != "pizarra" and not (CONTENIDO.search(pagina) or pagina.isdigit()):
                return falta("la página va como «pizarra» o con su link de Confluence")
            if pagina == "pizarra" and not dibujo:
                return falta("en la charla general la página va con su link de Confluence")
            return r
        return falta(f"el taller no sabe «{accion}» en Confluence (sabe acceso y restringir)")

    # drive
    persona = _texto(datos, "persona", 200)
    if accion == "compartir":
        rol = _texto(datos, "rol", 20).lower()
        r.datos = {"persona": persona, "rol": rol}
        r.describe = f"Compartir el plano de «{dibujo}» en Drive con {persona} ({rol or '?'})"
        r.se_deshace = True
        if not EMAIL.match(persona):
            return falta("en Drive se comparte con un email")
        if rol not in ROLES:
            return falta("el rol es lector, comentador o editor")
        return r
    if accion in ("dejar", "dejar_de_compartir", "descompartir"):
        r.accion = "dejar"
        r.datos = {"persona": persona}
        r.describe = f"Dejar de compartir el plano de «{dibujo}» en Drive con {persona}"
        r.se_deshace = True
        return falta("en Drive se deja de compartir con un email") if not EMAIL.match(persona) else r
    return falta(f"el taller no sabe «{accion}» en Drive (sabe compartir y dejar)")


# ==================================================================== hacer


def _buscar(x, que: Callable[[dict], bool]) -> list[dict]:
    """Todos los diccionarios (a cualquier profundidad) que cumplen `que`."""
    fuera = []
    if isinstance(x, dict):
        if que(x):
            fuera.append(x)
        for v in x.values():
            fuera += _buscar(v, que)
    elif isinstance(x, list):
        for v in x:
            fuera += _buscar(v, que)
    return fuera


def _clave_creada(r) -> str | None:
    for d in _buscar(r, lambda d: isinstance(d.get("key"), str) and CLAVE_TARJETA.match(d["key"] or "")):
        return d["key"]
    m = re.search(r"\b([A-Z][A-Z0-9_]{1,19}-\d{1,9})\b", json.dumps(r))
    return m.group(1) if m else None


def falta_alcance(error: Exception) -> bool:
    return "insufficient scope" in str(error).lower() or "re-authorize" in str(error).lower()


class Afuera:
    """Hace (y deshace) las acciones aprobadas, con las llaves del taller."""

    RECONECTAR = ("hace falta reconectar Atlassian para Jira (una vez): en la laptop, "
                  "`taller atlassian conectar`{bolsillo}")

    def __init__(self, taller):
        self.taller = taller

    # ------------------------------------------------------------ lo que hay

    @property
    def confluence(self):
        return self.taller.confluence

    def bolsillo(self) -> bool:
        return getattr(self.taller, "bolsillo", None) is not None

    def estado(self) -> dict:
        """Qué sistemas se pueden usar ahora (para la página y para Kiro)."""
        c = self.confluence
        atlassian = c.conectado()
        jira = atlassian and c.con_jira()
        drive = self.taller.drive.conectado()
        problemas = {}
        sufijo = " --bolsillo" if self.bolsillo() else ""
        if not atlassian:
            problemas["confluence"] = problemas["jira"] = (
                f"Atlassian no está conectado{' en el bolsillo' if self.bolsillo() else ''}: en la laptop, "
                f"`taller atlassian conectar{sufijo}`")
        elif not jira:
            problemas["jira"] = self.RECONECTAR.format(bolsillo=sufijo)
        if not drive:
            problemas["drive"] = "Drive no está conectado: se conecta desde la página de Drive del taller"
        return {"jira": jira, "confluence": atlassian, "drive": drive, "problemas": problemas}

    def _atl(self, nivel: str, operacion: str, **entradas):
        """Una operación descubierta del MCP de Atlassian (executeRead/Write/Destructive)."""
        try:
            return self.confluence.llamar(nivel, name=operacion, cloudId=self.confluence._cloud(), inputs=entradas)
        except Exception as e:
            if falta_alcance(e):
                raise NoSePudo(self.RECONECTAR.format(bolsillo=" --bolsillo" if self.bolsillo() else "")) from e
            raise

    def _herramienta(self, nombre: str, **args):
        try:
            return self.confluence.llamar(nombre, cloudId=self.confluence._cloud(), **args)
        except Exception as e:
            if falta_alcance(e):
                raise NoSePudo(self.RECONECTAR.format(bolsillo=" --bolsillo" if self.bolsillo() else "")) from e
            raise

    def _link_de_tarjeta(self, clave: str) -> str:
        return f"{self.confluence.sitio().rstrip('/')}/browse/{clave}"

    # ------------------------------------------------------------ personas

    def cuenta(self, persona: str, tarjeta: str | None = None) -> tuple[str, str]:
        """(accountId, nombre) de alguien, por nombre o email. Si hay más de uno, no adivina."""
        persona = persona.strip()
        if persona.lower() in YO:
            yo = self.confluence.llamar("atlassianUserInfo")
            return yo.get("accountId") or yo.get("account_id"), "vos"
        if CUENTA.match(persona):
            return persona, persona
        candidatos: list[dict] = []
        try:
            if tarjeta:
                r = self._atl("executeRead", "listJiraIssueAssignableUsers", issueKey=tarjeta, query=persona)
            else:
                r = self._atl("executeRead", "lookupJiraAccountId", query=persona, maxResults=10)
            candidatos = _buscar(r, lambda d: bool(d.get("accountId")))
        except NoSePudo:
            if tarjeta:
                raise
            # sin Jira: la búsqueda de personas de Confluence
            texto = persona.replace('"', " ")
            r = self.confluence.llamar("searchConfluence", cloudId=self.confluence._cloud(), limit=10,
                                       cql=f'type = user AND user.fullname ~ "{texto}"')
            candidatos = _buscar(r, lambda d: bool(d.get("accountId")))
        unicos: dict[str, dict] = {}
        for c in candidatos:
            if c.get("active", True) is not False and c.get("accountType", "atlassian") in ("atlassian", None, ""):
                unicos.setdefault(c["accountId"], c)
        nombre = lambda c: c.get("displayName") or c.get("publicName") or c.get("name") or c["accountId"]  # noqa: E731
        exactos = [c for c in unicos.values() if persona.lower() in
                   ((c.get("emailAddress") or c.get("email") or "").lower(), nombre(c).lower())]
        elegidos = exactos or list(unicos.values())
        if not elegidos:
            raise NoSePudo(f"no encontré a «{persona}» en Atlassian")
        if len(elegidos) > 1:
            raise NoSePudo(f"hay {len(elegidos)} personas que coinciden con «{persona}» ("
                           + ", ".join(nombre(c) for c in elegidos[:5]) + "): decime cuál, mejor con su email")
        return elegidos[0]["accountId"], nombre(elegidos[0])

    def _contenido(self, pagina: str, dibujo: str) -> str:
        if pagina == "pizarra":
            if not dibujo:
                raise NoSePudo("en la charla general la página va con su link")
            e = self.taller.pizarras.estado(dibujo)
            if e is None or not e.pizarra:
                raise NoSePudo(f"«{dibujo}» todavía no está en Confluence: primero ponelo como pizarra")
            return e.pizarra
        if pagina.isdigit():
            return pagina
        m = CONTENIDO.search(pagina)
        if not m:
            raise NoSePudo(f"no entiendo qué página es {pagina}")
        return m.group(1)

    def _archivo_drive(self, dibujo: str) -> str:
        e = self.taller.replica.estado(dibujo)
        if e is None or not e.archivo:
            raise NoSePudo(f"el plano de «{dibujo}» no está en Drive: primero ponelo en Drive")
        return e.archivo

    # ------------------------------------------------------------ hacer

    def hacer(self, a: dict, dibujo: str) -> tuple[dict, dict | None]:
        """Hace una acción revisada. Devuelve (resultado para mostrar, cómo deshacerla o None)."""
        if a.get("problema"):
            raise NoSePudo(a["problema"])
        sistema, accion, d = a["sistema"], a["accion"], a["datos"]
        disponible = self.estado()
        if not disponible[sistema]:
            raise NoSePudo(disponible["problemas"][sistema])
        return getattr(self, f"_{sistema}_{accion}")(d, dibujo, a)

    def deshacer(self, a: dict, dibujo: str) -> dict:
        como = a.get("_deshacer")
        if not como:
            raise NoSePudo("esta no se puede deshacer desde acá")
        return getattr(self, f"_deshacer_{como['tipo']}")(como, dibujo)

    # ------------------------------------------------------------ jira

    def _jira_crear(self, d: dict, dibujo: str, a: dict):
        args = {"projectKey": d["proyecto"], "issueType": d["tipo"], "summary": d["resumen"]}
        if d.get("descripcion"):
            args["description"] = d["descripcion"]
        if d.get("padre"):
            args["parent"] = d["padre"]
        if d.get("etiquetas"):
            args["labels"] = d["etiquetas"]
        r = self._herramienta("createJiraIssue", **args)
        clave = _clave_creada(r)
        if not clave:
            raise NoSePudo(f"Jira no devolvió la tarjeta creada: {json.dumps(r)[:200]}")
        url = self._link_de_tarjeta(clave)
        resultado = {"texto": f"Creé {clave}", "clave": clave, "url": url}
        avisos = []
        e = self.taller.pizarras.estado(dibujo)
        if e is not None and e.url:                    # la tarjeta apunta a la pizarra del dibujo
            try:
                self._atl("executeWrite", "createJiraIssueRemoteIssueLink", issueIdOrKey=clave, url=e.url,
                          title=f"Dibujo «{dibujo}» (pizarra)")
                resultado["pizarra"] = True
            except Exception as error:  # noqa: BLE001  (la tarjeta ya está: un link que falta no la deshace)
                avisos.append(f"no pude ponerle el link a la pizarra ({error})")
        if a.get("caja"):
            try:
                self.vincular(dibujo, a["caja"], url, f"{clave} enganchada a «{a['caja']}»")
                resultado["caja"] = a["caja"]
            except Exception as error:  # noqa: BLE001
                avisos.append(f"no pude engancharla a la caja «{a['caja']}» ({error})")
        if avisos:
            resultado["avisos"] = avisos
        return resultado, None

    def vincular(self, dibujo: str, caja: str, url: str, nota: str) -> None:
        """La tarjeta, enganchada a su caja (el espejo la lleva a la otra cara)."""
        dibujos = self.taller.dibujos
        for cara in ("plano", "croquis"):
            if cara in dibujos.caras(dibujo):
                pieza = dibujos.modelo(dibujo, cara).piezas.get(caja)
                if pieza is not None:
                    dibujos.dibujar(dibujo, cara, f"{pieza.tipo} {caja} vínculo {url}", "taller (permiso)", nota)
                    return
        raise NoSePudo(f"no hay ninguna caja «{caja}» en «{dibujo}»")

    def _tarjeta(self, clave: str) -> dict:
        r = self._herramienta("getJiraIssue", issueIdOrKey=clave, responseContentFormat="markdown")
        campos = _buscar(r, lambda d: "summary" in d)
        return campos[0] if campos else {}

    def _jira_editar(self, d: dict, dibujo: str, a: dict):
        clave = d["clave"]
        antes = self._tarjeta(clave)
        campos = {}
        if "resumen" in d:
            campos["summary"] = d["resumen"]
        if "descripcion" in d:
            campos["description"] = d["descripcion"]
        if "etiquetas" in d:
            campos["labels"] = d["etiquetas"]
        self._herramienta("editJiraIssue", issueIdOrKey=clave, fields=campos)
        previos = {k: antes.get(k) for k in campos if k in antes}
        deshacer = {"tipo": "jira_campos", "clave": clave, "campos": previos} if len(previos) == len(campos) else None
        return {"texto": f"Cambié {clave}", "clave": clave, "url": self._link_de_tarjeta(clave)}, deshacer

    def _jira_asignar(self, d: dict, dibujo: str, a: dict):
        clave = d["clave"]
        antes = self._tarjeta(clave).get("assignee")
        previa = antes.get("accountId") if isinstance(antes, dict) else None
        if d["persona"].lower() in ("nadie", "ninguno"):
            cuenta, nombre = None, "nadie"
        else:
            cuenta, nombre = self.cuenta(d["persona"], tarjeta=clave)
        self._herramienta("editJiraIssue", issueIdOrKey=clave,
                          fields={"assignee": {"accountId": cuenta} if cuenta else None})
        texto = f"{clave} quedó sin asignar" if not cuenta else f"Asigné {clave} a {nombre}"
        return ({"texto": texto, "clave": clave, "url": self._link_de_tarjeta(clave)},
                {"tipo": "jira_asignado", "clave": clave, "cuenta": previa})

    def _jira_comentar(self, d: dict, dibujo: str, a: dict):
        self._herramienta("addOrEditJiraIssueComment", issueIdOrKey=d["clave"], commentBody=d["texto"])
        return {"texto": f"Comenté en {d['clave']}", "clave": d["clave"], "url": self._link_de_tarjeta(d["clave"])}, None

    def _deshacer_jira_campos(self, como: dict, dibujo: str) -> dict:
        self._herramienta("editJiraIssue", issueIdOrKey=como["clave"], fields=como["campos"])
        return {"texto": f"{como['clave']} volvió a como estaba"}

    def _deshacer_jira_asignado(self, como: dict, dibujo: str) -> dict:
        self._herramienta("editJiraIssue", issueIdOrKey=como["clave"],
                          fields={"assignee": {"accountId": como["cuenta"]} if como["cuenta"] else None})
        return {"texto": f"{como['clave']} volvió a quien la tenía" if como["cuenta"] else f"{como['clave']} volvió a sin asignar"}

    # ------------------------------------------------------------ confluence

    def _nivel_de(self, contenido: str, cuenta: str) -> str | None:
        r = self._atl("executeRead", "getConfluenceContentPermissions", contentId=contenido,
                      **{"principal-type": "user", "principal-id": cuenta})
        ops = {g.get("operation") for g in _buscar(r, lambda d: "operation" in d)
               if (g.get("principal") or {}).get("principalId") in (cuenta, None)}
        return "update" if "update" in ops else "read" if "read" in ops else None

    def _poner_nivel(self, contenido: str, cuenta: str, nivel: str | None) -> None:
        if nivel is None:
            self._atl("executeDestructive", "removeConfluenceContentPermissions", contentId=contenido,
                      **{"principal-type": "user", "principal-id": cuenta})
        else:
            self._atl("executeWrite", "addConfluenceContentPermissions", contentId=contenido,
                      permissions=[{"operation": nivel,
                                    "principals": [{"principalType": "user", "principalId": cuenta}]}])

    def _confluence_acceso(self, d: dict, dibujo: str, a: dict):
        contenido = self._contenido(d["pagina"], dibujo)
        cuenta, nombre = self.cuenta(d["persona"])
        previo = self._nivel_de(contenido, cuenta)
        nuevo = NIVELES[d["nivel"]]
        if previo != nuevo:
            self._poner_nivel(contenido, cuenta, nuevo)
        donde = que_pagina(d["pagina"], dibujo)
        texto = (f"{nombre} ya {QUE_NIVEL[nuevo]} {donde}: no cambié nada" if previo == nuevo
                 else f"{nombre}: {QUE_NIVEL[previo]} → {QUE_NIVEL[nuevo]} en {donde}")
        deshacer = None if previo == nuevo else {"tipo": "confluence_nivel", "contenido": contenido,
                                                  "cuenta": cuenta, "nivel": previo, "nombre": nombre}
        return {"texto": texto}, deshacer

    def _deshacer_confluence_nivel(self, como: dict, dibujo: str) -> dict:
        self._poner_nivel(como["contenido"], como["cuenta"], como["nivel"])
        return {"texto": f"{como['nombre']} volvió a «{QUE_NIVEL[como['nivel']]}»"}

    def _confluence_restringir(self, d: dict, dibujo: str, a: dict):
        contenido = self._contenido(d["pagina"], dibujo)
        r = self._atl("executeRead", "getConfluenceContentRestrictionState", contentId=contenido)
        previo = (r or {}).get("state")
        nuevo = ESTADOS[d["estado"]]
        if previo != nuevo:
            self._atl("executeDestructive", "setConfluenceContentRestrictionState", contentId=contenido, state=nuevo)
        donde = que_pagina(d["pagina"], dibujo)
        texto = f"{donde[0].upper()}{donde[1:]} ya estaba así" if previo == nuevo else \
            f"{donde[0].upper()}{donde[1:]}: ahora {QUE_ESTADO[nuevo]}"
        deshacer = {"tipo": "confluence_estado", "contenido": contenido, "estado": previo} \
            if previo in QUE_ESTADO and previo != nuevo else None
        return {"texto": texto}, deshacer

    def _deshacer_confluence_estado(self, como: dict, dibujo: str) -> dict:
        self._atl("executeDestructive", "setConfluenceContentRestrictionState", contentId=como["contenido"],
                  state=como["estado"])
        return {"texto": f"volvió a como estaba: {QUE_ESTADO[como['estado']]}"}

    # ------------------------------------------------------------ drive

    def _drive_compartir(self, d: dict, dibujo: str, a: dict):
        archivo = self._archivo_drive(dibujo)
        drive = self.taller.drive
        previo = drive.permiso_de(archivo, d["persona"])
        rol = ROLES[d["rol"]]
        if previo and previo["role"] == rol:
            return {"texto": f"{d['persona']} ya tenía ese acceso: no cambié nada"}, None
        if previo:
            drive.cambiar_permiso(archivo, previo["id"], rol)
            deshacer = {"tipo": "drive_rol", "archivo": archivo, "permiso": previo["id"], "rol": previo["role"],
                        "persona": d["persona"]}
        else:
            nuevo = drive.compartir(archivo, d["persona"], rol)
            deshacer = {"tipo": "drive_sacar", "archivo": archivo, "permiso": nuevo["id"], "persona": d["persona"]}
        return {"texto": f"Compartí el plano con {d['persona']} ({d['rol']})"}, deshacer

    def _drive_dejar(self, d: dict, dibujo: str, a: dict):
        archivo = self._archivo_drive(dibujo)
        drive = self.taller.drive
        previo = drive.permiso_de(archivo, d["persona"])
        if not previo:
            return {"texto": f"{d['persona']} no lo tenía compartido: no cambié nada"}, None
        drive.sacar_permiso(archivo, previo["id"])
        return ({"texto": f"Dejé de compartir el plano con {d['persona']}"},
                {"tipo": "drive_volver", "archivo": archivo, "rol": previo["role"], "persona": d["persona"]})

    def _deshacer_drive_sacar(self, como: dict, dibujo: str) -> dict:
        self.taller.drive.sacar_permiso(como["archivo"], como["permiso"])
        return {"texto": f"{como['persona']} ya no lo tiene compartido"}

    def _deshacer_drive_rol(self, como: dict, dibujo: str) -> dict:
        self.taller.drive.cambiar_permiso(como["archivo"], como["permiso"], como["rol"])
        return {"texto": f"{como['persona']} volvió a su acceso de antes"}

    def _deshacer_drive_volver(self, como: dict, dibujo: str) -> dict:
        self.taller.drive.compartir(como["archivo"], como["persona"], como["rol"])
        return {"texto": f"{como['persona']} lo tiene compartido de nuevo"}
