# taller

Un lugar donde se dibuja con agentes y a mano. Le pedís un diagrama a tu agente
(Claude Code, Kiro, Codex, cualquiera que hable MCP), lo corregís vos con el
mouse, y el mismo dibujo sale como:

- un **croquis** de Excalidraw (`.excalidraw`), a mano, para pensar;
- un **plano** de draw.io (`.drawio`), prolijo, para que dure;
- una **pizarra** de Confluence (whiteboard), que sale del plano;
- una imagen (`.png`) de cualquiera de las dos caras.

Corre en tu máquina. El taller no manda nada afuera, salvo lo que vos pongas en
Confluence o en Drive. (Lo que tu agente lee y dibuja pasa, como todo lo que
hace, por quien te da ese agente.)

## Cómo se dibuja

El agente no escribe el archivo de Excalidraw ni el de draw.io. Escribe un
**trazo**: un texto corto, una orden por renglón, con piezas que tienen nombre.

    grupo casa: "Casa (red privada)"
    grupo servidor: "Servidor (Linux)" en casa
    caja proxy: "Proxy" en servidor
    caja fotos: "fotos" en servidor
    caja laptop: "Laptop" forma persona
    flecha laptop -> proxy: "https"
    flecha proxy -> fotos
    nota idea: "todo privado" junto a proxy

El taller lo valida (si algo está mal vuelven todos los errores juntos, con su
renglón y cómo arreglarlo), le busca lugar a cada pieza, pone al día la cara y
le devuelve al agente **la imagen y una revisión**: piezas que se pisan, texto
que no entra, flechas que pasan por encima de otra pieza. Un agente no ve tu
pantalla; así ve lo que dibujó y lo arregla antes de mostrártelo.

Cada trazo es un cambio sobre lo que ya hay. Lo que ya estaba no se mueve, y lo
que moviste o dibujaste a mano se respeta. Las dos caras son el mismo dibujo:
lo que se dibuja en el croquis aparece en el plano y al revés. La guía entera
del trazo, la que lee el agente, es [`src/taller/trazo.md`](src/taller/trazo.md).

## Qué hace falta

- Linux. Está probado en Arch y en NixOS. En macOS debería andar (busca Chrome
  o Chromium en `/Applications`), pero no está probado. En Windows, con WSL.
- Python 3.12 o más nuevo y [uv](https://docs.astral.sh/uv/).
- Para armar los editores, una vez: [bun](https://bun.sh), `curl`, `unzip` y
  `sha256sum`.
- Chromium o Chrome, para las imágenes. Sin él se dibuja igual; lo único que
  falta es la imagen de vuelta. Si está en otro lado, `TALLER_CHROMIUM=/ruta`.

## Arrancar

    git clone https://github.com/BaldrVivaldelli/taller
    cd taller
    uv sync                    # las dependencias
    make editores              # arma Excalidraw y baja draw.io (una vez; unos 150 MB en editores/dist)
    uv run taller bolsillo     # el taller, en http://localhost:8095

La primera vez hace un token en `~/.config/taller/token`: es la llave de tu
taller. Para entrar a la página, en otra terminal:

    uv run taller enlace --sin-qr

Te da un link que se usa una vez por navegador (el token va después del `#`,
que el navegador no manda ni queda en logs) y deja una cookie. En
`http://localhost` esa cookie anda en Chrome y en Firefox; en Safari no.

Para que quede andando siempre, como servicio de usuario:

    uv tool install --editable .
    make bolsillo

## Conectar un agente

La puerta es MCP por HTTP (streamable HTTP en `/mcp`), con el token en un
header. En Claude Code:

    claude mcp add --scope user --transport http taller http://localhost:8095/mcp \
      --header "Authorization: Bearer $(cat ~/.config/taller/token)"

Cualquier otro cliente MCP se conecta igual: la URL y el header
`Authorization: Bearer <token>`. Después, en una sesión: «dibujame en el taller
cómo se hablan estos servicios». El agente lee `guia_de_dibujo` una vez y usa:

| Herramienta | Qué hace |
|---|---|
| `guia_de_dibujo` | el lenguaje del trazo, entero |
| `dibujos` | los dibujos que hay |
| `leer_dibujo` | una cara como trazo: los nombres, dónde está cada pieza, sus notas |
| `dibujar` | una puntada; devuelve la imagen y la revisión |
| `mirar` | la imagen de una cara, de nuevo |
| `anotar`, `resolver` | el cuaderno de un dibujo: pedidos para la próxima mano |
| `en_confluence` | pone (o saca) el dibujo como pizarra de Confluence |
| `en_drive` | pone (o saca) el plano en tu Google Drive |

## La página

- `/dibujos`: la mesa de dibujo, con cada dibujo colgado y «un dibujo nuevo».
- `/d/<nombre>`: **el editor**. Arriba las caras, abajo Excalidraw (el croquis)
  o draw.io (el plano) a pantalla completa. Se guarda solo mientras dibujás. Si
  un agente dibuja mientras lo tenés abierto, lo suyo aparece sin pisar lo
  tuyo.
- `/d/<nombre>/hilo`: la historia. Cada cambio es una **puntada** (quién, por
  qué y cuándo), con cómo quedaba, y los archivos para bajar.

## Las salidas

| Qué | Dónde |
|---|---|
| draw.io | `/d/<nombre>/<nombre>.drawio`, o «Bajar» en la historia |
| Excalidraw | `/d/<nombre>/<nombre>.excalidraw`, o «Bajar» en la historia |
| imagen | `/d/<nombre>/plano.png` y `/d/<nombre>/croquis.png` |
| pizarra de Confluence | la pestaña «Pizarra» del editor, o `en_confluence` |
| Google Drive | la página `/drive`, o `en_drive` |

**La pizarra de Confluence.** El permiso se da una vez, desde la terminal:

    uv run taller atlassian conectar

Abre el navegador, entrás a Atlassian y vuelve a `localhost`. Usa el servidor
MCP de Atlassian (`mcp.atlassian.com`), así que tu sitio tiene que tenerlo
habilitado. Después, la pestaña «Pizarra» muestra cómo va a quedar (con las
medidas y los colores que impone Confluence) y la pone en tu espacio personal
o debajo de la página que elijas. Cuando el plano cambia, el taller la
reescribe. Lo que se cambie en Confluence no vuelve, y si alguien la tocó allá
el taller no la pisa sin que digas «pisar».

**Google Drive.** Hace falta un cliente OAuth propio, creado en Google Cloud,
con un solo permiso (`drive.file`: el taller ve únicamente los archivos que él
crea). El id y el secreto se pegan en `/drive`. Cada dibujo «en Drive» es un
`.drawio` en la carpeta «Taller»; otros lo abren en app.diagrams.net y lo que
cambien vuelve al taller.

## Tu nombre y tu taller

El taller le dice a los agentes cómo te llamás y firma con tu nombre lo que
dibujás a mano. Cada cosa sale de una variable o de un archivo de una línea en
`~/.config/taller/`:

| Variable | Archivo | Qué es |
|---|---|---|
| `TALLER_NOMBRE` | `nombre` | cómo te llaman los agentes. Sin él, el nombre de tu cuenta. |
| `TALLER_URL` | `url` | tu taller, si no es el de esta máquina. Sin él, `http://localhost:8095`. |
| `TALLER_TOKEN` | `token` | la llave. `taller bolsillo` hace una la primera vez. |
| `TALLER_CHROMIUM` | | el Chromium del pintor, si no está en el `PATH`. |
| `TALLER_TRAMA` | | dónde está el lenguaje de las tramas, o `no` (ver «Las tramas»). |

Los datos quedan en `~/.local/share/taller/bolsillo` (otro lugar con `--raiz`).

## Un taller en casa, y el bolsillo

El taller también puede vivir en un servidor, para entrar desde el celular o
desde otra máquina:

    taller servir --raiz /var/lib/taller/datos --token-archivo /etc/taller-secrets/token \
      --url-publica https://taller.example.net

Escucha en `127.0.0.1:8095` y espera un proxy adelante que ponga el TLS (Caddy,
nginx). La puerta MCP acepta el `Host` de esa URL (y `localhost`) y ningún
otro. El token tiene que tener 24 caracteres o más. No lo expongas a internet
sin pensarlo: quien tiene el token tiene todo el taller. Una red privada (una
VPN) alcanza y sobra.

`make desplegar SERVIDOR=root@tu-servidor` es la receta para poner al día un
servidor que ya tiene eso armado: un usuario `taller` y un servicio de systemd
`taller` que corre `taller servir` desde `/var/lib/taller/codigo/taller`, con su
entorno de Python. Copia el código y los editores y reinicia el servicio; la
unidad no viene en el repo. Lo propio de tu máquina va en `local.mk`, que no se
sube.

Con un taller en casa, el de la laptop es su **bolsillo**: decile dónde está
casa (`~/.config/taller/url`, con el mismo token en las dos puntas) y
`taller bolsillo` sigue andando donde no llegás a tu red. Cada 3 minutos prueba
si llega. Cuando llega, lo que cambió en la laptop sube (si allá también
cambió, se juntan las dos manos: el croquis por elemento, el plano celda por
celda) y lo de casa baja. `/bolsillo` dice cómo fue la última vuelta y tiene
«Sincronizar ahora».

## La charla y la aguja

El panel de charla de cada dibujo le habla a un agente desde la página: «sumale
la base de datos», «armame las tarjetas de esto». Lo que conteste puede traer
un trazo (una puntada más, que se deshace desde la historia), una pregunta con
opciones, o acciones de afuera (crear una tarjeta de Jira, cambiar un acceso de
Confluence, compartir en Drive). Esas no las hace el agente: las propone, el
taller las revisa, te las muestra como un pedido de permiso y hace solo las que
marcás, con tus llaves. Nunca hay un «permitir siempre».

Del otro lado está la **aguja** (`taller aguja`, en la laptop), que toma cada
pedido y se lo pasa a un agente por Baldr (`baldr-router`, un enrutador de
agentes que todavía no está publicado). Al agente lo pide con un perfil de Kiro
llamado `taller-charla`, que no viene en el repo: lo arma quien instala la
aguja, con dos herramientas nada más (leer y escribir archivos) y la escritura
limitada a su carpeta de trabajo. De ese perfil depende que el agente no pueda
tocar otra cosa. Sin la aguja el panel queda mudo y todo lo demás anda igual:
conectar tu agente por MCP no la necesita.

## Las tramas

El taller tiene un segundo oficio, que es para el que nació: guardar **tramas**,
el texto de los fondos animados de un escritorio. La trama es el lenguaje, el
telar la teje en una GPU, el telón la muestra y el taller es donde se trabaja.
Esas tres piezas son proyectos aparte y todavía no están publicadas.

Sin el paquete `trama` el taller solo dibuja: no ofrece las herramientas de las
tramas ni sus páginas, y la portada es la mesa de dibujo. Si lo tenés, lo busca
donde diga `TALLER_TRAMA`, después entre los paquetes instalados, y después en
un checkout puesto al lado de este (`../trama`). `TALLER_TRAMA=no` lo apaga.

Con el lenguaje aparecen las herramientas `guia`, `vocabulario`, `listar`,
`leer`, `escribir`, `mostrar`, `adjuntar`, `reservar`, `tejer` y `ver`, la
vidriera (`/`), el hilo de cada trama (`/t/<nombre>`), la cola de la que el
telar viene a buscar trabajo, y la aguja de las tramas: una trama no se
adivina, se conversa (un encargo que se aprueba, tres bocetos para elegir,
rondas de escribir, tejer y mirar, con otro agente que juzga lo que se ve).

## Cómo está hecho

- **Puntadas.** Cada cambio guarda quién, por qué y cuándo, y lo que entra
  queda además por su sha256 en `objetos/`. Los guardados seguidos de la misma
  mano son una sola puntada que crece.
- **El pintor** (`pintar.py`): un Chromium sin pantalla, hablado por el
  protocolo de DevTools sobre un caño (sin puertos abiertos), que pinta con los
  mismos editores que se usan a mano. Corre con `--no-sandbox` (para andar
  como servicio, sin espacios de nombres de usuario) y carga una sola página,
  la del propio taller.
- **El espejo** (`espejo.py`): lleva lo que cambia en una cara a la otra, pieza
  por pieza. Lo que nace en el croquis va en letra de 20 px y pasa al plano en
  14; las cajas del plano están hechas a la medida de su letra.
- **Acomodar** (`acomodar.py`): un dibujo nuevo se arma por capas siguiendo las
  flechas; después, cada pieza nueva busca lugar cerca de la que se une, sin
  pisar nada ni quedar debajo de una flecha.
- **Los editores** (`editores/`): Excalidraw empaquetado con bun y un draw.io
  de versión fija (`drawio.lock`, verificado por sha256), servidos por el
  taller en `/editores/` sin token (son código público, no datos) y sin pedir
  nada afuera (CSP). El plano usa la interfaz «simple» de draw.io con una piel
  propia (`piel.js`, `piel.css`), sin tocar draw.io. Los paquetes de npm salen
  del registro público, nunca del que tenga configurado la máquina.
- **La entrada**: todo pide `Authorization: Bearer <token>` o la cookie de la
  página (HttpOnly, Secure, SameSite=strict, derivada del token), menos
  `/salud`, `/entrar` y los editores. Un POST desde otro origen no pasa.

## Las pruebas

    uv run pytest                    # todo lo que se pueda probar en esta máquina
    TALLER_TRAMA=no uv run pytest    # el taller que solo dibuja

Corren sin red ni GPU. La del pintor de verdad corre si hay Chromium y los
editores están armados; las de las tramas, si está su lenguaje.

## Licencia

[MIT](LICENSE).

Los editores no están en este repositorio: `make editores` los trae y los arma.
[Excalidraw](https://github.com/excalidraw/excalidraw) es MIT.
[draw.io](https://github.com/jgraph/drawio) es Apache 2.0, y sus juegos de
íconos y formas tienen condiciones propias (están en su `LICENSE`): leelas
antes de redistribuir `editores/dist`.
