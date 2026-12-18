"use strict";

// 개발자 페이지 (노트북, /analysis). 웹은 로봇을 읽기만 한다.
const byId = (id) => document.getElementById(id);
const POLL_MS = 200;      // 조그 화면 숫자·그림이 따라오도록 0.2초마다 (로봇 상태 페이지와 같음)
const STALE_S = 1;          // 이보다 오래된 값은 끊긴 것으로 본다
const SVG = "http://www.w3.org/2000/svg";
// 소모품 최대치 (사용자 시안 그대로). 값은 이 화면에만 있고 새로고침하면 0 (사용자 결정).
// 칼날: 서버가 세는 끈 거리(mm, /api/supplies). 교체 기준 100 mm(사용자 12-16). 양면테이프: 재단한 타일 수, 기준 20회(12-17).
const SUPPLIES = { blade: { max: 100, unit: "mm", digits: 1 }, tape: { max: 20, unit: "회", digits: 0 } };
const used = { blade: 0, tape: 0 };
const resetAt = { blade: 0, tape: 0 };   // "교체 완료" 누른 때의 누적값. 화면에서만 빼고 저장 안 함(새로고침하면 처음부터)

async function api(path, options = {}) {
  const response = await fetch(path, { cache: "no-store", ...options, signal: AbortSignal.timeout(3000) });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw Object.assign(new Error(body.error || `HTTP ${response.status}`), { status: response.status, body });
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
  if (view.startsWith("analysis-")) void loadAnalysis();
  if (view === "cutting") { void loadCutConfig(); void pollLastRun(); void loadDbMaterials(); }
  if (view === "records") void loadRecords();
  if (view === "transfer") void loadTransfers();
  if (view === "jobs" && window.loadJobs) void loadJobs();
  if (view === "rls") void loadRls();
  if (view === "system" && window.loadEvents) void loadEvents();   // 처음 열 때는 dev_records.js가 아직 안 읽혀서 거기서 부른다
}

function setRow(id, text, tone) {
  const node = byId(id);
  node.textContent = text;
  node.className = tone || "";
}

// 시스템 > 연결: 지금 쓰는 실제 구성(Flask + ROS 2 discovery server)의 값만 보여 준다.
// 킥백 잠금(line_cut.py가 킥백으로 멈추면 생김): 2초마다. 웹에서는 풀지 않는다(사용자 결정 12-16).
async function pollKickLock() {
  try {
    const { kickback_lock: lock } = await api("/api/status");
    if (!lock) setRow("sys-kick", "없음", "ok");
    else setRow("sys-kick", lock.raw ? `잠김 · ${lock.raw}`
      : `잠김 · ${lock.time || ""} ${lock.material || ""} → 칼·자재·고정 확인 후 ./safe_arm.sh kick-ack`, "bad");
  } catch {
    setRow("sys-kick", "—");
  }
  setTimeout(pollKickLock, 2000);
}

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
    if (pose.alarm_topics) setRow("sys-alarm", `${pose.alarm_topics.join(" · ")} 듣는 중${pose.alarms?.length ? ` · 이번 실행 ${pose.alarms.length}건` : ""}`, "ok");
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

// ── 데이터 분석: /api/analysis (선 결과 집계, 읽기 전용). 메뉴가 열려 있을 때만 30초마다 새로 읽는다. ──
const ANALYSIS_REFRESH_MS = 30000;
const RESULT_NAMES = { completed: "완료", failed: "실패", aborted: "중단", running: "작업 중" };
const ORDER_NAMES = { planned: "계획", running: "작업 중", done: "완료", stopped: "멈춤" };
let period = "7d";
let analysisTimer;
const analysisOpen = () => !!document.querySelector(".view.analysis:not([hidden])");
let lastDaily = [];

const el = (tag, attrs = {}, text) => {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  if (text !== undefined) node.textContent = text;
  return node;
};
const kst = (iso) => {   // 서버 시각(UTC) → 한국 시간 "12-15 18:16"
  if (!iso) return "—";
  const d = new Date(new Date(iso).getTime() + 9 * 3600 * 1000);
  const two = (n) => String(n).padStart(2, "0");
  return `${two(d.getUTCMonth() + 1)}-${two(d.getUTCDate())} ${two(d.getUTCHours())}:${two(d.getUTCMinutes())}`;
};
const chip = (status, names = RESULT_NAMES) => el("span", { class: `chip ${status}` }, names[status] || status);

async function loadAnalysis() {
  clearTimeout(analysisTimer);
  if (!analysisOpen()) return;
  try {
    const data = await api(`/api/analysis?period=${period}`);
    renderAnalysis(data);
  } catch (error) {
    toast(error.status ? error.message : "분석 자료를 받지 못했어요.", true);
  }
  analysisTimer = setTimeout(loadAnalysis, ANALYSIS_REFRESH_MS);
}

function renderAnalysis(data) {
  const s = data.summary;
  byId("kpi-rate").textContent = s.success_rate === null ? "—" : `${Math.round(s.success_rate * 100)}%`;
  byId("kpi-rate-note").textContent = s.finished ? `끝난 선 ${s.finished}개 중 완료` : "끝난 선 없음";
  for (const key of ["completed", "failed", "aborted", "estops"]) byId(`kpi-${key}`).textContent = s[key];
  byId("ana-range").textContent = `${data.from} ~ ${data.to}` + (s.running ? ` · 지금 작업 중인 선 ${s.running}개` : "");
  lastDaily = data.daily;
  drawDaily(data.daily);
  fillDailyTable(data.daily);
  renderCauses(data.causes);
  renderOrders(data.orders, data.shapes);
  renderProblems(data.problems);
  renderCompare(data.compare);
}

// 조건별 비교: 방향별 결과(성공률 막대 + 힘)와 로봇 관통 판정 vs 사람 확인
const fmtN = (v) => (v === null || v === undefined ? "—" : `${v.toFixed(1)} N`);
function renderCompare(c) {
  byId("cmp-note").textContent = c.cut_lines
    ? `이 기간 실제 재단으로 끝난 선 ${c.cut_lines}개. 시도가 적은 방향은 숫자를 그대로 믿기 어려워요. ↘ ↖ 대각선은 12-16 ~ 12-17에 임시로 막혀 있어서 그 사이 기록이 없어요.`
    : "이 기간에 실제 재단으로 끝난 선이 아직 없어요.";
  byId("cmp-directions").replaceChildren(...c.directions.map((d) => {
    const row = el("tr");
    const rate = el("td");
    if (d.success_rate === null) rate.textContent = "—";
    else {
      const wrap = el("div", { class: "progress" });
      const bar = el("div", { class: `bar${d.success_rate < 0.5 ? " full" : d.success_rate < 0.8 ? " warn" : ""}` });
      bar.append(Object.assign(el("span"), { style: `width:${d.success_rate * 100}%` }));
      wrap.append(bar, el("span", {}, `${Math.round(d.success_rate * 100)}%`));
      rate.append(wrap);
    }
    row.append(el("td", { class: "dir" }, d.dir), el("td", { class: "num" }, String(d.tries)),
      el("td", { class: "num" }, String(d.completed)), el("td", { class: "num" }, String(d.failed)),
      el("td", { class: "num" }, String(d.aborted)), rate,
      el("td", { class: "num" }, fmtN(d.side_max_mean_n)), el("td", { class: "num" }, fmtN(d.along_mean_n)));
    if (!d.tries) row.classList.add("empty");
    return row;
  }));
  const t = c.through;
  byId("cmp-agree").textContent = t.agreement === null ? "—" : `${Math.round(t.agreement * 100)}%`;
  byId("cmp-agree-note").textContent = t.judged
    ? `판정 있는 타일 ${t.judged}개 중` + (t.unknown ? ` · 로봇 판정 없는 타일 ${t.unknown}개 뺌` : "")
    : (t.unknown ? `로봇 판정 없는 타일 ${t.unknown}개뿐` : "결과 입력한 타일 없음");
  for (const key of ["yes_yes", "yes_no", "no_yes", "no_no"]) byId(`cmp-${key}`).textContent = t[key];
  lastCompare = c;
  renderMaterials(c.materials);
  drawCompareCharts(c);
  const yesNo = (v) => (v ? "관통" : "덜 잘림");
  byId("cmp-mismatches").replaceChildren(...(t.mismatches.length ? t.mismatches.map((m) =>
    el("li", {}, `주문 #${m.order_id} · ${m.tile_no}번 타일 — 로봇 ${yesNo(m.robot)}, 사람 ${yesNo(m.human)}`))
    : [el("li", { class: "none" }, "없어요")]));
}

// 세로 눈금: 선 개수라 1, 2, 5, 10… 정수 간격만
function niceStep(max) {
  for (const base of [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000]) if (max / base <= 5) return base;
  return Math.ceil(max / 5);
}

// 날짜별 쌓은 막대: 아래부터 완료 · 실패 · 중단, 조각 사이 2px 틈, 맨 위 조각만 위쪽 모서리 둥글게
function drawDaily(daily) {
  const svg = byId("daily-chart");
  svg.replaceChildren();
  hideTip();   // 다시 그리면 예전 막대의 말풍선은 닫는다
  const width = svg.clientWidth || 800;
  const height = svg.clientHeight || 220;
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  const pad = { left: 34, right: 8, top: 10, bottom: 24 };
  const plotW = width - pad.left - pad.right;
  const plotH = height - pad.top - pad.bottom;
  const max = Math.max(0, ...daily.map((d) => d.completed + d.failed + d.aborted));
  const step = niceStep(Math.max(max, 1));
  const top = Math.max(step, Math.ceil(max / step) * step);
  const y = (v) => pad.top + plotH - (v / top) * plotH;
  const add = (name, attrs, text) => {
    const node = document.createElementNS(SVG, name);
    for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
    if (text !== undefined) node.textContent = text;
    svg.append(node);
    return node;
  };
  for (let v = 0; v <= top; v += step) {
    add("line", { class: "grid", x1: pad.left, x2: width - pad.right, y1: y(v), y2: y(v) });
    add("text", { class: "axis-label", x: pad.left - 6, y: y(v) + 4, "text-anchor": "end" }, String(v));
  }
  if (!max) add("text", { class: "empty-label", x: pad.left + plotW / 2, y: pad.top + plotH / 2, "text-anchor": "middle" }, "이 기간에 끝난 선이 없어요");
  const slot = plotW / daily.length;
  const barW = Math.max(4, Math.min(36, slot * 0.6));
  const labelEvery = Math.ceil(daily.length / Math.max(1, Math.floor(plotW / 56)));
  daily.forEach((d, i) => {
    const cx = pad.left + slot * (i + 0.5);
    const parts = ["completed", "failed", "aborted"].filter((key) => d[key] > 0);
    let base = 0;
    parts.forEach((key, j) => {
      const y0 = y(base);
      const y1 = y(base + d[key]);
      base += d[key];
      const gap = j < parts.length - 1 ? 2 : 0;   // 위 조각과의 틈
      const h = Math.max(1, y0 - y1 - gap);
      const x = cx - barW / 2;
      const r = j === parts.length - 1 ? Math.min(4, barW / 2, h) : 0;
      const yTop = y1 + gap;
      add("path", {
        class: `seg-${key}`,
        d: `M${x},${y0} V${yTop + r} Q${x},${yTop} ${x + r},${yTop} H${x + barW - r} Q${x + barW},${yTop} ${x + barW},${yTop + r} V${y0} Z`,
      });
    });
    const last = i === daily.length - 1;
    // 마지막 날은 늘 적되, 바로 앞에 적은 날과 겹치면 앞 것을 적지 않는다
    if ((i % labelEvery === 0 && (last || daily.length - 1 - i >= labelEvery)) || last) {
      add("text", { class: "axis-label", x: cx, y: height - 6, "text-anchor": "middle" }, d.day.slice(5));
    }
    const hit = add("rect", { class: "hit", x: cx - slot / 2, y: pad.top, width: slot, height: plotH });
    hit.addEventListener("pointerenter", () => showTip(d, cx, width));
    hit.addEventListener("pointerleave", hideTip);
  });
}

function showTip(d, cx, width) {
  const tip = byId("chart-tip");
  tip.replaceChildren(el("b", {}, d.day));
  for (const key of ["completed", "failed", "aborted"]) {
    const row = el("div");
    const name = el("span");
    name.append(el("i", { class: `dot ${key === "completed" ? "ok" : key === "failed" ? "fail" : "abort"}` }), RESULT_NAMES[key]);
    row.append(name, el("span", {}, String(d[key])));
    tip.append(row);
  }
  tip.hidden = false;
  const left = Math.min(Math.max(cx - tip.offsetWidth / 2, 0), width - tip.offsetWidth);
  tip.style.left = `${left}px`;
  tip.style.top = "0px";
}
function hideTip() { byId("chart-tip").hidden = true; }

function fillDailyTable(daily) {
  const body = byId("daily-table").querySelector("tbody");
  body.replaceChildren(...[...daily].reverse().map((d) => {
    const row = el("tr");
    row.append(el("td", {}, d.day), el("td", { class: "num" }, String(d.completed)),
      el("td", { class: "num" }, String(d.failed)), el("td", { class: "num" }, String(d.aborted)));
    return row;
  }));
}

function renderCauses(causes) {
  const list = byId("causes");
  if (!causes.length) { list.replaceChildren(el("li", { class: "none" }, "이 기간에 멈춘 선이 없어요")); return; }
  const max = Math.max(...causes.map((c) => c.failed + c.aborted));
  list.replaceChildren(...causes.map((c) => {
    const li = el("li");
    const head = el("div", { class: "cause-head" });
    const parts = [c.failed && `실패 ${c.failed}`, c.aborted && `중단 ${c.aborted}`].filter(Boolean).join(" · ");
    head.append(el("span", {}, c.cause), el("b", {}, parts));
    const bar = el("div", { class: "cause-bar" });
    if (c.failed) bar.append(Object.assign(el("i", { class: "failed" }), { style: `width:${(c.failed / max) * 100}%` }));
    if (c.aborted) bar.append(Object.assign(el("i", { class: "aborted" }), { style: `width:${(c.aborted / max) * 100}%` }));
    li.append(head, bar);
    return li;
  }));
}

function noneRow(columns, text) {
  const row = el("tr", { class: "none" });
  row.append(el("td", { colspan: String(columns) }, text));
  return row;
}

function renderOrders(orders, shapes) {
  const body = byId("orders");
  body.replaceChildren(...(orders.length ? orders.map((o) => {
    const row = el("tr");
    const progress = el("div", { class: "progress" });
    const bar = el("div", { class: "bar" });
    bar.append(Object.assign(el("span"), { style: `width:${(o.done_tiles / o.total_tiles) * 100}%` }));
    progress.append(bar, el("span", {}, `${o.done_tiles} / ${o.total_tiles}장`));
    const cell = el("td"); cell.append(progress);
    const state = el("td"); state.append(chip(o.status, ORDER_NAMES));
    const tries = o.problem_tries ? `${o.tries} (멈춤 ${o.problem_tries})` : String(o.tries);
    row.append(el("td", {}, `#${o.order_id}`), el("td", {}, kst(o.created_at)), cell, el("td", { class: "num" }, tries), state);
    return row;
  }) : [noneRow(5, "이 기간에 접수된 주문이 없어요")]));
  byId("shapes").replaceChildren(...(shapes.length ? shapes.map((sh) => {
    const row = el("tr");
    row.append(el("td", {}, sh.tile_type), el("td", { class: "num" }, String(sh.tries)), el("td", { class: "num" }, String(sh.completed)),
      el("td", { class: "num" }, `${Math.round((sh.completed / sh.tries) * 100)}%`));
    return row;
  }) : [noneRow(4, "아직 끝난 타일 시도가 없어요")]));
}

function renderProblems(problems) {
  byId("problems").replaceChildren(...(problems.length ? problems.map((p) => {
    const row = el("tr");
    const where = p.order_id ? `주문 #${p.order_id} · ${p.tile_no}번 타일${p.tile_type ? ` (${p.tile_type})` : ""}` : `작업 페이지 · 묶음 ${p.batch_id}`;
    const result = el("td"); result.append(chip(p.status));
    const [x1, y1, x2, y2] = p.line.map((v) => Math.round(v));
    row.append(el("td", { class: "num" }, `#${p.line_id}`), el("td", {}, kst(p.at)), result, el("td", {}, where),
      el("td", {}, `(${x1}, ${y1}) → (${x2}, ${y2})`), el("td", { class: "msg" }, p.message || "—"));
    return row;
  }) : [noneRow(6, "이 기간에 멈춘 선이 없어요")]));
}

// ── 재단: safe_arm 설정값(/api/cutting/config)과 마지막 실행(/api/robot/last-run). 메뉴가 열려 있을 때만 읽는다. ──
const PARAM_NAMES = {   // params.py 주석 그대로
  TCP_NAME: ["TP에서 선택돼 있어야 하는 TCP", ""], CONTACT_N: ["접촉으로 보는 |Fz|", "N"],
  SIDE_LIMIT: ["끌기 중 수평 힘 한계", "N"], Z_LIMIT: ["끌기 중 Z 힘 한계", "N"],
  APPROACH_H: ["이 높이(지그 z)까지 빠르게, 아래는 접촉 찾기", "mm"], MAX_DESCENT: ["접촉 찾기 최대 하강", "mm"],
  APPROACH_VEL: ["접촉 찾기 속도", "mm/s"], HINT_ABOVE: ["매트 높이 다시 쓸 때 빠르게 오는 높이 (매트 +)", "mm"],
  HINT_DOWN_VEL: ["매트 높이 다시 쓸 때 1패스 깊이까지 속도", "mm/s"], LIFT: ["패스 사이 자재 윗면 위 높이", "mm"],
  AIR_Z: ["공중 이동 높이 (베이스 z)", "mm"], MOVE_SPEED: ["속도 비율: 공중 이동", "%"], OP_SPEED: ["속도 비율: 접촉 찾기", "%"],
  CUT_OP_SPEED: ["속도 비율: 끌기", "%"], DOWN_VEL: ["패스 시작 깊이로 내려갈 때", "mm/s"], J6_LIMIT: ["6축 회전 한계", "°"],
  ROT_TOL: ["회전 뒤 칼날 방향 허용 오차", "°"],
};
const RUN_STATES = { running: "실행 중", stopped: "비상정지로 끝냄", ended: "끝남", idle: "실행 없음" };
let runTimer;

async function loadCutConfig() {
  try {
    const config = await api("/api/cutting/config");
    byId("cut-config-error").hidden = !config.error;
    byId("cut-config-error").textContent = config.error || "";
    if (config.error) return;
    byId("cut-materials").replaceChildren(...Object.entries(config.materials).map(([name, m]) => {
      const row = el("tr", name === config.current ? { class: "current" } : {});
      row.append(el("td", {}, name + (name === config.current ? " (지금)" : "")), el("td", { class: "num" }, `${m.thick} mm`),
        el("td", { class: "num" }, String(m.passes)), el("td", { class: "num" }, `${m.cut_vel} mm/s`),
        el("td", { class: "num" }, `${m.mat_clear} mm`));
      return row;
    }));
    const rows = config.params.map(([key, value]) => {
      const [name, unit] = PARAM_NAMES[key] || [key, ""];
      const row = el("div");
      row.append(el("dt", { title: key }, name), el("dd", {}, `${value}${unit ? ` ${unit}` : ""}`));
      return row;
    });
    const overrun = el("div");
    overrun.append(el("dt", { title: "OVERRUN" }, "시작점 앞당김 · 끝점 연장"), el("dd", {}, `${config.overrun_mm} mm (최대 ${config.overrun_max_mm})`));
    byId("cut-params").replaceChildren(...rows, overrun);
    byId("cut-script").textContent = `실행 파일: ${config.script}${config.script_found ? "" : " (찾지 못함)"}`;
  } catch (error) {
    toast(error.status ? error.message : "재단 설정을 받지 못했어요.", true);
  }
}

async function pollLastRun() {
  clearTimeout(runTimer);
  if (byId("view-cutting").hidden) return;
  let running = false;
  try {
    const last = await api("/api/robot/last-run");
    running = last.state === "running";
    const state = byId("run-state");
    state.className = `chip ${running ? "running" : last.state === "stopped" ? "aborted" : ""}`;
    state.textContent = RUN_STATES[last.state] || last.state;
    const s = last.summary || {};
    byId("run-line").textContent = last.line_id ? `#${last.line_id}` : "—";
    byId("run-stage-now").textContent = last.stage ? last.stage.text : "—";
    const m = s.material;
    byId("run-material").textContent = m ? `${m.name} · 두께 ${m.thick_mm} mm · ${m.passes}패스 · 끌기 ${m.cut_vel_mm_s} mm/s · 띄움 ${m.mat_clear_mm} mm` : "—";
    byId("run-matz").textContent = s.mat_z === null || s.mat_z === undefined ? "—" : `${s.mat_z.toFixed(2)} mm${s.mat_z_reused ? " (앞 선 값 다시 씀)" : " (접촉으로 찾음)"}`;
    byId("run-final").textContent = s.final || (running ? "실행 중" : "—");
    byId("run-csv").textContent = s.csv || "—";
    const passes = s.passes || [];
    byId("run-passes").replaceChildren(...(passes.length ? passes.map((p) => {
      const li = el("li", { class: p.result === "ok" ? "ok" : "bad" });
      li.append(el("b", {}, `패스 ${p.pass_no}/${p.passes} · ${p.result === "ok" ? "정상" : p.result}`), el("span", {}, p.text.replace(/^STAGE 패스 \d+\/\d+: \S+?, /, "")));
      return li;
    }) : [el("li", { class: "none" }, "패스 기록 없음")]));
    byId("run-log-path").textContent = last.log || "—";
    const log = byId("run-log");
    if (last.lines.length) {
      log.replaceChildren(...last.lines.map((text) => el("span", text.startsWith("STAGE") ? { class: "stage" } : {}, text + "\n")));
    } else log.textContent = "아직 실행 기록이 없어요.";
  } catch (error) {
    byId("run-state").textContent = "서버 연결 끊김";
  }
  runTimer = setTimeout(pollLastRun, running ? 1000 : 5000);   // 실행 중이면 1초, 아니면 5초마다
}

for (const button of document.querySelectorAll("[data-period]")) {
  button.addEventListener("click", () => {
    period = button.dataset.period;
    for (const other of document.querySelectorAll("[data-period]")) other.setAttribute("aria-pressed", String(other.dataset.period === period));   // 페이지마다 있는 기간 버튼을 같이 바꿈
    void loadAnalysis();
  });
}
byId("daily-table-toggle").addEventListener("click", (event) => {
  const on = event.currentTarget.getAttribute("aria-pressed") !== "true";
  event.currentTarget.setAttribute("aria-pressed", String(on));
  byId("daily-table").hidden = !on;
});
new ResizeObserver(() => { if (!byId("view-analysis-summary").hidden && lastDaily.length) drawDaily(lastDaily); }).observe(byId("daily-chart"));

for (const button of document.querySelectorAll(".menu")) button.addEventListener("click", () => showView(button.dataset.view));
for (const button of document.querySelectorAll("[data-reset]")) {
  button.addEventListener("click", () => {
    const name = button.dataset.reset;
    resetAt[name] += used[name];
    used[name] = 0;
    renderSupply(name);
    toast("교체 완료 — 0으로 바꿨어요.");
  });
}
byId("estop").addEventListener("click", emergencyStop);

showView("system");
for (const name of Object.keys(SUPPLIES)) renderSupply(name);
// 그리퍼 열기·닫기 (12-16): 서버가 반대쪽 출력을 끄고 이쪽을 켜 둔다(12-17).
for (const button of document.querySelectorAll(".grip-btn")) {
  button.addEventListener("click", async () => {
    if (button.dataset.grip === "open" && !confirm("그리퍼를 열까요? 쥐고 있는 공구(칼·흡착 그리퍼)가 떨어질 수 있어요.")) return;
    const buttons = document.querySelectorAll(".grip-btn");
    buttons.forEach((b) => { b.disabled = true; });
    try {
      const action = button.dataset.grip;
      const send = (force) => api("/api/gripper", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action, force }) });   // 성공 알림 없음(12-16), 실패만 알림
      try {
        await send(false);
      } catch (error) {   // 12-18: 로봇 작업 중이면 한 번 더 확인
        if (!error.body?.busy_confirm) throw error;
        if (!confirm(`${error.message}\n그래도 그리퍼를 ${action === "open" ? "열" : "닫을"}까요?`)) return;
        await send(true);
      }
    } catch (error) {
      toast(error.status ? error.message : "서버에 연결하지 못했어요.", true);
    } finally {
      buttons.forEach((b) => { b.disabled = false; });
    }
  });
}

void pollSystem();
void pollKickLock();


// ── 데이터 분석 · 소재 · 속도별 비교, 칼날 사용량, 매트 높이, 재단선 지도 (12-16) ──
let lastCompare = null;
const fmt = (v, digits = 1, unit = "") => (v === null || v === undefined ? "—" : `${v.toFixed(digits)}${unit}`);
const pct = (v) => (v === null || v === undefined ? "—" : `${Math.round(v * 100)}%`);

function rateCell(rate) {
  const cell = el("td");
  if (rate === null || rate === undefined) { cell.textContent = "—"; return cell; }
  const wrap = el("div", { class: "progress" });
  const bar = el("div", { class: `bar${rate < 0.5 ? " full" : rate < 0.8 ? " warn" : ""}` });
  bar.append(Object.assign(el("span"), { style: `width:${rate * 100}%` }));
  wrap.append(bar, el("span", {}, pct(rate)));
  cell.append(wrap);
  return cell;
}

function renderMaterials(rows) {
  byId("cmp-materials").replaceChildren(...(rows.length ? rows.map((m) => {
    const row = el("tr");
    const num = (text) => el("td", { class: "num" }, text);
    row.append(el("td", {}, m.material), num(fmt(m.cut_speed_mm_s, 0, " mm/s")), num(m.passes ?? "—"), num(String(m.tries)),
      rateCell(m.success_rate), num(m.through_n ? pct(m.through_rate) : "—"),
      num(m.speed_n ? fmt(m.real_speed_mm_s, 1, " mm/s") : "—"), num(fmt(m.line_time_s, 1, " 초")),
      num(m.time_vs_est === null ? "—" : `× ${m.time_vs_est.toFixed(2)}`), num(fmt(m.tile_time_s, 0, " 초")),
      num(fmt(m.along_n, 1, " N")), num(fmt(m.side_max_n, 1, " N")),
      num(m.checked_tiles ? `${m.quality.toFixed(1)} (${m.checked_tiles}장)` : "—"), num(m.checked_tiles ? pct(m.slip_rate) : "—"));
    return row;
  }) : [noneRow(14, "이 기간에 실제 재단으로 끝난 선이 없어요")]));
}

// 점 그래프 하나: points = [{x, y, label: [줄…]}], 눈금은 값 범위에 맞춤
function drawScatter(svgId, tipId, points, opts) {
  const svg = byId(svgId);
  svg.replaceChildren();
  byId(tipId).hidden = true;
  const width = svg.clientWidth || 500, height = svg.clientHeight || 220;
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  const pad = { left: 44, right: 10, top: 22, bottom: 40 };
  const add = (name, attrs, text) => {
    const node = document.createElementNS(SVG, name);
    for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
    if (text !== undefined) node.textContent = text;
    svg.append(node);
    return node;
  };
  if (!points.length) {
    add("text", { class: "empty-label", x: width / 2, y: height / 2, "text-anchor": "middle" }, opts.empty);
    return;
  }
  const range = (values, zero) => {
    let lo = Math.min(...values), hi = Math.max(...values);
    if (zero) lo = Math.min(0, lo);
    if (hi - lo < 1e-9) { lo -= 1; hi += 1; }
    const span = hi - lo;
    return [lo - (zero && lo === 0 ? 0 : span * 0.08), hi + span * 0.08];
  };
  const [x0, x1] = opts.xRange || range(points.map((p) => p.x), opts.xZero);
  const [y0, y1] = range(points.map((p) => p.y), opts.yZero);
  const X = (v) => pad.left + ((v - x0) / (x1 - x0)) * (width - pad.left - pad.right);
  const Y = (v) => height - pad.bottom - ((v - y0) / (y1 - y0)) * (height - pad.top - pad.bottom);
  for (let i = 0; i <= 4; i++) {
    const v = y0 + ((y1 - y0) * i) / 4;
    add("line", { class: "grid", x1: pad.left, x2: width - pad.right, y1: Y(v), y2: Y(v) });
    add("text", { class: "axis-label", x: pad.left - 6, y: Y(v) + 4, "text-anchor": "end" }, v.toFixed(opts.yDigits ?? 1));
  }
  if (opts.xTicks) {
    for (let i = 0; i <= 4; i++) {
      const v = x0 + ((x1 - x0) * i) / 4;
      add("text", { class: "axis-label", x: X(v), y: height - 24, "text-anchor": i === 0 ? "start" : i === 4 ? "end" : "middle" }, opts.xTicks(v));
    }
  }
  add("text", { class: "axis-label", x: (pad.left + width - pad.right) / 2, y: height - 6, "text-anchor": "middle" }, opts.xTitle);
  add("text", { class: "axis-label", x: 4, y: 12 }, opts.yTitle);
  if (opts.line) add("line", { class: "trend", x1: X(x0), y1: Y(opts.line(x0)), x2: X(x1), y2: Y(opts.line(x1)) });
  const tip = byId(tipId);
  for (const p of points) {
    const dot = add("circle", { class: "pt", cx: X(p.x), cy: Y(p.y), r: 4 });
    dot.addEventListener("pointerenter", () => {
      tip.replaceChildren(...p.label.map((line, i) => (i ? el("div", {}, line) : el("b", {}, line))));
      tip.hidden = false;
      const left = Math.min(X(p.x) + 10, width - 170);
      tip.style.left = `${left}px`;
      tip.style.top = `${Math.max(0, Y(p.y) - 50)}px`;
      dot.classList.add("on");
    });
    dot.addEventListener("pointerleave", () => { tip.hidden = true; dot.classList.remove("on"); });
  }
}

function drawCompareCharts(c) {
  const b = c.blade;
  const line = b.slope_n_per_m === null ? null : (() => {
    const xs = b.points.map((p) => p.used_m), ys = b.points.map((p) => p.along_n);
    const mx = xs.reduce((a, v) => a + v, 0) / xs.length, my = ys.reduce((a, v) => a + v, 0) / ys.length;
    return (x) => my + b.slope_n_per_m * (x - mx);
  })();
  drawScatter("blade-chart", "blade-tip", b.points.map((p) => ({
    x: p.used_m, y: p.along_n,
    label: [`선 #${p.line_id}`, `칼날 누적 ${p.used_m.toFixed(2)} m`, `끄는 힘 평균 ${p.along_n.toFixed(1)} N`, `${p.material || "소재 모름"} · ${kst(p.at)}`],
  })), { empty: "힘 기록이 있는 실제 재단 선이 아직 없어요", xZero: true, yZero: true, xTitle: "칼날 누적 재단 거리 (m)",
    yTitle: "끄는 힘 평균 (N)", xTicks: (v) => v.toFixed(1), line });
  byId("blade-note").textContent = `지금까지 칼이 끈 거리 ${b.total_m.toFixed(2)} m (실제 재단 선 ${b.lines}개, 힘 기록의 패스별 끈 거리 합).`
    + (b.slope_n_per_m === null ? " 선이 5개 넘게 쌓이면 추세선을 그려요." : ` 추세: 1 m마다 끄는 힘 ${b.slope_n_per_m >= 0 ? "+" : ""}${b.slope_n_per_m.toFixed(2)} N.`)
    + " 칼 교체는 화면에서만 0으로 바꿔서, 이 그래프는 처음부터 누적해요. 소재가 섞이면 힘 차이가 소재 때문일 수 있어요.";

  const z = c.mat_z;
  drawScatter("matz-chart", "matz-tip", z.points.map((p, i) => ({
    x: i + 1, y: p.mat_z_mm, label: [`선 #${p.line_id}`, `매트 높이 ${p.mat_z_mm.toFixed(2)} mm`, kst(p.at)],
  })), { empty: "이 기간에 접촉으로 찾은 매트 높이가 없어요", xTitle: "순서 (오래된 → 최근)", yTitle: "지그 z (mm)", yDigits: 2,
    xRange: [0.5, Math.max(1, z.points.length) + 0.5],
    line: z.mean === null ? null : () => z.mean });
  byId("matz-note").textContent = z.points.length
    ? `${z.points.length}번 · 평균 ${z.mean.toFixed(2)} mm · 가장 낮음 ${z.min.toFixed(2)} · 가장 높음 ${z.max.toFixed(2)} (차이 ${(z.max - z.min).toFixed(2)} mm)`
      + (z.sd === null ? "" : ` · 표준편차 ${z.sd.toFixed(2)} mm`) + ". 점선 = 평균. 한쪽으로 계속 움직이면 매트 · 지그가 틀어졌는지 확인해요."
    : "선을 재단하면 접촉 찾기로 잰 매트 높이가 쌓여요.";

  drawMap(c.map);
}

function drawMap(lines) {
  const svg = byId("line-map");
  svg.replaceChildren();
  byId("map-tip").hidden = true;
  const add = (name, attrs, text) => {
    const node = document.createElementNS(SVG, name);
    for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
    if (text !== undefined) node.textContent = text;
    svg.append(node);
    return node;
  };
  add("rect", { class: "map-tile", x: 0, y: 0, width: 150, height: 150 });
  for (let v = 25; v < 150; v += 25) {
    add("line", { class: "map-grid", x1: v, x2: v, y1: 0, y2: 150 });
    add("line", { class: "map-grid", x1: 0, x2: 150, y1: v, y2: v });
  }
  for (const v of [0, 50, 100, 150]) {
    add("text", { class: "map-label", x: v, y: -4, "text-anchor": "middle" }, String(v));
    if (v) add("text", { class: "map-label", x: -3, y: v + 2, "text-anchor": "end" }, String(v));
  }
  // 완료 먼저, 실패 · 중단을 위에 그린다
  const order = { completed: 0, aborted: 1, failed: 2 };
  const tip = byId("map-tip");
  for (const l of [...lines].sort((a, b) => order[a.status] - order[b.status])) {
    const [x1, y1, x2, y2] = l.line;
    const seg = add("line", { class: `map-line ${l.status}`, x1, y1, x2, y2 });
    seg.addEventListener("pointerenter", () => {
      tip.replaceChildren(el("b", {}, `선 #${l.line_id} · ${RESULT_NAMES[l.status]}`),
        el("div", {}, `(${Math.round(x1)}, ${Math.round(y1)}) → (${Math.round(x2)}, ${Math.round(y2)})`));
      const box = svg.getBoundingClientRect(), scale = box.width / 174;
      tip.style.left = `${Math.min((x2 + 12) * scale + 10, box.width - 160)}px`;
      tip.style.top = `${(y2 + 12) * scale}px`;
      tip.hidden = false;
    });
    seg.addEventListener("pointerleave", () => { tip.hidden = true; });
  }
  const count = (s) => lines.filter((l) => l.status === s).length;
  byId("map-note").textContent = lines.length
    ? `선 ${lines.length}개 · 완료 ${count("completed")} · 실패 ${count("failed")} · 중단 ${count("aborted")}`
    : "이 기간에 실제 재단으로 끝난 선이 없어요.";
}

new ResizeObserver(() => { if (analysisOpen() && lastCompare) drawCompareCharts(lastCompare); }).observe(byId("blade-chart"));
// 그래프는 화면에 보일 때 크기를 재므로, 데이터 분석 페이지를 바꾸면 다시 그린다
for (const button of document.querySelectorAll('.menu[data-view^="analysis-"]')) {
  button.addEventListener("click", () => requestAnimationFrame(() => {
    if (lastCompare) drawCompareCharts(lastCompare);
    if (lastDaily.length) drawDaily(lastDaily);
  }));
}


// 시스템 > 소모품 > 칼날 누적 절단: 시스템 화면이 보일 때 5초마다 서버 누적값을 읽는다.
async function pollSupplies() {
  if (!byId("view-system").hidden) {
    try {
      const data = await api("/api/supplies");
      used.blade = Math.max(0, data.blade_dragged_mm - resetAt.blade);
      used.tape = Math.max(0, data.tape_tiles - resetAt.tape);
      renderSupply("blade");
      renderSupply("tape");
      byId("supply-tape-note").textContent = "칼이 판에 닿아 끈 타일 1장 = 1회 (주문서 ③ 같은 타일 재시도는 1회, 작업 페이지는 작업 시작마다)"
        + (resetAt.tape ? " · 교체 완료 뒤부터 (새로고침하면 처음부터)" : "");
      byId("supply-blade-note").textContent = `실제 재단 선 ${data.cut_lines}개에서 칼이 끈 거리 합`
        + (data.lines_without_force_record ? ` · 힘 기록 없는 선 ${data.lines_without_force_record}개는 0으로 셈` : "")
        + (resetAt.blade ? " · 교체 완료 뒤부터 (새로고침하면 처음부터)" : "");
    } catch {
      byId("supply-blade-note").textContent = "누적 거리를 받지 못했어요.";
      byId("supply-tape-note").textContent = "";
    }
  }
  setTimeout(pollSupplies, 5000);
}
void pollSupplies();
