"use strict";
const HINTS = {
  NO_SHEET: "Titulni ramkaga joylang — 4 ta burchak belgisi ko'rinsin", CROPPED: "Titul chetdan kesilib qolgan — telefonni uzoqroq tuting",
  WRONG_SHEET: "Bu titul varag'i emas", TOO_DARK: "Yorug'lik yetarli emas", TOO_BRIGHT: "Juda yorqin yoki yaltiroq — burchakni o'zgartiring",
  TOO_FAR: "Yaqinroq keling", BLURRY: "Rasm xira — telefonni qimirlatmay tuting", TILTED: "Titulni to'g'riroq tuting"
};
const INVALID_TEXT = {
  NO_SHEET: "Titul va uning 4 ta qora burchak belgisi to'liq ko'rinmadi.", CROPPED: "Titulning chetlari kesilib qolgan.",
  LOW_RESOLUTION: "Rasm sifati juda past (o'lchami kichik).", TOO_DARK: "Rasm juda qorong'i.", OVEREXPOSED: "Rasm haddan tashqari yorqin.",
  TILTED: "Titul juda qiyshiq olingan.", BLURRY_OR_MISALIGNED: "Rasm xira yoki titul noto'g'ri joylashgan.", ADMIN_REJECTED: "Admin tomonidan rad etildi."
};

function resultCard(r) {
  const body = [
    h("div", { class: "card hero c" },
      h("div", { class: "mu sm" }, `Test #${r.test_code}${r.test_name ? " · " + r.test_name : ""}`),
      h("h2", { style: "margin:4px 0 8px" }, r.student_name), h("div", { class: "mu sm" }, `O'quvchi ID: ${r.student_code}`),
      h("div", { class: "ring", style: `--p:${Math.min(100, r.percent)}%` }, h("div", null, h("div", null, h("b", null, r.correct), h("span", null, ` / ${r.total}`), h("br"), h("span", null, pct(r.percent))))),
      r.rank ? h("span", { class: "pill in" }, `🏆 ${r.rank}-o'rin`) : null),
    h("div", { class: "grid2" },
      h("div", { class: "stat" }, h("b", { style: "color:var(--ok)" }, r.correct), h("span", null, "To'g'ri")),
      h("div", { class: "stat" }, h("b", { style: "color:var(--er)" }, r.incorrect), h("span", null, "Noto'g'ri")),
      h("div", { class: "stat" }, h("b", null, r.blank), h("span", null, "Bo'sh")),
      h("div", { class: "stat" }, h("b", { style: "color:var(--wa)" }, r.multiple + r.uncertain), h("span", null, "Noaniq / ko'p belgi"))),
    h("h2", null, "Javoblar jadvali"),
    h("div", { class: "ans" }, r.table.map((x) => h("div", { class: "q " + x.result }, h("span", null, x.q), h("b", null, x.status === "ANSWERED" ? x.answer : x.status === "BLANK" ? "—" : "?"),
      r.key_visible && x.result !== "correct" ? h("span", { class: "sm", style: "color:var(--ok)" }, x.correct) : null))),
    h("p", { class: "mu sm" }, r.key_visible ? "Yashil: to'g'ri. Qizil katak ostidagi harf — to'g'ri javob." : "To'g'ri javoblar test yakunlangandan so'ng ko'rsatiladi.")
  ];
  return h("div", null, ...body);
}

// ---------- Skaner oqimi (o'quvchi va admin uchun umumiy) ----------
function scanFlow(view, opts) {
  const admin = !!opts.admin;
  const st = { code: "", test: null, stream: null, timer: null, busy: false, blob: null, idem: null, poll: null };
  const stopCam = () => { if (st.timer) clearInterval(st.timer); st.timer = null; if (st.stream) st.stream.getTracks().forEach((t) => t.stop()); st.stream = null; if (st.poll) clearTimeout(st.poll); st.poll = null; };
  App.cleanup = stopCam;
  const show = (...n) => { stopCam(); view.replaceChildren(...n); };

  function stepCode() {
    const inp = h("input", { class: "codein", inputmode: "numeric", maxlength: 4, placeholder: "0000", autocomplete: "off", value: st.code });
    const msg = h("div", { class: "mu sm c", style: "min-height:20px" });
    const go1 = h("button", { class: "btn", disabled: true }, "Davom etish");
    inp.addEventListener("input", () => { inp.value = inp.value.replace(/\D/g, "").slice(0, 4); go1.disabled = inp.value.length !== 4; msg.textContent = ""; });
    go1.onclick = async () => {
      go1.disabled = true; msg.textContent = "Tekshirilmoqda…";
      try { const t = await api("/tests/lookup/" + inp.value); st.code = inp.value; st.test = t;
        stepCamera(); }
      catch (e) { msg.textContent = e.message; msg.style.color = "var(--er)"; go1.disabled = false; }
    };
    show(h("h1", null, "O'quvchilarni skanerlash"), h("div", { class: "card" }, h("label", null, "4 xonali test ID"), inp, msg), go1);
    setTimeout(() => inp.focus(), 100);
  }

  async function stepCamera() {
    const video = h("video", { playsinline: true, autoplay: true, muted: true });
    const ov = h("canvas"); const hint = h("div", { class: "hint" }, "Kamera ochilmoqda…");
    const shutter = h("button", { class: "shutter pulse", disabled: true, "aria-label": "Suratga olish" });
    const file = h("input", { type: "file", accept: "image/*", hidden: true });
    file.addEventListener("change", () => { if (file.files[0]) { st.blob = file.files[0]; st.idem = null; stepReview(); } });
    show(h("div", { class: "row sp" }, h("h3", { style: "margin:0" }, `Test #${st.code}${st.test && st.test.name ? " · " + st.test.name : ""}`), h("button", { class: "btn sm ghost", onclick: stepCode }, "ID ni o'zgartirish")),
      h("div", { class: "camera", style: "margin-top:10px" }, video, ov, hint), h("div", { style: "height:14px" }), shutter,
      h("div", { style: "height:12px" }), h("button", { class: "btn ghost", onclick: () => file.click() }, "📷 Telefon kamerasi / 🖼 Galereya (eng aniq)"), file);
    try {
      st.stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: { ideal: "environment" }, width: { ideal: 4096 }, height: { ideal: 3072 } }, audio: false });
      video.srcObject = st.stream; await video.play();
    } catch (e) { hint.textContent = "Kameraga ruxsat berilmadi. Galereyadan rasm tanlang."; return; }
    const cv = document.createElement("canvas");
    function draw(res) {
      const cw = ov.clientWidth, ch = ov.clientHeight; ov.width = cw; ov.height = ch; const c = ov.getContext("2d"); c.clearRect(0, 0, cw, ch);
      if (res.quad) {
        const vw = video.videoWidth, vh = video.videoHeight, s = Math.max(cw / vw, ch / vh), ox = (cw - vw * s) / 2, oy = (ch - vh * s) / 2;
        c.beginPath(); res.quad.forEach((p, i) => { const x = p[0] * vw * s + ox, y = p[1] * vh * s + oy; i ? c.lineTo(x, y) : c.moveTo(x, y); }); c.closePath();
        c.lineWidth = 4; c.strokeStyle = res.ready ? "#34d399" : "#fbbf24"; c.stroke(); c.fillStyle = res.ready ? "#34d39922" : "#fbbf2418"; c.fill();
      }
      hint.className = "hint" + (res.ready ? " ready" : "");
      hint.textContent = res.ready ? "✅ Tayyor — suratga oling" : (res.hints.map((k) => HINTS[k] || k)[0] || "Titulni ramkaga joylang");
      shutter.disabled = !res.ready;
    }
    async function tick() {
      if (!st.stream || st.busy || !video.videoWidth) return; st.busy = true;
      try {
        cv.width = 640; cv.height = Math.round(640 * video.videoHeight / video.videoWidth); cv.getContext("2d").drawImage(video, 0, 0, cv.width, cv.height);
        const blob = await new Promise((r) => cv.toBlob(r, "image/jpeg", 0.7)); const fd = new FormData(); fd.append("file", blob, "f.jpg");
        draw(await api("/scan/preview", { method: "POST", form: fd }));
      } catch (e) { if (e.status === 429) hint.textContent = "Biroz kuting…"; } finally { st.busy = false; }
    }
    st.timer = setInterval(tick, 900);
    shutter.onclick = async () => {
      if (shutter.disabled) return;
      let blob = null;
      // 1) To'liq o'lchamli foto (video kadridan ancha katta bo'ladi)
      try {
        const track = st.stream && st.stream.getVideoTracks()[0];
        if (track && "ImageCapture" in window) {
          const ic = new ImageCapture(track);
          const caps = ic.getPhotoCapabilities ? await ic.getPhotoCapabilities().catch(() => null) : null;
          const opt = caps && caps.imageWidth && caps.imageHeight ? { imageWidth: caps.imageWidth.max, imageHeight: caps.imageHeight.max } : undefined;
          blob = await ic.takePhoto(opt);
        }
      } catch (e) { blob = null; }
      // 2) Zaxira: video kadri
      if (!blob) {
        const c = document.createElement("canvas"); c.width = video.videoWidth; c.height = video.videoHeight; c.getContext("2d").drawImage(video, 0, 0);
        blob = await new Promise((r) => c.toBlob(r, "image/jpeg", 0.95));
      }
      st.blob = blob; st.idem = null; stepReview();
    };
  }

  function stepReview() {
    const url = URL.createObjectURL(st.blob);
    show(h("h1", null, "Rasmni tekshiring"), h("img", { src: url, class: "rowcrop", style: "max-height:60vh;object-fit:contain;background:#000" }),
      h("p", { class: "mu sm" }, "Titul to'liq, 4 ta burchak belgisi ko'rinadigan va aniq bo'lishi kerak."),
      h("div", { class: "grid2" }, h("button", { class: "btn ghost", onclick: stepCamera }, "Qayta olish"), h("button", { class: "btn", onclick: upload }, "Yuborish")));
  }

  async function upload() {
    show(spinner(), h("p", { class: "c mu" }, "Rasm yuborilmoqda…"));
    if (!st.idem) st.idem = (window.crypto && crypto.randomUUID) ? crypto.randomUUID() : String(Date.now()) + Math.random();
    const fd = new FormData(); fd.append("test_code", st.code); fd.append("file", st.blob, "scan.jpg");
    try { const r = await api("/scans", { method: "POST", form: fd, headers: { "Idempotency-Key": st.idem } }); poll(r.scan_id, Date.now()); }
    catch (e) { show(h("div", { class: "card c" }, h("h3", null, "Yuborib bo'lmadi"), h("p", { class: "mu" }, e.message), h("button", { class: "btn", onclick: stepReview }, "Qayta urinish"))); }
  }

  async function poll(id, t0) {
    show(spinner(), h("p", { class: "c" }, "Titul tekshirilmoqda…"), h("p", { class: "c mu sm" }, "Odatda bir necha soniya, band vaqtda biroz ko'proq."));
    const step = async () => {
      try {
        const s = await api("/scans/" + id);
        if (s.status === "QUEUED" || s.status === "PROCESSING") {
          if (Date.now() - t0 > 180000) return show(h("div", { class: "card c" }, h("p", null, "Tekshiruv uzoq davom etmoqda. Natijani keyinroq «Natijalar» bo'limidan ko'ring.")));
          st.poll = setTimeout(step, 1500); App.cleanup = stopCam; return;
        }
        outcome(s);
      } catch (e) { st.poll = setTimeout(step, 3000); }
    };
    step();
  }

  function again() { return h("button", { class: "btn", onclick: stepCamera }, "Keyingi o'quvchi"); }
  function outcome(s) {
    if (s.status === "ACCEPTED" || s.status === "CONFIRMED") {
      toast("Natija tayyor", "ok");
      return show(resultCard(s.result), again());
    }
    if (s.status === "NEEDS_REVIEW") {
      return show(h("div", { class: "card" }, h("h3", null, "⚠️ Natija avtomatik yakunlanmadi"), h("p", { class: "mu" }, "Sabab:"), h("ul", null, s.review_texts.map((t) => h("li", null, t))),
        h("p", { class: "mu sm" }, "Qayta skanerlashingiz yoki tekshiruvga qoldirishingiz mumkin. Noaniq javoblar avtomatik «noto'g'ri» hisoblanmaydi.")),
        admin ? h("button", { class: "btn ghost", onclick: () => go("/admin/review/" + s.id) }, "Hozir ko'rib chiqish") : null,
        h("div", { style: "height:10px" }), again(), h("div", { style: "height:10px" }), h("button", { class: "btn ghost", onclick: () => go(admin ? "/admin" : "/") }, admin ? "Keyin ko'raman" : "Admin tekshiruviga qoldirish"));
    }
    const reasons = (s.invalid_reasons || []).map((r) => INVALID_TEXT[r] || r);
    show(h("div", { class: "card" }, h("h3", null, "❌ Skanerlab bo'lmadi"), h("ul", null, reasons.map((t) => h("li", null, t))),
      h("p", { class: "mu sm" }, "Maslahat: yaxshi yoritilgan joyda, titulni tekis stol ustiga qo'yib, to'g'ri tepadan, 4 ta burchak belgisi bilan birga suratga oling.")), again());
  }
  stepCode();
}
