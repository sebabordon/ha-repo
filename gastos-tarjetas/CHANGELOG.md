## 2.10.0

- **La app responde mientras importa:** guardar, conciliar y pasar a Movimientos lo que trae un scraper, y procesar un PDF subido, corren en un hilo aparte. Antes la pantalla esperaba hasta que terminaran.

## 2.9.4

- **Extracciones que volvían a aparecer:** dos extracciones distintas por el mismo importe, con pocos días de diferencia y el mismo saldo informado por el banco, se tomaban como una sola; la primera se importaba otra vez en una corrida posterior. Ahora, si los números de operación son distintos, son movimientos distintos. Las copias ya importadas se borran a mano.

## 2.9.3

- **Widget de Tarjetas:** el fondo de un resumen por pagar sigue «Pronto» (ámbar) y «Urgente» (rojo) de Config → Interfaz. Si faltan más días que «Pronto», va sin fondo.

## 2.9.2

- **Colores de vencimientos:** de fábrica, «Urgente» pasa de 3 a 1 día y «Pronto» de 7 a 4 (Config → Interfaz). Si ya guardaste esa pantalla, se mantienen tus valores.

## 2.9.1

- **Resumen marcado como pagado sin estarlo:** el pago del mes anterior podía darse por bueno para el resumen nuevo si los montos eran parecidos (según la tolerancia configurada). Ahora solo cuentan los pagos hechos desde el cierre del resumen.

## 2.9.0

- **Tarjetas con el resumen cerrado y sin PDF:** aparecen en «Para pagar» y resaltadas en el widget de Tarjetas, como la de Mercado Pago. La fecha es el próximo vencimiento y el monto, marcado con «≈» y «estimado», es lo consumido entre los dos cierres. Al importar el PDF se reemplaza por el del resumen.
- **Widget de Tarjetas:** todo resumen por pagar lleva fondo de aviso, aunque falten muchos días para el vencimiento.

## 2.8.0

- **Presupuesto → Mes:** flechas al costado del selector de mes para pasar al anterior o al siguiente, como en la vista por año.

## 2.7.4

- **Entrar a Presupuesto en la vista por año:** ya no pide además los datos de la vista por mes, que no se muestran.

## 2.7.3

- **Presupuesto → Año, más rápido:** los movimientos se ordenan por período una sola vez por pedido, en lugar de recorrerlos todos en cada consulta de cada mes. Los números no cambian.

## 2.7.2

- **Presupuesto → Año carga más rápido:** el pedido usa una sola conexión a la base en vez de unas cien, que en la Raspberry eran segundos. Los números no cambian. Si algún pedido de presupuesto tarda más de 1 s, queda anotado en el log como «[lento]».
- **Presupuesto → Año:** un poco más de aire entre lo gastado y el presupuesto de cada celda, también en los totales.

## 2.7.1

- **Recargar (⌘R) en Config → Log:** el log quedaba en «Cargando…». Ahora carga.
- **Recargar (⌘R) en Presupuesto:** podía aparecer todo en cero hasta cambiar de solapa. Ahora espera a saber el mes.

## 2.7.0

- **Presupuesto → Año, por persona (nuevo):** debajo de las categorías, la misma tabla mes a mes por persona (lo gastado, el presupuesto, totales y colores). En computadora y iPad cada celda se edita con «Solo este mes» o «Desde este mes»; en celular es de lectura.
- **Presupuesto → Año:** se ordena tocando «Categoría» / «Persona» (por nombre) o «Total» (por monto), y de nuevo para invertir, como en la vista Mes.

## 2.6.4

- **Presupuesto → Año:** la columna «Total» de una categoría anual muestra todo lo gastado en el año, con «año» debajo. Antes salteaba los meses con presupuesto anual y podía mostrar 0.

## 2.6.3

- **Presupuesto → Año:** el pie de la tabla (Total, Ingresos y Saldo) tiene un solo fondo; el rótulo «Total» quedaba en blanco.

## 2.6.2

- **Presupuesto → Mes, «Por persona»:** la tabla usa el mismo diseño que la de categorías (cuadrito junto al nombre, monto sin borde hasta pasar o entrar al campo, montos en la misma columna). En celular e iPad las filas también llevan cuadrito.
- Corregido: en las filas de total los números anchos se tocaban entre sí y el rótulo «Total» quedaba más arriba.

## 2.6.1

- **Presupuesto → Año:** se quita la fila «Gasto total», que repetía el total. «Ingresos» y «Saldo» quedan como renglones bajos dentro del mismo bloque del total. Si hubo gasto en categorías anuales, la nota de abajo y el detalle de la celda dicen cuánto descuenta además el saldo.
- En celular, ingresos y saldo pasan a la fila de cada mes; ya no hay un bloque aparte que repita los meses.

## 2.6.0

- **Presupuesto → Año:** debajo del total, tres filas por mes: «Ingresos» (las categorías de ingreso elegidas en Config), «Gasto total» (incluye las categorías anuales) y «Saldo», en rojo si se gastó más de lo que entró y en verde en los meses cerrados a favor. En celular, el bloque «Ingresos y saldo» en la vista Meses.
- Corregido: en las listas de Presupuesto (celular e iPad) el detalle «gastado de presupuesto» salía partido en columnas (desde la 2.5.0).

## 2.5.0

- **Presupuesto → Año:** cada celda muestra arriba lo gastado y abajo el presupuesto, separados por una línea y con el mismo tamaño. Lo gastado va en verde si quedó dentro del presupuesto y en rojo si se pasó; el mes en curso y los siguientes no van en verde. También en la columna y la fila de totales.
- **Color del presupuesto:** un solo selector «Presupuesto» en Config → Apariencia → Colores (gris por defecto) para todos los montos presupuestados en Presupuesto y Hoy, la línea del gráfico del año y la barra de Presupuesto vs Real. Reemplaza a «Presupuesto (gráfico)».

## 2.4.1

- Plegar o desplegar una categoría en Presupuesto → Año ya no manda la página arriba de todo (`renderPresupAnio` medía el ancho con la vista vacía). El mismo arreglo cubre el redibujo después de guardar una celda.
- El foco queda en la flecha que se tocó, en Presupuesto (Mes y Año) y en Config → Categorías, para poder seguir con el teclado (`_arbolPlegar`).

## 2.4.0

- **Presupuesto → Año (nuevo):** selector «Mes | Año». En computadora y iPad muestra los totales del año, un gráfico de gastado contra presupuesto y una tabla por categoría y mes (presupuesto arriba, gastado abajo, en K y M). En iPad va en dos tablas, enero–junio y julio–diciembre.
- **Editar en la celda:** al tocar un presupuesto se abre un diálogo chico con «Solo mes» (cambia ese período y los siguientes quedan como estaban) y «Desde mes» (rige hasta el próximo cambio cargado). Una tira de meses muestra cuáles cambian. Las categorías con subcategorías, las anuales y «Sin categoría» no se editan ahí.
- **Celular:** la vista anual es de solo lectura, por meses o por categorías.

## 2.3.1

- **Presupuesto → 🔍 en «Sin categoría»:** abría Movimientos vacío porque buscaba una categoría con ese nombre. Ahora aplica el filtro «Sin categoría» del mes elegido, y el chip queda marcado.

## 2.3.0

- Presupuesto: nueva opción «Presupuestos anuales» en Config → Pagos y período (apagada por defecto). Con ella, cada categoría puede cargarse por mes o por año desde su panel o desde la fila.
- Las anuales se muestran en un bloque «Anuales» debajo del presupuesto del mes, con lo gastado en el año hasta el período elegido, y no suman al total del mes, a Hoy → «Presupuesto» ni al gráfico «Presupuesto vs real». En Hoy → «Ingresos» su gasto del período sigue contando.
- Con la opción apagada, un presupuesto anual cuenta como la doceava parte por mes, igual que en la Previsión.

## 2.2.11

- **Cuotas de Amex cargadas dos veces:** el scraper fecha todas las cuotas el día de la compra («CUOTA 02/06 DE <total>») y el PDF en el cierre de cada resumen, así que quedaban a semanas de distancia y no se unificaban. Ahora, con el mismo comercio, cuota N/M e importe, se reconocen como un solo consumo al importar el PDF, al importar del scraper y en la fusión PDF↔scraper. Las que ya estaban duplicadas se fusionan en la próxima fusión automática, o desde Duplicados.
- **Previsión de pagos:** el «DE <total>» ya no cuenta como parte del nombre del comercio, por lo que esas compras no se suman dos veces. El mes de la próxima cuota se calcula desde las filas del PDF; si solo hay filas del scraper de Amex, la cuota N cae N-1 meses después de la compra.

## 2.2.10

- **Extracciones que se cargaban dos veces:** el banco informa primero «BANELCO Nro:009999» y días después «OPERACION EN EFECTIVO … OP9999», con otra fecha. Ahora, con el mismo importe y número de operación, el scraper las reconoce como un solo movimiento. Vale para las descripciones de «Empiezan con» que terminan en «Nro:…».
- **Config → Importación → Descripciones genéricas → Unir por número de operación:** plazo máximo entre una versión y otra (10 días; 0 = no unir).
- No corrige movimientos que ya estén duplicados.


## 2.2.9

- **Log en vivo** (Config → Log): el interruptor «Auto (30s)» ahora se llama «En vivo» y cada 3 segundos trae solo las entradas nuevas, sin redibujar la tabla: lo que se está leyendo queda en su lugar. Solo pide con el log a la vista; al salir de la sección o dejar la app en segundo plano se frena y sigue al volver.
- **Filtros del log**: cambiar el origen o el nivel actualiza la lista en el momento, sin tocar «Actualizar». Los orígenes nuevos aparecen solos en el filtro.

## 2.2.8

- **Borrados y transferencias:** borrar (o desmarcar) un movimiento también quita la otra punta que había creado la app, y ya no quedan vínculos colgados al borrar una cuenta, una importación o desde el panel del scraper.
- **Renombrar una categoría** ahora alcanza a presupuestos, pagos, palabras clave, gráficos propios y listas de Config, y conserva si es transferencia o pago de tarjeta.
- **Ignorados:** un movimiento con otro número de operación ya no se descarta por tener el mismo importe que uno borrado.
- **Pagos recurrentes:** un vencimiento del 31 ya no queda en 28 para siempre; cambiar la fecha del próximo no lo duplica; «monto = último pagado» usa el movimiento vinculado.
- **Cuotas:** dos compras del mismo comercio con distinto importe se cuentan por separado.
- **Estadísticas:** la previsión por presupuesto convierte los presupuestos en dólares; al filtrar una categoría se respeta «No cuenta en mi flujo».
- **Unificar PDF y scraper** conserva «No cuenta» y el vínculo con el pago.
- **Resúmenes de tarjeta:** un archivo con el mismo nombre pero otro vencimiento se importa.
- **Ejecutar ahora** unifica duplicados y categoriza igual que la corrida programada.
- **XLSX de MercadoPago:** las celdas numéricas con decimales ya no se leen multiplicadas.

## 2.2.7

- **Celular:** «Movimientos» ya no se corta en la barra de abajo.
- **Gráficos:** en «Presupuesto vs Real» los nombres de categoría se inclinan cuando no entran, en vez de pisarse.
- **Íconos de cuenta:** si la imagen no carga (p. ej. tras restaurar solo la base) se muestra el emoji o la inicial, no una imagen rota.

## 2.2.6

- **El menú ⋯ de Pagos ya no queda cortado:** se abría dentro de la tabla y en las últimas filas había que desplazarla para llegar a «Borrar». Ahora flota por encima, se abre hacia arriba cuando abajo no entra y se cierra al desplazar la página.

## 2.2.5

- **Previsión por «Mes típico»** (antes «Regresión»): proyecta la mediana de los meses elegidos en vez de una recta de tendencia, que con un mes atípico podía dar ingresos en cero o disparados. «Basado en» arranca en 6 meses, también para «Presupuesto + Histórico».
- **Deshacer un «Pagado» ya no deja un vencimiento de más:** al volver a «Pendiente» un pago que todavía no venció, se borra el siguiente que ese marcado había creado, si sigue sin tocar. Los que ya sobraban se borran a mano.
- **El presupuesto por persona cuenta los dólares:** se convierten con el dólar guardado en cada gasto, igual que en el presupuesto por categoría.

## 2.2.4

- **Cocos no duplica las operaciones que re-fecha:** una operación sin identificador (p. ej. una compra sin liquidar) que Cocos volvía a informar con otra fecha se cargaba de nuevo. Ahora se reconoce y se le actualiza la fecha. Las ya duplicadas no se borran solas.

## 2.2.3

- **Sugerencias de transferencias:** con dos salidas del mismo monto, se proponía la más nueva aunque hubiera otra del mismo día que la entrada. Ahora gana la fecha más cercana y, a igual distancia, la que sale antes de entrar.

## 2.2.2

- **Una extracción que ya había quedado en positivo** se arregla abriéndola y tocando «Guardar».
- «Editar» ya no ofrece cambiar el monto de un movimiento vinculado con otro (antes lo mostraba y después lo rechazaba).

## 2.2.1

- **Extracción categorizada del lado del efectivo:** si se le ponía categoría a la entrada creada en efectivo, quedaba como un ingreso (en positivo). Ahora la categoría pasa al movimiento del banco, que queda como gasto, y la entrada se borra; igual que al categorizar el lado del banco.

## 2.2.0

- **Cargar movimientos sin conexión:** si el alta no llega al servidor, queda en el equipo, arriba de Movimientos con la marca «Pendiente», y se envía sola cuando vuelve la conexión (con la app abierta). No se duplica aunque se haya llegado a recibir. Editar y borrar siguen necesitando conexión.
- **Se puede corregir el monto de lo cargado a mano** (y si es egreso o ingreso), desde «Editar». No en transferencias, pagos ni movimientos divididos.

## 2.1.4

- **Guardar un movimiento ya no queda mudo ni duplica:** si el servidor tardaba o la conexión se cortaba, el panel quedaba abierto sin aviso y cada toque en «Guardar» creaba otro movimiento. Ahora el botón dice «Guardando…» y no responde hasta terminar, un corte o una demora de más de 20 s se avisa, y reintentar no duplica.
- **El alta responde enseguida:** las reglas se aplican al momento; el historial y la IA categorizan después de guardar (la categoría aparece al actualizar).

## 2.1.3

- **Resumen de Movimientos:** egresos e ingresos alineados por moneda; lo que no suma (transferencias, pagos de tarjeta, «no cuenta») se ve tocando el ⓘ.

## 2.1.2

- Al entrar al campo de categoría el texto queda seleccionado: se tipea directo, sin borrar antes.

## 2.1.1

- La lista de categorías en PC y iPad muestra los íconos, como en iPhone.

## 2.1.0

- **Avisos nuevos:** lo que sale bien aparece en una cápsula abajo; lo que falla, en una alerta (con «Reintentar» al actualizar una cuenta); un dato faltante se marca junto al campo.
- **Deshacer** al categorizar y al archivar una cuenta. «Recordar…» abre un panel con la palabra, en vez de la franja de arriba.
- **Categoría en el editor de movimiento (PC):** se puede tipear para buscar, incluidas las subcategorías («gas» o «combustible gas»). En iPad con teclado, tipear en la hoja escribe en el buscador.

## 2.0.129

- **Campo de categoría (PC y iPad):** al tipear queda marcada la mejor coincidencia, también si es una subcategoría, y Enter o Tab la eligen. No distingue acentos. Al entrar al campo se ve el árbol completo con la actual marcada.

## 2.0.128

- **«+ Movimiento»** viene con la cuenta de efectivo ya elegida (la de Config), y al cambiar la moneda pasa a la de efectivo de esa moneda.

## 2.0.127

- **Extracción que pasa a ser un gasto:** al cambiarle la categoría, se borra la entrada que se había creado en efectivo (o en la otra cuenta) y no se vuelve a convertir sola.
- **«+ Movimiento» sin categoría** ahora aplica las reglas y, con la categorización automática activada, el historial y la IA.

## 2.0.126

- El ↺ de Cuentas y Tarjetas sigue girando mientras el scraper corre, aunque se cambie de solapa o se refresquen los datos. Si varias cuentas usan el mismo scraper, giran todas.

## 2.0.125

- **En Tarjetas, el monto tocado abre justo los movimientos que lo forman:** los del resumen (monto a pagar) o los del consumo del período abierto, en la moneda tocada.
- El detalle del consumo se guarda en cada actualización de la tarjeta: hasta la primera después de instalar, se abre la cuenta entera y lo avisa.

## 2.0.124

- En Cuentas y Tarjetas, el monto tocado filtra también por su moneda: U$S muestra los movimientos en dólares y $ los de pesos.

## 2.0.123

- **Cuentas y Tarjetas responden igual:** tocar el monto (ARS o USD) lleva a los movimientos de esa cuenta; tocar el nombre abre su panel (editar el saldo en Cuentas, ver el resumen en Tarjetas). En Cuentas los dos toques quedan intercambiados.

## 2.0.122

- Sin cambios de funcionamiento. Se quitaron del repositorio y de su historial datos personales que habían quedado en ejemplos, textos de ayuda y notas.

## 2.0.121

- **Se quitaron del código las correcciones de datos viejos** (signos, duplicados, saldos y similares). Las bases que ya pasaron por la 2.0.120 no cambian; un backup anterior que se restaure ya no se corrige solo.
- Las tablas y columnas que creaban esas migraciones ahora se crean al iniciar la base. Se mantienen las categorías iniciales y el cifrado de credenciales.
- Los ejemplos en comentarios usan datos inventados.

## 2.0.120

- **Cocos ya no duplica movimientos al cambiar de cuenta:** se reconocen por el id de Cocos aunque se hayan guardado con otra cuenta.
- **Limpieza de una sola vez:** se borran las copias que habían quedado sueltas en la fuente «cocos» cuando el mismo movimiento ya estaba en la cuenta.
- **Cada movimiento va a la cuenta de su moneda** (la de pesos si no hay otra); antes iba a la primera vinculada, que podía ser la de dólares.
- Si el scraper no tiene ninguna cuenta vinculada, no importa movimientos y lo dice en el log.

## 2.0.119

- **Tirar para actualizar en todas las solapas:** antes solo andaba en Hoy. Ahora también en Movimientos (incluidas Transferencias y Duplicados, y arrancando sobre una fila), Pagos, Presupuesto y Gráficos. Config queda afuera.
- **Recargar la página (Ctrl-R / ⌘R) deja la solapa abierta** en vez de volver a Hoy. Abrir la app de nuevo sigue arrancando en Hoy.
- La versión interna de la app había quedado en 2.0.115; como versiona la copia local de los archivos, se alineó con la del add-on.


- **El saldo de Cocos se actualiza en la cuenta:** el scraper lo leía pero no lo guardaba. Ahora lo escribe en la cuenta vinculada (con saldo automático activado) y el log dice en cuál quedó.

## 2.0.117

- **Cocos no pierde la cuenta al renovar la sesión:** cuando el token vencía y se renovaba, esa corrida consultaba los movimientos sin número de cuenta.
- **«Borrar sesión» vuelve a funcionar:** daba error con todos los scrapers, y en Cocos, InvertirOnline y BBVA Tarjetas además rechazaba el banco.

## 2.0.116

- **Cocos puede usar el Chrome del add-on, sin la Mac:** con «Chrome local abierto aparte» tildado y la URL del WebDriver remoto vacía, si Cloudflare bloquea la conexión directa se reintenta desde ese Chrome. Antes la casilla aparecía pero Cocos la ignoraba.

## 2.0.115

- **Tocar el aviso de un pago por vencer abre ese pago:** antes solo abría Hoy. Ahora aparecen directo sus opciones («Pagado, a confirmar», «Pagado», «Ver en Pagos»). iOS no admite botones dentro de la notificación, así que son dos toques. Si el pago ya no está pendiente, lo dice. Los avisos de tarjetas siguen abriendo Hoy.
- **Número en el ícono de la app:** cuántos pagos y tarjetas sin pagar vencen en los próximos 30 días, más los vencidos; los marcados «a confirmar» no cuentan. Los días se cambian en Config → Avisos (0 = sin número). Se actualiza al usar la app y con cada aviso push. En iPhone necesita la app en la pantalla de inicio y las notificaciones permitidas.
- Sin conexión, abrir la app desde un aviso usa la copia guardada en vez de fallar.

## 2.0.114

- Se borró el filtro cruzado de Gráficos que quedó sin uso desde la 2.0.113 (el aviso «categoría ×» arriba de los gráficos, el gris de las porciones no elegidas y la vista de subcategorías de la torta).
- Tocar una barra de «Egresos por categoría — mes a mes» con un mes elegido arriba no mostraba nada: ese gráfico siempre muestra la ventana de meses y el clic mandaba igual el mes de arriba. Ahora lo ignora, como el gráfico.
- Todos los gráficos que abren sus movimientos muestran la manito al pasar el mouse (antes solo cuatro).

## 2.0.113

- **Tocar un gráfico muestra sus movimientos, en todos:** antes algunos filtraban el resto de los gráficos (categorías, mes a mes, fuente, persona) y otros no hacían nada (Presupuesto vs. real, mensual de egresos e ingresos, Top 15, los personalizados). Ahora tocar cualquier barra, porción o punto abre Movimientos con exactamente los movimientos que lo forman, con una etiqueta que dice de dónde vienen («5 movimientos de Restaurante · Nov 26»). El Forecast queda sin clic porque es futuro.
- La lista sale del mismo filtro y la misma cuenta que el gráfico (rango de meses, cuenta, persona, moneda, sin transferencias ni pagos de tarjeta, egresos netos de devoluciones), así suma lo mismo que la barra. Nuevo endpoint `/api/stats/ids`. Única diferencia: un movimiento dividido en partes aparece entero en la lista.

## 2.0.112

- **Ciclo de cobro automático:** cada período empieza el día en que entró el sueldo del mes anterior (la categoría del sueldo se elige en Config → Pagos y período; si llega partido, cuenta el primer pago). Los cobros chicos (ajustes) se ignoran: los de menos de un monto configurable o, si no se pone, menos del 20 % del sueldo de ese mes. Cada cobro va al período cuya fecha esperada le queda más cerca, así el sueldo de diciembre cobrado a mediados de diciembre abre enero.
- Para los meses en que todavía no entró el sueldo, el período empieza el N-ésimo día hábil antes de fin de mes (2 = anteúltimo), salteando fines de semana y feriados nacionales (bajados de ArgentinaDatos).
- **Lista de Períodos en Config:** muestra cuándo empieza y termina cada uno y de dónde salió (entró el sueldo, día hábil, a mano). La fecha se puede corregir a mano y ↺ la vuelve a automático. Los períodos pasados quedan guardados (tabla `periodos_cobro`) y no cambian si después cambia la regla.
- Reemplaza al modelo anterior («los últimos N días del mes» + excepciones `AAAA-MM = días`), que no podía representar un cobro a mitad de mes. Hoy toma los bordes del período directamente de esa lista.

## 2.0.111

- **«+ Movimiento» de Hoy ya no te lleva a Movimientos:** abre el panel de alta ahí mismo (el mismo que usa el celular) y, al guardar, Hoy se actualiza. El de la pantalla Movimientos sigue agregando la fila en la tabla.
- **Los chips de las listas de Config se editan en el lugar:** doble clic (o mantener apretado en el celular) sobre un chip, como las excepciones del ciclo de cobro o las categorías de ingreso, lo vuelve un campo; Enter o salir guarda, Esc cancela y vacío lo quita. Ya no hace falta borrarlo y volver a cargarlo.

## 2.0.110

- **La app se trababa 15 s por cada log escrito con una transacción abierta:** el handler que guarda los logs en `app_log` abría una segunda conexión a la DB dentro de un `with _conn()` del mismo thread; SQLite no le daba la escritura, esperaba el `busy_timeout` entero (15 s) con el lock tomado y fallaba en silencio (el log se perdía). Toda la app quedaba esperando: importar el resumen de BBVA USD tardaba ~2 minutos (15 s por movimiento fusionado) y una pantalla cortó con «No se pudo obtener el lock de DB … tras 30s». Ahora esos logs se encolan y se escriben apenas se cierra la transacción (la misma importación: menos de 1 s, y los logs quedan guardados). Aplica a `db.py` y `scrapers_db.py`.

## 2.0.109

- **Resumen PDF de BBVA USD:** el scraper de BBVA ahora también baja el resumen unificado (Caja de Ahorros Euros – Cuenta Corriente Pesos – Caja de Ahorros Dólares) y toma solo la sección en dólares, para la cuenta mapeada a USD (BBVA USD). Usa la misma ventana de meses y el mismo guardado de archivos que el de pesos, y se fusiona con los movimientos que ya trajo el scraper (el PDF manda y hereda categoría, persona y transferencias). Antes ese resumen se salteaba porque el parser solo leía pesos.
- Nuevo parser «BBVA Cuenta USD» (`bbva_cuenta_usd`) para subir ese PDF a mano desde la cuenta; el mes del resumen es el del cierre.
- El parser de la cuenta BBVA deduce el año del cierre aunque el resumen no traiga la tabla de transferencias (antes podía tomar un año equivocado, p. ej. el de vencimiento de un acuerdo).

## 2.0.108

- **Resúmenes PDF con el diseño de Config:** cada cuenta se veía como un título de sección suelto, con mucho espacio entre una y otra. Ahora las cuentas son filas que se despliegan (›) dentro del mismo grupo «Resúmenes PDF», como en el resto de Config; los resúmenes de cada cuenta aparecen con sangría. DESIGN.md actualizado.
- «1 movimiento» en singular en la lista de resúmenes.

## 2.0.107

- **Resúmenes PDF en el orden de las cuentas:** en Config → Importación las cuentas salían por orden alfabético y las archivadas quedaban mezcladas. Ahora siguen el mismo orden que la lista de Cuentas, con las archivadas al final y marcadas «(archivada)».

## 2.0.106

- **Resúmenes PDF plegados por cuenta:** la lista de Config → Importación se hacía muy larga. Ahora cada cuenta muestra su nombre y cuántos resúmenes tiene, y se abre al tocarla.

## 2.0.105

- **Los resúmenes importados se guardan:** el PDF (o XLSX/CSV) de cada importación queda en los datos del usuario, por cuenta, tanto el que baja el scraper como el que subís a mano. En Config → Importación → «Resúmenes PDF» se pueden ver, descargar y borrar (borra la importación con sus movimientos y el archivo).
- **Resúmenes ya importados:** el scraper de BBVA y el de Amex vuelven a bajar, solo para guardarlos, los que están dentro de su ventana de resúmenes; no reimporta movimientos. Los subidos a mano se guardan al volver a subirlos.
- **Purga:** cada 15 días se borran los archivos de más de 24 meses (configurable: 12, 24, 36 o siempre). Los movimientos quedan.
- **Backup y restauración con los resúmenes:** el backup completo (.zip) incluye los archivos, y tanto el del usuario como el del administrador se restauran de disco a disco, sin cargar el .zip en memoria. Topes: 1 GB por usuario y 4 GB el completo.
- **Cantidad de movimientos por importación:** figuraba al doble; ahora muestra los que tiene.

## 2.0.104

- **Movimientos duplicados en Cocos:** Cocos informa algunos movimientos primero sin identificador y días después con el definitivo (a veces con otra fecha o descripción), y se cargaban dos veces. Ahora se reconocen como el mismo (mismo monto, hasta 3 días de diferencia, uno a uno). Si el primero quedó como «Movimiento Cocos», toma el nombre real. Los duplicados ya cargados no se borran solos.

## 2.0.103

- **Consumos duplicados en las tarjetas BBVA:** cuando un consumo pasaba de autorizado a liquidado y BBVA le cambiaba el texto («help.hbomax.com» → «help hbomax com», «AUTOPISTAS URBANAS» → «AUTOPISTAS URBAN 000…»), se cargaba dos veces. Ahora se reconocen como el mismo consumo (misma tarjeta, fecha, monto y comienzo del comercio, uno a uno). Los duplicados ya cargados no se borran solos.

## 2.0.102

- **Tarjeta MP y Reservas con la barra de estado del scraper de MP:** en Hoy, la cuenta Tarjeta MP y las Reservas de MP ahora muestran la barrita de estado del scraper que las alimenta (verde = último run OK, roja = falló, amarilla = atrasado), igual que la cuenta MercadoPago. También tienen el botón para forzar la actualización, que corre el scraper de MP. No quedan vinculadas al scraper, para que el scheduler no les mande los movimientos de la cuenta MercadoPago: solo muestran su estado.

## 2.0.101

- **Vencimiento de la Tarjeta MP en el widget de Tarjetas:** nuevo campo en la config del scraper de MP, «Tarjeta MP — día de vencimiento». Con ese dato, la Tarjeta MP se muestra igual que las tarjetas con PDF. Se ve el monto del último resumen cerrado (las cuotas entre los dos últimos cierres), su vencimiento, el tilde ✓ Pagada cuando se detectó el pago, y el próximo cierre y vencimiento. También entra en «Próximos vencimientos» y en los avisos push. El resumen se arma al vuelo con los días de cierre y vencimiento, sin PDF. Con el campo vacío no cambia nada: solo se muestra el consumo.

## 2.0.100

- **El pago del resumen de la Tarjeta MP se detecta solo:** Mercado Pago no lo informa como un pago; llega por el reporte de liquidaciones como un débito sin descripción («Egreso») en la cuenta MercadoPago. En cada run del scraper de MP, un «Egreso» que coincide exactamente con lo adeudado en la tarjeta a esa fecha (la suma de las cuotas hasta el cierre menos lo ya pagado) se marca como **Pago de Tarjeta**: pasa a llamarse «Pago Tarjeta MP» (salvo que le hayas editado la descripción), se crea la acreditación «Pago desde MercadoPago» en la cuenta Tarjeta MP y quedan vinculados, igual que los pagos de BBVA o Amex. Así no cuenta como gasto y las compras no se cuentan dos veces. No necesita el día de cierre.
- Los pagos ya cargados se corrigen en la primera corrida (por ejemplo, los «Egreso» del 06/11 y del 09/12).

## 2.0.99

- **Tarjeta Mercado Pago como cuenta propia:** el scraper de MP ya no descarta las compras hechas con la tarjeta de crédito de Mercado Pago (emisor «Tarjeta Mercado Pago»); las carga en la cuenta **«Tarjeta MP»**, que se crea sola como tarjeta de crédito. Las otras tarjetas de crédito se siguen descartando porque vienen de sus PDF.
- **Una fila por cuota, como en los resúmenes:** una compra en 2 cuotas genera «… CUOTA 01/02» en la fecha de compra y «… CUOTA 02/02» un mes después, cuando le toca (la búsqueda mira 25 meses para atrás, así llegan todas). El monto es lo realmente cobrado, con los descuentos aplicados. Entran en el widget de cuotas pendientes.
- **Consumo del período abierto:** nuevo campo en la config del scraper de MP, «Tarjeta MP — día de cierre». Con ese día se calcula el consumo del período en la cuenta; vacío = mes calendario. Se actualiza en cada run aunque no haya compras nuevas.
- Las compras con la tarjeta no tocan el saldo de la cuenta MercadoPago (no salen del disponible).

## 2.0.98

- **Los saldos respetan Config → Interfaz → Decimales.** Los saldos de Cuentas y los consumos de Tarjetas tenían su propia regla: menos de 10.000 se mostraba con centavos, en cualquier moneda. Por eso «U$S 1.891,23» de Efectivo o «U$S 19,12» salían con decimales al lado de otros saldos sin ellos. Ahora usan la misma preferencia de decimales que el resto de los montos de la app.

## 2.0.97

- Hoy → Tarjetas: «Próx. venc.» ahora va siempre en su propia línea, debajo del consumo. Antes seguía al consumo en la misma línea y saltaba de renglón solo cuando el consumo era largo (con pesos y dólares), así que una tarjeta lo mostraba de una forma y otra de otra.

