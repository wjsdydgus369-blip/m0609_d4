"use strict";

// 노트북용 작업 분석 화면. DB(cut_jobs)에 실제로 있는 값만 보여 준다.
// 로봇 데이터(힘 그래프, 알람)는 ROS 연결 후 채운다. 그 전에는 빈 자리로 둔다.

const byId = (id) => document.getElementById(id);
const SVG = "http://www.w3.org/2000/svg";
const REFRESH_MS = 30000;
const MODES = { spacing: "간격 기준", equal: "등분 기준" };
// 막대 쌓는 순서이자 범례 순서. 색은 CSS 변수(상태색)로 고정한다.
const STATUSES = [
  ["completed", "성공", "ok"],
  ["failed", "실패", "fail"],
  ["aborted", "중단", "abort"],
  ["not_sent", "미전송", "idle"],
  ["running", "진행 중", "run"],
];
const LABEL = Object.fromEntries(STATUSES.map(([key, label, tone]) => [key, [label, tone]]));
const CUT_RESULTS = [["full", "완전 분리"], ["partial", "일부 잘림"], ["none", "안 잘림"]];
const LISTS = {
  unmeasured: ["unmeasured", "이 기간에 측정할 작업이 없어요. (로봇이 실제로 움직인 성공·실패·중단 작업만 측정해요)"],
  problems: ["problems", "이 기간에는 실패하거나 중단된 작업이 없어요."],
};
const state = { period: "7d", data: null, table: false, selected: null, version: 0, list: "unmeasured" };
const fmt = (n) => Number(Number(n).toFixed(2)).toString();
const kstParts = new Intl.DateTimeFormat("ko-KR", {
  timeZone: "Asia/Seoul", year: "numeric", month: "2-digit", day: "2-digit",
  hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23",
});

async function api(path, options = {}) {
  const response = await fetch(path, { cache: "no-store", ...options, signal: AbortSignal.timeout(8000) });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw Object.assign(new Error(body.error || `HTTP ${response.status}`), { status: response.status });
  return body;
}

function parts(iso) {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return null;
  return Object.fromEntries(kstParts.formatToParts(date).map(({ type, value }) => [type, value]));
}
const shortTime = (iso) => { const p = parts(iso); return p ? `${p.month}/${p.day} ${p.hour}:${p.minute}` : "—"; };
const fullTime = (iso) => { const p = parts(iso); return p ? `${p.year}-${p.month}-${p.day} ${p.hour}:${p.minute}:${p.second}` : "—"; };
const dayLabel = (isoDate) => `${isoDate.slice(5, 7)}/${isoDate.slice(8, 10)}`;

// 사용 이력 페이지와 같은 표현: 간격 "가로 50mm × 3번", 등분 "가로 3등분" (DB 선 개수 = 등분 수 - 1)
function describe(job) {
  const axis = (label, count, spacing) => job.mode === "equal"
    ? `${label} ${count + 1}등분`
    : count ? `${label} ${fmt(spacing)}mm × ${count}번` : `${label} 0번`;
  return `${axis("가로", job.h_count, job.h_spacing_mm)} · ${axis("세로", job.v_count, job.v_spacing_mm)}`;
}

function badge(status) {
  const [label, tone] = LABEL[status] || [status, "idle"];
  const span = document.createElement("span");
  span.className = `badge ${tone}`;
  span.textContent = label;
  return span;
}

function svgEl(parent, name, attrs = {}, text) {
  const node = document.createElementNS(SVG, name);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  if (text !== undefined) node.textContent = text;
  parent.append(node);
  return node;
}

// ---------- 요약 타일 ----------
function renderTiles(data) {
  byId("t-total").textContent = data.total;
  for (const key of ["completed", "failed", "aborted", "not_sent"]) byId(`t-${key}`).textContent = data.summary[key];
  const { completed, failed, aborted } = data.summary;
  const finished = completed + failed + aborted;
  byId("t-rate").textContent = finished ? `${Math.round((completed / finished) * 1000) / 10}%` : "—";
  const cuts = data.cut_results;
  byId("t-measured").textContent = cuts.full + cuts.partial + cuts.none;
  for (const [key] of CUT_RESULTS) byId(`t-${key}`).textContent = cuts[key];
}

// ---------- 날짜별 결과 막대 ----------
// 작업 개수라 눈금은 정수만: 1, 2, 5, 10, 20, 50 … 간격으로 4칸 안팎
function niceScale(value) {
  const max = Math.max(value, 1);
  let step = 1;
  for (let base = 1; ; base *= 10) {
    const found = [1, 2, 5].map((m) => m * base).find((s) => s * 4 >= max);
    if (found) { step = found; break; }
  }
  return { step, max: Math.ceil(max / step) * step };
}

function renderChart(data) {
  const box = byId("chart");
  box.replaceChildren();
  hideTooltip();
  byId("legend-run").hidden = !data.daily.some((d) => d.running);
  if (!data.total) {
    const p = document.createElement("p");
    p.className = "empty";
    p.textContent = "이 기간에는 작업 기록이 없어요.";
    box.append(p);
    return;
  }
  const width = box.clientWidth || 800;
  const height = 240;
  const pad = { top: 12, right: 8, bottom: 26, left: 34 };
  const plotW = width - pad.left - pad.right;
  const plotH = height - pad.top - pad.bottom;
  const days = data.daily;
  const totals = days.map((d) => STATUSES.reduce((sum, [key]) => sum + d[key], 0));
  const { step, max: yMax } = niceScale(Math.max(...totals));
  const slot = plotW / days.length;
  const barW = Math.max(4, Math.min(48, slot * 0.6));
  const y = (v) => pad.top + plotH - (v / yMax) * plotH;

  const svg = svgEl(box, "svg", { width, height, viewBox: `0 0 ${width} ${height}`, role: "img",
    "aria-label": `날짜별 작업 결과 막대그래프, ${days.length}일` });
  for (let v = 0; v <= yMax; v += step) {
    const i = v;
    svgEl(svg, "line", { class: i ? "grid" : "axis", x1: pad.left, x2: width - pad.right, y1: y(v), y2: y(v) });
    svgEl(svg, "text", { class: "tick", x: pad.left - 8, y: y(v) + 4, "text-anchor": "end" }, fmt(v));
  }
  // 날짜 글자는 겹치지 않게 간격을 둬서 찍는다.
  const every = Math.ceil(48 / slot);
  days.forEach((day, i) => {
    const cx = pad.left + slot * i + slot / 2;
    if (i % every === 0) {
      svgEl(svg, "text", { class: "tick", x: cx, y: height - 8, "text-anchor": "middle" }, dayLabel(day.date));
    }
    // 아래부터 성공 → 실패 → 중단 → 미전송 → 진행 중. 칸 사이 2px 틈, 맨 위만 둥글게.
    const segments = STATUSES.filter(([key]) => day[key] > 0);
    let base = 0;
    segments.forEach(([key, , tone], s) => {
      const y0 = y(base), y1 = y(base + day[key]);
      const gapTop = s < segments.length - 1 ? 1 : 0;
      const gapBottom = s > 0 ? 1 : 0;
      const top = y1 + gapTop, bottom = y0 - gapBottom;
      const x0 = cx - barW / 2, x1 = cx + barW / 2;
      const r = s === segments.length - 1 ? Math.min(4, (bottom - top) / 2, barW / 2) : 0;
      const d = `M${x0},${bottom} V${top + r} Q${x0},${top} ${x0 + r},${top} H${x1 - r} Q${x1},${top} ${x1},${top + r} V${bottom} Z`;
      svgEl(svg, "path", { class: `seg ${tone}`, d });
      base += day[key];
    });
    // 마우스·키보드용 넓은 영역 (막대보다 크게)
    const hit = svgEl(svg, "rect", { class: "hit", x: pad.left + slot * i, y: pad.top, width: slot, height: plotH,
      tabindex: 0, "aria-label": `${day.date} 합계 ${totals[i]}건` });
    const show = (event) => showTooltip(day, totals[i], event, hit);
    hit.addEventListener("pointermove", show);
    hit.addEventListener("focus", show);
    hit.addEventListener("pointerleave", hideTooltip);
    hit.addEventListener("blur", hideTooltip);
  });
}

function showTooltip(day, total, event, hit) {
  const tip = byId("tooltip");
  tip.replaceChildren();
  const head = document.createElement("div");
  head.className = "tip-head";
  head.textContent = `${day.date.slice(0, 4)}년 ${dayLabel(day.date)} · 합계 ${total}건`;
  tip.append(head);
  for (const [key, label, tone] of STATUSES) {
    if (key === "running" && !day.running) continue;
    const row = document.createElement("div");
    row.className = "tip-row";
    const strong = document.createElement("strong");
    strong.textContent = day[key];
    const name = document.createElement("span");
    name.textContent = label;
    const key_ = document.createElement("i");
    key_.className = `tip-key ${tone}`;
    row.append(key_, strong, name);
    tip.append(row);
  }
  tip.hidden = false;
  const card = tip.parentElement.getBoundingClientRect();
  const anchor = event && event.clientX !== undefined ? { x: event.clientX, y: event.clientY } : (() => {
    const r = hit.getBoundingClientRect();
    return { x: r.left + r.width / 2, y: r.top + 40 };
  })();
  let left = anchor.x - card.left + 14;
  if (left + tip.offsetWidth > card.width - 8) left = anchor.x - card.left - tip.offsetWidth - 14;
  tip.style.left = `${Math.max(8, left)}px`;
  tip.style.top = `${anchor.y - card.top - tip.offsetHeight / 2}px`;
}
function hideTooltip() { byId("tooltip").hidden = true; }

function renderChartTable(data) {
  const box = byId("chart-table");
  box.replaceChildren();
  const table = document.createElement("table");
  table.className = "list compact";
  const head = table.createTHead().insertRow();
  for (const text of ["날짜", "합계", ...STATUSES.map(([, label]) => label)]) {
    const th = document.createElement("th");
    th.scope = "col";
    th.textContent = text;
    head.append(th);
  }
  const body = table.createTBody();
  for (const day of [...data.daily].reverse()) {
    const row = body.insertRow();
    const total = STATUSES.reduce((sum, [key]) => sum + day[key], 0);
    for (const value of [day.date, total, ...STATUSES.map(([key]) => day[key])]) row.insertCell().textContent = value;
  }
  box.append(table);
}

// ---------- 작업 목록 (측정 안 한 작업 / 실패·중단) ----------
function renderList(data) {
  const body = byId("job-list");
  body.replaceChildren();
  for (const [name, [key]] of Object.entries(LISTS)) {
    const n = data[key].length;
    byId(`count-${name}`).textContent = n >= 200 ? "200+" : n;
  }
  const [key, emptyText] = LISTS[state.list];
  const jobs = data[key];
  if (!jobs.length) {
    const cell = body.insertRow().insertCell();
    cell.colSpan = 4;
    cell.className = "empty";
    cell.textContent = emptyText;
    return;
  }
  for (const job of jobs) {
    const row = body.insertRow();
    row.tabIndex = 0;
    row.dataset.id = job.job_id;
    row.classList.toggle("selected", job.job_id === state.selected);
    row.insertCell().textContent = `#${job.job_id}`;
    row.cells[0].className = "num";
    row.insertCell().append(badge(job.status));
    const desc = row.insertCell();
    desc.className = "desc";
    const what = document.createElement("div");
    what.textContent = `${MODES[job.mode] || job.mode} · ${describe(job)}`;
    const why = document.createElement("div");
    why.className = "why";
    why.textContent = job.message || (job.status === "completed" ? "" : "원인 기록 없음");
    desc.append(what, why);
    row.insertCell().textContent = shortTime(job.created_at);
    row.cells[3].className = "time";
    const open = () => openDetail(job.job_id);
    row.addEventListener("click", open);
    row.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); open(); } });
  }
}

// ---------- 작업 상세 ----------
function field(list, name, value) {
  const dt = document.createElement("dt");
  dt.textContent = name;
  const dd = document.createElement("dd");
  if (value instanceof Node) dd.append(value); else dd.textContent = value;
  list.append(dt, dd);
}

// 작업 지시 당시 재료(타일) 크기와 선 위치 (시작점 = 지그 원점, 화면 왼쪽 위, 가로선은 위에서부터, 세로선은 왼쪽부터)
function drawCuts(job) {
  const W = job.board_width_mm, H = job.board_height_mm;
  const font = Math.max(W, H) * 0.05;
  const pad = font * 1.6;
  const svg = document.createElementNS(SVG, "svg");
  svg.setAttribute("class", "mini-board");
  svg.setAttribute("viewBox", `${-pad} ${-pad} ${W + pad * 1.4} ${H + pad * 1.4}`);
  svg.setAttribute("role", "img");
  svg.setAttribute("aria-label", `재료 ${fmt(W)}×${fmt(H)}mm, 가로선 ${job.h_count}개, 세로선 ${job.v_count}개`);
  svgEl(svg, "rect", { class: "board", x: 0, y: 0, width: W, height: H });
  for (let i = 1; i <= job.h_count; i++) svgEl(svg, "line", { class: "cut", x1: 0, x2: W, y1: i * job.h_spacing_mm, y2: i * job.h_spacing_mm });
  for (let i = 1; i <= job.v_count; i++) svgEl(svg, "line", { class: "cut", y1: 0, y2: H, x1: i * job.v_spacing_mm, x2: i * job.v_spacing_mm });
  svgEl(svg, "text", { x: W / 2, y: -font * 0.5, "text-anchor": "middle", "font-size": font }, `${fmt(W)} mm`);
  svgEl(svg, "text", { x: -font * 0.5, y: H / 2, "text-anchor": "middle", "font-size": font,
    transform: `rotate(-90 ${-font * 0.5} ${H / 2})` }, `${fmt(H)} mm`);
  svgEl(svg, "circle", { class: "origin", cx: 0, cy: 0, r: font * 0.3 });
  return svg;
}

async function openDetail(jobId) {
  const body = byId("detail-body");
  const version = ++state.version;
  state.selected = jobId;
  for (const row of byId("job-list").rows) row.classList.toggle("selected", Number(row.dataset.id) === jobId);
  body.replaceChildren(Object.assign(document.createElement("p"), { className: "empty", textContent: "불러오는 중…" }));
  let job;
  try {
    job = await api(`/api/jobs/${jobId}`);
  } catch (error) {
    if (version !== state.version) return;
    body.replaceChildren(Object.assign(document.createElement("p"), { className: "empty warn", textContent: error.message }));
    return;
  }
  if (version !== state.version) return;

  const title = document.createElement("div");
  title.className = "detail-title";
  const num = document.createElement("strong");
  num.textContent = `#${job.job_id}`;
  title.append(num, badge(job.status));

  const list = document.createElement("dl");
  list.className = "fields";
  field(list, "작업 시간", fullTime(job.created_at));
  field(list, "기준", MODES[job.mode] || job.mode);
  field(list, "입력", describe(job));
  field(list, "실제 선", `가로선 ${job.h_count}개${job.h_count ? ` (간격 ${fmt(job.h_spacing_mm)} mm)` : ""} · 세로선 ${job.v_count}개${job.v_count ? ` (간격 ${fmt(job.v_spacing_mm)} mm)` : ""}`);
  field(list, "재료 크기", `${fmt(job.board_width_mm)} × ${fmt(job.board_height_mm)} mm (작업 당시 값)`);
  const message = document.createElement("span");
  message.className = job.status === "failed" || job.status === "aborted" ? "why strong" : "";
  message.textContent = job.message || "기록 없음";
  field(list, "원인·메시지", message);

  const measure = measurementForm(job);

  const robot = document.createElement("div");
  robot.className = "pending";
  const robotHead = document.createElement("strong");
  robotHead.textContent = "로봇 데이터";
  const robotText = document.createElement("span");
  robotText.textContent = "몇 번째 선에서 멈췄는지, 선별 힘 그래프, 로봇 알람은 로봇(ROS)을 연결한 뒤 여기에 표시돼요.";
  robot.append(robotHead, robotText);

  const top = document.createElement("div");
  top.className = "detail-grid";
  const info = document.createElement("div");
  info.append(title, list);
  top.append(info, drawCuts(job));
  body.replaceChildren(top, measure, robot);
}

// ---------- 사람이 잰 절단 결과 입력 ----------
function measurementForm(job) {
  const box = document.createElement("form");
  box.className = "measure";
  const head = document.createElement("div");
  head.className = "measure-head";
  const title = document.createElement("strong");
  title.textContent = "절단 결과 측정";
  head.append(title);
  box.append(head);
  if (!job.measurable) {
    const note = document.createElement("p");
    note.className = "muted";
    note.textContent = "로봇이 실제로 움직인 작업(성공·실패·중단)만 측정값을 넣을 수 있어요.";
    box.append(note);
    return box;
  }
  const saved = job.measurement;
  const stamp = document.createElement("span");
  stamp.className = "muted small";
  stamp.textContent = saved
    ? `처음 ${fullTime(saved.measured_at)} · 마지막 수정 ${fullTime(saved.updated_at)}`
    : "아직 측정 안 함";
  head.append(stamp);

  let picked = saved ? saved.cut_result : null;
  const choices = document.createElement("div");
  choices.className = "cut-choices";
  choices.setAttribute("role", "group");
  choices.setAttribute("aria-label", "잘린 정도");
  for (const [key, label] of CUT_RESULTS) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "chip";
    button.textContent = label;
    button.setAttribute("aria-pressed", String(key === picked));
    button.addEventListener("click", () => {
      picked = key;
      for (const other of choices.children) other.setAttribute("aria-pressed", String(other === button));
    });
    choices.append(button);
  }

  const depthLabel = document.createElement("label");
  depthLabel.className = "depth";
  const depthText = document.createElement("span");
  depthText.textContent = "깊이";
  const depth = document.createElement("input");
  depth.type = "number";
  depth.min = "0";
  depth.step = "0.1";
  depth.inputMode = "decimal";
  depth.required = true;
  depth.value = saved ? saved.depth_mm : "";
  const unit = document.createElement("span");
  unit.textContent = "mm";
  depthLabel.append(depthText, depth, unit);

  const row = document.createElement("div");
  row.className = "measure-row";
  row.append(choices, depthLabel);

  const memo = document.createElement("textarea");
  memo.rows = 2;
  memo.maxLength = 500;
  memo.placeholder = "메모 (선택) — 예: 칼날 바꾼 직후";
  memo.value = saved && saved.memo ? saved.memo : "";

  const foot = document.createElement("div");
  foot.className = "measure-foot";
  const status = document.createElement("span");
  status.className = "small";
  const submit = document.createElement("button");
  submit.type = "submit";
  submit.className = "save";
  submit.textContent = saved ? "수정 저장" : "저장";
  foot.append(status, submit);
  box.append(row, memo, foot);

  box.addEventListener("submit", async (event) => {
    event.preventDefault();
    status.className = "small warn";
    if (!picked) { status.textContent = "잘린 정도를 골라 주세요."; return; }
    const value = depth.value.trim() === "" ? NaN : Number(depth.value);
    if (!Number.isFinite(value) || value < 0) { status.textContent = "깊이는 0 이상의 숫자로 넣어 주세요."; return; }
    submit.disabled = true;
    status.className = "small muted";
    status.textContent = "저장 중…";
    try {
      await api(`/api/jobs/${job.job_id}/measurement`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ cut_result: picked, depth_mm: value, memo: memo.value }),
      });
      await load();
      await openDetail(job.job_id);
      const fresh = byId("detail-body").querySelector(".measure-foot .small");
      if (fresh) { fresh.className = "small ok-text"; fresh.textContent = "저장했어요."; }
    } catch (error) {
      submit.disabled = false;
      status.className = "small warn";
      status.textContent = `저장 실패: ${error.message}`;
    }
  });
  return box;
}

// ---------- 불러오기 ----------
async function load() {
  const period = state.period;
  try {
    const data = await api(`/api/analysis/jobs?period=${period}`);
    if (period !== state.period) return;
    state.data = data;
    renderTiles(data);
    renderChart(data);
    renderChartTable(data);
    renderList(data);
    const p = parts(new Date().toISOString());
    byId("updated").textContent = `${p.hour}:${p.minute}:${p.second} 갱신`;
    byId("updated").classList.remove("warn");
  } catch (error) {
    byId("updated").textContent = `불러오기 실패: ${error.message}`;
    byId("updated").classList.add("warn");
  }
}

for (const chip of document.querySelectorAll(".period .chip")) {
  chip.addEventListener("click", () => {
    state.period = chip.dataset.period;
    for (const other of document.querySelectorAll(".period .chip")) other.setAttribute("aria-pressed", String(other === chip));
    load();
  });
}
byId("reload").addEventListener("click", load);
for (const chip of document.querySelectorAll(".list-tabs .chip")) {
  chip.addEventListener("click", () => {
    state.list = chip.dataset.list;
    for (const other of document.querySelectorAll(".list-tabs .chip")) other.setAttribute("aria-pressed", String(other === chip));
    if (state.data) renderList(state.data);
  });
}
byId("table-toggle").addEventListener("click", (event) => {
  state.table = !state.table;
  event.currentTarget.setAttribute("aria-pressed", String(state.table));
  event.currentTarget.textContent = state.table ? "그래프로 보기" : "표로 보기";
  byId("chart").hidden = state.table;
  byId("chart-table").hidden = !state.table;
  hideTooltip();
});
byId("find").addEventListener("submit", (event) => {
  event.preventDefault();
  const id = Number(byId("find-id").value);
  if (Number.isInteger(id) && id >= 1) openDetail(id);
});
let resizeTimer;
new ResizeObserver(() => {
  clearTimeout(resizeTimer);
  resizeTimer = setTimeout(() => state.data && renderChart(state.data), 120);
}).observe(byId("chart"));

load();
setInterval(() => { if (!document.hidden) load(); }, REFRESH_MS);
