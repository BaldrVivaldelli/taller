"""Google Drive: el taller deja ahí el plano de los dibujos que elegís,
y trae de vuelta lo que otros cambian con draw.io.

- La llave: un cliente OAuth propio (lo creás vos en Google Cloud) con un
  solo permiso, `drive.file`: el taller ve únicamente los archivos que él
  mismo crea. El id y el secreto se pegan en /drive; el token de renovación
  queda en `datos/drive.json` (0600).
- Cada dibujo «en Drive» es un `<nombre>.drawio` en la carpeta «Taller».
  Otros lo abren en app.diagrams.net (Abrir existente → Google Drive →
  Compartidos conmigo, o el link `#G<id>`) y lo editan juntos.
- La réplica (un hilo): sube el plano cuando cambia en el taller (después de
  unos segundos quieto) y mira Drive cada pocos segundos; si alguien guardó
  ahí, lo trae al plano (si en el medio también cambió acá, se juntan las
  tres manos contra la última versión que coincidía) y el espejo lo lleva al
  croquis. Se habla con Google con la biblioteca estándar (urllib).
"""
from __future__ import annotations

import json
import os
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path

ALCANCE = "https://www.googleapis.com/auth/drive.file"
PERMISO = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/drive/v3"
SUBIDA = "https://www.googleapis.com/upload/drive/v3"
TIPO_DRAWIO = "application/vnd.jgraph.mxfile"
CARPETA = "Taller"

ESQUEMA = """
create table if not exists en_drive (
  nombre text primary key,     -- el dibujo
  archivo text,                -- su id en Drive
  md5 text,                    -- el md5 de Drive que corresponde a `base`
  base text,                   -- sha del plano que está igual en Drive (la base para juntar)
  estado text not null,        -- esperando | al día | subiendo | error
  error text,
  fecha real not null
);
"""


_CONTEXTO = None


def _ssl():
    """El Python que baja uv no siempre encuentra los certificados del sistema (en NixOS,
    por ejemplo): se le dicen."""
    global _CONTEXTO
    if _CONTEXTO is None:
        import ssl
        archivo = os.environ.get("SSL_CERT_FILE") or next(
            (c for c in ("/etc/ssl/certs/ca-certificates.crt", "/etc/ssl/cert.pem") if Path(c).is_file()), None)
        _CONTEXTO = ssl.create_default_context(cafile=archivo) if archivo else ssl.create_default_context()
    return _CONTEXTO


class SinDrive(Exception):
    """Drive no está configurado o conectado, o Google dijo que no."""


@dataclass
class EnDrive:
    nombre: str
    archivo: str | None
    md5: str | None
    base: str | None
    estado: str
    error: str | None
    fecha: float

    @property
    def link(self) -> str | None:
        return f"https://app.diagrams.net/#G{self.archivo}" if self.archivo else None


class Drive:
    def __init__(self, raiz: Path, url_publica: str):
        self.archivo = Path(raiz) / "drive.json"
        self.vuelta_url = f"{url_publica.rstrip('/')}/drive/vuelta"
        self._estados: dict[str, float] = {}       # state de un solo uso -> vence
        self._acceso: tuple[str, float] | None = None
        self._lock = threading.Lock()

    # ------------------------------------------------------------ la llave

    def _leer(self) -> dict:
        try:
            return json.loads(self.archivo.read_text())
        except (OSError, ValueError):
            return {}

    def _escribir(self, datos: dict) -> None:
        tmp = self.archivo.with_name(".drive.json.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(datos, f)
        os.replace(tmp, self.archivo)

    def configurado(self) -> bool:
        d = self._leer()
        return bool(d.get("client_id") and d.get("client_secret"))

    def conectado(self) -> bool:
        return self.configurado() and bool(self._leer().get("refresh_token"))

    def cuenta(self) -> str:
        return self._leer().get("cuenta", "")

    def carpeta_id(self) -> str:
        return self._leer().get("carpeta", "")

    def problema(self) -> str:
        return self._leer().get("problema", "")

    def guardar_cliente(self, client_id: str, client_secret: str) -> None:
        client_id, client_secret = client_id.strip(), client_secret.strip()
        if not client_id.endswith(".apps.googleusercontent.com") or len(client_secret) < 10:
            raise SinDrive("eso no parece un cliente OAuth de Google: el id termina en .apps.googleusercontent.com")
        d = self._leer()
        if d.get("client_id") != client_id:
            d = {}                                     # otro cliente: otra conexión
        d.update(client_id=client_id, client_secret=client_secret)
        self._escribir(d)

    def url_de_permiso(self) -> str:
        if not self.configurado():
            raise SinDrive("falta el cliente de Google (id y secreto)")
        estado = secrets.token_urlsafe(24)
        ahora = time.time()
        self._estados = {k: v for k, v in self._estados.items() if v > ahora}
        self._estados[estado] = ahora + 900
        q = {"client_id": self._leer()["client_id"], "redirect_uri": self.vuelta_url, "response_type": "code",
             "scope": ALCANCE, "access_type": "offline", "prompt": "consent", "state": estado,
             "include_granted_scopes": "true"}
        return f"{PERMISO}?{urllib.parse.urlencode(q)}"

    def vuelta(self, codigo: str, estado: str) -> None:
        """Lo que trae Google al volver: el código se cambia por el token de renovación."""
        if self._estados.pop(estado, 0) < time.time():
            raise SinDrive("ese permiso ya se usó o venció; volvé a apretar «Conectar con Google»")
        d = self._leer()
        r = self._formulario(TOKEN, {"code": codigo, "client_id": d["client_id"], "client_secret": d["client_secret"],
                                     "redirect_uri": self.vuelta_url, "grant_type": "authorization_code"})
        if not r.get("refresh_token"):
            raise SinDrive("Google no devolvió un token de renovación; probá de nuevo")
        d.update(refresh_token=r["refresh_token"], problema="")
        self._escribir(d)
        self._acceso = (r["access_token"], time.time() + int(r.get("expires_in", 3600)) - 60)
        try:
            yo = self._json("GET", f"{API}/about?fields=user(emailAddress,displayName)")
            d["cuenta"] = yo.get("user", {}).get("emailAddress") or yo.get("user", {}).get("displayName", "")
            self._escribir(d)
        except SinDrive:
            pass

    def desconectar(self) -> None:
        d = self._leer()
        for k in ("refresh_token", "cuenta", "carpeta", "problema"):
            d.pop(k, None)
        self._escribir(d)
        self._acceso = None

    # ------------------------------------------------------------ hablar con Google

    def _formulario(self, url: str, campos: dict) -> dict:
        datos = urllib.parse.urlencode(campos).encode()
        req = urllib.request.Request(url, data=datos, method="POST",
                                     headers={"Content-Type": "application/x-www-form-urlencoded"})
        try:
            with urllib.request.urlopen(req, timeout=30, context=_ssl()) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            cuerpo = e.read().decode("utf-8", "replace")
            if "invalid_grant" in cuerpo:
                d = self._leer()
                d.pop("refresh_token", None)
                d["problema"] = "Google cortó el permiso (puede pasar cada tanto): conectá Drive de nuevo"
                self._escribir(d)
                raise SinDrive(d["problema"]) from e
            raise SinDrive(f"Google respondió {e.code}: {cuerpo[:200]}") from e
        except urllib.error.URLError as e:
            raise SinDrive(f"no llego a Google: {e.reason}") from e

    def _token(self) -> str:
        with self._lock:
            if self._acceso and self._acceso[1] > time.time():
                return self._acceso[0]
            d = self._leer()
            if not d.get("refresh_token"):
                raise SinDrive("Drive no está conectado")
            r = self._formulario(TOKEN, {"client_id": d["client_id"], "client_secret": d["client_secret"],
                                         "refresh_token": d["refresh_token"], "grant_type": "refresh_token"})
            self._acceso = (r["access_token"], time.time() + int(r.get("expires_in", 3600)) - 60)
            return self._acceso[0]

    def _pedir(self, metodo: str, url: str, cuerpo: bytes | None = None, tipo: str | None = None) -> bytes:
        cabeza = {"Authorization": f"Bearer {self._token()}"}
        if tipo:
            cabeza["Content-Type"] = tipo
        req = urllib.request.Request(url, data=cuerpo, method=metodo, headers=cabeza)
        try:
            with urllib.request.urlopen(req, timeout=60, context=_ssl()) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            texto = e.read().decode("utf-8", "replace")
            if e.code == 401:
                self._acceso = None
            raise SinDrive(f"Drive respondió {e.code}: {texto[:300]}") from e
        except urllib.error.URLError as e:
            raise SinDrive(f"no llego a Drive: {e.reason}") from e

    def _json(self, metodo: str, url: str, cuerpo: bytes | None = None, tipo: str | None = None) -> dict:
        return json.loads(self._pedir(metodo, url, cuerpo, tipo) or b"{}")

    # ------------------------------------------------------------ archivos

    def carpeta(self) -> str:
        """La carpeta «Taller» (la crea el taller; se puede mover adonde uno quiera)."""
        d = self._leer()
        if d.get("carpeta"):
            try:
                m = self._json("GET", f"{API}/files/{d['carpeta']}?fields=id,trashed")
                if not m.get("trashed"):
                    return d["carpeta"]
            except SinDrive:
                pass
        meta = json.dumps({"name": CARPETA, "mimeType": "application/vnd.google-apps.folder"}).encode()
        m = self._json("POST", f"{API}/files?fields=id", meta, "application/json")
        d = self._leer()
        d["carpeta"] = m["id"]
        self._escribir(d)
        return m["id"]

    CAMPOS = "id,name,md5Checksum,modifiedTime,version,trashed,lastModifyingUser(displayName,emailAddress)"

    def crear(self, nombre: str, datos: bytes) -> dict:
        frontera = "taller-" + secrets.token_hex(8)
        meta = json.dumps({"name": f"{nombre}.drawio", "mimeType": TIPO_DRAWIO, "parents": [self.carpeta()]})
        cuerpo = (f"--{frontera}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n{meta}\r\n"
                  f"--{frontera}\r\nContent-Type: {TIPO_DRAWIO}\r\n\r\n").encode() + datos + f"\r\n--{frontera}--".encode()
        return self._json("POST", f"{SUBIDA}/files?uploadType=multipart&fields={self.CAMPOS}", cuerpo,
                          f"multipart/related; boundary={frontera}")

    def actualizar(self, archivo: str, datos: bytes) -> dict:
        return self._json("PATCH", f"{SUBIDA}/files/{archivo}?uploadType=media&fields={self.CAMPOS}", datos, TIPO_DRAWIO)

    def mirar(self, archivo: str) -> dict:
        return self._json("GET", f"{API}/files/{archivo}?fields={self.CAMPOS}")

    def bajar(self, archivo: str) -> bytes:
        return self._pedir("GET", f"{API}/files/{archivo}?alt=media")

    # ------------------------------------------------------------ con quién está compartido

    def permiso_de(self, archivo: str, email: str) -> dict | None:
        """El permiso de alguien sobre un archivo ({id, role}), o None."""
        r = self._json("GET", f"{API}/files/{archivo}/permissions?fields=permissions(id,type,role,emailAddress)")
        for p in r.get("permissions", []):
            if p.get("type") == "user" and (p.get("emailAddress") or "").lower() == email.lower():
                return {"id": p["id"], "role": p["role"]}
        return None

    def compartir(self, archivo: str, email: str, rol: str) -> dict:
        cuerpo = json.dumps({"type": "user", "role": rol, "emailAddress": email}).encode()
        return self._json("POST", f"{API}/files/{archivo}/permissions?fields=id,role", cuerpo, "application/json")

    def cambiar_permiso(self, archivo: str, permiso: str, rol: str) -> dict:
        return self._json("PATCH", f"{API}/files/{archivo}/permissions/{permiso}?fields=id,role",
                          json.dumps({"role": rol}).encode(), "application/json")

    def sacar_permiso(self, archivo: str, permiso: str) -> None:
        self._pedir("DELETE", f"{API}/files/{archivo}/permissions/{permiso}")


class Replica:
    """El hilo que mantiene iguales el plano del taller y su copia en Drive."""

    QUIETO_S = 4          # el plano tiene que estar quieto esto antes de subirlo
    CADA_S = 6            # cada cuánto se mira Drive

    def __init__(self, drive, dibujos):
        self.drive, self.dibujos = drive, dibujos
        mesa = dibujos.mesa
        with mesa._lock:
            mesa._db.executescript(ESQUEMA)
        self._despertar = threading.Event()
        self._hilo: threading.Thread | None = None
        self._parar = False

    # ------------------------------------------------------------ la tabla

    def _db(self):
        return self.dibujos.mesa._db

    def estado(self, nombre: str) -> EnDrive | None:
        with self.dibujos.mesa._lock:
            f = self._db().execute("select nombre, archivo, md5, base, estado, error, fecha from en_drive where nombre = ?",
                                   (nombre,)).fetchone()
        return EnDrive(*f) if f else None

    def todos(self) -> list[EnDrive]:
        with self.dibujos.mesa._lock:
            filas = self._db().execute("select nombre, archivo, md5, base, estado, error, fecha from en_drive "
                                       "order by nombre").fetchall()
        return [EnDrive(*f) for f in filas]

    def _poner(self, nombre: str, **campos) -> None:
        with self.dibujos.mesa._lock:
            previo = self._db().execute("select 1 from en_drive where nombre = ?", (nombre,)).fetchone()
            campos["fecha"] = time.time()
            if previo:
                sets = ", ".join(f"{k} = ?" for k in campos)
                self._db().execute(f"update en_drive set {sets} where nombre = ?", (*campos.values(), nombre))
            else:
                campos.setdefault("estado", "esperando")
                cols = ", ".join(["nombre", *campos])
                self._db().execute(f"insert into en_drive ({cols}) values ({', '.join('?' * (len(campos) + 1))})",
                                   (nombre, *campos.values()))
            self._db().commit()

    def poner(self, nombre: str) -> EnDrive:
        if not self.drive.conectado():
            raise SinDrive("primero conectá Drive (en /drive)")
        if not self.dibujos.existe(nombre):
            raise SinDrive(f"no hay ningún dibujo «{nombre}»")
        if not self.estado(nombre):
            self._poner(nombre, estado="esperando", error=None)
        self.despertar()
        return self.estado(nombre)

    def sacar(self, nombre: str) -> None:
        """Deja de replicar (el archivo en Drive queda, como copia vieja)."""
        with self.dibujos.mesa._lock:
            self._db().execute("delete from en_drive where nombre = ?", (nombre,))
            self._db().commit()

    # ------------------------------------------------------------ el hilo

    def arrancar(self) -> None:
        if self._hilo is None:
            self._hilo = threading.Thread(target=self._andar, name="taller-drive", daemon=True)
            self._hilo.start()

    def despertar(self) -> None:
        self._despertar.set()

    def _andar(self) -> None:
        while not self._parar:
            self._despertar.wait(self.CADA_S)
            self._despertar.clear()
            if not self.drive.conectado():
                continue
            for e in self.todos():
                try:
                    self.una_vuelta(e.nombre)
                except SinDrive as error:
                    self._poner(e.nombre, estado="error", error=str(error))
                except Exception as error:  # noqa: BLE001  (que un dibujo raro no frene a los demás)
                    self._poner(e.nombre, estado="error", error=f"{type(error).__name__}: {error}")

    def una_vuelta(self, nombre: str) -> None:
        """Una pasada para un dibujo: primero lo que cambió en Drive, después lo de acá."""
        from .mesa import sha256
        e = self.estado(nombre)
        if e is None:
            return
        ruta = self.dibujos.ruta(nombre, "plano")
        if not ruta.is_file():
            self.dibujos.espejar(nombre)
            if not ruta.is_file():
                return
        local = ruta.read_bytes()
        sha_local = sha256(local)
        if not e.archivo:                                             # la primera vez: se crea en Drive
            m = self.drive.crear(nombre, local)
            self._poner(nombre, archivo=m["id"], md5=m.get("md5Checksum"), base=sha_local, estado="al día", error=None)
            return
        m = self.drive.mirar(e.archivo)
        if m.get("trashed"):
            self._poner(nombre, estado="error", error="el archivo en Drive está en la papelera: sacalo de ahí, "
                                                      "o apagá y prendé «En mi Drive» para crear otro")
            return
        if m.get("md5Checksum") != e.md5:                             # alguien guardó en Drive
            remoto = self.drive.bajar(e.archivo)
            quien = (m.get("lastModifyingUser") or {}).get("displayName") or "alguien"
            if sha_local != e.base:                                   # y acá también cambió: tres manos
                from .caras import fusionar_plano
                base = self.dibujos.mesa.objetos / (e.base or "-")
                remoto = fusionar_plano(base.read_bytes() if base.is_file() else None, local, remoto)
            self.dibujos.guardar(nombre, "plano", remoto, f"{quien} (en Drive)", "desde Drive, con draw.io")
            nuevo = self.dibujos.ruta(nombre, "plano").read_bytes()
            if sha_local != e.base:                                   # lo juntado vuelve a Drive
                m = self.drive.actualizar(e.archivo, nuevo)
            self._poner(nombre, md5=m.get("md5Checksum"), base=sha256(nuevo), estado="al día", error=None)
            return
        if sha_local != e.base:                                       # cambió acá: se sube cuando queda quieto
            ultima = self.dibujos.ultima(nombre, "plano")
            if ultima and time.time() - ultima.fecha < self.QUIETO_S:
                self._poner(nombre, estado="subiendo")
                return
            m = self.drive.actualizar(e.archivo, local)
            self._poner(nombre, md5=m.get("md5Checksum"), base=sha_local, estado="al día", error=None)
        elif e.estado != "al día":
            self._poner(nombre, estado="al día", error=None)
