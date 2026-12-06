// File: forecast_app/static/dashboard.js
const REFRESH_MS = 5000;
const $ = (id) => document.getElementById(id);

const CATEGORY = {
  "Good": ["Tốt", "good"],
  "Moderate": ["Trung bình", "moderate"],
  "Unhealthy for Sensitive Groups": ["Không tốt cho nhóm nhạy cảm", "usg"],
  "Unhealthy": ["Không tốt", "unhealthy"],
  "Very Unhealthy": ["Rất không tốt", "very"],
  "Hazardous": ["Nguy hại", "haz"],
};
const STATUS = {
  ready: ["Sẵn sàng", "pill-ready"],
  warming_up: ["Đang khởi động dữ liệu", "pill-wait"],
  no_data: ["Chưa có dữ liệu", "pill-wait"],
  disconnected: ["Mất kết nối simulator", "pill-bad"],
};

let chart = null;
let station = null;
let modelInfo = null;
let busy = false;

async function getJSON(url) {
  const resp = await fetch(url, { cache: "no-store" });
  if (!resp.ok) {
    const err = new Error(`${url} -> ${resp.status}`);
    err.status = resp.status;
    throw err;
  }
  return resp.json();
}

const fmt = (v, d = 1) => (v === null || v === undefined || Number.isNaN(v) ? "--" : Number(v).toFixed(d));
const signed = (v, d = 1) => (v === null || v === undefined ? "--" : (v > 0 ? "+" : "") + Number(v).toFixed(d));
const stamp = (iso) => iso.slice(5, 16).replace("T", " "); // 2014-04-11T10:00:00+08:00 -> 04-11 10:00
const cssVar = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();

function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (text !== undefined && text !== null) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}

function catNode(category) {
  const [text, cls] = CATEGORY[category] || [category || "--", ""];
  return el("span", text, `cat cat-${cls}`);
}

function setRows(tbody, rows) {
  tbody.replaceChildren(...rows);
}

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
  $("statusMeta").textContent = parts.join(" · ");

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

// ---------- danh sách trạm ----------
function renderStations(fc) {
  const names = [...fc.forecasts.map((f) => f.station), ...Object.keys(fc.warming_up_stations || {})].sort();
  const select = $("stationSelect");
  const have = [...select.options].map((o) => o.value);
  if (names.length && (names.length !== have.length || names.some((n, i) => n !== have[i]))) {
    select.replaceChildren(...names.map((n) => el("option", n)));
    if (!station || !names.includes(station)) station = names[0];
    select.value = station;
  }

  const rows = fc.forecasts.map((f) => {
    const tr = document.createElement("tr");
    tr.dataset.station = f.station;
    if (f.station === station) tr.className = "selected";
    const td = el("td");
    td.appendChild(catNode(f.aqi_category));
    tr.append(el("td", f.station), el("td", fmt(f.observed_pm25)), el("td", fmt(f.predicted_pm25)), td);
    return tr;
  });
  for (const [name, progress] of Object.entries(fc.warming_up_stations || {})) {
    const tr = document.createElement("tr");
    tr.append(el("td", name), el("td", "--"), el("td", "--"), el("td", `đang thu thập ${progress}`));
    rows.push(tr);
  }
  setRows($("forecastTable"), rows);
}

// ---------- KPI ----------
function renderKpis(fc, errors) {
  const f = fc.forecasts.find((x) => x.station === station);
  $("observedPm25").textContent = f ? fmt(f.observed_pm25) : "--";
  $("predictedPm25").textContent = f ? fmt(f.predicted_pm25) : "--";
  $("obsTime").textContent = f ? `Quan trắc lúc ${stamp(f.observation_time)} (giờ Bắc Kinh)` : "";
  const catBox = $("aqiCategory");
  catBox.replaceChildren(f ? catNode(f.aqi_category) : "--");

  const st = errors && errors.summary && errors.summary.by_station[station];
  const overall = errors && errors.summary && errors.summary.overall;
  const use = st && st.n ? st : overall;
  $("liveMae").textContent = use && use.n ? fmt(use.mae) : "--";
  $("liveMaeNote").textContent = use && use.n ? `${use.n} mẫu${st && st.n ? "" : " (tất cả trạm)"}` : "đang thu thập";
}

// ---------- biểu đồ ----------
function renderChart(history, forecast, pastRows) {
  if (typeof Chart === "undefined") return; // CDN bị chặn: các phần khác vẫn chạy
  const pts = history.points;
  const labels = pts.map((p) => stamp(p.source_datetime));
  const observed = pts.map((p) => p.pm25);
  const predMap = new Map(pastRows.map((r) => [stamp(r.forecast_time), r.predicted]));
  const past = labels.map((l) => (predMap.has(l) ? predMap.get(l) : null));
  let ahead = labels.map(() => null);

  if (forecast && pts.length) {
    labels.push(stamp(forecast.forecast_time));
    observed.push(null);
    past.push(null);
    ahead = labels.map(() => null);
    ahead[pts.length - 1] = pts[pts.length - 1].pm25;
    ahead[labels.length - 1] = forecast.predicted_pm25;
  }

  const accent = cssVar("--accent");
  const warn = cssVar("--warn");
  const muted = cssVar("--muted");
  const grid = cssVar("--line");
  const lastIdx = labels.length - 1;

  const data = {
    labels,
    datasets: [
      { label: "Quan trắc", data: observed, borderColor: accent, backgroundColor: accent, borderWidth: 2, pointRadius: 0, tension: 0.25 },
      {
        label: "Dự báo giờ tới", data: ahead, borderColor: warn, backgroundColor: warn, borderWidth: 2,
        borderDash: [6, 4], pointRadius: (c) => (c.dataIndex === lastIdx ? 5 : 0),
      },
      { label: "Dự báo trước đó", data: past, borderColor: warn, backgroundColor: warn, showLine: false, pointRadius: 3 },
    ],
  };

  if (!chart) {
    chart = new Chart($("forecastChart"), {
      type: "line",
      data,
      options: {
        responsive: true,
        maintainAspectRatio: false,
        animation: false,
        interaction: { mode: "index", intersect: false },
        scales: {
          x: { ticks: { color: muted, maxTicksLimit: 8 }, grid: { color: grid } },
          y: { title: { display: true, text: "PM2.5 (µg/m³)", color: muted }, ticks: { color: muted }, grid: { color: grid }, beginAtZero: true },
        },
        plugins: { legend: { labels: { color: muted } } },
      },
    });
  } else {
    chart.data = data;
    chart.update("none");
  }
}

// ---------- mô hình & sai số ----------
function renderModel(info, errors) {
  if (!info) return;
  const m = info.metrics || {};
  const rows = [];
  const add = (name, o) => {
    const tr = document.createElement("tr");
    tr.append(el("td", name), el("td", fmt(o && o.mae, 2)), el("td", fmt(o && o.rmse, 2)), el("td", fmt(o && o.r2, 3)));
    rows.push(tr);
  };
  add("Mô hình (tập test)", m.test_overall);
  add("Baseline: giữ nguyên PM2.5 hiện tại (test)", m.test_baseline_lag1);
  const o = errors && errors.summary && errors.summary.overall;
  if (o && o.n) {
    add(`Mô hình (realtime, ${o.n} mẫu)`, { mae: o.mae, rmse: o.rmse });
    add("Baseline (realtime, cùng mẫu)", { mae: o.baseline_mae });
  }
  setRows($("modelTable"), rows);

  const bits = [`${m.best_model || info.model_name || "model"}`, info.model_version];
  if (m.num_features) bits.push(`${m.num_features} đặc trưng`);
  if (m.train_rows) bits.push(`${m.train_rows.toLocaleString("vi-VN")} dòng train`);
  if (m.test_range) bits.push(`test ${m.test_range[0].slice(0, 10)} → ${m.test_range[1].slice(0, 10)}`);
  $("modelMeta").textContent = bits.join(" · ");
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
    tr.append(el("td", n), el("td", String(by[n].n)), el("td", fmt(by[n].mae)), el("td", signed(by[n].bias)));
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
    }

    if (!modelInfo) {
      try { modelInfo = await getJSON("/api/v1/model"); } catch (_) { /* thử lại ở vòng sau */ }
    }
    const err = errors.status === "fulfilled" ? errors.value : null;
    renderModel(modelInfo, err);
    renderErrors(err);

    if (fc.status === "fulfilled") {
      renderStations(fc.value);
      renderKpis(fc.value, err);
      if (station) {
        try {
          const history = await getJSON(`/api/v1/observations/${encodeURIComponent(station)}?limit=48`);
          const f = fc.value.forecasts.find((x) => x.station === station) || null;
          renderChart(history, f, err ? err.recent.filter((r) => r.station === station) : []);
        } catch (_) { /* trạm chưa có dữ liệu */ }
      }
    }
  } finally {
    busy = false;
  }
}

$("stationSelect").addEventListener("change", (e) => {
  station = e.target.value;
  refresh();
});
$("forecastTable").addEventListener("click", (e) => {
  const tr = e.target.closest("tr[data-station]");
  if (!tr) return;
  station = tr.dataset.station;
  $("stationSelect").value = station;
  refresh();
});

refresh();
setInterval(refresh, REFRESH_MS);