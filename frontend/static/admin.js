"use strict";
/* Admin sahifalari. Rol serverda tekshiriladi (ADMIN_TELEGRAM_IDS); bu yerdagi tekshiruv faqat qulaylik uchun. */

function keyEditor(answers, onChange) {
  const rows = [];
  const wrap = h("div", { class: "keygrid" });
  const per = answers.length / 3;
  for (let b = 0; b < 3; b++) {
    const blk = h("div", { class: "keyblock" }, h("div", { class: "krow" }, h("i"), ..."ABCD".split("").map((l) => h("div", { class: "c mu sm" }, l))));
    for (let i = b * per; i < b * per + per; i++) {
      const row = h("div", { class: "krow" }, h("i", null, i + 1));
      const btns = "ABCD".split("").map((l) => h("button", { class: "opt", type: "button", "aria-label": `${i + 1}-savol ${l}`, onclick: () => { answers[i] = answers[i] === l ? null : l; paint(); onChange && onChange(); } }, l));
      row.append(...btns); rows.push({ row, btns, i }); blk.append(row);
    }
    wrap.append(blk);
  }
  function paint(missing) {
    rows.forEach(({ row, btns, i }) => { btns.forEach((b, k) => b.classList.toggle("on", answers[i] === "ABCD"[k])); row.classList.toggle("miss", !!(missing && missing.includes(i + 1))); });
  }
  paint();
  return { el: wrap, paint, count: () => answers.filter(Boolean).length };
}

function sizeChooser(v) {
  const card = (n, sub) => h("button", { class: "btn", style: "padding:22px 14px;font-size:18px", onclick: () => go("/admin/create?size=" + n) },
    `${n} talik test`, h("div", { class: "sm", style: "font-weight:400;opacity:.85;margin-top:4px" }, sub));
  v.append(h("h1", null, "Yangi test yaratish"), h("div", { class: "card" }, h("h3", null, "Qaysi turdagi test?"),
    h("p", { class: "mu sm" }, "Test turini tanlang. Titul varag'i va javoblar kaliti tanlangan savollar soniga qarab ochiladi."),
    h("div", { class: "grid2" }, card(60, "60 ta savol"), card(90, "90 ta savol"))));
}

async function createEditPage(v, p, q) {
  let test = p.id ? await api("/admin/tests/" + p.id) : null;
  if (test && test.status !== "DRAFT") { v.append(empty("Faqat qoralama testni tahrirlash mumkin", "help")); return; }
  const N = test ? test.n_questions : +((q && q.size) || 0);
  if (!test && N !== 60 && N !== 90) { sizeChooser(v); return; }
  const answers = test ? test.key.slice() : Array(N).fill(null);
  const code = h("input", { class: "codein", inputmode: "numeric", maxlength: 4, placeholder: "0000", value: test ? test.code : "", disabled: !!test });
  const codeMsg = h("div", { class: "sm", style: "min-height:18px;text-align:center" });
  const name = h("input", { maxlength: 200, placeholder: "Masalan: Matematika — 1-variant", value: test ? test.name : "" });
  const counter = h("b", null, "0/" + N);
  const ed = keyEditor(answers, () => { counter.textContent = ed.count() + "/" + N; });
  counter.textContent = ed.count() + "/" + N;
  let timer;
  code.addEventListener("input", () => {
    code.value = code.value.replace(/\D/g, "").slice(0, 4); clearTimeout(timer); codeMsg.textContent = "";
    if (code.value.length === 4 && !test) timer = setTimeout(async () => {
      try { const r = await api("/admin/tests/check-code/" + code.value); codeMsg.textContent = r.available ? "✅ ID bo'sh" : "❌ Bu ID band (arxivdagilar ham qayta ishlatilmaydi)"; codeMsg.style.color = r.available ? "var(--ok)" : "var(--er)"; } catch (e) { }
    }, 350);
  });
  async function save(silent) {
    if (!/^\d{4}$/.test(code.value)) { toast("Test ID 4 xonali bo'lishi kerak", "er"); return null; }
    if (!test) { test = await api("/admin/tests", { method: "POST", body: { code: code.value, name: name.value, answers, n_questions: N } }); code.disabled = true; }
    else { await api(`/admin/tests/${test.id}`, { method: "PATCH", body: { name: name.value } }); test = await api(`/admin/tests/${test.id}/key`, { method: "PUT", body: { answers } }); }
    if (!silent) toast("Qoralama saqlandi", "ok"); return test;
  }
  const guard = async (fn) => { try { await fn(); } catch (e) { if (e.data && e.data.missing) { ed.paint(e.data.missing); } toast(e.message, "er"); } };
  v.append(h("h1", null, (test ? "Testni tahrirlash" : "Yangi test yaratish") + ` · ${N} talik`),
    h("div", { class: "card" }, h("label", null, "4 xonali test ID (0000–9999)"), code, codeMsg, h("label", null, "Test nomi (ixtiyoriy)"), name),
    h("div", { class: "row sp" }, h("h2", { style: "margin:0" }, "Javoblar kaliti"), h("span", null, "Belgilandi: ", counter)),
    h("p", { class: "mu sm" }, "Har savol uchun to'g'ri variantni bosing. Qayta bossangiz belgi o'chadi."), ed.el, h("div", { style: "height:14px" }),
    h("div", { class: "grid2" },
      h("button", { class: "btn ghost", onclick: async () => { if (await confirmBox("Hammasini tozalash", `Barcha ${N} ta belgilangan javob o'chiriladi.`, "Tozalash", true)) { answers.fill(null); ed.paint(); counter.textContent = "0/" + N; } } }, "Tozalash"),
      h("button", { class: "btn ghost", onclick: () => guard(() => save()) }, "Qoralamani saqlash")),
    h("div", { style: "height:10px" }),
    h("button", { class: "btn ok", onclick: () => guard(async () => {
      const miss = answers.map((a, i) => a ? null : i + 1).filter(Boolean);
      if (miss.length) { ed.paint(miss); toast(`${miss.length} ta savolga javob belgilanmagan — faollashtirib bo'lmaydi`, "er"); return; }
      if (!(await confirmBox("Testni faollashtirish", `Test #${code.value} javob kaliti tasdiqlanadi va o'quvchilar skanerlay boshlaydi. Faollashgach kalitni o'zgartirib bo'lmaydi.`, "Tasdiqlash va faollashtirish"))) return;
      const t = await save(true); if (!t) return;
      await api(`/admin/tests/${t.id}/confirm-key`, { method: "POST" }); await api(`/admin/tests/${t.id}/activate`, { method: "POST" });
      toast("Test faollashtirildi 🎉", "ok"); go("/admin/test/" + t.id);
    }) }, "Tasdiqlash va faollashtirish"));
}

async function testDetail(v, p) {
  const t = await api("/admin/tests/" + p.id); const s = t.summary;
  const acts = [];
  if (t.status === "DRAFT") acts.push(h("button", { class: "btn", onclick: () => go("/admin/edit/" + t.id) }, "Kalitni tahrirlash / faollashtirish"));
  if (t.status === "ACTIVE") acts.push(h("button", { class: "btn", onclick: () => go("/admin/scan?code=" + t.code) }, "📷 O'quvchilarni skanerlash"), h("button", { class: "btn ghost", onclick: () => go("/admin/finalize?id=" + t.id) }, "🏁 Testni yakunlash"));
  acts.push(h("button", { class: "btn ghost", onclick: () => go("/admin/results?id=" + t.id) }, "📊 Natijalar"));
  if (t.status === "DRAFT" || t.status === "FINALIZED") acts.push(h("button", { class: "btn ghost", onclick: async () => { if (await confirmBox("Arxivlash", "Test arxivga o'tadi. ID qayta ishlatilmaydi, natijalar saqlanadi.", "Arxivlash")) { await api(`/admin/tests/${t.id}/archive`, { method: "POST" }); render(); } } }, "Arxivlash"));
  const resub = h("input", { type: "checkbox", checked: t.allow_resubmit, disabled: t.status === "FINALIZED" || t.status === "ARCHIVED" });
  resub.addEventListener("change", async () => { try { await api(`/admin/tests/${t.id}`, { method: "PATCH", body: { allow_resubmit: resub.checked } }); toast("Saqlandi", "ok"); } catch (e) { toast(e.message, "er"); resub.checked = !resub.checked; } });
  v.append(h("h1", null, `Test #${t.code}`), h("div", { class: "card" }, h("div", { class: "row sp" }, h("b", null, t.name || "Nomsiz test"), pill(t.status)), h("div", { class: "mu sm" }, `${t.n_questions} talik · Yaratilgan: ${fdate(t.created_at)} · Yakunlangan: ${fdate(t.finalized_at)}`),
    t.force_finalized ? h("p", { class: "sm", style: "color:var(--wa)" }, "⚠️ Tekshirilmagan skanlar bilan yakunlangan: " + (t.finalize_note || "")) : null),
    h("div", { class: "grid3" }, [["Natijalar", s.results], ["Review", s.pending_review], ["Navbatda", s.processing], ["Rad etilgan", s.rejected], ["Xatolik", s.failed], ["Jami skan", s.scans_total]].map(([l, n]) => h("div", { class: "stat" }, h("b", null, n), h("span", null, l)))),
    h("div", { class: "card", style: "margin-top:12px" }, h("div", { class: "switch" }, h("span", null, "Qayta skanerlashga ruxsat (eski natija almashtiriladi)"), resub)),
    ...acts.flatMap((a) => [a, h("div", { style: "height:10px" })]));
}

route("/admin", async (v) => {
  const d = await api("/admin/dashboard");
  v.append(h("h1", null, "Admin dashboard"), h("div", { class: "grid2" },
    h("div", { class: "stat" }, h("b", null, d.students), h("span", null, "O'quvchilar")), h("div", { class: "stat" }, h("b", null, d.scans_24h), h("span", null, "Skan (24 soat)")),
    h("div", { class: "stat", style: "cursor:pointer", onclick: () => go("/admin/review") }, h("b", { style: "color:var(--wa)" }, d.pending_review), h("span", null, "Tekshiruv kutmoqda")), h("div", { class: "stat" }, h("b", null, d.queue), h("span", null, "Navbatda"))),
    h("div", { style: "height:12px" }), h("button", { class: "btn", onclick: () => go("/admin/create") }, "➕ Yangi test yaratish"),
    h("h2", null, "Faol testlar"), h("div", { class: "card" }, h("div", { class: "list" }, d.active_tests.length ? d.active_tests.map((t) => h("div", { class: "item", onclick: () => go("/admin/test/" + t.id) }, h("span", null, `#${t.code} · ${t.name || "nomsiz"}`), pill(t.status))) : empty("Faol test yo'q", "list"))),
    h("div", { class: "grid3" }, Object.entries(d.tests).map(([k, n]) => h("div", { class: "stat" }, h("b", null, n), h("span", null, STATUS_UZ[k] || k)))));
}, true);
route("/admin/more", (v) => {
  const items = [["/admin/review", "🔍 Skanlarni tekshirish"], ["/admin/create", "➕ Test yaratish"], ["/admin/finalize", "🏁 Testni yakunlash"], ["/admin/files", "🗂 Eksport fayllari"], ["/admin/students", "👥 O'quvchilar"], ["/admin/admins", "👮 Adminlar"], ["/admin/settings", "⚙️ Sozlamalar"]];
  v.append(h("h1", null, "Boshqa bo'limlar"), h("div", { class: "card" }, h("div", { class: "list" }, items.map(([p, t]) => h("div", { class: "item", onclick: () => go(p) }, t, h("span", { class: "mu" }, "›"))))),
    h("div", { style: "height:10px" }),
    h("div", { class: "grid2" },
      h("button", { class: "btn ghost", onclick: () => downloadBlob("/admin/template.pdf?questions=60", "titul_varagi_60.pdf") }, "📄 Titul 60 talik (PDF)"),
      h("button", { class: "btn ghost", onclick: () => downloadBlob("/admin/template.pdf?questions=90", "titul_varagi_90.pdf") }, "📄 Titul 90 talik (PDF)")));
}, true);
route("/admin/create", createEditPage, true);
route("/admin/edit/:id", createEditPage, true);
route("/admin/tests", async (v) => {
  const r = await api("/admin/tests?size=100");
  v.append(h("div", { class: "row sp" }, h("h1", { style: "margin:0" }, "Testlar tarixi"), h("button", { class: "btn sm inline", onclick: () => go("/admin/create") }, "+ Yangi")),
    h("div", { class: "card", style: "margin-top:12px" }, h("div", { class: "list" }, r.items.length ? r.items.map((t) => h("div", { class: "item", onclick: () => go("/admin/test/" + t.id) }, h("div", null, h("b", null, `#${t.code}`), " ", t.name, h("div", { class: "mu sm" }, `${t.n_questions} talik · ${fdate(t.created_at)}`)), pill(t.status))) : empty("Hali test yaratilmagan", "list"))));
}, true);
route("/admin/test/:id", testDetail, true);
route("/admin/scan", async (v, p, q) => {
  const mount = h("div"); v.append(mount); scanFlowAdmin(mount, q.code);
}, true);
function scanFlowAdmin(mount, code) { scanFlow(mount, { admin: true }); if (code) { const i = mount.querySelector("input"); if (i) { i.value = code; i.dispatchEvent(new Event("input")); } } }

route("/admin/finalize", async (v, p, q) => {
  const list = await api("/admin/tests?status=ACTIVE&size=50");
  if (!q.id) { v.append(h("h1", null, "Testni yakunlash"), h("div", { class: "card" }, h("div", { class: "list" }, list.items.length ? list.items.map((t) => h("div", { class: "item", onclick: () => go("/admin/finalize?id=" + t.id) }, `#${t.code} · ${t.name || "nomsiz"}`, h("span", { class: "mu" }, "›"))) : empty("Faol test yo'q", "list")))); return; }
  const f = await api(`/admin/tests/${q.id}/finalize-preview`); const s = f.summary; const unresolved = s.pending_review + s.processing;
  const note = h("textarea", { rows: 3, maxlength: 400, placeholder: "Tekshirilmagan skanlar nega qolgani (kamida 5 belgi)" });
  const ok = h("input", { type: "checkbox" });
  const btn = h("button", { class: "btn danger", disabled: true }, "Yakunlash");
  const upd = () => { btn.disabled = unresolved ? !(ok.checked && note.value.trim().length >= 5) : false; };
  note.addEventListener("input", upd); ok.addEventListener("change", upd); upd();
  btn.onclick = async () => {
    if (!(await confirmBox("Testni yakunlash", "Yakunlangach natijalar qulflanadi (faqat audit bilan correction mumkin). Reyting va Excel/PDF yaratiladi.", "Yakunlash", true))) return;
    btn.disabled = true;
    try { const r = await api(`/admin/tests/${f.test.id}/finalize`, { method: "POST", body: { force: !!unresolved, note: note.value.trim() } }); toast("Test yakunlandi", "ok"); go("/admin/results?id=" + f.test.id); }
    catch (e) { toast(e.message, "er"); btn.disabled = false; }
  };
  v.append(h("h1", null, `Yakunlash: #${f.test.code}`), h("div", { class: "grid2" }, [["Skanerlangan natijalar", s.results], ["Tasdiqlangan", s.confirmed + s.accepted], ["Review kutmoqda", s.pending_review], ["Navbatda", s.processing], ["Rad etilgan", s.rejected], ["Xatolik", s.failed]].map(([l, n]) => h("div", { class: "stat" }, h("b", null, n), h("span", null, l)))),
    unresolved ? h("div", { class: "card", style: "margin-top:12px;border-color:var(--wa)" }, h("h3", null, `⚠️ ${unresolved} ta skan tekshirilmagan`), h("button", { class: "btn ghost", onclick: () => go("/admin/review") }, "Avval tekshirish"), h("label", null, "Majburan yakunlash sababi"), note,
      h("label", { class: "row", style: "color:var(--tx)" }, ok, "Tekshirilmagan skanlar bilan yakunlashni tushunaman")) : h("p", { class: "mu" }, "Hamma skanlar tekshirilgan. Yakunlashga tayyor."),
    h("div", { style: "height:12px" }), btn);
}, true);

route("/admin/results", async (v, p, q) => {
  if (!q.id) { const l = await api("/admin/tests?size=100"); v.append(h("h1", null, "Natijalar"), h("div", { class: "card" }, h("div", { class: "list" }, l.items.map((t) => h("div", { class: "item", onclick: () => go("/admin/results?id=" + t.id) }, `#${t.code} · ${t.name || "nomsiz"}`, pill(t.status)))))); return; }
  const r = await api(`/admin/tests/${q.id}/results`); const t = r.test, st = r.stats;
  const rows = r.items.map((x) => h("tr", { onclick: () => correctModal(t, x) }, h("td", null, x.rank), h("td", null, x.student_name, h("div", { class: "mu sm" }, x.student_code)), h("td", null, x.correct), h("td", null, x.incorrect), h("td", null, x.blank), h("td", null, x.uncertain + x.multiple), h("td", null, pct(x.percent))));
  v.append(h("div", { class: "row sp" }, h("h1", { style: "margin:0" }, `Test #${t.code}`), pill(t.status)), h("div", { class: "grid3", style: "margin-top:10px" }, [["Qatnashchi", st.count], ["Eng yuqori", st.max], ["O'rtacha", st.avg], ["Eng past", st.min], ["Review", r.summary.pending_review], ["Navbatda", r.summary.processing]].map(([l, n]) => h("div", { class: "stat" }, h("b", null, n), h("span", null, l)))),
    h("h2", null, t.status === "FINALIZED" ? "Reyting" : "Vaqtinchalik reyting"), h("div", { class: "card scroll-x" }, r.items.length ? h("table", { class: "tbl" }, h("thead", null, h("tr", null, ["O'rin", "O'quvchi", "To'g'ri", "Xato", "Bo'sh", "Noaniq", "Foiz"].map((x) => h("th", null, x)))), h("tbody", null, rows)) : empty("Natijalar yo'q", "chart")),
    t.status === "FINALIZED" ? h("p", { class: "mu sm" }, "Qatorni bossangiz audit bilan tuzatish (correction) oynasi ochiladi.") : null,
    h("div", { class: "grid2" }, h("button", { class: "btn", onclick: async () => { try { const e = await api(`/admin/tests/${t.id}/export`, { method: "POST" }); toast("Fayllar yaratildi", "ok"); go("/admin/files?id=" + t.id); } catch (er) { toast(er.message, "er"); } } }, "Excel/CSV/PDF yaratish"),
      h("button", { class: "btn ghost", onclick: async () => { try { const e = await api(`/admin/tests/${t.id}/send-telegram`, { method: "POST" }); toast("Telegramga yuborildi", "ok"); } catch (er) { toast(er.message, "er"); } } }, "Telegramga yuborish")));
}, true);
async function correctModal(t, x) {
  if (t.status !== "FINALIZED") return;
  await modal((box, close) => {
    const q = h("input", { type: "number", min: 1, max: t.n_questions, placeholder: `Savol raqami (1–${t.n_questions})` });
    const a = h("select", null, ["A", "B", "C", "D", "BLANK"].map((o) => h("option", { value: o }, o === "BLANK" ? "Bo'sh" : o)));
    const n = h("textarea", { rows: 2, maxlength: 400, placeholder: "Tuzatish sababi (majburiy)" });
    box.append(h("h3", null, `Correction: ${x.student_name}`), h("p", { class: "mu sm" }, "Yakunlangan test natijasi faqat audit bilan o'zgaradi."), h("label", null, "Savol"), q, h("label", null, "Yangi javob"), a, h("label", null, "Sabab"), n,
      h("div", { class: "grid2", style: "margin-top:12px" }, h("button", { class: "btn ghost", onclick: () => close() }, "Yopish"), h("button", { class: "btn", onclick: async () => {
        try { await api(`/admin/results/${x.id}/correct`, { method: "POST", body: { question: +q.value, answer: a.value, note: n.value.trim() } }); toast("Tuzatildi", "ok"); close(); render(); } catch (e) { toast(e.message, "er"); } } }, "Saqlash")));
  });
}

async function downloadBlob(path, filename) {
  try { const r = await api(path, { raw: true }); const b = await r.blob(); const u = URL.createObjectURL(b); const a = h("a", { href: u, download: filename }); document.body.append(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(u), 15000); }
  catch (e) { toast(e.message, "er"); }
}
route("/admin/files", async (v, p, q) => {
  const r = await api("/admin/files?size=60" + (q.id ? "&test_id=" + q.id : ""));
  v.append(h("h1", null, "Eksport fayllari"), h("div", { class: "card" }, h("div", { class: "list" }, r.items.length ? r.items.map((f) => h("div", { class: "item", onclick: () => downloadBlob(`/admin/files/${f.id}/download`, f.filename) },
    h("div", null, h("b", null, f.kind.toUpperCase()), ` · Test #${f.test_code}`, h("div", { class: "mu sm" }, `${f.filename} · ${Math.round(f.size / 1024)} KB · ${fdate(f.created_at)}`)), h("span", null, "⬇"))) : empty("Fayllar yo'q. Testni yakunlang yoki natijalardan yarating.", "inbox"))));
}, true);

route("/admin/students", async (v) => {
  const list = h("div", { class: "list" }); const q = h("input", { placeholder: "Qidirish: ism, ID yoki telefon" });
  async function load() { const r = await api("/admin/students?q=" + encodeURIComponent(q.value) + "&size=50"); list.replaceChildren(...(r.items.length ? r.items.map((s) => h("div", { class: "item", onclick: () => studentModal(s, load) }, h("div", null, h("b", null, (s.is_active ? "" : "🚫 ") + s.full_name), h("div", { class: "mu sm" }, s.phone || "")), h("code", null, s.student_code))) : [empty("Topilmadi", "user")])); }
  let t; q.addEventListener("input", () => { clearTimeout(t); t = setTimeout(load, 300); });
  v.append(h("h1", null, "O'quvchilar"), q, h("div", { style: "height:10px" }), h("button", { class: "btn ghost", onclick: () => studentModal(null, load) }, "+ O'quvchi qo'shish"),
    h("div", { class: "card", style: "margin-top:12px" }, list)); await load();
}, true);
async function studentModal(s, reload) {
  const n = (App.me && App.me.id_digits) || 4;
  await modal((box, close) => {
    const code = h("input", { class: "codein", inputmode: "numeric", maxlength: n, placeholder: "0".repeat(n), value: s ? s.student_code : "" });
    const msg = h("div", { class: "sm", style: "min-height:18px;text-align:center" });
    const name = h("input", { maxlength: 120, placeholder: "Abdullaxo'ja Bahodirov", value: s ? s.full_name : "" });
    const ph = h("input", { maxlength: 24, placeholder: "+998 90 123 45 67 (ixtiyoriy)", value: s && s.phone ? s.phone : "" });
    let timer; code.addEventListener("input", () => { code.value = code.value.replace(/\D/g, "").slice(0, n); msg.textContent = ""; clearTimeout(timer);
      if (code.value.length === n && !(s && s.student_code === code.value)) timer = setTimeout(async () => { try { const r = await api("/admin/students/check-code/" + code.value); msg.textContent = r.available ? "✅ ID bo'sh" : "❌ " + (r.holder ? "Band: " + r.holder : r.message); msg.style.color = r.available ? "var(--ok)" : "var(--er)"; } catch (e) { } }, 350); });
    const save = async () => { try {
      if (s) { const body = { full_name: name.value }; if (code.value !== s.student_code) body.student_code = code.value; if (ph.value.trim()) body.phone = ph.value; else body.clear_phone = true; await api("/admin/students/" + s.id, { method: "PATCH", body }); }
      else { const r = await api("/admin/students", { method: "POST", body: { full_name: name.value, student_code: code.value, phone: ph.value || null } }); toast("ID: " + r.student_code, "ok"); }
      close(); reload(); } catch (e) { toast(e.message, "er"); } };
    const toggle = s ? h("button", { class: "btn ghost", style: "margin-top:10px", onclick: async () => { try { await api("/admin/students/" + s.id, { method: "PATCH", body: { is_active: !s.is_active } }); close(); reload(); } catch (e) { toast(e.message, "er"); } } }, s.is_active ? "🚫 Faolsizlantirish" : "✅ Faollashtirish") : null;
    box.append(h("h3", null, s ? "O'quvchini tahrirlash" : "Yangi o'quvchi"), h("label", null, `O'quvchi ID (${n} xonali) — titulga shu raqam bo'yaladi`), code, msg, h("label", null, "Ism-familiya"), name, h("label", null, "Telefon"), ph,
      h("button", { class: "btn", style: "margin-top:12px", onclick: save }, "Saqlash"), toggle, h("button", { class: "btn ghost", style: "margin-top:10px", onclick: () => close() }, "Yopish"));
  });
}
route("/admin/admins", async (v) => {
  const r = await api("/admin/admins"); const list = h("div", { class: "list" });
  r.items.forEach((a) => list.append(h("div", { class: "item" }, h("div", null, h("b", null, (a.is_owner ? "👑 " : "👮 ") + (a.name || "Ismi noma'lum")), h("div", { class: "mu sm" }, (a.username ? "@" + a.username + " · " : "") + a.telegram_id)),
    r.can_remove && !a.is_owner ? h("button", { class: "btn sm danger inline", onclick: async () => { if (await confirmBox("Adminni o'chirish", String(a.telegram_id) + " adminlikdan olib tashlanadi.", "O'chirish", true)) { try { await api("/admin/admins/" + a.telegram_id, { method: "DELETE" }); render(); } catch (e) { toast(e.message, "er"); } } } }, "O'chirish") : null)));
  const id = h("input", { inputmode: "numeric", maxlength: 15, placeholder: "Telegram ID (masalan 123456789)" });
  v.append(h("h1", null, "Adminlar"), h("div", { class: "card" }, list), h("h2", null, "Yangi admin qo'shish"),
    h("div", { class: "card" }, h("label", null, "Telegram ID"), id, h("p", { class: "mu sm" }, "Foydalanuvchi botda /id yuborsa, o'z ID sini ko'radi. Adminni faqat egalar o'chira oladi."),
      h("button", { class: "btn", onclick: async () => { if (!/^\d+$/.test(id.value.trim())) { toast("ID faqat raqamlardan iborat", "er"); return; }
        if (!(await confirmBox("Admin qo'shish", id.value.trim() + " ga to'liq admin huquqi beriladi.", "Qo'shish"))) return;
        try { await api("/admin/admins", { method: "POST", body: { telegram_id: +id.value.trim() } }); toast("Admin qo'shildi", "ok"); render(); } catch (e) { toast(e.message, "er"); } } }, "Admin qilish")));
}, true);

route("/admin/settings", async (v) => {
  const s = await api("/admin/settings"); const o = s.omr;
  const fields = [["mark_threshold", "Bo'yalgan chegarasi", 0.15, 0.8], ["empty_threshold", "Bo'sh chegarasi", 0.05, 0.4], ["dominance_ratio", "Ustunlik nisbati", 0.2, 0.9], ["min_confidence", "Min. ishonchlilik", 0.3, 0.9]];
  const inputs = fields.map(([k, l, mn, mx]) => { const val = h("b", null, o[k]); const r = h("input", { type: "range", min: mn, max: mx, step: 0.01, value: o[k] }); r.addEventListener("input", () => { val.textContent = r.value; }); r.dataset.k = k; return h("div", null, h("div", { class: "row sp" }, h("label", null, l), val), r); });
  v.append(h("h1", null, "Sozlamalar"), h("div", { class: "card" }, h("h3", null, "OMR chegaralari"), h("p", { class: "mu sm" }, "Real titul suratlari bilan kalibrlang (scripts/evaluate_omr.py). Noaniq holatlar avtomatik review'ga tushadi."), ...inputs),
    h("button", { class: "btn", onclick: async () => {
      const omr = {}; v.querySelectorAll("input[type=range]").forEach((r) => omr[r.dataset.k] = +r.value);
      try { await api("/admin/settings", { method: "PUT", body: { omr} }); toast("Saqlandi", "ok"); } catch (e) { toast(e.message, "er"); } } }, "Saqlash"));
}, true);

// ---------- Review ----------
route("/admin/review", async (v) => {
  const r = await api("/admin/scans?status=NEEDS_REVIEW&size=100");
  v.append(h("h1", null, "Tekshiruv navbati"), h("div", { class: "card" }, h("div", { class: "list" }, r.items.length ? r.items.map((s) => h("div", { class: "item", onclick: () => go("/admin/review/" + s.id) },
    h("div", null, h("b", null, s.student_name || `ID: ${s.read_student_code || "?"}`), h("div", { class: "mu sm" }, s.review_texts.join(" · ")), h("div", { class: "mu sm" }, fdate(s.created_at))), h("span", { class: "mu" }, "›"))) : empty("Tekshiriladigan skan yo'q 🎉", "inbox"))));
}, true);
route("/admin/review/:id", async (v, p) => {
  const s = await api("/admin/scans/" + p.id);
  if (s.status !== "NEEDS_REVIEW") { v.append(h("div", { class: "card" }, h("h3", null, "Holat: ", pill(s.status)), h("button", { class: "btn ghost", onclick: () => go("/admin/review") }, "Navbatga qaytish"))); return; }
  const overrides = {}; const flagged = s.answers.filter((a) => a.final_status === "UNCERTAIN" || a.final_status === "MULTIPLE_MARK");
  const code = h("input", { inputmode: "numeric", maxlength: 12, placeholder: "O'quvchi ID (4 xona)", value: s.student ? s.student.code : (s.read_student_code || "") });
  const info = h("div", { class: "card" }, h("h3", null, "Sabablar"), h("ul", null, s.review_texts.map((t) => h("li", null, t))),
    h("div", { class: "mu sm" }, `Tituldan o'qilgan ID: ${s.read_student_code || "o'qilmadi"} · Test: ${s.read_test_code || "?"} · OCR ism: ${s.name_ocr || "—"}`), s.student ? h("div", null, "O'quvchi: ", h("b", null, s.student.name)) : null,
    h("label", null, "O'quvchi ID ni belgilash/tuzatish"), code);
  const cards = flagged.map((a) => {
    const btns = {}; const mk = (val, label) => { const b = h("button", { class: "opt", style: "padding:9px 14px", onclick: () => { overrides[a.q] = val; Object.values(btns).forEach((x) => x.classList.remove("on")); b.classList.add("on"); } }, label); btns[val] = b; return b; };
    const opts = ["A", "B", "C", "D"].map((l) => mk(l, l)).concat([mk("BLANK", "Bo'sh")], a.final_status === "MULTIPLE_MARK" ? [mk("KEEP_MULTIPLE", "Ko'p belgi")] : []);
    return h("div", { class: "card" }, h("div", { class: "row sp" }, h("b", null, `${a.q}-savol`), h("span", { class: "pill wa" }, a.final_status === "MULTIPLE_MARK" ? "Ko'p belgi" : "Noaniq")),
      s.warped_available !== false ? h("img", { class: "rowcrop", alt: `${a.q}-savol`, src: "", "data-q": a.q }) : null, h("div", { class: "mu sm" }, "Doira to'ldirilishi: " + (a.fills || []).map((f, i) => "ABCD"[i] + " " + Math.round(f * 100) + "%").join(" · ")),
      h("div", { class: "seg", style: "margin-top:8px" }, opts));
  });
  v.append(h("button", { class: "btn sm ghost", onclick: () => go("/admin/review") }, "← Navbat"), h("h1", null, "Skanni ko'rib chiqish"), info, flagged.length ? h("h2", null, `Noaniq javoblar (${flagged.length})`) : null, ...cards,
    h("div", { class: "grid2" }, h("button", { class: "btn danger", onclick: async () => { const n = await promptBox("Skanni rad etish", "Sabab", 3); if (!n) return; try { await api(`/admin/scans/${s.id}/reject`, { method: "POST", body: { note: n } }); toast("Rad etildi", "ok"); go("/admin/review"); } catch (e) { toast(e.message, "er"); } } }, "Rad etish"),
      h("button", { class: "btn ok", onclick: async () => {
        const left = flagged.filter((a) => a.final_status === "UNCERTAIN" && !overrides[a.q]);
        if (left.length) { toast(`${left.length} ta noaniq javobni hal qiling`, "er"); return; }
        try { await api(`/admin/scans/${s.id}/confirm`, { method: "POST", body: { overrides, student_code: code.value.trim() || null, note: "" } }); toast("Tasdiqlandi", "ok"); go("/admin/review"); } catch (e) { toast(e.message, "er"); } } }, "Tasdiqlash")));
  // kesimlarni (autentifikatsiya bilan) yuklaymiz
  v.querySelectorAll("img[data-q]").forEach(async (img) => { try { const r = await api(`/admin/scans/${s.id}/crop/${img.dataset.q}`, { raw: true }); img.src = URL.createObjectURL(await r.blob()); } catch (e) { img.remove(); } });
}, true);
