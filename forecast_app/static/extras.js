// File: forecast_app/static/extras.js (v3) - bầu trời, số liệu trực tiếp ở phần mở đầu, điều hướng, mô phỏng kịch bản
(() => {
  const $ = (id) => document.getElementById(id);
  const LV = [
    { api: "Good", label: "Tốt", color: "--c-good", max: 12, advice: "Không khí tốt, hoạt động ngoài trời bình thường." },
    { api: "Moderate", label: "Trung bình", color: "--c-moderate", max: 35.4, advice: "Chấp nhận được. Người rất nhạy cảm nên cân nhắc giảm vận động mạnh kéo dài." },
    { api: "Unhealthy for Sensitive Groups", label: "Không tốt cho nhóm nhạy cảm", color: "--c-usg", max: 55.4, advice: "Người bệnh hô hấp, tim mạch, người lớn tuổi và trẻ em nên hạn chế vận động mạnh ngoài trời." },
    { api: "Unhealthy", label: "Không tốt", color: "--c-unhealthy", max: 150.4, advice: "Mọi người nên giảm vận động mạnh ngoài trời; nhóm nhạy cảm nên ở trong nhà." },
    { api: "Very Unhealthy", label: "Rất không tốt", color: "--c-very", max: 250.4, advice: "Hạn chế ra ngoài, đóng cửa sổ, đeo khẩu trang N95 khi cần di chuyển." },
    { api: "Hazardous", label: "Nguy hại", color: "--c-haz", max: Infinity, advice: "Ở trong nhà và đóng kín cửa." },
  ];
  const byApi = (a) => LV.find((l) => l.api === a) || LV[0];
  const num = (v, d = 1) => (v === null || v === undefined || Number.isNaN(v) ? "--" : Number(v).toFixed(d));
  const getJSON = async (url, opt) => {
    const r = await fetch(url, { cache: "no-store", ...opt });
    if (!r.ok) {
      let detail = "";
      try { detail = (await r.json()).detail; } catch (_) { /* không có nội dung */ }
      const e = new Error(typeof detail === "string" ? detail : `${r.status}`);
      e.status = r.status;
      throw e;
    }
    return r.json();
  };

  // ---------- thanh điều hướng: đánh dấu mục đang xem ----------
  const links = [...document.querySelectorAll(".subnav a")];
  if (links.length && "IntersectionObserver" in window) {
    const map = new Map(links.map((a) => [a.getAttribute("href").slice(1), a]));
    const io = new IntersectionObserver((entries) => {
      for (const en of entries) {
        if (!en.isIntersecting) continue;
        links.forEach((a) => a.classList.remove("on"));
        const a = map.get(en.target.id);
        if (a) a.classList.add("on");
      }
    }, { rootMargin: "-35% 0px -55% 0px" });
    map.forEach((_, id) => { const t = $(id); if (t) io.observe(t); });
  }
  const aboutLink = document.querySelector('.subnav a[href="#about"]');
  if (aboutLink) aboutLink.addEventListener("click", () => { const d = $("about"); if (d) d.open = true; });


  // ---------- bầu trời: mây che mặt trời nhiều hay ít tùy PM2.5 trung bình ----------
  const skyEl = $("sky");
  let hazeNow = 0;
  function updateSky(list) {
    if (!skyEl || !list.length) return;
    const mean = list.reduce((a, f) => a + f.predicted_pm25, 0) / list.length;
    const lv = LV.find((l) => mean <= l.max) || LV[LV.length - 1];
    hazeNow = Math.max(0, Math.min(1, mean / 150));
    skyEl.style.setProperty("--haze", hazeNow.toFixed(3));
    const cap = $("skyCap");
    if (cap) cap.textContent = `PM2.5 trung bình 12 trạm giờ tới: ${num(mean)} µg/m³ (${lv.label.toLowerCase()}). Càng nhiều bụi, mây càng dày và che mặt trời nhiều hơn.`;
  }

  // ---------- số liệu trực tiếp ở phần mở đầu ----------
  async function refreshLive() {
    const box = $("introLive");
    if (!box) return;
    try {
      const fc = await getJSON("/api/v1/forecasts/latest");
      const list = (fc.forecasts || []).filter((f) => typeof f.predicted_pm25 === "number");
      if (!list.length) { box.textContent = ""; return; }
      updateSky(list);
      const hi = list.reduce((a, b) => (b.predicted_pm25 > a.predicted_pm25 ? b : a));
      const lo = list.reduce((a, b) => (b.predicted_pm25 < a.predicted_pm25 ? b : a));
      const chip = (label, f) => {
        const c = document.createElement("span");
        c.className = "chip";
        c.style.setProperty("--dot", `var(${byApi(f.aqi_category).color})`);
        const dot = document.createElement("i");
        const b = document.createElement("b");
        b.textContent = `${f.station} ${num(f.predicted_pm25)} µg/m³`;
        c.append(dot, document.createTextNode(label + " "), b);
        return c;
      };
      const count = document.createElement("span");
      count.className = "chip";
      const cb = document.createElement("b");
      cb.textContent = `${list.length}/12`;
      count.append(cb, document.createTextNode(" trạm có dự báo"));
      const sel = $("stationSelect");
      const cur = list.find((f) => sel && f.station === sel.value) || list[0];
      const step = (label, value, api) => {
        const c = document.createElement("span");
        c.className = "chip";
        c.style.setProperty("--dot", `var(${byApi(api).color})`);
        const dot = document.createElement("i");
        const b = document.createElement("b");
        b.textContent = `${num(value)} µg/m³`;
        c.append(dot, document.createTextNode(label + " "), b);
        return c;
      };
      const path = [step(`${cur.station} · giờ tới`, cur.predicted_pm25, cur.aqi_category)];
      for (const o of cur.outlook || []) path.push(step(`+${o.horizon_hours} giờ`, o.predicted_pm25, o.aqi_category));
      if (!(cur.outlook || []).length) {
        const miss = document.createElement("span");
        miss.className = "chip";
        miss.textContent = "Chưa nạp mô hình 3 giờ và 6 giờ (cần artifacts/model_h3.joblib và model_h6.joblib)";
        path.push(miss);
      }
      const row = document.createElement("div");
      row.className = "intro-path";
      row.append(...path);
      box.replaceChildren(count, chip("Cao nhất giờ tới:", hi), chip("Thấp nhất:", lo), row);
    } catch (_) { /* trang chính đã có thông báo trạng thái */ }
  }
  refreshLive();
  setInterval(refreshLive, 15000);
  const stSel = $("stationSelect");
  if (stSel) stSel.addEventListener("change", refreshLive);

  // ---------- mô phỏng kịch bản ----------
  const form = $("scFields");
  if (!form) return;
  const state = { station: null, fields: [], base: {}, busy: false, timer: null, seq: 0 };
  const inputs = new Map(); // key -> {number, range, wrap, label}

  const stationSel = $("stationSelect");
  const msg = (text) => { $("scMsg").textContent = text || ""; };

  function build(fields) {
    form.replaceChildren();
    inputs.clear();
    for (const f of fields) {
      const wrap = document.createElement("div");
      wrap.className = "field";
      const top = document.createElement("div");
      top.className = "field-top";
      const label = document.createElement("b");
      label.textContent = f.label;
      const unit = document.createElement("span");
      unit.className = "unit";
      unit.textContent = f.unit;
      top.append(label, unit);
      const row = document.createElement("div");
      row.className = "field-input";
      const number = document.createElement("input");
      number.type = "number"; number.min = f.min; number.max = f.max; number.step = f.step;
      number.setAttribute("aria-label", `${f.label} (${f.unit})`);
      const range = document.createElement("input");
      range.type = "range"; range.min = f.min; range.max = f.max; range.step = f.step;
      range.setAttribute("aria-label", `Thanh trượt ${f.label}`);
      row.append(number, range);
      wrap.append(top, row);
      form.append(wrap);
      inputs.set(f.key, { number, range, wrap, meta: f });
      number.addEventListener("input", () => { if (number.value !== "") range.value = number.value; touch(f.key); });
      range.addEventListener("input", () => { number.value = range.value; touch(f.key); });
    }
  }

  const val = (key) => {
    const v = inputs.get(key).number.value;
    return v === "" ? null : Number(v);
  };
  const set = (key, v) => {
    const i = inputs.get(key);
    if (!i || v === null || v === undefined) return;
    const meta = i.meta;
    const clamped = Math.min(meta.max, Math.max(meta.min, v));
    const rounded = Math.round(clamped / meta.step) * meta.step;
    i.number.value = String(Number(rounded.toFixed(2)));
    i.range.value = i.number.value;
  };
  function touch(key) {
    const i = inputs.get(key);
    const base = state.base[key];
    const v = val(key);
    i.wrap.classList.toggle("changed", v !== null && base !== null && base !== undefined && Math.abs(v - base) > 1e-9);
    schedule();
  }
  const refreshChanged = () => inputs.forEach((_, k) => {
    const i = inputs.get(k); const base = state.base[k]; const v = val(k);
    i.wrap.classList.toggle("changed", v !== null && base !== null && base !== undefined && Math.abs(v - base) > 1e-9);
  });

  function schedule() { clearTimeout(state.timer); state.timer = setTimeout(run, 400); }

  async function loadStation() {
    const st = stationSel ? stationSel.value : null;
    if (!st) { msg("Đang chờ danh sách trạm..."); return; }
    state.station = st;
    $("scStation").textContent = st;
    try {
      const d = await getJSON(`/api/v1/scenario/${encodeURIComponent(st)}`);
      if (!state.fields.length) { state.fields = d.fields; build(d.fields); }
      state.base = d.values;
      for (const [k, v] of Object.entries(d.values)) {
        const i = inputs.get(k);
        if (!i) continue;
        if (v === null) { i.number.value = ""; } else { set(k, v); }
      }
      refreshChanged();
      msg("");
      run();
    } catch (e) {
      msg(e.status === 404 ? "Trạm này chưa có dữ liệu." : "Chưa lấy được số đo hiện tại, hãy thử lại sau ít giây.");
    }
  }

  function row(label, a, b) {
    const tr = document.createElement("tr");
    for (const t of [label, a, b]) { const td = document.createElement("td"); td.textContent = t; tr.append(td); }
    return tr;
  }

  function show(d) {
    const s = d.scenario; const b = d.base;
    const lv = byApi(s.aqi_category);
    const box = $("scResult");
    box.style.setProperty("--cat", `var(${lv.color})`);
    $("scValue").textContent = num(s.predicted_pm25_t1);
    $("scCat").textContent = lv.label;
    const delta = d.delta_pm25_t1;
    const dEl = $("scDelta");
    if (Math.abs(delta) < 0.05) { dEl.textContent = "Không khác dự báo gốc (giữ nguyên số đo hiện tại)."; }
    else {
      const bEl = document.createElement("b");
      bEl.className = delta > 0 ? "up" : "down";
      bEl.textContent = `${delta > 0 ? "+" : ""}${num(delta)} µg/m³`;
      dEl.replaceChildren(bEl, document.createTextNode(` so với dự báo gốc ${num(b.predicted_pm25_t1)}`));
    }
    const tb = $("scTable");
    const rows = [row("Giờ tới", num(b.predicted_pm25_t1), num(s.predicted_pm25_t1))];
    for (const o of s.outlook || []) {
      const bo = (b.outlook || []).find((x) => x.horizon_hours === o.horizon_hours);
      rows.push(row(`Sau ${o.horizon_hours} giờ`, bo ? num(bo.predicted_pm25) : "--", num(o.predicted_pm25)));
    }
    tb.replaceChildren(...rows);
    $("scAdvice").textContent = lv.advice;
    $("scEmpty").hidden = true;
    $("scResultBody").hidden = false;
  }

  async function run() {
    if (!state.station || !inputs.size) return;
    const values = {};
    for (const k of inputs.keys()) { const v = val(k); if (v !== null && !Number.isNaN(v)) values[k] = v; }
    if (!Object.keys(values).length) return;
    const mine = ++state.seq;
    box_busy(true);
    try {
      const d = await getJSON("/api/v1/scenario", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ station: state.station, values }),
      });
      if (mine !== state.seq) return; // đã có yêu cầu mới hơn
      msg(""); show(d);
    } catch (e) {
      if (mine !== state.seq) return;
      msg(e.status === 425 ? "Trạm đang thu thập dữ liệu, chưa mô phỏng được." : e.status === 422 ? `Giá trị chưa hợp lệ: ${e.message}` : "Chưa mô phỏng được, hãy thử lại.");
    } finally { if (mine === state.seq) box_busy(false); }
  }
  const box_busy = (on) => $("scResult").classList.toggle("sc-busy", on);

  // các kịch bản nhanh: đổi theo số đo hiện tại của trạm
  const PRESETS = {
    wind: () => set("wind_speed", (state.base.wind_speed ?? 1) + 3),
    no2: () => set("no2", (state.base.no2 ?? 40) * 0.7),
    cold: () => { set("temperature", (state.base.temperature ?? 10) - 5); set("dew_point", (state.base.dew_point ?? 0) - 5); },
    rain: () => set("rain", Math.max(2, state.base.rain ?? 0)),
    pm10: () => set("pm10", (state.base.pm10 ?? 80) * 1.3),
  };
  document.querySelectorAll("[data-preset]").forEach((b) => b.addEventListener("click", () => {
    const fn = PRESETS[b.dataset.preset];
    if (fn) { fn(); refreshChanged(); run(); }
  }));
  $("scRun").addEventListener("click", run);
  $("scReset").addEventListener("click", () => {
    for (const [k, v] of Object.entries(state.base)) { const i = inputs.get(k); if (!i) continue; if (v === null) i.number.value = ""; else set(k, v); }
    refreshChanged(); run();
  });

  if (stationSel) {
    stationSel.addEventListener("change", loadStation);
    // danh sách trạm do dashboard.js điền sau khi có dữ liệu
    let tries = 0;
    const wait = setInterval(() => {
      if (stationSel.value || ++tries > 60) { clearInterval(wait); loadStation(); }
    }, 500);
  }
})();
