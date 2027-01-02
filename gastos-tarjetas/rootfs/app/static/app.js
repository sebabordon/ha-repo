let _gastosPedidos = false;   // true desde el primer loadGastos()
if (window.APP_VERSION) {
  const el = document.getElementById("app-version");
  if (el) el.textContent = "v" + window.APP_VERSION;
}

// ── UI settings (colors + prefs) applied immediately from localStorage ────────
const UI_COLOR_DEFAULTS = {
  ars: "#15803d", usd: "#2563eb", rg: "#94a3b8", accent: "#16213e",
  cat_parent: "#111827", cat_child: "#4b5563",
  // Montos y gráficos (configurables)
  monto_egreso: "#1a1a2e",                  // montos que salen en listas y tablas (neutro)
  egreso: "#dc2626", ingreso: "#15803d",   // egresos: gráficos · ingresos: grilla + gráficos
  real: "#eab308",                          // chart Presupuesto vs Real
  venc_urg: "#dc2626", venc_pronto: "#f59e0b",  // urgencia de vencimientos
  presup_txt: "#6b7280",                   // presupuesto: montos, línea y barra
};
// Equivalentes para el tema oscuro: solo se usan si el usuario NO personalizó ese color.
const UI_COLOR_DARK = {
  ars: "#4ade80", usd: "#60a5fa", rg: "#94a3b8", accent: "#3b4a7a",
  cat_parent: "#e5e7eb", cat_child: "#aab4c3",
  monto_egreso: "#e5e7eb",
  egreso: "#f87171", ingreso: "#4ade80", real: "#facc15",
  venc_urg: "#f87171", venc_pronto: "#fbbf24",
  presup_txt: "#9ca3af",
};
function _isDarkTheme() { return document.documentElement.dataset.themeResolved === "dark"; }

// Lee una variable CSS del :root (para pasar colores configurables a Chart.js).
function _cssVar(name, fallback) {
  const v = getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  return v || fallback;
}
const UI_PREF_DEFAULTS = {
  dias_urgente:          1,
  dias_pronto:           4,
  hoy_margen_ritmo:      10,           // Hoy: puntos de % de gasto por encima del % del mes para avisar "Vas rápido"
  hoy_base:              "presupuesto", // Hoy: la tarjeta compara contra el presupuesto o contra los ingresos
  chart_anim:            false,        // animación de los gráficos
  venc_proximos_dias:    30,           // horizonte de la lista "Próximos vencimientos" de la home (0 = ocultar)
  graf_meses:            "6",          // último período elegido en Gráficos (lo guarda el propio selector)
  graf_moneda:           "ARS",        // última moneda elegida en Gráficos
  font_size:             15,
  font_sistema:          true,         // iPhone/iPad: seguir el tamaño de letra de Ajustes (multiplica font_size)
  venc_show_proximos:    true,
  venc_show_rg5617:      true,
  venc_show_pdf_ref:     true,
  chart_home_mode:       "normal",     // "normal" | "compact" | "hidden"
  bud_chart_mode:        "normal",     // "normal" | "compact" | "hidden"
  tab_icon_mode:         "icons_text", // "icons_text" | "icons" | "text"
  decimals:              0,            // decimales a mostrar en los montos (0 | 2)
  theme:                 "light",      // "light" | "dark" | "auto" (según el sistema)
};

// Cache de decimales para los montos (lo lee _fmtNum2 en caliente). Se refresca en applyUiPrefs().
let _montoDecimals = UI_PREF_DEFAULTS.decimals;

function getUiPref(key) {
  const stored = JSON.parse(localStorage.getItem("ui_prefs") || "{}");
  return key in stored ? stored[key] : UI_PREF_DEFAULTS[key];
}

// Valores por defecto viejos: quien los tenga guardados recibe el nuevo (2.0.16: contraste 4,5:1).
const UI_COLOR_DEFAULTS_VIEJOS = { ingreso: ["#16a34a"] };
// Texto naranja de «vence pronto»: el naranja vivo queda para bordes; para letra, uno legible.
const _VENC_PRONTO_TEXTO = { light: "#b45309", dark: "#fbbf24" };

function applyUiColors() {
  const stored = JSON.parse(localStorage.getItem("ui_colors") || "{}");
  let migrado = false;
  for (const [k, viejos] of Object.entries(UI_COLOR_DEFAULTS_VIEJOS))
    if (viejos.includes(String(stored[k] || "").toLowerCase())) { stored[k] = UI_COLOR_DEFAULTS[k]; migrado = true; }
  if (migrado) localStorage.setItem("ui_colors", JSON.stringify(stored));
  const c = { ...UI_COLOR_DEFAULTS, ...stored };
  const prontoPropio = c.venc_pronto !== UI_COLOR_DEFAULTS.venc_pronto;
  if (_isDarkTheme()) {
    for (const k of Object.keys(UI_COLOR_DARK)) if (c[k] === UI_COLOR_DEFAULTS[k]) c[k] = UI_COLOR_DARK[k];
  }
  const root = document.documentElement;
  root.style.setProperty("--color-ars",        c.ars);
  root.style.setProperty("--color-usd",        c.usd);
  root.style.setProperty("--color-rg5617",     c.rg);
  root.style.setProperty("--color-accent",     c.accent);
  root.style.setProperty("--color-cat-parent", c.cat_parent);
  root.style.setProperty("--color-cat-child",  c.cat_child);
  root.style.setProperty("--color-monto-egreso", c.monto_egreso);
  root.style.setProperty("--color-egreso",      c.egreso);
  root.style.setProperty("--color-ingreso",     c.ingreso);
  root.style.setProperty("--color-presup",      c.presup_txt);
  root.style.setProperty("--color-real",        c.real);
  root.style.setProperty("--color-venc-urg",    c.venc_urg);
  root.style.setProperty("--color-venc-pronto", c.venc_pronto);
  root.style.setProperty("--color-venc-pronto-texto",
    prontoPropio ? c.venc_pronto : _VENC_PRONTO_TEXTO[_isDarkTheme() ? "dark" : "light"]);
}

// Resuelve el tema (claro/oscuro/auto), lo marca en <html> y adapta Chart.js.
function applyTheme() {
  const pref = getUiPref("theme");
  const dark = pref === "dark" || (pref === "auto" && window.matchMedia?.("(prefers-color-scheme: dark)").matches);
  const was = document.documentElement.dataset.themeResolved;
  document.documentElement.dataset.themeResolved = dark ? "dark" : "light";
  if (window.Chart) {
    Chart.defaults.color       = dark ? "#cbd5e1" : "#666";
    Chart.defaults.borderColor = dark ? "rgba(148,163,184,.2)" : "rgba(0,0,0,.1)";
  }
  applyUiColors();
  return was !== document.documentElement.dataset.themeResolved;
}
window.matchMedia?.("(prefers-color-scheme: dark)").addEventListener?.("change", () => {
  if (getUiPref("theme") === "auto") { applyTheme(); _reloadCharts(); }
});
function _reloadCharts() {
  try { loadCharts(); loadBudgetChart(); loadMonthlyChart(); } catch (_) {}
}

function applyUiPrefs() {
  if (applyTheme()) setTimeout(_reloadCharts, 0);
  // Decimales en montos (lo lee _fmtNum2)
  _montoDecimals = parseInt(getUiPref("decimals"), 10) || 0;
  // Font size
  const fs = getUiPref("font_size");
  document.documentElement.style.fontSize = _letraBase(fs) + "px";
  if (window.Chart) {
    // Gráficos con la misma letra que el resto (tamaño --fs-xs)
    Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
    Chart.defaults.font.size   = Math.round(fs * .75);
    if (window._chartAnimDefault === undefined) window._chartAnimDefault = Chart.defaults.animation;
    Chart.defaults.animation = getUiPref("chart_anim") ? window._chartAnimDefault : false;
  }
  // Chart defaults — set select values now so loadCharts() picks them up
  const mSel = document.getElementById("cf-meses");
  const monSel = document.getElementById("cf-moneda");
  if (mSel)   mSel.value   = getUiPref("graf_meses");
  if (monSel) monSel.value = getUiPref("graf_moneda");
  // Home chart size
  _applyChartMode(getUiPref("chart_home_mode"));
  _applyBudChartMode(getUiPref("bud_chart_mode"));
  // Tab icon mode
  _applyTabIconMode(getUiPref("tab_icon_mode"));
  // Top charts order
  _applyTopChartsOrder();
}

function _applyTabIconMode(mode) {
  document.body.classList.remove("tab-mode-icons", "tab-mode-text");
  if (mode === "icons") document.body.classList.add("tab-mode-icons");
  if (mode === "text")  document.body.classList.add("tab-mode-text");
}

function _applyTopChartsOrder() {
  const swapped = localStorage.getItem("top_charts_swapped") === "1";
  const bud     = document.getElementById("bud-chart-card");
  const monthly = document.getElementById("home-chart-card");
  if (!bud || !monthly) return;
  bud.style.order     = swapped ? 1 : 0;
  monthly.style.order = swapped ? 0 : 1;
  const budUp    = document.getElementById("bud-ctrl-up");
  const budDn    = document.getElementById("bud-ctrl-dn");
  const monthUp  = document.getElementById("monthly-ctrl-up");
  const monthDn  = document.getElementById("monthly-ctrl-dn");
  if (budUp)   budUp.disabled   = !swapped;
  if (budDn)   budDn.disabled   =  swapped;
  if (monthUp) monthUp.disabled =  swapped;
  if (monthDn) monthDn.disabled = !swapped;
}

function _swapTopCharts() {
  const swapped = localStorage.getItem("top_charts_swapped") === "1";
  localStorage.setItem("top_charts_swapped", swapped ? "0" : "1");
  _applyTopChartsOrder();
}

const _CHART_MODE_CYCLE  = ["normal", "compact", "hidden"];
const _CHART_MODE_LABELS = { normal: "▾", compact: "▸", hidden: "▴" };
const _CHART_MODE_TITLES = { normal: "Compactar gráfico", compact: "Ocultar gráfico", hidden: "Mostrar gráfico" };

const _BUD_MODE_CYCLE  = ["normal", "compact", "hidden"];
const _BUD_MODE_LABELS = { normal: "▾", compact: "▸", hidden: "▴" };
const _BUD_MODE_TITLES = { normal: "Compactar gráfico", compact: "Ocultar gráfico", hidden: "Mostrar gráfico" };

function _applyChartMode(mode) {
  const card = document.getElementById("home-chart-card");
  const btn  = document.getElementById("home-chart-toggle");
  if (!card) return;
  card.classList.remove("chart-card--compact", "chart-card--hidden");
  if (mode === "compact") card.classList.add("chart-card--compact");
  if (mode === "hidden")  card.classList.add("chart-card--hidden");
  if (btn) {
    btn.textContent = _CHART_MODE_LABELS[mode] || "▾";
    btn.title       = _CHART_MODE_TITLES[mode] || "";
  }
}

function toggleChartMode() {
  const current = getUiPref("chart_home_mode");
  const idx     = _CHART_MODE_CYCLE.indexOf(current);
  const next    = _CHART_MODE_CYCLE[(idx + 1) % _CHART_MODE_CYCLE.length];
  const stored  = JSON.parse(localStorage.getItem("ui_prefs") || "{}");
  stored.chart_home_mode = next;
  localStorage.setItem("ui_prefs", JSON.stringify(stored));
  _applyChartMode(next);
}

applyUiColors();
applyUiPrefs();

// v0.2.35: unified sign convention — positive monto = egreso for ALL sources.
/** Devuelve true si el movimiento es un egreso (dinero que sale). */
function _isEgreso(monto) {
  return parseFloat(monto) > 0;
}

// ── Palette ───────────────────────────────────────────────────────────────────
const PALETTE = [
  "#6366f1","#22c55e","#f59e0b","#ef4444","#3b82f6",
  "#ec4899","#14b8a6","#f97316","#8b5cf6","#84cc16",
  "#06b6d4","#a855f7","#eab308","#10b981","#f43f5e",
];


// ── Main tabs ─────────────────────────────────────────────────────────────────
// Las solapas van abajo en celular y a la izquierda desde 641px: nunca ocupan alto
// arriba. Solo se mide la barra superior, debajo de la cual se pegan la barra
// lateral y la barra de filtros de Gastos.
const _navBar = document.querySelector(".navbar");
const _tabMas = document.getElementById("tab-mas");   // "Más" de la barra de abajo
function _medirNavbar() {
  document.documentElement.style.setProperty("--navbar-h", `${_navBar.offsetHeight}px`);
}
if ("ResizeObserver" in window) new ResizeObserver(_medirNavbar).observe(_navBar);
_medirNavbar();

// Hoy es lo primero que se ve: sus pedidos salen antes que el resto, y los gráficos
// (que no se ven hasta abrir su solapa) esperan a que Hoy termine para no competir
// con él en el servidor. No depende de los filtros de mes.
let _hoyPeriodo = null;  // período que muestra la tarjeta principal de Hoy; null = el actual
let _ayerFecha = null;   // día que muestra la tarjeta del día; null = hoy, o ayer si hoy no hay gastos (lo decide el server)
let _gastosIdsFiltro = null;   // {ids:Set, etiqueta}: Movimientos abierto desde una fila de Hoy
const _hoyListo = Promise.allSettled([loadHoy(), loadAyer()]);
_hoyListo.then(() => loadHoyCategorizar());

// «‹ Hoy» / «‹ Presupuesto»…: al llegar a Movimientos desde otra pantalla (una fila de Hoy, una
// cuenta, una categoría del presupuesto) la barra ofrece volver ahí, a la misma posición.
let _volverA = null;
const _ETIQ_TAB = { resumen: "Hoy", graficos: "Gráficos", gastos: "Movimientos", cuotas: "Pagos", presupuesto: "Presupuesto", config: "Config" };
function _origenActual() {
  const t = document.querySelector(".tab.active")?.dataset.tab;
  return t && t !== "gastos" ? { tab: t, y: window.scrollY } : null;
}
function _ponerVolver(o) {
  _volverA = o || null;
  const b = document.getElementById("gastos-volver"); if (!b) return;
  b.hidden = !_volverA;
  if (_volverA) document.getElementById("gastos-volver-txt").textContent = _ETIQ_TAB[_volverA.tab] || "Atrás";
}
function _abrirMovimientosDesde() {
  const o = _origenActual();
  document.querySelector('.tab[data-tab="gastos"]')?.click();
  if (o) _ponerVolver(o);
}
document.getElementById("gastos-volver")?.addEventListener("click", () => {
  const o = _volverA; if (!o) return;
  _ponerVolver(null);
  document.querySelector(`.tab[data-tab="${o.tab}"]`)?.click();
  [0, 250, 700].forEach(ms => setTimeout(() => window.scrollTo(0, o.y), ms));   // las tarjetas se recargan y cambian de alto
});

document.querySelectorAll(".tab").forEach(tab => {
  tab.addEventListener("click", () => {
    // Como en iOS: volver a tocar la solapa activa con la página bajada la sube
    // hasta arriba (sin recargar). Ya arriba, la toca como siempre (recarga).
    if (tab.classList.contains("active") && window.scrollY > 0) { _subirArriba(); return; }
    if (tab.dataset.tab !== "gastos") _ponerVolver(null);   // salió de Movimientos por su cuenta
    // Si se cambia de pestaña con la página bajada, la nueva arranca desde arriba.
    if (window.scrollY > 0) window.scrollTo(0, 0);
    document.querySelectorAll(".tab").forEach(t => t.classList.remove("active"));
    document.querySelectorAll(".tab-content").forEach(s => s.classList.remove("active"));
    tab.classList.add("active");
    sessionStorage.setItem("solapa", tab.dataset.tab);
    _tabMas.classList.toggle("active", tab.classList.contains("tab-en-mas"));
    document.getElementById(`tab-${tab.dataset.tab}`).classList.add("active");
    _navPantalla();
    if (tab.dataset.tab === "resumen")     { loadHoy(); loadAyer(); loadSaldos(); loadVencimientos(); }
    if (tab.dataset.tab === "gastos" && !_gastosPedidos) loadGastos();   // se abrió antes que la precarga
    if (tab.dataset.tab === "graficos")    { loadCharts(); loadBudgetChart(); _monthlyChart?.resize(); }
    if (tab.dataset.tab === "cuotas")      { loadCuotas(); loadPagos(); loadVencProximos(); }
    if (tab.dataset.tab === "presupuesto") {
      // En la vista por año esos dos datos no se ven: se piden al pasar a Mes.
      loadPresupuesto();
      if (_presupModo() === "mes") { loadTcConfig(); loadPresupuestoUsuario(); }
    }
    if (tab.dataset.tab === "config")      { _restoreCfgSections(); renderUsuarios(); renderUserRules(); loadCuentas(); loadImportaciones(); renderUiSettings(); loadCategoriasManaged(); loadDedupConfig(); loadScraperHorario(); loadPeriodoConfig(); loadIngresosConfig(); loadPresupAnualConfig(); loadSugerenciaExcluir(); loadTcConfig(); loadVencMatchConfig(); loadCategorizacionConfig(); loadEfectivoConfig(); loadResumenesConfig(); }
  });
});

// "Más" (celular): hoja con las solapas que no entran en la barra de abajo.
_tabMas.addEventListener("click", () => {
  const items = [...document.querySelectorAll(".tab.tab-en-mas")].map(t => ({
    label: t.querySelector(".tab-text").textContent.trim(),
    glyph: t.querySelector(".tab-glyph")?.cloneNode(true),
    active: t.classList.contains("active"),
    onClick: () => t.click(),
  }));
  _tabMas.setAttribute("aria-expanded", "true");
  _abrirHoja("hoja-mas", "Más", items, _tabMas, () => _tabMas.setAttribute("aria-expanded", "false"));
});

// ── Gastos sub-tabs ────────────────────────────────────────────────────────────
document.querySelectorAll(".gtab[data-gtab]").forEach(tab => {
  tab.addEventListener("click", () => {
    tab.parentElement.querySelectorAll(".gtab").forEach(t => { t.classList.remove("active"); t.setAttribute("aria-selected", "false"); });
    document.querySelectorAll(".gtab-content").forEach(p => p.classList.remove("active"));
    tab.classList.add("active"); tab.setAttribute("aria-selected", "true");
    document.getElementById(`gtab-${tab.dataset.gtab}`).classList.add("active");
    if (tab.dataset.gtab === "transferencias") loadTransferWorkspace();
    if (tab.dataset.gtab === "duplicados") loadDuplicates();
  });
});

// ── Config: lista de secciones + sección abierta ─────────────────────────────
// Ancho: la lista queda al costado. Angosto (celular): la lista es la portada y
// cada sección la reemplaza, con "‹ Config" para volver (como Cuentas).
const _mqCfgAngosto = window.matchMedia("(max-width: 699px)");
function switchCfgTab(id) {
  document.querySelectorAll(".cfg-tab").forEach(t => t.classList.remove("active"));
  document.querySelectorAll(".cfg-tab-content").forEach(p => p.classList.remove("active"));
  const btn   = document.querySelector(`.cfg-tab[data-cfgtab="${id}"]`);
  const panel = document.getElementById(`cfg-tab-${id}`);
  if (btn)   btn.classList.add("active");
  if (panel) panel.classList.add("active");
  document.getElementById("tab-config")?.classList.add("cfg-con-seccion");
  sessionStorage.setItem("cfg-seccion", id);
  // En el turno siguiente: al recargar se restaura la sección antes de que el
  // resto del archivo haya declarado lo que estas cargas usan.
  if (id === "log") setTimeout(loadLogs);
  if (id === "avisos") setTimeout(() => { refreshPushState(); loadVencNotifConfig(); });
}
function _cfgVolver() {
  document.getElementById("tab-config")?.classList.remove("cfg-con-seccion");
  sessionStorage.removeItem("cfg-seccion");
  window.scrollTo(0, 0);
}
document.querySelectorAll(".cfg-tab").forEach(tab => {
  tab.addEventListener("click", () => {
    switchCfgTab(tab.dataset.cfgtab);
    if (_mqCfgAngosto.matches) window.scrollTo(0, 0);
  });
});
// Encabezado de cada sección: volver (solo angosto), título y estado del guardado.
document.querySelectorAll(".cfg-tab-content").forEach(panel => {
  const id = panel.id.replace("cfg-tab-", "");
  const nombre = document.querySelector(`.cfg-tab[data-cfgtab="${id}"] .tab-text`)?.textContent || id;
  const cab = document.createElement("div");
  cab.className = "cfg-pag-cab";
  const volver = document.createElement("button");
  volver.type = "button"; volver.className = "cfg-volver"; volver.textContent = "‹ Config";
  volver.onclick = _cfgVolver;
  const h = document.createElement("h2");
  h.className = "cfg-pag-tit"; h.textContent = nombre;
  const estado = document.createElement("span");
  estado.className = "cfg-estado"; estado.setAttribute("aria-live", "polite");
  cab.append(volver, h, estado);
  panel.prepend(cab);
});
(() => {
  const guardada = sessionStorage.getItem("cfg-seccion");
  if (guardada && document.getElementById(`cfg-tab-${guardada}`)) switchCfgTab(guardada);
  else if (_mqCfgAngosto.matches) document.getElementById("tab-config")?.classList.remove("cfg-con-seccion");
  else switchCfgTab("categorias");
})();
_mqCfgAngosto.addEventListener("change", e => {
  // Al pasar a ancho siempre hay una sección abierta.
  if (!e.matches && !document.getElementById("tab-config")?.classList.contains("cfg-con-seccion")) switchCfgTab("categorias");
});

// ── Config: guardado automático ──────────────────────────────────────────────
// Cada grupo [data-autosave="fn"] llama a su función de guardado al cambiar un
// campo (o al tocar un botón en los grupos libres, que agregan/quitan filas).
const _cfgAutosaveTimers = {};
function _cfgEstado(panel, txt, tipo) {
  const el = panel?.querySelector(".cfg-estado");
  if (!el) return;
  el.textContent = txt;
  el.dataset.tipo = tipo || "";
  clearTimeout(el._t);
  if (tipo === "ok") el._t = setTimeout(() => { el.textContent = ""; }, 2200);
}
function _cfgAutosave(grupo) {
  const fn = window[grupo.dataset.autosave];
  if (typeof fn !== "function") return;
  const panel = grupo.closest(".cfg-tab-content");
  const key = grupo.dataset.autosave;
  clearTimeout(_cfgAutosaveTimers[key]);
  _cfgEstado(panel, "Guardando…", "");
  _cfgAutosaveTimers[key] = setTimeout(async () => {
    try { await fn(true); _cfgEstado(panel, "✓ Guardado", "ok"); }
    catch (e) { console.warn("autosave", key, e); _cfgEstado(panel, "No se pudo guardar", "err"); }
  }, 450);
}
document.addEventListener("change", e => {
  const g = e.target.closest?.("[data-autosave]");
  if (g && !e.target.matches(".chips-entrada")) _cfgAutosave(g);
});
document.addEventListener("click", e => {
  const g = e.target.closest?.(".cfg-grupo-libre[data-autosave]");
  if (g && e.target.closest("button")) setTimeout(() => _cfgAutosave(g), 0);
});

// ── Listas de a una por línea → chips ────────────────────────────────────────
// El <textarea data-chips> sigue siendo el dato (lo leen y escriben los load/save
// de siempre); queda oculto y se dibuja como chips con un campo para agregar.
function _chipsMontar(ta) {
  const caja = document.createElement("div");
  caja.className = "chips-editor";
  const entrada = document.createElement("input");
  entrada.type = "text"; entrada.className = "tag-input chips-entrada";
  if (ta.dataset.chipsList) entrada.setAttribute("list", ta.dataset.chipsList);   // sugerencias (p. ej. categorías)
  entrada.placeholder = ta.placeholder ? `Agregar (ej. ${ta.placeholder})` : "Agregar";
  entrada.setAttribute("aria-label", "Agregar a " + (ta.getAttribute("aria-label") || "la lista"));
  const items = () => (ta.value || "").split("\n").map(x => x.trim()).filter(Boolean);
  const escribir = lista => {
    _setVal.call(ta, lista.join("\n"));
    dibujar();
    ta.dispatchEvent(new Event("change", { bubbles: true }));
  };
  const dibujar = () => {
    caja.querySelectorAll(".tag").forEach(c => c.remove());
    items().forEach((txt, i) => {
      const chip = document.createElement("span");
      chip.className = "tag";
      const t = document.createElement("span"); t.textContent = txt;
      t.className = "tag-label al-mantener";
      t.title = "Doble clic (o mantener apretado) para editar";
      t.ondblclick = () => editar(t, i, txt);
      const x = document.createElement("button");
      x.type = "button"; x.className = "tag-x"; x.textContent = "×";
      x.setAttribute("aria-label", "Quitar " + txt);
      x.onclick = () => { const l = items(); l.splice(i, 1); escribir(l); };
      chip.append(t, x);
      caja.insertBefore(chip, entrada);
    });
  };
  // Doble clic (o mantener apretado) sobre un chip: se edita en el lugar, como las
  // palabras clave. Enter o salir guarda, Esc cancela; vacío lo quita.
  const editar = (t, i, orig) => {
    const inp = document.createElement("input");
    inp.type = "text"; inp.className = "tag-edit-input"; inp.value = orig;
    inp.setAttribute("aria-label", "Editar " + orig);
    inp.style.width = Math.max(60, orig.length * 8) + "px";
    let listo = false;
    const guardar = () => {
      if (listo) return; listo = true;
      const v = inp.value.trim(), l = items();
      if (v === orig) { dibujar(); return; }
      if (!v || l.some((x, k) => k !== i && x === v)) l.splice(i, 1);
      else l[i] = v;
      escribir(l);
    };
    inp.addEventListener("keydown", e => {
      if (e.key === "Enter") { e.preventDefault(); guardar(); }
      else if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); listo = true; dibujar(); }
    });
    inp.addEventListener("blur", guardar);
    t.replaceWith(inp);
    inp.focus(); inp.select();
  };
  const agregar = () => {
    const v = entrada.value.trim();
    if (!v) return;
    const l = items();
    if (!l.includes(v)) l.push(v);
    entrada.value = "";
    escribir(l);
  };
  entrada.addEventListener("keydown", e => {
    if (e.key === "Enter") { e.preventDefault(); agregar(); }
    else if (e.key === "Backspace" && !entrada.value) { const l = items(); if (l.length) { l.pop(); escribir(l); } }
  });
  entrada.addEventListener("blur", agregar);
  caja.addEventListener("click", e => { if (e.target === caja) entrada.focus(); });
  caja.append(entrada);
  ta.after(caja);
  // Cuando un load asigna .value, los chips se redibujan solos.
  const desc = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, "value");
  const _setVal = desc.set;
  Object.defineProperty(ta, "value", {
    get() { return desc.get.call(this); },
    set(v) { _setVal.call(this, v); dibujar(); },
  });
  dibujar();
}
document.querySelectorAll("textarea[data-chips]").forEach(_chipsMontar);

// ── Config inner-accordion (expandable sections within sub-tabs) ──────────────
function toggleCfgSection(id) {
  const body  = document.getElementById(`cfg-body-${id}`);
  const arrow = document.getElementById(`cfg-arr-${id}`);
  if (!body) return;
  const open = body.style.display !== "none";
  body.style.display = open ? "none" : "";
  if (arrow) arrow.textContent = open ? "+" : "−";
  localStorage.setItem(`cfg-section-${id}`, open ? "0" : "1");
}

function _restoreCfgSections() {
  ["pers-list", "pers-rules",
   "proc-categorizacion", "proc-importacion", "proc-periodo", "proc-vencimientos"].forEach(id => {
    if (localStorage.getItem(`cfg-section-${id}`) !== "1") return;
    const body  = document.getElementById(`cfg-body-${id}`);
    const arrow = document.getElementById(`cfg-arr-${id}`);
    if (body)  body.style.display = "";
    if (arrow) arrow.textContent  = "−";
  });
}

// ── Solapa Resumen: cada bloque (Cuentas, Tarjetas) se colapsa por separado ──
document.querySelectorAll(".hs-card[data-hs]").forEach(card => {
  const key = `hs-collapsed-${card.dataset.hs}`;
  const btn = card.querySelector(".hs-collapse");
  const body = card.querySelector(".hs-card-body");
  const apply = collapsed => {
    body.hidden = collapsed;
    card.classList.toggle("collapsed", collapsed);
    btn.setAttribute("aria-expanded", String(!collapsed));
    btn.querySelector(".hs-arrow").textContent = collapsed ? "▸" : "▾";
  };
  btn.addEventListener("click", () => {
    const collapsed = !body.hidden;
    apply(collapsed);
    localStorage.setItem(key, collapsed ? "1" : "0");
  });
  const guardado = localStorage.getItem(key);
  apply(guardado === null ? card.dataset.hsDefault === "collapsed" : guardado === "1");
});

// ── UI settings (Interfaz tab) ────────────────────────────────────────────────
// ── Dedup config (Config → Importación) ──────────────────────────────────────

// Variación aleatoria (± min) del horario de los scrapers (Config → Importación).
async function loadScraperHorario() {
  try {
    const r = await api(`/api/config/scraper-horario`);
    if (!r.ok) return;
    const d = await r.json();
    const el = document.getElementById("scraper-jitter-min");
    if (el) el.value = d.scraper_jitter_min ?? 15;
  } catch (e) { console.warn("loadScraperHorario:", e); }
}
async function saveScraperHorario() {
  const el = document.getElementById("scraper-jitter-min");
  const v = Math.max(0, Math.min(60, parseInt(el?.value, 10) || 0));
  if (el) el.value = v;
  const r = await api(`/api/config/scraper-horario`, { method: "PUT", json: { scraper_jitter_min: v } });
  if (!r.ok) throw new Error("scraper-horario " + r.status);
}

async function loadDedupConfig() {
  try {
    const r = await api(`/api/config/dedup`);
    if (!r.ok) return;
    const d = await r.json();
    const pEl = document.getElementById("dedup-prefijos");
    const eEl = document.getElementById("dedup-exactos");
    const cEl = document.getElementById("tarjeta-consumo-patrones");
    if (pEl) pEl.value = (d.dedup_prefijos || []).join("\n");
    if (eEl) eEl.value = (d.dedup_exactos  || []).join("\n");
    if (cEl) cEl.value = (d.tarjeta_consumo_pago_patrones || []).join("\n");
    const nd = document.getElementById("dedup-numero-dias"); if (nd && d.dedup_numero_dias != null) nd.value = d.dedup_numero_dias;
    const a = document.getElementById("dedup-pdf-auto");   if (a) a.checked = !!d.dedup_pdf_scraper_auto;
    const di = document.getElementById("dedup-pdf-dias");  if (di && d.dedup_pdf_scraper_dias != null) di.value = d.dedup_pdf_scraper_dias;
    const t = document.getElementById("dedup-pdf-tol");    if (t && d.dedup_pdf_scraper_tol != null) t.value = d.dedup_pdf_scraper_tol;
    await _renderDedupCuentas(d.dedup_pdf_scraper_excluir || []);
  } catch(e) { console.warn("loadDedupConfig:", e); }
}

// Un check por cuenta no manual; se guardan las DESTILDADAS (así una cuenta nueva entra sola).
async function _renderDedupCuentas(excluidas) {
  const box = document.getElementById("dedup-pdf-cuentas");
  if (!box) return;
  const cuentas = await (await api(`/api/cuentas`)).json();
  box.replaceChildren(...cuentas.filter(c => c.tipo !== "manual").map(c => {
    const label = document.createElement("label"), chk = document.createElement("input");
    chk.type = "checkbox"; chk.value = c.fuente; chk.checked = !excluidas.includes(c.fuente);
    label.append(chk, ` ${c.nombre || c.fuente}`);
    return label;
  }));
}

async function saveDedupConfig() {
  const pEl = document.getElementById("dedup-prefijos");
  const eEl = document.getElementById("dedup-exactos");
  const cEl = document.getElementById("tarjeta-consumo-patrones");
  const msgEl = document.getElementById("dedup-save-msg");
  const prefijos = (pEl?.value || "").split("\n").map(s => s.trim()).filter(Boolean);
  const exactos  = (eEl?.value || "").split("\n").map(s => s.trim()).filter(Boolean);
  const patrones = (cEl?.value || "").split("\n").map(s => s.trim()).filter(Boolean);
  try {
    const r = await api(`/api/config/dedup`, {
      method: "PUT",
      json: { dedup_prefijos: prefijos, dedup_exactos: exactos,
                             dedup_numero_dias: document.getElementById("dedup-numero-dias")?.value ?? "",
                             tarjeta_consumo_pago_patrones: patrones,
                             dedup_pdf_scraper_auto: !!document.getElementById("dedup-pdf-auto")?.checked,
                             dedup_pdf_scraper_dias: document.getElementById("dedup-pdf-dias")?.value || 0,
                             dedup_pdf_scraper_tol: document.getElementById("dedup-pdf-tol")?.value || 0,
                             // Si la lista no llegó a dibujarse, no pisar lo guardado.
                             ...(document.querySelector("#dedup-pdf-cuentas input") && {
                               dedup_pdf_scraper_excluir: [...document.querySelectorAll("#dedup-pdf-cuentas input:not(:checked)")].map(i => i.value),
                             }) },
    });
    if (r.ok) {
      if (msgEl) { msgEl.textContent = "Guardado ✓"; setTimeout(() => { msgEl.textContent = ""; }, 2500); }
    }
  } catch(e) { console.warn("saveDedupConfig:", e); }
}

// ── Período / Ciclo de cobro ───────────────────────────────────────────────
// Cada período empieza el día que entró el sueldo (o el día hábil de la regla);
// la lista de Períodos deja corregir a mano cuándo empieza cada uno (periodos.py).
function renderPeriodoState() {
  const on = document.getElementById("periodo-activo")?.checked;
  document.getElementById("periodo-body")?.classList.toggle("cfg-apagado", !on);
}

const _PERIODO_ORIGEN = { sueldo: "entró el sueldo", regla: "día hábil", manual: "a mano" };

function _periodoFila(p, actual) {
  const fila = document.createElement("label");
  fila.className = "cfg-fila";
  const [y, m] = p.mes.split("-").map(Number);
  let nombre = new Date(y, m - 1, 1).toLocaleDateString("es-AR", { month: "long", year: "numeric" }).replace(" de ", " ");
  nombre = nombre[0].toUpperCase() + nombre.slice(1) + (p.mes === actual ? " (actual)" : "");
  const hasta = p.fin ? ` → ${_fmtDMY(p.fin)}` : "";
  fila.innerHTML = `<span class="cfg-fila-txt"><span class="cfg-fila-nombre"></span><span class="cfg-fila-desc"></span></span><span class="cfg-valor"></span>`;
  fila.querySelector(".cfg-fila-nombre").textContent = nombre;
  fila.querySelector(".cfg-fila-desc").textContent = `${_fmtDMY(p.inicio)}${hasta} · ${_PERIODO_ORIGEN[p.origen] || p.origen}`;
  const inp = document.createElement("input");
  inp.type = "date"; inp.value = p.inicio;
  inp.setAttribute("aria-label", `Inicio de ${nombre}`);
  inp.onchange = () => _periodoPoner(p.mes, inp.value);
  const valor = fila.querySelector(".cfg-valor");
  valor.append(inp);
  if (p.origen === "manual") {
    const b = document.createElement("button");
    b.type = "button"; b.className = "btn btn-sm simbolo-solo"; b.textContent = "↺";
    b.title = "Volver a automático"; b.setAttribute("aria-label", `Volver ${nombre} a automático`);
    b.onclick = e => { e.preventDefault(); _periodoPoner(p.mes, ""); };
    valor.append(b);
  }
  return fila;
}

async function _periodoPoner(mes, inicio) {
  const r = await api(`/api/config/periodo/${mes}`, { method: "PUT", json: { inicio } });
  if (!r.ok) {
    const e = await r.json().catch(() => ({}));
    showToast(e.detail || "No se pudo cambiar el período.", "err");
  }
  await loadPeriodoConfig();
  refreshAfterDataChange();
}

function _renderPeriodos(d) {
  const box = document.getElementById("periodos-box"), lista = document.getElementById("periodos-lista");
  if (!box || !lista) return;
  // Hasta el siguiente al actual, del más nuevo al más viejo; los de hace más de un año, plegados.
  const ps = (d.periodos || []).filter(p => p.mes <= _mesMas(d.periodo_actual, 1)).reverse();
  box.hidden = !d.periodo_activo || !ps.length;
  lista.replaceChildren(...ps.slice(0, 14).map(p => _periodoFila(p, d.periodo_actual)));
  box.querySelector(".periodos-viejos")?.remove();
  if (ps.length > 14) {
    const det = document.createElement("details");
    det.className = "cfg-plegable periodos-viejos";
    det.innerHTML = `<summary class="cfg-grupo-tit">Anteriores (${ps.length - 14})</summary><div class="cfg-grupo"></div>`;
    det.querySelector(".cfg-grupo").append(...ps.slice(14).map(p => _periodoFila(p, d.periodo_actual)));
    lista.after(det);
  }
}

function _mesMas(ym, n) {
  const [y, m] = ym.split("-").map(Number);
  const d = new Date(y, m - 1 + n, 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}`;
}

async function loadPeriodoConfig() {
  try {
    const r = await api(`/api/config/periodo`);
    if (!r.ok) return;
    const d = await r.json();
    const el = id => document.getElementById(id);
    if (el("periodo-activo")) el("periodo-activo").checked = !!d.periodo_activo;
    if (el("periodo-habil")) el("periodo-habil").value = d.periodo_dia_habil ?? 2;
    if (el("periodo-sueldo-min")) el("periodo-sueldo-min").value = d.periodo_sueldo_minimo ? d.periodo_sueldo_minimo : "";
    const sel = el("periodo-sueldo-cat");
    if (sel) {
      sel.replaceChildren(..._catOptions(d.periodo_sueldo_categoria).slice(1));
      sel.value = d.periodo_sueldo_categoria || "Sueldo";
    }
    renderPeriodoState();
    _renderPeriodos(d);
  } catch (e) { console.warn("loadPeriodoConfig:", e); }
}

async function savePeriodoConfig() {
  const el = id => document.getElementById(id);
  const habil = parseInt(el("periodo-habil")?.value, 10);
  const r = await api(`/api/config/periodo`, {
    method: "PUT",
    json: {
      periodo_activo: !!el("periodo-activo")?.checked,
      periodo_dia_habil: isNaN(habil) ? 2 : Math.max(1, Math.min(10, habil)),
      periodo_sueldo_categoria: el("periodo-sueldo-cat")?.value || "Sueldo",
      periodo_sueldo_minimo: parseFloat(el("periodo-sueldo-min")?.value) || 0,
    },
  });
  if (!r.ok) throw new Error("savePeriodoConfig");
  await loadPeriodoConfig();
  refreshAfterDataChange();
}

// ── Vencimientos / Confirmación de pago ────────────────────────────────────
function renderVencMatchState() {
  const on = document.getElementById("venc-match-activo")?.checked;
  const body = document.getElementById("venc-match-body");
  if (body) {
    body.classList.toggle("cfg-apagado", !on);
  }
}

async function loadIngresosConfig() {
  try {
    const r = await api(`/api/config/ingresos`);
    if (!r.ok) return;
    const d = await r.json();
    const ta = document.getElementById("ingresos-categorias");
    if (ta) ta.value = (d.hoy_ingresos_categorias || []).join("\n");
  } catch (e) { console.warn("loadIngresosConfig:", e); }
}

async function saveIngresosConfig() {
  const msgEl = document.getElementById("ingresos-save-msg");
  const cats = (document.getElementById("ingresos-categorias")?.value || "")
                 .split("\n").map(s => s.trim()).filter(Boolean);
  try {
    const r = await api(`/api/config/ingresos`, { method: "PUT", json: { hoy_ingresos_categorias: cats } });
    if (r.ok) {
      if (msgEl) { _msgTipo(msgEl, "ok"); msgEl.textContent = "Guardado ✓"; setTimeout(() => { msgEl.textContent = ""; }, 2500); }
      loadHoy();   // la tarjeta de Hoy se actualiza enseguida
    } else if (msgEl) { _msgTipo(msgEl, "err"); msgEl.textContent = "Error al guardar"; }
  } catch (e) {
    if (msgEl) { _msgTipo(msgEl, "err"); msgEl.textContent = "Error al guardar"; }
  }
}

async function loadSugerenciaExcluir() {
  try {
    const r = await api(`/api/config/sugerencia-excluir`);
    if (!r.ok) return;
    const d = await r.json();
    const ta = document.getElementById("sugerencia-excluir");
    if (ta) ta.value = (d.sugerencia_excluir || []).join("\n");
  } catch (e) { console.warn("loadSugerenciaExcluir:", e); }
}

async function saveSugerenciaExcluir() {
  const lista = (document.getElementById("sugerencia-excluir")?.value || "")
                  .split("\n").map(s => s.trim()).filter(Boolean);
  const r = await api(`/api/config/sugerencia-excluir`, { method: "PUT", json: { sugerencia_excluir: lista } });
  if (!r.ok) throw new Error("guardar");
}

async function loadVencMatchConfig() {
  try {
    const r = await api(`/api/config/venc-match`);
    const d = await r.json();
    const act = document.getElementById("venc-match-activo");
    const dias = document.getElementById("venc-match-dias");
    const ta  = document.getElementById("venc-match-tol-ars");
    const tu  = document.getElementById("venc-match-tol-usd");
    const apc = document.getElementById("venc-match-auto-pct");
    const cat = document.getElementById("venc-match-categorias");
    if (apc)  apc.value   = (d.pago_auto_monto_pct ?? 30);
    if (act)  act.checked = !!d.venc_pago_match_activo;
    if (dias) dias.value  = (d.venc_pago_match_dias ?? 8);
    if (ta)   ta.value    = (d.venc_pago_match_tol_ars ?? 5000);
    if (tu)   tu.value    = (d.venc_pago_match_tol_usd ?? 1);
    if (cat)  cat.value   = (d.venc_pago_match_categorias ?? ["Pago de Tarjeta"]).join("\n");
    renderVencMatchState();
  } catch (e) { console.warn("loadVencMatchConfig:", e); }
}

async function saveVencMatchConfig() {
  const msgEl  = document.getElementById("venc-match-save-msg");
  const activo = !!document.getElementById("venc-match-activo")?.checked;
  const diasRaw = parseInt(document.getElementById("venc-match-dias")?.value, 10);
  const dias    = isNaN(diasRaw) ? 8 : Math.max(0, Math.min(60, diasRaw));
  const tolArs  = Math.max(0, parseFloat(document.getElementById("venc-match-tol-ars")?.value) || 0);
  const tolUsd  = Math.max(0, parseFloat(document.getElementById("venc-match-tol-usd")?.value) || 0);
  const cats    = (document.getElementById("venc-match-categorias")?.value || "")
                    .split("\n").map(s => s.trim()).filter(Boolean);
  try {
    const r = await api(`/api/config/venc-match`, {
      method: "PUT",
      json: {
        venc_pago_match_activo:  activo,
        venc_pago_match_dias:    dias,
        venc_pago_match_tol_ars: tolArs,
        venc_pago_match_tol_usd: tolUsd,
        pago_auto_monto_pct:     Math.max(0, parseFloat(document.getElementById("venc-match-auto-pct")?.value) || 0),
        venc_pago_match_categorias: cats,
      },
    });
    if (r.ok) {
      if (msgEl) { _msgTipo(msgEl, "ok"); msgEl.textContent = "Guardado ✓"; setTimeout(() => { msgEl.textContent = ""; }, 2500); }
      loadVencimientos();   // refrescar el widget con los nuevos badges
    } else if (msgEl) {
      _msgTipo(msgEl, "err"); msgEl.textContent = "Error al guardar";
    }
  } catch (e) { console.warn("saveVencMatchConfig:", e); }
}

// ── Categorización con IA (Gemini) ──────────────────────────────
async function loadCategorizacionConfig() {
  try {
    const r = await api(`/api/config/categorizacion`);
    if (!r.ok) return;
    const d = await r.json();
    const setC = (id, v) => { const e = document.getElementById(id); if (e) e.checked = !!v; };
    const setV = (id, v) => { const e = document.getElementById(id); if (e && v != null) e.value = v; };
    setC("ia-auto", d.ia_auto); setC("ia-historial", d.ia_usar_historial); setC("ia-aprender", d.ia_aprender_reglas);
    setV("ia-modelo", d.ia_gemini_modelo); setV("ia-lote", d.ia_lote); setV("ia-ejemplos", d.ia_ejemplos);
    setV("ia-historial-mayoria", d.ia_historial_mayoria);
  } catch (e) { console.warn("loadCategorizacionConfig:", e); }
}

async function saveCategorizacionConfig() {
  const msgEl  = document.getElementById("cat-save-msg");
  try {
    const r = await api(`/api/config/categorizacion`, {
      method: "PUT",
      json: {
        ia_auto: !!document.getElementById("ia-auto")?.checked,
        ia_usar_historial: !!document.getElementById("ia-historial")?.checked,
        ia_aprender_reglas: !!document.getElementById("ia-aprender")?.checked,
        ia_gemini_modelo: document.getElementById("ia-modelo")?.value || "",
        ia_lote: document.getElementById("ia-lote")?.value || 30,
        ia_ejemplos: document.getElementById("ia-ejemplos")?.value || 40,
        ia_historial_mayoria: document.getElementById("ia-historial-mayoria")?.value || 80,
      },
    });
    if (r.ok) {
      if (msgEl) { _msgTipo(msgEl, "ok"); msgEl.textContent = "Guardado ✓"; setTimeout(() => { msgEl.textContent = ""; }, 2500); }
    } else {
      const e = await r.json().catch(() => ({}));
      if (msgEl) { _msgTipo(msgEl, "err"); msgEl.textContent = e.detail || "Error al guardar"; }
    }
  } catch (e) { console.warn("saveCategorizacionConfig:", e); }
}

async function runAiCategorize() {
  const btn = document.getElementById("ia-run-btn");
  const msg = document.getElementById("ia-run-msg");
  if (btn) btn.disabled = true;
  if (msg) { _msgTipo(msg, ""); msg.textContent = "Categorizando…"; }
  try {
    const r = await api(`/api/rules/ai-categorize`, { method: "POST" });
    const d = await r.json().catch(() => ({}));
    if (r.ok) {
      if (msg) { _msgTipo(msg, "ok");
        msg.textContent = `${d.categorizados || 0} categorizados · ${d.sin_resolver || 0} sin resolver` +
          (d.reglas_aprendidas ? ` · ${d.reglas_aprendidas} reglas nuevas` : ""); }
      if ((d.categorizados || 0) > 0) { try { await loadGastos(); } catch (_) {} _refrescarTrasCategorizar(); }
    } else if (msg) { _msgTipo(msg, "err"); msg.textContent = d.detail || "Error"; }
  } catch (e) {
    if (msg) { _msgTipo(msg, "err"); msg.textContent = "Error de red"; }
  } finally { if (btn) btn.disabled = false; }
}

// ── Efectivo y extracciones (Config → Importación) ────────────────────────────
async function loadEfectivoConfig() {
  try {
    const r = await api(`/api/config/efectivo`);
    if (!r.ok) return;
    const d = await r.json();
    const llenar = (id, moneda, elegida, efectiva) => {
      const sel = document.getElementById(id); if (!sel) return;
      const ops = (d.cuentas || []).filter(c => c.tipo === "manual" && c.moneda === moneda);
      sel.replaceChildren(new Option(efectiva ? "Automática" : "Ninguna", ""),
                          ...ops.map(c => new Option(c.nombre, c.fuente)));
      sel.value = elegida || "";
    };
    llenar("efectivo-ars", "ARS", d.efectivo_default_ars, d.efectivo_efectivo_ars);
    llenar("efectivo-usd", "USD", d.efectivo_default_usd, d.efectivo_efectivo_usd);
    const pal = document.getElementById("extraccion-palabras");
    if (pal) { pal.value = (d.extraccion_palabras || []).join("\n"); }
    const auto = document.getElementById("extraccion-auto"); if (auto) auto.checked = !!d.extraccion_auto;
    const desde = document.getElementById("extraccion-auto-desde");
    if (desde) desde.textContent = d.extraccion_auto && d.extraccion_auto_desde ? `desde el ${_fmtDMY(d.extraccion_auto_desde)}` : "solo las que lleguen desde que lo activás";
  } catch (e) { console.warn("loadEfectivoConfig:", e); }
}
async function saveEfectivoConfig() {
  const msgEl = document.getElementById("efectivo-save-msg");
  const palabras = (document.getElementById("extraccion-palabras")?.value || "").split("\n").map(s => s.trim()).filter(Boolean);
  try {
    const r = await api(`/api/config/efectivo`, { method: "PUT", json: {
      efectivo_default_ars: document.getElementById("efectivo-ars")?.value || "",
      efectivo_default_usd: document.getElementById("efectivo-usd")?.value || "",
      extraccion_palabras: palabras,
      extraccion_auto: !!document.getElementById("extraccion-auto")?.checked,
    } });
    if (r.ok) {
      if (msgEl) { _msgTipo(msgEl, "ok"); msgEl.textContent = "Guardado ✓"; setTimeout(() => { msgEl.textContent = ""; }, 2500); }
      loadEfectivoConfig();
    }
  } catch (e) { console.warn("saveEfectivoConfig:", e); }
}

// Extracciones de efectivo detectadas (Movimientos → Transferencias): se eligen y se convierten.
let _twExt = [];
async function loadTwExtracciones() {
  const sec = document.getElementById("tw-ext-section");
  if (!sec) return;
  const r = await api(`/api/gastos/extracciones`);
  _twExt = r.ok ? await r.json() : [];
  document.getElementById("tw-ext-count").textContent = _twExt.length ? `(${_twExt.length})` : "";
  if (!_twExt.length) { sec.style.display = "none"; return; }
  sec.style.display = "";
  const tot = {};
  _twExt.forEach(e => { tot[e.moneda] = (tot[e.moneda] || 0) + Math.abs(parseFloat(e.monto)); });
  document.getElementById("tw-ext-aviso").textContent =
    `Al convertirlas dejan de contar como gasto (hoy suman ${Object.entries(tot).map(([m, v]) => _fmtMoney(v, m)).join(" y ")}) y la plata pasa a tu cuenta de efectivo.`;
  const list = document.getElementById("tw-ext-list");
  list.replaceChildren(..._twExt.map(e => {
    const row = document.createElement("label");
    row.className = "tw-pair-row tw-sug-row";
    const chk = document.createElement("input"); chk.type = "checkbox"; chk.dataset.id = e.id;
    const txt = document.createElement("span"); txt.className = "tw-item-desc";
    txt.textContent = `${_fmtDMY(e.fecha)} · ${e.cuenta} · ${(e.descripcion || "").slice(0, 34)}${e.categoria ? " · hoy: " + e.categoria : ""}`;
    const mon = document.createElement("span"); mon.className = "tw-item-amount tw-amt-egreso"; mon.textContent = "−" + _fmtMoney(Math.abs(parseFloat(e.monto)), e.moneda);
    const dst = document.createElement("span"); dst.className = "tw-pair-arrow"; dst.textContent = `→ ${e.destino_nombre}`;
    row.append(chk, txt, mon, dst);
    return row;
  }));
}
async function twConvertirExtracciones() {
  const ids = [...document.querySelectorAll("#tw-ext-list input:checked")].map(c => parseInt(c.dataset.id));
  if (!ids.length) { showToast("Elegí al menos una extracción.", "warn", 2500); return; }
  const r = await api(`/api/gastos/extracciones/convertir`, { method: "POST", json: { ids } });
  if (!r.ok) { showToast("No se pudo convertir.", "err"); return; }
  const d = await r.json();
  showToast(`✓ ${d.convertidas} extracción(es) pasaron a efectivo`, "ok", 3000);
  await loadSaldos(); await loadTransferWorkspace(); loadGastos(); refreshAfterDataChange();
}
document.getElementById("btn-tw-ext-conv")?.addEventListener("click", twConvertirExtracciones);
document.getElementById("btn-tw-ext-todas")?.addEventListener("click", () => {
  const cs = [...document.querySelectorAll("#tw-ext-list input")];
  const todas = cs.every(c => c.checked);
  cs.forEach(c => { c.checked = !todas; });
});
document.getElementById("btn-tw-ext-ign")?.addEventListener("click", async () => {
  const ids = [...document.querySelectorAll("#tw-ext-list input:checked")].map(c => parseInt(c.dataset.id));
  if (!ids.length) { showToast("Elegí al menos una extracción.", "warn", 2500); return; }
  const r = await api(`/api/gastos/extracciones/ignorar`, { method: "POST", json: { ids } });
  if (!r.ok) { showToast("No se pudo ignorar.", "err"); return; }
  showToast(`${ids.length} extracción(es) ignoradas: siguen siendo gastos`, "ok", 3000);
  loadTwExtracciones();
});

// Transferencias con cuentas que no traen depósitos/retiros (IOL): se crea la otra punta.
async function loadTwPuntas() {
  const sec = document.getElementById("tw-pun-section");
  if (!sec) return;
  const r = await api(`/api/gastos/puntas`);
  const lista = r.ok ? await r.json() : [];
  document.getElementById("tw-pun-count").textContent = lista.length ? `(${lista.length})` : "";
  sec.style.display = lista.length ? "" : "none";
  document.getElementById("tw-pun-list").replaceChildren(...lista.map(e => {
    const row = document.createElement("label");
    row.className = "tw-pair-row tw-sug-row";
    const chk = document.createElement("input"); chk.type = "checkbox"; chk.dataset.id = e.id;
    const txt = document.createElement("span"); txt.className = "tw-item-desc";
    txt.textContent = `${_fmtDMY(e.fecha)} · ${e.cuenta} · ${(e.descripcion || "").slice(0, 34)}`;
    const egreso = parseFloat(e.monto) > 0;
    const mon = document.createElement("span"); mon.className = "tw-item-amount " + (egreso ? "tw-amt-egreso" : "tw-amt-ingreso");
    mon.textContent = (egreso ? "−" : "+") + _fmtMoney(Math.abs(parseFloat(e.monto)), e.moneda);
    const dst = document.createElement("span"); dst.className = "tw-pair-arrow";
    dst.textContent = egreso ? `→ ${e.destino_nombre}` : `← ${e.destino_nombre}`;
    row.append(chk, txt, mon, dst);
    return row;
  }));
}
function twToggleHechas() {
  const body = document.getElementById("tw-hechas-body"), arrow = document.getElementById("tw-hechas-arrow");
  const open = body.style.display === "none";
  body.style.display = open ? "" : "none";
  arrow.textContent = open ? "▾" : "▸";
}
// Historial: transferencias cuyo par creó la app (para revisarlas o deshacerlas).
async function loadTwHechas() {
  const sec = document.getElementById("tw-hechas-section");
  if (!sec) return;
  const r = await api(`/api/gastos/puntas-creadas`);
  const lista = r.ok ? await r.json() : [];
  document.getElementById("tw-hechas-count").textContent = lista.length ? `(${lista.length})` : "";
  sec.style.display = lista.length ? "" : "none";
  document.getElementById("tw-hechas-list").replaceChildren(...lista.map(e => {
    const row = document.createElement("div");
    row.className = "tw-pair-row";
    const txt = document.createElement("span"); txt.className = "tw-item-desc";
    txt.textContent = `${_fmtDMY(e.fecha)} · ${e.origen} → ${e.destino} · ${e.descripcion || ""}`;
    txt.title = txt.textContent;
    const mon = document.createElement("span"); mon.className = "tw-item-amount"; mon.textContent = _fmtMoney(e.monto, e.moneda);
    const und = document.createElement("button"); und.type = "button"; und.className = "btn btn-sm"; und.textContent = "Deshacer";
    und.onclick = async () => {
      const x = await api(`/api/gastos/puntas-creadas/deshacer`, { method: "POST", json: { id: e.id } });
      if (!x.ok) { showToast("No se pudo deshacer.", "err"); return; }
      showToast("Par borrado: la transferencia quedó sin emparejar", "ok", 3000);
      await loadSaldos(); await loadTransferWorkspace(); loadGastos(); refreshAfterDataChange();
    };
    row.append(txt, mon, und);
    return row;
  }));
}
document.getElementById("btn-tw-pun-conv")?.addEventListener("click", async () => {
  const ids = [...document.querySelectorAll("#tw-pun-list input:checked")].map(c => parseInt(c.dataset.id));
  if (!ids.length) { showToast("Elegí al menos una transferencia.", "warn", 2500); return; }
  const r = await api(`/api/gastos/puntas/convertir`, { method: "POST", json: { ids } });
  if (!r.ok) { showToast("No se pudo crear.", "err"); return; }
  showToast(`✓ ${(await r.json()).creadas} transferencia(s) vinculadas`, "ok", 3000);
  await loadSaldos(); await loadTransferWorkspace(); loadGastos(); refreshAfterDataChange();
});

// ── Ícono de la cuenta en "Para pagar" ───────────────────────────────────────
// El de la cuenta (imagen o emoji, de su detalle en Config → Cuentas); sin ícono, el
// cuadrito de siempre con la inicial.
function _cuentaTile(fuente, nombre) {
  const ico = _cuentaIcono(_cuentaData(fuente), "grande");
  return ico || _catTile(nombre);
}

function renderUiSettings() {
  // Colors
  const storedC = JSON.parse(localStorage.getItem("ui_colors") || "{}");
  const c = { ...UI_COLOR_DEFAULTS, ...storedC };
  ["ars","usd","rg","accent","cat_parent","cat_child",
   "monto_egreso","egreso","ingreso","presup_txt","real","venc_urg","venc_pronto"].forEach(k => {
    const picker = document.getElementById(`ui-col-${k}`);
    const hex    = document.getElementById(`ui-hex-${k}`);
    if (picker) picker.value = c[k];
    if (hex)    hex.value   = c[k];
  });
  // Prefs
  const storedP = JSON.parse(localStorage.getItem("ui_prefs") || "{}");
  const p = { ...UI_PREF_DEFAULTS, ...storedP };
  const setVal = (id, v) => { const el = document.getElementById(id); if (el) el.value = v; };
  const setChk = (id, v) => { const el = document.getElementById(id); if (el) el.checked = !!v; };
  const fsEl = document.getElementById("ui-font-size");
  const fsVal = document.getElementById("ui-font-size-val");
  if (fsEl)  fsEl.value = p.font_size;
  if (fsVal) fsVal.textContent = p.font_size + "px";
  const fsSis = document.getElementById("ui-font-sistema");
  if (fsSis) { fsSis.checked = p.font_sistema !== false; fsSis.closest(".cfg-fila").hidden = !_hayLetraSistema(); }
  setVal("ui-theme", p.theme);
  setVal("ui-dias-urgente",  p.dias_urgente);
  setVal("ui-dias-pronto",   p.dias_pronto);
  setVal("ui-hoy-margen-ritmo", p.hoy_margen_ritmo);
  setVal("ui-venc-proximos-dias", p.venc_proximos_dias);
  setChk("ui-chart-anim", p.chart_anim);
  setChk("ui-venc-show-proximos", p.venc_show_proximos);
  setChk("ui-venc-show-rg5617",   p.venc_show_rg5617);
  setChk("ui-venc-show-pdf-ref",  p.venc_show_pdf_ref);
  setVal("ui-tab-icon-mode",      p.tab_icon_mode);
  setVal("ui-decimals",           String(p.decimals));
  _updateUiPreview();
}

function syncColorHex() {
  _updateUiPreview();
}

// Todo selector de color es el par <input type="color"> + <input class="hex-input">
// (en ese orden). Un solo comportamiento para todos: DESIGN.md → Selector de color.
function _normHex(v) {
  let h = String(v || "").trim().replace(/^#/, "");
  if (/^[0-9a-fA-F]{3}$/.test(h)) h = h.replace(/./g, "$&$&");
  return /^[0-9a-fA-F]{6}$/.test(h) ? "#" + h.toLowerCase() : null;
}
// Al entrar se selecciona todo. El mouseup posterior al foco desarma la selección
// (lo escrito se sumaba al valor viejo), así que ahí se vuelve a seleccionar.
let _hexRecienEnfocado = null;
document.addEventListener("focusin", e => {
  if (!e.target.matches(".hex-input")) return;
  _hexRecienEnfocado = e.target;
  e.target.select();
});
document.addEventListener("mouseup", e => {
  if (e.target === _hexRecienEnfocado) { e.preventDefault(); e.target.select(); }
  _hexRecienEnfocado = null;
});
// Pegar un color reemplaza todo el campo, haya o no selección
document.addEventListener("paste", e => {
  if (!e.target.matches?.(".hex-input")) return;
  const h = _normHex(e.clipboardData?.getData("text"));
  if (!h) return;
  e.preventDefault();
  e.target.value = h;
  e.target.dispatchEvent(new Event("input", { bubbles: true }));
});
// El <input type="color"> es el valor que se guarda; el texto lo refleja. Los
// eventos disparados desde el texto (isTrusted=false) no le pisan lo escrito.
function _onColorPicked(e) {
  const el = e.target;
  if (e.isTrusted && el.matches('input[type="color"]') && el.nextElementSibling?.matches(".hex-input")) {
    el.nextElementSibling.value = el.value;
  }
}
document.addEventListener("change", _onColorPicked);
document.addEventListener("input", e => {
  _onColorPicked(e);
  const el = e.target;
  if (el.matches(".hex-input") && /^#?[0-9a-fA-F]{6}$/.test(el.value.trim())) {
    el.previousElementSibling.value = _normHex(el.value);
    el.previousElementSibling.dispatchEvent(new Event("input", { bubbles: true }));
  }
});
// Al salir del campo: completa "#", expande #abc y avisa si no es un color
document.addEventListener("focusout", e => {
  const el = e.target;
  if (!el.matches(".hex-input") || !el.value.trim()) return;
  const h = _normHex(el.value);
  if (!h) showToast(`"${el.value}" no es un color hex; queda ${el.previousElementSibling.value}`, "err");
  el.value = h || el.previousElementSibling.value;
  if (h && el.previousElementSibling.value !== h) {
    el.previousElementSibling.value = h;
    el.previousElementSibling.dispatchEvent(new Event("input", { bubbles: true }));
  }
});

function syncFontSize() {
  const el  = document.getElementById("ui-font-size");
  const lbl = document.getElementById("ui-font-size-val");
  if (!el) return;
  const px = parseInt(el.value, 10);
  if (lbl) lbl.textContent = px + "px";
  // Mientras se arrastra solo cambia el número: el tamaño real se aplica al soltar
  // (saveUiSettings → applyUiPrefs). Aplicarlo en vivo cambiaba el tamaño de la propia
  // fila bajo el mouse y el control saltaba (parpadeo).
}

// ── Tamaño de letra del sistema (iPhone/iPad) ────────────────────────────────
// Safari expone el tamaño elegido en Ajustes → Pantalla → Tamaño del texto con la
// letra -apple-system-body (17px en el tamaño estándar). Si está activo, el tamaño de
// Config → Apariencia se multiplica por esa proporción (tope 1,6× para que las
// pantallas no se desarmen con los tamaños de Accesibilidad).
// Solo iPhone/iPad. Safari de Mac también conoce -apple-system-body pero devuelve 13px
// (no 17), y al dividir por 17 achicaba todo el texto en la Mac. El iPad moderno se
// presenta como "MacIntel" con pantalla táctil.
function _esIOS() {
  return /iPhone|iPad|iPod/.test(navigator.userAgent) ||
         (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
}
function _hayLetraSistema() { return _esIOS() && (window.CSS?.supports?.("font", "-apple-system-body") || false); }
function _factorLetraSistema() {
  if (!_hayLetraSistema()) return 1;
  const m = document.createElement("span");
  m.style.cssText = "font:-apple-system-body;position:absolute;visibility:hidden";
  document.body.appendChild(m);
  const px = parseFloat(getComputedStyle(m).fontSize) || 17;
  m.remove();
  return Math.min(1.6, Math.max(.8, px / 17));
}
function _letraBase(px, sistema = getUiPref("font_sistema")) {
  return Math.round(px * (sistema ? _factorLetraSistema() : 1) * 10) / 10;
}
// Si se cambió el tamaño en Ajustes con la app en segundo plano, al volver se aplica.
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState === "visible" && _hayLetraSistema()) applyUiPrefs();
});

function _getUiColorInputs() {
  const get = k => {
    const h = document.getElementById(`ui-hex-${k}`);
    return (h && _normHex(h.value)) || UI_COLOR_DEFAULTS[k];
  };
  return { ars: get("ars"), usd: get("usd"), rg: get("rg"), accent: get("accent"),
           cat_parent: get("cat_parent"), cat_child: get("cat_child"),
           monto_egreso: get("monto_egreso"), egreso: get("egreso"), ingreso: get("ingreso"), presup_txt: get("presup_txt"), real: get("real"),
           venc_urg: get("venc_urg"), venc_pronto: get("venc_pronto") };
}

function _getUiPrefInputs() {
  const num  = (id, def) => { const el = document.getElementById(id); return el ? parseInt(el.value,10)||def : def; };
  const sel  = (id, def) => { const el = document.getElementById(id); return el ? el.value : def; };
  const chk  = (id, def) => { const el = document.getElementById(id); return el ? el.checked : def; };
  return {
    dias_urgente:       num("ui-dias-urgente",  UI_PREF_DEFAULTS.dias_urgente),
    dias_pronto:        num("ui-dias-pronto",   UI_PREF_DEFAULTS.dias_pronto),
    hoy_margen_ritmo:   (() => { const el = document.getElementById("ui-hoy-margen-ritmo"); const n = el ? parseInt(el.value, 10) : NaN; return Number.isNaN(n) ? UI_PREF_DEFAULTS.hoy_margen_ritmo : Math.max(0, n); })(),
    venc_proximos_dias: (() => { const el = document.getElementById("ui-venc-proximos-dias"); const n = el ? parseInt(el.value, 10) : NaN; return Number.isNaN(n) ? UI_PREF_DEFAULTS.venc_proximos_dias : n; })(),
    font_size:          num("ui-font-size",     UI_PREF_DEFAULTS.font_size),
    font_sistema:       chk("ui-font-sistema",  UI_PREF_DEFAULTS.font_sistema),
    chart_anim:         chk("ui-chart-anim", false),
    venc_show_proximos: chk("ui-venc-show-proximos", true),
    venc_show_rg5617:   chk("ui-venc-show-rg5617",   true),
    venc_show_pdf_ref:  chk("ui-venc-show-pdf-ref",  true),
    tab_icon_mode:         sel("ui-tab-icon-mode",      UI_PREF_DEFAULTS.tab_icon_mode),
    decimals:              num("ui-decimals",            UI_PREF_DEFAULTS.decimals),
    theme:                 sel("ui-theme",               UI_PREF_DEFAULTS.theme),
  };
}

function _updateUiPreview() {
  const c = _getUiColorInputs();
  const set = (cls, color) => document.querySelectorAll(cls).forEach(el => el.style.color = color);
  set(".ui-prev-ars", c.ars);
  set(".ui-prev-usd", c.usd);
  set(".ui-prev-rg",  c.rg);
  document.querySelectorAll(".ui-prev-accent").forEach(el => el.style.background = c.accent);
}

function saveUiSettings(silencioso) {
  const c = _getUiColorInputs();
  const p = _getUiPrefInputs();
  localStorage.setItem("ui_colors", JSON.stringify(c));
  // Se mezcla con lo guardado: hay preferencias que guarda su propio control
  // (tamaño de los gráficos, período y moneda de Gráficos) y no están en este formulario.
  const prev = JSON.parse(localStorage.getItem("ui_prefs") || "{}");
  localStorage.setItem("ui_prefs",  JSON.stringify({ ...prev, ...p }));
  applyUiColors();
  applyUiPrefs();
  loadVencimientos();   // refresh widget with new thresholds & visibility prefs
  loadHoy();            // margen de "Vas rápido"
  loadMonthlyChart();   // re-render con los colores nuevos (egreso/ingreso)
  loadBudgetChart();    // ídem (presupuesto/real)
  // Re-render de vistas con datos cacheados para que los decimales se apliquen al instante
  try { _renderGastos(); } catch (_) {}
  try { renderPresupuesto(); renderPresupuestoUsuario(); } catch (_) {}
  try { loadSaldos(); } catch (_) {}
  if (!silencioso) showToast("Configuración guardada.", "ok", 2500);
}

function resetUiSettings() {
  localStorage.removeItem("ui_colors");
  localStorage.removeItem("ui_prefs");
  applyUiColors();
  applyUiPrefs();
  renderUiSettings();
  loadVencimientos();
  showToast("Configuración restablecida.", "ok", 2500);
}

// ── Volver arriba ─────────────────────────────────────────────────────────────
// Como en iOS: tocar la barra de arriba (fuera de sus enlaces) o volver a tocar la
// solapa activa sube hasta el principio. El botón ↑ sigue para mouse/teclado.
function _subirArriba() {
  window.scrollTo({ top: 0, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" });
}
document.querySelector(".navbar")?.addEventListener("click", e => {
  if (e.target.closest("a, button, input, select")) return;
  if (window.scrollY > 0) _subirArriba();
});
// ── Scroll-to-top button ──────────────────────────────────────────────────────
window.addEventListener("scroll", () => {
  const btn = document.getElementById("btn-scroll-top");
  if (btn) btn.classList.toggle("visible", window.scrollY > 200);
});

// ── PWA service worker ────────────────────────────────────────────────────────
if (!window.INGRESS_PREFIX && "serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js")
      .catch(err => console.warn("SW registration failed:", err));
  });
}

// ── Web Push (notificaciones) ────────────────────────────────────────────────
// Función (no const): switchCfgTab la usa al restaurar la sección Avisos, antes de llegar acá.
function _pushSupported() {
  return "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
}

function _urlB64ToUint8Array(base64) {
  const padding = "=".repeat((4 - (base64.length % 4)) % 4);
  const b64 = (base64 + padding).replace(/-/g, "+").replace(/_/g, "/");
  const raw = atob(b64);
  return Uint8Array.from([...raw].map(c => c.charCodeAt(0)));
}

// Número en el ícono de la app instalada: pagos pendientes (lo cuenta el servidor,
// Config → Avisos). En iPhone hace falta el permiso de notificaciones.
function _ponerBadge(n) {
  if (!navigator.setAppBadge || !Number.isInteger(n)) return;
  (n > 0 ? navigator.setAppBadge(n) : navigator.clearAppBadge()).catch(() => { /* sin permiso o sin instalar */ });
}

async function refreshPushState() {
  const val = document.getElementById("push-status-val");
  if (!val) return;
  if (!_pushSupported()) { val.textContent = "no soportado en este navegador"; return; }
  if (Notification.permission === "denied") { val.textContent = "permiso bloqueado por el navegador"; return; }
  try {
    const reg = await navigator.serviceWorker.ready;
    const sub = await reg.pushManager.getSubscription();
    val.textContent = sub ? "activadas en este dispositivo ✓" : "desactivadas";
  } catch (_) { val.textContent = "desactivadas"; }
}

async function enablePush() {
  if (!_pushSupported()) return showToast("Este navegador no soporta notificaciones", "err");
  try {
    const perm = await Notification.requestPermission();
    if (perm !== "granted") return showToast("Permiso de notificaciones denegado", "err");
    const reg = await navigator.serviceWorker.ready;
    const { public_key } = await (await api(`/api/push/public-key`)).json();
    const sub = await reg.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: _urlB64ToUint8Array(public_key),
    });
    const r = await api(`/api/push/subscribe`, {
      method: "POST",
      json: sub,
    });
    if (!r.ok) throw new Error("subscribe falló");
    showToast("Notificaciones activadas");
    loadVencProximos();   // con el permiso dado ya se puede poner el número del ícono
  } catch (e) {
    console.warn("enablePush:", e);
    const detail = e && (e.message || e.name) ? `${e.name || ""}: ${e.message || e}` : String(e);
    showToast("No se pudieron activar: " + detail, "err", 7000);
  }
  refreshPushState();
}

async function disablePush() {
  try {
    const reg = await navigator.serviceWorker.ready;
    const sub = await reg.pushManager.getSubscription();
    if (sub) {
      await api(`/api/push/unsubscribe`, {
        method: "POST",
        json: { endpoint: sub.endpoint },
      });
      await sub.unsubscribe();
    }
    showToast("Notificaciones desactivadas");
  } catch (e) { console.warn("disablePush:", e); }
  refreshPushState();
}

async function testPush() {
  try {
    const r = await api(`/api/push/test`, { method: "POST" });
    showToast(r.ok ? "Push de prueba enviado" : "No hay suscripción activa en este dispositivo",
              r.ok ? "ok" : "err");
  } catch (_) { showToast("No se pudo enviar el push de prueba", "err"); }
}

async function resetPush() {
  if (!(await askConfirm("Borra TODAS tus suscripciones (todos los dispositivos) y reactiva ESTE. En los demás vas a tener que tocar Activar de nuevo.",
      { title: "¿Reiniciar las notificaciones?", confirmLabel: "🔄 Reiniciar" })))
    return;
  try {
    // Sacar la suscripción local del navegador antes de limpiar el server.
    const reg = await navigator.serviceWorker.getRegistration();
    const sub = reg && await reg.pushManager.getSubscription();
    if (sub) await sub.unsubscribe();
    await api(`/api/push/clear`, { method: "POST" });
    showToast("Suscripciones reseteadas, reactivando este dispositivo…");
    await enablePush();   // crea UNA limpia para este device
  } catch (e) {
    console.warn("resetPush:", e);
    showToast("No se pudo resetear", "err");
  }
  refreshPushState();
}

document.getElementById("btn-push-enable")?.addEventListener("click", enablePush);
document.getElementById("btn-push-disable")?.addEventListener("click", disablePush);
document.getElementById("btn-push-test")?.addEventListener("click", testPush);
document.getElementById("btn-push-reset")?.addEventListener("click", resetPush);

// ── Config: aviso de vencimientos de tarjeta ─────────────────────────────────
async function loadVencNotifConfig() {
  try {
    const r = await api(`/api/config/venc-notif`);
    if (!r.ok) return;
    const c = await r.json();
    const a = document.getElementById("venc-notif-activo");
    const d = document.getElementById("venc-notif-dias");
    const h = document.getElementById("venc-notif-hora");
    if (a) a.checked = !!c.venc_notif_activo;
    if (d) d.value = (c.venc_notif_dias_antes || []).join(",");
    if (h) h.value = (c.venc_notif_hora ?? 9);
    const b = document.getElementById("badge-dias");
    if (b) b.value = (c.badge_dias ?? 30);
  } catch (_) {}
}

async function saveVencNotifConfig(silencioso) {
  const dias = (document.getElementById("venc-notif-dias")?.value || "")
    .split(/[^\d]+/).map(s => parseInt(s, 10)).filter(n => !isNaN(n));   // "3,1", "3.1" o "3 1"
  const body = {
    venc_notif_activo:     document.getElementById("venc-notif-activo")?.checked || false,
    venc_notif_dias_antes: dias,
    venc_notif_hora:       parseInt(document.getElementById("venc-notif-hora")?.value, 10),
  };
  const badge = parseInt(document.getElementById("badge-dias")?.value, 10);
  if (!Number.isNaN(badge)) body.badge_dias = badge;   // vacío: queda el que estaba
  try {
    const r = await api(`/api/config/venc-notif`, {
      method: "PUT",
      json: body,
    });
    if (!silencioso || !r.ok) showToast(r.ok ? "Aviso de vencimientos guardado" : "Error al guardar", r.ok ? "ok" : "err");
    if (!r.ok) throw new Error("venc-notif");
    loadVencProximos();   // actualiza el número del ícono
  } catch (_) { showToast("Error al guardar", "err"); }
}

async function testVencNotif() {
  try {
    const r = await api(`/api/config/venc-notif/test`, { method: "POST" });
    if (!r.ok) return showToast("No se pudo probar", "err");
    const { sent } = await r.json();
    showToast(sent > 0
      ? `Enviados ${sent} aviso(s) de prueba`
      : "No hay tarjetas impagas ni pagos pendientes próximos (o no hay suscripción activa)",
      sent > 0 ? "ok" : "err", 6000);
  } catch (_) { showToast("No se pudo probar", "err"); }
}

document.getElementById("btn-test-venc-notif")?.addEventListener("click", testVencNotif);

// ── Pagos / vencimientos manuales (b2) ───────────────────────────────────────
let _editingPagoId = null;

let _pagosShowPaid = false;

// El formulario de pagos vive cerrado detrás de "+ Pago"; se abre para cargar o editar.
function _focusPagoForm() {
  document.getElementById("pago-form").hidden = false;
  const el = document.getElementById("pago-desc");
  el.scrollIntoView({ block: "center" }); el.focus();
}

function _pagoForm() {
  return {
    desc:   document.getElementById("pago-desc"),
    monto:  document.getElementById("pago-monto"),
    moneda: document.getElementById("pago-moneda"),
    fecha:  document.getElementById("pago-fecha"),
    recur:  document.getElementById("pago-recur"),
    fin:    document.getElementById("pago-fin"),
    cat:    document.getElementById("pago-cat"),
    auto:   document.getElementById("pago-auto"),
  };
}

function resetPagoForm() {
  _editingPagoId = null;
  const f = _pagoForm();
  f.desc.value = ""; f.monto.value = ""; f.fecha.value = ""; f.fin.value = "";
  f.recur.value = "unico"; f.moneda.value = "ARS"; f.cat.value = ""; f.auto.checked = false;
  document.getElementById("btn-add-pago").textContent = "➕ Agregar";
  document.getElementById("pago-form").hidden = true;
  _syncPagoFin();
}
function _syncPagoFin() {
  const f = _pagoForm();
  const unico = f.recur.value === "unico";
  document.getElementById("pago-fin-field").hidden = unico;
  if (unico) f.fin.value = "";
}
document.getElementById("pago-recur")?.addEventListener("change", _syncPagoFin);

function editPago(p) {
  _editingPagoId = p.id;
  const f = _pagoForm();
  f.desc.value   = p.descripcion || "";
  f.monto.value  = p.monto != null ? p.monto : "";
  f.moneda.value = p.moneda || "ARS";
  f.fecha.value  = String(p.fecha_vencimiento || "").slice(0, 10);
  f.recur.value  = ["mensual", "bimestral", "trimestral"].includes(p.recurrencia) ? p.recurrencia : "unico";
  f.fin.value    = String(p.fecha_fin || "").slice(0, 10);
  f.cat.value    = p.categoria || "";
  f.auto.checked = !!p.auto_monto;
  _syncPagoFin();
  document.getElementById("btn-add-pago").textContent = "💾 Guardar";
  _focusPagoForm();
}

async function toggleAutoMonto(p) {
  try {
    const r = await api(`/api/pagos/${p.id}`, {
      method: "PUT",
      json: { auto_monto: !p.auto_monto },
    });
    if (!r.ok) throw new Error();
    loadPagos(); loadVencProximos();
  } catch (_) { showToast("No se pudo guardar", "err"); }
}

async function loadPagos() {
  const tb = document.getElementById("pagos-tbody");
  if (!tb) return;
  let pagos = [];
  if (!tb.children.length) _setEsqueletoRow(tb, 7);
  try { pagos = (await (await api(`/api/pagos`)).json()).pagos || []; }
  catch (_) {}
  tb.replaceChildren();
  if (!pagos.length) {
    _setEmptyRow(tb, 7, { titulo: "Sin pagos manuales", texto: "Alquiler, expensas, servicios: cargalos acá para seguir sus vencimientos." }, { label: "Cargar el primero", onClick: _focusPagoForm });
    return;
  }
  const mkAction = (icon, label, cls, fn, title) => {
    const b = document.createElement("button");
    b.className = "btn pago-action" + (cls ? " " + cls : "");
    b.title = title || label; b.onclick = fn;
    const si = document.createElement("span"); si.className = "pa-icon"; si.textContent = icon;
    const st = document.createElement("span"); st.className = "pa-text"; st.textContent = " " + label;
    b.appendChild(si); b.appendChild(st);
    return b;
  };
  const hoy = _todayISO();
  const pend = pagos.filter(p => p.estado !== "pagado")
    .sort((x, y) => String(x.fecha_vencimiento).localeCompare(String(y.fecha_vencimiento)));
  const paid = pagos.filter(p => p.estado === "pagado")
    .sort((x, y) => String(y.fecha_vencimiento).localeCompare(String(x.fecha_vencimiento)));

  const chip = (cls, txt, title) => {
    const c = document.createElement("span");
    c.className = "estado-chip " + cls; c.textContent = txt;
    if (title) c.title = title;
    return c;
  };
  const closeMenus = () => document.querySelectorAll(".pago-menu.open").forEach(m => m.classList.remove("open"));
  if (!window._pagoMenuBound) {
    window._pagoMenuBound = true;
    document.addEventListener("click", e => { if (!e.target.closest(".pago-menu")) closeMenus(); });
    document.addEventListener("keydown", e => { if (e.key === "Escape") closeMenus(); });
    // El menú flota fijo sobre la página: si algo se desplaza, se cierra.
    window.addEventListener("scroll", closeMenus, { capture: true, passive: true });
    window.addEventListener("resize", closeMenus);
  }
  // Fijo y no dentro de la tabla: .table-wrap tiene scroll y lo recortaba. Se
  // abre hacia abajo y, si no entra (o tapa la barra de abajo), hacia arriba.
  const ubicarMenu = (list, btn) => {
    const r = btn.getBoundingClientRect();
    const barra = document.querySelector(".tabs")?.getBoundingClientRect();
    const piso = barra && barra.width >= innerWidth * .9 && barra.top > innerHeight / 2 ? barra.top : innerHeight;
    const alto = list.offsetHeight, ancho = list.offsetWidth;
    const top  = r.bottom + 4 + alto <= piso - 8 ? r.bottom + 4 : Math.max(8, r.top - 4 - alto);
    const left = Math.max(8, r.right - ancho);
    list.style.top = `${top}px`;
    list.style.left = `${left}px`;
    // Un ancestro con transform cambia el origen de "fixed": se compensa.
    const real = list.getBoundingClientRect();
    list.style.top = `${top - (real.top - top)}px`;
    list.style.left = `${left - (real.left - left)}px`;
  };

  const buildRow = (p, isPaid) => {
    const rows = [];
    const matches   = p.matches || [];
    const detectado = p.estado === "pendiente" && matches.length > 0;
    const vencido   = !isPaid && String(p.fecha_vencimiento).slice(0, 10) < hoy;

    const tr = document.createElement("tr");
    const informado = !isPaid && !!p.pagado_informado;   // "pagado, a confirmar"
    if (isPaid) tr.className = "pago-row-paid";
    else if (informado) tr.className = "pago-row-informado";
    else if (vencido) tr.className = "pago-row-vencido";

    // Vence
    const tdF = document.createElement("td");
    tdF.className = "pago-col-fecha"; tdF.textContent = _fmtDMY(p.fecha_vencimiento);
    tr.appendChild(tdF);
    // Descripción
    const tdD = document.createElement("td");
    tdD.className = "col-title"; tdD.textContent = p.descripcion; tr.appendChild(tdD);
    // Tipo
    const tdT = document.createElement("td");
    const _TIPO_LABEL = { mensual: "Mensual", bimestral: "Bimestral", trimestral: "Trimestral" };
    if (_TIPO_LABEL[p.recurrencia]) {
      let t = _TIPO_LABEL[p.recurrencia];
      if (p.fecha_fin) t += ` · hasta ${_fmtDMY(p.fecha_fin, true)}`;
      tdT.appendChild(chip("estado-tipo", t, p.fecha_fin ? `Hasta ${_fmtDMY(p.fecha_fin)}` : "Recurrente sin fecha de fin"));
    } else {
      tdT.appendChild(chip("estado-tipo", "Único"));
    }
    // 🔄 = el monto sigue al último pagado (se activa desde el menú ⋯). Va junto al
    // tipo y no en el monto, para que los montos queden alineados fila por fila.
    if (!isPaid && p.auto_monto) {
      const ind = document.createElement("span");
      ind.className = "pago-auto-ind"; ind.textContent = "🔄";
      ind.title = "Monto = último pagado"; ind.setAttribute("role", "img");
      ind.setAttribute("aria-label", "Monto = último pagado");
      // En la lista (celular/iPad) va escrito: el title no se ve con el dedo
      const txt = document.createElement("span");
      txt.className = "pago-auto-txt"; txt.textContent = " · monto = último pagado";
      tdT.append(ind, txt);
    }
    tr.appendChild(tdT);
    // Categoría
    const tdC = document.createElement("td"); tdC.textContent = p.categoria || ""; tr.appendChild(tdC);
    // Monto
    const tdM = document.createElement("td");
    tdM.className = "pago-col-monto col-num col-amount";
    tdM.appendChild(document.createTextNode(_fmtPagoMonto(p)));
    tr.appendChild(tdM);
    // Estado
    const tdE = document.createElement("td");
    tdE.className = "pago-col-estado";
    if (isPaid && p.pagado_con) tdE.appendChild(chip("estado-ok", "✓ Pagado (auto)",
      `Se dio por pagado solo: ${p.pagado_con.descripcion} del ${_fmtDMY(p.pagado_con.fecha)} (${_cuentaNombre(p.pagado_con.fuente)}). Si no era este pago, volvelo a pendiente.`));
    else if (isPaid) tdE.appendChild(chip("estado-ok", "✓ Pagado"));
    else if (informado) tdE.appendChild(chip("estado-informado", `A confirmar · ${String(p.pagado_informado).slice(0, 10).split("-").slice(1).reverse().map(Number).join("/")}`,
      "Lo diste por pagado; pasa solo a Pagados cuando el movimiento aparezca en un import."));
    else if (detectado) tdE.appendChild(chip("estado-detectado", "🔍 Detectado" + (matches.length > 1 ? ` (${matches.length})` : "")));
    else if (vencido) tdE.appendChild(chip("estado-vencido", "Vencido"));
    else tdE.appendChild(chip("estado-pend", "Pendiente"));
    tr.appendChild(tdE);

    // Acciones: primaria + menú ⋯
    const tdA = document.createElement("td");
    tdA.className = "pago-col-acc col-act";
    const wrap = document.createElement("div"); wrap.className = "pago-acc";

    let trDet = null;
    if (detectado) {
      trDet = document.createElement("tr");
      trDet.className = "pago-match-row"; trDet.style.display = "none";
      const tdDet = document.createElement("td"); tdDet.colSpan = 7;
      const panel = document.createElement("div"); panel.className = "pago-match-panel";
      const title = document.createElement("div"); title.className = "pago-match-title";
      title.textContent = matches.length === 1
        ? "Posible pago detectado en tus movimientos:"
        : `${matches.length} posibles pagos detectados:`;
      panel.appendChild(title);
      for (const m of matches) {
        const item = document.createElement("div"); item.className = "pago-match-item";
        const info = document.createElement("span"); info.className = "pago-match-info";
        const cat = m.categoria ? `  ·  ${m.categoria}` : "";
        info.textContent = `${_fmtDMY(m.fecha)}  ·  ${m.descripcion}  ·  ${_fmtMoney(m.monto, m.moneda)}${cat}  [${m.fuente}]`;
        item.appendChild(info);
        const btnConf = document.createElement("button");
        btnConf.className = "btn btn-pagado btn-sm u-nowrap";
        btnConf.textContent = "✓ Confirmar pagado";
        btnConf.onclick = () => markPagoPaid(p.id);
        item.appendChild(btnConf);
        panel.appendChild(item);
      }
      tdDet.appendChild(panel); trDet.appendChild(tdDet);
      // El chip "Detectado" abre/cierra el detalle del movimiento
      const dc = tdE.querySelector(".estado-detectado");
      const tgl = document.createElement("button");
      tgl.type = "button"; tgl.className = dc.className + " estado-btn";
      tgl.textContent = dc.textContent + " ▾"; tgl.setAttribute("aria-expanded", "false");
      tgl.title = "Ver movimiento detectado";
      tgl.onclick = () => {
        const open = trDet.style.display === "none";
        trDet.style.display = open ? "" : "none";
        tgl.setAttribute("aria-expanded", String(open));
      };
      dc.replaceWith(tgl);
    }

    if (isPaid) wrap.appendChild(mkAction("↺", "Reabrir", "", () => reabrirPago(p.id), "Reabrir (volver a pendiente)"));
    else wrap.appendChild(mkAction("✓", "Pagado", "btn-pagado", () => markPagoPaid(p.id), "Marcar pagado"));

    // Menú ⋯
    const menu = document.createElement("div"); menu.className = "pago-menu";
    const mb = document.createElement("button");
    // Mismo botón que "✓ Pagado" (pago-action + pa-icon) para que tengan el mismo alto
    mb.type = "button"; mb.className = "btn pago-action pago-more";
    const mbIco = document.createElement("span"); mbIco.className = "pa-icon"; mbIco.textContent = "⋯";
    mb.appendChild(mbIco);
    mb.setAttribute("aria-haspopup", "menu"); mb.setAttribute("aria-expanded", "false");
    mb.setAttribute("aria-label", "Más acciones: " + p.descripcion);
    const list = document.createElement("div"); list.className = "pago-menu-list"; list.setAttribute("role", "menu");
    const item = (icon, label, fn, danger) => {
      const b = document.createElement("button");
      b.className = "pago-menu-item" + (danger ? " danger" : ""); b.setAttribute("role", "menuitem");
      b.textContent = `${icon} ${label}`;
      b.onclick = () => { closeMenus(); mb.setAttribute("aria-expanded", "false"); fn(); };
      list.appendChild(b);
    };
    if (!isPaid) {
      if (informado) item("↺", "Volver a pendiente", () => reabrirPago(p.id));
      else item("⏳", "Pagado, a confirmar", () => informarPago(p.id));
      item("✎", "Editar", () => editPago(p));
      item("🔄", p.auto_monto ? "Dejar monto fijo" : "Monto = último pagado", () => toggleAutoMonto(p));
      if (p.recurrencia !== "unico") item("■", "Finalizar serie", () => finalizarPago(p.id, p.descripcion));
    }
    item("🗑︎", "Borrar", () => deletePago(p.id, p.descripcion), true);
    mb.onclick = e => {
      e.stopPropagation();
      const open = !menu.classList.contains("open");
      closeMenus();
      menu.classList.toggle("open", open);
      mb.setAttribute("aria-expanded", String(open));
      if (open) ubicarMenu(list, mb);
    };
    menu.append(mb, list); wrap.appendChild(menu);
    tdA.appendChild(wrap); tr.appendChild(tdA);
    rows.push(tr); if (trDet) rows.push(trDet);
    return rows;
  };

  for (const p of pend) for (const r of buildRow(p, false)) tb.appendChild(r);
  if (!pend.length) {
    const tr = document.createElement("tr"); const td = document.createElement("td");
    td.colSpan = 7; td.className = "empty"; td.textContent = "No hay pagos pendientes.";
    tr.appendChild(td); tb.appendChild(tr);
  }
  if (paid.length) {
    const trH = document.createElement("tr"); trH.className = "pago-paid-head";
    const tdH = document.createElement("td"); tdH.colSpan = 7;
    const tg = document.createElement("button");
    tg.className = "btn btn-sm pago-paid-toggle";
    const paidRows = [];
    for (const p of paid) for (const r of buildRow(p, true)) paidRows.push(r);
    const apply = () => {
      tg.textContent = `${_pagosShowPaid ? "▾" : "▸"} Pagados (${paid.length})`;
      tg.setAttribute("aria-expanded", String(_pagosShowPaid));
      for (const r of paidRows) r.style.display = _pagosShowPaid ? "" : "none";
    };
    tg.onclick = () => { _pagosShowPaid = !_pagosShowPaid; apply(); };
    tdH.appendChild(tg); trH.appendChild(tdH); tb.appendChild(trH);
    for (const r of paidRows) tb.appendChild(r);
    apply();
  }
}

async function savePago() {
  const f = _pagoForm();
  const desc  = f.desc.value.trim();
  const fecha = f.fecha.value;
  if (!desc) return errorCampo(document.getElementById("pago-desc"), "Escribí una descripción.");
  if (!fecha) return errorCampo(document.getElementById("pago-fecha"), "Elegí la fecha.");
  const body = {
    descripcion:       desc,
    monto:             f.monto.value.trim() ? _parseMonto(f.monto.value) : null,
    moneda:            f.moneda.value,
    fecha_vencimiento: fecha,
    recurrencia:       f.recur.value,
    fecha_fin:         (f.recur.value !== "unico" ? f.fin.value : "") || "",
    categoria:         f.cat.value.trim() || "",
    auto_monto:        f.auto.checked,
  };
  const editing = _editingPagoId != null;
  try {
    const r = await api(`/api/pagos${editing ? "/" + _editingPagoId : ""}`, {
      method: editing ? "PUT" : "POST",
      json: body,
    });
    if (!r.ok) throw new Error();
    showToast(editing ? "Pago actualizado" : "Pago agregado");
    resetPagoForm();
    loadPagos(); loadVencProximos();
  } catch (_) { showToast("Error al guardar el pago", "err"); }
}

async function markPagoPaid(id) {
  try {
    const r = await api(`/api/pagos/${id}/pagar`, { method: "POST" });
    if (!r.ok) throw new Error();
    const { siguiente } = await r.json();
    showToast(siguiente
      ? `Pagado — próximo: ${_fmtDMY(siguiente.fecha_vencimiento)}`
      : "Marcado como pagado");
    loadPagos(); loadVencProximos();
  } catch (_) { showToast("Error", "err"); }
}

// "Pagado, a confirmar": queda pendiente hasta que la conciliación encuentre el
// movimiento en un import (ver conciliar_pagos_exactos).
async function informarPago(id) {
  try {
    const r = await api(`/api/pagos/${id}`, { method: "PUT", json: { pagado_informado: _hoyLocal() } });
    if (!r.ok) throw new Error();
    showToast("Pagado, a confirmar: pasa a Pagados cuando aparezca en un import");
    loadPagos(); loadVencProximos();
  } catch (_) { showToast("Error", "err"); }
}

async function reabrirPago(id) {
  try {
    const r = await api(`/api/pagos/${id}`, {
      method: "PUT",
      json: { estado: "pendiente" },
    });
    if (!r.ok) throw new Error();
    showToast("Reabierto como pendiente"); loadPagos(); loadVencProximos();
  } catch (_) { showToast("No se pudo reabrir", "err"); }
}

async function finalizarPago(id, desc) {
  if (!(await askConfirm("No se vuelve a generar.", { title: `¿Finalizar la serie de "${desc}"?`, confirmLabel: "■ Finalizar" }))) return;
  try {
    const r = await api(`/api/pagos/${id}/finalizar`, { method: "POST" });
    if (!r.ok) throw new Error();
    showToast("Serie finalizada"); loadPagos(); loadVencProximos();
  } catch (_) { showToast("Error", "err"); }
}

async function deletePago(id, desc) {
  if (!(await askConfirm("", { title: `¿Eliminar "${desc}"?`, confirmLabel: "🗑 Eliminar", danger: true }))) return;
  try {
    const r = await api(`/api/pagos/${id}`, { method: "DELETE" });
    if (!r.ok) throw new Error();
    showToast("Pago eliminado");
    if (_editingPagoId === id) resetPagoForm();
    loadPagos(); loadVencProximos();
  } catch (_) { showToast("Error al eliminar", "err"); }
}

document.getElementById("btn-add-pago")?.addEventListener("click", savePago);
document.getElementById("btn-cancel-pago")?.addEventListener("click", resetPagoForm);
document.getElementById("btn-nuevo-pago")?.addEventListener("click", () => {
  if (_editingPagoId != null) resetPagoForm();
  _focusPagoForm();
});
document.getElementById("btn-reload-pagos")?.addEventListener("click", loadPagos);
_setupCatAC(document.getElementById("pago-cat"), "");

document.getElementById("pago-desc")?.addEventListener("blur", async () => {
  const catEl = document.getElementById("pago-cat");
  if (catEl.value.trim()) return;
  const desc = document.getElementById("pago-desc").value.trim();
  if (!desc) return;
  try {
    const res = await api(`/api/rules/suggest?desc=${encodeURIComponent(desc)}`);
    if (!res.ok) return;
    const { categoria } = await res.json();
    if (categoria) catEl.value = categoria;
  } catch (_) {}
});

// ── User info ─────────────────────────────────────────────────────────────────
api(`/auth/me`).then(r => r.json()).then(u => {
  if (u.email) document.getElementById("user-email").textContent = u.email;
  if (u.is_admin) {
    const link = document.getElementById("admin-link");
    link.href = `${BASE}/admin`;
    link.style.display = "";
  }
});

// ── Logout: limpiar caché del cliente antes de navegar ────────────────────────
// El logout server-side revoca el token de sesión; acá además limpiamos restos
// del lado cliente (service worker caches + preferencias en localStorage) para
// que al cambiar de usuario no queden datos/UI del usuario anterior visibles.
const _logoutLink = document.getElementById("logout-link");
if (_logoutLink) {
  _logoutLink.addEventListener("click", async (e) => {
    e.preventDefault();
    const dest = _logoutLink.href;  // ya viene con el prefijo de ingress
    _borrarCacheHoy();
    _ponerBadge(0);
    try {
      if (window.caches) {
        const keys = await caches.keys();
        await Promise.all(keys.map(k => caches.delete(k)));
      }
      if (navigator.serviceWorker) {
        // Antes de matar el SW (que destruye la suscripción push del navegador),
        // avisar al server para que borre ESTA suscripción. Si no, queda huérfana
        // en la DB del usuario y los próximos avisos se duplican (al re-loguear y
        // re-activar se crea otra con endpoint nuevo). Corre aún logueado.
        try {
          const reg = await navigator.serviceWorker.getRegistration();
          const sub = reg && await reg.pushManager.getSubscription();
          if (sub) {
            await api(`/api/push/unsubscribe`, {
              method: "POST",
              json: { endpoint: sub.endpoint },
              keepalive: true,
            });
          }
        } catch (_) {}
        const regs = await navigator.serviceWorker.getRegistrations();
        await Promise.all(regs.map(r => r.unregister()));
      }
      try {
        const sinEnviar = Object.entries(localStorage).filter(([k]) => k.startsWith("altas-pendientes:"));
        localStorage.clear();
        sinEnviar.forEach(([k, v]) => localStorage.setItem(k, v));
      } catch (_) {}
    } catch (_) {
      /* best-effort — igual navegamos al logout */
    }
    window.location.href = dest;
  });
}

// ── Monthly overview chart ────────────────────────────────────────────────────
let _monthlyChart = null;

async function loadMonthlyChart() {
  let data;
  try {
    const res = await api(`/api/gastos/monthly`);
    const payload = await res.json();
    // Backward/forward compatible: el endpoint ahora devuelve {meses, actual}.
    data = Array.isArray(payload) ? payload : (payload.meses || []);
    _periodoActual = (payload && payload.actual) || _periodoActual;
  } catch(e) {
    console.error("loadMonthlyChart error:", e);
    // Ensure chart system can still proceed even if this request fails
    if (!_monthFilterReady) {
      _monthFilterReady = true;
      _avisarMesesListos();
      _filtersReadyForCharts = true;
      _checkInitialChartLoad();
    }
    return;
  }
  _populateMonthFilter(data.map(d => d.mes));   // dropdown del filtro: TODOS los meses

  // El gráfico muestra solo los últimos N meses (combo, persistido). data viene
  // ordenado de más viejo a más nuevo, así que slice(-N) toma los más recientes.
  const _n    = _monthlyMeses();
  const shown = _n > 0 ? data.slice(-_n) : data;
  _monthlyShown = shown;
  const labels   = shown.map(d => _fmtMes(d.mes));
  const egresos  = shown.map(d => d.egresos);
  const ingresos = shown.map(d => d.ingresos);
  const ctx = document.getElementById("monthly-chart").getContext("2d");

  const _cEgr = _cssVar("--color-egreso", "#dc2626");
  const _cIng = _cssVar("--color-ingreso", "#15803d");

  if (_monthlyChart) {
    _monthlyChart.data.labels = labels;
    _monthlyChart.data.datasets[0].data = egresos;
    _monthlyChart.data.datasets[0].backgroundColor = _cEgr;
    _monthlyChart.data.datasets[0].borderColor     = _cEgr;
    _monthlyChart.data.datasets[1].data = ingresos;
    _monthlyChart.data.datasets[1].backgroundColor = _cIng;
    _monthlyChart.data.datasets[1].borderColor     = _cIng;
    _monthlyChart.update();
    return;
  }
  _monthlyChart = new Chart(ctx, {
    type: "bar",
    data: { labels, datasets: [
      { label:"Egresos",  data:egresos,  backgroundColor:_cEgr, borderColor:_cEgr, borderWidth:1, borderRadius:3 },
      { label:"Ingresos", data:ingresos, backgroundColor:_cIng, borderColor:_cIng, borderWidth:1, borderRadius:3 },
    ]},
    options: { responsive:true, maintainAspectRatio:true,
      // Mismo cálculo que /api/gastos/monthly: pesos, sin especiales, por período.
      onClick: _clicGrafico(el => {
        const mes = _monthlyShown[el.index]?.mes, ing = el.datasetIndex === 1;
        if (mes) _verDelGrafico({ moneda: "ARS", meses: "0", excluir_especiales: "true" },
          { p_mes: mes, tipo: ing ? "ingreso" : "egreso" }, `de ${_fmtMes(mes)} (${ing ? "ingresos" : "egresos"})`);
      }),
      plugins:{ legend:{position:"top"},
        tooltip:{ callbacks:{ label: _tipSerie, footer: _TIP_VER }}},
      scales:{ y:{ ticks:{ callback: _tickK }}}},
  });
}
let _monthlyShown = [];


// Cuántos meses hacia atrás muestra el gráfico mes a mes (combo, persistido).
function _monthlyMeses() {
  const v = parseInt(localStorage.getItem("monthly_meses") || "12", 10);
  return [3, 6, 12].includes(v) ? v : 12;
}
(function _initMonthlyMesesSel() {
  const sel = document.getElementById("monthly-meses");
  if (!sel) return;
  sel.value = String(_monthlyMeses());
  sel.addEventListener("change", function () {
    localStorage.setItem("monthly_meses", this.value);
    this.blur();
    loadMonthlyChart();
  });
})();


let _monthFilterReady = false;
// Se cumple cuando los selectores de mes ya tienen su valor: al recargar con
// ⌘R en Presupuesto, sin esperar esto se pedía sin mes y salía todo en cero.
let _avisarMesesListos;
const _mesesListos = new Promise(r => { _avisarMesesListos = r; });
// Período que contiene hoy. Con el ciclo de cobro activo puede diferir del mes
// calendario; lo setea loadMonthlyChart desde /api/gastos/monthly.
let _periodoActual = new Date().toISOString().slice(0, 7);

function _populateMonthFilter(meses) {
  const today = _periodoActual; // período corriente (mes calendario si el ciclo está inactivo)

  // Gastos/presupuesto: mes activo (puede ser el corriente, con datos parciales)
  const defaultActive = meses.filter(m => m <= today).at(-1) || meses.at(-1) || "";
  // Gráficos: último mes *cerrado* (estrictamente anterior al mes en curso)
  const defaultClosed = meses.filter(m => m < today).at(-1) || defaultActive;

  const initialDefaults = { "filter-mes": defaultActive, "cf-mes": defaultClosed, "presup-mes": defaultActive };

  ["filter-mes","cf-mes","presup-mes"].forEach(id => {
    const sel = document.getElementById(id);
    if (!sel) return;
    const current = sel.value;
    while (sel.options.length > 1) sel.remove(1);
    // Solapa Gastos: el mes más reciente arriba (justo debajo de "Meses").
    (id === "filter-mes" ? [...meses].reverse() : meses).forEach(m => {
      const opt = document.createElement("option");
      opt.value = m; opt.textContent = _fmtMes(m);
      sel.appendChild(opt);
    });
    // After first load: always restore whatever the user had (including "" = todos).
    // On first load only: auto-select the appropriate default per selector.
    // filter-mes arranca sin mes elegido (""); cf-mes/presup-mes conservan su default de mes activo/cerrado.
    if (_monthFilterReady) sel.value = current;
    else if (current)      sel.value = current;
    else if (id === "filter-mes") sel.value = "";
    else                   sel.value = initialDefaults[id] || defaultActive;
  });

  // Budget chart month selector: use saved pref on first load, else preserve current
  const budSel = document.getElementById("bud-mes");
  if (budSel) {
    const currentBud  = budSel.value;
    while (budSel.options.length > 1) budSel.remove(1);
    meses.forEach(m => {
      const opt = document.createElement("option");
      opt.value = m; opt.textContent = _fmtMes(m);
      budSel.appendChild(opt);
    });
    // Siempre arranca en el período en curso (no se persiste la elección: antes
    // el mes guardado en localStorage hacía que apareciera otro mes al azar).
    if (!meses.includes(_periodoActual)) {
      const opt = document.createElement("option");
      opt.value = _periodoActual; opt.textContent = _fmtMes(_periodoActual);
      budSel.appendChild(opt);
    }
    if (_monthFilterReady && currentBud) budSel.value = currentBud;
    else                                 budSel.value = _periodoActual;
  }

  // Trigger initial loads now that the month filters are set
  if (!_monthFilterReady) {
    _monthFilterReady = true;
    _avisarMesesListos();
    _precargarGastos();
    _filtersReadyForCharts = true;
    _hoyListo.then(() => { _checkInitialChartLoad(); loadBudgetChart(); });
  }
}

// Coordinate initial load: charts need both layout AND month filter ready
let _layoutReady      = false;
let _filtersReadyForCharts = false;
function _checkInitialChartLoad() {
  if (_layoutReady && _filtersReadyForCharts) loadCharts();
}

loadMonthlyChart(); // triggers _populateMonthFilter → loadGastos + sets _filtersReadyForCharts
_hoyListo.then(loadChartLayout);  // trae el layout, arma la grilla y marca _layoutReady

// ── Charts tab ────────────────────────────────────────────────────────────────
const _charts = {};

// Consistent color map built by _drawDonut so all charts share the same
// category→color assignment.
const _categoryColors = {};
function _catColor(cat, fallbackIdx) {
  return _categoryColors[cat] || PALETTE[fallbackIdx % PALETTE.length];
}

function _chartParams() {
  const p = new URLSearchParams();
  const fuente     = document.getElementById("cf-fuente").value;
  const usuario    = document.getElementById("cf-usuario").value;
  const mes        = document.getElementById("cf-mes").value;
  const meses      = document.getElementById("cf-meses").value;
  const moneda     = document.getElementById("cf-moneda").value;
  const excluirEsp = true;   // las transferencias, pagos de tarjeta y lo «no cuenta» nunca entran en gráficos
  if (fuente)          p.set("fuente",    fuente);
  if (usuario)         p.set("usuario",   usuario);
  if (mes)             p.set("mes",       mes);
  else                 p.set("meses",     meses);
  if (moneda)          p.set("moneda",    moneda);
  p.set("excluir_especiales", excluirEsp ? "true" : "false");
  return p;
}

async function loadCharts() {
  const res  = await api(`/api/stats?${_chartParams()}`);
  const data = await res.json();

  _drawDonut(data.by_category);
  _drawTopDesc(data.top_descriptions);
  _drawMonthlyCat(data.monthly_by_category);
  _drawByFuente(data.by_fuente);
  _drawByUsuario(data.by_usuario);
  loadForecast();
  // Draw any custom charts that are in the layout
  for (const cid of _chartLayout) {
    if (cid.startsWith("custom_")) _drawCustomChart(cid);
  }
}

// ── Chart layout & custom charts ─────────────────────────────────────────────
let _chartLayout    = [];
let _customChartsMap = {};

const _FIXED_META = {
  category:    { title:"Egresos por categoría",             totalId:"total-category",    full:false },
  top_desc:    { title:"Top 15 descripciones",              totalId:"total-top-desc",    full:false },
  monthly_cat: { title:"Egresos por categoría — mes a mes", totalId:"total-monthly-cat", full:true  },
  fuente:      { title:"Egresos por fuente",                totalId:"total-fuente",      full:false },
  usuario:     { title:"Egresos por persona",               totalId:"total-usuario",     full:false },
  forecast:    { title:"Forecast — próximos meses",                                      full:true  },
};

const _FIXED_CANVAS = {
  category:    "chart-by-category",
  top_desc:    "chart-top-desc",
  monthly_cat: "chart-monthly-cat",
  fuente:      "chart-by-fuente",
  usuario:     "chart-by-usuario",
  forecast:    "chart-forecast",
};

const _DEFAULT_LAYOUT_IDS = ["category", "top_desc", "monthly_cat", "fuente", "usuario", "forecast"];

async function loadChartLayout() {
  try {
    const res  = await api(`/api/charts/layout`);
    const data = await res.json();
    _chartLayout = (data.layout && data.layout.length > 0) ? data.layout : [..._DEFAULT_LAYOUT_IDS];
    _customChartsMap = {};
    (data.custom || []).forEach(c => { _customChartsMap[`custom_${c.id}`] = c; });
  } catch(e) {
    console.error("loadChartLayout error:", e);
    if (!_chartLayout.length) _chartLayout = [..._DEFAULT_LAYOUT_IDS];
    _customChartsMap = {};
  }
  try { rebuildChartsGrid(); } catch(e) { console.error("rebuildChartsGrid error:", e); }
  _layoutReady = true;
  _checkInitialChartLoad();
}

function rebuildChartsGrid() {
  // Destroy existing Chart.js instances
  Object.values(_charts).forEach(c => { try { c.destroy(); } catch(_){} });
  Object.keys(_charts).forEach(k => delete _charts[k]);

  const grid = document.getElementById("charts-grid");
  grid.innerHTML = "";
  _chartLayout.forEach((cid, idx) => {
    const box = _buildChartBox(cid, idx, _chartLayout.length);
    if (box) grid.appendChild(box);
  });
  // Populate cm-mes and cm-usuario options (for the modal)
  _refreshModalSelects();
}

function _buildChartBox(cid, idx, total) {
  const meta   = _FIXED_META[cid];
  const custom = _customChartsMap[cid];
  if (!meta && !custom) return null;

  const title   = meta ? meta.title : custom.nombre;
  const totalId = meta?.totalId || null;
  const isFull  = meta ? meta.full : false;

  const div = document.createElement("div");
  div.className = `chart-box${isFull ? " chart-box-full" : ""}`;
  div.dataset.chartId = cid;

  const first = idx === 0, last = idx === total - 1;
  const ctrlsHtml = `
    <div class="chart-ctrls">
      <button class="chart-ctrl-btn" onclick="moveChart('${cid}',-1)" title="Mover izquierda" ${first?"disabled":""}>←</button>
      <button class="chart-ctrl-btn" onclick="moveChart('${cid}', 1)" title="Mover derecha"   ${last ?"disabled":""}>→</button>
      ${!meta ? `
        <button class="chart-ctrl-btn" onclick="editCustomChart('${cid}')" title="Editar">✎</button>
        <button class="chart-ctrl-btn chart-ctrl-del" onclick="deleteCustomChart('${cid}')" title="Eliminar">✕</button>
      ` : ""}
    </div>`;

  const headerHtml = `
    <div class="chart-box-header">
      <div class="chart-box-title">${escHtml(title)}<span class="chart-total"${totalId?` id="${totalId}"`:""}></span></div>
      ${ctrlsHtml}
    </div>`;

  if (cid === "forecast") {
    div.innerHTML = headerHtml + `
      <div class="u-flex u-gap-1 u-ac u-mb-06 u-fwrap u-fs-sm u-text-3">
        <label>Proyección:
          <select id="cf-forecast-meses" onchange="this.blur();loadForecast()">
            <option value="6" selected>6 meses</option><option value="12">12 meses</option>
          </select>
        </label>
        <label>Basado en:
          <select id="cf-forecast-historico" onchange="this.blur();loadForecast()">
            <option value="3">Últimos 3 meses</option><option value="6" selected>Últimos 6 meses</option>
          </select>
        </label>
        <label>Modo:
          <select id="cf-forecast-modo" onchange="this.blur();loadForecast()">
            <option value="regresion" selected>Mes típico</option><option value="presupuesto">Presupuesto + Histórico</option>
          </select>
        </label>
        <div class="u-flex u-ac u-gap-035 u-fwrap" id="forecast-exclude-wrap">
          <span>Excluir de ingresos:</span>
          <span class="u-iflex u-fwrap u-gap-025" id="forecast-exclude-chips"></span>
          <button id="btn-forecast-exclude-add" class="btn btn-sm">+</button>
        </div>
      </div>
      <canvas id="chart-forecast"></canvas>`;
    // Re-bind exclude button (was lost on DOM rebuild)
    setTimeout(() => {
      document.getElementById("btn-forecast-exclude-add")?.addEventListener("click", _onForecastExcludeAdd);
      _renderForecastExcludes();
    }, 0);
  } else if (cid === "top_desc") {
    div.innerHTML = headerHtml + `<div class="u-rel" id="top-desc-wrap"><canvas id="chart-top-desc"></canvas></div>`;
  } else if (meta) {
    div.innerHTML = headerHtml + `<canvas id="${_FIXED_CANVAS[cid]}"></canvas>`;
  } else {
    // Custom chart
    div.innerHTML = headerHtml + `<canvas id="chart-custom-${custom.id}"></canvas>`;
  }
  return div;
}

function moveChart(cid, dir) {
  const idx = _chartLayout.indexOf(cid);
  if (idx < 0) return;
  const ni = idx + dir;
  if (ni < 0 || ni >= _chartLayout.length) return;
  [_chartLayout[idx], _chartLayout[ni]] = [_chartLayout[ni], _chartLayout[idx]];
  _saveLayout();
  rebuildChartsGrid();
  loadCharts();
}

function _saveLayout() {
  return api(`/api/charts/layout`, {
    method:"PUT",
    json: {layout: _chartLayout},
  });
}

// ── Custom chart draw ─────────────────────────────────────────────────────────
async function _drawCustomChart(cid) {
  const c = _customChartsMap[cid];
  if (!c) return;
  const filtros = c.filtros || {};
  const p = new URLSearchParams();
  p.set("dimension", c.dimension);
  p.set("metrica",   c.metrica);

  const mes    = filtros.mes     || document.getElementById("cf-mes").value;
  const meses  = filtros.meses   || document.getElementById("cf-meses").value;
  const fuente = filtros.fuente  || document.getElementById("cf-fuente").value;
  const usr    = filtros.usuario || document.getElementById("cf-usuario").value;
  const moneda = filtros.moneda  || document.getElementById("cf-moneda").value;
  const excl   = true;

  if (mes)            p.set("mes",     mes);
  else                p.set("meses",   meses);
  if (fuente)         p.set("fuente",  fuente);
  if (usr)            p.set("usuario", usr);
  if (moneda)         p.set("moneda",  moneda);
  if (filtros.categoria) p.set("categoria", filtros.categoria);
  p.set("excluir_especiales", excl ? "true" : "false");

  const res  = await api(`/api/stats/pivot?${p}`);
  const data = await res.json();
  const rows = data.data || [];
  // Clic: los movimientos de ese valor de la dimensión, con los filtros del gráfico.
  const PUNTO = { categoria: "p_cat", fuente: "p_fuente", usuario: "p_usuario", mes: "p_mes" };
  const TIPO  = { ingresos: "ingreso", cantidad: "todos" };
  const onClick = _clicGrafico(el => {
    const v = rows[el.index]?.label;
    if (v == null) return;
    const base = new URLSearchParams(p); base.delete("dimension"); base.delete("metrica");
    const nombre = c.dimension === "mes" ? _fmtMes(v) : c.dimension === "fuente" ? _cuentaNombre(v) : v;
    _verDelGrafico(base, { [PUNTO[c.dimension] || "p_cat"]: v, tipo: TIPO[c.metrica] || "egreso" },
      `de ${nombre} · ${c.nombre}`);
  });

  const canvasId = `chart-custom-${c.id}`;
  const canvas   = document.getElementById(canvasId);
  if (!canvas) return;

  const labels = rows.map(r => r.label);
  const values = rows.map(r => r.valor);
  const ttl    = values.reduce((s, v) => s + v, 0);

  const titleSpan = canvas.closest(".chart-box")?.querySelector(".chart-total");
  if (titleSpan) titleSpan.textContent = ttl ? ` — ${_fmtNum2(ttl)}` : "";

  const MET = {egresos:"Egresos", ingresos:"Ingresos", cantidad:"Cantidad"};
  const tipo = c.tipo || "bar";
  const baseOpts = {
    responsive:true, maintainAspectRatio:true, onClick,
    plugins:{ legend:{display:false},
      tooltip:{callbacks:{label: _tipVal, footer: _TIP_VER}} },
    scales:{ y:{ticks:{callback: _tickK}} },
  };

  const bgColors = labels.map((l, i) => _catColor(l, i));

  if (tipo === "doughnut" || tipo === "pie") {
    _destroyAndCreate(canvasId, {
      type: tipo,
      data: { labels, datasets:[{ data:values,
        backgroundColor:bgColors, borderWidth:2, borderColor:_cssVar("--c-surface", "#fff") }] },
      options:{ responsive:true, maintainAspectRatio:true, onClick,
        plugins:{ legend:{position:"right",labels:{boxWidth:12}},
          tooltip:{callbacks:{label: _tipCat, footer: _TIP_VER}} } },
    });
  } else if (tipo === "line") {
    _destroyAndCreate(canvasId, {
      type:"line",
      data:{ labels, datasets:[{ label:MET[c.metrica]||c.metrica, data:values,
        borderColor:PALETTE[0], backgroundColor:PALETTE[0]+"33",
        fill:true, tension:.3, pointRadius:4 }] },
      options:{...baseOpts, plugins:{...baseOpts.plugins, legend:{display:false}}},
    });
  } else {
    _destroyAndCreate(canvasId, {
      type:"bar",
      data:{ labels, datasets:[{ label:MET[c.metrica]||c.metrica, data:values,
        backgroundColor:bgColors, borderRadius:4 }] },
      options: baseOpts,
    });
  }
}

// ── Custom chart modal ────────────────────────────────────────────────────────
let _editingChartCid = null;

function _refreshModalSelects() {
  // Populate cm-mes from existing month options
  const cmMes = document.getElementById("cm-mes");
  if (cmMes) {
    const current = cmMes.value;
    while (cmMes.options.length > 1) cmMes.remove(1);
    const src = document.getElementById("cf-mes");
    if (src) [...src.options].forEach(o => { if (o.value) { const n = new Option(o.text, o.value); cmMes.appendChild(n); } });
    if (current) cmMes.value = current;
  }
  // Populate cm-usuario from _usuariosConfig
  const cmUsr = document.getElementById("cm-usuario");
  if (cmUsr) {
    while (cmUsr.options.length > 1) cmUsr.remove(1);
    (_usuariosConfig.usuarios || ["Titular","Adicional"]).forEach(u => {
      cmUsr.appendChild(new Option(u, u));
    });
  }
}

function openChartModal(cid) {
  _editingChartCid = cid || null;
  const c = cid ? _customChartsMap[cid] : null;
  document.getElementById("chart-modal-title").textContent = c ? "Editar chart" : "Nuevo chart";
  document.getElementById("cm-nombre").value    = c?.nombre    || "";
  document.getElementById("cm-tipo").value      = c?.tipo      || "bar";
  document.getElementById("cm-dimension").value = c?.dimension || "categoria";
  document.getElementById("cm-metrica").value   = c?.metrica   || "egresos";
  const f = c?.filtros || {};
  _refreshModalSelects();
  document.getElementById("cm-mes").value      = f.mes      || "";
  document.getElementById("cm-fuente").value   = f.fuente   || "";
  document.getElementById("cm-usuario").value  = f.usuario  || "";
  document.getElementById("cm-categoria").value = f.categoria || "";
  _showDialog("chart-modal", closeChartModal);
}

function closeChartModal() {
  _hideDialog("chart-modal");
  _editingChartCid = null;
}

async function saveChartModal() {
  const nombre = document.getElementById("cm-nombre").value.trim();
  if (!nombre) { errorCampo(document.getElementById("cm-nombre"), "Ingresá un nombre para el gráfico."); return; }
  const filtros = {};
  const mes      = document.getElementById("cm-mes").value;
  const fuente   = document.getElementById("cm-fuente").value;
  const usuario  = document.getElementById("cm-usuario").value;
  const categoria = document.getElementById("cm-categoria").value.trim();
  if (mes)       filtros.mes      = mes;
  if (fuente)    filtros.fuente   = fuente;
  if (usuario)   filtros.usuario  = usuario;
  if (categoria) filtros.categoria = categoria;

  const body = {
    nombre,
    tipo:      document.getElementById("cm-tipo").value,
    dimension: document.getElementById("cm-dimension").value,
    metrica:   document.getElementById("cm-metrica").value,
    filtros,
  };

  if (_editingChartCid) {
    const id = parseInt(_editingChartCid.replace("custom_",""));
    await api(`/api/charts/custom/${id}`, {
      method:"PUT",
      json: body,
    });
  } else {
    const res  = await api(`/api/charts/custom`, {
      method:"POST",
      json: body,
    });
    const data = await res.json();
    const newCid = `custom_${data.id}`;
    _chartLayout.push(newCid);
    await _saveLayout();
  }

  closeChartModal();
  await loadChartLayout();
  loadCharts();
}

function editCustomChart(cid) { openChartModal(cid); }

async function deleteCustomChart(cid) {
  if (!(await askConfirm("", { title: "¿Eliminar este gráfico?", confirmLabel: "🗑 Eliminar", danger: true }))) return;
  const id = parseInt(cid.replace("custom_",""));
  await api(`/api/charts/custom/${id}`, {method:"DELETE"});
  _chartLayout = _chartLayout.filter(c => c !== cid);
  await _saveLayout();
  await loadChartLayout();
  loadCharts();
}


// ── Clic en un gráfico → sus movimientos ─────────────────────────────────────
// Tocar una barra, porción o punto abre Movimientos con los movimientos que la
// forman: mismo filtro que el gráfico y la misma cuenta (egresos netos por
// categoría), así la lista suma lo mismo. Ver /api/stats/ids.
async function _verDelGrafico(base, punto, etiqueta) {
  const p = new URLSearchParams(base);
  Object.entries(punto).forEach(([k, v]) => { if (v != null && v !== "") p.set(k, v); });
  const r = await api(`/api/stats/ids?${p}`);
  if (!r.ok) { showToast("No se pudieron traer los movimientos.", "err"); return; }
  const { ids } = await r.json();
  if (!ids.length) { showToast("Ese punto no tiene movimientos.", "info"); return; }
  _verMovimientos(ids, etiqueta);
}
// onClick de Chart.js: llama a fn con el elemento tocado (índice y serie).
const _clicGrafico = fn => (_, els) => { if (els.length) fn(els[0]); };
// Rango del gráfico para la etiqueta: el mes elegido o "últimos N meses".
function _rangoGraficos() {
  const mes = document.getElementById("cf-mes").value;
  return mes ? _fmtMes(mes) : `últimos ${document.getElementById("cf-meses").value} meses`;
}
const _TIP_VER = () => "Tocá para ver los movimientos";

function _drawDonut(data) {
  const total = data.reduce((s, d) => s + (d.total || 0), 0);
  const _tc = document.getElementById("total-category");
  if (_tc) _tc.textContent = total ? ` — ${_fmtNum2(total)}` : "";
  const top = data.slice(0, 12);
  top.forEach((d, i) => { _categoryColors[d.categoria] = PALETTE[i % PALETTE.length]; });
  _destroyAndCreate("chart-by-category", {
    type: "doughnut",
    data: {
      labels:   top.map(d => d.categoria),
      datasets: [{ data: top.map(d => d.total),
        backgroundColor: top.map(d => _categoryColors[d.categoria]),
        borderWidth: 2, borderColor: _cssVar("--c-surface", "#fff") }],
    },
    options: {
      responsive: true, maintainAspectRatio: true,
      onClick: _clicGrafico(el => {
        const cat = top[el.index].categoria;
        _verDelGrafico(_chartParams(), { p_cat: cat }, `de ${cat} · ${_rangoGraficos()}`);
      }),
      plugins: {
        legend: { position: "right", labels: { boxWidth: 12 } },
        tooltip: {
          callbacks: {
            label: _tipCat,
            footer: _TIP_VER,
          },
        },
      },
    },
  });
}

function _drawTopDesc(data) {
  const d = data.slice(0, 15);
  const total = d.reduce((s, r) => s + (r.total || 0), 0);
  const _tt = document.getElementById("total-top-desc");
  if (_tt) _tt.textContent = total ? ` — ${_fmtNum2(total)}` : "";
  // Fix height on the wrapper BEFORE creating the chart so Chart.js reads
  // a stable size and doesn't enter a grow loop.
  const wrap = document.getElementById("top-desc-wrap");
  if (wrap) wrap.style.height = Math.max(240, d.length * 26 + 40) + "px";

  _destroyAndCreate("chart-top-desc", {
    type: "bar",
    data: {
      labels:   d.map(r => r.descripcion.length > 28 ? r.descripcion.slice(0,27)+"…" : r.descripcion),
      datasets: [{ label:"ARS", data: d.map(r => r.total),
        backgroundColor: PALETTE[2], borderRadius: 3 }],
    },
    options: {
      indexAxis: "y",
      responsive: true, maintainAspectRatio: false,
      onClick: _clicGrafico(el => {
        const desc = d[el.index].descripcion;
        _verDelGrafico(_chartParams(), { p_desc: desc }, `de «${desc}» · ${_rangoGraficos()}`);
      }),
      plugins: { legend:{ display:false },
        tooltip:{ callbacks:{ label: _tipVal, footer: _TIP_VER }} },
      scales: { x:{ ticks:{ callback: _tickK }},
                y:{ ticks:{}} },
    },
  });
}

function _drawMonthlyCat(rows) {
  const total = rows.reduce((s, r) => s + (r.total || 0), 0);
  const _tm = document.getElementById("total-monthly-cat");
  if (_tm) _tm.textContent = total ? ` — ${_fmtNum2(total)}` : "";
  const months = [...new Set(rows.map(r => r.mes))].sort();
  const cats   = [...new Map(
    rows.sort((a,b)=>b.total-a.total).map(r=>[r.categoria, r.total])
  ).entries()].slice(0, 10).map(([c]) => c);

  const datasets = cats.map((cat, i) => ({
    label: cat,
    data:  months.map(m => { const f = rows.find(r=>r.mes===m&&r.categoria===cat); return f?f.total:0; }),
    backgroundColor: _catColor(cat, i),
    borderRadius: 2, borderWidth: 0,
  }));

  _destroyAndCreate("chart-monthly-cat", {
    type: "bar",
    data: { labels: months.map(_fmtMes), datasets },
    options: {
      responsive: true, maintainAspectRatio: true,
      onClick: _clicGrafico(el => {
        const cat = cats[el.datasetIndex], mes = months[el.index];
        // Este gráfico no usa el mes de arriba (siempre muestra la ventana de meses).
        const base = _chartParams(); base.delete("mes");
        _verDelGrafico(base, { p_cat: cat, p_mes: mes }, `de ${cat} · ${_fmtMes(mes)}`);
      }),
      plugins: {
        legend: { position:"top", labels:{ boxWidth:12 } },
        tooltip: {
          mode:"index",
          callbacks:{
            label: _tipSerie,
            footer: _TIP_VER,
          },
        },
      },
      scales: {
        x: { stacked: true },
        y: { stacked: true, ticks:{ callback: _tickK } },
      },
    },
  });
}

function _drawByFuente(data) {
  const total = data.reduce((s, d) => s + (d.total || 0), 0);
  const _tf = document.getElementById("total-fuente");
  if (_tf) _tf.textContent = total ? ` — ${_fmtNum2(total)}` : "";
  _destroyAndCreate("chart-by-fuente", {
    type: "bar",
    data: {
      labels:   data.map(d => d.fuente.replace("_"," ")),
      datasets: [{ label:"ARS", data: data.map(d => d.total),
        backgroundColor: data.map((_,i) => PALETTE[i % PALETTE.length]), borderRadius:4 }],
    },
    options: {
      responsive:true, maintainAspectRatio:true,
      onClick: _clicGrafico(el => {
        const fuente = data[el.index].fuente;
        _verDelGrafico(_chartParams(), { p_fuente: fuente }, `de ${_cuentaNombre(fuente)} · ${_rangoGraficos()}`);
      }),
      plugins:{ legend:{display:false},
        tooltip:{callbacks:{
          label: _tipVal,
          footer: _TIP_VER,
        }} },
      scales:{ y:{ ticks:{callback: _tickK} } },
    },
  });
}

function _drawByUsuario(data) {
  const total = data.reduce((s, d) => s + (d.total || 0), 0);
  const _tu = document.getElementById("total-usuario");
  if (_tu) _tu.textContent = total ? ` — ${_fmtNum2(total)}` : "";
  _destroyAndCreate("chart-by-usuario", {
    type: "doughnut",
    data: {
      labels:   data.map(d => d.usuario),
      datasets: [{ data: data.map(d => d.total),
        backgroundColor: [PALETTE[0], PALETTE[3], PALETTE[4], PALETTE[7]],
        borderWidth:2, borderColor:_cssVar("--c-surface", "#fff") }],
    },
    options: {
      responsive:true, maintainAspectRatio:true,
      onClick: _clicGrafico(el => {
        const usr = data[el.index].usuario;
        _verDelGrafico(_chartParams(), { p_usuario: usr }, `de ${usr} · ${_rangoGraficos()}`);
      }),
      plugins:{ legend:{position:"bottom"},
        tooltip:{callbacks:{
          label: _tipCat,
          footer: _TIP_VER,
        }} },
    },
  });
}

["cf-fuente","cf-usuario","cf-mes","cf-meses","cf-moneda"].forEach(id =>
  document.getElementById(id).addEventListener("change", function() { this.blur(); loadCharts(); }));
// Período y moneda de Gráficos: se recuerda lo último elegido (antes era un ajuste de Interfaz).
[["cf-meses", "graf_meses"], ["cf-moneda", "graf_moneda"]].forEach(([id, key]) =>
  document.getElementById(id).addEventListener("change", function() {
    const p = JSON.parse(localStorage.getItem("ui_prefs") || "{}");
    p[key] = this.value;
    localStorage.setItem("ui_prefs", JSON.stringify(p));
  }));
document.getElementById("btn-refresh-charts").addEventListener("click", loadCharts);

// ── Category slicer ───────────────────────────────────────────────────────────
let _selectedCats = new Set();
let _sinCat = false;
let _catHierarchy = {};   // {parent_nombre: [child_nombre, ...]}
let _catParentOf  = {};   // {child_nombre: parent_nombre}

async function loadHierarchy() {
  try {
    const res = await api(`/api/categorias/hierarchy`);
    _catHierarchy = res.ok ? await res.json() : {};
    _catParentOf  = {};
    for (const [parent, children] of Object.entries(_catHierarchy)) {
      for (const child of children) _catParentOf[child] = parent;
    }
  } catch { _catHierarchy = {}; _catParentOf = {}; }
  try {
    const re = await api(`/api/categorias/emojis`);
    if (re.ok) { _catEmoji = await re.json(); _repintarCuadritos(); }
  } catch { /* sin emojis: el cuadrito muestra la inicial */ }
}

async function loadCategorias() {
  const res = await api(`/api/categorias`);
  const cats = await res.json();
  renderCatChips(cats);
}

let _catList = [];   // global list used by the gastos-table custom autocomplete

function renderCatChips(cats) {
  _catList = cats;   // keep a copy for the custom autocomplete
  // Populate shared datalist for other fields (split dialog, chart modal)
  const dl = document.getElementById("cat-datalist");
  if (dl) dl.innerHTML = cats.map(c => `<option value="${escHtml(c)}"></option>`).join("");

  const container = document.getElementById("cat-chips");
  const allActive = !_sinCat && _selectedCats.size === 0;
  container.innerHTML = `<span class="cat-chip cat-todos ${allActive?"active":""}" onclick="toggleAllCats()">Todas</span>`;
  // "Sin categoría" special chip
  const sinChip = document.createElement("span");
  sinChip.className = `cat-chip cat-sincat${_sinCat?" active":""}`;
  sinChip.textContent = "Sin categoría";
  sinChip.onclick = () => toggleSinCat();
  container.appendChild(sinChip);
  // Solo mostrar categorías raíz en el chip row; los hijos aparecen en sub-chips
  const _allChildren = new Set(Object.values(_catHierarchy).flat());
  cats.filter(cat => !_allChildren.has(cat)).forEach(cat => {
    const chip = document.createElement("span");
    chip.className = `cat-chip${_selectedCats.has(cat)?" active":""}`;
    chip.textContent = cat;
    chip.classList.add("al-mantener");
    chip.title = "Click para filtrar · Doble clic (o mantener apretado) para renombrar";
    chip.onclick = () => toggleCat(cat);
    chip.ondblclick = (e) => { e.stopPropagation(); startRenameCat(chip, cat); };
    container.appendChild(chip);
  });
}

// Ordered category tree (roots first, children indented) for the gastos combo.
// Returns [{name, depth}] using the loaded hierarchy.
function _orderedCatTree() {
  const allChildren = new Set(Object.values(_catHierarchy).flat());
  const roots = _catList.filter(c => !allChildren.has(c))
                        .sort((a, b) => a.localeCompare(b, "es"));
  const out  = [];
  const seen = new Set();
  roots.forEach(r => {
    out.push({ name: r, depth: 0 }); seen.add(r);
    (_catHierarchy[r] || []).slice().sort((a, b) => a.localeCompare(b, "es"))
      .forEach(ch => { out.push({ name: ch, depth: 1 }); seen.add(ch); });
  });
  // Any category not reached via the hierarchy (orphans) appended as roots.
  _catList.forEach(c => { if (!seen.has(c)) { out.push({ name: c, depth: 0 }); seen.add(c); } });
  return out;
}

function startRenameCat(chip, oldCat) {
  const inp = document.createElement("input");
  inp.type = "text";
  inp.value = oldCat;
  inp.className = "tag-edit-input";
  inp.style.cssText = "font-size:var(--fs-sm);padding:.2rem .5rem;border-radius:12px;min-width:80px;max-width:200px";
  inp.title = "Enter para guardar · Esc para cancelar · Vacío para limpiar";

  let saved = false;
  async function doSave() {
    if (saved) return; saved = true;
    const newCat = inp.value.trim();
    if (newCat === oldCat) { loadCategorias(); return; }
    const res = await api(`/api/categorias/rename`, {
      method: "POST",
      json: {old: oldCat, new: newCat},
    });
    const data = res.ok ? await res.json() : {};
    if (res.ok) {
      const msg = newCat
        ? `✓ "${oldCat}" → "${newCat}" (${data.actualizados} gastos)`
        : `✓ Categoría "${oldCat}" eliminada de ${data.actualizados} gastos`;
      showToast(msg, "ok", 3000);
      loadRules();
      if (_selectedCats.has(oldCat)) {
        _selectedCats.delete(oldCat);
        if (newCat) _selectedCats.add(newCat);
      }
    } else {
      showToast("Error al renombrar categoría", "err");
    }
    loadCategorias();
    loadGastos();
  }
  inp.addEventListener("keydown", e => {
    if (e.key === "Enter")  { e.preventDefault(); doSave(); }
    if (e.key === "Escape") { saved = true; loadCategorias(); }
  });
  inp.addEventListener("blur", doSave);
  chip.replaceWith(inp);
  inp.focus(); inp.select();
}

function toggleSinCat() {
  _sinCat = !_sinCat;
  if (_sinCat) _selectedCats.clear();
  document.querySelectorAll("#cat-chips .cat-chip:not(.cat-todos):not(.cat-sincat)").forEach(c => c.classList.remove("active"));
  document.querySelector(".cat-sincat")?.classList.toggle("active", _sinCat);
  document.querySelector("#cat-chips .cat-todos")?.classList.toggle("active", !_sinCat && _selectedCats.size === 0);
  loadGastos();
}

function _allDescendants(cat) {
  const result = new Set();
  const queue = [...(_catHierarchy[cat] || [])];
  while (queue.length) {
    const c = queue.shift();
    result.add(c);
    (_catHierarchy[c] || []).forEach(x => queue.push(x));
  }
  return result;
}

function _catFilterParam() {
  if (_selectedCats.size === 0) return null;
  const out = new Set(_selectedCats);
  for (const cat of _selectedCats) _allDescendants(cat).forEach(d => out.add(d));
  return [...out].join(",");
}

function _renderSubChips() {
  const row = document.getElementById("cat-subchips");
  if (!row) return;
  // Show sub-chips for: selected parents AND parents of selected children
  const parentsToShow = new Set();
  for (const cat of _selectedCats) {
    if (_catHierarchy[cat]?.length) parentsToShow.add(cat);
    const par = _catParentOf[cat];
    if (par) parentsToShow.add(par);
  }
  if (!parentsToShow.size) { row.style.display = "none"; row.innerHTML = ""; return; }
  const subCats = [];
  for (const par of parentsToShow)
    (_catHierarchy[par] || []).forEach(c => { if (!subCats.includes(c)) subCats.push(c); });
  row.style.display = "";
  row.innerHTML = subCats.map(child => {
    const active = _selectedCats.has(child) ? " active" : "";
    return `<span class="cat-chip cat-sub${active}" data-subchip="${escHtml(child)}"
>${escHtml(child)}</span>`;
  }).join("");
  row.querySelectorAll("[data-subchip]").forEach(chip => {
    chip.addEventListener("click", () => tapSubCat(chip.dataset.subchip));
  });
}

function tapSubCat(childCat) {
  _sinCat = false;
  _selectedCats.clear();
  _selectedCats.add(childCat);
  _syncChipUI();
  _renderSubChips();
  loadGastos();
}

function _syncChipUI() {
  document.querySelectorAll("#cat-chips .cat-chip:not(.cat-todos):not(.cat-sincat):not(.cat-sub)").forEach(c => {
    const direct = _selectedCats.has(c.textContent);
    const hasChild = (_catHierarchy[c.textContent] || []).some(ch => _selectedCats.has(ch));
    c.classList.toggle("active", direct || hasChild);
  });
  document.querySelector(".cat-sincat")?.classList.toggle("active", _sinCat);
  document.querySelector("#cat-chips .cat-todos")?.classList.toggle("active", !_sinCat && _selectedCats.size === 0);
}

function toggleCat(cat) {
  _sinCat = false;
  if (_selectedCats.has(cat)) {
    if (_selectedCats.size === 1) {
      _selectedCats.clear();              // último activo → volver a Todas
    } else {
      _selectedCats.clear();
      _selectedCats.add(cat);            // colapsar a solo este (exclusive focus)
    }
  } else {
    _selectedCats.add(cat);              // inactivo → ADD (multi-select)
  }
  _syncChipUI();
  _renderSubChips();
  loadGastos();
}

function toggleAllCats() {
  _sinCat = false;
  _selectedCats.clear();
  document.querySelectorAll("#cat-chips .cat-chip, #cat-subchips .cat-chip").forEach(c => c.classList.remove("active"));
  document.querySelector("#cat-chips .cat-todos")?.classList.add("active");
  const row = document.getElementById("cat-subchips");
  if (row) { row.style.display = "none"; row.innerHTML = ""; }
  loadGastos();
}

loadHierarchy().then(loadCategorias);

// ── Filter toggle ─────────────────────────────────────────────────────────────
// El botón "Filtros" muestra/oculta SOLO los filtros de detalle (fuente, persona,
// mes, etc.). El slicer de Categorías queda siempre visible (vive fuera del panel).
// El estado abierto/cerrado se recuerda en localStorage.
function _setGastosFilters(open) {
  const panel = document.getElementById("filter-panel");
  const btn   = document.getElementById("btn-toggle-filters");
  panel.style.display = open ? "" : "none";
  btn.setAttribute("aria-expanded", String(open));
  document.getElementById("gtab-movimientos")?.classList.toggle("filtros-abiertos", open);
  _updateFiltersBtn();
  // Al cerrar, también ocultar la sub-fila de filtro por importación
  if (!open) {
    const importRow = document.getElementById("import-filter-row");
    const importBtn = document.getElementById("btn-toggle-import-filter");
    if (importRow) importRow.style.display = "none";
    if (importBtn) { importBtn.textContent = "Importación +"; importBtn.setAttribute("aria-expanded", "false"); }
  }
}

const _GASTOS_FILTER_IDS = ["filter-fuente", "filter-usuario", "filter-mes", "filter-desc", "filter-moneda", "filter-tipo", "filter-import"];
function _gastosFiltrosActivos() {
  return _GASTOS_FILTER_IDS.filter(id => document.getElementById(id)?.value).length + (_gastosIdsFiltro ? 1 : 0);
}
function _gastosFiltrados() {
  return _gastosFiltrosActivos() > 0 || _sinCat || _selectedCats.size > 0;
}
function _updateFiltersBtn() {
  const btn = document.getElementById("btn-toggle-filters");
  const open = btn.getAttribute("aria-expanded") === "true";
  const n = _gastosFiltrosActivos();
  btn.textContent = `Filtros${n ? ` (${n})` : ""} ${open ? "−" : "+"}`;
  let any = n > 0;
  try { any = _gastosFiltrados(); } catch (_) {}   // _selectedCats aún no inicializado al cargar
  document.getElementById("btn-clear-filters").style.display = any ? "" : "none";
  _syncChipsRapidos();
}
// Celular: buscador y chips rápidos reflejan los filtros de siempre (filter-desc,
// filter-mes, filter-tipo y "Sin categoría"); no tienen estado propio.
function _syncChipsRapidos() {
  const q = document.getElementById("gm-q"), desc = document.getElementById("filter-desc");
  if (q && document.activeElement !== q) q.value = desc.value;
  const mesSel = document.getElementById("filter-mes");
  const mes = document.getElementById("gm-chip-mes");
  if (mes) {
    mes.textContent = (mesSel.value ? mesSel.selectedOptions[0]?.textContent : "Meses") + " ▾";
    mes.classList.toggle("active", !!mesSel.value);
  }
  const marcar = (id, on) => { const b = document.getElementById(id); if (b) { b.classList.toggle("active", on); b.setAttribute("aria-pressed", String(on)); } };
  marcar("gm-chip-gastos", document.getElementById("filter-tipo").value === "egreso");
  try { marcar("gm-chip-sincat", _sinCat); } catch (_) {}
}
document.getElementById("gm-q").addEventListener("input", e => {
  document.getElementById("filter-desc").value = e.target.value;
  _renderGastos();
});
document.getElementById("gm-chip-gastos").addEventListener("click", () => {
  const t = document.getElementById("filter-tipo");
  t.value = t.value === "egreso" ? "" : "egreso";
  _renderGastos();
});
document.getElementById("gm-chip-sincat").addEventListener("click", () => toggleSinCat());
document.getElementById("gm-chip-mes").addEventListener("click", e => {
  const sel = document.getElementById("filter-mes");
  const items = [...sel.options].map(o => ({
    label: o.value ? o.textContent : "Todos los meses",
    active: sel.value === o.value,
    onClick: () => { sel.value = o.value; loadGastos(); },
  }));
  _abrirHoja("hoja-mes", "Mes", items, e.currentTarget);
});
function clearGastosFilters() {
  _gastosIdsFiltro = null;
  _GASTOS_FILTER_IDS.forEach(id => { const el = document.getElementById(id); if (el) el.value = ""; });
  toggleAllCats();   // limpia categorías y recarga
}
document.getElementById("btn-clear-filters").addEventListener("click", clearGastosFilters);

document.getElementById("btn-toggle-filters").addEventListener("click", function () {
  const open = document.getElementById("filter-panel").style.display === "none";
  _setGastosFilters(open);
  localStorage.setItem("gastos-filters-open", open ? "1" : "0");
});

// Aplicar el estado recordado al cargar (default: cerrado → aparece al hacer click).
_setGastosFilters(localStorage.getItem("gastos-filters-open") === "1");

document.getElementById("btn-toggle-import-filter").addEventListener("click", function () {
  const row  = document.getElementById("import-filter-row");
  const open = row.style.display !== "none";
  row.style.display = open ? "none" : "";
  this.textContent = `Importación ${open ? "+" : "−"}`;
  this.setAttribute("aria-expanded", !open);
  // Reset import filter when hiding
  if (!open) {
    document.getElementById("filter-import").focus();
  } else {
    const sel = document.getElementById("filter-import");
    if (sel.value) { sel.value = ""; loadGastos(); }
  }
});

// ── Gastos ────────────────────────────────────────────────────────────────────
function _gastosParams() {
  const p = new URLSearchParams();
  const fuente    = document.getElementById("filter-fuente").value;
  const usuario   = document.getElementById("filter-usuario").value;
  const mes       = document.getElementById("filter-mes").value;
  const moneda    = document.getElementById("filter-moneda").value;
  const importId  = document.getElementById("filter-import")?.value;
  if (fuente)    p.set("fuente",    fuente);
  if (usuario)   p.set("usuario",   usuario);
  if (mes)       p.set("mes",       mes);
  if (moneda)    p.set("moneda",    moneda);
  if (importId)  p.set("import_id", importId);
  if (_sinCat) {
    p.set("sin_categoria", "true");
  } else if (_selectedCats.size > 0) {
    p.set("categorias", _catFilterParam());
  }
  return p;
}

let _gastosData = [];

let _gastosSort = {col: "fecha", dir: -1};   // lo más nuevo arriba, y la flecha lo dice

function sortGastos(col) {
  _toggleSort(_gastosSort, col, col === "monto" ? -1 : 1);
  _renderGastos();
}

// Refresco unificado tras un cambio de datos amplio (importación, corrida de
// scraper, ABM de categorías, alta/baja de movimientos, aplicar reglas, marcar
// transferencias). Cada load* es un fetch independiente; llamarlos todos juntos
// evita el clásico "me olvidé de refrescar X". loadHierarchy va antes de
// loadCategorias porque este último usa la jerarquía (_catHierarchy).
// OJO: no usar en la edición de UNA celda de la grilla (saveCategoria / fecha /
// usuario): loadGastos re-renderiza la tabla y perdería ediciones en curso de
// otras filas. Para esos casos refrescar solo los gráficos.
function refreshAfterDataChange() {
  loadGastos();
  loadMonthlyChart();
  loadCharts();
  loadBudgetChart();
  loadSaldos();
  loadHoy();
  loadAyer();
  loadHoyCategorizar();
  loadHierarchy().then(loadCategorias);
  loadImportaciones();
  loadVencimientos?.();
  loadVencProximos();
  loadCuentas();
}

// Primera carga en segundo plano, para no competir con el Resumen: arranca cuando
// no quedan pedidos en curso (dos chequeos seguidos) o, como tope, a los 8 s.
function _precargarGastos() {
  const inicio = Date.now();
  let libres = 0;
  const timer = setInterval(() => {
    libres = _fetchPendientes === 0 ? libres + 1 : 0;
    if (!_gastosPedidos && libres < 2 && Date.now() - inicio < 8000) return;
    clearInterval(timer);
    if (!_gastosPedidos) loadGastos();
  }, 200);
}

async function loadGastos() {
  if (!_gastosPedidos) _setEsqueletoRow(document.getElementById("gastos-body"), 7);
  _gastosPedidos = true;
  _updateFiltersBtn();
  const res  = await api(`/api/gastos?${_gastosParams()}`);
  _gastosData = await res.json();
  _renderGastos();
}

function _renderGastos() {
  _updateFiltersBtn();
  let gastos = _gastosData;

  // Filter by tipo (ingreso/egreso) client-side
  const tipo = document.getElementById("filter-tipo").value;
  if (tipo === "egreso")  gastos = gastos.filter(g => _isEgreso(g.monto));
  else if (tipo === "ingreso") gastos = gastos.filter(g => !_isEgreso(g.monto));

  // Solo los movimientos elegidos desde Hoy
  if (_gastosIdsFiltro) gastos = gastos.filter(g => _gastosIdsFiltro.ids.has(g.id));

  // Filter by descripción (texto libre) client-side
  const q = document.getElementById("filter-desc").value.trim().toLowerCase();
  if (q) gastos = gastos.filter(g => [g.descripcion_editada, g.descripcion, g.categoria]
                                     .some(t => (t || "").toLowerCase().includes(q)));

  // Una transferencia son dos movimientos (uno por cuenta): se muestra una sola fila.
  // Se conserva el egreso; el ingreso se oculta si su pareja está en la lista.
  const _enLista = new Set(gastos.map(g => g.id));
  gastos = gastos.filter(g => !(g.tipo_mov && g.par && !_isEgreso(g.monto) && _enLista.has(g.par.id)));

  // Sort client-side
  if (_gastosSort.col) {
    const col = _gastosSort.col;
    gastos = [...gastos].sort(_cmpBy(col, _gastosSort.dir,
      (r, c) => c === "monto" ? Math.abs(parseFloat(r.monto) || 0) : r[c]));
  }

  // Update sort indicators (header on desktop)
  ["fecha","descripcion","monto","usuario","categoria"].forEach(c => {
    const el = document.getElementById(`gsort-${c}`);
    if (el) el.textContent = _sortArrow(_gastosSort, c);
  });
  // Keep the mobile sort bar in sync with current sort state
  const _gsSel = document.getElementById("gastos-sort-sel");
  const _gsDir = document.getElementById("gastos-sort-dir");
  if (_gsSel && _gastosSort.col) _gsSel.value = _gastosSort.col;
  if (_gsDir) _gsDir.textContent = _gastosSort.dir > 0 ? "▲" : "▼";

  const tbody  = document.getElementById("gastos-body");
  tbody.innerHTML = "";
  if (_nuevoRow) tbody.appendChild(_nuevoRow);

  if (!gastos.length) {
    if (_gastosFiltrados()) {
      const q = (document.getElementById("gm-q")?.value || document.getElementById("filter-desc")?.value || "").trim();
      _setEmptyRow(tbody, 7, { glifo: "buscar", titulo: q ? `Sin resultados para «${q}»` : "Sin resultados",
        texto: q ? "Probá con otra palabra o limpiá los filtros." : "Ningún movimiento coincide con los filtros." },
        { label: "Limpiar filtros", onClick: clearGastosFilters });
    } else _setEmptyRow(tbody, 7, { titulo: "Todavía no hay movimientos", texto: "Subí un resumen o cargá uno a mano." },
      { label: "Nuevo movimiento", onClick: () => document.getElementById("btn-new-mov").click() });
    document.getElementById("gastos-summary").textContent = "";
    return;
  }

  // Normalized summary: always show egresos/ingresos as positive amounts
  let egARS = 0, inARS = 0, egUSD = 0, inUSD = 0;
  const _neutros = { n: 0, ARS: 0, USD: 0, noCuenta: 0 };
  gastos.forEach(g => {
    if (!_cuentaEnFlujo(g)) {
      if (g.tipo_mov) { _neutros.n++; _neutros[g.moneda === "USD" ? "USD" : "ARS"] += Math.abs(parseFloat(g.monto)) || 0; }
      else _neutros.noCuenta++;
      return;
    }
    const abs = Math.abs(parseFloat(g.monto_filtrado ?? g.monto));   // dividido + filtro de categoría
    const eg  = _isEgreso(g.monto);
    if (g.moneda === "ARS") { if (eg) egARS += abs; else inARS += abs; }
    else if (g.moneda === "USD") { if (eg) egUSD += abs; else inUSD += abs; }
  });
  _renderResumenGastos(gastos.length, egARS, inARS, egUSD, inUSD, _neutros);

  // Render por tandas: con miles de movimientos, dibujar todas las filas de una
  // vez bloqueaba la página ~1 s (y el DOM crecía a decenas de miles de nodos).
  // Se muestran GASTOS_PAGE filas y el resto se agrega al llegar al final.
  _gastosRows = gastos;
  _gastosShown = 0;
  _gastosDiaPrev = null;
  // Celular, ordenado por fecha: la lista va agrupada por día con su subtotal.
  _gastosPorDia = _gastosSort.col === "fecha" ? _subtotalesPorDia(gastos) : null;
  _renderMoreGastos();
}

// Totales de la lista filtrada: egresos e ingresos alineados (en PC, una columna por
// moneda; en celular, una columna para cada uno). Lo que no suma va detrás del ⓘ.
function _renderResumenGastos(n, egARS, inARS, egUSD, inUSD, neutros) {
  const el = document.getElementById("gastos-summary");
  const monedas = [["ARS", egARS, inARS], ["USD", egUSD, inUSD]].filter(([, eg, ing]) => eg || ing);
  const nTxt = `${n} movimiento${n === 1 ? "" : "s"}${_gastosIdsFiltro ? " " + _gastosIdsFiltro.etiqueta : ""}`;
  const eg = (v, mon) => `<span class="monto egreso">${v ? _fmtMoney(v, mon) : "—"}</span>`;
  const ing = (v, mon) => `<span class="monto ingreso">${v ? "+" + _fmtMoney(v, mon) : "—"}</span>`;
  let totales = "";
  if (_mqCelular.matches) {
    totales = `<div class="gs-totales"><span class="gs-lbl">Egresos</span><span class="gs-lbl">Ingresos</span>` +
      monedas.map(([mon, e, i]) => eg(e, mon) + ing(i, mon)).join("") + "</div>";
  } else if (monedas.length) {
    totales = `<div class="gs-totales" style="grid-template-columns:repeat(${monedas.length + 1},auto)">` +
      `<span class="gs-lbl">Egresos</span>${monedas.map(([mon, e]) => eg(e, mon)).join("")}` +
      `<span class="gs-lbl">Ingresos</span>${monedas.map(([mon, , i]) => ing(i, mon)).join("")}</div>`;
  }
  const hayExcluidos = neutros && (neutros.n || neutros.noCuenta);
  el.innerHTML = `<div class="gs-n">${escHtml(nTxt)}${hayExcluidos
    ? `<button type="button" class="gs-info" aria-label="Qué no suma en los totales" aria-haspopup="dialog"><svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M12 11v5M12 8v.01"/></svg></button>`
    : ""}</div>${totales}`;
  const boton = el.querySelector(".gs-info");
  if (boton) boton.onclick = () => _verNoSuman(neutros, boton);
}
// «No suman ni restan»: globo en escritorio (clic afuera o Esc lo cierran) y hoja en celular.
function _verNoSuman(n, boton) {
  const filas = document.createElement("div"); filas.className = "gs-detalle";
  const fila = (texto, montos = []) => {
    const d = document.createElement("div");
    const t = document.createElement("span"); t.textContent = texto;
    const m = document.createElement("span"); m.className = "gs-detalle-montos"; m.textContent = montos.join("\n");   // una moneda por línea
    d.append(t, m); filas.appendChild(d);
  };
  if (n.n) fila(`${n.n} transferencia${n.n === 1 ? "" : "s"} y pago${n.n === 1 ? "" : "s"} de tarjeta`,
                ["ARS", "USD"].filter(m => n[m]).map(m => _fmtMoney(n[m], m)));
  if (n.noCuenta) fila(`${n.noCuenta} marcado${n.noCuenta === 1 ? "" : "s"} «no cuenta»`);
  if (_mqCelular.matches) { _abrirPanel("no-suman", "No suman ni restan", filas, [], boton); return; }
  document.getElementById("gs-globo")?.remove();
  const globo = document.createElement("div");
  globo.id = "gs-globo"; globo.className = "gs-globo"; globo.popover = "auto";
  globo.setAttribute("role", "dialog"); globo.setAttribute("aria-label", "No suman ni restan");
  const h = document.createElement("strong"); h.textContent = "No suman ni restan";
  globo.append(h, filas);
  document.body.appendChild(globo);
  globo.addEventListener("toggle", e => { if (e.newState === "closed") globo.remove(); });
  globo.showPopover();
  const r = boton.getBoundingClientRect();
  globo.style.top = `${r.bottom + 6}px`;
  globo.style.left = `${Math.max(12, Math.min(r.left - 16, innerWidth - globo.offsetWidth - 12))}px`;
}

const GASTOS_PAGE = 100;
let _gastosRows = [], _gastosShown = 0, _gastosMoreObs = null;
let _gastosPorDia = null, _gastosDiaPrev = null;   // subtotales por día (orden por fecha) y último día dibujado

// Egresos por día y moneda (lo que muestra el encabezado de cada día).
function _subtotalesPorDia(gastos) {
  const m = new Map();
  gastos.forEach(g => {
    const dia = String(g.fecha).slice(0, 10);
    const t = m.get(dia) || { ARS: 0, USD: 0, ingresos: 0 };
    if (!_cuentaEnFlujo(g)) { m.set(dia, t); return; }
    const abs = Math.abs(parseFloat(g.monto_filtrado ?? g.monto)) || 0;
    if (_isEgreso(g.monto)) t[g.moneda === "USD" ? "USD" : "ARS"] += abs; else t.ingresos++;
    m.set(dia, t);
  });
  return m;
}
// "Hoy", "Ayer · dom 7", "Vie 5 dic" (con año si no es el actual).
function _etiquetaDia(iso) {
  const d = new Date(iso + "T12:00:00");
  const hoy = new Date(); hoy.setHours(12, 0, 0, 0);
  const dias = Math.round((hoy - d) / 86400000);
  const sem = d.toLocaleDateString("es-AR", { weekday: "short" }).replace(".", "");
  if (dias === 0) return "Hoy";
  if (dias === 1) return `Ayer · ${sem} ${d.getDate()}`;
  const txt = `${sem} ${_fechaCorta(iso)}`;
  return txt.charAt(0).toUpperCase() + txt.slice(1);
}
function _filaDia(dia, t) {
  const tr = document.createElement("tr");
  tr.className = "gm-dia";
  const td = document.createElement("td");
  const a = document.createElement("span"); a.textContent = _etiquetaDia(dia);
  const b = document.createElement("span"); b.className = "gm-dia-total";
  b.textContent = t ? [t.ARS ? _fmtMoney(t.ARS, "ARS") : "", t.USD ? _fmtMoney(t.USD, "USD") : ""].filter(Boolean).join(" · ") : "";
  td.append(a, b); tr.appendChild(td);
  // Escritorio: la fila del día ocupa todas las columnas de la tabla.
  if (!_mqCelular.matches) td.colSpan = document.querySelectorAll("#gastos-table thead th").length || 7;
  return tr;
}

function _userOptsHtml(sel) {
  let users = _usuariosConfig.usuarios || ["Titular", "Adicional"];
  // Persona que ya no está en la lista: se muestra igual, para no borrarla al guardar
  if (sel && !users.includes(sel)) users = [...users, sel];
  return users.map(usr => `<option value="${escHtml(usr)}" ${sel === usr ? "selected" : ""}>${escHtml(usr)}</option>`).join("");
}

function _renderMoreGastos() {
  const tbody = document.getElementById("gastos-body");
  if (!tbody) return;
  _gastosMoreObs?.disconnect();
  document.getElementById("gastos-more")?.remove();
  const frag = document.createDocumentFragment();
  const end = Math.min(_gastosShown + GASTOS_PAGE, _gastosRows.length);
  for (let i = _gastosShown; i < end; i++) {
    const g = _gastosRows[i];
    if (_gastosPorDia) {
      const dia = String(g.fecha).slice(0, 10);
      if (dia !== _gastosDiaPrev) { frag.appendChild(_filaDia(dia, _gastosPorDia.get(dia))); _gastosDiaPrev = dia; }
    }
    frag.appendChild(_gastoRow(g));
  }
  _gastosShown = end;
  tbody.appendChild(frag);

  const resto = _gastosRows.length - _gastosShown;
  if (resto > 0) {
    const tr = document.createElement("tr");
    tr.id = "gastos-more";
    const td = document.createElement("td");
    td.colSpan = 7; td.style.textAlign = "center";
    const btn = document.createElement("button");
    btn.className = "btn";
    btn.textContent = `⬇ Mostrar ${Math.min(GASTOS_PAGE, resto)} más (${resto} restantes)`;
    btn.onclick = _renderMoreGastos;
    td.appendChild(btn); tr.appendChild(td); tbody.appendChild(tr);
    // Al acercarse al final, cargar la siguiente tanda automáticamente.
    if ("IntersectionObserver" in window) {
      _gastosMoreObs = new IntersectionObserver(es => {
        if (es.some(e => e.isIntersecting)) _renderMoreGastos();
      }, { rootMargin: "400px" });
      _gastosMoreObs.observe(tr);
    }
  }
}

// ── Dividir un movimiento en partes ───────────────────────────────────────────
// El resto no se carga: es total − partes, así la suma siempre cierra.
function _splitResumen(g) {
  if (!g.partes) return "";
  const items = g.partes.map(p =>
    `${escHtml(p.categoria)} ${_fmtMoney(p.monto, g.moneda)}${p.nota ? ` (${escHtml(p.nota)})` : ""}`);
  if (g.resto > 0.005) items.push(`resto ${_fmtMoney(g.resto, g.moneda)}`);
  return `<button type="button" class="split-resumen" title="Editar la división">✂ ${items.join(" · ")}</button>`;
}

let _split = null;   // { g, tr }

// "1.200.000,50", "1200000,5", "1.200.000" o "1200000.5" → número
function _parseMonto(v) {
  let t = String(v).replace(/[^\d.,]/g, "");
  if (t.includes(",")) t = t.replace(/\./g, "").replace(",", ".");
  else if (/^\d{1,3}(\.\d{3})+$/.test(t)) t = t.replace(/\./g, "");
  return Number(t) || 0;
}

function openSplit(g, tr) {
  _split = { g, tr };
  document.getElementById("split-desc").textContent = g.descripcion_editada || g.descripcion;
  document.getElementById("split-total").textContent = _fmtMoney(Math.abs(parseFloat(g.monto)), g.moneda);
  document.getElementById("split-cats").replaceChildren(..._catList.map(c => new Option(c, c)));
  document.getElementById("split-partes").replaceChildren();
  document.getElementById("split-resto-cat").value = tr?.querySelector(".cat-input")?.value ?? g.categoria ?? "";
  document.getElementById("split-quitar").style.display = g.partes ? "" : "none";
  (g.partes || [{}]).forEach(addSplitParte);
  _showDialog("split-modal", closeSplit);
  document.querySelector("#split-partes .split-monto")?.focus();
}

function closeSplit() {
  _hideDialog("split-modal");
  _split = null;
}

function addSplitParte(p = {}) {
  const row = document.createElement("div");
  row.className = "split-row";
  const campo = (cls, ph, val, extra = {}) => {
    const i = Object.assign(document.createElement("input"), { className: cls, placeholder: ph, value: val, autocomplete: "off" }, extra);
    i.setAttribute("aria-label", ph);
    i.addEventListener("input", _updateSplit);
    row.appendChild(i);
    return i;
  };
  campo("split-monto", "Monto", p.monto ? String(p.monto).replace(".", ",") : "", { inputMode: "decimal" });
  campo("split-cat", "Categoría", p.categoria || "").setAttribute("list", "split-cats");
  campo("split-nota", "Nota (opcional)", p.nota || "");
  const x = Object.assign(document.createElement("button"), { type: "button", className: "btn btn-sm", textContent: "✕", title: "Quitar parte" });
  x.onclick = () => { row.remove(); _updateSplit(); };
  row.appendChild(x);
  document.getElementById("split-partes").appendChild(row);
  _updateSplit();
}

function _splitPartes() {
  return [...document.querySelectorAll("#split-partes .split-row")].map(r => ({
    monto: _parseMonto(r.querySelector(".split-monto").value),
    categoria: r.querySelector(".split-cat").value.trim(),
    nota: r.querySelector(".split-nota").value.trim(),
  })).filter(p => p.monto || p.categoria || p.nota);   // filas vacías no cuentan
}

function _updateSplit() {
  if (!_split) return;
  const total = Math.abs(parseFloat(_split.g.monto));
  const partes = _splitPartes();
  const resto = Math.round((total - partes.reduce((a, p) => a + p.monto, 0)) * 100) / 100;
  const out = document.getElementById("split-resto");
  out.textContent = _fmtMoney(resto, _split.g.moneda);
  out.classList.toggle("negativo", resto < 0);
  const error = resto < 0 ? "Las partes suman más que el movimiento." : "";
  document.getElementById("split-error").textContent = error;
  const _splitMal = !!error || !partes.length || partes.some(p => !p.monto || !p.categoria);
  document.getElementById("split-save").disabled = _splitMal;
  document.getElementById("split-save-hdr").disabled = _splitMal;
}

async function saveSplit(quitar = false) {
  if (!_split) return;
  const { g, tr } = _split;
  const partes = quitar ? [] : _splitPartes();
  const restoCat = document.getElementById("split-resto-cat").value.trim();
  const res = await api(`/api/gastos/${g.id}/partes`, {
    method: "PUT",
    json: { partes, resto_categoria: restoCat },
  });
  if (!res.ok) {
    const d = await res.json().catch(() => ({}));
    document.getElementById("split-error").textContent = d.detail || "No se pudo guardar.";
    return;
  }
  closeSplit();
  showToast(quitar ? "División quitada" : "✓ Movimiento dividido", "ok", 2500);
  const filtraCat = _sinCat || _selectedCats.size;
  if (filtraCat || !tr) await loadGastos();
  else {
    // Sin filtro de categoría los totales no cambian: se redibuja solo la fila.
    Object.assign(g, { categoria: restoCat, partes: undefined, resto: undefined });
    if (partes.length) {
      g.partes = partes;
      g.resto = Math.round((Math.abs(parseFloat(g.monto)) - partes.reduce((a, p) => a + p.monto, 0)) * 100) / 100;
    }
    tr.replaceWith(_gastoRow(g));
  }
  _refrescarTrasCategorizar();
  loadHierarchy().then(loadCategorias);
}


// En celular cada movimiento es una fila de lectura: la categoría se cambia en el
// lugar y el resto se edita en un panel (tocando la fila).
const _mqCelular = window.matchMedia("(max-width: 640px)");
const _mqTablaAngosta = window.matchMedia("(max-width: 1249px)");   // Movimientos sin Fuente/Persona
const _mqSinPersona = window.matchMedia("(max-width: 1099px)");     // Movimientos sin Persona: la fila abre el panel
// Presupuesto y Categorías como lista + panel (celular e iPad): como tabla no entran
const _mqLista = window.matchMedia("(max-width: 1099px)");
_mqLista.addEventListener?.("change", () => {
  const cargado = id => document.getElementById(id)?.childElementCount > 0;
  if (cargado("categorias-managed-list")) renderCategoriasManaged();
  if (cargado("presup-table-wrap")) renderPresupuesto();
  if (cargado("presup-u-table-wrap")) renderPresupuestoUsuario();
});
// Al pasar de celular a escritorio (o al revés) se redibuja lo que cambia de forma
// (lista + panel ↔ tabla), con los datos que ya están en memoria. Solo lo ya cargado.
_mqCelular.addEventListener?.("change", () => {
  _cerrarFilaNueva();
  if (_gastosPedidos) _renderGastos();
  const cargado = id => document.getElementById(id)?.childElementCount > 0;
  if (cargado("categorias-managed-list")) renderCategoriasManaged();
  if (cargado("presup-table-wrap")) renderPresupuesto();
  if (cargado("presup-u-table-wrap")) renderPresupuestoUsuario();
});

function _fechaCorta(iso) {
  const [y, m, d] = String(iso).slice(0, 10).split("-").map(Number);
  if (!d) return String(iso || "");
  const mes = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"][m - 1];
  return `${d} ${mes}${y === new Date().getFullYear() ? "" : " " + y}`;
}

// <option> de categorías en árbol; conserva la actual aunque no esté en la lista.
function _catOptions(actual) {
  const tree = _orderedCatTree();
  const opts = [new Option("Sin categoría", "")];
  tree.forEach(t => opts.push(new Option((t.depth ? "└ " : "") + t.name, t.name)));
  if (actual && !tree.some(t => t.name === actual)) opts.push(new Option(actual, actual));
  return opts;
}

// Fila de celular: cuadrito de categoría, descripción y "categoría · cuenta",
// monto. Deslizando hacia la izquierda aparecen Categoría y Dividir; tocándola se
// abre la hoja de edición.
function _gastoRowCelular(g) {
  const tr = document.createElement("tr");
  tr.className = "gm-row";
  tr.dataset.id = g.id;
  const egreso = _isEgreso(g.monto);
  // Como en la grilla de escritorio: la cuenta va como ícono (→ ícono en transferencias).
  const sub = [g.categoria || "Sin categoría"];
  if (g.usuario) sub.push(g.usuario);
  if (!_gastosPorDia) sub.push(_fechaCorta(g.fecha));
  tr.innerHTML = `<td class="gm">
    <div class="gm-acciones">
      <button type="button" class="gm-acc gm-acc-cat" tabindex="-1">${_GLIFO_CAT}<span>Categoría</span></button>
      <button type="button" class="gm-acc gm-acc-div" tabindex="-1">${_GLIFO_DIV}<span>Dividir</span></button>
      <button type="button" class="gm-acc gm-acc-borrar" tabindex="-1">${_GLIFO_BORRAR.replace("<svg ", '<svg class="tab-glyph" ')}<span>Borrar</span></button>
    </div>
    <div class="gm-frente">
      <button type="button" class="gm-main">
        <span class="gm-txt">
          <span class="gm-desc">${escHtml(g.descripcion_editada || g.descripcion)}</span>
          <span class="gm-sub${g.categoria ? "" : " vacia"}">${_origenBadge(g.archivo_origen)}${_fuenteCelda(g)} ${sub.map(escHtml).join(" · ")}</span>
        </span>
        <span class="gm-monto ${egreso ? "egreso" : "ingreso"}">${egreso ? "" : "+"}${_fmtMoney(Math.abs(parseFloat(g.monto)), g.moneda)}</span>
      </button>
      ${_splitResumen(g)}
    </div>
  </td>`;
  tr.querySelector(".gm-frente").prepend(_catTile(g.categoria));
  tr.querySelector(".gm-acc-cat").onclick = () => { _cerrarDeslizada(); _elegirCategoria(g, tr); };
  tr.querySelector(".gm-acc-div").onclick = () => { _cerrarDeslizada(); openSplit(g, tr); };
  tr.querySelector(".gm-acc-borrar").onclick = () => { _cerrarDeslizada(); deleteGasto(g.id); };
  tr._borrar = () => deleteGasto(g.id);
  tr.querySelector(".gm-main").onclick = () => {
    if (_deslizada) { _cerrarDeslizada(); return; }
    openGastoPanel(g, tr);
  };
  const resumen = tr.querySelector(".split-resumen");
  if (resumen) resumen.onclick = () => openSplit(g, tr);
  _conMenuGasto(tr, g, () => tr.querySelector(".gm-frente"));
  return tr;
}
// Mantener apretado (táctil) o clic derecho sobre un movimiento: Editar, Cambiar
// categoría, Dividir y Borrar. Las mismas acciones de siempre, a mano.
const _GLIFO_EDITAR = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 20h4L19 9l-4-4L4 16z"/><path d="M13 7l4 4"/></svg>';
const _GLIFO_BORRAR = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v6M14 11v6"/></svg>';
function _conMenuGasto(tr, g, filaVisible) {
  tr.classList.add("con-menu");
  tr._abrirMenu = ({ x, y } = {}) => {
    _cerrarDeslizada();
    const conPuntero = x !== undefined;
    _menuContextual({
      titulo: g.descripcion_editada || g.descripcion,
      fila: conPuntero ? null : filaVisible(), x, y,
      items: [
        { label: "Editar", glyph: _GLIFO_EDITAR, onClick: () => openGastoPanel(g, tr) },
        { label: "Cambiar categoría", glyph: _GLIFO_CAT, onClick: () => _elegirCategoria(g, tr) },
        { label: "Dividir", glyph: _GLIFO_DIV, onClick: () => openSplit(g, tr) },
        "-",
        { label: "Borrar", glyph: _GLIFO_BORRAR, peligro: true, onClick: () => deleteGasto(g.id) },
      ],
    });
  };
}
const _GLIFO_CAT = '<svg class="tab-glyph" viewBox="0 0 24 24" aria-hidden="true"><path d="M3 12l9-9h7v7l-9 9z"/><circle cx="15.5" cy="8.5" r="1.3"/></svg>';
const _GLIFO_DIV = '<svg class="tab-glyph" viewBox="0 0 24 24" aria-hidden="true"><circle cx="6" cy="6" r="2.5"/><circle cx="6" cy="18" r="2.5"/><path d="M8 7.5L20 18M8 16.5L20 6"/></svg>';

// Hoja con todas las categorías (deslizar → Categoría).
function _elegirCategoria(g, tr) {
  const items = [{ label: "Sin categoría", value: "" }, ..._orderedCatTree().map(t => ({ label: (t.depth ? "└ " : "") + t.name, value: t.name }))]
    .map(o => ({
      label: o.label, active: (g.categoria || "") === o.value,
      glyph: o.value ? _catTile(o.value) : null,
      onClick: async () => {
        if (o.value === (g.categoria || "")) return;
        if (!await guardarCategoria(g.id, o.value, { previa: g.categoria || "" })) return;
        g.categoria = o.value;
        tr.replaceWith(_gastoRow(g));
      },
    }));
  _abrirHoja("hoja-categoria", g.descripcion_editada || g.descripcion, items, tr.querySelector(".gm-main"));
}

// ── Deslizar una fila (celular) ───────────────────────────────────────────────
// touch-action: pan-y en la fila deja el desplazamiento vertical al navegador;
// el horizontal lo maneja esto. Una sola fila abierta a la vez.
// Deslizar hasta el fondo (más de ⅔ del ancho) = Borrar, siempre con confirmación.
const _ANCHO_ACCIONES = 222;
let _deslizada = null, _toque = null;
function _cerrarDeslizada() {
  if (!_deslizada) return;
  _deslizada.style.transform = "";
  _deslizada.closest("tr")?.classList.remove("abierta", "hasta-fondo");
  _anchoAcciones(_deslizada, 0);
  _deslizada = null;
}
function _anchoAcciones(frente, px) {
  const acc = frente.parentElement.querySelector(".gm-acciones");
  if (acc) acc.style.width = px > _ANCHO_ACCIONES ? px + "px" : "";
}
(function _activarDeslizar() {
  const tbody = document.getElementById("gastos-body");
  if (!tbody) return;
  tbody.addEventListener("touchstart", e => {
    const frente = e.target.closest(".gm-frente");
    if (_deslizada && _deslizada !== frente && !e.target.closest(".gm-acciones")) _cerrarDeslizada();
    if (!frente || e.touches.length !== 1) { _toque = null; return; }
    const t = e.touches[0];
    _toque = { frente, x0: t.clientX, y0: t.clientY, base: frente === _deslizada ? -_ANCHO_ACCIONES : 0, horiz: null, x: 0,
               ancho: frente.offsetWidth, fondo: false };
  }, { passive: true });
  tbody.addEventListener("touchmove", e => {
    if (!_toque) return;
    const t = e.touches[0], dx = t.clientX - _toque.x0, dy = t.clientY - _toque.y0;
    if (_toque.horiz === null) {
      if (Math.abs(dx) < 8 && Math.abs(dy) < 8) return;
      _toque.horiz = Math.abs(dx) > Math.abs(dy);
      if (_toque.horiz) _toque.frente.classList.add("moviendo");
    }
    if (!_toque.horiz) return;
    _toque.x = Math.max(-_toque.ancho, Math.min(0, _toque.base + dx));
    _toque.frente.style.transform = `translateX(${_toque.x}px)`;
    _anchoAcciones(_toque.frente, -_toque.x);
    const fondo = -_toque.x > _toque.ancho * 2 / 3;
    if (fondo !== _toque.fondo) {
      _toque.fondo = fondo;
      _toque.frente.closest("tr").classList.toggle("hasta-fondo", fondo);
      if (fondo) navigator.vibrate?.(10);
    }
  }, { passive: true });
  const fin = () => {
    if (!_toque) return;
    const { frente, horiz, x, fondo, ancho } = _toque;
    _toque = null;
    frente.classList.remove("moviendo");
    if (!horiz) return;
    const tr = frente.closest("tr");
    if (fondo) {
      // Hasta el fondo: la fila se va del todo y se pide confirmación; si se cancela, vuelve.
      if (_deslizada && _deslizada !== frente) _cerrarDeslizada();
      frente.style.transform = `translateX(${-ancho}px)`;
      _anchoAcciones(frente, ancho);
      Promise.resolve(tr._borrar?.()).then(ok => {
        if (ok) return;
        tr.classList.remove("hasta-fondo", "abierta");
        frente.style.transform = "";
        _anchoAcciones(frente, 0);
        if (_deslizada === frente) _deslizada = null;
      });
    } else if (x < -_ANCHO_ACCIONES / 2) {
      _anchoAcciones(frente, 0);
      if (_deslizada && _deslizada !== frente) _cerrarDeslizada();
      frente.style.transform = `translateX(${-_ANCHO_ACCIONES}px)`;
      frente.closest("tr").classList.add("abierta");
      _deslizada = frente;
    } else if (frente === _deslizada) _cerrarDeslizada();
    else frente.style.transform = "";
    // El toque que terminó un deslizamiento no cuenta como "abrir la fila".
    frente.dataset.recienDeslizada = "1";
    setTimeout(() => delete frente.dataset.recienDeslizada, 350);
  };
  tbody.addEventListener("touchend", fin);
  tbody.addEventListener("touchcancel", fin);
  tbody.addEventListener("click", e => {
    const frente = e.target.closest(".gm-frente");
    if (frente?.dataset.recienDeslizada) { e.stopPropagation(); e.preventDefault(); }
  }, true);
})();

// ── Panel de edición (celular) ────────────────────────────────────────────────
let _panel = null;   // { g, tr }

function openGastoPanel(g, tr) {
  _panel = { g, tr };
  _modoPanel(false);
  const el = id => document.getElementById(id);
  el("gp-monto").textContent = `${_isEgreso(g.monto) ? "" : "+"}${_fmtMoney(Math.abs(parseFloat(g.monto)), g.moneda)}`;
  el("gp-desc").value = g.descripcion_editada || g.descripcion;
  el("gp-desc").placeholder = g.descripcion;
  el("gp-fecha").value = String(g.fecha).slice(0, 10);
  el("gp-persona").innerHTML = `<option value="">—</option>${_userOptsHtml(g.usuario || "")}`;
  el("gp-cat").replaceChildren(..._catOptions(g.categoria));
  el("gp-cat").value = g.categoria || "";
  el("gp-cat-lbl").textContent = g.partes ? "Categoría del resto" : "Categoría";
  const orig = el("gp-original");
  orig.textContent = g.descripcion_editada && g.descripcion_editada !== g.descripcion ? `En el resumen: ${g.descripcion}` : "";
  orig.hidden = !orig.textContent;
  // De dónde vino (en la fila es solo el ícono 🤖 🖊 📄, con la explicación en un title)
  const ao = g.archivo_origen;
  const origen = el("gp-origen");
  origen.textContent = !ao ? "" : ao === "manual" ? "Origen: 🖊 cargado a mano"
                     : ao === "scraper" ? "Origen: 🤖 scraper (día a día, período abierto)"
                     : `Origen: 📄 resumen ${ao}`;
  origen.hidden = !origen.textContent;
  _gpCatsFrecuentes(g.categoria);
  el("gp-recordar").checked = true;
  el("gp-nocuenta").checked = !!g.no_cuenta;
  const dstRow = el("gp-destino-row"), dst = el("gp-destino");
  const esTransf = g.tipo_mov === "transferencia";
  const esSalida = _isEgreso(g.monto);
  dstRow.hidden = !esTransf;
  if (esTransf) {
    el("gp-destino-lbl").textContent = esSalida ? "Destino de la transferencia" : "Origen de la transferencia";
    const acepta = c => !c.archivada && c.fuente !== g.fuente && (c.moneda === g.moneda || c.moneda === "MULTI") && (c.tipo === "manual" || (c.punta_palabras || "").trim());
    const ops = (_widgetCuentas || []).filter(acepta);
    dst.replaceChildren(new Option("Sin vincular", ""), ...ops.map(c => new Option(c.nombre || c.fuente, c.fuente)));
    const actual = g.par?.fuente || "";
    if (actual && !ops.some(c => c.fuente === actual)) dst.append(new Option(_cuentaNombre(actual) + " (resumen)", actual));
    dst.value = actual;
    dst.disabled = !!actual && !ops.some(c => c.fuente === actual);   // la otra punta viene de un resumen: no se mueve
  }
  // Lo cargado a mano no tiene resumen que lo respalde: se le puede corregir el monto.
  _panel.montoEditable = ao === "manual" && !g.partes && !g.vinculado && !g.tipo_mov;
  if (_panel.montoEditable) {
    document.querySelector("#gasto-panel .gp-importe").style.display = "";
    el("gp-moneda").parentElement.style.display = "none";
    el("gp-tipo").value = _isEgreso(g.monto) ? "egreso" : "ingreso";
    el("gp-importe").value = String(Math.abs(parseFloat(g.monto))).replace(".", ",");
  }
  _gpCatCambio();
  _showDialog("gasto-panel", closeGastoPanel);
}

// Las categorías más usadas en la lista cargada (la actual primero), para
// elegir de un toque. El selector de abajo sigue teniendo todas.
function _gpCatsFrecuentes(actual) {
  const n = new Map();
  (_gastosData || []).forEach(x => { if (x.categoria) n.set(x.categoria, (n.get(x.categoria) || 0) + 1); });
  const top = [...n.entries()].sort((a, b) => b[1] - a[1]).map(([c]) => c);
  const cats = [...new Set([actual, ...top].filter(Boolean))].slice(0, 8);
  const box = document.getElementById("gp-cats");
  box.replaceChildren(...cats.map(c => {
    const b = document.createElement("button");
    b.type = "button"; b.className = "gp-cat-btn"; b.dataset.cat = c;
    const t = document.createElement("span"); t.textContent = c;
    b.append(_catTile(c), t);
    b.onclick = () => { document.getElementById("gp-cat").value = c; _gpCatCambio(); };
    return b;
  }));
  box.hidden = !cats.length;
}
// Al cambiar la categoría: marca el botón elegido y ofrece "Recordar" (aprender
// la regla) solo si es una categoría distinta de la que tenía.
function _gpCatCambio() {
  const cat = document.getElementById("gp-cat").value;
  document.querySelectorAll("#gp-cats .gp-cat-btn").forEach(b => {
    const on = b.dataset.cat === cat;
    b.classList.toggle("active", on); b.setAttribute("aria-pressed", String(on));
  });
  const row = document.getElementById("gp-recordar-row");
  const ofrecer = !!_panel && !_panel.nuevo && !!cat && cat !== (_panel.g.categoria || "");
  row.hidden = !ofrecer;
  if (ofrecer) document.getElementById("gp-recordar-txt").textContent =
    `Recordar «${cat}» la próxima vez que aparezca este comercio`;
}
document.getElementById("gp-cat").addEventListener("change", _gpCatCambio);

// Con mouse y teclado, la categoría del panel es el mismo campo con búsqueda de la
// tabla: la lista nativa no salta a las subcategorías al tipear. El <select> queda
// oculto con el valor, que es lo que lee el resto del panel.
function _selectConBuscador(sel) {
  const inp = document.createElement("input");
  inp.type = "text"; inp.id = sel.id + "-buscar"; inp.className = "cat-input";
  inp.placeholder = "Sin categoría";
  sel.hidden = true; sel.after(inp);
  const d = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value");
  Object.defineProperty(sel, "value", {
    get: () => d.get.call(sel),
    set: v => { d.set.call(sel, v); inp.value = d.get.call(sel); inp._quitarError?.(); },
  });
  const norm = t => String(t || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().trim();
  const pasar = () => {
    const o = [...sel.options].find(o => norm(o.value) === norm(inp.value));
    if (!o || o.value === sel.value) return;
    d.set.call(sel, o.value);
    sel.dispatchEvent(new Event("change"));
  };
  inp.addEventListener("input", pasar);
  inp.addEventListener("change", pasar);
  _setupCatAC(inp, "", null, null, () => sel.value);
}
// Lo tipeado que no es ninguna categoría no se guarda: se avisa en el campo.
function _catPanelValida() {
  const inp = document.getElementById("gp-cat-buscar"), v = inp?.value.trim();
  if (!v || _catList.includes(v)) return true;
  errorCampo(inp, `«${v}» no existe. Elegila de la lista o creala en Config → Categorías.`);
  return false;
}

// iPhone/iPad: las listas largas (categoría, persona y cuenta del panel; cuentas y
// personas de Filtros) se eligen en una hoja con buscador en vez de la ruedita.
if (matchMedia("(pointer: coarse)").matches) {
  _selectComoHoja(document.getElementById("gp-cat"), { titulo: "Categoría", glyph: v => _catTile(v) });
  _selectComoHoja(document.getElementById("gp-persona"), { titulo: "Persona" });
  _selectComoHoja(document.getElementById("gp-cuenta"), { titulo: "Cuenta" });
  _selectComoHoja(document.getElementById("filter-fuente"), { titulo: "Cuentas" });
  _selectComoHoja(document.getElementById("filter-usuario"), { titulo: "Personas" });
} else _selectConBuscador(document.getElementById("gp-cat"));

function closeGastoPanel() {
  _hideDialog("gasto-panel");
  _panel = null;
}

// Un guardado a la vez: mientras viaja, los botones dicen «Guardando…» y no responden,
// y un corte de red avisa en vez de quedar mudo.
let _guardando = false;
async function _conGuardando(botones, fn) {
  if (_guardando) return;
  _guardando = true;
  const antes = [...botones].map(b => [b, b.innerHTML]);
  antes.forEach(([b]) => { b.disabled = true; if (b.textContent.trim().length > 1) b.textContent = "Guardando…"; });
  try { await fn(); }
  catch (e) {
    console.warn("guardar:", e);
    showToast("No se pudo confirmar el guardado: revisá la conexión y volvé a guardar.", "err");
  } finally {
    _guardando = false;
    antes.forEach(([b, html]) => { b.disabled = false; b.innerHTML = html; });
  }
}
// Identifica un alta: si se reintenta la misma, el servidor no la duplica.
const _claveAlta = () => `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;

function saveGastoPanel() {
  return _conGuardando(document.querySelectorAll("#gasto-panel .hdr-der, #gasto-panel .gp-footer .btn-primary"), _guardarPanel);
}

async function _guardarPanel() {
  if (!_panel || !_catPanelValida()) return;
  const panel = _panel;
  const val = id => document.getElementById(id).value.trim();
  if (_panel.nuevo) {
    const ok = await _guardarNuevo({
      clave: panel.clave, fuente: val("gp-cuenta"), fecha: val("gp-fecha"), desc: val("gp-desc"), tipo: val("gp-tipo"),
      importe: val("gp-importe"), moneda: val("gp-moneda"), categoria: val("gp-cat"), usuario: val("gp-persona"),
    }, Object.fromEntries(["cuenta:fuente", "fecha:fecha", "desc:desc", "importe:importe"].map(p => p.split(":")).map(([id, k]) => [k, document.getElementById("gp-" + id)])));
    if (ok && _panel === panel) closeGastoPanel();
    if (ok === "enviado") refreshAfterDataChange();
    return;
  }
  const { g, tr } = _panel;
  const patch = (campo, body) => api(`/api/gastos/${g.id}/${campo}`, {
    method: "PATCH",
    json: body,
  });
  const desc = val("gp-desc"), override = desc && desc !== g.descripcion ? desc : "";
  const fecha = val("gp-fecha"), persona = val("gp-persona"), cat = document.getElementById("gp-cat").value;
  const cambioFecha = !!fecha && fecha !== String(g.fecha).slice(0, 10);
  const pedidos = [];
  let cambioMonto = false;
  if (panel.montoEditable) {
    const abs = Math.abs(_parseMonto(val("gp-importe")));
    if (!(abs > 0)) return errorCampo(document.getElementById("gp-importe"), "Ingresá un monto mayor que cero.");
    const nuevo = val("gp-tipo") === "ingreso" ? -abs : abs;
    if (nuevo !== parseFloat(g.monto)) {
      const r = await api(`/api/gastos/${g.id}/monto`, { method: "PATCH", json: { monto: abs, tipo: val("gp-tipo") } });
      if (!r.ok) { const e = await r.json().catch(() => ({})); return showToast(e.detail || "No se pudo cambiar el monto.", "err"); }
      g.monto = String(nuevo);
      cambioMonto = true;
    }
  }
  if (override !== (g.descripcion_editada || "")) pedidos.push(patch("descripcion", { descripcion_editada: override }).then(r => { if (r.ok) g.descripcion_editada = override; return r.ok; }));
  if (cambioFecha) pedidos.push(patch("fecha", { fecha }).then(r => { if (r.ok) g.fecha = fecha; return r.ok; }));
  if (persona !== (g.usuario || "")) pedidos.push(patch("usuario", { usuario: persona }).then(r => { if (r.ok) g.usuario = persona; return r.ok; }));
  const oks = await Promise.all(pedidos);
  const cambioCat = cat !== (g.categoria || "");
  // Vinculado pero ya sin ser transferencia: quedó la entrada creada en la otra cuenta.
  // Guardar reenvía la categoría para que el servidor lo acomode.
  if (cambioCat || (cat && g.vinculado && !g.tipo_mov)) {
    const ok = await guardarCategoria(g.id, cat, { previa: g.categoria || "", recordar: cambioCat && !!cat && document.getElementById("gp-recordar").checked });
    if (ok) g.categoria = cat;
    oks.push(ok);
  }
  const noCuenta = document.getElementById("gp-nocuenta").checked;
  const cambioNC = noCuenta !== !!g.no_cuenta;
  if (cambioNC) {
    const r = await api(`/api/gastos/no-cuenta`, { method: "POST", json: { ids: [g.id], valor: noCuenta } });
    if (r.ok) g.no_cuenta = noCuenta ? 1 : 0;
    oks.push(r.ok);
  }
  const dstSel = document.getElementById("gp-destino");
  const cambioDst = !document.getElementById("gp-destino-row").hidden && !dstSel.disabled && dstSel.value !== (g.par?.fuente || "");
  if (cambioDst) {
    const r = await api(`/api/gastos/${g.id}/destino`, { method: "POST", json: { destino: dstSel.value } });
    if (!r.ok) { const e = await r.json().catch(() => ({})); showToast(e.detail || "No se pudo cambiar el destino.", "err"); return; }
  }
  if (oks.includes(false)) { showToast("No se pudo guardar todo.", "err"); return; }
  closeGastoPanel();
  if (cambioDst || cambioMonto) { await loadSaldos(); await loadGastos(); refreshAfterDataChange(); return; }
  if (cambioNC) { await loadGastos(); refreshAfterDataChange(); return; }   // los totales cambian
  if (!tr) { refreshAfterDataChange(); return; }   // abierto desde Hoy, sin fila de tabla
  if (cambioFecha) { refreshAfterDataChange(); return; }   // Hoy, gráficos y saldos también dependen de la fecha
  else tr.replaceWith(_gastoRow(g));
}

function splitDesdePanel() {
  const { g, tr } = _panel;
  closeGastoPanel();
  openSplit(g, tr);
}

function deleteDesdePanel() {
  const { g } = _panel;
  closeGastoPanel();
  deleteGasto(g.id);
}

// ¿Suma o resta en totales? No: transferencias, pagos de tarjeta ni lo marcado «No cuenta».
function _cuentaEnFlujo(g) { return !g.tipo_mov && !g.no_cuenta; }
const _TIPO_MOV_TXT = { transferencia: "transferencia", pago_tarjeta: "pago de tarjeta" };
// Transferencias y pagos de tarjeta: una sola fila «origen → destino», en gris y sin signo.
// «No cuenta»: fila apagada con su etiqueta.
function _decorarMov(tr, g) {
  const desc = tr.querySelector(".gm-desc, .desc-display");
  if (g.no_cuenta) {
    tr.classList.add("mov-nocuenta");
    if (desc) desc.insertAdjacentHTML("afterend", '<span class="mov-tag">no cuenta</span>');
  }
  if (g.tipo_mov) {
    tr.classList.add("mov-neutro");
    const eg = _isEgreso(g.monto);
    const sale = eg ? g.fuente : g.par?.fuente, entra = eg ? g.par?.fuente : g.fuente;
    const nom = f => f ? _cuentaNombre(f) : "¿?";
    // El origen → destino vive en los íconos de Fuente; la descripción conserva el texto del banco.
    tr.querySelectorAll(".gm-monto, .col-amount").forEach(m => {
      m.classList.remove("egreso", "ingreso");
      m.textContent = _fmtMoney(Math.abs(parseFloat(g.monto)), g.moneda);
    });
    if (!g.par) tr.classList.add("mov-sinpar");
  }
  return tr;
}
function _gastoRow(g) { return _decorarMov(_gastoRowBase(g), g); }
function _gastoRowBase(g) {
    if (_mqCelular.matches) return _gastoRowCelular(g);
    const tr = document.createElement("tr");
    const u = g.usuario || "";
    const egreso = _isEgreso(g.monto);
    const displayMonto = Math.abs(parseFloat(g.monto));
    // Escritorio: la grilla se lee, no se edita en el lugar (como en iOS). Un clic en
    // la fila o el ✎ abren el panel de edición; ✂ divide y ✕ borra.
    const [fy, fm, fd] = String(g.fecha).split("-");
    tr.dataset.id = g.id;
    tr.innerHTML = `
      <td class="col-fecha col-date">${fd}/${fm}/${fy}</td>
      <td class="desc-cell col-title"><span class="desc-display${g.descripcion_editada?" desc-overridden":""}" title="${g.descripcion_editada?"Original: "+escHtml(g.descripcion):""}">${escHtml(g.descripcion_editada||g.descripcion)}</span>${_splitResumen(g)}</td>
      <td class="col-fuente">${_fuenteCelda(g, g.archivo_origen ? _origenIcono(g.archivo_origen) : "")}</td>
      <td class="col-persona">${escHtml(u || "—")}</td>
      <td class="col-cat">
        <span class="col-cat-wrap"><span class="gm-tile-slot"></span><span class="cat-txt${g.categoria?"":" vacia"}" title="${g.partes?"Categoría del resto":g.categoria_fuente?"Fuente: "+escHtml(g.categoria_fuente):""}">${escHtml(g.categoria||"Sin categoría")}</span></span>
      </td>
      <td class="monto col-amount ${egreso?"egreso":"ingreso"}">${egreso?"":"+"}${_fmtMoney(displayMonto, g.moneda)}</td>
      <td class="col-act u-nowrap"><span class="fila-acc">
        <button type="button" class="btn btn-sm btn-action btn-split" title="Dividir en partes" aria-label="Dividir en partes">${_GLIFO_DIV}</button>
      </span></td>`;

    tr.querySelector(".gm-tile-slot").replaceWith(_catTile(g.categoria));
    tr.addEventListener("click", e => {
      if (e.target.closest("button, a, .split-resumen")) return;
      openGastoPanel(g, tr);
    });
    tr.querySelector(".btn-split").onclick = () => openSplit(g, tr);
    const resumen = tr.querySelector(".split-resumen");
    if (resumen) resumen.onclick = e => { e.stopPropagation(); openSplit(g, tr); };
    _conMenuGasto(tr, g, () => tr);

    return tr;
}

// ── Gastos-table category autocomplete ───────────────────────────────────────
// Custom floating dropdown so full category names are always readable,
// and Escape always cancels (restores the original value).
function _setupCatAC(input, origCat, saveBtn = null, gastoId = null, volver = null) {
  let acEl  = null;
  let acIdx = -1;
  // Contador en la propia función: hay llamadas al cargar, antes de cualquier `let` de acá.
  const acId = "cat-ac-" + (_setupCatAC.seq = (_setupCatAC.seq || 0) + 1);
  input.setAttribute("role", "combobox");
  input.setAttribute("aria-autocomplete", "list");
  input.setAttribute("aria-expanded", "false");
  input.setAttribute("autocomplete", "off");

  const norm = t => String(t || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().trim();
  const exacta = v => _catList.find(c => norm(c) === norm(v));

  // Marca una opción (la que eligen Enter y Tab) y la deja a la vista.
  function _marcar(i) {
    const items = acEl.querySelectorAll(".cat-ac-item");
    acIdx = i;
    items.forEach((el, j) => {
      el.classList.toggle("active", j === i);
      el.setAttribute("aria-selected", String(j === i));
    });
    if (items[i]) {
      input.setAttribute("aria-activedescendant", items[i].id);
      items[i].scrollIntoView({ block: "nearest" });
    }
  }

  function _notifyChange() {
    const changed = input.value !== origCat;
    input.classList.toggle("dirty", changed);
    if (saveBtn) saveBtn.classList.toggle("btn-dirty", changed);
  }

  // todas = recién enfocado: el árbol entero, con la categoría actual marcada.
  function _showAC(todas = false) {
    _hideAC();
    const q    = todas ? "" : norm(input.value);
    const tree = _orderedCatTree();
    let matches;
    if (!q) {
      matches = tree;
    } else {
      // Coincide si el nombre matchea, O si el nombre del parent matchea: así al
      // tipear el parent (ej. "transporte") aparecen sus subcategorías aunque no
      // recuerdes el nombre exacto. Además se conserva el parent de cualquier hijo
      // mantenido para que el árbol siga legible.
      // «combustible gas» también vale: cada palabra en la madre o en la hija.
      const keep = new Set();
      tree.forEach(t => {
        const junto = norm(`${_catParentOf[t.name] || ""} ${t.name}`);
        if (q.split(/\s+/).every(w => junto.includes(w))) {
          keep.add(t.name);
        }
      });
      tree.forEach(t => {
        if (t.depth === 1 && keep.has(t.name)) {
          const par = _catParentOf[t.name];
          if (par) keep.add(par);
        }
      });
      matches = tree.filter(t => keep.has(t.name));
    }
    if (!matches.length) return;

    acEl = document.createElement("div");
    acEl.className = "cat-ac";
    acEl.id = acId;
    acEl.setAttribute("role", "listbox");
    acEl.innerHTML = matches.map((t, i) =>
      `<div class="cat-ac-item${t.depth ? " cat-ac-child" : ""}" role="option" id="${acId}-${i}" data-i="${i}" data-val="${escHtml(t.name)}"${
        t.depth ? ' style="padding-left:1.6rem"' : ""
      }>${t.depth ? "└ " : ""}${escHtml(t.name)}</div>`
    ).join("");

    // Mismos cuadritos que la hoja de iPhone.
    acEl.querySelectorAll(".cat-ac-item").forEach(it => it.prepend(_catTile(it.dataset.val)));

    // Float below the input, wide enough to show full names
    const rect = input.getBoundingClientRect();
    acEl.style.top      = (rect.bottom + window.scrollY) + "px";
    acEl.style.left     = (rect.left   + window.scrollX) + "px";
    acEl.style.minWidth = Math.max(rect.width, 220) + "px";
    document.body.appendChild(acEl);
    acIdx = -1;
    input.setAttribute("aria-expanded", "true");
    input.setAttribute("aria-controls", acId);
    // La mejor coincidencia queda marcada: la que empieza así, después la que tiene
    // una palabra que empieza así, después la que lo contiene (no la madre que solo
    // está para que se vea el árbol).
    const nombres = matches.map(t => norm(t.name));
    let mejor = -1;
    if (q) {
      const u = q.split(/\s+/).pop();
      for (const prueba of [n => n === q, n => n === u, n => n.startsWith(u),
                            n => n.split(/\W+/).some(w => w.startsWith(u)), n => n.includes(u)]) {
        mejor = nombres.findIndex(prueba);
        if (mejor >= 0) break;
      }
      if (mejor < 0) mejor = 0;
    } else if (todas && input.value) {
      mejor = nombres.indexOf(norm(input.value));
    }
    if (mejor >= 0) _marcar(mejor);

    // Clic en la scrollbar/borde del dropdown (target === contenedor, no un item):
    // evitar que el input pierda foco, si no el blur lo cierra al arrastrar la barra.
    acEl.addEventListener("mousedown", e => {
      if (e.target === acEl) e.preventDefault();
    });

    acEl.querySelectorAll(".cat-ac-item").forEach(item => {
      item.addEventListener("mousedown", e => {
        e.preventDefault();           // keep input focused
        _elegir(item.dataset.val);
        _hideAC();
      });
    });
  }

  function _hideAC() {
    if (acEl) { acEl.remove(); acEl = null; }
    acIdx = -1;
    input.setAttribute("aria-expanded", "false");
    input.removeAttribute("aria-activedescendant");
  }

  function _elegir(valor) {
    input.value = valor;
    _notifyChange();
    input.dispatchEvent(new Event("change"));
  }
  function _elegirMarcada() {
    const item = acEl?.querySelectorAll(".cat-ac-item")[acIdx];
    if (item) _elegir(item.dataset.val);
  }

  function _highlight(delta) {
    if (!acEl) return;
    const items = acEl.querySelectorAll(".cat-ac-item");
    if (!items.length) return;
    _marcar(Math.max(0, Math.min(items.length - 1, acIdx + delta)));
  }

  // Al entrar queda todo seleccionado: lo que se tipea reemplaza. El mouseup del mismo
  // clic lo soltaba, y Safari ignora un select() hecho durante el foco.
  let recienEnfocado = false;
  input.addEventListener("focus", () => {
    recienEnfocado = true;
    input.select();
    const antes = input.value;
    setTimeout(() => {
      if (document.activeElement === input && input.value === antes) input.setSelectionRange(0, antes.length);
    });
    _showAC(true);
  });
  input.addEventListener("mouseup", e => { if (recienEnfocado) e.preventDefault(); recienEnfocado = false; });
  input.addEventListener("input", () => { _notifyChange(); _showAC(); });
  input.addEventListener("blur",  () => {
    const c = exacta(input.value);   // «farmácia» → «Farmacia»
    if (c && c !== input.value) _elegir(c);
    setTimeout(_hideAC, 160);
  });

  input.addEventListener("keydown", e => {
    if (e.key === "Escape") {
      // En un panel, sin lista abierta, Escape es del panel.
      if (volver && !acEl) return;
      e.preventDefault();
      e.stopPropagation();
      input.value = volver ? volver() : origCat;   // always undo the edit
      _notifyChange();
      _hideAC();
      if (!volver) input.blur();
    } else if (e.key === "Enter") {
      e.preventDefault();
      _elegirMarcada();
      _hideAC();
      if (gastoId !== null) saveCategoria(gastoId, saveBtn);
    } else if (e.key === "Tab") {
      _elegirMarcada();   // sin preventDefault: el foco sigue al campo siguiente
      _hideAC();
    } else if (e.key === "ArrowDown") {
      e.preventDefault();
      if (!acEl) _showAC(true);
      else _highlight(1);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      _highlight(-1);
    }
  });
}

async function _ensureRulesLoaded() {
  if (_rules.length > 0) return;
  const res  = await api(`/api/rules`);
  const data = await res.json();
  _rules = (data.reglas || []).map(r => ({
    palabras:    Array.isArray(r.palabras) ? r.palabras.map(String) : _patternToWords(r.patron || ""),
    patron:      r.patron || null,
    categoria:   r.categoria || "",
    especial:    !!r.especial,
    solo_egresos: !!r.solo_egresos,
    fuentes:     Array.isArray(r.fuentes) ? r.fuentes : [],
  }));
}

async function _moveKeywordBetweenRules(keyword, fromCat, toCat) {
  const fromRule = _rules.find(r => r.categoria === fromCat);
  if (fromRule) {
    fromRule.palabras = fromRule.palabras.filter(p => p.toLowerCase() !== keyword.toLowerCase());
  }
  let toRule = _rules.find(r => r.categoria === toCat);
  if (!toRule) {
    toRule = {palabras: [], categoria: toCat, especial: false, solo_egresos: false, fuentes: []};
    _rules.push(toRule);
  }
  if (!toRule.palabras.some(p => p.toLowerCase() === keyword.toLowerCase())) {
    toRule.palabras.push(keyword);
  }
  const reglas = _rules
    .filter(r => r.palabras.length > 0 && r.categoria.trim())
    .map(r => ({palabras: r.palabras, categoria: r.categoria, especial: !!r.especial, solo_egresos: r.solo_egresos || null, fuentes: r.fuentes || []}));
  const res = await api(`/api/rules`, {
    method: "PUT",
    json: {reglas},
  });
  if (res.ok) {
    showToast(`✓ "${keyword}" movido de "${fromCat}" a "${toCat}"`, "ok", 2500);
    _fetchRules();
  } else {
    showToast("Error al mover keyword", "err", 0);
  }
}

async function saveCategoria(id, btn) {
  const input = document.querySelector(`.cat-input[data-id="${id}"]`);
  const val   = input.value.trim();
  // No crear categorías nuevas desde la grilla: el valor debe estar vacío
  // (limpiar) o coincidir con una categoría existente.
  if (val && !_catList.includes(val)) {
    errorCampo(input, `«${val}» no existe. Elegila de la lista o creala en Config → Categorías.`);
    return;
  }
  const ok = await guardarCategoria(id, input.value);
  if (ok) {
    input.classList.remove("dirty"); btn.classList.remove("btn-dirty");
    input.title = input.value.trim() ? "Fuente: manual" : "";
    input.parentElement.querySelector(".cat-tile")?.replaceWith(_catTile(input.value.trim()));
    const g = _gastosData.find(x => x.id === id); if (g) g.categoria = input.value.trim();
  }
  btn.textContent = ok ? "✓" : "✗";
  setTimeout(() => btn.textContent = "✓", 1500);
}

// Después de categorizar (uno o varios movimientos): lo que depende de la categoría
// fuera de la tabla. Hoy incluido: el presupuesto, el día y «Para categorizar».
// No recarga la tabla (quien llama decide; ver refreshAfterDataChange).
function _refrescarTrasCategorizar() {
  loadMonthlyChart(); loadCharts(); loadBudgetChart();
  loadHoy(); loadAyer(); loadHoyCategorizar();
}

// Guarda la categoría, refresca gráficos y ofrece aprender la regla.
// opts.recordar: true = aprender la regla sin preguntar; false = no proponerla;
// sin indicar = preguntar (aviso con el keyword editable).
async function guardarCategoria(id, categoria, opts = {}) {
  const g0 = _gastosData.find(x => x.id === id);
  const previa = opts.previa ?? (g0 ? g0.categoria || "" : undefined);
  const res = await api(`/api/gastos/${id}/categoria`, {
    method:"PATCH",
    json: {categoria},
  });
  if (res.ok) {
    // Gráficos y Hoy: NO loadGastos (perdería ediciones en curso de otras filas).
    _refrescarTrasCategorizar();
    const data = await res.json();
    if (data.punta_borrada) {   // dejó de ser transferencia: cambió otra cuenta
      showToast(`Se quitó la entrada que había en ${data.punta_borrada}`, "ok", 4000);
      loadSaldos(); loadGastos();
    }
    // Deshacer vuelve a la categoría anterior (no si además se tocó otra cuenta).
    const deshacer = previa === undefined || previa === categoria || data.punta_borrada ? [] : [{ label: "Deshacer", onClick: async () => {
      const r = await api(`/api/gastos/${id}/categoria`, { method: "PATCH", json: { categoria: previa || "" } });
      if (r.ok) refreshAfterDataChange(); else showToast("No se pudo deshacer.", "err");
    } }];
    const aviso = (texto, mas = []) => showToast(texto, "ok", 4000, { acciones: [...deshacer, ...mas] });
    if (!data.punta_borrada) aviso(data.categoria ? `Categoría: ${data.categoria}` : "Sin categoría");
    if (data.sugerencia_keyword && data.categoria && opts.recordar !== false) {
      const kw      = data.sugerencia_keyword.split(/\s+/).slice(0, 3).join(" ").toLowerCase();
      const kwWords = kw.split(/\s+/);
      await _ensureRulesLoaded();

      // Check if any word in the suggestion matches a keyword in any existing rule
      let conflictKeyword = null, conflictRule = null, alreadyInTarget = false;
      for (const rule of _rules) {
        for (const p of rule.palabras) {
          if (kwWords.includes(p.toLowerCase())) {
            if (rule.categoria === data.categoria) { alreadyInTarget = true; }
            else if (!conflictRule)               { conflictKeyword = p; conflictRule = rule; }
          }
        }
      }

      if (alreadyInTarget) {
        aviso(`Categoría: ${data.categoria} · ya la recordaba`);
      } else if (conflictRule) {
        showConfirm(
          `¿Mover "${conflictKeyword}" a "${data.categoria}"?`,
          () => _moveKeywordBetweenRules(conflictKeyword, conflictRule.categoria, data.categoria),
          { mensaje: `Ya está en la categoría "${conflictRule.categoria}".`, confirmLabel: "↪ Mover" }
        );
      } else {
        const aprender = async kw2 => {
          const lr = await api(`/api/rules/learn`, {
            method: "POST",
            json: {keyword: kw2, categoria: data.categoria},
          });
          const ld = await lr.json().catch(() => ({}));
          const n = ld.categorizados || 0;
          aviso(`Recordado «${kw2}» en ${data.categoria}` +
                (n ? ` · ${n} sin categoría actualizados` : ""));
          _fetchRules();
          if (n) { try { loadGastos(); } catch (_) {} _refrescarTrasCategorizar(); }
        };
        if (opts.recordar === true) await aprender(kw);
        else if (!data.punta_borrada) aviso(`Categoría: ${data.categoria}`,
          [{ label: "Recordar…", onClick: () => showLearnPrompt(kw, data.categoria, aprender) }]);
      }
    }
  }
  return res.ok;
}

async function saveFecha(id, input) {
  const res = await api(`/api/gastos/${id}/fecha`, {
    method:"PATCH",
    json: {fecha: input.value},
  });
  if (res.ok) {
    input.classList.remove("dirty");
    showToast("Fecha actualizada.", "ok", 1500);
    refreshAfterDataChange();   // la fila cambia de día/grupo, y Hoy, gráficos y saldos dependen de la fecha
  } else {
    showToast("Error al guardar fecha.", "err");
  }
}

async function saveUsuario(id, sel) {
  await api(`/api/gastos/${id}/usuario`, {
    method:"PATCH",
    json: {usuario: sel.value},
  });
}

function _renderDescCell(cell, original, edited) {
  cell.dataset.edited = edited || "";
  const display  = edited || original;
  const hasEdit  = !!edited;
  cell.innerHTML = `<span class="desc-display${hasEdit?" desc-overridden":""}" title="${hasEdit?"Original: "+escHtml(original):"Click para editar descripción"}">${escHtml(display)}</span>${hasEdit?'<span class="desc-edit-mark" title="Descripción editada — click para modificar">✏</span>':""}`;
  if (cell._division) cell.appendChild(cell._division);
  cell.onclick   = () => _editDescripcion(cell, parseInt(cell.dataset.id));
}

function _editDescripcion(cell, gastoId) {
  cell.onclick = null;
  const original = cell.dataset.original;
  const edited   = cell.dataset.edited;
  const current  = edited || original;

  cell._division = cell.querySelector(".split-resumen");
  cell.innerHTML = "";

  const inp = document.createElement("input");
  inp.type        = "text";
  inp.className   = "desc-input";
  inp.value       = current;
  inp.placeholder = original;
  inp.title       = "Vaciar y confirmar restaura el texto original";

  const saveBtn   = document.createElement("button");
  saveBtn.className   = "btn btn-sm btn-action";
  saveBtn.textContent = "💾";

  const cancelBtn = document.createElement("button");
  cancelBtn.className   = "btn btn-sm btn-action";
  cancelBtn.textContent = "✕";
  cancelBtn.title       = "Cancelar (sin guardar)";

  cell.appendChild(inp);
  cell.appendChild(saveBtn);
  cell.appendChild(cancelBtn);
  inp.focus();
  inp.select();

  cancelBtn.onclick = e => { e.stopPropagation(); _renderDescCell(cell, original, edited); };
  saveBtn.onclick   = e => { e.stopPropagation(); _saveDescripcion(cell, gastoId, inp.value.trim(), original); };
  inp.addEventListener("keydown", e => {
    if (e.key === "Enter")  { e.preventDefault(); _saveDescripcion(cell, gastoId, inp.value.trim(), original); }
    if (e.key === "Escape") { e.preventDefault(); _renderDescCell(cell, original, edited); }
  });
}

async function _saveDescripcion(cell, gastoId, newValue, original) {
  // Empty or identical to original → clear override (NULL in DB)
  const override = (newValue && newValue !== original) ? newValue : "";
  const res = await api(`/api/gastos/${gastoId}/descripcion`, {
    method:"PATCH",
    json: {descripcion_editada: override},
  });
  if (res.ok) {
    _renderDescCell(cell, original, override);
    showToast(override ? "✓ Descripción editada" : "✓ Descripción restaurada al original", "ok", 1800);
  } else {
    showToast("Error al guardar descripción", "err");
    _renderDescCell(cell, original, cell.dataset.edited);
  }
}

["filter-fuente","filter-usuario","filter-mes","filter-moneda","filter-import"].forEach(id =>
  document.getElementById(id).addEventListener("change", function() { this.blur(); loadGastos(); }));
document.getElementById("filter-tipo").addEventListener("change", function() { this.blur(); _renderGastos(); });
document.getElementById("filter-desc").addEventListener("input", () => _renderGastos());
document.getElementById("btn-load").addEventListener("click", loadGastos);
// Export vive en Config → Datos: baja SIEMPRE todos los gastos (sin filtros).
document.getElementById("btn-export").addEventListener("click", () =>
  window.open(`${BASE}/api/gastos/export`, "_blank"));

// Mobile sort bar (the thead is hidden in card mode, so sorting lives here)
document.getElementById("gastos-sort-sel")?.addEventListener("change", function () {
  _gastosSort.col = this.value;
  _gastosSort.dir = this.value === "monto" ? -1 : 1;   // amounts default to descending
  _renderGastos();
});
document.getElementById("gastos-sort-dir")?.addEventListener("click", () => {
  if (!_gastosSort.col) _gastosSort.col = document.getElementById("gastos-sort-sel").value;
  _gastosSort.dir *= -1;
  _renderGastos();
});

// La primera carga la agenda _populateMonthFilter (vía loadMonthlyChart) con
// _precargarGastos(), cuando el filtro de mes ya está seteado.

// ── Nuevo movimiento manual (desde Gastos) ────────────────────────────────────
// Se carga donde se editan los gastos: en celular, en el mismo panel; en
// escritorio, como primera fila de la tabla.
let _nuevoRow = null;   // fila en carga (sobrevive a los re-render de la tabla)

const _hoyLocal = () => new Date().toLocaleDateString("sv");   // YYYY-MM-DD, hora local

async function _traerCuentasManuales() {
  const [cuentas, cfg] = await Promise.all([
    api(`/api/cuentas`).then(r => r.json()),
    api(`/api/config/efectivo`).then(r => r.json()).catch(() => ({})),
  ]);
  const manuales = cuentas.filter(c => c.tipo === "manual" && !c.archivada);
  // Cuenta de efectivo por moneda (la de Config, o la única que haya).
  manuales.efectivo = { ARS: cfg.efectivo_efectivo_ars || "", USD: cfg.efectivo_efectivo_usd || "" };
  return manuales;
}

function _llenarCuentas(sel, selMoneda, cuentas) {
  sel.innerHTML = `<option value="">— Cuenta manual —</option>` +
    cuentas.map(c => `<option value="${escHtml(c.fuente)}" data-moneda="${escHtml(c.moneda)}">${escHtml(c.nombre)}</option>`).join("");
  sel.onchange = () => {
    const moneda = sel.options[sel.selectedIndex]?.dataset.moneda;
    if (moneda && moneda !== "MULTI") selMoneda.value = moneda;
  };
  // Preseleccionada la de efectivo; al cambiar de moneda la sigue, salvo que se
  // haya elegido otra cuenta.
  const efectivo = cuentas.efectivo || {};
  const tiene = f => !!f && cuentas.some(c => c.fuente === f);
  selMoneda.onchange = () => {
    const eraEfectivo = Object.values(efectivo).includes(sel.value);
    if (eraEfectivo && tiene(efectivo[selMoneda.value])) sel.value = efectivo[selMoneda.value];
  };
  const inicial = cuentas.length === 1 ? cuentas[0].fuente : efectivo[selMoneda.value];
  if (tiene(inicial)) { sel.value = inicial; sel.onchange(); }
}

// Devuelve "enviado", "pendiente" (quedó en este equipo) o false.
async function _guardarNuevo({ clave, fuente, fecha, desc, tipo, importe, moneda, categoria, usuario }, campos = {}) {
  const abs = Math.abs(_parseMonto(importe));
  const mal = !fuente ? [campos.fuente, "Elegí una cuenta."]
    : !fecha ? [campos.fecha, "Elegí la fecha."]
    : !desc ? [campos.desc, "Escribí una descripción."]
    : !(abs > 0) ? [campos.importe, "Ingresá un monto mayor que cero."] : null;
  if (mal) { errorCampo(...mal); return false; }
  // positivo = egreso, negativo = ingreso
  const alta = { fuente, datos: { clave, fecha, descripcion: desc, monto: tipo === "egreso" ? abs : -abs, moneda,
                                  categoria: categoria || null, usuario: usuario || null } };
  const r = await _enviarAlta(alta);
  if (r === "ok") { showToast("Movimiento guardado.", "ok", 1800); return "enviado"; }
  if (r === "rechazado") { showToast("Error al guardar.", "err"); return false; }
  const cola = _leerCola().filter(x => x.datos.clave !== clave);
  if (!_escribirCola([...cola, alta])) { showToast("Sin conexión y no se pudo guardar en este equipo.", "err"); return false; }
  showToast("Sin conexión: queda pendiente y se envía solo.", "warn", 4500);
  return "pendiente";
}

// ── Altas sin conexión ──────────────────────────────────────────────────────
// Lo que no llegó al servidor queda en este equipo y se reenvía con la app abierta.
// La clave de cada alta evita que se duplique si en realidad había llegado.
const _COLA = `altas-pendientes:${window.USER_KEY || ""}`;
function _leerCola() {
  try { return JSON.parse(localStorage.getItem(_COLA) || "[]"); } catch { return []; }
}
function _escribirCola(cola) {
  try { localStorage.setItem(_COLA, JSON.stringify(cola)); } catch { return false; }
  _pintarPendientes();
  return true;
}
// "ok" · "rechazado" (el servidor no lo acepta) · "despues" (sin red, sesión vencida, caído)
async function _enviarAlta({ fuente, datos }) {
  try {
    const res = await api(`/api/cuentas/${encodeURIComponent(fuente)}/movimientos`,
      { method: "POST", json: datos, signal: AbortSignal.timeout(20000) });
    if (res.ok) return (await res.json()).ok ? "ok" : "despues";
    return [400, 404, 422].includes(res.status) ? "rechazado" : "despues";
  } catch (_) { return "despues"; }
}
let _enviandoCola = false;
async function _enviarPendientes() {
  if (_enviandoCola) return;
  _enviandoCola = true;
  let enviados = 0;
  try {
    for (const alta of _leerCola().filter(x => !x.rechazado)) {
      const r = await _enviarAlta(alta);
      if (r === "despues") break;
      // Se relee: mientras viajaba pudo cargarse o descartarse otro.
      const cola = _leerCola(), i = cola.findIndex(x => x.datos.clave === alta.datos.clave);
      if (i < 0) continue;
      if (r === "ok") { cola.splice(i, 1); enviados++; } else cola[i].rechazado = true;
      _escribirCola(cola);
    }
  } finally { _enviandoCola = false; }
  if (!enviados) return;
  showToast(enviados === 1 ? "Se envió el movimiento pendiente." : `Se enviaron ${enviados} movimientos pendientes.`, "ok");
  refreshAfterDataChange();
}
function _pintarPendientes() {
  const caja = document.getElementById("pendientes-envio");
  if (!caja) return;
  const cola = _leerCola();
  caja.hidden = !cola.length;
  caja.replaceChildren(...cola.map(({ datos, rechazado }) => {
    const fila = document.createElement("div");
    fila.className = "pendiente-fila";
    fila.innerHTML = `<span class="pendiente-desc">${escHtml(datos.descripcion)}<small>${_fmtDMY(datos.fecha)}</small></span>
      <span class="estado-chip ${rechazado ? "estado-vencido" : "estado-pend"}">${rechazado ? "Rechazado" : "Pendiente"}</span>
      <span class="pendiente-monto">${datos.monto < 0 ? "+" : ""}${_fmtMoney(Math.abs(datos.monto), datos.moneda)}</span>
      <button type="button" class="btn btn-sm" aria-label="Descartar">🗑</button>`;
    fila.querySelector("button").onclick = async () => {
      if (!await askConfirm(`«${datos.descripcion}» todavía no se envió y se va a perder.`,
        { title: "¿Descartar el movimiento?", confirmLabel: "Descartar", cancelLabel: "Cancelar" })) return;
      _escribirCola(_leerCola().filter(x => x.datos.clave !== datos.clave));
    };
    return fila;
  }));
}
window.addEventListener("online", _enviarPendientes);
document.addEventListener("visibilitychange", () => { if (!document.hidden) _enviarPendientes(); });
setInterval(() => { if (!document.hidden && _leerCola().length) _enviarPendientes(); }, 30000);

function _cerrarFilaNueva() {
  _nuevoRow?.remove();
  _nuevoRow = null;
}

function _abrirFilaNueva(cuentas) {
  const tr = document.createElement("tr");
  tr.className = "fila-nueva";
  const clave = _claveAlta();
  tr.innerHTML = `
    <td class="col-date"><input class="fecha-input" type="date" aria-label="Fecha" value="${_hoyLocal()}"></td>
    <td><input class="nv-desc" type="text" aria-label="Descripción" placeholder="Descripción"></td>
    <td><select class="nv-cuenta" aria-label="Cuenta"></select></td>
    <td class="col-persona"><select class="nv-persona" aria-label="Persona"><option value="">—</option>${_userOptsHtml("")}</select></td>
    <td><input class="cat-input" type="text" aria-label="Categoría" placeholder="Categoría" autocomplete="off"></td>
    <td class="col-num"><span class="nv-importe">
      <select class="nv-tipo" aria-label="Egreso o ingreso"><option value="egreso">−</option><option value="ingreso">+</option></select>
      <input class="nv-monto" type="text" inputmode="decimal" aria-label="Monto" placeholder="Monto">
      <select class="nv-moneda" aria-label="Moneda"><option value="ARS">ARS</option><option value="USD">USD</option></select>
    </span></td>
    <td class="col-actions">
      <button type="button" class="btn btn-sm btn-action nv-ok" title="Guardar">✓</button>
      <button type="button" class="btn btn-sm btn-action nv-no" title="Cancelar">✕</button>
    </td>`;
  const q = c => tr.querySelector(c);
  _llenarCuentas(q(".nv-cuenta"), q(".nv-moneda"), cuentas);
  _setupCatAC(q(".cat-input"), "");
  const guardar = () => _conGuardando([q(".nv-ok")], async () => {
    const ok = await _guardarNuevo({
      clave, fuente: q(".nv-cuenta").value, fecha: q(".fecha-input").value, desc: q(".nv-desc").value.trim(),
      tipo: q(".nv-tipo").value, importe: q(".nv-monto").value, moneda: q(".nv-moneda").value,
      categoria: q(".cat-input").value.trim(), usuario: q(".nv-persona").value,
    }, { fuente: q(".nv-cuenta"), fecha: q(".fecha-input"), desc: q(".nv-desc"), importe: q(".nv-monto") });
    if (ok && _nuevoRow === tr) _cerrarFilaNueva();
    if (ok === "enviado") refreshAfterDataChange();
  });
  q(".nv-ok").onclick = guardar;
  q(".nv-no").onclick = _cerrarFilaNueva;
  tr.addEventListener("keydown", e => {
    if (e.defaultPrevented) return;   // Enter/Escape ya usados por la lista de categorías
    if (e.key === "Enter" && e.target.tagName === "INPUT") { e.preventDefault(); guardar(); }
    if (e.key === "Escape") _cerrarFilaNueva();
  });
  _nuevoRow = tr;
  document.getElementById("gastos-body").prepend(tr);
  tr.scrollIntoView({ block: "nearest" });
  q(".nv-desc").focus();
}

function _modoPanel(nuevo) {
  document.querySelectorAll("#gasto-panel .gp-solo-nuevo").forEach(e => e.style.display = nuevo ? "" : "none");
  document.querySelectorAll("#gasto-panel .gp-solo-editar").forEach(e => e.style.display = nuevo ? "none" : "");
}

function _abrirPanelNuevo(cuentas) {
  _panel = { nuevo: true, clave: _claveAlta() };
  const el = id => document.getElementById(id);
  _modoPanel(true);
  el("gp-moneda").parentElement.style.display = "";
  el("gp-monto").textContent = "Nuevo movimiento";
  el("gp-desc").value = ""; el("gp-desc").placeholder = "";
  el("gp-importe").value = ""; el("gp-tipo").value = "egreso"; el("gp-moneda").value = "ARS";
  el("gp-fecha").value = _hoyLocal();
  el("gp-persona").innerHTML = `<option value="">—</option>${_userOptsHtml("")}`;
  el("gp-cat").replaceChildren(..._catOptions(""));
  el("gp-cat").value = "";
  el("gp-cat-lbl").textContent = "Categoría";
  _llenarCuentas(el("gp-cuenta"), el("gp-moneda"), cuentas);
  _gpCatCambio();
  _showDialog("gasto-panel", closeGastoPanel);
}

// Hoy (escritorio): "+ Movimiento" abre el panel de alta ahí mismo, sin ir a
// Movimientos; al guardar, refreshAfterDataChange actualiza Hoy (ver DESIGN.md
// "Alta y edición": en Hoy no hay tabla donde poner la fila).
document.getElementById("hoy-nuevo").addEventListener("click", async () => {
  const cuentas = await _traerCuentasManuales();
  if (!cuentas.length) { showToast("Primero creá una cuenta manual en Config → Cuentas.", "err"); return; }
  _abrirPanelNuevo(cuentas);
});

document.getElementById("btn-new-mov").addEventListener("click", async () => {
  if (_nuevoRow) { _nuevoRow.querySelector(".nv-desc").focus(); return; }
  const cuentas = await _traerCuentasManuales();
  if (!cuentas.length) { showToast("Primero creá una cuenta manual en Config → Cuentas.", "err"); return; }
  // La fila en línea necesita las columnas Cuenta y Persona, que se esconden por
  // debajo de 1250px (ver style.css): ahí se usa el panel, como en el celular.
  if (_mqCelular.matches || _mqTablaAngosta.matches) _abrirPanelNuevo(cuentas);
  else _abrirFilaNueva(cuentas);
});

// ── Transfer workspace ─────────────────────────────────────────────────────────
let _twData      = null;
let _twSelA      = null;          // selected egreso (full object), or null
let _twQueue     = [];            // [{out: {...}, in: {...}}]
let _twQueuedIds = new Set();     // IDs already in the queue
let _twSort = {col: "monto", dir: -1};

function _twSortItems(items) {
  return [...items].sort(_cmpBy(_twSort.col, _twSort.dir,
    (r, c) => c === "monto" ? Math.abs(parseFloat(r.monto)) : (r[c] || "")));
}

function _twUpdateSortIndicators() {
  const labels = { fecha: 'Fecha', descripcion: 'Descripción', monto: 'Monto' };
  document.querySelectorAll('.tw-sh[data-twsort]').forEach(el => {
    const field    = el.dataset.twsort;
    const arrow = _sortArrow(_twSort, field);
    el.classList.toggle('active', !!arrow);
    el.textContent = labels[field] + (arrow ? ' ' + arrow : '');
  });
}

async function loadTransferWorkspace() {
  // Extracciones, pares y pares creados son pedidos chicos y no dependen del workspace
  // (que es grande): salen en paralelo para no esperarlo.
  loadTwExtracciones();
  loadTwPuntas();
  loadTwHechas();
  const res = await api(`/api/gastos/transfer-workspace`);
  if (!res.ok) { showToast("Error al cargar workspace", "err"); return; }
  _twData = await res.json();
  _twSelA = null;
  _twQueue = [];
  _twQueuedIds = new Set();
  _twCardQueue = [];
  _twCardQueuedIds = new Set();
  document.getElementById("tw-selection-bar").style.display = "none";
  renderTwCardSuggestions();
  renderTwSuggestions();
  renderTwCandidates();
  renderTwQueue();
  renderTwExisting();
  renderTwIgnored();
}

// Card payment queue (separate from transfer queue — different category)
let _twCardQueue  = [];
let _twCardQueuedIds = new Set();

function _twFuenteLabel(f) {
  return _cuentaShortName(f);
}

function _twSugPairSide(g, amtSign, amtCls) {
  const amt = _fmtNum2(Math.abs(parseFloat(g.monto)));
  return `<div class="tw-pair-side">` +
    `<span class="tw-item-date">${_fmtDMY(g.fecha)}</span>` +
    `${_fuenteBadge(g.fuente)}` +
    `<span class="tw-item-desc">${escHtml((g.descripcion || "").slice(0, 28))}</span>` +
    `<span class="tw-item-amount ${amtCls}">${amtSign}${amt}</span>` +
    `</div>`;
}

// ── Card payment suggestions ───────────────────────────────────────────────────
function renderTwCardSuggestions() {
  const sugs = (_twData.card_suggestions || []);
  const sec  = document.getElementById("tw-card-section");
  const list = document.getElementById("tw-card-list");
  document.getElementById("tw-card-count").textContent = sugs.length ? `(${sugs.length})` : "";
  if (!sugs.length) { sec.style.display = "none"; return; }
  sec.style.display = "";
  const eMap = Object.fromEntries((_twData.egresos || []).map(e => [e.id, e]));
  const iMap = Object.fromEntries((_twData.cc_ingresos || []).map(i => [i.id, i]));
  list.innerHTML = "";
  sugs.forEach(([outId, inId], idx) => {
    const out = eMap[outId], inp = iMap[inId];
    if (!out || !inp) return;
    const row = document.createElement("div");
    row.className = "tw-pair-row tw-sug-row tw-card-row";
    row.innerHTML =
      _twSugPairSide(out, "−", "tw-amt-egreso") +
      `<span class="tw-pair-arrow">→</span>` +
      _twSugPairSide(inp, "+", "tw-amt-ingreso");
    const btnPar = document.createElement("button");
    btnPar.className = "btn btn-sm tw-sug-btn-pair";
    btnPar.textContent = "Parear";
    btnPar.onclick = () => twPairCardSuggestion(idx);
    const btnIgn = document.createElement("button");
    btnIgn.className = "btn btn-sm tw-sug-btn-ign";
    btnIgn.textContent = "Ignorar";
    btnIgn.onclick = () => twIgnoreCardSuggestion(idx);
    row.appendChild(btnPar);
    row.appendChild(btnIgn);
    list.appendChild(row);
  });
}

function twPairCardSuggestion(idx) {
  const [outId, inId] = _twData.card_suggestions[idx];
  const out = (_twData.egresos || []).find(e => e.id === outId);
  const inp = (_twData.cc_ingresos || []).find(i => i.id === inId);
  if (!out || !inp || _twCardQueuedIds.has(outId) || _twCardQueuedIds.has(inId)) return;
  _twCardQueue.push({ out, in: inp });
  _twCardQueuedIds.add(outId);
  _twCardQueuedIds.add(inId);
  _twData.card_suggestions.splice(idx, 1);
  renderTwCardSuggestions();
  renderTwCardQueue();
}

async function twIgnoreCardSuggestion(idx) {
  const [outId, inId] = _twData.card_suggestions[idx];
  const res = await api(`/api/gastos/ignore-transfer`, {
    method: "POST",
    json: { id_out: outId, id_in: inId },
  });
  if (!res.ok) { showToast("Error al ignorar", "err"); return; }
  _twData.card_suggestions.splice(idx, 1);
  renderTwCardSuggestions();
}

function twCardPairAll() {
  const eMap = Object.fromEntries((_twData.egresos || []).map(e => [e.id, e]));
  const iMap = Object.fromEntries((_twData.cc_ingresos || []).map(i => [i.id, i]));
  let added = 0;
  for (const [outId, inId] of [...(_twData.card_suggestions || [])]) {
    if (_twCardQueuedIds.has(outId) || _twCardQueuedIds.has(inId)) continue;
    const out = eMap[outId], inp = iMap[inId];
    if (!out || !inp) continue;
    _twCardQueue.push({ out, in: inp });
    _twCardQueuedIds.add(outId);
    _twCardQueuedIds.add(inId);
    added++;
  }
  if (!added) { showToast("Todas las sugerencias ya están en cola", "info"); return; }
  _twData.card_suggestions = [];
  renderTwCardSuggestions();
  renderTwCardQueue();
  showToast(`${added} pago${added !== 1 ? "s" : ""} agregado${added !== 1 ? "s" : ""} a la cola`, "ok");
}

function renderTwCardQueue() {
  // Re-use tw-queue-section but add a section for card payments if needed
  // For simplicity: fold card payments into the main queue section with a label
  // (both queues are confirmed together via their respective endpoints)
  // Show count in the confirm button
  const totalQ = _twQueue.length + _twCardQueue.length;
  const section = document.getElementById("tw-queue-section");
  if (!totalQ) { section.style.display = "none"; return; }
  section.style.display = "";
  document.getElementById("btn-tw-confirm").textContent =
    `Confirmar ${totalQ} par${totalQ !== 1 ? "es" : ""}` +
    (_twCardQueue.length ? ` (${_twCardQueue.length} pagos tarjeta)` : "");
}

async function twConfirmCardPayments() {
  if (!_twCardQueue.length) return;
  const pairs = _twCardQueue.map(p => [p.out.id, p.in.id]);
  const res = await api(`/api/gastos/mark-card-payments`, {
    method: "POST",
    json: { pairs },
  });
  if (!res.ok) { showToast("Error al guardar pagos", "err"); return; }
  return res.json();
}

// ── Transfer suggestions ───────────────────────────────────────────────────────
function renderTwSuggestions() {
  const sugs = _twData.suggestions;
  const sec  = document.getElementById("tw-sug-section");
  const list = document.getElementById("tw-sug-list");
  document.getElementById("tw-sug-count").textContent = sugs.length ? `(${sugs.length})` : "";

  if (!sugs.length) { sec.style.display = "none"; return; }
  sec.style.display = "";

  const eMap = Object.fromEntries(_twData.egresos.map(e => [e.id, e]));
  const iMap = Object.fromEntries(_twData.ingresos.map(i => [i.id, i]));

  list.innerHTML = "";
  sugs.forEach(([outId, inId], idx) => {
    const out = eMap[outId], inp = iMap[inId];
    if (!out || !inp) return;
    const row = document.createElement("div");
    row.className = "tw-pair-row tw-sug-row";
    row.innerHTML =
      _twSugPairSide(out, "−", "tw-amt-egreso") +
      `<span class="tw-pair-arrow">⇄</span>` +
      _twSugPairSide(inp, "+", "tw-amt-ingreso");
    const btnPar = document.createElement("button");
    btnPar.className = "btn btn-sm tw-sug-btn-pair";
    btnPar.textContent = "Parear";
    btnPar.onclick = () => twPairSuggestion(idx);
    const btnIgn = document.createElement("button");
    btnIgn.className = "btn btn-sm tw-sug-btn-ign";
    btnIgn.textContent = "Ignorar";
    btnIgn.onclick = () => twIgnoreSuggestion(idx);
    row.appendChild(btnPar);
    row.appendChild(btnIgn);
    list.appendChild(row);
  });
}

function twPairSuggestion(idx) {
  const [outId, inId] = _twData.suggestions[idx];
  const out = _twData.egresos.find(e => e.id === outId);
  const inp = _twData.ingresos.find(i => i.id === inId);
  if (!out || !inp || _twQueuedIds.has(outId) || _twQueuedIds.has(inId)) return;
  _twQueue.push({ out, in: inp });
  _twQueuedIds.add(outId);
  _twQueuedIds.add(inId);
  _twData.suggestions.splice(idx, 1);
  renderTwSuggestions();
  renderTwCandidates();
  renderTwQueue();
}

async function twIgnoreSuggestion(idx) {
  const [outId, inId] = _twData.suggestions[idx];
  const res = await api(`/api/gastos/ignore-transfer`, {
    method: "POST",
    json: { id_out: outId, id_in: inId },
  });
  if (!res.ok) { showToast("Error al ignorar", "err"); return; }
  _twData.suggestions.splice(idx, 1);
  // Add to local ignored list for immediate UI update
  const eMap = Object.fromEntries(_twData.egresos.map(e => [e.id, e]));
  const iMap = Object.fromEntries(_twData.ingresos.map(i => [i.id, i]));
  const out = eMap[outId], inp = iMap[inId];
  if (out && inp) {
    _twData.ignored.push({
      id_out: outId, id_in: inId,
      fecha_out: out.fecha, desc_out: out.descripcion,
      monto_out: out.monto, fuente_out: out.fuente,
      fecha_in: inp.fecha,  desc_in: inp.descripcion,
      monto_in: inp.monto,  fuente_in: inp.fuente,
    });
  }
  renderTwSuggestions();
  renderTwCandidates();
  renderTwIgnored();
}

function twPairAll() {
  const eMap = Object.fromEntries(_twData.egresos.map(e => [e.id, e]));
  const iMap = Object.fromEntries(_twData.ingresos.map(i => [i.id, i]));
  let added = 0;
  for (const [outId, inId] of [..._twData.suggestions]) {
    if (_twQueuedIds.has(outId) || _twQueuedIds.has(inId)) continue;
    const out = eMap[outId], inp = iMap[inId];
    if (!out || !inp) continue;
    _twQueue.push({ out, in: inp });
    _twQueuedIds.add(outId);
    _twQueuedIds.add(inId);
    added++;
  }
  if (!added) { showToast("Todas las sugerencias ya están en cola", "info"); return; }
  _twData.suggestions = [];
  renderTwSuggestions();
  renderTwCandidates();
  renderTwQueue();
  showToast(`${added} par${added !== 1 ? "es" : ""} agregado${added !== 1 ? "s" : ""} a la cola`, "ok");
}

function _twMakeItem(g, side) {
  const div = document.createElement("div");
  div.className = "tw-item" + (_twData.suggestions.some(s => s[0] === g.id || s[1] === g.id) ? " suggested" : "");
  div.dataset.id = g.id;
  if (_twQueuedIds.has(g.id)) div.classList.add("queued");
  const amt  = Math.abs(parseFloat(g.monto));
  const sign = side === "egreso" ? "−" : "+";
  const cls  = side === "egreso" ? "tw-amt-egreso" : "tw-amt-ingreso";
  div.innerHTML =
    `<span class="tw-item-date">${_fmtDMY(g.fecha)}</span>` +
    `${_fuenteBadge(g.fuente)}` +
    `<span class="tw-item-desc">${escHtml(g.descripcion || "")}</span>` +
    `<span class="tw-item-amount ${cls}">${sign}${_fmtNum2(amt)}</span>`;
  div.addEventListener("click", () => {
    if (_twQueuedIds.has(g.id)) return;
    if (side === "egreso") _twSelectEgreso(g);
    else _twSelectIngreso(g);
  });
  return div;
}

function renderTwCandidates() {
  const { egresos, ingresos, suggestions } = _twData;
  const showAll = document.getElementById("chk-tw-show-all")?.checked;

  let visibleEgresos, visibleIngresos;
  if (showAll) {
    visibleEgresos  = egresos;
    visibleIngresos = ingresos;
  } else {
    const sugOutIds = new Set(suggestions.map(s => s[0]));
    const sugInIds  = new Set(suggestions.map(s => s[1]));
    // Also keep anything already in the queue so it stays visible
    visibleEgresos  = egresos.filter(e  => sugOutIds.has(e.id)  || _twQueuedIds.has(e.id));
    visibleIngresos = ingresos.filter(i => sugInIds.has(i.id)   || _twQueuedIds.has(i.id));
  }

  const eEl = document.getElementById("tw-egresos");
  const iEl = document.getElementById("tw-ingresos");
  document.getElementById("tw-egreso-count").textContent  = visibleEgresos.length  ? `(${visibleEgresos.length})`  : "";
  document.getElementById("tw-ingreso-count").textContent = visibleIngresos.length ? `(${visibleIngresos.length})` : "";
  visibleEgresos  = _twSortItems(visibleEgresos);
  visibleIngresos = _twSortItems(visibleIngresos);

  eEl.innerHTML = "";
  if (!visibleEgresos.length)  eEl.innerHTML = `<p class="tw-empty">Sin egresos sin parear</p>`;
  else visibleEgresos.forEach(g => eEl.appendChild(_twMakeItem(g, "egreso")));
  iEl.innerHTML = "";
  if (!visibleIngresos.length) iEl.innerHTML = `<p class="tw-empty">Sin ingresos sin parear</p>`;
  else visibleIngresos.forEach(g => iEl.appendChild(_twMakeItem(g, "ingreso")));

  _twUpdateSortIndicators();
}

function _twSelectEgreso(g) {
  document.querySelectorAll(".tw-item.selected").forEach(el => el.classList.remove("selected"));
  if (_twSelA && _twSelA.id === g.id) {
    _twSelA = null;
    document.getElementById("tw-selection-bar").style.display = "none";
    return;
  }
  _twSelA = g;
  const el = document.querySelector(`.tw-item[data-id="${g.id}"]`);
  if (el) el.classList.add("selected");
  const amt = _fmtNum2(Math.abs(parseFloat(g.monto)));
  document.getElementById("tw-selection-label").textContent =
    `Seleccionado: ${(g.descripcion || "—").slice(0, 35)} −${amt}`;
  document.getElementById("tw-selection-bar").style.display = "flex";
}

async function _twSelectIngreso(g) {
  if (!_twSelA) { showToast("Primero seleccioná un egreso (columna izquierda)", "info"); return; }
  const amtOut = Math.abs(parseFloat(_twSelA.monto));
  const amtIn  = Math.abs(parseFloat(g.monto));
  const pct    = Math.abs(amtOut - amtIn) / Math.max(amtOut, amtIn);
  if (pct > 0.02) {
    if (!(await askConfirm(`Los montos difieren (−${_fmtNum2(amtOut)} vs +${_fmtNum2(amtIn)}).`, { title: "¿Emparejar igual?", confirmLabel: "✓ Emparejar" }))) return;
  }
  _twQueue.push({ out: _twSelA, in: g });
  _twQueuedIds.add(_twSelA.id);
  _twQueuedIds.add(g.id);
  const elOut = document.querySelector(`.tw-item[data-id="${_twSelA.id}"]`);
  const elIn  = document.querySelector(`.tw-item[data-id="${g.id}"]`);
  if (elOut) { elOut.classList.remove("selected"); elOut.classList.add("queued"); }
  if (elIn)  elIn.classList.add("queued");
  _twSelA = null;
  document.getElementById("tw-selection-bar").style.display = "none";
  renderTwQueue();
}

function twCancelSelect() {
  document.querySelectorAll(".tw-item.selected").forEach(el => el.classList.remove("selected"));
  _twSelA = null;
  document.getElementById("tw-selection-bar").style.display = "none";
}

async function twMarkSingle() {
  if (!_twSelA) return;
  if (!(await askConfirm(`"${(_twSelA.descripcion||"").slice(0,40)}"`, { title: "¿Marcar como transferencia sin par?", confirmLabel: "✓ Marcar" }))) return;
  const res = await api(`/api/gastos/mark-transfers`, {
    method: "POST",
    json: { pairs: [[_twSelA.id, _twSelA.id]] },
  });
  if (!res.ok) { showToast("Error al marcar", "err"); return; }
  showToast("Marcado como transferencia (suelto)", "ok");
  await loadTransferWorkspace();
  refreshAfterDataChange();
}

function twRemoveFromQueue(idx) {
  const pair = _twQueue[idx];
  _twQueuedIds.delete(pair.out.id);
  _twQueuedIds.delete(pair.in.id);
  _twQueue.splice(idx, 1);
  [pair.out.id, pair.in.id].forEach(id => {
    const el = document.querySelector(`.tw-item[data-id="${id}"]`);
    if (el) el.classList.remove("queued");
  });
  renderTwQueue();
}

function renderTwQueue() {
  const section = document.getElementById("tw-queue-section");
  const list    = document.getElementById("tw-queue-list");
  const btn     = document.getElementById("btn-tw-confirm");
  const total   = _twQueue.length + _twCardQueue.length;
  if (!total) { section.style.display = "none"; return; }
  section.style.display = "";
  btn.textContent = `Confirmar ${total} par${total !== 1 ? "es" : ""}` +
    (_twCardQueue.length ? ` (${_twCardQueue.length} pago${_twCardQueue.length !== 1 ? "s" : ""} tarjeta)` : "");
  list.innerHTML = "";
  _twQueue.forEach((pair, i) => {
    const row = document.createElement("div");
    row.className = "tw-pair-row";
    const amtOut = _fmtNum2(Math.abs(parseFloat(pair.out.monto)));
    const amtIn  = _fmtNum2(Math.abs(parseFloat(pair.in.monto)));
    row.innerHTML =
      `<div class="tw-pair-side">` +
        `<span class="tw-item-date">${_fmtDMY(pair.out.fecha)}</span>` +
        `${_fuenteBadge(pair.out.fuente)}` +
        `<span class="tw-item-desc">${escHtml((pair.out.descripcion||"").slice(0,28))}</span>` +
        `<span class="tw-item-amount tw-amt-egreso">−${amtOut}</span>` +
      `</div>` +
      `<span class="tw-pair-arrow">⇄</span>` +
      `<div class="tw-pair-side">` +
        `<span class="tw-item-date">${_fmtDMY(pair.in.fecha)}</span>` +
        `${_fuenteBadge(pair.in.fuente)}` +
        `<span class="tw-item-desc">${escHtml((pair.in.descripcion||"").slice(0,28))}</span>` +
        `<span class="tw-item-amount tw-amt-ingreso">+${amtIn}</span>` +
      `</div>`;
    const rmBtn = document.createElement("button");
    rmBtn.className = "tw-remove-btn";
    rmBtn.textContent = "✕";
    rmBtn.onclick = () => twRemoveFromQueue(i);
    row.appendChild(rmBtn);
    list.appendChild(row);
  });
}

function twAutoSuggest() { if (_twData) twPairAll(); }

async function twConfirm() {
  if (!_twQueue.length && !_twCardQueue.length) return;
  let total = 0;
  if (_twQueue.length) {
    const res = await api(`/api/gastos/mark-transfers`, {
      method: "POST",
      json: { pairs: _twQueue.map(p => [p.out.id, p.in.id]) },
    });
    if (!res.ok) { showToast("Error al guardar transferencias", "err"); return; }
    total += (await res.json()).marcados;
  }
  if (_twCardQueue.length) {
    const res = await api(`/api/gastos/mark-card-payments`, {
      method: "POST",
      json: { pairs: _twCardQueue.map(p => [p.out.id, p.in.id]) },
    });
    if (!res.ok) { showToast("Error al guardar pagos de tarjeta", "err"); return; }
    total += (await res.json()).marcados;
  }
  showToast(`✓ ${total} movimientos marcados`, "ok");
  await loadTransferWorkspace();
  refreshAfterDataChange();
}

async function twUnmark(ids) {
  const res = await api(`/api/gastos/unmark-transfers`, {
    method: "POST",
    json: { ids },
  });
  if (!res.ok) { showToast("Error al desmarcar", "err"); return; }
  await loadTransferWorkspace();
  // If the unmarked IDs have no auto-match, they won't appear in the filtered
  // view — auto-enable "Mostrar todos" so the user can find them.
  const idSet = new Set(ids);
  const haveMatch = _twData.suggestions.some(s => idSet.has(s[0]) || idSet.has(s[1]));
  if (!haveMatch) {
    document.getElementById("chk-tw-show-all").checked = true;
    renderTwCandidates();
    showToast("Desmarcado — sin match automático, activé «Mostrar todos»", "ok");
  } else {
    showToast("Desmarcado", "ok");
  }
  refreshAfterDataChange();
}

function renderTwExisting() {
  const { pairs, singles } = _twData.existing;
  const count = pairs.length + singles.length;
  document.getElementById("tw-existing-count").textContent = count ? `(${count})` : "";
  const list = document.getElementById("tw-existing-list");
  if (!count) { list.innerHTML = `<p class="tw-empty">Sin transferencias marcadas aún</p>`; return; }
  list.innerHTML = "";
  for (const pair of pairs) {
    const isCardPayment = pair.categoria === "Pago de Tarjeta";
    const row = document.createElement("div");
    row.className = "tw-pair-row tw-existing-row" + (isCardPayment ? " tw-card-row" : "");
    const amtOut = _fmtNum2(Math.abs(parseFloat(pair.out.monto)));
    const amtIn  = _fmtNum2(Math.abs(parseFloat(pair.in.monto)));
    const arrow  = isCardPayment ? "→" : "⇄";
    const catBadge = isCardPayment
      ? `<span class="tw-single-badge tw-badge-pago">💳 pago</span>`
      : "";
    row.innerHTML =
      `<div class="tw-pair-side">` +
        `<span class="tw-item-date">${_fmtDMY(pair.out.fecha)}</span>` +
        `${_fuenteBadge(pair.out.fuente)}` +
        `<span class="tw-item-desc">${escHtml((pair.out.descripcion||"").slice(0,28))}</span>` +
        `<span class="tw-item-amount tw-amt-egreso">−${amtOut}</span>` +
      `</div>` +
      `<span class="tw-pair-arrow">${arrow}</span>` +
      `<div class="tw-pair-side">` +
        `<span class="tw-item-date">${_fmtDMY(pair.in.fecha)}</span>` +
        `${_fuenteBadge(pair.in.fuente)}` +
        `<span class="tw-item-desc">${escHtml((pair.in.descripcion||"").slice(0,28))}</span>` +
        `<span class="tw-item-amount tw-amt-ingreso">+${amtIn}</span>` +
      `</div>` + catBadge;
    const btn = document.createElement("button");
    btn.className = "btn btn-sm tw-unmark-btn";
    btn.textContent = "Deshacer";
    btn.onclick = () => twUnmark([pair.out.id, pair.in.id]);
    row.appendChild(btn);
    list.appendChild(row);
  }
  for (const g of singles) {
    const row = document.createElement("div");
    row.className = "tw-pair-row tw-existing-row";
    const amt  = _fmtNum2(Math.abs(parseFloat(g.monto)));
    const sign = parseFloat(g.monto) > 0 ? "−" : "+";
    const cls  = parseFloat(g.monto) > 0 ? "tw-amt-egreso" : "tw-amt-ingreso";
    row.innerHTML =
      `<div class="tw-pair-side">` +
        `<span class="tw-item-date">${_fmtDMY(g.fecha)}</span>` +
        `${_fuenteBadge(g.fuente)}` +
        `<span class="tw-item-desc">${escHtml((g.descripcion||"").slice(0,28))}</span>` +
        `<span class="tw-item-amount ${cls}">${sign}${amt}</span>` +
      `</div>` +
      `<span class="tw-single-badge">suelto</span>` +
      `<div class="tw-pair-side"></div>`;
    const btn = document.createElement("button");
    btn.className = "btn btn-sm tw-unmark-btn";
    btn.textContent = "Deshacer";
    btn.onclick = () => twUnmark([g.id]);
    row.appendChild(btn);
    list.appendChild(row);
  }
}

function twToggleExisting() {
  const list  = document.getElementById("tw-existing-list");
  const arrow = document.getElementById("tw-existing-arrow");
  const open  = list.style.display === "none";
  list.style.display  = open ? "" : "none";
  arrow.textContent   = open ? "▾" : "▸";
}

function renderTwIgnored() {
  const ignored = _twData.ignored || [];
  const zone  = document.getElementById("tw-ignored-zone");
  const list  = document.getElementById("tw-ignored-list");
  document.getElementById("tw-ignored-count").textContent = ignored.length ? `(${ignored.length})` : "";
  if (!ignored.length) { zone.style.display = "none"; return; }
  zone.style.display = "";
  list.innerHTML = "";
  ignored.forEach(p => {
    const row = document.createElement("div");
    row.className = "tw-pair-row tw-existing-row";
    const amtOut = _fmtNum2(Math.abs(parseFloat(p.monto_out)));
    const amtIn  = _fmtNum2(Math.abs(parseFloat(p.monto_in)));
    row.innerHTML =
      `<div class="tw-pair-side">` +
        `<span class="tw-item-date">${_fmtDMY(p.fecha_out)}</span>` +
        `${_fuenteBadge(p.fuente_out)}` +
        `<span class="tw-item-desc">${escHtml((p.desc_out||"").slice(0,28))}</span>` +
        `<span class="tw-item-amount tw-amt-egreso">−${amtOut}</span>` +
      `</div>` +
      `<span class="tw-pair-arrow">⇄</span>` +
      `<div class="tw-pair-side">` +
        `<span class="tw-item-date">${_fmtDMY(p.fecha_in)}</span>` +
        `${_fuenteBadge(p.fuente_in)}` +
        `<span class="tw-item-desc">${escHtml((p.desc_in||"").slice(0,28))}</span>` +
        `<span class="tw-item-amount tw-amt-ingreso">+${amtIn}</span>` +
      `</div>`;
    const btn = document.createElement("button");
    btn.className = "btn btn-sm tw-unmark-btn";
    btn.textContent = "Restaurar";
    btn.onclick = () => twUnignore(p.id_out, p.id_in);
    row.appendChild(btn);
    list.appendChild(row);
  });
}

async function twUnignore(id_out, id_in) {
  const res = await api(`/api/gastos/ignore-transfer`, {
    method: "DELETE",
    json: { id_out, id_in },
  });
  if (!res.ok) { showToast("Error al restaurar", "err"); return; }
  showToast("Sugerencia restaurada", "ok");
  await loadTransferWorkspace();
}

function twToggleIgnored() {
  const list  = document.getElementById("tw-ignored-list");
  const arrow = document.getElementById("tw-ignored-arrow");
  const open  = list.style.display === "none";
  list.style.display = open ? "" : "none";
  arrow.textContent  = open ? "▾" : "▸";
}

document.getElementById("btn-tw-autosugerir").addEventListener("click", twAutoSuggest);
document.getElementById("btn-tw-pair-all").addEventListener("click", twPairAll);
document.getElementById("btn-tw-card-all").addEventListener("click", twCardPairAll);
document.getElementById("btn-tw-refresh").addEventListener("click", loadTransferWorkspace);
document.getElementById("btn-tw-confirm").addEventListener("click", twConfirm);
document.getElementById("btn-tw-cancel-select").addEventListener("click", twCancelSelect);
document.getElementById("btn-tw-mark-single").addEventListener("click", twMarkSingle);
document.getElementById("chk-tw-show-all").addEventListener("change", renderTwCandidates);
document.querySelectorAll(".tw-sh[data-twsort]").forEach(el => {
  el.addEventListener("click", () => {
    const field = el.dataset.twsort;
    _toggleSort(_twSort, field, -1);
    if (_twData) renderTwCandidates();
  });
});

// ── Duplicados ─────────────────────────────────────────────────────────────────
let _dupData = null;

async function loadDuplicates() {
  const res = await api(`/api/gastos/duplicates`);
  if (!res.ok) { showToast("Error al cargar duplicados", "err"); return; }
  _dupData = await res.json();
  renderDuplicates();
  renderDupIgnored();
  loadPdfScraperPairs();
  loadProvisionalPairs();
}

// Pares PDF ↔ scraper con descripción distinta (no los ve el detector exacto).
let _duppsData = [];
async function loadPdfScraperPairs() {
  const dias = document.getElementById("dupps-dias")?.value || 5;
  const tol  = document.getElementById("dupps-tol")?.value || 0;
  const res = await api(`/api/gastos/duplicates/pdf-scraper?dias=${dias}&tol=${tol}`);
  if (!res.ok) { showToast("Error al buscar pares PDF↔scraper", "err"); return; }
  _duppsData = (await res.json()).pairs || [];
  renderPdfScraperPairs();
}

function renderPdfScraperPairs() {
  const list = document.getElementById("dupps-list");
  list.innerHTML = "";
  document.getElementById("dupps-count").textContent = _duppsData.length ? `(${_duppsData.length})` : "";
  document.getElementById("dupps-all").style.display = _duppsData.length ? "" : "none";
  if (!_duppsData.length) {
    const e = document.createElement("div");
    e.className = "tw-pair-row"; e.textContent = "Sin pares sospechosos 🎉";
    list.appendChild(e); return;
  }
  _duppsData.forEach(pr => {
    list.appendChild(_dupParBloque({
      fuente: pr.pdf.fuente, queda: pr.pdf, sale: pr.scraper,
      rolQueda: "Queda · resumen", rolSale: "Se borra · scraper", icoQueda: "📄", icoSale: "🤖",
      dmonto: parseFloat(pr.dmonto) || 0, ddias: pr.ddias, similitud: pr.similitud,
      fusionar: () => mergePdfScraper([pr]), ignorar: () => dupIgnoreGroup(pr.scraper),
    }));
  });
}

async function mergePdfScraper(pairs) {
  const res = await api(`/api/gastos/duplicates/pdf-scraper/merge`, {
    method: "POST",
    json: { pairs: pairs.map(p => ({ scraper_id: p.scraper.id, pdf_id: p.pdf.id })) },
  });
  const d = await res.json().catch(() => ({}));
  if (!res.ok) { showToast("Error al fusionar", "err"); return; }
  showToast(`✓ ${d.fusionados || 0} par(es) fusionados`, "ok", 2500);
  await loadPdfScraperPairs();
  refreshAfterDataChange();
}

function mergeAllPdfScraper() {
  showConfirm(`¿Fusionar los ${_duppsData.length} pares?`, () => mergePdfScraper(_duppsData),
              { mensaje: "Queda el gasto del resumen y se borra el del scraper.", confirmLabel: "🔄 Fusionar", danger: true });
}

// Pares provisorio ↔ liquidado (mismo scraper, descripción genérica vs específica).
let _dupprovData = [];
async function loadProvisionalPairs() {
  const res = await api(`/api/gastos/duplicates/provisional`);
  if (!res.ok) { showToast("Error al buscar provisorios", "err"); return; }
  _dupprovData = (await res.json()).pairs || [];
  renderProvisionalPairs();
}

function renderProvisionalPairs() {
  const list = document.getElementById("dupprov-list");
  list.innerHTML = "";
  document.getElementById("dupprov-count").textContent = _dupprovData.length ? `(${_dupprovData.length})` : "";
  document.getElementById("dupprov-all").style.display = _dupprovData.length ? "" : "none";
  if (!_dupprovData.length) {
    const e = document.createElement("div");
    e.className = "tw-pair-row"; e.textContent = "Sin provisorios duplicados 🎉";
    list.appendChild(e); return;
  }
  _dupprovData.forEach(pr => {
    const a = pr.provisorio, b = pr.liquidado;
    const dmonto = Math.abs(Math.abs(parseFloat(b.monto)) - Math.abs(parseFloat(a.monto)));
    const ddias = Math.round(Math.abs(new Date(b.fecha) - new Date(a.fecha)) / 864e5);
    list.appendChild(_dupParBloque({
      fuente: a.fuente, queda: b, sale: a,
      rolQueda: "Queda · liquidado", rolSale: "Se borra · provisorio", icoQueda: "✅", icoSale: "⏳",
      dmonto, ddias, similitud: null,
      fusionar: () => mergeProvisional([pr]), ignorar: () => dupIgnoreGroup(a),
    }));
  });
}

async function mergeProvisional(pairs) {
  const res = await api(`/api/gastos/duplicates/provisional/merge`, {
    method: "POST",
    json: { pairs: pairs.map(p => ({ provisorio_id: p.provisorio.id, liquidado_id: p.liquidado.id })) },
  });
  if (!res.ok) { showToast("Error al fusionar", "err"); return; }
  const j = await res.json();
  showToast(`${j.fusionados} fusionado(s)`, "ok");
  await loadDuplicates();
  refreshAfterDataChange();
}

function mergeAllProvisional() {
  showConfirm(`¿Fusionar los ${_dupprovData.length} pares?`, () => mergeProvisional(_dupprovData),
              { mensaje: "Queda el gasto liquidado y se borra el provisorio.", confirmLabel: "🔄 Fusionar", danger: true });
}

// ── Duplicados: bloques legibles (como Movimientos) ──────────────────────────
// Arriba, en palabras, lo que hay que mirar para decidir; cada movimiento en una
// fila (ícono · descripción · qué pasa al fusionar, fecha y categoría · monto).
function _dupFecha(f) {
  const d = new Date(f + "T12:00");
  return isNaN(d) ? (f || "") : d.toLocaleDateString("es-AR", { day: "numeric", month: "short" }).replace(".", "");
}
function _dupMonto(g) {
  const n = parseFloat(g.monto);
  return (n < 0 ? "+" : "") + (g.moneda === "USD" ? "U$S " : "$ ") + _fmtNum2(Math.abs(n)).replace(/,00$/, "");
}
function _dupFila(ico, desc, sub, monto) {
  const f = document.createElement("div"); f.className = "dupx-fila";
  f.innerHTML = `<div class="dupx-tile" aria-hidden="true">${ico}</div>` +
    `<div class="dupx-txt"><div class="dupx-desc">${escHtml(desc)}</div><div class="dupx-sub">${sub}</div></div>` +
    `<div class="dupx-monto${monto.startsWith("+") ? " ingreso" : ""}">${escHtml(monto)}</div>`;
  return f;
}
function _dupBoton(txt, cls, onClick) {
  const b = document.createElement("button"); b.type = "button";
  b.className = "btn " + (cls || ""); b.textContent = txt; b.onclick = onClick;
  return b;
}
function _dupParBloque(o) {
  const el = document.createElement("div"); el.className = "dupx";
  const datos = [];
  datos.push(o.dmonto < 0.005 ? `<span class="dupx-dato ok">✓ Mismo monto</span>`
                              : `<span class="dupx-dato ojo">≠ Difieren $ ${escHtml(_fmtNum2(o.dmonto))}</span>`);
  datos.push(o.ddias ? `${o.ddias} día${o.ddias > 1 ? "s" : ""} de diferencia` : `<span class="dupx-dato ok">mismo día</span>`);
  if (o.similitud != null)
    datos.push(o.similitud >= .7 ? "descripción parecida" : o.similitud >= .4 ? "descripción algo distinta" : "descripción distinta");
  const cab = document.createElement("div"); cab.className = "dupx-cab";
  cab.innerHTML = `${_fuenteBadge(o.fuente)} <span>${datos.join(" · ")}</span>`;
  const sub = (g, rol, cls) => `<span class="${cls}">${rol}</span> · ${escHtml(_dupFecha(g.fecha))} · ` +
    (g.categoria ? escHtml(g.categoria) : "<i>sin categoría</i>");
  const acc = document.createElement("div"); acc.className = "dupx-acc";
  acc.append(_dupBoton("🔄 Fusionar", "btn-primary", o.fusionar), _dupBoton("No es duplicado", "", o.ignorar));
  el.append(cab,
    _dupFila(o.icoQueda, o.queda.descripcion || "", sub(o.queda, o.rolQueda, "queda"), _dupMonto(o.queda)),
    _dupFila(o.icoSale, o.sale.descripcion || "", sub(o.sale, o.rolSale, "sale"), _dupMonto(o.sale)),
    acc);
  return el;
}
function _dupGroupRow(g) {
  const el = document.createElement("div"); el.className = "dupx";
  const cab = document.createElement("div"); cab.className = "dupx-cab";
  cab.innerHTML = `${_fuenteBadge(g.fuente)} <span>${g.items.length} movimientos iguales · mismo día y monto</span>`;
  el.append(cab, _dupFila("⧉", g.descripcion || "", escHtml(_dupFecha(g.fecha)), _dupMonto(g)));
  const items = document.createElement("div"); items.className = "dupg-items";
  g.items.forEach((it, i) => {
    const r = document.createElement("div"); r.className = "dupg-item";
    const t = document.createElement("span");
    t.textContent = `${i + 1}. ` + [it.usuario, it.categoria].filter(Boolean).join(" · ");
    r.append(t, _dupBoton("🗑 Borrar este", "btn-sm btn-danger", () => dupDeleteGasto(it.id)));
    items.appendChild(r);
  });
  const acc = document.createElement("div"); acc.className = "dupx-acc";
  acc.append(_dupBoton("No es duplicado", "", () => dupIgnoreGroup(g)));
  el.append(items, acc);
  return el;
}

function renderDuplicates() {
  const groups = (_dupData && _dupData.groups) || [];
  const list  = document.getElementById("dup-list");
  const empty = document.getElementById("dup-empty");
  list.innerHTML = "";
  empty.style.display = groups.length ? "none" : "";
  groups.forEach(g => list.appendChild(_dupGroupRow(g)));
}

function dupDeleteGasto(id) {
  showConfirm("¿Eliminar este gasto duplicado?", async () => {
    const res = await api(`/api/gastos/${id}`, {method:"DELETE"});
    if (res.ok) { await loadDuplicates(); refreshAfterDataChange(); }
    else showToast("No se pudo eliminar el gasto.", "err");
  }, { mensaje: "Se elimina junto con su movimiento.", confirmLabel: "🗑 Eliminar", danger: true });
}

async function dupIgnoreGroup(g) {
  const res = await api(`/api/gastos/duplicates/ignore`, {
    method: "POST",
    json: { fuente: g.fuente, fecha: g.fecha, monto: g.monto, moneda: g.moneda, descripcion: g.descripcion },
  });
  if (!res.ok) { showToast("Error al ignorar grupo", "err"); return; }
  showToast("Grupo marcado como no duplicado", "ok");
  await loadDuplicates();
}

async function dupUnignoreGroup(g) {
  const res = await api(`/api/gastos/duplicates/ignore`, {
    method: "DELETE",
    json: { fuente: g.fuente, fecha: g.fecha, monto: g.monto, moneda: g.moneda, descripcion: g.descripcion },
  });
  if (!res.ok) { showToast("Error al restaurar grupo", "err"); return; }
  showToast("Grupo restaurado", "ok");
  await loadDuplicates();
}

function renderDupIgnored() {
  const ignored = (_dupData && _dupData.ignored) || [];
  const zone = document.getElementById("dup-ignored-zone");
  const list = document.getElementById("dup-ignored-list");
  document.getElementById("dup-ignored-count").textContent = ignored.length ? `(${ignored.length})` : "";
  if (!ignored.length) { zone.style.display = "none"; return; }
  zone.style.display = "";
  list.innerHTML = "";
  ignored.forEach(g => {
    const amt = _fmtNum2(Math.abs(parseFloat(g.monto)));
    const sign = parseFloat(g.monto) < 0 ? "+" : "−";
    const row = document.createElement("div");
    row.className = "tw-pair-row tw-existing-row";
    row.innerHTML =
      `<span class="tw-item-date">${_fmtDMY(g.fecha)}</span>` +
      `${_fuenteBadge(g.fuente)}` +
      `<span class="tw-item-desc">${escHtml((g.descripcion || "").slice(0, 28))}</span>` +
      `<span class="tw-item-amount">${sign}${amt}</span>` +
      `<span class="tw-col-count">(${g.items.length})</span>`;
    const btn = document.createElement("button");
    btn.className = "btn btn-sm tw-unmark-btn";
    btn.textContent = "Restaurar";
    btn.onclick = () => dupUnignoreGroup(g);
    row.appendChild(btn);
    list.appendChild(row);
  });
}

function dupToggleIgnored() {
  const list  = document.getElementById("dup-ignored-list");
  const arrow = document.getElementById("dup-ignored-arrow");
  const open  = list.style.display === "none";
  list.style.display = open ? "" : "none";
  arrow.textContent  = open ? "▾" : "▸";
}

document.getElementById("btn-dup-refresh").addEventListener("click", loadDuplicates);

// ── Import batches ────────────────────────────────────────────────────────────

let _lastImportByFuente = {};

async function loadImportaciones() {
  const res  = await api(`/api/importaciones`);
  const data = await res.json();

  // Populate _lastImportByFuente for inline parser panels in Cuentas tab
  _lastImportByFuente = {};
  for (const imp of data) {
    if (!_lastImportByFuente[imp.fuente]) _lastImportByFuente[imp.fuente] = imp;
  }

  const grp  = document.getElementById("delete-import-optgroup");

  // Populate delete-target optgroup
  if (grp) {
    if (!data.length) {
      grp.innerHTML = "<option disabled>Sin importaciones registradas</option>";
    } else {
      grp.innerHTML = data.map(imp => {
        const fLabel = (_cuentaData(imp.fuente)?.nombre || imp.fuente);
        const mes    = imp.mes_resumen ? ` (${_fmtMes(imp.mes_resumen)})` : "";
        const arch   = imp.archivo && imp.archivo !== imp.fuente ? ` — ${imp.archivo}` : "";
        const fecha  = (imp.fecha_import || "").slice(0, 10);
        const label  = `[${fecha}] ${fLabel}${mes}${arch} · ${imp.cantidad} mov.`;
        return `<option value="import:${imp.id}">${label}</option>`;
      }).join("");
    }
  }

  _renderResumenes(data);

  // Populate gastos filter-import combo
  const filterImport = document.getElementById("filter-import");
  if (filterImport) {
    const current = filterImport.value;
    filterImport.innerHTML = `<option value="">Todas las importaciones</option>` +
      data.map(imp => {
        const fLabel = (_cuentaData(imp.fuente)?.nombre || imp.fuente);
        const mes    = imp.mes_resumen ? ` (${_fmtMes(imp.mes_resumen)})` : "";
        const arch   = imp.archivo && imp.archivo !== imp.fuente ? ` — ${imp.archivo}` : "";
        const fecha  = (imp.fecha_import || "").slice(0, 10);
        const label  = `[${fecha}] ${fLabel}${mes}${arch} · ${imp.cantidad} mov.`;
        return `<option value="${imp.id}">${label}</option>`;
      }).join("");
    if (current && filterImport.querySelector(`option[value="${current}"]`)) {
      filterImport.value = current;
    }
  }

}

// ── Resúmenes guardados (Config → Importación) ────────────────────────────────
async function loadResumenesConfig() {
  try {
    const r = await api(`/api/config/resumenes`);
    if (!r.ok) return;
    const d = await r.json();
    document.getElementById("resumenes-guardar").checked = !!d.guardar_resumenes;
    const sel = document.getElementById("resumenes-meses"), v = String(d.resumenes_conservar_meses);
    if (![...sel.options].some(o => o.value === v)) sel.add(new Option(`${v} meses`, v));
    sel.value = v;
  } catch (e) { console.warn("loadResumenesConfig:", e); }
}

async function saveResumenesConfig() {
  try {
    await api(`/api/config/resumenes`, { method: "PUT", json: {
      guardar_resumenes: document.getElementById("resumenes-guardar").checked,
      resumenes_conservar_meses: document.getElementById("resumenes-meses").value,
    } });
  } catch (e) { console.warn("saveResumenesConfig:", e); }
}

// Una sección plegable por cuenta (cerrada al entrar), del resumen más nuevo al más viejo.
const _resumenesAbiertas = new Set();   // sobrevive a los redibujados (p. ej. al borrar uno)
function _renderResumenes(importaciones) {
  const box = document.getElementById("resumenes-lista");
  if (!box) return;
  const porCuenta = new Map();
  importaciones.filter(i => i.cantidad > 0 || i.archivo_bytes != null).forEach(i => {
    if (!porCuenta.has(i.fuente)) porCuenta.set(i.fuente, []);
    porCuenta.get(i.fuente).push(i);
  });
  const nombre = f => _cuentaData(f)?.nombre || f;
  const periodo = i => i.mes_resumen || (i.fecha_import || "").slice(0, 7);
  // Mismo orden que la lista de Cuentas (las archivadas al final); las fuentes sin cuenta, después.
  const _orden = _ordenarArchivadas(_cuentasData || []).map(c => c.fuente);
  const pos = f => { const i = _orden.indexOf(f); return i < 0 ? Infinity : i; };
  box.innerHTML = [...porCuenta.keys()].sort((a, b) => pos(a) - pos(b) || nombre(a).localeCompare(nombre(b))).map(f => `
    <details class="od-det" data-fuente="${escHtml(f)}"${_resumenesAbiertas.has(f) ? " open" : ""}>
    <summary><span>${_nombreOpcion({ nombre: nombre(f), archivada: _cuentaData(f)?.archivada })}</span><span class="cfg-fila-desc">${porCuenta.get(f).length}</span></summary>
    <div class="od-lista">${porCuenta.get(f).sort((a, b) => periodo(b).localeCompare(periodo(a))).map(i => {
      const url = `${BASE}/api/importaciones/${i.id}/archivo`, hay = i.archivo_bytes != null;
      const estado = hay ? `${Math.max(1, Math.round(i.archivo_bytes / 1024))} KB`
                         : i.archivo_purgado ? "archivo purgado" : "sin archivo";
      const mes = periodo(i) ? _fmtMes(periodo(i)) : "Sin fecha";
      return `<div class="cfg-fila">
        <span class="cfg-fila-txt"><span class="cfg-fila-nombre">${escHtml(mes)}</span><span class="cfg-fila-desc">${i.cantidad} movimiento${i.cantidad === 1 ? "" : "s"} · ${estado}</span></span>
        <span class="u-flex u-gap-05">${hay ? `
          <a class="btn btn-sm" href="${url}" target="_blank" rel="noopener">Ver</a>
          <a class="btn btn-sm" href="${url}?descargar=true" download aria-label="Descargar">⬇</a>` : ""}
          <button type="button" class="btn btn-sm btn-danger" data-borrar="${i.id}" aria-label="Borrar la importación">🗑</button>
        </span></div>`;
    }).join("")}</div></details>`).join("");

  box.querySelectorAll("details[data-fuente]").forEach(d => d.ontoggle = () =>
    _resumenesAbiertas[d.open ? "add" : "delete"](d.dataset.fuente));

  box.querySelectorAll("[data-borrar]").forEach(btn => btn.onclick = () => {
    const i = importaciones.find(x => x.id === +btn.dataset.borrar);
    const mes = periodo(i) ? _fmtMes(periodo(i)) : "";
    showConfirm(`¿Borrar el resumen ${mes} de ${nombre(i.fuente)}?`, async () => {
      const res = await api(`/api/importaciones/${i.id}`, { method: "DELETE" });
      if (!res.ok) { showToast("Error al borrar", "err", 0); return; }
      const d = await res.json();
      showToast(`✓ ${d.eliminados} movimientos eliminados`, "ok");
      await loadImportaciones();
      refreshAfterDataChange();
    }, { mensaje: `Se borran sus ${i.cantidad} movimientos${i.archivo_bytes != null ? " y el archivo" : ""}. Si el banco todavía lo ofrece, el scraper puede volver a bajarlo.`,
         confirmLabel: "🗑 Borrar", danger: true });
  });
}

// ── Delete all ────────────────────────────────────────────────────────────────
document.getElementById("btn-delete-all").addEventListener("click", () => {
  const val = document.getElementById("delete-target").value;
  if (!val) {
    showToast("Seleccioná una fuente o importación primero.", "err");
    return;
  }
  const label = document.querySelector(`#delete-target option[value="${val}"]`)?.textContent || val;

  showConfirm(`¿Eliminar los movimientos de ${label}?`, async () => {
    let url;
    if (val.startsWith("fuente:")) {
      url = `/api/gastos?fuente=${val.slice(7)}`;
    } else if (val.startsWith("import:")) {
      url = `/api/gastos?import_id=${val.slice(7)}`;
    } else {
      // __all__ — delete everything
      url = `/api/gastos`;
    }
    const res  = await api(url, {method:"DELETE"});
    const data = await res.json();
    if (res.ok) {
      showToast(`✓ ${data.eliminados} movimientos eliminados`, "ok");
      // Reset select to placeholder so it can't be accidentally re-fired
      document.getElementById("delete-target").value = "";
      refreshAfterDataChange();
    } else { showToast("Error al borrar", "err", 0); }
  }, { mensaje: "No se puede deshacer.", confirmLabel: "🗑 Eliminar", danger: true });
});

// ── Categorization rules ──────────────────────────────────────────────────────
let _rules = [];

async function loadRules() {
  const res  = await api(`/api/rules`);
  const data = await res.json();
  _rules = (data.reglas||[]).map(r => ({
    palabras:    Array.isArray(r.palabras) ? r.palabras.map(String) : _patternToWords(r.patron||""),
    patron:      r.patron || null,
    categoria:   r.categoria || "",
    especial:    !!r.especial,
    solo_egresos: !!r.solo_egresos,
    fuentes:     Array.isArray(r.fuentes) ? r.fuentes : [],
  }));
  renderRules();
}

function _patternToWords(patron) {
  const m = patron.match(/^\(\?i\)\((.+)\)$/s);
  return m ? m[1].split("|").map(w=>w.trim()).filter(Boolean) : patron ? [patron] : [];
}

let _dragSrcIdx = null;

function _buildFuentesPickerHtml(i, selectedFuentes) {
  const src   = (_cuentasData && _cuentasData.length > 0) ? _cuentasData : _FUENTES_FALLBACK;
  const label = selectedFuentes.length === 0
    ? "Todas las fuentes"
    : `${selectedFuentes.length} fuente${selectedFuentes.length > 1 ? "s" : ""}`;
  const opts = src.map(c => {
    const chk = selectedFuentes.includes(c.fuente) ? "checked" : "";
    return `<label class="fuentes-opt"><input type="checkbox" class="fuente-chk" value="${escHtml(c.fuente)}" ${chk}> ${escHtml(c.nombre||c.fuente)}</label>`;
  }).join("");
  return `<details class="fuentes-picker" data-i="${i}">
    <summary class="fuentes-summary" title="Filtrar por fuente">${escHtml(label)}</summary>
    <div class="fuentes-opts">${opts}</div>
  </details>`;
}

function renderRules() {
  // Build duplicate-word map for all rules
  const wordMap = {};
  _rules.forEach((r, i) => r.palabras.forEach(w => {
    const k = w.toLowerCase();
    if (!wordMap[k]) wordMap[k] = [];
    wordMap[k].push(i);
  }));
  const dupes = new Set(Object.entries(wordMap).filter(([,v]) => v.length > 1).map(([k]) => k));

  const list = document.getElementById("rules-list");
  if (!list) return;
  list.innerHTML = "";
  _rules.forEach((rule, i) => {
    const card = document.createElement("div");
    card.className = "rule-card" + (rule.especial ? " rule-especial" : "");
    card.draggable = true;
    card.dataset.ruleIdx = i;

    const tagsHtml = rule.palabras.map((w, j) => {
      const isDup = dupes.has(w.toLowerCase());
      return `<span class="tag${isDup ? " tag-dup" : ""}" title="${isDup ? "Esta palabra ya está en otra regla" : ""}">
        <span class="tag-label al-mantener" title="Doble clic (o mantener apretado) para editar" ondblclick="editTag(${i},${j})">${escHtml(w)}</span>
        <button class="tag-x" type="button" onclick="removeTag(${i},${j})">×</button>
      </span>`;
    }).join("");

    card.innerHTML = `
      <div class="rule-header">
        <span class="drag-handle" title="Arrastrar para reordenar">⠿</span>
        <span class="rule-num">#${i + 1}</span>
        <input class="rule-cat" data-i="${i}" value="${escHtml(rule.categoria)}" placeholder="Nombre de categoría" list="cat-datalist" autocomplete="off">
        <label class="rule-especial-label" title="Solo aplica a egresos (monto positivo)">
          Solo egresos <input type="checkbox" class="switch rule-solo-egresos-chk" role="switch" data-i="${i}" ${rule.solo_egresos ? "checked" : ""}>
        </label>
        ${_buildFuentesPickerHtml(i, rule.fuentes || [])}
        <button type="button" class="btn btn-sm" onclick="openRulePreview(${i})">▶ Probar</button>
        <button type="button" class="btn btn-danger btn-sm" onclick="removeRule(${i})">✕</button>
      </div>
      <div class="rule-tags" id="tags-${i}">${tagsHtml}</div>
      <div class="rule-add">
        <input class="tag-input" data-i="${i}" placeholder="Escribí una palabra y presioná Enter…"
               onkeydown="addTag(event,${i})">
      </div>`;
    list.appendChild(card);

    // Drag events
    card.addEventListener("dragstart", e => {
      _dragSrcIdx = i;
      card.classList.add("dragging");
      e.dataTransfer.effectAllowed = "move";
    });
    card.addEventListener("dragend", () => card.classList.remove("dragging"));
    card.addEventListener("dragover", e => { e.preventDefault(); card.classList.add("drag-over"); });
    card.addEventListener("dragleave", () => card.classList.remove("drag-over"));
    card.addEventListener("drop", e => {
      e.preventDefault();
      card.classList.remove("drag-over");
      if (_dragSrcIdx === null || _dragSrcIdx === i) return;
      _syncRules();
      const [moved] = _rules.splice(_dragSrcIdx, 1);
      _rules.splice(i, 0, moved);
      _dragSrcIdx = null;
      renderRules();
      clearTimeout(_saveRulesTimer); _doSaveRules();
    });

    // Checkboxes — save immediately (no debounce) so refreshing right after
    // clicking doesn't lose the change.
    card.querySelector(".rule-solo-egresos-chk").addEventListener("change", function() {
      _syncRules();
      clearTimeout(_saveRulesTimer); _doSaveRules();
    });

    // Fuentes picker — update summary text on change
    const picker = card.querySelector(".fuentes-picker");
    picker.querySelectorAll(".fuente-chk").forEach(chk => {
      chk.addEventListener("change", () => {
        const checked = [...picker.querySelectorAll(".fuente-chk:checked")].map(c => c.value);
        picker.querySelector(".fuentes-summary").textContent =
          checked.length === 0 ? "Todas las fuentes" : `${checked.length} fuente${checked.length > 1 ? "s" : ""}`;
        _scheduleSaveRules();
      });
    });
  });
}

function _syncRules() {
  document.querySelectorAll(".rule-cat").forEach((inp, i) => { if (_rules[i]) _rules[i].categoria = inp.value; });
  document.querySelectorAll(".rule-solo-egresos-chk").forEach((chk, i) => { if (_rules[i]) _rules[i].solo_egresos = chk.checked; });
  document.querySelectorAll(".fuentes-picker").forEach((picker, i) => {
    if (!_rules[i]) return;
    _rules[i].fuentes = [...picker.querySelectorAll(".fuente-chk:checked")].map(c => c.value);
  });
}

// Auto-save with debounce
let _saveRulesTimer = null;
async function _doSaveRules() {
  _syncRules();
  const reglas = _rules
    .filter(r => r.categoria.trim() && (r.palabras.length > 0 || r.especial))
    .map(r => ({
      palabras:     r.palabras,
      categoria:    r.categoria,
      especial:     !!r.especial,
      solo_egresos: r.solo_egresos || null,
      fuentes:      r.fuentes || [],
    }));
  const res = await api(`/api/rules`, {
    method: "PUT",
    json: {reglas},
  });
  let n = 0;
  if (res.ok) { try { n = (await res.json()).categorizados || 0; } catch (_) {} }
  showToast(res.ok ? "✓ Reglas guardadas" + (n ? ` · ${n} gastos sin categoría actualizados` : "") : "❌ Error al guardar reglas",
            res.ok ? "ok" : "err", res.ok ? 2500 : 0);
  if (n) { try { loadGastos(); } catch (_) {} }
}
function _scheduleSaveRules() {
  clearTimeout(_saveRulesTimer);
  _saveRulesTimer = setTimeout(_doSaveRules, 800);
}
document.getElementById("rules-list")?.addEventListener("focusout", _scheduleSaveRules);

// ── Rule dry-run preview (shared modal for cat + user modes) ─────────────────
let _previewMode    = "cat"; // "cat" | "user"
let _previewRuleIdx = null;

function openCatPreview(nombre) {
  let idx = _rules.findIndex(r => r.categoria === nombre);
  if (idx === -1) {
    _rules.push({palabras: [], categoria: nombre, especial: false, solo_egresos: false, fuentes: [], patron: null});
    idx = _rules.length - 1;
  }
  openRulePreview(idx);
}

function openRulePreview(i) {
  _syncRules();
  _previewMode    = "cat";
  _previewRuleIdx = i;
  const rule = _rules[i];
  document.getElementById("rp-title").textContent   = `Probar regla: "${rule.categoria || "sin nombre"}"`;
  document.getElementById("rp-col-actual").textContent = "Categoría actual";
  document.getElementById("rp-col-nueva").textContent  = "Nueva";
  document.getElementById("rp-manuales-row").style.display = "";
  document.getElementById("rp-results").innerHTML    = "";
  document.getElementById("rp-footer").style.display = "none";
  _showDialog("rule-preview-modal", closeRulePreview);
}

function openUserRulePreview(i) {
  _syncUserRules();
  _previewMode    = "user";
  _previewRuleIdx = i;
  const rule = _userRules[i];
  document.getElementById("rp-title").textContent   = `Probar regla persona: "${rule.usuario || "sin nombre"}"`;
  document.getElementById("rp-col-actual").textContent = "Persona actual";
  document.getElementById("rp-col-nueva").textContent  = "Nueva";
  document.getElementById("rp-manuales-row").style.display = "none";
  document.getElementById("rp-results").innerHTML    = "";
  document.getElementById("rp-footer").style.display = "none";
  _showDialog("rule-preview-modal", closeRulePreview);
}

function closeRulePreview() {
  _hideDialog("rule-preview-modal");
}

async function runRulePreview() {
  if (_previewRuleIdx === null) return;
  const isCat  = _previewMode === "cat";
  const rule   = isCat ? _rules[_previewRuleIdx] : _userRules[_previewRuleIdx];
  const desde    = document.getElementById("rp-desde").value;
  const hasta    = document.getElementById("rp-hasta").value;
  const manuales = document.getElementById("rp-manuales").checked;
  const btn      = document.getElementById("btn-rp-run");
  btn.disabled = true; btn.textContent = "Buscando…";
  try {
    let url, payload;
    if (isCat) {
      url     = `/api/rules/preview`;
      payload = {regla: {palabras: rule.palabras, categoria: rule.categoria, fuentes: rule.fuentes || [], solo_egresos: !!rule.solo_egresos}, fecha_desde: desde, fecha_hasta: hasta, incluir_manuales: manuales};
    } else {
      url     = `/api/config/usuarios/preview`;
      payload = {regla: {palabras: rule.palabras, usuario: rule.usuario, fuentes: rule.fuentes || []}, fecha_desde: desde, fecha_hasta: hasta};
    }
    const res    = await api(url, {method: "POST", json: payload});
    const data   = await res.json();
    const gastos = data.gastos || [];
    const results = document.getElementById("rp-results");
    const footer  = document.getElementById("rp-footer");
    if (!gastos.length) {
      results.innerHTML = '<p class="rp-empty">No se encontraron movimientos que coincidan con esta regla en el período indicado.</p>';
      footer.style.display = "none";
      return;
    }
    results.innerHTML = `<table class="rp-table">
      <thead><tr>
        <th><input type="checkbox" id="rp-select-all" checked onchange="toggleSelectAllPreview(this.checked)"></th>
        <th>Fecha</th><th>Descripción</th><th>Monto</th>
        <th id="rp-col-actual-th">${escHtml(document.getElementById("rp-col-actual").textContent)}</th>
        <th id="rp-col-nueva-th">${escHtml(document.getElementById("rp-col-nueva").textContent)}</th>
      </tr></thead>
      <tbody>${gastos.map(g => `
        <tr data-id="${g.id}">
          <td><input type="checkbox" class="rp-chk" checked onchange="updateRpCount()"></td>
          <td>${escHtml(_fmtDMY(g.fecha))}</td>
          <td class="rp-desc">${escHtml(g.descripcion)}</td>
          <td class="rp-monto ${g.monto > 0 ? "monto-egreso" : "monto-ingreso"}">${g.monto > 0 ? "" : "+"}${_fmtNum2(Math.abs(g.monto))}</td>
          <td class="rp-cat-actual">${escHtml(g.categoria_actual || "—")}</td>
          <td class="rp-cat-new">${escHtml(g.categoria_nueva)}</td>
        </tr>`).join("")}
      </tbody></table>`;
    footer.style.display = "flex";
    updateRpCount();
  } finally {
    btn.disabled = false; btn.textContent = "🔍 Buscar";
  }
}

function updateRpCount() {
  document.getElementById("rp-count").textContent = document.querySelectorAll(".rp-chk:checked").length;
}

function toggleSelectAllPreview(checked) {
  document.querySelectorAll(".rp-chk").forEach(c => c.checked = checked);
  updateRpCount();
}

async function applySelectedPreview() {
  if (_previewRuleIdx === null) return;
  const isCat = _previewMode === "cat";
  const rule  = isCat ? _rules[_previewRuleIdx] : _userRules[_previewRuleIdx];
  const ids   = [...document.querySelectorAll(".rp-chk:checked")]
    .map(c => parseInt(c.closest("tr").dataset.id)).filter(Boolean);
  if (!ids.length) { showToast("No hay movimientos seleccionados", "err"); return; }
  let res;
  if (isCat) {
    res = await api(`/api/rules/apply-selected`, {
      method: "POST",
      json: {ids, categoria: rule.categoria},
    });
  } else {
    res = await api(`/api/config/usuarios/apply-selected`, {
      method: "POST",
      json: {ids, usuario: rule.usuario},
    });
  }
  const data = await res.json();
  const n    = data.aplicados ?? data.asignados ?? ids.length;
  showToast(`✓ ${n} movimientos ${isCat ? "categorizados" : "asignados"}`, "ok", 2500);
  closeRulePreview();
  loadGastos();
  if (isCat) { loadCategorias(); _refrescarTrasCategorizar(); }
}

// ── Match rules ───────────────────────────────────────────────────────────────
// Sin cuentas cargadas todavía no se muestra ninguna (nada hardcodeado).
const _FUENTES_FALLBACK = [];

function _buildFuenteOpts() {
  const src = _cuentasData.length > 0 ? _cuentasData : _FUENTES_FALLBACK;
  return `<option value="">Cualquier fuente</option>` +
    src.map(c => `<option value="${escHtml(c.fuente)}">${escHtml(c.nombre)}</option>`).join("");
}

// Las cuentas archivadas van siempre al final (y se ven «(archivada)» donde siguen listadas).
function _ordenarArchivadas(cuentas) {
  return [...cuentas.filter(c => !c.archivada), ...cuentas.filter(c => c.archivada)];
}
function _nombreOpcion(c) { return escHtml(c.nombre) + (c.archivada ? " (archivada)" : ""); }
function _populateFuenteSelects() {
  const src = _cuentasData.length > 0 ? _ordenarArchivadas(_cuentasData) : _FUENTES_FALLBACK;
  const optHtml = `<option value="">Fuentes</option>` +
    src.map(c => `<option value="${escHtml(c.fuente)}">${_nombreOpcion(c)}</option>`).join("");
  ["filter-fuente","cf-fuente","cq-filter-fuente","cm-fuente"].forEach(id => {
    const sel = document.getElementById(id);
    if (!sel) return;
    const cur = sel.value;
    // El primer <option> (el vacío: «Fuentes» / «Global») viene del HTML; las cuentas, de acá.
    const vacio = sel.options[0]?.value === "" ? sel.options[0].outerHTML : optHtml.slice(0, optHtml.indexOf("</option>") + 9);
    sel.innerHTML = vacio + src.map(c => `<option value="${escHtml(c.fuente)}">${_nombreOpcion(c)}</option>`).join("");
    if (cur) sel.value = cur;
  });
  // delete-target "Por fuente" optgroup
  const dtGroup = document.querySelector('#delete-target optgroup[label="Por fuente"]');
  if (dtGroup) {
    dtGroup.innerHTML = src.map(c =>
      `<option value="fuente:${escHtml(c.fuente)}">${_nombreOpcion(c)}</option>`
    ).join("");
  }
}

let _matchRules = [];

async function loadMatchRules() {
  const res  = await api(`/api/rules/match`);
  const data = await res.json();
  _matchRules = data.reglas || [];
  renderMatchRules();
}

function renderMatchRules() {
  const list = document.getElementById("match-rules-list");
  if (!list) return;
  list.innerHTML = "";
  _matchRules.forEach((r, i) => {
    const card = document.createElement("div");
    card.className = "match-rule-card";
    card.innerHTML = `
      <div class="match-rule-header">
        <input class="match-nombre" data-i="${i}" value="${escHtml(r.nombre)}" placeholder="Nombre de la regla">
        <div class="u-flex u-gap-04 u-ac">
          <button class="btn btn-sm" onclick="applyOneMatchRule(${i})">✓ Aplicar</button>
          <button class="btn btn-danger btn-sm" onclick="removeMatchRule(${i})">✕</button>
        </div>
      </div>
      <div class="match-sides">
        <div class="match-side">
          <div class="match-side-label">Lado A <span class="match-side-hint">(obligatorio)</span></div>
          <input class="match-patron-a" data-i="${i}" value="${escHtml(r.patron_a)}" placeholder="Patrón en descripción">
          <select class="match-fuente-a" data-i="${i}">${_buildFuenteOpts()}</select>
        </div>
        <div class="match-arrow-col">↔</div>
        <div class="match-side">
          <div class="match-side-label">Lado B <span class="match-side-hint">(opcional, para emparejado)</span></div>
          <input class="match-patron-b" data-i="${i}" value="${escHtml(r.patron_b||"")}" placeholder="Patrón (vacío = cualquiera)">
          <select class="match-fuente-b" data-i="${i}">${_buildFuenteOpts()}</select>
        </div>
      </div>
      <div class="match-rule-footer">
        <label>Ventana <input type="number" class="match-ventana" data-i="${i}" value="${r.ventana_dias??3}" min="0" max="60"> días</label>
        <label>Categoría <input class="match-cat" data-i="${i}" value="${escHtml(r.categoria||"Transferencia")}" placeholder="Transferencia"></label>
      </div>`;

    // Set select values after inserting
    card.querySelector(".match-fuente-a").value = r.fuente_a || "";
    card.querySelector(".match-fuente-b").value = r.fuente_b || "";
    list.appendChild(card);
  });
}

function _syncMatchRules() {
  _matchRules = _matchRules.map((_, i) => ({
    nombre:      document.querySelector(`.match-nombre[data-i="${i}"]`)?.value    || "",
    patron_a:    document.querySelector(`.match-patron-a[data-i="${i}"]`)?.value  || "",
    fuente_a:    document.querySelector(`.match-fuente-a[data-i="${i}"]`)?.value  || "",
    patron_b:    document.querySelector(`.match-patron-b[data-i="${i}"]`)?.value  || "",
    fuente_b:    document.querySelector(`.match-fuente-b[data-i="${i}"]`)?.value  || "",
    ventana_dias:+document.querySelector(`.match-ventana[data-i="${i}"]`)?.value  || 3,
    categoria:   document.querySelector(`.match-cat[data-i="${i}"]`)?.value       || "Transferencia",
  }));
}

let _saveMatchTimer = null;
function _scheduleSaveMatchRules() {
  clearTimeout(_saveMatchTimer);
  _saveMatchTimer = setTimeout(async () => {
    _syncMatchRules();
    const res = await api(`/api/rules/match`, {
      method:"PUT",
      json: {reglas: _matchRules},
    });
    showToast(res.ok ? "✓ Reglas de emparejado guardadas" : "❌ Error al guardar", res.ok ? "ok" : "err", res.ok ? 2000 : 0);
  }, 800);
}
document.getElementById("match-rules-list")?.addEventListener("focusout", _scheduleSaveMatchRules);

function removeMatchRule(i) { _syncMatchRules(); _matchRules.splice(i,1); renderMatchRules(); _scheduleSaveMatchRules(); }

// ── Saldos widget ─────────────────────────────────────────────────────────────
let _widgetCuentas = [];

async function loadSaldos() {
  await _apiConCache(`/api/cuentas`, _renderCuentasHoy);
}
function _renderCuentasHoy(cuentas) {
  _widgetCuentas = cuentas;
  // Reuse the same fetch to keep fuente dropdowns up-to-date
  _cuentasData = _widgetCuentas;
  _populateFuenteSelects();
  _updateHomeSummaryDot();
  // Las tarjetas de crédito tienen su propio widget (abajo, con vencimiento y
  // badge de pagado) — no las repetimos acá o quedan duplicadas.
  renderSaldos(_widgetCuentas.filter(c => c.activa && !c.archivada && c.cuenta_tipo !== "credit_card"));
  // Ya tenemos las cuentas-tarjeta (con su consumo y nombre custom) → render del
  // widget de tarjetas. Se llama siempre, aunque no haya vencimientos PDF: cada
  // tarjeta muestra su consumo scrappeado del período abierto.
  renderVencimientos(_vencData);
}

// Semáforo del Resumen colapsable: rojo si alguna cuenta con scraper está
// desactualizada (atrasada) o con el último run fallido; verde si todas al día.
// Cuentas sin scraper o en curso ("run") no cuentan. Sin cuentas con scraper → oculto.
function _updateHomeSummaryDot() {
  const dot = document.getElementById("home-summary-dot");
  if (!dot) return;
  const conEstado = (_widgetCuentas || []).filter(c => c.activa && !c.archivada && _scraperStatusColor(c));
  if (!conEstado.length) {
    dot.style.display = "none";
    const aviso = document.getElementById("hs-cuentas-aviso"); if (aviso) aviso.hidden = true;
    return;
  }
  const malas = conEstado.filter(c => ["warn", "err"].includes(_scraperStatusColor(c)));
  dot.style.display = "";
  dot.className = "hs-dot " + (malas.length ? "bad" : "ok");
  dot.title = malas.length
    ? "Desactualizadas: " + malas.map(c => c.nombre || c.fuente).join(", ")
    : "Todas las cuentas están al día";
  // En táctil el title no se ve: el detalle va escrito debajo del total
  const aviso = document.getElementById("hs-cuentas-aviso");
  if (aviso) {
    aviso.hidden = !malas.length;
    aviso.textContent = malas.length ? "Desactualizadas: " + malas.map(c => c.nombre || c.fuente).join(", ") : "";
  }
}

function _saldoChipMonto(saldo, moneda) {
  const cls = moneda === "USD" ? "usd-val" : "ars-val";
  const sym = moneda === "USD" ? "U$S" : "$";
  return `<span class="${cls}${saldo < 0 ? " neg" : ""}"><span class="sim">${sym}</span> ${_fmtSaldo(saldo)}</span>`;
}

// Horas entre corridas según el schedule de la instancia.
// "every:Nh" → N ; "HH:MM" (legacy diario) → 24.
function _scheduleIntervalHours(schedule) {
  const m = /^every:(\d+)h$/.exec(schedule || "");
  return m ? parseInt(m[1], 10) : 24;
}

// Estado del último scrape de una cuenta, para la barrita de la home.
//   "err"  (rojo)     → el último run falló (o sesión expirada)
//   "warn" (amarillo) → no corrió a horario (sin OK reciente / nunca corrió)
//   "ok"   (verde)    → corrió OK dentro de la ventana esperada
//   null              → la cuenta no tiene scraper (manual) o está deshabilitado
function _scraperStatusColor(c) {
  if (!c || !c.scraper_estado_inst || !c.scraper_enabled) return null;
  if (c.scraper_estado === "running") return "run";   // azul — corriendo ahora mismo
  if (c.scraper_estado === "error" || c.scraper_estado === "session_expired") return "err";
  const last = c.scraper_ultimo_ok || c.scraper_ultimo_run;
  if (!last) return "warn";  // nunca tuvo un run exitoso
  const iso  = last.endsWith("Z") ? last : last + "Z";  // timestamps guardados en UTC
  const ageH = (Date.now() - new Date(iso).getTime()) / 3600000;
  const interval = _scheduleIntervalHours(c.scraper_schedule);
  // Amarillo si pasaron más de 2 intervalos sin un run exitoso.
  if (ageH > interval * 2) return "warn";
  return "ok";
}

// Tooltip explicativo para la barrita de estado.
function _scraperStatusTitle(c) {
  const st = _scraperStatusColor(c);
  if (!st) return "";
  if (st === "run")  return "Scrape en curso… (se actualiza solo al terminar)";
  const last = c.scraper_ultimo_ok || c.scraper_ultimo_run;
  const when = last ? _fmtTs(last) : "nunca";
  if (st === "err")  return `Último scrape: FALLÓ — ${when}${c.scraper_error_msg ? ` (${c.scraper_error_msg})` : ""}`;
  if (st === "warn") return `Scrape atrasado — último OK: ${when}`;
  return `Último scrape OK — ${when}`;
}

// Mientras alguna cuenta esté con scrape corriendo (chip azul), refrescar solo
// hasta que termine, para que el chip cambie de color sin recargar la página.
let _scrapeRunningTimer = null;
function _scheduleScrapeAutorefresh(cuentas) {
  const anyRunning = (cuentas || []).some(c => _scraperStatusColor(c) === "run");
  if (anyRunning && !_scrapeRunningTimer) {
    _scrapeRunningTimer = setInterval(() => { loadSaldos(); loadVencimientos?.(); }, 8000);
  } else if (!anyRunning && _scrapeRunningTimer) {
    clearInterval(_scrapeRunningTimer);
    _scrapeRunningTimer = null;
  }
}

// Devuelve la cuenta (con campos scraper_*) por fuente, desde el cache del widget.
function _cuentaByFuente(fuente) {
  return (_widgetCuentas || []).find(c => c.fuente === fuente);
}

// Selector de frecuencia del scraper. Valores "every:Nh" (mín 2h, default 4h).
// Si la instancia trae un schedule legacy "HH:MM", lo conserva como opción extra
// para no perderlo hasta que el usuario elija un intervalo.
const SCHEDULE_INTERVALS = [
  ["every:2h",  "Cada 2 horas"],
  ["every:3h",  "Cada 3 horas"],
  ["every:4h",  "Cada 4 horas"],
  ["every:6h",  "Cada 6 horas"],
  ["every:8h",  "Cada 8 horas"],
  ["every:12h", "Cada 12 horas"],
  ["every:24h", "1 vez al día"],
];
function _scheduleSelect(id, current) {
  const cur = current || "every:4h";
  const isLegacy = !/^every:\d+h$/.test(cur);
  let opts = SCHEDULE_INTERVALS.map(([val, lbl]) =>
    `<option value="${val}"${val === cur ? " selected" : ""}>${lbl}</option>`
  ).join("");
  if (isLegacy) {
    opts = `<option value="${escHtml(cur)}" selected>Diario ${escHtml(cur)} (legacy)</option>` + opts;
  }
  return `<select id="${id}">${opts}</select>`;
}

let _hsShowZero = false;
function renderSaldos(cuentas) {
  const widget = document.getElementById("saldos-widget");
  const totals = document.getElementById("hs-totals");
  widget.closest(".hs-card").style.display = cuentas.length ? "" : "none";
  if (!cuentas.length) return;
  _scheduleScrapeAutorefresh(cuentas);   // poll mientras haya scrapes corriendo
  widget.style.display = "";
  let totArs = 0, totUsd = 0;
  cuentas.forEach(c => {
    const m = c.moneda || "ARS";
    if (m !== "USD") totArs += c.saldo || 0;
    if (m === "USD" || m === "MULTI") totUsd += c.saldo_usd || 0;
  });
  totals.innerHTML = `<div>${_saldoChipMonto(totArs, "ARS")}</div>`
    + (totUsd ? `<div>${_saldoChipMonto(totUsd, "USD")}</div>` : "");
  document.getElementById("hs-info-cuentas").innerHTML =
    _saldoChipMonto(totArs, "ARS") + (totUsd ? ` · ${_saldoChipMonto(totUsd, "USD")}` : "");
  const esCero = c => {
    const m = c.moneda || "ARS";
    const a = m !== "USD" ? Math.abs(c.saldo || 0) : 0;
    const u = (m === "USD" || m === "MULTI") ? Math.abs(c.saldo_usd || 0) : 0;
    return a < 0.005 && u < 0.005;
  };
  const rowHtml = c => {
    const moneda  = c.moneda || "ARS";
    const isMulti = moneda === "MULTI";
    const isUsd   = moneda === "USD";
    const sArs    = c.saldo     || 0;
    const sUsd    = c.saldo_usd || 0;

    const montoHtml = isMulti
      ? `${_saldoChipMonto(sArs, "ARS")} · ${_saldoChipMonto(sUsd, "USD")}`
      : isUsd ? _saldoChipMonto(sUsd, "USD") : _saldoChipMonto(sArs, "ARS");

    const editInputs = isMulti ? `
      <div class="u-flex u-col u-gap-02">
        <div class="u-flex u-gap-03 u-ac">
          <span class="u-fs-xs u-muted u-w-26">ARS</span>
          <input class="u-w-80" type="text" inputmode="decimal" id="saldo-input-ars-${c.fuente}" value="${_fmtNum2(sArs)}"
                 onkeydown="if(event.key==='Enter')saveSaldo('${c.fuente}')">
        </div>
        <div class="u-flex u-gap-03 u-ac">
          <span class="u-fs-xs u-muted u-w-26">USD</span>
          <input class="u-w-80" type="text" inputmode="decimal" id="saldo-input-usd-${c.fuente}" value="${_fmtNum2(sUsd)}"
                 onkeydown="if(event.key==='Enter')saveSaldo('${c.fuente}')">
        </div>
      </div>` : `
      <input class="u-w-90" type="text" inputmode="decimal" id="saldo-input-${c.fuente}" value="${_fmtNum2(isUsd ? sUsd : sArs)}"
             onkeydown="if(event.key==='Enter')saveSaldo('${c.fuente}')">`;

    const fechaTitle = c.fecha_actualizacion ? `Actualizado ${_fmtDMY(c.fecha_actualizacion)}` : "Sin datos";
    const scrape     = _scraperStatusColor(c);
    const scrapeCls  = scrape ? ` scrape-${scrape}` : "";
    const scrapeTtl  = scrape ? ` · ${_scraperStatusTitle(c)}` : "";

    // Cuentas AUTO con scraper asignado pueden forzar un refresh desde el chip
    // (sin ir a Config → Cuentas). Manual no aplica: su saldo sale de movimientos.
    const canForceRun = (c.tipo || "auto") !== "manual" && !!c.scraper_estado_inst;
    const refreshBtn = canForceRun
      ? _botonActualizar(c.fuente, c.scraper_estado_inst)
      : "";

    return `
      <div class="saldo-chip" id="saldo-card-${c.fuente}">
        ${refreshBtn}
        <div class="saldo-chip-btn${scrapeCls}">
          <button type="button" class="saldo-chip-name" onclick="toggleSaldoEdit('${c.fuente}')" title="${escHtml(fechaTitle)} — tocá para editar el saldo${escHtml(scrapeTtl)}">${_cuentaIcono(c)?.outerHTML || ""}${escHtml(c.nombre)}</button>
          <button type="button" class="saldo-chip-monto" onclick="_verCuenta('${c.fuente}',_monedaTocada(event))" title="Ver los movimientos de ${escHtml(c.nombre)}">${montoHtml}</button>
        </div>
        <div class="saldo-edit-row" id="saldo-edit-${c.fuente}" style="display:none">
          <span class="saldo-edit-info${scrape === "err" || scrape === "warn" ? " mal" : ""}">${escHtml(fechaTitle)}${escHtml(scrapeTtl)}</span>
          ${editInputs}
          <button class="btn btn-sm btn-primary" onclick="saveSaldo('${c.fuente}')">✓</button>
        </div>
      </div>`;
  };
  const zero = cuentas.filter(esCero);
  widget.innerHTML = cuentas.filter(c => !esCero(c)).map(rowHtml).join("")
    + (zero.length ? `<button type="button" class="hs-zero-toggle" aria-expanded="${_hsShowZero}">${_hsShowZero ? "▾" : "▸"} ${zero.length} cuenta${zero.length === 1 ? "" : "s"} en cero</button>
       <div class="hs-zero"${_hsShowZero ? "" : " hidden"}>${zero.map(rowHtml).join("")}</div>` : "");
  const tg = widget.querySelector(".hs-zero-toggle");
  if (tg) tg.onclick = () => {
    _hsShowZero = !_hsShowZero;
    tg.setAttribute("aria-expanded", String(_hsShowZero));
    tg.textContent = `${_hsShowZero ? "▾" : "▸"} ${zero.length} cuenta${zero.length === 1 ? "" : "s"} en cero`;
    widget.querySelector(".hs-zero").hidden = !_hsShowZero;
  };
}

// Ícono ↺ del botón de actualizar: SVG centrado en su caja, para que al girar
// (.running) rote sobre su centro (el caracter ↺ no queda centrado en la línea).
const _REFRESH_SVG = `<svg viewBox="0 0 24 24" width="14" height="14" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M4.5 12a7.5 7.5 0 1 0 2.2-5.3"/><path d="M4 4v4.5h4.5"/></svg>`;

// Instancias de scraper lanzadas desde esta página que todavía no terminaron.
// Los widgets se redibujan (cambio de solapa, refresco de datos), así que el
// giro del ↺ no puede vivir solo en el botón que se tocó.
const _corriendo = new Set();

function _botonActualizar(fuente, instanceId) {
  const corre = _corriendo.has(instanceId);
  return `<button class="saldo-chip-refresh${corre ? " running" : ""}" data-inst="${instanceId}"${corre ? " disabled" : ""} title="Forzar actualización ahora"
           onclick="event.stopPropagation();runCuentaFromChip('${fuente}',${instanceId})" aria-label="Forzar actualización ahora">${_REFRESH_SVG}</button>`;
}

// Una misma instancia puede alimentar varias cuentas: giran todos sus botones.
function _marcarCorriendo(instanceId, corre) {
  if (corre) _corriendo.add(instanceId);
  else _corriendo.delete(instanceId);
  document.querySelectorAll(`.saldo-chip-refresh[data-inst="${instanceId}"]`).forEach(b => {
    b.disabled = corre;
    b.classList.toggle("running", corre);
  });
}

// Fuerza el scraper de una cuenta desde el chip de saldos (sin pasar por
// Config → Cuentas). Comparte el fetch+toast con runCuentaInstance.
async function runCuentaFromChip(fuente, instanceId) {
  if (_corriendo.has(instanceId)) return;
  try {
    await _runScraperInstanceAndToast(instanceId);
  } catch (e) {
    showToast(e.message, "err", 0, { titulo: `No se pudo actualizar ${_cuentaByFuente(fuente)?.nombre || fuente}`,
      reintentar: () => runCuentaFromChip(fuente, instanceId) });
  } finally {
    refreshAfterDataChange();
  }
}

function toggleSaldoEdit(fuente) {
  const row  = document.getElementById(`saldo-edit-${fuente}`);
  const open = row.style.display === "none";
  row.style.display = open ? "flex" : "none";
  if (open) {
    (document.getElementById(`saldo-input-ars-${fuente}`) ||
     document.getElementById(`saldo-input-${fuente}`))?.select();
  }
}

function _parseNum(s) { return parseFloat(String(s).replace(/\./g,"").replace(",",".")) || 0; }

async function saveSaldo(fuente) {
  const cuenta  = _widgetCuentas.find(c => c.fuente === fuente);
  const moneda  = cuenta?.moneda || "ARS";
  let body = {};
  if (moneda === "MULTI") {
    body.saldo     = _parseNum(document.getElementById(`saldo-input-ars-${fuente}`)?.value);
    body.saldo_usd = _parseNum(document.getElementById(`saldo-input-usd-${fuente}`)?.value);
  } else if (moneda === "USD") {
    body.saldo_usd = _parseNum(document.getElementById(`saldo-input-${fuente}`)?.value);
  } else {
    body.saldo = _parseNum(document.getElementById(`saldo-input-${fuente}`)?.value);
  }
  await api(`/api/cuentas/${fuente}`, {
    method: "PUT",
    json: body,
  });
  loadSaldos();
}

loadSaldos();

// Refresco automático de widgets en background (cada 5 minutos mientras la app está abierta).
// Solo actúa cuando no hay un scrape corriendo (ese caso ya usa _scrapeRunningTimer a 8s).
let _bgRefreshTimer = null;
function _isEditingGastos() {
  const el = document.activeElement;
  // Una fila deslizada (o con el dedo encima) también cuenta: redibujar la lista la cerraría.
  return !!(_panel || _split || _nuevoRow || _deslizada || _toque) || (el && document.getElementById("gastos-body")?.contains(el));
}
function _bgRefresh() {
  const anyRunning = (_widgetCuentas || []).some(c => _scraperStatusColor(c) === "run");
  if (anyRunning) return;
  if (_isEditingGastos()) { loadSaldos(); loadVencimientos?.(); return; }
  refreshAfterDataChange();
}
function _restartBgRefresh() {
  if (_bgRefreshTimer) { clearInterval(_bgRefreshTimer); _bgRefreshTimer = null; }
  _bgRefreshTimer = setInterval(_bgRefresh, 5 * 60 * 1000);   // saldos y vencimientos, cada 5 minutos
}
_restartBgRefresh();

document.addEventListener("visibilitychange", () => {
  if (!document.hidden) _bgRefresh();
});

// ── Vencimientos widget ───────────────────────────────────────────────────────


// Nombre custom de la cuenta (el que edita el usuario en Config → Cuentas).
// Cae al label fijo de la fuente si todavía no se cargaron las cuentas.
function _cuentaNombre(fuente) {
  const c = (_widgetCuentas || []).find(x => x.fuente === fuente);
  return (c && c.nombre) || fuente;
}
function _cuentaShortName(fuente) {
  const c = (_widgetCuentas || []).find(x => x.fuente === fuente);
  return (c && (c.short_name || c.nombre)) || fuente.replace(/_/g, " ");
}
// ── Ícono de cuenta: imagen → emoji → nada (el llamador pone su ícono genérico) ──
function _cuentaData(fuente) {
  return (_widgetCuentas || []).find(x => x.fuente === fuente) || (_cuentasData || []).find(x => x.fuente === fuente) || null;
}
// Devuelve un <span class="cta-ico"> con la imagen o el emoji de la cuenta, o null si no tiene.
function _cuentaIcono(c, extra = "") {
  if (!c || (!c.icono_img && !c.icono_emoji)) return null;
  const s = document.createElement("span");
  s.className = "cta-ico" + (extra ? " " + extra : "");
  if (c.icono_img) {
    const im = document.createElement("img");
    im.alt = ""; im.loading = "lazy";
    im.src = `${BASE}/api/cuentas/${encodeURIComponent(c.fuente)}/icono?v=${c.icono_v || 0}`;
    s.appendChild(im);
  } else { s.classList.add("em"); s.textContent = c.icono_emoji; }
  s.setAttribute("aria-hidden", "true");
  return s;
}
// Si la imagen de una cuenta no carga (archivo que falta, p. ej. tras restaurar
// solo la base) va lo mismo que sin imagen: el emoji o la inicial, no un roto.
document.addEventListener("error", e => {
  const img = e.target;
  const m = img?.tagName === "IMG" && /\/api\/cuentas\/([^/]+)\/icono/.exec(img.src);
  const caja = m && img.closest(".cta-ico, .fte-ico");
  if (!caja) return;
  const fuente = decodeURIComponent(m[1]), c = _cuentaData(fuente);
  caja.classList.add(c?.icono_emoji ? "em" : "ini");
  caja.textContent = c?.icono_emoji || (_cuentaShortName(fuente) || "?").trim().charAt(0).toUpperCase();
  if (!c?.icono_emoji && c?.color) caja.style.background = c.color;
}, true);
// Nombre completo de la cuenta, para líneas de texto y listas (el corto queda para chips angostos).
function _cuentaNombre(fuente) {
  const c = (_widgetCuentas || []).find(x => x.fuente === fuente);
  return (c && c.nombre) || _cuentaShortName(fuente);
}
function _cuentaColor(fuente) {
  const c = (_widgetCuentas || []).find(x => x.fuente === fuente);
  return (c && c.color) || null;
}
// Columna Fuente de la grilla (escritorio): solo el ícono de la cuenta (el suyo si lo
// tiene, si no un cuadrito de su color con la inicial); el nombre va en el tooltip.
// Transferencias y pagos de tarjeta: ícono de origen → ícono de destino.
function _fuenteIco(fuente) {
  const c = _cuentaData(fuente), nom = escHtml(_cuentaNombre(fuente));
  if (c && c.icono_img) return `<span class="fte-ico" role="img" aria-label="${nom}" title="${nom}"><img alt="" loading="lazy" src="${BASE}/api/cuentas/${encodeURIComponent(fuente)}/icono?v=${c.icono_v || 0}"></span>`;
  if (c && c.icono_emoji) return `<span class="fte-ico em" role="img" aria-label="${nom}" title="${nom}">${escHtml(c.icono_emoji)}</span>`;
  const col = _cuentaColor(fuente), ini = escHtml((_cuentaShortName(fuente) || "?").trim().charAt(0).toUpperCase());
  return `<span class="fte-ico ini" role="img" aria-label="${nom}" title="${nom}"${col ? ` style="background:${escHtml(col)}"` : ""}>${ini}</span>`;
}
function _fuenteCelda(g, ico = "") {
  const origen = ico || "";
  if (g.tipo_mov) {
    const eg = _isEgreso(g.monto);
    const sale = eg ? g.fuente : g.par?.fuente, entra = eg ? g.par?.fuente : g.fuente;
    const lado = f => f ? _fuenteIco(f) : '<span class="fte-ico ini" role="img" aria-label="Sin vincular" title="Sin vincular">?</span>';
    return `<span class="fte-fila">${lado(sale)}<span class="fte-flecha" aria-hidden="true">→</span>${lado(entra)}</span>`;
  }
  return `<span class="fte-fila">${_fuenteIco(g.fuente)}${origen}</span>`;
}
// Cuenta como ícono en listas (Transferencias, Duplicados, cuotas); con `archivoOrigen`,
// el origen va como ícono al lado.
function _fuenteBadge(fuente, archivoOrigen) {
  // Ícono de la cuenta (como en la grilla de Movimientos); el nombre va en tooltip y etiqueta.
  return _fuenteIco(fuente) + (archivoOrigen ? _origenIcono(archivoOrigen) : "");
}

const _ORIGEN_SVG = {
  // nube con flecha: bajado del banco por el scraper
  scraper: '<path d="M4.5 12A3 3 0 0 1 4 6.1a4 4 0 0 1 7.7-.9A3 3 0 0 1 12 12"/><path d="M8 7.5v6M6 11.5l2 2 2-2"/>',
  // hoja: resumen de cuenta (PDF)
  resumen: '<path d="M4 1.5h5.5L12.5 4.5v10h-8.5z"/><path d="M6 8h5M6 11h5"/>',
  // lápiz: cargado a mano
  manual: '<path d="M10.5 2.5l3 3-8 8H2.5v-3z"/>',
};
function _origenIcono(archivoOrigen) {
  const tipo = archivoOrigen === "scraper" ? "scraper" : archivoOrigen === "manual" ? "manual" : "resumen";
  const txt = tipo === "scraper" ? "Bajado del banco (día a día, período abierto)"
            : tipo === "manual" ? "Cargado a mano"
            : `Resumen de cuenta: ${archivoOrigen}`;
  return `<span class="badge-origen" role="img" aria-label="${escHtml(txt)}" title="${escHtml(txt)}">` +
    `<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${_ORIGEN_SVG[tipo]}</svg></span>`;
}

// Origen del gasto: 'scraper' (día a día, período abierto), 'manual' (carga a
// mano) o un archivo (resumen PDF — auto-descargado o subido a mano). El
// resumen tiene prioridad: al importarse consolida y borra el duplicado del
// scraper (consolidate_scraper_duplicates), así que si ambos existieran para
// la misma transacción, solo queda el de resumen.
function _origenBadge(archivoOrigen) {
  if (!archivoOrigen || archivoOrigen === "manual") {
    return archivoOrigen === "manual"
      ? `<span class="origen-icon origen-manual" title="Cargado a mano">🖊</span>`
      : "";
  }
  if (archivoOrigen === "scraper") {
    return `<span class="origen-icon origen-scraper" title="Scraping (día a día, período abierto)">🤖</span>`;
  }
  return `<span class="origen-icon origen-resumen" title="Resumen de cuenta: ${escHtml(archivoOrigen)}">📄</span>`;
}

let _vencData = [];  // último payload de vencimientos (para re-render al cargar cuentas)

async function loadVencimientos() {
  try {
    // Necesitamos las cuentas (con estado de scrape) para pintar la barrita de
    // cada chip de tarjeta. Si todavía no están cacheadas, cargarlas primero.
    if (!_widgetCuentas || !_widgetCuentas.length) {
      try { await loadSaldos(); } catch(_) {}
    }
    await _apiConCache(`/api/stats/vencimientos`, data => {
      _vencData = data.vencimientos || [];
      renderVencimientos(_vencData);
    });
    loadVencProximos();
  } catch(e) {
    console.error("loadVencimientos error:", e);
  }
}

const _resumenTarjeta = {};   // último resumen de cada tarjeta, para abrir sus movimientos
function renderVencimientos(items) {
  const widget = document.getElementById("vencimientos-widget");
  items = items || [];

  const today = new Date();
  today.setHours(0, 0, 0, 0);

  // Keep only the most-recent entry per fuente (already ordered DESC by fecha_venc)
  const seen = new Set();
  const deduped = items.filter(v => {
    if (seen.has(v.fuente)) return false;
    seen.add(v.fuente);
    return true;
  });

  // Read visibility / threshold prefs once before the map loop
  const _tUrgente  = getUiPref("dias_urgente");
  const _tPronto   = getUiPref("dias_pronto");
  const _showProx  = getUiPref("venc_show_proximos");
  const _showRg    = getUiPref("venc_show_rg5617");
  const _showPdf   = getUiPref("venc_show_pdf_ref");

  // Info de vencimiento por fuente (se cruza después con las cuentas-tarjeta).
  const vencByFuente = {};

  deduped.forEach(v => {
    const vencDate = new Date(v.fecha_venc + "T00:00:00");
    const diffMs   = vencDate - today;
    const dias     = Math.round(diffMs / 86400000);

    let cls, diasTxt, diasShort;
    if (dias < 0) {
      cls = "vencido";
      diasTxt = `Vencido hace ${-dias} día${-dias === 1 ? "" : "s"}`;
      diasShort = "vencido";
    } else if (dias === 0) {
      cls = "urgente";
      diasTxt = "Vence hoy";
      diasShort = "hoy";
    } else if (dias <= _tUrgente) {
      cls = "urgente";
      diasTxt = `Vence en ${dias} día${dias === 1 ? "" : "s"}`;
      diasShort = `${dias}d`;
    } else if (dias <= _tPronto) {
      cls = "pronto";
      diasTxt = `En ${dias} días`;
      diasShort = `${dias}d`;
    } else {
      cls = "ok";
      diasTxt = `En ${dias} días`;
      diasShort = `${dias}d`;
    }

    const label  = _cuentaNombre(v.fuente);

    // Primary: always show computed sum of egresos from the gastos table.
    // Secondary: if the PDF total is available and differs from the computed sum
    // by more than 0.50, show it as a "PDF: $X" reference line so any
    // discrepancy (missed transactions, parser error) is immediately visible.
    // Use net (egresos − already-imported credits) so the widget shows what
    // you actually owe, consistent with the PDF's TOTAL A PAGAR / SALDO ACTUAL.
    // Fall back to sum_ars for older imports that pre-date the net_ars column.
    const arsSum   = v.net_ars != null ? v.net_ars : (v.sum_ars || 0);
    const usdSum   = v.net_usd != null ? v.net_usd : (v.sum_usd || 0);
    const rg5617   = v.rg5617_ars || 0;   // declared early — used by hasRg below
    // ARS amounts → green, USD amounts → blue
    const arsStr   = arsSum > 0 ? `<span class="venc-ars">$ ${_fmtNum2(arsSum)}</span>` : "";
    const usdStr   = usdSum > 0 ? `<span class="venc-usd"> · U$S ${_fmtNum2(usdSum)}</span>` : "";
    // Store raw values as data-attrs for the RG-5617 toggle (tocar el monto)
    const hasRg = rg5617 > 0.5 && arsSum > 0;
    const montoHtml = (arsStr || usdStr)
      ? `<div class="venc-monto${hasRg ? " venc-monto--has-rg" : ""}"` +
        ` data-ars-full="${arsSum.toFixed(2)}" data-rg5617="${rg5617.toFixed(2)}"` +
        `${hasRg ? ' role="button" tabindex="0" title="Tocar: ver sin RG 5617"' : ""}>${arsStr}${usdStr}</div>` : "";

    const fuenteCls = "venc-fuente";  // name always grey; colour is on the amounts

    // Compare NET (egresos + synthetic credits) against PDF total.
    // When the synthetic "Créditos del resumen" row was inserted correctly,
    // net_ars == total_ars and no amber line appears.  A mismatch means the
    // parser missed something or the PDF total couldn't be extracted at all.
    const arsDiff = v.total_ars != null ? Math.abs((v.net_ars ?? arsSum) - v.total_ars) : 0;
    const usdDiff = v.total_usd != null ? Math.abs((v.net_usd ?? usdSum) - v.total_usd) : 0;
    const pdfArsStr = (v.total_ars != null && arsDiff > 0.5) ? `PDF: $ ${_fmtNum2(v.total_ars)}` : "";
    const pdfUsdStr = (v.total_usd != null && usdDiff > 0.5) ? ` · U$S ${_fmtNum2(v.total_usd)}` : "";
    const pdfHtml = (_showPdf && (pdfArsStr || pdfUsdStr))
      ? `<div class="venc-pdf-ref">${pdfArsStr}${pdfUsdStr}</div>` : "";

    // RG 5617 perception line — grey, shows only the current-period charge
    const rg5617Html = (_showRg && Math.abs(rg5617) > 0.5)
      ? `<div class="venc-rg5617">RG 5617: ${rg5617 < 0 ? "−" : ""}$ ${_fmtNum2(Math.abs(rg5617))}</div>`
      : "";

    // Próximo cierre / próximo vencimiento
    const _fmtD = iso => {
      const [y,m,d] = iso.split("-");
      return `${d}/${m}/${y.slice(2)}`;
    };
    let proxHtml = "";
    if (_showProx && (v.proximo_cierre || v.proximo_venc)) {
      const parts = [];
      if (v.proximo_cierre) parts.push(`cierre ${_fmtD(v.proximo_cierre)}`);
      if (v.proximo_venc)   parts.push(`venc. ${_fmtD(v.proximo_venc)}`);
      proxHtml = `<div class="venc-proximos">Próx. ${parts.join(" · ")}</div>`;
    }

    // Format current due date as DD/MM/YYYY
    const d = vencDate;
    const fechaStr = `${String(d.getDate()).padStart(2,"0")}/${String(d.getMonth()+1).padStart(2,"0")}/${d.getFullYear()}`;

    // Badge de pago: verde = emparejado confirmado; amarillo = "probable"
    // (hay un Pago de Tarjeta por monto cerca del vencimiento, sin emparejar).
    let pagoHtml = "";
    if (v.pago_confirmado) {
      pagoHtml = `<span class="venc-pago-ok" title="Pago confirmado — emparejado con la transferencia">✓</span>`;
    } else if (v.pago_probable) {
      pagoHtml = `<span class="venc-pago-probable" title="Pago probable — hay un Pago de Tarjeta por el mismo monto cerca del vencimiento, pero no está emparejado. Revisá.">✓</span>`;
    }

    const estimadoHtml = v.estimado ? `<div class="venc-proximos">Estimado: falta el resumen PDF</div>` : "";
    const fullCard = `<div class="venc-card ${cls}">
      <div class="${fuenteCls}">${escHtml(label)}${pagoHtml}</div>
      <div class="venc-fecha">${fechaStr}</div>
      <div class="venc-dias">${diasTxt}</div>
      ${montoHtml}
      ${rg5617Html}
      ${pdfHtml}
      ${estimadoHtml}
      ${proxHtml}
    </div>`;

    // Pagada (✓ verde/amarillo): se usa para el badge del chip.
    const pagada    = !!(v.pago_confirmado || v.pago_probable);
    const chipMonto = [
      arsSum > 0 ? `<span class="ars-val">$ ${_fmtNum(arsSum)}</span>` : "",
      usdSum > 0 ? _saldoChipMonto(usdSum, "USD") : "",
    ].filter(Boolean).join(" · ");
    const estimado = !!v.estimado;
    vencByFuente[v.fuente] = { label, estimado, cls, diasTxt, diasShort, pagada, probable: !v.pago_confirmado && !!v.pago_probable, chipMonto, fullCard,
                               fechaStr, proxVenc: v.proximo_venc, id: v.id, ids: v.ids };
    _resumenTarjeta[v.fuente] = vencByFuente[v.fuente];
  });

  // ── Render: una tarjeta por cuenta CC, mostrando SIEMPRE el consumo en vivo ──
  // (suma de egresos del período abierto scrappeada, guardada en cuentas.saldo/
  // saldo_usd). El detalle del último resumen PDF (fecha de cierre/vencimiento)
  // sigue apareciendo al tocar, cuando existe.
  const tarjetas = (_widgetCuentas || []).filter(c => c.cuenta_tipo === "credit_card" && c.activa && !c.archivada);
  const order    = tarjetas.map(c => c.fuente);
  // Fallback: fuentes con vencimiento que no tengan cuenta-tarjeta cacheada.
  // Si la cuenta existe pero fue desactivada explícitamente (👁/🚫 Widget), no
  // la agregamos igual solo porque tiene un resumen PDF viejo.
  deduped.forEach(v => {
    if (order.includes(v.fuente)) return;
    const cta = _cuentaByFuente(v.fuente);
    if (cta && (!cta.activa || cta.archivada)) return;
    order.push(v.fuente);
  });

  widget.closest(".hs-card").style.display = order.length ? "" : "none";
  if (!order.length) { widget.style.display = "none"; return; }
  widget.style.display = "";
  // Total gastado con tarjeta al momento (consumo en vivo de cada tarjeta), igual que el total de Cuentas.
  let totTcArs = 0, totTcUsd = 0;
  order.forEach(f => { const c = _cuentaByFuente(f); if (c) { totTcArs += Math.max(0, c.saldo || 0); totTcUsd += Math.max(0, c.saldo_usd || 0); } });
  document.getElementById("hs-totals-tarjetas").innerHTML = `<div>${_saldoChipMonto(totTcArs, "ARS")}</div>`
    + (totTcUsd ? `<div>${_saldoChipMonto(totTcUsd, "USD")}</div>` : "");
  const impagas = order.filter(f => vencByFuente[f] && !vencByFuente[f].pagada).length;
  // Colapsado, el encabezado muestra el total (igual que Cuentas); lo por pagar se ve en cada tarjeta.
  document.getElementById("hs-info-tarjetas").innerHTML =
    _saldoChipMonto(totTcArs, "ARS") + (totTcUsd ? ` · ${_saldoChipMonto(totTcUsd, "USD")}` : "");
  document.getElementById("hs-info-tarjetas").title = impagas ? `${impagas} por pagar` : "Al día";
  // Semáforo: rojo si el sync de alguna tarjeta falló o está atrasado; amarillo si hay pagos
  // pendientes; verde si todo está al día. Las tarjetas sin scraper no cuentan para el rojo.
  const dotT = document.getElementById("tarjetas-dot");
  if (dotT) {
    const malas = order.map(_cuentaByFuente).filter(c => c && ["warn", "err"].includes(_scraperStatusColor(c)));
    const estado = malas.length ? "bad" : impagas ? "warn" : "ok";
    dotT.style.display = "";
    dotT.className = "hs-dot " + estado;
    dotT.title = estado === "bad" ? "Sync atrasado o fallido: " + malas.map(c => c.nombre || c.fuente).join(", ")
               : estado === "warn" ? `${impagas} por pagar` : "Todo al día";
    dotT.setAttribute("role", "img");
    dotT.setAttribute("aria-label", dotT.title);
  }
  // Primero las impagas (por urgencia), después las pagadas / sin resumen
  const _rank = f => { const x = vencByFuente[f]; return !x || x.pagada ? 9 : ({ vencido: 0, urgente: 1, pronto: 2, ok: 3 })[x.cls]; };
  order.sort((a, b) => _rank(a) - _rank(b));

  widget.innerHTML = order.map(fuente => {
    const cuenta = _cuentaByFuente(fuente);
    const v      = vencByFuente[fuente];
    const nombre = cuenta ? cuenta.nombre : (v ? v.label : fuente);
    const ars    = cuenta ? (cuenta.saldo     || 0) : 0;
    const usd    = cuenta ? (cuenta.saldo_usd || 0) : 0;

    // Monto principal = consumo scrappeado del período abierto.
    let montoHtml;
    if (ars > 0 || usd > 0) {
      const parts = [_saldoChipMonto(ars, "ARS")];
      if (usd > 0) parts.push(_saldoChipMonto(usd, "USD"));
      montoHtml = parts.join(" · ");
    } else if (v && v.chipMonto) {
      // Sin consumo scrappeado todavía → caer al total del resumen PDF (tenue).
      montoHtml = `<span class="venc-chip-pdf">${v.chipMonto}</span>`;
    } else {
      montoHtml = `<span class="venc-chip-empty">—</span>`;
    }

    // Estado del vencimiento (si hay resumen importado).
    const impaga = !!(v && !v.pagada);
    let badge = "";
    // Confirmado (emparejado) vs probable (hay un pago por el monto, sin emparejar): a la vista, no en un title
    if (v && v.probable) badge = `<span class="venc-chip-badge probable">≈ ¿Pagada?</span>`;
    else if (v && v.pagada) badge = `<span class="venc-chip-badge paid">✓ Pagada</span>`;
    else if (v) badge = `<span class="venc-chip-badge ${v.cls}">${escHtml(v.diasTxt)}</span>`;

    // Los montos llevan a los movimientos; el nombre (y el resto de la tarjeta) abre el resumen.
    const verMovs = `Ver los movimientos de ${escHtml(nombre)}`;
    const aMovs = (html, resumen) => `<button type="button" class="venc-ver" onclick="event.stopPropagation();_verTarjeta('${fuente}',_monedaTocada(event),${resumen ? "true" : "false"})" title="${verMovs}">${html}</button>`;
    // Impaga: el monto grande es lo que hay que pagar; el consumo va abajo.
    // Sin consumo scrappeado el monto de abajo es el del resumen.
    const consumo = ars > 0 || usd > 0 || (v && v.chipMonto) ? aMovs(montoHtml, !(ars > 0 || usd > 0)) : montoHtml;
    let cuerpo;
    if (impaga && v.chipMonto) {
      cuerpo = `<span class="hs-due"><span class="venc-chip-monto">${v.estimado ? "≈ " : ""}${aMovs(v.chipMonto, true)}</span><span>${v.fechaStr}</span></span>
        ${v.estimado ? `<span class="hs-card-sub">Estimado: falta el resumen PDF</span>` : ""}
        <span class="hs-card-sub">Consumo del período abierto ${consumo}</span>`;
    } else {
      // «Próx. venc.» siempre en su propia línea: antes iba a continuación del consumo y
      // saltaba de línea solo cuando el consumo era largo (con ARS y USD), quedando
      // distinto de una tarjeta a otra.
      const prox = v && v.proxVenc ? `<span class="hs-card-sub">Próx. venc. ${_fmtDMY(v.proxVenc)}</span>` : "";
      cuerpo = `<span class="hs-card-sub">Consumo ${consumo}</span>${prox}`;
    }

    const scrape    = _scraperStatusColor(cuenta);
    const scrapeCls = scrape ? ` scrape-${scrape}` : "";
    const stateCls  = v ? (v.pagada ? "paid" : v.cls) : "";
    const detail    = v ? v.fullCard
      : `<div class="venc-card"><div class="venc-fuente">${escHtml(nombre)}</div>
           <div class="venc-dias">Sin resumen PDF importado todavía.</div></div>`;
    const ttl = `Consumo scrappeado del período abierto`
      + (scrape ? ` · ${_scraperStatusTitle(cuenta)}` : "")
      + ` — tap para ver el resumen`;

    // Igual que en el widget de saldos: cuentas AUTO con scraper asignado
    // pueden forzar un refresh desde el chip (ver DESIGN.md).
    const canForceRun = cuenta && (cuenta.tipo || "auto") !== "manual" && !!cuenta.scraper_estado_inst;
    const refreshBtn = canForceRun
      ? _botonActualizar(fuente, cuenta.scraper_estado_inst)
      : "";

    return `
    <div class="venc-chipwrap">
      ${refreshBtn}
      <div class="venc-chip ${stateCls}${scrapeCls}" data-fuente="${fuente}" title="${escHtml(ttl)}">
        <span class="venc-chip-head">
          <button type="button" class="venc-chip-name" aria-expanded="false" aria-controls="venc-detail-${fuente}">💳 ${escHtml(nombre)}</button>${badge}
        </span>
        ${cuerpo}
      </div>
      <div class="venc-detail" id="venc-detail-${fuente}" style="display:none">${detail}</div>
    </div>`;
  }).join("");
}

// ── Próximos vencimientos (home): tarjetas + pagos manuales pendientes ──────
let _vencProxInflight = null;
function loadVencProximos() {
  // Se llama desde varios loaders (vencimientos, pagos, mes): unificar las
  // llamadas simultáneas en un solo fetch.
  if (!_vencProxInflight) {
    _vencProxInflight = _loadVencProximos().finally(() => { _vencProxInflight = null; });
  }
  return _vencProxInflight;
}
async function _loadVencProximos() {
  if (!document.getElementById("hoy-pagar")) return;
  const horizonte = getUiPref("venc_proximos_dias");
  const aviso = getUiPref("dias_pronto");
  try {
    await _apiConCache(`/api/vencimientos-proximos?dias=${Math.max(horizonte, aviso, 1)}`,
                       d => { _renderVencProximos(horizonte, d.items || []); _ponerBadge(d.pendientes); });
  } catch (_) { /* sin red: queda lo que había */ }
}
function _renderVencProximos(horizonte, items) {
  _renderHomeAlerts(items);
  _renderHoyPagar(items, horizonte);
}

// Avisos de la solapa Hoy: pagos manuales vencidos sin marcar. Lo próximo a
// vencer ya lo muestra la tarjeta "Para pagar".
function _renderHomeAlerts(items) {
  const box = document.getElementById("hs-alerts");
  if (!box) return;
  box.replaceChildren();
  const ir = (tab, elId) => () => {
    document.querySelector(`.tab[data-tab="${tab}"]`)?.click();
    setTimeout(() => document.getElementById(elId)?.scrollIntoView({ block: "center" }), 150);
  };
  const add = (cls, text, link, fn) => {
    const b = document.createElement("button");
    b.type = "button"; b.className = "hs-alert " + cls; b.onclick = fn;
    const t = document.createElement("span"); t.textContent = text;
    const l = document.createElement("span"); l.className = "hs-alert-link"; l.textContent = link + " →";
    b.append(t, l); box.appendChild(b);
  };
  const venc = items.filter(i => i.dias < 0 && i.tipo !== "tarjeta" && !i.informado).length;
  if (venc) add("danger", `⚠ ${venc} pago${venc === 1 ? "" : "s"} manual${venc === 1 ? "" : "es"} vencido${venc === 1 ? "" : "s"} sin marcar`,
                "Revisar", ir("cuotas", "pagos-table"));
}

function toggleVencDetail(fuente) {
  const d = document.getElementById(`venc-detail-${fuente}`);
  if (!d) return;
  const abrir = d.style.display === "none";
  d.style.display = abrir ? "" : "none";
  d.parentElement.querySelector(".venc-chip-name")?.setAttribute("aria-expanded", String(abrir));
}

// Tocar la tarjeta (nombre incluido) abre o cierra el resumen; los montos frenan el evento.
document.getElementById("vencimientos-widget").addEventListener("click", e => {
  const chip = e.target.closest(".venc-chip[data-fuente]");
  if (chip) toggleVencDetail(chip.dataset.fuente);
});

loadVencimientos();

// Double-click on an ARS amount to toggle the RG-5617-free view
// Tocar el monto alterna con/sin RG 5617 (antes era doble clic, que en iPhone hace zoom)
document.getElementById("vencimientos-widget").addEventListener("click", e => {
  const monto = e.target.closest(".venc-monto--has-rg");
  if (!monto) return;
  e.stopPropagation();
  const full   = parseFloat(monto.dataset.arsFull  || "0");
  const rg5617 = parseFloat(monto.dataset.rg5617   || "0");
  const span   = monto.querySelector(".venc-ars");
  if (!span) return;
  const toggled = monto.classList.toggle("venc-monto--sin-rg");
  if (toggled) {
    const sinRg = full - rg5617;
    span.innerHTML = `$ ${_fmtNum2(sinRg)}<span class="venc-sin-rg-tag"> −RG</span>`;
    monto.title = "Tocar: ver total";
  } else {
    span.textContent = `$ ${_fmtNum2(full)}`;
    monto.title = "Tocar: ver sin RG 5617";
  }
}, true);   // captura: que el toque no abra/cierre la tarjeta

// ── Presupuesto tab ───────────────────────────────────────────────────────────
let _presupItems    = [];  // [{categoria, monto_mensual, moneda}]
let _presupVsActual = [];
let _presupSort     = {col: "gastado", dir: -1};
let _presupTcActual = null;   // TC USD actual (del servidor)
let _presupTcTipo   = "tarjeta";

function sortPresup(col) {
  _toggleSort(_presupSort, col, col === "categoria" ? 1 : -1);
  renderPresupuesto();
}

async function loadPresupuesto() {
  await _mesesListos;
  if (_presupModo() === "anio") { _mostrarPresupModo(); return loadPresupAnio(); }
  _mostrarPresupModo();
  _presupFlechasMes();
  const mes = document.getElementById("presup-mes").value;
  const wrapEsq = document.getElementById("presup-table-wrap");
  if (wrapEsq && !wrapEsq.children.length) _setEsqueleto(wrapEsq);
  const res  = await api(mes ? `/api/presupuesto?mes=${mes}` : `/api/presupuesto`);
  const data = await res.json();
  _presupItems    = data.items || [];
  _presupVsActual = data.vs_actual || [];
  _presupAnualActivo = !!data.anual_activo;
  if (data.tc_actual != null) _presupTcActual = data.tc_actual;
  renderPresupuesto();
  // La de personas puede haberse dibujado antes de saber si hay anuales (cambia sus huecos).
  if (document.querySelector("#presup-u-table-wrap table")) renderPresupuestoUsuario();
  _renderPresupTcRow();
}

// Fila «Dólar para pasar a pesos» de Config → Pagos y período.
function _renderPresupTcRow() {
  const tipoEl = document.getElementById("tc-dolar-tipo");
  if (tipoEl && _presupTcTipo) tipoEl.value = _presupTcTipo;
  const hoyEl = document.getElementById("tc-dolar-hoy");
  if (hoyEl) hoyEl.textContent = _presupTcActual ? `hoy $ ${_fmtNum2(_presupTcActual)}` : "";
}

// Config → Pagos y período → Presupuestos anuales.
let _presupAnualActivo = false;
async function loadPresupAnualConfig() {
  try {
    const res = await api(`/api/config/presupuesto-anual`);
    const el = document.getElementById("presup-anual-activo");
    if (el) el.checked = !!(await res.json()).presup_anual_activo;
  } catch (e) { console.warn("loadPresupAnualConfig:", e); }
}

async function savePresupAnualConfig() {
  const res = await api(`/api/config/presupuesto-anual`, {
    method: "PUT",
    json: { presup_anual_activo: document.getElementById("presup-anual-activo").checked },
  });
  if (!res.ok) throw new Error("No se pudo guardar");
  loadHoy();
  loadPresupuesto();
}

async function loadTcConfig() {
  try {
    const res  = await api(`/api/config/tc-dolar`);
    const data = await res.json();
    _presupTcTipo   = data.tipo   || "tarjeta";
    _presupTcActual = data.tc     || _presupTcActual;
    _renderPresupTcRow();
  } catch(e) { console.warn("loadTcConfig:", e); }
}

async function saveTcConfig() {
  const tipoEl = document.getElementById("tc-dolar-tipo");
  const tipo = tipoEl?.value || "oficial";
  const res = await api(`/api/config/tc-dolar`, {
    method: "PUT",
    json: {tipo},
  });
  if (res.ok) {
    _presupTcTipo = tipo;
    _presupTcActual = null; // force refetch
    await loadTcConfig();    // muestra el dólar de hoy del tipo nuevo
    loadHoy();               // Hoy y Presupuesto se recalculan con el tipo nuevo
    loadPresupuesto();
  } else {
    throw new Error("No se pudo guardar el tipo de dólar");
  }
}

// ── Piezas comunes de las dos tablas de Presupuesto (categoría y persona) ────
function _presupBarCls(pct) { return pct >= 100 ? "over" : pct >= 80 ? "warn" : ""; }
function _presupSigned(n)   { return (n >= 0 ? "+" : "") + _fmtNum2(n); }
// Resumen arriba de la tabla: presupuestado, gastado, diferencia y % usado.
// ── Árbol de categorías: la misma fila en Config → Categorías y en Presupuesto ──
// Chevron (solo padres, pliega sus hijas) + cuadrito + nombre; las hijas van
// sangradas. Lo plegado es uno solo para las dos pantallas: es el mismo árbol.
const _arbolPlegadas = new Set(JSON.parse(localStorage.getItem("arbol-plegadas") || "[]"));
function _arbolPlegar(nombre, redibujar) {
  if (_arbolPlegadas.has(nombre)) _arbolPlegadas.delete(nombre); else _arbolPlegadas.add(nombre);
  localStorage.setItem("arbol-plegadas", JSON.stringify([..._arbolPlegadas]));
  // Redibujar destruye el botón: el foco vuelve a su reemplazo, sin mover la página.
  // Por posición, porque la vista anual en dos tablas repite cada categoría.
  const botones = () => [...document.querySelectorAll("button.arbol-plegar")]
    .filter(b => b.dataset.plegar === nombre && b.offsetParent);
  const pos = botones().indexOf(document.activeElement);
  redibujar();
  if (pos >= 0) botones()[pos]?.focus({ preventScroll: true });
}
function _arbolOculta(padreNombre) { return !!padreNombre && _arbolPlegadas.has(padreNombre); }
// o: {nombre, padre (tiene hijas), hijo, tile (opcional), sub (texto chico opcional), redibujar}
function _arbolNombre(o) {
  const c = document.createElement("span");
  c.className = "arbol-nombre" + (o.hijo ? " is-hijo" : "") + (o.padre ? " is-padre" : "");
  if (o.padre) {
    const abierta = !_arbolPlegadas.has(o.nombre);
    const b = document.createElement("button");
    b.type = "button"; b.className = "arbol-plegar"; b.textContent = "›";
    b.dataset.plegar = o.nombre;
    b.setAttribute("aria-expanded", String(abierta));
    b.setAttribute("aria-label", (abierta ? "Plegar " : "Desplegar ") + o.nombre);
    b.onclick = e => { e.stopPropagation(); b.focus({ preventScroll: true }); _arbolPlegar(o.nombre, o.redibujar); };
    c.append(b);
  } else if (!o.hijo) {
    const esp = document.createElement("span"); esp.className = "arbol-plegar"; esp.setAttribute("aria-hidden", "true");
    c.append(esp);
  }
  c.append(o.tile || _catTile(o.nombre));
  const txt = document.createElement("span"); txt.className = "arbol-txt";
  const n = document.createElement(o.padre ? "strong" : "span"); n.textContent = o.nombre; n.title = o.nombre;
  txt.append(n);
  if (o.sub) { const sb = document.createElement("span"); sb.className = "arbol-sub"; sb.textContent = o.sub; txt.append(sb); }
  c.append(txt);
  return c;
}

function _presupSummaryHtml(totalPresup, totalGastado, extra = "") {
  const diff = totalPresup - totalGastado;
  const pct  = totalPresup > 0 ? Math.round(totalGastado / totalPresup * 100) : 0;
  return `
    <div class="presup-summary">
      <span>Presupuestado: <strong class="monto-presup">${_fmtNum2(totalPresup)}</strong></span>
      <span>Gastado: <strong>${_fmtNum2(totalGastado)}</strong></span>
      <span class="${diff >= 0 ? "presup-diff-pos" : "presup-diff-neg"}">
        Diferencia: <strong>${_presupSigned(diff)}</strong>
      </span>
      ${totalPresup > 0 ? `<span class="u-muted">${pct}% utilizado</span>` : ""}
      ${extra}
    </div>`;
}
// Encabezado ordenable: primera columna (Categoría/Persona) + las numéricas.
function _presupHeadHtml(sortFn, state, firstKey, firstLabel) {
  const th = (key, label) =>
    `<th class="th-sort" onclick="${sortFn}('${key}')">${label} <span class="sort-ind">${_sortArrow(state, key)}</span></th>`;
  return `<thead><tr>
          ${th(firstKey, firstLabel)}
          ${th("presupuesto", "Presupuesto")}
          ${th("gastado", "Gastado")}
          ${th("diferencia", "Diferencia")}
          <th>Progreso</th>
          <th></th>
        </tr></thead>`;
}
// Celdas Diferencia y Progreso de una fila (o del total, con `strong`).
function _presupDiffProgressCells(budget, gastado, diferencia, strong = false) {
  const pct  = budget > 0 ? Math.round(gastado / budget * 100) : 0;
  const diff = budget > 0 ? _presupSigned(diferencia) : "—";
  const cls  = budget > 0 ? (diferencia >= 0 ? "presup-diff-pos" : "presup-diff-neg") : "";
  return `<td class="${cls}">${strong ? `<strong>${diff}</strong>` : diff}</td>
            <td>
              ${budget > 0 ? `
                <div class="progress-bar-wrap"><div class="progress-bar ${_presupBarCls(pct)}" style="width:${Math.min(pct, 100)}%"></div></div>
                <span class="presup-pct">${pct}%</span>
              ` : "—"}
            </td>`;
}
// Fila de total al pie.
function _presupFootHtml(totalPresup, totalGastado, presupCell) {
  return `<tfoot>
        <tr class="presup-total-row">
          <td><strong>Total</strong></td>
          <td>${presupCell}</td>
          <td><strong class="u-num">${_fmtNum2(totalGastado)}</strong></td>
          ${_presupDiffProgressCells(totalPresup, totalGastado, totalPresup - totalGastado, true)}
          <td></td>
        </tr>
      </tfoot>`;
}

// Texto con un monto presupuestado adentro, en el color de Apariencia → Presupuesto.
function _detPresup(antes, monto, despues) {
  const m = Object.assign(document.createElement("span"), { className: "monto-presup", textContent: monto });
  // En un solo <span>: .li-sub reparte en columnas cada hijo suelto.
  const todo = document.createElement("span"); todo.append(antes, m, despues);
  return [todo];
}

// ── Presupuesto en celular: fila de lectura + panel ───────────────────────────
// filas: [{nombre, tile, budget, gastado, indent, padre, abrir(origen)}]
function _presupLista(filas) {
  const lista = document.createElement("div");
  lista.className = "presup-lista";
  filas.forEach(f => {
    const pct = f.budget > 0 ? Math.round(f.gastado / f.budget * 100) : 0;
    const det = f.budget > 0
      ? _detPresup(`${_fmtNum2(f.gastado)} de `, _fmtNum2(f.budget), ` · ${pct}%`)
      : [document.createTextNode(`${_fmtNum2(f.gastado)} · sin presupuesto`)];
    const diff = f.budget - f.gastado;
    const fila = _listRow(f.nombre, det, f.budget > 0 ? _presupSigned(diff) : "—", f.tile ? _catTile(f.nombre) : null);
    if (f.budget > 0) {   // barra de avance a todo el ancho, debajo del detalle
      const pista = document.createElement("span"); pista.className = "progress-bar-wrap";
      const barra = document.createElement("span"); barra.className = "progress-bar " + _presupBarCls(pct);
      barra.style.width = Math.min(pct, 100) + "%";
      pista.appendChild(barra);
      fila.querySelector(".li-main").appendChild(pista);
    }
    if (f.extra) {   // segundo renglón de detalle, antes de la barra
      const s = document.createElement("div"); s.className = "li-sub"; s.append(f.extra);
      fila.querySelector(".li-sub").after(s);
    }
    fila.classList.add("presup-fila");
    if (f.indent) fila.classList.add("is-child");
    if (f.padre) fila.classList.add("is-parent");
    if (f.budget > 0) fila.querySelector(".li-amount").classList.add(diff >= 0 ? "presup-diff-pos" : "presup-diff-neg");
    if (f.abrir) {   // sin `abrir` la fila es de solo lectura
      fila.setAttribute("role", "button"); fila.tabIndex = 0;
      fila.setAttribute("aria-label", f.rotulo || `${f.nombre}: editar presupuesto`);
      fila.onclick = () => f.abrir(fila);
      fila.onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); f.abrir(fila); } };
    }
    lista.appendChild(fila);
  });
  return lista;
}

function _panelPresupCat(r, budget, origen) {
  const cat = r.categoria;
  const info = document.createElement("p"); info.className = "gp-original";
  info.textContent = `Gastado este ${r.anual ? "año" : "mes"}: ${_fmtNum2(r.gastado || 0)}` +
    (r.moneda_presup === "USD" && r.gastado_usd ? ` (U$S ${_fmtNum2(r.gastado_usd)})` : "");
  const acciones = [];
  if (r.gastado && !r.anual) acciones.push({ label: "🔍 Ver gastos", onClick: cerrar => { cerrar(); jumpToGastosFromPresup(cat); } });
  if (r.tiene_hijos) {
    const nota = document.createElement("p"); nota.className = "gp-original";
    nota.append(..._detPresup("Su presupuesto (", budget > 0 ? _fmtNum2(budget) : "—", ") es la suma de sus subcategorías."));
    _abrirPanel("panel-presup", cat, [info, nota], acciones, origen);
    return;
  }
  const item = _presupItems.find(it => it.categoria === cat);
  const moneda = item ? (item.moneda || "ARS") : (r.moneda_presup === "USD" ? "USD" : "ARS");
  const monto = Object.assign(document.createElement("input"), { type: "text", inputMode: "decimal", autocomplete: "off",
    value: _fmtAmountInput(moneda === "USD" ? (r.monto_usd || item?.monto_mensual || 0) : budget) });
  monto.onfocus = () => monto.select();
  const mon = document.createElement("select");
  mon.append(new Option("Pesos (ARS)", "ARS"), new Option("Dólares (USD)", "USD"));
  mon.value = moneda;
  if (item) acciones.unshift({ label: "🗑 Quitar", aparte: true, onClick: cerrar => { cerrar(); removePresupItem(cat); } });
  acciones.push({ label: "💾 Guardar", primary: true, onClick: cerrar => {
    updatePresupItem(cat, monto.value);
    const it = _presupItems.find(x => x.categoria === cat);
    if (it) it.moneda = mon.value;
    cerrar();
    savePresupuesto();
  } });
  const per = _presupPeriodoSel(r.anual ? "anual" : "mensual");
  const campoMonto = _campoPanel(`Presupuesto ${per.value}`, monto);
  per.onchange = () => _presupRotular(campoMonto, per.value);
  if (_presupAnualActivo) acciones[acciones.length - 1].onClick = cerrar => {
    updatePresupItem(cat, monto.value);
    let it = _presupItems.find(x => x.categoria === cat);
    if (!it) _presupItems.push(it = { categoria: cat, monto_mensual: 0 });
    it.moneda = mon.value;
    it.periodo = per.value;
    cerrar();
    savePresupuesto();
  };
  _abrirPanel("panel-presup", cat,
    [...(_presupAnualActivo ? [_campoPanel("Período", per)] : []), campoMonto, _campoPanel("Moneda", mon), info],
    acciones, origen);
}

function _presupPeriodoSel(valor) {
  const s = document.createElement("select");
  s.append(new Option("Mensual", "mensual"), new Option("Anual", "anual"));
  s.value = valor;
  return s;
}
// Cambia el texto del campo del monto («Presupuesto anual» / «mensual»).
function _presupRotular(campo, periodo) {
  const texto = [...campo.childNodes].find(n => n.textContent.startsWith("Presupuesto"));
  if (texto) texto.textContent = `Presupuesto ${periodo}`;
}

function _panelPresupUsr(usuario, budget, gastado, origen) {
  const monto = Object.assign(document.createElement("input"), { type: "text", inputMode: "decimal", autocomplete: "off", value: _fmtAmountInput(budget) });
  monto.onfocus = () => monto.select();
  const info = document.createElement("p"); info.className = "gp-original";
  info.textContent = `Gastado este mes: ${_fmtNum2(gastado)}`;
  const acciones = [];
  if (_presupUItems.some(it => it.usuario === usuario))
    acciones.push({ label: "🗑 Quitar", aparte: true, onClick: cerrar => { cerrar(); removePresupUItem(usuario); } });
  acciones.push({ label: "💾 Guardar", primary: true, onClick: cerrar => {
    updatePresupUItem(usuario, monto.value); cerrar(); savePresupuestoUsuario();
  } });
  _abrirPanel("panel-presup-u", usuario, [_campoPanel("Presupuesto mensual", monto), info], acciones, origen);
}

function renderPresupuesto() {
  // Con presupuestos anuales, esas categorías van en su propio bloque.
  const anuales = _presupVsActual.filter(r => r.anual);
  const nombresAnuales = new Set(anuales.map(r => r.categoria));
  const vsActual = _presupVsActual.filter(r => !r.anual);
  const wrap = document.getElementById("presup-table-wrap");
  if (!_presupVsActual.length && !_presupItems.length) {
    _setEmpty(wrap, { titulo: "Sin categorías este mes", texto: "No hay categorías con gastos ni presupuesto en este mes." }, { label: "Agregar categoría", onClick: () => document.getElementById("btn-add-presup-row").click() });
    return;
  }

  const budgetMap    = {};
  const budgetMoneda = {};
  _presupItems.forEach(it => {
    // Anual con la opción apagada: cuenta la doceava parte.
    budgetMap[it.categoria]    = it.periodo === "anual" && !_presupAnualActivo
      ? it.monto_mensual / 12 : it.monto_mensual;
    budgetMoneda[it.categoria] = it.moneda || "ARS";
  });

  const rawRows = _presupVsActual.length ? vsActual.slice() : _presupItems.map(it => {
    const isUsdItem = (it.moneda || "ARS") === "USD";
    return {
      categoria: it.categoria, presupuesto: it.monto_mensual, gastado: 0,
      diferencia: it.monto_mensual, pct: null,
      parent: _catParentOf[it.categoria] || null,
      tiene_hijos: (_catHierarchy[it.categoria] || []).length > 0,
      ...(isUsdItem ? {moneda_presup: "USD", monto_usd: it.monto_mensual, gastado_usd: 0} : {}),
    };
  });

  // Merge: categorías agregadas al presupuesto que todavía no tienen gasto (no
  // están en vs_actual) deben aparecer igual, anidadas bajo su padre si son
  // subcategoría. Sin esto, agregar una categoría/subcategoría sin gasto no se ve.
  const _present = new Set(rawRows.map(r => r.categoria));
  _presupItems.forEach(it => {
    if (_present.has(it.categoria) || nombresAnuales.has(it.categoria)) return;
    const _isUsd = (it.moneda || "ARS") === "USD";
    rawRows.push({
      categoria: it.categoria, presupuesto: it.monto_mensual, gastado: 0,
      diferencia: it.monto_mensual, pct: null,
      parent: _catParentOf[it.categoria] || null,
      tiene_hijos: (_catHierarchy[it.categoria] || []).length > 0,
      ...(_isUsd ? {moneda_presup: "USD", monto_usd: it.monto_mensual, gastado_usd: 0} : {}),
    });
    _present.add(it.categoria);
  });
  // Asegurar la fila del padre de toda subcategoría mostrada, para que anide
  // (aunque el padre no tenga gasto ni presupuesto propio).
  rawRows.slice().forEach(r => {
    const par = r.parent;
    if (par && !_present.has(par)) {
      rawRows.push({
        categoria: par, presupuesto: 0, gastado: 0, diferencia: 0, pct: null,
        parent: _catParentOf[par] || null, tiene_hijos: true,
      });
      _present.add(par);
    }
  });

  // Build tree: group children under their parents
  const byParent = {};
  rawRows.forEach(r => {
    if (r.parent) (byParent[r.parent] = byParent[r.parent] || []).push(r);
  });

  // Sort top-level rows by user-chosen column
  const topLevel = rawRows.filter(r => !r.parent);
  topLevel.sort(_cmpBy(_presupSort.col, _presupSort.dir));

  // Flatten: each top-level row followed by its children (always sorted by gastado desc)
  const rows = [];
  topLevel.forEach(r => {
    rows.push({...r, _indent: false});
    const kids = (byParent[r.categoria] || []).slice().sort((a, b) => (b.gastado||0) - (a.gastado||0));
    kids.forEach(c => rows.push({...c, _indent: true}));
  });
  // Orphans: have a parent but parent not in this result — show flat
  const seen = new Set(rows.map(r => r.categoria));
  rawRows.filter(r => !seen.has(r.categoria))
         .sort((a, b) => (b.gastado||0) - (a.gastado||0))
         .forEach(r => rows.push({...r, _indent: false}));

  anuales.sort(_cmpBy(_presupSort.col, _presupSort.dir));

  // Totals: skip indented (child) rows to avoid double-counting
  // presupuesto y gastado ya están en ARS (las filas USD tienen su equivalente convertido)
  let totalPresup = 0, totalGastado = 0;
  let totalPresupUsd = 0, totalGastadoUsd = 0;
  const hasUsdRows = rows.some(r => r.moneda_presup === "USD");
  rows.filter(r => !r._indent).forEach(r => {
    totalPresup  += r.presupuesto > 0 ? r.presupuesto : (budgetMap[r.categoria] || 0);
    totalGastado += r.gastado || 0;
    if (r.moneda_presup === "USD") {
      totalPresupUsd  += r.monto_usd   || 0;
      totalGastadoUsd += r.gastado_usd || 0;
    }
  });
  const tcNote = hasUsdRows && _presupTcActual
    ? `<span class="u-muted u-fs-sm">TC ${_presupTcTipo}: $${_fmtNum2(_presupTcActual)} · USD presup: U$D ${_fmtNum2(totalPresupUsd)} · USD real: U$D ${_fmtNum2(totalGastadoUsd)}</span>`
    : "";
  const summaryHtml = _presupVsActual.length ? _presupSummaryHtml(totalPresup, totalGastado, tcNote) : "";

  // Celular e iPad: lista de lectura con barra; tocar una fila abre el panel.
  if (_mqLista.matches) {
    wrap.innerHTML = summaryHtml;
    const fila = r => {
      const budget = r.presupuesto > 0 ? r.presupuesto : (r.anual ? 0 : budgetMap[r.categoria] || 0);
      return { nombre: r.categoria, tile: true, budget, gastado: r.gastado || 0, indent: r._indent,
               padre: r.tiene_hijos, abrir: origen => _panelPresupCat(r, budget, origen) };
    };
    wrap.appendChild(_presupLista(rows.map(fila)));
    if (anuales.length) {
      wrap.appendChild(_presupTituloAnuales());
      wrap.appendChild(_presupLista(anuales.map(fila)));
    }
    return;
  }

  const filasVis = rows.filter(r => !(r._indent && _arbolOculta(r.parent)));
  const todas = [...filasVis, ...anuales];
  const filaHtml = (r, fi) => {
    const budget = r.presupuesto > 0 ? r.presupuesto : (r.anual ? 0 : budgetMap[r.categoria] || 0);
    // Gastado cell: for USD rows show ARS equiv + raw USD
    const gastadoCell = r.moneda_presup === "USD" && r.gastado_usd
      ? `<span class="u-num">${_fmtNum2(r.gastado)}</span>
         <span class="presup-usd-hint">U$D ${_fmtNum2(r.gastado_usd)}</span>`
      : `<span class="u-num">${_fmtNum2(r.gastado)}</span>`;
    return `<tr${r._indent ? " class=\"presup-child-row\"" : ""}>
      <td data-arbol="${fi}"></td>
      <td>${_presupBudgetCell(r, budget)}</td>
      <td>${gastadoCell}</td>
      ${_presupDiffProgressCells(budget, r.gastado, r.diferencia)}
      <td class="presup-actions">
        ${r.gastado && !r.anual ? `<button class="btn btn-sm presup-jump-btn" title="Ver gastos de esta categoría en la tab Gastos"
                data-presup-jump="${escHtml(r.categoria)}">🔍</button>` : `<span class="presup-act-spacer"></span>`}
        ${!r.tiene_hijos ? `<button class="btn btn-sm btn-danger"
                onclick="removePresupItem('${escHtml(r.categoria)}')">✕</button>` : `<span class="presup-act-spacer"></span>`}
      </td>
    </tr>`;
  };
  const huecos = `<span class="presup-moneda-spacer" aria-hidden="true"></span>` +
    (_presupAnualActivo ? `<span class="presup-moneda-spacer" aria-hidden="true"></span>` : "");
  wrap.innerHTML = summaryHtml + `
    <div class="table-wrap">
    <table class="presup-table presup-budget presup-arbol">
      ${_presupHeadHtml("sortPresup", _presupSort, "categoria", "Categoría")}
      <tbody>
        ${filasVis.map(filaHtml).join("")}
      </tbody>
      ${_presupFootHtml(totalPresup, totalGastado,
        `<span class="u-flex u-ac u-gap-03 u-jend"><strong class="u-num">${_fmtNum2(totalPresup)}</strong>${huecos}</span>`)}
    </table>
    </div>`;
  if (anuales.length) {
    wrap.appendChild(_presupTituloAnuales());
    wrap.insertAdjacentHTML("beforeend", `
      <div class="table-wrap">
      <table class="presup-table presup-budget presup-arbol">
        ${_presupHeadHtml("sortPresup", _presupSort, "categoria", "Categoría")}
        <tbody>${anuales.map((r, i) => filaHtml(r, filasVis.length + i)).join("")}</tbody>
      </table>
      </div>`);
  }

  wrap.querySelectorAll("td[data-arbol]").forEach(td => {
    const r = todas[+td.dataset.arbol];
    td.append(_arbolNombre({ nombre: r.categoria, padre: r.tiene_hijos, hijo: r._indent, redibujar: renderPresupuesto }));
  });
  // Wire "↗ ver gastos" buttons (data-attr + .onclick: robusto ante apóstrofos en la categoría)
  wrap.querySelectorAll("[data-presup-jump]").forEach(b => {
    b.onclick = () => jumpToGastosFromPresup(b.dataset.presupJump);
  });
}

function _presupTituloAnuales() {
  const d = document.createElement("div"); d.className = "presup-section-header u-mt-2";
  const h = document.createElement("h3"); h.className = "presup-section-title";
  h.textContent = `Anuales · ${(document.getElementById("presup-mes").value || "").slice(0, 4)}`;
  d.append(h);
  return d;
}

// Celda del monto: editable en las hojas; en los padres, la suma de las hijas.
function _presupBudgetCell(r, budget) {
  const isUsd = r.moneda_presup === "USD";
  const usdBadge = isUsd ? `<span class="presup-usd-badge">USD</span>` : "";
  if (r.tiene_hijos) {
    return `<span class="u-flex u-ac u-gap-03 u-jend">
      <span class="presup-auto-val" title="Suma de los presupuestos de las subcategorías">${budget > 0 ? _fmtNum2(budget) : "—"}</span>${usdBadge}
      <span class="presup-moneda-spacer" aria-hidden="true"></span>
      ${_presupAnualActivo ? `<span class="presup-moneda-spacer" aria-hidden="true"></span>` : ""}
    </span>`;
  }
  const cat = escHtml(r.categoria);
  const item = _presupItems.find(it => it.categoria === r.categoria);
  const moneda = item ? (item.moneda || "ARS") : (isUsd ? "USD" : "ARS");
  const monedaSel = `<select class="presup-moneda-sel" title="Moneda del presupuesto"
       onchange="updatePresupMoneda('${cat}',this.value)">
       <option value="ARS"${moneda === "ARS" ? " selected" : ""}>ARS</option>
       <option value="USD"${moneda === "USD" ? " selected" : ""}>USD</option>
     </select>`;
  const periodoSel = _presupAnualActivo ? `<select class="presup-moneda-sel" title="Período del presupuesto"
       onchange="updatePresupPeriodo('${cat}',this.value)">
       <option value="mensual"${r.anual ? "" : " selected"}>Mes</option>
       <option value="anual"${r.anual ? " selected" : ""}>Año</option>
     </select>` : "";
  return `<span class="u-flex u-ac u-gap-03 u-jend${isUsd ? " u-fwrap" : ""}">
    <input type="text" inputmode="decimal" class="presup-input" aria-label="Presupuesto de ${cat}" data-cat="${cat}"
           value="${_fmtAmountInput(isUsd ? (r.monto_usd || 0) : budget)}"
           onfocus="this.select()"
           onchange="updatePresupItem('${cat}',this.value)" />
    ${monedaSel}
    ${periodoSel}
    ${isUsd && budget > 0 && _presupTcActual ? `<span class="presup-usd-hint">≈ $${_fmtNum2(budget)}</span>` : ""}
  </span>`;
}

function updatePresupPeriodo(categoria, periodo) {
  let it = _presupItems.find(x => x.categoria === categoria);
  if (!it) _presupItems.push(it = { categoria, monto_mensual: 0, moneda: "ARS" });
  it.periodo = periodo;
  savePresupuesto();
}

// ── Presupuesto → Año: los doce períodos de un año ───────────────────────────
// Computadora y iPad: tabla categoría × mes, editable celda por celda.
// Celular: solo lectura (lista de meses o de categorías).
let _presupAnioData = null, _presupAnioSel = null, _presupAnioCel = "meses";
// Ancho desde el que entran los doce meses en una sola tabla.
const _PA_ANCHO = 800;
let _presupAnioAngosto = false;
const _MESES_CORTOS = ["Ene","Feb","Mar","Abr","May","Jun","Jul","Ago","Sep","Oct","Nov","Dic"];

function _presupModo() { return getUiPref("presup_vista") === "anio" ? "anio" : "mes"; }

function _mostrarPresupModo() {
  const anio = _presupModo() === "anio";
  document.querySelectorAll("[data-presup-modo]").forEach(b => {
    const activa = b.dataset.presupModo === (anio ? "anio" : "mes");
    b.classList.toggle("active", activa);
    b.setAttribute("aria-selected", String(activa));
  });
  document.querySelector(".presup-mes-nav").hidden = anio;
  document.querySelector(".presup-anio-nav").hidden = !anio;
  document.getElementById("presup-vista-mes").hidden = anio;
  document.getElementById("presup-vista-anio").hidden = !anio;
}

function _setPresupModo(modo) {
  const stored = JSON.parse(localStorage.getItem("ui_prefs") || "{}");
  stored.presup_vista = modo;
  localStorage.setItem("ui_prefs", JSON.stringify(stored));
  if (modo === "anio") _presupAnioSel = null;   // arranca en el año del mes elegido
  loadPresupuesto();
  if (modo === "mes") { loadTcConfig(); loadPresupuestoUsuario(); }
}

// Abre la vista «Mes» en el período `mes`.
function _abrirPresupMes(mes) {
  const sel = document.getElementById("presup-mes");
  if (![...sel.options].some(o => o.value === mes)) sel.add(new Option(_fmtMes(mes), mes));
  sel.value = mes;
  _setPresupModo("mes");
}

async function loadPresupAnio() {
  const wrap = document.getElementById("presup-vista-anio");
  if (!_presupAnioSel)
    _presupAnioSel = +(document.getElementById("presup-mes").value || _periodoActual).slice(0, 4);
  document.getElementById("presup-anio").textContent = _presupAnioSel;
  document.getElementById("presup-anio-sig").disabled = _presupAnioSel > +_periodoActual.slice(0, 4);
  if (!wrap.children.length) _setEsqueleto(wrap);
  const anio = _presupAnioSel;
  const res = await api(`/api/presupuesto/anual?anio=${anio}`);
  if (!res.ok) { _setEmpty(wrap, { titulo: "No se pudo cargar el año", texto: "Probá de nuevo en un momento." }, { label: "Reintentar", onClick: loadPresupAnio }); return; }
  const data = await res.json();
  if (anio !== _presupAnioSel) return;   // ya se pidió otro año
  _presupAnioData = data;
  renderPresupAnio();
}

// Monto abreviado de una celda: 1,96M · 350K (con dólares, «U$S 500»).
function _fmtKM(v, moneda) {
  const n = Math.abs(+v || 0);
  const txt = n >= 1e6 ? (v / 1e6).toLocaleString("es-AR", { maximumFractionDigits: n >= 1e7 ? 1 : 2 }) + "M"
            : n >= 1e3 ? Math.round(v / 1e3).toLocaleString("es-AR") + "K"
            : String(Math.round(v || 0));
  return moneda === "USD" ? "U$S " + txt : txt;
}

// Orden de las tablas anuales: por nombre o por el total gastado, como en Mes.
let _presupAnioSort = { col: "total", dir: -1 }, _presupAnioUSort = { col: "total", dir: -1 };
function sortPresupAnio(col, personas) {
  _toggleSort(personas ? _presupAnioUSort : _presupAnioSort, col, col === "total" ? -1 : 1);
  renderPresupAnio();
}
function _presupAnioCmp(data, orden) {
  const gastado = f => f.meses.reduce((s, m, i) => s + (data.meses[i] <= _periodoActual ? m.gastado : 0), 0);
  const nombre = (a, b) => a.categoria.localeCompare(b.categoria, "es");
  return orden.col === "total"
    ? (a, b) => (gastado(a) - gastado(b)) * orden.dir || nombre(a, b)
    : (a, b) => nombre(a, b) * orden.dir;
}

// Filas en orden de árbol y totales por mes (lo anual no suma a los meses).
function _presupAnioCuentas(data) {
  const nombres = new Set(data.filas.map(f => f.categoria));
  const cmp = _presupAnioCmp(data, _presupAnioSort);
  const filas = [];
  const agregar = (f, nivel, padre) => {
    filas.push({ ...f, nivel, padre });
    data.filas.filter(h => h.parent === f.categoria).sort(cmp)
      .forEach(h => agregar(h, nivel + 1, f.categoria));
  };
  data.filas.filter(f => !f.parent || !nombres.has(f.parent)).sort(cmp).forEach(f => agregar(f, 0, null));
  const meses = data.meses.map((mes, i) => {
    let presup = 0, gasto = 0;
    filas.forEach(f => {
      const c = f.meses[i];
      if (f.nivel === 0 && !c.anual) { presup += c.presupuesto; gasto += c.gastado; }
    });
    // Gasto total: lo del mes más lo de las categorías anuales en ese mes (como en Hoy).
    const gastoTotal = filas.reduce((s, f) => s + (f.meses[i].anual || f.nivel === 0 ? f.meses[i].gastado : 0), 0);
    return { mes, presup, gasto, gastoTotal, ingresos: data.ingresos?.[i] || 0, futuro: mes > _periodoActual };
  });
  // El resumen compara solo los meses que ya empezaron.
  const corridos = meses.filter(m => !m.futuro);
  const ultimo = corridos.length - 1;
  const suma = k => corridos.reduce((s, m) => s + m[k], 0);
  const total = { presup: suma("presup"), gasto: suma("gasto"), gastoTotal: suma("gastoTotal"), ingresos: suma("ingresos") };
  const anuales = ultimo < 0 ? [] : data.filas.filter(f => f.meses[ultimo].anual).map(f => ({
    nombre: f.categoria, presup: f.meses[ultimo].presupuesto,
    gasto: f.meses.slice(0, ultimo + 1).reduce((s, c) => s + c.gastado, 0),
  }));
  return { filas, meses, total, ultimo, anuales };
}

// Lo mismo por persona: el nombre va en `categoria` para compartir tabla y diálogo.
function _presupAnioPersonas(data) {
  const filas = (data.personas || []).map(p => ({ ...p, categoria: p.usuario, persona: true, nivel: 0 }))
    .sort(_presupAnioCmp(data, _presupAnioUSort));
  const meses = data.meses.map((mes, i) => ({
    mes, futuro: mes > _periodoActual,
    presup: filas.reduce((s, f) => s + f.meses[i].presupuesto, 0),
    gasto: filas.reduce((s, f) => s + f.meses[i].gastado, 0),
  }));
  const corridos = meses.filter(m => !m.futuro);
  const total = { presup: corridos.reduce((s, m) => s + m.presup, 0), gasto: corridos.reduce((s, m) => s + m.gasto, 0) };
  return { filas, meses, total, ultimo: corridos.length - 1 };
}

function _presupPct(gasto, presup) { return presup > 0 ? Math.round(gasto / presup * 100) : null; }
function _presupExcedido(gasto, presup) { return presup > 0 && gasto > presup * 1.005; }

// Barras de lo gastado por mes, con la línea del presupuesto.
function _presupAnioGrafico(meses) {
  const max = Math.max(1, ...meses.map(m => Math.max(m.gasto, m.presup)));
  const g = document.createElement("div");
  g.className = "pa-grafico";
  g.innerHTML = meses.map((m, i) => `
    <div class="pa-col" title="${_MESES_CORTOS[i]}: ${_fmtNum2(m.gasto)} de ${_fmtNum2(m.presup)}">
      <div class="pa-pista">
        <i class="pa-barra${_presupExcedido(m.gasto, m.presup) ? " over" : ""}" style="height:${m.futuro ? 0 : m.gasto / max * 100}%"></i>
        ${m.presup > 0 ? `<i class="pa-linea" style="bottom:${m.presup / max * 100}%"></i>` : ""}
      </div>
      <span>${_MESES_CORTOS[i]}</span>
    </div>`).join("");
  g.setAttribute("role", "img");
  g.setAttribute("aria-label", "Gastado por mes contra el presupuesto: " +
    meses.filter(m => !m.futuro).map(m => `${_fmtMes(m.mes)} ${_fmtKM(m.gasto)} de ${_fmtKM(m.presup)}`).join(", "));
  return g;
}

function _presupAnualesBloque(anuales) {
  const frag = document.createDocumentFragment();
  if (!anuales.length) return frag;
  const h = document.createElement("div"); h.className = "presup-section-header u-mt-2";
  h.innerHTML = `<h3 class="presup-section-title">Anuales</h3>`;
  frag.append(h, _presupLista(anuales.map(a => ({
    nombre: a.nombre, tile: true, budget: a.presup, gastado: a.gasto, abrir: null,
  }))));
  return frag;
}

function _presupSaldo(v) { return (v > 0 ? "+" : "") + _fmtKM(v); }
// Rojo si se gastó más de lo que entró; verde solo con el mes cerrado.
function _presupSaldoTono(v, cerrado) { return v < 0 ? " presup-diff-neg" : v > 0 && cerrado ? " presup-diff-pos" : ""; }

// Lo gastado en anuales ese mes: el «Total» no lo incluye y el saldo sí lo descuenta.
function _presupAnualesDelMes(m) { return Math.round(m.gastoTotal - m.gasto); }

// Celular: ingresos y saldo, como segundo renglón de la fila de cada mes.
function _presupSaldoLinea(m) {
  const v = m.ingresos - m.gastoTotal, anuales = _presupAnualesDelMes(m);
  const linea = document.createElement("span");
  const saldo = Object.assign(document.createElement("strong"), {
    className: _presupSaldoTono(v, m.mes < _periodoActual).trim(), textContent: _presupSaldo(v) });
  linea.append(`Ingresos ${_fmtKM(m.ingresos)}${anuales > 0 ? ` · anuales ${_fmtKM(anuales)}` : ""} · saldo `, saldo);
  return linea;
}

function renderPresupAnio() {
  const wrap = document.getElementById("presup-vista-anio");
  const data = _presupAnioData;
  if (!data) return;
  if (!data.filas.length) {
    _setEmpty(wrap, { titulo: `Sin datos en ${data.anio}`, texto: "No hay categorías con gastos ni presupuesto en ese año." });
    return;
  }
  const c = _presupAnioCuentas(data);
  // Se mide antes de vaciar: medir con la vista vacía hace que la página salte arriba.
  const ancho = wrap.clientWidth;
  const hasta = c.ultimo >= 0 && c.ultimo < 11 ? `<span class="u-muted">hasta ${_MESES_CORTOS[c.ultimo].toLowerCase()}</span>` : "";
  wrap.innerHTML = _presupSummaryHtml(c.total.presup, c.total.gasto, hasta);
  if (_mqCelular.matches) { _presupAnioCelular(wrap, c); return; }

  wrap.append(_presupAnioGrafico(c.meses));
  _presupAnioAngosto = ancho < _PA_ANCHO;
  // Ingresos y saldo, en el mismo bloque del total (lo gastado ya está en esa fila).
  const dato = (txt, tono = "", titulo = "") => `<td${titulo ? ` title="${titulo}"` : ""}><span class="pa-gasto${tono}">${txt}</span></td>`;
  const saldoCelda = (m, cerrado) => {
    const v = m.ingresos - m.gastoTotal, anuales = _presupAnualesDelMes(m);
    return dato(_presupSaldo(v), _presupSaldoTono(v, cerrado),
                anuales > 0 ? `Descuenta además ${_fmtKM(anuales)} de categorías anuales` : "");
  };
  const filasSaldo = (desde, hasta, conTotal) => [
    ["Ingresos", m => dato(m.futuro ? "—" : _fmtKM(m.ingresos))],
    ["Saldo", (m, cerrado) => m.futuro ? dato("—") : saldoCelda(m, cerrado)],
  ].map(([nombre, celdaMes]) => `<tr class="pa-saldo"><td>${nombre}</td>
    ${c.meses.slice(desde, hasta).map(m => celdaMes(m, m.mes < _periodoActual)).join("")}
    ${conTotal ? celdaMes({ ...c.total, futuro: c.ultimo < 0 }, true) : ""}</tr>`).join("");
  _presupAnioTablas(wrap, data, c, filasSaldo);
  const conAnuales = c.meses.filter(m => !m.futuro && _presupAnualesDelMes(m) > 0)
    .map(m => `${_MESES_CORTOS[+m.mes.slice(5) - 1].toLowerCase()} ${_fmtKM(_presupAnualesDelMes(m))}`);
  const nota = document.createElement("p"); nota.className = "rules-hint";
  nota.textContent = "En cada celda: arriba lo gastado, abajo el presupuesto. El mes del encabezado abre su detalle. Saldo: ingresos menos lo gastado." +
    (conAnuales.length ? ` También descuenta las categorías anuales, que no están en el total (${conAnuales.join(", ")}).` : "");
  wrap.append(nota, _presupAnualesBloque(c.anuales));
  const p = _presupAnioPersonas(data);
  if (p.filas.length) {
    wrap.append(_presupAnioTituloPersonas(p));
    _presupAnioTablas(wrap, data, p, null);
  }
}

function _presupAnioTituloPersonas(p) {
  const frag = document.createElement("div");
  frag.innerHTML = `<div class="presup-section-header u-mt-2"><h3 class="presup-section-title">Por persona</h3></div>` +
    _presupSummaryHtml(p.total.presup, p.total.gasto);
  return frag;
}

// Las tablas de un año (categorías o personas). `c`: {filas, meses, total, ultimo}.
function _presupAnioTablas(wrap, data, c, filasExtra) {
  const personas = !!c.filas[0]?.persona;
  const orden = personas ? _presupAnioUSort : _presupAnioSort;
  const visibles = c.filas.filter(f => !_arbolOculta(f.padre));
  // Verde si se gastó menos, rojo si se pasó. El mes en curso y los que faltan no van
  // en verde: todavía pueden cambiar.
  const tonoGasto = (gasto, presup, cerrado) => _presupExcedido(gasto, presup) ? " presup-diff-neg"
    : presup > 0 && cerrado ? " presup-diff-pos" : "";
  const celda = (f, i) => {
    const m = f.meses[i], futuro = c.meses[i].futuro;
    const gasto = futuro && !m.gastado ? "—" : _fmtKM(m.gastado);
    const presup = m.anual ? "año" : m.presupuesto > 0 || m.monto > 0
      ? _fmtKM(m.moneda === "USD" ? m.monto : m.presupuesto, m.moneda) : "—";
    const tono = m.anual ? "" : tonoGasto(m.gastado, m.presupuesto, data.meses[i] < _periodoActual);
    const dentro = `<span class="pa-gasto${tono}">${gasto}</span><span class="pa-presup">${presup}</span>`;
    const fija = f.tiene_hijos || m.anual || (!f.persona && f.categoria === "Sin categoría");
    return fija
      ? `<td><span class="pa-celda fija">${dentro}</span></td>`
      : `<td><button type="button" class="pa-celda" data-fila="${escHtml(f.categoria)}" data-mes="${i}"
           aria-label="${escHtml(f.categoria)}, ${_fmtMes(data.meses[i])}: presupuesto ${_fmtNum2(m.presupuesto)}, gastado ${_fmtNum2(m.gastado)}. Cambiar presupuesto">${dentro}</button></td>`;
  };
  const totalCelda = (presup, gasto, cerrado = true) => `<span class="pa-celda fija"><span class="pa-gasto${tonoGasto(gasto, presup, cerrado)}">${_fmtKM(gasto)}</span>
      <span class="pa-presup">${presup > 0 ? _fmtKM(presup) : "—"}</span></span>`;
  const totalFila = f => {
    let presup = 0, gasto = 0, anual = false;
    f.meses.forEach((m, i) => {
      if (c.meses[i].futuro) return;
      gasto += m.gastado;
      if (m.anual) anual = true; else presup += m.presupuesto;
    });
    // Anual: lo gastado en el año, sin compararlo contra montos por mes.
    return anual
      ? `<span class="pa-celda fija"><span class="pa-gasto">${_fmtKM(gasto)}</span><span class="pa-presup">año</span></span>`
      : totalCelda(presup, gasto);
  };
  const th = (col, rotulo) => `<th scope="col" class="th-sort" onclick="sortPresupAnio('${col}',${personas})"
    aria-sort="${orden.col !== col ? "none" : orden.dir > 0 ? "ascending" : "descending"}">${rotulo} <span class="sort-ind">${_sortArrow(orden, col)}</span></th>`;
  // Si los doce no entran (iPad), van en dos tablas: enero–junio y julio–diciembre.
  const tandas = _presupAnioAngosto ? [[0, 6], [6, 12]] : [[0, 12]];
  tandas.forEach(([desde, hasta], t) => {
    const indices = data.meses.map((_, i) => i).slice(desde, hasta);
    const conTotal = t === tandas.length - 1;
    const tabla = document.createElement("div");
    tabla.className = "table-wrap pa-wrap";
    tabla.dataset.pa = personas ? "personas" : "categorias";
    tabla.innerHTML = `
      <table class="pa-tabla">
        <thead><tr>${th("categoria", personas ? "Persona" : "Categoría")}
          ${indices.map(i => `<th scope="col"><button type="button" class="pa-mes" data-ver-mes="${data.meses[i]}" aria-label="Ver ${_fmtMes(data.meses[i])}">${_MESES_CORTOS[i]}</button></th>`).join("")}
          ${conTotal ? th("total", "Total") : ""}</tr></thead>
        <tbody>${visibles.map((f, n) => `<tr${f.nivel ? ' class="presup-child-row"' : ""}>
          <th scope="row" data-arbol="${n}"></th>${indices.map(i => celda(f, i)).join("")}${conTotal ? `<td>${totalFila(f)}</td>` : ""}</tr>`).join("")}</tbody>
        <tfoot><tr class="presup-total-row"><td><strong>Total</strong></td>
          ${indices.map(i => `<td>${totalCelda(c.meses[i].presup, c.meses[i].futuro ? 0 : c.meses[i].gasto, data.meses[i] < _periodoActual)}</td>`).join("")}
          ${conTotal ? `<td>${totalCelda(c.total.presup, c.total.gasto)}</td>` : ""}</tr>
          ${filasExtra ? filasExtra(desde, hasta, conTotal) : ""}</tfoot>
      </table>`;
    tabla.querySelectorAll("th[data-arbol]").forEach(th => {
      const f = visibles[+th.dataset.arbol];
      th.append(_arbolNombre({ nombre: f.categoria, padre: f.tiene_hijos, hijo: f.nivel > 0, redibujar: renderPresupAnio }));
    });
    tabla.querySelectorAll("[data-ver-mes]").forEach(b => { b.onclick = () => _abrirPresupMes(b.dataset.verMes); });
    tabla.querySelectorAll("button.pa-celda").forEach(b => {
      b.onclick = () => _abrirCeldaPresup(c.filas.find(f => f.categoria === b.dataset.fila), +b.dataset.mes, b);
    });
    wrap.append(tabla);
  });
}

function _presupAnioCelular(wrap, c) {
  const seg = document.createElement("div");
  seg.className = "gtabs pa-seg"; seg.setAttribute("role", "tablist"); seg.setAttribute("aria-label", "Ver el año por");
  [["meses", "Meses"], ["categorias", "Categorías"]].forEach(([k, txt]) => {
    const b = document.createElement("button");
    b.type = "button"; b.className = "gtab" + (k === _presupAnioCel ? " active" : "");
    b.setAttribute("role", "tab"); b.setAttribute("aria-selected", String(k === _presupAnioCel));
    b.textContent = txt;
    b.onclick = () => { _presupAnioCel = k; renderPresupAnio(); };
    seg.append(b);
  });
  wrap.append(seg);
  if (_presupAnioCel === "meses") {
    const lista = _presupLista(c.meses.filter(m => !m.futuro).map(m => ({
      nombre: _fmtMes(m.mes), budget: m.presup, gastado: m.gasto, abrir: () => _abrirPresupMes(m.mes),
      rotulo: `${_fmtMes(m.mes)}: ver el mes`,
      extra: _presupSaldoLinea(m),
    })));
    wrap.append(lista);
  } else {
    wrap.append(_presupAnioListaFilas(c, c.filas.filter(f => f.nivel === 0)));
  }
  wrap.append(_presupAnualesBloque(c.anuales));
  const p = _presupAnioPersonas(_presupAnioData);
  if (p.filas.length) wrap.append(_presupAnioTituloPersonas(p), _presupAnioListaFilas(p, p.filas));
}

// Una fila por categoría o persona: total del año y una barrita por mes.
function _presupAnioListaFilas(c, filas) {
  const lista = document.createElement("div"); lista.className = "presup-lista pa-cats";
  filas.forEach(f => {
    let presup = 0, gasto = 0;
    f.meses.forEach((m, i) => { if (!c.meses[i].futuro && !m.anual) { presup += m.presupuesto; gasto += m.gastado; } });
    if (!presup && !gasto) return;
    const pct = _presupPct(gasto, presup);
    const det = pct === null ? [document.createTextNode("sin presupuesto")]
      : _detPresup("de ", _fmtKM(presup), ` · ${pct}%`);
    const fila = _listRow(f.categoria, det, _fmtKM(gasto), _catTile(f.categoria));
    const max = Math.max(1, ...f.meses.map(m => m.gastado));
    const mini = document.createElement("span"); mini.className = "pa-mini"; mini.setAttribute("aria-hidden", "true");
    mini.innerHTML = f.meses.map((m, i) => `<i class="${!m.anual && _presupExcedido(m.gastado, m.presupuesto) ? "over" : ""}"
      style="height:${c.meses[i].futuro ? 0 : Math.max(0, m.gastado) / max * 100}%"></i>`).join("");
    fila.querySelector(".li-main").append(mini);
    lista.append(fila);
  });
  return lista;
}

// Mini diálogo de una celda: el monto y hasta dónde se aplica.
function _abrirCeldaPresup(f, i, origen) {
  const data = _presupAnioData, mes = data.meses[i], m = f.meses[i];
  const mm = _MESES_CORTOS[i].toLowerCase();
  const cerrar = () => { _hideDialog("panel-presup-celda"); origen?.focus({ preventScroll: true }); };
  const fondo = _buildDialog("panel-presup-celda", `
    <div class="modal-box pa-panel" role="dialog" aria-modal="true" aria-labelledby="pa-titulo">
      <div class="modal-header">
        <h3 class="modal-title" id="pa-titulo"></h3>
        <button type="button" class="modal-close" aria-label="Cerrar">✕</button>
      </div>
      <div class="modal-body gp-body">
        <label>Presupuesto mensual<input type="text" inputmode="decimal" autocomplete="off" class="pa-monto"></label>
        <label${f.persona ? " hidden" : ""}>Moneda<select class="pa-moneda"><option value="ARS">Pesos (ARS)</option><option value="USD">Dólares (USD)</option></select></label>
        <p class="gp-original pa-info"></p>
        <div class="pa-tira" aria-hidden="true"></div>
        <p class="gp-original pa-alcance" aria-live="polite"></p>
      </div>
      <div class="modal-footer pa-pie">
        <button type="button" class="btn" data-alcance="mes">📅 Solo ${mm}</button>
        <button type="button" class="btn btn-primary" data-alcance="desde">⏭ Desde ${mm}</button>
      </div>
    </div>`, cerrar);
  fondo.className = "modal-overlay";
  const q = s => fondo.querySelector(s);
  q(".modal-title").textContent = `${f.categoria} · ${_fmtMes(mes)}`;
  q(".modal-close").onclick = cerrar;
  const monto = q(".pa-monto"), moneda = q(".pa-moneda");
  monto.value = _fmtAmountInput(m.monto);
  moneda.value = m.moneda;
  q(".pa-info").textContent = `Gastado en ${_fmtMes(mes)}: ${_fmtNum2(m.gastado)}`;
  // Hasta dónde llega «Desde»: el mes anterior al próximo cambio ya cargado.
  const prox = f.cambios.find(x => x > mes);
  let fin = i;
  while (fin < 11 && (!prox || data.meses[fin + 1] < prox) && !f.meses[fin + 1].anual) fin++;
  q(".pa-tira").innerHTML = _MESES_CORTOS.map((n, k) =>
    `<span class="${k === i ? "este" : k > i && k <= fin ? "sigue" : ""}">${n[0]}</span>`).join("");
  q(".pa-alcance").textContent = prox
    ? `«Desde ${mm}» llega hasta antes de ${_fmtMes(prox)}, donde ya hay otro monto cargado.`
    : `«Desde ${mm}» sigue en adelante, también en los años siguientes.`;

  let guardando = false;
  const guardar = async alcance => {
    const txt = monto.value.trim();
    const n = Number(txt.replace(/\./g, "").replace(",", "."));
    if (!txt || !Number.isFinite(n) || n < 0) { errorCampo(monto, "Escribí un monto"); return; }
    if (guardando) return;
    guardando = true;
    const res = await api(`/api/presupuesto/celda`, {
      method: "PUT", json: { categoria: f.categoria, mes, monto: n, alcance,
                             moneda: f.persona ? "ARS" : moneda.value, persona: !!f.persona },
    });
    guardando = false;
    if (!res.ok) { showToast("Error al guardar presupuesto", "err", 0); return; }
    cerrar();
    showToast("✓ Presupuesto guardado", "ok");
    await loadPresupAnio();
    document.querySelector(`[data-pa="${f.persona ? "personas" : "categorias"}"] button.pa-celda[data-fila="${CSS.escape(f.categoria)}"][data-mes="${i}"]`)?.focus({ preventScroll: true });
    loadHoy();
  };
  fondo.querySelectorAll("[data-alcance]").forEach(b => { b.onclick = () => guardar(b.dataset.alcance); });
  monto.onkeydown = e => { if (e.key === "Enter") { e.preventDefault(); guardar("desde"); } };
  monto.focus(); monto.select();
}

document.querySelectorAll("[data-presup-modo]").forEach(b => {
  b.onclick = () => { if (b.dataset.presupModo !== _presupModo()) _setPresupModo(b.dataset.presupModo); };
});
document.getElementById("presup-anio-ant").onclick = () => { _presupAnioSel--; loadPresupAnio(); };
document.getElementById("presup-anio-sig").onclick = () => { _presupAnioSel++; loadPresupAnio(); };
// Al girar el iPad o achicar la ventana: celular ↔ tabla, y una o dos tablas.
new ResizeObserver(([e]) => {
  const ancho = e.contentRect.width;
  if (!ancho || !_presupAnioData) return;
  const celular = _mqCelular.matches;
  if (celular !== !document.querySelector("#presup-vista-anio .pa-grafico") ||
      (!celular && (ancho < _PA_ANCHO) !== _presupAnioAngosto)) renderPresupAnio();
}).observe(document.getElementById("presup-vista-anio"));

// Salta a la tab Gastos filtrando por una categoría del presupuesto + el mes seleccionado.
function jumpToGastosFromPresup(categoria) {
  const presupMes = document.getElementById("presup-mes")?.value || "";
  const mesSel    = document.getElementById("filter-mes");
  if (mesSel && presupMes && [...mesSel.options].some(o => o.value === presupMes)) {
    mesSel.value = presupMes;
  }
  // Solo la categoría y el mes del presupuesto: cualquier otro filtro que haya quedado
  // (búsqueda, cuenta, persona, moneda, ids de Hoy…) dejaría la lista vacía. Sus
  // descendientes se incluyen vía _catFilterParam.
  ["filter-fuente", "filter-usuario", "filter-moneda", "filter-import", "filter-desc", "filter-tipo", "gm-q"].forEach(id => {
    const el = document.getElementById(id); if (el) el.value = "";
  });
  _gastosIdsFiltro = null;
  // «Sin categoría» no es una categoría: es el filtro de los movimientos que no tienen.
  _sinCat = categoria === "Sin categoría";
  _selectedCats.clear();
  if (!_sinCat) _selectedCats.add(categoria);

  _limpiarListaGastos();
  _abrirMovimientosDesde();
  document.querySelector('.gtab[data-gtab="movimientos"]')?.click();   // si había quedado en Transferencias/Duplicados
  renderCatChips(_catList);
  _syncChipUI();
  _renderSubChips();
  _syncChipsRapidos();
  loadGastos();
  window.scrollTo({ top: 0, behavior: "smooth" });
}

function updatePresupItem(categoria, rawValue) {
  if ((_catHierarchy[categoria] || []).length > 0) return; // parent with children — auto-derived
  const val = parseFloat(rawValue.replace(/\./g,"").replace(",",".")) || 0;
  const existing = _presupItems.find(it => it.categoria === categoria);
  if (existing) {
    // Anual con la opción apagada: se ve la doceava parte; solo si la cambian pasa a mensual.
    if (!_presupAnualActivo && existing.periodo === "anual") {
      if (Math.abs(val - existing.monto_mensual / 12) < 0.01) return;
      existing.periodo = "mensual";
    }
    existing.monto_mensual = val;
  }
  // Sólo agregar al presupuesto si el usuario escribió un monto > 0. Las
  // categorías que se muestran por tener gastos (input en 0, sin tocar) NO se
  // persisten al presupuesto. Las agregadas con el "+" entran vía addPresupRow.
  else if (val > 0) _presupItems.push({categoria, monto_mensual: val, moneda: "ARS"});
}

function updatePresupMoneda(categoria, moneda) {
  if ((_catHierarchy[categoria] || []).length > 0) return;
  const existing = _presupItems.find(it => it.categoria === categoria);
  if (existing) {
    existing.moneda = moneda;
  } else {
    _presupItems.push({categoria, monto_mensual: 0, moneda});
  }
  renderPresupuesto();
  _renderPresupTcRow();
  _scheduleSavePresup();
}

function removePresupItem(categoria) {
  _presupItems = _presupItems.filter(it => it.categoria !== categoria);
  _presupVsActual = _presupVsActual.filter(r => r.categoria !== categoria);
  renderPresupuesto();
  _scheduleSavePresup();
}

// Flechas al costado del combo de mes. La primera opción («Seleccioná un mes») no cuenta.
function _presupFlechasMes() {
  const sel = document.getElementById("presup-mes");
  document.getElementById("presup-mes-ant").disabled = sel.selectedIndex <= 1;
  document.getElementById("presup-mes-sig").disabled = sel.selectedIndex >= sel.options.length - 1;
}
function _presupMoverMes(paso) {
  const sel = document.getElementById("presup-mes");
  const i = sel.selectedIndex + paso;
  if (i < 1 || i >= sel.options.length) return;
  sel.selectedIndex = i;
  sel.dispatchEvent(new Event("change"));
}
document.getElementById("presup-mes-ant").onclick = () => _presupMoverMes(-1);
document.getElementById("presup-mes-sig").onclick = () => _presupMoverMes(1);

document.getElementById("presup-mes").addEventListener("change", function() {
  this.blur();
  loadPresupuesto();
  loadPresupuestoUsuario();
});

// Auto-save helpers — same debounce pattern as rules
let _savePresupTimer = null;
function _scheduleSavePresup() {
  clearTimeout(_savePresupTimer);
  _savePresupTimer = setTimeout(savePresupuesto, 800);
}

async function savePresupuesto() {
  // Sync any values still in the DOM inputs
  document.querySelectorAll(".presup-input").forEach(inp => {
    updatePresupItem(inp.dataset.cat, inp.value);
  });
  // Persistir sólo categorías sin hijos: las que tienen hijos derivan su
  // presupuesto automáticamente de los hijos y no se almacenan en la tabla.
  const items = _presupItems.filter(it => !(_catHierarchy[it.categoria] || []).length);
  const mes = document.getElementById("presup-mes").value;
  const res = await api(`/api/presupuesto`, {
    method: "PUT",
    json: {items, mes},
  });
  if (res.ok) { showToast("✓ Presupuesto guardado", "ok"); loadPresupuesto(); }
  else showToast("Error al guardar presupuesto", "err", 0);
}

// Auto-save on focus-out anywhere inside the table
document.getElementById("presup-table-wrap").addEventListener("focusout", e => {
  if (e.target.classList?.contains("presup-input")) _scheduleSavePresup();
});

// Save on Enter key inside any presup-input
document.getElementById("presup-table-wrap").addEventListener("keydown", e => {
  if (e.key === "Enter" && e.target.classList.contains("presup-input")) {
    e.preventDefault();
    e.target.blur();
    savePresupuesto();
  }
});

document.getElementById("btn-add-presup-row").addEventListener("click", () => {
  // Solo categorías/subcategorías EXISTENTES (no texto libre), excluyendo las
  // que ya están en la tabla (con gasto o ya agregadas al presupuesto).
  const shown = new Set([
    ..._presupVsActual.map(r => r.categoria),
    ..._presupItems.map(it => it.categoria),
  ]);
  const opts = [];
  const roots = _catList.filter(c => !_catParentOf[c]).sort((a, b) => a.localeCompare(b, "es"));
  roots.forEach(root => {
    if (!shown.has(root)) opts.push({ value: root, label: root });
    (_catHierarchy[root] || []).slice().sort((a, b) => a.localeCompare(b, "es")).forEach(child => {
      if (!shown.has(child)) opts.push({ value: child, label: `${root} › ${child}` });
    });
  });
  // Categorías que no cuelgan de ninguna raíz conocida (por las dudas).
  _catList.forEach(c => {
    if (!shown.has(c) && !opts.some(o => o.value === c)) opts.push({ value: c, label: c });
  });
  if (!opts.length) { showToast("Todas las categorías ya están en el presupuesto.", "ok"); return; }
  // Panel de edición (el mismo que al tocar una fila): categoría, monto y moneda de una vez.
  const sel = document.createElement("select");
  sel.setAttribute("aria-label", "Categoría");
  opts.forEach(o => sel.append(new Option(o.label, o.value)));
  const monto = Object.assign(document.createElement("input"), { type: "text", inputMode: "decimal", autocomplete: "off", placeholder: "0" });
  monto.onfocus = () => monto.select();
  const mon = document.createElement("select");
  mon.append(new Option("Pesos (ARS)", "ARS"), new Option("Dólares (USD)", "USD"));
  const per = _presupPeriodoSel("mensual");
  const campoMonto = _campoPanel("Presupuesto mensual", monto);
  per.onchange = () => _presupRotular(campoMonto, per.value);
  _abrirPanel("panel-presup-nuevo", "Agregar categoría",
    [_campoPanel("Categoría", sel), ...(_presupAnualActivo ? [_campoPanel("Período", per)] : []),
     campoMonto, _campoPanel("Moneda", mon)],
    [{ label: "💾 Agregar", primary: true, onClick: cerrar => {
      const name = sel.value;
      if (name && !_presupItems.find(it => it.categoria === name)) {
        const val = parseFloat(monto.value.replace(/\./g, "").replace(",", ".")) || 0;
        _presupItems.push({ categoria: name, monto_mensual: val, moneda: mon.value, periodo: per.value });
      }
      cerrar();
      renderPresupuesto();
      _scheduleSavePresup();
    } }],
    document.getElementById("btn-add-presup-row"));
});

// ── Presupuesto por usuario ───────────────────────────────────────────────────
let _presupUItems    = [];  // [{usuario, monto_mensual, moneda}]
let _presupUVsActual = [];
let _presupUSort     = {col: "gastado", dir: -1};

function sortPresupU(col) {
  _toggleSort(_presupUSort, col, col === "usuario" ? 1 : -1);
  renderPresupuestoUsuario();
}

async function loadPresupuestoUsuario() {
  await _mesesListos;
  const mes = document.getElementById("presup-mes").value;
  const res  = await api(mes ? `/api/presupuesto/usuario?mes=${mes}` : `/api/presupuesto/usuario`);
  const data = await res.json();
  _presupUItems    = data.items || [];
  _presupUVsActual = data.vs_actual || [];
  renderPresupuestoUsuario();
}

function renderPresupuestoUsuario() {
  const vsActual = _presupUVsActual;
  const wrap = document.getElementById("presup-u-table-wrap");
  if (!vsActual.length && !_presupUItems.length) {
    _setEmpty(wrap, { titulo: "Sin personas este mes", texto: "No hay personas con gastos ni presupuesto en este mes." }, { label: "Agregar persona", onClick: () => document.getElementById("btn-add-presup-u-row").click() });
    return;
  }

  const budgetMap = {};
  _presupUItems.forEach(it => { budgetMap[it.usuario] = it.monto_mensual; });

  let rows = vsActual.length ? vsActual : _presupUItems.map(it => ({
    usuario: it.usuario, presupuesto: it.monto_mensual, gastado: 0, diferencia: it.monto_mensual, pct: null,
  }));

  // Sort
  rows = [...rows].sort(_cmpBy(_presupUSort.col, _presupUSort.dir));

  let totalPresup = 0, totalGastado = 0;
  rows.forEach(r => {
    totalPresup  += r.presupuesto > 0 ? r.presupuesto : (budgetMap[r.usuario] || 0);
    totalGastado += r.gastado || 0;
  });
  const summaryHtml = vsActual.length ? _presupSummaryHtml(totalPresup, totalGastado) : "";

  if (_mqLista.matches) {
    wrap.innerHTML = summaryHtml;
    wrap.appendChild(_presupLista(rows.map(r => {
      const budget = r.presupuesto > 0 ? r.presupuesto : (budgetMap[r.usuario] || 0);
      return { nombre: r.usuario, tile: true, budget, gastado: r.gastado || 0, abrir: origen => _panelPresupUsr(r.usuario, budget, r.gastado || 0, origen) };
    })));
    return;
  }

  // Mismo diseño que la tabla por categoría; los huecos ocupan el lugar de
  // moneda y período para que los montos caigan igual en las dos.
  const huecos = `<span class="presup-moneda-spacer" aria-hidden="true"></span>` +
    (_presupAnualActivo ? `<span class="presup-moneda-spacer" aria-hidden="true"></span>` : "");
  wrap.innerHTML = summaryHtml + `
    <div class="table-wrap">
    <table class="presup-table presup-budget presup-arbol">
      ${_presupHeadHtml("sortPresupU", _presupUSort, "usuario", "Persona")}
      <tbody>
        ${rows.map(r => {
          const budget  = r.presupuesto > 0 ? r.presupuesto : (budgetMap[r.usuario] || 0);
          return `<tr>
            <td data-persona="${escHtml(r.usuario)}"></td>
            <td><span class="u-flex u-ac u-gap-03 u-jend">
              <input type="text" inputmode="decimal" class="presup-u-input" aria-label="Presupuesto de ${escHtml(r.usuario)}" data-usr="${escHtml(r.usuario)}"
                     value="${_fmtAmountInput(budget)}"
                     onfocus="this.select()"
                     onchange="updatePresupUItem('${escHtml(r.usuario)}',this.value)" />${huecos}
            </span></td>
            <td class="u-num">${_fmtNum2(r.gastado)}</td>
            ${_presupDiffProgressCells(budget, r.gastado, r.diferencia)}
            <td class="presup-actions">
              <span class="presup-act-spacer"></span>
              <button class="btn btn-sm btn-danger"
                      onclick="removePresupUItem('${escHtml(r.usuario)}')">✕</button>
            </td>
          </tr>`;
        }).join("")}
      </tbody>
      ${_presupFootHtml(totalPresup, totalGastado,
        `<span class="u-flex u-ac u-gap-03 u-jend"><strong class="u-num">${_fmtNum2(totalPresup)}</strong>${huecos}</span>`)}
    </table>
    </div>`;
  wrap.querySelectorAll("td[data-persona]").forEach(td => {
    td.append(_arbolNombre({ nombre: td.dataset.persona, padre: false, hijo: false }));
  });
}

function updatePresupUItem(usuario, rawValue) {
  const val = parseFloat(rawValue.replace(/\./g,"").replace(",",".")) || 0;
  const existing = _presupUItems.find(it => it.usuario === usuario);
  if (existing) existing.monto_mensual = val;
  else _presupUItems.push({usuario, monto_mensual: val, moneda: "ARS"});
}

function removePresupUItem(usuario) {
  _presupUItems    = _presupUItems.filter(it => it.usuario !== usuario);
  _presupUVsActual = _presupUVsActual.filter(r => r.usuario !== usuario);
  renderPresupuestoUsuario();
  _scheduleSavePresupU();
}

let _savePresupUTimer = null;
function _scheduleSavePresupU() {
  clearTimeout(_savePresupUTimer);
  _savePresupUTimer = setTimeout(savePresupuestoUsuario, 800);
}

async function savePresupuestoUsuario() {
  document.querySelectorAll(".presup-u-input").forEach(inp => {
    updatePresupUItem(inp.dataset.usr, inp.value);
  });
  const items = _presupUItems.filter(it => it.monto_mensual > 0);
  const mes = document.getElementById("presup-mes").value;
  const res = await api(`/api/presupuesto/usuario`, {
    method: "PUT",
    json: {items, mes},
  });
  if (res.ok) { showToast("✓ Presupuesto por persona guardado", "ok"); loadPresupuestoUsuario(); }
  else showToast("Error al guardar presupuesto por persona", "err", 0);
}

document.getElementById("presup-u-table-wrap").addEventListener("focusout", e => {
  if (e.target.classList?.contains("presup-u-input")) _scheduleSavePresupU();
});
document.getElementById("presup-u-table-wrap").addEventListener("keydown", e => {
  if (e.key === "Enter" && e.target.classList.contains("presup-u-input")) {
    e.preventDefault();
    e.target.blur();
    savePresupuestoUsuario();
  }
});

document.getElementById("btn-add-presup-u-row").addEventListener("click", () => {
  const nombre = Object.assign(document.createElement("input"), { type: "text", autocomplete: "off", placeholder: "ej: Titular" });
  nombre.setAttribute("aria-label", "Nombre de la persona");
  const monto = Object.assign(document.createElement("input"), { type: "text", inputMode: "decimal", autocomplete: "off", placeholder: "0" });
  monto.onfocus = () => monto.select();
  _abrirPanel("panel-presup-u-nuevo", "Agregar persona",
    [_campoPanel("Nombre de la persona", nombre), _campoPanel("Presupuesto mensual", monto)],
    [{ label: "💾 Agregar", primary: true, onClick: cerrar => {
      const name = nombre.value.trim();
      if (!name) { errorCampo(nombre, "Poné un nombre."); return; }
      if (!_presupUItems.find(it => it.usuario === name)) {
        const val = parseFloat(monto.value.replace(/\./g, "").replace(",", ".")) || 0;
        _presupUItems.push({ usuario: name, monto_mensual: val, moneda: "ARS" });
      }
      cerrar();
      renderPresupuestoUsuario();
      _scheduleSavePresupU();
    } }],
    document.getElementById("btn-add-presup-u-row"));
});

// ── Forecast chart ─────────────────────────────────────────────────────────────

// Categories excluded from income trend (persisted in localStorage)
let _forecastExcludes = [];
(function _initForecastExcludes() {
  try { _forecastExcludes = JSON.parse(localStorage.getItem("forecastExcludeCategories") || "[]"); }
  catch { _forecastExcludes = []; }
})();

function _renderForecastExcludes() {
  const wrap = document.getElementById("forecast-exclude-chips");
  if (!wrap) return;
  wrap.innerHTML = _forecastExcludes.map((c, i) =>
    `<span class="cat-chip active" style="font-size:var(--fs-sm);padding:.18rem .55rem">${escHtml(c)
    }<button class="tag-x" type="button" onclick="removeForecastExclude(${i})">×</button></span>`
  ).join("");
}

function removeForecastExclude(i) {
  _forecastExcludes.splice(i, 1);
  localStorage.setItem("forecastExcludeCategories", JSON.stringify(_forecastExcludes));
  _renderForecastExcludes();
  loadForecast();
}

async function _onForecastExcludeAdd() {
  const cats = await api(`/api/categorias`).then(r => r.json());
  const available = cats.filter(c => !_forecastExcludes.includes(c));
  if (!available.length) { showToast("No hay más categorías para excluir.", "ok"); return; }
  const sel = document.createElement("select");
  sel.setAttribute("aria-label", "Categoría");
  available.forEach(c => sel.append(new Option(c, c)));
  _abrirPanel("panel-forecast-excluir", "Excluir de ingresos", [_campoPanel("Categoría", sel)],
    [{ label: "Excluir", primary: true, onClick: cerrar => {
      const cat = sel.value;
      cerrar();
      if (cat && !_forecastExcludes.includes(cat)) {
        _forecastExcludes.push(cat);
        localStorage.setItem("forecastExcludeCategories", JSON.stringify(_forecastExcludes));
        _renderForecastExcludes();
        loadForecast();
      }
    } }],
    document.getElementById("btn-forecast-exclude-add"));
}
// Note: btn-forecast-exclude-add is re-bound in _buildChartBox each time the grid rebuilds

async function loadForecast() {
  const meses     = document.getElementById("cf-forecast-meses")?.value || "6";
  const historico = document.getElementById("cf-forecast-historico")?.value || "6";
  const modo      = document.getElementById("cf-forecast-modo")?.value || "regresion";
  const params    = new URLSearchParams({meses, historico, modo});
  if (_forecastExcludes.length > 0) params.set("exclude_cats", _forecastExcludes.join(","));
  const res  = await api(`/api/stats/forecast?${params}`);
  const data = await res.json();
  _drawForecast(data, modo);
}

function _drawForecast(data, modo) {
  const historical = data.historical || [];
  const forecast   = data.forecast   || [];
  if (!historical.length) return;

  const allMonths = [...historical.map(d => d.mes), ...forecast.map(d => d.mes)];
  const labels    = allMonths.map(_fmtMes);
  const nH        = historical.length;

  const egH  = [...historical.map(d => d.egresos),  ...Array(forecast.length).fill(null)];
  const inH  = [...historical.map(d => d.ingresos), ...Array(forecast.length).fill(null)];
  const egF  = [...Array(nH - 1).fill(null), historical.at(-1).egresos,  ...forecast.map(d => d.egresos)];
  const inF  = [...Array(nH - 1).fill(null), historical.at(-1).ingresos, ...forecast.map(d => d.ingresos)];

  // Breakdown tooltip for presupuesto mode
  const breakdownMap = {};
  if (modo === "presupuesto") {
    forecast.forEach(d => { if (d.breakdown) breakdownMap[d.mes] = d.breakdown; });
  }

  _destroyAndCreate("chart-forecast", {
    type: "line",
    data: { labels, datasets: [
      { label:"Egresos",          data:egH, borderColor:"rgba(220,80,60,1)",   backgroundColor:"rgba(220,80,60,.08)",  borderWidth:2, pointRadius:3, tension:.3, fill:false },
      { label:"Ingresos",         data:inH, borderColor:"rgba(34,180,120,1)",  backgroundColor:"rgba(34,180,120,.08)", borderWidth:2, pointRadius:3, tension:.3, fill:false },
      { label:"Egresos (proy.)",  data:egF, borderColor:"rgba(220,80,60,.55)", backgroundColor:"transparent",          borderWidth:2, pointRadius:3, tension:.3, fill:false, borderDash:[6,4] },
      { label:"Ingresos (proy.)", data:inF, borderColor:"rgba(34,180,120,.55)",backgroundColor:"transparent",          borderWidth:2, pointRadius:3, tension:.3, fill:false, borderDash:[6,4] },
    ]},
    options: {
      responsive:true, maintainAspectRatio:true,
      spanGaps: false,
      plugins:{
        legend:{ position:"top", labels:{ boxWidth:12 } },
        tooltip:{
          callbacks:{
            label: c => c.raw != null ? ` ${c.dataset.label}: ${_fmtNum(c.raw)}` : null,
            afterBody: items => {
              if (modo !== "presupuesto") return [];
              const mes = allMonths[items[0]?.dataIndex];
              const bd  = breakdownMap[mes];
              if (!bd) return [];
              return [
                `  · Presupuesto: ${_fmtNum(bd.presupuesto)}`,
                `  · Sin presupuesto (hist.): ${_fmtNum(bd.historico_sin_presupuesto)}`,
              ];
            },
          },
        },
      },
      scales:{ y:{ ticks:{ callback: _tickK } } },
    },
  });
}

// forecast controls use inline onchange="loadForecast()" — no module-level binding needed

// ── Cuentas tab ───────────────────────────────────────────────────────────────
let _cuentasData = [];

async function loadCuentas() {
  // Cuentas + datos de scrapers + parsers en paralelo
  const [cuentasRes, instRes, typesRes, jobsRes, statusRes, parsersRes] = await Promise.all([
    api(`/api/cuentas`),
    api(`/api/scraper-instances`),
    api(`/api/scraper-types`),
    api(`/api/scrapers/jobs`),
    api(`/api/scrapers/status`),
    api(`/api/parsers`),
  ]);
  _cuentasData     = _ordenarArchivadas(await cuentasRes.json());
  _scraperInstances = instRes.ok  ? await instRes.json()  : [];
  _scraperTypes     = typesRes.ok ? await typesRes.json() : [];
  window._parsersList = parsersRes.ok ? await parsersRes.json() : [];
  const jobs        = jobsRes.ok  ? await jobsRes.json()  : [];
  // job.id = "scraper_inst_<id>_<dir>" → guardamos next_run por instance_id
  _instanceJobs = {};
  for (const j of jobs) {
    const m = (j.id || "").match(/^scraper_inst_(\d+)_/);
    if (m) _instanceJobs[m[1]] = j.next_run;
  }
  // Statuses para back-compat (instancia default).  Keyed por banco (legacy).
  const statuses    = statusRes.ok ? await statusRes.json() : [];
  _scraperStatuses  = Object.fromEntries(statuses.map(s => [s.fuente, s]));
  _populateFuenteSelects();
  renderCuentas();
}

// Globals nuevos para v0.4.1
let _scraperInstances = [];
let _scraperTypes     = [];
let _instanceJobs     = {};

function _getInstanceById(id) {
  return _scraperInstances.find(i => i.id === id || i.id === Number(id));
}

// Contenido de la lista: activas (con orden) y, plegadas al final, las archivadas.
function _cuentasListaHtml() {
  const activas = _cuentasData.filter(c => !c.archivada), archivadas = _cuentasData.filter(c => c.archivada);
  const sel = _cuentasData.find(c => c.fuente === _cuentaSel);
  const archAbierta = !!sel?.archivada || sessionStorage.getItem("cuentas-arch") === "1";
  return activas.map((c, i) => _renderCuentaFila(c, i, activas.length - 1)).join("") + (archivadas.length ? `
      <details class="cfg-plegable cuentas-archivadas"${archAbierta ? " open" : ""}
               ontoggle="sessionStorage.setItem('cuentas-arch', this.open ? '1' : '')">
        <summary class="cfg-grupo-tit">Archivadas (${archivadas.length})</summary>
        ${archivadas.map((c, i) => _renderCuentaFila(c, activas.length + i, -1)).join("")}
      </details>` : "");
}

function renderCuentas() {
  const list = document.getElementById("cuentas-list");
  if (!_cuentasData.length) {
    _setEmpty(list, { titulo: "Todavía no hay cuentas", texto: "Creá una para seguir su saldo." }, { label: "Crear cuenta", onClick: () => document.getElementById("btn-add-cuenta").click() });
    return;
  }
  // Lista de cuentas + detalle de la elegida (al costado desde 900px; en pantallas
  // angostas el detalle reemplaza a la lista y "← Cuentas" vuelve).
  _cuentasData = _ordenarArchivadas(_cuentasData);
  if (_cuentaSel && !_cuentasData.some(c => c.fuente === _cuentaSel)) _cuentaSel = null;
  const idxSel = _cuentasData.findIndex(c => c.fuente === _cuentaSel);
  const sel = idxSel >= 0 ? _cuentasData[idxSel] : null;
  list.className = "cuentas-md" + (sel ? " con-detalle" : "") + (_cuentasOrdenando ? " ordenando" : "");
  list.innerHTML = `
    <div class="cuentas-lista">${_cuentasListaHtml()}</div>
    <div class="cuentas-detalle">${sel ? _renderCuentaCard(sel, idxSel)
      : `<p class="hint cd-vacio">Elegí una cuenta para ver y cambiar su configuración.</p>`}</div>`;
  if (sel?.tipo === "manual") loadMovimientos(sel.fuente);
  if (sel) document.querySelectorAll("#cuenta-card-" + CSS.escape(sel.fuente) + " textarea[data-chips]").forEach(_chipsMontar);
  const bo = document.getElementById("btn-ordenar-cuentas");
  if (bo) bo.textContent = _cuentasOrdenando ? "✓ Listo" : "↕ Ordenar";
}

let _cuentaSel = sessionStorage.getItem("cuenta-sel") || null;   // fuente abierta en el detalle
let _cuentasOrdenando = false;

// Hoja «Ícono» (se abre desde la fila Ícono del detalle): emoji, imagen subida o traída del
// sitio. «Listo» guarda lo escrito y cierra; subir una imagen y «Quitar ícono» actúan al toque.
function _cuentaIconoAbrir(fuente, origen) {
  const c = _cuentasData.find(x => x.fuente === fuente); if (!c) return;
  const base = `/api/cuentas/${encodeURIComponent(fuente)}/icono`;
  const refrescar = async () => { await loadSaldos(); await loadCuentas(); if (_gastosData?.length) _renderGastos(); };
  const falla = async (r, txt) => { const e = await r.json().catch(() => ({})); showToast(e.detail || txt, "err", 4000); };
  const prev = document.createElement("div"); prev.className = "ci-prev";
  const pintar = () => { const x = _cuentasData.find(y => y.fuente === fuente) || c; prev.replaceChildren(_cuentaIcono(x, "grande") || _catTile(x.nombre)); };
  pintar();
  const tabs = document.createElement("div"); tabs.className = "gtabs"; tabs.setAttribute("role", "tablist");
  const nombres = [["emoji", "Emoji"], ["imagen", "Imagen"], ["sitio", "Del sitio"]];
  const emo = document.createElement("input"); emo.type = "text"; emo.maxLength = 8; emo.value = c.icono_emoji || "";
  emo.placeholder = "Escribí un emoji, por ejemplo 🏦"; emo.autocomplete = "off"; emo.setAttribute("aria-label", "Emoji de la cuenta");
  const subir = document.createElement("input"); subir.type = "file"; subir.accept = "image/png,image/jpeg,image/webp,image/gif,image/x-icon";
  subir.setAttribute("aria-label", "Imagen de la cuenta");
  const dom = document.createElement("input"); dom.type = "text"; dom.placeholder = "Sitio del banco, por ejemplo galicia.com.ar";
  dom.autocomplete = "off"; dom.spellcheck = false; dom.setAttribute("aria-label", "Sitio del banco");
  const paneles = { emoji: emo, imagen: subir, sitio: dom };
  let modo = c.icono_img ? "imagen" : "emoji";
  const elegir = m => {
    modo = m;
    tabs.querySelectorAll(".gtab").forEach(t => { const on = t.dataset.m === m; t.classList.toggle("active", on); t.setAttribute("aria-selected", String(on)); });
    for (const [k, el] of Object.entries(paneles)) el.hidden = k !== m;
  };
  for (const [k, txt] of nombres) {
    const t = document.createElement("button"); t.type = "button"; t.className = "gtab"; t.setAttribute("role", "tab");
    t.dataset.m = k; t.textContent = txt; t.onclick = () => elegir(k); tabs.appendChild(t);
  }
  subir.onchange = async () => {
    const f = subir.files[0]; if (!f) return;
    const fd = new FormData(); fd.append("file", f);
    const r = await api(base + "-imagen", { method: "POST", body: fd });
    if (!r.ok) { falla(r, "No se pudo subir la imagen."); return; }
    await refrescar(); pintar(); showToast("✓ Imagen guardada", "ok", 2000);
  };
  const cuerpo = [prev, tabs, emo, subir, dom];
  let quitar = null;
  if (c.icono_img || c.icono_emoji) {
    quitar = document.createElement("div"); quitar.className = "gp-acciones";
    const q = document.createElement("button"); q.type = "button"; q.className = "gp-accion peligro"; q.textContent = "Quitar ícono";
    q.onclick = async () => {
      const r = await api(base, { method: "DELETE" });
      if (!r.ok) { falla(r, "No se pudo quitar."); return; }
      await refrescar(); panel.cerrar(); showToast("Ícono quitado", "ok", 2000);
    };
    quitar.appendChild(q); cuerpo.push(quitar);
  }
  const panel = _abrirPanel("cuenta-icono", "Ícono", cuerpo, [
    { label: "Cancelar", onClick: cerrar => cerrar() },
    { label: "✓ Listo", primary: true, onClick: async cerrar => {
      if (modo === "emoji" && emo.value.trim() !== (c.icono_emoji || "")) {
        const r = await api(base, { method: "PUT", json: { emoji: emo.value.trim() } });
        if (!r.ok) { falla(r, "No se pudo guardar."); return; }
      } else if (modo === "sitio" && dom.value.trim()) {
        const r = await api(`/api/cuentas/${encodeURIComponent(fuente)}/icono-sitio`, { method: "POST", json: { dominio: dom.value.trim() } });
        if (!r.ok) { falla(r, "No se pudo traer el ícono."); return; }
      } else if (modo === "sitio") { showToast("Escribí el sitio del banco, por ejemplo galicia.com.ar.", "warn", 3000); return; }
      cerrar(); await refrescar();
    } },
  ], origen);
  elegir(modo);
}

function _cuentaAbrir(fuente) {
  _cuentaSel = fuente || null;
  if (_cuentaSel) sessionStorage.setItem("cuenta-sel", _cuentaSel);
  else sessionStorage.removeItem("cuenta-sel");
  renderCuentas();
  // En pantalla angosta el detalle (o la lista, al volver) arranca desde arriba.
  if (window.innerWidth < 1200) document.getElementById("cfg-tab-cuentas")?.scrollIntoView({ block: "start" });
}

function toggleOrdenarCuentas() {
  _cuentasOrdenando = !_cuentasOrdenando;
  if (_cuentasOrdenando && window.innerWidth < 1200) { _cuentaSel = null; sessionStorage.removeItem("cuenta-sel"); }
  renderCuentas();
}

// Fila de la lista: cuadrito, nombre, "Tipo · Moneda · Origen" y saldo.
function _renderCuentaFila(c, idx, ultimo) {
  const isManual = (c.tipo || "auto") === "manual";
  const inst = c.scraper_instance_id ? _getInstanceById(c.scraper_instance_id) : null;
  const estado = !inst ? "" : !inst.enabled ? " (pausado)"
    : inst.estado === "ok" ? " ✓" : inst.estado === "running" ? " ⟳"
    : (inst.estado === "error" || inst.estado === "session_expired") ? " ⚠" : "";
  const origen = isManual ? "Manual" : inst ? "Scraper" + estado : c.parser_type ? "PDF" : "Auto";
  const partes = [c.cuenta_tipo === "credit_card" ? "Tarjeta" : "Banco", c.moneda === "MULTI" ? "Multi" : c.moneda, origen];
  if (!c.activa && !c.archivada) partes.push("oculta en Hoy");
  const monto = (v, mon) => `<span class="cuenta-saldo ${mon === "USD" ? "usd" : "ars"}${v < 0 ? " negativo" : ""}">${mon === "USD" ? "U$S" : "$"} ${_fmtSaldo(v)}</span>`;
  const saldo = c.moneda === "MULTI" ? monto(c.saldo || 0, "ARS") + monto(c.saldo_usd || 0, "USD")
              : c.moneda === "USD" ? monto(c.saldo_usd || 0, "USD") : monto(c.saldo || 0, "ARS");
  const f = c.fuente, activa = f === _cuentaSel;
  return `
    <div class="cuenta-fila${activa ? " active" : ""}">
      <button type="button" class="cf-abrir" onclick="_cuentaAbrir('${f}')"${activa ? ' aria-current="true"' : ""}
              ${_cuentasOrdenando ? 'tabindex="-1"' : ""}>
        ${(_cuentaIcono(c, "grande") || _catTile(c.nombre)).outerHTML}
        <span class="li-main"><span class="li-title">${escHtml(c.nombre)}</span><span class="li-sub">${escHtml(partes.join(" · "))}</span></span>
        <span class="cf-saldo">${saldo}</span>
      </button>
      ${c.archivada ? "" : `<span class="cf-orden">
        <button type="button" class="cuenta-move-btn" title="Subir" aria-label="Subir ${escHtml(c.nombre)}" onclick="moveCuenta('${f}',-1)" ${idx === 0 ? "disabled" : ""}>▲</button>
        <button type="button" class="cuenta-move-btn" title="Bajar" aria-label="Bajar ${escHtml(c.nombre)}" onclick="moveCuenta('${f}',1)" ${idx === ultimo ? "disabled" : ""}>▼</button>
      </span>`}
    </div>`;
}

function _renderCuentaCard(c, idx = 0) {
  const tipo     = c.tipo || "auto";
  const isManual = tipo === "manual";
  const isMulti  = c.moneda === "MULTI";
  const isUsd    = c.moneda === "USD";

  // Saldo display — color por moneda (--color-ars/--color-usd, configurable en
  // Config → UI); negativo pisa ese color con rojo de alerta.
  let saldoDisplay;
  if (isMulti) {
    const ars = c.saldo     || 0;
    const usd = c.saldo_usd || 0;
    const aC  = "ars" + (ars < 0 ? " negativo" : "");
    const uC  = "usd" + (usd < 0 ? " negativo" : "");
    saldoDisplay = `<span class="cuenta-saldo ${aC}">$ ${_fmtSaldo(ars)}</span>
                    <span class="cuenta-saldo ${uC} u-ml-04">U$S ${_fmtSaldo(usd)}</span>`;
  } else if (isUsd) {
    const usd = c.saldo_usd || 0;
    const cls = "usd" + (usd < 0 ? " negativo" : "");
    saldoDisplay = `<span class="cuenta-saldo ${cls}">U$S ${_fmtSaldo(usd)}</span>`;
  } else {
    const ars = c.saldo || 0;
    const cls = "ars" + (ars < 0 ? " negativo" : "");
    saldoDisplay = `<span class="cuenta-saldo ${cls}">$ ${_fmtSaldo(ars)}</span>`;
  }

  // Movements section (manual accounts only)
  const movsSection = isManual ? `
    <div class="cuenta-movs">
      <div class="cuenta-movs-title">Movimientos</div>
      <div id="movs-list-${c.fuente}"></div>
    </div>` : "";

  // PDF parser inline panel (auto accounts only) — v0.4.4+
  const parserSection = !isManual ? _renderCuentaParserInline(c) : "";

  // Scraper inline panel (auto accounts only) — v0.4.1+
  const scraperSection = !isManual
    ? `<div class="cuenta-scraper-panel" id="cuenta-scraper-${c.fuente}">
         ${_renderCuentaScraperInline(c)}
       </div>`
    : "";

  const f = c.fuente;
  const arch = !!c.archivada;
  const cuentaTipo = c.cuenta_tipo || "bank";
  const ico = (_cuentaIcono(c, "grande") || _catTile(c.nombre)).outerHTML;
  const sub = [cuentaTipo === "credit_card" ? "Tarjeta" : "Banco", isMulti ? "Multi" : c.moneda, isManual ? "Manual" : "Auto"].join(" · ");
  const tipoOpts = `<option value="bank"${cuentaTipo==="bank"?" selected":""}>Banco</option>
    <option value="credit_card"${cuentaTipo==="credit_card"?" selected":""}>Tarjeta</option>`;
  const monedaOpts2 = (isManual ? ["ARS","USD"] : ["ARS","USD","MULTI"])
    .map(m => `<option value="${m}"${c.moneda===m?" selected":""}>${m}</option>`).join("");
  const palabras = String(c.punta_palabras || "").split(",").map(x => x.trim()).filter(Boolean).join("\n");
  const fila = (nombre, valor, extra = "") =>
    `<div class="cfg-fila${extra}"><span class="cfg-fila-txt"><span class="cfg-fila-nombre">${nombre}</span></span><span class="cfg-valor">${valor}</span></div>`;
  const saldoBtn = isManual ? "" : `<button type="button" class="btn btn-sm btn-action" aria-label="Editar saldo" onclick="toggleCuentaEdit('${f}')">✎</button>`;
  return `
  <div class="cuenta-detalle cd-ajustes" id="cuenta-card-${f}">
    <div class="cd-head">
      <button type="button" class="btn btn-sm cd-volver" onclick="_cuentaAbrir(null)">← Cuentas</button>
      <span class="cd-head-ico">${ico}</span>
      <div class="cd-head-txt"><h3 class="cd-titulo">${escHtml(c.nombre)}</h3><span class="cd-sub">${escHtml(sub)}${arch ? " · Archivada" : ""}</span></div>
    </div>

    <div class="cfg-grupo-tit">Datos</div>
    <div class="cfg-grupo" data-autosave="saveCuentaCampos">
      <label class="cfg-fila"><span class="cfg-fila-txt"><span class="cfg-fila-nombre">Nombre</span></span>
        <input type="text" class="cfg-texto" id="cd-nom-${f}" value="${escHtml(c.nombre || "")}" autocomplete="off"></label>
      <label class="cfg-fila"><span class="cfg-fila-txt"><span class="cfg-fila-nombre">Nombre corto</span></span>
        <input type="text" class="cfg-texto cfg-texto-corto" id="cd-sn-${f}" maxlength="12"
               value="${escHtml(c.short_name || "")}" placeholder="${escHtml(c.nombre || f)}" autocomplete="off"></label>
      <label class="cfg-fila"><span class="cfg-fila-txt"><span class="cfg-fila-nombre">Moneda</span></span>
        <select id="cd-mon-${f}" aria-label="Moneda">${monedaOpts2}</select></label>
      <label class="cfg-fila"><span class="cfg-fila-txt"><span class="cfg-fila-nombre">Tipo</span></span>
        <select id="cd-tip-${f}" aria-label="Tipo de cuenta">${tipoOpts}</select></label>
    </div>
    <div class="cfg-grupo-pie">El nombre corto se usa donde no entra el nombre entero (gráficos y filtros). El tipo afecta el emparejado de transferencias y pagos.</div>

    <div class="cfg-grupo-tit">Apariencia</div>
    <div class="cfg-grupo cfg-grupo-colores" data-autosave="saveCuentaCampos">
      <div class="cfg-fila"><span class="cfg-fila-txt"><span class="cfg-fila-nombre">Ícono</span></span>
        <button type="button" class="cfg-link" onclick="_cuentaIconoAbrir('${f}', this)" aria-label="Cambiar el ícono de la cuenta">${ico} Cambiar</button></div>
      <div class="ui-color-row">
        <div class="ui-color-label"><span class="ui-color-name">Color</span></div>
        <div class="ui-color-pick">
          <input type="color" id="cd-col-${f}" value="${c.color || "#64748b"}" aria-label="Color de la cuenta"
                 oninput="document.getElementById('cd-hex-${f}').value=this.value">
          <input type="text" id="cd-hex-${f}" class="hex-input" aria-label="Código hex" placeholder="#64748b"
                 value="${c.color || ""}" autocomplete="off" autocapitalize="off" spellcheck="false"
                 onchange="if(/^#[0-9a-fA-F]{6}$/.test(this.value.trim()))document.getElementById('cd-col-${f}').value=this.value.trim()">
        </div>
      </div>
      <label class="cfg-fila"><span class="cfg-fila-txt"><span class="cfg-fila-nombre">Mostrar en Hoy</span></span>
        <input type="checkbox" class="switch" role="switch" id="cd-act-${f}" ${c.activa ? "checked" : ""}></label>
    </div>

    <div class="cfg-grupo-tit">Transferencias</div>
    <div class="cfg-grupo" data-autosave="saveCuentaCampos">
      <div class="cfg-fila cfg-fila-lista">
        <span class="cfg-fila-nombre">Palabras del banco</span>
        <textarea data-chips id="cd-pun-${f}" rows="1" placeholder="invertironline" aria-label="Palabras del banco" hidden>${escHtml(palabras)}</textarea>
      </div>
    </div>
    <div class="cfg-grupo-pie">Para cuentas que no informan sus depósitos y retiros: los movimientos de otras cuentas cuyo concepto tenga alguna de estas palabras se emparejan solos con esta, y al confirmar se crea el par.</div>

    <div class="cfg-grupo-tit">Saldo</div>
    <div class="cfg-grupo">
      ${fila("Saldo actual", saldoDisplay + saldoBtn)}
      ${isManual ? "" : `<div class="cfg-fila saldo-edit-row" id="ce-edit-${f}" style="display:none">
        ${isMulti ? `<span class="cfg-unidad">$</span><input class="u-w-110" id="ce-inp-ars-${f}" type="text" inputmode="decimal" value="${_fmtNum2(c.saldo||0)}" onkeydown="if(event.key==='Enter')saveCuentaSaldo('${f}')">
        <span class="cfg-unidad">U$S</span><input class="u-w-110" id="ce-inp-usd-${f}" type="text" inputmode="decimal" value="${_fmtNum2(c.saldo_usd||0)}" onkeydown="if(event.key==='Enter')saveCuentaSaldo('${f}')">`
        : `<span class="cfg-unidad">${isUsd ? "U$S" : "$"}</span><input class="u-w-110" id="ce-inp-${f}" type="text" inputmode="decimal" value="${_fmtNum2(isUsd ? (c.saldo_usd||0) : (c.saldo||0))}" onkeydown="if(event.key==='Enter')saveCuentaSaldo('${f}')">`}
        <button type="button" class="btn btn-sm btn-action" aria-label="Guardar saldo" onclick="saveCuentaSaldo('${f}')">✓</button>
        <button type="button" class="btn btn-sm btn-action" aria-label="Cancelar" onclick="toggleCuentaEdit('${f}')">✕</button>
      </div>`}
      ${fila("Actualizado", c.fecha_actualizacion ? _fmtDMY(c.fecha_actualizacion) : "Sin datos")}
    </div>
    ${isManual ? `<div class="cfg-grupo-pie">El saldo de una cuenta manual se calcula solo con sus movimientos.</div>` : ""}

    ${movsSection}
    ${scraperSection}
    ${parserSection}

    <div class="gp-acciones cd-acciones">
      <button type="button" class="gp-accion" onclick="archivarCuenta('${f}', ${arch ? "false" : "true"})">${arch ? "Desarchivar cuenta" : "Archivar cuenta"}</button>
      <button type="button" class="gp-accion peligro" onclick="deleteCuenta('${f}')">🗑 Eliminar cuenta</button>
    </div>
    <div class="cfg-grupo-pie">${arch ? "Desarchivar la vuelve a Hoy, a los totales y a los selectores, y reanuda su scraper." : "Archivar la saca de Hoy, de los totales y de los selectores y pausa su scraper; se puede deshacer."} Eliminar borra también sus movimientos.</div>
  </div>`;
}

// ── PDF parser inline (cada cuenta auto puede tener un parser asignado) ─────

function _renderCuentaParserInline(c) {
  // Lista de parsers conocidos (cacheo en _parsersList)
  const parsers = window._parsersList || [];
  const cur     = c.parser_type || "";
  const f       = c.fuente;

  const opts = [`<option value="">(sin parser asignado)</option>`];
  for (const p of parsers) {
    const sel = p.key === cur ? " selected" : "";
    opts.push(`<option value="${p.key}"${sel}>${escHtml(p.label)} (${escHtml(p.sub)})</option>`);
  }

  const curParser  = parsers.find(p => p.key === cur);
  const acceptStr  = curParser?.accept || ".pdf";
  const subir = cur
    ? `<button type="button" class="gp-accion" onclick="triggerCuentaUpload('${f}')">⬆ Subir ${escHtml(curParser?.sub || 'PDF')}</button>`
    : "";

  const lastImp  = _lastImportByFuente[f];
  const lastTxt  = lastImp
    ? `${lastImp.mes_resumen ? _fmtMes(lastImp.mes_resumen) : (lastImp.fecha_import||"").slice(0,10)} · ${lastImp.cantidad} mov.`
    : "Sin imports";

  return `
    <div class="cfg-grupo-tit">PDF</div>
    <div class="cfg-grupo">
      <label class="cfg-fila"><span class="cfg-fila-txt"><span class="cfg-fila-nombre">Parser</span></span>
        <select id="cp-sel-${f}" aria-label="Parser" onchange="saveCuentaParser('${f}', this.value)">${opts.join("")}</select></label>
      <div class="cfg-fila"><span class="cfg-fila-txt"><span class="cfg-fila-nombre">Último import</span></span><span class="cfg-valor">${escHtml(lastTxt)}</span></div>
      ${subir}
    </div>
    <input type="file" id="cp-file-${f}" accept="${acceptStr}" style="display:none"
           onchange="onCuentaFileChange('${f}', this)">
    <div class="cfg-grupo-pie"><span id="cp-msg-${f}" class="cp-msg"></span>
      ${cur ? "" : "Asigná un parser para habilitar la subida. "}Subí el resumen oficial (PDF) o el export (XLSX para MercadoPago) de esta cuenta.
      El parser elegido procesa el archivo y los gastos se guardan con la fuente <code>${escHtml(f)}</code>.</div>`;
}

async function saveCuentaParser(fuente, parserType) {
  try {
    const res = await api(`/api/cuentas/${encodeURIComponent(fuente)}/parser`, {
      method: "PUT",
      json: { parser_type: parserType || null },
    });
    if (!res.ok) throw new Error(await res.text());
    showToast(parserType ? "Parser asignado" : "Parser desasignado", "ok");
    loadCuentas();
  } catch (e) {
    showToast("✗ " + e.message, "err");
  }
}

function triggerCuentaUpload(fuente) {
  document.getElementById(`cp-file-${fuente}`)?.click();
}

async function onCuentaFileChange(fuente, inputEl) {
  const file = inputEl.files[0];
  inputEl.value = "";
  if (!file) return;

  const msgEl = document.getElementById(`cp-msg-${fuente}`);
  if (msgEl) { msgEl.textContent = "Analizando…"; msgEl.className = "cp-msg"; }

  // Preview reconciliation dry-run before inserting
  try {
    const pvFd = new FormData();
    pvFd.append("file", file);
    const chk = document.getElementById("chk-include-rg5617");
    pvFd.append("include_rg5617_credits", chk && chk.checked ? "true" : "false");
    const pvRes = await api(`/api/cuentas/${encodeURIComponent(fuente)}/upload/preview`, {
      method: "POST", body: pvFd,
    });
    if (pvRes.ok) {
      const pvData = await pvRes.json();
      if (!pvData.summary?.skip_modal) {
        showUploadReconciliationModal(pvData, fuente, file, msgEl);
        if (msgEl) { msgEl.textContent = ""; msgEl.className = "cp-msg"; }
        return;
      }
    }
  } catch (_) { /* preview failed — fall through to direct upload */ }

  await _doActualUpload(fuente, file, msgEl);
}

async function _doActualUpload(fuente, file, msgEl) {
  if (msgEl) { msgEl.textContent = "Procesando…"; msgEl.className = "cp-msg"; }
  const fd = new FormData();
  fd.append("file", file);
  const chk = document.getElementById("chk-include-rg5617");
  fd.append("include_rg5617_credits", chk && chk.checked ? "true" : "false");
  try {
    const res = await api(`/api/cuentas/${encodeURIComponent(fuente)}/upload`, {
      method: "POST", body: fd,
    });
    const data = await res.json();
    if (!res.ok) throw new Error(data.detail || JSON.stringify(data));
    if (msgEl) {
      msgEl.textContent = `✓ ${data.importados} importados (${data.total_parseados} parseados)`;
      msgEl.className = "cp-msg ok";
    }
    refreshAfterDataChange();
  } catch (e) {
    if (msgEl) { msgEl.textContent = "✗ " + e.message; msgEl.className = "cp-msg err"; }
  }
}

// ── Upload Reconciliation Modal ───────────────────────────────────────────────

let _rcnPending = null;

function showUploadReconciliationModal(data, fuente, file, msgEl) {
  _rcnPending = { fuente, file, msgEl };
  _buildDialog("rcn-modal", _rcnBuildModal(data), closeRcnModal);
}

function closeRcnModal() {
  _hideDialog("rcn-modal");
  _rcnPending = null;
}

async function confirmRcnImport() {
  if (!_rcnPending) return;
  const { fuente, file, msgEl } = _rcnPending;
  const orphanIds = [...document.querySelectorAll(".rcn-orphan-chk:checked")]
    .map(c => parseInt(c.value)).filter(Boolean);
  closeRcnModal();
  await _doActualUpload(fuente, file, msgEl);
  if (orphanIds.length > 0) {
    try {
      const dr = await api(`/api/gastos/scraper-orphans`, {
        method: "DELETE",
        json: { ids: orphanIds },
      });
      const dd = await dr.json();
      if (msgEl && dr.ok && dd.eliminados > 0) {
        msgEl.textContent += ` · ${dd.eliminados} eliminados`;
      }
      loadGastos();
    } catch (_) { /* orphan delete failed silently */ }
  }
}

function _rcnFmtAmt(monto, moneda) {
  return (moneda === "USD" ? "U$S " : "$") + _fmtNum(Math.abs(+monto || 0));
}

function _rcnBuildModal(data) {
  const { fuente, periodo, pdf_records, scraper_orphans, summary } = data;
  const label = periodo ? `${periodo.desde} – ${periodo.hasta}` : "—";
  const fLabel = (_cuentaData(fuente)?.nombre || fuente);

  const highRecs     = pdf_records.filter(r => r.status === "raw_match_high");
  const lowRecs      = pdf_records.filter(r => r.status === "raw_match_low");
  const newRecs      = pdf_records.filter(r => r.status === "new");
  const importedRecs = pdf_records.filter(r => r.status === "already_imported");

  const rowHigh = r => `
    <div class="rcn-row">
      <span class="rcn-col-date">${_fmtDMY(r.fecha)}</span>
      <span class="rcn-col-desc">${escHtml(r.descripcion)}</span>
      <span class="rcn-col-amt">${_rcnFmtAmt(r.monto, r.moneda)}</span>
      <span class="rcn-col-conf">${Math.round((r.match_raw?.confianza||0)*100)}%</span>
    </div>`;

  const rowLow = r => `
    <div class="rcn-pair">
      <div class="rcn-row rcn-row-src">
        <span class="rcn-tag rcn-tag-pdf">PDF</span>
        <span class="rcn-col-date">${_fmtDMY(r.fecha)}</span>
        <span class="rcn-col-desc">${escHtml(r.descripcion)}</span>
        <span class="rcn-col-amt">${_rcnFmtAmt(r.monto, r.moneda)}</span>
      </div>
      <div class="rcn-row rcn-row-scr">
        <span class="rcn-tag rcn-tag-scr">SCR</span>
        <span class="rcn-col-date">${r.match_raw?.fecha||"—"}</span>
        <span class="rcn-col-desc">${escHtml(r.match_raw?.descripcion||"—")}</span>
        <span class="rcn-col-amt">${_rcnFmtAmt(r.match_raw?.monto||0, r.moneda)}</span>
        <span class="rcn-col-conf">${Math.round((r.match_raw?.confianza||0)*100)}%</span>
      </div>
    </div>`;

  const rowNew = r => `
    <div class="rcn-row">
      <span class="rcn-col-date">${_fmtDMY(r.fecha)}</span>
      <span class="rcn-col-desc">${escHtml(r.descripcion)}</span>
      <span class="rcn-col-amt">${_rcnFmtAmt(r.monto, r.moneda)}</span>
    </div>`;

  const rowImported = r => `
    <div class="rcn-row">
      <span class="rcn-col-date">${_fmtDMY(r.fecha)}</span>
      <span class="rcn-col-desc">${escHtml(r.descripcion)}</span>
      <span class="rcn-col-amt">${_rcnFmtAmt(r.monto, r.moneda)}</span>
      <span class="rcn-col-conf" style="color:var(--c-danger)">dup</span>
    </div>`;

  const rowOrphan = g => `
    <div class="rcn-row">
      <input type="checkbox" class="rcn-orphan-chk" value="${g.id}" checked>
      <span class="rcn-col-date">${_fmtDMY(g.fecha)}</span>
      <span class="rcn-col-desc">${escHtml(g.descripcion)}</span>
      <span class="rcn-col-amt">${_rcnFmtAmt(g.monto, g.moneda)}</span>
      ${g.categoria ? `<span class="rcn-col-cat">${escHtml(g.categoria)}</span>` : ""}
    </div>`;

  const sHigh = highRecs.length ? `
    <details class="rcn-section">
      <summary class="rcn-sum rcn-sum-green">
        <span>● Match en scraper</span><span class="rcn-badge">${highRecs.length}</span>
      </summary>
      <div class="rcn-list">${highRecs.map(rowHigh).join("")}</div>
    </details>` : "";

  const sLow = lowRecs.length ? `
    <details class="rcn-section" open>
      <summary class="rcn-sum rcn-sum-yellow">
        <span>⚠ Match bajo — revisar</span><span class="rcn-badge rcn-badge-warn">${lowRecs.length}</span>
      </summary>
      <div class="rcn-list">${lowRecs.map(rowLow).join("")}</div>
    </details>` : "";

  const sNew = newRecs.length ? `
    <details class="rcn-section" open>
      <summary class="rcn-sum rcn-sum-blue">
        <span>◆ Sin match en scraper</span><span class="rcn-badge rcn-badge-new">${newRecs.length}</span>
      </summary>
      <div class="rcn-list">${newRecs.map(rowNew).join("")}</div>
    </details>` : "";

  const sImported = importedRecs.length ? `
    <details class="rcn-section" open>
      <summary class="rcn-sum rcn-sum-red">
        <span>⛔ Ya importados previamente</span><span class="rcn-badge rcn-badge-err">${importedRecs.length}</span>
      </summary>
      <div class="rcn-list">${importedRecs.map(rowImported).join("")}</div>
    </details>` : "";

  const sOrphans = scraper_orphans.length ? `
    <details class="rcn-section" open>
      <summary class="rcn-sum rcn-sum-gray">
        <span>🗑 En scraper sin match en resumen</span><span class="rcn-badge">${scraper_orphans.length}</span>
      </summary>
      <p class="rcn-hint">Auto-importados por el scraper pero no aparecen en el resumen oficial. Los marcados se eliminan al confirmar.</p>
      <div class="rcn-list">${scraper_orphans.map(rowOrphan).join("")}</div>
    </details>` : "";

  return `
    <div class="modal" style="max-width:720px">
      <h3>Conciliación — ${escHtml(fLabel)} · ${escHtml(label)}</h3>
      <p class="modal-hint">${summary.total_pdf} registros en el archivo.</p>
      ${sHigh}${sLow}${sNew}${sImported}${sOrphans}
      <div class="modal-footer">
        <button class="btn" onclick="closeRcnModal()">❌ Cancelar</button>
        <button class="btn btn-primary" onclick="confirmRcnImport()">Confirmar e importar →</button>
      </div>
    </div>`;
}

// ── Scraper inline panel en cada cuenta auto (v0.4.1+) ───────────────────────

function _renderCuentaScraperInline(c) {
  // Detalle del scraper para la cuenta `c`.  Si la cuenta tiene scraper_instance_id,
  // mostramos su config inline.  Si no, mostramos solo el combo para asignar.
  const instId = c.scraper_instance_id;
  const inst   = instId ? _getInstanceById(instId) : null;

  // ── Combo de selección de scraper ──────────────────────────────────────────
  const opts = [`<option value="">(sin scraper)</option>`];
  for (const i of _scraperInstances) {
    const sel = (inst && i.id === inst.id) ? " selected" : "";
    opts.push(`<option value="${i.id}"${sel}>${escHtml(i.banco)} — ${escHtml(i.nombre)}</option>`);
  }
  // Opciones "+ Nueva instancia" — una por banco-type disponible
  opts.push(`<option disabled>──────</option>`);
  for (const t of _scraperTypes) {
    opts.push(`<option value="__new__:${t.banco}">+ Nueva instancia ${escHtml(t.nombre)}</option>`);
  }

  const combo = `
      <label class="cfg-fila"><span class="cfg-fila-txt"><span class="cfg-fila-nombre">Alimenta esta cuenta</span></span>
        <select id="cs-sel-${c.fuente}" aria-label="Scraper que alimenta esta cuenta" onchange="onCuentaScraperChange('${c.fuente}', this.value)">
          ${opts.join("")}
        </select></label>`;

  if (!inst) {
    return `
      <div class="cfg-grupo-tit">Scraper</div>
      <div class="cfg-grupo">${combo}</div>
      <div class="cfg-grupo-pie">Esta cuenta no tiene un scraper asignado. Elegí uno de la lista, o creá uno nuevo.</div>`;
  }

  // ── Instancia asignada: render full panel ─────────────────────────────────
  return `
      <div class="cfg-grupo-tit">Scraper</div>
      <div class="cfg-grupo">
        ${combo}
        <div class="cfg-fila"><span class="cfg-fila-txt"><span class="cfg-fila-nombre">Estado</span></span><span class="cfg-valor">${_instanceStatusBadge(inst)}</span></div>
      </div>
      <div class="cfg-grupo-pie">El scraper entra al banco solo y trae los movimientos. Una misma conexión puede alimentar varias cuentas.</div>
      ${_renderInstanceFullPanel(c, inst)}`;
}

function _instanceStatusBadge(inst) {
  const map = {
    ok:              { cls: "scraper-status-ok",      txt: "✓ OK" },
    error:           { cls: "scraper-status-error",   txt: "✗ Error" },
    running:         { cls: "scraper-status-running", txt: "⟳ Corriendo" },
    session_expired: { cls: "scraper-status-error",   txt: "⚠ Sesión expirada" },
    idle:            { cls: "scraper-status-idle",    txt: "Sin correr" },
  };
  const b = map[inst.estado] || map.idle;
  return `<span class="scraper-status-badge ${b.cls}">${b.txt}</span>`;
}

function _renderInstanceFullPanel(c, inst) {
  // Type def (campos definitions) for this banco
  const tdef   = _scraperTypes.find(t => t.banco === inst.banco) || { campos: [] };
  const cfg    = inst.config || {};
  const id     = inst.id;

  // Un campo = una fila (nombre a la izquierda, valor a la derecha, ayuda debajo del nombre).
  // Los ids (ci-<id>-<clave>) son los que lee saveCuentaInstanciaCampos.
  const fieldsHtml = (tdef.campos || []).map(campo => {
    const val    = (cfg[campo.key] || "");
    const hasPwd = campo.type === "password" && cfg[`has_${campo.key}`];
    const hint   = campo.hint ? `<span class="cfg-fila-desc">${escHtml(campo.hint)}</span>` : "";

    if (campo.type === "checkbox") {
      const _defVal = campo.default !== undefined ? campo.default : false;
      const checked = (cfg[campo.key] !== undefined ? cfg[campo.key] : _defVal) ? "checked" : "";
      return `
        <label class="cfg-fila"><span class="cfg-fila-txt"><span class="cfg-fila-nombre">${escHtml(campo.label)}</span>${hint}</span>
          <input id="ci-${id}-${campo.key}" type="checkbox" class="switch" role="switch" ${checked}></label>`;
    }

    const placeholder = campo.type === "password"
      ? (hasPwd ? "••••••••  (guardada)" : "Nueva contraseña")
      : (campo.placeholder || "");
    const nota = campo.type === "password"
      ? `<span class="cfg-fila-desc" id="ci-${id}-${campo.key}-nota">${hasPwd ? "✓ Contraseña guardada; dejá vacío para no cambiarla" : ""}</span>` : hint;
    return `
      <label class="cfg-fila"><span class="cfg-fila-txt"><span class="cfg-fila-nombre">${escHtml(campo.label)}</span>${nota}</span>
        <input id="ci-${id}-${campo.key}" class="cfg-texto" type="${campo.type === 'password' ? 'password' : 'text'}"
               value="${campo.type === 'password' ? '' : escHtml(val)}"
               placeholder="${escHtml(placeholder)}"
               autocomplete="${campo.type === 'password' ? 'new-password' : 'off'}"></label>`;
  }).join("");

  // Nombre + frecuencia + activa, y después los campos del banco
  const headerRows = `
      <label class="cfg-fila"><span class="cfg-fila-txt"><span class="cfg-fila-nombre">Nombre</span></span>
        <input id="ci-${id}-nombre" class="cfg-texto" type="text" value="${escHtml(inst.nombre)}" autocomplete="off"></label>
      <label class="cfg-fila"><span class="cfg-fila-txt"><span class="cfg-fila-nombre">Frecuencia</span></span>
        ${_scheduleSelect(`ci-${id}-schedule`, inst.schedule || tdef.schedule_default)}</label>
      <label class="cfg-fila"><span class="cfg-fila-txt"><span class="cfg-fila-nombre">Activa</span></span>
        <input id="ci-${id}-enabled" type="checkbox" class="switch" role="switch" ${inst.enabled ? "checked" : ""}></label>`;

  // Última ejecución (solo lectura)
  const nextRun = _instanceJobs[String(id)];
  const fila = (nombre, valor, cls = "") =>
    `<div class="cfg-fila"><span class="cfg-fila-txt"><span class="cfg-fila-nombre${cls}">${nombre}</span></span><span class="cfg-valor">${valor}</span></div>`;
  const statusRows = [
    inst.ultimo_run ? fila("Último intento", escHtml(_fmtTs(inst.ultimo_run))) : "",
    inst.ultimo_ok  ? fila("Último OK", `<span class="u-ok">${escHtml(_fmtTs(inst.ultimo_ok))}</span>`) : "",
    nextRun ? fila("Próximo", escHtml(new Date(nextRun).toLocaleString('es-AR',{dateStyle:'short',timeStyle:'short'}))) : "",
  ].join("");
  const errorRow = inst.error_msg ? `
      <div class="cfg-fila cfg-fila-lista"><span class="cfg-fila-nombre u-danger">Último error</span>
        <span class="cfg-fila-desc od-error">${escHtml(inst.error_msg)}</span></div>` : "";

  const logSection = inst.last_log ? `
    <details class="od-det">
      <summary>
        <span>Detalle del último run</span>
        <button type="button" class="btn-copy-log" id="copy-log-btn-inst-${id}"
                onclick="event.stopPropagation();copyScraperLog('inst-${id}')"
                title="Copiar al portapapeles" aria-label="Copiar el detalle">⎘ Copiar</button>
      </summary>
      <pre class="scraper-log-pre" id="scraper-log-pre-inst-${id}">${escHtml(inst.last_log)}</pre>
    </details>` : "";

  const shotSection = inst.error_msg ? `
    <details class="od-det">
      <summary onclick="loadErrorScreenshot('${inst.banco}','shot-inst-${id}')">
        <span>Captura del error</span>
      </summary>
      <div class="scraper-shot-wrap">
        <img id="shot-inst-${id}" class="scraper-shot-img" alt="Captura del último error"
             onerror="this.style.display='none';this.nextElementSibling.style.display='block'">
        <p class="scraper-shot-empty" style="display:none">Sin captura disponible para este error.</p>
      </div>
    </details>` : "";

  // Navegador en vivo: solo con "Chrome local abierto aparte". Se muestra
  // mientras corre el scraper (lo vigila _visorVigilar) y se abre solo si pide
  // verificación (captcha / código).
  const visorSection = cfg.chrome_local_aparte ? `
    <details class="od-det" id="visor-${inst.banco}" hidden
             ontoggle="_visorConectar('${inst.banco}')">
      <summary>
        <span>Navegador en vivo</span>
        <span class="estado-chip estado-warn" id="visor-chip-${inst.banco}" hidden>Pide verificación</span>
      </summary>
      <div class="scraper-visor-wrap"><iframe id="visor-frame-${inst.banco}" title="Navegador en vivo"></iframe></div>
      <div class="scraper-visor-pie">
        <p class="u-fs-sm u-muted">Es el Chrome del add-on. Tocá y escribí como en cualquier navegador.</p>
        <a class="btn btn-sm" href="${BASE}/visor/${inst.banco}" target="_blank" rel="noopener">↗ Pantalla completa</a>
      </div>
    </details>` : "";
  if (cfg.chrome_local_aparte) setTimeout(() => _visorVigilar(inst.banco), 0);

  // Registros ingresados (reusa el endpoint legacy filtrado por la fuente de esta cuenta)
  const movsSection = `
    <details class="od-det" id="movs-details-${c.fuente}">
      <summary onclick="loadScraperMovimientos('${c.fuente}')">
        <span>Registros ingresados</span>
        <button type="button" class="btn-refresh-movs" id="btn-refresh-movs-${c.fuente}"
                onclick="event.stopPropagation();refreshScraperMovimientos('${c.fuente}')"
                title="Actualizar" aria-label="Actualizar los registros">↻</button>
      </summary>
      <div id="movs-list-${c.fuente}" class="scraper-movs-list">
        <span class="u-fs-sm u-muted">Abrí para ver los registros.</span>
      </div>
    </details>`;

  const totpBtn = tdef.totp ? `
      <button type="button" class="gp-accion" onclick="startTotpSetupInst('${inst.banco}', ${id})"
              id="btn-totp-inst-${id}">🔑 Iniciar sesión TOTP</button>` : "";

  const totpArea = tdef.totp ? `
    <div class="scraper-totp-area" id="totp-area-inst-${id}" style="display:none">
      <label>Código de verificación (TOTP / email)</label>
      <p class="u-fs-sm u-warn u-mb-05">
        Hacé click en "Iniciar sesión TOTP" — el servidor abrirá el browser,
        completará usuario y contraseña y te pedirá el código aquí.
      </p>
      <div class="scraper-totp-row">
        <input id="totp-input-inst-${id}" type="text" maxlength="8"
               placeholder="123456" inputmode="numeric">
        <button class="btn btn-sm btn-primary"
                onclick="submitTotpCodeInst('${inst.banco}', ${id})">Enviar código</button>
      </div>
      <p class="u-fs-sm u-mt-04" id="totp-msg-inst-${id}"></p>
    </div>` : "";

  return `
    <div class="scraper-instance-panel" id="cuenta-inst-${c.fuente}">
      <div class="cfg-grupo-tit">Conexión</div>
      <div class="cfg-grupo" data-autosave="saveCuentaInstanciaCampos">
        ${headerRows}
        ${fieldsHtml}
      </div>
      <div class="cfg-grupo-pie">Se guarda solo al cambiar un campo. La contraseña queda guardada y cifrada; si la dejás vacía no cambia.</div>

      <div class="cfg-grupo-tit">Última ejecución</div>
      <div class="cfg-grupo">
        ${statusRows || fila("Último intento", "Todavía no corrió")}
        ${errorRow}
        ${logSection}
        ${shotSection}
        ${visorSection}
        ${movsSection}
      </div>

      <div class="gp-acciones od-acciones">
        <button type="button" class="gp-accion" onclick="runCuentaInstance('${c.fuente}', ${id})" id="btn-cuenta-run-${c.fuente}">▶ Ejecutar ahora</button>
        <button type="button" class="gp-accion" onclick="importUnmatchedInst('${inst.banco}', ${id})"
                id="btn-import-inst-${id}">⬆ Importar pendientes</button>
        ${totpBtn}
        <button type="button" class="gp-accion peligro" onclick="deleteScraperSession('${inst.banco}')">🗑 Borrar sesión</button>
        <button type="button" class="gp-accion peligro" onclick="deleteCuentaInstance('${c.fuente}', ${id})">🗑 Eliminar scraper</button>
      </div>
      <div class="cfg-grupo-pie">«Importar pendientes» pasa a Movimientos los registros sin match con un PDF. «Borrar sesión» obliga a iniciar sesión de nuevo en el próximo run. «Eliminar scraper» no borra ningún gasto: las cuentas que lo usaban quedan sin scraper.</div>
      ${totpArea}
    </div>`;
}

// ── Navegador en vivo ────────────────────────────────────────────────────────
// Consulta cada 4 s si el scraper tiene visor activo, mientras su sección
// esté en pantalla. Un solo intervalo por banco.
const _visorTimers = {};
function _visorVigilar(banco) {
  if (_visorTimers[banco]) return;
  const tick = async () => {
    const det = document.getElementById(`visor-${banco}`);
    if (!det) { clearInterval(_visorTimers[banco]); delete _visorTimers[banco]; return; }
    if (document.hidden) return;
    let v = { activo: false, captcha: false };
    try { v = await (await api(`/api/scrapers/${banco}/visor`)).json(); } catch (_) { return; }
    const chip = document.getElementById(`visor-chip-${banco}`);
    det.hidden = !v.activo;
    if (chip) chip.hidden = !v.captcha;
    if (v.activo && v.captcha && !det.open) det.open = true;   // abre y conecta (ontoggle)
    if (!v.activo) {
      det.open = false;
      const fr = document.getElementById(`visor-frame-${banco}`);
      if (fr && fr.src) fr.removeAttribute("src");
    }
  };
  tick();
  _visorTimers[banco] = setInterval(tick, 4000);
}

function _visorConectar(banco) {
  const det = document.getElementById(`visor-${banco}`);
  const fr  = document.getElementById(`visor-frame-${banco}`);
  if (!det || !fr) return;
  if (det.open && !fr.getAttribute("src")) fr.src = `${BASE}/visor/${banco}?embed=1`;
  else if (!det.open && fr.getAttribute("src")) fr.removeAttribute("src");
}

// ── Handlers ─────────────────────────────────────────────────────────────────

async function onCuentaScraperChange(fuente, value) {
  // value puede ser: "" (sin scraper), "<id>" (asignar instancia existente),
  //                  "__new__:<banco>" (crear nueva instancia)
  if (value && value.startsWith("__new__:")) {
    const banco = value.split(":")[1];
    await _createInstanceForCuenta(fuente, banco);
    return;
  }
  // Asignar/desasignar instancia existente
  const cuenta = _cuentasData.find(c => c.fuente === fuente);
  let product_key = "main";
  if (value) {
    const inst = _getInstanceById(value);
    if (inst && inst.banco === "bbva") {
      // BBVA: product_key por moneda. Si la cuenta es ARS/USD/EUR, usamos eso.
      const mon = (cuenta?.moneda || "ARS").toUpperCase();
      product_key = ["ARS","USD","EUR"].includes(mon) ? mon : "ARS";
    }
  }
  try {
    const res = await api(`/api/cuentas/${encodeURIComponent(fuente)}/scraper`, {
      method: "PUT",
      json: { instance_id: value || null, product_key },
    });
    if (!res.ok) throw new Error(await res.text());
    showToast(value ? "Scraper asignado" : "Scraper desasignado", "ok");
    loadCuentas();
  } catch (e) {
    showToast("✗ " + e.message, "err");
  }
}

async function _createInstanceForCuenta(fuente, banco) {
  const cuenta = _cuentasData.find(c => c.fuente === fuente);
  const tdef   = _scraperTypes.find(t => t.banco === banco);
  if (!tdef) { showToast("Banco desconocido", "err"); return; }

  const nombre = prompt(`Nombre para esta instancia de ${tdef.nombre}:\n(ej. "${tdef.nombre} Personal" o "${tdef.nombre} ${cuenta?.nombre || ''}")`,
                        `${tdef.nombre} ${cuenta?.nombre || ''}`.trim());
  if (!nombre) { loadCuentas(); return; }

  // product_key: para BBVA ARS/USD/EUR según moneda de la cuenta; resto "main"
  let product_key = "main";
  if (banco === "bbva") {
    const mon = (cuenta?.moneda || "ARS").toUpperCase();
    product_key = ["ARS","USD","EUR"].includes(mon) ? mon : "ARS";
  }
  try {
    const res = await api(`/api/scraper-instances`, {
      method: "POST",
      json: {
        banco, nombre,
        config: { enabled: false },   // crear deshabilitada, usuario completa credenciales después
        schedule: tdef.schedule_default || "every:4h",
        enabled: false,
        cuenta_fuente: fuente,
        product_key,
      },
    });
    if (!res.ok) throw new Error(await res.text());
    showToast(`Instancia "${nombre}" creada — completá las credenciales abajo`, "ok");
    await loadCuentas();
  } catch (e) {
    showToast("✗ " + e.message, "err");
  }
}

// Conexión del scraper de la cuenta abierta (guardado al cambiar, Config → Cuentas): manda
// el mismo PUT de siempre (la contraseña vacía no se cambia) y NO redibuja el detalle, para
// no borrarle lo que se esté escribiendo en el campo siguiente. Después sincroniza la copia
// local de la instancia y la lista.
async function saveCuentaInstanciaCampos() {
  const c = _cuentasData.find(x => x.fuente === _cuentaSel);
  const instanceId = c?.scraper_instance_id;
  const inst = instanceId ? _getInstanceById(instanceId) : null;
  if (!inst) return;
  const tdef = _scraperTypes.find(t => t.banco === inst.banco) || { campos: [] };

  const config = {};
  for (const campo of (tdef.campos || [])) {
    const el = document.getElementById(`ci-${instanceId}-${campo.key}`);
    if (!el) continue;
    config[campo.key] = campo.type === "checkbox" ? el.checked : el.value;
  }
  const enabledEl = document.getElementById(`ci-${instanceId}-enabled`);
  const nombreEl  = document.getElementById(`ci-${instanceId}-nombre`);
  const schedEl   = document.getElementById(`ci-${instanceId}-schedule`);
  const body = {
    nombre: nombreEl?.value || inst.nombre,
    config,
    schedule: schedEl?.value || inst.schedule,
    enabled: enabledEl ? enabledEl.checked : !!inst.enabled,
  };
  const res = await api(`/api/scraper-instances/${instanceId}`, { method: "PUT", json: body });
  if (!res.ok) {
    const txt = await res.text().catch(() => "");
    showToast("✗ No se pudo guardar el scraper" + (txt ? ": " + txt.slice(0, 160) : ""), "err", 5000);
    throw new Error("PUT instancia " + res.status);
  }
  // Copia local (la que usan la lista y el próximo render del detalle)
  inst.nombre = body.nombre; inst.schedule = body.schedule; inst.enabled = body.enabled ? 1 : 0;
  inst.config = inst.config || {};
  for (const campo of (tdef.campos || [])) {
    const el = document.getElementById(`ci-${instanceId}-${campo.key}`);
    if (!el) continue;
    if (campo.type === "password") {
      if (el.value) {   // se guardó una contraseña nueva: queda guardada, el campo se vacía
        inst.config[`has_${campo.key}`] = true;
        el.value = ""; el.placeholder = "••••••••  (guardada)";
        const nota = document.getElementById(`ci-${instanceId}-${campo.key}-nota`);
        if (nota) nota.textContent = "✓ Contraseña guardada; dejá vacío para no cambiarla";
      }
    } else inst.config[campo.key] = config[campo.key];
  }
  const opt = document.querySelector(`#cs-sel-${CSS.escape(_cuentaSel)} option[value="${instanceId}"]`);
  if (opt) opt.textContent = `${inst.banco} — ${inst.nombre}`;
  await loadSaldos();   // estado de los chips de Hoy (activa / pausada)
  _cuentasData = _ordenarArchivadas(_cuentasData);
  const lista = document.querySelector(".cuentas-lista"); if (lista) lista.innerHTML = _cuentasListaHtml();
}

// Dispara /run de una instancia de scraper y muestra el toast de resultado.
// Compartido por el botón "▶ Ejecutar ahora" (Config → Cuentas) y el ↺ del chip.
async function _runScraperInstanceAndToast(instanceId) {
  _marcarCorriendo(instanceId, true);
  try {
    const res = await api(`/api/scraper-instances/${instanceId}/run`, { method: "POST" });
    const data = await res.json().catch(() => ({}));
    if (!data.ok) throw new Error(data.error || "Error");
    const imp = data.auto_imported ?? 0;
    showToast(`✓ ${data.movimientos || 0} movimientos · ${imp} importados a Gastos`, "ok");
    return data;
  } finally {
    _marcarCorriendo(instanceId, false);
  }
}

async function runCuentaInstance(fuente, instanceId) {
  const btn = document.getElementById(`btn-cuenta-run-${fuente}`);
  if (btn) { btn.disabled = true; btn.textContent = "⟳ Corriendo…"; }
  try {
    await _runScraperInstanceAndToast(instanceId);
  } catch (e) {
    showToast(e.message, "err", 0, { titulo: `No se pudo actualizar ${_cuentaByFuente(fuente)?.nombre || fuente}`,
      reintentar: () => runCuentaInstance(fuente, instanceId) });
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = "▶ Ejecutar ahora"; }
    refreshAfterDataChange();
  }
}

async function deleteCuentaInstance(fuente, instanceId) {
  if (!(await askConfirm("Las cuentas que la usaban quedan sin scraper asignado (no se borra ningún gasto).", { title: "¿Eliminar esta instancia de scraper?", confirmLabel: "🗑 Eliminar", danger: true }))) return;
  try {
    const res = await api(`/api/scraper-instances/${instanceId}`, { method: "DELETE" });
    if (!res.ok) throw new Error(await res.text());
    showToast("Instancia eliminada", "ok");
    loadCuentas();
  } catch (e) {
    showToast("✗ " + e.message, "err");
  }
}

async function importUnmatchedInst(banco, instId) {
  const btn = document.getElementById(`btn-import-inst-${instId}`);
  if (btn) { btn.disabled = true; btn.textContent = "⟳ Importando…"; }
  try {
    const res  = await api(`/api/scrapers/${banco}/importar-pendientes`, { method: "POST" });
    const data = await res.json();
    if (res.ok) {
      showToast(
        data.imported > 0
          ? `✓ ${data.imported} movimientos importados a Gastos`
          : "Sin movimientos pendientes",
        "ok"
      );
      if (data.imported > 0) loadCuentas();
    } else {
      showToast(`✗ ${data.detail || "Error"}`, "err");
    }
  } catch(e) {
    showToast(`✗ ${e.message}`, "err");
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = "⬆ Importar pendientes"; }
  }
}

let _totpRequestIdInst = {};

async function startTotpSetupInst(banco, instId) {
  const btn  = document.getElementById(`btn-totp-inst-${instId}`);
  const area = document.getElementById(`totp-area-inst-${instId}`);
  if (btn) { btn.disabled = true; btn.textContent = "⟳ Iniciando…"; }
  try {
    const res  = await api(`/api/scrapers/${banco}/session-setup`, { method: "POST" });
    const data = await res.json();
    _totpRequestIdInst[instId] = data.request_id;
    if (area) area.style.display = "";
    document.getElementById(`totp-input-inst-${instId}`)?.focus();
  } catch(e) {
    showToast(`✗ ${e.message}`, "err");
  } finally {
    if (btn) { btn.disabled = false; btn.textContent = "🔑 Iniciar sesión TOTP"; }
  }
}

async function submitTotpCodeInst(banco, instId) {
  const code      = document.getElementById(`totp-input-inst-${instId}`)?.value?.trim();
  const requestId = _totpRequestIdInst[instId];
  const msgEl     = document.getElementById(`totp-msg-inst-${instId}`);
  if (!code || !requestId) { if (msgEl) msgEl.textContent = "Ingresá el código primero."; return; }
  try {
    const res  = await api(`/api/scrapers/${banco}/totp`, {
      method: "POST",
      json: { code, request_id: requestId },
    });
    const data = await res.json();
    if (res.ok) {
      if (msgEl) msgEl.textContent = "✓ Sesión iniciada";
      const area = document.getElementById(`totp-area-inst-${instId}`);
      if (area) area.style.display = "none";
      delete _totpRequestIdInst[instId];
      loadCuentas();
    } else {
      if (msgEl) msgEl.textContent = `✗ ${data.detail || "Error"}`;
    }
  } catch(e) {
    if (msgEl) msgEl.textContent = `✗ ${e.message}`;
  }
}

function toggleCuentaEdit(fuente) {
  const row = document.getElementById(`ce-edit-${fuente}`);
  const open = row.style.display === "none";
  row.style.display = open ? "flex" : "none";
  if (open) document.getElementById(`ce-inp-${fuente}`)?.select();
}

async function saveCuentaSaldo(fuente) {
  const cuenta = _cuentasData.find(c => c.fuente === fuente);
  const moneda = cuenta?.moneda || "ARS";
  let body = {};
  if (moneda === "MULTI") {
    body.saldo     = _parseNum(document.getElementById(`ce-inp-ars-${fuente}`)?.value || "0");
    body.saldo_usd = _parseNum(document.getElementById(`ce-inp-usd-${fuente}`)?.value || "0");
  } else if (moneda === "USD") {
    body.saldo_usd = _parseNum(document.getElementById(`ce-inp-${fuente}`)?.value || "0");
  } else {
    body.saldo = _parseNum(document.getElementById(`ce-inp-${fuente}`)?.value || "0");
  }
  await api(`/api/cuentas/${fuente}`, {
    method: "PUT",
    json: body,
  });
  loadCuentas(); loadSaldos();
}

// Datos de la cuenta abierta (guardado al cambiar, Config → Cuentas): nombre, nombre corto,
// moneda, tipo, color, «Mostrar en Hoy» y palabras de transferencias, en un solo PUT.
// Solo se vuelve a dibujar el detalle si cambió la moneda o el tipo (para no sacarle el
// foco a quien sigue escribiendo); lo demás actualiza la lista y el título.
async function saveCuentaCampos() {
  const fuente = _cuentaSel;
  const c = _cuentasData.find(x => x.fuente === fuente);
  const v = id => document.getElementById(`${id}-${fuente}`);
  if (!c || !v("cd-nom")) return;
  const nombre = v("cd-nom").value.trim();
  const hex = v("cd-hex").value.trim();
  const body = {
    color: /^#[0-9a-fA-F]{6}$/.test(hex) ? hex : null,   // vacío o inválido = sin color propio
    short_name: v("cd-sn").value.trim() || null,
    moneda: v("cd-mon").value, cuenta_tipo: v("cd-tip").value,
    activa: v("cd-act").checked ? 1 : 0,
    punta_palabras: v("cd-pun").value.split("\n").map(x => x.trim()).filter(Boolean).join(", "),
  };
  if (nombre) body.nombre = nombre;
  const estructural = body.moneda !== c.moneda || body.cuenta_tipo !== (c.cuenta_tipo || "bank");
  const res = await api(`/api/cuentas/${fuente}`, { method: "PUT", json: body });
  if (!res.ok) throw new Error("PUT cuenta " + res.status);
  // loadSaldos actualiza _widgetCuentas (caché de los íconos): antes de dibujar.
  await loadSaldos();
  _cuentasData = _ordenarArchivadas(_cuentasData);
  if (estructural) await loadCuentas();
  else {
    const lista = document.querySelector(".cuentas-lista"); if (lista) lista.innerHTML = _cuentasListaHtml();
    const t = document.querySelector(`#cuenta-card-${CSS.escape(fuente)} .cd-titulo`);
    const n = _cuentasData.find(x => x.fuente === fuente)?.nombre; if (t && n) t.textContent = n;
  }
  await loadGastos();
}

async function moveCuenta(fuente, dir) {
  const idx = _cuentasData.findIndex(c => c.fuente === fuente);
  if (idx < 0) return;
  const j = idx + dir;
  if (j < 0 || j >= _cuentasData.length) return;
  // Swap optimista para feedback inmediato
  const arr = _cuentasData.slice();
  [arr[idx], arr[j]] = [arr[j], arr[idx]];
  _cuentasData = arr;
  renderCuentas();
  _populateFuenteSelects();
  try {
    const res = await api(`/api/cuentas/reorder`, {
      method: "POST",
      json: { fuentes: _cuentasData.map(c => c.fuente) },
    });
    if (!res.ok) throw new Error("reorder falló");
    loadSaldos();   // refleja el nuevo orden en los chips de la home
  } catch (e) {
    showToast("✗ No se pudo guardar el orden", "err");
    loadCuentas();  // resync desde backend
  }
}

// Archivar: la cuenta sale de Hoy, de los totales y de los selectores y su scraper se pausa
// (si ya no le queda otra cuenta activa); los movimientos se conservan. Es reversible.
async function archivarCuenta(fuente, archivada, esDeshacer = false) {
  const r = await api(`/api/cuentas/${encodeURIComponent(fuente)}/archivar`, { method: "POST", json: { archivada } });
  if (!r.ok) { showToast("No se pudo " + (archivada ? "archivar" : "desarchivar") + " la cuenta", "err"); return; }
  const j = await r.json();
  const extra = j.scraper === "pausado" ? ": su scraper quedó pausado" : j.scraper === "reanudado" ? ": su scraper se reanudó" : "";
  showToast((archivada ? "Cuenta archivada" : "Cuenta desarchivada") + extra, "ok", 4000,
    esDeshacer ? {} : { acciones: [{ label: "Deshacer", onClick: () => archivarCuenta(fuente, !archivada, true) }] });
  await loadSaldos(); await loadCuentas();
  if (typeof refreshAfterDataChange === "function") refreshAfterDataChange();
}

async function toggleCuentaActiva(fuente, activa) {
  await api(`/api/cuentas/${fuente}`, {
    method: "PUT",
    json: {activa},
  });
  loadCuentas(); loadSaldos();
}

async function deleteCuenta(fuente) {
  // Contar gastos para mostrar warning preciso
  let gastosCount = 0;
  try {
    const r = await api(`/api/cuentas/${encodeURIComponent(fuente)}/gastos-count`);
    if (r.ok) gastosCount = (await r.json()).gastos || 0;
  } catch (_) {}

  const titulo = gastosCount > 0
    ? `¿Eliminar la cuenta "${fuente}" y sus ${gastosCount} gastos?`
    : `¿Eliminar la cuenta "${fuente}"?`;
  const msg = gastosCount > 0
    ? `⚠ Esto es irreversible. Los gastos vinculados (y movimientos del scraper si los hay) se borran.\n` +
      `Si la cuenta usa un scraper, la instancia NO se borra (otras cuentas podrían usarla).`
    : "No tiene gastos asociados.";
  if (!(await askConfirm(msg, { title: titulo, confirmLabel: "🗑 Eliminar", danger: true }))) return;

  try {
    const res = await api(`/api/cuentas/${encodeURIComponent(fuente)}`, {method:"DELETE"});
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || "Error al borrar");
    showToast(`Cuenta eliminada${data.gastos_deleted ? ` (${data.gastos_deleted} gastos)` : ""}`, "ok");
    loadCuentas(); loadSaldos();
  } catch (e) {
    showToast("✗ " + e.message, "err");
  }
}

async function loadMovimientos(fuente) {
  const res  = await api(`/api/cuentas/${fuente}/movimientos`);
  const movs = await res.json();
  const wrap = document.getElementById(`movs-list-${fuente}`);
  if (!movs.length) {
    wrap.innerHTML = `<p style="color:var(--text-muted);font-size:var(--fs-sm);padding:.25rem 0">Sin movimientos.</p>`;
    return;
  }
  wrap.innerHTML = `<table class="cuenta-movs-table">
    <thead><tr><th>Fecha</th><th>Descripción</th><th>Monto</th><th>Cat.</th><th></th></tr></thead>
    <tbody>
      ${movs.map(m => {
        const v = parseFloat(m.monto);
        // v0.2.35: positive = egreso (red), negative = ingreso (green)
        const isEg = v > 0;
        const cls  = isEg ? "mov-monto-neg" : "mov-monto-pos";
        const sign = isEg ? "" : "+";
        return `<tr>
          <td>${_fmtDMY(m.fecha)}</td>
          <td>${escHtml(m.descripcion)}</td>
          <td class="${cls}">${sign}${_fmtNum2(Math.abs(v))} ${escHtml(m.moneda)}</td>
          <td>${escHtml(m.categoria||"")}</td>
          <td><button class="btn btn-sm btn-danger"
              onclick="deleteMovimiento('${fuente}',${m.id})">✕</button></td>
        </tr>`;
      }).join("")}
    </tbody>
  </table>`;
}

async function deleteMovimiento(fuente, id) {
  await api(`/api/cuentas/${fuente}/movimientos/${id}`, {method:"DELETE"});
  loadMovimientos(fuente);
  loadCuentas(); loadSaldos();
}

async function deleteGasto(id) {
  return showConfirm("¿Eliminar este gasto?", async () => {
    const res = await api(`/api/gastos/${id}`, {method:"DELETE"});
    if (res.ok) { refreshAfterDataChange(); }
    else showToast("No se pudo eliminar el gasto.", "err");
  }, { mensaje: "Se elimina junto con su movimiento. Si es un duplicado no vuelve; si es un movimiento real, el scraper podría re-importarlo en la próxima corrida.",
       confirmLabel: "🗑 Eliminar", danger: true });
}

document.getElementById("btn-add-cuenta").addEventListener("click", () => openCreateCuentaModal());

function openCreateCuentaModal() {
  // Lista de scrapers disponibles (instancias actuales + tipos para crear nuevas)
  const instOpts = (_scraperInstances || []).map(i =>
    `<option value="${i.id}">${escHtml(i.banco)} — ${escHtml(i.nombre)}</option>`
  ).join("");
  const typeOpts = (_scraperTypes || []).map(t =>
    `<option value="__new__:${t.banco}">+ Nueva instancia ${escHtml(t.nombre)}</option>`
  ).join("");

  _buildDialog("create-cuenta-modal", `
    <div class="modal" style="max-width:480px">
      <h3>Crear nueva cuenta</h3>
      <div class="scraper-field">
        <label for="cc-nombre">Nombre</label>
        <input id="cc-nombre" type="text" placeholder="ej: Efectivo, Cuenta Nación, BBVA Pesos…">
      </div>
      <div class="scraper-field">
        <label>Tipo</label>
        <div class="u-flex u-col u-gap-04 u-fs-md">
          <label class="u-pointer">
            <input type="radio" name="cc-tipo" value="manual" checked
                   onchange="_onCuentaTipoChange()">
            <strong>Manual</strong> <span class="u-muted">— cargo movimientos a mano</span>
          </label>
          <label class="u-pointer">
            <input type="radio" name="cc-tipo" value="pdf"
                   onchange="_onCuentaTipoChange()">
            <strong>PDF parser</strong> <span class="u-muted">— alimentada por PDFs de resumen importados</span>
          </label>
          <label class="u-pointer">
            <input type="radio" name="cc-tipo" value="scraper"
                   onchange="_onCuentaTipoChange()">
            <strong>Scraper</strong> <span class="u-muted">— alimentada por un scraper (login automático)</span>
          </label>
        </div>
      </div>
      <div class="scraper-field">
        <label for="cc-moneda">Moneda</label>
        <select id="cc-moneda">
          <option value="ARS">ARS – pesos</option>
          <option value="USD">USD – dólares</option>
        </select>
      </div>
      <div class="scraper-field" id="cc-scraper-row" style="display:none">
        <label for="cc-scraper">Scraper (opcional)</label>
        <select id="cc-scraper">
          <option value="">(sin scraper — solo PDFs / API)</option>
          ${instOpts ? `<optgroup label="Instancias existentes">${instOpts}</optgroup>` : ""}
          ${typeOpts ? `<optgroup label="Crear nueva instancia">${typeOpts}</optgroup>` : ""}
        </select>
        <span class="field-hint">
          Para BBVA e InvertirOnline el "producto" se asigna por moneda (ARS → Pesos, USD → Dolares):
          podés linkear una cuenta USD a la misma instancia que ya tenés para separar pesos y dólares.
          Si elegís "Nueva instancia", la creo deshabilitada y luego completás credenciales en el panel inline de la cuenta.
        </span>
      </div>
      <div class="modal-footer">
        <button class="btn" onclick="closeCreateCuentaModal()">❌ Cancelar</button>
        <button class="btn btn-primary" onclick="submitCreateCuenta()">Crear cuenta</button>
      </div>
    </div>`, closeCreateCuentaModal);
  setTimeout(() => document.getElementById("cc-nombre")?.focus(), 50);
}

function closeCreateCuentaModal() {
  _hideDialog("create-cuenta-modal");
}

function _onCuentaTipoChange() {
  const tipo = document.querySelector('input[name="cc-tipo"]:checked')?.value;
  const row  = document.getElementById('cc-scraper-row');
  if (row) row.style.display = (tipo === "scraper") ? "block" : "none";
}

async function submitCreateCuenta() {
  const nombre   = (document.getElementById("cc-nombre")?.value || "").trim();
  const tipoSel  = document.querySelector('input[name="cc-tipo"]:checked')?.value || "manual";
  const moneda   = document.getElementById("cc-moneda")?.value || "ARS";
  const scrSel   = document.getElementById("cc-scraper")?.value || "";

  if (!nombre) { errorCampo(document.getElementById("cc-nombre"), "Ingresá un nombre."); return; }

  // Mapeo UI tipo → backend
  //   manual  → tipo=manual
  //   pdf     → tipo=auto, sin scraper
  //   scraper → tipo=auto, con scraper_instance_id
  const backendTipo = (tipoSel === "manual") ? "manual" : "auto";

  let instanceId = null;
  let productKey = "main";

  if (tipoSel === "scraper" && scrSel) {
    if (scrSel.startsWith("__new__:")) {
      // Crear nueva instancia primero
      const banco = scrSel.split(":")[1];
      const tdef  = _scraperTypes.find(t => t.banco === banco);
      const sugg  = `${tdef?.nombre || banco} ${nombre}`.trim();
      const instNombre = prompt(`Nombre para la nueva instancia de ${tdef?.nombre || banco}:`, sugg);
      if (!instNombre) return;   // canceló → abortar todo
      if (banco === "bbva" || banco === "invertironline") {
        productKey = (moneda || "ARS").toUpperCase();
      }
      try {
        const r = await api(`/api/scraper-instances`, {
          method: "POST",
          json: {
            banco, nombre: instNombre,
            config: { enabled: false },
            schedule: tdef?.schedule_default || "every:4h",
            enabled: false,
          },
        });
        const data = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(data?.detail || "Error creando instancia");
        instanceId = data.instance_id;
      } catch (e) {
        showToast("✗ " + e.message, "err");
        return;
      }
    } else {
      // Instancia existente
      instanceId = parseInt(scrSel, 10);
      const inst = _getInstanceById(instanceId);
      if (inst?.banco === "bbva" || inst?.banco === "invertironline") {
        productKey = (moneda || "ARS").toUpperCase();
      }
    }
  }

  const body = { nombre, moneda, tipo: backendTipo };
  if (tipoSel === "scraper" && instanceId) {
    body.scraper_instance_id = instanceId;
    body.scraper_product_key = productKey;
  }

  try {
    const res = await api(`/api/cuentas`, {
      method: "POST",
      json: body,
    });
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data?.detail || "Error al crear la cuenta");
    const label = (tipoSel === "manual") ? "manual"
                : (tipoSel === "pdf") ? "PDF parser" : "scraper";
    showToast(`Cuenta "${nombre}" (${moneda}, ${label}) creada.`, "ok");
    closeCreateCuentaModal();
    loadCuentas();
    loadSaldos();
  } catch (e) {
    showToast("✗ " + e.message, "err");
  }
}

// ── Personas (Config tab) ─────────────────────────────────────────────────────
let _usuariosConfig = {usuarios: ["Titular","Adicional"], fuente_usuario: {}, reglas_usuario: [], cardholder_usuario: {}};
let _userRules = [];

async function loadUsuarios() {
  const res = await api(`/api/config/usuarios`);
  _usuariosConfig = await res.json();
  _userRules = (_usuariosConfig.reglas_usuario || []).map(r => ({
    palabras: Array.isArray(r.palabras) ? r.palabras.map(String) : [],
    usuario:  r.usuario || "",
    fuentes:  Array.isArray(r.fuentes) ? r.fuentes : [],
  }));
  _populateUsuarioDropdowns();
  renderUsuarios();
  renderUserRules();
}

function _populateUsuarioDropdowns() {
  // TODO: agregar opción "Sin usuario" (value="__none__") para filtrar gastos
  // sin persona asignada y poder categorizarlos fácilmente desde la tabla.
  ["filter-usuario","cf-usuario","cq-filter-usuario"].forEach(id => {
    const sel = document.getElementById(id);
    if (!sel) return;
    const cur = sel.value;
    sel.innerHTML = `<option value="">Personas</option>` +
      (_usuariosConfig.usuarios || []).map(u =>
        `<option value="${escHtml(u)}">${escHtml(u)}</option>`
      ).join("");
    if (cur) sel.value = cur;
  });
}

function renderUsuarios() {
  const list = document.getElementById("usuarios-list");
  if (!list) return;
  const users = _usuariosConfig.usuarios || [];
  // Chips for existing users + an inline "+" chip at the end
  list.innerHTML = users.map((u, i) => `
    <div class="usuario-chip" title="Click para renombrar">
      <span onclick="startRenameUsuario(${i})">${escHtml(u)}</span>
      ${i >= 2 ? `<button class="tag-x" type="button" onclick="removeUsuario(${i})">×</button>` : ""}
    </div>`).join("") +
    `<div class="usuario-chip usuario-add-chip" id="usuario-add-chip" onclick="startAddUsuario()" title="Agregar usuario">
      <span>+</span>
    </div>`;

  const _autoFuentesFallback = [
    {id:"amex",        label:"AMEX"},
    {id:"bbva_mc",     label:"BBVA Mastercard"},
    {id:"bbva_visa",   label:"BBVA Visa"},
    {id:"bbva_cuenta", label:"BBVA Cuenta"},
    {id:"galicia_mc",  label:"Galicia MC"},
    {id:"mercadopago", label:"MercadoPago"},
  ];
  const _FUENTES = _cuentasData.length > 0
    ? _cuentasData.filter(c => c.tipo !== "manual").map(c => ({id: c.fuente, label: c.nombre}))
    : _autoFuentesFallback;
  const map = document.getElementById("fuente-usuario-map");
  if (!map) return;
  const fuMap = _usuariosConfig.fuente_usuario || {};
  map.innerHTML = `
    <table class="presup-table">
      <thead><tr><th>Fuente</th><th>Persona por defecto</th></tr></thead>
      <tbody>
        ${_FUENTES.map(f => `<tr>
          <td>${f.label}</td>
          <td>
            <select class="fuente-usuario-sel" aria-label="Persona por defecto de ${escHtml(String(f.label || f.id))}" data-fuente="${f.id}"
                    onchange="saveFuenteUsuario('${f.id}',this.value)">
              <option value="">— Sin asignar —</option>
              ${users.map(u =>
                `<option value="${escHtml(u)}" ${fuMap[f.id]===u?"selected":""}>${escHtml(u)}</option>`
              ).join("")}
            </select>
          </td>
        </tr>`).join("")}
      </tbody>
    </table>`;

  renderCardholderMap();
}

// Titulares de tarjeta vistos (cacheados tras la 1ra carga de la sección).
let _cardholdersSeen = null;

async function renderCardholderMap() {
  const box = document.getElementById("cardholder-usuario-map");
  if (!box) return;
  const users = _usuariosConfig.usuarios || [];
  const chMap = _usuariosConfig.cardholder_usuario || {};

  // Cargar titulares vistos del backend una sola vez.
  if (_cardholdersSeen === null) {
    try {
      const res = await api(`/api/config/cardholders`);
      _cardholdersSeen = (await res.json()).cardholders || [];
    } catch { _cardholdersSeen = []; }
  }

  // Unión de titulares vistos + los ya mapeados (por si dejaron de aparecer).
  const titulares = [...new Set([..._cardholdersSeen, ...Object.keys(chMap)])].sort();

  if (titulares.length === 0) {
    box.innerHTML = `<p class="rules-hint u-m-0">
      Todavía no se detectaron titulares. Corré el scraper al menos una vez.</p>`;
    return;
  }

  box.innerHTML = `
    <table class="presup-table" style="max-width:520px">
      <thead><tr><th>Titular</th><th>Persona</th></tr></thead>
      <tbody>
        ${titulares.map(ch => `<tr>
          <td class="u-mono u-fs-sm">${escHtml(ch)}</td>
          <td>
            <select class="cardholder-usuario-sel" data-ch="${escHtml(ch)}"
                    onchange="saveCardholderUsuario(this.dataset.ch,this.value)">
              <option value="">— Sin asignar —</option>
              ${users.map(u =>
                `<option value="${escHtml(u)}" ${chMap[ch]===u?"selected":""}>${escHtml(u)}</option>`
              ).join("")}
            </select>
          </td>
        </tr>`).join("")}
      </tbody>
    </table>`;
}

async function saveCardholderUsuario(cardholder, usuario) {
  _usuariosConfig.cardholder_usuario = _usuariosConfig.cardholder_usuario || {};
  if (usuario) _usuariosConfig.cardholder_usuario[cardholder] = usuario;
  else         delete _usuariosConfig.cardholder_usuario[cardholder];
  await _saveUsuariosConfig();
  showToast("✓ Guardado", "ok", 1500);
}

async function removeUsuario(i) {
  if (i < 2) return;
  _usuariosConfig.usuarios.splice(i, 1);
  await _saveUsuariosConfig();
  _populateUsuarioDropdowns();
  renderUsuarios();
}

async function saveFuenteUsuario(fuente, usuario) {
  _usuariosConfig.fuente_usuario = _usuariosConfig.fuente_usuario || {};
  _usuariosConfig.fuente_usuario[fuente] = usuario;
  await _saveUsuariosConfig();
  showToast("✓ Guardado", "ok", 1500);
}

async function _saveUsuariosConfig() {
  _syncUserRules();
  await api(`/api/config/usuarios`, {
    method: "PUT",
    json: {..._usuariosConfig, reglas_usuario: _userRules},
  });
}

function startAddUsuario() {
  const chip = document.getElementById("usuario-add-chip");
  if (!chip) return;
  chip.onclick = null;
  chip.innerHTML = `
    <input id="nuevo-usuario-input" type="text" placeholder="Nombre…"
           style="border:none;background:transparent;outline:none;width:110px"
           onkeydown="handleAddUsuarioKey(event)">
    <button class="tag-x" type="button" onclick="saveNewUsuario()">✓</button>
    <button class="tag-x" type="button" onclick="renderUsuarios()">×</button>`;
  document.getElementById("nuevo-usuario-input")?.focus();
}

async function saveNewUsuario() {
  const n = (document.getElementById("nuevo-usuario-input")?.value || "").trim();
  if (!n) { renderUsuarios(); return; }
  if ((_usuariosConfig.usuarios || []).includes(n)) {
    errorCampo(document.getElementById("nuevo-usuario-input"), "Ya existe esa persona."); return;
  }
  _usuariosConfig.usuarios = [...(_usuariosConfig.usuarios || []), n];
  await _saveUsuariosConfig();
  _populateUsuarioDropdowns();
  renderUsuarios();
  showToast(`✓ Persona "${n}" agregada`, "ok");
}

function handleAddUsuarioKey(e) {
  if (e.key === "Enter")  { e.preventDefault(); saveNewUsuario(); }
  if (e.key === "Escape") renderUsuarios();
}

function startRenameUsuario(i) {
  const chips = document.querySelectorAll("#usuarios-list .usuario-chip:not(.usuario-add-chip)");
  const chip  = chips[i];
  if (!chip) return;
  const span = chip.querySelector("span");
  if (!span) return;
  const old = _usuariosConfig.usuarios[i] || "";
  span.outerHTML = `
    <input id="ru-inp-${i}" type="text" value="${escHtml(old)}"
           style="border:none;background:transparent;outline:none;width:110px;color:inherit"
           onkeydown="handleRenameUsuarioKey(event,${i})">
    <button class="tag-x" type="button" onclick="saveRenameUsuario(${i})">✓</button>
    <button class="tag-x" type="button" onclick="renderUsuarios()">×</button>`;
  const inp = document.getElementById(`ru-inp-${i}`);
  inp?.focus(); inp?.select();
}

async function saveRenameUsuario(i) {
  const inp     = document.getElementById(`ru-inp-${i}`);
  const newName = (inp?.value || "").trim();
  const oldName = _usuariosConfig.usuarios[i];
  if (!newName || newName === oldName) { renderUsuarios(); return; }
  if ((_usuariosConfig.usuarios || []).some((u, j) => j !== i && u === newName)) {
    errorCampo(inp, "Ya existe esa persona."); return;
  }
  _usuariosConfig.usuarios[i] = newName;
  // Propagate rename into fuente_usuario map
  Object.keys(_usuariosConfig.fuente_usuario || {}).forEach(f => {
    if (_usuariosConfig.fuente_usuario[f] === oldName)
      _usuariosConfig.fuente_usuario[f] = newName;
  });
  // Propagate rename into cardholder_usuario map
  Object.keys(_usuariosConfig.cardholder_usuario || {}).forEach(ch => {
    if (_usuariosConfig.cardholder_usuario[ch] === oldName)
      _usuariosConfig.cardholder_usuario[ch] = newName;
  });
  // Propagate into user rules
  _userRules.forEach(r => { if (r.usuario === oldName) r.usuario = newName; });
  await _saveUsuariosConfig();
  // Also rename in existing gastos rows in the DB
  const dbRes = await api(`/api/config/usuarios/rename-db`, {
    method: "POST",
    json: {old: oldName, new: newName},
  });
  const dbData = dbRes.ok ? await dbRes.json() : {};
  _populateUsuarioDropdowns();
  renderUsuarios();
  renderUserRules();
  const extra = dbData.actualizados > 0 ? ` (${dbData.actualizados} gastos actualizados)` : "";
  showToast(`✓ "${oldName}" → "${newName}"${extra}`, "ok", 3000);
}

function handleRenameUsuarioKey(e, i) {
  if (e.key === "Enter")  { e.preventDefault(); saveRenameUsuario(i); }
  if (e.key === "Escape") renderUsuarios();
}

loadUsuarios();
loadImportaciones();

// ── Reglas de asignación de persona ──────────────────────────────────────────

let _dragUserSrcIdx = null;

function renderUserRules() {
  const list = document.getElementById("user-rules-list");
  if (!list) return;
  const users = _usuariosConfig.usuarios || ["Titular", "Adicional"];

  // Duplicate-word map
  const wordMap = {};
  _userRules.forEach((r, i) => r.palabras.forEach(w => {
    const k = w.toLowerCase();
    if (!wordMap[k]) wordMap[k] = [];
    wordMap[k].push(i);
  }));
  const dupes = new Set(Object.entries(wordMap).filter(([, v]) => v.length > 1).map(([k]) => k));

  list.innerHTML = "";
  _userRules.forEach((rule, i) => {
    const card = document.createElement("div");
    card.className = "rule-card";
    card.draggable = true;

    const tagsHtml = rule.palabras.map((w, j) => {
      const isDup = dupes.has(w.toLowerCase());
      return `<span class="tag${isDup ? " tag-dup" : ""}" title="${isDup ? "Esta palabra ya está en otra regla" : ""}">
        <span class="tag-label al-mantener" title="Doble clic (o mantener apretado) para editar" ondblclick="editUserTag(${i},${j})">${escHtml(w)}</span>
        <button class="tag-x" type="button" onclick="removeUserTag(${i},${j})">×</button>
      </span>`;
    }).join("");

    const userOpts = users.map(u =>
      `<option value="${escHtml(u)}" ${rule.usuario === u ? "selected" : ""}>${escHtml(u)}</option>`
    ).join("");

    card.innerHTML = `
      <div class="rule-header">
        <span class="drag-handle" title="Arrastrar para reordenar">⠿</span>
        <span class="rule-num">#${i + 1}</span>
        <select class="user-rule-sel u-minw-140" data-i="${i}">
          <option value="">— Persona —</option>
          ${userOpts}
        </select>
        ${_buildFuentesPickerHtml(i, rule.fuentes || []).replace(/class="fuentes-picker"/g, 'class="fuentes-picker user-fuentes-picker"')}
        <button type="button" class="btn btn-sm" onclick="openUserRulePreview(${i})">▶ Probar</button>
        <button type="button" class="btn btn-danger btn-sm" onclick="removeUserRule(${i})">✕</button>
      </div>
      <div class="rule-tags" id="user-tags-${i}">${tagsHtml}</div>
      <div class="rule-add">
        <input class="tag-input user-tag-input" data-i="${i}"
               placeholder="Escribí una palabra y presioná Enter…"
               onkeydown="addUserTag(event,${i})">
      </div>`;
    list.appendChild(card);

    // Drag events
    card.addEventListener("dragstart", e => { _dragUserSrcIdx = i; card.classList.add("dragging"); e.dataTransfer.effectAllowed = "move"; });
    card.addEventListener("dragend",   () => card.classList.remove("dragging"));
    card.addEventListener("dragover",  e => { e.preventDefault(); card.classList.add("drag-over"); });
    card.addEventListener("dragleave", () => card.classList.remove("drag-over"));
    card.addEventListener("drop", e => {
      e.preventDefault(); card.classList.remove("drag-over");
      if (_dragUserSrcIdx === null || _dragUserSrcIdx === i) return;
      _syncUserRules();
      const [moved] = _userRules.splice(_dragUserSrcIdx, 1);
      _userRules.splice(i, 0, moved);
      _dragUserSrcIdx = null;
      renderUserRules(); _scheduleSaveUserRules();
    });

    // Fuentes picker — update summary on change
    const picker = card.querySelector(".user-fuentes-picker");
    if (picker) {
      picker.querySelectorAll(".fuente-chk").forEach(chk => {
        chk.addEventListener("change", () => {
          const checked = [...picker.querySelectorAll(".fuente-chk:checked")].map(c => c.value);
          picker.querySelector(".fuentes-summary").textContent =
            checked.length === 0 ? "Todas las fuentes" : `${checked.length} fuente${checked.length > 1 ? "s" : ""}`;
          _scheduleSaveUserRules();
        });
      });
    }
  });
}

function _syncUserRules() {
  document.querySelectorAll(".user-rule-sel").forEach((sel, i) => {
    if (_userRules[i]) _userRules[i].usuario = sel.value;
  });
  document.querySelectorAll(".user-fuentes-picker").forEach((picker, i) => {
    if (!_userRules[i]) return;
    _userRules[i].fuentes = [...picker.querySelectorAll(".fuente-chk:checked")].map(c => c.value);
  });
}

let _saveUserRulesTimer = null;
function _scheduleSaveUserRules() {
  clearTimeout(_saveUserRulesTimer);
  _saveUserRulesTimer = setTimeout(async () => {
    _syncUserRules();
    const reglas = _userRules
      .filter(r => r.palabras.length > 0 && r.usuario)
      .map(r => ({palabras: r.palabras, usuario: r.usuario, fuentes: r.fuentes || []}));
    const res = await api(`/api/config/usuarios`, {
      method: "PUT",
      json: {..._usuariosConfig, reglas_usuario: reglas},
    });
    showToast(res.ok ? "✓ Reglas guardadas" : "❌ Error al guardar", res.ok ? "ok" : "err", res.ok ? 2000 : 0);
  }, 800);
}

document.getElementById("user-rules-list")?.addEventListener("focusout", _scheduleSaveUserRules);

function removeUserRule(i)   { _syncUserRules(); _userRules.splice(i, 1); renderUserRules(); _scheduleSaveUserRules(); }
function removeUserTag(i, j) { _syncUserRules(); _userRules[i].palabras.splice(j, 1); renderUserRules(); _scheduleSaveUserRules(); }
function addUserTag(event, i) {
  if (event.key !== "Enter") return;
  event.preventDefault();
  const word = event.target.value.trim();
  if (!word) return;
  _syncUserRules();
  if (!_userRules[i].palabras.includes(word)) _userRules[i].palabras.push(word);
  renderUserRules();
  document.querySelectorAll(".user-tag-input")[i]?.focus();
  _scheduleSaveUserRules();
}
function editUserTag(i, j) {
  _syncUserRules();
  const labelEl = document.querySelector(`#user-tags-${i} .tag:nth-child(${j+1}) .tag-label`);
  if (!labelEl) return;
  const orig = _userRules[i].palabras[j];
  const inp = document.createElement("input");
  inp.className = "tag-edit-input";
  inp.value = orig;
  inp.style.width = Math.max(60, orig.length * 8) + "px";
  let saved = false;
  function doSave() {
    if (saved) return; saved = true;
    const val = inp.value.trim();
    if (!val) { _userRules[i].palabras.splice(j, 1); }
    else       { _userRules[i].palabras[j] = val; }
    renderUserRules(); _scheduleSaveUserRules();
  }
  inp.addEventListener("keydown", e => {
    if (e.key === "Enter")  { e.preventDefault(); doSave(); }
    if (e.key === "Escape") { saved = true; renderUserRules(); }
  });
  inp.addEventListener("blur", doSave);
  labelEl.replaceWith(inp);
  inp.focus(); inp.select();
}

document.getElementById("btn-add-user-rule")?.addEventListener("click", () => {
  _syncUserRules();
  _userRules.push({palabras: [], usuario: "", fuentes: []});
  renderUserRules();
  const el = document.querySelectorAll(".user-rule-sel").at(-1);
  el?.focus();
  el?.scrollIntoView({behavior: "smooth", block: "nearest"});
});

document.getElementById("btn-export-user-rules")?.addEventListener("click", () => {
  window.location.href = `${BASE}/api/config/usuarios/rules/export`;
});

document.getElementById("btn-export-db")?.addEventListener("click", () => {
  window.location.href = `${BASE}/api/config/export-db`;
});

document.getElementById("btn-export-backup")?.addEventListener("click", () => {
  window.location.href = `${BASE}/api/config/export-backup`;
});

document.getElementById("inp-import-backup")?.addEventListener("change", e => {
  const file = e.target.files[0];
  e.target.value = "";
  if (!file) return;
  showConfirm(
    "¿Restaurar el backup?",
    async () => {
      const fd = new FormData();
      fd.append("file", file);
      const res  = await api(`/api/config/import-backup`, {method: "POST", body: fd});
      const data = await res.json().catch(() => ({}));
      if (res.ok) {
        showToast(`✓ Backup restaurado (${(data.restaurados || []).join(", ")}). Recargando…`, "ok", 2500);
        setTimeout(() => window.location.reload(), 1800);
      } else {
        showToast(`❌ ${data.detail || "Error al restaurar"}`, "err", 0);
      }
    },
    { mensaje: "REEMPLAZA todos tus datos actuales por los del backup. No se puede deshacer.", confirmLabel: "♻ Restaurar", danger: true }
  );
});

document.getElementById("inp-import-user-rules")?.addEventListener("change", async e => {
  const file = e.target.files[0];
  if (!file) return;
  const fd = new FormData();
  fd.append("file", file);
  const res  = await api(`/api/config/usuarios/rules/import`, {method: "POST", body: fd});
  const data = await res.json();
  if (res.ok) {
    showToast(`✓ ${data.reglas} reglas importadas`, "ok", 3000);
    loadUsuarios();
  } else {
    showToast(`❌ ${data.detail || "Error al importar"}`, "err", 0);
  }
  e.target.value = "";
});

document.getElementById("btn-apply-user-rules")?.addEventListener("click", async () => {
  const btn = document.getElementById("btn-apply-user-rules");
  btn.disabled = true; btn.textContent = "Aplicando…";
  try {
    const res  = await api(`/api/config/usuarios/apply`, {method: "POST"});
    const data = await res.json();
    if (res.ok) {
      showToast(`✓ ${data.asignados} movimientos asignados`, "ok");
      loadGastos();
    } else {
      showToast("Error al aplicar reglas", "err", 0);
    }
  } finally { btn.disabled = false; btn.textContent = "🔄 Reaplicar a todos"; }
});

// ── Scrapers: estado por banco (lo llena loadCuentas) ───────────────────────────
let _scraperStatuses = {};

async function deleteScraperSession(banco) {
  if (!(await askConfirm("Se volverá a hacer login en el próximo run.", { title: `¿Borrar la sesión guardada de ${banco}?`, confirmLabel: "🗑 Borrar", danger: true }))) return;
  const res  = await api(`/api/scrapers/${banco}/session`, { method: "DELETE" });
  const data = await res.json();
  showToast(data.message || "Sesión eliminada", res.ok ? "ok" : "err");
}

// ── Log de diagnóstico ────────────────────────────────────────────────────────

function copyScraperLog(banco) {
  const pre = document.getElementById(`scraper-log-pre-${banco}`);
  if (!pre) return;
  navigator.clipboard.writeText(pre.textContent).then(() => {
    const btn = document.getElementById(`copy-log-btn-${banco}`);
    if (btn) {
      const orig = btn.innerHTML;
      btn.textContent = "✓ Copiado";
      setTimeout(() => { btn.innerHTML = orig; }, 2000);
    }
  }).catch(() => showToast("No se pudo copiar", "err"));
}

// ── Captura del último error (Akamai/captcha) ──────────────────────────────────
// Se carga recién al abrir el <details> — no precargamos la imagen para no
// pedirla en cada refresh de la página de Config si el usuario no la mira.
function loadErrorScreenshot(banco, imgId) {
  const img = document.getElementById(imgId);
  if (!img || img.dataset.loaded === "1") return;
  img.dataset.loaded = "1";
  img.src = `${BASE}/api/scrapers/${banco}/error-screenshot?_=${Date.now()}`;
}

// ── Registros ingresados (movimientos_raw) ─────────────────────────────────────

const _ESTADO_MOV = {
  new:       { cls: "mov-estado-new",       txt: "Nuevo"      },
  matched:   { cls: "mov-estado-matched",   txt: "Conciliado" },
  unmatched: { cls: "mov-estado-unmatched", txt: "Sin match"  },
  imported:  { cls: "mov-estado-imported",  txt: "Importado"  },
  ignored:   { cls: "mov-estado-ignored",   txt: "Ignorado"   },
};

async function loadScraperMovimientos(banco) {
  const details = document.getElementById(`movs-details-${banco}`);
  const el      = document.getElementById(`movs-list-${banco}`);
  if (!el || !details) return;
  if (details.open) return;          // clicking to close — do nothing
  if (details.dataset.loaded === "1") return;   // already loaded
  details.dataset.loaded = "1";
  await _fetchScraperMovimientos(banco, el);
}

async function refreshScraperMovimientos(banco) {
  const details = document.getElementById(`movs-details-${banco}`);
  const el      = document.getElementById(`movs-list-${banco}`);
  if (!el) return;
  if (details) details.dataset.loaded = "0";
  if (details && !details.open) details.open = true;
  details.dataset.loaded = "1";
  await _fetchScraperMovimientos(banco, el);
}

async function _fetchScraperMovimientos(banco, el) {
  el.innerHTML = '<span class="u-fs-sm u-muted">Cargando…</span>';
  try {
    const res  = await api(`/api/scrapers/movimientos-raw?fuente=${encodeURIComponent(banco)}&limit=100`);
    const allRows = res.ok ? await res.json() : [];
    // Mostrar todos los estados, incluyendo 'ignored' (sentinel anti-reimport).
    // El usuario puede borrarlos definitivamente desde acá si necesita limpiar la DB.
    const rows = allRows;
    if (!rows.length) {
      el.innerHTML = '<span class="u-fs-sm u-muted">Sin registros guardados.</span>';
      return;
    }
    // Detectar el scraped_at más reciente para marcar entradas "nuevas"
    const latestScrapedAt = rows.reduce((max, r) => r.scraped_at > max ? r.scraped_at : max, "");
    const nowMs = Date.now();

    el.innerHTML = rows.map(r => {
      const b      = _ESTADO_MOV[r.estado] || { cls: "", txt: r.estado };
      const monto  = _fmtNum2(Math.abs(r.monto));
      const prefix = r.moneda === "USD" ? "U$S " : "$ ";
      const neg    = r.monto < 0;

      // Nuevo = mismo scraped_at que la entrada más reciente
      const isNew  = r.scraped_at && r.scraped_at === latestScrapedAt;

      // Timestamp de scraped_at abreviado (va debajo de la fecha)
      let scrapedLabel = "";
      if (r.scraped_at) {
        try {
          const d = new Date(r.scraped_at + (r.scraped_at.endsWith("Z") ? "" : "Z"));
          const diffMin = Math.round((nowMs - d.getTime()) / 60000);
          if (diffMin < 1)         scrapedLabel = "ahora";
          else if (diffMin < 60)   scrapedLabel = `${diffMin}min`;
          else if (diffMin < 1440) scrapedLabel = d.toLocaleTimeString("es-AR", { hour: "2-digit", minute: "2-digit" });
          else                     scrapedLabel = d.toLocaleDateString("es-AR", { day: "2-digit", month: "2-digit" });
        } catch(_) {}
      }

      // Fecha cell: fecha principal + scraped_at como sub-línea
      const fechaCell = `<span class="scraper-mov-fecha">
        ${escHtml(_fmtDMY(r.fecha))}
        ${scrapedLabel ? `<span class="scraper-mov-scraped-time" title="Escaneado: ${escHtml(r.scraped_at || '')}">${escHtml(scrapedLabel)}</span>` : ''}
      </span>`;

      // Subtitle con detalles del raw_data (tipo de pago y operación)
      let rawSubtitle = "";
      try {
        const rd = r.raw_data ? (typeof r.raw_data === "string" ? JSON.parse(r.raw_data) : r.raw_data) : {};
        const typeLabels = {
          "account_money": "Billetera",
          "debit_card":    "Débito",
          "credit_card":   "Crédito",
          "ticket":        "Ticket/cupón",
          "atm":           "ATM",
          "digital_currency": "Cripto",
        };
        const opLabels = {
          "regular_payment":    "Pago",
          "money_transfer":     "Transferencia",
          "recurring_payment":  "Pago recurrente",
          "account_fund":       "Carga de saldo",
          "investment":         "Inversión",
          "pos_payment":        "Pago QR",
          "checkout_pro":       "Compra online",
          "checkout_on":        "Compra online",
          "money_outflows":     "Transf. saliente",
          "money_release":      "Liberación fondos",
          "partition_transfer": "Transf. interna",
        };
        const parts = [];
        if (rd.payment_type_id) parts.push(typeLabels[rd.payment_type_id] || rd.payment_type_id);
        if (rd.operation_type)  parts.push(opLabels[rd.operation_type]  || rd.operation_type);
        if (rd.payment_id)      parts.push(`#${rd.payment_id}`);
        if (parts.length) rawSubtitle = parts.join(" · ");
      } catch(_) {}

      // Desc cell: punto azul "●" si es nuevo, luego descripción + subtitle
      const descCell = `<span class="scraper-mov-desc" title="${escHtml(r.descripcion)}">
        ${isNew ? '<span class="scraper-mov-new-dot" title="Nuevo en el último run">●</span>' : ''}${escHtml(r.descripcion)}${rawSubtitle ? `<span class="scraper-mov-raw-sub">${escHtml(rawSubtitle)}</span>` : ''}
      </span>`;

      const isIgnored   = r.estado === 'ignored';
      // Borrado definitivo (hard delete) — quita la fila y el gasto vinculado.
      // El scraper podrá re-importar si la transacción está dentro del rango
      // de "dias" configurado.  Para bloquear definitivamente: reducir "dias"
      // o usar una regla de categorización.
      const delTitle    = "Borrar definitivamente (también borra el gasto vinculado)";
      const rowExtraClass = isIgnored ? " scraper-mov-row-ignored" : "";
      return `<div class="scraper-mov-row${rowExtraClass}" id="mov-row-${r.id}">
        ${fechaCell}
        ${descCell}
        <span class="scraper-mov-monto${neg ? " neg" : ""}">${prefix}${monto}</span>
        <span class="mov-estado-badge ${b.cls}">${b.txt}</span>
        <button class="btn-del-mov" onclick="deleteMovimientoRaw(${r.id},'${banco}',${isIgnored})" title="${delTitle}">✕</button>
      </div>`;
    }).join("");
  } catch(e) {
    el.innerHTML = `<span class="u-fs-sm u-danger">Error: ${escHtml(e.message)}</span>`;
  }
}

async function deleteMovimientoRaw(rawId, banco, isIgnored = false) {
  // Hard delete: la fila se elimina completamente, junto con el gasto vinculado
  // si lo había.  El scraper podrá re-importar la transacción si todavía cae
  // en el rango de "dias" configurado (para bloquear: bajar "dias" o usar
  // una regla de categorización que la filtre).
  const msg = "Si tiene un gasto vinculado, también se borrará.\n\n⚠ Si el scraper vuelve a correr y la transacción está dentro del rango de días configurado, la va a re-importar.";
  if (!(await askConfirm(msg, { title: "¿Borrar este registro?", confirmLabel: "🗑 Borrar", danger: true }))) return;
  try {
    const res = await api(`/api/scrapers/movimientos-raw/${rawId}`, { method: "DELETE" });
    if (res.ok) {
      const row = document.getElementById(`mov-row-${rawId}`);
      if (row) { row.style.opacity = "0"; setTimeout(() => row.remove(), 200); }
    } else {
      const d = await res.json().catch(() => ({}));
      showToast(`✗ ${d.detail || "Error al borrar"}`, "err");
    }
  } catch(e) {
    showToast(`✗ ${e.message}`, "err");
  }
}

// ── Budget vs real home chart ─────────────────────────────────────────────────
let _budgetChart       = null;
let _budgetData        = [];   // top-level only (for chips)
let _budgetAllData     = [];   // full vs_actual (for drill-down)
let _budgetAllCats     = [];
let _budgetSelectedCat = null; // chip seleccionado (null = todas)

function _applyBudChartMode(mode) {
  const card = document.getElementById("bud-chart-card");
  const btn  = document.getElementById("bud-chart-toggle");
  if (!card) return;
  card.classList.remove("chart-card--compact", "chart-card--hidden");
  if (mode === "compact") card.classList.add("chart-card--compact");
  if (mode === "hidden")  card.classList.add("chart-card--hidden");
  if (btn) {
    btn.textContent = _BUD_MODE_LABELS[mode] || "▾";
    btn.title       = _BUD_MODE_TITLES[mode] || "";
  }
}

function toggleBudChartMode() {
  const current = getUiPref("bud_chart_mode");
  const idx     = _BUD_MODE_CYCLE.indexOf(current);
  const next    = _BUD_MODE_CYCLE[(idx + 1) % _BUD_MODE_CYCLE.length];
  const stored  = JSON.parse(localStorage.getItem("ui_prefs") || "{}");
  stored.bud_chart_mode = next;
  localStorage.setItem("ui_prefs", JSON.stringify(stored));
  _applyBudChartMode(next);
}

function _getBudPrefs() {
  return JSON.parse(localStorage.getItem("bud_prefs") || "{}");
}
function _saveBudPrefs(patch) {
  localStorage.setItem("bud_prefs", JSON.stringify({ ..._getBudPrefs(), ...patch }));
}

// ── Solapa Hoy: presupuesto del período y a qué ritmo ─────────────────────────
// /api/hoy da el período en curso (respeta el ciclo de cobro) y los totales del
// presupuesto sumados igual que la tabla de Presupuesto.
// (_hoyPeriodo se declara arriba, junto a _ayerFecha: loadHoy corre al arrancar,
//  antes de llegar a esta parte del archivo)
async function loadHoy() {
  if (!document.getElementById("hoy-hero")) return;
  try {
    // Solo el período actual se guarda para la primera carga.
    if (_hoyPeriodo) {
      const r = await api(`/api/hoy?periodo=${encodeURIComponent(_hoyPeriodo)}`);
      if (r.ok) _renderHoy(await r.json());
    } else await _apiConCache(`/api/hoy`, _renderHoy);
  } catch (e) { console.warn("loadHoy:", e); }
}
// Mes anterior / siguiente (YYYY-MM). Volver al actual deja _hoyPeriodo en null.
function hoyPeriodoShift(d, actual, delta) {
  const [y, m] = d.split("-").map(Number);
  const f = new Date(y, m - 1 + delta, 1);
  const ym = `${f.getFullYear()}-${String(f.getMonth() + 1).padStart(2, "0")}`;
  _hoyPeriodo = ym >= actual ? null : ym;
  loadHoy();
}
// ── Movimiento de Hoy: la cifra cuenta hasta su valor y la barra se llena ────
// Una sola vez por (período, base): al cargar y al cambiar de mes o de base. Si
// la tarjeta se vuelve a dibujar mientras corre (caché → datos frescos) sigue
// desde donde iba, y después no se repite. Con «Reducir movimiento» no se anima.
let _hoyAnim = { key: null, t0: 0 };
const _HOY_ANIM_MS = 900;
function _hoyAnimacion(key) {
  if (matchMedia("(prefers-reduced-motion: reduce)").matches) return null;
  const ahora = performance.now();
  if (_hoyAnim.key !== key) _hoyAnim = { key, t0: ahora };
  const pasado = ahora - _hoyAnim.t0;
  return pasado < _HOY_ANIM_MS ? pasado : null;
}
// Cifra grande: el símbolo de moneda va chico y atenuado (DESIGN.md → Tipografía).
function _setCifra(nodo, texto) {
  const i = texto.indexOf(" ");
  const sim = document.createElement("span");
  sim.className = "sim"; sim.textContent = texto.slice(0, i);
  nodo.replaceChildren(sim, document.createTextNode(" " + texto.slice(i + 1)));
}
function _hoyContar(nodo, valor, pasado) {
  const t0 = performance.now() - pasado;
  (function paso(t) {
    const p = Math.min(1, (t - t0) / _HOY_ANIM_MS);
    _setCifra(nodo, _fmtMoney(Math.round(valor * (1 - Math.pow(1 - p, 3))), "ARS"));
    if (p < 1 && nodo.isConnected) requestAnimationFrame(paso);
  })(performance.now());
}
// Cifra grande + barra: devuelve la cifra; `gasto` es el relleno de la barra.
function _hoyAnimar(key, monto, valor, gasto) {
  const pasado = _hoyAnimacion(key);
  if (pasado == null) return;
  _hoyContar(monto, valor, pasado);
  gasto.classList.add("anima");
  gasto.style.animationDelay = `-${Math.round(pasado)}ms`;
}
function _renderHoy(d) {
  const box = document.getElementById("hoy-hero");
  const hoy = new Date(d.hoy + "T12:00:00");
  document.getElementById("hoy-fecha").textContent =
    hoy.toLocaleDateString("es-AR", { weekday: "long", day: "numeric", month: "long" });
  const hasta = new Date(d.hasta + "T12:00:00");
  const fPer = new Date(d.periodo + "-15T12:00:00");
  // El año solo cuando no es el del período actual ("noviembre de 2025").
  const mes = fPer.toLocaleDateString("es-AR", d.periodo.slice(0, 4) === (d.periodo_actual || d.periodo).slice(0, 4)
    ? { month: "long" } : { month: "long", year: "numeric" });
  const cerrado = !!d.cerrado;
  box.replaceChildren();
  box.hidden = false;
  const el = (tag, cls, text) => {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text != null) e.textContent = text;
    return e;
  };
  // Presupuesto | Ingresos: la misma tarjeta compara contra una u otra base (se recuerda).
  const base = getUiPref("hoy_base") === "ingresos" ? "ingresos" : "presupuesto";
  const seg = el("div", "gtabs hoy-base");
  seg.setAttribute("role", "tablist");
  seg.setAttribute("aria-label", "Comparar lo gastado contra");
  [["presupuesto", "Presupuesto"], ["ingresos", "Ingresos"]].forEach(([k, txt]) => {
    const b = el("button", "gtab" + (k === base ? " active" : ""));
    b.type = "button";
    b.setAttribute("role", "tab");
    b.setAttribute("aria-selected", String(k === base));
    b.appendChild(el("span", "tab-text", txt));
    b.onclick = () => {
      if (k === base) return;
      const stored = JSON.parse(localStorage.getItem("ui_prefs") || "{}");
      stored.hoy_base = k;
      localStorage.setItem("ui_prefs", JSON.stringify(stored));
      _renderHoy(d);
      box.querySelectorAll(".hoy-card-head, .hoy-monto, .hoy-frase, .hoy-barra, .hoy-pie").forEach(n => n.classList.add("entra"));
      box.querySelector(`.hoy-base [aria-selected="true"]`)?.focus();
    };
    seg.appendChild(b);
  });
  // ← → para ver períodos anteriores (mismo control que la tarjeta del día).
  const flechas = el("div", "u-ctrl-group");
  const flecha = (txt, lbl, delta, off) => {
    const b = el("button", "chart-ctrl-btn", txt);
    b.type = "button";
    b.setAttribute("aria-label", lbl); b.title = lbl;
    b.disabled = off;
    b.onclick = () => hoyPeriodoShift(d.periodo, d.periodo_actual || d.periodo, delta);
    return b;
  };
  flechas.append(flecha("←", "Mes anterior", -1, d.hay_anterior === false),
                 flecha("→", "Mes siguiente", 1, !cerrado));
  const ctrl = el("div", "hoy-hero-ctrl");
  ctrl.append(seg, flechas);
  box.appendChild(ctrl);

  const head = el("div", "hoy-card-head");
  const titulo = el("h2", "hoy-card-title");
  head.appendChild(titulo);
  box.appendChild(head);

  if (base === "ingresos") { _renderHoyIngresos(d, box, head, titulo, mes, el); return; }

  if (!(d.presupuesto > 0)) {
    titulo.textContent = `Presupuesto de ${mes}`;
    if (cerrado) {
      box.appendChild(el("p", "hoy-frase", `Gastaste ${_fmtMoney(d.gastado, "ARS")} y ese mes no tenía presupuesto cargado.`));
      return;
    }
    box.appendChild(el("p", "hoy-frase", `Gastaste ${_fmtMoney(d.gastado, "ARS")} y todavía no hay presupuesto cargado para comparar.`));
    const b = el("button", "btn btn-sm", "➕ Cargar presupuesto");
    b.type = "button";
    b.onclick = () => document.querySelector('.tab[data-tab="presupuesto"]')?.click();
    const fila = el("div"); fila.appendChild(b); box.appendChild(fila);
    return;
  }

  const restante = d.presupuesto - d.gastado;
  const pctGasto = d.gastado / d.presupuesto * 100;
  const pctMes = d.dias_transcurridos / d.dias_total * 100;
  const diasQuedan = d.dias_total - d.dias_transcurridos + 1;   // con hoy
  const margen = getUiPref("hoy_margen_ritmo");
  const estado = restante < 0 ? "danger" : cerrado ? "ok" : pctGasto > pctMes + margen ? "warn" : "ok";
  const chip = cerrado
    ? el("span", "estado-chip estado-tipo", "Cerrado")
    : el("span", "estado-chip " + { ok: "estado-ok", warn: "estado-warn", danger: "estado-vencido" }[estado],
         { ok: "Vas bien", warn: "Vas rápido", danger: "Te pasaste" }[estado]);
  head.appendChild(chip);
  titulo.textContent = restante < 0 ? `Te pasaste en ${mes}` : cerrado ? `Te sobró en ${mes}` : `Te quedan en ${mes}`;
  const montoEl = el("div", "hoy-monto"); _setCifra(montoEl, _fmtMoney(Math.abs(restante), "ARS"));
  box.appendChild(montoEl);
  if (cerrado) {
    box.appendChild(el("p", "hoy-frase", `Gastaste ${_fmtMoney(d.gastado, "ARS")}, el ${Math.round(pctGasto)}% del presupuesto.`));
  } else if (restante >= 0) {
    const porDia = restante / diasQuedan;
    const redondeo = porDia >= 10000 ? Math.round(porDia / 1000) * 1000 : Math.round(porDia);
    const fin = hasta.toLocaleDateString("es-AR", { day: "numeric", month: "short" });
    box.appendChild(el("p", "hoy-frase",
      diasQuedan === 1 ? `Es el último día del período.` : `Unos ${_fmtMoney(redondeo, "ARS")} por día hasta el ${fin}.`));
  } else {
    box.appendChild(el("p", "hoy-frase", diasQuedan === 1 ? `Queda 1 día del período.` : `Quedan ${diasQuedan} días del período.`));
  }
  const barra = el("div", "hoy-barra");
  barra.setAttribute("role", "img");
  barra.setAttribute("aria-label", cerrado ? `Gastado ${Math.round(pctGasto)}% del presupuesto`
    : `Gastado ${Math.round(pctGasto)}% del presupuesto con ${Math.round(pctMes)}% del período transcurrido`);
  const marca = el("span", "hoy-barra-hoy", "hoy");
  marca.setAttribute("aria-hidden", "true");
  marca.style.setProperty("--pos", `${Math.min(pctMes, 100)}%`);
  const pista = el("div", "hoy-barra-pista");
  const gasto = el("div", "hoy-barra-gasto" + (estado === "ok" ? "" : " " + estado));
  gasto.style.setProperty("--pct", `${Math.min(pctGasto, 100)}%`);
  _hoyAnimar(`${d.periodo}|presupuesto`, montoEl, Math.abs(restante), gasto);
  pista.appendChild(gasto);
  // En un período cerrado no hay "hoy": solo la barra.
  if (cerrado) { barra.classList.add("sin-hoy"); barra.append(pista); } else barra.append(marca, pista);
  box.appendChild(barra);
  const pie = el("div", "hoy-pie");
  pie.append(el("span", null, `Gastado ${_fmtMoney(d.gastado, "ARS")} · ${Math.round(pctGasto)}%`),
             el("span", "monto-presup", `de ${_fmtMoney(d.presupuesto, "ARS")}`));
  box.appendChild(pie);
  _hoyDesgloseUsd(d, box, el);
}

// Debajo de la barra: cuánto de lo gastado fue en dólares (solo si hubo).
// El total de arriba ya los incluye, pasados a pesos con el dólar de su fecha.
function _hoyDesgloseUsd(d, box, el) {
  const usd = Number(d.gastado_usd) || 0;
  if (!(usd > 0)) return;
  const p = el("p", "hoy-desg");
  p.append("De eso, ", el("b", null, _fmtMoney(usd, "USD")),
           ` en dólares (≈ ${_fmtMoney(Number(d.gastado_usd_ars) || 0, "ARS")}).`);
  box.appendChild(p);
}

// Hoy contra ingresos: cuánto queda de lo que entró en el período (categorías de
// Config → Pagos y período → Ingresos, con subcategorías y sin especiales).
function _renderHoyIngresos(d, box, head, titulo, mes, el) {
  // Contra los ingresos cuenta todo lo gastado, también lo de presupuesto anual.
  d = { ...d, gastado: d.gastado_total ?? d.gastado,
        gastado_usd: d.gastado_total_usd ?? d.gastado_usd,
        gastado_usd_ars: d.gastado_total_usd_ars ?? d.gastado_usd_ars };
  const ing = Number(d.ingresos) || 0;
  const cerrado = !!d.cerrado;
  if (!(ing > 0)) {
    titulo.textContent = `Ingresos de ${mes}`;
    box.appendChild(el("p", "hoy-frase", cerrado
      ? `No entraron ingresos en ${mes}. Gastaste ${_fmtMoney(d.gastado, "ARS")}.`
      : `Todavía no entraron ingresos en ${mes}. Gastaste ${_fmtMoney(d.gastado, "ARS")}.`));
    return;
  }
  const restante = ing - d.gastado;
  const pctGasto = d.gastado / ing * 100;
  const pctMes = d.dias_transcurridos / d.dias_total * 100;
  const ok = restante >= 0;
  const pctAhorro = Math.round(restante / ing * 100);
  head.appendChild(el("span", "estado-chip " + (ok ? "estado-ok" : "estado-vencido"),
    cerrado ? (ok ? `Ahorraste ${pctAhorro}%` : "Gastaste más de lo que entró")
            : (ok ? `Ahorrás ${pctAhorro}%` : "Gastás más de lo que entra")));
  titulo.textContent = ok ? (cerrado ? `En ${mes} ahorraste` : `Te queda de lo que entró en ${mes}`) : `Gastaste de más en ${mes}`;
  const montoEl = el("div", "hoy-monto"); _setCifra(montoEl, _fmtMoney(Math.abs(restante), "ARS"));
  box.appendChild(montoEl);
  // Si se gastó más de lo que entró, un porcentaje (p. ej. 1900%) no dice nada: montos.
  box.appendChild(el("p", "hoy-frase", ok
    ? `Entraron ${_fmtMoney(ing, "ARS")} y gastaste el ${Math.round(pctGasto)}%.`
    : `Entraron ${_fmtMoney(ing, "ARS")} y gastaste ${_fmtMoney(d.gastado, "ARS")}.`));
  const barra = el("div", "hoy-barra");
  barra.setAttribute("role", "img");
  barra.setAttribute("aria-label", cerrado ? `Gastado ${Math.round(pctGasto)}% de los ingresos`
    : `Gastado ${Math.round(pctGasto)}% de los ingresos con ${Math.round(pctMes)}% del período transcurrido`);
  const marca = el("span", "hoy-barra-hoy", "hoy");
  marca.setAttribute("aria-hidden", "true");
  marca.style.setProperty("--pos", `${Math.min(pctMes, 100)}%`);
  const pista = el("div", "hoy-barra-pista");
  const gasto = el("div", "hoy-barra-gasto" + (ok ? "" : " danger"));
  gasto.style.setProperty("--pct", `${Math.min(pctGasto, 100)}%`);
  _hoyAnimar(`${d.periodo}|ingresos`, montoEl, Math.abs(restante), gasto);
  pista.appendChild(gasto);
  // En un período cerrado no hay "hoy": solo la barra.
  if (cerrado) { barra.classList.add("sin-hoy"); barra.append(pista); } else barra.append(marca, pista);
  box.appendChild(barra);
  const pie = el("div", "hoy-pie");
  pie.append(el("span", null, `Gastado ${_fmtMoney(d.gastado, "ARS")}` + (ok ? ` · ${Math.round(pctGasto)}%` : "")),
             el("span", null, `de ${_fmtMoney(ing, "ARS")}`));
  box.appendChild(pie);
  _hoyDesgloseUsd(d, box, el);
}

// Hoja con las opciones de un pago manual pendiente ("Para pagar" y el aviso push).
function _abrirOpcionesPago(id, nombre, informado, origen) {
  _abrirHoja("hoja-hoy-pago", nombre, [
    ...(informado
      ? [{ label: "✓ Pagado (ya lo vi en el banco)", onClick: () => markPagoPaid(id) },
         { label: "↺ Volver a pendiente", onClick: () => reabrirPago(id) }]
      : [{ label: "⏳ Pagado, a confirmar", onClick: () => informarPago(id) },
         { label: "✓ Pagado", onClick: () => markPagoPaid(id) }]),
    { label: "Ver en Pagos →", onClick: () => document.querySelector('.tab[data-tab="cuotas"]')?.click() },
  ], origen);
}

// Tocar el aviso push de un pago abre la app en "/?pago=ID": se muestran sus opciones.
// El parámetro se saca de la dirección para que recargar no las vuelva a abrir.
async function _abrirPagoDeAviso() {
  const u = new URL(location.href);
  const id = Number(u.searchParams.get("pago"));
  if (!id) return;
  u.searchParams.delete("pago");
  history.replaceState(history.state, "", u);
  try {
    const r = await api("/api/pagos?estado=pendiente");
    if (!r.ok) throw new Error();
    const p = ((await r.json()).pagos || []).find(x => x.id === id);
    if (!p) return showToast("Ese pago ya no está pendiente");
    _abrirOpcionesPago(p.id, p.descripcion || "Pago", p.pagado_informado, null);
  } catch (_) { showToast("No se pudo abrir el pago", "err"); }
}

// "Para pagar": lo más urgente de los vencimientos próximos (tarjetas y pagos
// manuales). Lo llama _loadVencProximos con la misma lista.
// "Para pagar": lo pendiente por fecha. Cerrada muestra los 3 primeros; "Y N más ▾"
// la abre ahí mismo con todo lo que vence dentro del horizonte de Config → Interfaz
// (sin horizonte, todo lo que trae el pedido).
const _HOY_PAGAR_VISIBLES = 3;
let _hoyPagarAbierta = false;
let _hoyPagarUltimo = null;   // [items, horizonte] para redibujar al abrir/cerrar
function _renderHoyPagar(items, horizonte) {
  _hoyPagarUltimo = [items, horizonte];
  const box = document.getElementById("hoy-pagar");
  if (!box) return;
  box.replaceChildren();
  const pend = items.slice().sort((a, b) => a.dias - b.dias);
  if (!pend.length) { box.hidden = true; return; }
  box.hidden = false;
  const head = document.createElement("div"); head.className = "hoy-card-head";
  const h = document.createElement("h2"); h.className = "hoy-card-title"; h.textContent = "Para pagar";
  head.appendChild(h); box.appendChild(head);

  const enHorizonte = horizonte > 0 ? pend.filter(it => it.dias <= horizonte) : pend;
  const todos = enHorizonte.length > _HOY_PAGAR_VISIBLES ? enHorizonte : pend.slice(0, _HOY_PAGAR_VISIBLES);
  const ocultos = todos.length - _HOY_PAGAR_VISIBLES;
  const mostrar = _hoyPagarAbierta && ocultos > 0 ? todos : todos.slice(0, _HOY_PAGAR_VISIBLES);
  const tUrg = getUiPref("dias_urgente"), tPro = getUiPref("dias_pronto");
  for (const it of mostrar) {
    const nombre = it.tipo === "tarjeta" ? _cuentaNombre(it.fuente) : (it.descripcion || "Pago");
    const fecha = new Date(it.fecha + "T12:00:00").toLocaleDateString("es-AR", { day: "numeric", month: "short" });
    const cuando = document.createElement("span");
    if (it.informado) {
      // "Pagado, a confirmar": en amarillo hasta que un import lo encuentre
      // mismo chip amarillo que en Pagos ("A confirmar · d/m", el día en que se marcó)
      cuando.className = "estado-chip estado-informado";
      cuando.textContent = `A confirmar · ${String(it.informado).slice(0, 10).split("-").slice(1).reverse().map(Number).join("/")}`;
    } else {
      cuando.className = "hoy-pagar-cuando" + (it.dias <= tUrg ? " urgente" : it.dias <= tPro ? " pronto" : "");
      cuando.textContent = it.dias < 0 ? `Venció hace ${-it.dias} día${it.dias === -1 ? "" : "s"}, ${fecha}`
                         : it.dias === 0 ? `Vence hoy, ${fecha}`
                         : it.dias === 1 ? `Vence mañana, ${fecha}`
                         : `En ${it.dias} días, ${fecha}`;
    }
    const monto = [it.monto_ars ? _fmtMoney(it.monto_ars, "ARS") : "", it.monto_usd ? _fmtMoney(it.monto_usd, "USD") : ""]
      .filter(Boolean).join(" · ");
    if (it.estimado) cuando.textContent += " · estimado";
    const tile = it.tipo === "tarjeta" ? _cuentaTile(it.fuente, nombre)
               : _catTile(it.categoria || nombre);
    const row = _listRow(nombre, [cuando], it.estimado ? `≈ ${monto}` : monto, tile);
    if (it.informado) row.classList.add("hoy-pagar-informado");
    if (it.tipo === "pago") {
      // Tocar un pago abre sus opciones: marcarlo pagado (o "a confirmar") sin ir a Pagos
      row.tabIndex = 0;
      row.setAttribute("role", "button");
      const abrir = () => _abrirOpcionesPago(it.id, nombre, it.informado, row);
      row.onclick = abrir;
      row.onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); abrir(); } };
    }
    box.appendChild(row);
  }

  if (ocultos > 0) {
    const pie = document.createElement("div"); pie.className = "hoy-mas-fila";
    const b = document.createElement("button");
    b.type = "button"; b.className = "hoy-mas";
    b.setAttribute("aria-expanded", String(_hoyPagarAbierta));
    b.textContent = _hoyPagarAbierta ? "Ver menos ▴" : `Y ${ocultos} más ▾`;
    b.onclick = () => { _hoyPagarAbierta = !_hoyPagarAbierta; _renderHoyPagar(..._hoyPagarUltimo); };
    pie.appendChild(b);
    if (_hoyPagarAbierta) {
      const ir = document.createElement("button");
      ir.type = "button"; ir.className = "hoy-mas";
      ir.textContent = "Ver en Pagos →";
      ir.onclick = () => document.querySelector('.tab[data-tab="cuotas"]')?.click();
      pie.appendChild(ir);
    }
    box.appendChild(pie);
  }
}

// "Para categorizar": movimientos sin categoría, los 5 más recientes. Se oculta
// si no hay ninguno. Tocar una fila abre el panel de edición de siempre.
async function loadHoyCategorizar() {
  if (!document.getElementById("hoy-categorizar")) return;
  try { await _apiConCache(`/api/hoy/sin-categoria`, _renderHoyCategorizar); }
  catch (e) { console.warn("loadHoyCategorizar:", e); }
}
function _renderHoyCategorizar(d) {
  const card = document.getElementById("hoy-categorizar");
  const body = document.getElementById("hs-body-categorizar");
  if (!card || !body) return;
  const total = d.total || 0;
  card.hidden = !total;
  if (!total) { body.replaceChildren(); return; }
  document.getElementById("hoy-categorizar-total").textContent = String(total);
  body.replaceChildren();
  (d.items || []).forEach(g => {
    const tile = _catTile("");
    tile.removeAttribute("data-cat");   // que el repintado de emojis no lo pise
    tile.removeAttribute("style");
    tile.textContent = "?";
    tile.classList.add("sin-cat");
    tile.classList.remove("cat-tile-emoji");
    const fecha = new Date(String(g.fecha).slice(0, 10) + "T12:00:00")
      .toLocaleDateString("es-AR", { day: "numeric", month: "short" });
    const monto = `${_isEgreso(g.monto) ? "" : "+"}${_fmtMoney(Math.abs(parseFloat(g.monto)), g.moneda)}`;
    const row = _listRow(g.descripcion_editada || g.descripcion,
                         [`${fecha} · ${_cuentaNombre(g.fuente)}`], monto, tile);
    row.tabIndex = 0;
    row.setAttribute("role", "button");
    const abrir = () => openGastoPanel(g, null);
    row.onclick = abrir;
    row.onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); abrir(); } };
    body.appendChild(row);
  });
  const mas = document.createElement("button");
  mas.type = "button"; mas.className = "hoy-mas";
  mas.textContent = total > 5 ? `Ver los ${total} en Movimientos →` : "Ver en Movimientos →";
  mas.onclick = _verSinCategoria;
  body.appendChild(mas);
}
// Al saltar a Movimientos con un filtro nuevo, la lista vieja (sin filtrar) no debe verse
// mientras llegan los datos: se reemplaza por las filas de carga.
function _limpiarListaGastos() {
  const tb = document.getElementById("gastos-body");
  if (tb) _setEsqueletoRow(tb, 7);
  const sum = document.getElementById("gastos-summary"); if (sum) sum.textContent = "";
}

// Movimientos con el filtro "Sin categoría" y sin otros filtros (todos los meses),
// para que se vean los mismos que cuenta la tarjeta.
function _verSinCategoria() {
  ["filter-fuente", "filter-usuario", "filter-mes", "filter-moneda", "filter-import",
   "filter-desc", "filter-tipo", "gm-q"].forEach(id => {
    const el = document.getElementById(id); if (el) el.value = "";
  });
  _selectedCats.clear();
  _sinCat = true;
  _gastosIdsFiltro = null;
  _limpiarListaGastos();
  _abrirMovimientosDesde();
  renderCatChips(_catList);   // marca "Sin categoría" según _sinCat
  _renderSubChips();
  _syncChipsRapidos();
  loadGastos();
}

// Movimientos que forman un monto de una tarjeta: los del último resumen o los del
// consumo del período abierto.
async function _verTarjeta(fuente, moneda, delResumen) {
  const r = delResumen ? _resumenTarjeta[fuente] : null;
  let d = { ids: r?.ids || null, faltan: 0 };   // la tarjeta MP trae sus ids
  if (!d.ids) {
    const p = new URLSearchParams();
    if (moneda) p.set("moneda", moneda);
    if (r?.id) p.set("resumen", r.id);
    try { d = await (await api(`/api/cuentas/${encodeURIComponent(fuente)}/tarjeta-movs?${p}`)).json(); }
    catch (e) { showToast("✗ " + e.message, "err"); return; }
  }
  if (!d.ids) {
    showToast("El detalle del consumo se arma en la próxima actualización de la tarjeta");
    _verCuenta(fuente, moneda);
    return;
  }
  if (d.faltan) showToast(`${d.faltan} consumo(s) de la tarjeta todavía no están en Movimientos`);
  _verMovimientos(d.ids, `${delResumen ? "del resumen" : "del consumo abierto"} de ${_cuentaNombre(fuente)}`);
}

// Movimientos con solo estos ids (y ningún otro filtro), desde una fila de Hoy.
// "✕ Limpiar filtros" lo quita como a cualquier otro filtro.
function _verMovimientos(ids, etiqueta) {
  ["filter-fuente", "filter-usuario", "filter-mes", "filter-moneda", "filter-import",
   "filter-desc", "filter-tipo", "gm-q"].forEach(id => {
    const el = document.getElementById(id); if (el) el.value = "";
  });
  _selectedCats.clear();
  _sinCat = false;
  _gastosIdsFiltro = { ids: new Set(ids), etiqueta };
  _limpiarListaGastos();
  _abrirMovimientosDesde();
  document.querySelector('.gtab[data-gtab="movimientos"]')?.click();
  renderCatChips(_catList);
  _renderSubChips();
  _syncChipsRapidos();
  loadGastos();
}

// Moneda del monto que se tocó ("" si no fue sobre uno, p. ej. con el teclado).
function _monedaTocada(e) {
  return e.target.closest(".usd-val") ? "USD" : e.target.closest(".ars-val") ? "ARS" : "";
}

// Movimientos de una cuenta (y ningún otro filtro salvo la moneda), desde Cuentas y Tarjetas de Hoy.
function _verCuenta(fuente, moneda = "") {
  ["filter-fuente", "filter-usuario", "filter-mes", "filter-moneda", "filter-import",
   "filter-desc", "filter-tipo", "gm-q"].forEach(id => {
    const el = document.getElementById(id); if (el) el.value = "";
  });
  const sel = document.getElementById("filter-fuente");
  if (sel) sel.value = fuente;
  document.getElementById("filter-moneda").value = moneda;
  _selectedCats.clear();
  _sinCat = false;
  _gastosIdsFiltro = null;
  _limpiarListaGastos();
  _abrirMovimientosDesde();
  document.querySelector('.gtab[data-gtab="movimientos"]')?.click();
  renderCatChips(_catList);
  _renderSubChips();
  _syncChipsRapidos();
  loadGastos();
}

// ── Día de Hoy (navegable; sin fecha elegida el server da hoy, o ayer si hoy
//    no hay gastos; _ayerFecha se declara arriba) ────────────────────────────────
function ayerShift(d) {
  const base = new Date((_ayerFecha || _diaISO(0)) + "T12:00:00");
  base.setDate(base.getDate() + d);
  const p = n => String(n).padStart(2, "0");
  _ayerFecha = `${base.getFullYear()}-${p(base.getMonth()+1)}-${p(base.getDate())}`;
  loadAyer();
}
function _diaISO(delta) {
  const d = new Date(); d.setDate(d.getDate() + delta);
  const p = n => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth()+1)}-${p(d.getDate())}`;
}
async function loadAyer() {
  try {
    // Solo el día por defecto (sin fecha elegida) se guarda para la primera carga.
    if (_ayerFecha) {
      const r = await api(`/api/stats/dia?fecha=${_ayerFecha}`);
      if (r.ok) _renderAyer(await r.json());
    } else await _apiConCache(`/api/stats/dia`, _renderAyer);
  } catch (e) { console.warn("loadAyer:", e); }
}
function _renderAyer(d) {
  _ayerFecha = d.fecha;
  const dt = new Date(d.fecha + "T12:00:00");
  const hoy = d.hoy || _diaISO(0);
  const ayerD = new Date(hoy + "T12:00:00"); ayerD.setDate(ayerD.getDate() - 1);
  const ayer = ayerD.toLocaleDateString("sv-SE");   // YYYY-MM-DD local
  const label = dt.toLocaleDateString("es-AR", { weekday: "long", day: "numeric", month: "short" });
  const titulo = d.fecha === hoy ? "Hoy" : d.fecha === ayer ? "Ayer" : label.charAt(0).toUpperCase() + label.slice(1);
  document.getElementById("ayer-title").textContent = titulo;
  document.getElementById("ayer-next").disabled = d.fecha >= hoy;
  // "de hoy" / "de ayer" / "del lunes 7 dic", para el resumen de Movimientos
  const deDia = d.fecha === hoy ? "de hoy" : d.fecha === ayer ? "de ayer" : `del ${label}`;
  const resumen = document.getElementById("ayer-resumen");
  const empty = document.getElementById("ayer-empty");
  const list = document.getElementById("ayer-list");
  list.replaceChildren();
  if (!d.count) { empty.hidden = false; resumen.textContent = ""; return; }
  empty.hidden = true;
  const partes = [_fmtMoney(d.total, "ARS"), `${d.count} movimiento${d.count === 1 ? "" : "s"}`];
  if (d.promedio_30d > 0) {
    const diff = Math.round((d.total / d.promedio_30d - 1) * 100);
    partes.push(diff === 0 ? "igual que tu promedio" : `${Math.abs(diff)}% ${diff > 0 ? "más" : "menos"} que tu promedio diario`);
  }
  resumen.textContent = partes.join(" · ");
  // Mismo comercio y categoría en el día: una sola fila ("3 movimientos").
  const grupos = new Map();
  d.movimientos.forEach(m => {
    const k = m.descripcion + "\u0000" + m.categoria;
    const g = grupos.get(k) || { ...m, monto: 0, n: 0, ids: [] };
    g.monto += m.monto; g.n += 1; g.ids.push(m.id);
    grupos.set(k, g);
  });
  [...grupos.values()].sort((a, b) => b.monto - a.monto).forEach(g => {
    const detalle = [g.categoria, g.n > 1 ? `${g.n} movimientos` : _cuentaNombre(g.fuente)];
    const row = _listRow(g.descripcion, [detalle.join(" · ")], _fmtMoney(g.monto, "ARS"), _catTile(g.categoria));
    // Tocar la fila abre Movimientos con solo esos movimientos
    row.tabIndex = 0;
    row.setAttribute("role", "button");
    row.setAttribute("aria-label", `${g.descripcion}: ver en Movimientos`);
    const ver = () => _verMovimientos([...new Set(g.ids)], deDia);
    row.onclick = ver;
    row.onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); ver(); } };
    list.appendChild(row);
  });
  if (d.count > d.movimientos.length) {
    const p = document.createElement("p"); p.className = "hoy-card-meta";
    p.textContent = `Se muestran los ${d.movimientos.length} más grandes.`;
    list.appendChild(p);
  }
}

async function loadBudgetChart() {
  const sel = document.getElementById("bud-mes");
  const mes = sel ? sel.value : "";
  if (!mes) return;

  let data;
  try {
    const res = await api(`/api/presupuesto?mes=${mes}`);
    data = await res.json();
  } catch (e) {
    console.error("loadBudgetChart error:", e);
    return;
  }

  // Lo gastado sin categoría llega con nombre vacío: se rotula como en Movimientos.
  const vs = (data.vs_actual || []).map(d => d.categoria ? d : { ...d, categoria: "Sin categoría" });
  // Las de presupuesto anual no se comparan contra un mes.
  _budgetAllData = vs.filter(d => !d.anual && (d.presupuesto > 0 || d.gastado > 0));
  _budgetData    = _budgetAllData.filter(d => !d.parent);   // top-level para chips
  _budgetAllCats = _budgetData.map(d => d.categoria);
  _budgetSelectedCat = null;

  _renderBudCatChips();
  _updateBudChartTitle();
  _drawBudgetChart();
}


let _budgetVisible = [];
// Título del chart: "Presupuesto (xxK) vs Real (xxK)" con los totales del mes
// seleccionado en el combo (suma de categorías top-level, sin doble conteo).
function _updateBudChartTitle() {
  const el = document.getElementById("bud-chart-title-text");
  if (!el) return;
  if (!_budgetData.length) { el.textContent = "Presupuesto vs real"; return; }
  const totalPresup = _budgetData.reduce((s, d) => s + (d.presupuesto || 0), 0);
  const totalReal   = _budgetData.reduce((s, d) => s + (d.gastado    || 0), 0);
  el.textContent = `Presupuesto (${_fmtCompactKM(totalPresup)}) vs Real (${_fmtCompactKM(totalReal)})`;
}

function _renderBudCatChips() {
  const wrap = document.getElementById("bud-cat-chips");
  if (!wrap) return;
  wrap.innerHTML = "";
  const todas = document.createElement("span");
  todas.className = `cat-chip cat-todos${!_budgetSelectedCat ? " active" : ""}`;
  todas.textContent = "Todas";
  todas.onclick = toggleAllBudCats;
  wrap.appendChild(todas);
  _budgetAllCats.forEach(c => {
    const chip = document.createElement("span");
    chip.className = `cat-chip${_budgetSelectedCat === c ? " active" : ""}`;
    chip.textContent = c;
    chip.onclick = () => toggleBudCat(c);
    wrap.appendChild(chip);
  });
}

function toggleAllBudCats() {
  _budgetSelectedCat = null;
  _renderBudCatChips();
  _drawBudgetChart();
}

function toggleBudCat(cat) {
  _budgetSelectedCat = (_budgetSelectedCat === cat) ? null : cat;
  _renderBudCatChips();
  _drawBudgetChart();
}

function _drawBudgetChart() {
  const empty  = document.getElementById("bud-chart-empty");
  const canvas = document.getElementById("budget-chart");
  let visible;
  if (_budgetSelectedCat) {
    const children = _catHierarchy[_budgetSelectedCat] || [];
    if (children.length > 0) {
      const childSet = new Set(children);
      visible = _budgetAllData.filter(d => childSet.has(d.categoria));
      // El "gastado" del padre incluye gastos categorizados directamente en
      // él (sin subcategoría), que no están en ninguna de las barras de
      // arriba. Se agrega una barra extra con ese monto para que la suma de
      // lo mostrado en el drill-down cierre con el total del padre.
      const parentRow = _budgetAllData.find(d => d.categoria === _budgetSelectedCat);
      if (parentRow) {
        const childrenGastado = visible.reduce((s, d) => s + (d.gastado || 0), 0);
        const directo = Math.round((parentRow.gastado - childrenGastado) * 100) / 100;
        if (directo > 0.5) {
          visible = [...visible, {
            categoria: `${_budgetSelectedCat} (sin subcat.)`,
            presupuesto: 0,
            gastado: directo,
            parent: _budgetSelectedCat,
          }];
        }
      }
    } else {
      visible = _budgetAllData.filter(d => d.categoria === _budgetSelectedCat); // hoja: solo ella misma
    }
    if (!visible.length) visible = _budgetData;   // fallback
  } else {
    visible = _budgetData;
  }

  if (!visible.length) {
    if (_budgetChart) { _budgetChart.destroy(); _budgetChart = null; }
    if (canvas) canvas.style.display = "none";
    if (empty)  empty.style.display  = "";
    return;
  }
  if (canvas) canvas.style.display = "";
  if (empty)  empty.style.display  = "none";

  _budgetVisible = visible;
  const labels     = visible.map(d => d.categoria);
  const presup     = visible.map(d => d.presupuesto);
  const gastado    = visible.map(d => d.gastado);
  const _cEgr  = _cssVar("--color-egreso", "#dc2626");   // Real por encima del presupuesto
  const _cReal = _cssVar("--color-real",   "#eab308");   // Real dentro del presupuesto
  const _cPres = _cssVar("--color-presup", "#6b7280");   // barra Presupuesto
  const gastadoBg  = visible.map(d => d.presupuesto > 0 && d.gastado > d.presupuesto ? _cEgr : _cReal);
  const gastadoBdr = gastadoBg;

  const chartData = {
    labels,
    datasets: [
      { label: "Presupuesto", data: presup,  backgroundColor: _cPres,    borderColor: _cPres,    borderWidth: 1, borderRadius: 3 },
      { label: "Real",        data: gastado, backgroundColor: gastadoBg, borderColor: gastadoBdr, borderWidth: 1, borderRadius: 3 },
    ],
  };

  if (_budgetChart) {
    _budgetChart.data = chartData;
    _budgetChart.update();
    return;
  }

  _budgetChart = new Chart(canvas.getContext("2d"), {
    type: "bar",
    data: chartData,
    options: {
      responsive: true,
      maintainAspectRatio: true,
      aspectRatio: window.innerWidth <= 600 ? 1 : 2,
      // Lo gastado de esa categoría en el mes (pesos y dólares, con sus
      // subcategorías, como la barra Real). "X (sin subcat.)" = solo la madre.
      onClick: _clicGrafico(el => {
        const d = _budgetVisible[el.index], mes = document.getElementById("bud-mes")?.value;
        if (!d || !mes) return;
        const soloMadre = d.categoria.endsWith(" (sin subcat.)");
        const cat = soloMadre ? d.parent : d.categoria;
        _verDelGrafico({ moneda: "", meses: "0", excluir_especiales: "true" },
          { p_cat: cat, p_sub: soloMadre ? "" : "true", p_mes: mes }, `de ${cat} · ${_fmtMes(mes)}`);
      }),
      plugins: {
        legend: { position: "top" },
        tooltip: { callbacks: { label: _tipSerie, footer: _TIP_VER } },
      },
      scales: {
        x: { ticks: { maxRotation: 90, autoSkip: false, callback: _tickRenglones } },   // se inclinan si no entran
        y: { ticks: { callback: _tickK } },
      },
    },
  });
}

document.getElementById("bud-mes").addEventListener("change", loadBudgetChart);

// ── Categorías manager ────────────────────────────────────────────────────────

let _categoriasManaged = [];
let _showAllKeywords   = false;

async function _fetchRules() {
  const res  = await api(`/api/rules`);
  const data = await res.json();
  _rules = (data.reglas || []).map(r => ({
    palabras:     Array.isArray(r.palabras) ? r.palabras.map(String) : _patternToWords(r.patron || ""),
    patron:       r.patron || null,
    categoria:    r.categoria || "",
    especial:     !!r.especial,
    solo_egresos: !!r.solo_egresos,
    fuentes:      Array.isArray(r.fuentes) ? r.fuentes : [],
  }));
}

async function loadCategoriasManaged() {
  await _fetchRules();
  const res  = await api(`/api/categorias/managed`);
  const data = await res.json();
  _categoriasManaged = (data.categorias || []).map(c => ({...c}));
  renderCategoriasManaged();
}

function toggleAllCatsKeywords() {
  _showAllKeywords = !_showAllKeywords;
  const btn = document.getElementById("btn-toggle-all-keywords");
  if (btn) btn.textContent = _showAllKeywords ? "🔑 Cerrar keywords" : "🔑 Ver keywords";
  renderCategoriasManaged();
}

function addKeywordToCat(nombre, kw) {
  kw = kw.trim();
  if (!kw) return;
  let rule = _rules.find(r => r.categoria === nombre);
  if (!rule) {
    rule = {palabras: [], categoria: nombre, especial: false, solo_egresos: false, fuentes: [], patron: null};
    _rules.push(rule);
  }
  if (!rule.palabras.includes(kw)) {
    rule.palabras.push(kw);
    _doSaveRules();
    renderCategoriasManaged();
  }
}

function removeKeywordFromCat(nombre, kw) {
  const rule = _rules.find(r => r.categoria === nombre);
  if (!rule) return;
  rule.palabras = rule.palabras.filter(p => p !== kw);
  _doSaveRules();
  renderCategoriasManaged();
}

// ── Categorías en celular: fila de lectura + panel ────────────────────────────
function _renderCategoriasLista(wrap, ordered) {
  const lista = document.createElement("div");
  lista.className = "cat-lista";
  ordered.filter(c => !c._new).forEach(c => {
    const rule = _rules.find(r => r.categoria === c.nombre);
    const n = rule ? rule.palabras.length : 0;
    const detalle = [
      document.createTextNode([
        n ? `${n} palabra${n === 1 ? "" : "s"} clave` : "Sin palabras clave",
      ].filter(Boolean).join(" · ")),
    ];
    const t = _catTileEditado(c.nombre, c.emoji);
    const fila = _listRow(c.nombre, detalle, "›", t);
    fila.classList.add("cat-fila");
    if (c._indent) fila.classList.add("is-child");
    if (c._isParent) fila.classList.add("is-parent");
    fila.setAttribute("role", "button"); fila.tabIndex = 0;
    fila.setAttribute("aria-label", `Editar ${c.nombre}`);
    const abrir = () => _panelCategoria(c._i, fila);
    fila.onclick = abrir;
    fila.onkeydown = e => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); abrir(); } };
    lista.appendChild(fila);
  });
  wrap.replaceChildren(lista);
}

// Panel de una categoría (idx en _categoriasManaged; null = nueva).
function _panelCategoria(idx, origen) {
  const nueva = idx == null;
  const c = nueva ? { nombre: "", parent_nombre: null, especial: 0, emoji: null } : _categoriasManaged[idx];
  const viejo = c.nombre;
  const el = (tag, props = {}) => Object.assign(document.createElement(tag), props);

  const nombre = el("input", { type: "text", value: c.nombre || "", autocomplete: "off", spellcheck: false, placeholder: "Nombre de la categoría" });
  const emoji = el("input", { type: "text", value: c.emoji || "", autocomplete: "off", spellcheck: false, className: "cat-emoji-inp", placeholder: _sugerirEmoji(c.nombre) });
  const muestra = el("span", { className: "cat-emoji-cell" });
  const pintar = () => {
    const t = _catTileEditado(nombre.value || "?", _primerGrafema(emoji.value));
    muestra.replaceChildren(t, emoji);
    emoji.placeholder = _sugerirEmoji(nombre.value);
  };
  emoji.addEventListener("change", () => { emoji.value = _primerGrafema(emoji.value); pintar(); });
  nombre.addEventListener("change", pintar);
  pintar();

  const padre = el("select");
  padre.append(new Option("— Ninguna —", ""));
  _categoriasManaged.map(x => x.nombre).filter(n => n && n !== c.nombre)
    .sort((a, b) => a.localeCompare(b, "es"))
    .forEach(n => padre.append(new Option(n, n, false, n === c.parent_nombre)));
  padre.value = c.parent_nombre || "";

  const cuerpo = [_campoPanel("Nombre", nombre), _campoPanel("Ícono (un emoji; vacío = inicial)", muestra),
                  _campoPanel("Categoría padre", padre)];

  let rule = null, solo = null;
  if (!nueva) {
    rule = _rules.find(r => r.categoria === c.nombre);
    const tags = el("div", { className: "cat-kw-tags" });
    const nuevaKw = el("input", { type: "text", className: "tag-input", placeholder: "Agregar palabra y Enter", autocomplete: "off", spellcheck: false });
    nuevaKw.setAttribute("aria-label", "Agregar palabra clave");
    const pintarTags = () => {
      const r = _rules.find(x => x.categoria === c.nombre);
      tags.replaceChildren(...(r ? r.palabras : []).map(kw => {
        const tag = el("span", { className: "tag" });
        const lab = el("span", { className: "tag-label", textContent: kw });
        const x = el("button", { type: "button", className: "tag-x", textContent: "×" });
        x.setAttribute("aria-label", `Quitar ${kw}`);
        x.onclick = () => { removeKeywordFromCat(c.nombre, kw); pintarTags(); };
        tag.append(lab, x);
        return tag;
      }), nuevaKw);
    };
    nuevaKw.addEventListener("keydown", e => {
      if (e.key !== "Enter") return;
      e.preventDefault();
      addKeywordToCat(c.nombre, nuevaKw.value); nuevaKw.value = "";
      pintarTags(); nuevaKw.focus();
    });
    pintarTags();
    const kwCampo = el("div", { className: "gp-campo" });
    kwCampo.append(el("span", { className: "gp-campo-lbl", textContent: "Palabras clave" }), tags);
    solo = _switchPanel("Solo egresos (no categoriza ingresos)", rule?.solo_egresos);
    solo.input.addEventListener("change", () => {
      const r = _rules.find(x => x.categoria === c.nombre);
      if (r) { r.solo_egresos = solo.input.checked; _doSaveRules(); }
    });
    cuerpo.push(kwCampo, solo.fila);
  }

  const guardar = async cerrar => {
    const nom = nombre.value.trim();
    if (!nom) { errorCampo(nombre, "Poné un nombre."); return; }
    if (_categoriasManaged.some((x, i) => i !== idx && x.nombre === nom)) {
      errorCampo(nombre, `Ya existe «${nom}».`); return;
    }
    if (!nueva && nom !== viejo) {
      const res = await api(`/api/categorias/rename`, { method: "POST", json: { old: viejo, new: nom } });
      if (!res.ok) { showToast("Error al renombrar", "err", 0); return; }
      _categoriasManaged.forEach(x => { if (x.parent_nombre === viejo) x.parent_nombre = nom; });
      await loadRules();
    }
    const datos = { nombre: nom, parent_nombre: padre.value || null, especial: c.especial ? 1 : 0,
                    emoji: _primerGrafema(emoji.value) || null };
    if (nueva) _categoriasManaged.push(datos); else Object.assign(c, datos);
    cerrar();
    await saveCategoriasManaged();
    if (!nueva && nom !== viejo) loadCategorias();
  };
  const acciones = [];
  if (!nueva) {
    acciones.push({ label: "🗑 Borrar", aparte: true, onClick: async cerrar => {
      if (!(await askConfirm("Los movimientos quedan con su nombre.",
            { title: `¿Borrar la categoría "${c.nombre}"?`, confirmLabel: "🗑 Borrar", danger: true }))) return;
      _categoriasManaged.splice(idx, 1);
      cerrar();
      saveCategoriasManaged();
    } });
    acciones.push({ label: "▶ Probar", onClick: () => openCatPreview(c.nombre) });
  }
  acciones.push({ label: "💾 Guardar", primary: true, onClick: guardar });
  _abrirPanel("panel-categoria", nueva ? "Nueva categoría" : c.nombre, cuerpo, acciones, origen);
}

function renderCategoriasManaged() {
  const wrap = document.getElementById("categorias-managed-list");
  if (!wrap) return;
  if (!_categoriasManaged.length) {
    wrap.innerHTML = '<p style="color:var(--text-muted);padding:1rem 0">No hay categorías. Importá movimientos o agregá una nueva.</p>';
    return;
  }


  // Separate new (unsaved) items from established tree
  const withIdx  = _categoriasManaged.map((c, i) => ({...c, _i: i}));
  const existing = withIdx.filter(c => !c._new);

  const sortAlpha = arr => arr.slice().sort((a, b) => (a.nombre||"").localeCompare(b.nombre||"", "es"));

  const byParent = {};
  existing.forEach(c => { (byParent[c.parent_nombre || ""] = byParent[c.parent_nombre || ""] || []).push(c); });
  // New (unsaved) items grouped by their target parent so a subcategoría aparece
  // justo debajo de su padre, no al final de toda la lista.
  const newByParent = {};
  withIdx.filter(c => c._new).forEach(c => {
    (newByParent[c.parent_nombre || ""] = newByParent[c.parent_nombre || ""] || []).push(c);
  });
  const parentSet = new Set(existing.map(c => c.parent_nombre).filter(Boolean));

  const ordered = [];
  const pushChildren = (parentName) => {
    sortAlpha(byParent[parentName] || []).forEach(child =>
      ordered.push({...child, _indent: true, _isParent: false}));
    (newByParent[parentName] || []).forEach(child =>
      ordered.push({...child, _indent: true, _isParent: false}));
  };
  sortAlpha(byParent[""] || []).forEach(c => {
    const isParent = parentSet.has(c.nombre) || (newByParent[c.nombre] || []).length > 0;
    ordered.push({...c, _indent: false, _isParent: isParent});
    pushChildren(c.nombre);
  });
  // Categorías nuevas de nivel superior (sin padre) al final.
  (newByParent[""] || []).forEach(c => ordered.push({...c, _indent: false, _isParent: false}));

  // Celular e iPad: lista de lectura (cuadrito, nombre, datos); tocar abre el panel.
  if (_mqLista.matches) { _renderCategoriasLista(wrap, ordered); return; }

  const tabla = document.createElement("table");
  tabla.className = "presup-table cat-arbol";
  tabla.innerHTML = `<thead><tr><th>Categoría</th><th class="cat-arbol-num">Palabras clave</th><th></th><th></th></tr></thead>`;
  const cuerpo = document.createElement("tbody");
  ordered.filter(c => !c._new && !(c._indent && _arbolOculta(c.parent_nombre))).forEach(c => {
    const rule = _rules.find(r => r.categoria === c.nombre);
    const kws  = rule ? rule.palabras : [];
    const tr = document.createElement("tr");
    tr.className = "cat-arbol-fila" + (c._indent ? " presup-child-row" : "");
    tr.tabIndex = 0; tr.setAttribute("role", "button");
    tr.setAttribute("aria-label", `Editar ${c.nombre}`);
    const tdN = document.createElement("td");
    tdN.append(_arbolNombre({ nombre: c.nombre, padre: c._isParent, hijo: c._indent,
      tile: _catTileEditado(c.nombre, c.emoji),
      sub: _showAllKeywords && kws.length ? kws.join(" · ") : "",
      redibujar: renderCategoriasManaged }));
    const tdK = document.createElement("td"); tdK.className = "cat-arbol-num u-muted";
    tdK.textContent = kws.length ? String(kws.length) : "—";
    const tdE = document.createElement("td"); tdE.className = "cat-arbol-num";
    const tdV = document.createElement("td"); tdV.className = "cat-arbol-ir"; tdV.setAttribute("aria-hidden", "true"); tdV.textContent = "›";
    tr.append(tdN, tdK, tdE, tdV);
    const abrir = () => _panelCategoria(c._i, tr);
    tr.onclick = abrir;
    tr.onkeydown = e => { if (e.target === tr && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); abrir(); } };
    cuerpo.append(tr);
  });
  tabla.append(cuerpo);
  const tw = document.createElement("div"); tw.className = "table-wrap"; tw.append(tabla);
  wrap.replaceChildren(tw);
}

async function saveCategoriasManaged() {
  const items = _categoriasManaged.filter(c => (c.nombre || "").trim());
  const res = await api(`/api/categorias/managed`, {
    method: "PUT",
    json: {categorias: items},
  });
  if (res.ok) {
    showToast("✓ Categorías guardadas", "ok", 2000);
    loadCategoriasManaged();
    refreshAfterDataChange();   // refresca _catList/jerarquía y la grilla de Gastos
  } else {
    showToast("❌ Error al guardar categorías", "err", 0);
  }
}

document.getElementById("btn-reload-categorias").addEventListener("click", loadCategoriasManaged);
// Completa con la sugerencia el ícono de las categorías que no tienen uno (no pisa los elegidos).
document.getElementById("btn-sugerir-emojis").addEventListener("click", () => {
  let n = 0;
  _categoriasManaged.forEach(c => {
    if (c._new || c.emoji) return;
    const e = _sugerirEmoji(c.nombre);
    if (e) { c.emoji = e; n++; }
  });
  if (!n) { showToast("No hay sugerencias para las categorías sin ícono.", "ok", 2500); return; }
  saveCategoriasManaged();
});
document.getElementById("btn-toggle-all-keywords").addEventListener("click", toggleAllCatsKeywords);

document.getElementById("btn-apply-rules-cat").addEventListener("click", async () => {
  const btn = document.getElementById("btn-apply-rules-cat");
  btn.disabled = true; btn.textContent = "Aplicando…";
  try {
    const res  = await api(`/api/rules/apply`, {method: "POST"});
    const data = await res.json();
    if (res.ok) {
      showToast(`✓ ${data.categorizados} movimientos categorizados`, "ok", 4000);
      refreshAfterDataChange();
    } else {
      showToast(`❌ Error al aplicar reglas: ${data.detail || res.status}`, "err", 0);
    }
  } catch (e) {
    showToast(`❌ ${e.message}`, "err", 0);
  } finally {
    btn.disabled = false; btn.textContent = "🔄 Reaplicar";
  }
});

document.getElementById("btn-export-rules-cat").addEventListener("click", () => {
  window.location.href = `${BASE}/api/rules/export`;
});

document.getElementById("inp-import-rules-cat").addEventListener("change", async e => {
  const file = e.target.files[0];
  if (!file) return;
  const fd = new FormData(); fd.append("file", file);
  const res  = await api(`/api/rules/import`, {method: "POST", body: fd});
  const data = await res.json();
  if (res.ok) { showToast(`✓ ${data.reglas} reglas importadas`, "ok", 3000); loadCategoriasManaged(); }
  else showToast(`❌ ${data.detail || "Error al importar"}`, "err", 0);
  e.target.value = "";
});

document.getElementById("btn-add-categoria").addEventListener("click", e => _panelCategoria(null, e.currentTarget));

// Celular: las acciones secundarias de Categorías van en una hoja (mismas que la barra).
document.getElementById("btn-cat-mas").addEventListener("click", e => {
  const ir = id => () => document.getElementById(id).click();
  _abrirHoja("hoja-cat-mas", "Categorías", [
    { label: "🏷️ Sugerir íconos", onClick: ir("btn-sugerir-emojis") },
    { label: "🔄 Reaplicar reglas", onClick: ir("btn-apply-rules-cat") },
    { label: "⬇ Exportar", onClick: ir("btn-export-rules-cat") },
    { label: "⬆ Importar", onClick: ir("inp-import-rules-cat") },
    { label: "↺ Recargar", onClick: ir("btn-reload-categorias") },
  ], e.currentTarget);
});

// ── Cuotas ────────────────────────────────────────────────────────────────────
function _cuotasParams() {
  const p = new URLSearchParams();
  const fuente  = document.getElementById("cq-filter-fuente").value;
  const usuario = document.getElementById("cq-filter-usuario").value;
  const moneda  = document.getElementById("cq-filter-moneda").value;
  if (fuente)  p.set("fuente",  fuente);
  if (usuario) p.set("usuario", usuario);
  if (moneda)  p.set("moneda",  moneda);
  p.set("excluir_especiales", "true");
  return p;
}

async function loadCuotas() {
  const res  = await api(`/api/cuotas?${_cuotasParams()}`);
  const data = await res.json();
  _renderCuotas(data);
}

let _cuotasData = null, _cuotasSort = { col: "total_adeudado", dir: -1 }, _cuotasShowDone = false;
function _renderCuotas(data) {
  _cuotasData = data;
  // ── Tarjetas de resumen ───────────────────────────────────────────────────
  const statsEl = document.getElementById("cuotas-stats");
  let sh = `<div class="cq-stat-cards">`;
  const _statCard = (label, arsVal, usdVal) => {
    let inner = `<div class="cq-stat-label">${label}</div><div class="cq-stat-val">`;
    if (arsVal) inner += `<span class="cq-ars">${_fmtMoney(arsVal, "ARS")}</span>`;
    if (usdVal) inner += `<span class="cq-usd">${_fmtMoney(usdVal, "USD")}</span>`;
    if (!arsVal && !usdVal) inner += `<span>—</span>`;
    inner += `</div>`;
    return `<div class="cq-stat-card">${inner}</div>`;
  };
  sh += _statCard("Próximo mes",    data.proximo_mes_ars,    data.proximo_mes_usd);
  sh += _statCard("Total adeudado", data.total_adeudado_ars, data.total_adeudado_usd);
  sh += `</div>`;
  statsEl.innerHTML = sh;

  // ── Tabla por mes ─────────────────────────────────────────────────────────
  const porMesEl = document.getElementById("cuotas-por-mes");
  if (data.por_mes && data.por_mes.length) {
    const allFuenteKeys = [...new Set(
      data.por_mes.flatMap(m => Object.keys(m.ars_por_fuente || {}))
    )];
    const fuentes   = allFuenteKeys.filter(f => f !== "pagos_man").sort();
    const hasPagMan = allFuenteKeys.includes("pagos_man");
    const hasUsd    = data.por_mes.some(m => m.total_usd > 0);

    let th = `<tr><th>Mes</th>`;
    fuentes.forEach(f => { th += `<th class="col-num">${escHtml(_cuentaNombre(f))}</th>`; });
    if (hasPagMan) th += `<th class="col-num" style="border-left:2px solid var(--c-border)">Otros pagos</th>`;
    th += `<th class="col-num">Total $</th>`;
    if (hasUsd) th += `<th class="col-num">Total U$S</th>`;
    th += `</tr>`;

    const today_ym = new Date().toISOString().slice(0, 7);
    let rows = "";
    data.por_mes.forEach(pm => {
      const past = pm.mes < today_ym;
      rows += `<tr class="${past ? "cq-past" : ""}">`;
      rows += `<td>${_fmtMes(pm.mes)}</td>`;
      fuentes.forEach(f => {
        const v = (pm.ars_por_fuente || {})[f] || 0;
        rows += `<td class="monto">${v ? _fmtNum2(v) : "—"}</td>`;
      });
      if (hasPagMan) {
        const v = (pm.ars_por_fuente || {}).pagos_man || 0;
        rows += `<td class="monto cq-pagos-man">${v ? _fmtNum2(v) : "—"}</td>`;
      }
      rows += `<td class="monto">${pm.total_ars ? _fmtNum2(pm.total_ars) : "—"}</td>`;
      if (hasUsd) rows += `<td class="monto usd">${pm.total_usd ? _fmtNum2(pm.total_usd) : "—"}</td>`;
      rows += `</tr>`;
    });

    porMesEl.innerHTML = `
      <div class="table-wrap cq-por-mes-wrap">
        <table class="cq-por-mes-table">
          <thead>${th}</thead>
          <tbody>${rows}</tbody>
        </table>
      </div>`;
  } else {
    porMesEl.innerHTML = "";
  }

  _renderCuotasDetalle();
}

function _renderCuotasDetalle() {
  const data = _cuotasData || {};
  const tbody = document.getElementById("cuotas-body");
  tbody.replaceChildren();
  const all = data.cuotas || [];
  // Encabezados ordenables
  document.querySelectorAll("#cuotas-table th[data-sort]").forEach(th => {
    const arrow = _sortArrow(_cuotasSort, th.dataset.sort);
    th.classList.add("th-sortable");
    th.setAttribute("aria-sort", arrow ? (_cuotasSort.dir > 0 ? "ascending" : "descending") : "none");
    th.tabIndex = 0;
    th.dataset.arrow = arrow ? " " + arrow : "";
  });
  if (!all.length) {
    const filtrado = ["cq-filter-fuente", "cq-filter-usuario", "cq-filter-moneda"].some(id => document.getElementById(id).value);
    _setEmptyRow(tbody, 8, filtrado ? { glifo: "buscar", titulo: "Sin resultados", texto: "No hay cuotas con estos filtros." }
                                    : { titulo: "Sin compras en cuotas", texto: "No se detectaron compras en cuotas en tus movimientos." },
      filtrado ? { label: "Limpiar filtros", onClick: () => { ["cq-filter-fuente", "cq-filter-usuario", "cq-filter-moneda"].forEach(id => document.getElementById(id).value = ""); loadCuotas(); } } : null);
    return;
  }
  const cmp = _cmpBy(_cuotasSort.col, _cuotasSort.dir);
  const activas = all.filter(c => !c.terminada).sort(cmp);
  const hechas  = all.filter(c => c.terminada).sort(cmp);
  const mkRow = c => {
    const tr = document.createElement("tr");
    if (c.terminada) tr.className = "row-paid";
    tr.innerHTML = `
      <td class="col-title" title="${escHtml(c.descripcion_original)}">${escHtml(c.descripcion)}</td>
      <td>${_fuenteBadge(c.fuente)}</td>
      <td>${escHtml(c.usuario || "")}</td>
      <td>${escHtml(c.categoria || "")}</td>
      <td class="col-num" data-lbl="Cuota">${c.cuota_actual}/${c.total_cuotas}</td>
      <td class="col-num" data-lbl="Restan">${c.restantes}</td>
      <td class="col-num col-amount">${_fmtMoney(c.monto_cuota, c.moneda)}</td>
      <td class="col-num" data-lbl="Adeudado">${_fmtMoney(c.total_adeudado, c.moneda)}</td>`;
    return tr;
  };
  activas.forEach(c => tbody.appendChild(mkRow(c)));
  if (!activas.length) {
    const tr = document.createElement("tr"), td = document.createElement("td");
    td.colSpan = 8; td.className = "empty"; td.textContent = "No hay cuotas en curso.";
    tr.appendChild(td); tbody.appendChild(tr);
  }
  if (hechas.length) {
    const trH = document.createElement("tr"); trH.className = "pago-paid-head";
    const tdH = document.createElement("td"); tdH.colSpan = 8;
    const tg = document.createElement("button"); tg.className = "btn btn-sm pago-paid-toggle";
    const rows = hechas.map(mkRow);
    const apply = () => {
      tg.textContent = `${_cuotasShowDone ? "▾" : "▸"} Terminadas (${hechas.length})`;
      tg.setAttribute("aria-expanded", String(_cuotasShowDone));
      rows.forEach(r => r.style.display = _cuotasShowDone ? "" : "none");
    };
    tg.onclick = () => { _cuotasShowDone = !_cuotasShowDone; apply(); };
    tdH.appendChild(tg); trH.appendChild(tdH); tbody.appendChild(trH);
    rows.forEach(r => tbody.appendChild(r));
    apply();
  }
}

(function setupCuotasSort() {
  const th = document.querySelector("#cuotas-table thead");
  if (!th) return;
  const act = e => {
    const h = e.target.closest("th[data-sort]"); if (!h) return;
    if (e.type === "keydown" && e.key !== "Enter" && e.key !== " ") return;
    e.preventDefault();
    const k = h.dataset.sort;
    _toggleSort(_cuotasSort, k, ["descripcion", "fuente", "usuario", "categoria", "moneda"].includes(k) ? 1 : -1);
    _renderCuotasDetalle();
  };
  th.addEventListener("click", act); th.addEventListener("keydown", act);
})();

// Secciones de Pagos/Cuotas reordenables (▲▼ y arrastre). Orden en localStorage.
(function setupCuotasSections() {
  const box = document.getElementById("cq-sections");
  if (!box) return;
  const KEY = "cuotas_section_order";
  const secs = () => [...box.querySelectorAll(":scope > .cq-section")];
  const save = () => { try { localStorage.setItem(KEY, JSON.stringify(secs().map(s => s.dataset.sec))); } catch (_) {} };
  try {
    const ord = JSON.parse(localStorage.getItem(KEY) || "[]");
    ord.forEach(id => { const el = box.querySelector(`:scope > .cq-section[data-sec="${id}"]`); if (el) box.appendChild(el); });
  } catch (_) {}
  const refresh = () => {
    const l = secs();
    l.forEach((s, i) => {
      const u = s.querySelector(".cq-move-up"), d = s.querySelector(".cq-move-down");
      if (u) u.disabled = i === 0; if (d) d.disabled = i === l.length - 1;
    });
  };
  box.addEventListener("click", e => {
    const b = e.target.closest(".cq-move-up, .cq-move-down"); if (!b) return;
    const sec = b.closest(".cq-section"), up = b.classList.contains("cq-move-up");
    const ref = up ? sec.previousElementSibling : sec.nextElementSibling;
    if (!ref) return;
    up ? box.insertBefore(sec, ref) : box.insertBefore(ref, sec);
    save(); refresh(); b.focus();
  });
  let drag = null;
  box.addEventListener("mousedown", e => { const h = e.target.closest(".cq-sec-handle"); if (h) h.closest(".cq-section").draggable = true; });
  box.addEventListener("dragstart", e => { const s = e.target.closest?.(".cq-section"); if (!s || !s.draggable) return; drag = s; s.classList.add("dragging"); e.dataTransfer.effectAllowed = "move"; });
  box.addEventListener("dragover", e => {
    if (!drag) return; e.preventDefault();
    const over = e.target.closest(".cq-section"); if (!over || over === drag) return;
    const r = over.getBoundingClientRect();
    box.insertBefore(drag, e.clientY < r.top + r.height / 2 ? over : over.nextSibling);
  });
  box.addEventListener("dragend", () => { if (!drag) return; drag.classList.remove("dragging"); drag.draggable = false; drag = null; save(); refresh(); });
  refresh();
})();

["cq-filter-fuente","cq-filter-usuario","cq-filter-moneda"].forEach(id =>
  document.getElementById(id).addEventListener("change", function() { this.blur(); loadCuotas(); }));
document.getElementById("btn-cq-load").addEventListener("click", loadCuotas);

// ── Log unificado ────────────────────────────────────────────────────────────
let _logAutorefreshTimer = null;
let _logUltimoId = 0;      // id de la entrada más nueva que está en pantalla
let _logCarga = 0;         // cambia en cada recarga completa: descarta respuestas viejas
let _logPidiendo = false;
const _LOG_MAX_FILAS = 500;
const _LOG_CADA_MS = 3000;

function _logParams() {
  const source = document.getElementById("log-filter-source")?.value || "";
  const level  = document.getElementById("log-filter-level")?.value  || "";
  const params = new URLSearchParams({ limit: _LOG_MAX_FILAS });
  if (source) params.set("source", source);
  if (level)  params.set("level",  level);
  return params;
}

function _logFila(e) {
  const lvlCls = e.level === "ERROR" ? "log-err" : e.level === "WARNING" ? "log-warn" : "";
  return `<tr class="${lvlCls}" data-id="${Number(e.id)}">
    <td class="u-nowrap">${escHtml(_fmtLogTs(e.ts))}</td>
    <td><span class="log-level log-${(e.level||"").toLowerCase()}">${escHtml(e.level||"")}</span></td>
    <td class="u-break">${escHtml(e.source||"")}</td>
    <td class="log-msg">${escHtml(e.message||"")}</td>
  </tr>`;
}

async function loadLogs() {
  const tbody = document.getElementById("log-tbody");
  if (!tbody) return;
  const carga = ++_logCarga;
  try {
    const res = await api(`/api/logs?${_logParams()}`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const r = await res.json();
    if (carga !== _logCarga) return;
    const entries = r.entries || [];
    _logUltimoId = r.last_id || 0;
    // La API devuelve lo más viejo primero; acá va lo más nuevo arriba
    tbody.innerHTML = entries.length
      ? [...entries].reverse().map(_logFila).join("")
      : '<tr><td class="u-center u-muted" colspan="4">Sin entradas</td></tr>';
    _logRevisarOrigenes(entries);
  } catch(err) {
    if (carga !== _logCarga) return;
    tbody.innerHTML = `<tr><td colspan="4" class="u-msg-err">Error cargando logs: ${escHtml(String(err))}</td></tr>`;
  }
}

// Agrega arriba las entradas nuevas sin redibujar el resto
async function _logTraerNuevas() {
  const tbody = document.getElementById("log-tbody");
  if (_logPidiendo || document.hidden || !tbody?.closest(".cfg-tab-content")?.offsetParent) return;
  const carga = _logCarga;
  const params = _logParams();
  params.set("since_id", _logUltimoId);
  _logPidiendo = true;
  try {
    const res = await api(`/api/logs?${params}`);
    if (!res.ok) return;
    const r = await res.json();
    const entries = (r.entries || []).filter(e => e.id > _logUltimoId);
    if (carga !== _logCarga || !entries.length) return;
    _logUltimoId = r.last_id;
    if (!tbody.querySelector("tr[data-id]")) tbody.innerHTML = "";
    // Si se está leyendo más abajo, la fila que se mira no se tiene que mover
    const ancla = tbody.rows[0]?.getBoundingClientRect().top < 0
      ? [...tbody.rows].find(f => f.getBoundingClientRect().top >= 0) : null;
    const antes = ancla?.getBoundingClientRect().top;
    tbody.insertAdjacentHTML("afterbegin", [...entries].reverse().map(_logFila).join(""));
    while (tbody.rows.length > _LOG_MAX_FILAS) tbody.lastElementChild.remove();
    if (ancla?.isConnected) window.scrollBy(0, ancla.getBoundingClientRect().top - antes);
    _logRevisarOrigenes(entries);
  } catch(_) {
    // sin conexión: se reintenta en la próxima vuelta
  } finally {
    _logPidiendo = false;
  }
}

function _logRevisarOrigenes(entries) {
  const sel = document.getElementById("log-filter-source");
  if (!sel) return;
  const conocidos = new Set([...sel.options].map(o => o.value));
  if (entries.some(e => e.source && !conocidos.has(e.source))) loadLogSources();
}

async function loadLogSources() {
  try {
    const res = await api(`/api/logs/sources`);
    if (!res.ok) return;
    const r = await res.json();
    const sel = document.getElementById("log-filter-source");
    if (!sel) return;
    const current = sel.value;
    // Keep the "all" option, add sources
    sel.innerHTML = '<option value="">Todos los orígenes</option>';
    (r.sources || []).forEach(s => {
      const opt = document.createElement("option");
      opt.value = s; opt.textContent = s;
      if (s === current) opt.selected = true;
      sel.appendChild(opt);
    });
  } catch(_) {}
}

async function clearLogs() {
  if (!(await askConfirm("Esta acción no se puede deshacer.", { title: "¿Borrar todo el log?", confirmLabel: "🗑 Borrar", danger: true }))) return;
  await api(`/api/logs`, { method: "DELETE" });
  loadLogs();
}

function toggleLogAutorefresh() {
  const chk = document.getElementById("log-autorefresh");
  if (!chk) return;
  clearInterval(_logAutorefreshTimer);
  _logAutorefreshTimer = null;
  if (chk.checked) {
    _logTraerNuevas();
    _logAutorefreshTimer = setInterval(_logTraerNuevas, _LOG_CADA_MS);
  }
}

["log-filter-source", "log-filter-level"].forEach(id =>
  document.getElementById(id)?.addEventListener("change", loadLogs));

// Cargar fuentes disponibles al abrir la sección por primera vez
document.querySelector('.cfg-tab[data-cfgtab="log"]')?.addEventListener("click", loadLogSources, { once: true });

function showResult(el, msg, ok) { el.textContent = msg; el.className = ok?"ok":"err"; }


// ── Buscador de ajustes de Config ────────────────────────────────────────────
// Indexa (al vuelo) los ajustes visibles en todas las sub-solapas y navega hasta
// el elegido: cambia de sub-solapa, abre el bloque colapsado y lo resalta.
(function setupCfgSearch() {
  const input = document.getElementById("cfg-search");
  const box   = document.getElementById("cfg-search-results");
  if (!input || !box) return;
  const norm = t => (t || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replace(/\s+/g, " ").trim();
  const ITEM = ".cfg-fila, .ui-color-row, .cfg-grupo-tit, .cfg-pag-tit";

  function buildIndex() {
    const idx = [], seen = new Set();
    document.querySelectorAll(".cfg-tab-content").forEach(panel => {
      const tabId = panel.id.replace("cfg-tab-", "");
      const tabName = document.querySelector(`.cfg-tab[data-cfgtab="${tabId}"] .tab-text`)?.textContent.trim() || tabId;
      panel.querySelectorAll(ITEM).forEach(el => {
        const nameEl = el.querySelector(".ui-color-name, .cfg-fila-nombre");
        let title = (nameEl ? nameEl.textContent : el.childNodes.length ? [...el.childNodes].filter(n => n.nodeType === 3 || (n.nodeType === 1 && !n.matches(".hint, .cfg-arr, .ui-color-desc, input, select, textarea"))).map(n => n.textContent).join(" ") : el.textContent).replace(/\s+/g, " ").trim().replace(/^[+−]\s*/, "");
        if (!title) return;
        const desc = el.querySelector(".ui-color-desc, .cfg-fila-desc")?.textContent.replace(/\s+/g, " ").trim() || "";
        const key = tabId + "|" + norm(title);
        if (seen.has(key)) return;
        seen.add(key);
        // contexto: sección (acordeón o título de grupo) más cercana hacia arriba
        // contexto: el título del grupo al que pertenece la fila
        let g = el.closest(".cfg-grupo, details"), sect = "";
        while (g && !sect) { let p = g.previousElementSibling; while (p && !p.matches(".cfg-grupo-tit, .cfg-grupo-cab")) p = p.previousElementSibling; sect = p ? p.textContent.replace(/\s+/g, " ").trim().slice(0, 40) : ""; g = null; }
        if (el.closest("details")) sect = "Colores";
        idx.push({ el, tabId, tabName, title, desc, sect, hay: norm(title + " " + desc + " " + sect + " " + tabName) });
      });
    });
    return idx;
  }

  function goTo(item) {
    document.querySelector(`.cfg-tab[data-cfgtab="${item.tabId}"]`)?.click();
    setTimeout(() => {
      const det = item.el.closest("details");
      if (det) det.open = true;
      item.el.scrollIntoView({ block: "center", behavior: "smooth" });
      item.el.classList.remove("cfg-flash"); void item.el.offsetWidth; item.el.classList.add("cfg-flash");
      setTimeout(() => item.el.classList.remove("cfg-flash"), 2200);
    }, 80);
    box.style.display = "none";
  }

  let timer = null;
  function run() {
    const q = norm(input.value);
    box.replaceChildren();
    if (q.length < 2) { box.style.display = "none"; return; }
    const words = q.split(" ");
    const hits = buildIndex().filter(it => words.every(w => it.hay.includes(w))).slice(0, 12);
    box.style.display = "";
    if (!hits.length) {
      const d = document.createElement("div");
      d.className = "cfg-search-empty"; d.textContent = "Sin resultados";
      box.appendChild(d); return;
    }
    hits.forEach(it => {
      const b = document.createElement("button");
      b.type = "button"; b.className = "cfg-search-item";
      const t = document.createElement("span"); t.className = "cfg-search-title"; t.textContent = it.title;
      const m = document.createElement("span"); m.className = "cfg-search-meta";
      m.textContent = [it.tabName, it.sect].filter(Boolean).join(" › ") + (it.desc ? " — " + it.desc.slice(0, 70) : "");
      b.append(t, m);
      b.onclick = () => goTo(it);
      box.appendChild(b);
    });
    box._first = hits[0];
  }
  input.addEventListener("input", () => { clearTimeout(timer); timer = setTimeout(run, 120); });
  input.addEventListener("keydown", e => {
    if (e.key === "Enter") { e.preventDefault(); run(); const f = box.querySelector(".cfg-search-item"); if (f) f.click(); }
    else if (e.key === "Escape") { input.value = ""; box.style.display = "none"; }
    else if (e.key === "ArrowDown") { box.querySelector(".cfg-search-item")?.focus(); }
  });
  box.addEventListener("keydown", e => {
    const items = [...box.querySelectorAll(".cfg-search-item")], i = items.indexOf(document.activeElement);
    if (e.key === "ArrowDown") { e.preventDefault(); items[Math.min(i + 1, items.length - 1)]?.focus(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); (i <= 0 ? input : items[i - 1]).focus(); }
    else if (e.key === "Escape") { input.focus(); box.style.display = "none"; }
  });
})();


// ── Título grande de pantalla ────────────────────────────────────────────────
// Cuando el título grande (.pantalla-titulo) de la pantalla activa queda tapado por la
// barra de arriba, la barra muestra el nombre en chico (como la barra de navegación
// de iOS) y vuelve a "SnapBudget" al subir. Solo en táctil / angosto (ver style.css).
const _navbar = document.querySelector(".navbar");
const _navPantallaEl = document.querySelector(".nav-pantalla");
function _navPantalla() {
  const t = document.querySelector(".tab-content.active .pantalla-titulo");
  const visible = t && t.offsetParent;
  const tapado = visible && t.getBoundingClientRect().bottom <= _navbar.getBoundingClientRect().bottom;
  if (_navPantallaEl) _navPantallaEl.textContent = visible ? t.textContent : "";
  _navbar.classList.toggle("con-pantalla", !!tapado);
  // Buscador fijo de Movimientos: con la lista pasando por debajo lleva una
  // línea abajo (como la barra de búsqueda de iOS), así no se ve cortado.
  const bus = document.querySelector(".tab-content.active .gm-buscar");
  if (bus && bus.offsetParent) {
    const pegado = bus.getBoundingClientRect().top <= _navbar.getBoundingClientRect().bottom + 1
      && window.scrollY > 0;
    bus.classList.toggle("pegado", pegado);
  }
}
let _navPantallaRaf = 0;
window.addEventListener("scroll", () => {
  if (_navPantallaRaf) return;
  _navPantallaRaf = requestAnimationFrame(() => { _navPantallaRaf = 0; _navPantalla(); });
}, { passive: true });

// ⓘ al lado de un título: muestra u oculta su explicación (aria-controls) en el lugar.
document.addEventListener("click", e => {
  const b = e.target.closest(".info-btn");
  if (!b) return;
  const txt = document.getElementById(b.getAttribute("aria-controls"));
  if (!txt) return;
  txt.hidden = !txt.hidden;
  b.setAttribute("aria-expanded", String(!txt.hidden));
});

// ⓘ en filas de Config: la explicación de una fila (.cfg-fila-desc) que pasa de 80 caracteres
// se esconde detrás de un ⓘ junto al nombre y se despliega en el lugar (el click lo maneja el
// handler de .info-btn de arriba). Las cortas quedan a la vista, como el texto gris de Ajustes.
// Los errores (.od-error) nunca se esconden. Corre solo: mira #tab-config y marca lo que se agregue.
const _INFO_FILA_MAX = 80;
let _infoFilaSeq = 0;
function _infoFilas(raiz) {
  raiz.querySelectorAll(".cfg-fila-desc:not([data-info]):not(.od-error)").forEach(d => {
    if (d.textContent.trim().length <= _INFO_FILA_MAX) return;   // corta (o vacía por ahora): se revisa en el próximo escaneo
    const nombre = d.parentElement?.querySelector(".cfg-fila-nombre");
    if (!nombre) return;
    d.dataset.info = "1";
    if (!d.id) d.id = "info-fila-" + (++_infoFilaSeq);
    d.classList.add("info-texto"); d.hidden = true;
    const b = document.createElement("button");
    b.type = "button"; b.className = "info-btn"; b.textContent = "ⓘ";
    b.setAttribute("aria-expanded", "false"); b.setAttribute("aria-controls", d.id);
    b.setAttribute("aria-label", "Más información sobre " + nombre.textContent.trim());
    nombre.append(" ", b);
  });
}
(() => {
  const tc = document.getElementById("tab-config");
  if (!tc) return;
  let t = 0;
  new MutationObserver(() => { cancelAnimationFrame(t); t = requestAnimationFrame(() => _infoFilas(tc)); })
    .observe(tc, { childList: true, subtree: true });
  _infoFilas(tc);
})();

// ── Atajos de teclado (iPad con teclado y escritorio) ─────────────────────────
// Letras y números solos solo cuando no se está escribiendo en un campo; ⌘ siempre.
// La lista se ve con «?» o desde Config → Apariencia (el iPad no muestra los atajos de una web).
const _ATAJOS_SOLAPAS = ["resumen", "gastos", "cuotas", "presupuesto", "graficos", "config"];
const _ATAJOS_NOMBRES = ["Hoy", "Movimientos", "Pagos", "Presupuesto", "Gráficos", "Config"];
function _irASolapa(id) { document.querySelector(`.tab[data-tab="${id}"]`)?.click(); }
function _enfocarBuscador() {
  if (document.querySelector('.tab[data-tab="config"]')?.classList.contains("active")) {
    const c = document.getElementById("cfg-search"); if (c?.offsetParent) { c.focus(); return; }
  }
  _irASolapa("gastos");
  setTimeout(() => {
    let q = ["gm-q", "filter-desc"].map(id => document.getElementById(id)).find(e => e?.offsetParent);
    if (!q) {
      const btn = document.getElementById("btn-toggle-filters");
      if (btn?.getAttribute("aria-expanded") !== "true") btn?.click();
      q = document.getElementById("filter-desc");
    }
    q?.focus(); q?.select?.();
  });
}
function _abrirAtajos() {
  const tecla = t => `<kbd class="tecla">${t}</kbd>`;
  const fila = (teclas, txt) => `<div class="atajo"><span>${txt}</span><span class="atajo-teclas">${teclas.map(tecla).join("")}</span></div>`;
  const cuerpo = document.createElement("div");
  cuerpo.className = "atajos";
  cuerpo.innerHTML = `
    <div><div class="atajos-grupo">Ir a</div>${_ATAJOS_NOMBRES.map((n, i) => fila([String(i + 1)], n)).join("")}</div>
    <div><div class="atajos-grupo">Acciones</div>${[
      fila(["N"], "Nuevo movimiento"), fila(["/"], "Buscar"), fila(["⌘", "F"], "Buscar"),
      fila(["⌘", "S"], "Guardar (en un panel)"), fila(["Esc"], "Cerrar o cancelar"), fila(["?"], "Ver estos atajos"),
    ].join("")}</div>
    <p class="atajos-nota">Las letras y números funcionan cuando no estás escribiendo en un campo.</p>`;
  _abrirPanel("atajos", "Atajos de teclado", [cuerpo], [{ label: "Listo", primary: true, onClick: c => c() }], document.activeElement);
}
document.addEventListener("keydown", e => {
  if (e.defaultPrevented || e.isComposing) return;
  const el = e.target;
  const escribiendo = el instanceof HTMLElement && (el.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName));
  const cmd = e.metaKey || e.ctrlKey;
  const dlg = _dlgStack[_dlgStack.length - 1];
  if (cmd && !e.altKey && !e.shiftKey && e.key.toLowerCase() === "s") {
    if (!dlg) return;                       // sin panel abierto, ⌘S queda para el navegador
    // Los paneles se agregan al final del body: el último botón principal visible es el del panel de arriba.
    const btn = [...document.querySelectorAll(".hdr-accion.hdr-der, .modal-box .btn-primary")]
      .reverse().find(b => b.offsetParent && !b.disabled);
    if (btn) { e.preventDefault(); btn.click(); }
    return;
  }
  if (cmd && !e.altKey && !e.shiftKey && e.key.toLowerCase() === "f") {
    if (dlg) return;
    e.preventDefault(); _enfocarBuscador(); return;
  }
  if (cmd || e.altKey || escribiendo || dlg) return;
  if (e.key === "?") { e.preventDefault(); _abrirAtajos(); return; }
  if (e.key === "/") { e.preventDefault(); _enfocarBuscador(); return; }
  if (e.key === "n" || e.key === "N") {
    e.preventDefault(); _irASolapa("gastos");
    setTimeout(() => document.getElementById("btn-new-mov")?.click());
    return;
  }
  const n = Number(e.key);
  if (n >= 1 && n <= _ATAJOS_SOLAPAS.length) { e.preventDefault(); _irASolapa(_ATAJOS_SOLAPAS[n - 1]); }
});

// Recargar la página (⌘R / Ctrl-R) deja la solapa que estaba abierta. Abrir la app
// de nuevo o llegar desde un aviso arranca en Hoy, como siempre.
_pintarPendientes();
_enviarPendientes();

(() => {
  if (performance.getEntriesByType("navigation")[0]?.type !== "reload") return;
  const id = sessionStorage.getItem("solapa");
  if (id && id !== "resumen") _irASolapa(id);
})();

_abrirPagoDeAviso();
