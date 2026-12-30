// La piel del plano: draw.io con la interfaz «simple» (ui=simple), vestida como
// la moderna: íconos finos, las manos al medio, las páginas y el zoom flotando, y
// el lienzo liso. La moderna de app.diagrams.net no viene en la versión pública de
// draw.io; acá los estilos (piel.css) y los íconos son del taller.
//
// Los botones se reconocen por la imagen que les puso draw.io (Editor.thin…Image),
// no por su título ni su lugar: si una versión nueva cambia uno, ese queda con el
// ícono original y anda igual.
const marco = document.getElementById("plano");
const CUADRICULA = "taller-cuadricula";

const svg = (d) => `url("data:image/svg+xml,${encodeURIComponent(
  `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="#000" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${d}</svg>`)}")`;
const ICONOS = {
  panel: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16"/>',
  formato: '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M15 4v16"/>',
  deshacer: '<path d="M8 4 3 9l5 5"/><path d="M3 9h11a6 6 0 0 1 0 12h-3"/>',
  rehacer: '<path d="m16 4 5 5-5 5"/><path d="M21 9H10a6 6 0 0 0 0 12h3"/>',
  formas: '<rect x="3.5" y="3.5" width="7" height="7" rx="1"/><rect x="13.5" y="3.5" width="7" height="7" rx="1"/><rect x="3.5" y="13.5" width="7" height="7" rx="1"/><rect x="13.5" y="13.5" width="7" height="7" rx="1"/>',
  elegir: '<path d="m5 4 14 6-6 2.5L10 19z"/>',
  mover: '<path d="M7 12V6.5a1.5 1.5 0 0 1 3 0V11m0-1V4.5a1.5 1.5 0 0 1 3 0V11m0-4.500a1.500 1.500 0 0 1 3 0V12m0-2.500a1.500 1.500 0 0 1 3 0V15a6 6 0 0 1-6 6h-1.500a6 6 0 0 1-4.600-2.200L4.400 15a1.600 1.600 0 0 1 2.300-2.200L8 14"/>',
  rectangulo: '<rect x="3" y="5.500" width="18" height="13" rx="1"/>',
  flecha: '<path d="M4 20 20 4"/><path d="M10 4h10v10"/>',
  texto: '<path d="M5 7V4h14v3"/><path d="M12 4v16"/><path d="M9 20h6"/>',
  trazo: '<path d="M3 16c2-7 5-11 7-9s-3 9-1 10 4-7 6-7 0 5 2 5 2-2 4-3"/>',
  mas: '<circle cx="12" cy="12" r="9"/><path d="M12 8v8M8 12h8"/>',
  buscar: '<circle cx="10.500" cy="10.500" r="6.500"/><path d="m20.500 20.500-5.300-5.300"/>',
  puntos: '<g fill="#000"><circle cx="5" cy="12" r=".8"/><circle cx="12" cy="12" r=".8"/><circle cx="19" cy="12" r=".8"/></g>',
  llevar: '<path d="M12 15V3m-4 4 4-4 4 4"/><path d="M8 11H5v10h14V11h-3"/>',
  menos: '<path d="M4 12h16"/>',
  sumar: '<path d="M12 4v16M4 12h16"/>',
};
const DE_DRAWIO = {
  thinUndoImage: "deshacer", thinRedoImage: "rehacer", thinShapesImage: "formas",
  thinCursorImage: "elegir", thinHandImage: "mover", thinRectangleImage: "rectangulo", thinTextImage: "texto",
  thinGestureImage: "trazo", thinAddCircleImage: "mas", thinViewImage: "panel", thinMenuImage: "puntos",
  thinFormatImage: "formato",
};

let despertar = () => {};

const icono = (boton, nombre) => {
  if (boton.dataset.icono === nombre) return;
  boton.dataset.icono = nombre;
  boton.style.setProperty("--icono", svg(ICONOS[nombre]));
};

// la hoja entra apenas hay documento, para que la barra vieja no llegue a verse
function ponerHoja() {
  const d = marco.contentDocument;
  if (!d || !d.head || d.getElementById("piel") || !/drawio/.test(d.URL)) return;
  const l = d.createElement("link");
  l.id = "piel";
  l.rel = "stylesheet";
  l.href = marco.dataset.piel;
  d.head.append(l);
}

function vestir(ui) {
  const w = marco.contentWindow, d = marco.contentDocument, E = w.Editor, grafo = ui.editor.graph;
  const barra = ui.sketchMainMenuElt, manos = ui.sketchPickerMenuElt, derecha = ui.sketchMenubarElt, pie = ui.sketchFooterMenuElt;
  if (!barra || !manos || !derecha || !pie || barra.dataset.piel) return;
  barra.dataset.piel = "1";
  manos.classList.add("piel-manos");
  derecha.classList.add("piel-derecha");

  // draw.io esconde herramientas según el ancho, contando lo que acá se mudó abajo: entran más
  ui.getSimpleToolbarOffset = () => 0;
  ui.getSimpleFileShift = () => 0;

  const accion = (n) => () => ui.actions.get(n).funct();
  const boton = (nombre, titulo, hacer) => {
    const b = d.createElement("a");
    b.className = "geButton";
    b.title = titulo;
    b.tabIndex = 0;
    b.setAttribute("role", "button");
    b.setAttribute("aria-label", titulo);
    icono(b, nombre);
    b.addEventListener("click", (e) => { e.preventDefault(); hacer(e); });
    b.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); b.click(); } });
    return b;
  };

  const imagenes = Object.entries(DE_DRAWIO).filter(([k]) => E[k]).map(([k, n]) => [E[k], n]);
  const reconocer = () => {
    for (const b of barra.querySelectorAll("a.geButton:not([data-icono])")) {
      const fondo = b.style.backgroundImage;
      const par = fondo && imagenes.find(([img]) => fondo.includes(img));
      if (par) icono(b, par[1]);
      else if (fondo && E.thinDeleteImage && fondo.includes(E.thinDeleteImage)) b.classList.add("piel-guardado");
    }
    // las formas van a la izquierda, con los paneles
    const formas = manos.querySelector('[data-icono="formas"]');
    if (formas) pie.append(formas);
    // draw.io rehace las manos al cambiar el ancho o abrir un archivo: la flecha vuelve con ellas
    if (!manos.querySelector('[data-icono="flecha"]') && manos.querySelector('[data-icono="rectangulo"]')) manos.append(flecha());
  };
  const flecha = () => {
    const estilo = "endArrow=classic;html=1;rounded=1;";
    const b = ui.sidebar.createEdgeTemplate(estilo, 120, 0, "", "Flecha", false);
    b.className = "geButton";
    b.replaceChildren();
    b.title = "Flecha";
    icono(b, "flecha");
    return b;
  };
  reconocer();
  new w.MutationObserver(reconocer).observe(barra, { childList: true, subtree: true });

  // a la derecha: buscar, primero; exportar, al final
  derecha.prepend(boton("buscar", "Buscar y reemplazar (Ctrl+F)", accion("findReplace")));
  const llevar = ui.createMenu("exportAs", E.thinShareImage);
  llevar.title = "Exportar como…";
  llevar.classList.add("piel-llevar");
  icono(llevar, "llevar");
  derecha.append(llevar);

  // el lienzo liso: la cuadrícula no se pinta, pero sigue alineando y el archivo no cambia.
  // Se muestra con Ctrl+Shift+G o en el panel de formato, y este navegador se acuerda.
  let seVe = localStorage.getItem(CUADRICULA) === "1";
  const pintarFondo = grafo.view.validateBackgroundStyles;
  grafo.view.validateBackgroundStyles = function (...args) {
    const habia = grafo.gridEnabled;
    if (!seVe) grafo.gridEnabled = false;
    try { return pintarFondo.apply(this, args); } finally { grafo.gridEnabled = habia; }
  };
  const cuadriculaALaVista = () => seVe && grafo.isGridEnabled();
  const mostrar = (si) => {
    seVe = si;
    localStorage.setItem(CUADRICULA, si ? "1" : "0");
    if (si && !grafo.isGridEnabled()) grafo.setGridEnabled(true);
    grafo.view.validateBackground();
    ui.fireEvent(new w.mxEventObject("cuadriculaALaVista"));
  };
  const cuadricula = ui.actions.get("grid");
  cuadricula.funct = () => mostrar(!cuadriculaALaVista());
  cuadricula.setSelectedCallback(cuadriculaALaVista);
  const F = w.DiagramFormatPanel && w.DiagramFormatPanel.prototype;
  if (F && F.addGridOption) {
    const opcion = F.addGridOption;            // la de draw.io queda: tamaño, color y si alinea
    F.addGridOption = function (caja) {
      let oir;
      caja.append(this.createOption("Ver la cuadrícula", cuadriculaALaVista, mostrar, {
        install: (poner) => { oir = () => poner(cuadriculaALaVista()); ui.addListener("cuadriculaALaVista", oir); },
        destroy: () => ui.removeListener(oir),
      }));
      return opcion.apply(this, arguments);
    };
  }
  grafo.view.validateBackground();

  // el zoom, abajo a la derecha
  const zoom = d.createElement("div");
  zoom.className = "piel-zoom";
  const bz = (clase, titulo, texto, hacer, ic) => {
    const b = d.createElement("button");
    b.type = "button";
    b.className = clase;
    b.title = titulo;
    b.setAttribute("aria-label", titulo);
    if (ic) icono(b, ic); else b.textContent = texto;
    b.addEventListener("click", hacer);
    zoom.append(b);
    return b;
  };
  bz("", "Alejar", "", accion("zoomOut"), "menos");
  const cuanto = bz("piel-cuanto", "Ver todo el dibujo", "", () => {
    ui.setFitWindowEnabled(false);
    ui.fitDiagramOrPages();
    if (grafo.view.scale > 1) grafo.zoomTo(1);      // un dibujo chico se ve entero, no gigante
  });
  bz("", "Acercar", "", accion("zoomIn"), "sumar");
  bz("piel-uno", "Tamaño real", "1:1", () => grafo.zoomTo(1));
  ui.container.append(zoom);
  const medir = () => { cuanto.textContent = `${Math.round(grafo.view.scale * 100)}%`; };
  for (const ev of [w.mxEvent.SCALE, w.mxEvent.SCALE_AND_TRANSLATE]) grafo.view.addListener(ev, medir);
  medir();

  // lo que flota se corre cuando se abre un panel al costado
  const correr = () => {
    ui.container.style.setProperty("--piel-izq", `${ui.sidebarContainer.offsetWidth}px`);
    const der = ui.formatContainer.offsetWidth;
    ui.container.style.setProperty("--piel-der", `${der}px`);
    derecha.querySelector('[data-icono="formato"]')?.classList.toggle("piel-abierto", der > 1);
  };
  const ojo = new w.ResizeObserver(correr);
  ojo.observe(ui.sidebarContainer);
  ojo.observe(ui.formatContainer);
  correr();
  // embebido, draw.io arma las manos antes de abrir el archivo y las deja apagadas: se las rehace
  // (el evento, además, hace que la barra vuelva a medir qué entra)
  despertar = () => ui.fireEvent(new w.mxEventObject("simpleNotificationChanged"));
}

addEventListener("message", (e) => {
  if (e.source !== marco.contentWindow) return;
  let m;
  try { m = JSON.parse(e.data); } catch { return; }
  if (m.event === "load") despertar();
  if (m.event !== "init") return;
  ponerHoja();
  // draw.io no publica su instancia: la primera llamada a getCurrentFile (al cargar) la muestra
  const P = marco.contentWindow.EditorUi.prototype;
  const original = P.getCurrentFile;
  P.getCurrentFile = function (...args) {
    P.getCurrentFile = original;
    queueMicrotask(() => { try { vestir(this); } catch (err) { console.warn("la piel del plano:", err); } });
    return original.apply(this, args);
  };
});
marco.addEventListener("load", ponerHoja);
ponerHoja();
