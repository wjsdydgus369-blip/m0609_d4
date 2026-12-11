"use strict";

const byId = (id) => document.getElementById(id);
const SVG = "http://www.w3.org/2000/svg";
const STAGES = ["ready", "horizontal", "vertical", "done"];
const AXES = {
  h: { count: byId("h-count"), spacing: byId("h-spacing"), divisions: byId("h-div"), total: byId("h-total"), box: document.querySelector('[data-axis="h"]') },
  v: { count: byId("v-count"), spacing: byId("v-spacing"), divisions: byId("v-div"), total: byId("v-total"), box: document.querySelector('[data-axis="v"]') },
};
const state = { board: null, busy: false, robotConnected: false, robotBusy: false, stage: "ready", mode: "spacing" };
const fmt = (n) => Number(n.toFixed(2)).toString();

async function api(path, options = {}) {
  const response = await fetch(path, { cache: "no-store", ...options, signal: AbortSignal.timeout(5000) });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw Object.assign(new Error(body.error || `HTTP ${response.status}`), { status: response.status });
  return body;
}

// 안내 팝업: 화면 가운데에 띄우고 10초 뒤 자동으로 닫는다. 닫기 버튼으로 바로 끌 수 있다.
const POPUP_MS = 10000;
let popupTimer;
function showMessage(text, tone = "") {
  const popup = byId("popup");
  clearTimeout(popupTimer);
  if (!text) { popup.hidden = true; return; }
  byId("popup-text").textContent = text;
  popup.className = "popup" + (tone ? " " + tone : "");
  popup.hidden = false;
  const bar = byId("popup-bar");
  bar.classList.remove("run");
  void bar.offsetWidth; // 카운트다운 막대를 처음부터 다시 시작
  bar.classList.add("run");
  popupTimer = setTimeout(() => { popup.hidden = true; }, POPUP_MS);
}

// 보드 길이: 가로 컷(═)은 위→아래로 쌓이므로 보드 세로 길이, 세로 컷(║)은 보드 가로 길이 기준이다.
function axisLength(axis) {
  return axis === "h" ? state.board.board_height_mm : state.board.board_width_mm;
}

// 등분 기준: N등분이면 보드 안쪽에 선 N-1개를 길이/N 간격으로 긋는다(끝선 없음). N은 1 이상, 1이면 안 자른다.
function readEqualAxis(axis) {
  const raw = AXES[axis].divisions.value;
  const n = raw === "" ? NaN : Number(raw);
  const result = { count: n - 1, divisions: n, spacing: null, error: "", lines: [] };
  if (!Number.isInteger(n) || n < 1) { result.error = "등분 수는 1 이상의 정수"; result.count = NaN; return result; }
  if (n === 1 || !state.board) return result;
  result.spacing = axisLength(axis) / n;
  for (let i = 1; i < n; i++) result.lines.push(i * result.spacing);
  return result;
}

function readAxis(axis) {
  if (state.mode === "equal") return readEqualAxis(axis);
  const { count, spacing } = AXES[axis];
  const n = count.value === "" ? NaN : Number(count.value);
  const s = spacing.value === "" ? null : Number(spacing.value);
  const result = { count: n, spacing: s, error: "", lines: [] };
  if (!Number.isInteger(n) || n < 0) { result.error = "횟수는 0 이상의 정수"; return result; }
  if (n === 0) return result;
  if (s === null) { result.error = "간격을 입력하세요"; return result; }
  if (!Number.isFinite(s) || s <= 0) { result.error = "간격은 0보다 커야 해요"; return result; }
  if (state.board) {
    const length = axisLength(axis);
    if (n * s > length + 1e-9) {
      result.error = `${fmt(n * s)}mm > 작업 공간 ${fmt(length)}mm`;
      return result;
    }
  }
  // 첫 선은 시작점(왼쪽 위)에서 간격 1개만큼 떨어진 곳, 마지막 선은 보드 끝까지 허용.
  for (let i = 1; i <= n; i++) result.lines.push(i * s);
  return result;
}

function drawBoard(h, v) {
  const svg = byId("board");
  svg.replaceChildren();
  if (!state.board) return;
  const W = state.board.board_width_mm;
  const H = state.board.board_height_mm;
  // 보드가 화면을 최대한 채우도록 여백은 치수 글자가 들어갈 만큼만 둔다.
  const fontSize = Math.max(W, H) * 0.028;
  const top = fontSize * 1.7, left = fontSize * 1.7, edge = fontSize * 0.5;
  svg.setAttribute("viewBox", `${-left} ${-top} ${W + left + edge} ${H + top + edge}`);
  // 왼쪽 위 로그 페이지 버튼 자리를 비우도록 보드를 오른쪽으로 붙인다.
  svg.setAttribute("preserveAspectRatio", "xMaxYMid meet");
  const el = (name, attrs, text) => {
    const node = document.createElementNS(SVG, name);
    for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
    if (text) node.textContent = text;
    svg.append(node);
    return node;
  };
  el("rect", { class: "board", x: 0, y: 0, width: W, height: H });
  for (const y of h.lines) el("line", { class: "cut", x1: 0, y1: y, x2: W, y2: y });
  for (const x of v.lines) el("line", { class: "cut", x1: x, y1: 0, x2: x, y2: H });
  const labelGap = fontSize * 0.55;
  el("text", { x: W / 2, y: -labelGap, "text-anchor": "middle", "font-size": fontSize }, `${fmt(W)} mm`);
  el("text", { x: -labelGap, y: H / 2, "text-anchor": "middle", "font-size": fontSize,
    transform: `rotate(-90 ${-labelGap} ${H / 2})` }, `${fmt(H)} mm`);
  el("circle", { class: "origin", cx: 0, cy: 0, r: fontSize * 0.35 });
  el("text", { class: "origin-label", x: fontSize * 0.6, y: -labelGap, "font-size": fontSize }, "시작점");
}

function render() {
  const h = readAxis("h");
  const v = readAxis("v");
  for (const [key, result] of [["h", h], ["v", v]]) {
    const axis = AXES[key];
    axis.box.classList.toggle("invalid", Boolean(result.error));
    axis.box.classList.toggle("unused", result.count === 0);
    if (result.error) axis.total.textContent = "⚠ " + result.error;
    else if (!state.board || result.count === 0) axis.total.textContent = result.count === 0 ? "자르지 않음" : "";
    else if (state.mode === "equal") axis.total.textContent = `선 ${result.count}개 · 간격 ${fmt(result.spacing)} mm (자동 계산)`;
    else axis.total.textContent = `마지막 선 ${fmt(result.count * result.spacing)} / ${fmt(axisLength(key))} mm`;
  }
  drawBoard(h, v);

  const summary = byId("cut-summary");
  const nothing = !h.error && !v.error && h.count + v.count === 0;
  const invalid = Boolean(h.error || v.error);
  summary.classList.toggle("warn", invalid);
  if (invalid) summary.textContent = "⚠ 작업 공간을 넘거나 입력이 잘못됐어요. 이대로는 시작할 수 없어요.";
  else if (nothing) summary.textContent = state.mode === "equal" ? "가로나 세로 중 하나는 2등분 이상 입력하세요." : "자를 횟수와 간격을 입력하세요.";
  else if (h.count && v.count) summary.textContent = `가로 ${h.count}줄 → 세로 ${v.count}줄 순서로 자릅니다.`;
  else summary.textContent = h.count ? `가로 ${h.count}줄만 자릅니다.` : `세로 ${v.count}줄만 자릅니다.`;

  byId("start").disabled = !state.board || invalid || nothing || state.busy;
  saveInputs();
  return { h, v, ok: state.board && !invalid && !nothing };
}

function setStage(stage) {
  const index = STAGES.indexOf(stage);
  for (const item of document.querySelectorAll(".stages li")) {
    const i = STAGES.indexOf(item.dataset.stage);
    item.classList.toggle("active", item.dataset.stage === stage);
    item.classList.toggle("passed", index > 0 && i >= 0 && i < index);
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
    renderRobotButton(true);
  } catch {
    setLink("server-link", false, "", "서버 연결 끊김");
    setLink("robot-link", false, "", "로봇 상태 모름");
    renderRobotButton(false);
  }
}

// 연결돼 있으면 "로봇 연결 해제", 아니면 "로봇 연결"
function renderRobotButton(serverOk) {
  const button = byId("robot-toggle");
  button.textContent = state.robotConnected ? "로봇 연결 해제" : "로봇 연결";
  button.classList.toggle("connected", state.robotConnected);
  button.disabled = !serverOk || state.robotBusy;
}

async function toggleRobot() {
  const working = state.stage === "horizontal" || state.stage === "vertical";
  if (state.robotConnected && working
    && !confirm("작업 중이에요. 연결을 해제하면 작업을 중단하고 실패로 기록해요.\n정말 해제할까요?")) return;
  state.robotBusy = true;
  renderRobotButton(true);
  try {
    if (state.robotConnected) {
      const result = await api("/api/robot/disconnect", { method: "POST" });
      showMessage(result.failed_jobs ? "작업을 중단하고 실패로 기록한 뒤 연결을 해제했어요." : "로봇 연결을 해제했어요.", result.failed_jobs ? "warn" : "");
    } else {
      await api("/api/robot/connect", { method: "POST" });
      showMessage("로봇에 연결했어요.");
    }
  } catch (error) {
    showMessage(error.status ? error.message : "서버에 연결하지 못했어요.", "bad");
  } finally {
    state.robotBusy = false;
    await pollStatus();
  }
}

async function loadConfig() {
  try {
    state.board = await api("/api/hmi/config");
  } catch {
    byId("cut-summary").textContent = "보드 크기를 불러오지 못했어요. 다시 시도하는 중…";
    setTimeout(loadConfig, 3000);
  }
  render();
}

async function startJob() {
  const { h, v, ok } = render();
  if (!ok) return;
  state.busy = true;
  render();
  try {
    const job = await api("/api/jobs", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(state.mode === "equal"
        ? { mode: "equal", h_divisions: h.divisions, v_divisions: v.divisions }
        : { mode: "spacing", h_count: h.count, h_spacing_mm: h.count ? h.spacing : null,
          v_count: v.count, v_spacing_mm: v.count ? v.spacing : null }),
    });
    showMessage(`작업 #${job.job_id} — ${job.message}`, job.status === "not_sent" ? "warn" : "");
  } catch (error) {
    showMessage(error.status ? error.message : "서버에 연결하지 못했어요. 신호를 보내지 않았어요.", "bad");
  } finally {
    state.busy = false;
    render();
  }
}

async function emergencyStop() {
  try {
    await api("/api/estop", { method: "POST" });
    showMessage("비상정지 신호를 보냈어요.", "bad");
  } catch (error) {
    showMessage(error.status ? error.message : "서버에 연결하지 못했어요. 물리 비상정지 버튼을 누르세요.", "bad");
  }
}

for (const button of document.querySelectorAll("[data-step]")) {
  const input = button.parentElement.querySelector("input");
  button.addEventListener("click", () => {
    const current = Number.isInteger(Number(input.value)) ? Number(input.value) : 0;
    input.value = Math.max(Number(input.min), current + Number(button.dataset.step));
    render();
  });
}
for (const input of document.querySelectorAll(".axis input")) input.addEventListener("input", render);
function setMode(mode) {
  state.mode = mode;
  document.querySelector(".hmi").dataset.mode = mode;
  for (const button of document.querySelectorAll(".mode-btn")) {
    button.setAttribute("aria-pressed", String(button.dataset.mode === mode));
  }
}

// 로그 페이지에 다녀와도 입력값이 남도록 이 탭(sessionStorage)에만 기억한다.
const SAVE_KEY = "hmi-inputs";
function saveInputs() {
  const values = Object.fromEntries([...document.querySelectorAll(".axis input")].map((input) => [input.id, input.value]));
  sessionStorage.setItem(SAVE_KEY, JSON.stringify({ mode: state.mode, values }));
}
function restoreInputs() {
  try {
    const saved = JSON.parse(sessionStorage.getItem(SAVE_KEY) || "null");
    if (!saved) return;
    for (const [id, value] of Object.entries(saved.values || {})) {
      const input = byId(id);
      if (input && typeof value === "string") input.value = value;
    }
    if (saved.mode === "spacing" || saved.mode === "equal") setMode(saved.mode);
  } catch {
    sessionStorage.removeItem(SAVE_KEY);
  }
}

for (const button of document.querySelectorAll(".mode-btn")) {
  button.addEventListener("click", () => {
    if (state.mode === button.dataset.mode) return;
    setMode(button.dataset.mode);
    showMessage("");
    render();
  });
}
byId("start").addEventListener("click", startJob);
byId("robot-toggle").addEventListener("click", toggleRobot);
byId("popup-close").addEventListener("click", () => showMessage(""));
byId("estop").addEventListener("click", emergencyStop);

setStage("ready");
restoreInputs();
void loadConfig();
void pollStatus();
setInterval(pollStatus, 2000);
