"use strict";

// 개발자 페이지 (노트북, /analysis). 웹은 로봇을 읽기만 한다.
const byId = (id) => document.getElementById(id);
const POLL_MS = 200;      // 조그 화면 숫자·그림이 따라오도록 0.2초마다 (로봇 상태 페이지와 같음)
const STALE_S = 1;          // 이보다 오래된 값은 끊긴 것으로 본다
const SVG = "http://www.w3.org/2000/svg";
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
    renderJog(pose);
  } catch {
    setRow("sys-robot", "서버에 연결하지 못했어요", "bad");
    for (const id of ["sys-discovery", "sys-joints", "sys-posx"]) setRow(id, "—");
    renderJog(null);
  }
  setTimeout(pollSystem, POLL_MS);
}

// ---------- 조그 (읽기 전용) ----------
const fixed = (v, d = 1) => (Number.isFinite(v) ? v.toFixed(d) : "—");
const isFresh = (age) => age !== null && age !== undefined && age <= STALE_S;

function setText(id, text, stale) {
  const node = byId(id);
  node.textContent = text;
  node.parentElement.classList.toggle("stale", Boolean(stale));
}

function renderJog(pose) {
  const jointsOk = pose && pose.joints_deg && isFresh(pose.joints_age_s);
  const posxOk = pose && pose.posx && isFresh(pose.posx_age_s);
  const forceOk = pose && pose.force && isFresh(pose.force_age_s);
  const doOk = pose && isFresh(pose.gripper_outputs_age_s);

  ["x", "y", "z", "a", "b", "c"].forEach((k, i) => setText(`jog-${k}`, pose?.posx ? fixed(pose.posx[i]) : "—", !posxOk));
  ["sx", "sy", "sz"].forEach((k, i) => setText(`jog-${k}`, pose?.posx ? fixed(pose.posx[i]) : "—", !posxOk));
  ["fx", "fy", "fz"].forEach((k, i) => setText(`jog-${k}`, pose?.force ? fixed(pose.force[i]) : "—", !forceOk));
  for (let i = 0; i < 6; i++) setText(`jog-j${i + 1}`, pose?.joints_deg ? fixed(pose.joints_deg[i].deg) : "—", !jointsOk);
  byId("jog-pose-state").textContent = !pose ? "서버에 연결하지 못했어요."
    : posxOk ? `해석 번호(sol) ${pose.posx_sol ?? "—"}` : pose.posx ? "위치 값이 1초 넘게 안 바뀌었어요 (흐린 숫자 = 마지막 값)." : "로봇 위치를 아직 못 받았어요.";

  for (const output of pose?.gripper_outputs || [{ index: 1 }, { index: 2 }]) {
    const node = byId(`jog-do${output.index}`);
    node.textContent = output.raw === null || output.raw === undefined ? "—" : String(output.raw);
    node.className = doOk ? "" : "stale";
  }
  drawArm(jointsOk ? pose : null, pose);
}

// 로봇팔 그림: 서버가 로봇 모델로 계산한 관절 원점(arm_points_mm, 베이스 기준 mm) + 칼끝(posx).
// 옆모습 = 몸통(J1)이 바라보는 방향으로 편 평면(가로 = 그 방향 거리, 세로 = 높이).
// 위에서 본 모습 = 베이스 X 오른쪽, Y 위쪽(위에서 내려다본 그림, 거울상 아님). 원 = 반지름 1000 mm.
const SIDE = { minH: -300, maxH: 1000, minZ: -100, maxZ: 1000 };
const TOP_R = 1000;
function svgEl(svg, name, attrs, text) {
  const node = document.createElementNS(SVG, name);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  if (text !== undefined) node.textContent = text;
  svg.append(node);
  return node;
}

function drawArm(pose, anyPose) {
  const side = byId("arm-side"), top = byId("arm-top");
  side.replaceChildren(); top.replaceChildren();
  side.setAttribute("viewBox", `${SIDE.minH} ${-SIDE.maxZ} ${SIDE.maxH - SIDE.minH} ${SIDE.maxZ - SIDE.minZ}`);
  for (let h = -200; h <= SIDE.maxH; h += 200) svgEl(side, "line", { class: "grid", x1: h, y1: -SIDE.maxZ, x2: h, y2: -SIDE.minZ });
  for (let z = 0; z <= SIDE.maxZ; z += 200) svgEl(side, "line", { class: z === 0 ? "floor" : "grid", x1: SIDE.minH, y1: -z, x2: SIDE.maxH, y2: -z });
  svgEl(side, "text", { class: "label", x: SIDE.minH + 20, y: -SIDE.maxZ + 140, "font-size": 56 }, "옆면");

  top.setAttribute("viewBox", `${-TOP_R - 20} ${-TOP_R - 20} ${2 * TOP_R + 40} ${2 * TOP_R + 40}`);
  svgEl(top, "circle", { class: "reach", r: TOP_R });
  svgEl(top, "circle", { class: "center", r: 40 });

  byId("arm-state").textContent = pose ? "" : anyPose?.ros_error ? "ROS 오류" : "로봇 신호 없음";
  if (!pose || !pose.arm_points_mm) return;

  const j1 = pose.joints_deg[0].deg * Math.PI / 180;
  const along = ([x, y]) => x * Math.cos(j1) + y * Math.sin(j1);
  const points = [[0, 0, 0], ...pose.arm_points_mm];
  const tcp = pose.posx && isFresh(pose.posx_age_s) ? pose.posx.slice(0, 3) : null;

  // 옆모습: 받침 → 관절들 → (칼끝)
  svgEl(side, "rect", { class: "base", x: -70, y: -90, width: 140, height: 90, rx: 10 });
  for (let i = 1; i < points.length; i++) {
    const a = points[i - 1], b = points[i];
    if (Math.hypot(b[0] - a[0], b[1] - a[1], b[2] - a[2]) < 1) continue;
    svgEl(side, "line", { class: "link", x1: along(a), y1: -a[2], x2: along(b), y2: -b[2] });
  }
  const flange = points[points.length - 1];
  if (tcp) {
    svgEl(side, "line", { class: "tool", x1: along(flange), y1: -flange[2], x2: along(tcp), y2: -tcp[2] });
    svgEl(side, "circle", { class: "tip", cx: along(tcp), cy: -tcp[2], r: 12 });
  }
  for (const i of [2, 3, 4, 6]) svgEl(side, "circle", { class: "joint", cx: along(points[i]), cy: -points[i][2], r: 24 });

  // 위에서 본 모습
  const tx = ([x]) => x, ty = ([, y]) => -y;
  svgEl(top, "line", { class: "link", x1: 0, y1: 0, x2: tx(flange), y2: ty(flange) });
  if (tcp) svgEl(top, "circle", { class: "tip", cx: tx(tcp), cy: ty(tcp), r: 55 });
  svgEl(top, "text", { class: "label", x: 0, y: TOP_R - 160, "text-anchor": "middle", "font-size": 220 }, "평면");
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
    toast("로봇에 정지 신호를 보냈어요.");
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
