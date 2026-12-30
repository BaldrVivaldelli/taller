// El croquis en la página del taller: Excalidraw entero, que se guarda solo en el taller.
//
// Cada cambio se manda a POST /d/<nombre>/croquis con la versión de la que se
// partió (base). Si en el medio dibujó otro (un agente, u otra pestaña), el
// taller junta las dos por elemento y devuelve lo junto; acá se mezcla con
// reconcileElements, así no se pierde nada de nadie. Lo que dibuja otro mientras
// está abierto llega por /eventos y se mezcla igual.
import React, { useEffect, useRef } from "react";
import { createRoot } from "react-dom/client";
import {
  CaptureUpdateAction,
  Excalidraw,
  MainMenu,
  WelcomeScreen,
  hashElementsVersion,
  reconcileElements,
  restoreElements,
  serializeAsJSON,
} from "@excalidraw/excalidraw";
import "@excalidraw/excalidraw/index.css";

// lo elegido en el croquis, para la charla (taller-eleccion): las piezas con nombre por su nombre,
// lo dibujado a mano por su texto
let eleccionAnterior = "";
let tocadoEn = 0;               // el último clic o tecla adentro del croquis
for (const ev of ["pointerdown", "keydown"]) {
  document.getElementById("croquis").addEventListener(ev, () => { tocadoEn = Date.now(); }, true);
}
function avisarEleccion(elementos, appState) {
  const ids = Object.keys(appState?.selectedElementIds || {}).filter((i) => appState.selectedElementIds[i]);
  const firma = ids.sort().join(",");
  if (firma === eleccionAnterior) return;
  eleccionAnterior = firma;
  const porId = new Map(elementos.map((e) => [e.id, e]));
  const piezas = [];
  for (const id of ids) {
    let e = porId.get(id);
    if (!e || e.isDeleted) continue;
    if (e.containerId && porId.get(e.containerId)) e = porId.get(e.containerId);   // el texto de una caja: la caja
    const n = e.customData?.taller;
    if (n) {
      if (e.customData?.rol) continue;            // el texto o el rótulo de una pieza: ya cuenta la pieza
      piezas.push(e.customData.tipo === "flecha" ? `la flecha ${n}` : n);
    } else {
      const t = (e.type === "text" ? e.originalText || e.text : [...porId.values()]
        .find((x) => x.containerId === e.id && !x.isDeleted)?.originalText) || "";
      piezas.push(t ? `«${t.trim().slice(0, 60)}» (a mano)` : "una forma a mano");
    }
  }
  dispatchEvent(new CustomEvent("taller-eleccion",
    { detail: { piezas: [...new Set(piezas)], aMano: Date.now() - tocadoEn < 1500 } }));
}

const raiz = document.getElementById("croquis");
const nombre = raiz.dataset.nombre;
const origen = crypto.randomUUID();
const estado = document.getElementById("estado");
const decir = (texto) => { if (estado) estado.textContent = texto; };
let base = "";

async function traer() {
  const r = await fetch(`/d/${encodeURIComponent(nombre)}/${encodeURIComponent(nombre)}.excalidraw`, { cache: "no-store" });
  if (r.status === 404) return null;
  if (!r.ok) throw new Error(`el taller respondió ${r.status}`);
  return { datos: await r.json(), sha: r.headers.get("X-Taller-Sha") || "" };
}

function Croquis({ inicial }) {
  const api = useRef(null);
  const guardado = useRef(inicial ? hashElementsVersion(inicial.elements || []) : hashElementsVersion([]));
  const reloj = useRef(null);
  const tocado = useRef(false);        // hasta que alguien toca el dibujo, nada se guarda
  const enCurso = useRef(null);        // la promesa del guardado que está en viaje
  const otraVez = useRef(false);

  const mezclar = (elementos) => {
    const a = api.current;
    const remotos = restoreElements(elementos, null);
    const juntos = reconcileElements(a.getSceneElementsIncludingDeleted(), remotos, a.getAppState());
    a.updateScene({ elements: juntos, captureUpdate: CaptureUpdateAction.NEVER });
    return juntos;
  };

  const sinGuardar = () => !!api.current && tocado.current &&
    hashElementsVersion(api.current.getSceneElementsIncludingDeleted()) !== guardado.current;

  const guardar = async (alIrse = false) => {
    const a = api.current;
    if (!a || !tocado.current) return;
    if (enCurso.current) { otraVez.current = true; return enCurso.current; }
    const elementos = a.getSceneElementsIncludingDeleted();
    const huella = hashElementsVersion(elementos);
    if (huella === guardado.current) return;
    clearTimeout(reloj.current);
    let listo;
    enCurso.current = new Promise((r) => { listo = r; });
    decir("guardando…");
    try {
      const datos = serializeAsJSON(elementos, a.getAppState(), a.getFiles(), "local");
      const cuerpo = JSON.stringify({ datos, base, origen });
      const r = await fetch(`/d/${encodeURIComponent(nombre)}/croquis`, {
        method: "POST", headers: { "Content-Type": "application/json" }, body: cuerpo,
        // al cerrar la pestaña, el pedido sigue aunque la página se vaya (el navegador lo deja hasta 64 KB)
        keepalive: alIrse && cuerpo.length < 60000,
      });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(j.error || `el taller respondió ${r.status}`);
      base = j.sha;
      guardado.current = huella;
      if (j.fusionado && j.datos) {
        const juntos = mezclar(JSON.parse(j.datos).elements || []);
        guardado.current = hashElementsVersion(juntos);
        decir(`guardado, junto con lo que dibujó otro · puntada #${j.n}`);
      } else {
        decir(`guardado · puntada #${j.n}`);
      }
    } catch (e) {
      decir(`no se pudo guardar (${e.message}); reintento en 5 s`);
      clearTimeout(reloj.current);
      reloj.current = setTimeout(guardar, 5000);
    } finally {
      enCurso.current = null;
      listo();
      if (otraVez.current) { otraVez.current = false; programar(); }
    }
  };
  const programar = () => { clearTimeout(reloj.current); reloj.current = setTimeout(() => guardar(), 1000); };
  // al cargar, Excalidraw pone el archivo a su gusto (índices, versiones): eso no es dibujar;
  // mientras nadie toque el dibujo, eso pasa a ser lo guardado
  const cambio = (elementos, appState) => {
    avisarEleccion(elementos, appState);
    if (!tocado.current) { guardado.current = hashElementsVersion(elementos); return; }
    programar();
  };
  // para la página: terminar de guardar antes de irse, y saber si falta algo
  window.tallerGuardar = async () => { await enCurso.current; await guardar(); await enCurso.current; };
  window.tallerSinGuardar = () => sinGuardar() || !!enCurso.current;

  useEffect(() => {
    const eventos = new EventSource("/eventos");
    eventos.addEventListener("dibujo", async (ev) => {
      const d = JSON.parse(ev.data);
      if (d.dibujo !== nombre || d.cara !== "croquis" || d.origen === origen || !api.current) return;
      try {
        const nuevo = await traer();
        if (!nuevo) return;
        const sinGuardar = hashElementsVersion(api.current.getSceneElementsIncludingDeleted()) !== guardado.current;
        const juntos = mezclar(nuevo.datos.elements || []);
        base = nuevo.sha;
        if (!sinGuardar) guardado.current = hashElementsVersion(juntos);
        else programar();
        decir(`${d.autor} dibujó acá · puntada #${d.n}`);
      } catch (e) { /* la próxima vez */ }
    });
    const tocar = () => { tocado.current = true; };
    for (const ev of ["pointerdown", "keydown", "paste", "drop", "wheel"]) raiz.addEventListener(ev, tocar, true);
    const salir = () => { if (document.visibilityState === "hidden") guardar(true); };
    document.addEventListener("visibilitychange", salir);
    return () => { eventos.close(); document.removeEventListener("visibilitychange", salir); };
  }, []);

  const oscuro = matchMedia("(prefers-color-scheme: dark)").matches;
  return (
    <Excalidraw
      excalidrawAPI={(a) => {
        if (!api.current && a && (inicial?.elements || []).length) {
          // al abrir, el dibujo entero a la vista (en el celular también)
          setTimeout(() => {
            a.scrollToContent(undefined, { fitToViewport: true, viewportZoomFactor: 0.9 });
            // un dibujo chico no se agranda: a lo sumo, tamaño real
            if (a.getAppState().zoom.value > 1) {
              a.updateScene({ appState: { zoom: { value: 1 } }, captureUpdate: CaptureUpdateAction.NEVER });
              a.scrollToContent();
            }
          }, 60);
        }
        api.current = a;
      }}
      initialData={{
        elements: inicial?.elements || [],
        files: inicial?.files || {},
        appState: { viewBackgroundColor: "#ffffff", ...(inicial?.appState || {}) },
        scrollToContent: true,
      }}
      onChange={cambio}
      langCode="es-ES"
      theme={oscuro ? "dark" : "light"}
      UIOptions={{ canvasActions: { loadScene: false, saveToActiveFile: false } }}
    >
      <MainMenu>
        <MainMenu.DefaultItems.SaveAsImage />
        <MainMenu.DefaultItems.Export />
        <MainMenu.DefaultItems.ClearCanvas />
        <MainMenu.DefaultItems.ChangeCanvasBackground />
        <MainMenu.DefaultItems.ToggleTheme />
        <MainMenu.DefaultItems.Help />
      </MainMenu>
      <WelcomeScreen>
        <WelcomeScreen.Hints.MenuHint />
        <WelcomeScreen.Hints.ToolbarHint />
        <WelcomeScreen.Hints.HelpHint />
        <WelcomeScreen.Center>
          <WelcomeScreen.Center.Heading>
            Dibujá acá: se guarda solo en el taller.
          </WelcomeScreen.Center.Heading>
        </WelcomeScreen.Center>
      </WelcomeScreen>
    </Excalidraw>
  );
}

(async () => {
  let inicial = null;
  try {
    const t = await traer();
    if (t) { inicial = t.datos; base = t.sha; }
    decir(t ? "listo para dibujar" : "dibujo nuevo: se crea con el primer trazo");
  } catch (e) {
    decir(`no pude traer el croquis: ${e.message}`);
    return;
  }
  createRoot(raiz).render(<Croquis inicial={inicial} />);
})();
