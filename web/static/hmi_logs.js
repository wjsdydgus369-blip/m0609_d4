"use strict";

const byId = (id) => document.getElementById(id);
const BATCH = 50;
const MODES = { spacing: "간격 기준", equal: "등분 기준" };
const RESULTS = {
  completed: ["성공", "ok"],
  failed: ["실패", "fail"],
  aborted: ["중단", "abort"],
  running: ["진행 중", "run"],
  not_sent: ["미전송", "idle"],
};
const state = { status: "", jobId: "", loaded: 0, total: 0, loading: false, done: false, version: 0 };
const fmt = (n) => Number(n.toFixed(2)).toString();
const timeParts = new Intl.DateTimeFormat("ko-KR", {
  timeZone: "Asia/Seoul", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
});

async function api(path, options = {}) {
  const response = await fetch(path, { cache: "no-store", ...options, signal: AbortSignal.timeout(8000) });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw Object.assign(new Error(body.error || `HTTP ${response.status}`), { status: response.status });
  return body;
}

function showMessage(text, tone = "") {
  const box = byId("message");
  box.textContent = text;
  box.className = "message" + (tone ? " " + tone : "");
  box.hidden = !text;
}

// 한국 시간 "12/11 14:05"
function formatTime(iso) {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "—";
  const part = Object.fromEntries(timeParts.formatToParts(date).map(({ type, value }) => [type, value]));
  return `${part.month}/${part.day} ${part.hour}:${part.minute}`;
}

// 입력한 그대로: 간격 "가로 50mm × 3번", 등분 "가로 3등분" (DB의 선 개수 = 등분 수 - 1)
function describe(job) {
  const axis = (label, count, spacing) => job.mode === "equal"
    ? `${label} ${count + 1}등분`
    : count ? `${label} ${fmt(spacing)}mm × ${count}번` : `${label} 0번`;
  return `${axis("가로", job.h_count, job.h_spacing_mm)} · ${axis("세로", job.v_count, job.v_spacing_mm)}`;
}

function addRow(body, job) {
  const row = body.insertRow();
  const cell = (text, className) => {
    const td = row.insertCell();
    td.textContent = text;
    if (className) td.className = className;
  };
  cell(`#${job.job_id}`, "num");
  const [label, tone] = RESULTS[job.status] || [job.status, "idle"];
  const badge = document.createElement("span");
  badge.className = `badge ${tone}`;
  badge.textContent = label;
  row.insertCell().append(badge);
  cell(MODES[job.mode] || job.mode);
  cell(describe(job), "desc");
  cell(formatTime(job.created_at), "time");
}

function emptyRow(text) {
  const td = byId("rows").insertRow().insertCell();
  td.colSpan = 5;
  td.className = "logs-empty";
  td.textContent = text;
}

// 처음부터 다시 불러오기(조회 조건이 바뀌었을 때)
function reload() {
  state.version += 1;
  state.loaded = 0;
  state.total = 0;
  state.loading = false;
  state.done = false;
  byId("rows").replaceChildren();
  byId("scroller").scrollTop = 0;
  void loadMore();
}

// 스크롤이 끝에 가까워지면 다음 묶음을 이어서 불러온다.
async function loadMore() {
  if (state.loading || state.done) return;
  state.loading = true;
  const version = state.version;
  const query = new URLSearchParams({ limit: BATCH, offset: state.loaded });
  if (state.status) query.set("status", state.status);
  if (state.jobId) query.set("job_id", state.jobId);
  try {
    const data = await api(`/api/jobs?${query}`);
    if (version !== state.version) return;
    const body = byId("rows");
    if (state.loaded === 0) body.replaceChildren();
    for (const job of data.jobs) addRow(body, job);
    state.loaded += data.jobs.length;
    state.total = data.total;
    state.done = state.loaded >= data.total || data.jobs.length === 0;
    if (data.total === 0) emptyRow(state.status || state.jobId ? "조건에 맞는 기록이 없어요." : "아직 기록이 없어요.");
    byId("total").textContent = state.status || state.jobId ? `조회 결과 ${data.total}건` : `전체 ${data.total}건`;
  } catch (error) {
    if (version === state.version) {
      showMessage(error.status ? error.message : "서버에 연결하지 못했어요. 잠시 후 다시 시도하세요.", "bad");
    }
  } finally {
    if (version === state.version) state.loading = false;
    updateRail();
    if (version === state.version) fillViewport();
  }
}

// 화면이 다 차지 않았으면 더 불러온다.
function fillViewport() {
  const scroller = byId("scroller");
  if (scroller.scrollHeight <= scroller.clientHeight + 4) void loadMore();
}

/* 직접 만든 스크롤바: 안드로이드 크롬은 기본 스크롤바를 거의 숨겨서 터치로 끌 수 있는 막대를 따로 둔다. */
function updateRail() {
  const scroller = byId("scroller");
  const rail = byId("rail");
  const thumb = byId("thumb");
  const ratio = scroller.clientHeight / Math.max(scroller.scrollHeight, 1);
  rail.classList.toggle("idle", ratio >= 1);
  const height = Math.max(rail.clientHeight * Math.min(ratio, 1), 48);
  const maxTop = rail.clientHeight - height;
  const scrollable = scroller.scrollHeight - scroller.clientHeight;
  thumb.style.height = `${height}px`;
  thumb.style.transform = `translateY(${scrollable > 0 ? (scroller.scrollTop / scrollable) * maxTop : 0}px)`;
}

function scrollToRailPosition(clientY, grabOffset) {
  const scroller = byId("scroller");
  const rail = byId("rail");
  const thumb = byId("thumb");
  const rect = rail.getBoundingClientRect();
  const maxTop = rail.clientHeight - thumb.offsetHeight;
  const top = Math.min(Math.max(clientY - rect.top - grabOffset, 0), maxTop);
  scroller.scrollTop = maxTop > 0 ? (top / maxTop) * (scroller.scrollHeight - scroller.clientHeight) : 0;
}

function setupRail() {
  const rail = byId("rail");
  const thumb = byId("thumb");
  let grabOffset = null;
  rail.addEventListener("pointerdown", (event) => {
    const thumbRect = thumb.getBoundingClientRect();
    const onThumb = event.clientY >= thumbRect.top && event.clientY <= thumbRect.bottom;
    grabOffset = onThumb ? event.clientY - thumbRect.top : thumb.offsetHeight / 2;
    rail.setPointerCapture(event.pointerId);
    rail.classList.add("dragging");
    scrollToRailPosition(event.clientY, grabOffset);
    event.preventDefault();
  });
  rail.addEventListener("pointermove", (event) => {
    if (grabOffset !== null) scrollToRailPosition(event.clientY, grabOffset);
  });
  const release = () => { grabOffset = null; rail.classList.remove("dragging"); };
  rail.addEventListener("pointerup", release);
  rail.addEventListener("pointercancel", release);
}

async function resetLogs() {
  if (!confirm("작업 기록을 전부 지울까요?\n지우기 전에 서버에 백업 파일을 자동으로 만들어요.")) return;
  const button = byId("reset");
  button.disabled = true;
  try {
    const result = await api("/api/jobs/reset", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ confirm: true }),
    });
    showMessage(`기록 ${result.deleted}건을 지웠어요. 백업 파일: ${result.backup}`);
    reload();
  } catch (error) {
    showMessage(error.status ? error.message : "서버에 연결하지 못했어요. 초기화하지 않았어요.", "bad");
  } finally {
    button.disabled = false;
  }
}

for (const chip of document.querySelectorAll(".chip")) {
  chip.addEventListener("click", () => {
    state.status = chip.dataset.status;
    for (const other of document.querySelectorAll(".chip")) other.setAttribute("aria-pressed", String(other === chip));
    reload();
  });
}
let searchTimer;
byId("search-id").addEventListener("input", (event) => {
  const value = event.target.value.trim();
  clearTimeout(searchTimer);
  searchTimer = setTimeout(() => {
    state.jobId = /^\d+$/.test(value) ? value : "";
    reload();
  }, 250);
});
byId("scroller").addEventListener("scroll", () => {
  updateRail();
  const scroller = byId("scroller");
  if (scroller.scrollTop + scroller.clientHeight >= scroller.scrollHeight - 200) void loadMore();
}, { passive: true });
byId("reset").addEventListener("click", resetLogs);
new ResizeObserver(updateRail).observe(byId("scroller"));
setupRail();
reload();
