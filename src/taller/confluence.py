"""Confluence: el taller pone la pizarra de un dibujo en Confluence y la
mantiene igual al plano.

- La llave: OAuth con el servidor MCP de Atlassian, el mismo camino que usa
  Claude Code. El permiso se da una vez, desde la laptop: `taller confluence conectar`
  abre el navegador, Atlassian vuelve a localhost (la vuelta que acepta
  sin configurar nada en el sitio), la laptop cambia el código por el
  token de renovación y se lo deja al taller (`datos/confluence.json`, 0600).
  El taller renueva solo el acceso; Atlassian rota el token de renovación en
  cada uso y se guarda el nuevo.
- Se habla con Confluence por MCP (`https://mcp.atlassian.com/v2/mcp`):
  `createConfluenceContent` (una pizarra desde un SVG, en un espacio o
  debajo de una página), `getConfluenceContent` (su SVG guardado o un PNG) y
  `updateConfluenceContent` (un parche que borra lo que hay y pone lo del
  taller).
- La réplica (un hilo): cuando el plano cambia y queda quieto, reescribe la
  pizarra. Antes mira que nadie la haya cambiado en Confluence desde la última
  vez (la huella de lo que quedó guardado); si alguien la tocó, no la pisa:
  avisa y espera que alguien diga «pisar».
"""
from __future__ import annotations

import base64
import hashlib
import http.server
import json
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

from .drive import _ssl

MCP = "https://mcp.atlassian.com/v2/mcp"
RECURSO = "https://mcp.atlassian.com/.well-known/oauth-protected-resource/v2/mcp"
ALCANCES = ("read:me read:account offline_access read:confluence:agent-interface "
            "write:confluence:agent-interface search:confluence:agent-interface "
            "read:jira:agent-interface write:jira:agent-interface search:jira:agent-interface")
PUERTO_VUELTA = 33418
AGENTE = "taller/1.0"          # Cloudflare corta a urllib con su User-Agent de siempre (error 1010)
TITULO_MAX = 60                # el de una pizarra

ESQUEMA = """
create table if not exists en_confluence (
  nombre text primary key,     -- el dibujo
  pizarra text,                -- su id en Confluence
  url text,
  donde text not null,         -- el destino tal como se pidió (vacío = el espacio personal)
  titulo text not null,
  privada integer not null,
  base text,                   -- sha del plano que está escrito en la pizarra
  huella text,                 -- cómo quedó guardada (para ver si alguien la tocó allá)
  pisar integer not null default 0,
  estado text not null,        -- esperando | al día | subiendo | cambiada en Confluence | error
  error text,
  fecha real not null
);
"""


class SinConfluence(Exception):
    """Confluence no está conectado, o Atlassian dijo que no."""


def _pedir(url: str, datos: bytes | None = None, cabeza: dict | None = None, metodo: str | None = None,
           espera: float = 60) -> tuple[int, dict, bytes]:
    req = urllib.request.Request(url, data=datos, method=metodo or ("POST" if datos is not None else "GET"),
                                 headers={"User-Agent": AGENTE, **(cabeza or {})})
    try:
        with urllib.request.urlopen(req, timeout=espera, context=_ssl()) as r:
            return r.status, dict(r.headers), r.read()
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), e.read()
    except urllib.error.URLError as e:
        raise SinConfluence(f"no llego a Atlassian: {e.reason}") from e


def _json(crudo: bytes) -> dict:
    texto = crudo.decode("utf-8", "replace")
    if texto.lstrip().startswith(("event:", "data:")):          # streamable HTTP: el último mensaje
        datos = [l[5:].strip() for l in texto.splitlines() if l.startswith("data:")]
        texto = datos[-1] if datos else "{}"
    try:
        return json.loads(texto or "{}")
    except ValueError as e:
        raise SinConfluence(f"Atlassian respondió algo que no es JSON: {texto[:200]}") from e


# ================================================================ el permiso, desde la laptop

def descubrir() -> dict:
    """Dónde se registra un cliente, se pide el permiso y se cambia el código (lo dice el propio MCP)."""
    st, _, crudo = _pedir(RECURSO)
    if st != 200:
        raise SinConfluence(f"el MCP de Atlassian no dijo quién da los permisos ({st})")
    servidor = _json(crudo)["authorization_servers"][0].rstrip("/")
    st, _, crudo = _pedir(f"{servidor}/.well-known/oauth-authorization-server")
    if st != 200:
        partes = urllib.parse.urlsplit(servidor)
        st, _, crudo = _pedir(f"{partes.scheme}://{partes.netloc}/.well-known/oauth-authorization-server{partes.path}")
    if st != 200:
        raise SinConfluence(f"no encontré cómo pedir el permiso en {servidor} ({st})")
    m = _json(crudo)
    return {"registro": m["registration_endpoint"], "autorizar": m["authorization_endpoint"],
            "token": m["token_endpoint"]}


def _pkce() -> tuple[str, str]:
    verificador = secrets.token_urlsafe(48)
    reto = base64.urlsafe_b64encode(hashlib.sha256(verificador.encode()).digest()).rstrip(b"=").decode()
    return verificador, reto


def permiso_en_la_laptop(abrir=None, avisar=print, espera: float = 300) -> dict:
    """El permiso de la persona: registra al taller como cliente, abre el navegador, espera
    la vuelta en localhost y devuelve la llave (lo que el taller necesita para renovar)."""
    import webbrowser
    abrir = abrir or webbrowser.open
    d = descubrir()
    vuelta = f"http://localhost:{PUERTO_VUELTA}/callback"
    st, _, crudo = _pedir(d["registro"], json.dumps({
        "client_name": "taller", "redirect_uris": [vuelta], "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"], "token_endpoint_auth_method": "none"}).encode(),
        {"Content-Type": "application/json"})
    if st not in (200, 201):
        raise SinConfluence(f"Atlassian no registró al taller como cliente ({st}): {crudo[:200]!r}")
    cliente = _json(crudo)["client_id"]
    verificador, reto = _pkce()
    estado = secrets.token_urlsafe(24)
    url = d["autorizar"] + "?" + urllib.parse.urlencode({
        "response_type": "code", "client_id": cliente, "redirect_uri": vuelta, "scope": ALCANCES,
        "state": estado, "code_challenge": reto, "code_challenge_method": "S256", "resource": MCP,
        "prompt": "consent"})
    llegado: dict = {}

    class Vuelta(http.server.BaseHTTPRequestHandler):
        def do_GET(self):                            # noqa: N802
            q = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(self.path).query))
            if urllib.parse.urlsplit(self.path).path != "/callback":
                self.send_response(404)
                self.end_headers()
                return
            llegado.update(q)
            bien = q.get("state") == estado and "code" in q
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(("<!doctype html><meta charset='utf-8'><title>taller</title><p style='font:16px sans-serif'>"
                              + ("Listo: Confluence quedó conectado al taller. Podés cerrar esta pestaña."
                                 if bien else f"No hubo permiso ({q.get('error', 'sin código')}).")
                              + "</p>").encode())

        def log_message(self, *a):                   # sin ruido en la terminal
            pass

    servidor = http.server.HTTPServer(("127.0.0.1", PUERTO_VUELTA), Vuelta)
    servidor.timeout = 1
    avisar("Abrí este link si el navegador no se abre solo:\n" + url)
    abrir(url)
    limite = time.time() + espera
    while not llegado and time.time() < limite:
        servidor.handle_request()
    servidor.server_close()
    if not llegado:
        raise SinConfluence("no volvió el permiso a tiempo (5 minutos)")
    if llegado.get("state") != estado or "code" not in llegado:
        raise SinConfluence(f"Atlassian no dio el permiso: {llegado.get('error_description') or llegado.get('error')}")
    st, _, crudo = _pedir(d["token"], urllib.parse.urlencode({
        "grant_type": "authorization_code", "code": llegado["code"], "redirect_uri": vuelta, "client_id": cliente,
        "code_verifier": verificador, "resource": MCP}).encode(), {"Content-Type": "application/x-www-form-urlencoded"})
    r = _json(crudo)
    if st != 200 or not r.get("refresh_token"):
        raise SinConfluence(f"Atlassian no devolvió un token de renovación ({st}): "
                            f"{r.get('error_description') or r.get('error') or crudo[:200]!r}")
    return {"cliente": cliente, "token_url": d["token"], "renovacion": r["refresh_token"],
            "alcances": r.get("scope") or ALCANCES}


# ================================================================ del lado del taller

@dataclass
class EnConfluence:
    nombre: str
    pizarra: str | None
    url: str | None
    donde: str
    titulo: str
    privada: bool
    base: str | None
    huella: str | None
    pisar: bool
    estado: str
    error: str | None
    fecha: float


class Confluence:
    def __init__(self, raiz: Path):
        self.archivo = Path(raiz) / "confluence.json"
        self._acceso: tuple[str, float] | None = None
        self._sesion: str | None = None
        self._lock = threading.RLock()

    # ------------------------------------------------------------ la llave

    def _leer(self) -> dict:
        try:
            return json.loads(self.archivo.read_text())
        except (OSError, ValueError):
            return {}

    def _escribir(self, datos: dict) -> None:
        tmp = self.archivo.with_name(".confluence.json.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(datos, f)
        os.replace(tmp, self.archivo)

    def conectado(self) -> bool:
        d = self._leer()
        return bool(d.get("renovacion") and d.get("cliente") and d.get("token_url"))

    def cuenta(self) -> str:
        return self._leer().get("cuenta", "")

    def sitio(self) -> str:
        return self._leer().get("sitio", "")

    def problema(self) -> str:
        return self._leer().get("problema", "")

    def con_jira(self) -> bool:
        """Si el permiso dado incluye Jira (las llaves viejas eran solo de Confluence)."""
        return "write:jira" in self._leer().get("alcances", "")

    def guardar_llave(self, llave: dict) -> None:
        """Lo que trae `taller confluence conectar`; se prueba antes de quedar."""
        faltan = [k for k in ("cliente", "token_url", "renovacion") if not str(llave.get(k) or "").strip()]
        if faltan:
            raise SinConfluence(f"a la llave le falta: {', '.join(faltan)}")
        if not str(llave["token_url"]).startswith("https://"):
            raise SinConfluence("la dirección del token tiene que ser https")
        with self._lock:
            previa = self._leer()
            self._escribir({"cliente": llave["cliente"], "token_url": llave["token_url"],
                            "renovacion": llave["renovacion"], "alcances": str(llave.get("alcances") or "")})
            self._acceso, self._sesion = None, None
            try:
                yo = self.llamar("atlassianUserInfo")
                sitio = self._sitio()
            except SinConfluence:
                self._escribir(previa)
                self._acceso, self._sesion = None, None
                raise
            d = self._leer()
            d.update(cuenta=yo.get("name") or yo.get("email") or yo.get("accountId") or yo.get("account_id", ""),
                     sitio=sitio["url"], cloud=sitio["cloud"], problema="")
            self._escribir(d)

    def _sitio(self) -> dict:
        """El sitio de Confluence de la cuenta. Atlassian lo devuelve como
        `{"resources": [{"cloudId", "url", "products": [{"id": "confluence"}…]}]}`."""
        r = self.llamar("getAccessibleAtlassianResources")
        lista = r if isinstance(r, list) else (r.get("resources") or r.get("data") or [])
        if isinstance(lista, dict):
            lista = lista.get("resources") or []
        con_confluence = [x for x in lista if "confluence" in json.dumps(
            [x.get("products"), x.get("scopes")]).lower()]
        for x in con_confluence or lista:
            cloud = x.get("cloudId") or x.get("id")
            if cloud:
                return {"cloud": cloud, "url": x.get("url", "")}
        raise SinConfluence("la cuenta no tiene ningún sitio de Confluence")

    def desconectar(self) -> None:
        with self._lock:
            self.archivo.unlink(missing_ok=True)
            self._acceso, self._sesion = None, None

    # ------------------------------------------------------------ hablar con el MCP

    def _token(self) -> str:
        with self._lock:
            if self._acceso and self._acceso[1] > time.time():
                return self._acceso[0]
            d = self._leer()
            if not d.get("renovacion"):
                raise SinConfluence("Confluence no está conectado: en la laptop, `taller confluence conectar`")
            st, _, crudo = _pedir(d["token_url"], urllib.parse.urlencode({
                "grant_type": "refresh_token", "refresh_token": d["renovacion"], "client_id": d["cliente"],
                "resource": MCP}).encode(), {"Content-Type": "application/x-www-form-urlencoded"})
            r = _json(crudo) if crudo else {}
            if st != 200 or not r.get("access_token"):
                if st in (400, 401) and "invalid_grant" in json.dumps(r):
                    d.pop("renovacion", None)
                    d["problema"] = "Atlassian cortó el permiso: en la laptop, `taller confluence conectar` de nuevo"
                    self._escribir(d)
                    raise SinConfluence(d["problema"])
                raise SinConfluence(f"Atlassian no renovó el acceso ({st}): {r.get('error_description') or r.get('error')}")
            if r.get("refresh_token"):                # el de renovación rota: se guarda el nuevo
                d["renovacion"] = r["refresh_token"]
                self._escribir(d)
            self._acceso = (r["access_token"], time.time() + int(r.get("expires_in", 3600)) - 60)
            return self._acceso[0]

    def _rpc(self, metodo: str, params: dict, con_id: bool = True) -> dict:
        cuerpo = {"jsonrpc": "2.0", "method": metodo, "params": params}
        if con_id:
            cuerpo["id"] = secrets.randbelow(1_000_000)
        for intento in (1, 2):
            cabeza = {"Authorization": f"Bearer {self._token()}", "Content-Type": "application/json",
                      "Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-06-18"}
            if self._sesion:
                cabeza["Mcp-Session-Id"] = self._sesion
            st, encabezados, crudo = _pedir(MCP, json.dumps(cuerpo).encode(), cabeza, espera=120)
            sesion = {k.lower(): v for k, v in encabezados.items()}.get("mcp-session-id")
            if sesion:
                self._sesion = sesion
            if st == 401 and intento == 1:
                self._acceso = None
                continue
            if st in (400, 404) and self._sesion and metodo != "initialize" and intento == 1:
                self._sesion = None                  # la sesión venció: otra
                self._iniciar()
                continue
            if st == 202 or not con_id:
                return {}
            if st != 200:
                raise SinConfluence(f"el MCP de Atlassian respondió {st}: {crudo[:300].decode('utf-8', 'replace')}")
            return _json(crudo)
        raise SinConfluence("el MCP de Atlassian no aceptó el acceso")

    def _iniciar(self) -> None:
        r = self._rpc("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                     "clientInfo": {"name": "taller", "version": "1.0"}})
        if "error" in r:
            raise SinConfluence(f"el MCP de Atlassian no inició: {r['error'].get('message')}")
        self._rpc("notifications/initialized", {}, con_id=False)

    def llamar(self, herramienta: str, **args):
        """Una herramienta del MCP de Atlassian; devuelve lo que dice (`data` si viene envuelto)."""
        with self._lock:
            if not self._sesion:
                self._iniciar()
            r = self._rpc("tools/call", {"name": herramienta, "arguments": args})
        if "error" in r:
            raise SinConfluence(f"{herramienta}: {r['error'].get('message')}")
        resultado = r.get("result") or {}
        texto = "\n".join(c.get("text", "") for c in resultado.get("content", []) if c.get("type") == "text")
        try:
            datos = json.loads(texto) if texto else {}
        except ValueError:
            datos = {"texto": texto}
        if resultado.get("isError") or (isinstance(datos, dict) and datos.get("error") is True):
            mensaje = datos.get("message") if isinstance(datos, dict) else None
            raise SinConfluence(f"{herramienta}: {mensaje or texto[:300]}")
        if isinstance(datos, dict) and "data" in datos and len(datos) <= 2:
            datos = datos["data"]
        if isinstance(datos, dict) and datos.get("ok") is False:        # lo rechazó sin marcarlo como error
            raise SinConfluence(f"{herramienta}: {datos.get('reason', 'no')}: {datos.get('guidance') or datos.get('message') or ''}")
        return datos

    def _cloud(self) -> str:
        d = self._leer()
        if not d.get("cloud"):
            if not d.get("renovacion"):
                raise SinConfluence("Confluence no está conectado: en la laptop, `taller confluence conectar`")
            sitio = self._sitio()                   # una llave guardada sin sitio: se busca ahora
            d = self._leer()
            d.update(cloud=sitio["cloud"], sitio=sitio["url"])
            self._escribir(d)
        return d["cloud"]

    # ------------------------------------------------------------ pizarras

    def destino(self, donde: str) -> dict:
        """Dónde va una pizarra: vacío = el espacio personal; un link de Confluence (página,
        carpeta, pizarra) = debajo de eso; un link a un espacio o su clave = la raíz del espacio."""
        donde = (donde or "").strip()
        if not donde:
            r = self.llamar("executeRead", name="getConfluencePersonalSpace", cloudId=self._cloud(), inputs={})
            r = (r.get("data") if isinstance(r.get("data"), dict) else r) or {}
            espacio = r.get("personalSpace") or r        # viene como {accountId, …, personalSpace: {id, key}}
            if not espacio.get("id"):
                raise SinConfluence("no encontré tu espacio personal en Confluence")
            return {"spaceId": str(espacio["id"])}
        if re.search(r"/(pages|folder|whiteboard|database|blog)/\d+", donde):
            return {"parentContentUrl": donde}
        m = re.search(r"/spaces/([^/?#]+)", donde)
        clave = urllib.parse.unquote(m.group(1)) if m else donde
        if not re.fullmatch(r"~?[A-Za-z0-9_:-]+", clave):
            raise SinConfluence("eso no parece un lugar de Confluence: pegá el link de una página, una carpeta "
                                "o un espacio (o dejalo vacío para tu espacio personal)")
        r = self.llamar("executeRead", name="getConfluenceSpace", cloudId=self._cloud(), inputs={"spaceIdOrKey": clave})
        espacio = (r.get("data") if isinstance(r.get("data"), dict) else r) or {}
        if not espacio.get("id"):
            raise SinConfluence(f"no encontré el espacio «{clave}»")
        return {"spaceId": str(espacio["id"])}

    # ------------------------------------------------------------ explorar (para elegir dónde va)

    def _leer_lista(self, r) -> tuple[list, str | None]:
        """Los resultados y el cursor de la página siguiente, de una respuesta paginada."""
        r = r.get("data") if isinstance(r, dict) and isinstance(r.get("data"), dict) else r
        resultados = r.get("results") or [] if isinstance(r, dict) else (r or [])
        siguiente = ((r.get("_links") or {}).get("next") or "") if isinstance(r, dict) else ""
        cursor = urllib.parse.parse_qs(urllib.parse.urlsplit(siguiente).query).get("cursor", [None])[0]
        return resultados, cursor

    def _espacio(self, x: dict) -> dict:
        clave = x.get("key") or x.get("alias") or ""
        return {"id": str(x.get("id", "")), "clave": clave, "nombre": x.get("name") or clave,
                "inicio": str(x.get("homepageId") or ""), "tipo": x.get("type", ""),
                "url": f"/spaces/{clave}"}

    def espacios(self) -> list[dict]:
        """Todos los espacios de equipo (no los personales), por nombre. Se guardan diez minutos:
        Confluence no busca espacios por un pedazo del nombre, así que se filtran acá."""
        cache = getattr(self, "_espacios", None)
        if cache and cache[0] > time.time():
            return cache[1]
        todos: dict[str, dict] = {}
        for tipo in ("global", "collaboration", "knowledge_base"):
            cursor = None
            for _ in range(20):
                entradas = {"type": tipo, "limit": 250, **({"cursor": cursor} if cursor else {})}
                r = self.llamar("executeRead", name="listConfluenceSpaces", cloudId=self._cloud(), inputs=entradas)
                resultados, cursor = self._leer_lista(r)
                for x in resultados:
                    e = self._espacio(x)
                    todos[e["id"]] = e
                if not cursor:
                    break
        lista = sorted(todos.values(), key=lambda e: e["nombre"].lower())
        self._espacios = (time.time() + 600, lista)
        return lista

    def espacio(self, clave: str) -> dict:
        r = self.llamar("executeRead", name="getConfluenceSpace", cloudId=self._cloud(), inputs={"spaceIdOrKey": clave})
        return self._espacio(r.get("data") if isinstance(r.get("data"), dict) else r)

    def para_empezar(self) -> dict:
        """Lo que muestra el explorador sin buscar nada: tu espacio, tus favoritos y todos."""
        yo = self.llamar("executeRead", name="getConfluencePersonalSpace", cloudId=self._cloud(), inputs={})
        yo = yo.get("data") if isinstance(yo.get("data"), dict) else yo
        personal = self.espacio((yo.get("personalSpace") or yo).get("key") or "")
        todos = self.espacios()
        por_clave = {e["clave"]: e for e in todos}
        r = self.llamar("searchConfluence", cloudId=self._cloud(), limit=50,
                        cql="type = space AND space in favouriteSpaces()")
        favoritos = []
        for x in self._leer_lista(r)[0]:
            clave = (x.get("space") or {}).get("key")
            if clave and clave != personal["clave"]:
                favoritos.append(por_clave.get(clave) or self.espacio(clave))
        return {"personal": personal, "favoritos": favoritos, "todos": todos}

    def hijos(self, contenido: str, clave: str) -> list[dict]:
        """Lo que hay directamente adentro de una página o carpeta (o de la raíz de un espacio:
        su página de inicio), en el orden del árbol; solo páginas y carpetas."""
        fuera, cursor = [], None
        for _ in range(8):
            entradas = {"contentId": contenido, "depth": 1, "limit": 250, **({"cursor": cursor} if cursor else {})}
            r = self.llamar("executeRead", name="getConfluenceContentDescendants", cloudId=self._cloud(),
                            inputs=entradas)
            resultados, cursor = self._leer_lista(r)
            fuera += resultados
            if not cursor:
                break
        fuera.sort(key=lambda x: x.get("childPosition") or 0)
        camino = {"page": "pages", "folder": "folder"}
        return [{"id": str(x["id"]), "tipo": x.get("type"), "titulo": x.get("title") or "(sin título)",
                 "url": f"/spaces/{clave}/{camino[x['type']]}/{x['id']}"}
                for x in fuera if x.get("type") in camino and x.get("id")]

    def buscar(self, q: str) -> list[dict]:
        """Espacios por un pedazo del nombre, y páginas y carpetas por título."""
        q = " ".join(q.split())[:80]
        if not q:
            return []
        minuscula = q.lower()
        espacios = [{**e, "tipo": "espacio", "titulo": e["nombre"], "espacio": ""}
                    for e in self.espacios() if minuscula in e["nombre"].lower() or minuscula == e["clave"].lower()][:8]
        texto = q.replace("\\", " ").replace('"', " ")
        r = self.llamar("searchConfluence", cloudId=self._cloud(), limit=25,
                        cql=f'type in (page, folder) AND (title ~ "{texto}" OR title ~ "{texto}*") '
                            "ORDER BY lastmodified DESC")
        contenido = []
        for x in self._leer_lista(r)[0]:
            c = x.get("content") or {}
            if c.get("type") not in ("page", "folder") or not x.get("url"):
                continue
            contenido.append({"id": str(c.get("id", "")), "tipo": c["type"], "titulo": x.get("title", ""),
                              "espacio": (x.get("resultGlobalContainer") or {}).get("title", ""),
                              "clave": (x.get("url") or "").split("/")[2] if (x.get("url") or "").startswith("/spaces/") else "",
                              "url": x["url"]})
        return espacios + contenido

    def crear_pizarra(self, donde: str, titulo: str, svg: str, privada: bool) -> tuple[str, str]:
        r = self.llamar("createConfluenceContent", cloudId=self._cloud(), parent=self.destino(donde),
                        contentType="whiteboard", title=titulo[:TITULO_MAX], private=bool(privada),
                        body={"format": "svg", "value": svg})
        contenido = r.get("content") or {}
        if not contenido.get("id"):
            raise SinConfluence(f"Confluence no devolvió la pizarra creada: {json.dumps(r)[:200]}")
        url = (contenido.get("baseUrl") or self.sitio().rstrip("/") + "/wiki") + (contenido.get("webUrl") or "")
        return str(contenido["id"]), url

    def leer_pizarra(self, pizarra: str, formato: str = "svg") -> str:
        r = self.llamar("getConfluenceContent", cloudId=self._cloud(), content_id=pizarra, content_format=formato)
        valor = (r.get("body") or {}).get("value")
        if valor is None:
            raise SinConfluence("la pizarra no está en Confluence (¿la borraron?)")
        return valor

    def reescribir_pizarra(self, pizarra: str, numerado: str, svg: str) -> None:
        self.llamar("updateConfluenceContent", cloudId=self._cloud(), contentId=pizarra,
                    body={"format": "svg", "context": {"content": numerado}, "value": parche(numerado, svg)})


def parche(numerado: str, svg: str) -> str:
    """El parche que deja en la pizarra exactamente el SVG del taller: borra todo lo
    que hay (entre la primera y la última línea) y pone lo nuevo antes del cierre."""
    lineas = [l for l in numerado.splitlines() if re.match(r"\s*\d+", l)]
    ultima = int(re.match(r"\s*(\d+)", lineas[-1]).group(1)) if lineas else 2
    adentro = svg.split(">", 1)[1].rsplit("</svg>", 1)[0].strip()
    partes = ["<todo_list>\n1. Reescribir la pizarra con el plano del taller\n</todo_list>"]
    if ultima > 2:
        partes.append(f'<delete_svg from="2" to="{ultima - 1}"></delete_svg>')
    partes.append(f'<insert_svg line="{ultima}">\n{adentro}\n</insert_svg>')
    return "\n\n".join(partes)


def sin_numeros(numerado: str) -> str:
    return "\n".join(re.sub(r"^\s*\d+", "", l, count=1) for l in numerado.splitlines())


def huella(numerado: str) -> str:
    """Lo que importa de una pizarra guardada (cada cosa, dónde está, su color y su texto),
    sin los números de línea ni el orden: para saber si alguien la cambió."""
    try:
        raiz = ET.fromstring(sin_numeros(numerado))
    except ET.ParseError:
        return hashlib.sha256(sin_numeros(numerado).encode()).hexdigest()
    cosas = []
    for el in raiz.iter():
        if not el.get("id") or el.tag.endswith("marker"):
            continue
        campos = {k: el.get(k) for k in ("x", "y", "width", "height", "cx", "cy", "rx", "ry", "fill", "stroke",
                                         "points", "begins-at", "ends-at", "belongs-to", "data-title")
                  if el.get(k) is not None}
        texto = " ".join(t.strip() for t in el.itertext() if t.strip())
        cosas.append(json.dumps([el.tag.rsplit("}", 1)[-1], el.get("id"), campos, texto], sort_keys=True))
    return hashlib.sha256("\n".join(sorted(cosas)).encode()).hexdigest()


class Pizarras:
    """El hilo que mantiene cada pizarra de Confluence igual al plano de su dibujo."""

    QUIETO_S = 6          # el plano tiene que estar quieto esto antes de reescribir la pizarra
    CADA_S = 10

    def __init__(self, confluence: Confluence, dibujos):
        self.confluence, self.dibujos = confluence, dibujos
        with dibujos.mesa._lock:
            dibujos.mesa._db.executescript(ESQUEMA)
        self._despertar = threading.Event()
        self._hilo: threading.Thread | None = None
        self._parar = False

    def _db(self):
        return self.dibujos.mesa._db

    CAMPOS = "nombre, pizarra, url, donde, titulo, privada, base, huella, pisar, estado, error, fecha"

    def estado(self, nombre: str) -> EnConfluence | None:
        with self.dibujos.mesa._lock:
            f = self._db().execute(f"select {self.CAMPOS} from en_confluence where nombre = ?", (nombre,)).fetchone()
        return self._fila(f) if f else None

    def todos(self) -> list[EnConfluence]:
        with self.dibujos.mesa._lock:
            filas = self._db().execute(f"select {self.CAMPOS} from en_confluence order by nombre").fetchall()
        return [self._fila(f) for f in filas]

    @staticmethod
    def _fila(f) -> EnConfluence:
        f = list(f)
        f[5], f[8] = bool(f[5]), bool(f[8])
        return EnConfluence(*f)

    def _poner(self, nombre: str, **campos) -> None:
        with self.dibujos.mesa._lock:
            campos["fecha"] = time.time()
            sets = ", ".join(f"{k} = ?" for k in campos)
            self._db().execute(f"update en_confluence set {sets} where nombre = ?", (*campos.values(), nombre))
            self._db().commit()

    def poner(self, nombre: str, donde: str = "", titulo: str = "", privada: bool = True) -> EnConfluence:
        if not self.confluence.conectado():
            raise SinConfluence("primero conectá Confluence: en la laptop, `taller confluence conectar`")
        if not self.dibujos.existe(nombre):
            raise SinConfluence(f"no hay ningún dibujo «{nombre}»")
        titulo = (titulo or nombre).strip()
        if len(titulo) > TITULO_MAX:
            raise SinConfluence(f"el título de una pizarra tiene hasta {TITULO_MAX} letras (este tiene {len(titulo)})")
        if not self.estado(nombre):
            with self.dibujos.mesa._lock:
                self._db().execute("insert into en_confluence (nombre, donde, titulo, privada, estado, fecha) "
                                   "values (?, ?, ?, ?, 'esperando', ?)",
                                   (nombre, donde.strip(), titulo, int(bool(privada)), time.time()))
                self._db().commit()
        self.despertar()
        return self.estado(nombre)

    def pisar(self, nombre: str) -> None:
        """Que la próxima vuelta reescriba la pizarra aunque alguien la haya cambiado allá."""
        self._poner(nombre, pisar=1, estado="subiendo", error=None)
        self.despertar()

    def sacar(self, nombre: str) -> None:
        """Deja de replicar (la pizarra en Confluence queda como estaba)."""
        with self.dibujos.mesa._lock:
            self._db().execute("delete from en_confluence where nombre = ?", (nombre,))
            self._db().commit()

    # ------------------------------------------------------------ el hilo

    def arrancar(self) -> None:
        if self._hilo is None:
            self._hilo = threading.Thread(target=self._andar, name="taller-confluence", daemon=True)
            self._hilo.start()

    def despertar(self) -> None:
        self._despertar.set()

    def _andar(self) -> None:
        while not self._parar:
            self._despertar.wait(self.CADA_S)
            self._despertar.clear()
            if not self.confluence.conectado():
                continue
            for e in self.todos():
                try:
                    self.una_vuelta(e.nombre)
                except SinConfluence as error:
                    self._poner(e.nombre, estado="error", error=str(error))
                except Exception as error:  # noqa: BLE001  (que un dibujo raro no frene a los demás)
                    self._poner(e.nombre, estado="error", error=f"{type(error).__name__}: {error}")

    def una_vuelta(self, nombre: str) -> None:
        from .mesa import sha256
        from .pizarra import desde_plano
        e = self.estado(nombre)
        if e is None:
            return
        ruta = self.dibujos.ruta(nombre, "plano")
        if not ruta.is_file():
            self.dibujos.espejar(nombre)
            if not ruta.is_file():
                return
        plano = ruta.read_bytes()
        sha = sha256(plano)
        if not e.pizarra:                                             # la primera vez: se crea
            self._poner(nombre, estado="subiendo", error=None)
            pizarra, url = self.confluence.crear_pizarra(e.donde, e.titulo, desde_plano(plano).svg(), e.privada)
            self._poner(nombre, pizarra=pizarra, url=url)
            guardada = self.confluence.leer_pizarra(pizarra)
            self._poner(nombre, base=sha, huella=huella(guardada), estado="al día", error=None)
            return
        if sha == e.base and not e.pisar:
            if e.estado not in ("al día", "cambiada en Confluence"):
                self._poner(nombre, estado="al día", error=None)
            return
        ultima = self.dibujos.ultima(nombre, "plano")
        if ultima and time.time() - ultima.fecha < self.QUIETO_S and not e.pisar:
            self._poner(nombre, estado="subiendo")
            return
        guardada = self.confluence.leer_pizarra(e.pizarra)
        if huella(guardada) != e.huella and not e.pisar:
            self._poner(nombre, estado="cambiada en Confluence",
                        error="alguien la cambió en Confluence: si la reescribo se pierde lo de allá")
            return
        self._poner(nombre, estado="subiendo", error=None)
        self.confluence.reescribir_pizarra(e.pizarra, guardada, desde_plano(plano).svg())
        nueva = self.confluence.leer_pizarra(e.pizarra)
        self._poner(nombre, base=sha, huella=huella(nueva), pisar=0, estado="al día", error=None)
