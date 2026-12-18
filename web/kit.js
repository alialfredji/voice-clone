/* Base design kit: mobile interaction layer, framework-free.
   Pair with kit.css. Everything here was exercised in a touch-emulated
   Chromium test (swipe month/day, swipe-to-delete, drag sheet closed).
   In React/Vue/Svelte, port the same thresholds into hooks/actions; don't
   swap them for a library default without checking it behaves the same.

   Opt in with attributes:
     data-swipe="prev-next"   horizontal swipe changes page/period (calls onSwipe(el, dir))
     data-swipe="row"         swipe-to-reveal/delete row (.swrap > .sdel + .srow, data-id)
     data-sheet-drag          drag handle/header of the open sheet */

export const isMobile = () => matchMedia("(max-width: 760px)").matches;

/** UI strings used by the kit. Call once: setLocale({ close: "Stäng", undo: "Ångra" }) */
const L = { close: "Close", undo: "Undo" };
export const setLocale = (o) => Object.assign(L, o);

/** Outline icons (Lucide-style). The stroke always renders about 1.2px thin, at any size:
    stroke-width = 1.2 × 24 / size. icon("x"), icon("arrow-right", 16) */
const P = {
  x: "M18 6 6 18M6 6l12 12", plus: "M12 5v14M5 12h14", check: "M20 6 9 17l-5-5",
  "chevron-right": "m9 18 6-6-6-6", "chevron-left": "m15 18-6-6 6-6", "chevron-down": "m6 9 6 6 6-6",
  search: "M21 21l-4.3-4.3M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14z", trash: "M3 6h18M8 6V4h8v2M19 6l-1 14H6L5 6",
  copy: "M8 8h12v12H8zM4 16V4h12", menu: "M4 6h16M4 12h16M4 18h16", more: "M5 12h.01M12 12h.01M19 12h.01",
  sun: "M12 3v2M12 19v2M5.6 5.6l1.4 1.4M17 17l1.4 1.4M3 12h2M19 12h2M5.6 18.4 7 17M17 7l1.4-1.4M12 16a4 4 0 1 0 0-8 4 4 0 0 0 0 8z",
  moon: "M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z", calendar: "M3 5h18v16H3zM3 10h18M8 3v4M16 3v4",
  user: "M12 12a4 4 0 1 0 0-8 4 4 0 0 0 0 8zM4 21a8 8 0 0 1 16 0", download: "M12 3v12M7 10l5 5 5-5M5 21h14",
  "arrow-right": "M5 12h14M13 6l6 6-6 6", "arrow-up-right": "M7 17 17 7M8 7h9v9",
};
export const icon = (name, size = 20) =>
  `<svg width="${size}" height="${size}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="${(28.8 / size).toFixed(2)}" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${P[name] || ""}"/></svg>`;

/** Short vibration on Android (iOS Safari ignores it). 4 select, 8 save, 12 done, 14 delete, 20 error */
/** Headline arrives word by word, grey to ink, the first time it scrolls into view.
    Websites only, at most once per page section. <h1 class="display reveal"><span class="muted">Lead.</span> Rest of it.</h1> */
export function revealWords(root = document) {
  const els = root.querySelectorAll(".reveal:not([data-split])");
  const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
  els.forEach((el) => {
    el.dataset.split = "1";
    let i = 0;
    const walk = (node) => [...node.childNodes].forEach((n) => {
      if (n.nodeType === 3) {
        const frag = document.createDocumentFragment();
        n.textContent.split(/(\s+)/).forEach((part) => {
          if (!part) return;
          if (/^\s+$/.test(part)) { frag.append(part); return; }
          const w = document.createElement("span"); w.className = "w"; w.style.setProperty("--i", i++); w.textContent = part; frag.append(w);
        });
        n.replaceWith(frag);
      } else if (n.nodeType === 1) walk(n);
    });
    walk(el);
    if (reduce) { el.classList.add("play"); return; }
    const io = new IntersectionObserver(([e]) => { if (e.isIntersecting) { el.classList.add("play"); io.disconnect(); } }, { threshold: 0.4 });
    io.observe(el);
  });
}

/* ── motion: nothing jumps ───────────────────────────────
   slideIn(el, dir): call after you swap a view. dir 1 = moved forward/right
   (next tab, next period, next step), -1 = back, 0 = fade up in place. */
const reduced = () => matchMedia("(prefers-reduced-motion: reduce)").matches;
export function slideIn(el, dir = 0) {
  if (!el || reduced() || !el.animate) return;
  const from = dir ? `translateX(${dir * 28}px)` : "translateY(8px)";
  el.animate([{ opacity: 0, transform: from }, { opacity: 1, transform: "none" }], { duration: 300, easing: "cubic-bezier(0.2, 1, 0.2, 1)" });
}
/** Tab index helper: slideIn(view, tabDir(oldTab, newTab, ["a","b","c"])) */
export const tabDir = (from, to, order) => Math.sign(order.indexOf(to) - order.indexOf(from));

/* Segmented controls get a sliding thumb automatically (any .seg with aria-pressed buttons). */
function syncSeg(seg, animate) {
  const on = seg.querySelector('button[aria-pressed="true"]');
  let t = seg.querySelector(":scope > .seg-thumb");
  if (!on) { t?.remove(); seg.classList.remove("live"); return; }
  if (!t) { t = document.createElement("i"); t.className = "seg-thumb"; t.setAttribute("aria-hidden", "true"); seg.prepend(t); animate = false; }
  if (!animate) t.style.transition = "none";
  t.style.width = on.offsetWidth + "px";
  t.style.transform = `translateX(${on.offsetLeft - 3}px)`;
  if (!animate) { t.offsetWidth; t.style.transition = ""; }
  seg.classList.add("live");
}
const syncAll = (animate) => document.querySelectorAll(".seg").forEach((s) => syncSeg(s, animate));
if (typeof document !== "undefined") {
  new MutationObserver((muts) => {
    const segs = new Set();
    for (const m of muts) {
      if (m.type === "attributes") { const s = m.target.closest?.(".seg"); if (s) segs.add(s); }
      else m.addedNodes.forEach((n) => n.nodeType === 1 && (n.matches(".seg") ? segs.add(n) : n.querySelectorAll?.(".seg").forEach((x) => segs.add(x))));
    }
    segs.forEach((s) => syncSeg(s, true));
  }).observe(document.documentElement, { subtree: true, childList: true, attributes: true, attributeFilter: ["aria-pressed"] });
  addEventListener("resize", () => syncAll(false));
  document.fonts?.ready.then(() => syncAll(false));
  if (document.readyState !== "loading") syncAll(false); else addEventListener("DOMContentLoaded", () => syncAll(false));
}

export const buzz = (ms = 8) => { try { navigator.vibrate && navigator.vibrate(ms); } catch {} };

/* ── sheets ─────────────────────────────────────────────── */
let current = null;
/** openSheet({ title, body, foot?, full?, noClose?, onClose?, focus? }) → body/foot are HTML strings or nodes.
 *  focus: selector to focus on open, ALSO on phones. Use only for fast-entry sheets (amount first). */
export function openSheet(def) {
  closeSheet(true);
  const root = document.getElementById("overlay-root") || document.body.appendChild(Object.assign(document.createElement("div"), { id: "overlay-root" }));
  const prevFocus = document.activeElement;
  root.innerHTML = `<div class="scrim anim"></div>
    <div class="sheet anim ${def.full ? "sheet-full" : ""}" role="dialog" aria-modal="true">
      <div class="sheet-grab" ${def.noClose ? "" : "data-sheet-drag"}></div>
      <div class="sheet-head" ${def.noClose ? "" : "data-sheet-drag"}><h2></h2>
        ${def.noClose ? "" : `<button type="button" class="btn btn-ghost btn-icon" data-close aria-label="${L.close}">${icon("x")}</button>`}</div>
      <div class="sheet-body"></div>${def.foot ? '<div class="sheet-foot"></div>' : ""}
    </div>`;
  const sheet = root.querySelector(".sheet");
  sheet.setAttribute("aria-label", def.title);
  sheet.querySelector("h2").textContent = def.title;
  const put = (sel, c) => { const el = sheet.querySelector(sel); if (el && c != null) typeof c === "string" ? (el.innerHTML = c) : el.append(c); };
  put(".sheet-body", def.body); put(".sheet-foot", def.foot);
  if (!def.noClose) { root.querySelector(".scrim").onclick = () => closeSheet(); sheet.querySelector("[data-close]").onclick = () => closeSheet(); }
  document.documentElement.classList.add("locked");
  document.querySelector(".toasts")?.replaceChildren();          // a stale toast must not cover the sheet
  current = { root, sheet, def, prevFocus };
  // focus first field on desktop only; on phones it would pop the keyboard uninvited
  if (def.focus) setTimeout(() => sheet.querySelector(def.focus)?.focus(), 50);
  else if (!isMobile()) sheet.querySelector("input,select,textarea,button:not([data-close])")?.focus();
  return sheet;
}
/** Returns a promise that resolves once the sheet is gone and scrolling is unlocked
 *  (await it before navigating, e.g. an anchor link inside a menu sheet). */
export function closeSheet(instant = false) {
  if (!current) return Promise.resolve();
  const { root, sheet, def, prevFocus } = current; current = null;
  let resolve; const gone = new Promise((r) => (resolve = r));
  const done = () => { root.innerHTML = ""; document.documentElement.classList.remove("locked"); prevFocus?.focus?.({ preventScroll: true }); def.onClose?.(); resolve(); };
  if (instant) { done(); return gone; }
  sheet.classList.remove("anim", "dragging");
  sheet.style.transition = "transform 240ms var(--ease), opacity 200ms var(--ease)";
  if (isMobile()) sheet.style.transform = "translateY(105%)";
  else { sheet.style.opacity = "0"; sheet.style.transform = "translate(-50%,-47%) scale(.98)"; }
  root.querySelector(".scrim").style.opacity = "0";
  setTimeout(done, 230);
  return gone;
}
export const sheetOpen = () => !!current;

/* ── side panel (desktop detail view; on phones open the same content with openSheet) ── */
let panel = null;
/** openPanel({ title, body, foot? }) → the .panel element. Esc closes; focus returns to the opener. */
export function openPanel(def) {
  closePanel();
  const el = document.createElement("aside");
  el.className = "panel"; el.setAttribute("role", "dialog"); el.setAttribute("aria-label", def.title);
  el.innerHTML = `<div class="panel-head"><h2 style="flex:1;margin:0;font:var(--t-h3)"></h2><button type="button" class="btn btn-ghost btn-icon" data-close aria-label="${L.close}">${icon("x")}</button></div><div class="panel-body"></div>${def.foot ? '<div class="panel-foot"></div>' : ""}`;
  el.querySelector("h2").textContent = def.title;
  const put = (sel, c) => { const t = el.querySelector(sel); if (t && c != null) typeof c === "string" ? (t.innerHTML = c) : t.append(c); };
  put(".panel-body", def.body); put(".panel-foot", def.foot);
  el.querySelector("[data-close]").onclick = () => closePanel();
  document.body.append(el);
  panel = { el, def, prevFocus: document.activeElement };
  return el;
}
export function closePanel() {
  if (!panel) return;
  const { el, def, prevFocus } = panel; panel = null;
  el.remove(); prevFocus?.focus?.({ preventScroll: true }); def.onClose?.();
}
export const panelOpen = () => !!panel;

document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape") return;
  if (current) { if (!current.def.noClose) closeSheet(); }   // sheet first, panel second
  else if (panel) closePanel();
});

/* keep sheets above the on-screen keyboard (iOS Safari, Chrome Android) → sets --kb */
if (window.visualViewport) {
  const vv = window.visualViewport;
  const upd = () => { const kb = Math.max(0, innerHeight - vv.height - vv.offsetTop); document.documentElement.style.setProperty("--kb", (kb > 60 ? kb : 0) + "px"); };
  vv.addEventListener("resize", upd); vv.addEventListener("scroll", upd);
}

/* ── toast (one at a time, 4 s, optional Undo) ─────────── */
export function toast(msg, undo, undoLabel = L.undo) {
  let box = document.querySelector(".toasts");
  if (!box) { box = document.body.appendChild(Object.assign(document.createElement("div"), { className: "toasts" })); box.setAttribute("aria-live", "polite"); }
  const el = document.createElement("div"); el.className = "toast"; el.setAttribute("role", "status");
  const span = document.createElement("span"); span.textContent = msg; el.append(span);
  if (undo) { const b = document.createElement("button"); b.type = "button"; b.textContent = undoLabel; b.onclick = () => { undo(); el.remove(); }; el.append(b); }
  box.replaceChildren(el);
  setTimeout(() => el.remove(), 4000);
}

export async function copyText(text) {
  try { await navigator.clipboard.writeText(text); return true; }
  catch {
    const ta = Object.assign(document.createElement("textarea"), { value: text }); ta.readOnly = true; ta.style.cssText = "position:fixed;opacity:0";
    document.body.append(ta); ta.select(); let ok = false; try { ok = document.execCommand("copy"); } catch {} ta.remove(); return ok;
  }
}

/* ── gestures: one pointer handler, axis-locked ─────────── */
// Thresholds (tuned on real phone use):
//   axis lock after 8px; horizontal only if |dx| > |dy|*1.15, else let the page scroll
//   page swipe commits at |dx| > 64px, or velocity > 0.45px/ms with |dx| > 24
//   sheet closes at dy > 110px, or velocity > 0.6px/ms with dy > 24
//   row: release past -48px → snaps open at -104px; past -55% width → delete
//   after any horizontal gesture, swallow clicks for 350ms (ghost-click guard)
export const gestures = { onSwipe: (el, dir) => {}, onRowDelete: (id) => {} };
let g = null, suppressClickUntil = 0;
const closeOpenRows = (except) => document.querySelectorAll(".swrap[data-open]").forEach((w) => { if (w !== except) { delete w.dataset.open; w.querySelector(".srow").style.transform = ""; } });

document.addEventListener("pointerdown", (e) => {
  if (e.button > 0) return;
  closeOpenRows(e.target.closest(".swrap"));
  const drag = e.target.closest("[data-sheet-drag]");
  if (drag && isMobile() && !e.target.closest("button")) { g = { kind: "sheet", el: document.querySelector(".sheet"), y0: e.clientY, t0: performance.now(), id: e.pointerId, dy: 0 }; return; }
  if (e.pointerType === "mouse") return;                       // mouse users get buttons/keys, not swipes
  const sw = e.target.closest("[data-swipe]");
  if (!sw || e.target.closest("input,textarea,select")) return;
  g = { kind: sw.dataset.swipe, el: sw, x0: e.clientX, y0: e.clientY, t0: performance.now(), id: e.pointerId, lock: null, dx: 0 };
});
document.addEventListener("pointermove", (e) => {
  if (!g || e.pointerId !== g.id) return;
  if (g.kind === "sheet") { g.dy = Math.max(0, e.clientY - g.y0); g.el.classList.add("dragging"); g.el.style.transform = `translateY(${g.dy}px)`; return; }
  const dx = e.clientX - g.x0, dy = e.clientY - g.y0;
  if (!g.lock) { if (Math.hypot(dx, dy) < 8) return; g.lock = Math.abs(dx) > Math.abs(dy) * 1.15 ? "x" : "y"; if (g.lock === "y") { g = null; return; } }
  g.dx = dx;
  if (g.kind === "row") {
    const row = g.el.querySelector(".srow"); const x = Math.min(0, (g.el.dataset.open ? -104 : 0) + dx);
    row.classList.add("dragging"); row.style.transform = `translateX(${x}px)`; g.x = x;
  } else {
    const t = g.el; t.style.transition = "none"; t.style.transform = `translateX(${dx * 0.85}px)`; t.style.opacity = String(Math.max(0.35, 1 - Math.abs(dx) / 500));
  }
});
function endGesture(e, cancelled) {
  if (!g || (e && e.pointerId !== g.id)) return;
  const cur = g; g = null;
  const v = (cur.kind === "sheet" ? cur.dy : cur.dx) / Math.max(1, performance.now() - cur.t0);
  if (cur.kind === "sheet") {
    if (!cancelled && (cur.dy > 110 || (v > 0.6 && cur.dy > 24))) closeSheet();
    else { cur.el.classList.remove("dragging"); cur.el.style.transform = ""; }
    return;
  }
  if (cur.lock !== "x") return;
  suppressClickUntil = Date.now() + 350;
  if (cur.kind === "row") {
    const row = cur.el.querySelector(".srow"); row.classList.remove("dragging"); const w = cur.el.offsetWidth;
    if (!cancelled && cur.x < -w * 0.55) { row.style.transform = `translateX(-${w}px)`; buzz(14); setTimeout(() => gestures.onRowDelete(cur.el.dataset.id), 180); }
    else if (!cancelled && cur.x < -48) { row.style.transform = "translateX(-104px)"; cur.el.dataset.open = "1"; }
    else { row.style.transform = ""; delete cur.el.dataset.open; }
    return;
  }
  const t = cur.el;
  const passed = !cancelled && (Math.abs(cur.dx) > 64 || (Math.abs(v) > 0.45 && Math.abs(cur.dx) > 24));
  if (!passed) { t.style.transition = "transform 220ms var(--ease-out), opacity 220ms"; t.style.transform = ""; t.style.opacity = ""; return; }
  t.style.transition = ""; t.style.transform = ""; t.style.opacity = "";
  const dir = cur.dx < 0 ? 1 : -1;                              // swipe left = next
  buzz(4); gestures.onSwipe(cur.el, dir);
  // after re-render, animate the new content in: el.style.animation = `${dir > 0 ? "slideNext" : "slidePrev"} 260ms var(--ease-out)`
}
document.addEventListener("pointerup", (e) => endGesture(e, false));
document.addEventListener("pointercancel", (e) => endGesture(e, true));
document.addEventListener("click", (e) => { if (Date.now() < suppressClickUntil) { e.stopPropagation(); e.preventDefault(); } }, true);

/* sticky topbar gets its hairline only once content scrolls under it */
addEventListener("scroll", () => document.querySelectorAll(".topbar, .site-nav").forEach((n) => n.classList.toggle("scrolled", scrollY > 4)), { passive: true });
