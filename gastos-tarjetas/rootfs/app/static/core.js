// iOS Safari solo aplica :active si hay algún listener de toque en la página.
document.addEventListener("touchstart", () => {}, { passive: true });

// Mantener apretado (táctil) = doble clic: lo que en escritorio se renombra o edita
// con doble clic (chips de categoría, palabras clave) se hace en iPhone/iPad
// manteniendo el dedo ~½ s sobre un elemento con la clase .al-mantener. Dispara su
// "dblclick" de siempre y se come el toque que sigue, para no filtrar a la vez.
(() => {
  let t = null, x0 = 0, y0 = 0, comerClick = false;
  const cancelar = () => { clearTimeout(t); t = null; };
  document.addEventListener("touchstart", e => {
    const el = e.target.closest?.(".al-mantener");
    if (!el || e.touches.length !== 1) return;
    x0 = e.touches[0].clientX; y0 = e.touches[0].clientY;
    cancelar();
    t = setTimeout(() => {
      t = null; comerClick = true;
      el.dispatchEvent(new MouseEvent("dblclick", { bubbles: true, cancelable: true }));
    }, 500);
  }, { passive: true });
  document.addEventListener("touchmove", e => {
    if (t && Math.hypot(e.touches[0].clientX - x0, e.touches[0].clientY - y0) > 10) cancelar();
  }, { passive: true });
  document.addEventListener("touchend", cancelar, { passive: true });
  document.addEventListener("touchcancel", cancelar, { passive: true });
  document.addEventListener("click", e => {
    if (comerClick) { comerClick = false; e.stopPropagation(); e.preventDefault(); }
  }, true);
})();
/* core.js — piezas comunes de la interfaz de SnapBudget, usadas por todas las
   solapas: llamadas a la API, avisos y diálogos, formatos, listas, orden de
   tablas y gráficos. Se carga antes que app.js (script clásico: todo lo que
   define acá queda global). No ejecuta nada al cargar salvo el atajo Esc de los
   diálogos. */

// ── API ─────────────────────────────────────────────────────────────────────
const BASE = window.INGRESS_PREFIX || "";

// Pedidos en curso: la precarga de Gastos espera a que el resto termine.
let _fetchPendientes = 0;

// Única puerta a la API: antepone BASE (ingress), lleva la cuenta de pedidos
// en curso y, con `json`, manda el cuerpo como JSON con su encabezado.
// Devuelve el Response tal cual: cada llamador decide qué hacer con r.ok.
function api(path, opts = {}) {
  const { json, ...init } = opts;
  if (json !== undefined) {
    init.headers = { "Content-Type": "application/json", ...(init.headers || {}) };
    init.body = JSON.stringify(json);
  }
  // Pedidos de lectura idénticos y simultáneos (p. ej. /api/cuentas lo piden seis
  // cargadores a la vez al abrir Config) comparten un solo viaje al servidor. Cualquier
  // escritura vacía la lista: lo que se lea después ya ve el cambio.
  const lectura = !init.method && !init.body && !init.signal && Object.keys(init).length === 0;
  if (!lectura) _enCurso.clear();
  else {
    let p = _enCurso.get(path);
    if (!p) {
      _fetchPendientes++;
      p = _leer(path).finally(() => { _fetchPendientes--; if (_enCurso.get(path) === p) _enCurso.delete(path); });
      _enCurso.set(path, p);
    }
    return p.then(r => r.clone());
  }
  _fetchPendientes++;
  return fetch(BASE + path, init).finally(() => { _fetchPendientes--; });
}
const _enCurso = new Map();

// Lo que necesita el formulario de alta se guarda para poder cargar un movimiento
// sin conexión. Con copia guardada, no se espera más de 8 s al servidor.
const _SIN_RED = new Set(["/api/cuentas", "/api/config/efectivo", "/api/config/usuarios",
  "/api/categorias", "/api/categorias/hierarchy", "/api/categorias/emojis"]);
function _leer(path) {
  if (!_SIN_RED.has(path) || !window.USER_KEY) return fetch(BASE + path);
  const clave = `offline:${window.USER_KEY}:${path}`;
  let copia = null;
  try { copia = localStorage.getItem(clave); } catch { /* sin almacenamiento */ }
  return fetch(BASE + path, copia ? { signal: AbortSignal.timeout(8000) } : {}).then(async r => {
    if (r.ok) { try { localStorage.setItem(clave, await r.clone().text()); } catch { /* lleno */ } }
    return r;
  }, e => {
    if (copia) return new Response(copia, { headers: { "Content-Type": "application/json" } });
    throw e;
  });
}

// Lo último que mostró Hoy queda guardado en el navegador (por usuario: la clave
// lleva USER_KEY, que pone el servidor). Al abrir la app se dibuja al instante y se
// reemplaza cuando llega lo del servidor. Solo en la primera carga de cada pedido:
// después de un cambio se dibuja directo lo nuevo (si no, asomaría el valor viejo).
// Devuelve el JSON fresco (o null si el pedido falló).
const _CACHE_PREF = "hoy-cache:" + (window.USER_KEY || "") + ":";
const _cacheUsado = new Set();
async function _apiConCache(path, render) {
  const clave = _CACHE_PREF + path;
  let previo = null;
  if (window.USER_KEY && !_cacheUsado.has(path)) {
    _cacheUsado.add(path);
    try { previo = localStorage.getItem(clave); } catch { /* sin almacenamiento */ }
    if (previo) { try { render(JSON.parse(previo)); } catch (e) { console.warn("cache", path, e); previo = null; } }
  }
  const r = await api(path);
  if (!r.ok) return null;
  const txt = await r.text();
  if (window.USER_KEY) { try { localStorage.setItem(clave, txt); } catch { /* lleno o privado */ } }
  const data = JSON.parse(txt);
  if (txt !== previo) render(data);
  return data;
}
// Al salir se borra lo guardado (la próxima persona en el navegador no lo ve).
function _borrarCacheHoy() {
  try {
    Object.keys(localStorage).filter(k => k.startsWith("hoy-cache:") || k.startsWith("offline:")).forEach(k => localStorage.removeItem(k));
  } catch { /* sin almacenamiento */ }
}

// ── Texto seguro ──────────────────────────────────────────────────────────────
function escHtml(s) {
  return String(s||"").replace(/&/g,"&amp;").replace(/</g,"&lt;").replace(/>/g,"&gt;").replace(/"/g,"&quot;").replace(/'/g,"&#39;");
}

// ── Avisos y diálogos ─────────────────────────────────────────────────────────
// Diálogos (una sola forma de abrir y cerrar).
// Los fijos del HTML se muestran y ocultan; los armados en JS (_buildDialog) se
// crean y se quitan. En todos, clic en el fondo o Esc cierran el de más arriba
// llamando a su función de cierre (que además limpia su estado).
const _dlgStack = [];
// Avisos, según DESIGN.md «Aviso y confirmación»:
//  · salió bien / aviso → cápsula abajo, que se va sola (extra.acciones: Deshacer…)
//  · falló algo         → alerta que hay que cerrar (extra.reintentar, extra.titulo)
//  · falta un dato      → errorCampo(), junto al campo
const _ICONO_AVISO = {
  ok:   '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
  warn: '<path d="M12 7v6M12 17v.2"/>',
  info: '<path d="M12 11v6M12 7v.2"/>',
};
function showToast(msg, type = "ok", duration = 3500, extra = {}) {
  const texto = String(msg).replace(/^[✓✗❌]\s*/u, "");
  if (type === "err" && window.askConfirm) return _alertaError(texto, extra);
  const el = document.getElementById("toast");
  const acciones = extra.acciones || [];
  el.innerHTML = `<svg class="toast-icono" viewBox="0 0 24 24" aria-hidden="true">${_ICONO_AVISO[type] || _ICONO_AVISO.info}</svg>
    <span class="toast-msg">${escHtml(texto)}</span>`;
  acciones.forEach(a => {
    const b = document.createElement("button");
    b.type = "button"; b.className = "toast-accion"; b.textContent = a.label;
    b.onclick = e => { e.stopPropagation(); _ocultarToast(el); a.onClick(); };
    el.appendChild(b);
  });
  el.className = `toast toast-${type} show`;
  el.setAttribute("role", "status");
  el.setAttribute("aria-live", "polite");
  clearTimeout(el._t); clearTimeout(el._s);
  const ms = acciones.length ? Math.max(duration, 8000) : duration || 3500;
  const esperar = () => { clearTimeout(el._t); el._t = setTimeout(() => _ocultarToast(el), ms); };
  esperar();
  el.onclick = () => _ocultarToast(el);
  // Con botones no se va mientras se los está por usar.
  el.onmouseenter = el.onfocusin = acciones.length ? () => clearTimeout(el._t) : null;
  el.onmouseleave = el.onfocusout = acciones.length ? esperar : null;
}
const _erroresAbiertos = new Set();
function _alertaError(texto, { reintentar, titulo } = {}) {
  if (_erroresAbiertos.has(texto)) return;   // el mismo error no se apila
  _erroresAbiertos.add(texto);
  const corto = !titulo && texto.length <= 60;
  askConfirm(corto ? "" : texto, {
    title: titulo || (corto ? texto : "No se pudo completar"),
    confirmLabel: reintentar ? "Reintentar" : "Entendido",
    cancelLabel: "Ahora no", unico: !reintentar,
  }).then(si => { _erroresAbiertos.delete(texto); if (si && reintentar) reintentar(); });
}
// Dato que falta o está mal: el mensaje va debajo del campo y se va al corregirlo.
function errorCampo(campo, msg) {
  if (!campo) return showToast(msg, "warn");
  campo._quitarError?.();
  const p = document.createElement("span");
  p.className = "campo-error"; p.id = "err-" + (errorCampo.seq = (errorCampo.seq || 0) + 1);
  p.setAttribute("role", "alert"); p.textContent = msg;
  const tras = campo.closest("label") || campo;
  tras === campo ? campo.after(p) : tras.appendChild(p);
  campo.setAttribute("aria-invalid", "true");
  campo.setAttribute("aria-describedby", p.id);
  campo._quitarError = () => {
    p.remove(); campo.removeAttribute("aria-invalid"); campo.removeAttribute("aria-describedby");
    campo.removeEventListener("input", campo._quitarError);
    campo.removeEventListener("change", campo._quitarError);
    campo._quitarError = null;
  };
  campo.addEventListener("input", campo._quitarError);
  campo.addEventListener("change", campo._quitarError);
  campo.focus({ preventScroll: true });
  p.scrollIntoView({ block: "nearest" });
}
// Sale con la misma curva con que entró (el aviso baja y se va hacia arriba).
function _ocultarToast(el) {
  if (!el.classList.contains("show")) return;
  el.classList.add("saliendo");
  clearTimeout(el._s);
  el._s = setTimeout(() => el.classList.remove("show", "saliendo"), 240);
}
// Fondo trabado mientras haya un panel, hoja, menú o confirmación abiertos: deslizar
// dentro de ellos no debe mover la lista de atrás. En iPhone/iPad `overflow: hidden`
// no alcanza: el body se fija en su lugar y al cerrar se vuelve a la misma altura.
let _fondoTrabado = null;
function _syncFondo() {
  const abierto = [...document.querySelectorAll(".modal-overlay:not(.fantasma), .modal-backdrop:not(.fantasma)")]
    .some(e => e.isConnected && e.style.display !== "none" && getComputedStyle(e).display !== "none");
  const html = document.documentElement, body = document.body;
  if (abierto && !_fondoTrabado) {
    _fondoTrabado = { y: window.scrollY };
    html.classList.add("fondo-trabado");
    if (matchMedia("(pointer: coarse)").matches) {
      _fondoTrabado.fijo = true;
      Object.assign(body.style, { position: "fixed", top: `-${_fondoTrabado.y}px`, left: "0", right: "0" });
    }
  } else if (!abierto && _fondoTrabado) {
    const { y, fijo } = _fondoTrabado;
    _fondoTrabado = null;
    html.classList.remove("fondo-trabado");
    if (fijo) {
      Object.assign(body.style, { position: "", top: "", left: "", right: "" });
      window.scrollTo({ top: y, behavior: "instant" });
    }
  }
}
window._syncFondo = _syncFondo;
// Capa más alta entre los diálogos abiertos (menos `salvo`).
function _zTope(salvo) {
  return Math.max(0, ..._dlgStack.map(d => d.el !== salvo && d.el.isConnected && d.el.style.display !== "none"
    ? parseInt(getComputedStyle(d.el).zIndex) || 0 : 0));
}
window._zTope = _zTope;
function _showDialog(el, onClose) {
  if (typeof el === "string") el = document.getElementById(el);
  const i = _dlgStack.findIndex(d => d.el === el);
  if (i >= 0) _dlgStack.splice(i, 1);
  // Lo que se abre queda siempre encima de lo que ya estaba abierto (p. ej. «Probar»
  // desde el panel de una categoría): con la misma capa ganaría el que está después
  // en la página, y los diálogos fijos del HTML están antes que los armados en JS.
  el.style.zIndex = "";
  el.style.display = "";
  const base = parseInt(getComputedStyle(el).zIndex) || 0;
  const tope = _zTope(el);
  if (tope >= base) el.style.zIndex = String(tope + 1);
  _dlgStack.push({ el, onClose });
  el.onclick = e => { if (e.target === el) onClose(); };
  _syncFondo();
  return el;
}
function _hideDialog(el) {
  if (typeof el === "string") el = document.getElementById(el);
  if (!el) return;
  const i = _dlgStack.findIndex(d => d.el === el);
  if (i >= 0) _dlgStack.splice(i, 1);
  _fantasma(el);
  if (el.dataset.dialogJs) el.remove(); else { el.style.display = "none"; el.style.zIndex = ""; }
  _syncFondo();
}
function _buildDialog(id, html, onClose) {
  _hideDialog(id);
  const el = document.createElement("div");
  el.id = id;
  el.className = "modal-backdrop";
  el.dataset.dialogJs = "1";
  el.innerHTML = html;
  document.body.appendChild(el);
  return _showDialog(el, onClose);
}
// Panel de edición: diálogo centrado en escritorio y hoja inferior en celular, con
// el mismo aspecto que el panel de Gastos (.gp-box / .gp-body / .gp-footer).
// cuerpo: nodos con los campos (labels de .gp-body). acciones: [{label, primary,
// aparte (🗑 chico a la izquierda), onClick(cerrar)}]. Esc o tocar afuera cierran.
function _abrirPanel(id, titulo, cuerpo, acciones, origen) {
  const cerrar = () => { _hideDialog(id); origen?.focus({ preventScroll: true }); };
  const fondo = _buildDialog(id, "", cerrar);
  fondo.className = "modal-overlay panel-hoja";
  const box = document.createElement("div");
  box.className = "modal-box gp-box";
  box.setAttribute("role", "dialog"); box.setAttribute("aria-modal", "true");
  box.setAttribute("aria-labelledby", id + "-titulo");
  const head = document.createElement("div"); head.className = "modal-header";
  const h = document.createElement("h3"); h.className = "modal-title"; h.id = id + "-titulo"; h.textContent = titulo;
  const x = document.createElement("button"); x.type = "button"; x.className = "modal-close";
  x.setAttribute("aria-label", "Cerrar"); x.textContent = "✕"; x.onclick = cerrar;
  // En táctil la barra de arriba es la de iOS: Cancelar · título · Guardar (o Listo
  // si no hay nada que guardar); la acción principal sale del pie. Ver DESIGN.md.
  const cancelar = document.createElement("button"); cancelar.type = "button";
  cancelar.className = "hdr-accion hdr-izq"; cancelar.textContent = "Cancelar"; cancelar.onclick = cerrar;
  const ppal = acciones.find(a => a.primary);
  const ok = document.createElement("button"); ok.type = "button"; ok.className = "hdr-accion hdr-der";
  ok.textContent = ppal ? ppal.label.replace(/^[^\p{L}\p{N}]+/u, "") : "Listo";
  ok.onclick = ppal ? () => ppal.onClick(cerrar) : cerrar;
  if (ppal) head.append(cancelar);
  head.append(h, x, ok);
  const body = document.createElement("div"); body.className = "modal-body gp-body";
  body.append(...[].concat(cuerpo));
  const pie = document.createElement("div"); pie.className = "modal-footer gp-footer";
  for (const a of acciones) {
    const b = document.createElement("button"); b.type = "button";
    b.className = a.aparte ? "btn-aparte" : "btn" + (a.primary ? " btn-primary" : "");
    b.textContent = a.label;
    b.onclick = () => a.onClick(cerrar);
    pie.appendChild(b);
  }
  box.append(head, body, pie);
  fondo.appendChild(box);
  // Foco en el panel (no en un campo: en el celular abriría el teclado tapando todo).
  box.tabIndex = -1; box.focus({ preventScroll: true });
  return { fondo, box, body, cerrar };
}
// Campo de panel: <label>Texto <control></label> (etiqueta arriba, a todo el ancho).
function _campoPanel(texto, control) {
  const l = document.createElement("label");
  l.append(texto, control);
  return l;
}
// Interruptor de panel: fila con texto a la izquierda y switch a la derecha.
function _switchPanel(texto, checked) {
  const l = document.createElement("label"); l.className = "gp-recordar";
  const t = document.createElement("span"); t.textContent = texto;
  const i = document.createElement("input"); i.type = "checkbox"; i.className = "switch";
  i.setAttribute("role", "switch"); i.checked = !!checked;
  l.append(t, i);
  return { fila: l, input: i };
}

// Hoja inferior con una lista de opciones (celular). items: [{label, glyph
// (elemento opcional), active, onClick}]. Esc, tocar afuera o elegir la cierran;
// el foco vuelve a `origen`.
function _abrirHoja(id, titulo, items, origen, onClose) {
  const cerrar = () => { _hideDialog(id); onClose?.(); origen?.focus({ preventScroll: true }); };
  const fondo = _buildDialog(id, "", cerrar);
  fondo.classList.add("hoja-fondo");
  const hoja = document.createElement("div");
  hoja.className = "hoja";
  hoja.setAttribute("role", "dialog");
  hoja.setAttribute("aria-modal", "true");
  hoja.setAttribute("aria-label", titulo);
  const h = document.createElement("p"); h.className = "hoja-titulo"; h.textContent = titulo;
  hoja.appendChild(h);
  items.forEach(it => {
    const b = document.createElement("button");
    b.type = "button"; b.className = "hoja-item" + (it.active ? " active" : "");
    if (it.active) b.setAttribute("aria-current", "page");
    if (it.glyph) b.appendChild(it.glyph);
    const t = document.createElement("span"); t.textContent = it.label;
    b.appendChild(t);
    b.onclick = () => { _hideDialog(id); onClose?.(); it.onClick(); origen?.focus({ preventScroll: true }); };
    hoja.appendChild(b);
  });
  fondo.appendChild(hoja);
  // Listas largas: buscador arriba (sin acentos ni mayúsculas). La hoja conserva su
  // alto mientras se filtra, para que no salte.
  if (items.length > 8) {
    const norm = t => (t || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
    const bus = document.createElement("div");
    bus.className = "buscador hoja-buscador";
    bus.innerHTML = `<label class="buscador-campo"><svg class="buscador-lupa" viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="M20 20l-3.5-3.5"/></svg>` +
      `<input type="search" placeholder="Buscar" aria-label="Buscar en ${escHtml(titulo)}" autocomplete="off" autocorrect="off" spellcheck="false" enterkeyhint="search">` +
      `<button type="button" class="buscador-x" tabindex="-1" aria-label="Borrar búsqueda"><svg viewBox="0 0 24 24" aria-hidden="true"><path d="M8 8l8 8M16 8l-8 8"/></svg></button></label>`;
    h.after(bus);
    const inp = bus.querySelector("input");
    const vacio = document.createElement("p"); vacio.className = "hoja-vacia"; vacio.textContent = "Sin resultados"; vacio.hidden = true;
    hoja.appendChild(vacio);
    hoja.style.minHeight = hoja.offsetHeight + "px";
    inp.addEventListener("input", () => {
      const q = norm(inp.value.trim());
      let n = 0;
      hoja.querySelectorAll(".hoja-item").forEach(b => { const ok = !q || norm(b.textContent).includes(q); b.hidden = !ok; if (ok) n++; });
      vacio.hidden = n > 0;
    });
    hoja.addEventListener("keydown", e => {
      if (e.target !== inp && e.key.length === 1 && e.key !== " " && !e.metaKey && !e.ctrlKey && !e.altKey) inp.focus();
    });
    inp.addEventListener("keydown", e => {
      if (e.key === "Enter") { e.preventDefault(); hoja.querySelector(".hoja-item:not([hidden])")?.click(); }
    });
  }
  // Arranca en la opción elegida (listas largas, como las categorías).
  const actual = hoja.querySelector(".hoja-item.active") || hoja.querySelector(".hoja-item");
  actual?.focus({ preventScroll: true });
  actual?.scrollIntoView({ block: "center" });
  return fondo;
}
// Confirmación: el mismo diálogo que askConfirm (alerta de iOS en táctil). titulo =
// la pregunta; opts.mensaje = explicación; confirmLabel = el verbo de la acción.
function showConfirm(titulo, onConfirm, opts = {}) {
  const { mensaje = "", ...resto } = opts;
  // Devuelve si se confirmó (para quien necesite deshacer algo al cancelar).
  return askConfirm(mensaje, { title: titulo, ...resto }).then(ok => { if (ok) onConfirm(); return !!ok; });
}
// «Recordar» (desde la cápsula al categorizar): panel con la palabra editable.
function showLearnPrompt(keyword, categoria, onConfirm) {
  const inp = document.createElement("input");
  inp.type = "text"; inp.value = keyword;
  const agregar = cerrar => {
    const v = inp.value.trim();
    if (!v) return errorCampo(inp, "Escribí la palabra a recordar.");
    cerrar(); onConfirm(v);
  };
  const panel = _abrirPanel("recordar-panel", "Recordar categoría",
    [_campoPanel(`Cuando aparezca esta palabra, usar «${categoria}»`, inp)],
    [{ label: "Agregar", primary: true, onClick: agregar }]);
  inp.addEventListener("keydown", e => { if (e.key === "Enter") { e.preventDefault(); agregar(panel.cerrar); } });
}
document.addEventListener("keydown", e => {
  if (e.key === "Escape" && _dlgStack.length) _dlgStack[_dlgStack.length - 1].onClose();
});

// ── Formatos de números, montos y fechas ──────────────────────────────────────
function _fmtNum(n) {
  return (+n||0).toLocaleString("es-AR",{minimumFractionDigits:0,maximumFractionDigits:0});
}
function _fmtNum2(n) {
  return (+n||0).toLocaleString("es-AR",{minimumFractionDigits:_montoDecimals,maximumFractionDigits:_montoDecimals});
}
// Para inputs editables de montos: nunca redondea (preserva el valor guardado),
// pero tampoco fuerza decimales si el número es entero. Independiente del pref.
function _fmtAmountInput(n) {
  return (+n||0).toLocaleString("es-AR",{minimumFractionDigits:0,maximumFractionDigits:2});
}
// Saldos: mismos decimales que el resto de los montos (Config → Interfaz → Decimales)
function _fmtSaldo(n) { return _fmtNum2(n); }
// Monto con símbolo: "$ 1.234" / "U$S 1.234" (decimales según Config → Interfaz)
function _fmtMoney(n, moneda) {
  return `${moneda === "USD" ? "U$S" : "$"} ${_fmtNum2(n)}`;
}
function _fmtPagoMonto(p) {
  if (p.monto == null || p.monto === "") return "";
  return _fmtMoney(p.monto, p.moneda);
}
// Formato compacto para el título: K/M sin decimales innecesarios.
function _fmtCompactKM(v) {
  const n = Math.abs(+v || 0);
  if (n >= 1e6) return (v / 1e6).toFixed(1).replace(/\.0$/, "") + "M";
  if (n >= 1e3) return Math.round(v / 1e3) + "K";
  return String(Math.round(v || 0));
}
// dd/mm/aaaa (formato único de fechas en las tablas); "mm/aa" si short
function _fmtDMY(iso, short) {
  const m = String(iso || "").slice(0, 10).match(/^(\d{4})-(\d{2})-(\d{2})$/);
  if (!m) return String(iso || "");
  return short ? `${m[2]}/${m[1].slice(2)}` : `${m[3]}/${m[2]}/${m[1]}`;
}
function _fmtMes(ym) {
  const [y,m] = ym.split("-");
  return ["Ene","Feb","Mar","Abr","May","Jun","Jul","Ago","Sep","Oct","Nov","Dic"][+m-1]+` ${y.slice(2)}`;
}
function _todayISO() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,"0")}-${String(d.getDate()).padStart(2,"0")}`;
}
function _fmtTs(iso) {
  if (!iso) return "";
  const d = new Date(iso.endsWith("Z") ? iso : iso + "Z");
  return d.toLocaleString("es-AR", {day:"numeric", month:"numeric", year:"numeric", hour:"2-digit", minute:"2-digit"});
}
// Timestamp del log unificado: el backend (app_log.py) guarda "YYYY-MM-DD HH:MM:SS"
// en UTC sin sufijo. Lo interpretamos como UTC y lo mostramos en la TZ del browser,
// manteniendo el mismo formato ordenable (con segundos).
function _fmtLogTs(ts) {
  if (!ts) return "";
  const norm = String(ts).trim().replace(" ", "T");
  const hasTz = /[zZ]$|[+-]\d{2}:?\d{2}$/.test(norm);
  const d = new Date(hasTz ? norm : norm + "Z");
  if (isNaN(d.getTime())) return ts;   // formato inesperado → mostrar tal cual
  const p = n => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth()+1)}-${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`;
}

// ── Listas y estados vacíos ───────────────────────────────────────────────────
// Fila de lista (DESIGN.md → Tablas y listas): título + detalle, monto a la derecha
// lead (opcional): elemento a la izquierda, p. ej. el cuadrito de categoría.
function _listRow(title, detail, amount, lead) {
  const row = document.createElement("div"); row.className = "list-row";
  const main = document.createElement("div"); main.className = "li-main";
  const t = document.createElement("div"); t.className = "li-title"; t.textContent = title; t.title = title;
  const s = document.createElement("div"); s.className = "li-sub"; s.append(...detail.filter(Boolean));
  const a = document.createElement("div"); a.className = "li-amount"; a.textContent = amount || "—";
  main.append(t, s);
  if (lead) { row.classList.add("has-lead"); row.append(lead); }
  row.append(main, a);
  return row;
}
// Mensaje de estado junto a un botón ("Guardado ✓", "Error al guardar"): color por rol.
function _msgTipo(el, tipo) {
  if (!el) return;
  el.style.color = "";
  el.classList.remove("u-msg-ok", "u-msg-err", "u-msg");
  el.classList.add(tipo === "ok" ? "u-msg-ok" : tipo === "err" ? "u-msg-err" : "u-msg");
}

// Cuadrito de categoría: inicial (o el emoji elegido) sobre un color fijo por nombre
// (el mismo nombre siempre da el mismo tono, sin lista de colores que mantener).
// Emoji elegido por categoría ({nombre: emoji}, de /api/categorias/emojis). Se dibuja
// con Noto Emoji (monocromático) y toma el color del cuadrito.
let _catEmoji = {};
function _catTile(categoria) {
  const nombre = (categoria || "Sin categoría").trim();
  let h = 0;
  for (const ch of nombre) h = (h * 31 + ch.codePointAt(0)) % 360;
  const el = document.createElement("span");
  el.className = "cat-tile"; el.setAttribute("aria-hidden", "true");
  el.dataset.cat = nombre;
  el.style.setProperty("--h", String(h));
  _pintarCuadrito(el);
  return el;
}
function _pintarCuadrito(el) {
  const nombre = el.dataset.cat, emoji = _catEmoji[nombre];
  el.classList.toggle("cat-tile-emoji", !!emoji);
  el.textContent = emoji || nombre.charAt(0).toUpperCase();
}
// Cuadrito de muestra en Config → Categorías: el emoji es el del formulario (puede
// no estar guardado), así que queda fuera del repintado.
function _catTileEditado(categoria, emoji) {
  const t = _catTile(categoria);
  delete t.dataset.cat;
  if (emoji) { t.classList.add("cat-tile-emoji"); t.textContent = emoji; }
  return t;
}
// Los emoji llegan después de que Hoy ya dibujó sus filas: se repintan los cuadritos
// que están en pantalla, sin volver a armar las listas.
function _repintarCuadritos() {
  document.querySelectorAll(".cat-tile[data-cat]").forEach(_pintarCuadrito);
}

// Primer carácter visible de lo que se escribió (un emoji puede ocupar varios
// códigos: banderas, tonos de piel, familias).
function _primerGrafema(txt) {
  const t = String(txt || "").trim();
  if (!t) return "";
  if (window.Intl && Intl.Segmenter) {
    for (const s of new Intl.Segmenter("es", { granularity: "grapheme" }).segment(t)) return s.segment;
  }
  return Array.from(t)[0];
}

// Emoji sugerido según el nombre de la categoría (solo una propuesta: el que vale
// es el que se guarda en Config → Categorías).
const _EMOJI_SUGERIDO = [
  [/restaur|comida|delivery|almuerzo|cena|bar\b|caf[eé]/i, "🍽"],
  [/super|almac[eé]n|verduler|carnicer|mercado/i, "🛒"],
  [/ropa|indumentaria|calzado|zapat/i, "👕"],
  [/streaming|netflix|spotify|suscrip/i, "📺"],
  [/transporte|colectivo|subte|tren|uber|taxi|cabify/i, "🚌"],
  [/nafta|combustible|auto|estacionamiento|cochera/i, "🚗"],
  [/peaje/i, "🛣"],
  [/gas|luz|electric|agua|servicios|expensas/i, "⚡"],
  [/internet|celular|tel[eé]fon|wifi|cable/i, "📶"],
  [/seguro/i, "🛡"],
  [/reparaci|bazar|mejora|arreglo|plomer|electricista/i, "🔧"],
  [/alquiler|casa|hogar|mueble|ferreter/i, "🏠"],
  [/salud|m[eé]dic|farmacia|prepaga|obra social|dentista/i, "💊"],
  [/gimnasio|deporte|club/i, "🏋"],
  [/educaci|colegio|escuela|curso|libro|facultad/i, "📚"],
  [/vacaciones|viaje|hotel|vuelo|turismo/i, "✈"],
  [/regalo/i, "🎁"],
  [/mascota|veterinari|perro|gato/i, "🐾"],
  [/tecnolog|computa|electr[oó]nic/i, "💻"],
  [/entreten|cine|teatro|juego|salida/i, "🎬"],
  [/cuidado personal|peluquer|belleza|cosm[eé]t/i, "💇"],
  [/impuesto|afip|arba|abl|patente/i, "🏛"],
  [/tarjeta|cr[eé]dito|pago de/i, "💳"],
  [/efectivo|extracci|cajero/i, "💵"],
  [/ingreso|sueldo|salario|cobro|honorario/i, "💰"],
  [/transferencia/i, "🔁"],
  [/inversi|ahorro|plazo fijo|d[oó]lar/i, "📈"],
  [/familia|hijo|hija|ni[nñ]/i, "👪"],
  [/varios|otros/i, "📦"],
];
function _sugerirEmoji(nombre) {
  for (const [re, e] of _EMOJI_SUGERIDO) if (re.test(nombre || "")) return e;
  return "";
}
// Estado vacío: mensaje + acción sugerida opcional ({label, onClick})
// Estado vacío estilo iOS: símbolo grande, título, una línea de ayuda y la acción como texto azul.
// msg: texto suelto, o {titulo, texto, glifo} con glifo = "buscar" | "lista".
const _GLIFOS_VACIO = {
  buscar: '<circle cx="10.5" cy="10.5" r="6.5"/><path d="M15.5 15.5L20 20"/>',
  lista:  '<path d="M4 13l2.5-7h11l2.5 7v6H4z"/><path d="M4 13h5l1 2h4l1-2h5"/>',
};
function _emptyState(msg, action) {
  const m = typeof msg === "string" ? { texto: msg } : msg;
  const box = document.createElement("div");
  box.className = "empty-state";
  box.insertAdjacentHTML("beforeend", `<svg class="empty-glifo" viewBox="0 0 24 24" aria-hidden="true">${_GLIFOS_VACIO[m.glifo || "lista"]}</svg>`);
  if (m.titulo) { const h = document.createElement("p"); h.className = "empty-titulo"; h.textContent = m.titulo; box.appendChild(h); }
  if (m.texto)  { const p = document.createElement("p"); p.className = "empty-texto";  p.textContent = m.texto;  box.appendChild(p); }
  if (action) {
    const b = document.createElement("button");
    b.type = "button"; b.className = "empty-accion";
    // La acción va como texto azul, sin el emoji ni el «+» del vocabulario de botones.
    b.textContent = action.label.replace(/^[^\p{L}\p{N}]+/u, "");
    b.onclick = action.onClick; box.appendChild(b);
  }
  return box;
}
// Mientras carga una lista: filas grises con la forma de la lista (grupos de filas con ícono, dos renglones y monto).
function _esqueleto(grupos = [4, 3]) {
  const box = document.createElement("div");
  box.className = "esqueleto";
  box.setAttribute("aria-busy", "true");
  box.setAttribute("aria-label", "Cargando…");
  const anchos = [["70%", "45%"], ["55%", "60%"], ["80%", "40%"], ["60%", "50%"]];
  box.innerHTML = grupos.map(n => `<div class="esq-dia"></div><div class="esq-grupo">${
    anchos.slice(0, n).map(([a, b]) => `<div class="esq-fila"><i class="esq-ico"></i><span><i style="width:${a}"></i><i style="width:${b}"></i></span><i class="esq-monto"></i></div>`).join("")
  }</div>`).join("");
  return box;
}
function _setEsqueleto(el) { el.replaceChildren(_esqueleto()); }
function _setEsqueletoRow(tbody, cols) {
  const tr = document.createElement("tr"), td = document.createElement("td");
  tr.className = "esq-tr"; td.colSpan = cols; td.appendChild(_esqueleto());
  tr.appendChild(td); tbody.replaceChildren(tr);
}
function _setEmpty(el, msg, action) { el.replaceChildren(_emptyState(msg, action)); }
function _setEmptyRow(tbody, cols, msg, action) {
  const tr = document.createElement("tr"), td = document.createElement("td");
  td.colSpan = cols; td.className = "empty";
  td.appendChild(_emptyState(msg, action));
  tr.appendChild(td); tbody.appendChild(tr);
}

// ── Orden de tablas ───────────────────────────────────────────────────────────
// Estado {col, dir}: dir 1 = ascendente, -1 = descendente.
// Tocar la misma columna invierte; una nueva arranca en su dirección por defecto.
function _toggleSort(state, col, defaultDir) {
  if (state.col === col) state.dir *= -1;
  else { state.col = col; state.dir = defaultDir; }
}
// Flecha de la columna: "▲" / "▼" si es la activa, "" si no.
function _sortArrow(state, col) {
  return state.col === col ? (state.dir > 0 ? "▲" : "▼") : "";
}
// Comparador: números se restan, textos en orden alfabético español.
// `val(fila, col)` permite transformar el valor (p. ej. monto en absoluto).
function _cmpBy(col, dir, val = (r, c) => r[c]) {
  return (x, y) => {
    const a = val(x, col), b = val(y, col);
    if (typeof a === "string" || typeof b === "string")
      return dir * String(a ?? "").localeCompare(String(b ?? ""), "es", { sensitivity: "base" });
    return dir * ((a || 0) - (b || 0));
  };
}

// ── Gráficos ──────────────────────────────────────────────────────────────────
// Etiqueta de eje de los gráficos: el mismo formato que los títulos (4500000 → "4.5M", 25000 → "25K").
function _tickK(v) { return _fmtCompactKM(v); }
// Eje de categorías sin inclinar: el nombre se parte en renglones por palabra.
function _tickRenglones(v) {
  const t = String(this.getLabelForValue ? this.getLabelForValue(v) : v);
  return t.includes(" ") ? t.split(" ") : t;
}
// Textos del tooltip (un solo formato): "Serie: 1.234", "Categoría: 1.234" o solo "1.234".
function _tipSerie(c) { return ` ${c.dataset.label}: ${_fmtNum(c.raw)}`; }
function _tipCat(c)   { return ` ${c.label}: ${_fmtNum(c.raw)}`; }
function _tipVal(c)   { return ` ${_fmtNum(c.raw)}`; }
function _destroyAndCreate(id, config) {
  const canvas = document.getElementById(id);
  if (!canvas) { console.warn(`_destroyAndCreate: canvas #${id} not found`); return; }
  if (_charts[id]) { try { _charts[id].destroy(); } catch(_){} }
  _charts[id] = new Chart(canvas.getContext("2d"), config);
}

// ── Buscador (.buscador): ⓧ borra y deja el foco; "Cancelar" borra y cierra el
// teclado; Esc borra (y, si ya estaba vacío, sale del campo). Avisan con "input"
// para que cada buscador refiltre con su propia lógica.
(function setupBuscadores() {
  const limpiar = inp => { if (!inp || !inp.value) return; inp.value = ""; inp.dispatchEvent(new Event("input", { bubbles: true })); };
  // pointerdown: que el toque no le saque el foco al campo antes del click
  document.addEventListener("pointerdown", e => {
    if (e.target.closest(".buscador-x, .buscador-cancelar")) e.preventDefault();
  });
  document.addEventListener("click", e => {
    const x = e.target.closest(".buscador-x");
    if (x) { e.preventDefault(); const inp = x.parentElement.querySelector("input"); limpiar(inp); inp.focus(); return; }
    const c = e.target.closest(".buscador-cancelar");
    if (c) { const inp = c.closest(".buscador").querySelector("input"); limpiar(inp); inp.blur(); }
  });
  document.addEventListener("keydown", e => {
    if (e.key !== "Escape" || !e.target.matches?.(".buscador-campo input")) return;
    if (e.target.value) limpiar(e.target); else e.target.blur();
  });
  // Como en iOS: «Buscar» del teclado cierra el teclado y deja ver los resultados
  // (la lista ya se filtra mientras se escribe). En la compu el foco se queda.
  document.addEventListener("keydown", e => {
    if (e.key !== "Enter" || e.isComposing || !e.target.matches?.('input[type="search"]')) return;
    if (matchMedia("(pointer: coarse)").matches) e.target.blur();
  });
})();

// ── Menú contextual (mantener apretado / clic derecho) ───────────────────────
// Como en iOS: el fondo se desenfoca, la fila se "levanta" (una copia encima de la
// original) y debajo —o arriba, si no entra— un menú de acciones. Con mouse se abre
// junto al puntero y sin copia. items: [{label, glyph (svg), onClick, peligro}] o
// "-" para separar un grupo. Esc o tocar afuera lo cierran.
function _menuContextual({ items, fila = null, x = 0, y = 0, titulo = "Acciones" }) {
  let cerrado = false;
  const cerrar = () => { if (cerrado) return; cerrado = true; _hideDialog("menu-ctx"); fila?.focus?.({ preventScroll: true }); };
  const fondo = _buildDialog("menu-ctx", "", cerrar);
  fondo.classList.add("ctx-fondo");
  if (!fila) fondo.classList.add("ctx-puntero");
  const menu = document.createElement("div");
  menu.className = "ctx-menu"; menu.setAttribute("role", "menu"); menu.setAttribute("aria-label", titulo);
  items.forEach(it => {
    if (it === "-") { const sep = document.createElement("div"); sep.className = "ctx-sep"; sep.setAttribute("role", "separator"); menu.appendChild(sep); return; }
    const b = document.createElement("button");
    b.type = "button"; b.className = "ctx-item" + (it.peligro ? " peligro" : ""); b.setAttribute("role", "menuitem");
    const t = document.createElement("span"); t.textContent = it.label;
    b.append(t);
    if (it.glyph) b.insertAdjacentHTML("beforeend", it.glyph);
    b.onclick = e => { e.stopPropagation(); cerrar(); it.onClick(); };
    menu.appendChild(b);
  });
  fondo.appendChild(menu);
  const vw = innerWidth, vh = innerHeight, m = 12;
  const mw = menu.offsetWidth, mh = menu.offsetHeight;
  if (fila) {
    const r = fila.getBoundingClientRect();
    let copia = fila.cloneNode(true);
    copia.removeAttribute("id");
    if (fila.tagName === "TR") {
      // Fila de tabla: va dentro de una tabla propia con los anchos de las celdas originales.
      const orig = [...fila.cells].map(td => ({ w: td.getBoundingClientRect().width, oculta: getComputedStyle(td).display === "none" }));
      [...copia.cells].forEach((td, i) => { if (orig[i].oculta) td.style.display = "none"; else td.style.width = orig[i].w + "px"; });
      const tabla = document.createElement("table"), tb = document.createElement("tbody");
      tabla.className = (fila.closest("table")?.className || "") + " ctx-tabla";
      tb.appendChild(copia); tabla.appendChild(tb); copia = tabla;
    }
    copia.setAttribute("aria-hidden", "true"); copia.inert = true;
    copia.classList.add("ctx-fila");
    const arriba = Math.max(m, parseFloat(getComputedStyle(document.documentElement).getPropertyValue("--navbar-h")) || 46);
    // La copia queda donde está la fila, salvo que el menú no entre ni abajo ni arriba.
    let top = Math.min(Math.max(r.top, arriba), vh - m - r.height);
    let debajo = top + r.height + 10 + mh <= vh - m;
    if (!debajo && top - 10 - mh < arriba) { top = Math.max(arriba, vh - m - mh - 10 - r.height); debajo = true; }
    Object.assign(copia.style, { left: r.left + "px", top: top + "px", width: r.width + "px", height: r.height + "px" });
    fondo.insertBefore(copia, menu);
    menu.style.left = Math.min(Math.max(m, r.left), vw - m - mw) + "px";
    menu.style.top = (debajo ? top + r.height + 10 : top - 10 - mh) + "px";
    menu.style.transformOrigin = debajo ? "top left" : "bottom left";
  } else {
    menu.style.left = Math.min(x, vw - m - mw) + "px";
    menu.style.top = (y + mh > vh - m ? Math.max(m, y - mh) : y) + "px";
  }
  menu.addEventListener("keydown", e => {
    const bs = [...menu.querySelectorAll(".ctx-item")], i = bs.indexOf(document.activeElement);
    if (e.key === "ArrowDown") { e.preventDefault(); bs[(i + 1) % bs.length].focus(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); bs[(i - 1 + bs.length) % bs.length].focus(); }
  });
  if (!fila || !matchMedia("(pointer: coarse)").matches) menu.querySelector(".ctx-item")?.focus({ preventScroll: true });
  return fondo;
}

// Mantener apretado (~½ s) un elemento .con-menu llama a su el._abrirMenu(); clic
// derecho también (salvo sobre un campo, que conserva el menú del sistema). El
// toque que sigue no cuenta como "tocar la fila".
(() => {
  let t = null, x0 = 0, y0 = 0, comerClick = false, ultimoToque = 0;
  const cancelar = () => { clearTimeout(t); t = null; };
  document.addEventListener("touchstart", e => {
    const el = e.target.closest?.(".con-menu");
    if (!el || e.touches.length !== 1 || e.target.closest("input, select, textarea")) return;
    x0 = e.touches[0].clientX; y0 = e.touches[0].clientY;
    cancelar();
    t = setTimeout(() => {
      t = null; comerClick = true; ultimoToque = Date.now();
      navigator.vibrate?.(10);
      el._abrirMenu?.({});
    }, 500);
  }, { passive: true });
  document.addEventListener("touchmove", e => {
    if (t && Math.hypot(e.touches[0].clientX - x0, e.touches[0].clientY - y0) > 10) cancelar();
  }, { passive: true });
  // Al soltar el dedo tras abrir el menú, el "click" que genera el navegador caería
  // sobre el fondo y lo cerraría: se lo come (y por las dudas, también un instante después).
  document.addEventListener("touchend", e => {
    cancelar();
    if (!comerClick) return;
    if (e.cancelable) e.preventDefault();
    setTimeout(() => { comerClick = false; }, 400);
  });
  document.addEventListener("touchcancel", cancelar, { passive: true });
  document.addEventListener("click", e => {
    if (comerClick) { e.stopPropagation(); e.preventDefault(); }
  }, true);
  document.addEventListener("contextmenu", e => {
    const el = e.target.closest?.(".con-menu");
    if (!el || e.target.closest("input, select, textarea")) return;
    e.preventDefault();
    if (Date.now() - ultimoToque < 1000) return;   // Android: el mantener ya lo abrió
    el._abrirMenu?.({ x: e.clientX, y: e.clientY });
  });
})();

// ── Teclados (iPhone/iPad) ───────────────────────────────────────────────────
// Que cada campo abra el teclado justo: números enteros → teclado numérico; la tecla
// Enter dice "Listo" (o "Buscar" en los buscadores); en categorías, palabras clave,
// patrones y códigos no se autocorrige ni se marca ortografía; en nombres, cada
// palabra arranca en mayúscula. Se aplica al cargar y, a los campos que se arman
// después, al tocarlos (antes de que aparezca el teclado).
const _TECLADO_LITERAL = ".cat-input, #pago-cat, #split-resto-cat, #cm-categoria, .rule-cat, .match-cat, .match-patron-a, .match-patron-b, .chips-entrada, .tag-input, .tag-edit-input, #t-inp, .hex-input, #ia-modelo, #gm-q, #filter-desc, #cfg-search, #gp-desc, .nv-desc, .desc-input";
const _TECLADO_SIN_MAYUS = ".match-patron-a, .match-patron-b, .chips-entrada, .tag-input, .tag-edit-input, .hex-input, #ia-modelo";
const _TECLADO_NOMBRE = "#cc-nombre, #cm-nombre, .match-nombre, [id^='cd-nom-'], [id^='ci-'][id$='-nombre']";
function _ajustarTeclado(el) {
  if (!(el instanceof HTMLInputElement) || el.dataset.teclado) return;
  el.dataset.teclado = "1";
  const tipo = el.type;
  if (tipo === "number" && !el.hasAttribute("inputmode")) {
    const paso = el.getAttribute("step");
    if (!paso || Number.isInteger(Number(paso))) el.setAttribute("inputmode", "numeric");
  }
  if (["text", "search", "number", "email", "url", "tel"].includes(tipo) && !el.hasAttribute("enterkeyhint"))
    el.setAttribute("enterkeyhint", tipo === "search" ? "search" : "done");
  if (el.matches(_TECLADO_LITERAL)) { el.setAttribute("autocorrect", "off"); el.spellcheck = false; }
  if (el.matches(_TECLADO_SIN_MAYUS) && !el.hasAttribute("autocapitalize")) el.setAttribute("autocapitalize", "off");
  if (el.matches(_TECLADO_NOMBRE) && !el.hasAttribute("autocapitalize")) el.setAttribute("autocapitalize", "words");
}
document.addEventListener("DOMContentLoaded", () => document.querySelectorAll("input").forEach(_ajustarTeclado));
document.addEventListener("touchstart", e => _ajustarTeclado(e.target), { passive: true, capture: true });
document.addEventListener("focusin", e => _ajustarTeclado(e.target), true);

// ── Select largo como fila (iPhone/iPad) ─────────────────────────────────────
// En táctil, un <select> con muchas opciones abre la ruedita del sistema, donde no
// se puede buscar. _selectComoHoja lo oculta y pone en su lugar una fila con el
// valor elegido y ›; al tocarla se abre la hoja (con buscador si es larga). El
// select sigue siendo el dato: elegir le pone el valor y dispara "change", y la
// fila se actualiza sola cuando el código cambia el valor o las opciones.
function _selectComoHoja(sel, { titulo, glyph } = {}) {
  if (!sel || sel._comoHoja) return;
  sel._comoHoja = true;
  const fila = document.createElement("button");
  fila.type = "button"; fila.className = "sel-fila";
  fila.setAttribute("aria-haspopup", "dialog");
  const txt = document.createElement("span"); txt.className = "sel-fila-valor";
  fila.appendChild(txt);
  const nombre = () => titulo || sel.getAttribute("aria-label") || sel.closest("label")?.firstChild?.textContent?.trim() || "Elegir";
  const refrescar = () => {
    const o = sel.selectedOptions[0];
    txt.textContent = o ? o.textContent.replace(/^└\s*/, "") : "";
    fila.classList.toggle("vacia", !sel.value);
    fila.setAttribute("aria-label", `${nombre()}: ${txt.textContent || "—"}`);
    fila.disabled = sel.disabled;
  };
  // El código pone .value / .selectedIndex directo (sin "change"): se intercepta acá.
  for (const prop of ["value", "selectedIndex"]) {
    const d = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, prop);
    Object.defineProperty(sel, prop, { configurable: true, get() { return d.get.call(this); }, set(v) { d.set.call(this, v); refrescar(); } });
  }
  new MutationObserver(refrescar).observe(sel, { childList: true, subtree: true, attributes: true, attributeFilter: ["selected", "disabled"] });
  sel.addEventListener("change", refrescar);
  fila.onclick = e => {
    e.preventDefault();
    const items = [...sel.options].filter(o => !o.hidden && !o.disabled).map(o => ({
      label: o.textContent,
      active: o.value === sel.value,
      glyph: glyph && o.value ? glyph(o.value) : null,
      onClick: () => { if (sel.value === o.value) return; sel.value = o.value; sel.dispatchEvent(new Event("change", { bubbles: true })); },
    }));
    _abrirHoja("hoja-select", nombre(), items, fila);
  };
  sel.hidden = true;
  sel.after(fila);
  refrescar();
  return fila;
}

// ── Símbolos de línea en lugar de emojis (DESIGN.md → «Símbolos») ────────────
// Los botones se siguen escribiendo con el vocabulario de emojis («💾 Guardar»);
// acá el emoji del principio se cambia por un símbolo de línea del color del texto.
// Un MutationObserver lo reaplica cuando el JS reescribe el texto de un botón.
// Trazos del set de íconos propios (aprobado en mockups/iconos-propios.html).
const ICONO_save = '<rect x="4" y="4" width="16" height="16" rx="4"/><path d="M8.5 12.5l2.5 2.5 4.5-5.5"/>';
const ICONO_add = '<path d="M12 5v14M5 12h14"/>';
const ICONO_cancel = '<path d="M6 6l12 12M18 6L6 18"/>';
const ICONO_trash = '<path d="M4 7h16M10 11v6M14 11v6M6 7l1 12a2 2 0 002 2h6a2 2 0 002-2l1-12M9 7V4h6v3"/>';
const ICONO_download = '<path d="M12 4v11M8 11l4 4 4-4M5 19h14"/>';
const ICONO_upload = '<path d="M12 15V4M8 8l4-4 4 4M5 19h14"/>';
const ICONO_reload = '<path d="M3 12a9 9 0 109-9 9 9 0 00-6.4 2.6L3 8M3 3v5h5"/>';
const ICONO_reapply = '<path d="M4 12a8 8 0 0113.7-5.7L20 8M20 4v4h-4M20 12a8 8 0 01-13.7 5.7L4 16M4 20v-4h4"/>';
const ICONO_reset = '<path d="M9 14L4 9l5-5M4 9h10a6 6 0 010 12h-3"/>';
const ICONO_search = '<circle cx="11" cy="11" r="7"/><path d="M21 21l-5-5"/>';
const ICONO_tag = '<path d="M3 3h8l10 10-8 8L3 11V3z"/><path d="M7.5 7.5h.01"/>';
const ICONO_play = '<path d="M7 4.5l12 7.5-12 7.5v-15z"/>';
const ICONO_key = '<circle cx="7.5" cy="16.5" r="4"/><path d="M10.4 13.6L20 4M16.5 7.5l3 3M13.5 10.5l2 2"/>';
const ICONO_transfer = '<path d="M4 8h14M14 4l4 4-4 4M20 16H6M10 12l-4 4 4 4"/>';
const ICONO_split = '<circle cx="6" cy="7" r="3"/><circle cx="6" cy="17" r="3"/><path d="M8.2 8.8L20 17M8.2 15.2L20 7"/>';
const ICONO_warn = '<path d="M12 3.5l10 17.5H2L12 3.5z"/><path d="M12 10v4.5M12 17.5h.01"/>';
const ICONO_sliders = '<path d="M4 7h9M17 7h3M4 17h3M11 17h9M15 4v6M9 14v6"/>';
const ICONO_bell = '<path d="M6 16v-5a6 6 0 1112 0v5l2 2H4l2-2zM10 21h4"/>';
const ICONO_bellOff = '<path d="M8.2 5.9A6 6 0 0118 11v5l2 2M6 11v5l-2 2h11M10 21h4M4 4l16 16"/>';
const ICONO_sparkle = '<path d="M11 3l2 6 6 2-6 2-2 6-2-6-6-2 6-2 2-6zM19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8L19 15z"/>';
const ICONO_edit = '<path d="M4 20l1-4L16 5l3 3L8 19l-4 1zM14 7l3 3"/>';
const ICONO_open = '<path d="M8 16L18 6M10 6h8v8"/>';
const _SIMBOLOS = {
  "📅": '<rect x="4" y="5.5" width="16" height="14.5" rx="3"/><path d="M4 10h16M8.5 3.5v4M15.5 3.5v4M12 14v2"/>',
  "⏭": '<path d="M4 12h13M12.5 7l5 5-5 5M20.5 5v14"/>',
  "💾": ICONO_save,
  "🗑": ICONO_trash,
  "🔄": ICONO_reapply,
  "♻": ICONO_reapply,
  "❌": ICONO_cancel,
  "➕": ICONO_add,
  "🔍": ICONO_search,
  "🔑": ICONO_key,
  "🏷": ICONO_tag,
  "⚡": '<path d="M13 2L4 14h7l-1 8 9-12h-7z"/>',
  "🤖": ICONO_sparkle,
  "🔔": ICONO_bell,
  "🔕": ICONO_bellOff,
  "🧹": '<path d="M14 4l-4 8M6 12h8l2 8H4z"/><path d="M8 16v4M12 16v4"/>',
  "▶": ICONO_play,
  "✂": ICONO_split,
  "↩": ICONO_reset,
  "⬇": ICONO_download,
  "⬆": ICONO_upload,
  "↕": '<path d="M12 4v16M8 8l4-4 4 4M8 16l4 4 4-4"/>',
  "⚠": ICONO_warn,
  "✏": ICONO_edit,
  "🖊": ICONO_edit,
  "📄": '<path d="M6 3h9l4 4v14H6z"/><path d="M14 3v5h5M9 13h7M9 17h7"/>',
  "📋": '<rect x="5" y="5" width="14" height="16" rx="2"/><path d="M9 3h6v4H9zM9 12h6M9 16h6"/>',
  "📦": '<path d="M12 3l8 4.5v9L12 21l-8-4.5v-9z"/><path d="M4 7.5l8 4.5 8-4.5M12 12v9"/>',
  "🖼": '<rect x="3" y="5" width="18" height="14" rx="2"/><circle cx="9" cy="10" r="1.6"/><path d="M21 16l-5-5-9 8"/>',
  "⏳": '<path d="M7 3h10M7 21h10M8 3c0 5 8 5 8 9s-8 4-8 9M16 3c0 5-8 5-8 9"/>',
  "⏱": '<circle cx="12" cy="13" r="8"/><path d="M12 9v4l2.5 2.5M10 2h4"/>',
  "👁": '<path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
  "🚫": '<circle cx="12" cy="12" r="8.5"/><path d="M6 6l12 12"/>',
  "⛔": '<circle cx="12" cy="12" r="8.5"/><path d="M7.5 12h9"/>',
  "⚙": ICONO_sliders,
  "📅": '<rect x="3.5" y="5" width="17" height="15" rx="2"/><path d="M3.5 10h17M8 3v4M16 3v4"/>',
  "💳": '<rect x="3" y="5.5" width="18" height="13" rx="2"/><path d="M3 10h18M7 15h4"/>',
  "✕": ICONO_cancel,
  "↺": ICONO_reload,
  "⇄": ICONO_transfer,
  "✎": ICONO_edit,
  "↗": ICONO_open,
};
function _svgSimbolo(paths, cls = "simbolo") {
  return `<svg class="${cls}" viewBox="0 0 24 24" aria-hidden="true">${paths}</svg>`;
}
const _RE_SIMBOLO = new RegExp("^\\s*(" + Object.keys(_SIMBOLOS).join("|") + ")\\uFE0F?\\s*", "u");
// Nombre accesible de un botón de solo ícono: sin emoji ya no hay texto que leer.
const _NOMBRE_ICONO = {
  "✕": "Cerrar", "❌": "Cancelar", "↺": "Actualizar", "✎": "Editar", "✏": "Editar", "🖊": "Editar",
  "✂": "Dividir", "⇄": "Transferencia", "🗑": "Borrar", "➕": "Agregar", "🔍": "Buscar",
  "↗": "Abrir", "⬇": "Descargar", "⬆": "Subir", "🔄": "Actualizar", "↩": "Restablecer",
};
function _simbolizarBoton(b) {
  const t = b.firstChild;
  if (!t || t.nodeType !== 3) return;
  const m = t.textContent.match(_RE_SIMBOLO);
  if (!m) return;
  const resto = t.textContent.slice(m[0].length);
  if (!resto.trim() && !t.nextSibling) {
    // Botón de solo ícono: el símbolo va solo (sin margen) y el botón conserva
    // —o recibe— su nombre accesible.
    if (!b.getAttribute("aria-label")) {
      const n = b.getAttribute("title") || _NOMBRE_ICONO[m[1]];
      if (n) b.setAttribute("aria-label", n);
    }
    t.textContent = "";
    b.insertAdjacentHTML("afterbegin", _svgSimbolo(_SIMBOLOS[m[1]], "simbolo simbolo-solo"));
    return;
  }
  t.textContent = resto;
  b.insertAdjacentHTML("afterbegin", _svgSimbolo(_SIMBOLOS[m[1]]));
}
// Emojis de acción que aparecen en cualquier texto (avisos, ayudas, títulos, enlaces),
// no solo al principio de un botón. Solo el vocabulario de acciones: los emojis de
// categoría y el resto del contenido del usuario no se tocan.
const _ICONOS_TEXTO = ["💾","➕","❌","✕","🗑","⬇","⬆","↺","🔄","↩","🔍","🏷","▶","🔑","⇄","✂","⚠","⚙","🔔","🔕","🤖","✎","✏","🖊","↗"];
const _RE_ICONO_TXT = new RegExp("(" + _ICONOS_TEXTO.join("|") + ")\\uFE0F?(\\s*)", "gu");
const _RE_ICONO_TXT_1 = new RegExp(_ICONOS_TEXTO.join("|"), "u");
const _NO_ICONO = "svg, script, style, textarea, option, title, .cat-tile, .cat-tile-emoji, .cat-emoji-cell, .cat-emoji-inp, [data-sin-simbolo]";
function _simbolizarTextos(root) {
  const nodos = [];
  if (root.nodeType === 3) nodos.push(root);
  else if (root.nodeType === 1) {
    const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
    while (w.nextNode()) nodos.push(w.currentNode);
  }
  for (const t of nodos) {
    const par = t.parentElement;
    if (!par || !t.data || !_RE_ICONO_TXT_1.test(t.data) || par.closest(_NO_ICONO)) continue;
    const frag = document.createDocumentFragment();
    let ult = 0;
    for (const m of t.data.matchAll(_RE_ICONO_TXT)) {
      if (m.index > ult) frag.appendChild(document.createTextNode(t.data.slice(ult, m.index)));
      ult = m.index + m[0].length;
      const solo = ult >= t.data.length && !t.nextSibling;
      frag.appendChild(document.createRange().createContextualFragment(
        _svgSimbolo(_SIMBOLOS[m[1]], solo ? "simbolo simbolo-solo" : "simbolo")));
    }
    if (ult < t.data.length) frag.appendChild(document.createTextNode(t.data.slice(ult)));
    par.replaceChild(frag, t);
    // Enlace o botón que se quedó sin texto: darle nombre.
    if (/^(A|BUTTON)$/.test(par.tagName) && !par.textContent.trim() && !par.getAttribute("aria-label")) {
      const e = t.data.match(_RE_ICONO_TXT_1)?.[0];
      const n = par.getAttribute("title") || _NOMBRE_ICONO[e];
      if (n) par.setAttribute("aria-label", n);
    }
  }
}
const _SEL_SIMBOLO = "button, .btn, [role=button], .ctx-item";
function _simbolizar(root) {
  if (root.nodeType !== 1) return;
  if (root.matches(_SEL_SIMBOLO)) _simbolizarBoton(root);
  root.querySelectorAll(_SEL_SIMBOLO).forEach(_simbolizarBoton);
}
document.addEventListener("DOMContentLoaded", () => {
  _simbolizar(document.body);
  _simbolizarTextos(document.body);
  new MutationObserver(muts => {
    for (const m of muts) {
      if (m.type === "characterData") {
        const b = m.target.parentElement?.closest(_SEL_SIMBOLO);
        if (b) _simbolizarBoton(b);
        _simbolizarTextos(m.target);
        continue;
      }
      const b = m.target.closest?.(_SEL_SIMBOLO);
      if (b) _simbolizarBoton(b);
      m.addedNodes.forEach(n => { _simbolizar(n); _simbolizarTextos(n); });
    }
  }).observe(document.body, { childList: true, subtree: true, characterData: true });
});


// ── Movimiento (DESIGN.md → «Movimiento») ────────────────────────────────────
// Las entradas son CSS puro (style.css: hojas suben, cajas escalan, avisos bajan).
// La salida necesita JS: el diálogo se oculta/quita enseguida (el resto del código
// cuenta con eso), así que se deja un «fantasma» —copia sin ids ni clics— que hace
// la animación de salida y se borra solo. Con «Reducir movimiento» no hay fantasma.
function _fantasma(el) {
  if (!el || !el.isConnected || el.classList.contains("ctx-fondo")) return;
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
  if (getComputedStyle(el).display === "none") return;
  const g = el.cloneNode(true);
  g.removeAttribute("id");
  g.querySelectorAll("[id]").forEach(n => n.removeAttribute("id"));
  g.classList.add("fantasma");
  g.setAttribute("aria-hidden", "true");
  g.inert = true;
  document.body.appendChild(g);
  setTimeout(() => g.remove(), 400);
}
window._fantasma = _fantasma;

// Arrastrar una hoja hacia abajo para cerrarla (celular). Se agarra desde la manija
// o la barra de arriba; la hoja sigue al dedo y el fondo se aclara. Suelta rápido o
// pasado el umbral → se cierra como con Esc; si no, vuelve a su lugar.
(() => {
  const ZONA = 56;                // px de arriba de la hoja desde donde se agarra
  let d = null;
  const hojaDe = t => {
    const box = t.closest?.(".hoja, .panel-hoja .gp-box, #gasto-panel .gp-box");
    if (!box) return null;
    if (!box.classList.contains("hoja") && !matchMedia("(max-width: 640px)").matches) return null;
    return box;
  };
  document.addEventListener("touchstart", e => {
    d = null;
    if (e.touches.length !== 1) return;
    const box = hojaDe(e.target);
    if (!box || e.target.closest("button, a, input, select, textarea, label")) return;
    const t = e.touches[0];
    if (t.clientY - box.getBoundingClientRect().top > ZONA) return;
    d = { box, ov: box.parentElement, x0: t.clientX, y0: t.clientY, t0: performance.now(), dy: 0, activo: false };
  }, { passive: true });
  document.addEventListener("touchmove", e => {
    if (!d) return;
    const t = e.touches[0];
    const dy = t.clientY - d.y0;
    if (!d.activo) {
      if (Math.abs(t.clientX - d.x0) > 10 || dy < -6) { d = null; return; }
      if (dy < 6) return;
      d.activo = true;
      d.box.classList.add("arrastrando"); d.ov.classList.add("arrastrando");
    }
    e.preventDefault();
    d.dy = Math.max(0, dy);
    d.box.style.transform = `translateY(${d.dy}px)`;
    d.ov.style.opacity = String(Math.max(0, 1 - d.dy / Math.max(1, d.box.offsetHeight)));
  }, { passive: false });
  const fin = () => {
    if (!d) return;
    const { box, ov, dy, t0, activo } = d;
    d = null;
    if (!activo) return;
    const v = dy / Math.max(1, performance.now() - t0);
    const limpiar = () => {
      box.classList.remove("arrastrando"); ov.classList.remove("arrastrando");
      box.style.transition = ov.style.transition = box.style.transform = ov.style.opacity = "";
    };
    if (dy > 110 || (v > .6 && dy > 40)) {
      // El fantasma copia la posición actual y sigue hacia abajo desde ahí.
      const cerrar = _dlgStack.find(x => x.el === ov)?.onClose;
      if (cerrar) { cerrar(); setTimeout(limpiar, 0); return; }
    }
    box.classList.remove("arrastrando"); ov.classList.remove("arrastrando");
    void box.offsetWidth;
    box.style.transition = "transform .3s var(--e-ios)"; ov.style.transition = "opacity .3s ease";
    box.style.transform = "translateY(0)"; ov.style.opacity = "1";
    setTimeout(limpiar, 320);
  };
  document.addEventListener("touchend", fin, { passive: true });
  document.addEventListener("touchcancel", fin, { passive: true });
})();

// Tirar para actualizar (celular): arrastrar hacia abajo desde arriba de todo vuelve
// a pedir los datos de la solapa abierta. Config queda afuera (son formularios).
// La PWA de iOS no trae este gesto de fábrica.
(() => {
  const UMBRAL = 70;
  let d = null, ind = null, ocupado = false;
  // Qué se vuelve a pedir en cada solapa (las funciones viven en app.js).
  const CARGAS = {
    "tab-resumen": () => [loadHoy(), loadAyer(), loadSaldos(), loadVencimientos(), loadHoyCategorizar()],
    "tab-gastos": () => {
      const sub = document.querySelector(".gtab.active[data-gtab]")?.dataset.gtab;
      if (sub === "transferencias") return [loadTransferWorkspace()];
      if (sub === "duplicados") return [loadDuplicates()];
      return [_enviarPendientes(), loadGastos()];
    },
    "tab-cuotas": () => [loadCuotas(), loadPagos(), loadVencProximos()],
    "tab-presupuesto": () => [loadTcConfig(), loadPresupuesto(), loadPresupuestoUsuario()],
    "tab-graficos": () => [loadCharts(), loadBudgetChart(), loadMonthlyChart()],
  };
  const solapaActiva = () => document.querySelector(".tab-content.active");
  // Dentro de una lista con scroll propio ya bajada, el dedo hacia abajo la sube.
  const enListaBajada = el => {
    for (; el && el !== document.body; el = el.parentElement) if (el.scrollTop > 0) return true;
    return false;
  };
  let sec = null;   // solapa que se está arrastrando
  const indicador = () => {
    if (ind) return ind;
    ind = document.createElement("div");
    ind.className = "ptr"; ind.setAttribute("aria-hidden", "true");
    ind.innerHTML = '<span class="ptr-rueda"></span><span class="ptr-txt"></span>';
    document.body.appendChild(ind);
    return ind;
  };
  document.addEventListener("touchstart", e => {
    d = null;
    if (ocupado || e.touches.length !== 1 || !CARGAS[solapaActiva()?.id] || window.scrollY > 0) return;
    if (document.documentElement.classList.contains("fondo-trabado")) return;
    if (e.target.closest("input, select, textarea, .modal-overlay, .modal-backdrop, canvas")) return;
    if (enListaBajada(e.target)) return;
    sec = solapaActiva();
    const t = e.touches[0];
    d = { x0: t.clientX, y0: t.clientY, dy: 0, activo: false };
  }, { passive: true });
  document.addEventListener("touchmove", e => {
    if (!d) return;
    const t = e.touches[0];
    const dy = t.clientY - d.y0;
    if (!d.activo) {
      const dx = Math.abs(t.clientX - d.x0);
      if (dy < -4 || window.scrollY > 0) { d = null; return; }
      if (dx < 8 && dy < 8) return;
      // Mismo criterio que deslizar una fila: si va más de costado que hacia abajo, no es un tirón.
      if (dx >= dy) { d = null; return; }
      d.activo = true;
      indicador();
    }
    e.preventDefault();
    d.dy = dy * .5;
    sec.classList.add("tirando"); sec.style.transform = `translateY(${d.dy}px)`;
    ind.style.opacity = String(Math.min(1, d.dy / UMBRAL));
    ind.querySelector(".ptr-rueda").style.transform = `rotate(${d.dy * 4}deg)`;
    ind.querySelector(".ptr-txt").textContent = d.dy >= UMBRAL ? "Soltá para actualizar" : "Tirá para actualizar";
  }, { passive: false });
  const fin = async () => {
    if (!d || !d.activo) { d = null; return; }
    const { dy } = d; d = null;
    sec.classList.remove("tirando");
    void sec.offsetWidth;
    if (dy >= UMBRAL && !ocupado) {
      ocupado = true;
      sec.style.transform = `translateY(${UMBRAL - 10}px)`;
      ind.classList.add("girando");
      ind.querySelector(".ptr-txt").textContent = "Actualizando…";
      try {
        await Promise.allSettled(CARGAS[sec.id]());
      } catch (_) { /* cada carga ya avisa sus errores */ }
      ind.classList.remove("girando");
      ocupado = false;
    }
    sec.style.transform = "";
    ind.style.opacity = "0";
  };
  document.addEventListener("touchend", fin, { passive: true });
  document.addEventListener("touchcancel", fin, { passive: true });
})();
