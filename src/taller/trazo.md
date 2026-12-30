# El trazo: cómo se dibuja en el taller

Un dibujo del taller tiene dos caras:

- el **croquis**: Excalidraw, a mano, para pensar;
- el **plano**: draw.io, prolijo, para que dure.

No se escribe el archivo de ninguna de las dos. Se escribe un **trazo**: un texto corto, una orden por renglón, con piezas que tienen nombre. El taller lo valida, le da lugar a lo nuevo, pone al día la cara y te devuelve cómo quedó (la imagen y una revisión). Si algo está mal vuelven todos los errores juntos, con su renglón y cómo arreglarlo, y el dibujo queda como estaba.

```
grupo casa: "Casa (red privada)"
grupo servidor: "Servidor (Linux)" en casa
caja proxy: "Proxy" en servidor
caja fotos: "fotos" en servidor
caja laptop: "Laptop" forma persona
flecha laptop -> proxy: "https"
flecha proxy -> fotos
nota idea: "todo privado" junto a proxy
```

## Las órdenes

| Renglón | Qué hace |
|---|---|
| `caja NOMBRE: "Texto"` | una pieza. Si ya existe, se cambia lo que digas. |
| `grupo NOMBRE: "Texto"` | un contenedor (un rectángulo punteado con su nombre arriba). |
| `nota NOMBRE: "Texto"` | un papelito amarillo. |
| `flecha A -> B: "texto"` | una flecha de A a B; el texto es opcional. `A <-> B` va y viene. |
| `quitar NOMBRE` | saca la pieza (y sus flechas). Lo de adentro de un grupo quitado pasa al grupo de afuera. |
| `quitar A -> B` | saca la flecha entre A y B. |
| `dirección: abajo` | hacia dónde se acomoda el dibujo (`derecha`, que es la de siempre, o `abajo`). |
| `acomodar: todo` | vuelve a ubicar todo desde cero (lo que se movió a mano también). |

Después del texto de una pieza pueden ir, en cualquier orden:

- `forma caja | rombo | círculo | cilindro | nube | persona | texto` (solo cajas; en el croquis, cilindro va como caja y nube y persona como círculo, pero la forma se recuerda para el plano);
- `en GRUPO` (adentro de un grupo) o `afuera` (fuera de todo grupo);
- `color azul | verde | amarillo | naranja | rojo | violeta | rosa | gris` o `color #RRGGBB`;
- en las notas, `junto a PIEZA`;
- `vínculo https://…` (un link en la pieza, que se abre desde el croquis y el plano: la tarjeta de Jira de esa caja, por ejemplo) o `sin vínculo` (lo saca). Lo pone el taller cuando crea una tarjeta para una caja; si `leer_dibujo` muestra que una caja ya tiene vínculo, esa caja ya tiene su tarjeta.

Al final de una flecha puede ir `punteada` (o `llena`, para volverla normal).

## Nombres y textos

- Un nombre empieza con letra y sigue con letras, números, `-` o `_` (`fotos`, `panel-web`, `paso_2`). Es lo que se usa para unir con flechas y para cambiar la pieza después; no se ve en el dibujo.
- El texto va entre comillas dobles rectas. `\n` corta el renglón. `\"` es una comilla adentro del texto.
- Una pieza nueva necesita texto; para cambiar una que existe alcanza con lo que cambia: `caja fotos color verde`.
- Los renglones que empiezan con `#` son comentarios. El orden de los renglones no importa: una flecha puede nombrar una caja que se define más abajo.

## Cómo se acomoda

- Un dibujo nuevo se arma entero, por capas, siguiendo las flechas en la dirección del dibujo; cada grupo se arma con lo suyo adentro.
- Después, cada pieza nueva busca lugar cerca de la pieza con la que se une, adentro de su grupo, sin pisar nada ni quedar debajo de una flecha. El grupo crece si hace falta y corre a sus vecinos.
- **Lo que ya estaba no se mueve.** Si alguien movió algo a mano, queda donde lo dejó. Lo que dibujó a mano sin nombre también se respeta y se esquiva.

## Antes de dibujar

- `leer_dibujo` te da la cara como trazo (los nombres que hay), dónde está cada pieza y sus notas abiertas. Leelo antes de cambiar un dibujo que existe.
- Elegí la cara: un croquis para pensar algo en voz alta, un plano para algo que tiene que durar (una arquitectura, un flujo que se va a mostrar). Cada cara tiene su propio dibujo; escribir en una no cambia la otra.
- `dibujar` devuelve la imagen y la revisión: si dice que algo se pisa, que un texto no entra o que una flecha pasa por encima de otra pieza, arreglalo con otra puntada (otra forma, otro grupo, `acomodar: todo`) antes de mostrarlo.
- Siempre con tu nombre de autor y una nota corta de por qué. Hablá en castellano rioplatense, con vos.
