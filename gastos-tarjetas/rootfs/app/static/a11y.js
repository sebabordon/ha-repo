/* SnapBudget — accesibilidad estructural (WCAG 2.2 / WAI-ARIA APG).
   Se carga después de app.js. No cambia la lógica: agrega roles, estados y
   teclado sobre el DOM existente, y define askConfirm() (modal que reemplaza
   a window.confirm). */
(() => {
  "use strict";

  // ── 1. Solapas: tablist/tab/tabpanel + flechas (APG "Tabs") ───────────────
  const TABLISTS = [
    { list: ".tabs",     tab: ".tab",     key: t => t.dataset.tab,    panel: k => "tab-" + k },
    { list: ".cfg-tabs", tab: ".cfg-tab", key: t => t.dataset.cfgtab, panel: k => "cfg-tab-" + k },
    { list: ".gtabs",    tab: ".gtab",    key: t => t.dataset.gtab,   panel: k => "gtab-" + k },
  ];
  TABLISTS.forEach(cfg => {
    const list = document.querySelector(cfg.list);
    if (!list) return;
    const tabs = [...list.querySelectorAll(cfg.tab)];
    const sync = () => tabs.forEach(t => {
      const on = t.classList.contains("active");
      t.setAttribute("aria-selected", String(on));
      t.tabIndex = on ? 0 : -1;
    });
    list.setAttribute("role", "tablist");
    tabs.forEach(t => {
      const panelId = cfg.panel(cfg.key(t));
      t.setAttribute("role", "tab");
      if (!t.id) t.id = "tabbtn-" + panelId;
      const panel = document.getElementById(panelId);
      if (panel) {
        t.setAttribute("aria-controls", panelId);
        panel.setAttribute("role", "tabpanel");
        panel.setAttribute("aria-labelledby", t.id);
      }
      // Con el modo "solo íconos" el nombre accesible sigue siendo el texto.
      const txt = t.querySelector(".tab-text")?.textContent.trim();
      if (txt) t.setAttribute("aria-label", txt);
      new MutationObserver(sync).observe(t, { attributes: true, attributeFilter: ["class"] });
    });
    sync();
    list.addEventListener("keydown", e => {
      const i = tabs.indexOf(document.activeElement);
      if (i < 0) return;
      let n = null;
      // Derecha/abajo y izquierda/arriba: la barra principal es vertical desde 641px.
      if (e.key === "ArrowRight" || e.key === "ArrowDown") n = (i + 1) % tabs.length;
      else if (e.key === "ArrowLeft" || e.key === "ArrowUp") n = (i - 1 + tabs.length) % tabs.length;
      else if (e.key === "Home") n = 0;
      else if (e.key === "End") n = tabs.length - 1;
      if (n === null) return;
      e.preventDefault();
      tabs[n].focus();
      tabs[n].click();
    });
  });

  // ── 2. Colapsables de Config: botón + aria-expanded/controls ─────────────
  document.querySelectorAll(".cfg-section-header").forEach(h => {
    const m = (h.getAttribute("onclick") || "").match(/toggleCfgSection\('([^']+)'\)/);
    if (!m) return;
    const body = document.getElementById("cfg-body-" + m[1]);
    h.setAttribute("role", "button");
    h.tabIndex = 0;
    if (body) {
      h.setAttribute("aria-controls", body.id);
      const sync = () => h.setAttribute("aria-expanded", String(body.style.display !== "none"));
      new MutationObserver(sync).observe(body, { attributes: true, attributeFilter: ["style"] });
      sync();
    }
    h.querySelector(".cfg-arr")?.setAttribute("aria-hidden", "true");
  });

  // ── 3. Elementos con onclick que no son botones: foco + Enter/Espacio ────
  const NATIVE = new Set(["BUTTON", "A", "INPUT", "SELECT", "TEXTAREA", "SUMMARY", "LABEL",
                          "TR", "TD", "TH", "TABLE", "BODY", "HTML", "OPTION"]);
  const SEL = "[onclick]:not([role]), input:not([type=hidden]):not([aria-label]), " +
              "select:not([aria-label]), textarea:not([aria-label])";
  // Cada elemento se procesa UNA sola vez (WeakSet) y solo los nodos recién
  // agregados se escanean: re-escanear todo el documento en cada mutación era
  // O(N²) con tablas de miles de filas (la app quedaba bloqueada varios segundos).
  const seen = new WeakSet();

  function enhanceEl(el) {
    if (seen.has(el)) return;
    seen.add(el);
    if (el.hasAttribute("onclick")) {
      if (!NATIVE.has(el.tagName) && !el.hasAttribute("role") && !el.closest("button, a")) {
        el.setAttribute("role", "button");
        if (!el.hasAttribute("tabindex")) el.tabIndex = 0;
      }
      return;
    }
    // Controles sueltos sin <label>: nombre fijo por id/clase (VoiceOver los
    // leía como "campo de texto" a secas).
    if (!el.getAttribute("aria-label") && !el.getAttribute("aria-labelledby") && !el.closest("label")) {
      const NOMBRES = {
        "bud-mes": "Mes", "cf-mes": "Mes", "cf-meses": "Cantidad de meses", "cf-moneda": "Moneda",
        "presup-mes": "Mes", "filter-import": "Filtrar por importación", "gastos-sort-sel": "Ordenar por",
      };
      let n = NOMBRES[el.id];
      if (!n && el.id.startsWith("saldo-input-")) {
        // Nombre de la cuenta: el botón .saldo-chip-name de la misma tarjeta.
        const cta = el.closest(".saldo-chip")?.querySelector(".saldo-chip-name")?.textContent.trim();
        n = cta ? `Saldo de ${cta}` : "Saldo";
        if (el.id.startsWith("saldo-input-usd-")) n += " en dólares";
        else if (el.id.startsWith("saldo-input-ars-")) n += " en pesos";
      }
      if (!n && el.classList.contains("usuario-select")) {
        const d = el.closest("tr, .gm-fila, li")?.querySelector(".desc-display")?.textContent.trim();
        n = d ? `Persona de «${d.slice(0, 40)}»` : "Persona";
      }
      if (!n && el.id === "cardholder-usuario-sel") n = "Persona de esta tarjeta";
      if (!n && el.classList.contains("cardholder-usuario-sel")) n = "Persona de esta tarjeta";
      if (n) { el.setAttribute("aria-label", n); return; }
    }
    // Control sin nombre: tomarlo de la fila de preferencias de Interfaz.
    // (sin usar el.labels: recorre el documento y es caro en tablas grandes)
    if (el.getAttribute("aria-labelledby") || el.title || el.placeholder || el.closest("label")) return;
    const row = el.closest(".ui-color-row, .ui-pref-row");
    const name = row?.querySelector(".ui-color-name")?.textContent.trim();
    if (name) el.setAttribute("aria-label", name);
  }
  function enhance(root) {
    if (root.nodeType !== 1) return;
    if (root.matches(SEL)) enhanceEl(root);
    root.querySelectorAll(SEL).forEach(enhanceEl);
  }

  const pending = new Set();
  let queued = false;
  new MutationObserver(muts => {
    for (const m of muts) m.addedNodes.forEach(n => { if (n.nodeType === 1) pending.add(n); });
    if (queued || !pending.size) return;
    queued = true;
    requestAnimationFrame(() => {
      queued = false;
      const nodes = [...pending];
      pending.clear();
      nodes.forEach(n => { if (n.isConnected) enhance(n); });
    });
  }).observe(document.body, { childList: true, subtree: true });
  enhance(document.body);

  document.addEventListener("keydown", e => {
    if (e.key !== "Enter" && e.key !== " ") return;
    const el = e.target;
    if (!(el instanceof HTMLElement) || NATIVE.has(el.tagName)) return;
    if (el.getAttribute("role") === "button") {
      e.preventDefault();
      el.click();
    }
  });

  // ── 4. askConfirm(): modal accesible que reemplaza a window.confirm ──────
  //   await askConfirm("mensaje", { title, confirmLabel, cancelLabel, danger })
  //   → true si confirma, false si cancela / Esc / clic afuera.
  window.askConfirm = function askConfirm(message, opts = {}) {
    const { title = "Confirmar", confirmLabel = "✓ Confirmar",
            cancelLabel = "❌ Cancelar", danger = false, unico = false } = opts;
    return new Promise(resolve => {
      const prev = document.activeElement;
      const uid = "confirm-" + Date.now();
      const ov = document.createElement("div");
      ov.className = "modal-overlay confirm-overlay";
      const box = document.createElement("div");
      box.className = "modal confirm-box";
      box.setAttribute("role", danger ? "alertdialog" : "dialog");
      box.setAttribute("aria-modal", "true");
      box.setAttribute("aria-labelledby", uid + "-t");
      if (message) box.setAttribute("aria-describedby", uid + "-m");
      const h = document.createElement("h3");
      h.id = uid + "-t"; h.textContent = title;
      const p = document.createElement("p");
      p.id = uid + "-m"; p.className = "confirm-msg"; p.textContent = message;
      p.hidden = !message;
      // En táctil es una alerta de iOS: botones de texto, sin emoji (DESIGN.md → Confirmación).
      const alerta = matchMedia("(pointer: coarse), (max-width: 640px)").matches;
      const sinEmoji = t => alerta ? t.replace(/^[^\p{L}\p{N}]+/u, "") : t;
      const foot = document.createElement("div");
      foot.className = "modal-footer";
      const bNo = document.createElement("button");
      bNo.type = "button"; bNo.className = "btn"; bNo.textContent = sinEmoji(cancelLabel);
      const bYes = document.createElement("button");
      bYes.type = "button";
      bYes.className = "btn " + (danger ? "btn-danger" : "btn-primary");
      bYes.textContent = sinEmoji(confirmLabel);
      foot.append(...(unico ? [bYes] : [bNo, bYes]));
      box.append(h, p, foot);
      ov.appendChild(box);
      document.body.appendChild(ov);
      // Siempre encima de lo que esté abierto (paneles, hojas…), aunque hayan subido de capa.
      const tope = window._zTope?.() || 0;
      if (tope >= 400) ov.style.zIndex = String(tope + 1);
      window._syncFondo?.();

      const close = ok => {
        document.removeEventListener("keydown", onKey, true);
        window._fantasma?.(ov);
        ov.remove();
        window._syncFondo?.();
        if (prev && prev.focus) prev.focus();
        resolve(ok);
      };
      const onKey = e => {
        if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(false); }
        else if (e.key === "Tab") {           // trampa de foco entre los 2 botones
          const order = [bNo, bYes];
          const i = order.indexOf(document.activeElement);
          e.preventDefault();
          order[(i + (e.shiftKey ? -1 : 1) + order.length) % order.length].focus();
        }
      };
      document.addEventListener("keydown", onKey, true);
      bNo.onclick = () => close(false);
      bYes.onclick = () => close(true);
      ov.addEventListener("mousedown", e => { if (e.target === ov) close(false); });
      // Destructivo → foco en Cancelar (opción segura); si no, en Confirmar.
      (danger ? bNo : bYes).focus();
    });
  };
})();
