// El pintor del croquis: un archivo de Excalidraw -> PNG, con las letras de casa.
import { exportToBlob } from "@excalidraw/excalidraw";

window.pintarCroquis = async (escena) => {
  const blob = await exportToBlob({
    // lo borrado sigue en el archivo (así dos manos se juntan sin que vuelva), pero no se pinta
    elements: (escena.elements || []).filter((e) => !e.isDeleted),
    appState: { ...(escena.appState || {}), exportBackground: true, viewBackgroundColor: "#ffffff" },
    files: escena.files || {},
    mimeType: "image/png",
    exportPadding: 24,
    getDimensions: (ancho, alto) => ({ width: ancho * 2, height: alto * 2, scale: 2 }),
  });
  const bytes = new Uint8Array(await blob.arrayBuffer());
  let s = "";
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
  return "data:image/png;base64," + btoa(s);
};
window.croquisListo = true;
