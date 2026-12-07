// File: forecast_app/static/dashboard.js
const REFRESH_MS = 5000;
const SVG_NS = "http://www.w3.org/2000/svg";
const $ = (id) => document.getElementById(id);

// Mức chất lượng không khí theo PM2.5 (khớp classify_pm25_aqi ở server)
const LEVELS = [
  { api: "Good", label: "Tốt", color: "--c-good",
    advice: "Không khí tốt. Mọi người có thể hoạt động ngoài trời bình thường." },
  { api: "Moderate", label: "Trung bình", color: "--c-moderate",
    advice: "Chấp nhận được. Người rất nhạy cảm với bụi mịn nên cân nhắc giảm vận động mạnh kéo dài ngoài trời." },
  { api: "Unhealthy for Sensitive Groups", label: "Không tốt cho nhóm nhạy cảm", short: "Nhạy cảm", color: "--c-usg",
    advice: "Người có bệnh hô hấp hoặc tim mạch, người lớn tuổi và trẻ em nên hạn chế vận động mạnh ngoài trời." },
  { api: "Unhealthy", label: "Không tốt", color: "--c-unhealthy",
    advice: "Mọi người nên giảm vận động mạnh ngoài trời. Nhóm nhạy cảm nên ở trong nhà, nếu phải ra ngoài thì đeo khẩu trang lọc bụi mịn (N95)." },
  { api: "Very Unhealthy", label: "Rất không tốt", short: "Rất không tốt", color: "--c-very",
    advice: "Hạn chế ra ngoài. Đóng cửa sổ, dùng máy lọc không khí nếu có, và đeo khẩu trang N95 khi cần di chuyển." },
  { api: "Hazardous", label: "Nguy hại", color: "--c-haz",
    advice: "Ở trong nhà và đóng kín cửa. Tránh mọi hoạt động ngoài trời." },
];
const EDGES = [0, 12, 35.4, 55.4, 150.4, 250.4, 350];
const levelByApi = (api) => LEVELS.find((l) => l.api === api) || null;
const levelOfValue = (v) => {
  for (let i = 0; i < 5; i++) if (v <= EDGES[i + 1]) return i;
  return 5;
};
function scalePos(v) {
  const x = Math.max(0, v);
  for (let i = 0; i < 6; i++) {
    if (x <= EDGES[i + 1]) return (i + (x - EDGES[i]) / (EDGES[i + 1] - EDGES[i])) / 6;
  }
  return 1;
}

const STATUS = {
  ready: ["Sẵn sàng", "pill-ready"],
  warming_up: ["Đang khởi động dữ liệu", "pill-wait"],
  no_data: ["Chưa có dữ liệu", "pill-wait"],
  disconnected: ["Mất kết nối simulator", "pill-bad"],
};

let station = null;
let modelInfo = null;
let lastErrors = null;
let busy = false;
let chartData = null;
let lastFc = null;
let lastOkAt = null;
let compareStation = "";
let sortMode = "name";
let levelFilter = "";

async function getJSON(url) {
  const resp = await fetch(url, { cache: "no-store" });
  if (!resp.ok) {
    const err = new Error(`${url} -> ${resp.status}`);
    err.status = resp.status;
    throw err;
  }
  return resp.json();
}

const isNum = (v) => typeof v === "number" && !Number.isNaN(v);
const fmt = (v, d = 1) => (isNum(v) ? v.toFixed(d) : "--");
const signed = (v, d = 1) => (isNum(v) ? (v > 0 ? "+" : v < 0 ? "−" : "") + Math.abs(v).toFixed(d) : "--");
const stamp = (iso) => iso.slice(5, 16).replace("T", " "); // 2014-04-11T10:00:00+08:00 -> 04-11 10:00
const cssVar = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (text !== undefined && text !== null) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}
function svg(tag, attrs = {}, parent = null) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  if (parent) parent.appendChild(node);
  return node;
}
const setRows = (tbody, rows) => tbody.replaceChildren(...rows);

// ---------- trạng thái ----------
function renderHealth(h) {
  const [text, cls] = STATUS[h.data_status] || [h.data_status, "pill-wait"];
  const pill = $("statusPill");
  pill.textContent = text;
  pill.className = `pill ${cls}`;

  const parts = [];
  if (h.source_session_id) parts.push(`session ${h.source_session_id.slice(0, 8)}`);
  if (h.last_sequence !== null && h.last_sequence !== undefined) parts.push(`seq ${h.last_sequence}`);
  parts.push(`${h.buffer_ready_stations}/${h.tracked_stations} trạm đủ dữ liệu`);
  $("statusMeta").replaceChildren(...parts.map((p) => el("span", p)));

  const banner = $("banner");
  let msg = "";
  if (!h.model_loaded) {
    msg = "Chưa nạp được model. Kiểm tra thư mục artifacts/ trên server.";
  } else if (h.data_status === "warming_up" || h.data_status === "no_data") {
    msg = "Đang thu thập quan trắc (mỗi trạm cần ít nhất 25 giờ dữ liệu để tạo đặc trưng). Dự báo sẽ tự xuất hiện.";
  } else if (h.data_status === "disconnected") {
    msg = `Chưa kết nối được simulator${h.last_error ? ": " + h.last_error : ""}. Dịch vụ trên Render có thể cần 30–60 giây để khởi động.`;
  } else if (h.last_error) {
    msg = `Cảnh báo lần lấy dữ liệu gần nhất: ${h.last_error}`;
  }
  banner.hidden = !msg;
  banner.textContent = msg;
}

// ---------- lưới trạm ----------
function syncStationOptions(fc) {
  const names = [...fc.forecasts.map((f) => f.station), ...Object.keys(fc.warming_up_stations || {})].sort();
  const select = $("stationSelect");
  const have = [...select.options].map((o) => o.value);
  if (names.length && (names.length !== have.length || names.some((n, i) => n !== have[i]))) {
    select.replaceChildren(...names.map((n) => el("option", n)));
    if (!station || !names.includes(station)) station = names[0];
    select.value = station;
  }
  if (compareStation === station) compareStation = "";

  // danh sách so sánh: mọi trạm trừ trạm đang chọn
  const cmp = $("compareSelect");
  const wanted = names.filter((n) => n !== station);
  const haveCmp = [...cmp.options].slice(1).map((o) => o.value);
  if (wanted.length !== haveCmp.length || wanted.some((n, i) => n !== haveCmp[i])) {
    const none = el("option", "Không so sánh");
    none.value = "";
    cmp.replaceChildren(none, ...wanted.map((n) => el("option", n)));
  }
  if (compareStation && !wanted.includes(compareStation)) compareStation = "";
  cmp.value = compareStation;
}

function renderTiles() {
  const fc = lastFc;
  if (!fc) return;
  const idxOf = (f) => LEVELS.indexOf(levelByApi(f.aqi_category));
  let items = fc.forecasts.slice();
  if (levelFilter !== "") items = items.filter((f) => idxOf(f) === Number(levelFilter));
  const pred = (f) => (isNum(f.predicted_pm25) ? f.predicted_pm25 : 0);
  const change = (f) => (isNum(f.predicted_pm25) && isNum(f.observed_pm25) ? Math.abs(f.predicted_pm25 - f.observed_pm25) : -1);
  const order = {
    name: (a, b) => a.station.localeCompare(b.station),
    high: (a, b) => pred(b) - pred(a),
    low: (a, b) => pred(a) - pred(b),
    change: (a, b) => change(b) - change(a),
  };
  items.sort(order[sortMode] || order.name);

  const tiles = items.map((f) => {
    const lv = levelByApi(f.aqi_category);
    const b = document.createElement("button");
    b.type = "button";
    b.className = "tile";
    b.dataset.station = f.station;
    b.setAttribute("aria-pressed", f.station === station ? "true" : "false");
    if (lv) b.style.setProperty("--cat", `var(${lv.color})`);
    b.append(
      el("span", f.station, "tile-name"),
      el("span", fmt(f.predicted_pm25), "tile-val"),
      el("span", lv ? lv.short || lv.label : f.aqi_category || "--", "tile-cat"),
      el("span", `Hiện tại ${fmt(f.observed_pm25)}`, "tile-obs"),
    );
    return b;
  });
  if (levelFilter === "") {
    for (const [name, progress] of Object.entries(fc.warming_up_stations || {})) {
      const d = el("div", null, "tile tile-wait");
      d.append(el("span", name, "tile-name"), el("span", "--", "tile-val"), el("span", `Đang thu thập ${progress}`, "tile-obs"));
      tiles.push(d);
    }
  }
  if (!tiles.length) tiles.push(el("p", "Hiện chưa có trạm nào ở mức này.", "tiles-empty"));
  $("stationGrid").replaceChildren(...tiles);
}

// ---------- khối chính ----------
function placeMarker(pin, tag, tagVal, value) {
  if (!isNum(value)) {
    pin.hidden = true;
    tag.hidden = true;
    return;
  }
  const pos = scalePos(value) * 100;
  pin.hidden = false;
  tag.hidden = false;
  pin.style.left = `${pos}%`;
  tag.style.left = `${Math.min(88, Math.max(12, pos))}%`;
  tagVal.textContent = fmt(value);
}

// ---------- dự báo xa hơn: 3 giờ, 6 giờ ----------
function renderOutlook(f) {
  const box = $("outlook");
  const list = f && Array.isArray(f.outlook) ? f.outlook : [];
  if (!list.length) { box.hidden = true; box.replaceChildren(); return; }
  const hm = (modelInfo && modelInfo.horizon_metrics) || {};
  box.replaceChildren(...list.map((o) => {
    const lv = levelByApi(o.aqi_category);
    const card = el("div", null, "oc");
    card.style.setProperty("--cat", lv ? `var(${lv.color})` : "var(--muted)");
    card.append(
      el("span", `Sau ${o.horizon_hours} giờ`, "oc-h"),
      el("strong", fmt(o.predicted_pm25), "oc-v"),
      el("span", lv ? lv.label : o.aqi_category, "oc-l"),
    );
    const h = hm[String(o.horizon_hours)];
    const mae = h && h.test && h.test.mae;
    if (isNum(mae)) card.append(el("span", `sai số TB ≈ ${fmt(mae, 1)}`, "oc-e"));
    return card;
  }));
  box.hidden = false;
}

function renderHero(fc, errors) {
  const f = fc.forecasts.find((x) => x.station === station) || null;
  const hero = $("hero");
  const lv = f ? levelByApi(f.aqi_category) : null;
  hero.style.setProperty("--cat", lv ? `var(${lv.color})` : "var(--muted)");

  $("predictedPm25").textContent = f ? fmt(f.predicted_pm25) : "--";
  $("observedPm25").textContent = f ? fmt(f.observed_pm25) : "--";
  $("obsTime").textContent = f ? `Quan trắc lúc ${stamp(f.observation_time)} (giờ Bắc Kinh)` : "";
  $("aqiCategory").textContent = f ? (lv ? lv.label : f.aqi_category) : "--";

  const chip = $("deltaChip");
  if (f && isNum(f.predicted_pm25) && isNum(f.observed_pm25)) {
    const d = f.predicted_pm25 - f.observed_pm25;
    chip.hidden = false;
    if (Math.abs(d) < 0.05) {
      chip.textContent = "Gần như không đổi so với hiện tại";
      chip.className = "delta";
    } else {
      chip.textContent = `${signed(d)} µg/m³ so với hiện tại`;
      chip.className = `delta ${d > 0 ? "delta-up" : "delta-down"}`;
    }
  } else {
    chip.hidden = true;
  }

  renderOutlook(f);

  const advice = $("advice");
  if (lv) {
    $("adviceText").textContent = lv.advice;
    advice.hidden = false;
  } else {
    advice.hidden = true;
  }

  placeMarker($("pinNow"), $("tagNow"), $("tagNowVal"), f ? f.observed_pm25 : null);
  placeMarker($("pinNext"), $("tagNext"), $("tagNextVal"), f ? f.predicted_pm25 : null);

  const sum = errors && errors.summary;
  const st = sum && sum.by_station && sum.by_station[station];
  const use = st && st.n ? st : sum && sum.overall;
  $("liveMae").textContent = use && use.n ? fmt(use.mae) : "--";
  $("liveMaeNote").textContent = use && use.n ? `${use.n} mẫu${st && st.n ? "" : ", cả 12 trạm"}` : "đang thu thập";
}

function renderGain(info) {
  const m = info && info.metrics;
  const a = m && m.test_overall && m.test_overall.mae;
  const b = m && m.test_baseline_lag1 && m.test_baseline_lag1.mae;
  if (isNum(a) && isNum(b) && b > 0) {
    $("gainValue").textContent = `${(((b - a) / b) * 100).toFixed(1)}%`;
    $("gainNote").textContent = `MAE ${fmt(a, 2)} so với ${fmt(b, 2)} của baseline (tập test)`;
  }
}

// ---------- biểu đồ SVG ----------
function buildChartData(history, forecast, pastRows, cmpHistory, cmpName) {
  const pts = history.points;
  const labels = pts.map((p) => stamp(p.source_datetime));
  const observed = pts.map((p) => (isNum(p.pm25) ? p.pm25 : null));
  const predMap = new Map(pastRows.map((r) => [stamp(r.forecast_time), r.predicted]));
  const past = labels.map((l) => (predMap.has(l) ? predMap.get(l) : null));
  const lastObsIdx = pts.length - 1;
  let ahead = null;
  if (forecast && pts.length && isNum(forecast.predicted_pm25)) {
    labels.push(stamp(forecast.forecast_time));
    observed.push(null);
    past.push(null);
    ahead = { from: lastObsIdx, fromVal: observed[lastObsIdx], to: labels.length - 1, toVal: forecast.predicted_pm25 };
  }
  let cmp = null;
  if (cmpHistory && cmpHistory.points) {
    const byLabel = new Map(cmpHistory.points.map((p) => [stamp(p.source_datetime), p.pm25]));
    cmp = labels.map((l) => (isNum(byLabel.get(l)) ? byLabel.get(l) : null));
  }
  return { labels, observed, past, ahead, cmp, cmpName };
}

function niceMax(maxVal) {
  const steps = [5, 10, 20, 25, 50, 100, 200];
  const target = Math.max(maxVal * 1.12, 40);
  const step = steps.find((s) => target / s <= 5) || 200;
  return { step, max: Math.ceil(target / step) * step };
}

function drawChart() {
  const host = $("chart");
  host.replaceChildren();
  const d = chartData;
  if (!d || !d.labels.length) {
    host.appendChild(el("p", "Chưa có dữ liệu để vẽ biểu đồ.", "empty"));
    return;
  }
  const W = Math.max(260, host.clientWidth);
  const H = Math.max(200, host.clientHeight);
  const narrow = W < 480;
  const m = { l: narrow ? 34 : 40, r: 14, t: 12, b: 28 };
  const pw = W - m.l - m.r;
  const ph = H - m.t - m.b;
  const n = d.labels.length;

  const vals = [...d.observed, ...d.past, ...(d.cmp || [])].filter(isNum);
  if (d.ahead) vals.push(d.ahead.toVal);
  const { step, max } = niceMax(Math.max(...vals, 0));
  const X = (i) => m.l + (n > 1 ? i / (n - 1) : 0.5) * pw;
  const Y = (v) => m.t + (1 - Math.min(v, max) / max) * ph;

  const s = svg("svg", { viewBox: `0 0 ${W} ${H}`, role: "img", "aria-label": "Biểu đồ PM2.5 quan trắc và dự báo của trạm đang chọn" });
  const obsColor = cssVar("--obs");
  const fcColor = cssVar("--fc");
  const muted = cssVar("--muted");
  const faint = cssVar("--faint");
  const bg = cssVar("--surface");

  // dải màu theo mức chất lượng không khí
  EDGES.slice(0, 6).forEach((lo, i) => {
    if (lo >= max) return;
    const hi = Math.min(EDGES[i + 1], max);
    const y1 = Y(hi);
    const y0 = Y(lo);
    const band = svg("rect", { x: m.l, y: y1, width: pw, height: y0 - y1, fill: cssVar(LEVELS[i].color), opacity: 0.1 }, s);
    band.setAttribute("rx", "2");
    if (y0 - y1 >= 15) {
      const t = svg("text", { x: m.l + 8, y: y1 + 12, "font-size": 10.5, fill: cssVar(LEVELS[i].color), opacity: 0.85 }, s);
      t.textContent = narrow && LEVELS[i].short ? LEVELS[i].short : LEVELS[i].short || LEVELS[i].label;
    }
    if (i > 0) svg("line", { x1: m.l, x2: m.l + pw, y1: y0, y2: y0, stroke: cssVar(LEVELS[i].color), "stroke-opacity": 0.3, "stroke-dasharray": "2 4" }, s);
  });

  // trục Y
  for (let v = 0; v <= max; v += step) {
    const y = Y(v);
    svg("line", { x1: m.l - 4, x2: m.l, y1: y, y2: y, stroke: faint }, s);
    const t = svg("text", { x: m.l - 8, y: y + 3.5, "text-anchor": "end", "font-size": 10.5, fill: muted }, s);
    t.textContent = String(v);
  }
  const yTitle = svg("text", { x: 0, y: 0, "font-size": 10.5, fill: muted, transform: `translate(11 ${m.t + ph / 2}) rotate(-90)`, "text-anchor": "middle" }, s);
  yTitle.textContent = "µg/m³";

  // trục X
  const ticks = narrow ? 3 : 6;
  for (let k = 0; k < ticks; k++) {
    const i = n > 1 ? Math.round((k / (ticks - 1)) * (n - 1)) : 0;
    const anchor = k === 0 ? "start" : k === ticks - 1 ? "end" : "middle";
    const t = svg("text", { x: X(i), y: H - 8, "text-anchor": anchor, "font-size": 10.5, fill: muted }, s);
    t.textContent = d.labels[i];
  }

  // vùng tô + đường quan trắc (ngắt ở chỗ thiếu dữ liệu)
  const defs = svg("defs", {}, s);
  const grad = svg("linearGradient", { id: "obsFill", x1: 0, y1: 0, x2: 0, y2: 1 }, defs);
  svg("stop", { offset: "0%", "stop-color": obsColor, "stop-opacity": 0.28 }, grad);
  svg("stop", { offset: "100%", "stop-color": obsColor, "stop-opacity": 0 }, grad);
  const runsOf = (arr) => {
    const out = [];
    let cur = [];
    arr.forEach((v, i) => {
      if (isNum(v)) cur.push(i);
      else if (cur.length) { out.push(cur); cur = []; }
    });
    if (cur.length) out.push(cur);
    return out;
  };
  // trạm so sánh vẽ trước để đường chính nằm trên
  if (d.cmp) {
    const cmpColor = cssVar("--cmp");
    for (const r of runsOf(d.cmp)) {
      if (r.length < 2) continue;
      const line = r.map((i, k) => `${k ? "L" : "M"}${X(i).toFixed(1)} ${Y(d.cmp[i]).toFixed(1)}`).join(" ");
      svg("path", { d: line, fill: "none", stroke: cmpColor, "stroke-width": 1.8, "stroke-linejoin": "round", "stroke-linecap": "round", opacity: 0.9 }, s);
    }
  }
  const runs = runsOf(d.observed);
  const baseY = Y(0);
  for (const r of runs) {
    const line = r.map((i, k) => `${k ? "L" : "M"}${X(i).toFixed(1)} ${Y(d.observed[i]).toFixed(1)}`).join(" ");
    if (r.length > 1) {
      svg("path", { d: `${line} L${X(r[r.length - 1]).toFixed(1)} ${baseY} L${X(r[0]).toFixed(1)} ${baseY} Z`, fill: "url(#obsFill)" }, s);
      svg("path", { d: line, fill: "none", stroke: obsColor, "stroke-width": 2.2, "stroke-linejoin": "round", "stroke-linecap": "round" }, s);
    } else {
      svg("circle", { cx: X(r[0]), cy: Y(d.observed[r[0]]), r: 2.5, fill: obsColor }, s);
    }
  }

  // dự báo các giờ trước: chấm rỗng + vạch nối tới số đo thật
  d.past.forEach((p, i) => {
    if (!isNum(p)) return;
    const o = d.observed[i];
    if (isNum(o)) svg("line", { x1: X(i), x2: X(i), y1: Y(p), y2: Y(o), stroke: fcColor, "stroke-opacity": 0.55, "stroke-width": 1.5 }, s);
    svg("circle", { cx: X(i), cy: Y(p), r: 3.6, fill: bg, stroke: fcColor, "stroke-width": 2 }, s);
  });

  // dự báo giờ tới
  if (d.ahead && isNum(d.ahead.fromVal)) {
    const a = d.ahead;
    svg("line", { x1: X(a.from), y1: Y(a.fromVal), x2: X(a.to), y2: Y(a.toVal), stroke: fcColor, "stroke-width": 2.2, "stroke-dasharray": "6 4", "stroke-linecap": "round" }, s);
  }
  if (d.ahead) {
    svg("circle", { cx: X(d.ahead.to), cy: Y(d.ahead.toVal), r: 9, fill: fcColor, opacity: 0.22 }, s);
    svg("circle", { cx: X(d.ahead.to), cy: Y(d.ahead.toVal), r: 4.5, fill: fcColor }, s);
  }

  // tương tác: đưa chuột hoặc chạm để xem số
  const guide = svg("line", { y1: m.t, y2: m.t + ph, stroke: muted, "stroke-opacity": 0.6, visibility: "hidden" }, s);
  const hit = svg("rect", { x: m.l, y: m.t, width: pw, height: ph, fill: "transparent" }, s);
  host.appendChild(s);
  const tip = el("div", null, "tip");
  tip.hidden = true;
  host.appendChild(tip);

  const show = (ev) => {
    const box = hit.getBoundingClientRect();
    const rel = (ev.clientX - box.left) / box.width;
    const i = Math.min(n - 1, Math.max(0, Math.round(rel * (n - 1))));
    const x = X(i);
    guide.setAttribute("x1", x);
    guide.setAttribute("x2", x);
    guide.setAttribute("visibility", "visible");
    const lines = [el("div", d.labels[i], "t")];
    const row = (k, v) => { const r = el("div"); r.append(`${k} `, el("b", v)); lines.push(r); };
    if (isNum(d.observed[i])) row("Quan trắc", fmt(d.observed[i]));
    if (d.cmp && isNum(d.cmp[i])) row(d.cmpName, fmt(d.cmp[i]));
    if (isNum(d.past[i])) {
      row("Dự báo trước đó", fmt(d.past[i]));
      if (isNum(d.observed[i])) row("Lệch", signed(d.observed[i] - d.past[i]));
    }
    if (d.ahead && i === d.ahead.to) row("Dự báo", fmt(d.ahead.toVal));
    if (lines.length === 1) lines.push(el("div", "Thiếu dữ liệu"));
    tip.replaceChildren(...lines);
    tip.hidden = false;
    const tw = tip.offsetWidth;
    tip.style.left = `${Math.min(W - tw - 4, Math.max(4, x + 12))}px`;
    tip.style.top = `${m.t + 6}px`;
  };
  hit.addEventListener("pointermove", show);
  hit.addEventListener("pointerdown", show);
  hit.addEventListener("pointerleave", () => { tip.hidden = true; guide.setAttribute("visibility", "hidden"); });
}

let resizeQueued = false;
new ResizeObserver(() => {
  if (resizeQueued) return;
  resizeQueued = true;
  requestAnimationFrame(() => { resizeQueued = false; drawChart(); });
}).observe($("chart"));

// ---------- mô hình & sai số ----------
function barGroup(title, rows) {
  const valid = rows.filter((r) => isNum(r.value));
  if (!valid.length) return null;
  const top = Math.max(...valid.map((r) => r.value)) || 1;
  const g = el("div", null, "bar-group");
  g.appendChild(el("h3", title));
  for (const r of valid) {
    const row = el("div", null, `bar-row${r.base ? " base" : ""}`);
    const track = el("div", null, "bar-track");
    const fill = el("div", null, "bar-fill");
    fill.style.width = `${Math.max(2, (r.value / top) * 100)}%`;
    track.appendChild(fill);
    row.append(el("span", r.label, "lbl"), track, el("span", fmt(r.value, 2), "val"));
    g.appendChild(row);
  }
  return g;
}

function renderModel(info, errors) {
  if (!info) return;
  const m = info.metrics || {};
  const t = m.test_overall || {};
  const b = m.test_baseline_lag1 || {};
  const o = errors && errors.summary && errors.summary.overall;
  const live = o && o.n ? o : null;

  const groups = [
    barGroup("MAE, càng thấp càng tốt", [
      { label: "Mô hình (test)", value: t.mae },
      { label: "Baseline (test)", value: b.mae, base: true },
      ...(live ? [
        { label: `Mô hình (realtime, ${live.n} mẫu)`, value: live.mae },
        { label: "Baseline (realtime)", value: live.baseline_mae, base: true },
      ] : []),
    ]),
    barGroup("RMSE, càng thấp càng tốt", [
      { label: "Mô hình (test)", value: t.rmse },
      { label: "Baseline (test)", value: b.rmse, base: true },
      ...(live ? [{ label: "Mô hình (realtime)", value: live.rmse }] : []),
    ]),
  ].filter(Boolean);

  if (isNum(t.r2)) {
    const r2 = el("p", null, "r2");
    r2.append("R² trên tập test: mô hình ", el("b", fmt(t.r2, 3)), isNum(b.r2) ? ", baseline " : "");
    if (isNum(b.r2)) r2.append(el("b", fmt(b.r2, 3)));
    groups.push(r2);
  }
  $("modelBars").replaceChildren(...groups);

  const bits = [m.best_model || info.model_name || "model", info.model_version];
  if (m.num_features) bits.push(`${m.num_features} đặc trưng`);
  if (m.train_rows) bits.push(`${m.train_rows.toLocaleString("vi-VN")} dòng train`);
  if (m.test_range) bits.push(`test ${m.test_range[0].slice(0, 10)} đến ${m.test_range[1].slice(0, 10)}`);
  $("modelMeta").replaceChildren(...bits.filter(Boolean).map((x) => el("span", x)));
}

function renderErrors(errors) {
  const by = (errors && errors.summary && errors.summary.by_station) || {};
  const names = Object.keys(by);
  if (!names.length) {
    const tr = document.createElement("tr");
    tr.append(el("td", "Chưa có mẫu nào, cần chờ vài giờ mô phỏng (vài chục giây)."), el("td", ""), el("td", ""), el("td", ""));
    setRows($("errorTable"), [tr]);
    return;
  }
  setRows($("errorTable"), names.map((n) => {
    const tr = document.createElement("tr");
    const bias = by[n].bias;
    tr.append(el("td", n), el("td", String(by[n].n)), el("td", fmt(by[n].mae)), el("td", signed(bias), isNum(bias) && Math.abs(bias) >= 0.05 ? (bias > 0 ? "pos" : "neg") : ""));
    return tr;
  }));
}

// ---------- vòng làm mới ----------
async function refresh() {
  if (busy) return;
  busy = true;
  try {
    const [health, fc, errors] = await Promise.allSettled([
      getJSON("/health"),
      getJSON("/api/v1/forecasts/latest"),
      getJSON(`/api/v1/errors?limit=96${station ? "&station=" + encodeURIComponent(station) : ""}`),
    ]);
    if (health.status === "fulfilled") renderHealth(health.value);
    else {
      $("statusPill").textContent = "Không gọi được API";
      $("statusPill").className = "pill pill-bad";
      if (fc.status !== "fulfilled") {
        const banner = $("banner");
        banner.hidden = false;
        banner.textContent = "Chưa kết nối được máy chủ. Nếu dịch vụ vừa được mở lại, thường mất 30–60 giây để khởi động, trang sẽ tự thử lại.";
      }
    }
    if (health.status === "fulfilled" && fc.status === "fulfilled") lastOkAt = Date.now();

    if (!modelInfo) {
      try { modelInfo = await getJSON("/api/v1/model"); } catch (_) { /* thử lại ở vòng sau */ }
    }
    lastErrors = errors.status === "fulfilled" ? errors.value : null;
    renderGain(modelInfo);
    renderModel(modelInfo, lastErrors);
    renderErrors(lastErrors);

    if (fc.status === "fulfilled") {
      lastFc = fc.value;
      syncStationOptions(lastFc);
      renderTiles();
      renderHero(lastFc, lastErrors);
      if (station) {
        try {
          const history = await getJSON(`/api/v1/observations/${encodeURIComponent(station)}?limit=48`);
          const f = fc.value.forecasts.find((x) => x.station === station) || null;
          const rows = lastErrors && lastErrors.recent ? lastErrors.recent.filter((r) => r.station === station) : [];
          let cmpHistory = null;
          if (compareStation) {
            try { cmpHistory = await getJSON(`/api/v1/observations/${encodeURIComponent(compareStation)}?limit=48`); } catch (_) { /* bỏ qua */ }
          }
          chartData = buildChartData(history, f, rows, cmpHistory, compareStation);
          $("legendCmp").hidden = !chartData.cmp;
          $("legendCmpName").textContent = compareStation;
          drawChart();
        } catch (_) { /* trạm chưa có dữ liệu */ }
      }
    }
  } finally {
    busy = false;
  }
}

function pick(name) {
  station = name;
  if (compareStation === name) compareStation = "";
  $("stationSelect").value = name;
  refresh();
}
$("stationSelect").addEventListener("change", (e) => pick(e.target.value));
$("stationGrid").addEventListener("click", (e) => {
  const tile = e.target.closest("[data-station]");
  if (tile) pick(tile.dataset.station);
});

$("compareSelect").addEventListener("change", (e) => {
  compareStation = e.target.value;
  refresh();
});
$("sortSelect").addEventListener("change", (e) => { sortMode = e.target.value; renderTiles(); });
$("levelFilter").addEventListener("change", (e) => { levelFilter = e.target.value; renderTiles(); });

function tickFresh() {
  const box = $("freshness");
  if (!lastOkAt) { box.textContent = ""; return; }
  const sec = Math.max(0, Math.round((Date.now() - lastOkAt) / 1000));
  box.textContent = sec < 2 ? "Vừa cập nhật" : `Cập nhật ${sec} giây trước`;
  box.classList.toggle("stale", sec > 20);
}
setInterval(tickFresh, 1000);

// ---------- tải CSV (mở được bằng Excel, giữ tiếng Việt) ----------
function downloadCsv(name, header, rows) {
  const cell = (v) => {
    let t = v === null || v === undefined ? "" : String(v);
    if (typeof v === "string" && /^[=+\-@]/.test(t)) t = "'" + t; // tránh bị Excel hiểu là công thức
    return /[",\r\n]/.test(t) ? `"${t.replace(/"/g, '""')}"` : t;
  };
  const text = "\ufeff" + [header, ...rows].map((r) => r.map(cell).join(",")).join("\r\n");
  const url = URL.createObjectURL(new Blob([text], { type: "text/csv;charset=utf-8" }));
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}
function fileStamp() {
  const d = new Date();
  const p = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}${p(d.getMonth() + 1)}${p(d.getDate())}-${p(d.getHours())}${p(d.getMinutes())}`;
}
$("exportStations").addEventListener("click", () => {
  if (!lastFc) return;
  downloadCsv(
    `du-bao-pm25-${fileStamp()}.csv`,
    ["Trạm", "Thời điểm quan trắc", "Thời điểm dự báo", "PM2.5 quan trắc", "PM2.5 dự báo", "Mức"],
    lastFc.forecasts.map((f) => {
      const lv = levelByApi(f.aqi_category);
      return [f.station, f.observation_time, f.forecast_time, f.observed_pm25, f.predicted_pm25, lv ? lv.label : f.aqi_category];
    }),
  );
});
$("exportErrors").addEventListener("click", () => {
  const by = lastErrors && lastErrors.summary && lastErrors.summary.by_station;
  if (!by) return;
  downloadCsv(
    `sai-so-realtime-${fileStamp()}.csv`,
    ["Trạm", "Số mẫu", "MAE", "Lệch trung bình"],
    Object.entries(by).map(([n, v]) => [n, v.n, v.mae, v.bias]),
  );
});

refresh();
setInterval(refresh, REFRESH_MS);
