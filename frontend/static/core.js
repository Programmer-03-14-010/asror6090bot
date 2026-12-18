"use strict";
/* Mini App yadrosi. Barcha matnlar textContent orqali qo'yiladi (XSS xavfsiz): innerHTML ishlatilmaydi. */
const App = window.App = { me: null, routes: [], cleanup: null };
const tg = window.Telegram && window.Telegram.WebApp;

function h(tag, props, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v === false || v == null) continue;
    if (k === "class") el.className = v;
    else if (k === "style") el.style.cssText = v;
    else if (k === "value") el.value = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (v === true) el.setAttribute(k, "");
    else el.setAttribute(k, v);
  }
  for (const c of kids.flat(Infinity)) {
    if (c == null || c === false) continue;
    el.append(c.nodeType ? c : document.createTextNode(String(c)));
  }
  return el;
}
const $ = (s, r) => (r || document).querySelector(s);
const icon = (d) => { const s = document.createElementNS("http://www.w3.org/2000/svg", "svg"); s.setAttribute("viewBox", "0 0 24 24"); const p = document.createElementNS("http://www.w3.org/2000/svg", "path"); p.setAttribute("d", d); s.append(p); return s; };
const ICONS = {
  home: "M3 11l9-8 9 8v10a1 1 0 0 1-1 1h-5v-7H9v7H4a1 1 0 0 1-1-1z", scan: "M4 8V5a1 1 0 0 1 1-1h3M16 4h3a1 1 0 0 1 1 1v3M20 16v3a1 1 0 0 1-1 1h-3M8 20H5a1 1 0 0 1-1-1v-3M4 12h16",
  list: "M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01", user: "M20 21v-2a4 4 0 0 0-4-4H8a4 4 0 0 0-4 4v2M12 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8z",
  help: "M12 22a10 10 0 1 0 0-20 10 10 0 0 0 0 20zM9.1 9a3 3 0 0 1 5.8 1c0 2-3 3-3 3M12 17h.01", chart: "M4 20V10M10 20V4M16 20v-7M22 20H2",
  plus: "M12 5v14M5 12h14", more: "M5 12h.01M12 12h.01M19 12h.01", inbox: "M22 12h-6l-2 3h-4l-2-3H2M5.5 5h13L22 12v6a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2v-6z"
};

// ---------- API ----------
async function api(path, o = {}) {
  const headers = Object.assign({ Authorization: "tma " + ((tg && tg.initData) || "") }, o.headers || {});
  const init = { method: o.method || "GET", headers };
  if (o.body !== undefined) { headers["Content-Type"] = "application/json"; init.body = JSON.stringify(o.body); }
  if (o.form) init.body = o.form;
  const r = await fetch("/api" + path, init);
  if (o.raw) { if (!r.ok) throw await apiError(r); return r; }
  let data = null; try { data = await r.json(); } catch (_) { /* bo'sh */ }
  if (!r.ok) throw mkErr(r.status, data && data.error);
  return data;
}
async function apiError(r) { let d = null; try { d = await r.json(); } catch (_) { } return mkErr(r.status, d && d.error); }
function mkErr(status, e) { const err = new Error((e && e.message) || "Xatolik yuz berdi"); err.status = status; err.code = e && e.code; err.data = e || {}; return err; }

// ---------- UI yordamchilari ----------
function toast(msg, type) {
  const t = h("div", { class: "toast " + (type || "") }, msg);
  $("#toasts").append(t); setTimeout(() => t.remove(), type === "er" ? 4500 : 2600);
  if (tg && tg.HapticFeedback) { try { tg.HapticFeedback.notificationOccurred(type === "er" ? "error" : type === "ok" ? "success" : "warning"); } catch (_) { } }
}
function spinner() { return h("div", { class: "spin", role: "status", "aria-label": "Yuklanmoqda" }); }
function empty(text, ic) { const s = icon(ICONS[ic || "inbox"]); return h("div", { class: "empty" }, s, h("div", null, text)); }
function modal(build) {
  return new Promise((resolve) => {
    const root = $("#modal-root"); const bg = h("div", { class: "modal-bg" });
    const close = (v) => { bg.remove(); resolve(v); };
    const box = h("div", { class: "modal", role: "dialog" }); build(box, close);
    bg.append(box); bg.addEventListener("click", (e) => { if (e.target === bg) close(null); }); root.append(bg);
  });
}
function confirmBox(title, text, okText, danger) {
  return modal((box, close) => box.append(h("h3", null, title), h("p", { class: "mu" }, text),
    h("div", { class: "grid2" }, h("button", { class: "btn ghost", onclick: () => close(false) }, "Bekor qilish"),
      h("button", { class: "btn " + (danger ? "danger" : ""), onclick: () => close(true) }, okText || "Tasdiqlash"))));
}
function promptBox(title, label, min) {
  return modal((box, close) => {
    const ta = h("textarea", { rows: 3, maxlength: 400, placeholder: label });
    const ok = h("button", { class: "btn", disabled: true, onclick: () => close(ta.value.trim()) }, "Davom etish");
    ta.addEventListener("input", () => { ok.disabled = ta.value.trim().length < (min || 5); });
    box.append(h("h3", null, title), ta, h("div", { class: "grid2", style: "margin-top:12px" }, h("button", { class: "btn ghost", onclick: () => close(null) }, "Bekor qilish"), ok));
  });
}
const pct = (v) => (Math.round(v * 10) / 10) + "%";
const fdate = (s) => s ? new Date(s).toLocaleString("uz-UZ", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }) : "—";
const STATUS_UZ = { DRAFT: "Qoralama", ACTIVE: "Faol", FINALIZED: "Yakunlangan", ARCHIVED: "Arxiv", QUEUED: "Navbatda", PROCESSING: "Tekshirilmoqda", NEEDS_REVIEW: "Admin tekshiruvida", ACCEPTED: "Qabul qilindi", CONFIRMED: "Tasdiqlandi", REJECTED: "Rad etildi", SUPERSEDED: "Almashtirilgan", FAILED: "Xatolik" };
const STATUS_CLS = { ACTIVE: "ok", ACCEPTED: "ok", CONFIRMED: "ok", FINALIZED: "in", DRAFT: "wa", NEEDS_REVIEW: "wa", QUEUED: "in", PROCESSING: "in", REJECTED: "er", FAILED: "er", ARCHIVED: "" };
const pill = (s) => h("span", { class: "pill " + (STATUS_CLS[s] || "") }, STATUS_UZ[s] || s);

function mathBackground() {
  const f = ["∫₀¹ x² dx = 1/3", "a² + b² = c²", "sin²x + cos²x = 1", "Σ n = n(n+1)/2", "e^{iπ} + 1 = 0", "lim (1+1/n)ⁿ = e", "x = (−b ± √Δ) / 2a", "π ≈ 3,14159", "(a+b)² = a²+2ab+b²", "f′(x) = lim Δy/Δx", "log ab = log a + log b", "√2 ≈ 1,414", "n! = n·(n−1)!", "S = πr²"];
  const root = $("#mathbg");
  f.forEach((t, i) => { const s = h("span", { style: `left:${(i * 37) % 80}%;top:${(i * 23 + 6) % 92}%;font-size:${15 + (i * 7) % 14}px;--rot:${((i * 11) % 30) - 15}deg;animation-delay:${-i * 1.3}s` }, t); root.append(s); });
}

// ---------- router ----------
function route(pattern, handler, admin) {
  const keys = []; const re = new RegExp("^" + pattern.replace(/:(\w+)/g, (_, k) => { keys.push(k); return "([^/]+)"; }) + "$");
  App.routes.push({ re, keys, handler, admin: !!admin });
}
function go(path) { if (location.hash === "#" + path) render(); else location.hash = "#" + path; }
async function render() {
  if (App.cleanup) { try { App.cleanup(); } catch (_) { } App.cleanup = null; }
  const view = $("#view"); view.replaceChildren(spinner());
  let full = location.hash.slice(1) || "/admin";
  if (full === "/") full = "/admin";
  const [path, qs] = full.split("?"); const query = Object.fromEntries(new URLSearchParams(qs || ""));
  for (const r of App.routes) {
    const m = path.match(r.re); if (!m) continue;
    if (r.admin && !(App.me && App.me.is_admin)) { view.replaceChildren(empty("Bu bo'lim faqat adminlar uchun", "help")); return; }
    const params = {}; r.keys.forEach((k, i) => params[k] = decodeURIComponent(m[i + 1]));
    drawNav(path);
    try { view.replaceChildren(); await r.handler(view, params, query); }
    catch (e) { view.replaceChildren(errorView(e)); }
    window.scrollTo(0, 0); return;
  }
  view.replaceChildren(empty("Sahifa topilmadi", "help"));
}
function errorView(e) {
  const msg = e.status === 403 ? "Bu ilova faqat adminlar uchun. Ruxsat olish uchun adminga murojaat qiling." : e.status === 401 ? "Ilovani Telegram ichidan oching." : e.message;
  return h("div", { class: "card c" }, h("h3", null, "Xatolik"), h("p", { class: "mu" }, msg), h("button", { class: "btn ghost", onclick: render }, "Qayta urinish"));
}
function drawNav(path) {
  const nav = $("#nav");
  const items = [["/admin", "Bosh", "home"], ["/admin/tests", "Testlar", "list"], ["/admin/scan", "Skaner", "scan"], ["/admin/results", "Natijalar", "chart"], ["/admin/more", "Yana", "more"]];
  nav.replaceChildren(...items.map(([p, t, ic]) => h("a", { href: "#" + p, class: (path === p || (p !== "/" && p !== "/admin" && path.startsWith(p))) ? "on" : "" }, icon(ICONS[ic]), t)));
}

App.start = async function () {
  if (tg) { try { tg.ready(); tg.expand(); tg.setHeaderColor("#070d1f"); tg.setBackgroundColor("#070d1f"); } catch (_) { } }
  mathBackground();
  window.addEventListener("hashchange", render);
  try {
    App.me = await api("/me");
    const b = $("#badge"); if (App.me.is_admin) { b.hidden = false; b.textContent = "ADMIN"; }
  } catch (e) { $("#view").replaceChildren(errorView(e)); return; }
  render();
};
