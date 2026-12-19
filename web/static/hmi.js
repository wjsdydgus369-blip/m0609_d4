"use strict";

const byId = (id) => document.getElementById(id);
const SVG = "http://www.w3.org/2000/svg";
let jigSegs = [];   // 지그(젠가)가 붙은 변 구간 [x1, y1, x2, y2] 화면 좌표 (12-17 로컬 환경, /api/robot/materials)
let jigMargin = 0, jigLead = 0, jigOver = 0;   // 여유, 점 1 앞 앞당김, 점 2 뒤 연장 mm (positions.py)
// 집어 옮기기 기능 시험 (12-17 로컬 환경): 점 1 자리에 내려 닿고 → 정해진 자리(padPlace, 베이스 x·y)에 내려 놓는다.
let pickBusy = false, pickArmed = 0, pickStage = "", padPlace = null, padTcp = "";
// 자동 공정 (12-17 로컬 환경): 대기열 선 자르기 → 툴 체인지 → 선으로 나뉜 조각을 쓸 부분 자리로 → 커터칼로 (test/auto_process.py)
let taskArmed = 0, taskMissing = [], taskBusy = false;
// 대기열에 넣는 공정 작업(선이 아님, 12-17 사용자): 자동 공정(공구 바꾸기는 그 안에 들어 있음) → "작업 시작"을 눌러야 로봇이 움직인다
const KIND_TEXT = { task: "자동 공정 (고정 선 2개, 공구 바꾸기 포함)" };
// 지그(젠가) 간섭 (line_cut.py·safe_arm_link.jig_hit과 같은 식): 두 점, 점 1 앞 앞당김, 점 2 뒤 연장, 선 가운데를 0.5 mm 간격으로 보며
// 지그가 붙은 변 구간의 바깥쪽(변 안쪽 여유 포함)에 드는 곳이 있으면 그 설명을, 없으면 ""를 돌려준다.
function jigHit(line) {
  if (!jigSegs.length || !state.board) return "";
  const W = state.board.board_width_mm, H = state.board.board_height_mm, m = jigMargin;
  const L = Math.hypot(line.x2 - line.x1, line.y2 - line.y1);
  const ux = (line.x2 - line.x1) / L, uy = (line.y2 - line.y1) / L;
  const n1 = Math.floor(jigLead / 0.5) + 1, n2 = Math.floor(jigOver / 0.5) + 1, n3 = Math.floor(L / 0.5) + 1;
  const points = [[0, "점 1이 지그 간섭 구간이에요"], [L, "점 2가 지그 간섭 구간이에요"]];
  for (let i = 1; i <= n1; i += 1) points.push([-jigLead * i / n1, `점 1 앞 앞당김 ${fmt(jigLead)} mm가 지그에 걸려요`]);
  for (let i = 1; i <= n2; i += 1) points.push([L + jigOver * i / n2, `점 2 뒤 연장 ${fmt(jigOver)} mm가 지그에 걸려요`]);
  for (let i = 1; i < n3; i += 1) points.push([L * i / n3, "선이 지그 간섭 구간을 지나요"]);
  for (const [s, message] of points) {
    const px = line.x1 + ux * s, py = line.y1 + uy * s;
    for (const [x1, y1, x2, y2] of jigSegs) {
      let hit;
      if (y1 === y2) {   // 위·아래 변에 붙은 블록
        const lo = Math.min(x1, x2), hi = Math.max(x1, x2);
        hit = (lo <= 0 || px >= lo - m) && (hi >= W || px <= hi + m) && (y1 === 0 ? py <= m : py >= y1 - m);
      } else {           // 왼쪽·오른쪽 변에 붙은 블록
        const lo = Math.min(y1, y2), hi = Math.max(y1, y2);
        hit = (lo <= 0 || py >= lo - m) && (hi >= H || py <= hi + m) && (x1 === 0 ? px <= m : px >= x1 - m);
      }
      if (hit) return message;
    }
  }
  return "";
}
const STAGES = ["ready", "cutting", "moving", "done"];
const state = { board: null, robotConnected: false, stage: "ready", queue: [], mode: "coord", picking: null, working: false };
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
  if (!response.ok) throw Object.assign(new Error(body.error || `HTTP ${response.status}`), { status: response.status, body });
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
  const JT = jigSegs.length ? 9 : 0;   // 지그(젠가) 블록 그림 두께 mm (12-17 로컬 환경: positions.JIG_KEEPOUT 선분을 변 바깥에 그린다)
  const top = Math.max(fontSize * 1.8, JT + fontSize * 1.4), left = Math.max(fontSize * 2.2, JT + fontSize * 2.2), edge = Math.max(fontSize * 0.8, JT + 1);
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
  jigSegs.forEach(([x1, y1, x2, y2]) => {   // 변 위 선분 → 그 변 바깥쪽에 블록
    const xa = Math.min(x1, x2), xb = Math.max(x1, x2), ya = Math.min(y1, y2), yb = Math.max(y1, y2);
    let r;
    if (ya === yb) r = { x: xa - (xa === 0 ? JT : 0), y: ya === 0 ? -JT : H, width: xb - xa + (xa === 0 ? JT : 0) + (xb === W ? JT : 0), height: JT };
    else r = { x: xa === 0 ? -JT : W, y: ya, width: JT, height: yb - ya };
    el("rect", { class: "jig-block", ...r });
    el("line", { class: "jig-edge", x1, y1, x2, y2 });
  });
  for (let x = GRID_MM; x < W; x += GRID_MM) el("line", { class: "grid", x1: x, y1: 0, x2: x, y2: H });
  for (let y = GRID_MM; y < H; y += GRID_MM) el("line", { class: "grid", x1: 0, y1: y, x2: W, y2: y });
  const gap = fontSize * 0.5;
  for (let x = TICK_MM; x <= W; x += TICK_MM) el("text", { class: "tick", x, y: -gap - JT, "text-anchor": "middle", "font-size": fontSize }, fmt(x));
  for (let y = TICK_MM; y <= H; y += TICK_MM) el("text", { class: "tick", x: -gap - JT, y: y + fontSize * 0.35, "text-anchor": "end", "font-size": fontSize }, fmt(y));
  el("text", { class: "tick", x: W - TICK_MM / 2, y: -gap - JT, "text-anchor": "middle", "font-size": fontSize }, "X →");
  el("text", { class: "tick", x: -gap - JT, y: H - TICK_MM / 2, "text-anchor": "end", "font-size": fontSize }, "Y ↓");
  el("circle", { class: "origin", cx: 0, cy: 0, r: fontSize * 0.35 });
  el("text", { class: "origin-label", x: fontSize * 0.6, y: -gap - JT, "font-size": fontSize }, "지그 원점 (0, 0)");

  // 대기열에 있는 선 (번호 = 자르는 순서)
  state.queue.forEach((job, i) => {
    if (job.kind) return;   // 공정 작업은 그릴 선이 없다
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
    else {   // 12-17(로컬 환경): 대각선 전체가 아니라 지그(젠가) 간섭 구간만 막는다
      const line = { x1: a.x, y1: a.y, x2: b.x, y2: b.y };
      // 12-18 지그 쪽까지 자르기: 재단이면 지그에 걸리는 끝은 수직으로 내려 자른다 → 막지 않고 알려만 준다(못 자르는 선은 넣을 때 서버가 판단).
      //   공중 테스트는 앞당김·연장 그대로 따라가므로 예전처럼 막는다
      const hit = jigHit(line);
      if (hit && runAir) result.error = hit;
      else { result.line = line; result.jig = hit; }
    }
  }
  return result;
}

const lineLength = (j) => Math.hypot(j.x2 - j.x1, j.y2 - j.y1);
const describeLine = (j) => `(${fmt(j.x1)}, ${fmt(j.y1)}) → (${fmt(j.x2)}, ${fmt(j.y2)})`;
const describeShort = (j) => `(${fmt(j.x1)},${fmt(j.y1)})→(${fmt(j.x2)},${fmt(j.y2)})`;
const queueLocked = () => pickBusy || taskBusy || state.queue.some((job) => job.status !== "waiting");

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
    text.textContent = job.kind ? KIND_TEXT[job.kind] : describeShort(job) + (job.plunge ? " · 지그 쪽 수직" : "");
    text.title = job.kind ? KIND_TEXT[job.kind] : `${describeLine(job)} · 길이 ${fmt(lineLength(job))} mm`;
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
    : pending.line ? `길이 ${fmt(lineLength(pending.line))} mm` + (pending.jig ? " · 지그 쪽 끝은 수직으로 내려 잘라요" : "") : "";
  byId("add").disabled = !pending.line || queueLocked();
  // 12-19 사용자 "취소 누르면 작업시작으로 돌아오게": 작업 중에는 이 버튼이 "취소"가 된다
  const cancelMode = state.working && !cancelling;
  byId("start").classList.toggle("cancel", state.working);
  byId("start").textContent = state.working ? (cancelling ? "취소하는 중…" : "취소") : "작업 시작";
  byId("start").disabled = state.working ? !cancelMode : state.queue.length === 0 || queueLocked() || Boolean(state.otherTask);
  byId("queue-reset").disabled = state.working || state.queue.some((job) => job.status === "running");
  byId("queue-clear-done").disabled = state.working || !state.queue.some((job) => job.status === "done");
  // 12-18: 시작 버튼이 왜 꺼졌는지 (마우스를 올리면 보임)
  byId("start").title = state.otherTask ? `다른 곳에서 로봇 작업 중이에요 (${state.otherTask}). 끝나면 켜져요.`
    : !state.queue.length ? "대기열이 비어 있어요. 선을 넣으세요."
    : state.queue.some((job) => job.status === "done") && !state.working ? "끝난 작업이 남아 있어요. \"끝난 것 지우기\"나 \"화면 초기화\"를 누르세요." : "";
  drawPick(pending);
  drawTask(pending);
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

async function addJob() {
  const { line, jig } = readPending();
  if (!line || queueLocked()) return;
  // 12-18 지그 쪽까지 자르기: 지그에 걸리는 선은 서버(로봇 코드의 jig_check)에 물어 못 자르는 선만 막는다
  let plunge = false;
  if (jig) {
    try {
      const { decisions } = await api("/api/robot/jig-check", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ lines: [line] }) });
      if (decisions[0].decision === "blocked") { showMessage(`지그 때문에 못 잘라요: ${decisions[0].why}`, "bad"); return; }
      plunge = decisions[0].decision === "plunge";
      if (decisions[0].decision === "skip") showMessage(`⚠ ${decisions[0].why} (넣기는 해요)`, "warn");
    } catch (error) {
      showMessage(error.status ? error.message : "서버에 연결하지 못했어요.", "bad");
      return;
    }
  }
  state.queue.push({ ...line, status: "waiting", ...(plunge ? { plunge: true } : {}) });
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
  sessionStorage.setItem(SAVE_KEY, JSON.stringify({ mode: state.mode, points, queue: state.queue }));
}
function restoreState() {
  sessionStorage.removeItem("hmi-inputs");   // 예전 간격·등분 입력값
  try {
    const saved = JSON.parse(sessionStorage.getItem(SAVE_KEY) || "null");
    if (!saved) return;
    for (const [id, value] of Object.entries(saved.points || {})) {
      if (POINT_INPUTS.flat().includes(id) && typeof value === "string") byId(id).value = value;
    }
    const valid = (job) => job && (job.kind in KIND_TEXT || ["x1", "y1", "x2", "y2"].every((k) => Number.isFinite(job[k]))) && job.status in STATUS_TEXT;
    state.queue = Array.isArray(saved.queue) ? saved.queue.filter(valid) : [];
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
  try {
    await runJobs();
  } finally {
    state.working = false;
    cancelling = false;
    setPaused(false, false);
    render();
  }
}

// 화면 초기화 (12-17, 사용자 결정): 대기열 전체(완료·대기)와 점 입력을 비운다. DB 기록·로그는 그대로. 작업 중에는 못 누름.
// 12-18 끝난 작업만 지우기: 한 번 돌린 대기열은 잠겨 항목을 못 지웠다 → 완료된 것만 빼면 남은(대기) 작업으로 다시 쓸 수 있다
function clearDone() {
  if (state.working || state.queue.some((job) => job.status === "running")) return;
  const done = state.queue.filter((job) => job.status === "done").length;
  if (!done) return;
  state.queue = state.queue.filter((job) => job.status !== "done");
  airRun = false;
  render();
  showMessage(`끝난 작업 ${done}개를 대기열에서 뺐어요. (기록은 그대로예요)`);
}

function resetScreen() {
  if (state.working || state.queue.some((job) => job.status === "running")) return;
  if (!confirm("대기열과 점 입력을 모두 비울까요? (작업 기록·로그는 지워지지 않아요)")) return;
  state.queue = [];
  state.picking = null;
  airRun = false;
  for (const id of POINT_INPUTS.flat()) byId(id).value = "";
  render();
}

async function runJobs() {
  const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const jobs = state.queue.slice();
  const air = runAir;   // 시작할 때 고른 동작(재단 / 공중 테스트)으로 대기열 전체를 돈다
  airRun = false;
  render();
  // 작업 기록: 대기열 전체를 묶음 1개로 DB에 먼저 남기고, 선마다 받은 번호(line_id)로 로봇에 넘긴다.
  const lineJobs = jobs.filter((job) => !job.kind);   // 공정 작업(자동 공정·공구 바꾸기)은 묶음 기록에 넣지 않는다
  try {
    if (lineJobs.length) {
      const batch = await api("/api/batches", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ lines: lineJobs.map(({ x1, y1, x2, y2 }) => ({ x1, y1, x2, y2 })), material: matSel || undefined }) });
      batch.lines.forEach(({ line_id: lineId }, index) => { lineJobs[index].lineId = lineId; });
    }
  } catch (error) {
    render();
    showMessage(error.status ? error.message : "서버에 연결하지 못했어요. 작업을 시작하지 않았어요.", "bad");
    return;
  }
  // 12-18 사용자 "작업시작하면 공정으로": 재단 모드에서는 대기열의 선 전부를 자동 공정 한 번(/api/robot/task, line_id 포함)으로 돈다
  //   = 자재 집어 지그에 놓기 → 커터칼로 → 고른 선 재단(순서 최적화) → 조각 옮기기 → 공구 정리 후 홈. 공중 테스트는 예전처럼 선마다 따라가기
  const units = [];
  for (const job of jobs) {
    if (!air && !job.kind) {
      const group = units.find((u) => u.group);
      if (group) { group.members.push(job); continue; }
      units.push({ group: true, members: [job] });
    } else units.push({ group: false, members: [job] });
  }
  for (const unit of units) {
    const job = unit.members[0];
    for (const member of unit.members) member.status = "running";
    render();
    try {
      if (unit.group) {   // 고른 선으로 자동 공정
        await api("/api/robot/task", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ material: matSel || undefined, confirm: true,
            lines: unit.members.map(({ x1, y1, x2, y2, lineId }) => ({ x1, y1, x2, y2, line_id: lineId })) }) });
      } else if (job.kind) {   // 자동 공정(빈 선 = 서버의 고정 선). 공구 바꾸기는 공정 안에서 한다
        await api("/api/robot/task", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ material: matSel || undefined, confirm: true, lines: [] }) });
      } else {
        const started = await api("/api/robot/follow-line", { method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ x1: job.x1, y1: job.y1, x2: job.x2, y2: job.y2, line_id: job.lineId, material: matSel || undefined, air: air || undefined }) });
        if (started && started.skipped) { job.status = "done"; render(); showMessage(`⚠ ${started.why}`, "warn"); continue; }   // 12-18 지그 옆 아주 짧은 선
      }
      let result = { state: "running", lines: [] };
      while (result.state === "running") {
        await wait(1000);
        result = await api("/api/robot/follow-line");
        setPaused(result.state === "running" && result.paused, result.state === "running" && result.task && !result.home);
        if (result.paused && result.pause_reason && result.pause_reason !== shownPauseReason) { shownPauseReason = result.pause_reason; showMessage(`⚠ ${result.pause_reason}`, "warn"); }
        if (!result.paused) shownPauseReason = null;
        if (result.air) airRun = true;
        const stage = result.stage ? result.stage.text : null;
        if (stage !== job.stage) { for (const member of unit.members) member.stage = stage; render(); }
      }
      const where = job.stage ? `${job.stage} 단계에서 ` : "";
      if (result.state === "stopped") throw Object.assign(new Error(cancelling ? "작업을 취소했어요(홈으로 돌아감). 다시 하려면 작업 시작을 누르세요." : `${where}비상정지로 작업을 멈췄어요.`), { status: 500 });
      if (result.no_material) throw Object.assign(new Error("⚠ 투입 소재 없음: 지그에 자재가 없어요(공급소가 비었거나 집기 실패). 공구를 정리하고 홈으로 갔어요. 자재를 채운 뒤 다시 작업 시작을 누르세요."), { status: 500 });
      if (result.state !== "done") throw Object.assign(new Error(`${where}멈췄어요: ${result.lines.slice(-1)[0] || "로봇 동작이 중단됐어요."}`), { status: 500 });
      for (const member of unit.members) { member.status = "done"; member.stage = null; }
      render();
    } catch (error) {
      for (const member of unit.members) { member.status = "waiting"; member.stage = null; }
      render();
      showMessage(error.status ? error.message : "서버에 연결하지 못했어요.", "bad");
      return;
    }
  }
  showMessage(airRun ? "대기열의 선을 모두 공중으로 따라갔어요(자르지 않음)." : lineJobs.length === jobs.length ? "대기열의 선으로 자동 공정을 끝냈어요(자재 놓기 → 재단 → 조각 옮기기 → 홈)." : "대기열의 작업을 모두 끝냈어요.");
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
    // 12-18 태스크 간섭: 이 화면이 띄우지 않은 작업(다른 PC·터미널·다른 탭)이 돌면 시작 버튼을 끄고 이유를 보여 준다
    const other = !state.working && !pickBusy && !taskBusy && status.busy ? (status.task_nodes || []).join(", ") || "작업" : "";
    if (other !== (state.otherTask || "")) { state.otherTask = other; render(); }
    setStage(status.stage);
    showKickLock(status.kickback_lock);
  } catch {
    setLink("server-link", false, "", "서버 연결 끊김");
    setLink("robot-link", false, "", "로봇 상태 모름");
  }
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

// 12-19 정지·재개: 정지를 누르면 지금 선(단계)을 끝까지 하고 칼을 공중으로 든 채 기다린다. 재개를 누르면 다음 선부터 이어 간다.
let paused = false;
function setPaused(isPaused, canPause) {
  paused = !!isPaused;
  byId("pause").disabled = !canPause || paused;
  byId("resume").disabled = !paused;
  byId("pause").textContent = paused ? "정지됨" : "정지";
}
async function pauseTask() {
  try {
    await api("/api/robot/pause", { method: "POST" });
    setPaused(true, true);
    showMessage("정지: 지금 하는 선(단계)을 마치면 칼을 들어 올리고 멈춰요. 재개를 누르면 다음 선부터 이어 가요.", "warn");
  } catch (error) { showMessage(error.status ? error.message : "서버에 연결하지 못했어요.", "bad"); }
}
async function resumeTask() {
  try {
    await api("/api/robot/resume", { method: "POST" });
    setPaused(false, true);
    showMessage("재개: 멈춘 다음 단계부터 이어 가요.");
  } catch (error) { showMessage(error.status ? error.message : "서버에 연결하지 못했어요.", "bad"); }
}
byId("pause").addEventListener("click", pauseTask);
byId("resume").addEventListener("click", resumeTask);

async function emergencyStop() {
  try {
    const r = await api("/api/estop", { method: "POST" });
    setPaused(false, false);
    showMessage(r && r.homing ? "비상정지: 작업을 멈췄어요. 칼을 곧게 들어 올린 뒤 홈으로 가요(다시 누르면 그 자리에 멈춤)." : "로봇에 정지 신호를 보냈어요.", "bad");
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
// 12-19 작업 시작 ↔ 취소: 작업 중에 누르면 취소 = 비상정지와 같이 로봇을 멈추고 칼을 곧게 들어 홈으로. 홈에 가면 다시 "작업 시작"
var cancelling = false;
var shownPauseReason = null;   // 12-19 힘 한계로 멈춘 이유를 한 번만 띄운다   // var: render()가 이 줄보다 먼저 불려도 되게
async function startOrCancel() {
  if (!state.working) return startJobs();
  if (cancelling) return;
  cancelling = true;
  render();
  try {
    await api("/api/estop", { method: "POST" });
    setPaused(false, false);
    showMessage("작업을 취소했어요. 칼을 곧게 들어 올린 뒤 홈으로 가요. 홈에 가면 다시 작업 시작을 누를 수 있어요.", "warn");
  } catch (error) {
    cancelling = false;
    render();
    showMessage(error.status ? error.message : "서버에 연결하지 못했어요. 물리 비상정지 버튼을 누르세요.", "bad");
  }
}
byId("start").addEventListener("click", startOrCancel);
byId("queue-reset").addEventListener("click", resetScreen);
byId("queue-clear-done").addEventListener("click", clearDone);
byId("estop").addEventListener("click", emergencyStop);

// 그리퍼 열기·닫기 (12-16): 서버가 출력을 1초 켰다 끈다. 보내는 동안 두 버튼을 잠깐 끈다.
async function gripper(action) {
  const buttons = document.querySelectorAll(".grip-btn");
  buttons.forEach((b) => { b.disabled = true; });
  const send = (force) => api("/api/gripper", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ action, force }) });
  try {
    // 성공 알림은 띄우지 않는다(사용자 요청 12-16). 실패만 알린다.
    try {
      await send(undefined);
    } catch (error) {   // 12-18: 로봇 작업 중이면 서버가 한 번 더 확인을 받는다
      if (!(error.body && error.body.busy_confirm)) throw error;
      if (!confirm(`${error.message}\n그래도 그리퍼를 ${action === "open" ? "열" : "닫을"}까요?`)) return;
      await send(true);
    }
  } catch (error) {
    showMessage(error.status ? error.message : "서버에 연결하지 못했어요.", "bad");
  } finally {
    buttons.forEach((b) => { b.disabled = false; });
  }
}
for (const button of document.querySelectorAll(".grip-btn")) button.addEventListener("click", () => gripper(button.dataset.grip));

setStage("ready");
// 소재 탭 (12-17, 로컬 환경): materials.py 소재 중 하나를 골라 작업 시작 때 같이 보낸다. 고른 값은 이 탭에만 기억
let matSel = sessionStorage.getItem("hmi-material") || "";
async function loadMaterials() {
  let info;
  try { info = await api("/api/robot/materials"); } catch (error) { return; }
  jigSegs = info.jig || [];
  jigMargin = info.jig_margin || 0; jigLead = info.lead_in || 0; jigOver = info.overrun || 0;
  airHeight = info.air_height ?? null;
  padPlace = (info.pad && info.pad.place) || null; padTcp = (info.pad && info.pad.tcp) || "";
  taskMissing = info.task_missing || [];
  drawRunTabs();
  render();
  const names = Object.keys(info.materials || {});
  if (!names.includes(matSel)) matSel = info.current || names[0] || "";
  const draw = () => {
    byId("mat-tabs").innerHTML = names.map((n) => `<button type="button" class="mat-tab" data-mat="${n}" aria-pressed="${n === matSel}">${n}</button>`).join("");
    const m = info.materials[matSel];
    byId("mat-note").textContent = m ? `두께 ${m.thick}mm · ${m.passes}패스 · 끌기 ${m.cut_vel}mm/s · 바닥 남김 ${m.mat_clear}mm` : "";
    byId("mat-tabs").querySelectorAll(".mat-tab").forEach((b) => { b.onclick = () => {
      if (queueLocked()) return;
      matSel = b.dataset.mat; sessionStorage.setItem("hmi-material", matSel); draw(); }; });
  };
  draw();
}

// 동작 탭 (12-17 로컬 환경): 재단 / 공중 테스트. 공중 테스트는 자르지 않고 같은 경로를 지그 윗면 위 airHeight mm로만 지나간다.
// 고른 값은 이 탭에만 기억하고, 새로 열면 재단이다. 대기열이 도는 동안에는 못 바꾼다.
let runAir = false;   // 12-19 사용자 "배포한다고 생각하고 테스트 하는것들 다 제거": 공중 테스트 탭을 숨겼으니 예전 탭 기억(sessionStorage)도 쓰지 않는다
sessionStorage.removeItem("hmi-run");
let airHeight = null;
function drawRunTabs() {
  byId("run-tabs").querySelectorAll(".mat-tab").forEach((b) => {
    b.setAttribute("aria-pressed", String((b.dataset.run === "air") === runAir));
    b.onclick = () => {
      if (queueLocked()) return;
      runAir = b.dataset.run === "air"; sessionStorage.setItem("hmi-run", runAir ? "air" : "cut"); drawRunTabs(); };
  });
  byId("air-note").hidden = !runAir;
  byId("air-note").textContent = `공중 테스트: 자르지 않고 같은 경로를 지그 윗면 위 ${airHeight ?? "?"} mm 높이로만 지나가요.`;
  if (!state.working) byId("start").textContent = runAir ? "공중 테스트 시작" : "작업 시작";
}

// 집어 옮기기 버튼: 흡착 그리퍼(지금은 젠가)를 쥔 채로 시작한다. 한 번 누르면 확인 상태가 되고, 5초 안에 한 번 더 눌러야 로봇이 움직인다.
function drawPick(pending) {
  const point = pending.points[0];
  const button = byId("pick-go");
  const armed = Date.now() < pickArmed;
  button.disabled = !point || queueLocked();
  button.textContent = pickBusy ? `집어 옮기는 중…${pickStage ? ` (${pickStage})` : ""}` : armed ? "한 번 더 누르면 로봇이 움직여요" : "점 1에서 집어 옮기기";
  button.setAttribute("aria-pressed", String(armed));
  byId("pick-note").textContent = `흡착 그리퍼(젠가)를 쥔 채로: 점 1${point ? ` (${fmt(point.x)}, ${fmt(point.y)})` : ""}에 내려 닿고 → 베이스 (${padPlace ? padPlace.join(", ") : "?"})에 내려 놓아요. TCP는 ${padTcp || "?"}로 바뀌어요.`;
}
async function pickPlace() {
  const point = readPending().points[0];
  if (!point || queueLocked()) return;
  if (Date.now() >= pickArmed) { pickArmed = Date.now() + 5000; render(); setTimeout(render, 5100); return; }
  const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  pickArmed = 0; pickBusy = true; pickStage = "";
  render();
  try {
    await api("/api/robot/pick-place", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ x: point.x, y: point.y, confirm: true }) });
    let result = { state: "running", lines: [] };
    while (result.state === "running") {
      await wait(1000);
      result = await api("/api/robot/follow-line");
      const stage = result.stage ? result.stage.text : "";
      if (stage !== pickStage) { pickStage = stage; render(); }
    }
    const last = result.lines.slice(-1)[0] || "";
    if (result.state === "stopped") showMessage("집어 옮기기를 비상정지로 멈췄어요.", "bad");
    else if (result.state !== "done") showMessage(`집어 옮기기가 멈췄어요: ${last || "로봇 동작이 중단됐어요."}`, "bad");
    else showMessage(`집어 옮기기를 끝냈어요. ${result.lines.slice(-2)[0] || ""}`);
  } catch (error) {
    showMessage(error.status ? error.message : "서버에 연결하지 못했어요.", "bad");
  }
  pickBusy = false; pickStage = "";
  render();
}
byId("pick-go").addEventListener("click", pickPlace);

function drawTask(pending) {
  const armed = Date.now() < taskArmed;
  const go = byId("task-go");
  go.disabled = queueLocked() || taskMissing.length > 0;
  go.setAttribute("aria-pressed", String(armed));
  go.textContent = "자동 공정을 대기열에 추가";
  byId("task-note").textContent = `그리퍼로 세워 둔 자재 집어 기울여 지그에 놓기 → 커터칼로 → 고정 선 2개((60,0)→(60,150), (0,90)→(150,70)) 자르기 → 흡착 그리퍼로 → 선으로 나뉜 조각을 쓸 부분 자리로 → 공구 정리 후 홈.`
    + (taskMissing.length ? ` 아직 없는 좌표: ${taskMissing.join(", ")} → 좌표를 넣으면 켜져요.` : "");
}
function runTask() {   // 누르면 대기열에 넣기만 한다 → "작업 시작"을 눌러야 로봇이 움직인다 (12-17 사용자)
  if (queueLocked() || taskMissing.length) return;
  state.queue.push({ kind: "task", status: "waiting" });
  saveState(); render();
}
byId("task-go").addEventListener("click", runTask);

// 12-18 공구 제자리 버튼: 지금 쥔 공구(커터칼·흡착 홀더)를 보관 자리에 내려놓기만 한다. 두 번 눌러야 움직인다.
//   쥔 공구는 서버가 그리퍼 출력·마지막 그리퍼 명령·TCP 이름으로 판단(auto_process와 같음). 모르거나 빈 손이면 꺼진다
const TOOL_TEXT = { knife: "커터칼", pad: "흡착 홀더", none: "빈 손" };
let toolHold = null, toolWhy = "", toolArmed = 0, toolBusy = false;
function drawTool() {
  const button = byId("tool-put");
  const armed = Date.now() < toolArmed;
  const can = (toolHold === "knife" || toolHold === "pad") && !state.working && !toolBusy && !state.otherTask;
  button.disabled = !can;
  button.textContent = toolBusy ? "놓는 중…" : armed ? "한 번 더 누르면 로봇이 움직여요" : toolHold === "knife" || toolHold === "pad" ? `${TOOL_TEXT[toolHold]} 제자리에 놓기` : "쥔 공구 제자리에 놓기";
  button.setAttribute("aria-pressed", String(armed));
  byId("tool-note").textContent = toolHold === null ? `쥔 공구를 몰라요: ${toolWhy || "확인 중"} → 공구를 쥐고 있으면 위 그리퍼 "닫기"를 한 번 누르면 맞춰져요(열기는 누르지 마세요, 공구가 떨어져요). (움직이지 않음)`
    : toolHold === "none" ? "빈 손이에요. 놓을 공구가 없어요."
    : `지금 ${TOOL_TEXT[toolHold]}를 쥐고 있어요. 누르면 보관 자리에 내려놓고 빈 손이 돼요.` + (state.otherTask ? ` (다른 곳에서 ${state.otherTask} 작업 중이라 꺼짐)` : state.working ? " (작업 중이라 꺼짐)" : "");
}
async function pollTool() {
  if (!toolBusy && !state.working) {
    try {
      const tool = await api("/api/robot/tool");
      toolHold = tool.holding; toolWhy = tool.why || "";
    } catch { toolHold = null; toolWhy = "서버에 연결하지 못했어요"; }
    drawTool();
  }
  setTimeout(pollTool, 3000);
}
async function putTool() {
  if (byId("tool-put").disabled) return;
  if (Date.now() >= toolArmed) {
    toolArmed = Date.now() + 5000; drawTool();
    setTimeout(drawTool, 5100);
    return;
  }
  toolArmed = 0; toolBusy = true; drawTool();
  const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  try {
    await api("/api/robot/task", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ tool: "put", confirm: true }) });
    let result = { state: "running", lines: [] };
    while (result.state === "running") { await wait(1000); result = await api("/api/robot/follow-line"); }
    if (result.state === "done") showMessage("공구를 제자리에 놓았어요.");
    else showMessage(`공구 놓기가 멈췄어요: ${result.lines.slice(-1)[0] || result.state}`, "bad");
  } catch (error) {
    showMessage(error.status ? error.message : "서버에 연결하지 못했어요.", "bad");
  } finally {
    toolBusy = false; toolHold = null; toolWhy = "다시 확인 중"; drawTool();
  }
}
byId("tool-put").addEventListener("click", putTool);
void pollTool();


restoreState();
drawRunTabs();
void loadMaterials();
void loadConfig();
void pollBlade();
void pollStatus();
setInterval(pollStatus, 1000);
