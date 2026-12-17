"use strict";

const byId = (id) => document.getElementById(id);
const SVG = "http://www.w3.org/2000/svg";
const STAGES = ["ready", "cutting", "moving", "done"];
const state = { board: null, robotConnected: false, stage: "ready", queue: [], mode: "coord", picking: null, working: false,
  resumable: false, stopRequested: false, kickLock: false, homeAvailable: false, goingHome: false };
// 좌표: 지그 원점 = 타일 왼쪽 위 (0, 0). X는 오른쪽, Y는 아래로 0~타일 크기 mm (사용자 결정 2026-12-14).
// 로봇 좌표로 바꾸는 건 로봇 쪽 방향이 정해진 뒤에 한다.
const POINT_INPUTS = [["p1x", "p1y"], ["p2x", "p2y"]];
const GRID_MM = 10;          // 미리보기 격자 간격 = 터치 입력이 붙는 간격 (사용자 결정)
const TICK_MM = 50;          // 눈금 숫자 간격
// 대기열 작업 상태: 작업자가 누르는 칸이 아니라 로봇 진행에 따라 바뀌는 표시다. 로봇 연동 전에는 모두 waiting.
const STATUS_TEXT = { waiting: "대기", running: "작업 중", done: "완료" };
const fmt = (n) => Number(n.toFixed(2)).toString();

async function api(path, options = {}) {
  const response = await fetch(path, { cache: "no-store", ...options, signal: AbortSignal.timeout(5000) });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw Object.assign(new Error(body.error || `HTTP ${response.status}`), { status: response.status });
  return body;
}

// showMessage(text, tone)는 static/popup.js (가운데 안내 팝업)

function drawBoard(pending) {
  const svg = byId("board");
  svg.replaceChildren();
  if (!state.board) return;
  const W = state.board.board_width_mm;
  const H = state.board.board_height_mm;
  // 타일이 화면을 최대한 채우도록 여백은 눈금 글자가 들어갈 만큼만 둔다.
  const fontSize = Math.max(W, H) * 0.028;
  const top = fontSize * 1.8, left = fontSize * 2.2, edge = fontSize * 0.8;
  svg.setAttribute("viewBox", `${-left} ${-top} ${W + left + edge} ${H + top + edge}`);
  // 왼쪽 위 버튼 자리를 비우도록 타일을 오른쪽으로 붙인다.
  svg.setAttribute("preserveAspectRatio", "xMaxYMid meet");
  const el = (name, attrs, text) => {
    const node = document.createElementNS(SVG, name);
    for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
    if (text !== undefined) node.textContent = text;
    svg.append(node);
    return node;
  };
  el("rect", { class: "board", x: 0, y: 0, width: W, height: H });
  for (let x = GRID_MM; x < W; x += GRID_MM) el("line", { class: "grid", x1: x, y1: 0, x2: x, y2: H });
  for (let y = GRID_MM; y < H; y += GRID_MM) el("line", { class: "grid", x1: 0, y1: y, x2: W, y2: y });
  const gap = fontSize * 0.5;
  for (let x = TICK_MM; x <= W; x += TICK_MM) el("text", { class: "tick", x, y: -gap, "text-anchor": "middle", "font-size": fontSize }, fmt(x));
  for (let y = TICK_MM; y <= H; y += TICK_MM) el("text", { class: "tick", x: -gap, y: y + fontSize * 0.35, "text-anchor": "end", "font-size": fontSize }, fmt(y));
  el("text", { class: "tick", x: W - TICK_MM / 2, y: -gap, "text-anchor": "middle", "font-size": fontSize }, "X →");
  el("text", { class: "tick", x: -gap, y: H - TICK_MM / 2, "text-anchor": "end", "font-size": fontSize }, "Y ↓");
  el("circle", { class: "origin", cx: 0, cy: 0, r: fontSize * 0.35 });
  el("text", { class: "origin-label", x: fontSize * 0.6, y: -gap, "font-size": fontSize }, "지그 원점 (0, 0)");

  // 대기열에 있는 선 (번호 = 자르는 순서)
  state.queue.forEach((job, i) => {
    el("line", { class: `cut ${job.status}`, x1: job.x1, y1: job.y1, x2: job.x2, y2: job.y2 });
    const cx = (job.x1 + job.x2) / 2, cy = (job.y1 + job.y2) / 2;
    el("circle", { class: `badge ${job.status}`, cx, cy, r: fontSize * 0.75 });
    el("text", { class: "badge-label", x: cx, y: cy + fontSize * 0.35, "text-anchor": "middle", "font-size": fontSize }, String(i + 1));
  });

  // 지금 입력 중인 선과 점
  if (pending.line) el("line", { class: "pending", ...pending.line });
  pending.points.forEach((point, i) => {
    if (!point) return;
    const picking = state.mode === "touch" && state.picking === i + 1;
    el("circle", { class: picking ? "point picking" : "point", cx: point.x, cy: point.y, r: fontSize * 0.6 });
    el("text", { class: "point-label", x: point.x, y: point.y + fontSize * 0.33, "text-anchor": "middle", "font-size": fontSize * 0.9 }, String(i + 1));
  });
}

// 입력칸 하나: 비어 있으면 null, 타일 밖·숫자 아님이면 error
function readCoord(id, limit) {
  const input = byId(id);
  const raw = input.value.trim();
  const box = input.closest(".coord");
  if (raw === "") { box.classList.remove("invalid"); return { value: null }; }
  const value = Number(raw);
  const ok = Number.isFinite(value) && value >= 0 && value <= limit;
  box.classList.toggle("invalid", !ok);
  return ok ? { value } : { error: `0~${fmt(limit)} mm 사이로 입력하세요` };
}

function readPending() {
  const result = { points: [null, null], line: null, error: "", empty: true };
  if (!state.board) return result;
  const limits = [state.board.board_width_mm, state.board.board_height_mm];
  POINT_INPUTS.forEach(([xId, yId], i) => {
    const x = readCoord(xId, limits[0]);
    const y = readCoord(yId, limits[1]);
    if (x.value !== null || y.value !== null || x.error || y.error) result.empty = false;
    result.error ||= x.error || y.error || "";
    if (x.value != null && y.value != null) result.points[i] = { x: x.value, y: y.value };
  });
  const [a, b] = result.points;
  if (!result.error && a && b) {
    if (a.x === b.x && a.y === b.y) result.error = "두 점이 같아요";
    else result.line = { x1: a.x, y1: a.y, x2: b.x, y2: b.y };
  }
  return result;
}

const lineLength = (j) => Math.hypot(j.x2 - j.x1, j.y2 - j.y1);
const describeLine = (j) => `(${fmt(j.x1)}, ${fmt(j.y1)}) → (${fmt(j.x2)}, ${fmt(j.y2)})`;
const describeShort = (j) => `(${fmt(j.x1)},${fmt(j.y1)})→(${fmt(j.x2)},${fmt(j.y2)})`;
const queueLocked = () => state.queue.some((job) => job.status !== "waiting");

function renderQueue() {
  const list = byId("queue-list");
  list.replaceChildren();
  const locked = queueLocked();
  state.queue.forEach((job, i) => {
    const item = document.createElement("li");
    item.className = `queue-item ${job.status}`;
    const num = document.createElement("span");
    num.className = "queue-num";
    num.textContent = String(i + 1);
    const text = document.createElement("span");
    text.className = "queue-text";
    text.textContent = describeShort(job);
    text.title = `${describeLine(job)} · 길이 ${fmt(lineLength(job))} mm`;
    const del = document.createElement("button");
    del.type = "button";
    del.className = "queue-del";
    del.textContent = "×";
    del.setAttribute("aria-label", `${i + 1}번 작업 삭제`);
    del.disabled = locked;
    del.addEventListener("click", () => removeJob(i));
    const status = document.createElement("span");
    status.className = "queue-status";
    status.setAttribute("role", "img");
    status.setAttribute("aria-label", `상태: ${STATUS_TEXT[job.status]}`);
    const box = document.createElement("span");
    box.className = "queue-box";
    box.setAttribute("aria-hidden", "true");
    const label = document.createElement("span");
    label.textContent = job.status === "running" && job.stage ? `${STATUS_TEXT.running} · ${job.stage}` : STATUS_TEXT[job.status];
    status.append(box, label);
    item.append(num, text, del, status);
    list.append(item);
  });
  const done = state.queue.filter((job) => job.status === "done").length;
  byId("queue-count").textContent = state.queue.length ? `${state.queue.length}개 · 완료 ${done}` : "0개";
  byId("queue-empty").hidden = state.queue.length > 0;
}

function render() {
  const pending = readPending();
  drawBoard(pending);
  renderQueue();
  const info = byId("line-info");
  info.classList.toggle("warn", Boolean(pending.error));
  info.textContent = pending.error ? `⚠ ${pending.error}`
    : pending.line ? `길이 ${fmt(lineLength(pending.line))} mm` : "";
  byId("add").disabled = !pending.line || queueLocked();
  byId("start").disabled = state.queue.length === 0 || queueLocked();
  byId("queue-reset").disabled = state.working || state.queue.some((job) => job.status === "running");
  renderResume();
  pending.points.forEach((point, i) => {
    byId(`p${i + 1}-value`).textContent = point ? `(${fmt(point.x)}, ${fmt(point.y)}) mm` : "누르고 타일 찍기";
  });
  for (const button of document.querySelectorAll(".point-pick")) {
    button.setAttribute("aria-pressed", String(state.picking === Number(button.dataset.point)));
  }
  byId("cut-summary").textContent = !state.board ? ""
    : state.mode === "touch" && !state.picking ? "점 1이나 점 2 버튼을 누른 뒤 타일을 누르세요. 10 mm 격자점에 찍혀요."
    : state.mode === "touch" ? `타일을 누르면 점 ${state.picking}이 찍혀요 (10 mm 격자점).`
    : state.queue.length ? `대기열 ${state.queue.length}개: 작업마다 재단 → 옮기기를 반복하고, 다 끝나면 완료해요.`
    : "좌표 (X, Y)는 지그 원점(왼쪽 위)에서 mm 단위예요.";
  saveState();
  return pending;
}

function addJob() {
  const { line } = readPending();
  if (!line || queueLocked()) return;
  state.queue.push({ ...line, status: "waiting" });
  for (const id of POINT_INPUTS.flat()) byId(id).value = "";
  state.picking = null;
  render();
  if (state.mode === "coord") byId("p1x").focus({ preventScroll: true });
}

// 입력 방식: 좌표 입력(숫자) / 터치 입력(점 버튼 → 타일 누르기). 두 방식은 같은 점 값을 쓴다.
function setMode(mode) {
  state.mode = mode;
  state.picking = null;
  document.querySelector(".hmi").dataset.mode = mode;
  for (const button of document.querySelectorAll(".mode-btn")) {
    button.setAttribute("aria-pressed", String(button.dataset.mode === mode));
  }
  render();
}

// 점 버튼: 누르면 그 점을 찍을 준비(밝아짐). 점 1을 찍으면 자동으로 점 2로 넘어가므로,
// 습관처럼 점 2를 다시 눌러도 꺼지지 않게 누르면 항상 선택만 한다.
function selectPoint(point) {
  state.picking = point;
  render();
}

// 점을 고르지 않고 타일을 눌렀을 때: 가운데 팝업은 타일을 10초 가리므로 쓰지 않고,
// 타일 아래 안내를 주황색으로 바꾸고 점 버튼을 깜빡인다.
function nudgePointButtons() {
  const summary = byId("cut-summary");
  summary.classList.add("warn");
  setTimeout(() => summary.classList.remove("warn"), 1500);
  for (const button of document.querySelectorAll(".point-pick")) {
    button.classList.remove("nudge");
    void button.offsetWidth;
    button.classList.add("nudge");
  }
}

// 타일을 누른 화면 위치 → 타일 mm 좌표 → 가장 가까운 10 mm 격자점.
function boardTap(event) {
  if (state.mode !== "touch" || !state.board) return;
  if (!state.picking) { nudgePointButtons(); return; }
  const svg = byId("board");
  const matrix = svg.getScreenCTM();
  if (!matrix) return;
  const at = new DOMPoint(event.clientX, event.clientY).matrixTransform(matrix.inverse());
  const W = state.board.board_width_mm, H = state.board.board_height_mm;
  const margin = GRID_MM / 2;   // 타일 가장자리 바로 바깥을 눌러도 모서리 격자점으로 받아 준다
  if (at.x < -margin || at.y < -margin || at.x > W + margin || at.y > H + margin) return;
  const snap = (v, max) => Math.min(max, Math.max(0, Math.round(v / GRID_MM) * GRID_MM));
  const [xId, yId] = POINT_INPUTS[state.picking - 1];
  byId(xId).value = String(snap(at.x, W));
  byId(yId).value = String(snap(at.y, H));
  // 점 1을 찍으면 바로 점 2를 찍을 준비로 넘어간다 (사용자 결정). 점 2는 그대로 남아 다시 누르면 옮겨진다.
  if (state.picking === 1) state.picking = 2;
  render();
}

function removeJob(index) {
  if (queueLocked()) return;
  state.queue.splice(index, 1);
  render();
}

// 로그 페이지에 다녀와도 입력값과 대기열이 남도록 이 탭(sessionStorage)에만 기억한다.
const SAVE_KEY = "hmi-queue";
function saveState() {
  const points = Object.fromEntries(POINT_INPUTS.flat().map((id) => [id, byId(id).value]));
  sessionStorage.setItem(SAVE_KEY, JSON.stringify({ mode: state.mode, points, queue: state.queue, resumable: state.resumable }));
}
function restoreState() {
  sessionStorage.removeItem("hmi-inputs");   // 예전 간격·등분 입력값
  try {
    const saved = JSON.parse(sessionStorage.getItem(SAVE_KEY) || "null");
    if (!saved) return;
    for (const [id, value] of Object.entries(saved.points || {})) {
      if (POINT_INPUTS.flat().includes(id) && typeof value === "string") byId(id).value = value;
    }
    const valid = (job) => job && ["x1", "y1", "x2", "y2"].every((k) => Number.isFinite(job[k])) && job.status in STATUS_TEXT;
    state.queue = Array.isArray(saved.queue) ? saved.queue.filter(valid) : [];
    state.resumable = saved.resumable === true && state.queue.length > 0;
    if (saved.mode === "touch" || saved.mode === "coord") {
      state.mode = saved.mode;
      document.querySelector(".hmi").dataset.mode = saved.mode;
      for (const button of document.querySelectorAll(".mode-btn")) button.setAttribute("aria-pressed", String(button.dataset.mode === saved.mode));
    }
  } catch {
    sessionStorage.removeItem(SAVE_KEY);
  }
}

// 대기열의 선을 하나씩 서버(/api/robot/follow-line)로 보내 실제로 재단한다 (12-16부터 safe_arm line_cut.py, 사용자 결정).
let airRun = false;   // 임시 공중 따라가기로 돌았는지 (서버 응답 air)
// 서버가 알려 주는 상태에 따라 각 작업 status를 running → done으로 바꾸고, 재단 중에는 단계(준비·회전·하강·패스 k/P)를 보여 준다.
// 작업 중(묶음 저장 ~ 마지막 선)에는 state.working = true: 화면 초기화 버튼이 꺼진다.
async function startJobs() {
  if (!state.queue.length || queueLocked() || state.working) return;
  state.working = true;
  state.stopRequested = false;
  try {
    await runJobs();
  } finally {
    state.working = false;
    render();
  }
}

// 작업 재개 버튼 (12-17): 비상정지·실패로 멈춘 뒤에만 켜진다. 못 누르는 까닭은 버튼 아랫줄에 보여 준다.
function renderResume() {
  if (!byId("resume")) return;   // 서버 재시작 전(옛 HTML)에는 버튼이 없다. 여기서 멈추면 비상정지·그리퍼까지 안 되므로 건너뛴다
  const can = state.resumable && state.queue.length > 0 && !state.working;
  const blocked = !state.homeAvailable ? "홈 기능 준비 중" : !state.robotConnected ? "로봇 미연결" : state.kickLock ? "킥백 잠금" : "";
  byId("resume").disabled = !can || Boolean(blocked);
  byId("resume-note").textContent = state.goingHome ? "홈으로 가는 중" : can && blocked ? blocked : "홈 후퇴 후 처음부터";
}

// 작업 재개: 홈 후퇴(safe_arm home.py) → 도착하면 대기열을 첫 선부터 다시 재단. 멈춘 선은 이어 자르지 않는다(팀원·사용자 결정 12-17).
async function resumeJobs() {
  if (byId("resume").disabled || state.working) return;
  if (!confirm(`칼을 들고 홈 위치로 간 다음, 대기열 ${state.queue.length}개를 첫 선부터 바로 다시 재단해요.\n로봇 주변에 사람이 없고 판이 지그에 잘 놓여 있나요?`)) return;
  state.working = true;
  state.stopRequested = false;
  state.goingHome = true;
  render();
  try {
    await api("/api/robot/home", { method: "POST" });
    let home = { state: "running" };
    while (home.state === "running") {
      await new Promise((resolve) => setTimeout(resolve, 1000));
      home = await api("/api/robot/home");
    }
    if (home.state === "stopped") throw Object.assign(new Error(stoppedText(home, "홈 후퇴 중 ")), { status: 500 });
    if (home.state !== "done") throw Object.assign(new Error(`홈 후퇴를 못 했어요: ${home.message || "이유를 알 수 없어요."}`), { status: 500 });
    state.goingHome = false;
    if (state.stopRequested) return;   // 홈 도착과 동시에 비상정지를 누른 경우: 재단을 시작하지 않는다
    for (const job of state.queue) { job.status = "waiting"; job.stage = null; }
    await runJobs();
  } catch (error) {
    showMessage(error.status ? error.message : "서버에 연결하지 못했어요. 다시 재단하지 않았어요.", "bad");
  } finally {
    state.working = false;
    state.goingHome = false;
    render();
  }
}

// 화면 초기화 (12-17, 사용자 결정): 대기열 전체(완료·대기)와 점 입력을 비운다. DB 기록·로그는 그대로. 작업 중에는 못 누름.
function resetScreen() {
  if (state.working || state.queue.some((job) => job.status === "running")) return;
  if (!confirm("대기열과 점 입력을 모두 비울까요? (작업 기록·로그는 지워지지 않아요)")) return;
  state.queue = [];
  state.resumable = false;
  state.picking = null;
  airRun = false;
  for (const id of POINT_INPUTS.flat()) byId(id).value = "";
  render();
}

async function runJobs() {
  const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const jobs = state.queue.slice();
  byId("start").disabled = true;
  // 작업 기록: 대기열 전체를 묶음 1개로 DB에 먼저 남기고, 선마다 받은 번호(line_id)로 로봇에 넘긴다.
  try {
    const batch = await api("/api/batches", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ lines: jobs.map(({ x1, y1, x2, y2 }) => ({ x1, y1, x2, y2 })) }) });
    batch.lines.forEach(({ line_id: lineId }, index) => { jobs[index].lineId = lineId; });
  } catch (error) {
    render();
    showMessage(error.status ? error.message : "서버에 연결하지 못했어요. 작업을 시작하지 않았어요.", "bad");
    return;
  }
  state.resumable = false;
  for (const job of jobs) {
    if (state.stopRequested) {   // 선과 선 사이에 비상정지를 누른 경우 (안내는 emergencyStop이 띄움)
      state.resumable = true;
      render();
      return;
    }
    job.status = "running";
    render();
    try {
      await api("/api/robot/follow-line", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ x1: job.x1, y1: job.y1, x2: job.x2, y2: job.y2, line_id: job.lineId }) });
      let result = { state: "running", lines: [] };
      while (result.state === "running") {
        await wait(1000);
        result = await api("/api/robot/follow-line");
        if (result.air) airRun = true;
        const stage = result.stage ? result.stage.text : null;
        if (stage !== job.stage) { job.stage = stage; render(); }
      }
      const where = job.stage ? `${job.stage} · ` : "";
      if (result.state === "stopped") throw Object.assign(new Error(stoppedText(result, where)), { status: 500 });
      if (result.state !== "done") throw Object.assign(new Error(`${where}멈췄어요: ${result.lines.slice(-1)[0] || "로봇 동작이 중단됐어요."}`), { status: 500 });
      job.status = "done";
      job.stage = null;
      render();
    } catch (error) {
      job.status = "waiting";
      job.stage = null;
      state.resumable = true;
      render();
      showMessage(error.status ? error.message : "서버에 연결하지 못했어요.", "bad");
      return;
    }
  }
  showMessage(airRun ? "대기열의 선을 모두 공중으로 따라갔어요(자르지 않음)." : "대기열의 선을 모두 재단했어요.");
}

function setStage(stage) {
  const index = STAGES.indexOf(stage);
  for (const item of document.querySelectorAll(".stages li")) {
    const i = STAGES.indexOf(item.dataset.stage);
    item.classList.toggle("active", item.dataset.stage === stage);
    // 옮기기는 아직 기능이 없어서(팀원 스크립트 기다림) 지나간 단계로도 칠하지 않는다.
    item.classList.toggle("passed", index > 0 && i >= 0 && i < index && !item.classList.contains("pending"));
  }
}

function setLink(id, ok, okText, badText) {
  const node = byId(id);
  node.className = "link " + (ok ? "ok" : "bad");
  node.textContent = ok ? okText : badText;
}

async function pollStatus() {
  try {
    const status = await api("/api/status");
    state.robotConnected = status.robot_connected;
    state.stage = status.stage;
    setLink("server-link", true, "서버 연결됨", "");
    setLink("robot-link", status.robot_connected, "로봇 연결됨", "로봇 미연결");
    setStage(status.stage);
    showKickLock(status.kickback_lock);
    state.kickLock = Boolean(status.kickback_lock);
    state.homeAvailable = status.home_available === true;
  } catch {
    state.robotConnected = false;
    setLink("server-link", false, "", "서버 연결 끊김");
    setLink("robot-link", false, "", "로봇 상태 모름");
  }
  renderResume();
}

// 칼날 방향: 서버가 관절 6개로 계산한 화면 회전각(blade_screen_deg, ↓ = 0, 화면 시계 방향 +).
// J6 하나만 보면 좌표가 바뀌어 J1이 돌 때 틀려서 서버(blade_direction.py)에서 순기구학으로 계산한다.
// 로봇 값이 없거나 1초 넘게 끊기거나 계산할 수 없으면 화살표를 숨긴다(빈 원, 사용자 결정).
const BLADE_POLL_MS = 200;
const BLADE_STALE_S = 1;
function showBlade(rotation) {
  const arrow = byId("blade-arrow");
  // SVG 요소는 hidden 속성(.hidden)이 듣지 않아서 class로 숨긴다.
  arrow.classList.toggle("off", rotation === null);
  if (rotation === null) { byId("blade-angle").textContent = ""; return; }
  arrow.setAttribute("transform", `rotate(${rotation.toFixed(1)})`);
  // 타일 좌표(X→, Y↓) 기준 각도: → 0°, ↓ 90° (자르는 선 방향과 같은 기준)
  const tileDeg = ((90 + rotation) % 360 + 360) % 360;
  byId("blade-angle").textContent = `${tileDeg.toFixed(0)}°`;
}
async function pollBlade() {
  let rotation = null;
  try {
    const pose = await api("/api/robot/pose");
    const fresh = pose.joints_age_s !== null && pose.joints_age_s <= BLADE_STALE_S;
    if (fresh && Number.isFinite(pose.blade_screen_deg)) rotation = pose.blade_screen_deg;
  } catch { /* 서버·ROS 문제면 빈 원 */ }
  showBlade(rotation);
  setTimeout(pollBlade, BLADE_POLL_MS);
}

async function loadConfig() {
  try {
    state.board = await api("/api/hmi/config");
  } catch {
    byId("cut-summary").textContent = "타일 크기를 불러오지 못했어요. 다시 시도하는 중…";
    setTimeout(loadConfig, 3000);
  }
  render();
}

async function emergencyStop() {
  state.stopRequested = true;   // 다음 선·재단을 보내지 않게 먼저 표시
  try {
    await api("/api/estop", { method: "POST" });
    showMessage("로봇에 정지 신호를 보냈어요.", "bad");
  } catch (error) {
    showMessage(error.status ? error.message : "서버에 연결하지 못했어요. 물리 비상정지 버튼을 누르세요.", "bad");
  }
}

for (const id of POINT_INPUTS.flat()) {
  byId(id).addEventListener("input", render);
  byId(id).addEventListener("keydown", (event) => { if (event.key === "Enter" && !byId("add").disabled) addJob(); });
}
byId("add").addEventListener("click", addJob);
for (const button of document.querySelectorAll(".mode-btn")) {
  button.addEventListener("click", () => { if (state.mode !== button.dataset.mode) setMode(button.dataset.mode); });
}
for (const button of document.querySelectorAll(".point-pick")) {
  button.addEventListener("click", () => selectPoint(Number(button.dataset.point)));
}
byId("board").addEventListener("pointerdown", boardTap);
byId("start").addEventListener("click", startJobs);
byId("queue-reset").addEventListener("click", resetScreen);
byId("resume")?.addEventListener("click", resumeJobs);
byId("estop").addEventListener("click", emergencyStop);

// 그리퍼 열기·닫기 (12-16): 서버가 반대쪽 출력을 끄고 이쪽을 켜 둔다(12-17). 열기는 쥔 공구가 떨어질 수 있어 먼저 묻는다. 보내는 동안 두 버튼을 잠깐 끈다.
async function gripper(action) {
  if (action === "open" && !confirm("그리퍼를 열까요? 쥐고 있는 공구(칼·흡착 그리퍼)가 떨어질 수 있어요.")) return;
  const buttons = document.querySelectorAll(".grip-btn");
  buttons.forEach((b) => { b.disabled = true; });
  try {
    // 성공 알림은 띄우지 않는다(사용자 요청 12-16). 실패만 알린다.
    await api("/api/gripper", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action }) });
  } catch (error) {
    showMessage(error.status ? error.message : "서버에 연결하지 못했어요.", "bad");
  } finally {
    buttons.forEach((b) => { b.disabled = false; });
  }
}
for (const button of document.querySelectorAll(".grip-btn")) button.addEventListener("click", () => gripper(button.dataset.grip));

setStage("ready");
restoreState();
void loadConfig();
void pollBlade();
void pollStatus();
setInterval(pollStatus, 1000);
