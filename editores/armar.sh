#!/usr/bin/env bash
# Arma los editores que sirve el taller, en editores/dist:
#   croquis/  Excalidraw empaquetado con bun (+ sus letras, para no pedirlas a un CDN)
#   drawio/   el draw.io de drawio.lock (bajado una vez, verificado por sha256)
#   pintar.html, la página del pintor; plano.js, el plano en la página de un dibujo;
#   piel.js y piel.css, cómo se ve ese draw.io (como el moderno, con estilos de acá);
#   charla.js, la charla con Baldr al costado del dibujo
set -euo pipefail
aca="$(cd "$(dirname "$0")" && pwd)"
dist="$aca/dist"
cache="${XDG_CACHE_HOME:-$HOME/.cache}/taller"
mkdir -p "$dist" "$cache"

# --- croquis
cd "$aca/croquis"
bun install --frozen-lockfile 2>/dev/null || bun install
if grep -oE 'https?://[^"/]+' bun.lock | grep -qv 'registry.npmjs.org'; then
  echo "bun.lock nombra un registro que no es el público: revisá .npmrc y bunfig.toml" >&2
  exit 1
fi
rm -rf "$dist/croquis.nuevo"
mkdir -p "$dist/croquis.nuevo"
# el pintor (pintar.js) y el editor de la página (editor.jsx), con los pedazos compartidos aparte
bun build pintar.js editor.jsx --target browser --format esm --splitting --minify --conditions production \
  --define 'process.env.NODE_ENV="production"' --outdir "$dist/croquis.nuevo" >/dev/null
cp -r node_modules/@excalidraw/excalidraw/dist/prod/fonts "$dist/croquis.nuevo/fonts"
rm -rf "$dist/croquis" && mv "$dist/croquis.nuevo" "$dist/croquis"

# --- drawio
version=$(awk '$1=="version"{print $2}' "$aca/drawio.lock")
url=$(awk '$1=="url"{print $2}' "$aca/drawio.lock")
sha=$(awk '$1=="sha256"{print $2}' "$aca/drawio.lock")
war="$cache/draw-$version.war"
if [ ! -f "$war" ] || [ "$(sha256sum "$war" | cut -d' ' -f1)" != "$sha" ]; then
  curl -fsSL -o "$war.parcial" "$url"
  mv "$war.parcial" "$war"
fi
if [ "$(sha256sum "$war" | cut -d' ' -f1)" != "$sha" ]; then
  echo "draw.war no coincide con el sha256 de drawio.lock" >&2
  exit 1
fi
if [ "$(cat "$dist/drawio/.version" 2>/dev/null)" != "$version" ]; then
  rm -rf "$dist/drawio.nuevo"
  mkdir -p "$dist/drawio.nuevo"
  unzip -q "$war" -d "$dist/drawio.nuevo" -x 'WEB-INF/*' 'META-INF/*'
  echo "$version" > "$dist/drawio.nuevo/.version"
  rm -rf "$dist/drawio" && mv "$dist/drawio.nuevo" "$dist/drawio"
fi

cp "$aca/pintar.html" "$dist/pintar.html"
cp "$aca/plano.js" "$dist/plano.js"
cp "$aca/piel.js" "$aca/piel.css" "$dist/"
cp "$aca/charla.js" "$dist/charla.js"
echo "editores listos en $dist (draw.io $version)"
