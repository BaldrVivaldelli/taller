# El oficio: cómo se compone un telón que no sea el de siempre

Un telón es el fondo animado de un escritorio: una pantalla grande (2880x1800
a 120, OLED, por ejemplo) que se mira de reojo durante horas. No es un afiche ni un
salvapantallas. Esto es lo aprendido haciéndolos.

## El encargo manda

Antes de escribir, hay un encargo aprobado (ENCARGO.md). Cada ítem de «Lo que
se tiene que ver» tiene que **verse** en la vista (1280 de ancho), no estar
escrito en la trama. Después de tejer, otro agente mira los cuadros sin leer
tu trama y lo verifica punto por punto: lo que no se ve, no existe. Un
comentario que dice «la energía trepa como una hélice» sobre noventa puntitos
de 4 px no es una hélice.

## Lo que hace monótono a un telón

- Un gradiente oscuro, partículas chicas, una franja de luz y un texto
  centrado. Si la idea se puede describir así, es la de siempre: empezá de
  nuevo desde el pedido.
- Todo chico y en el medio: sin protagonista, el ojo no tiene dónde ir.
- La letra de siempre (URW Gothic, C059) por defecto. La letra es una voz:
  elegila por lo que tiene que decir (LETRAS.md dice cuáles hay).
- Capas que no se ven: partículas de menos de 4 px en el lienzo grande son
  textura, no protagonistas; una luz al 10 % no se nota. La revisión mide la
  presencia de cada capa y marca la que no se ve.
- Todo se mueve igual: misma velocidad, misma dirección, todo a la vez.

## Componer

- **Un protagonista**: lo más grande y lo más contrastado cuenta la historia.
  Si el pedido nombra algo (un taladro, un faro, una marca), ese algo ocupa
  pantalla: un tercio del lienzo o más, entero o **enorme y cortado** por un
  borde (sale del cuadro: energía).
- **Jerarquía clara**: saltos grandes de tamaño entre un nivel y otro; la
  jerarquía se ve antes de leer.
- **Espacio negativo**: el fondo de escritorio necesita aire donde van las
  ventanas; dejá zonas tranquilas.
- **Asimetría con intención**: el centro es quieto. Las diagonales son
  movimiento (Arnheim); lo que sube hacia la derecha se lee como crecer.
- **Profundidad**: lejos chico, lento y apagado; cerca grande, rápido y
  vivo. Dos o tres planos con velocidades distintas dan paralaje.
- **Pocas capas que se vean** valen más que muchas que no.

## Mover

- Todo en vueltas enteras (el loop cierra solo). Un período de 48 s con
  movimientos de 1 a 6 vueltas.
- Cada ley tiene un porqué: girar es un taladro o una espiral; subir es
  ascenso; respirar es vida; un impulso es empuje. Escribilo en un
  comentario al lado.
- Contraste de ritmos: algo lento y grande contra algo rápido y chico.
- Que no canse: un fondo se mira horas. Nada que parpadee rápido en grande.

## Color y letra

- Una paleta corta: un dominante, un segundo, un acento escaso.
- `mezcla: suma` o `pantalla` para luz, fuego, brillo y energía: se ven como
  luz y no como pintura.
- El texto se lee siempre (la revisión mide el contraste en el peor instante):
  claro sobre oscuro, sin gradientes ni brillos detrás de las letras.
- Un texto en un fondo es un titular: corto, grande, con su letra.

## Dibujar lo que falta

El vocabulario tiene formas de atmósfera (gradiente, partículas, luz, espiral,
rayos), letra e imagen. Lo que no está (un taladro, un cohete, una montaña, un
emblema) se dibuja: un SVG propio en la carpeta, con el nombre de la trama
adelante (`<trama>-taladro.svg`), declarado como adjunto. Reglas:

- formas planas y limpias (path, polygon, circle, rect, line, g, defs,
  linearGradient, radialGradient); sin `<image>`, `<script>`,
  `<foreignObject>` ni nada que apunte afuera del archivo;
- un `viewBox` y el dibujo ocupando la caja; el tamaño final lo da la trama;
- trazos (`stroke`, sin relleno) si lo vas a hacer aparecer con `se dibuja`;
- en la ronda siguiente ves cómo quedó: `<nombre>.png` al lado de cada SVG.

## Referencias ajenas

Cuando el pedido nombra una obra (un anime, una película, un juego) o una
marca que no es de quien la pide: buscala y entendé qué la hace reconocible a la
vista. Casi siempre es el **estilo**, cómo dibuja, más que sus temas: la
línea (contornos, grosor), las formas (filosas o redondas), el color (plano o
degradé, sombras duras, saturación), la composición (perspectiva, escala), la
manera de poner un texto y el ritmo. Traducilo con dibujos propios. Nunca
personajes, logos, emblemas, cuadros ni tipografías de la obra: el estilo sí,
la copia no. Innovar, no reciclar.

## Mezclar dos referencias

Una mezcla se reconoce cuando cada parte aporta su manera de verse, no solo
sus motivos. Una espiral y una grieta dibujadas con el estilo editorial de
una marca son la marca con dos dibujos más: la otra obra no aparece. Repartí
por dimensión (de una la línea y el color, de la otra el protagonista y la
letra, por ejemplo) y decilo en el encargo. Las reglas de una marca son para
sus piezas solas: en una mezcla, su identidad (el símbolo, sus colores) no
se toca, pero su estilo puede ceder ante el de la otra obra.
