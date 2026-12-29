# Guía de diseño — SnapBudget (gastos-tarjetas)

Convenciones de UI para que la app crezca con un estilo consistente. **Todo
agregado nuevo de UI debe seguir esto.** Si algo no encaja, primero se actualiza
esta guía y después se implementa (no al revés).

## Regla de oro: no hay controles nuevos sin validación (OBLIGATORIA)
- **Solo se usan controles y estilos que ya están en el catálogo de abajo.**
- Si algo no se puede resolver con ellos, **antes de implementarlo hay que
  mostrárselo al usuario** (captura o maqueta, y por qué no alcanza lo existente)
  y esperar su validación. Recién ahí se agrega al catálogo y se programa.
- Vale también para variantes: otro alto, otro color, otra forma u otra
  disposición de un control existente.

## Catálogo de controles
Alto táctil = alto mínimo en celular (`--tap` = 44px). Letra según "Tipografía".

| Control | Clase / función | Uso | Alto táctil | Letra |
|---|---|---|---|---|
| Botón | `.btn` | formularios y diálogos | 44 | md |
| Botón chico | `.btn.btn-sm` (y todo `.btn` en barras y encabezados) | barras, filas | 44 | sm |
| Principal / destructivo / pagado | `.btn-primary` / `.btn-danger` / `.btn-pagado` | color de un botón | como su base | |
| Botón de archivo | `label.btn` + `input[type=file]` oculto | Importar | 44 | como su base |
| Fuente en la grilla | `_fuenteCelda(g)` → `.fte-fila` > `.fte-ico` (22, radio 6: ícono propio, emoji o inicial sobre el color de la cuenta; nombre en `title`) | columna Fuente de Movimientos (escritorio e iPad) y, en celular, al principio del segundo renglón de la fila (18 px); transferencias/pagos de tarjeta: `.fte-ico` → `.fte-flecha` → `.fte-ico`; la descripción conserva el texto del banco | 22 | sm |
| Icono en fila | `.btn.btn-action` | ✓ ✕ en tablas; en la grilla de Movimientos (escritorio, solo lectura) ✎ ✂ ✕ como `svg` del set propio (`_GLIFO_EDITAR/_DIV/_BORRAR`), sin caja, todos iguales, ✕ rojo solo al apuntar; un clic en la fila abre el panel (<1100px queda solo ✎) | 32 (toque 44) | sm |
| Acción aparte | `.btn-aparte` | borrar/deshacer en pie de panel | 44 | sm |
| Acción de Pagos | `.btn.pago-action` | tabla de Pagos | 44 | sm |
| Menú de fila ⋯ | `.btn.pago-action.pago-more` (`.pa-icon` "⋯", sin texto) | al lado de la acción primaria de la fila; mismo alto que ella (26 escritorio, cuadrado de 44 en táctil) | 44 | sm |
| Control segmentado | `.gtabs[role=tablist]` > `.gtab[role=tab]` (solo texto) | secciones de Gastos; base de la tarjeta de Hoy (Presupuesto | Ingresos, `.hoy-base`, se recuerda en `ui_prefs.hoy_base`; en la misma fila `.hoy-hero-ctrl` van las ← → `.chart-ctrl-btn` de meses anteriores, como en la tarjeta del día); pista gris `--c-fill` radio 9, opciones del mismo ancho, la elegida en pastilla `--c-surface` con sombra (`aria-selected`); a todo el ancho en celular, al ancho de los textos en iPad/escritorio | 32 | 13 |
| Secciones de Config | `nav.cfg-tabs` > `.cfg-tab` (`.cfg-ico.ico-<color>` cuadrito de color con símbolo de línea blanco, como Ajustes del iPhone + `.tab-text`), grupos separados por `.cfg-nav-sep` | lista al costado desde 700px; en celular es la portada de Config y cada sección la reemplaza con "‹ Config" (`.cfg-volver`) | 44 | md |
| Barra de solapas abajo (celular) | `.tabs` fija abajo + `.tab-glyph` (ícono de línea) + `#tab-mas` | navegación principal en ≤640px | 44 | xs |
| Navegación a la izquierda | `.tabs` en columna + `.tab-glyph` | tira de íconos en 641–1023px, barra lateral en ≥1024px | 56 / 44 | xs / md |
| Hoja inferior | `_abrirHoja(id, título, items, origen)` → `.hoja` / `.hoja-item` | elegir entre pocas opciones en celular ("Más") | 44 | md |
| Título de pantalla | `header.pantalla-cab` > `h2.pantalla-titulo` | arriba de cada pantalla principal (Hoy, Gráficos, Gastos, Pagos, Presupuesto, Config); 2rem en escritorio, 34 en táctil; tapado por la barra, la barra muestra el nombre (`.navbar.con-pantalla`, `_navPantalla`) | — | 34 |
| Info ⓘ | `button.info-btn` con `aria-controls` → `.info-texto[hidden]` | al lado de un título: abre/cierra en el lugar la explicación de la pantalla o sección (Presupuesto, Pagos manuales) en vez de dejarla siempre a la vista | 28 (toque 44) | md |
| Info ⓘ en fila | el mismo `button.info-btn`, puesto por `_infoFilas` (app.js) junto a `.cfg-fila-nombre`, que despliega el `.cfg-fila-desc` de esa fila | filas de Config cuya explicación pasa de 80 caracteres (`_INFO_FILA_MAX`); las cortas quedan visibles como texto gris (estilo Ajustes de iOS). Los errores (`.od-error`) nunca se esconden. Se aplica solo, a lo que aparezca en `#tab-config` | 28 (toque 44) | md |
| Mantener apretado | clase `.al-mantener` (core.js dispara su `dblclick` a los ½ s y se come el toque siguiente) | en táctil, lo que en escritorio es doble clic: renombrar un chip de categoría, editar una palabra clave o un chip de una lista de Config | — | — |
| Campo | `input`, `select`, `textarea` | formularios y filtros | 44 | md |
| Campo compacto | dentro de `td` o fila de edición | tablas (escritorio) | 38–44 | sm (celular md) |
| Texto editable en tabla | descripción (`.desc-display`, subrayado de puntos al pasar el mouse, clic para editar); categoría y persona en Movimientos (`.cat-input`, `.usuario-select`) y monto y moneda en Presupuesto (`.presup-input`, `.presup-moneda-sel`): sin marco ni fondo (los menús, también sin flecha; el lugar de la flecha queda reservado), el marco (`--c-border-strong`) aparece al pasar el mouse **por la celda** (no por la fila), al editar o con cambios sin guardar | filas existentes de Movimientos y Presupuesto en escritorio con mouse; la fila de alta y el táctil muestran el campo con marco | 38 | sm |
| Acciones del movimiento | `.gp-acciones` > `.gp-accion` (+ `.peligro`): filas agrupadas (radio, fondo `--c-surface-2`, 44 de alto, texto azul; Borrar rojo) | final del panel de un movimiento: «✂ Dividir en partes», «🗑 Borrar movimiento»; el pie del panel queda solo con Cancelar y Guardar del mismo ancho | 44 | md |
| Casilla | `input[type=checkbox]` dentro de un `label` | opciones | 24 (fila 44) | |
| Chip de filtro | `.cat-chip` (`.active`) | elegir categorías | 32 | sm |
| Chip rápido | `.cat-chip` en `.gm-chips` (`#gm-chip-mes`, `#gm-chip-gastos`, `#gm-chip-sincat`) | filtros de un toque arriba de Movimientos (celular) | 32 | sm |
| Buscador fijo | `.gm-buscar` > `#gm-q` (espeja `#filter-desc`) | buscar comercio o categoría en Movimientos (celular) | 44 | md |
| Encabezado de día | `_filaDia()` → `tr.gm-dia` (+ `.gm-dia-total`) | "Hoy", "Ayer · lun 7", "Sáb 5 dic" con subtotal de egresos; en escritorio ocupa todas las columnas, en mayúsculas chicas | no se toca | sm (escritorio xs) |
| Acciones al deslizar | `.gm-acciones` (`.gm-acc-cat`, `.gm-acc-div`) detrás de `.gm-frente` | deslizar una fila a la izquierda: Categoría / Dividir | 44 | xs |
| Categorías frecuentes | `.gp-cats` > `.gp-cat-btn` (con `.cat-tile`) | grilla de 4 en el panel de edición | 44 | xs |
| Emoji de categoría | `.cat-emoji-inp` dentro de `.cat-emoji-cell` (con cuadrito de muestra) | columna Ícono de Config → Categorías; guarda un solo carácter (`_primerGrafema`); el gris es la sugerencia (`_sugerirEmoji`) | 44 | lg |
| Interruptor | `input[type=checkbox].switch[role=switch]`, **texto a la izquierda y el interruptor a la derecha** | todo sí/no: filas de Config, "Mostrar todos", "Monto = último pagado", "Activa" de scrapers y cuentas, "Solo egresos" de reglas, "No cuenta en mi flujo" del panel de un movimiento, "Auto (30s)" del log. Las casillas quedan solo para elegir varios de una lista o filas de una tabla | 30 (fila 44) | sm |
| Etiqueta editable | `.tag` + `.tag-x`, campo `.tag-input` | keywords; y las listas de Config: `textarea[data-chips]` oculto se dibuja como `.chips-editor` (Enter agrega, × quita, doble clic o mantener apretado edita en el lugar con `.tag-edit-input`) | 32 | sm |
| Valor automático corregible | `.cfg-fila` con el valor en un campo de `.cfg-valor` (p. ej. `input[type=date]`); la descripción dice de dónde salió («entró el sueldo», «día hábil», «a mano»); al cambiarlo queda «a mano» y aparece al lado `.btn.btn-sm.simbolo-solo` ↺ para volver a automático | Config → Pagos y período → Períodos (cuándo empieza cada período); los de hace más de un año, en `.cfg-plegable` «Anteriores (N)» | 44 | sm |
| Clic en un gráfico | `onClick: _clicGrafico(el => _verDelGrafico(base, punto, etiqueta))` (tooltip con `footer: _TIP_VER`) | **todos** los gráficos de Gráficos (menos el Forecast, que es futuro): tocar una barra, porción o punto abre Movimientos con los movimientos que lo forman (`/api/stats/ids`, mismo filtro y misma cuenta que el gráfico) y la etiqueta «de X · rango» en el resumen; el clic no filtra el resto de los gráficos (para eso están los filtros de arriba) | — | — |
| Estado | `.estado-chip` (`estado-ok`, `estado-pend`, `estado-warn`, `estado-vencido`) | pagado / pendiente / ritmo de gasto | no se toca | xs |
| Cuenta | ícono `.fte-ico` (`_fuenteIco` / `_fuenteCelda` / `_fuenteBadge(fuente, archivoOrigen)`; ya no `.badge` con texto) | cuenta de un movimiento; en la tabla de Movimientos (escritorio) lleva adentro, a la izquierda del nombre, el ícono de origen `.badge-origen` (SVG 13px, color del texto): nube con flecha = bajado del banco (scraper), hoja = resumen, lápiz = a mano; la explicación va en `title`/`aria-label`. En la lista del celular el origen sigue como `.origen-icon` | no se toca | xs |
| Diálogo / panel | `.modal-overlay` > `.modal-box` (header, body, footer) | editar, dividir, crear | | |
| Panel genérico | `_abrirPanel(id, título, cuerpo, acciones, origen)` → `.panel-hoja` > `.gp-box` (✕ arriba, `.gp-body`, `.gp-footer`); campos con `_campoPanel(texto, control)` e interruptores con `_switchPanel(texto, prendido)` | editar o crear una fila en celular (Categorías, Presupuesto); centrado en escritorio, hoja inferior en celular; el foco va a la caja, no a un campo (no abre el teclado) | 44 | sm / md |
| Más acciones (celular) | `.btn.solo-celular` "⋯ Más" → `_abrirHoja` | acciones secundarias de una barra (importar, exportar, reaplicar…) que en celular se esconden | 44 | sm |
| Quitar en fila | `.btn.btn-action.btn-quitar` (con `aria-label`) | borrar una fila de tabla en escritorio; rojo solo al pasar o enfocar | 44 | sm |
| Mensaje de estado | `_msgTipo(el, "ok"/"err"/"")` → `.u-msg-ok` / `.u-msg-err` / `.u-msg` | resultado de una acción junto al botón; nunca `style.color` | | sm |
| Campos de panel | `.gp-body label` | etiqueta arriba, campo a todo el ancho | 44 | sm / md |
| Aviso y confirmación | `showToast(msg, tipo, ms, {acciones, reintentar, titulo})`, `errorCampo(campo, msg)`, `showConfirm`, `showLearnPrompt` | **Salió bien / aviso** (`ok`, `warn`, `info`): cápsula abajo que se va sola, con «Deshacer» cuando la acción se puede revertir. **Falló algo** (`err`): alerta que hay que cerrar; «Reintentar» si se puede repetir. **Dato que falta o está mal:** `errorCampo`, debajo del campo, nunca un aviso. Pedir un dato usa el panel (`_abrirPanel` + `_campoPanel`) | 44 | md |
| Tabla / lista | `table.stack`, `_listRow` | ver "Tablas y listas" | | |
| Fila de alta | `.fila-nueva` | alta en escritorio | | sm |
| Lista + detalle | `.cuentas-md` > `.cuentas-lista` (`.cuenta-fila` > `.cf-abrir`) + `.cuentas-detalle` | Config → Cuentas: lista a la izquierda y detalle al lado desde 1200px; más angosto el detalle reemplaza a la lista y "← Cuentas" vuelve | 44 | |
| Modo ordenar | botón "↕ Ordenar" ↔ "✓ Listo"; `.ordenando` muestra ▲▼ (`.cuenta-move-btn`) por fila y desactiva abrir | listas que se reordenan a mano (Cuentas) | 36 | |
| Tarjeta plegable | `.hs-card` (`data-hs`; `data-hs-default="collapsed"` = arranca cerrada) | Hoy (Cuentas, Tarjetas, Para categorizar); recuerda abierta/cerrada por tarjeta | 44 | |
| Navegador en vivo | `details.scraper-log-details#visor-<banco>` > `.scraper-visor-wrap` (iframe a `/visor/<banco>?embed=1`) + `.scraper-visor-pie` con `.btn.btn-sm` "↗ Pantalla completa"; chip `estado-chip estado-warn` "Pide verificación" | panel del scraper con "Chrome local abierto aparte"; visible solo mientras corre (`_visorVigilar`), se abre sola si pide captcha o código | 44 | sm |
| Tarjeta de Hoy | `.hoy-card` (+ `.hoy-card-head`, `.hoy-card-title`, `.hoy-card-meta`) | bloques fijos de la solapa Hoy | | sm |
| Fila de árbol de categorías | `_arbolNombre({nombre, padre, hijo, tile, sub, redibujar})` → `.arbol-nombre` (`button.arbol-plegar` "›" que gira, `.cat-tile`, `.arbol-txt`); hijas `.is-hijo` sangradas; plegado compartido (`_arbolPlegadas`, localStorage `arbol-plegadas`) | primera columna de Config → Categorías y de Presupuesto (escritorio/iPad): mismo árbol, distintas columnas. En Categorías la fila abre `_panelCategoria`; en Presupuesto el monto se edita en el lugar con la misma letra que los fijos | 44 | md |
| Tabla anual del presupuesto | `.pa-tabla` > `.pa-celda` (`.pa-gasto` arriba: verde si se gastó menos, rojo si se pasó, sin verde en el mes en curso; `.pa-presup` abajo, mismo tamaño, con línea y color `--color-presup`); montos abreviados con `_fmtKM` (1,96M · 350K); mes del encabezado `.pa-mes` abre la vista Mes; bajo el total y en su mismo bloque, filas bajas `.pa-saldo` (Ingresos, Saldo). Con menos de 800px van dos tablas (Ene–Jun y Jul–Dic): nunca se comprimen las columnas | Presupuesto → Año en escritorio y iPad; toda la celda es el botón (44 de alto) | 44 | sm / xs |
| Gráfico de meses | `.pa-grafico` (barra = gastado, roja si se pasó; `.pa-linea` = presupuesto) | arriba de la tabla anual | no se toca | xs |
| Mini diálogo de celda | `.modal-box.pa-panel`: ✕ arriba, campo y moneda, tira `.pa-tira` de doce meses (el elegido fuerte, los que cambian con «Desde» suaves) y dos botones iguales «📅 Solo mar» · «⏭ Desde mar» (`.pa-pie`) | editar una celda de la tabla anual (no en celular) | 44 | md |
| Mini barras | `.pa-mini` (una por mes) | Presupuesto → Año → Categorías en celular (solo lectura) | no se toca | — |
| Cuadrito de categoría | `_catTile(categoria)` → `.cat-tile` (+ `.cat-tile-emoji` si la categoría tiene emoji: Noto Emoji monocromático, del color del cuadrito; si no, la inicial) | a la izquierda de una fila de lista (`_listRow(…, lead)`); en la tabla de Gastos de escritorio, chico, junto al campo de categoría (`.col-cat-wrap`) y se actualiza al guardar | no se toca | sm |
| Barra de ritmo | `.hoy-barra` (`.hoy-barra-gasto` + marca `.hoy-barra-hoy`) | % gastado vs. % del período | no se toca | xs |
| Ver más | `.hoy-mas` | "Y N más →" al pie de una tarjeta de Hoy | 44 | sm |
| Archivo guardado en fila | `.cfg-fila` con `.btn.btn-sm`: «Ver», ⬇ y 🗑 `.btn-danger` | resúmenes en Config → Importación: dentro del grupo «Resúmenes PDF», una fila `.od-det` por cuenta (nombre, cantidad, ›; las archivadas al final) que despliega sus resúmenes en `.od-lista` con sangría | 32 | md |
| Fila de ajuste | `.cfg-grupo` > `.cfg-fila` (`.cfg-fila-nombre`, `.cfg-fila-desc`, valor en `.cfg-valor` + `.cfg-unidad`, o `.switch`); `.cfg-fila-lista` para listas; título `.cfg-grupo-tit`, nota `.cfg-grupo-pie` | todos los ajustes de Config; colores con `.ui-color-row` dentro de `.cfg-grupo-colores` | 44 | md |
| Estado vacío | `_emptyState` / `_setEmptyRow` | listas sin datos | | sm |
| Volver arriba | `#btn-scroll-top` | listas largas | 36 | lg |

**Color de texto:** los botones heredan el color del texto (`button { color: inherit }`);
nunca el azul por defecto de iOS.

## Botones

### Estilo iOS (desde 1.2.175)
- Todo botón con caja es **relleno tenue sin borde** (iOS "bordered"): `--c-fill`
  (gris translúcido, sirve en claro y oscuro), radio `--r-md` (8). Sin bordes grises.
  Mismo estilo para `.chart-ctrl-btn`, `.chart-toggle-btn`, `.btn-copy-log`,
  `.btn-refresh-movs`, `.cuenta-move-btn`, `.tw-sug-btn-ign`.
- **Tamaño en táctil** (`pointer: coarse` o ≤640px): se ven de `--btn-h` (32) con letra
  de 15px; un `::before` invisible lleva la zona de toque a 44 (Apple pide 44×44 de
  toque, no de botón visible). Íconos solos: cuadrados de 32. La ✕ de los paneles
  (`.modal-close`) es un círculo gris de 30. El bloque va al final de `style.css`.
- Escritorio: tamaños de siempre (chico 26, normal ~34).
- Si un botón está en una barra flex con algo de 44 (un interruptor con su label),
  la barra lleva `align-items: center` para que el botón no se estire.
- Botones de texto sin caja (`.hoy-mas`, `.hs-collapse`, `.hs-zero-toggle`,
  `.btn-aparte`) son filas de 44: el "plain" de iOS.

### Clases base (CSS en `static/style.css`)
- `.btn` — botón base.
- `.btn-primary` — acción principal (azul). Uno por grupo/fila.
- `.btn-danger` — acción destructiva (rojo): borrar, etc.
- `.btn-pagado` — relleno verde tenue, marcar pagado.
- `.btn-sm` — variante chica (barras de herramientas).
- `.pago-action` — botones de acción de la tabla de Pagos (icono+texto).

### Texto + emoji
Todo botón de acción lleva **emoji + texto**, en ese orden: `💾 Guardar`.

- **Excepción — botones `+` / `×` / `✕`**: los de "agregar" (`+ Movimiento`,
  `+ Chart`…) y cierre/cancelar inline (`×`, `✕`) quedan **icono-solo**, no se les
  agrega texto ni se tocan.
- Si el texto del botón se **reescribe desde JS** (`btn.textContent = …`,
  estados tipo "Aplicando…", toggles "Ver/Cerrar"), el emoji debe ir **también**
  en esas asignaciones del JS, no solo en el HTML. Si no, se pierde al primer uso.

### Vocabulario de emojis (oficial — reusar estos, no inventar)
| Acción | Emoji | | Acción | Emoji |
|---|---|---|---|---|
| Guardar | 💾 | | Cancelar | ❌ |
| Agregar / Nueva | ➕ | | Borrar | 🗑 |
| Recargar / Actualizar | ↺ | | Exportar / descargar | ⬇ |
| Restablecer (a default) | ↩ | | Reaplicar / reprocesar | 🔄 |
| Buscar | 🔍 | | Categorizar / etiquetar | 🏷️ |
| Probar / ejecutar | ▶ | | Confirmar | ✓ |
| Ver / mostrar (keywords) | 🔑 | | Transferencia | ⇄ |
| Activar notificaciones | 🔔 | | Desactivar notif. | 🔕 |
| Limpiar / resetear | 🧹 | | Movimientos | 🧾 |
| Pagado | ✓ | | Finalizar | ■ |
| Solo este mes | 📅 | | Desde este mes | ⏭ |
| Editar | ✎ | | Reabrir | ↺ |
| Dividir en partes | ✂ | | | |

**Desde 2.0.17 los emojis a color no se ven:** se sigue escribiendo el vocabulario
(«💾 Guardar») y `_simbolizar` (core.js) cambia el emoji del principio de cada botón
por un símbolo de línea (`svg.simbolo`, tabla `_SIMBOLOS`) del color del texto. Un emoji
nuevo del vocabulario necesita su símbolo en `_SIMBOLOS`; si no, se ve a color.

**Desde 2.0.51 (set de íconos propios, maqueta `mockups/iconos-propios.html`):** el
trazo de cada símbolo es el del set aprobado (constantes `ICONO_*` de core.js) y la
sustitución alcanza también a:
- los **botones de solo ícono** (✕ ✂ ✎ ↺ ⇄ ↗…): el símbolo va solo (`.simbolo-solo`) y el
  botón conserva su `aria-label`/`title` o recibe uno por defecto (`_NOMBRE_ICONO`);
- el **resto del texto** (avisos, ayudas, títulos, enlaces como «⚙ Admin»), con la pasada
  `_simbolizarTextos`, que solo toca el vocabulario de acciones (`_ICONOS_TEXTO`).
  Los emojis de categoría y el contenido del usuario no se tocan (`.cat-tile`,
  `.cat-emoji-inp`, `[data-sin-simbolo]`).
Los glifos de texto ✓ ✗ → ← ▾ ▸ quedan como están.

## Toggles de display (icono / texto / ambos)
Patrón: el label se parte en dos `<span>` con clases propias, y una clase en
`<body>` oculta una u otra.

- **Solapas principales**: `.tab-glyph` / `.tab-text` + `body.tab-mode-icons` /
  `body.tab-mode-text`. Pref: `ui_prefs.tab_icon_mode`. Aplica a la navegación de la
  izquierda; la barra de abajo del celular lleva siempre ícono y texto. Las
  sub-solapas (Gastos, Config) son solo texto, no tienen modo ícono.
- Los botones de acción de Pagos (`.pa-icon` + `.pa-text`) van siempre con ícono y
  texto; su ajuste se quitó en 1.2.164.

## Navegación: un solo diseño que se angosta
Las mismas `.tab` (ícono de línea `.tab-glyph` + nombre, nunca emoji) en tres anchos.
Ninguna ocupa alto arriba: las barras fijas se pegan debajo de `--navbar-h`, sin más.

| Ancho | Dónde | Cómo |
|---|---|---|
| ≤ 640px (celular) | barra fija abajo | ver "Barra de solapas abajo" |
| 641–1023px (iPad, ventana angosta) | tira de íconos a la izquierda (`--nav-w` 5rem) | ícono arriba y nombre chico abajo ("Presup") |
| ≥ 1024px (escritorio) | barra lateral (`--nav-w` 13.5rem) | ícono y nombre en línea; "solo íconos" la deja como tira |

- `.container` es una grilla: navegación + contenido. Orden: Hoy · Gastos · Pagos ·
  Presupuesto · Gráficos · Config.
- La solapa activa es una tarjeta de superficie con borde fino; las demás, texto gris
  con fondo al pasar el puntero. Flechas ↑↓ (y ←→) recorren las solapas.
- **Hoy** desde 641px: título "Hoy" y "+ Movimiento" arriba, tarjetas sueltas sobre el
  fondo; en dos columnas desde 900px (la de la derecha, 17.5rem como mínimo).
- Una tarjeta que puede caer en la columna angosta acomoda su contenido con
  `@container` si hace falta.
- **Para pagar** es la única lista de vencimientos de Hoy: 3 a la vista, "Y N más ▾" la
  abre ahí mismo (hasta el horizonte de Config → Interfaz) y abierta ofrece
  "Ver menos ▴" y "Ver en Pagos →". Tocar un pago manual abre una hoja (`_abrirHoja`) con
  "⏳ Pagado, a confirmar", "✓ Pagado" y "Ver en Pagos →" (si ya está a confirmar: "✓ Pagado"
  y "↺ Volver a pendiente"). Los "a confirmar" siguen en la lista con el chip amarillo
  `.estado-informado` en lugar de la fecha en rojo y la fila `.hoy-pagar-informado`.
  El aviso push de un pago abre esa misma hoja (`/?pago=ID` → `_abrirOpcionesPago`).
- **Número en el ícono** (`_ponerBadge`): pagos y tarjetas de "Para pagar" sin pagar dentro
  de los días de Config → Avisos; los "a confirmar" no cuentan. Lo cuenta siempre el
  servidor (`contar_pagos_pendientes`).

## Barra de solapas abajo (celular, ≤640px)
- Cinco lugares: **Hoy · Gastos · Pagos · Presup · Más**. Las solapas con `.tab-en-mas`
  (Gráficos, Config) no van en la barra: se abren desde la hoja de **Más**, que queda
  marcado mientras una de ellas está abierta.
- Íconos de línea (`.tab-glyph`, SVG de trazo, `currentColor`): gris atenuado, y el
  acento con texto en negrita en la solapa activa. Siempre ícono y texto.
- Todo lo fijo abajo se corre `var(--tabbar-h) + env(safe-area-inset-bottom)` (el
  cuerpo de la página y `#btn-scroll-top`). Los diálogos y hojas van por encima de la barra.
- Una solapa nueva: su `.tab` con `.tab-glyph` + `.tab-text`; si no entra en la barra,
  `.tab-en-mas`.

> **Pendiente (estructural):** unificar TODOS los botones de acción bajo una
> convención global `.btn-icon` / `.btn-text` + `body.btns-icons|text` con su
> propio toggle. Hoy la mayoría tiene el emoji inline (un solo nodo de texto), no
> en spans → no responden a ningún toggle. Migrar a spans es el trabajo de esa
> tanda. Hasta entonces, los emojis nuevos van inline siguiendo el vocabulario.

## Chips de estado del scraper (borde derecho de color)
En los chips de saldo/vencimiento (`_scraperStatusColor` en `app.js`):
- 🟢 verde (`scrape-ok`) — último scrape OK dentro de la ventana.
- 🟡 amarillo (`scrape-warn`) — atrasado / nunca corrió OK.
- 🔴 rojo (`scrape-err`) — último scrape falló / sesión expirada.
- 🔵 azul pulsante (`scrape-run`) — corriendo ahora (auto-refresh hasta terminar).

En las tarjetas Cuentas y Tarjetas de Hoy la barra es la misma en las dos: 4px en el
borde derecho de la **fila entera** (`.saldo-chip` / `.venc-chipwrap`, vía `:has(> .scrape-…)`),
recta y de alto completo, con el ↺ a su izquierda y a .5rem de ella. Las filas sin
scraper reservan ese lugar (borde transparente), así el ↺ cae en la misma columna en todas. La clase `scrape-…` sigue en el botón
o el chip; dentro de `.hs-card` ese elemento no lleva borde.

## Refresh manual sobre un chip (icono-solo, esquina superior)
Cuando una acción puntual (forzar un scraper) necesita vivir sobre un chip que
ya es clickeable para otra cosa (ej. la tarjeta abre el resumen), no
se anida un `<button>` dentro de otro botón. En vez de eso:
- El contenedor del chip (`.saldo-chip`) es `position: relative`.
- El botón de acción (`.saldo-chip-refresh`, icono ↺ solo — ver vocabulario de
  emojis) es un `<button>` hermano, `position: absolute` en la esquina superior
  derecha, con `onclick="event.stopPropagation();…"` para no disparar el click
  del chip de abajo.
- Mientras corre, la clase `.running` lo pone en azul (`#2563eb`, mismo color
  que `scrape-run`) y gira el icono (`@keyframes …-refresh-spin`) en vez de
  cambiar texto — no hay espacio para texto en un icono-solo de 20px.
Aplica a cuentas AUTO con `scraper_instance_id` asignado (`saldo-chip` en el
widget de saldos); manual no aplica, su saldo sale de movimientos, no de scraper.
En la tarjeta Cuentas de Hoy el ↺ es un círculo de 32px (ancho = alto, para que
al girar no se vea un óvalo) y el ícono es un SVG (`_REFRESH_SVG`), no el caracter
↺, para que gire sobre su centro y la fila tiene dos botones sin caja dentro de
`.saldo-chip-btn` (que ahí es un `div`).

**Toques en Cuentas y Tarjetas (la misma regla en las dos):** el **monto** (ARS o
USD) lleva a Movimientos en esa moneda: en Cuentas filtrado por la cuenta (`_verCuenta`), en Tarjetas
solo los movimientos que forman ese monto, resumen o período abierto (`_verTarjeta`) y el **nombre**
abre su panel: la edición del saldo en Cuentas (`toggleSaldoEdit`), el resumen en
Tarjetas (`toggleVencDetail`; ahí abre también el resto de la tarjeta). El
`.venc-chip` es un `div` con botones adentro (`.venc-chip-name`, `.venc-ver`).

## Colores
Variables CSS en `:root` (configurables en Config → UI): `--color-ars`,
`--color-usd`, `--color-rg5617`, `--color-accent`, `--color-cat-parent`,
`--color-cat-child`, `--color-presup`. Usar las variables, no hex sueltos, para montos/categorías.

**Presupuesto:** todo monto presupuestado que se muestre (texto, línea o barra) usa
`--color-presup`; en texto, clase `.monto-presup` o `_detPresup()`.

**Color por moneda:** cuando pesos y dólares (o montos de un mismo bloque) se ven
cerca unos de otros (resúmenes, encabezados, totales, tarjetas), se respetan
siempre `--color-ars` y `--color-usd`; la urgencia o el estado se comunican con
fondo, borde o chip, no recoloreando el monto. Excepción: listas de datos
(tablas y listados de movimientos o vencimientos), donde el monto puede ir en el
color del texto. Un saldo negativo en Cuentas sigue en rojo.

## Íconos de categoría (emoji monocromático)
- Cada categoría puede tener un emoji (`categorias.emoji`, `/api/categorias/emojis` →
  `_catEmoji`). Se dibuja con **Noto Emoji** (fuente local en `static/fonts/noto-emoji/`,
  partida por rangos: solo se bajan los pedazos que se usan), en un solo color: el del
  cuadrito. No usar emoji a color en los cuadritos.
- Sin emoji, el cuadrito muestra la inicial. "🏷️ Sugerir íconos" completa solo las
  categorías vacías según el nombre; nunca pisa uno elegido.

## Fechas y horas
- Se **guardan en UTC** en la DB.
- Se **muestran en la zona horaria del browser**: usar `_fmtTs()` (fecha+hora
  corta) o `_fmtLogTs()` (log, con segundos). Nunca renderizar el timestamp crudo.

## Refresco de datos
Tras cualquier mutación amplia (importación, scraper, ABM categorías, alta/baja de
movimientos, reglas), llamar `refreshAfterDataChange()` — no listar `load*()` a
mano (se olvida alguno). Excepción: edición de una sola celda de la grilla →
refrescar solo gráficos (no `loadGastos`, perdería ediciones en curso).

## Detalle de cuenta (Config → Cuentas)
Estilo Ajustes de iOS, como el resto de Config: `.cd-ajustes` con grupos `.cfg-grupo`
(Datos, Apariencia, Transferencias, Saldo, Origen de los movimientos), **guardado al
cambiar** con `data-autosave="saveCuentaCampos"` (un solo PUT; no hay «Guardar»).
- **Ícono:** fila «Ícono» → hoja `_cuentaIconoAbrir` (`_abrirPanel`): vista previa, control
  segmentado Emoji | Imagen | Del sitio y fila roja «Quitar ícono»; «Listo» guarda.
- **Color:** `.ui-color-row`. **Palabras del banco:** chips (`textarea[data-chips]`) con la
  explicación en `.cfg-grupo-pie`. **Saldo:** ✎ → campo + ✓ / ✕ solo ícono.
- **Archivar / Eliminar cuenta:** filas `.gp-acciones` al final (Eliminar en rojo). Las
  archivadas van en la sección plegada «Archivadas (N)» al final de la lista.
- **Scraper y PDF** (mismas reglas): grupos Scraper / Conexión (`data-autosave="saveCuentaInstanciaCampos"`,
  no redibuja el detalle) / Última ejecución (filas de solo lectura y `.od-det`, filas que se despliegan:
  detalle del run, captura, navegador en vivo, registros) / PDF. Acciones del scraper como `.gp-acciones`
  al final (Ejecutar, Importar pendientes, TOTP; Borrar sesión y Eliminar scraper en rojo).

## Color y nombre por cuenta
- El **color de cada cuenta** (el que se ve en los badges/chips de la tab Gastos)
  es **por cuenta**, editable en la tab **Cuentas** (NO en Interfaz). Se guarda en
  la tabla `cuentas` (columna `color`).
- Cada cuenta se muestra como **ícono** (emoji, imagen o cuadrito con la inicial); el
  **short name** (columna `short_name`, hasta 12 letras) queda para donde no entra el
  nombre entero (gráficos, filtros). Fallback: `short_name` → `nombre` → `fuente`.
- **Interfaz** (Config → UI) tiene los selectores de colores **globales**
  (ARS/USD/categorías/acentos/estados), no los por-cuenta.

## Selector de color
Siempre el par `<input type="color">` + `<input class="hex-input">`, en ese orden;
nunca el color solo ni el hex como texto fijo. El comportamiento es global
(`app.js`, `_normHex`): al tocar el campo se selecciona todo, pegar reemplaza
el valor completo, acepta con o sin `#` y `#abc`, y avisa si no es un color. Sin `maxlength`.

## Saldo de cuenta — quién lo actualiza
- El saldo lo actualiza **solo el scraper** (vía API → `result.saldos`).
- **Subir un PDF manualmente NO toca el saldo** (un histórico traería un saldo
  viejo). El parser puede calcular `saldo_final` para uso interno (dedup), pero
  `upload.py` no lo aplica.

## Tipografía
Todo `font-size` usa los tokens de `:root` en `style.css` (también en estilos
inline de `index.html` y `app.js`: `font-size:var(--fs-sm)`). Nunca valores
sueltos en rem/px. Los tokens son rem: escalan con la preferencia de tamaño de
Interfaz (`html { font-size }`, default 15px); `body` es `--fs-md`.

| Token | Escritorio | Táctil / celular (iOS) | Uso |
|---|---|---|---|
| `--fs-xs` | .75rem | 13rem/15 → 13px (footnote) | badges, tags, hints, fechas, metadata (mínimo permitido) |
| `--fs-sm` | .85rem | 1rem → 15px (subheadline) | labels, headers y cuerpo de tabla, botones, tabs |
| `--fs-md` | 1rem | 17rem/15 → 17px (body), nunca <16px | texto principal, inputs |
| `--fs-lg` | 1.25rem | 20rem/15 → 20px (title 3) | títulos de sección, cifras destacadas |

En táctil (`pointer: coarse`) o ≤640px los tokens siguen la escala de **Ajustes de
iOS** (13 / 15 / 17 / 20 con la letra por defecto de 15px) y siguen escalando con
Config → Interfaz. La familia ya es la del sistema (San Francisco en iPhone/iPad).

Son **cuatro tamaños** y no se agregan más. Reglas: mismo rol = mismo token; no
bajar de `--fs-xs`; los iconos pueden usar `em` relativo a su texto. En pantallas
táctiles `--fs-md` nunca baja de 16px para que iOS no haga zoom en los campos.
**Una sola familia:** la del `body`; botones y campos la heredan (monoespaciada
solo para códigos y logs). Los gráficos usan la misma familia en `--fs-xs`.
**Páginas aparte** (ingreso, administración, carga rápida) cargan `static/base.css`, igual que la app: ahí viven el reset, los tokens, la letra y el tema oscuro. Nunca se redefinen en cada página.
**Cifras grandes** (cifra de Hoy, saldos y totales): redondeada del sistema
(`ui-rounded`) y símbolo de moneda en `<span class="sim">` (.55×, atenuado). Las
cifras de tablas y listas no lo llevan.
Excepciones: el campo del monto de la carga rápida y sus iconos grandes, y la
cifra principal de Hoy (`.hoy-monto`, 2.5rem): una sola por pantalla.

## Accesibilidad: contraste y objetivos táctiles
- **Contraste (WCAG 2.2 AA, ≥4.5:1 en texto chico):** el texto atenuado usa
  `var(--text-muted)` (#5b6472) y el texto de éxito `var(--text-ok)` (#166534).
  No usar `#888`, `#999`, `#aaa`, `#9ca3af`, `#94a3b8`, `#777` ni `#16a34a` como
  color de texto (el verde `#16a34a` sigue OK como fondo/borde). Sobre fondos
  oscuros (navbar) usar un gris claro propio, nunca `--text-muted`.
- **Objetivos táctiles:** en `pointer: coarse` o ≤640px los controles
  (`.btn`, selects, inputs, tabs, íconos-solo) miden ≥`--tap` (44px, Apple HIG;
  WCAG 2.5.8 exige ≥24px). Los botones se ven de 32 y tocan 44 (ver "Botones →
  Estilo iOS"). Checkboxes/radios: caja de 24px con la fila/label de 44px.
  Controles nuevos: reusar `.btn`/`.btn-sm`; si no, zona de toque de 44 en ese media query.
- **Buscador:** siempre `.buscador` > `label.buscador-campo` (lupa `.buscador-lupa` + `input type="search"` con placeholder sin emoji + `.buscador-x`) y, donde corresponda, `.buscador-cancelar`. La ⓧ y «Cancelar» se muestran solos por CSS (`:placeholder-shown` / `:focus-within`); la lógica común (borrar, Cancelar, Esc) está en core.js y avisa con `input`. Nunca un input de búsqueda suelto.
- **Lista larga (táctil):** un `<select>` con muchas opciones se pasa por `_selectComoHoja(sel, {titulo, glyph})` en táctil → fila `.sel-fila` (valor a la derecha y ›) que abre `_abrirHoja`; el select sigue siendo el dato. Las hojas con más de 8 opciones llevan buscador solas. Selects cortos (≤4 opciones): select del sistema.
- **Menú contextual:** `_menuContextual({items, fila})` (core.js); una fila se suma con la clase `.con-menu` y `el._abrirMenu()`: mantener apretado (táctil) y clic derecho lo abren. Solo atajos a acciones que ya existen en la pantalla, nunca una acción que esté únicamente ahí. Destructivas al final, tras un separador `"-"`, con `peligro: true`. Glifos de línea, sin emojis.
- **Bloque de comparación (Duplicados):** `.dupx` = cabecera `.dupx-cab` con los datos para decidir en palabras (`.dupx-dato.ok` verde / `.ojo` ámbar) + filas `.dupx-fila` (tile · descripción y `.dupx-sub` con el rol en verde «Queda» / rojo «Se borra» · monto a la derecha) + acciones `.dupx-acc`. Nada de ids ni jerga interna a la vista.
- **Confirmación:** siempre `askConfirm(mensaje, {title, confirmLabel, danger})` o `showConfirm(titulo, onOk, {mensaje, confirmLabel, danger})`, nunca un aviso que se cierra solo. `title` = la pregunta («¿Eliminar "X"?»), `mensaje` = solo la explicación (puede ir vacío). `confirmLabel` = el verbo de la acción con su emoji («🗑 Eliminar»); `danger` si borra o reemplaza. En táctil se ve como alerta de iOS (270, botones de texto lado a lado, sin emoji).
- **Barra de panel (táctil):** los paneles de edición llevan en el `.modal-header` `button.hdr-accion.hdr-izq` «Cancelar» y `button.hdr-accion.hdr-der` con la acción principal sin emoji («Guardar»), o solo «Listo» si no hay nada que guardar. En táctil el título va centrado, la ✕ y el `.btn-primary` del pie se ocultan (y un Cancelar repetido abajo, `.pie-cancelar`); el pie queda solo si tiene otras acciones. `_abrirPanel` lo arma solo. En escritorio no se ven. Título corto: lo que sobra va en `.hdr-largo`.
- **Listas agrupadas (celular ≤640):** fondo de pantalla `--c-bg` y cada lista en un bloque `--c-surface` con radio 10 y 16 px de margen lateral; separador entre filas desde el texto (después del ícono), no desde el borde. Encabezado de grupo (p. ej. el día en Movimientos) afuera del bloque, gris y en mayúsculas chicas. «›» solo en filas que llevan a otra pantalla; las que abren hoja o panel no lo llevan. Hoy queda en tarjetas sueltas. Botones de relleno sobre el fondo gris, en `--c-surface`.
- **Reacción al tocar (táctil):** sin el destello de Safari (`-webkit-tap-highlight-color`).
  Al apoyar el dedo un botón o enlace baja a opacidad .55 y una fila que abre algo
  (`.list-row[role=button]`, `tr.gm-row`, `.cat-fila`, `.presup-fila`, `.hoja-item`,
  `.pago-menu-item`, `.hoy-mas`) se pinta con `--c-fill`; vuelve en 150 ms. Una fila
  clickeable nueva lleva `role="button"` para entrar en la regla.
- **Nada solo en un `title`:** en iPhone/iPad no hay mouse, así que un `title` nunca es
  la única forma de saber algo. Si da información (estado, origen, qué hace una acción),
  va escrita en la fila, en el panel que abre o en una frase fija de la sección; el
  `title` queda como repetición para escritorio. Lo mismo con el doble clic: en táctil
  se agrega `.al-mantener`. Hoy: "Desactualizadas: …" debajo del total de Cuentas,
  fecha y estado del scraper al tocar una cuenta, "≈ ¿Pagada?" para el pago probable
  de una tarjeta, "Origen: …" en el panel del movimiento, qué hace 🔄 Fusionar en
  Duplicados y "· monto = último pagado" en la lista de Pagos.

## Color, radios y foco
Todo color y radio sale de los tokens de `:root` (`style.css`): se usa el **rol**,
no el hex. Antes había 113 hex distintos; hoy ~59 (casi todos son las propias
definiciones de los tokens y colores de gráficos/categorías).

| Rol | Tokens |
|---|---|
| Bordes | `--c-border` (separadores), `--c-border-strong` (inputs/controles), `--c-border-soft` |
| Superficies | `--c-surface-2` (fondos sutiles), `--c-surface-3` (hover/apoyo); blanco = `#fff` |
| Texto | `--c-text-2`, `--c-text-3`, `--text-muted` (atenuado), `--text-ok` |
| Peligro / error | `--c-danger` (sólido), `--c-danger-text`, `--c-danger-dark`, `--c-danger-bg`, `--c-danger-border` |
| Éxito | `--c-ok` (sólido/borde), `--c-ok-strong`, `--c-ok-bg`, `--text-ok` (texto) |
| Atención | `--c-warn`, `--c-warn-strong`, `--c-warn-text`, `--c-warn-bg` |
| Info | `--c-info`, `--c-info-strong`, `--c-info-bg` |
| Radios | `--r-sm` 4px (controles), `--r-md` 8px (tarjetas), `--r-pill` 999px (chips/badges) |

Reglas: no escribir hex nuevos en CSS/HTML/JS si hay un rol que sirva (los
colores de gráficos Chart.js, que no admiten `var()`, son la excepción); un
color sólido (`--c-ok`, `--c-danger`) no se usa como color de texto chico: para
eso están `--text-ok`, `--c-danger-text`, `--c-warn-text`.

**Foco de teclado:** una regla global `:focus-visible` dibuja un anillo de 2px
(`--c-focus`, #1d4ed8; blanco con halo sobre la navbar y botones primarios).
No agregar `outline: none` en controles nuevos. También se respeta
`prefers-reduced-motion` (animaciones casi nulas).

## Accesibilidad estructural
Implementada en `static/a11y.js` (se carga después de `app.js`) y en los templates.
- **Solapas** (principales, de Config y de Gastos): `role="tablist"/"tab"/"tabpanel"`,
  `aria-selected`, `aria-controls`, tabindex itinerante y teclado ←/→/Home/End.
  El nombre accesible es el texto (`.tab-text`) aunque se muestren solo íconos.
- **Colapsables de Config** (`.cfg-section-header`): `role="button"`, `aria-expanded`,
  `aria-controls`, Enter/Espacio. Un colapsable nuevo debe sincronizar `aria-expanded`.
- **Elementos con `onclick` que no son `<button>`**: reciben `role="button"` y
  `tabindex=0` automáticamente; preferir igual un `<button>` real.
- **Nombre accesible obligatorio** en todo input/select/checkbox: `<label>`, o
  `aria-label` (p. ej. checkboxes de tabla: `aria-label="Especial: Comida"`).
  Las filas `.ui-color-row/.ui-pref-row` lo toman de `.ui-color-name`.
- **Confirmaciones:** nunca `window.confirm()`. Usar
  `if (!(await askConfirm(msg, { title, confirmLabel, danger }))) return;`
  (la función debe ser `async`). `danger: true` → botón rojo, `role="alertdialog"` y
  foco inicial en Cancelar; Esc/clic afuera cancelan; el foco vuelve al origen.
  Etiquetas con el vocabulario de emojis (🗑 Eliminar, ✓ Confirmar, ❌ Cancelar).
- Hay un `<h1 class="sr-only">` por página (solo lectores de pantalla).

## Configuración
Toda config va en la UI (Config → sección correspondiente), nunca hardcodeada en
Python. Default sensato OK, pero override desde la UI siempre. (Ver CLAUDE.md.)

Diseño de Config (estilo Ajustes de iOS, 1.2.167):
- **Secciones:** Categorías, Personas, Cuentas · Importación, Categorización, Pagos y
  período · Apariencia, Avisos · Datos, Log. Una sección nueva es un
  `.cfg-tab` más con su `#cfg-tab-<id>`; el encabezado (título, "‹ Config", estado del
  guardado) lo arma el JS.
- **Grupos de filas:** nombre corto a la izquierda, valor o interruptor a la derecha;
  la explicación va abajo del grupo (`.cfg-grupo-pie`), en una o dos frases. Nada de
  párrafos arriba de los campos ni títulos repetidos.
- **Se guarda al cambiar:** el grupo lleva `data-autosave="funcionDeGuardado"` (recibe
  `silencioso = true`); no hay botones Guardar. El encabezado muestra "Guardando…" /
  "✓ Guardado"; los errores, abajo.
- **Listas** (una cosa por línea): chips (`textarea[data-chips]`), nunca un textarea a la vista.
- Lo que depende de un interruptor apagado se oculta, no se atenúa.
- Montos con la unidad antes (`$ 5000`); días, % y horas después.

## Internacionalización (i18n) — propuesta (pendiente)
Objetivo: poder agregar idiomas sin reescribir. Todo lo nuevo debe quedar listo
para esto, aunque el motor no esté todavía:

- **No hardcodear strings de UI** dispersos. Centralizar los textos visibles en un
  diccionario por idioma (ej. `static/i18n.js` con `{ es: {...}, en: {...} }`) y
  referenciarlos por clave (`t("btn.guardar")`). Hoy estamos lejos, pero a partir
  de ahora **los strings nuevos se agregan pensando en una clave** (aunque por
  ahora vivan inline, dejarlos fáciles de extraer: frases completas, no
  concatenaciones).
- **Emojis y formato numérico/fecha** son agnósticos del idioma → ya OK
  (`toLocaleString("es-AR")` se parametrizaría por locale).
- **Backend**: los mensajes de log/scraper en español quedan como están (son para
  el operador); la i18n apunta a la UI del usuario.
- **Selector de idioma**: iría en Config → UI, persistido en `ui_prefs.lang`,
  con default `es`. Aplicado en el front (re-render con el diccionario activo).
- Migración gradual: cuando se arme el motor, se van moviendo los textos a claves
  por pantalla; no hace falta un big-bang.

## Tema claro/oscuro
- Preferencia `ui_prefs.theme`: `light` (default) | `dark` | `auto` (sigue `prefers-color-scheme`).
- El tema resuelto vive en `html[data-theme-resolved]`; el modo oscuro solo sobreescribe tokens
  (`--c-bg`, `--c-surface`, `--c-text`, `--text-muted`, bordes, estados). No hardcodear `#fff` ni
  `#1a1a2e`: usar `var(--c-surface)` / `var(--c-text)`.
- Badges de estado sobre fondo sólido en oscuro llevan su propio par fondo/texto (contraste ≥ 4.5:1).
- Config tiene buscador de ajustes (`#cfg-search`); todo ajuste nuevo debe estar dentro de un
  bloque con título para que sea encontrable. En celular las 5 solapas principales caben sin scroll
  (`.tab-extra` se oculta). Para espaciados repetidos usar las utilidades `u-*` en vez de `style=""`.

## Pagos/Cuotas: secciones y tablas
- Pagos no tiene tabla "Vencimientos del mes": lo que vence lo muestra "Para pagar" en Hoy
  (se quitó en 1.2.170 porque repetía los pagos manuales).
- Secciones de la solapa (`.cq-section`) se reordenan con ▲▼/arrastre; orden en localStorage `cuotas_section_order`.
- Tablas con histórico: pendientes primero, finalizados/pagados colapsados bajo un botón "▸ Nombre (N)" (`.pago-paid-toggle`); nunca atenuar filas con `opacity`.
- Estados como chips `.estado-chip` (`estado-pend|ok|vencido|detectado|informado|tipo`); fechas dd/mm/aaaa vía `_fmtDMY`; montos con `_fmtMoney`.
- **Pagado, a confirmar** (`pagos.pagado_informado`, menú ⋯ "⏳ Pagado, a confirmar"): el pago
  sigue pendiente pero en amarillo (`.estado-informado` "A confirmar · 9/12", fila
  `.pago-row-informado`). No avisa por push ni suma en la previsión; en "Para pagar" de Hoy sigue, en amarillo. Pasa
  solo a Pagados cuando la conciliación encuentra UN movimiento parecido (mismo criterio que
  "Detectado"); "✓ Pagado" lo confirma a mano y "↺ Volver a pendiente" lo deshace.
- Una acción primaria por fila + menú ⋯ (`.pago-menu`) para secundarias y destructivas.
- Encabezados ordenables: `th[data-sort]` + `aria-sort`.

## Formatos y estados vacíos
- Fechas visibles: `_fmtDMY` (dd/mm/aaaa). Montos: `_fmtNum2`; con símbolo `_fmtMoney` (`$` / `U$S`). No mostrar ISO ni usar `toFixed`.
- Estados vacíos: `_setEmpty` / `_setEmptyRow` con `{titulo, texto, glifo}` (glifo `"buscar"` para filtros/búsquedas, `"lista"` por defecto) y, si hay un paso siguiente, una acción (se ve como texto azul, sin emoji). Estilo iOS: símbolo grande, título, una línea de ayuda.
- Cargando: `_setEsqueleto(el)` / `_setEsqueletoRow(tbody, cols)` (filas grises con la forma de la lista), nunca «Cargando…» suelto en una lista.
- Capas: lo que se abre con `_showDialog` (y `askConfirm`) queda siempre por encima de lo que ya estaba abierto (`_zTope`); no hace falta inventar z-index para abrir un diálogo desde otro.
- Fondo trabado: todo lo que se abre encima (panel, hoja, menú, confirmación) se abre con `_showDialog`/`_buildDialog`/`askConfirm`, que traban el desplazamiento del fondo (`_syncFondo`). Un overlay nuevo armado a mano tiene que llamar a `_syncFondo()` al abrir y al cerrar.
- Hover: todo `:hover` va dentro de `@media (any-hover: hover)` (si no, en el iPhone el resaltado queda pegado después de tocar). Si la regla también tiene `:focus-visible`, ese va afuera.
- Atajos de teclado (app.js, al final): 1–6 solapas en el orden de la barra lateral, N nuevo movimiento, / y ⌘F buscar, ⌘S guarda el panel abierto, Esc cierra, ? abre la hoja «Atajos de teclado» (también en Config → Apariencia). Letras y números solos, nunca mientras se escribe en un campo. Un atajo nuevo se suma a la hoja.
- Pantalla de arranque (iOS): imágenes en `static/arranque/` (app vacía, clara y oscura), generadas con `tools/gen_arranque.py`; barra de estado `black-translucent` (se ve la barra de la app).

## Movimiento

Solo `transform` y `opacity` (nada que toque el layout). Curva `--e-ios` (`cubic-bezier(.32,.72,0,1)`).
- Hojas y paneles del celular: suben desde abajo (.42 s), se cierran arrastrando la manija hacia abajo.
- Alertas y paneles centrados: fundido + escala .92→1 (.3 s). Avisos: suben desde abajo (.45 s).
- Hoy: cifra que cuenta y barra que se llena, una sola vez por período/base (.9 s). Solapas: fundido + 8 px.
- Altas sin conexión: quedan arriba de Movimientos con `.estado-chip` «Pendiente» (`.estado-vencido` «Rechazado») y 🗑 para descartar.
- Tirar para actualizar: todas las solapas menos Config, celular.
- La salida de un diálogo es un «fantasma» (`_fantasma` en `core.js`). `prefers-reduced-motion` anula todo.
- No se promete vibración (iOS PWA no la tiene).

## Movimientos: transferencias, pagos de tarjeta y «No cuenta»

«Especial» ya no es propiedad de la categoría. Cada movimiento tiene un **tipo**:
común (gasto/ingreso), `transferencia` o `pago_tarjeta` (columna `tipo_mov`, derivada de la
categoría por la tabla `categoria_tipo`), y una marca manual **«No cuenta en mi flujo»**
(`no_cuenta`, interruptor en el panel del movimiento). Nada de eso suma ni resta en totales,
gráficos, Hoy ni presupuesto (`_CUENTA_SQL` en `db.py`). La lista Movimientos **no oculta**
esas filas: las muestra en gris y sin signo, y el resumen dice qué dejó afuera
(«N transferencias o pagos de tarjeta por $X no suman ni restan · M marcados «no cuenta»»).
- **Una transferencia = una fila** «Origen → Destino» (dos movimientos guardados, uno por cuenta,
  unidos por `transfer_pairs`). Sin pareja: «Origen → ¿?» en ámbar. Se vinculan desde la sub-solapa
  Transferencias (sugerencias por monto y fecha, con cola de confirmación).
- **Ícono de cuenta:** imagen → emoji → ícono genérico; chip de 1,15 em (`.cta-ico`) antes del nombre en
  saldos y filas de transferencia, 34 px en la lista de Config. Se edita en el detalle de la cuenta.
- **Extracciones de efectivo:** una extracción es una transferencia del banco a la cuenta de efectivo
  (predeterminada por moneda, Config → Importación). Se detectan por palabras del concepto y se
  convierten con confirmación (o solas, solo las nuevas). El destino se cambia en el panel del movimiento.
- «No cuenta»: fila apagada, monto tachado y etiqueta.
- No existe el interruptor «Sin especiales» ni «Especial» en categorías o reglas.

## Hoy (solapa de inicio, antes "Resumen")
- Celular y tablet, una columna (`.hs-stack`, máx. 760px): fecha → **cuánto queda** del
  presupuesto del período (`#hoy-hero`) → avisos de pagos manuales vencidos (`#hs-alerts`)
  → **Para pagar** (lo más urgente, `#hoy-pagar`) → Ayer → Cuentas → Tarjetas → Próximos
  vencimientos. El orden lo dan `order` en el CSS (las `.hoy-col` son `display: contents`).
- Escritorio ancho (≥1024px), dos columnas sobre el fondo, sin caja de solapa:
  `.hoy-cabecera` (fecha, título "Hoy" grande y **+ Movimiento**, que lleva a Gastos y abre
  la fila de alta) arriba; `.hoy-col-main` (cuánto queda, avisos, Ayer) y `.hoy-col-lado`
  (Para pagar, Cuentas, Tarjetas, vencimientos).
- La cifra grande responde una sola pregunta: cuánto se puede gastar en lo que queda del
  período (`/api/hoy`, respeta el ciclo de cobro). Debajo, por día y la barra de ritmo.
- Los dólares van **dentro** del total (pasados a pesos con el dólar de su fecha, ver
  Config → Pagos y período → Dólar). Si en el período hubo gastos en dólares, debajo de la
  barra va un renglón gris `.hoy-desg`: «De eso, **U$S X** en dólares (≈ $ Y).» No hay
  barra partida ni control extra.
- Ritmo: `estado-ok` "Vas bien", `estado-warn` "Vas rápido" (el % gastado supera al % del
  período en más del margen de Config → Interfaz → Solapa Hoy), `estado-vencido` "Te pasaste".
- Rojo solo para alertas (vence en ≤ "días urgente", te pasaste); ámbar para "pronto".
- Desde 900px, dos columnas: la principal (presupuesto, Para pagar, Ayer, Para categorizar)
  y la lateral (Cuentas, Tarjetas). En "Para pagar" la tarjeta lleva el ícono
  de la cuenta (`_cuentaTile`: imagen o emoji de su detalle; sin ícono, la inicial); un pago manual, el de su categoría.
- Tarjeta del día (`#ayer-card`): arranca en **hoy**; si hoy todavía no hay gastos, en ayer (lo
  decide `/api/stats/dia` sin fecha). Título "Hoy" / "Ayer" / "Lunes, 7 dic"; ← → recorren días y →
  no pasa de hoy. Lista con `_catTile`; mismo comercio y categoría en el día van en una fila
  ("3 movimientos"). Tocar una fila abre Movimientos con **solo esos movimientos**
  (`_verMovimientos(ids, "de hoy")`): cuenta como un filtro más ("Filtros (1)", aparece
  "✕ Limpiar filtros", el resumen dice "3 movimientos de hoy") y se quita con "✕ Limpiar filtros".
- Cada `.hs-card[data-hs]` se colapsa por separado y colapsada muestra su dato clave en el encabezado.
- Lo impago va primero y destacado; lo pagado, en una línea. Cuentas en cero colapsadas.
- Gráficos sin animación por defecto (`ui_prefs.chart_anim`).

## Dónde vive cada cosa (front)
- `static/base.css`: reset, tokens de `:root`, letra base y tema oscuro. Común a todas las páginas.
- `static/style.css`: componentes de la app.
- `static/core.js`: lo común a todas las solapas: `api()` (única puerta a la API), avisos y
  diálogos (`showToast`, `_showDialog`/`_hideDialog`/`_buildDialog`), formatos (`_fmt*`),
  listas y vacíos (`_listRow`, `_setEmpty*`), orden de tablas (`_toggleSort`, `_sortArrow`,
  `_cmpBy`) y gráficos (`_tickK`, `_tip*`, `_destroyAndCreate`). Antes de escribir una función
  de este tipo, buscarla acá.
- `static/app.js`: el código de cada solapa.

## Espaciado y componentes (única fuente de métricas)
Regla general: **un componente nuevo no define relleno, tipografía ni radio
propios**; se suma al selector de su categoría en el bloque "Sistema de
componentes" de `style.css`. Nada de métricas en `style=""`.

| Token | Valor | Uso |
|---|---|---|
| `--gap-ctl` | .5rem | entre controles de una barra o fila |
| `--gap-block` | .75rem | entre tarjetas y secciones |
| `--card-pad` | .75rem 1rem | toda tarjeta (`.chart-card`, `.chart-box`, `.hs-card`, `.vp-list`, Config) |
| `--row-pad` | .4rem | filas de lista |
| `--cell-pad` | .45rem .5rem | celdas de tabla |
| `--field-pad` | .35rem .6rem | inputs y selects |
| `--btn-pad` / `--btn-sm-pad` | .4rem 1rem / .25rem .6rem | botones |

- **Botones: dos tamaños.** `.btn` en formularios y diálogos; `.btn-sm` en barras,
  encabezados de sección, filas y botones auxiliares.
- **Campos: dos tamaños.** Normal en formularios y filtros; compacto dentro de
  tablas y filas de edición. Radio `--r-sm`.
- **Filtros:** la opción sin elegir nombra el filtro ("Fuentes", "Personas",
  "Meses", "Monedas", "Flujo"), nunca "Todos/Todas" a secas.
- **Títulos: tres niveles.** `h2` sección (`--fs-lg`), `h3` subsección (`--fs-md`),
  encabezado de tarjeta (`--fs-sm`, atenuado, sin mayúsculas forzadas).

## Tablas y listas: dos patrones
No crear un tercero. Se elige por la tarea (NN/g *Data Tables*, Material y Apple HIG).

**1. Tabla** — para comparar, ordenar o editar varios datos por fila: Movimientos,
Pagos manuales, Cuotas, Previsión, Presupuesto.
- Orden de columnas: Fecha · Descripción · datos · Monto/números · Estado · Acciones.
- Números y montos a la derecha (`.col-num`), cifras tabulares; el encabezado
  alineado igual que su columna.
- Un solo encabezado (fondo `--c-surface-2`, `--fs-sm`, 600) y separadores
  horizontales; sin cebra ni bordes verticales (salvo separar un grupo en una matriz).
- La moneda va en el monto (`_fmtMoney`: `$` / `U$S`), no en columna aparte. En
  matrices con una moneda por columna, el símbolo va en el encabezado.
- En ≤640px, `class="stack"` la convierte en lista: `.col-title` y `.col-amount`
  arriba, el resto debajo (`data-lbl` rotula los números), `.col-act` al final.
- Una tabla nunca se desplaza de costado: la descripción se corta con "…" y, si no
  alcanza, se esconden columnas de la menos a la más necesaria. Movimientos: Fuente
  por debajo de 1250px, Persona por debajo de 1100px; sin esas columnas, el alta usa
  el panel en lugar de la fila en línea. Sin Persona, tocar la fila (fuera de sus
  campos y botones) abre el panel de edición del celular, para no perder ningún dato.
  La Previsión es una matriz: ahí se desplaza horizontalmente.
- Por debajo de 1100px (iPad) Pagos y Cuotas usan la misma lista que `stack` en
  celular; Presupuesto y Config → Categorías usan la lista + panel del celular; el
  Log de Config va en bloques. En ≥1100px la descripción de Cuotas y la categoría de
  Presupuesto se cortan con "…". Los gráficos van de a uno por renglón por debajo
  de 1024px.

En celular la primera línea lleva solo título y monto; el resto empieza siempre
en la segunda, para que las filas no cambien según el largo del texto. Cuotas usa
tercera línea para los números.

En celular, Pagos manuales usa tres líneas: título y monto; datos; estado y
acciones juntos (nunca botones solos en una línea). Un ajuste que se cambia rara
vez (🔄 monto = último pagado) va en el menú ⋯, con un indicador en la fila: junto al
tipo, nunca pegado al monto (los montos deben quedar alineados fila por fila).

**Formularios en celular:** dos columnas iguales con los campos a todo el ancho de
su columna; texto largo, casilla y botón ocupan las dos. Un campo que no aplica se
oculta, no se deshabilita (iOS dibuja una fecha en el campo vacío).

**2. Lista** — para mirar de un vistazo, sin ordenar ni editar: Ayer, Para pagar y
Para categorizar. Siempre con `_listRow(título, [detalle], monto)`.

**Color en tablas y listas:** montos en el color del texto. Los egresos van en el
color del texto ("Monto de egreso", Config → Apariencia → Colores) y solo los
ingresos en verde ("Ingreso"), con "+": el rojo queda para alertas. "Egreso en
gráficos" es otro color, solo para las barras de los gráficos. Fuera de tablas y listas rige "Color por
moneda". El estado se muestra con `.estado-chip`; lo pagado o terminado usa texto
atenuado (`.row-paid`), nunca `opacity`.

## Pendientes / roadmap de UI
- **Descartado (dic 2026):** nombres de comercio limpios ("Merpago*xxx" → legible): es
  cosmético y con reglas manuales no rinde.
- **Hecho (1.2.150):** catálogo llevado a Categorías y Presupuesto (fila de lectura +
  panel en celular), mensajes de estado y colores fijos de Config/Gráficos. Quedan
  estilos en línea de maquetación (márgenes, anchos) en tablas de escritorio: se van
  pasando a clases cuando se toca cada pantalla.
- Toggle global icono+texto para TODOS los botones (convención `.btn-icon` /
  `.btn-text` + `body.btns-icons|text`). Hoy solo pestañas y botones de Pagos.
- Motor i18n (ver arriba).
- Más selectores de color globales en Interfaz (a definir cuáles).

## Alta y edición: donde está el dato
- **Agregar usa el mismo lugar que editar.** Nunca abrir un formulario suelto
  arriba de la lista ni en otra zona de la pantalla.
- **Escritorio (tabla):** el alta es la **primera fila** de la tabla, con los mismos
  campos y en las mismas columnas; ✓ o Enter guardan, ✕ o Esc cancelan.
- **Celular:** el alta abre **el mismo panel** que la edición, con los campos que
  solo hacen falta al crear (cuenta, tipo, monto, moneda) y sin Dividir ni Borrar.
- **Hoy:** «+ Movimiento» abre ese mismo panel ahí, sin ir a Movimientos (en Hoy no
  hay tabla donde poner la fila); al guardar, Hoy se actualiza.

## Gastos en celular (fila de lectura + panel)
- **Fila:** `.cat-tile` + descripción (16 px) y abajo "categoría · cuenta · persona";
  el monto a la derecha. Sin chips ni campos en la fila.
- **Agrupada por día** (solo si se ordena por fecha): encabezado `tr.gm-dia` con el
  subtotal de egresos del día (ARS y U$S). Con otro orden, sin encabezados y la fecha
  va en la línea de abajo.
- **Deslizar a la izquierda** muestra Categoría (abre una hoja con todas) y Dividir; una
  sola fila abierta a la vez; tocar otra fila la cierra.
- **Tocar la fila** abre el panel, que en celular es hoja inferior: categorías
  frecuentes arriba del selector, "En el resumen: …" si la descripción fue editada, y
  el interruptor "Recordar «cat»" cuando se cambia la categoría (prendido aprende la
  palabra clave sin preguntar; apagado no pregunta).
- **Arriba:** buscador fijo y chips rápidos (Mes, Solo gastos, Sin categoría); el resto
  de los filtros, las categorías y el orden quedan detrás de "Filtros".
- No usar campos editables en línea en listas de celular.
- **Pie de panel o diálogo:** 💾 Guardar a la derecha y, si borra o deshace algo,
  `.btn-aparte` (chico, sin relleno) solo en la punta izquierda. Nunca pegado a Guardar.

## Categorías y Presupuesto en celular e iPad <1100px (fila de lectura + panel)
- **Categorías:** lista `.cat-lista` de filas `_listRow` con `.cat-tile`; las
  subcategorías van sangradas debajo de su padre. Tocar abre `_panelCategoria`
  (nombre, ícono, padre, palabras clave, solo egresos); pie con 🗑 Borrar
  aparte, ▶ Probar y 💾 Guardar. "+ Categoría" abre el mismo panel vacío. Las acciones
  secundarias de la barra van en "⋯ Más".
- **Presupuesto:** lista `.presup-lista`: "gastado de presupuesto · %" abajo del nombre,
  la diferencia con signo a la derecha y la barra de avance a todo el ancho. Tocar abre
  el panel (monto mensual y moneda; 🗑 Quitar aparte, 🔍 Ver gastos, 💾 Guardar). En
  una categoría padre el panel solo explica que su presupuesto es la suma de las hijas.
- **Presupuestos anuales** (Config → Pagos y período, apagado por defecto): el panel
  suma el campo «Período» (Mensual | Anual) y en escritorio la fila, un menú «Mes | Año»
  igual al de moneda. Las anuales van en un bloque «Anuales · AAAA» debajo, con lo
  gastado en el año, y no suman al total del mes.
- En escritorio (≥1100px) siguen las tablas con edición en línea.


## Volver (`.volver`)

Botón de texto estilo iOS: chevron `‹` + nombre de la pantalla de origen, en el color de acento, arriba a la
izquierda del título grande (apilado, no al costado). Solo aparece cuando se llegó a una pantalla desde otra
(hoy: Movimientos desde Hoy, cuentas, «Sin categoría» o Presupuesto) y devuelve a esa pantalla en la misma
posición de scroll. Se oculta al cambiar de solapa manualmente. Objetivo táctil de 44 px.
