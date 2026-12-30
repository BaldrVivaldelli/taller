"""El pintor: un Chromium sin pantalla que pinta los dibujos con los mismos
editores con que se dibuja a mano (Excalidraw para el croquis, draw.io para el plano).

Se habla con Chromium por el protocolo de DevTools sobre un caño
(`--remote-debugging-pipe`: mensajes JSON separados por un byte nulo, el
navegador lee del descriptor 3 y escribe en el 4), sin puertos abiertos ni
librerías de por medio. El navegador queda abierto con la página
`/editores/pintar.html` del propio taller y pinta un dibujo por vez; si
algo falla, se cierra y la próxima vez arranca de nuevo.
"""
from __future__ import annotations

import asyncio
import base64
import fcntl
import itertools
import json
import os
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path


class NoPinta(Exception):
    """El pintor no pudo: no hay Chromium, o el editor no respondió."""


# donde suele estar un Chromium (o un Chrome, que sirve igual), si no lo dice TALLER_CHROMIUM
CHROMIUMS = ("chromium", "chromium-browser", "/usr/bin/chromium", "google-chrome", "google-chrome-stable",
             "/Applications/Chromium.app/Contents/MacOS/Chromium",
             "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")


def buscar_chromium() -> str | None:
    for candidato in (os.environ.get("TALLER_CHROMIUM"), *CHROMIUMS):
        hallado = candidato if candidato and "/" in candidato else shutil.which(candidato or "")
        if hallado and Path(hallado).is_file():
            return hallado
    return None


def _alto(fd: int) -> int:
    """El mismo caño en un descriptor de 10 para arriba: así el dup2 a 3 y 4 no pisa a otro."""
    nuevo = fcntl.fcntl(fd, fcntl.F_DUPFD_CLOEXEC, 10)
    os.close(fd)
    return nuevo


class _Cano:
    """La conexión con Chromium: manda comandos y espera sus respuestas por id."""

    def __init__(self, ejecutable: str, carpeta: str):
        cmd_r, self._cmd_w = (_alto(fd) for fd in os.pipe())
        self._resp_r, resp_w = (_alto(fd) for fd in os.pipe())

        def descriptores() -> None:          # en el hijo: el caño en 3 (lee) y 4 (escribe)
            os.dup2(cmd_r, 3)
            os.dup2(resp_w, 4)

        self.proceso = subprocess.Popen(
            [ejecutable, "--headless", "--remote-debugging-pipe", "--no-sandbox", "--disable-gpu",
             "--disable-dev-shm-usage", "--no-first-run", "--no-default-browser-check", "--mute-audio",
             "--hide-scrollbars", f"--user-data-dir={carpeta}", "about:blank"],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            preexec_fn=descriptores, pass_fds=(3, 4), close_fds=True)
        os.close(cmd_r)
        os.close(resp_w)
        self._ids = itertools.count(1)
        self._esperando: dict[int, tuple[asyncio.AbstractEventLoop, asyncio.Future]] = {}
        self._escribir = threading.Lock()
        self._lector = threading.Thread(target=self._leer, name="taller-pintor", daemon=True)
        self._lector.start()

    def _leer(self) -> None:
        resto = b""
        while True:
            try:
                bloque = os.read(self._resp_r, 1 << 16)
            except OSError:
                bloque = b""
            if not bloque:
                break
            resto += bloque
            while b"\0" in resto:
                mensaje, resto = resto.split(b"\0", 1)
                try:
                    datos = json.loads(mensaje)
                except ValueError:
                    continue
                espera = self._esperando.pop(datos.get("id"), None)
                if espera:
                    loop, fut = espera
                    loop.call_soon_threadsafe(lambda f=fut, d=datos: f.done() or f.set_result(d))
        for loop, fut in list(self._esperando.values()):       # se cortó: nadie espera para siempre
            loop.call_soon_threadsafe(lambda f=fut: f.done() or f.set_exception(NoPinta("Chromium se cerró")))
        self._esperando.clear()

    async def mandar(self, metodo: str, params: dict | None = None, sesion: str | None = None,
                     espera: float = 30) -> dict:
        id = next(self._ids)
        loop = asyncio.get_running_loop()
        fut = loop.create_future()
        self._esperando[id] = (loop, fut)
        mensaje = {"id": id, "method": metodo, "params": params or {}}
        if sesion:
            mensaje["sessionId"] = sesion
        datos = json.dumps(mensaje).encode() + b"\0"
        with self._escribir:
            vista = memoryview(datos)
            while vista:
                n = os.write(self._cmd_w, vista)
                vista = vista[n:]
        try:
            respuesta = await asyncio.wait_for(fut, espera)
        except asyncio.TimeoutError:
            self._esperando.pop(id, None)
            raise NoPinta(f"Chromium no respondió a {metodo} en {espera:.0f} s")
        if "error" in respuesta:
            raise NoPinta(f"{metodo}: {respuesta['error'].get('message')}")
        return respuesta.get("result", {})

    def cerrar(self) -> None:
        for fd in (self._cmd_w, self._resp_r):
            try:
                os.close(fd)
            except OSError:
                pass
        if self.proceso.poll() is None:
            self.proceso.terminate()
            try:
                self.proceso.wait(5)
            except subprocess.TimeoutExpired:
                self.proceso.kill()


class Pintor:
    def __init__(self, url_pagina: str, chromium: str | None = None):
        self.url = url_pagina
        self.chromium = chromium
        self._cano: _Cano | None = None
        self._sesion: str | None = None
        self._carpeta: str | None = None
        self._turno: asyncio.Lock | None = None

    async def _abrir(self) -> None:
        ejecutable = self.chromium or buscar_chromium()
        if not ejecutable:
            raise NoPinta("no hay Chromium ni Chrome en esta máquina (TALLER_CHROMIUM o chromium en el PATH)")
        self._carpeta = tempfile.mkdtemp(prefix="taller-pintor-")
        self._cano = _Cano(ejecutable, self._carpeta)
        destino = await self._cano.mandar("Target.createTarget", {"url": "about:blank"})
        unido = await self._cano.mandar("Target.attachToTarget", {"targetId": destino["targetId"], "flatten": True})
        self._sesion = unido["sessionId"]
        await self._cano.mandar("Page.enable", sesion=self._sesion)
        await self._cano.mandar("Page.navigate", {"url": self.url}, sesion=self._sesion)
        for _ in range(300):                     # hasta 30 s para que carguen los dos editores
            listo = await self._evaluar("window.croquisListo === true && window.planoListo === true", espera=5)
            if listo is True:
                return
            await asyncio.sleep(0.1)
        raise NoPinta("los editores no cargaron en 30 s (¿están los editores armados? make editores)")

    async def _evaluar(self, expresion: str, espera: float = 30):
        r = await self._cano.mandar("Runtime.evaluate", {"expression": expresion, "awaitPromise": True,
                                                          "returnByValue": True}, sesion=self._sesion, espera=espera)
        if r.get("exceptionDetails"):
            detalle = r["exceptionDetails"]
            texto = (detalle.get("exception") or {}).get("description") or detalle.get("text")
            raise NoPinta(f"el editor falló: {texto}")
        return (r.get("result") or {}).get("value")

    async def pintar(self, cara: str, datos: bytes) -> bytes:
        """El PNG de un croquis (JSON de Excalidraw) o de un plano (XML de draw.io)."""
        if self._turno is None:
            self._turno = asyncio.Lock()
        async with self._turno:
            try:
                if self._cano is None or self._cano.proceso.poll() is not None:
                    self.cerrar()
                    await self._abrir()
                texto = datos.decode("utf-8")
                funcion = "pintarCroquis" if cara == "croquis" else "pintarPlano"
                arg = json.loads(texto) if cara == "croquis" else texto
                url = await self._evaluar(f"window.{funcion}({json.dumps(arg, ensure_ascii=False)})", espera=40)
            except NoPinta:
                self.cerrar()
                raise
            if not isinstance(url, str) or not url.startswith("data:image/png;base64,"):
                raise NoPinta(f"el editor devolvió algo que no es un PNG: {str(url)[:80]}")
            return base64.b64decode(url.split(",", 1)[1])

    def cerrar(self) -> None:
        if self._cano:
            self._cano.cerrar()
        self._cano, self._sesion = None, None
        if self._carpeta:
            shutil.rmtree(self._carpeta, ignore_errors=True)
            self._carpeta = None
