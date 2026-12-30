"""La aguja, en la charla de un dibujo: el lado de la laptop.

Corre en su propio hilo, al lado de la aguja de las tramas, así un mensaje no
espera a que termine una trama. Toma un turno (`/charla/siguiente`), arma la
carpeta del agente desde cero y se lo pasa por Baldr a Kiro con el perfil
`taller-charla`: Kiro solo lee y escribe archivos en esa carpeta (su
herramienta le niega cualquier otra cosa). Lo que deja se sube al taller:

    RESPUESTA.md   lo que le dice a la persona (siempre)
    CAMBIOS.trazo  una puntada para el dibujo abierto (si conviene dibujarlo);
                   si no entra, Kiro la corrige una vez con los errores
    PREGUNTA.json  {"pregunta", "opciones"}: si le falta un dato
    ACCIONES.json  lo de afuera que propone (Jira, Confluence, Drive), con la
                   forma de ACCIONES-POSIBLES.md (el catálogo que manda el
                   taller): el taller lo revisa y se lo muestra a la persona como
                   un pedido de permiso; Kiro nunca lo hace

«Parar» en la página corta a Kiro: la aguja mira el turno cada pocos segundos.

La charla general (la de la mesa de dibujo, no la de un dibujo) trabaja igual,
pero en vez de DIBUJO.trazo lee DIBUJOS.md (todos los dibujos, como trazo) y,
si conviene dibujar, dice en DIBUJO.json en cuál (uno nuevo o uno que existe).

Cada respuesta lleva lo que gastó: los créditos de Kiro (Baldr los lee del
flujo JSON de Kiro) y los segundos.

Hay dos charlas, cada una en su hilo y su carpeta: la del taller de casa y la
del bolsillo (el taller en la laptop, donde se dibuja cuando no se llega a
casa). Lo que Kiro dibuja en el bolsillo viaja a casa con la vuelta de siempre.
"""
from __future__ import annotations

import json
import shutil
import subprocess
import threading
import time
import urllib.error
from pathlib import Path

from .aguja import Parado, falla_de_baldr, resumen
from .ajustes import LOCAL, PERSONA, con_nombre
from .manos import nombre_del_agente

ESPACIO = Path("~/.local/share/taller/charla").expanduser()
ESPACIO_BOLSILLO = Path("~/.local/share/taller/charla-bolsillo").expanduser()
BOLSILLO = LOCAL                        # el taller en la laptop (`taller bolsillo`), para cuando no se llega a casa
AGENTE = "kiro-cli"
PERFIL = "taller-charla"
MAX_ACCIONES = 20
MAX_HISTORIA = 30

TAREA = con_nombre("""Sos Baldr en la charla del dibujo «{dibujo}» del taller de @persona. Trabajás solo con los archivos \
de esta carpeta.

@persona te escribió: está en PEDIDO.md. Lo que hablaron antes está en CHARLA.md. El dibujo como está ahora \
está en DIBUJO.trazo, escrito en el lenguaje del trazo (la guía entera es GUIA-DE-DIBUJO.md).

Hacé esto:
1. RESPUESTA.md (siempre): contestale a @persona en castellano rioplatense, con vos, corto y claro, en markdown \
simple. No le hables de los archivos ni de cómo trabajás.
2. CAMBIOS.trazo (solo si conviene): si lo que contestás se entiende mejor dibujado (un flujo, un sistema, unos \
pasos, unas partes) o @persona pidió cambiar el dibujo, escribí la puntada en el lenguaje del trazo: solo lo que \
agregás, cambiás o quitás, con los nombres que ya tiene DIBUJO.trazo. Se dibuja en el {destino} que tiene abierto \
y lo ve al instante. Si no hace falta dibujar, no crees el archivo.
3. PREGUNTA.json (solo si te falta un dato para hacerlo bien; no adivines): \
{{"pregunta": "...", "opciones": ["...", "..."]}} con 2 a 4 opciones cortas. En RESPUESTA.md decí en una línea \
por qué preguntás.
4. ACCIONES.json (solo si lo pedido necesita algo fuera del taller: crear o cambiar tarjetas de Jira, dar o \
sacar accesos en Confluence, compartir en Drive): no lo hagas ni lo intentes; proponé la lista exacta, con la \
forma de ACCIONES-POSIBLES.md, para que @persona la apruebe. AFUERA.md dice qué está conectado y dónde está este \
dibujo afuera. En RESPUESTA.md contá en una línea qué vas a pedir que apruebe.

No escribas ningún otro archivo ni nada fuera de esta carpeta.""")

CRITERIOS = con_nombre(
    "Existe RESPUESTA.md y contesta lo que pidió @persona en PEDIDO.md. Si existe CAMBIOS.trazo, sigue "
    "GUIA-DE-DIBUJO.md. Si existe PREGUNTA.json, es JSON válido con la forma pedida. Si existe "
    "ACCIONES.json, es JSON válido y cada acción sigue ACCIONES-POSIBLES.md con sus datos completos.")

ARREGLAR = """El trazo de CAMBIOS.trazo no entró al dibujo: los errores, con su renglón y cómo arreglarlo, están \
en ERRORES-DEL-TRAZO.md. Corregí CAMBIOS.trazo siguiendo GUIA-DE-DIBUJO.md y los nombres de DIBUJO.trazo. \
No toques los demás archivos."""

CRITERIOS_ARREGLAR = "CAMBIOS.trazo sigue GUIA-DE-DIBUJO.md y corrige cada error de ERRORES-DEL-TRAZO.md."

TAREA_GENERAL = con_nombre("""Sos Baldr en la charla general del taller de @persona: la de la mesa de dibujo, no la de un dibujo. \
Trabajás solo con los archivos de esta carpeta.

@persona te escribió: está en PEDIDO.md. Lo que hablaron antes está en CHARLA.md. Los dibujos que hay, cada uno \
escrito en el lenguaje del trazo, están en DIBUJOS.md (la guía del trazo es GUIA-DE-DIBUJO.md).

Hacé esto:
1. RESPUESTA.md (siempre): contestale a @persona en castellano rioplatense, con vos, corto y claro, en markdown \
simple. No le hables de los archivos ni de cómo trabajás.
2. DIBUJO.json y CAMBIOS.trazo (solo si pidió dibujar algo, o si se entiende mucho mejor dibujado): en \
DIBUJO.json {{"nombre": "...", "cara": "plano" | "croquis"}} dice dónde: para uno que ya existe, su nombre tal \
cual está en DIBUJOS.md (y en CAMBIOS.trazo usás los nombres de sus piezas); para uno nuevo, un nombre corto con \
letras, números y guiones que no esté en DIBUJOS.md. CAMBIOS.trazo es la puntada, en el lenguaje del trazo.
3. PREGUNTA.json (solo si te falta un dato; no adivines): {{"pregunta": "...", "opciones": ["...", "..."]}} con 2 \
a 4 opciones cortas. En RESPUESTA.md decí en una línea por qué preguntás.
4. ACCIONES.json (solo si lo pedido necesita algo fuera del taller): no lo hagas ni lo intentes; proponé la lista \
exacta con la forma de ACCIONES-POSIBLES.md. Acá no hay un dibujo abierto: para Confluence, la página va con su \
link (no «pizarra»), y Drive no se puede (se comparte desde la charla de cada dibujo).

No escribas ningún otro archivo ni nada fuera de esta carpeta.""")

CRITERIOS_GENERAL = con_nombre(
    "Existe RESPUESTA.md y contesta lo que pidió @persona en PEDIDO.md. Si existe CAMBIOS.trazo, "
    "existe DIBUJO.json con nombre y cara, y el trazo sigue GUIA-DE-DIBUJO.md. Si existen "
    "PREGUNTA.json o ACCIONES.json, son JSON válido con la forma pedida.")

ARREGLAR_GENERAL = """El trazo de CAMBIOS.trazo no entró al dibujo que dice DIBUJO.json: los errores, con su \
renglón y cómo arreglarlo, están en ERRORES-DEL-TRAZO.md. Corregí CAMBIOS.trazo siguiendo GUIA-DE-DIBUJO.md y los \
nombres de ese dibujo en DIBUJOS.md. No toques los demás archivos."""

MAX_DIBUJOS = 40

CONTEXTO = con_nombre(
            "No podés correr comandos ni hace falta: el taller valida el trazo, lo acomoda y lo dibuja. "
            "@persona no lee los archivos: solo ve RESPUESTA.md, el dibujo, la pregunta y las acciones. "
            "Un dibujo del taller tiene tres caras que son el mismo dibujo: el croquis (Excalidraw, a mano), el plano "
            "(draw.io, prolijo) y la pizarra, que es el plano publicado en Confluence como pizarra (whiteboard). "
            "Si @persona lo pidió, el plano también está en su Google Drive como archivo .drawio. "
            "Lo de afuera (Jira, Confluence, Drive) nunca lo hacés vos: lo proponés y el taller lo hace cuando "
            "@persona lo permite; en CHARLA.md ves cómo terminó cada acción que propusiste antes.")

QUE_CARA = {"croquis": "el croquis (Excalidraw, a mano)", "plano": "el plano (draw.io, prolijo)",
            "pizarra": "la pizarra (la de Confluence, que sale del plano)"}


def charla_md(dibujo: str, historia: list[dict]) -> str:
    """Lo hablado, para el agente: lo más viejo arriba."""
    renglones = [f"# Lo hablado en la charla de «{dibujo}»" if dibujo else "# Lo hablado en la charla general", ""]
    if not historia:
        renglones.append("(Es el primer mensaje.)")
    for m in historia[-MAX_HISTORIA:]:
        texto = (m.get("texto") or "").strip()
        if m["quien"] != "baldr":             # lo que escribió la persona
            nota = {"parado": " (lo paró antes de que contestaras)",
                    "falló": " (no se pudo contestar)"}.get(m.get("estado") or "", "")
            renglones.append(f"**{PERSONA}:** {texto}{nota}")
        elif m["tipo"] == "pregunta":
            opciones = " / ".join(m.get("datos", {}).get("opciones", []))
            respuesta = m.get("datos", {}).get("respuesta")
            renglones.append(f"**Baldr preguntó:** {texto}" + (f" (opciones: {opciones})" if opciones else "")
                             + (f" → {PERSONA} contestó: {respuesta}" if respuesta else ""))
        elif m["tipo"] == "acciones":
            renglones.append("**Baldr propuso hacer afuera:**"
                             + (f" ({PERSONA} pidió corregirlas)" if m.get("estado") == "corregida" else ""))
            for a in m.get("datos", {}).get("acciones", []):
                renglones.append(f"- [{a.get('sistema') or 'afuera'}] {a.get('describe') or a.get('que', '')} → "
                                 + como_quedo(a))
        else:
            dibujo_hecho = m.get("datos", {}).get("dibujo")
            donde = (f" de «{dibujo_hecho['nombre']}»" if dibujo_hecho and dibujo_hecho.get("nombre") else "")
            renglones.append(f"**Baldr:** {texto}" + (f" (y lo dibujó en el {dibujo_hecho['cara']}{donde})"
                                                      if dibujo_hecho else ""))
        renglones.append("")
    return "\n".join(renglones)


def como_quedo(a: dict) -> str:
    """Cómo terminó una acción propuesta, en pocas palabras (para CHARLA.md)."""
    estado = a.get("estado", "propuesta")
    resultado = a.get("resultado") or {}
    if estado == "hecha":
        return "hecha" + (f": {resultado['texto']}" if resultado.get("texto") else "") + \
            (f" ({resultado['url']})" if resultado.get("url") else "")
    return {"propuesta": f"esperando que {PERSONA} la permita", "haciendo": "haciéndose",
            "no": f"{PERSONA} no la permitió", "deshecha": "hecha y después deshecha",
            "deshaciendo": "deshaciéndose",
            "falló": f"falló: {a.get('error') or '?'}",
            "imposible": f"no se podía hacer así: {a.get('problema') or '?'}"}.get(estado, estado)


def afuera_md(encargo: dict) -> str:
    """Qué está conectado y dónde está el dibujo afuera."""
    af = encargo.get("afuera") or {}
    problemas = af.get("problemas") or {}
    renglones = ["# Afuera, ahora", ""]
    for sistema, nombre in (("jira", "Jira"), ("confluence", "Confluence"), ("drive", "Drive")):
        renglones.append(f"- {nombre}: " + ("conectado" if af.get(sistema) else
                                            f"no se puede ahora ({problemas.get(sistema, 'sin conectar')})"))
    renglones.append("")
    renglones.append(f"- La pizarra de este dibujo en Confluence: {af['pizarra']}" if af.get("pizarra")
                     else "- Este dibujo todavía no está como pizarra en Confluence (para darle acceso a alguien "
                          "a la pizarra, primero hay que ponerla).")
    renglones.append(f"- El plano en Drive: {af['en_drive']}" if af.get("en_drive")
                     else "- El plano de este dibujo no está en Drive (no se puede compartir todavía).")
    return "\n".join(renglones) + "\n"


def pedido_md(encargo: dict) -> str:
    turno = encargo["turno"]
    partes = [f"# Lo que te escribió {PERSONA}", "", turno["texto"].strip(), ""]
    if encargo["dibujo"]:
        cara = encargo.get("cara") or encargo["destino"]
        partes.append(f"Está mirando {QUE_CARA.get(cara, cara)} del dibujo «{encargo['dibujo']}».")
    else:
        partes.append("Está en la mesa de dibujo (la charla general): no tiene ningún dibujo abierto.")
    elegidas = turno.get("datos", {}).get("elegidas") or []
    if elegidas:
        partes.append("Antes de escribir eligió estas piezas en el dibujo (habla de ellas): "
                      + ", ".join(elegidas) + ".")
    responde = turno.get("datos", {}).get("responde")
    if responde:
        pregunta = next((m for m in encargo.get("historia", []) if m["id"] == responde), None)
        if pregunta:
            partes.append(f"Es la respuesta a tu pregunta: «{pregunta['texto'].strip()}».")
    corrige = turno.get("datos", {}).get("corrige")
    if corrige:
        propuesta = next((m for m in encargo.get("historia", []) if m["id"] == corrige), None)
        if propuesta:
            partes += ["", f"{PERSONA} quiere que corrijas las acciones que propusiste (no se hizo ninguna). "
                       "Eran estas:"]
            partes += [f"- [{a.get('sistema')}] {a.get('describe') or a.get('que')} "
                       f"(datos: {json.dumps(a.get('datos', {}), ensure_ascii=False)})"
                       for a in propuesta.get("datos", {}).get("acciones", [])]
            partes.append("Proponé de nuevo en ACCIONES.json, corregidas según lo que dice arriba.")
    return "\n".join(partes) + "\n"


def dibujos_md(dibujos: list[dict]) -> str:
    """Todos los dibujos (para la charla general): cada uno como trazo."""
    if not dibujos:
        return "# Los dibujos del taller\n\nTodavía no hay ninguno.\n"
    partes = ["# Los dibujos del taller", "", "Los más nuevos primero. Cada uno, escrito como trazo.", ""]
    for d in dibujos[:MAX_DIBUJOS]:
        partes += [f"## {d['nombre']}", f"Caras: {', '.join(d.get('caras') or []) or 'ninguna'}", "",
                   "```", (d.get("trazo") or "(vacío)").strip(), "```", ""]
    return "\n".join(partes)


def leer_destino(ruta: Path) -> dict | None:
    """DIBUJO.json de la charla general: en qué dibujo y en qué cara."""
    if not ruta.exists():
        return None
    try:
        d = json.loads(ruta.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return None
    if not isinstance(d, dict) or not str(d.get("nombre", "")).strip():
        return None
    cara = str(d.get("cara") or "plano").strip().lower()
    return {"nombre": "-".join(str(d["nombre"]).split())[:64], "cara": cara if cara in ("croquis", "plano") else "plano"}


def leer_pregunta(ruta: Path) -> dict | None:
    if not ruta.exists():
        return None
    try:
        d = json.loads(ruta.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return None
    if not isinstance(d, dict) or not str(d.get("pregunta", "")).strip():
        return None
    opciones = [str(o).strip()[:200] for o in d.get("opciones", []) if str(o).strip()][:4]
    return {"pregunta": str(d["pregunta"]).strip()[:2000], "opciones": opciones}


def leer_acciones(ruta: Path) -> list[dict]:
    if not ruta.exists():
        return []
    try:
        d = json.loads(ruta.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return []
    if isinstance(d, dict):
        d = d.get("acciones", [])
    acciones = []
    for a in d if isinstance(d, list) else []:
        if not isinstance(a, dict) or not str(a.get("que", "")).strip():
            continue
        acciones.append({"sistema": str(a.get("sistema", "")).strip().lower()[:20],
                         "accion": str(a.get("accion", "")).strip()[:80],
                         "que": str(a["que"]).strip()[:300],
                         "datos": a.get("datos") if isinstance(a.get("datos"), dict) else {},
                         "por_que": str(a.get("por_que", "")).strip()[:500],
                         "caja": str(a.get("caja") or "").strip()[:64] or None})
    return acciones[:MAX_ACCIONES]


def creditos_de(resultado: dict) -> float | None:
    """Los créditos que gastó Kiro en una vuelta (Baldr los pone en `credits`), o None si no los dice."""
    for clave in ("credits", "creditos"):
        v = resultado.get(clave) if isinstance(resultado, dict) else None
        if isinstance(v, (int, float)):
            return float(v)
    for v in (resultado.values() if isinstance(resultado, dict) else []):
        if isinstance(v, dict) and isinstance(v.get("credits"), (int, float)):
            return float(v["credits"])
    return None


class CharlaDeLaAguja:
    def __init__(self, cliente, baldr, nombre: str, espacio: Path = ESPACIO, log=print, donde: str = ""):
        self.cliente = cliente
        self.baldr = baldr
        self.nombre = nombre
        self.espacio = Path(espacio)
        self._log = log
        self.donde = donde

    def log(self, texto: str) -> None:
        self._log(f"charla{f' ({self.donde})' if self.donde else ''}: {texto}")

    # ---------------------------------------------------------------- arrancar

    def preparar_espacio(self) -> None:
        self.espacio.mkdir(parents=True, exist_ok=True)
        if not (self.espacio / ".git").exists():
            self._git("init", "-q")

    def _git(self, *args: str) -> None:
        subprocess.run(["git", "-c", "user.name=aguja", "-c", "user.email=aguja@taller", *args],
                       cwd=self.espacio, check=True, capture_output=True)

    def lista(self) -> str | None:
        """Por qué no puede atender la charla, o None si puede."""
        self.preparar_espacio()
        if AGENTE not in self.baldr.agentes():
            return f"Baldr no tiene a {nombre_del_agente(AGENTE)} habilitado"
        if not self.baldr.confia(self.espacio):
            return f"Baldr no confía en {self.espacio}; una vez: baldr-router trust-workspace {self.espacio}"
        return None

    def arrancar(self) -> threading.Thread | None:
        if (motivo := self.lista()) is not None:
            self.log(f"no atiendo la charla: {motivo}")
            return None
        hilo = threading.Thread(target=self.correr, name=f"charla {self.donde}".strip(), daemon=True)
        hilo.start()
        self.log(f"atenta a la charla de los dibujos en {self.cliente.url}; piensa {nombre_del_agente(AGENTE)} "
                 f"(perfil {PERFIL})")
        return hilo

    def siguiente(self, espera: int = 30) -> dict | None:
        return self.cliente.json("GET", f"/charla/siguiente?aguja={self.nombre}&puede={AGENTE}&espera={espera}")

    def correr(self, una_vez: bool = False) -> None:
        ultimo_error, desde = None, 0.0
        while True:
            try:
                encargo = self.siguiente()
                ultimo_error = None
            except (urllib.error.URLError, TimeoutError, ConnectionError, RuntimeError, OSError, ValueError) as e:
                if str(e) != ultimo_error or time.monotonic() - desde > 600:
                    self.log(f"no llego al taller ({e}); sigo intentando")
                    ultimo_error, desde = str(e), time.monotonic()
                time.sleep(10)
                continue
            if encargo:
                self.atender(encargo)
                if una_vez:
                    return

    # ---------------------------------------------------------------- el taller

    def _post(self, turno: int, que: str, cuerpo: dict) -> dict:
        try:
            return self.cliente.json("POST", f"/charla/turnos/{turno}/{que}", cuerpo)
        except urllib.error.HTTPError as e:
            if e.code == 409:
                raise Parado(f"el turno {turno} ya no está pensando") from e
            raise

    def paso(self, turno: int, texto: str) -> None:
        self.log(f"#{turno} {texto}")
        self._post(turno, "paso", {"paso": texto})

    def parado(self, turno: int) -> bool:
        try:
            return self.cliente.json("GET", f"/charla/turnos/{turno}").get("estado") != "pensando"
        except (urllib.error.URLError, OSError, ValueError):
            return False                          # sin noticias del taller no se corta nada

    # ---------------------------------------------------------------- un turno

    def atender(self, encargo: dict) -> str:
        turno = encargo["turno"]["id"]
        self.log(f"#{turno} de «{encargo['dibujo']}»: {encargo['turno']['texto'][:80]!r}")
        try:
            self._atender(encargo)
        except Parado:
            self.log(f"#{turno} parado")
            return "parado"
        except Exception as e:                   # cualquier cosa: el turno falla con el porqué, la aguja sigue
            motivo = f"{type(e).__name__}: {e}" if not isinstance(e, RuntimeError) else str(e)
            self.log(f"#{turno} falló: {motivo.splitlines()[0][:200]}")
            try:
                self._post(turno, "fin", {"estado": "falló", "error": motivo})
            except Exception as e2:
                self.log(f"no pude avisar que falló ({e2})")
            return "falló"
        self._post(turno, "fin", {"estado": "listo"})
        self.log(f"#{turno} listo")
        return "listo"

    def _atender(self, encargo: dict) -> None:
        turno, destino = encargo["turno"]["id"], encargo["destino"]
        general = not encargo["dibujo"]
        self._gasto = {"creditos": None, "segundos": 0.0}
        self.paso(turno, "leyendo los dibujos y lo hablado" if general else "leyendo el dibujo y lo hablado")
        self._preparar(encargo)
        self.paso(turno, f"{nombre_del_agente(AGENTE)} está pensando")
        tarea = TAREA_GENERAL.format() if general else TAREA.format(dibujo=encargo["dibujo"], destino=destino)
        dijo = self._delegar(encargo, tarea, CRITERIOS_GENERAL if general else CRITERIOS)

        e = self.espacio
        respuesta = (e / "RESPUESTA.md").read_text(encoding="utf-8").strip() if (e / "RESPUESTA.md").exists() else ""
        cambios = (e / "CAMBIOS.trazo").read_text(encoding="utf-8").strip() if (e / "CAMBIOS.trazo").exists() else ""
        pregunta = leer_pregunta(e / "PREGUNTA.json")
        acciones = leer_acciones(e / "ACCIONES.json")
        donde = leer_destino(e / "DIBUJO.json") if general else None
        if general and cambios and donde is None:
            cambios = ""                                  # un trazo sin decir dónde no se dibuja
        if not (respuesta or cambios or pregunta or acciones):
            raise RuntimeError(f"{nombre_del_agente(AGENTE)} no dejó ninguna respuesta"
                               + (f" (dijo: {dijo[:300]})" if dijo else ""))

        datos: dict = {}
        if cambios:
            cara = donde["cara"] if donde else destino
            self.paso(turno, f"dibujando en «{donde['nombre']}»" if donde else f"dibujando en el {destino}")
            hecho = self._dibujar(encargo, cambios, donde)
            datos["dibujo" if hecho.get("ok") else "no_dibujo"] = (
                {"cara": hecho["cara"], "puntada": hecho["puntada"], "cambios": hecho.get("cambios", ""),
                 **({"nombre": hecho.get("nombre") or donde["nombre"]} if donde else {})}
                if hecho.get("ok") else {"cara": cara, "errores": hecho.get("errores", "")[:2000],
                                         **({"nombre": donde["nombre"]} if donde else {})})
        datos["gasto"] = {"creditos": round(self._gasto["creditos"], 3) if self._gasto["creditos"] is not None else None,
                          "segundos": round(self._gasto["segundos"])}
        self._post(turno, "mensaje", {"tipo": "respuesta", "texto": respuesta or "Listo.", "datos": datos})
        if pregunta:
            self._post(turno, "mensaje", {"tipo": "pregunta", "texto": pregunta["pregunta"],
                                          "datos": {"opciones": pregunta["opciones"]}})
        if acciones:
            self._post(turno, "mensaje", {"tipo": "acciones", "texto": "Para esto hay que hacer algo afuera:",
                                          "datos": {"acciones": acciones}})

    def _preparar(self, encargo: dict) -> None:
        """La carpeta del agente, desde cero."""
        self.preparar_espacio()
        for p in self.espacio.iterdir():
            if p.name != ".git":
                shutil.rmtree(p) if p.is_dir() else p.unlink()
        e = self.espacio
        (e / "PEDIDO.md").write_text(pedido_md(encargo), encoding="utf-8")
        (e / "CHARLA.md").write_text(charla_md(encargo["dibujo"], encargo.get("historia", [])), encoding="utf-8")
        if encargo["dibujo"]:
            (e / "DIBUJO.trazo").write_text(
                encargo.get("trazo") or f"# «{encargo['dibujo']}» está vacío todavía: lo que dibujes es lo primero\n",
                encoding="utf-8")
        else:
            (e / "DIBUJOS.md").write_text(dibujos_md(encargo.get("dibujos") or []), encoding="utf-8")
        (e / "GUIA-DE-DIBUJO.md").write_text(encargo["guia"], encoding="utf-8")
        if encargo.get("acciones"):               # un taller viejo no lo manda
            (e / "ACCIONES-POSIBLES.md").write_text(encargo["acciones"], encoding="utf-8")
            (e / "AFUERA.md").write_text(afuera_md(encargo), encoding="utf-8")

    def _delegar(self, encargo: dict, tarea: str, criterios: str) -> str:
        turno = encargo["turno"]["id"]
        self._git("add", "-A")
        self._git("commit", "-q", "--allow-empty", "-m", f"#{turno} {encargo['dibujo']}: {tarea.splitlines()[0][:50]}")
        archivos = [a for a in ("PEDIDO.md", "CHARLA.md", "DIBUJO.trazo", "DIBUJOS.md", "GUIA-DE-DIBUJO.md",
                                "ACCIONES-POSIBLES.md", "AFUERA.md", "DIBUJO.json", "CAMBIOS.trazo",
                                "ERRORES-DEL-TRAZO.md") if (self.espacio / a).exists()]
        empezo = time.monotonic()
        try:
            resultado = self.baldr.delegar(self.espacio, tarea, criterios, archivos, CONTEXTO, AGENTE,
                                           espera_s=15 * 60, perfil=PERFIL, parar=lambda: self.parado(turno))
        finally:
            if hasattr(self, "_gasto"):
                self._gasto["segundos"] += time.monotonic() - empezo
        creditos = creditos_de(resultado)
        if creditos is not None and hasattr(self, "_gasto"):
            self._gasto["creditos"] = (self._gasto["creditos"] or 0.0) + creditos
        if (falla := falla_de_baldr(resultado)) is not None:
            raise RuntimeError(f"Baldr no pudo correr a {nombre_del_agente(AGENTE)}: {falla}")
        return resumen(resultado)

    def _dibujar(self, encargo: dict, cambios: str, donde: dict | None = None) -> dict:
        """La puntada del agente; si no entra, una vuelta más para corregirla. `donde`: en la
        charla general, el dibujo y la cara que eligió el agente."""
        turno = encargo["turno"]["id"]
        cuerpo = {"cara": donde["cara"], "nombre": donde["nombre"]} if donde else {"cara": encargo["destino"]}
        nota = f"charla: {encargo['turno']['texto'].strip().splitlines()[0][:100]}"
        hecho = self._post(turno, "dibujo", {**cuerpo, "trazo": cambios, "nota": nota})
        if hecho.get("ok"):
            return hecho
        self.paso(turno, "el trazo no entró; lo corrige")
        (self.espacio / "ERRORES-DEL-TRAZO.md").write_text(hecho.get("errores", ""), encoding="utf-8")
        self._delegar(encargo, ARREGLAR_GENERAL if donde else ARREGLAR, CRITERIOS_ARREGLAR)
        ruta = self.espacio / "CAMBIOS.trazo"
        corregido = ruta.read_text(encoding="utf-8").strip() if ruta.exists() else ""
        if not corregido:
            return hecho
        self.paso(turno, f"dibujando en «{donde['nombre']}»" if donde else f"dibujando en el {encargo['destino']}")
        return self._post(turno, "dibujo", {**cuerpo, "trazo": corregido, "nota": nota})
