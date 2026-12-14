"use strict";

const byId = (id) => document.getElementById(id);
const SVG = "http://www.w3.org/2000/svg";
const STAGES = ["ready", "cutting", "moving", "done"];
const state = { board: null, robotConnected: false, robotBusy: false, stage: "ready" };
const fmt = (n) => Number(n.toFixed(2)).toString();

async function api(path, options = {}) {
  const response = await fetch(path, { cache: "no-store", ...options, signal: AbortSignal.timeout(5000) });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw Object.assign(new Error(body.error || `HTTP ${response.status}`), { status: response.status });
  return body;
}

// showMessage(text, tone)는 static/popup.js (가운데 안내 팝업)

function drawBoard() {
  const svg = byId("board");
  svg.replaceChildren();
  if (!state.board) return;
  const W = state.board.board_width_mm;
  const H = state.board.board_height_mm;
  // 타일이 화면을 최대한 채우도록 여백은 치수 글자가 들어갈 만큼만 둔다.
  const fontSize = Math.max(W, H) * 0.028;
  const top = fontSize * 1.7, left = fontSize * 1.7, edge = fontSize * 0.5;
  svg.setAttribute("viewBox", `${-left} ${-top} ${W + left + edge} ${H + top + edge}`);
  // 왼쪽 위 로그 페이지 버튼 자리를 비우도록 타일을 오른쪽으로 붙인다.
  svg.setAttribute("preserveAspectRatio", "xMaxYMid meet");
  const el = (name, attrs, text) => {
    const node = document.createElementNS(SVG, name);
    for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
    if (text) node.textContent = text;
    svg.append(node);
    return node;
  };
  el("rect", { class: "board", x: 0, y: 0, width: W, height: H });
  const labelGap = fontSize * 0.55;
  el("text", { x: W / 2, y: -labelGap, "text-anchor": "middle", "font-size": fontSize }, `${fmt(W)} mm`);
  el("text", { x: -labelGap, y: H / 2, "text-anchor": "middle", "font-size": fontSize,
    transform: `rotate(-90 ${-labelGap} ${H / 2})` }, `${fmt(H)} mm`);
  el("circle", { class: "origin", cx: 0, cy: 0, r: fontSize * 0.35 });
  el("text", { class: "origin-label", x: fontSize * 0.6, y: -labelGap, "font-size": fontSize }, "지그 원점");
}

// 자를 선 입력(두 점 좌표)은 새 디자인으로 다시 만든다. 그때까지 타일만 보여 주고 작업 시작은 막아 둔다.
function render() {
  drawBoard();
  byId("cut-summary").textContent = state.board ? "자를 선 입력은 새로 만드는 중이에요." : "";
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
  const working = state.stage === "cutting" || state.stage === "moving";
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
    byId("cut-summary").textContent = "타일 크기를 불러오지 못했어요. 다시 시도하는 중…";
    setTimeout(loadConfig, 3000);
  }
  render();
}

async function emergencyStop() {
  try {
    await api("/api/estop", { method: "POST" });
    showMessage("비상정지 신호를 보냈어요.", "bad");
  } catch (error) {
    showMessage(error.status ? error.message : "서버에 연결하지 못했어요. 물리 비상정지 버튼을 누르세요.", "bad");
  }
}

byId("robot-toggle").addEventListener("click", toggleRobot);
byId("estop").addEventListener("click", emergencyStop);

setStage("ready");
void loadConfig();
void pollStatus();
setInterval(pollStatus, 2000);
