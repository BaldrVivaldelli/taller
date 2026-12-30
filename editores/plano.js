// El plano en la página del taller: draw.io embebido (el de casa), que se guarda solo.
//
// draw.io avisa cada cambio (evento autosave con el XML entero) y acá se manda
// a POST /d/<nombre>/plano. Si otro dibuja mientras está abierto (llega por
// /eventos): si hace unos segundos que no tocás nada, se carga lo nuevo; si
// estás dibujando, aparece un aviso para traerlo cuando quieras. Cómo se ve lo pone piel.js.
const marco = document.getElementById("plano");
const nombre = marco.dataset.nombre;
const origen = crypto.randomUUID();
const estado = document.getElementById("estado");
const aviso = document.getElementById("aviso-plano");
const decir = (texto) => { if (estado) estado.textContent = texto; };
let base = "";
let guardando = null;     // la promesa del guardado en viaje
let pendiente = null;
let tocado = 0;
let pedidoDeXml = null;   // al irse: draw.io entrega el XML de este momento

const mandar = (mensaje) => marco.contentWindow.postMessage(JSON.stringify(mensaje), "*");

async function traer() {
  const r = await fetch(`/d/${encodeURIComponent(nombre)}/${encodeURIComponent(nombre)}.drawio`, { cache: "no-store" });
  if (r.status === 404) return { xml: "", sha: "" };
  if (!r.ok) throw new Error(`el taller respondió ${r.status}`);
  return { xml: await r.text(), sha: r.headers.get("X-Taller-Sha") || "" };
}

async function cargar() {
  const t = await traer();
  base = t.sha;
  mandar({ action: "load", xml: t.xml, autosave: 1 });
  if (aviso) aviso.hidden = true;
}

async function guardar(xml) {
  if (guardando) { pendiente = xml; return guardando; }
  let listo;
  guardando = new Promise((r) => { listo = r; });
  decir("guardando…");
  try {
    const r = await fetch(`/d/${encodeURIComponent(nombre)}/plano`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ datos: xml, base, origen }),
    });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.error || `el taller respondió ${r.status}`);
    base = j.sha;
    decir(`guardado · puntada #${j.n}`);
    // draw.io lleva su propia cuenta de "sin guardar" y avisa al irse (el «Leave site?»)
    // aunque el taller ya lo tenga: si no queda nada en viaje, se le dice que está guardado
    if (pendiente === null) mandar({ action: "status", modified: false });
  } catch (e) {
    decir(`no se pudo guardar (${e.message}); se reintenta con el próximo cambio`);
  } finally {
    guardando = null;
    listo();
    if (pendiente !== null) { const x = pendiente; pendiente = null; await guardar(x); }
  }
}

// para la página: antes de irse, se le pide a draw.io lo de este momento y se guarda
window.tallerGuardar = () => new Promise((ok) => {
  if (!tocado) return ok();
  pedidoDeXml = async (xml) => { pedidoDeXml = null; await guardar(xml); while (guardando) await guardando; ok(); };
  mandar({ action: "export", format: "xml" });
  setTimeout(() => { if (pedidoDeXml) { pedidoDeXml = null; ok(); } }, 4000);
});
window.tallerSinGuardar = () => !!guardando || pendiente !== null;

addEventListener("message", async (e) => {
  if (e.source !== marco.contentWindow) return;
  let m;
  try { m = JSON.parse(e.data); } catch { return; }
  if (m.event === "init") {
    vigilarEleccion();
    try { await cargar(); decir(base ? "listo para dibujar" : "dibujo nuevo: se crea con el primer cambio"); }
    catch (err) { decir(`no pude traer el plano: ${err.message}`); }
  } else if (m.event === "autosave" || m.event === "save") {
    tocado = Date.now();
    guardar(m.xml);
  } else if (m.event === "export" && pedidoDeXml) {
    pedidoDeXml(m.xml || m.data);
  }
});

// lo elegido en el plano: draw.io no lo avisa por mensajes, pero es de este mismo origen, así que
// se envuelve el cambio de selección de su grafo; la charla lo usa como contexto (taller-eleccion)
const PREFIJO = "taller:";
const textoDe = (v) => String(typeof v === "object" && v ? v.getAttribute("label") || "" : v || "")
  .replace(/<br\s*\/?>/gi, " ").replace(/<[^>]+>/g, "").replace(/&nbsp;/g, " ").trim();
function avisarEleccion(celdas) {
  const piezas = [];
  for (const c of celdas || []) {
    if (!c || !c.id) continue;
    if (c.id.startsWith(PREFIJO)) {
      const n = c.id.slice(PREFIJO.length);
      piezas.push(c.edge ? `la flecha ${n}` : n);
    } else if (c.vertex) {
      const t = textoDe(c.value);
      piezas.push(t ? `«${t.slice(0, 60)}» (a mano)` : "una forma a mano");
    }
  }
  dispatchEvent(new CustomEvent("taller-eleccion",
    { detail: { piezas: [...new Set(piezas)], aMano: Date.now() - tocado < 1500 } }));
}
function vigilarEleccion() {
  try {
    const w = marco.contentWindow;
    const P = w.mxGraphSelectionModel && w.mxGraphSelectionModel.prototype;
    if (!P || P.__taller) return;
    const original = P.changeSelection;
    P.changeSelection = function (...args) {
      const r = original.apply(this, args);
      try { avisarEleccion(this.cells); } catch { /* que elegir nunca rompa el plano */ }
      return r;
    };
    P.__taller = true;
  } catch { /* todavía no */ }
}

// tocar el plano (adentro de draw.io, que es de este mismo origen) cuenta como estar dibujando
const escuchar = () => {
  try {
    for (const ev of ["pointerdown", "keydown"])
      marco.contentWindow.document.addEventListener(ev, () => { tocado = Date.now(); }, true);
  } catch { /* todavía no */ }
};
marco.addEventListener("load", escuchar);
if (marco.contentDocument && marco.contentDocument.readyState === "complete") escuchar();

const eventos = new EventSource("/eventos");
eventos.addEventListener("dibujo", (ev) => {
  const d = JSON.parse(ev.data);
  if (d.dibujo !== nombre || d.cara !== "plano" || d.origen === origen) return;
  if (Date.now() - tocado > 4000 && !guardando) {
    cargar().then(() => decir(`${d.autor} dibujó acá · puntada #${d.n}`));
  } else if (aviso) {
    aviso.querySelector("span").textContent = `${d.autor} dibujó en este plano mientras dibujabas.`;
    aviso.hidden = false;
  }
});
if (aviso) aviso.querySelector("button").addEventListener("click", () => cargar());
