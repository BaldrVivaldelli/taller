"""taller: el taller en tu máquina, el de casa, y del lado de la laptop, la vidriera.

    taller bolsillo                                      # el taller en esta máquina (http://localhost:8095)
    taller enlace                                        # el link para entrar a la página, una vez
    taller atlassian conectar                            # tu permiso en Atlassian: pizarras, tarjetas y accesos
    taller servir --raiz /var/lib/taller --token-archivo /etc/taller-secrets/token --url-publica https://…
    taller subir noche.trama invierno.trama faro.svg     # de tus archivos a la mesa
    taller escuchar                                      # cada vista nueva, a tu telón
    taller ver noche                                     # la última vista de noche, a tu telón
    taller instalar noche                                # el último master, al panel de telones
    taller aguja                                         # coser el cuaderno: un agente por Baldr escribe
    taller reservar logo.svg letra.otf                   # material de una marca: al telar, y un sello a la mesa
    taller atlassian conectar --bolsillo                 # el mismo permiso, para el taller de la laptop

Con qué taller habla el cliente: el de TALLER_URL o ~/.config/taller/url (tu
taller de casa, si tenés uno); si no hay ninguno dicho, el de esta máquina. El
token sale de TALLER_TOKEN o de ~/.config/taller/token. Ver `ajustes.py`.
"""
from __future__ import annotations

import argparse
import base64
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from . import ajustes
from .ajustes import FIRMA, LOCAL

ARCHIVO_DEL_TOKEN = ajustes.carpeta() / "token"


# ------------------------------------------------------------------ cliente

class Cliente:
    def __init__(self, url: str | None = None, token: str | None = None):
        self.url = (url or ajustes.url()).rstrip("/")
        self.token = token or os.environ.get("TALLER_TOKEN") or _leer_token(ARCHIVO_DEL_TOKEN)

    def pedir(self, metodo: str, ruta: str, datos: bytes | None = None, tipo: str | None = None, espera: float = 60):
        req = urllib.request.Request(self.url + ruta, data=datos, method=metodo,
                                     headers={"Authorization": f"Bearer {self.token}",
                                              **({"Content-Type": tipo} if tipo else {})})
        return urllib.request.urlopen(req, timeout=espera)

    def json(self, metodo: str, ruta: str, cuerpo: dict | None = None):
        datos = json.dumps(cuerpo).encode() if cuerpo is not None else None
        with self.pedir(metodo, ruta, datos, "application/json" if datos else None) as r:
            return json.loads(r.read() or b"null") if r.status != 204 else None

    def bajar(self, ruta: str, destino: Path) -> Path:
        """A `destino` de una vez: nunca a medio copiar encima de lo que telon reproduce."""
        destino.parent.mkdir(parents=True, exist_ok=True)
        tmp = destino.with_name(f".{destino.name}.llegando")
        with self.pedir("GET", ruta, espera=300) as r, tmp.open("wb") as f:
            shutil.copyfileobj(r, f)
        os.replace(tmp, destino)
        return destino

    def llamar(self, herramienta: str, **args) -> str:
        """Una herramienta MCP por la puerta HTTP, sin sesión (el taller es stateless)."""
        cuerpo = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": herramienta, "arguments": args}}
        req = urllib.request.Request(self.url + "/mcp", data=json.dumps(cuerpo).encode(), method="POST",
                                     headers={"Authorization": f"Bearer {self.token}", "Content-Type": "application/json",
                                              "Accept": "application/json, text/event-stream",
                                              "MCP-Protocol-Version": "2025-11-25"})
        with urllib.request.urlopen(req, timeout=120) as r:
            crudo = r.read().decode()
        mensaje = _ultimo_json(crudo)
        if "error" in mensaje:
            raise SystemExit(f"taller: {mensaje['error'].get('message')}")
        return "\n".join(c.get("text", "") for c in mensaje["result"]["content"] if c.get("type") == "text")


def _ultimo_json(crudo: str) -> dict:
    """La respuesta puede venir como JSON o como un flujo SSE con un `data:`."""
    crudo = crudo.strip()
    if crudo.startswith("{"):
        return json.loads(crudo)
    datos = [l[5:].strip() for l in crudo.splitlines() if l.startswith("data:")]
    return json.loads(datos[-1])


def _leer_token(ruta: Path) -> str:
    try:
        return ruta.read_text().strip()
    except FileNotFoundError:
        raise SystemExit(f"taller: falta el token (TALLER_TOKEN o {ruta}); `taller bolsillo` hace uno la primera vez")


def token_de_esta_maquina() -> str:
    """El token del taller de esta máquina: el que haya, o uno nuevo la primera vez."""
    dado = os.environ.get("TALLER_TOKEN")
    if dado:
        return dado
    if not ARCHIVO_DEL_TOKEN.exists():
        import secrets
        ARCHIVO_DEL_TOKEN.parent.mkdir(parents=True, exist_ok=True)
        descriptor = os.open(ARCHIVO_DEL_TOKEN, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(descriptor, "w") as f:
            f.write(secrets.token_urlsafe(32) + "\n")
        print(f"taller: hice un token nuevo en {ARCHIVO_DEL_TOKEN} (es la llave de tu taller: no lo compartas)")
    return _leer_token(ARCHIVO_DEL_TOKEN)


# ------------------------------------------------------------------ telón

def cargar_en_telon(ruta: Path) -> bool:
    """Lo mismo que hace telar: se lo manda al telon que corre; si no corre, no arranca uno."""
    telon = shutil.which("telon") or str(Path.home() / ".local/bin/telon")
    if not Path(telon).exists():
        print(f"taller: no encuentro telon; el tejido está en {ruta}")
        return False
    if subprocess.run([telon, "ctl", "estado"], capture_output=True).returncode != 0:
        print(f"taller: telon no está corriendo; para verlo: telon {ruta}")
        return False
    r = subprocess.run([telon, "ctl", "cargar", str(ruta)], capture_output=True, text=True)
    print(r.stdout.strip() or r.stderr.strip())
    return r.returncode == 0


def vistas() -> Path:
    return Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "telar" / "tejidos"


def traer_vista(c: Cliente, t: dict) -> Path:
    destino = vistas() / f"{t['trama']}.vista.mp4"
    c.bajar(f"/trabajos/{t['id']}/tejido.png", destino.with_suffix(".png"))
    return c.bajar(f"/trabajos/{t['id']}/tejido.mp4", destino)


# ------------------------------------------------------------------ órdenes

def por_donde_se_entra(url_publica: str | None, hosts: list[str] | None, puerto: int) -> tuple[str, list[str]]:
    """La dirección pública del taller de casa y los Host que acepta su puerta MCP: lo
    dicho al servir, si no TALLER_URL (o ~/.config/taller/url), si no esta máquina."""
    from urllib.parse import urlparse
    url = (url_publica or ajustes.url_de_casa() or f"http://localhost:{puerto}").rstrip("/")
    return url, [h for h in hosts or [urlparse(url).hostname or "localhost"] if h]


def servir(a) -> int:
    import uvicorn
    from .puertas import Taller
    token = _leer_token(Path(a.token_archivo))
    url, hosts = por_donde_se_entra(a.url_publica, a.host, a.puerto)
    taller = Taller(Path(a.raiz), token, url, hosts, local=f"http://127.0.0.1:{a.puerto}")
    # solo en casa: al bolsillo los dibujos le llegan de acá, ya corregidos
    corregidos = taller.dibujos.poner_la_letra()
    if corregidos:
        print(f"la letra del croquis, a la medida de sus cajas en {len(corregidos)} dibujos", flush=True)
    uvicorn.run(taller.app(), host="127.0.0.1", port=a.puerto, proxy_headers=True,
                forwarded_allow_ips="127.0.0.1", log_level="info")
    return 0


def bolsillo(a) -> int:
    """El taller en esta máquina (http://localhost:8095). Si tenés un taller de casa
    (`--casa`, TALLER_URL o ~/.config/taller/url), es su bolsillo: cada pocos minutos
    prueba si llega y, si llega, sincroniza los dibujos. Si no, es tu taller y listo."""
    import uvicorn
    from .bolsillo import Bolsillo
    from .puertas import Taller
    token = token_de_esta_maquina()
    raiz = Path(a.raiz).expanduser()
    raiz.mkdir(parents=True, exist_ok=True)
    url = f"http://localhost:{a.puerto}"
    casa = (a.casa or ajustes.url_de_casa() or "").rstrip("/")
    if casa in (url, f"http://127.0.0.1:{a.puerto}"):
        casa = ""                                   # este mismo taller no es su propia casa
    taller = Taller(raiz, token, url, ["localhost"], local=f"http://127.0.0.1:{a.puerto}")
    if casa:
        taller.bolsillo = Bolsillo(taller.dibujos, casa, token)
        print(f"el bolsillo: {url}/dibujos, y la vuelta con casa ({casa}) cuando se llega")
    else:
        print(f"el taller: {url}/dibujos")
    # el cliente habla con casa, si hay una dicha: para entrar a este hay que nombrarlo
    de_aca = "" if url == ajustes.url() else f"TALLER_URL={url} "
    print(f"para entrar a la página la primera vez: {de_aca}taller enlace")
    uvicorn.run(taller.app(), host="127.0.0.1", port=a.puerto, log_level="warning")
    return 0


def en_orden_de_uso(tramas: list[Path]) -> list[Path]:
    """Cada trama después de las que usa (`usar X`), entre las que se suben juntas."""
    import re
    usa = {r.stem: set(re.findall(r"^\s*usar\s+(\S+)", r.read_text(encoding="utf-8"), re.M)) for r in tramas}
    por_nombre = {r.stem: r for r in tramas}
    orden: list[Path] = []
    def poner(nombre: str, camino: tuple[str, ...] = ()) -> None:
        if por_nombre[nombre] in orden or nombre in camino:
            return
        for dep in usa[nombre]:
            if dep in por_nombre:
                poner(dep, camino + (nombre,))
        orden.append(por_nombre[nombre])
    for r in tramas:
        poner(r.stem)
    return orden


def subir(a) -> int:
    """Primero los adjuntos, después cada trama detrás de las bibliotecas que usa."""
    c = Cliente()
    rutas = [Path(r) for r in a.archivos]
    adjuntos = [r for r in rutas if r.suffix != ".trama"]
    tramas = en_orden_de_uso([r for r in rutas if r.suffix == ".trama"])
    for r in adjuntos:
        print(c.llamar("adjuntar", archivo=r.name, contenido_base64=base64.b64encode(r.read_bytes()).decode(),
                       autor=a.autor, nota=a.nota or f"subido desde {r}").splitlines()[0])
    rc = 0
    for r in tramas:
        respuesta = c.llamar("escribir", nombre=r.stem, texto=r.read_text(encoding="utf-8"),
                             autor=a.autor, nota=a.nota or f"subida desde {r}")
        print(f"{r.stem}: " + respuesta.splitlines()[0])
        rc |= respuesta.startswith("no entró")
    return rc


def escuchar(a) -> int:
    """La vidriera: mientras corre, cada vista nueva va al telón."""
    c = Cliente()
    print(f"taller: escucho {c.url} (Ctrl-C para dejar)")
    while True:
        try:
            with c.pedir("GET", "/eventos", espera=90) as r:
                evento = None
                for linea in r:
                    linea = linea.decode().rstrip("\n")
                    if linea.startswith("event:"):
                        evento = linea[6:].strip()
                    elif linea.startswith("data:") and evento == "tejido":
                        t = json.loads(linea[5:])
                        if t["estado"] != "listo":
                            print(f"taller: el {t['modo']} de {t['trama']} falló (trabajo {t['id']})")
                        elif a.masters and t["modo"] == "master" and t.get("no_pasa"):
                            # nada que no pase el trasluz se instala solo: lo decide quien lo mira
                            print(f"taller: el master de {t['trama']} no pasa el trasluz ({', '.join(t['no_pasa'])}): "
                                  f"no lo instalo. Si lo querés igual, «Mandar a mi telón» desde la página, o "
                                  f"`taller instalar {t['trama']}`")
                        elif t["modo"] == "vista" or (a.masters and t["modo"] == "master"):
                            print(f"taller: {t['modo']} nueva de {t['trama']} (de {t['autor']})")
                            cargar_en_telon(traer_vista(c, t)) if t["modo"] == "vista" else instalar_trabajo(c, t)
                    elif linea.startswith("data:") and evento == "mostrar":
                        # "mandar a mi telón", desde la página: se carga aunque sea un master
                        t = json.loads(linea[5:])
                        print(f"taller: te mandaron {t['trama']} ({t['modo']}) desde la página")
                        cargar_en_telon(traer_vista(c, t) if t["modo"] == "vista" else instalar_trabajo(c, t))
        except KeyboardInterrupt:
            print()
            return 0
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            print(f"taller: se cortó ({e}); vuelvo a escuchar en 5 s")
            time.sleep(5)


def ver(a) -> int:
    c = Cliente()
    try:
        t = c.json("GET", f"/tramas/{a.nombre}/ultimo?modo=vista")
    except urllib.error.HTTPError as e:
        raise SystemExit(f"taller: {e.read().decode() or e}")
    return 0 if cargar_en_telon(traer_vista(c, t)) else 1


def instalar_trabajo(c: Cliente, t: dict) -> Path:
    destino = Path("~/.config/omarchy/telones").expanduser() / f"{t['trama']}.mp4"
    c.bajar(f"/trabajos/{t['id']}/tejido.png", destino.with_suffix(".png"))
    c.bajar(f"/trabajos/{t['id']}/tejido.mp4", destino)
    print(f"taller: {destino} (el panel de telones ya lo lista)")
    return destino


def instalar(a) -> int:
    c = Cliente()
    try:
        t = c.json("GET", f"/tramas/{a.nombre}/ultimo?modo=master")
    except urllib.error.HTTPError as e:
        raise SystemExit(f"taller: {e.read().decode() or e}")
    instalar_trabajo(c, t)
    fallas = ((t.get("revision") or {}).get("trasluz") or {}).get("fallas") or {}
    if (no_pasa := [m for clase in ("trama", "telar") for m in fallas.get(clase) or []]):
        print(f"taller: ojo, este master no pasa el trasluz ({', '.join(no_pasa)}); lo instalé porque lo pediste")
    return 0


def enlace(a) -> int:
    """El link para entrar a la página, una vez por navegador. El token va
    después del #: el navegador no lo manda en el pedido ni queda en logs."""
    from urllib.parse import urlparse
    c = Cliente()
    url = f"{c.url}/entrar#{c.token}"
    en_esta_maquina = urlparse(c.url).hostname in ("localhost", "127.0.0.1")
    if en_esta_maquina:                  # a un taller de acá no se llega desde otro dispositivo
        print("Abrilo en el navegador de esta máquina; entra una vez y queda guardado.")
    else:
        print("Abrilo en el celular (o escaneá el QR); entra una vez y queda guardado.")
    print("Es como el token: no lo compartas.\n")
    if not en_esta_maquina and shutil.which("qrencode") and not a.sin_qr:
        subprocess.run(["qrencode", "-t", "ANSIUTF8", "-m", "2", url])
    print(url)
    return 0


def confluence(a) -> int:
    """El permiso de Atlassian para las pizarras: se da acá (el navegador vuelve a
    localhost, que es la vuelta que Atlassian deja) y la llave queda en el taller."""
    from .confluence import SinConfluence, permiso_en_la_laptop
    # cada taller con su propia llave: Atlassian rota la de renovación en cada uso, así que
    # dos talleres con la misma se la pisarían
    c = Cliente(LOCAL if getattr(a, "bolsillo", False) else None)
    if a.que == "estado":
        with c.pedir("GET", "/confluence", espera=30) as r:
            print("conectado" if b"Conectado a" in r.read() else "sin conectar: taller confluence conectar")
        return 0
    try:
        llave = permiso_en_la_laptop()
    except SinConfluence as e:
        print(f"taller: {e}", file=sys.stderr)
        return 1
    try:
        r = c.json("POST", "/confluence/llave", llave)
    except urllib.error.HTTPError as e:
        print(f"taller: el taller no guardó la llave: {e.read().decode('utf-8', 'replace')}", file=sys.stderr)
        return 1
    print(f"Listo: Atlassian conectado a {r['sitio']} (pizarras, tarjetas y accesos)"
          + (" en el bolsillo." if getattr(a, "bolsillo", False) else "."))
    return 0


def reservar(a) -> int:
    """El material de una marca vive solo en el telar: se copia a su máquina por ssh
    (a ~/.local/share/telar/reservado/<sha>), se verifica allá, y a la mesa va un
    sello con el nombre y el sha. Ni el taller ni los agentes ven el archivo."""
    import hashlib
    c = Cliente()
    rc = 0
    for r in (Path(x) for x in a.archivos):
        datos = r.read_bytes()
        sha = hashlib.sha256(datos).hexdigest()
        nombre = a.como if a.como and len(a.archivos) == 1 else r.name
        destino = f".local/share/telar/reservado/{sha}"
        copia = subprocess.run(["ssh", a.telar, f"mkdir -p .local/share/telar/reservado && cat > {destino}.llegando "
                                f"&& mv {destino}.llegando {destino} && sha256sum {destino}"],
                               input=datos, capture_output=True)
        if copia.returncode != 0 or sha not in copia.stdout.decode():
            print(f"{r.name}: no llegó bien a {a.telar}: {copia.stderr.decode().strip()[:300]}")
            rc = 1
            continue
        print(f"{nombre}: " + c.llamar("reservar", archivo=nombre, sha256=sha, autor=a.autor,
                                       nota=a.nota or f"reservado desde {r}").splitlines()[0])
    return rc


def aguja(a) -> int:
    """La pieza entre la página y Baldr: mientras corre, lo que se pide en el
    cuaderno lo escribe un agente, lo teje el telar y lo mira la revisión."""
    from .aguja import Aguja, Baldr
    log = Path(a.espacio).expanduser().parent / "baldr.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    try:
        return Aguja(Cliente(), Baldr(a.baldr, log=log), Path(a.espacio).expanduser(), nombre=a.nombre,
                     con=a.con, rondas=a.rondas, ojo=None if a.sin_ojo else a.ojo,
                     espacio_ojo=Path(a.espacio_ojo).expanduser(), saber=Path(a.saber).expanduser(),
                     charla=not a.sin_charla, espacio_charla=Path(a.espacio_charla).expanduser(),
                     bolsillo=None if a.sin_bolsillo else a.bolsillo,
                     espacio_bolsillo=Path(a.espacio_bolsillo).expanduser()
                     ).correr(una_vez=a.una_vez)
    except KeyboardInterrupt:
        print()
        return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="taller", description="El taller: donde se dibuja con agentes y a mano, "
                                "y donde viven las tramas.")
    sub = p.add_subparsers(dest="orden", required=True)
    s = sub.add_parser("servir", help="levantar el taller de casa (en un servidor, detrás de un proxy)")
    s.add_argument("--raiz", default="/var/lib/taller")
    s.add_argument("--token-archivo", default="/etc/taller-secrets/token")
    s.add_argument("--puerto", type=int, default=8095)
    s.add_argument("--url-publica", default=None,
                   help="por dónde se entra desde afuera (https://taller.example.net); si no, TALLER_URL")
    s.add_argument("--host", action="append", default=None,
                   help="Host aceptado detrás del proxy (por defecto, el de la URL pública)")
    u = sub.add_parser("subir", help="tus tramas y adjuntos a la mesa (adjuntos primero, después bibliotecas)")
    u.add_argument("archivos", nargs="+")
    u.add_argument("--autor", default=FIRMA)
    u.add_argument("--nota", default="")
    e = sub.add_parser("escuchar", help="la vidriera: cada vista nueva, a tu telón, hasta Ctrl-C")
    e.add_argument("--masters", action="store_true", help="también instalar cada master nuevo en el panel")
    v = sub.add_parser("ver", help="la última vista de una trama, a tu telón")
    v.add_argument("nombre")
    i = sub.add_parser("instalar", help="el último master de una trama, al panel de telones")
    i.add_argument("nombre")
    n = sub.add_parser("enlace", help="el link (y el QR) para entrar a la página desde el celular")
    n.add_argument("--sin-qr", action="store_true")
    g = sub.add_parser("aguja", help="coser el cuaderno: un agente por Baldr escribe, el telar teje, la revisión mira")
    g.add_argument("--con", choices=["claude", "codex", "kiro-cli"],
                   help="el agente cuando la nota no pide ninguno (por defecto Claude, si Baldr lo tiene)")
    g.add_argument("--rondas", type=int, default=5, help="cuántas veces puede escribir el agente por mano")
    g.add_argument("--ojo", choices=["claude", "codex", "kiro-cli"], default="claude",
                   help="quién mira los cuadros contra el encargo (sin leer la trama)")
    g.add_argument("--sin-ojo", action="store_true", help="que nadie mire los cuadros contra el encargo")
    g.add_argument("--espacio", default="~/.local/share/taller/aguja", help="la carpeta donde trabaja el agente")
    g.add_argument("--espacio-ojo", default="~/.local/share/taller/ojo", help="la carpeta donde mira el ojo")
    g.add_argument("--saber", default="~/.config/taller/saber",
                   help="saberes de marca y oficio (cada .md empieza con «palabras: …»)")
    g.add_argument("--nombre", default=None, help="cómo se llama esta aguja en el taller")
    g.add_argument("--baldr", default="baldr-router")
    g.add_argument("--una-vez", action="store_true", help="coser una mano y salir")
    g.add_argument("--sin-charla", action="store_true", help="no atender la charla de los dibujos")
    g.add_argument("--espacio-charla", default="~/.local/share/taller/charla",
                   help="la carpeta donde piensa Kiro la charla de los dibujos")
    g.add_argument("--bolsillo", default=LOCAL,
                   help="el bolsillo (el taller en la laptop): su charla también se atiende")
    g.add_argument("--sin-bolsillo", action="store_true", help="no atender la charla del bolsillo")
    g.add_argument("--espacio-bolsillo", default="~/.local/share/taller/charla-bolsillo",
                   help="la carpeta donde piensa Kiro la charla del bolsillo")
    r = sub.add_parser("reservar", help="material de una marca: a la máquina del telar, y a la mesa solo su sello")
    r.add_argument("archivos", nargs="+")
    r.add_argument("--como", help="el nombre en la mesa (con un solo archivo)")
    r.add_argument("--telar", default="gpu", help="la máquina del obrero, como la conoce ssh")
    r.add_argument("--autor", default=FIRMA)
    r.add_argument("--nota", default="")
    b = sub.add_parser("bolsillo", help="el taller en esta máquina; si tenés uno en casa, sincroniza con él al llegar")
    b.add_argument("--raiz", default="~/.local/share/taller/bolsillo")
    b.add_argument("--puerto", type=int, default=8095)
    b.add_argument("--casa", default=None,
                   help="el taller de casa (por defecto TALLER_URL o ~/.config/taller/url; sin ninguno, no sincroniza)")
    for nombre in ("atlassian", "confluence"):
        cf = sub.add_parser(nombre, help="tu permiso en Atlassian (pizarras de Confluence, tarjetas de Jira, accesos): "
                                         "conectar o estado")
        cf.add_argument("que", choices=["conectar", "estado"])
        cf.add_argument("--bolsillo", action="store_true",
                        help=f"para el taller de la laptop ({LOCAL}), con su propia llave")
    a = p.parse_args(argv)
    sys.stdout.reconfigure(line_buffering=True)
    return {"servir": servir, "subir": subir, "escuchar": escuchar, "ver": ver, "instalar": instalar,
            "enlace": enlace, "aguja": aguja, "reservar": reservar, "confluence": confluence, "atlassian": confluence,
            "bolsillo": bolsillo}[a.orden](a)


if __name__ == "__main__":
    raise SystemExit(main())
