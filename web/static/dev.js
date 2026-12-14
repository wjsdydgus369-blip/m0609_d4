"use strict";

// 개발자 페이지 (노트북, /analysis). 웹은 로봇을 읽기만 한다.
const byId = (id) => document.getElementById(id);
const POLL_MS = 1000;
const STALE_S = 1;          // 이보다 오래된 관절 값은 끊긴 것으로 본다
// 소모품 최대치 (사용자 시안 그대로). 값은 이 화면에만 있고 새로고침하면 0 (사용자 결정).
// TODO: 작업이 실제로 끝날 때 누적할 방법(무엇을 1회로 셀지)은 로봇 작업 연동 때 정한다.
const SUPPLIES = { blade: { max: 20, unit: "m", digits: 1 }, tape: { max: 20, unit: "회", digits: 0 } };
const used = { blade: 0, tape: 0 };

async function api(path, options = {}) {
  const response = await fetch(path, { cache: "no-store", ...options, signal: AbortSignal.timeout(3000) });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw Object.assign(new Error(body.error || `HTTP ${response.status}`), { status: response.status });
  return body;
}

let toastTimer;
function toast(text, bad = false) {
  const node = byId("toast");
  node.textContent = text;
  node.className = "toast" + (bad ? " bad" : "");
  node.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { node.hidden = true; }, 3000);
}

// 왼쪽 메뉴: 조그 / 시스템
function showView(view) {
  for (const button of document.querySelectorAll(".menu")) {
    button.setAttribute("aria-pressed", String(button.dataset.view === view));
  }
  for (const section of document.querySelectorAll(".view")) section.hidden = section.id !== `view-${view}`;
}

function setRow(id, text, tone) {
  const node = byId(id);
  node.textContent = text;
  node.className = tone || "";
}

// 시스템 > 연결: 지금 쓰는 실제 구성(Flask + ROS 2 discovery server)의 값만 보여 준다.
async function pollSystem() {
  setRow("sys-server", `Flask · ${location.host}`, "ok");
  try {
    const pose = await api("/api/robot/pose");
    const fresh = pose.joints_age_s !== null && pose.joints_age_s <= STALE_S;
    if (pose.ros_error) setRow("sys-robot", `ROS 오류: ${pose.ros_error}`, "bad");
    else setRow("sys-robot", fresh ? "신호 받는 중" : "신호 없음", fresh ? "ok" : "bad");
    setRow("sys-discovery", pose.discovery_server
      ? `${pose.discovery_server} · 도메인 ${pose.domain_id ?? "—"}` : `설정 안 됨 · 도메인 ${pose.domain_id ?? "—"}`);
    const rate = fresh && Number.isFinite(pose.joints_rate_hz) ? ` · ${pose.joints_rate_hz.toFixed(0)} Hz` : "";
    setRow("sys-joints", `${pose.joint_topic}${rate || " · 끊김"}`, fresh ? "ok" : "bad");
    setRow("sys-posx", pose.posx_service_ready ? "준비됨" : "응답 없음", pose.posx_service_ready ? "ok" : "bad");
  } catch {
    setRow("sys-robot", "서버에 연결하지 못했어요", "bad");
    for (const id of ["sys-discovery", "sys-joints", "sys-posx"]) setRow(id, "—");
  }
  setTimeout(pollSystem, POLL_MS);
}

function renderSupply(name) {
  const { max, digits } = SUPPLIES[name];
  const value = used[name];
  const ratio = Math.min(1, value / max);
  byId(`${name}-used`).textContent = value.toFixed(digits);
  const bar = byId(`${name}-bar`);
  bar.style.width = `${ratio * 100}%`;
  bar.parentElement.setAttribute("aria-valuenow", String(value));
  bar.parentElement.classList.toggle("warn", ratio >= 0.8 && ratio < 1);
  bar.parentElement.classList.toggle("full", ratio >= 1);
}

async function emergencyStop() {
  try {
    await api("/api/estop", { method: "POST" });
    toast("비상정지 신호를 보냈어요.");
  } catch (error) {
    toast(error.status ? error.message : "서버에 연결하지 못했어요. 물리 비상정지 버튼을 누르세요.", true);
  }
}

for (const button of document.querySelectorAll(".menu")) button.addEventListener("click", () => showView(button.dataset.view));
for (const button of document.querySelectorAll("[data-reset]")) {
  button.addEventListener("click", () => {
    used[button.dataset.reset] = 0;
    renderSupply(button.dataset.reset);
    toast("교체 완료 — 0으로 바꿨어요.");
  });
}
byId("estop").addEventListener("click", emergencyStop);

showView("system");
for (const name of Object.keys(SUPPLIES)) renderSupply(name);
void pollSystem();
