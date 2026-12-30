// La charla del dibujo: el panel para hablarle a Baldr desde cualquier cara.
//
// Lo escrito va a POST /charla/de/<nombre> y espera a la aguja (en la laptop),
// que se lo pasa a Kiro por Baldr. Lo que vuelve (la respuesta, lo dibujado,
// una pregunta, acciones de afuera para aprobar) llega por /eventos y se pinta
// acá. El panel se oculta y se muestra (se acuerda, y de qué ancho), y lo que
// estás escribiendo sobrevive a cambiar de cara.
const raiz = document.getElementById("charla");
const nombre = raiz.dataset.nombre;
const cara = raiz.dataset.cara;
const general = !nombre;                 // la charla de la mesa de dibujo, que no es de ningún dibujo
const ruta = general ? "/charla/general" : `/charla/de/${encodeURIComponent(nombre)}`;
const clave = nombre || "~general";      // para lo que se recuerda por charla
const elegidasEl = document.getElementById("charla-elegidas");
const gastoEl = document.getElementById("charla-gasto");
const lista = document.getElementById("charla-mensajes");
const form = document.getElementById("charla-form");
const campo = document.getElementById("charla-texto");
const contesta = document.getElementById("charla-contesta");
const laptopEl = document.getElementById("charla-laptop");
const boton = document.getElementById("charla-boton");
const borde = raiz.querySelector(".charla-borde");
const enc = encodeURIComponent;
const AGENTES = { "kiro-cli": "Kiro", claude: "Claude", codex: "Codex" };
const CARAS = { croquis: "el croquis", plano: "el plano", pizarra: "la pizarra" };

// ---------------------------------------------------------------- lo que se recuerda
const CLAVE = "taller.charla";
const recuerdo = (() => { try { return JSON.parse(localStorage.getItem(CLAVE)) || {}; } catch { return {}; } })();
recuerdo.vistos ??= {};
recuerdo.borradores ??= {};
const guardarRecuerdo = () => { try { localStorage.setItem(CLAVE, JSON.stringify(recuerdo)); } catch { /* lleno */ } };
const enCelular = () => matchMedia("(max-width: 700px)").matches;
const claveAbierta = () => (general ? "abiertaGeneral" : "abierta") + (enCelular() ? "Celular" : "");

let datos = { mensajes: [], laptop: { atenta: false, puede: [] }, agente: "kiro-cli", afuera: {} };
let respondiendo = null;      // la pregunta que se contesta escribiendo
let corrigiendo = null;       // las acciones propuestas que se piden corregir
let elegidas = [];            // las piezas elegidas en el editor (van con el mensaje)
let ignorarElegidas = "";     // la elección que la persona sacó con la ×
const desmarcadas = new Set();   // "propuesta:i" que la persona destildó (sobreviven a repintar)

// ---------------------------------------------------------------- abrir, cerrar, ancho
// en la mesa de dibujo el panel flota: la página se corre para que no quede nada abajo
function empujar() {
  if (!general) return;
  document.body.style.paddingRight = !raiz.hidden && !enCelular() ? `${raiz.getBoundingClientRect().width}px` : "";
}
addEventListener("resize", empujar);

function abrir(si, guardar = true) {
  raiz.hidden = !si;
  boton.setAttribute("aria-expanded", String(si));
  document.body.classList.toggle("con-charla", si);
  if (guardar) { recuerdo[claveAbierta()] = si; guardarRecuerdo(); }
  if (si) { marcarVisto(); requestAnimationFrame(() => { abajo(true); if (!enCelular()) campo.focus(); }); }
  dispatchEvent(new Event("resize"));   // los editores se acomodan al ancho nuevo (y la mesa se corre)
  contar();
}
const ancho = (px) => {
  const max = Math.min(720, innerWidth * 0.6);
  const a = Math.max(280, Math.min(max, px));
  raiz.style.setProperty("--ancho-charla", `${a}px`);
  return a;
};
if (recuerdo.ancho) ancho(recuerdo.ancho);
boton.addEventListener("click", () => abrir(raiz.hidden));
raiz.querySelector(".charla-cerrar").addEventListener("click", () => abrir(false));
borde.addEventListener("pointerdown", (e) => {
  e.preventDefault();
  borde.setPointerCapture(e.pointerId);
  document.body.classList.add("arrastrando");          // el iframe del plano no se queda con el mouse
  const mover = (ev) => { recuerdo.ancho = ancho(innerWidth - ev.clientX); dispatchEvent(new Event("resize")); };
  const soltar = () => {
    document.body.classList.remove("arrastrando");
    borde.removeEventListener("pointermove", mover);
    guardarRecuerdo();
  };
  borde.addEventListener("pointermove", mover);
  borde.addEventListener("pointerup", soltar, { once: true });
  borde.addEventListener("pointercancel", soltar, { once: true });
});

// ---------------------------------------------------------------- pintar
const esc = (t) => String(t ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

// markdown chico: párrafos, listas, **negrita**, `código`, [links](https://…)
function md(texto) {
  const linea = (l) => esc(l)
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
  const bloques = String(texto ?? "").trim().split(/\n{2,}/);
  return bloques.map((b) => {
    const renglones = b.split("\n");
    if (renglones.every((r) => /^\s*([-*]|\d+\.)\s+/.test(r))) {
      const tag = /^\s*\d+\./.test(renglones[0]) ? "ol" : "ul";
      return `<${tag}>${renglones.map((r) => `<li>${linea(r.replace(/^\s*([-*]|\d+\.)\s+/, ""))}</li>`).join("")}</${tag}>`;
    }
    if (/^#{1,4}\s/.test(b)) return `<p><strong>${linea(b.replace(/^#{1,4}\s+/, ""))}</strong></p>`;
    return `<p>${renglones.map(linea).join("<br>")}</p>`;
  }).join("");
}

const agente = () => AGENTES[datos.agente] || datos.agente;
const laptopLista = () => datos.laptop.atenta && datos.laptop.puede.includes(datos.agente);

function estadoDelTurno(m) {
  if (m.estado === "espera") {
    return laptopLista()
      ? `<span class="charla-estado">en la fila</span>`
      : `<span class="charla-estado">esperando a la laptop: sale cuando ${esc(agente())} esté</span>`;
  }
  if (m.estado === "pensando") {
    return `<span class="charla-estado pensando"><span class="puntos" aria-hidden="true"><i></i><i></i><i></i></span>
      ${esc(m.paso || `${agente()} está pensando`)}</span>
      <button type="button" class="charla-chico" data-parar="${m.id}">Parar</button>`;
  }
  if (m.estado === "parado") return `<span class="charla-estado">lo paraste</span>`;
  if (m.estado === "falló") {
    return `<span class="charla-estado mal">no se pudo: ${esc(m.error || "algo falló")}</span>
      <button type="button" class="charla-chico" data-otra-vez="${m.id}">Mandar de nuevo</button>`;
  }
  return "";
}

function dibujado(d) {
  if (d.dibujo && d.dibujo.nombre) {          // la charla general: en el dibujo que eligió
    return `<p class="charla-dibujo">Lo dibujé en ${esc(CARAS[d.dibujo.cara] || d.dibujo.cara)} de
      «${esc(d.dibujo.nombre)}» (puntada #${esc(d.dibujo.puntada)}) ·
      <a href="/d/${enc(d.dibujo.nombre)}?cara=${enc(d.dibujo.cara)}">abrirlo</a></p>`;
  }
  if (d.dibujo) {
    const ver = cara === "pizarra" ? "mirala acá al lado"
      : `<a href="/d/${enc(nombre)}?cara=pizarra">ver la pizarra</a>`;
    return `<p class="charla-dibujo">Lo dibujé en ${esc(CARAS[d.dibujo.cara] || d.dibujo.cara)}
      (puntada #${esc(d.dibujo.puntada)}) · ${ver}</p>`;
  }
  if (d.no_dibujo) {
    return `<details class="charla-dibujo mal"><summary>Quise dibujarlo, pero el trazo no entró</summary>
      <pre>${esc(d.no_dibujo.errores)}</pre></details>`;
  }
  return "";
}

const SISTEMAS = { jira: "Jira", confluence: "Confluence", drive: "Drive" };
const numero = (x, dec = 2) => Number(x).toLocaleString("es-AR", { minimumFractionDigits: dec, maximumFractionDigits: dec });
const creditos = (c) => `${numero(c)} crédito${Number(c) === 1 ? "" : "s"}`;

function costo(g) {
  if (!g) return "";
  const partes = [];
  if (typeof g.creditos === "number") partes.push(`${creditos(g.creditos)} de ${esc(agente())}`);
  if (g.segundos) partes.push(g.segundos >= 90 ? `${Math.round(g.segundos / 60)} min` : `${g.segundos} s`);
  return partes.length ? `<p class="charla-costo">${partes.join(" · ")}</p>` : "";
}

function pintarGasto() {
  const g = datos.gasto_hoy;
  gastoEl.hidden = !g || !g.respuestas;
  if (g && g.respuestas) {
    gastoEl.textContent = g.con_creditos
      ? `hoy: ${creditos(g.creditos)} en ${g.respuestas} respuesta${g.respuestas === 1 ? "" : "s"}`
      : `hoy: ${g.respuestas} respuesta${g.respuestas === 1 ? "" : "s"}`;
  }
}
const EN_CAMINO = { haciendo: "haciéndola…", deshaciendo: "deshaciéndola…", no: "no la permitiste" };

// una acción propuesta: lo que se va a hacer (en palabras del taller), por qué, y cómo quedó
function accion(m, a, i) {
  const problema = (datos.afuera?.problemas || {})[a.sistema];
  const abierta = m.estado === "propuesta" && a.estado === "propuesta";
  const sePuede = abierta && !problema;
  const marcada = sePuede && !desmarcadas.has(`${m.id}:${i}`);
  const casilla = abierta
    ? `<input type="checkbox" class="charla-marca" data-propuesta="${m.id}" data-i="${i}" ${marcada ? "checked" : ""} ${sePuede ? "" : "disabled"}>`
    : "";
  const r = a.resultado || {};
  let pie = "";
  if (a.estado === "imposible") pie = `<p class="charla-mal">No se puede así: ${esc(a.problema)}</p>`;
  else if (abierta) pie = problema ? `<div class="charla-mal">${md(problema)}</div>`
    : `<p class="charla-tenue">${a.se_deshace ? "se puede deshacer" : "no se puede deshacer desde acá"}</p>`;
  else if (a.estado === "hecha") {
    const link = r.url ? ` · <a href="${esc(r.url)}" target="_blank" rel="noopener">${esc(r.clave || "abrir")} ↗</a>` : "";
    const deshacer = a.se_puede_deshacer
      ? ` <button type="button" class="charla-chico" data-deshacer="${m.id}" data-i="${i}">Deshacer</button>` : "";
    pie = `<p class="charla-hecha">✓ ${esc(r.texto || "hecha")}${link}${deshacer}</p>`
      + (r.avisos || []).map((x) => `<p class="charla-tenue">${esc(x)}</p>`).join("")
      + (a.error ? `<p class="charla-mal">${esc(a.error)}</p>` : "");
  } else if (a.estado === "falló") pie = `<p class="charla-mal">No se pudo: ${esc(a.error || "algo falló")}</p>`;
  else if (a.estado === "deshecha") pie = `<p class="charla-tenue">↶ Deshecha${a.deshecha?.texto ? `: ${esc(a.deshecha.texto)}` : ""}</p>`;
  else pie = `<p class="charla-tenue">${a.estado === "haciendo" || a.estado === "deshaciendo"
    ? `<span class="puntos" aria-hidden="true"><i></i><i></i><i></i></span>` : ""}${esc(EN_CAMINO[a.estado] || a.estado)}</p>`;
  const detalle = a.detalle
    ? `<details class="charla-detalle"><summary>ver el texto entero</summary>${md(a.detalle)}</details>` : "";
  const quien = a.que && a.que !== a.describe ? `<p class="charla-tenue">Baldr: ${esc(a.que)}</p>` : "";
  return `<li class="charla-accion es-${esc(a.estado)}${abierta ? " con-casilla" : ""}"><label>${casilla}<span>
      <span class="charla-sistema">${esc(SISTEMAS[a.sistema] || a.sistema || "afuera")}</span>
      <strong>${esc(a.describe || a.que)}</strong></span></label>
      <div class="charla-accion-mas">${detalle}${a.por_que ? `<p class="charla-tenue">Por qué: ${esc(a.por_que)}</p>` : ""}${quien}${pie}</div></li>`;
}

const marcadas = (id) => [...lista.querySelectorAll(`.charla-marca[data-propuesta="${id}"]:checked`)].map((x) => Number(x.dataset.i));

function pintarPermitir(id) {
  const b = lista.querySelector(`[data-permitir="${id}"]`);
  if (!b) return;
  const n = marcadas(id).length;
  b.disabled = !n;
  b.textContent = n ? `Permitir ${n === 1 ? "la marcada" : `las ${n} marcadas`}` : "Marcá lo que permitís";
}

function mensaje(m, ultimaPregunta) {
  const d = m.datos || {};
  if (m.quien !== "baldr") {                 // lo que escribió la persona
    const marca = d.responde ? `<span class="charla-contesto">contestando tu pregunta</span>`
      : d.corrige ? `<span class="charla-contesto">corrigiendo lo que propuso</span>`
      : d.elegidas?.length ? `<span class="charla-contesto">sobre ${esc(d.elegidas.join(", "))}</span>` : "";
    return `<li class="charla-yo">${marca}<div class="charla-globo">${md(m.texto)}</div>
      <div class="charla-pie">${estadoDelTurno(m)}</div></li>`;
  }
  if (m.tipo === "pregunta") {
    const abierta = m.estado === "abierta" && m.id === ultimaPregunta;
    const opciones = (d.opciones || []).map((o) =>
      `<button type="button" class="charla-opcion" data-pregunta="${m.id}" data-opcion="${esc(o)}" ${abierta ? "" : "disabled"}>${esc(o)}</button>`).join("");
    const pie = m.estado === "contestada"
      ? `<p class="charla-tenue">Contestaste: ${esc(d.respuesta)}</p>`
      : abierta ? `<button type="button" class="charla-chico" data-escribir="${m.id}">Otra cosa: la escribo</button>` : "";
    return `<li class="charla-baldr charla-tarjeta"><p class="charla-titulo">Pregunta</p>${md(m.texto)}
      <div class="charla-opciones">${opciones}</div>${pie}</li>`;
  }
  if (m.tipo === "acciones") {
    const filas = (d.acciones || []).map((a, i) => accion(m, a, i)).join("");
    const abierta = m.estado === "propuesta";
    const pie = abierta
      ? `<div class="charla-decidir">
          <button type="button" class="charla-permitir" data-permitir="${m.id}">Permitir</button>
          <button type="button" class="charla-chico" data-no="${m.id}">No</button>
          <button type="button" class="charla-chico" data-corregir="${m.id}">Corregir</button></div>
         <p class="charla-tenue">Nada de esto se hace hasta que lo permitas, y solo lo marcado.</p>`
      : m.estado === "corregida" ? `<p class="charla-tenue">Le pediste que las corrija: no se hizo ninguna.</p>` : "";
    return `<li class="charla-baldr charla-tarjeta charla-permiso"><p class="charla-titulo">${abierta ? "Pide permiso" : "Lo de afuera"}</p>
      ${md(m.texto)}<ul class="charla-acciones">${filas}</ul>${pie}</li>`;
  }
  if (m.tipo === "aviso") return `<li class="charla-aviso">${md(m.texto)}</li>`;
  return `<li class="charla-baldr"><div class="charla-globo">${md(m.texto)}</div>${dibujado(d)}${costo(d.gasto)}</li>`;
}

function pintarLaptop() {
  const l = datos.laptop;
  laptopEl.className = "charla-laptop" + (laptopLista() ? " ok" : "");
  laptopEl.textContent = laptopLista() ? "la laptop está atenta"
    : l.atenta ? `la laptop está, pero sin ${agente()}` : "la laptop no está: lo que mandes espera";
}

const cercaDeAbajo = () => lista.scrollHeight - lista.scrollTop - lista.clientHeight < 80;
const abajo = (forzar) => { if (forzar || cercaDeAbajo()) lista.scrollTop = lista.scrollHeight; };

function pintar() {
  const estabaAbajo = cercaDeAbajo();
  const preguntas = datos.mensajes.filter((m) => m.tipo === "pregunta");
  const ultimaPregunta = preguntas.length ? preguntas[preguntas.length - 1].id : null;
  lista.innerHTML = datos.mensajes.length
    ? datos.mensajes.map((m) => mensaje(m, ultimaPregunta)).join("")
    : general ? `<li class="charla-vacio"><p><strong>La charla general, la de todos los dibujos.</strong></p>
       <p>Pedile un dibujo nuevo («dibujame cómo entra un pedido»), preguntale por tus dibujos o algo para hacer
       afuera. Lo piensa ${esc(agente())} en tu laptop; lo de afuera te pide permiso antes.</p></li>`
    : `<li class="charla-vacio"><p><strong>Pedile algo a Baldr sobre este dibujo.</strong></p>
       <p>Lo piensa ${esc(agente())} en tu laptop. Si conviene, lo dibuja acá. Lo que haya que hacer afuera
       (tarjetas de Jira, accesos en Confluence, compartir en Drive) te pide permiso antes: solo se hace lo que
       marques y permitas.</p></li>`;
  if (respondiendo && !datos.mensajes.some((m) => m.id === respondiendo && m.estado === "abierta")) respondiendo = null;
  if (corrigiendo && !datos.mensajes.some((m) => m.id === corrigiendo && m.estado === "propuesta")) corrigiendo = null;
  datos.mensajes.filter((m) => m.tipo === "acciones" && m.estado === "propuesta").forEach((m) => pintarPermitir(m.id));
  pintarContesta();
  pintarLaptop();
  pintarGasto();
  if (estabaAbajo) abajo(true);
  contar();
}

function pintarContesta() {
  const p = datos.mensajes.find((m) => m.id === respondiendo);
  const c = datos.mensajes.find((m) => m.id === corrigiendo);
  contesta.hidden = !p && !c;
  if (p) contesta.querySelector("span").textContent = `Contestando: ${p.texto}`;
  else if (c) contesta.querySelector("span").textContent = "Corrigiendo lo que propuso: decile qué cambiar";
}

// ---------------------------------------------------------------- lo nuevo, cuando está cerrado
const ultimoDeBaldr = () => Math.max(0, ...datos.mensajes.filter((m) => m.quien === "baldr").map((m) => m.id));
function marcarVisto() { recuerdo.vistos[clave] = ultimoDeBaldr(); guardarRecuerdo(); }
function contar() {
  if (!raiz.hidden) { if (ultimoDeBaldr() > (recuerdo.vistos[clave] || 0)) marcarVisto(); }
  const nuevos = raiz.hidden ? datos.mensajes.filter((m) => m.quien === "baldr" && m.id > (recuerdo.vistos[clave] || 0)).length : 0;
  const pensando = datos.mensajes.some((m) => m.estado === "pensando");
  const marca = boton.querySelector(".charla-nuevos");
  marca.textContent = nuevos ? String(nuevos) : pensando ? "…" : "";
  marca.hidden = !nuevos && !pensando;
  boton.classList.toggle("avisa", nuevos > 0);
  boton.title = nuevos ? `Baldr contestó (${nuevos} nuevo${nuevos > 1 ? "s" : ""})` : pensando ? "Baldr está pensando" : "la charla con Baldr";
}

// ---------------------------------------------------------------- hablar con el taller
async function traer() {
  try {
    const r = await fetch(ruta, { cache: "no-store" });
    if (!r.ok) return;
    const primera = !datos.cargado;
    datos = { ...(await r.json()), cargado: true };
    if (primera && recuerdo.vistos[clave] === undefined) marcarVisto();   // lo viejo no cuenta como nuevo
    pintar();
  } catch { /* la próxima */ }
}

async function mandar(texto, responde = null, corrige = null) {
  texto = texto.trim();
  if (!texto) return false;
  const usar = elegidasActivas();
  const r = await fetch(ruta, {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ texto, cara, responde, corrige, elegidas: usar }),
  });
  if (!r.ok) {
    const j = await r.json().catch(() => ({}));
    alert(`No se pudo mandar: ${j.error || r.status}`);
    return false;
  }
  await traer();
  abajo(true);
  return true;
}

form.addEventListener("submit", async (e) => {
  e.preventDefault();
  const enviar = form.querySelector("button[type=submit]");
  enviar.disabled = true;
  if (await mandar(campo.value, respondiendo, corrigiendo)) {
    campo.value = "";
    respondiendo = null;
    corrigiendo = null;
    delete recuerdo.borradores[clave];
    guardarRecuerdo();
    pintarContesta();
  }
  enviar.disabled = false;
  campo.focus();
});
campo.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); form.requestSubmit(); }
});
campo.value = recuerdo.borradores[clave] || "";
campo.addEventListener("input", () => { recuerdo.borradores[clave] = campo.value; guardarRecuerdo(); });
contesta.querySelector("button").addEventListener("click", () => { respondiendo = null; corrigiendo = null; pintarContesta(); });

async function post(url, cuerpo) {
  const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify(cuerpo || {}) });
  if (!r.ok) {
    const j = await r.json().catch(() => ({}));
    alert(`No se pudo: ${j.error || r.status}`);
  }
  await traer();
}

lista.addEventListener("change", (e) => {
  const x = e.target.closest(".charla-marca");
  if (!x) return;
  const clave = `${x.dataset.propuesta}:${x.dataset.i}`;
  if (x.checked) desmarcadas.delete(clave); else desmarcadas.add(clave);
  pintarPermitir(x.dataset.propuesta);
});

lista.addEventListener("click", async (e) => {
  const b = e.target.closest("button");
  if (!b) return;
  if (b.dataset.parar) {
    b.disabled = true;
    await fetch(`/charla/turnos/${b.dataset.parar}/parar`, { method: "POST" });
    traer();
  } else if (b.dataset.opcion !== undefined) {
    lista.querySelectorAll(`[data-pregunta="${b.dataset.pregunta}"]`).forEach((x) => { x.disabled = true; });
    await mandar(b.dataset.opcion, Number(b.dataset.pregunta));
  } else if (b.dataset.escribir) {
    respondiendo = Number(b.dataset.escribir);
    corrigiendo = null;
    pintarContesta();
    campo.focus();
  } else if (b.dataset.permitir) {
    const indices = marcadas(b.dataset.permitir);
    if (!indices.length) return;
    b.disabled = true;
    await post(`/charla/acciones/${b.dataset.permitir}/permitir`, { indices });
  } else if (b.dataset.no) {
    b.disabled = true;
    await post(`/charla/acciones/${b.dataset.no}/no`);
  } else if (b.dataset.corregir) {
    corrigiendo = Number(b.dataset.corregir);
    respondiendo = null;
    pintarContesta();
    campo.focus();
  } else if (b.dataset.deshacer) {
    b.disabled = true;
    await post(`/charla/acciones/${b.dataset.deshacer}/${b.dataset.i}/deshacer`);
  } else if (b.dataset.otraVez) {
    const m = datos.mensajes.find((x) => x.id === Number(b.dataset.otraVez));
    if (m) await mandar(m.texto, (m.datos || {}).responde || null);
  }
});

// ---------------------------------------------------------------- las piezas elegidas en el editor
// el croquis y el plano avisan qué piezas están elegidas; si hay, van con el mensaje
const firma = (xs) => xs.join("\u0001");
const elegidasActivas = () => (!general && elegidas.length && firma(elegidas) !== ignorarElegidas ? elegidas : []);
function pintarElegidas() {
  const usar = elegidasActivas();
  elegidasEl.hidden = !usar.length;
  if (usar.length) {
    const lista = usar.slice(0, 4).join(", ") + (usar.length > 4 ? ` y ${usar.length - 4} más` : "");
    elegidasEl.querySelector("span").textContent =
      `${usar.length === 1 ? "Sobre la pieza elegida" : `Sobre las ${usar.length} piezas elegidas`}: ${lista}`;
  }
}
addEventListener("taller-eleccion", (e) => {
  const piezas = (e.detail?.piezas || []).slice(0, 30);
  // el editor suelta la selección cuando el foco pasa a la charla: vacía, cuenta solo si la soltó la persona
  // en el editor (un clic o una tecla de recién); si no, vale la última
  if (!piezas.length && !e.detail?.aMano) return;
  elegidas = piezas;
  if (!elegidas.length) ignorarElegidas = "";
  pintarElegidas();
});
elegidasEl.querySelector("button").addEventListener("click", () => { ignorarElegidas = firma(elegidas); pintarElegidas(); });

// ---------------------------------------------------------------- en vivo
const eventos = new EventSource("/eventos");
eventos.addEventListener("charla", (ev) => {
  const d = JSON.parse(ev.data);
  if ((d.dibujo || "") === (nombre || "")) traer();
});
setInterval(traer, 30000);       // si se cortó /eventos, igual se pone al día (y la laptop, que no avisa)

abrir(recuerdo[claveAbierta()] ?? (!general && !enCelular()), false);
traer();
