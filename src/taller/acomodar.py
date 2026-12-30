"""El acomodador: le da lugar a lo nuevo sin tocar lo que ya tiene.

Dos maneras:

- entero (un dibujo nuevo, o `acomodar: todo`): por capas siguiendo las
  flechas, de adentro hacia afuera; cada grupo se arma primero con lo suyo y
  después se ubica como un bloque;
- de a poco (lo de siempre): cada pieza nueva, o que cambió de grupo, busca
  el primer lugar libre cerca de la pieza con la que se une (después de ella,
  en la dirección del dibujo), adentro de su grupo; el grupo crece si hace
  falta y empuja a sus vecinos. Lo que ya estaba, y lo dibujado a mano sin
  nombre, no se mueve: se esquiva.
"""
from __future__ import annotations

from .dibujo import Modelo, Pieza, Rect, borde, corta_rect, tamano
from .trazo import Cambios

ESPACIO = {"croquis": (60, 110), "plano": (50, 100)}     # entre vecinos de una capa, entre capas
RELLENO = 30                                              # adentro de un grupo, a cada lado
ROTULO = {"croquis": 40, "plano": 34}                     # lo alto del nombre del grupo, arriba
MARGEN = 30                                               # lo mínimo entre dos cosas
ORIGEN = (40.0, 40.0)


def acomodar(modelo: Modelo, cambios: Cambios, cara: str) -> set[str]:
    """Pone en su lugar lo que no tiene; devuelve las piezas que cambiaron de lugar o de tamaño."""
    antes = {i: (p.lugar.x, p.lugar.y, p.lugar.w, p.lugar.h) for i, p in modelo.piezas.items() if p.lugar}
    ubicadas = [p for p in modelo.piezas.values() if p.lugar]
    if cambios.acomodar_todo or not ubicadas:
        for p in modelo.piezas.values():
            p.lugar, p.letra, p.afuera = None, None, False      # todo de nuevo, con la letra de esta cara
        _entero(modelo, cara)
    else:
        _de_a_poco(modelo, cambios, cara)
    despues = {i: (p.lugar.x, p.lugar.y, p.lugar.w, p.lugar.h) for i, p in modelo.piezas.items() if p.lugar}
    return {i for i, r in despues.items() if antes.get(i) != r}


# ---------------------------------------------------------------- entero

VARIANTES = ((True, False), (False, False), (True, True), (False, True))


def _entero(modelo: Modelo, cara: str) -> None:
    """Arma el dibujo de unas pocas maneras y se queda con la que menos le
    marca la revisión (y, a igual revisión, la más chica)."""
    from .ojos import revisar
    ox, oy = ORIGEN
    mejor = None
    for externa, invertir in VARIANTES:
        w, h, pos = _armar(modelo, None, cara, externa, invertir)
        for i, r in pos.items():      # en números enteros: así se lee igual de las dos caras
            modelo.piezas[i].lugar = Rect(round(r.x + ox), round(r.y + oy), round(r.w), round(r.h))
        puntaje = (len(revisar(modelo, cara)), w * h)
        if mejor is None or puntaje < mejor[0]:
            mejor = (puntaje, {i: p.lugar for i, p in modelo.piezas.items()})
        if puntaje[0] == 0 and externa:
            break
    for i, r in mejor[1].items():
        modelo.piezas[i].lugar = r
    if mejor[0][0]:
        _dar_vuelta(modelo, cara)


def _dar_vuelta(modelo: Modelo, cara: str) -> None:
    """Si la revisión marca algo, prueba dar vuelta lo de adentro de cada grupo
    (arriba-abajo, izquierda-derecha) y se queda con cada vuelta que la mejora."""
    from .ojos import revisar
    grupos = [None] + [p.id for p in modelo.piezas.values() if p.tipo == "grupo"]
    avisos = len(revisar(modelo, cara))
    for _ in range(2):
        for g in grupos:
            for eje in ("y", "x"):
                if not avisos:
                    return
                antes = {i: p.lugar for i, p in modelo.piezas.items()}
                _espejar(modelo, g, eje, cara)
                nuevos = len(revisar(modelo, cara))
                if nuevos < avisos:
                    avisos = nuevos
                else:
                    for i, r in antes.items():
                        modelo.piezas[i].lugar = r


def _espejar(modelo: Modelo, grupo: str | None, eje: str, cara: str) -> None:
    """Da vuelta a los hijos de un grupo como bloques (lo suyo adentro viaja con ellos, sin darse vuelta)."""
    hijos = [p for p in modelo.hijos(grupo) if p.lugar]
    if len(hijos) < 2:
        return
    caja = hijos[0].lugar
    for p in hijos[1:]:
        caja = caja.union(p.lugar)
    for p in hijos:
        r = p.lugar
        if eje == "y":
            dx, dy = 0.0, (caja.y + caja.y2 - r.y2) - r.y
        else:
            dx, dy = (caja.x + caja.x2 - r.x2) - r.x, 0.0
        for j in [p.id, *modelo.descendientes(p.id)]:
            q = modelo.piezas[j].lugar
            if q:
                modelo.piezas[j].lugar = Rect(round(q.x + dx), round(q.y + dy), q.w, q.h)


def _armar(modelo: Modelo, grupo: str | None, cara: str, externa: bool = True,
           invertir: bool = False) -> tuple[float, float, dict[str, Rect]]:
    """Arma lo que hay adentro de `grupo` (o del dibujo, con None). Devuelve el
    tamaño del bloque y el lugar de cada descendiente, relativo al bloque.

    Con `externa`, lo que recibe flechas de afuera del grupo va primero (es la
    puerta de entrada): una flecha de adentro que lo contradiga se da vuelta
    para ordenar, aunque se siga dibujando hacia donde va."""
    hijos = modelo.hijos(grupo)
    if invertir:
        hijos = list(reversed(hijos))
    sub: dict[str, dict[str, Rect]] = {}
    medidas: dict[str, tuple[float, float]] = {}
    for p in hijos:
        if p.tipo == "grupo":
            w, h, pos = _armar(modelo, p.id, cara, externa, invertir)
            medidas[p.id], sub[p.id] = (w, h), pos
        else:
            medidas[p.id] = tamano(p, cara)
    ids = [p.id for p in hijos]
    entra_de_afuera = {i: 0 for i in ids}
    for f in modelo.flechas.values():
        b = _representante(modelo, f.hasta, grupo)
        if b in entra_de_afuera and _representante(modelo, f.desde, grupo) is None:
            entra_de_afuera[b] += 1
    aristas = []
    for f in modelo.flechas.values():
        a, b = _representante(modelo, f.desde, grupo), _representante(modelo, f.hasta, grupo)
        if a and b and a != b and a in medidas and b in medidas:
            if externa and grupo is not None and entra_de_afuera[b] and not entra_de_afuera[a]:
                a, b = b, a
            aristas.append((a, b))
    for p in hijos:                       # una nota «junto a» algo va en la capa siguiente
        if p.tipo == "nota" and p.junto:
            a = _representante(modelo, p.junto, grupo)
            if a and a != p.id and a in medidas:
                aristas.append((a, p.id))
    lugares = _capas(ids, medidas, aristas, modelo.direccion, ESPACIO[cara])
    arriba = ROTULO[cara] if grupo else 0
    lado = RELLENO if grupo else 0
    pos: dict[str, Rect] = {}
    for i, (x, y) in lugares.items():
        w, h = medidas[i]
        r = Rect(x + lado, y + arriba + (RELLENO / 2 if grupo else 0), w, h)
        pos[i] = r
        for j, rr in sub.get(i, {}).items():
            pos[j] = Rect(rr.x + r.x, rr.y + r.y, rr.w, rr.h)
    if not pos:
        return (200.0 if grupo else 0.0), (120.0 if grupo else 0.0), pos
    x2 = max(r.x2 for r in pos.values())
    y2 = max(r.y2 for r in pos.values())
    # si una nota quedó por arriba del bloque, todo baja
    y1 = min(r.y for r in pos.values())
    if y1 < arriba:
        corrida = arriba - y1 + (RELLENO / 2 if grupo else 0)
        pos = {i: Rect(r.x, r.y + corrida, r.w, r.h) for i, r in pos.items()}
        y2 += corrida
    return x2 + lado, y2 + (RELLENO if grupo else 0), pos


def _representante(modelo: Modelo, id: str, grupo: str | None) -> str | None:
    """La pieza que representa a `id` adentro de `grupo`: él mismo, o el grupo
    hijo de `grupo` que lo contiene. None si `id` no está adentro de `grupo`."""
    cadena = [id, *modelo.ancestros(id)]
    for i, actual in enumerate(cadena):
        padre = cadena[i + 1] if i + 1 < len(cadena) else None
        if padre == grupo:
            return actual
    return None


def _capas(ids: list[str], medidas: dict[str, tuple[float, float]], aristas: list[tuple[str, str]],
           direccion: str, espacio: tuple[float, float]) -> dict[str, tuple[float, float]]:
    """Capas por el camino más largo, orden por baricentro, y coordenadas."""
    if not ids:
        return {}
    vecino, capa_gap = espacio
    # pocas y sin flechas entre ellas: una sola capa, apiladas de través (cada
    # una ve hacia afuera sin otra en el medio); muchas: una grilla
    if not aristas and len(ids) > 4:
        columnas = max(1, round(len(ids) ** 0.5 + 0.49))
        filas = [ids[i:i + columnas] for i in range(0, len(ids), columnas)]
        fuera, y = {}, 0.0
        for fila in filas:
            x = 0.0
            for i in fila:
                fuera[i] = (x, y)
                x += medidas[i][0] + vecino
            y += max(medidas[i][1] for i in fila) + vecino
        return fuera
    # sacar los ciclos: una flecha que vuelve hacia atrás en el recorrido se da vuelta
    salida = {i: [] for i in ids}
    for a, b in aristas:
        salida[a].append(b)
    estado, dag = {}, set()

    def recorrer(n: str) -> None:
        estado[n] = 1
        for m in salida[n]:
            if estado.get(m) == 1:
                dag.add((m, n))
            else:
                dag.add((n, m))
                if m not in estado:
                    recorrer(m)
        estado[n] = 2
    for i in ids:
        if i not in estado:
            recorrer(i)
    entra = {i: [a for a, b in dag if b == i] for i in ids}
    capa: dict[str, int] = {}

    def nivel(n: str, pila=()) -> int:
        if n in capa:
            return capa[n]
        capa[n] = 0 if not entra[n] else 1 + max(nivel(m, pila + (n,)) for m in entra[n] if m not in pila)
        return capa[n]
    for i in ids:
        nivel(i)
    sueltas = [i for i in ids if not entra[i] and not any(a == i for a, _ in dag)]
    capas: list[list[str]] = [[] for _ in range(max(capa.values()) + 1)]
    for i in ids:
        if i not in sueltas:
            capas[capa[i]].append(i)
    capas = [c for c in capas if c] or [[]]
    for i in sueltas:                     # lo que no se une con nada, en la capa más corta (sin cruzar flechas)
        min(capas, key=len).append(i)
    # baricentro, unas vueltas para un lado y para el otro
    posicion = {i: k for c in capas for k, i in enumerate(c)}
    vecinos = {i: [b for a, b in dag if a == i] + [a for a, b in dag if b == i] for i in ids}
    for _ in range(4):
        for c in capas:
            c.sort(key=lambda i: (sum(posicion[v] for v in vecinos[i]) / len(vecinos[i])) if vecinos[i] else posicion[i])
            for k, i in enumerate(c):
                posicion[i] = k
    # coordenadas: a lo largo (entre capas) y a lo ancho (dentro de una capa)
    largo = (lambda i: medidas[i][0]) if direccion == "derecha" else (lambda i: medidas[i][1])
    ancho = (lambda i: medidas[i][1]) if direccion == "derecha" else (lambda i: medidas[i][0])
    tamanos = [sum(ancho(i) for i in c) + vecino * (len(c) - 1) for c in capas]
    total = max(tamanos)
    fuera, a_lo_largo = {}, 0.0
    for c, t in zip(capas, tamanos):
        grosor = max(largo(i) for i in c)
        a_lo_ancho = (total - t) / 2
        for i in c:
            centrado = a_lo_largo + (grosor - largo(i)) / 2
            fuera[i] = (centrado, a_lo_ancho) if direccion == "derecha" else (a_lo_ancho, centrado)
            a_lo_ancho += ancho(i) + vecino
        a_lo_largo += grosor + capa_gap
    return fuera


# ---------------------------------------------------------------- de a poco

def _de_a_poco(modelo: Modelo, cambios: Cambios, cara: str) -> None:
    # lo que creció en su lugar: más grande, mismo rincón
    for i in dict.fromkeys(cambios.agrandadas):
        p = modelo.piezas.get(i)
        if p and p.lugar and p.tipo != "grupo":
            w, h = tamano(p, cara)
            p.lugar = Rect(p.lugar.x, p.lugar.y, max(p.lugar.w, w), max(p.lugar.h, h))
            _hacer_lugar(modelo, p, cara)
    # lo que cambió de grupo se vuelve a ubicar, con todo lo suyo adentro
    pendientes = [i for i in dict.fromkeys(cambios.nuevas + cambios.movidas) if i in modelo.piezas]
    moviendo = set(pendientes)
    raices = [i for i in pendientes if not (set(modelo.ancestros(i)) & moviendo)]
    for i in raices:
        p = modelo.piezas[i]
        if p.tipo == "grupo" and (p.lugar is None or i in cambios.nuevas):
            # un grupo nuevo se arma con lo suyo y se ubica como un bloque
            w, h, pos = _armar(modelo, i, cara)
            lugar = _buscar_lugar(modelo, i, w, h, cara)
            p.lugar = Rect(lugar[0], lugar[1], round(w), round(h))
            for j, r in pos.items():
                modelo.piezas[j].lugar = Rect(round(r.x + lugar[0]), round(r.y + lugar[1]), round(r.w), round(r.h))
        elif p.lugar is not None and i in cambios.movidas:
            viejo = p.lugar
            lugar = _buscar_lugar(modelo, i, viejo.w, viejo.h, cara)
            dx, dy = lugar[0] - viejo.x, lugar[1] - viejo.y
            p.lugar = Rect(lugar[0], lugar[1], viejo.w, viejo.h)
            for j in modelo.descendientes(i):
                r = modelo.piezas[j].lugar
                if r:
                    modelo.piezas[j].lugar = Rect(r.x + dx, r.y + dy, r.w, r.h)
        else:
            w, h = tamano(p, cara)
            lugar = _buscar_lugar(modelo, i, w, h, cara)
            p.lugar = Rect(lugar[0], lugar[1], round(w), round(h))
        _hacer_lugar(modelo, p, cara)
    # lo nuevo adentro de un grupo que se movió entero: de a uno, en su grupo
    for i in pendientes:
        p = modelo.piezas[i]
        if p.lugar is None:
            w, h = tamano(p, cara) if p.tipo != "grupo" else _armar(modelo, i, cara)[:2]
            lugar = _buscar_lugar(modelo, i, w, h, cara)
            p.lugar = Rect(lugar[0], lugar[1], round(w), round(h))
            _hacer_lugar(modelo, p, cara)
    # un repaso: al crecer los grupos algo nuevo pudo quedar debajo de una flecha; se busca otro lugar
    for _ in range(2):
        for i in pendientes:
            p = modelo.piezas[i]
            if p.tipo == "grupo" or not p.lugar or not _choca(modelo, p):
                continue
            viejo, p.lugar = p.lugar, None
            x, y = _buscar_lugar(modelo, i, viejo.w, viejo.h, cara)
            p.lugar = Rect(x, y, viejo.w, viejo.h)
            if _choca(modelo, p):
                p.lugar = viejo
            else:
                _hacer_lugar(modelo, p, cara)


def _choca(modelo: Modelo, p: Pieza) -> bool:
    """Si la pieza queda debajo de una flecha ajena, o una flecha suya pasa por encima de otra pieza."""
    afuera = {p.id, *modelo.ancestros(p.id), *modelo.descendientes(p.id)}
    for f in modelo.flechas.values():
        a, b = modelo.piezas.get(f.desde), modelo.piezas.get(f.hasta)
        if not (a and b and a.lugar and b.lugar):
            continue
        t1, t2 = borde(a, b.lugar.cx, b.lugar.cy), borde(b, a.lugar.cx, a.lugar.cy)
        if p.id not in (f.desde, f.hasta):
            if f.desde not in afuera and f.hasta not in afuera and corta_rect(t1, t2, p.lugar):
                return True
        else:
            lejos = {f.desde, f.hasta, *modelo.ancestros(f.desde), *modelo.ancestros(f.hasta)}
            if any(corta_rect(t1, t2, o.lugar) for o in modelo.piezas.values()
                   if o.lugar and o.tipo != "grupo" and o.id not in lejos):
                return True
    return False


def _ocupado(modelo: Modelo, pieza: str) -> list[Rect]:
    """Lo que la pieza no puede pisar: todo lo ubicado menos sus grupos de
    afuera (que la contienen) y lo suyo de adentro; y lo dibujado a mano."""
    libres = {pieza, *modelo.ancestros(pieza), *modelo.descendientes(pieza)}
    return [p.lugar for p in modelo.piezas.values() if p.lugar and p.id not in libres] + list(modelo.sueltos)


def _contenido(modelo: Modelo, grupo: Pieza, cara: str) -> Rect:
    r = grupo.lugar
    arriba = ROTULO[cara] + RELLENO / 2
    return Rect(r.x + RELLENO, r.y + arriba, max(10.0, r.w - 2 * RELLENO), max(10.0, r.h - arriba - RELLENO))


def _ancla(modelo: Modelo, pieza: Pieza) -> tuple[Rect, bool] | None:
    """La pieza ya ubicada con la que se une; True si la flecha sale de ella."""
    if pieza.junto and pieza.junto in modelo.piezas and modelo.piezas[pieza.junto].lugar:
        return modelo.piezas[pieza.junto].lugar, True
    for f in modelo.flechas.values():
        otro, sale = (f.desde, True) if f.hasta == pieza.id else (f.hasta, False) if f.desde == pieza.id else (None, False)
        if otro and otro in modelo.piezas and modelo.piezas[otro].lugar and otro not in modelo.descendientes(pieza.id):
            return modelo.piezas[otro].lugar, sale
    return None


def _buscar_lugar(modelo: Modelo, id: str, w: float, h: float, cara: str) -> tuple[float, float]:
    """El mejor lugar libre para la pieza: cerca de su ancla (después de ella, en
    la dirección del dibujo), adentro de su grupo, sin pisar nada ni quedar
    debajo de una flecha; y que la flecha a su ancla no pase por encima de otra pieza."""
    pieza = modelo.piezas[id]
    vecino, capa_gap = ESPACIO[cara]
    ocupado = _ocupado(modelo, id)
    grupo = modelo.piezas.get(pieza.en) if pieza.en else None
    caja = _contenido(modelo, grupo, cara) if grupo and grupo.lugar else None
    ancla = _ancla(modelo, pieza)
    derecha = modelo.direccion == "derecha"
    candidatos: list[tuple[float, float]] = []
    if ancla:
        a, sale = ancla
        if pieza.tipo == "nota" and pieza.junto:
            candidatos.append((a.x2 + 16, a.y - h * 0.6))
        adelante = (a.x2 + capa_gap, a.cy - h / 2) if derecha else (a.cx - w / 2, a.y2 + capa_gap)
        atras = (a.x - capa_gap - w, a.cy - h / 2) if derecha else (a.cx - w / 2, a.y - capa_gap - h)
        candidatos += [adelante, atras] if sale else [atras, adelante]
        candidatos.append((a.x, a.y2 + vecino) if derecha else (a.x2 + vecino, a.y))
    if caja:
        hermanos = [p.lugar for p in modelo.hijos(grupo.id) if p.lugar and p.id != id]
        if hermanos:
            fondo = max(hermanos, key=lambda r: r.y2 if derecha else r.x2)
            candidatos.append((caja.x, fondo.y2 + vecino) if derecha else (fondo.x2 + vecino, caja.y))
        candidatos.append((caja.x, caja.y))
    todo = None
    for r in [p.lugar for p in modelo.piezas.values() if p.lugar and p.id != id] + list(modelo.sueltos):
        todo = r if todo is None else todo.union(r)
    if not candidatos:
        candidatos.append(((todo.x2 + capa_gap, todo.y) if derecha else (todo.x, todo.y2 + capa_gap))
                          if todo else ORIGEN)
    ideal = candidatos[0]

    # las flechas que ya están (y no tocan a esta pieza) no se pisan
    familia = {id, *modelo.descendientes(id)}
    tramos = []
    for f in modelo.flechas.values():
        a, b = modelo.piezas.get(f.desde), modelo.piezas.get(f.hasta)
        if a and b and a.lugar and b.lugar and not ({f.desde, f.hasta} & familia):
            tramos.append((borde(a, b.lugar.cx, b.lugar.cy), borde(b, a.lugar.cx, a.lugar.cy)))
    afuera = {id, *modelo.ancestros(id), *modelo.descendientes(id)}
    otras = [p.lugar for p in modelo.piezas.values() if p.lugar and p.tipo != "grupo" and p.id not in afuera]
    if ancla:
        otras = [o for o in otras if o is not ancla[0] and not o.contiene_rect(ancla[0])]

    def costo(x: float, y: float) -> float | None:
        r = Rect(x, y, w, h)
        if any(r.corta(o, MARGEN) for o in ocupado):
            return None
        if any(corta_rect(t1, t2, r, -MARGEN / 3) for t1, t2 in tramos):
            return None
        c = ((x - ideal[0]) ** 2 + (y - ideal[1]) ** 2) ** 0.5
        if ancla:
            a = ancla[0]
            c += 1500 * sum(corta_rect((a.cx, a.cy), (r.cx, r.cy), o) for o in otras)
        if caja and not caja.contiene_rect(r):
            c += 600 + 3 * (max(0, r.x2 - caja.x2) + max(0, r.y2 - caja.y2) + max(0, caja.x - r.x) + max(0, caja.y - r.y))
        return c

    # dónde buscar: su grupo (y un poco más, por si tiene que crecer), o alrededor de todo
    if caja:
        zona = Rect(caja.x, caja.y, caja.w + w + capa_gap, caja.h + h + capa_gap)
    elif todo:
        zona = Rect(todo.x - w - capa_gap, todo.y - h - capa_gap, todo.w + 2 * (w + capa_gap), todo.h + 2 * (h + capa_gap))
    else:
        zona = Rect(ideal[0], ideal[1], w, h)
    paso = max(20.0, min(60.0, (zona.w * zona.h / 6000) ** 0.5))
    puntos = list(candidatos)
    x = zona.x
    while x <= zona.x2:
        y = zona.y
        while y <= zona.y2:
            puntos.append((x, y))
            y += paso
        x += paso
    mejor = None
    for x, y in puntos:
        c = costo(x, y)
        if c is not None and (mejor is None or c < mejor[0]):
            mejor = (c, x, y)
    if mejor:
        return round(mejor[1]), round(mejor[2])
    # nada libre cerca: después de todo
    if todo:
        return (round(todo.x2 + capa_gap), round(todo.y)) if derecha else (round(todo.x), round(todo.y2 + capa_gap))
    return round(ideal[0]), round(ideal[1])


def _hacer_lugar(modelo: Modelo, pieza: Pieza, cara: str) -> None:
    """Después de ubicar o agrandar una pieza: sus grupos crecen para
    contenerla y, si al crecer pisan a un vecino, lo corren (con lo suyo)."""
    actual = pieza
    for _ in range(50):
        _correr_vecinos(modelo, actual, cara)
        if not actual.en or actual.en not in modelo.piezas:
            return
        grupo = modelo.piezas[actual.en]
        if grupo.lugar is None:
            return
        hijos = [p.lugar for p in modelo.hijos(grupo.id) if p.lugar]
        necesario = grupo.lugar
        for r in hijos:
            necesario = necesario.union(Rect(r.x - RELLENO, r.y - ROTULO[cara] - RELLENO / 2, r.w + 2 * RELLENO,
                                             r.h + ROTULO[cara] + RELLENO * 1.5))
        if (necesario.x, necesario.y, necesario.w, necesario.h) == (grupo.lugar.x, grupo.lugar.y, grupo.lugar.w, grupo.lugar.h):
            _correr_vecinos(modelo, grupo, cara)
            return
        grupo.lugar = Rect(round(necesario.x), round(necesario.y), round(necesario.w), round(necesario.h))
        actual = grupo


def _correr_vecinos(modelo: Modelo, pieza: Pieza, cara: str) -> None:
    """Corre (en la dirección del dibujo) a los hermanos que la pieza pisa."""
    if not pieza.lugar:
        return
    vecino, _ = ESPACIO[cara]
    derecha = modelo.direccion == "derecha"
    for _ in range(20):
        pisados = [p for p in modelo.hijos(pieza.en) if p.id != pieza.id and p.lugar
                   and p.lugar.corta(pieza.lugar, MARGEN / 2)]
        if not pisados:
            return
        for p in pisados:
            if derecha:
                dx, dy = pieza.lugar.x2 + vecino - p.lugar.x, 0.0
            else:
                dx, dy = 0.0, pieza.lugar.y2 + vecino - p.lugar.y
            for j in [p.id, *modelo.descendientes(p.id)]:
                r = modelo.piezas[j].lugar
                if r:
                    modelo.piezas[j].lugar = Rect(r.x + dx, r.y + dy, r.w, r.h)
            _correr_vecinos(modelo, p, cara)
