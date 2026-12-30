"""La página del taller: para mirar y pedir desde el celular, sin terminal.

No es un explorador de archivos. Tres cosas:

- la vidriera (/): lo que está en el telar ahora y las últimas piezas,
  colgadas como telas (sus hojas de contacto, que ya son tiras);
- el hilo de cada trama (/t/<nombre>): el loop andando, sus puntadas en orden
  (quién, por qué) con cómo quedaba cada una, y el cuaderno;
- el cuaderno: desde el celular no se edita, se anota ("más lento", "el rojo
  no se ve"), o se pide una trama nueva; la aguja (`taller aguja`, con Baldr
  detrás) lo toma, un agente escribe, el telar teje y la revisión mira;
- la charla: lo que la aguja te propone (un encargo para aprobar, tres
  bocetos para elegir, una pregunta) aparece arriba de la trama, y se contesta
  ahí mismo.

Y dos pedidos: una vista nueva, o mandar una vista a tu telón (llega si en la
laptop corre `taller escuchar`). El navegador entra una vez por /entrar (con
el link de `taller enlace`) y queda con una cookie derivada del token.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import re
import time
from html import escape
from pathlib import Path
from urllib.parse import quote, urlparse

from starlette.requests import Request
from starlette.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response

from . import lenguaje
from .ajustes import FIRMA
from .lenguaje import ErroresDeTrama
from .manos import AGENTES, Mano, nombre_del_agente
from .mesa import NOMBRE, Rechazo
from .propuestas import Propuesta
from .puertas import COOKIE, describir_revision, valor_de_cookie

AUTOR_WEB = f"{FIRMA} (web)"      # quien usa el taller, desde la página
AUTOR_A_MANO = FIRMA               # y dibujando a mano

ESTILO = """
:root{--papel:#f4efe6;--tela:#fffaf2;--tinta:#23201b;--tenue:#6b645a;--borde:#ded6c8;--hilo:#b5502a;
--ok:#2f6b41;--mal:#a3261e;color-scheme:light dark}
@media (prefers-color-scheme:dark){:root{--papel:#15130f;--tela:#1e1b16;--tinta:#ece6da;--tenue:#a39b8d;
--borde:#36312a;--hilo:#e0784c;--ok:#7cc493;--mal:#f2766b}}
*{box-sizing:border-box}
body{margin:0;background:var(--papel);color:var(--tinta);font:16px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}
main{max-width:980px;margin:0 auto;padding:16px}
header{display:flex;align-items:baseline;gap:12px;padding:14px 16px;border-bottom:1px solid var(--borde);
max-width:980px;margin:0 auto}
header a.marca{font-weight:700;font-size:20px;letter-spacing:.02em;color:var(--tinta);text-decoration:none}
header a.marca::after{content:"";display:inline-block;width:28px;height:2px;background:var(--hilo);
margin-left:8px;vertical-align:middle}
header .vivo{margin-left:auto;font-size:13px;color:var(--tenue)}
header .oficios{display:flex;gap:4px}
header .oficios a{padding:4px 12px;border-radius:999px;text-decoration:none;color:var(--tinta);font-weight:600;
font-size:15px;border:1px solid var(--borde)}
header .oficios a[aria-current]{background:var(--hilo);border-color:var(--hilo);color:#fff}
.dibujos-recientes{display:grid;gap:12px;grid-template-columns:repeat(auto-fill,minmax(210px,1fr));margin-bottom:8px}
.dibujos-recientes a{display:block;background:var(--tela);border:1px solid var(--borde);border-radius:10px;
overflow:hidden;text-decoration:none;color:var(--tinta)}
.dibujos-recientes img{display:block;width:100%;aspect-ratio:16/10;object-fit:contain;background:#fff}
.dibujos-recientes .pie{padding:8px 10px}
.dibujos-recientes .nuevo-dibujo{display:flex;align-items:center;justify-content:center;min-height:120px;
border-style:dashed;font-weight:600;color:var(--hilo)}
header .vivo::before{content:"●";color:var(--ok);margin-right:4px}
h1{font-size:24px;margin:8px 0 2px}
h2{font-size:15px;text-transform:uppercase;letter-spacing:.08em;color:var(--tenue);margin:28px 0 10px}
main>h2:first-child{margin-top:4px}
a{color:var(--hilo)}
.tenue{color:var(--tenue);font-size:14px}
.aviso{background:var(--tela);border-left:3px solid var(--hilo);padding:10px 12px;margin:12px 0;border-radius:4px}
.telar{list-style:none;padding:0;margin:0}
.telar li{background:var(--tela);border:1px solid var(--borde);border-radius:8px;padding:10px 12px;margin-bottom:8px}
.colgada{display:block;margin:0 0 18px;text-decoration:none;color:var(--tinta)}
.colgada .clavo{height:6px;border-top:2px solid var(--borde);margin:0 10%}
.colgada img{display:block;width:100%;height:auto;border-radius:3px;box-shadow:0 6px 14px rgba(0,0,0,.18)}
.colgada .pie{display:flex;gap:10px;flex-wrap:wrap;align-items:baseline;padding:6px 2px 0}
.pie strong{font-size:17px}
.sello{font-size:12px;padding:1px 8px;border-radius:999px;border:1px solid currentColor}
.sello.ok{color:var(--ok)}.sello.mal{color:var(--mal)}
.tramas{display:grid;gap:8px;grid-template-columns:repeat(auto-fill,minmax(220px,1fr))}
.tramas a{display:block;background:var(--tela);border:1px solid var(--borde);border-radius:8px;padding:10px 12px;
text-decoration:none;color:var(--tinta)}
video,.lienzo{display:block;width:100%;aspect-ratio:16/10;background:#000;border-radius:6px}
.botones{display:flex;gap:8px;flex-wrap:wrap;margin:12px 0}
button,.boton{font:inherit;padding:10px 14px;border-radius:8px;border:1px solid var(--borde);background:var(--tela);
color:var(--tinta);cursor:pointer;min-height:44px}
button.fuerte{background:var(--hilo);border-color:var(--hilo);color:#fff}
textarea,input[type=password],input[type=text],select{width:100%;font:inherit;padding:10px;border-radius:8px;border:1px solid var(--borde);
background:var(--tela);color:var(--tinta)}
textarea{min-height:84px}
.notas{list-style:none;padding:0;margin:10px 0 0}
.notas li{padding:10px 0;border-top:1px solid var(--borde)}
.notas li.resuelta{color:var(--tenue)}
.hilo{list-style:none;padding:0;margin:0;border-left:2px solid var(--hilo);padding-left:14px}
.hilo li{margin:0 0 16px;position:relative}
.hilo li::before{content:"";position:absolute;left:-20px;top:7px;width:10px;height:10px;border-radius:50%;
background:var(--papel);border:2px solid var(--hilo)}
.hilo img{display:block;width:100%;max-width:560px;margin-top:6px;border-radius:3px}
pre{white-space:pre-wrap;background:var(--tela);border:1px solid var(--borde);border-radius:8px;padding:12px;
font-size:13px;overflow-x:auto}
details summary{cursor:pointer;color:var(--tenue)}
.aviso.mal{border-left-color:var(--mal)}
.encabezado{display:flex;align-items:baseline;gap:12px;flex-wrap:wrap}
.encabezado h2{margin-right:auto}
.encabezado .boton{text-decoration:none;font-size:14px;min-height:0;padding:6px 12px}
label{display:block;font-size:14px;color:var(--tenue);margin:10px 0 4px}
.quien{display:flex;gap:8px;align-items:center;flex-wrap:wrap}
.quien select{width:auto;min-height:44px}
.pedida{border-style:dashed!important}
.propuesta{background:var(--tela);border:2px solid var(--hilo);border-radius:10px;padding:14px 16px;margin:14px 0}
.propuesta h2{margin:0 0 8px;color:var(--hilo)}
.propuesta h3{font-size:16px;margin:16px 0 4px}
.propuesta ul,.propuesta ol{margin:4px 0;padding-left:22px}
.bocetos{display:grid;gap:14px;grid-template-columns:1fr}
.boceto{border:1px solid var(--borde);border-radius:8px;padding:10px;background:var(--papel)}
.boceto img{display:block;width:100%;height:auto;border-radius:4px}
.boceto h3{margin:8px 0 2px}
.charla-aguja{border-left:3px solid var(--hilo);padding-left:10px}
img.dibujo{display:block;width:100%;height:auto;background:#fff;border:1px solid var(--borde);border-radius:6px}
.colgada img{background:#fff}
.nuevo{background:var(--tela);border:1px solid var(--borde);border-radius:10px;padding:10px 12px;margin:14px 0 22px}
.nuevo .fila{display:flex;gap:8px;flex-wrap:wrap}
.nuevo .fila input{flex:1;min-width:180px}
"""

EN_VIVO = """<script>
(() => {
  try {
    const es = new EventSource("/eventos");
    let t = null;
    // Se recarga sola, salvo mientras escribís algo: eso no se pierde.
    const escribiendo = () => [...document.querySelectorAll("textarea, input[type=text]")]
      .some(e => e === document.activeElement || e.value.trim());
    const recargar = () => { if (escribiendo()) { t = setTimeout(recargar, 3000); } else { location.reload(); } };
    const otra = () => { clearTimeout(t); t = setTimeout(recargar, 600); };
    es.addEventListener("tejido", otra);
    es.addEventListener("mano", otra);
    es.addEventListener("propuesta", otra);
    es.addEventListener("dibujo", otra);
    es.onerror = () => { document.querySelector(".vivo")?.remove(); };
  } catch (e) {}
})();
</script>"""


def hace(cuando: float | None) -> str:
    if not cuando:
        return ""
    s = max(0, time.time() - cuando)
    if s < 60:
        return "recién"
    if s < 3600:
        return f"hace {int(s // 60)} min"
    if s < 86400:
        return f"hace {int(s // 3600)} h"
    dias = int(s // 86400)
    return "ayer" if dias == 1 else f"hace {dias} días"


def notas_abiertas(n: int) -> str:
    return "1 nota abierta" if n == 1 else f"{n} notas abiertas"


AL_TRASLUZ = {"vida": "casi una foto", "pulso": "late cada tanto", "reparto": "se mueve a tirones",
              "costura": "el archivo no cierra"}


def sellos(revision: dict | None) -> str:
    if not revision:
        return ""
    partes = []
    for c in revision.get("contraste", []):
        clase = "ok" if c["ok"] else "mal"
        partes.append(f'<span class="sello {clase}" title="contraste de {escape(c["capa"])}">'
                      f'{escape(c["capa"])} {c["minimo"]:.1f}:1</span>')
    co = revision.get("costura")
    if co:
        partes.append(f'<span class="sello {"ok" if co["ok"] else "mal"}">'
                      f'{"el loop cierra" if co["ok"] else "la costura se nota"}</span>')
    for c in revision.get("capas", []):
        if not c.get("ok", True):
            partes.append(f'<span class="sello mal">{escape(c["capa"])} no se ve</span>')
    if (tl := revision.get("trasluz")):
        fallas = tl.get("fallas") or {}
        for m in fallas.get("trama") or []:
            partes.append(f'<span class="sello mal" title="al trasluz: lo arregla la trama">'
                          f'{escape(AL_TRASLUZ.get(m, m))}</span>')
        for m in fallas.get("telar") or []:
            partes.append(f'<span class="sello mal" title="al trasluz: falla del telar, no de la trama">'
                          f'{escape(AL_TRASLUZ.get(m, m))}</span>')
        if not tl.get("error") and not any(fallas.values()):
            partes.append('<span class="sello ok">pasa el trasluz</span>')
    return "".join(partes)


def pagina(titulo: str, cuerpo: str, vivo: bool = True, oficio: str = "tramas") -> HTMLResponse:
    aca = ' aria-current="page"'
    tramas = f'\n<a href="/#tramas"{aca if oficio == "tramas" else ""}>Tramas</a>' if lenguaje.HAY else ""
    html = f"""<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{escape(titulo)}</title>
<link rel="icon" href="data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16'%3E%3Cpath d='M2 4h12M2 8h12M2 12h12' stroke='%23b5502a' stroke-width='2'/%3E%3C/svg%3E">
<style>{ESTILO}</style></head>
<body><header><a class="marca" href="/">taller</a>
<nav class="oficios"><a href="/dibujos"{aca if oficio == "dibujos" else ''}>Dibujos</a>{tramas}</nav>
{'<span class="vivo">en vivo</span>' if vivo else ''}</header>
<main>{cuerpo}</main>{EN_VIVO if vivo else ''}</body></html>"""
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})


def aviso(request: Request) -> str:
    texto = request.query_params.get("hecho")
    return f'<p class="aviso" role="status">{escape(texto)}</p>' if texto else ""


def volver(a: str, hecho: str) -> RedirectResponse:
    return RedirectResponse(f"{a}?hecho={quote(hecho)}", status_code=303)


def mismo_origen(request: Request) -> bool:
    """Un POST del navegador tiene que venir de esta misma página."""
    origen = request.headers.get("origin")
    return origen is None or urlparse(origen).netloc == request.headers.get("host", "")


def elegir_agente(taller) -> str:
    """Quién escribe: los agentes que ofrece la aguja (si no se la vio, todos)."""
    ofrecidos: list[str] = []
    for a in sorted(taller.agujas.values(), key=lambda a: -a["visto"]):
        ofrecidos += [p for p in a["puede"] if p not in ofrecidos]
    opciones = "".join(f'<option value="{p}">{nombre_del_agente(p)}</option>' for p in (ofrecidos or list(AGENTES)))
    return f'<span class="quien"><label for="para">Lo escribe</label><select name="para" id="para">{opciones}</select></span>'


def estado_de_mano(m: Mano | None) -> str:
    if m is None:
        return ""
    quien = escape(nombre_del_agente(m.quien))
    if m.estado == "cosiendo":
        return (f'<p class="aviso" role="status"><strong>{quien} la está escribiendo</strong> · '
                f'{escape(m.paso or "")} · <span class="tenue">empezó {hace(m.tomada)}</span></p>')
    if m.estado == "trabada":
        return (f'<div class="aviso mal" role="status"><strong>La aguja no pudo</strong> '
                f'<span class="tenue">({quien}, {hace(m.terminada)})</span>. Las notas siguen abiertas: '
                f'anotá algo más (o lo mismo, más claro) y lo intenta de nuevo.'
                f'<details><summary>qué pasó</summary><pre>{escape(m.error or "")}</pre></details></div>')
    if m.estado == "lista" and m.resumen:
        return f'<p class="tenue">La última mano fue de {quien}, {hace(m.terminada)}: {escape(m.resumen)}</p>'
    return ""


def _linea(s: str) -> str:
    s = escape(s)
    s = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"`(.+?)`", r"<code>\1</code>", s)
    return s


def markdown(texto: str) -> str:
    """Lo poco de markdown que escriben los agentes (títulos, listas, negrita),
    a HTML; todo lo demás, escapado."""
    html, lista = [], None
    for linea in texto.splitlines():
        l = linea.rstrip()
        item = re.match(r"^\s*(?:[-*]|(\d+)[.)])\s+(.*)", l)
        if item:
            tipo = "ol" if item.group(1) else "ul"
            if lista != tipo:
                if lista:
                    html.append(f"</{lista}>")
                html.append(f"<{tipo}>")
                lista = tipo
            html.append(f"<li>{_linea(item.group(2))}</li>")
            continue
        if lista:
            html.append(f"</{lista}>")
            lista = None
        if m := re.match(r"^#{1,6}\s+(.*)", l):
            html.append(f"<h3>{_linea(m.group(1))}</h3>")
        elif l.strip():
            html.append(f"<p>{_linea(l)}</p>")
    if lista:
        html.append(f"</{lista}>")
    return "".join(html)


QUE_ESPERA = {"encargo": "un encargo para aprobar", "bocetos": "tres bocetos para elegir",
              "pregunta": "una pregunta"}


def propuesta_abierta(p: Propuesta | None) -> str:
    """Lo que la aguja dejó para contestar, con cómo contestarlo."""
    if p is None:
        return ""
    base = f"/propuestas/{p.id}"
    if p.tipo == "encargo":
        return f"""<section class="propuesta" id="propuesta">
<h2>La aguja entendió esto. ¿Va así?</h2>
<p class="tenue">Es el encargo: todo lo que venga después se juzga contra esta lista. Si algo no es lo que
conversamos, corregilo acá.</p>
{markdown(p.texto)}
<div class="botones"><form method="post" action="{base}/aprobar"><button class="fuerte" type="submit">Va así</button></form></div>
<form method="post" action="{base}/corregir">
  <label for="corregir">Qué cambiar</label>
  <textarea id="corregir" name="texto" required placeholder="«el taladro no, que sea la espiral»"></textarea>
  <div class="botones"><button type="submit">Corregir el encargo</button></div>
</form></section>"""
    if p.tipo == "bocetos":
        tarjetas = "".join(f"""<div class="boceto">
<a href="/trabajos/{escape(b['trabajo'])}/hoja.png"><img src="/trabajos/{escape(b['trabajo'])}/hoja.png" alt="el boceto {escape(b['letra'])} en ocho instantes" loading="lazy"></a>
<h3>{escape(b['letra'])}) {escape(b.get('titulo') or '')}</h3>
<p class="tenue">{escape(b.get('idea') or '')}</p>
<form method="post" action="{base}/elegir"><input type="hidden" name="letra" value="{escape(b['letra'])}">
<button class="fuerte" type="submit">Este</button></form></div>""" for b in p.bocetos)
        return f"""<section class="propuesta" id="propuesta">
<h2>Tres caminos. ¿Cuál?</h2>
<p class="tenue">Los tres cumplen el encargo de maneras distintas. Del que elijas sale la trama.</p>
<div class="bocetos">{tarjetas}</div>
<form method="post" action="{base}/corregir">
  <label for="ninguno">Ninguno: qué falta</label>
  <textarea id="ninguno" name="texto" required placeholder="«el b, pero con la letra del c»"></textarea>
  <div class="botones"><button type="submit">Pedir otros</button></div>
</form></section>"""
    return f"""<section class="propuesta" id="propuesta">
<h2>La aguja te pregunta</h2>
{markdown(p.texto)}
<form method="post" action="{base}/responder">
  <label for="respuesta">Tu respuesta</label>
  <textarea id="respuesta" name="texto" required></textarea>
  <div class="botones"><button class="fuerte" type="submit">Contestar</button></div>
</form></section>"""


def montar(taller) -> None:
    mcp, mesa, cola = taller.mcp, taller.mesa, taller.cola

    # ------------------------------------------------------------ entrar

    @mcp.custom_route("/entrar", methods=["GET", "POST"])
    async def entrar(request: Request) -> Response:
        if request.method == "POST":
            if not mismo_origen(request):
                return Response("otro origen", status_code=403)
            datos = await request.form()
            dado = str(datos.get("token", "")).strip()
            if not hmac.compare_digest(dado.encode(), taller.token.encode()):
                return volver("/entrar", "ese token no es el del taller")
            r = RedirectResponse("/", status_code=303)
            r.set_cookie(COOKIE, valor_de_cookie(taller.token), max_age=365 * 86400, httponly=True,
                         secure=True, samesite="strict", path="/")
            return r
        return pagina("taller · entrar", f"""
<h1>Entrar al taller</h1>
{aviso(request)}
<p class="tenue">Una sola vez por dispositivo. En la laptop, <code>taller enlace</code> te da un link
(y un QR) que entra solo; si no, pegá acá el token del taller.</p>
<form method="post" action="/entrar" id="f">
  <input type="password" name="token" autocomplete="current-password" placeholder="el token del taller" required>
  <div class="botones"><button class="fuerte" type="submit">Entrar</button></div>
</form>
<script>
(() => {{
  const t = decodeURIComponent(location.hash.slice(1));
  if (!t) return;
  history.replaceState(null, "", "/entrar");
  const f = document.getElementById("f");
  f.token.value = t; f.submit();
}})();
</script>""", vivo=False)

    # ------------------------------------------------------------ la vidriera

    @mcp.custom_route("/", methods=["GET"])
    async def vidriera(request: Request) -> Response:
        if not lenguaje.HAY:                 # un taller sin tramas: la portada es la mesa de dibujo
            return RedirectResponse("/dibujos", status_code=303)
        activos = cola.activos()
        if activos:
            filas = []
            for t in activos:
                if t.estado == "tejiendo":
                    estado = f"tejiendo en {escape(t.obrero or 'el telar')} · {hace(t.tomado)}"
                else:
                    estado = f"en cola · {cola.delante(t.id)} antes"
                filas.append(f'<li><a href="/t/{quote(t.trama)}"><strong>{escape(t.trama)}</strong></a> · '
                             f'{escape(t.modo)} · <span class="tenue">{estado} · pedida por {escape(t.autor)}</span></li>')
            telar = f'<ul class="telar">{"".join(filas)}</ul>'
        else:
            telar = '<p class="tenue">El telar está quieto.</p>'

        colgadas = []
        for t in cola.recientes(12):
            colgadas.append(f"""<a class="colgada" href="/t/{quote(t.trama)}">
<div class="clavo"></div>
<img src="/trabajos/{t.id}/hoja.png" alt="la vuelta de {escape(t.trama)} en ocho instantes" loading="lazy">
<div class="pie"><strong>{escape(t.trama)}</strong><span class="tenue">{hace(t.terminado)} · {escape(t.autor)}</span>
{sellos(t.revision)}</div></a>""")

        esperan = taller.propuestas.esperando_todas()
        te_esperan = "".join(f'<li><a href="/t/{quote(pr.trama)}#propuesta"><strong>{escape(pr.trama)}</strong></a> '
                             f'te espera: {QUE_ESPERA[pr.tipo]} · <span class="tenue">{hace(pr.fecha)}</span></li>'
                             for pr in esperan)
        te_esperan = f'<ul class="telar">{te_esperan}</ul>' if te_esperan else ""
        manos = taller.manos.activas()
        if manos:
            aguja = '<ul class="telar">' + "".join(
                f'<li><a href="/t/{quote(m.trama)}"><strong>{escape(m.trama)}</strong></a> · '
                f'{escape(nombre_del_agente(m.quien))} la está escribiendo · '
                f'<span class="tenue">{escape(m.paso or "")} · empezó {hace(m.tomada)}</span></li>' for m in manos) + "</ul>"
        elif atentas := taller.agujas_atentas():
            agentes = sorted({nombre_del_agente(p) for a in atentas.values() for p in a["puede"]})
            aguja = (f'<p class="tenue">La aguja está atenta: lo que pidas lo escribe '
                     f'{escape(", ".join(agentes) or "un agente")}.</p>')
        else:
            aguja = ('<p class="tenue">La aguja está dormida: lo que pidas espera en el cuaderno hasta que vuelva '
                     '(en la laptop, <code>taller aguja</code>).</p>')

        abiertas = mesa.abiertas_por_trama()
        ocupadas = {m.trama for m in manos}
        tramas = []
        for nombre in mesa.pedidas():
            espera = taller.propuestas.esperando(nombre)
            estado = (f"te espera: {QUE_ESPERA[espera.tipo]}" if espera else
                      "la está escribiendo la aguja" if nombre in ocupadas else
                      "pedida · trabada, mirá qué pasó" if (u := taller.manos.ultima(nombre)) and u.estado == "trabada"
                      else "pedida · espera a la aguja")
            tramas.append(f'<a class="pedida" href="/t/{quote(nombre)}"><strong>{escape(nombre)}</strong><br>'
                          f'<span class="tenue">{estado}</span></a>')
        for f in mesa.listar():
            notas = abiertas.get(f["nombre"], 0)
            tramas.append(f'<a href="/t/{quote(f["nombre"])}"><strong>{escape(f["nombre"])}</strong><br>'
                          f'<span class="tenue">{escape(f["estado"])}'
                          f'{" · " + notas_abiertas(notas) if notas else ""}</span></a>')

        recientes = []
        for f in sorted(taller.dibujos.listar(), key=lambda f: -max((d["ultima"].fecha for d in f["caras"].values()
                                                                      if d["ultima"]), default=0))[:7]:
            cara, datos = max(f["caras"].items(), key=lambda kv: kv[1]["ultima"].fecha if kv[1]["ultima"] else 0)
            cuando = f'{hace(datos["ultima"].fecha)} · {escape(datos["ultima"].autor)}' if datos["ultima"] else ""
            recientes.append(f'<a href="/d/{quote(f["nombre"])}?cara={cara}"><img src="/d/{quote(f["nombre"])}/{cara}.png" '
                             f'alt="el {cara} de {escape(f["nombre"])}" loading="lazy"><div class="pie">'
                             f'<strong>{escape(f["nombre"])}</strong><br><span class="tenue">{cara} · {cuando}</span></div></a>')
        recientes.append('<a class="nuevo-dibujo" href="/dibujos#nombre">+ Un dibujo nuevo</a>')
        return pagina("taller", oficio="", cuerpo=f"""{aviso(request)}
<div class="encabezado"><h2>Dibujos</h2><a class="boton" href="/dibujos">Todos los dibujos</a></div>
<div class="dibujos-recientes">{''.join(recientes)}</div>
<h2>En la aguja</h2>{te_esperan}{aguja}
<h2>En el telar</h2>{telar}
<h2>Colgadas</h2>{''.join(colgadas) or '<p class="tenue">Todavía no se tejió nada.</p>'}
<div class="encabezado" id="tramas"><h2>Tramas</h2><a class="boton" href="/nueva">Pedir una trama nueva</a></div>
<div class="tramas">{''.join(tramas) or '<p class="tenue">La mesa está vacía.</p>'}</div>""")

    if lenguaje.HAY:
        montar_tramas(taller)
    montar_dibujos(taller)
    montar_drive(taller)
    montar_confluence(taller)
    montar_bolsillo(taller)


def montar_tramas(taller) -> None:
    """Las páginas de las tramas: pedir una nueva, el hilo de cada una, su cuaderno
    y lo que la aguja propone. Solo si este taller tiene el lenguaje."""
    mcp, mesa, cola = taller.mcp, taller.mesa, taller.cola

    # ------------------------------------------------------------ una trama nueva

    @mcp.custom_route("/nueva", methods=["GET", "POST"])
    async def nueva(request: Request) -> Response:
        if request.method == "POST":
            if not mismo_origen(request):
                return Response("otro origen", status_code=403)
            datos = await request.form()
            texto = str(datos.get("texto", ""))
            para = str(datos.get("para", "")) if datos.get("para") in AGENTES else None
            nombre = " ".join(str(datos.get("nombre", "")).split()).replace(" ", "-") or mesa.nombre_libre(texto)
            try:
                n = mesa.anotar(nombre, texto, AUTOR_WEB, para=para, nueva=True)
            except Rechazo as e:
                return volver("/nueva", str(e))
            return volver(f"/t/{quote(n.trama)}", "pedida: la aguja la toma en cuanto pueda; esta página se actualiza sola")
        return pagina("taller · una trama nueva", f"""<h1>Una trama nueva</h1>
{aviso(request)}
<p class="tenue">Contá qué querés ver en el fondo. La aguja se lo pasa a un agente por Baldr: escribe la trama,
el telar teje una vista, la revisión mira el contraste y la costura, y si algo falla lo corrige. Después se
cambia anotando en su cuaderno.</p>
<form method="post" action="/nueva">
  <label for="texto">Qué querés ver</label>
  <textarea id="texto" name="texto" required placeholder="«lluvia sobre una ventana de noche, lenta, con la ciudad desenfocada atrás»"></textarea>
  <label for="nombre">Nombre (opcional; si no, sale de las primeras palabras)</label>
  <input type="text" id="nombre" name="nombre" maxlength="60" placeholder="lluvia" autocapitalize="off">
  <div class="botones">{elegir_agente(taller)}<button class="fuerte" type="submit">Pedirla</button></div>
</form>""")

    # ------------------------------------------------------------ el hilo de una trama

    def notas_de(nombre: str) -> str:
        """El cuaderno y la charla juntos, de lo más nuevo a lo más viejo: las notas
        (abiertas primero) y lo que la aguja propuso, con lo que se le contestó."""
        filas = [((n.resuelta is not None, -n.fecha),
                  f'<li class="{"resuelta" if n.resuelta else ""}">{escape(n.texto)}<br><span class="tenue">'
                  f'{escape(n.autor)} · {hace(n.fecha)}'
                  + (f' · para {escape(nombre_del_agente(n.para))}' if n.para else "")
                  + (f' · resuelta por {escape(n.resuelta_por or "")}: {escape(n.como or "")}' if n.resuelta else " · abierta")
                  + "</span></li>") for n in mesa.notas(nombre)]
        estados = {"aprobada": "lo aprobaste", "corregida": "lo corregiste", "elegida": "elegiste",
                   "respondida": "contestaste", "esperando": "espera tu respuesta"}
        for pr in taller.propuestas.de_trama(nombre):
            if pr.estado == "esperando":
                continue                                  # está arriba, para contestar
            que = {"encargo": "el encargo" + ("" if pr.cambia else " (sigue el mismo)"),
                   "bocetos": "tres bocetos", "pregunta": "una pregunta"}[pr.tipo]
            cuerpo = (markdown(pr.texto) if pr.tipo != "bocetos" else
                      "".join(f"<p>{escape(b['letra'])}) {escape(b.get('titulo') or '')}</p>" for b in pr.bocetos))
            respuesta = f": {escape(pr.respuesta)}" if pr.respuesta and pr.cambia else ""
            filas.append(((True, -pr.fecha),
                          f'<li class="charla-aguja resuelta"><details><summary>la aguja propuso {que} · '
                          f'{estados.get(pr.estado, pr.estado)}{respuesta} · {hace(pr.respondida or pr.fecha)}</summary>'
                          f'{cuerpo}</details></li>'))
        return "".join(html for _, html in sorted(filas, key=lambda f: f[0]))

    def cuaderno(nombre: str) -> str:
        return f"""<form method="post" action="/t/{quote(nombre)}/notas">
  <textarea name="texto" placeholder="Una nota para la próxima mano: «más lento», «el rojo no se ve»…" required></textarea>
  <div class="botones">{elegir_agente(taller)}<button type="submit">Anotar</button></div>
</form>"""

    def pedida(request: Request, nombre: str) -> Response:
        return pagina(f"{nombre} · taller", f"""{aviso(request)}
<h1>{escape(nombre)}</h1><p class="tenue">Pedida: todavía no tiene texto.</p>
{propuesta_abierta(taller.propuestas.esperando(nombre))}
<div class="lienzo"></div>
{estado_de_mano(taller.manos.ultima(nombre)) or '<p class="tenue">Espera a que la aguja la tome.</p>'}
<h2>Cuaderno</h2>
{cuaderno(nombre)}
<ul class="notas">{notas_de(nombre)}</ul>""")

    @mcp.custom_route("/t/{nombre}", methods=["GET"])
    async def hilo(request: Request) -> Response:
        nombre = request.path_params["nombre"]
        try:
            texto = mesa.leer(nombre)
        except Rechazo as e:
            if NOMBRE.match(nombre) and mesa.notas(nombre):
                return pedida(request, nombre)
            return pagina("taller", f'<p class="aviso">{escape(str(e))}</p><p><a href="/">volver</a></p>', vivo=False)
        try:
            resumen = mesa.evaluar(nombre).resumen()
        except ErroresDeTrama as e:
            resumen = f"{len(e.errores)} error(es): {e.errores[0]}"

        trabajos = cola.de_trama(nombre)
        ultima = next((t for t in trabajos if t.estado == "listo" and t.modo == "vista"), None)
        por_sha = {}
        for t in trabajos:
            if t.estado == "listo" and t.modo == "vista":
                por_sha.setdefault(t.archivos.get(f"{nombre}.trama"), t)
        en_curso = [t for t in trabajos if t.estado in ("en cola", "tejiendo")]

        if ultima:
            lienzo = (f'<video src="/trabajos/{ultima.id}/tejido.mp4" poster="/trabajos/{ultima.id}/tejido.png" '
                      f'autoplay muted loop playsinline preload="metadata"></video>'
                      f'<p class="tenue">la última vista, {hace(ultima.terminado)}, pedida por {escape(ultima.autor)}</p>')
            al_telon = (f'<form method="post" action="/trabajos/{ultima.id}/al-telon">'
                        f'<button type="submit">Mandar a mi telón</button></form>')
            revision = f'<div class="botones">{sellos(ultima.revision)}</div><p class="tenue">' + \
                       "<br>".join(escape(l) for l in describir_revision(ultima.revision).splitlines()) + "</p>"
        else:
            lienzo = '<div class="lienzo"></div><p class="tenue">Todavía no hay ninguna vista tejida.</p>'
            al_telon, revision = "", ""
        if en_curso:
            lienzo += f'<p class="aviso">Hay {len(en_curso)} tejido(s) en curso; la página se actualiza sola.</p>'

        lista_notas = notas_de(nombre)

        puntadas = []
        for p in mesa.historia("trama", nombre, 50):
            t = por_sha.get(p.sha)
            imagen = (f'<a href="/trabajos/{t.id}/hoja.png"><img src="/trabajos/{t.id}/hoja.png" loading="lazy" '
                      f'alt="cómo quedaba en la puntada {p.n}"></a>') if t else ""
            puntadas.append(f'<li><strong>#{p.n}</strong> <span class="tenue">{hace(p.fecha)} · {escape(p.autor)}</span>'
                            f'<br>{escape(p.nota or "(sin nota)")}{imagen}</li>')

        return pagina(f"{nombre} · taller", f"""{aviso(request)}
<h1>{escape(nombre)}</h1><p class="tenue">{escape(resumen)}</p>
{propuesta_abierta(taller.propuestas.esperando(nombre))}
{lienzo}
<div class="botones">
  <form method="post" action="/t/{quote(nombre)}/tejer"><button class="fuerte" type="submit">Pedir una vista</button></form>
  {al_telon}
</div>
{revision}
{estado_de_mano(taller.manos.ultima(nombre))}
<h2>Cuaderno</h2>
{cuaderno(nombre)}
<ul class="notas">{lista_notas}</ul>
<h2>El hilo</h2>
<ol class="hilo">{''.join(puntadas) or '<li class="tenue">Sin puntadas.</li>'}</ol>
<h2>El texto</h2>
<details><summary>ver la trama entera</summary><pre>{escape(texto)}</pre></details>""")

    # ------------------------------------------------------------ pedidos

    @mcp.custom_route("/t/{nombre}/notas", methods=["POST"])
    async def anotar(request: Request) -> Response:
        nombre = request.path_params["nombre"]
        if not mismo_origen(request):
            return Response("otro origen", status_code=403)
        datos = await request.form()
        para = str(datos.get("para", "")) if datos.get("para") in AGENTES else None
        try:
            n = mesa.anotar(nombre, str(datos.get("texto", "")), AUTOR_WEB, para=para,
                            nueva=bool(mesa.notas(nombre)))       # en una pedida también se anota
        except Rechazo as e:
            return volver(f"/t/{quote(nombre)}", str(e))
        return volver(f"/t/{quote(nombre)}", f"anotado (nota {n.id}): la próxima mano lo va a leer")

    @mcp.custom_route("/t/{nombre}/tejer", methods=["POST"])
    async def tejer(request: Request) -> Response:
        nombre = request.path_params["nombre"]
        if not mismo_origen(request):
            return Response("otro origen", status_code=403)
        try:
            archivos = mesa.instantanea(nombre)
        except Rechazo as e:
            return volver(f"/t/{quote(nombre)}", str(e))
        except ErroresDeTrama as e:
            return volver(f"/t/{quote(nombre)}", f"la trama no evalúa: {e.errores[0]}")
        t = cola.encolar(mesa.ruta(nombre).stem, "vista", archivos, AUTOR_WEB)
        return volver(f"/t/{quote(nombre)}", f"pedida: {cola.delante(t.id)} antes; aparece acá cuando esté")

    @mcp.custom_route("/propuestas/{id}/{accion}", methods=["POST"])
    async def contestar(request: Request) -> Response:
        """La respuesta a lo que la aguja dejó: aprobar o corregir un encargo,
        elegir un boceto (o ninguno, y decir qué falta), responder una pregunta. Una
        corrección es además una nota: la próxima mano la lee."""
        if not mismo_origen(request):
            return Response("otro origen", status_code=403)
        accion = request.path_params["accion"]
        try:
            pr = taller.propuestas.propuesta(int(request.path_params["id"]))
        except (KeyError, ValueError):
            return volver("/", "esa propuesta no existe")
        datos = await request.form()
        texto = " ".join(str(datos.get("texto", "")).split())
        aca = f"/t/{quote(pr.trama)}"
        try:
            if accion == "aprobar" and pr.tipo == "encargo":
                taller.propuestas.contestar(pr.id, "aprobada")
                hecho = "aprobado: la aguja sigue con esto"
            elif accion == "corregir" and pr.tipo in ("encargo", "bocetos"):
                if not texto:
                    return volver(aca, "escribí qué cambiar")
                mesa.anotar(pr.trama, texto, AUTOR_WEB, nueva=True)
                taller.propuestas.contestar(pr.id, "corregida", texto)
                hecho = "anotado: la aguja lo vuelve a pensar con lo que dijiste"
            elif accion == "elegir" and pr.tipo == "bocetos":
                letra = str(datos.get("letra", ""))
                taller.propuestas.contestar(pr.id, "elegida", letra)
                hecho = f"elegiste el {letra}: la aguja escribe la trama a partir de ese"
            elif accion == "responder" and pr.tipo == "pregunta":
                if not texto:
                    return volver(aca, "escribí tu respuesta")
                taller.propuestas.contestar(pr.id, "respondida", texto)
                hecho = "contestado: la aguja sigue"
            else:
                return volver(aca, "eso no se le contesta a esta propuesta")
        except (ValueError, Rechazo) as e:
            return volver(aca, str(e))
        return volver(aca, hecho)

    @mcp.custom_route("/trabajos/{id}/al-telon", methods=["POST"])
    async def al_telon(request: Request) -> Response:
        if not mismo_origen(request):
            return Response("otro origen", status_code=403)
        try:
            datos = taller.al_telon(request.path_params["id"])
        except (KeyError, ValueError) as e:
            return volver("/", str(e))
        return volver(f"/t/{quote(datos['trama'])}",
                      "mandada a tu telón: aparece si en la laptop corre «taller escuchar»")


def montar_dibujos(taller) -> None:
    """Las páginas de los dibujos: la mesa de dibujo (/dibujos) y cada dibujo
    (/d/<nombre>) con sus dos caras, su hilo de puntadas y sus archivos."""
    from starlette.responses import FileResponse
    from .dibujo import CARAS
    from .dibujos import EXTENSION
    from .ojos import describir as describir_avisos
    from .ojos import revisar
    mcp, dibujos = taller.mcp, taller.dibujos
    QUE_ES = {"croquis": "a mano, para pensar (Excalidraw)", "plano": "prolijo, para que dure (draw.io)"}

    def imagen(nombre: str, cara: str, n: int | None = None, clase: str = "") -> str:
        src = f"/d/{quote(nombre)}/{cara}.png" + (f"?n={n}" if n else "")
        return (f'<a href="{src}"><img class="{clase}" src="{src}" loading="lazy" '
                f'alt="el {cara} de {escape(nombre)}"></a>')

    @mcp.custom_route("/dibujos", methods=["GET"])
    async def mesa_de_dibujo(request: Request) -> Response:
        tarjetas = []
        filas = sorted(dibujos.listar(), key=lambda f: -max((d["ultima"].fecha for d in f["caras"].values()
                                                              if d["ultima"]), default=0))
        for f in filas:
            nombre = f["nombre"]
            ultima = max(f["caras"].items(), key=lambda kv: kv[1]["ultima"].fecha if kv[1]["ultima"] else 0)
            cara, datos = ultima
            caras_txt = " · ".join(f'{c} ({d["piezas"]} piezas)' for c, d in f["caras"].items())
            quien = f'{escape(datos["ultima"].autor)}, {hace(datos["ultima"].fecha)}' if datos["ultima"] else ""
            tarjetas.append(f"""<a class="colgada" href="/d/{quote(nombre)}">
<div class="clavo"></div><img src="/d/{quote(nombre)}/{cara}.png" alt="el {cara} de {escape(nombre)}" loading="lazy">
<div class="pie"><strong>{escape(nombre)}</strong><span class="tenue">{escape(caras_txt)} · {quien}
{' · ' + notas_abiertas(f['notas']) if f['notas'] else ''}</span></div></a>""")
        cuerpo = (f"""{aviso(request)}<style>{CSS_CHARLA}{CSS_CHARLA_GENERAL}</style>
<div class="encabezado-mesa"><h1>La mesa de dibujo</h1>
  <button type="button" id="charla-boton" class="charla-boton" aria-controls="charla" aria-expanded="false"
    title="la charla general con Baldr">Baldr <span class="charla-nuevos" hidden></span></button></div>
<p class="tenue">Cada dibujo tiene dos caras: el <strong>croquis</strong> (a mano, para pensar) y el
<strong>plano</strong> (prolijo, para que dure). Dibujalos vos, o pedíselos a un agente; se guardan solos.</p>
<p class="tenue"><a href="/drive">Tu Drive</a>: los dibujos que pongas ahí se editan también con draw.io, y lo que
otros cambien vuelve acá.</p>
<p class="tenue"><a href="/confluence">Confluence</a>: la tercera cara de un dibujo es una pizarra de Confluence que
sale del plano; ponela en un espacio y queda igual al plano.</p>
{en_el_bolsillo(taller)}
<form class="nuevo" method="get" action="/dibujos/nuevo">
  <label for="nombre">Un dibujo nuevo</label>
  <div class="fila"><input type="text" id="nombre" name="nombre" placeholder="nombre (por ejemplo: la-casa)"
    pattern="[A-Za-z0-9ÁÉÍÓÚáéíóúÑñÜü_][A-Za-z0-9ÁÉÍÓÚáéíóúÑñÜü_ -]*" required>
  <button type="submit" name="cara" value="croquis" class="fuerte">Croquis</button>
  <button type="submit" name="cara" value="plano">Plano</button></div>
</form>"""
                  + ("".join(tarjetas) or '<p class="tenue">Todavía no hay dibujos.</p>')
                  + panel_de_charla("", "general", taller.editores, general=True))
        return pagina("dibujos · taller", cuerpo, oficio="dibujos")

    @mcp.custom_route("/dibujos/lista", methods=["GET"])
    async def lista_de_dibujos(request: Request) -> Response:
        """Cada dibujo con el sha de cada cara: lo que mira el bolsillo para sincronizar."""
        from starlette.responses import JSONResponse
        from .mesa import sha256

        def armar() -> dict:
            fuera = {}
            for nombre in dibujos.nombres():
                fuera[nombre] = {c: sha256(dibujos.leer_bytes(nombre, c)) for c in dibujos.caras(nombre)}
            return fuera
        return JSONResponse(await asyncio.to_thread(armar), headers={"Cache-Control": "no-store"})

    @mcp.custom_route("/dibujos/nuevo", methods=["GET"])
    async def dibujo_nuevo(request: Request) -> Response:
        nombre = "-".join((request.query_params.get("nombre") or "").strip().split())
        cara = request.query_params.get("cara") if request.query_params.get("cara") in CARAS else "croquis"
        if not NOMBRE.match(nombre):
            return volver("/dibujos", "ese nombre no sirve: letras, números, - y _")
        base, n = nombre, 2
        while dibujos.existe(nombre):
            nombre, n = f"{base}-{n}", n + 1
        return RedirectResponse(f"/d/{quote(nombre)}?cara={cara}", status_code=303)

    @mcp.custom_route("/d/{nombre}", methods=["GET"])
    async def editor(request: Request) -> Response:
        nombre = request.path_params["nombre"]
        if not NOMBRE.match(nombre):
            return pagina("taller", f'<p class="aviso">«{escape(nombre)}» no sirve como nombre de dibujo.</p>'
                                    '<p><a href="/dibujos">volver a la mesa de dibujo</a></p>', vivo=False)
        await asyncio.to_thread(dibujos.espejar, nombre)        # la primera vez, las dos caras se juntan
        caras = dibujos.caras(nombre)
        cara = request.query_params.get("cara")
        if cara == "pizarra" and caras:
            return pagina_de_editor(nombre, cara, caras, taller.editores)
        if cara not in CARAS:      # la que se tocó último; si no hay ninguna, el croquis
            cara = max(caras, key=lambda c: (dibujos.ultima(nombre, c).fecha if dibujos.ultima(nombre, c) else 0),
                       default="croquis")
        return pagina_de_editor(nombre, cara, caras, taller.editores)

    async def hilo_de_dibujo(request: Request, nombre: str) -> Response:
        try:
            caras = dibujos.caras(nombre)
        except Rechazo:
            caras = []
        if not caras:
            return pagina("taller", f'<p class="aviso">No hay ningún dibujo «{escape(nombre)}».</p>'
                                    '<p><a href="/dibujos">volver a la mesa de dibujo</a></p>', vivo=False)
        secciones = []
        for cara in CARAS:
            if cara not in caras:
                secciones.append(f'<h2>{cara}</h2><p class="tenue">Este dibujo todavía no tiene {cara} '
                                 f'({QUE_ES[cara]}).</p>')
                continue
            modelo = dibujos.modelo(nombre, cara)
            avisos = revisar(modelo, cara)
            ultima_n = dibujos.ultima(nombre, cara).n if dibujos.ultima(nombre, cara) else 0
            puntadas = []
            for p in dibujos.historia(nombre, cara, 50):
                foto = imagen(nombre, cara, p.n) if dibujos.vista(nombre, cara, p.n) else ""
                puntadas.append(f'<li><strong>#{p.n}</strong> <span class="tenue">{hace(p.fecha)} · '
                                f'{escape(p.autor)}</span><br>{escape(p.nota or "(sin nota)")}'
                                f'{foto if p.n != ultima_n else ""}</li>')
            revision = "<br>".join(escape(l) for l in describir_avisos(avisos, cara).splitlines())
            archivo = f"{nombre}{EXTENSION[cara]}"
            secciones.append(f"""<div class="encabezado"><h2>{cara}</h2>
<a class="boton" href="/d/{quote(nombre)}/{quote(archivo)}" download>Bajar {escape(archivo)}</a></div>
<p class="tenue">{QUE_ES[cara]} · {len(modelo.piezas)} piezas, {len(modelo.flechas)} flechas
{f' · {len(modelo.sueltos)} cosas dibujadas a mano' if modelo.sueltos else ''}</p>
{imagen(nombre, cara, clase="dibujo")}
<p class="tenue">{revision}</p>
<details><summary>el hilo del {cara} ({len(puntadas)} puntadas)</summary>
<ol class="hilo">{''.join(puntadas)}</ol></details>
<details><summary>el {cara} escrito como trazo</summary><pre>{escape(dibujos.describir(nombre, cara))}</pre></details>""")
        lista = "".join(f'<li class="{"resuelta" if n.resuelta else ""}">{escape(str(n))}</li>'
                        for n in taller.mesa.notas(nombre, que="dibujo"))
        return pagina(f"{nombre} · dibujos · taller", oficio="dibujos", cuerpo=f"""{aviso(request)}
<p class="tenue"><a href="/dibujos">la mesa de dibujo</a> · <a href="/d/{quote(nombre)}">dibujar</a></p>
<h1>{escape(nombre)}: la historia</h1>
{''.join(secciones)}
{f'<h2>Cuaderno</h2><ul class="notas">{lista}</ul>' if lista else ''}""")

    @mcp.custom_route("/d/{nombre}/{archivo}", methods=["GET"])
    async def archivo_de_dibujo(request: Request) -> Response:
        nombre, archivo = request.path_params["nombre"], request.path_params["archivo"]
        if archivo == "hilo":
            return await hilo_de_dibujo(request, nombre)
        if archivo in ("pizarra.svg", "pizarra-confluence.svg"):
            from .pizarra import desde_plano
            try:
                await asyncio.to_thread(dibujos.espejar, nombre)
                plano = dibujos.leer_bytes(nombre, "plano")
            except Rechazo:
                plano = None
            if not plano:
                return PlainTextResponse("ese dibujo no tiene plano", status_code=404)
            p = await asyncio.to_thread(desde_plano, plano)
            return Response(p.vista() if archivo == "pizarra.svg" else p.svg(), media_type="image/svg+xml",
                            headers={"Cache-Control": "no-store", "X-Taller-Avisos": quote(" · ".join(p.avisos))})
        try:
            for cara in CARAS:
                if archivo == f"{cara}.png":
                    n = request.query_params.get("n")
                    if n:
                        vista = dibujos.vista(nombre, cara, int(n))
                        ruta = vista[0] if vista else None
                    else:
                        ruta = await taller.pintada(nombre, cara)
                    if ruta is None:
                        return PlainTextResponse("no hay imagen de esa cara", status_code=404)
                    return FileResponse(ruta, media_type="image/png", headers={"Cache-Control": "no-store"})
                if archivo == f"{nombre}{EXTENSION[cara]}":
                    ruta = dibujos.ruta(nombre, cara)
                    if not ruta.is_file():
                        break
                    tipo = "application/json" if cara == "croquis" else "application/vnd.jgraph.mxfile"
                    from .mesa import sha256
                    return FileResponse(ruta, media_type=tipo, filename=archivo,
                                        headers={"Cache-Control": "no-store",
                                                 "X-Taller-Sha": sha256(ruta.read_bytes())})
        except (Rechazo, ValueError):
            pass
        return PlainTextResponse("no está", status_code=404)

    @mcp.custom_route("/d/{nombre}/{cara}", methods=["POST"])
    async def guardar_a_mano(request: Request) -> Response:
        from starlette.responses import JSONResponse
        if not mismo_origen(request):
            return JSONResponse({"error": "otro origen"}, status_code=403)
        nombre, cara = request.path_params["nombre"], request.path_params["cara"]
        from starlette.requests import ClientDisconnect
        try:
            cuerpo = await request.json()
            datos = str(cuerpo["datos"]).encode("utf-8")
        except ClientDisconnect:            # la página se fue antes de terminar de mandar
            return Response(status_code=499)
        except (ValueError, KeyError, TypeError):
            return JSONResponse({"error": "falta lo dibujado (datos)"}, status_code=400)
        if len(datos) > 40_000_000:
            return JSONResponse({"error": "el dibujo es demasiado grande (más de 40 MB)"}, status_code=413)
        try:
            from .dibujos import NOTA_A_MANO
            nota = " ".join(str(cuerpo.get("nota") or "").split())[:120] or NOTA_A_MANO
            r = await asyncio.to_thread(dibujos.guardar_a_mano, nombre, cara, datos, cuerpo.get("base") or None,
                                        AUTOR_A_MANO, str(cuerpo.get("origen") or "") or None, nota)
        except Rechazo as e:
            return JSONResponse({"error": str(e)}, status_code=400)
        from .mesa import sha256
        return JSONResponse({"sha": sha256(r.datos), "n": r.puntada.n, "fusionado": r.fusionado,
                             "datos": r.datos.decode("utf-8") if r.fusionado else None})


_HUELLAS: dict[tuple[str, float], str] = {}


def huella(editores: Path | None, ruta: str) -> str:
    """Un pedacito del sha de un archivo de los editores, para la URL: /editores/
    se sirve con una hora de caché, y así un archivo nuevo llega al toque."""
    if editores is None:
        return "0"
    archivo = Path(editores) / ruta
    try:
        clave = (str(archivo), archivo.stat().st_mtime)
    except OSError:
        return "0"
    if clave not in _HUELLAS:
        _HUELLAS[clave] = hashlib.sha256(archivo.read_bytes()).hexdigest()[:10]
    return _HUELLAS[clave]


CSS_CHARLA = """.charla-boton{font:inherit;font-size:13px;font-weight:600;padding:4px 12px;min-height:0;border-radius:999px;
display:inline-flex;gap:6px;align-items:center}
.charla-boton[aria-expanded=true],.charla-boton.avisa{background:var(--hilo);border-color:var(--hilo);color:#fff}
.charla-nuevos{min-width:18px;height:18px;padding:0 5px;border-radius:999px;background:var(--hilo);color:#fff;
font-size:11px;line-height:18px;text-align:center}
.charla-boton[aria-expanded=true] .charla-nuevos,.charla-boton.avisa .charla-nuevos{background:#fff;color:var(--hilo)}
.charla-nuevos[hidden]{display:none}
.charla{--ancho-charla:360px;width:var(--ancho-charla);flex:none;display:flex;flex-direction:column;min-height:0;
background:var(--tela);border-left:1px solid var(--borde);position:relative;font-size:15px}
.charla[hidden]{display:none}
.charla-borde{position:absolute;left:-4px;top:0;bottom:0;width:8px;cursor:col-resize;z-index:2}
.charla-borde:hover{background:color-mix(in srgb,var(--hilo) 35%,transparent)}
.charla-cabeza{display:flex;align-items:flex-start;gap:8px;padding:10px 12px 8px;border-bottom:1px solid var(--borde)}
.charla-cabeza>div{flex:1;min-width:0}
.charla-cerrar{min-height:0;padding:0 8px;border:0;background:none;color:var(--tenue);font-size:22px;line-height:1}
.charla-cerrar:hover{color:var(--tinta)}
.charla-tenue{color:var(--tenue);font-size:13px}
.charla-laptop{font-size:12px;color:var(--tenue)}
.charla-laptop::before{content:"○ "}
.charla-laptop.ok::before{content:"● ";color:var(--ok)}
.charla-mensajes{flex:1;overflow:auto;list-style:none;margin:0;padding:12px;display:flex;flex-direction:column;gap:10px}
.charla-mensajes p{margin:0 0 6px}
.charla-mensajes p:last-child{margin-bottom:0}
.charla-mensajes ul,.charla-mensajes ol{margin:4px 0;padding-left:20px}
.charla-mensajes code{font-size:13px;background:var(--papel);padding:0 4px;border-radius:4px}
.charla-yo{align-self:flex-end;max-width:88%;display:flex;flex-direction:column;align-items:flex-end}
.charla-yo .charla-globo{background:var(--papel);border:1px solid var(--borde);border-radius:12px 12px 4px 12px;
padding:8px 11px;overflow-wrap:anywhere}
.charla-pie{display:flex;flex-wrap:wrap;gap:6px;align-items:center;justify-content:flex-end;margin-top:3px}
.charla-contesto{font-size:12px;color:var(--tenue)}
.charla-estado{font-size:12px;color:var(--tenue)}
.charla-estado.mal{color:var(--mal)}
.charla-chico{font-size:12px;padding:2px 10px;min-height:0;border-radius:999px}
.charla-baldr{max-width:94%;border-left:3px solid var(--hilo);padding:2px 0 2px 11px;overflow-wrap:anywhere}
.charla-tarjeta{background:var(--papel);border:1px solid var(--borde);border-left:3px solid var(--hilo);
border-radius:6px;padding:9px 12px}
.charla-titulo{font-size:12px;text-transform:uppercase;letter-spacing:.08em;color:var(--hilo);font-weight:700}
.charla-opciones{display:flex;flex-wrap:wrap;gap:6px;margin:8px 0 4px}
.charla-opcion{font-size:14px;padding:6px 12px;min-height:36px;border-color:var(--hilo)}
.charla-opcion:disabled{opacity:.5;cursor:default}
.charla-acciones{list-style:none;padding:0!important;margin:8px 0!important;display:flex;flex-direction:column;gap:8px}
.charla-acciones li{background:var(--tela);border:1px solid var(--borde);border-radius:6px;padding:7px 9px;font-size:14px}
.charla-sistema{font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:.06em;color:var(--tenue);
margin-right:6px}
.charla-accion label{display:flex;gap:8px;align-items:flex-start;margin:0;font-size:14px;color:var(--tinta)}
.charla-accion.con-casilla label{cursor:pointer}
.charla-accion label strong{font-weight:600}
.charla-marca{margin:3px 0 0;width:18px;height:18px;flex:none;accent-color:var(--hilo)}
.charla-accion.con-casilla .charla-accion-mas{margin-left:26px}
.charla-accion-mas>*{margin:3px 0 0!important}
.charla-accion.es-imposible,.charla-accion.es-no,.charla-accion.es-deshecha{opacity:.7}
.charla-accion.es-hecha{border-color:var(--ok)!important}
.charla-accion.es-falló{border-color:var(--mal)!important}
.charla-mal{color:var(--mal);font-size:13px}
.charla-mal p{color:var(--mal)}
.charla-hecha{font-size:13px;color:var(--ok)}
.charla-hecha a{color:inherit;font-weight:600}
.charla-detalle summary{font-size:13px;color:var(--tenue);cursor:pointer}
.charla-detalle>*:not(summary){font-size:13px;background:var(--papel);padding:6px 8px;border-radius:4px;margin-top:4px}
.charla-decidir{display:flex;flex-wrap:wrap;gap:6px;align-items:center;margin:4px 0 6px}
.charla-permitir{background:var(--hilo);border-color:var(--hilo);color:#fff;font-weight:600;min-height:36px;padding:6px 14px}
.charla-permitir:disabled{background:none;color:var(--tenue);border-color:var(--borde);font-weight:400}
.charla-dibujo{font-size:13px;color:var(--tenue);margin-top:4px!important}
.charla-gasto{font-size:12px;color:var(--tenue)}
.charla-gasto[hidden]{display:none}
.charla-costo{font-size:12px;color:var(--tenue);margin-top:4px!important}
.charla-elegidas{border-left-color:var(--ok)}
.charla-dibujo.mal summary{color:var(--mal);cursor:pointer}
.charla-dibujo pre{white-space:pre-wrap;font-size:12px}
.charla-aviso{font-size:13px;color:var(--tenue);text-align:center}
.charla-vacio{color:var(--tenue);font-size:14px;margin:auto 0;padding:8px}
.charla-vacio strong{color:var(--tinta)}
.puntos{display:inline-flex;gap:3px;vertical-align:middle;margin-right:4px}
.puntos i{width:5px;height:5px;border-radius:50%;background:var(--hilo);animation:latido 1.2s infinite ease-in-out}
.puntos i:nth-child(2){animation-delay:.2s}.puntos i:nth-child(3){animation-delay:.4s}
@keyframes latido{0%,80%,100%{opacity:.25}40%{opacity:1}}
@media (prefers-reduced-motion:reduce){.puntos i{animation:none;opacity:.7}}
.charla-form{border-top:1px solid var(--borde);padding:8px 12px 12px;display:flex;flex-direction:column;gap:6px}
.charla-contexto{font-size:12px;color:var(--tenue);margin:0}
.charla-contesta{display:flex;gap:6px;align-items:flex-start;margin:0;font-size:13px;background:var(--papel);
border-left:3px solid var(--hilo);padding:4px 8px;border-radius:4px}
.charla-contesta[hidden]{display:none}
.charla-contesta span{flex:1}
.charla-contesta button{min-height:0;padding:0 6px;border:0;background:none;color:var(--tenue)}
.charla-form textarea{min-height:52px;max-height:40vh;resize:vertical;font-size:15px}
.charla-form textarea:focus-visible,.charla-boton:focus-visible{outline:2px solid var(--hilo);
outline-offset:1px}
.charla-botones{display:flex;align-items:center;justify-content:space-between;gap:8px}
.charla-botones button{min-height:36px;padding:6px 16px}
@media (max-width:700px){
.charla{position:fixed;left:0;right:0;bottom:0;width:auto;height:min(72dvh,600px);border-left:0;
border-top:1px solid var(--borde);border-radius:14px 14px 0 0;box-shadow:0 -10px 30px rgba(0,0,0,.25);z-index:10}
.charla-borde{display:none}
.charla-form textarea{font-size:16px}
}
"""


CSS_CHARLA_GENERAL = """
.charla.flotante{position:fixed;top:0;right:0;bottom:0;z-index:20;box-shadow:-12px 0 30px rgba(0,0,0,.18)}
@media (max-width:700px){.charla.flotante{top:auto}}
.encabezado-mesa{display:flex;align-items:center;gap:12px;flex-wrap:wrap}
.encabezado-mesa h1{margin-right:auto}
"""


def panel_de_charla(nombre: str, cara: str, editores: Path | None, general: bool = False) -> str:
    """La charla del dibujo (ver `charlas`): el panel al costado y su script. `general`: la
    de la mesa de dibujo, que no es de ningún dibujo (flota sobre la página)."""
    contexto = "la mesa de dibujo · todos los dibujos" if general else f"{escape(nombre)} · {cara}"
    pide = "Pedile algo a Baldr: un dibujo nuevo, algo sobre tus dibujos…" if general else "Pedile algo sobre este dibujo…"
    return f"""<aside id="charla" class="charla{' flotante' if general else ''}" data-nombre="{escape(nombre)}"
  data-cara="{cara}" hidden aria-label="La charla con Baldr">
  <div class="charla-borde" title="arrastrá para cambiar el ancho" aria-hidden="true"></div>
  <div class="charla-cabeza">
    <div><strong>Baldr</strong> <span class="charla-tenue">· piensa Kiro, en tu laptop</span>
      <div id="charla-laptop" class="charla-laptop" role="status">mirando…</div>
      <div id="charla-gasto" class="charla-gasto" hidden></div></div>
    <button type="button" class="charla-cerrar" aria-label="ocultar la charla" title="ocultar">×</button>
  </div>
  <ol id="charla-mensajes" class="charla-mensajes" aria-live="polite"></ol>
  <form id="charla-form" class="charla-form">
    <p id="charla-contesta" class="charla-contesta" hidden><span></span>
      <button type="button" aria-label="no contestar la pregunta">×</button></p>
    <p id="charla-elegidas" class="charla-contesta charla-elegidas" hidden><span></span>
      <button type="button" aria-label="no usar las piezas elegidas" title="no usarlas">×</button></p>
    <label class="charla-contexto" for="charla-texto">{contexto}</label>
    <textarea id="charla-texto" rows="2" placeholder="{pide}" maxlength="8000"></textarea>
    <div class="charla-botones"><span class="charla-tenue">Enter manda · Shift+Enter, otro renglón</span>
      <button type="submit" class="fuerte">Mandar</button></div>
  </form>
</aside>
<script type="module" src="/editores/charla.js?v={huella(editores, "charla.js")}"></script>"""


def pagina_de_editor(nombre: str, cara: str, caras: list[str], editores: Path | None = None) -> HTMLResponse:
    """El dibujo a pantalla completa: arriba el nombre, las dos caras y si se
    guardó; abajo el editor de la cara elegida (Excalidraw o draw.io, de casa)
    y, al costado, la charla con Baldr (se oculta y se muestra)."""
    n = quote(nombre)
    titulos = {"croquis": ("Croquis", "a mano"), "plano": ("Plano", "prolijo"), "pizarra": ("Pizarra", "en Confluence")}
    pestanas = "".join(
        f'<a class="pestana{" activa" if c == cara else ""}" href="/d/{n}?cara={c}">'
        f'{titulos[c][0]}<span>{titulos[c][1]}{"" if c in caras or c == "pizarra" else " · nuevo"}</span></a>'
        for c in ("croquis", "plano", "pizarra"))
    if cara == "pizarra":
        editor = f"""<div class="pizarra">
  <div class="panel" id="confluence" data-nombre="{escape(nombre)}"><p class="tenue">mirando Confluence…</p></div>
  <div class="lienzo-pizarra"><img id="vista" alt="la pizarra de {escape(nombre)}, como va a quedar en Confluence"
    src="/d/{n}/pizarra.svg"></div>
</div>"""
    elif cara == "croquis":
        editor = (f'<div id="croquis" class="lienzo-editor" data-nombre="{escape(nombre)}"></div>'
                  '<script>window.EXCALIDRAW_ASSET_PATH = "/editores/croquis/";</script>'
                  f'<link rel="stylesheet" href="/editores/croquis/editor.css?v={huella(editores, "croquis/editor.css")}">'
                  f'<script type="module" src="/editores/croquis/editor.js?v={huella(editores, "croquis/editor.js")}">'
                  '</script>')
    else:
        editor = (f'<p id="aviso-plano" class="aviso-plano" hidden><span></span> '
                  f'<button type="button">Traer lo nuevo</button></p>'
                  f'<iframe id="plano" class="lienzo-editor" data-nombre="{escape(nombre)}" title="el plano de {escape(nombre)}" '
                  f'data-piel="/editores/piel.css?v={huella(editores, "piel.css")}" '
                  'src="/editores/drawio/index.html?embed=1&amp;proto=json&amp;spin=1&amp;saveAndExit=0&amp;noSaveBtn=1'
                  '&amp;noExitBtn=1&amp;lang=es&amp;stealth=1&amp;libraries=1&amp;dark=auto&amp;ui=simple"></iframe>'
                  f'<script type="module" src="/editores/piel.js?v={huella(editores, "piel.js")}"></script>'
                  f'<script type="module" src="/editores/plano.js?v={huella(editores, "plano.js")}"></script>')
    html = f"""<!doctype html>
<html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>{escape(nombre)} · {cara} · taller</title>
<style>{ESTILO}
html,body{{height:100%;overflow:hidden}}
body{{display:flex;flex-direction:column}}
.barra{{display:flex;align-items:center;gap:10px;padding:6px 12px;border-bottom:1px solid var(--borde);
flex-wrap:wrap;min-height:48px}}
.barra a.marca{{font-weight:700;color:var(--tinta);text-decoration:none}}
.barra h1{{font-size:17px;margin:0}}
.pestanas{{display:flex;gap:4px}}
.pestana{{display:flex;flex-direction:column;padding:4px 12px;border-radius:8px;text-decoration:none;
color:var(--tinta);border:1px solid var(--borde);line-height:1.2;font-weight:600}}
.pestana span{{font-size:11px;font-weight:400;color:var(--tenue)}}
.pestana.activa{{background:var(--hilo);border-color:var(--hilo);color:#fff}}
.pestana.activa span{{color:#fff}}
#estado{{font-size:13px;color:var(--tenue);margin-left:auto}}
.barra .historia{{font-size:13px}}
.barra .drive{{font-size:13px}}
.barra .drive button{{font:inherit;font-size:13px;padding:4px 10px;min-height:0;border-radius:999px}}
.lienzo-editor{{flex:1;width:100%;border:0;min-height:0;position:relative}}
.mesa{{flex:1;display:flex;min-height:0;position:relative}}
.mesa-editor{{flex:1;display:flex;flex-direction:column;min-width:0;min-height:0}}
body.arrastrando iframe{{pointer-events:none}}
body.arrastrando{{cursor:col-resize;user-select:none}}
{CSS_CHARLA}
.aviso-plano{{margin:0;padding:8px 12px;background:var(--tela);border-bottom:2px solid var(--hilo)}}
.aviso-plano[hidden]{{display:none}}
.pizarra{{flex:1;display:flex;min-height:0}}
.pizarra .panel{{width:320px;flex:none;padding:14px 16px;border-right:1px solid var(--borde);overflow:auto;font-size:14px;
background:var(--papel)}}
.pizarra .panel h2{{font-size:13px;margin:0 0 8px}}
.pizarra .panel label{{margin:14px 0 6px;font-weight:600}}
.pizarra .panel .marca{{display:flex;gap:8px;align-items:flex-start;font-weight:400;color:var(--tinta)}}
.pizarra .panel .marca input{{margin-top:4px}}
.pizarra .panel .poner{{width:100%;margin-top:14px}}
.pizarra .panel .aviso{{margin:8px 0;font-size:13px}}
.pizarra .panel .donde{{width:100%;display:flex;align-items:center;gap:10px;text-align:left;padding:8px 12px;
min-height:48px}}
.pizarra .panel .donde .icono{{color:var(--hilo)}}
.pizarra .panel .donde #donde-texto{{flex:1;font-weight:600;overflow-wrap:anywhere;line-height:1.3}}
.pizarra .panel .donde .cambiar{{color:var(--hilo);font-size:13px;flex:none}}
.pizarra .panel details.link{{margin-top:8px;font-size:13px}}
.pizarra .panel details.link input{{margin-top:6px}}
.lienzo-pizarra{{flex:1;overflow:auto;background:var(--papel);padding:16px}}
.lienzo-pizarra img{{width:100%;height:auto;background:#fff;border-radius:6px;box-shadow:0 2px 10px rgba(0,0,0,.22);
cursor:zoom-in}}
.lienzo-pizarra img.real{{width:auto;max-width:none;cursor:zoom-out}}
.icono{{display:inline-block;width:16px;height:16px;flex:none;vertical-align:-3px}}
dialog.explorador{{width:min(680px,94vw);height:min(640px,86vh);padding:0;border:1px solid var(--borde);
border-radius:14px;background:var(--tela);color:var(--tinta);box-shadow:0 18px 50px rgba(0,0,0,.4)}}
dialog.explorador[open]{{display:flex;flex-direction:column}}
dialog.explorador::backdrop{{background:rgba(0,0,0,.5)}}
.exp-cabeza{{display:flex;gap:12px;align-items:flex-start;padding:16px 18px 6px}}
.exp-cabeza h2{{margin:0;font-size:18px;text-transform:none;letter-spacing:0;color:var(--tinta)}}
.exp-cabeza p{{margin:2px 0 0;font-size:13px}}
.exp-cerrar{{margin-left:auto;min-height:0;padding:2px 10px;border:0;background:none;color:var(--tenue);font-size:20px}}
.exp-cerrar:hover{{color:var(--tinta)}}
.exp-buscar{{padding:8px 18px 12px;border-bottom:1px solid var(--borde)}}
.exp-buscar input{{margin:0}}
.exp-buscar input:focus-visible,.nodo button:focus-visible,.pizarra .panel .donde:focus-visible{{outline:2px solid var(--hilo);outline-offset:1px}}
.arbol{{flex:1;overflow:auto;padding:6px 10px 14px;font-size:15px}}
.arbol h3{{font-size:12px;text-transform:uppercase;letter-spacing:.08em;color:var(--tenue);margin:16px 8px 4px}}
.arbol .estado{{padding:10px 8px;color:var(--tenue);font-size:14px}}
.arbol .estado.mal{{color:var(--mal)}}
.nodo .fila{{display:flex;align-items:center;border-radius:8px}}
.nodo .fila:hover{{background:var(--papel)}}
.nodo .fila.marcada{{background:color-mix(in srgb,var(--hilo) 16%,var(--tela));box-shadow:inset 0 0 0 1px var(--hilo)}}
.nodo .abrir{{flex:none;width:32px;height:32px;min-height:0;padding:0;border:0;background:none;color:var(--tenue);
font-size:18px;line-height:1;transition:transform .12s}}
.nodo .abrir:hover{{color:var(--tinta)}}
.nodo.abierto>.fila .abrir{{transform:rotate(90deg)}}
.nodo .elegir{{flex:1;display:flex;align-items:center;gap:8px;min-width:0;min-height:0;padding:7px 10px 7px 2px;
border:0;background:none;color:var(--tinta);text-align:left;font:inherit}}
.nodo .icono{{color:var(--tenue)}}
.nodo .icono.espacio{{color:var(--hilo)}}
.nodo .titulo{{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}}
.nodo .tipo{{margin-left:auto;padding-left:12px;font-size:12px;color:var(--tenue);white-space:nowrap;overflow:hidden;
text-overflow:ellipsis;max-width:45%}}
.nodo .hijos{{margin-left:16px;padding-left:6px;border-left:1px solid var(--borde)}}
.exp-pie{{display:flex;align-items:center;gap:12px;flex-wrap:wrap;padding:12px 18px;border-top:1px solid var(--borde);
background:var(--papel);border-radius:0 0 14px 14px}}
.exp-eleccion{{flex:1;min-width:200px;font-size:14px;line-height:1.35;overflow-wrap:anywhere}}
.exp-eleccion strong{{display:block;font-size:15px}}
.exp-pie .botones{{margin:0}}
@media (max-width:700px){{.pizarra{{flex-direction:column}}.pizarra .panel{{width:auto;border-right:0;
border-bottom:1px solid var(--borde)}}
dialog.explorador{{width:100vw;max-width:100vw;height:100dvh;max-height:100dvh;margin:0;border-radius:0}}
.exp-pie{{border-radius:0}}}}
</style></head>
<body>
<div class="barra">
  <a class="marca" href="/dibujos" title="la mesa de dibujo">taller</a>
  <h1>{escape(nombre)}</h1>
  <nav class="pestanas">{pestanas}</nav>
  <span id="estado" role="status">abriendo…</span>
  <span id="drive" class="drive"></span>
  <a class="historia" href="/d/{n}/hilo">historia</a>
  <button type="button" id="charla-boton" class="charla-boton" aria-controls="charla" aria-expanded="false">Baldr
    <span class="charla-nuevos" hidden></span></button>
</div>
<div class="mesa">
<div class="mesa-editor">
{editor}
</div>
{panel_de_charla(nombre, cara, editores)}
</div>
<script>
// Irse de la página (otra cara, la historia, la mesa) espera a que termine de guardarse;
// cerrar la pestaña con algo sin guardar avisa.
document.querySelectorAll(".barra a").forEach((a) => a.addEventListener("click", async (e) => {{
  if (!window.tallerGuardar) return;
  e.preventDefault();
  document.getElementById("estado").textContent = "guardando antes de irse…";
  await Promise.race([window.tallerGuardar(), new Promise((r) => setTimeout(r, 6000))]);
  location.href = a.href;
}}));
// En mi Drive: cómo está y el interruptor (sin irse de la página)
(async () => {{
  const lugar = document.getElementById("drive");
  const url = "/drive/de/{n}";
  const pintar = (d) => {{
    if (!d.conectado) {{ lugar.innerHTML = '<a href="/drive">conectar Drive</a>'; return; }}
    if (!d.en_drive) {{ lugar.innerHTML = '<button type="button" data-poner="1">Poner en mi Drive</button>'; }}
    else {{
      const estado = d.error ? "Drive: " + d.error : (d.estado === "al día" ? "en tu Drive ✓" : "Drive: " + d.estado);
      lugar.innerHTML = (d.link ? '<a href="' + d.link + '" target="_blank" rel="noopener">' + estado + '</a>' : estado)
        + ' <button type="button" data-poner="0" title="dejar de replicar">✕</button>';
    }}
    lugar.querySelectorAll("button").forEach((b) => b.addEventListener("click", async () => {{
      const r = await fetch(url, {{ method: "POST", headers: {{ "Content-Type": "application/json" }},
                                   body: JSON.stringify({{ poner: b.dataset.poner === "1" }}) }});
      pintar(await r.json());
    }}));
  }};
  const mirar = async () => {{ try {{ pintar(await (await fetch(url, {{ cache: "no-store" }})).json()); }} catch (e) {{}} }};
  await mirar();
  setInterval(mirar, 8000);
}})();
addEventListener("beforeunload", (e) => {{
  if (window.tallerSinGuardar && window.tallerSinGuardar()) {{ e.preventDefault(); e.returnValue = ""; }}
}});
{SCRIPT_PIZARRA.replace("@NOMBRE@", n) if cara == "pizarra" else ""}
</script>
</body></html>"""
    return HTMLResponse(html, headers={
        "Cache-Control": "no-store",
        "Content-Security-Policy": "default-src 'self' data: blob: 'unsafe-inline' 'unsafe-eval'; "
                                   "frame-src 'self'; frame-ancestors 'self'"})


def montar_drive(taller) -> None:
    """/drive: pegar la llave de Google, conectar, ver qué dibujos están en Drive."""
    from starlette.responses import JSONResponse
    from .drive import SinDrive
    mcp, drive, replica = taller.mcp, taller.drive, taller.replica

    @mcp.custom_route("/drive", methods=["GET"])
    async def pagina_drive(request: Request) -> Response:
        if not drive.configurado():
            cuerpo = f"""{aviso(request)}<h1>Tu Drive</h1>
<p>El taller puede dejar en tu Google Drive el plano de los dibujos que elijas, y traer lo que otros cambien ahí
con draw.io. Para eso necesita una llave que creás vos en Google Cloud: un cliente OAuth de tipo
«aplicación web», con la API de Drive habilitada en ese proyecto. Pegá acá lo que te dio Google:</p>
<form method="post" action="/drive/cliente">
  <label for="id">ID de cliente</label><input type="text" id="id" name="client_id" required
    placeholder="…apps.googleusercontent.com" autocomplete="off">
  <label for="secreto">Secreto del cliente</label><input type="password" id="secreto" name="client_secret" required
    autocomplete="off">
  <div class="botones"><button class="fuerte" type="submit">Guardar la llave</button></div>
</form>
<p class="tenue">La dirección de vuelta que tiene que estar autorizada en el cliente es
<code>{escape(drive.vuelta_url)}</code>.</p>"""
        elif not drive.conectado():
            problema = drive.problema()
            cuerpo = f"""{aviso(request)}<h1>Tu Drive</h1>
{f'<p class="aviso mal">{escape(problema)}</p>' if problema else ''}
<p>La llave está guardada. Falta que le des permiso al taller en tu cuenta de Google (solo para los archivos que
él mismo crea).</p>
<form method="post" action="/drive/conectar"><div class="botones">
  <button class="fuerte" type="submit">Conectar con Google</button></div></form>
<form method="post" action="/drive/olvidar"><button type="submit">Cambiar la llave</button></form>"""
        else:
            filas = "".join(
                f'<li><a href="/d/{quote(e.nombre)}?cara=plano"><strong>{escape(e.nombre)}</strong></a> · '
                f'<span class="tenue">{escape(e.estado)}{" · " + escape(e.error) if e.error else ""} · {hace(e.fecha)}</span>'
                + (f' · <a href="{escape(e.link)}" target="_blank" rel="noopener">abrir en draw.io</a>' if e.link else "")
                + "</li>" for e in replica.todos())
            carpeta = drive.carpeta_id()
            cuerpo = f"""{aviso(request)}<h1>Tu Drive</h1>
<p>Conectado{(' como <strong>' + escape(drive.cuenta()) + '</strong>') if drive.cuenta() else ''}.
{f'Los dibujos van a la carpeta <a href="https://drive.google.com/drive/folders/{quote(carpeta)}" target="_blank" rel="noopener">Taller</a>.' if carpeta else 'La carpeta «Taller» se crea con el primer dibujo.'}</p>
<p class="tenue">Para que otros lo editen: compartí el archivo (o la carpeta) desde Drive; ellos lo abren en
app.diagrams.net → Abrir diagrama existente → Google Drive → Compartidos conmigo. Lo que guarden vuelve solo al
taller (al plano y al croquis).</p>
<h2>En tu Drive</h2>
<ul class="telar">{filas or '<li class="tenue">Todavía ninguno: en un dibujo, «Poner en mi Drive».</li>'}</ul>
<form method="post" action="/drive/desconectar"><div class="botones"><button type="submit">Desconectar Drive</button></div></form>"""
        return pagina("Drive · taller", cuerpo, vivo=False, oficio="dibujos")

    @mcp.custom_route("/drive/cliente", methods=["POST"])
    async def drive_cliente(request: Request) -> Response:
        if not mismo_origen(request):
            return Response("otro origen", status_code=403)
        form = await request.form()
        try:
            drive.guardar_cliente(str(form.get("client_id", "")), str(form.get("client_secret", "")))
        except SinDrive as e:
            return volver("/drive", str(e))
        return volver("/drive", "llave guardada: ahora conectá con Google")

    @mcp.custom_route("/drive/conectar", methods=["POST"])
    async def drive_conectar(request: Request) -> Response:
        if not mismo_origen(request):
            return Response("otro origen", status_code=403)
        try:
            return RedirectResponse(drive.url_de_permiso(), status_code=303)
        except SinDrive as e:
            return volver("/drive", str(e))

    @mcp.custom_route("/drive/vuelta", methods=["GET"])
    async def drive_vuelta(request: Request) -> Response:
        # Llega desde Google sin la cookie del taller (SameSite=strict): la valida el state, de un solo uso.
        q = request.query_params
        if q.get("error"):
            mensaje = f"Google no dio el permiso ({q.get('error')})"
        else:
            try:
                await asyncio.to_thread(drive.vuelta, q.get("code", ""), q.get("state", ""))
                mensaje = "Drive conectado"
                replica.despertar()
            except SinDrive as e:
                mensaje = str(e)
        # una navegación desde esta misma página sí lleva la cookie
        destino = f"/drive?hecho={quote(mensaje)}"
        return HTMLResponse(f"""<!doctype html><meta charset="utf-8"><title>taller</title>
<meta http-equiv="refresh" content="0;url={escape(destino)}">
<p>{escape(mensaje)}. <a href="{escape(destino)}">Volver al taller</a></p>""", headers={"Cache-Control": "no-store"})

    @mcp.custom_route("/drive/desconectar", methods=["POST"])
    async def drive_desconectar(request: Request) -> Response:
        if not mismo_origen(request):
            return Response("otro origen", status_code=403)
        drive.desconectar()
        return volver("/drive", "Drive desconectado (los archivos que había allá quedan)")

    @mcp.custom_route("/drive/olvidar", methods=["POST"])
    async def drive_olvidar(request: Request) -> Response:
        if not mismo_origen(request):
            return Response("otro origen", status_code=403)
        drive.archivo.unlink(missing_ok=True)
        return volver("/drive", "llave borrada")

    @mcp.custom_route("/drive/de/{nombre}", methods=["GET", "POST"])
    async def dibujo_en_drive(request: Request) -> Response:
        """El interruptor de la barra del editor: GET dice cómo está; POST {poner: bool} lo cambia."""
        nombre = request.path_params["nombre"]
        if request.method == "POST":
            if not mismo_origen(request):
                return JSONResponse({"error": "otro origen"}, status_code=403)
            cuerpo = await request.json()
            try:
                if cuerpo.get("poner"):
                    replica.poner(nombre)
                else:
                    replica.sacar(nombre)
            except SinDrive as e:
                return JSONResponse({"error": str(e), "conectado": drive.conectado()}, status_code=400)
        e = replica.estado(nombre)
        return JSONResponse({"conectado": drive.conectado(), "en_drive": e is not None,
                             "estado": e.estado if e else None, "error": e.error if e else None,
                             "link": e.link if e else None})


SCRIPT_PIZARRA = """
// La pizarra: cómo está en Confluence, ponerla (eligiendo dónde) y la vista al día con el plano.
(() => {
  const panel = document.getElementById("confluence");
  const estado = document.getElementById("estado");
  const vista = document.getElementById("vista");
  const url = "/confluence/de/@NOMBRE@";
  vista.title = "clic: tamaño real / que entre";
  vista.addEventListener("click", () => vista.classList.toggle("real"));
  const esc = (t) => String(t ?? "").replace(/[&<>"]/g, (c) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;"}[c]));
  const ICONO = {
    espacio: '<svg class="icono espacio" viewBox="0 0 16 16" aria-hidden="true"><rect x="2" y="2" width="12" height="12" rx="3" fill="none" stroke="currentColor" stroke-width="1.5"/><path d="M2 6.5h12" stroke="currentColor" stroke-width="1.5"/></svg>',
    folder: '<svg class="icono" viewBox="0 0 16 16" aria-hidden="true"><path d="M1.8 4.2c0-.6.4-1 1-1h3.3l1.5 1.6h5.6c.6 0 1 .4 1 1v6.4c0 .6-.4 1-1 1H2.8c-.6 0-1-.4-1-1z" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/></svg>',
    page: '<svg class="icono" viewBox="0 0 16 16" aria-hidden="true"><path d="M3.5 1.8h5.6l3.4 3.4v9H3.5z M9 1.8v3.5h3.5" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/></svg>',
  };
  const QUE = { espacio: "espacio", page: "página", folder: "carpeta" };
  let ultimo = "", plano = "", sitio = "";
  let elegido = { url: "", texto: "Tu espacio personal" };

  // ---------------------------------------------------------------- el explorador
  const dlg = document.createElement("dialog");
  dlg.className = "explorador";
  dlg.setAttribute("aria-labelledby", "exp-titulo");
  dlg.innerHTML = '<div class="exp-cabeza"><div><h2 id="exp-titulo">¿Dónde va la pizarra?</h2>'
    + '<p class="tenue">Tocá un espacio, una carpeta o una página para elegirlo; la flecha muestra lo que tiene adentro.</p></div>'
    + '<button type="button" class="exp-cerrar" aria-label="cerrar">×</button></div>'
    + '<div class="exp-buscar"><input type="text" class="buscar" autocomplete="off" spellcheck="false" '
    + 'placeholder="Buscar un espacio, una página o una carpeta" aria-label="buscar en Confluence"></div>'
    + '<div class="arbol" role="tree"></div>'
    + '<div class="exp-pie"><div class="exp-eleccion"><span class="tenue">Va en</span><strong class="exp-camino"></strong></div>'
    + '<div class="botones"><button type="button" class="exp-cancelar">Cancelar</button>'
    + '<button type="button" class="fuerte exp-listo">Poner acá</button></div></div>';
  document.body.appendChild(dlg);
  const arbol = dlg.querySelector(".arbol"), buscar = dlg.querySelector(".buscar");
  const camino = dlg.querySelector(".exp-camino");
  let marcado = elegido;
  const marcar = (m, fila) => {
    marcado = m;
    camino.textContent = m.texto;
    arbol.querySelectorAll(".fila.marcada").forEach((f) => f.classList.remove("marcada"));
    if (fila) fila.classList.add("marcada");
  };
  const aplicar = () => {
    elegido = marcado;
    const t = document.getElementById("donde-texto");
    if (t) t.textContent = elegido.texto;
    const link = document.getElementById("donde-link");
    if (link) link.value = "";
    dlg.close();
  };
  dlg.querySelector(".exp-cerrar").addEventListener("click", () => dlg.close());
  dlg.querySelector(".exp-cancelar").addEventListener("click", () => dlg.close());
  dlg.querySelector(".exp-listo").addEventListener("click", aplicar);
  dlg.addEventListener("click", (e) => { if (e.target === dlg) dlg.close(); });     // tocar afuera cierra
  const pedir = async (u) => {
    const r = await fetch(u, { cache: "no-store" });
    const d = await r.json();
    if (!r.ok) throw new Error(d.error || "Confluence respondió " + r.status);
    return d;
  };
  const aviso = (donde, texto, mal) => { donde.innerHTML = '<div class="estado' + (mal ? " mal" : "") + '">' + esc(texto) + "</div>"; };
  const renglon = (item, ruta) => {
    const caja = document.createElement("div"); caja.className = "nodo"; caja.setAttribute("role", "treeitem");
    const aca = [...ruta, item.titulo];
    const m = { url: sitio + "/wiki" + item.url, texto: aca.join(" › ") };
    caja.innerHTML = '<div class="fila"><button type="button" class="abrir" aria-label="ver lo que tiene adentro">›</button>'
      + '<button type="button" class="elegir">' + (ICONO[item.tipo] || ICONO.page)
      + '<span class="titulo">' + esc(item.titulo) + "</span>"
      + '<span class="tipo">' + esc((QUE[item.tipo] || item.tipo) + (item.espacio ? " · " + item.espacio : "")) + "</span>"
      + '</button></div><div class="hijos" role="group" hidden></div>';
    const fila = caja.querySelector(".fila"), hijos = caja.querySelector(".hijos"), abrir = caja.querySelector(".abrir");
    if (marcado.url === m.url) fila.classList.add("marcada");
    caja.querySelector(".elegir").addEventListener("click", () => marcar(m, fila));
    caja.querySelector(".elegir").addEventListener("dblclick", () => { marcar(m, fila); aplicar(); });
    abrir.addEventListener("click", async () => {
      if (caja.classList.toggle("abierto") === false) { hijos.hidden = true; return; }
      hijos.hidden = false;
      if (hijos.dataset.cargado) return;
      aviso(hijos, "abriendo…");
      try {
        const id = item.tipo === "espacio" ? item.inicio : item.id;
        const d = await pedir("/confluence/explorar/hijos?id=" + encodeURIComponent(id)
          + "&espacio=" + encodeURIComponent(item.clave));
        hijos.innerHTML = "";
        if (!d.length) aviso(hijos, "No hay páginas ni carpetas adentro.");
        d.forEach((h) => hijos.append(renglon({ ...h, clave: item.clave }, aca)));
        hijos.dataset.cargado = "1";
      } catch (e) { aviso(hijos, e.message, true); }
    });
    return caja;
  };
  const espacio = (e) => ({ ...e, tipo: "espacio", titulo: e.nombre });
  const seccion = (titulo, items) => {
    const h = document.createElement("h3"); h.textContent = titulo; arbol.append(h);
    items.forEach((i) => arbol.append(renglon(i, [])));
  };
  let inicio = null;
  const mostrarInicio = async () => {
    aviso(arbol, "Mirando Confluence…");
    try {
      inicio = inicio || await pedir("/confluence/explorar");
      if (buscar.value.trim()) return;
      arbol.innerHTML = "";
      seccion("Tu espacio", [espacio(inicio.personal)]);
      if (inicio.favoritos.length) seccion("Favoritos", inicio.favoritos.map(espacio));
      seccion("Todos los espacios · " + inicio.todos.length, inicio.todos.map(espacio));
    } catch (e) { aviso(arbol, e.message, true); }
  };
  let espera;
  buscar.addEventListener("input", () => {
    clearTimeout(espera);
    espera = setTimeout(async () => {
      const q = buscar.value.trim();
      if (!q) return mostrarInicio();
      aviso(arbol, "Buscando «" + q + "»…");
      try {
        const d = await pedir("/confluence/explorar/buscar?q=" + encodeURIComponent(q));
        if (buscar.value.trim() !== q) return;
        arbol.innerHTML = "";
        if (!d.length) aviso(arbol, "Nada con «" + q + "».");
        d.forEach((i) => arbol.append(renglon(i.tipo === "espacio" ? espacio(i) : i, i.espacio ? [i.espacio] : [])));
      } catch (e) { aviso(arbol, e.message, true); }
    }, 350);
  });
  const abrirExplorador = () => {
    buscar.value = "";
    marcar(elegido, null);
    dlg.showModal();
    mostrarInicio();
    buscar.focus();
  };

  // ---------------------------------------------------------------- el panel
  const pintar = (d) => {
    sitio = d.sitio || sitio;
    estado.textContent = d.en_confluence ? "Confluence: " + d.estado : "así va a quedar en Confluence";
    const avisos = (d.avisos || []).map((a) => '<p class="aviso">' + esc(a) + "</p>").join("");
    let html;
    if (d.error && !d.en_confluence) {
      html = '<h2>Confluence</h2><p class="aviso mal">' + esc(d.error) + "</p>";
    } else if (d.bolsillo && !d.conectado) {
      html = "<h2>Confluence</h2><p>Estás en el bolsillo (la laptop). La pizarra la pone al día el taller de casa, "
        + 'después de la próxima vuelta con casa: <a href="/bolsillo">el bolsillo</a>.</p>';
    } else if (!d.conectado) {
      html = "<h2>Confluence</h2><p>Para ponerla en Confluence, conectalo una vez desde la laptop:</p>"
        + "<pre>taller confluence conectar</pre>"
        + (d.problema ? '<p class="aviso mal">' + esc(d.problema) + "</p>" : "");
    } else if (!d.en_confluence) {
      html = "<h2>Ponerla en Confluence</h2>"
        + '<p class="tenue">Conectado a ' + esc((d.sitio || "").replace("https://", "")) + ". La pizarra sale del plano "
        + "y queda igual a él: lo que cambies acá (en el croquis o en el plano) se ve allá.</p>"
        + "<label>Dónde</label>"
        + '<button type="button" class="donde" id="explorar">' + ICONO.espacio
        + '<span id="donde-texto">' + esc(elegido.texto) + '</span><span class="cambiar">Cambiar</span></button>'
        + '<details class="link"><summary>o pegá un link</summary>'
        + '<input type="text" id="donde-link" placeholder="una página, carpeta o espacio"></details>'
        + '<label for="titulo">Título</label><input type="text" id="titulo" maxlength="60" value="' + esc(d.nombre) + '">'
        + '<label class="marca"><input type="checkbox" id="privada" checked> Solo yo la veo (después la compartís desde Confluence)</label>'
        + '<button type="button" class="fuerte poner" data-accion="poner">Poner en Confluence</button>';
    } else {
      html = "<h2>En Confluence</h2>"
        + (d.url ? '<p><a href="' + esc(d.url) + '" target="_blank" rel="noopener">Abrir «' + esc(d.titulo) + "»</a></p>" : "")
        + "<p>" + esc(d.estado) + (d.privada ? " · solo vos la ves" : "") + "</p>"
        + (d.error ? '<p class="aviso mal">' + esc(d.error) + "</p>" : "")
        + (d.estado === "cambiada en Confluence" ? '<button type="button" class="fuerte poner" data-accion="pisar">Pisarla con lo del taller</button>' : "")
        + '<p class="tenue">Lo que se cambie en Confluence no vuelve al taller.</p>'
        + '<button type="button" class="poner" data-accion="sacar">Dejar de replicar</button>';
    }
    panel.innerHTML = html + avisos;
    const boton = document.getElementById("explorar");
    if (boton) boton.addEventListener("click", abrirExplorador);
    panel.querySelectorAll("button[data-accion]").forEach((b) => b.addEventListener("click", async () => {
      const cuerpo = { accion: b.dataset.accion };
      if (b.dataset.accion === "poner") {
        cuerpo.donde = document.getElementById("donde-link").value.trim() || elegido.url;
        cuerpo.titulo = document.getElementById("titulo").value;
        cuerpo.privada = document.getElementById("privada").checked;
      }
      b.disabled = true;
      const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(cuerpo) });
      const d = await r.json();
      ultimo = JSON.stringify(d);
      pintar(d);
    }));
  };
  const mirar = async () => {
    try {
      const d = await (await fetch(url, { cache: "no-store" })).json();
      if (d.plano && d.plano !== plano) {
        if (plano) vista.src = "/d/@NOMBRE@/pizarra.svg?" + Date.now();
        plano = d.plano;
      }
      const escribiendo = (document.activeElement && panel.contains(document.activeElement)
        && document.activeElement.tagName === "INPUT") || dlg.open;
      const clave = JSON.stringify(d);
      if (clave !== ultimo && !escribiendo) { ultimo = clave; pintar(d); }
    } catch (e) {}
  };
  mirar();
  setInterval(mirar, 5000);
})();
"""


def montar_confluence(taller) -> None:
    """/confluence: cómo está la conexión y qué dibujos están allá; /confluence/llave: lo que deja
    `taller confluence conectar`; /confluence/de/<nombre>: el panel de la pizarra en el editor."""
    from starlette.responses import JSONResponse
    from .confluence import SinConfluence
    from .mesa import sha256
    from .pizarra import desde_plano
    mcp, confluence, pizarras, dibujos = taller.mcp, taller.confluence, taller.pizarras, taller.dibujos
    avisos_por_sha: dict[str, list[str]] = {}

    @mcp.custom_route("/confluence", methods=["GET"])
    async def pagina_confluence(request: Request) -> Response:
        if not confluence.conectado():
            problema = confluence.problema()
            cuerpo = f"""{aviso(request)}<h1>Confluence</h1>
{f'<p class="aviso mal">{escape(problema)}</p>' if problema else ''}
<p>La tercera cara de un dibujo es una <strong>pizarra de Confluence</strong>: sale del plano y queda igual a él.
Para ponerla allá, el taller necesita tu permiso en Atlassian. Se da una vez, desde la laptop:</p>
<pre>taller confluence conectar</pre>
<p class="tenue">Abre el navegador en Atlassian; aceptás y listo. Es el mismo permiso que usa Claude Code (OAuth del
servidor MCP de Atlassian): el taller guarda solo el token de renovación.</p>"""
        else:
            filas = "".join(
                f'<li><a href="/d/{quote(e.nombre)}?cara=pizarra"><strong>{escape(e.nombre)}</strong></a> · '
                f'<span class="tenue">{escape(e.estado)}{" · " + escape(e.error) if e.error else ""}'
                f'{" · solo vos la ves" if e.privada else ""} · {hace(e.fecha)}</span>'
                + (f' · <a href="{escape(e.url)}" target="_blank" rel="noopener">abrir en Confluence</a>' if e.url else "")
                + "</li>" for e in pizarras.todos())
            cuerpo = f"""{aviso(request)}<h1>Confluence</h1>
<p>Conectado a <strong>{escape(confluence.sitio().replace("https://", ""))}</strong>.</p>
<p class="tenue">Cada dibujo que pongas allá es una pizarra que el taller reescribe cuando cambia el plano. Lo que
alguien cambie en la pizarra no vuelve al taller; si la tocaron, el taller no la pisa sin preguntarte.</p>
<h2>En Confluence</h2>
<ul class="telar">{filas or '<li class="tenue">Todavía ninguno: en un dibujo, la pestaña «Pizarra».</li>'}</ul>
<form method="post" action="/confluence/desconectar"><div class="botones">
<button type="submit">Desconectar Confluence</button></div></form>"""
        return pagina("Confluence · taller", cuerpo, vivo=False, oficio="dibujos")

    @mcp.custom_route("/confluence/llave", methods=["POST"])
    async def confluence_llave(request: Request) -> Response:
        if not mismo_origen(request):
            return JSONResponse({"error": "otro origen"}, status_code=403)
        try:
            llave = await request.json()
            await asyncio.to_thread(confluence.guardar_llave, llave if isinstance(llave, dict) else {})
        except ValueError:
            return JSONResponse({"error": "la llave tiene que venir en JSON"}, status_code=400)
        except SinConfluence as e:
            return JSONResponse({"error": str(e)}, status_code=400)
        pizarras.despertar()
        return JSONResponse({"cuenta": confluence.cuenta(), "sitio": confluence.sitio()})

    @mcp.custom_route("/confluence/desconectar", methods=["POST"])
    async def confluence_desconectar(request: Request) -> Response:
        if not mismo_origen(request):
            return Response("otro origen", status_code=403)
        confluence.desconectar()
        return volver("/confluence", "Confluence desconectado (las pizarras que hay allá quedan)")

    async def explorar(funcion, *args) -> Response:
        if not confluence.conectado():
            return JSONResponse({"error": "Confluence no está conectado: en la laptop, `taller confluence conectar`"},
                                status_code=400)
        try:
            return JSONResponse(await asyncio.to_thread(funcion, *args), headers={"Cache-Control": "no-store"})
        except SinConfluence as e:
            return JSONResponse({"error": str(e)}, status_code=400)

    @mcp.custom_route("/confluence/explorar", methods=["GET"])
    async def explorar_inicio(request: Request) -> Response:
        """Tu espacio, tus favoritos y todos los espacios: el comienzo del explorador."""
        return await explorar(confluence.para_empezar)

    @mcp.custom_route("/confluence/explorar/hijos", methods=["GET"])
    async def explorar_hijos(request: Request) -> Response:
        q = request.query_params
        if not re.fullmatch(r"\d{1,19}", q.get("id", "")) or not re.fullmatch(r"~?[A-Za-z0-9_:-]{1,255}", q.get("espacio", "")):
            return JSONResponse({"error": "falta qué abrir (id y espacio)"}, status_code=400)
        return await explorar(confluence.hijos, q["id"], q["espacio"])

    @mcp.custom_route("/confluence/explorar/buscar", methods=["GET"])
    async def explorar_buscar(request: Request) -> Response:
        return await explorar(confluence.buscar, request.query_params.get("q", ""))

    @mcp.custom_route("/confluence/de/{nombre}", methods=["GET", "POST"])
    async def dibujo_en_confluence(request: Request) -> Response:
        """El panel de la pestaña «Pizarra»: GET dice cómo está; POST {accion: poner|pisar|sacar, …} lo cambia."""
        nombre = request.path_params["nombre"]
        error = None
        if request.method == "POST":
            if not mismo_origen(request):
                return JSONResponse({"error": "otro origen"}, status_code=403)
            cuerpo = await request.json()
            try:
                accion = cuerpo.get("accion")
                if accion == "poner":
                    await asyncio.to_thread(pizarras.poner, nombre, str(cuerpo.get("donde") or ""),
                                            str(cuerpo.get("titulo") or ""), bool(cuerpo.get("privada", True)))
                elif accion == "pisar":
                    pizarras.pisar(nombre)
                elif accion == "sacar":
                    pizarras.sacar(nombre)
            except SinConfluence as e:
                error = str(e)
        try:
            plano = dibujos.leer_bytes(nombre, "plano")
        except Rechazo:
            plano = None
        sha = sha256(plano) if plano else ""
        if plano and sha not in avisos_por_sha:
            try:
                avisos_por_sha[sha] = (await asyncio.to_thread(desde_plano, plano)).avisos
            except Exception as e:  # noqa: BLE001  (un plano que no se traduce no rompe el panel)
                avisos_por_sha[sha] = [f"el plano no se pudo pasar a pizarra: {type(e).__name__}: {e}"]
        e = pizarras.estado(nombre)
        return JSONResponse({"bolsillo": taller.bolsillo is not None,
                             "conectado": confluence.conectado(), "cuenta": confluence.cuenta(),
                             "sitio": confluence.sitio(),
                             "problema": confluence.problema(), "nombre": nombre, "en_confluence": e is not None,
                             "estado": e.estado if e else None, "error": error or (e.error if e else None),
                             "url": e.url if e else None, "titulo": e.titulo if e else None,
                             "privada": e.privada if e else None, "plano": sha,
                             "avisos": avisos_por_sha.get(sha, [])})


def en_el_bolsillo(taller) -> str:
    """El renglón de la mesa de dibujo cuando este taller es el de la laptop."""
    b = taller.bolsillo
    if b is None:
        return ""
    if b.ultima:
        cuando = f"la última vuelta con casa fue {hace(b.ultima.fecha)} ({escape(b.ultima.contar())})"
    else:
        cuando = "todavía no hubo vuelta con casa"
    pendientes = b.sin_subir()
    return (f'<p class="aviso">Estás en el <a href="/bolsillo">bolsillo</a> (la laptop): {cuando}. '
            + (f"Esperan subir: {escape(', '.join(pendientes))}." if pendientes else "No hay nada esperando subir.")
            + "</p>")


def montar_bolsillo(taller) -> None:
    """/bolsillo: cómo está la vuelta con el taller de casa, y hacerla ahora."""
    from .bolsillo import SinCasa
    mcp = taller.mcp

    @mcp.custom_route("/bolsillo", methods=["GET"])
    async def pagina_bolsillo(request: Request) -> Response:
        b = taller.bolsillo
        if b is None:
            return pagina("bolsillo · taller", """<h1>El bolsillo</h1>
<p>Este taller no tiene otro con el que sincronizar. Un bolsillo es un taller en la laptop
(<code>taller bolsillo</code>) que sabe dónde está el de casa (<code>~/.config/taller/url</code>): se dibuja en él
donde no se llega a casa y, cuando se vuelve a llegar, los dibujos se sincronizan.</p>""", vivo=False, oficio="dibujos")
        u = b.ultima
        vuelta = "Todavía no hubo vuelta con casa." if u is None else (
            f"La última vuelta con casa fue {hace(u.fecha)}: {escape(u.contar())}."
            + "".join(f"<br><span class=\"tenue\">{que}: {escape(', '.join(x))}</span>"
                      for que, x in (("subieron", u.subidos), ("se juntaron con lo de casa", u.juntados),
                                     ("bajaron", u.bajados), ("esperan a la próxima", u.esperan)) if x))
        pendientes = b.sin_subir()
        cuerpo = f"""{aviso(request)}<h1>El bolsillo</h1>
<p>Este es el taller de la laptop. Casa: <code>{escape(b.casa)}</code>.</p>
<p>{vuelta}</p>
{f'<p class="aviso">{escape(b.no_llega)} · probé {hace(b.ultimo_intento)}</p>' if b.no_llega and b.ultimo_intento else ''}
<p>{"Esperan subir: <strong>" + escape(", ".join(pendientes)) + "</strong>." if pendientes else "No hay nada esperando subir."}</p>
<p class="tenue">Cada {b.CADA_S // 60} minutos prueba si llega a casa. Cuando llega, sube lo que cambiaste acá (si allá también
cambió, se juntan las dos manos) y baja lo de casa. Las tramas no viajan (se tejen con el telar de casa) y la pizarra de
Confluence la pone al día el taller de casa.</p>
<form method="post" action="/bolsillo/ya"><div class="botones"><button class="fuerte" type="submit">Sincronizar ahora</button></div></form>"""
        return pagina("bolsillo · taller", cuerpo, vivo=False, oficio="dibujos")

    @mcp.custom_route("/bolsillo/ya", methods=["POST"])
    async def bolsillo_ya(request: Request) -> Response:
        if not mismo_origen(request):
            return Response("otro origen", status_code=403)
        b = taller.bolsillo
        if b is None:
            return volver("/bolsillo", "este taller no tiene otro con el que sincronizar")
        try:
            if not await asyncio.to_thread(b.llega):
                b.no_llega = "no llego a casa: sigo probando"
                return volver("/bolsillo", "no llego a casa: lo intento solo cada pocos minutos")
            v = await asyncio.to_thread(b.sincronizar)
        except SinCasa as e:
            b.no_llega = str(e)
            return volver("/bolsillo", str(e))
        return volver("/bolsillo", f"vuelta con casa: {v.contar()}")
