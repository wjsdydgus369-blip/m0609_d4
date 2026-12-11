"use strict";

const byId = (id) => document.getElementById(id);
const isOperator = document.body.dataset.mode === "hmi";
const phases = { cut: "절단", probe: "눌러보기" };
const results = { pending: "판정 대기", complete: "완전 절단", incomplete: "미완전 절단", unknown: "확인 불가" };
const statuses = { completed: "완료", aborted: "중단" };
const colors = ["#2858d7", "#cf6a2a"];
const state = { runs: [], phase: "cut", selectedId: "", compareId: "", draft: "", details: new Map() };
const written = (id, value) => { const el = byId(id); if (el) el.textContent = value; };
const valueWith = (value, unit, precision = 1) => Number.isFinite(value) ? `${value.toFixed(precision)} ${unit}` : "—";
const runById = (id) => state.details.get(id) || state.runs.find((run) => run.run_id === id);
const chosen = () => runById(state.selectedId);
const dateFormat = new Intl.DateTimeFormat("ko-KR", {
  timeZone: "Asia/Seoul", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false,
});

async function api(path, options) {
  const response = await fetch(path, { cache: "no-store", ...options, signal: AbortSignal.timeout(6000) });
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

function error(message = "") {
  written("error-message", message);
  byId("error-message").hidden = !message;
}

function updateStatus(isConnected) {
  const status = byId("connection");
  status.className = "status " + (isConnected ? "ok" : "bad");
  status.textContent = isConnected ? "Flask 연결됨" : "Flask 연결 확인 필요";
}

let loadVersion = 0;
async function refresh() {
  const version = ++loadVersion;
  const refreshButton = byId("refresh");
  refreshButton.disabled = true;
  error();
  try {
    const { runs } = await api("/api/runs?limit=100");
    if (version !== loadVersion) return;
    state.runs = runs;
    state.details = new Map();
    updateStatus(true);
    if (!state.runs.some((run) => run.run_id === state.selectedId)) state.selectedId = state.runs[0]?.run_id || "";
    if (!state.runs.some((run) => run.run_id === state.compareId) || state.compareId === state.selectedId) state.compareId = "";
    state.draft = "";
    render();
    await showRunDetails(state.selectedId);
    if (state.compareId) await showRunDetails(state.compareId);
  } catch {
    if (version !== loadVersion) return;
    updateStatus(false);
    error("서버에서 작업 목록을 받지 못했어요. Flask 연결을 확인한 뒤 새로고침하세요.");
    render();
  } finally {
    if (version === loadVersion) refreshButton.disabled = false;
  }
}

async function showRunDetails(id) {
  if (!id || state.details.has(id)) return;
  const version = loadVersion;
  try {
    const run = await api("/api/runs/" + encodeURIComponent(id));
    if (version !== loadVersion) return;
    state.details.set(id, run);
    render();
  } catch {
    if (version === loadVersion) error("선택한 작업의 측정 곡선을 가져오지 못했어요.");
  }
}

function setSelect(select, list, current, placeholder) {
  const options = [new Option(placeholder, "")];
  for (const run of list) options.push(new Option(`${run.run_id} · ${run.sample_id}`, run.run_id));
  select.replaceChildren(...options);
  select.value = current;
  select.disabled = list.length === 0;
}

function statusPill(status) {
  const pill = document.createElement("span");
  pill.className = "status " + (status === "completed" ? "completed" : status === "aborted" ? "aborted" : "");
  pill.textContent = statuses[status] || "—";
  return pill;
}

function renderOperator(run) {
  setSelect(byId("run-select"), state.runs, state.selectedId, "작업 선택");
  written("sample-label", run ? `${run.sample_id} · ${run.material || "재료 미기록"}` : "—");
  byId("run-status").replaceChildren(statusPill(run?.status));
  written("inspection-current", run ? results[run.inspection_result] || "판정 대기" : "판정할 작업이 없어요.");
  written("contact-value", valueWith(run?.contact_z_mm, "mm"));
  written("peak-value", valueWith(run?.cut_peak_force_n, "N"));
  written("duration-value", valueWith(run?.cut_duration_s, "s"));
  written("failure-reason", run?.failure_reason || "");
  byId("failure-reason").hidden = !run?.failure_reason;
  for (const button of document.querySelectorAll("[data-result]")) {
    button.disabled = !run || Boolean(state.saving);
    button.setAttribute("aria-pressed", String(button.dataset.result === (state.draft || run?.inspection_result)));
  }
  byId("save-inspection").disabled = !run || !state.draft || Boolean(state.saving);
}

function renderHistory(runs) {
  const body = byId("history-body");
  body.replaceChildren();
  if (runs.length === 0) {
    const cell = body.insertRow().insertCell();
    cell.colSpan = 7;
    cell.textContent = "표시할 작업이 없어요.";
    return;
  }
  for (const run of runs) {
    const row = body.insertRow();
    row.classList.toggle("selected", run.run_id === state.selectedId);
    const button = document.createElement("button");
    button.type = "button";
    button.className = "table-button";
    button.textContent = run.run_id;
    button.setAttribute("aria-pressed", String(run.run_id === state.selectedId));
    button.addEventListener("click", () => chooseRun(run.run_id));
    row.insertCell().append(button);
    const started = new Date(run.started_at || run.created_at);
    for (const value of [run.sample_id, run.material || "—",
      Number.isNaN(started.getTime()) ? "—" : dateFormat.format(started), valueWith(run.cut_peak_force_n, "N")]) {
      row.insertCell().textContent = value;
    }
    row.insertCell().append(statusPill(run.status));
    row.insertCell().textContent = results[run.inspection_result] || "—";
  }
}

function renderAnalysis(run) {
  const filter = byId("status-filter").value;
  const runs = state.runs.filter((entry) => !filter || entry.status === filter);
  const peaks = runs.map((entry) => entry.cut_peak_force_n).filter(Number.isFinite);
  written("count-total", runs.length + "건");
  written("count-completed", runs.filter((entry) => entry.status === "completed").length + "건");
  written("count-aborted", runs.filter((entry) => entry.status === "aborted").length + "건");
  written("avg-peak", valueWith(peaks.length ? peaks.reduce((a, b) => a + b, 0) / peaks.length : null, "N"));
  written("selected-label", run?.run_id || "—");
  setSelect(byId("compare-select"), state.runs.filter((entry) => entry.run_id !== state.selectedId), state.compareId, "선택 안 함");
  renderHistory(runs);
  const points = run?.trace ? Object.values(run.trace) : null;
  let maxGap = null;
  for (const phase of points || []) {
    for (let index = 1; index < phase.length; index++) {
      maxGap = Math.max(maxGap ?? 0, phase[index][0] - phase[index - 1][0]);
    }
  }
  written("detail-id", run?.run_id || "—");
  written("detail-contact", valueWith(run?.contact_z_mm, "mm"));
  written("detail-peak", valueWith(run?.cut_peak_force_n, "N"));
  written("detail-points", points ? points.reduce((sum, phase) => sum + phase.length, 0) + "개" : "—");
  written("detail-gap", valueWith(maxGap !== null ? maxGap * 1000 : null, "ms", 0));
  written("detail-inspection", results[run?.inspection_result] || "—");
  written("detail-reason", run?.failure_reason || "—");
}

function render() {
  if (isOperator) renderOperator(chosen()); else renderAnalysis(chosen());
  drawChart();
}

function formatTick(value) {
  return Number(value.toFixed(2)).toString();
}

function drawChart() {
  const canvas = byId("curve");
  const width = canvas.clientWidth;
  const height = canvas.clientHeight;
  if (!width || !height) return;
  const scale = window.devicePixelRatio || 1;
  canvas.width = Math.round(width * scale);
  canvas.height = Math.round(height * scale);
  const ctx = canvas.getContext("2d");
  ctx.scale(scale, scale);
  const entries = [chosen(), runById(state.compareId)].filter(Boolean).map((run, index) => ({
    id: run.run_id, color: colors[index], points: run.trace?.[state.phase] || [],
  }));
  const legend = byId("legend");
  legend.replaceChildren();
  const series = entries.filter((entry) => entry.points.length);
  for (const entry of series) {
    const label = document.createElement("span");
    label.className = "legend-item";
    const swatch = document.createElement("i");
    swatch.style.backgroundColor = entry.color;
    label.append(swatch, document.createTextNode(entry.id + " · " + phases[state.phase]));
    legend.append(label);
  }
  const box = { x: 48, y: 22, w: Math.max(10, width - 68), h: Math.max(10, height - 65) };
  let minX = 0, maxX = 0, minY = 0, maxY = 0;
  for (const entry of series) {
    for (const [, displacement, force] of entry.points) {
      minX = Math.min(minX, displacement); maxX = Math.max(maxX, displacement);
      minY = Math.min(minY, force); maxY = Math.max(maxY, force);
    }
  }
  if (maxX === minX) maxX += 1;
  maxY += Math.max((maxY - minY) * .09, .1);
  if (!series.length) { maxX = 1; maxY = 1; }
  const x = (v) => box.x + (v - minX) / (maxX - minX) * box.w;
  const y = (v) => box.y + (maxY - v) / (maxY - minY) * box.h;
  ctx.font = "11px system-ui, sans-serif";
  ctx.fillStyle = "#52617a";
  ctx.textAlign = "left";
  ctx.fillText("힘 (N)", 7, 12);
  ctx.textAlign = "right";
  for (let i = 0; i <= 4; i++) {
    const val = minY + (maxY - minY) * i / 4;
    ctx.beginPath();
    ctx.strokeStyle = "#e3eaf4";
    ctx.moveTo(box.x, y(val));
    ctx.lineTo(box.x + box.w, y(val));
    ctx.stroke();
    ctx.fillText(formatTick(val), box.x - 7, y(val) + 4);
  }
  ctx.textAlign = "center";
  for (let i = 0; i <= 4; i++) {
    const val = minX + (maxX - minX) * i / 4;
    ctx.fillText(formatTick(val), x(val), box.y + box.h + 17);
  }
  ctx.fillText("변위 (mm)", box.x + box.w / 2, height - 5);
  if (!series.length) {
    ctx.font = "13px system-ui, sans-serif";
    ctx.fillText("이 구간에 저장된 측정점이 없어요.", box.x + box.w / 2, box.y + box.h / 2);
  }
  for (const entry of series) {
    ctx.beginPath();
    ctx.strokeStyle = entry.color;
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    ctx.lineWidth = 2.5;
    entry.points.forEach(([, displacement, force], index) => {
      if (index === 0) ctx.moveTo(x(displacement), y(force));
      else ctx.lineTo(x(displacement), y(force));
    });
    ctx.stroke();
    if (entry.points.length === 1) {
      const [, displacement, force] = entry.points[0];
      ctx.beginPath();
      ctx.arc(x(displacement), y(force), 3.5, 0, Math.PI * 2);
      ctx.fillStyle = entry.color;
      ctx.fill();
    }
  }
}

function chooseRun(id) {
  state.selectedId = id;
  if (state.compareId === id) state.compareId = "";
  state.draft = "";
  written("save-feedback", "");
  render();
  if (!isOperator) {
    const selectedButton = byId("history-body").querySelector('.table-button[aria-pressed="true"]');
    selectedButton?.focus({ preventScroll: true });
  }
  void showRunDetails(id);
}

byId("refresh").addEventListener("click", () => {
  written("save-feedback", "");
  void refresh();
});
for (const button of document.querySelectorAll("[data-phase]")) {
  button.addEventListener("click", () => {
    state.phase = button.dataset.phase;
    for (const other of document.querySelectorAll("[data-phase]")) {
      other.setAttribute("aria-pressed", String(other === button));
    }
    drawChart();
  });
}

if (isOperator) {
  byId("run-select").addEventListener("change", (event) => chooseRun(event.target.value));
  for (const button of document.querySelectorAll("[data-result]")) {
    button.addEventListener("click", () => {
      state.draft = button.dataset.result;
      written("save-feedback", "");
      renderOperator(chosen());
    });
  }
  byId("save-inspection").addEventListener("click", async () => {
    const run = chosen();
    const result = state.draft;
    if (!run || !result) return;
    state.saving = true;
    const version = loadVersion;
    render();
    try {
      const updated = await api("/api/runs/" + encodeURIComponent(run.run_id) + "/inspection", {
        method: "PATCH", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ inspection_result: result }),
      });
      if (version !== loadVersion) return;
      state.details.set(run.run_id, updated);
      state.runs = state.runs.map((entry) => entry.run_id === run.run_id ? updated : entry);
      if (state.selectedId === run.run_id) {
        state.draft = "";
        byId("save-feedback").className = "feedback";
        written("save-feedback", "작업자 판정을 저장했어요.");
      }
    } catch {
      if (version === loadVersion) {
        byId("save-feedback").className = "feedback bad";
        written("save-feedback", "저장에 실패했어요. 다시 시도하세요.");
      }
    } finally {
      state.saving = false;
      render();
    }
  });
} else {
  byId("status-filter").addEventListener("change", () => renderAnalysis(chosen()));
  byId("compare-select").addEventListener("change", (event) => {
    state.compareId = event.target.value;
    drawChart();
    void showRunDetails(state.compareId);
  });
}

new ResizeObserver(drawChart).observe(byId("curve").parentElement);
void refresh();
