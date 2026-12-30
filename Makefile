# Lo propio de tu máquina (el servidor de casa, por ejemplo) va en local.mk, que no se sube:
#     SERVIDOR = root@mi-servidor
-include local.mk

SERVIDOR ?=
SSH_SERVIDOR ?= ssh
CODIGO ?= /var/lib/taller/codigo
RSYNC = rsync -a --delete --mkpath --filter=':- .gitignore' --exclude=.git --exclude=.pytest_cache

.PHONY: test editores desplegar servidor-dicho aguja bolsillo

test:
	uv run pytest -q

# Los editores de los dibujos (Excalidraw y draw.io), armados acá y servidos por el taller.
# No van a git (dist/ está en .gitignore): se suben aparte al desplegar.
EDITORES_FUENTES = editores/armar.sh editores/drawio.lock editores/pintar.html editores/plano.js editores/piel.js editores/piel.css editores/charla.js editores/croquis/package.json editores/croquis/pintar.js editores/croquis/editor.jsx
editores/dist/pintar.html: $(EDITORES_FUENTES)
	editores/armar.sh
editores: editores/dist/pintar.html

# El taller en esta máquina, como servicio de usuario (http://localhost:8095). Si tenés un taller
# de casa dicho en ~/.config/taller/url, es su bolsillo: sincroniza los dibujos cuando llega.
bolsillo: editores/dist/pintar.html
	install -Dm644 systemd/taller-bolsillo.service $(HOME)/.config/systemd/user/taller-bolsillo.service
	systemctl --user daemon-reload
	systemctl --user enable --now taller-bolsillo
	sleep 3 && systemctl --user is-active taller-bolsillo

# La aguja, en esta laptop: servicio de usuario (Baldr y los agentes viven acá).
# Necesita baldr-router, que todavía no está publicado: sin él no arranca.
aguja:
	install -Dm644 systemd/taller-aguja.service $(HOME)/.config/systemd/user/taller-aguja.service
	systemctl --user daemon-reload
	systemctl --user enable --now taller-aguja
	sleep 3 && systemctl --user is-active taller-aguja

# El taller de casa: un servidor con systemd y un servicio `taller` que corre `taller servir`
# desde $(CODIGO)/taller. Copia este checkout y los editores (y el de trama, si está al lado) y reinicia.
#     make desplegar SERVIDOR=root@mi-servidor
# primero los editores: las pruebas pintan con ellos
desplegar: servidor-dicho editores/dist/pintar.html test
	$(RSYNC) -e "$(SSH_SERVIDOR)" ./ $(SERVIDOR):$(CODIGO)/taller/
	rsync -a --delete --mkpath -e "$(SSH_SERVIDOR)" editores/dist/ $(SERVIDOR):$(CODIGO)/taller/editores/dist/
	if [ -d ../trama/src/trama ]; then $(RSYNC) -e "$(SSH_SERVIDOR)" ../trama/ $(SERVIDOR):$(CODIGO)/trama/; fi
	$(SSH_SERVIDOR) $(SERVIDOR) 'chown -R taller:taller $(CODIGO) && systemctl restart taller && sleep 3 && systemctl is-active taller'

servidor-dicho:
	@test -n "$(SERVIDOR)" || { echo "falta SERVIDOR: make desplegar SERVIDOR=root@mi-servidor (o ponelo en local.mk)"; exit 1; }
