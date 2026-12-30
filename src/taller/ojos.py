"""Los ojos: lo que un agente no ve en la imagen, dicho en palabras.

La revisión sale de la geometría del modelo (no de los píxeles): piezas que
se pisan, texto que no entra en su pieza, piezas que se salen de su grupo,
flechas que pasan por encima de otra pieza y flechas que se cruzan. Las
flechas son derechas, de borde a borde, en las dos caras (si alguien las
dobla a mano, la revisión las sigue mirando derechas).
"""
from __future__ import annotations

from itertools import combinations

from .dibujo import Modelo, Rect, borde, corta_rect, se_cortan, texto_que_no_entra


def revisar(modelo: Modelo, cara: str) -> list[str]:
    avisos: list[str] = []
    piezas = [p for p in modelo.piezas.values() if p.lugar]
    familia = {p.id: set(modelo.ancestros(p.id)) for p in piezas}

    for a, b in combinations(piezas, 2):
        if a.id in familia[b.id] or b.id in familia[a.id]:
            continue
        if a.lugar.corta(b.lugar, -2):
            avisos.append(f"«{a.id}» y «{b.id}» se pisan")
    for p in piezas:
        if p.en and p.en in modelo.piezas and modelo.piezas[p.en].lugar:
            g = modelo.piezas[p.en].lugar
            if not g.contiene_rect(Rect(p.lugar.x + 1, p.lugar.y + 1, p.lugar.w - 2, p.lugar.h - 2)):
                avisos.append(f"«{p.id}» se sale de su grupo «{p.en}»")
        if p.tipo != "grupo" and p.texto and p.forma != "texto" and not p.afuera \
                and not (p.forma == "persona" and cara == "plano"):
            falta = texto_que_no_entra(p, cara)
            if falta:
                avisos.append(f"el texto de «{p.id}» no entra ({falta})")
    for r in modelo.sueltos:
        for p in piezas:
            if p.tipo != "grupo" and p.lugar.corta(r, -2):
                avisos.append(f"«{p.id}» pisa algo dibujado a mano")
                break

    tramos = []
    for f in modelo.flechas.values():
        a, b = modelo.piezas.get(f.desde), modelo.piezas.get(f.hasta)
        if not (a and b and a.lugar and b.lugar):
            continue
        p1, p2 = borde(a, b.lugar.cx, b.lugar.cy), borde(b, a.lugar.cx, a.lugar.cy)
        tramos.append((f, p1, p2))
        lejos = {f.desde, f.hasta, *familia.get(f.desde, ()), *familia.get(f.hasta, ())}
        for c in piezas:
            if c.id in lejos or c.tipo == "grupo":
                continue
            if corta_rect(p1, p2, c.lugar):
                avisos.append(f"la flecha {f.desde} → {f.hasta} pasa por encima de «{c.id}»")
    for (f, a1, a2), (g, b1, b2) in combinations(tramos, 2):
        if {f.desde, f.hasta} & {g.desde, g.hasta}:
            continue
        if se_cortan(a1, a2, b1, b2):
            avisos.append(f"las flechas {f.desde} → {f.hasta} y {g.desde} → {g.hasta} se cruzan")
    return avisos


def describir(avisos: list[str], cara: str) -> str:
    if not avisos:
        return "revisión: todo en orden (nada se pisa, el texto entra, ninguna flecha pasa por encima de otra pieza)"
    return "revisión:\n" + "\n".join(f"- {a}" for a in avisos)
