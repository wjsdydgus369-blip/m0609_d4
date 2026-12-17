"use strict";
// 주문서 페이지 (/hmi/order): 하위 화면 3개
//   ① 주문 넣기: "주문서 만들기"를 누르면 모양 A~G 개수를 무작위로 정한다(모양마다 0~5개, 전체 2~8장).
//      뽑는 법(사용자 결정): 전체 장수를 2~8에서 고르게 고른 뒤, 그 수만큼 모양을 하나씩 무작위로 뽑는다(5개 찬 모양은 다시 뽑음).
//      "확인"을 누르면 주문번호를 붙여 ②·③에 반영하고 ②로 넘어간다.
//   ② 주문서: 주문번호·시각·모양별 개수·자를 선·합계.
//   ③ 기계 작업: 주문을 타일 1장씩 풀어 차례로 보여 준다. "작업 시작" = 지금 타일 1장을 로봇에 보냄(12-15 연결).
//      타일 상태는 서버 DB 기준, 로봇 동작은 실제 재단(12-16, safe_arm line_cut.py).
// "확인"하면 서버 DB(orders, order_items, sheets, parts)에 저장하고 서버가 준 주문번호를 쓴다(2026-12-15, 사용자 결정).
// 12-16 재단셀 DB: ①에서 소재(폼보드·데코타일)를 골라야 확인할 수 있고, 그 소재로 재단한다(line_cut.py --material).
// ③에서 타일이 끝나면 사람이 결과(관통·품질 1~5·밀림·확인자·메모)를 넣는다(타일 1장마다, 사용자 결정).
// 같은 탭에서는 새로고침해도 화면이 유지된다(sessionStorage).
// 12-17: 시공 계획 페이지(/hmi/plan)에서 보낸 주문도 ①에 "확인 전"으로 들어온다. 이때 draft = {plan: true, pieces: [{name, cuts}], note}
//   (조각 하나 = 타일 1장, 이름 = 조각 번호 LW-03 등, 선 = 그 조각의 선). 장 수 제한 없음. 무작위 주문은 그대로 counts.
const TOTAL_MIN = 2, TOTAL_MAX = 8, PER_TYPE_MAX = 5;
const KEY_DRAFT = "hmi-order-draft", KEY_ORDER = "hmi-order", KEY_TAB = "hmi-order-tab";
const STATUS_POLL_MS = 1000, BLADE_POLL_MS = 200, BLADE_STALE_S = 1;
const SVG = "http://www.w3.org/2000/svg";
const byId = (id) => document.getElementById(id);
let tiles = null;      // tile.json types: { A: { cuts: [...] }, ... }
let draft = null;      // ①에서 만든(아직 확인 전) 개수
let order = null;      // 확인한 주문
let materials = [];    // 서버 소재 표 [{material_key, name, in_script, ...}]

async function api(path, options = {}) {
  const response = await fetch(path, { cache: "no-store", ...options, signal: AbortSignal.timeout(5000) });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw Object.assign(new Error(body.error || `HTTP ${response.status}`), { status: response.status });
  return body;
}

function randomInt(min, max) {
  const range = max - min + 1;
  const values = new Uint32Array(1);
  const limit = Math.floor(2 ** 32 / range) * range;   // 치우침 없게
  do { crypto.getRandomValues(values); } while (values[0] >= limit);
  return min + (values[0] % range);
}

function makeOrder(names) {
  const counts = Object.fromEntries(names.map((name) => [name, 0]));
  const total = randomInt(TOTAL_MIN, TOTAL_MAX);
  for (let i = 0; i < total; i += 1) {
    let name;
    do { name = names[randomInt(0, names.length - 1)]; } while (counts[name] >= PER_TYPE_MAX);
    counts[name] += 1;
  }
  return { counts, total, made_at: new Date().toISOString(), material: draft ? draft.material : null };
}

// 시공 계획 조각의 선 (이름 → cuts). 확인 전 draft와 확인한 order의 조각을 모두 기억한다.
const pieceCuts = {};
function rememberPieces(o) { for (const p of (o && o.pieces) || []) pieceCuts[p.name] = p.cuts; }
const cutsOf = (name) => pieceCuts[name] || (tiles[name] ? tiles[name].cuts : []);
const lineCount = (name) => cutsOf(name).length;
const picked = (o) => o.pieces ? o.pieces.map((p) => [p.name, 1]) : Object.entries(o.counts).filter(([, n]) => n > 0);
const totalLines = (o) => picked(o).reduce((sum, [name, n]) => sum + n * lineCount(name), 0);
const shapeLabel = (name) => tiles[name] ? `${name} 모양` : `${name} 조각`;
const timeText = (iso) => new Date(iso).toLocaleString("ko-KR", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit" });

function el(tag, attrs = {}, parent = null, text = null) {
  const node = tag.startsWith("svg:") ? document.createElementNS(SVG, tag.slice(4)) : document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  if (text !== null) node.textContent = text;
  if (parent) parent.appendChild(node);
  return node;
}

function drawTile(svg, name) {
  svg.replaceChildren();
  el("svg:rect", { class: "board", x: 0, y: 0, width: 150, height: 150 }, svg);
  for (const cut of cutsOf(name)) {
    el("svg:line", { class: "cut", x1: cut.from[0], y1: cut.from[1], x2: cut.to[0], y2: cut.to[1] }, svg);
  }
  return svg;
}
const tileSvg = (name) => drawTile(el("svg:svg", { class: "order-tile", viewBox: "-8 -8 166 166", "aria-hidden": "true" }), name);

// ① 주문 넣기
function renderPick() {
  const cards = byId("order-cards");
  cards.replaceChildren();
  for (const name of Object.keys(tiles)) {
    const count = draft && draft.counts ? draft.counts[name] : 0;   // 시공 계획 주문(pieces)은 A~G 0개
    const card = el("li", { class: "order-card " + (count ? "picked" : "zero") }, cards);
    el("span", { class: "order-name" }, card, name);
    el("span", { class: "order-lines" }, card, `선 ${lineCount(name)}개`);
    card.appendChild(tileSvg(name));
    const countNode = el("span", { class: "order-count" }, card);
    el("small", {}, countNode, "×");
    countNode.append(String(count));
  }
  const list = byId("draft-list");
  list.replaceChildren();
  if (!draft) el("li", { class: "empty" }, list, "\"주문서 만들기\"를 누르면 모양과 개수가 무작위로 정해져요.");
  if (draft && draft.plan) el("li", { class: "empty" }, list, draft.note || "시공 계획에서 보낸 주문");
  for (const [name, n] of draft ? picked(draft) : []) {
    const li = el("li", {}, list);
    li.appendChild(tileSvg(name));
    el("span", {}, li, draft.plan ? `${name} · 선 ${lineCount(name)}개` : `${name} 모양`);
    el("span", { class: "n" }, li, `× ${n}`);
  }
  renderMaterials();
  byId("draft-tiles").textContent = `${draft ? draft.total : 0}장`;
  byId("draft-lines").textContent = `${draft ? totalLines(draft) : 0}개`;
  const confirmed = draft && order && draft.made_at === order.made_at;
  byId("draft-state").textContent = !draft ? "" : confirmed ? `주문 #${order.no} 확인됨` : "확인 전";
  byId("order-make").disabled = false;
  byId("order-ok").disabled = !draft || confirmed || !draft.material;
}

// 소재 고르기: 주문서를 만든 뒤 고른다. 확인한 주문은 바꿀 수 없다.
function renderMaterials() {
  const box = byId("material-buttons");
  box.replaceChildren();
  const confirmed = draft && order && draft.made_at === order.made_at;
  for (const m of materials) {
    const button = el("button", { type: "button", role: "radio", "aria-checked": String(!!draft && draft.material === m.material_key) }, box, m.name);
    button.disabled = !draft || confirmed;
    button.addEventListener("click", () => {
      draft.material = m.material_key;
      sessionStorage.setItem(KEY_DRAFT, JSON.stringify(draft));
      renderPick();
    });
  }
  const chosen = draft && materials.find((m) => m.material_key === draft.material);
  const warn = byId("material-warn");
  warn.hidden = !(chosen && !chosen.in_script);
  warn.textContent = chosen && !chosen.in_script ? `${chosen.name}은(는) 아직 재단 값(materials.py)이 없어서 작업 시작하면 로봇이 움직이기 전에 멈춰요.` : "";
}

// ② 주문서
function renderSheet() {
  const paper = byId("paper");
  paper.replaceChildren();
  if (!order) return;
  const head = el("header", {}, paper);
  const left = el("div", {}, head);
  el("h2", {}, left, "타일 재단 주문서");
  el("div", { class: "sub" }, left, order.note ? `150 × 150 mm 바닥 타일 · ${order.note}` : "150 × 150 mm 바닥 타일");
  const meta = el("div", { class: "meta" }, head);
  meta.append("주문번호 ");
  el("b", {}, meta, `#${order.no}`);
  el("br", {}, meta);
  meta.append(timeText(order.confirmed_at));
  const table = el("table", {}, paper);
  const headRow = el("tr", {}, el("thead", {}, table));
  for (const [text, cls] of [[order.pieces ? "조각" : "모양", ""], ["", ""], ["자를 선", "num"], ["수량", "num"]]) el("th", cls ? { class: cls } : {}, headRow, text);
  const body = el("tbody", {}, table);
  for (const [name, n] of picked(order)) {
    const row = el("tr", {}, body);
    el("td", {}, row).appendChild(tileSvg(name));
    el("td", { class: "big" }, row, name);
    el("td", { class: "num" }, row, `${lineCount(name)}개 × ${n} = ${lineCount(name) * n}`);
    el("td", { class: "num big" }, row, `${n}장`);
  }
  const foot = el("tr", {}, el("tfoot", {}, table));
  el("td", { colspan: 2 }, foot, "합계");
  el("td", { class: "num" }, foot, `${totalLines(order)}개`);
  el("td", { class: "num" }, foot, `${order.total}장`);
  byId("side-no").textContent = `#${order.no}`;
  byId("side-material").textContent = order.material || "정해지지 않음";
  byId("side-tiles").textContent = `${order.total}장`;
  byId("side-lines").textContent = `${totalLines(order)}개`;
}

// ③ 기계 작업: 모양 순서(A→G)대로 타일 1장씩. 상태는 서버 DB(그 타일의 마지막 묶음)가 기준이다.
// "작업 시작" 한 번 = 지금 타일 1장(사용자 결정 12-15): 사람이 타일을 지그에 올리고 누른다.
// 실패·비상정지면 그 자리에서 멈추고, 다시 누르면 그 타일부터 다시 한다. 로봇 동작은 실제 재단(12-16).
const TILE_STATES = {
  waiting: ["대기", "idle"], running: ["작업 중", "run"], completed: ["완료", "ok"],
  failed: ["실패", "fail"], aborted: ["중단", "abort"], incomplete: ["미완료", "abort"],
};
const ORDER_STATES = { planned: "계획", running: "작업 중", done: "완료", stopped: "멈춤" };
let progress = null;   // 서버가 준 타일 목록 [{tile_no, tile_type, status}]
let orderStatus = null;
let working = false;

const sequenceOf = (o) => picked(o).flatMap(([name, n]) => Array.from({ length: n }, () => name));
const currentTile = () => progress && progress.find((tile) => tile.status !== "completed");

async function refreshRun() {
  if (!order) return;
  try {
    const detail = await api(`/api/orders/${order.no}`);
    progress = detail.tiles;
    for (const tile of progress) if (!tiles[tile.tile_type] && Array.isArray(tile.cuts)) pieceCuts[tile.tile_type] = tile.cuts;
    orderStatus = detail.status;
    order.material = detail.material_key;
  } catch (error) {
    // 이 탭이 기억하던 주문이 서버에서 지워졌으면(예: 12-16 옛 주문 삭제) 조용히 잊고 새 주문 화면으로.
    if (error.status === 404) {
      order = null;
      progress = null;
      sessionStorage.removeItem(KEY_ORDER);
      showTab("pick");
      return;
    }
  }
  renderRun();
}

function setStep(step) {   // 0 타일 올리기, 1 재단, 2 옮기기, 3 다음 타일, null 없음
  document.querySelectorAll(".run-steps span").forEach((span, index) => span.classList.toggle("on", index === step));
}

function renderRun() {
  if (!order) return;
  const sequence = sequenceOf(order);
  const tilesState = progress || sequence.map((name, index) => ({ tile_no: index + 1, tile_type: name, status: "waiting" }));
  const now = currentTile();
  const list = byId("run-list");
  list.replaceChildren();
  for (const tile of tilesState) {
    const li = el("li", now && tile.tile_no === now.tile_no ? { class: "now" } : {}, list);
    el("span", { class: "no" }, li, String(tile.tile_no));
    li.appendChild(tileSvg(tile.tile_type));
    el("span", {}, li, `${tile.tile_type} · 선 ${lineCount(tile.tile_type)}개`);
    // 이 화면이 보내는 중이면 지금 타일은 작업 중 (선 사이·시작 직전에는 서버가 "미완료"로 볼 수 있음)
    const status = working && now && tile.tile_no === now.tile_no ? "running" : tile.status;
    const [label, tone] = TILE_STATES[status] || [status, "idle"];
    el("span", { class: `badge ${tone}` }, li, label);
    if (tile.status === "completed") {   // 끝난 타일만 결과를 넣을 수 있다
      const button = el("button", { type: "button", class: "result-btn" + (tile.result ? "" : " todo") }, li,
        tile.result ? `품질 ${tile.result.quality_score}점` : "결과 입력");
      button.setAttribute("aria-label", `${tile.tile_no}번 타일 결과 ${tile.result ? "고치기" : "입력"}`);
      button.disabled = working;
      button.addEventListener("click", () => openResult(tile));
    }
  }
  const done = tilesState.filter((tile) => tile.status === "completed").length;
  byId("run-count").textContent = `${done} / ${tilesState.length}장 완료`;
  byId("run-bar").style.width = `${(done / tilesState.length) * 100}%`;
  byId("side-status").textContent = ORDER_STATES[orderStatus] || "계획";
  const info = byId("run-info");
  info.replaceChildren();
  const start = byId("run-start");
  if (progress && !now) {
    byId("run-title").textContent = `주문 #${order.no} · 완료`;
    drawTile(byId("run-tile"), tilesState[tilesState.length - 1].tile_type);
    el("b", {}, info, "모든 타일 완료");
    el("p", {}, info, `전체 ${tilesState.length}장`);
    start.disabled = true;
    setStep(null);
    return;
  }
  const tile = now || tilesState[0];
  byId("run-title").textContent = `주문 #${order.no} · ${tile.tile_no}번 타일`;
  drawTile(byId("run-tile"), tile.tile_type);
  el("b", {}, info, `${tile.tile_no}번 타일 · ${shapeLabel(tile.tile_type)}`);
  el("p", {}, info, `자를 선 ${lineCount(tile.tile_type)}개`);
  el("p", {}, info, `전체 ${tilesState.length}장 중 ${tile.tile_no}번째`);
  if (!working && ["failed", "aborted", "incomplete"].includes(tile.status)) el("p", { class: "warn" }, info, "다시 누르면 이 타일을 처음부터 다시 해요.");
  start.disabled = working;
  if (!working) setStep(0);
}

function showTab(tab) {
  for (const button of document.querySelectorAll(".order-tab")) {
    button.setAttribute("aria-selected", String(button.dataset.tab === tab));
    if (button.dataset.tab !== "pick") button.disabled = !order;
  }
  for (const name of ["pick", "sheet", "run"]) byId(`pane-${name}`).hidden = name !== tab;
  sessionStorage.setItem(KEY_TAB, tab);
}

function makeDraft() {
  draft = makeOrder(Object.keys(tiles));
  sessionStorage.setItem(KEY_DRAFT, JSON.stringify(draft));
  renderPick();
}

async function confirmDraft() {
  if (!draft) return;
  const button = byId("order-ok");
  button.disabled = true;
  let saved;
  try {
    saved = await api("/api/orders", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(draft.pieces ? { pieces: draft.pieces, material_key: draft.material, note: draft.note }
        : { counts: draft.counts, material_key: draft.material }) });
  } catch (error) {
    renderPick();
    showMessage(error.status ? error.message : "서버에 연결하지 못했어요. 주문을 저장하지 않았어요.", "bad");
    return;
  }
  order = { ...draft, no: saved.order_id, confirmed_at: saved.created_at, material: saved.material_key };
  rememberPieces(order);
  sessionStorage.setItem(KEY_ORDER, JSON.stringify(order));
  renderPick();
  renderSheet();
  progress = null;
  orderStatus = "planned";
  await refreshRun();
  showTab("sheet");
}

function load(key, needsNo = false) {
  try {
    const value = JSON.parse(sessionStorage.getItem(key));
    const pieces = value && Array.isArray(value.pieces) && value.pieces.length
      && value.pieces.every((p) => p && typeof p.name === "string" && Array.isArray(p.cuts));
    const valid = value && (pieces || (value.counts && Object.keys(value.counts).every((name) => name in tiles)))
      && (!needsNo || (Number.isInteger(value.no) && typeof value.confirmed_at === "string"));
    if (valid) rememberPieces(value);
    return valid ? value : null;
  } catch { return null; }   // 깨진 값은 무시
}

// 로봇 상태: 연결 여부(1초마다)와 칼날 방향(③이 보일 때만 0.2초마다)
async function pollStatus() {
  const link = byId("robot-link");
  try {
    const status = await api("/api/status");
    link.className = "link " + (status.robot_connected ? "ok" : "bad");
    link.textContent = status.robot_connected ? "로봇 연결됨" : "로봇 미연결";
    link.dataset.connected = String(status.robot_connected);
    showKickLock(status.kickback_lock);
  } catch {
    link.className = "link bad";
    link.textContent = "서버 연결 끊김";
    link.dataset.connected = "false";
  }
  setTimeout(pollStatus, STATUS_POLL_MS);
}

function showBlade(rotation) {
  const arrow = byId("blade-arrow");
  arrow.classList.toggle("off", rotation === null);   // SVG는 hidden 속성이 안 들어서 class로 숨김
  if (rotation === null) { byId("blade-angle").textContent = ""; return; }
  arrow.setAttribute("transform", `rotate(${rotation.toFixed(1)})`);
  byId("blade-angle").textContent = `${(((90 + rotation) % 360 + 360) % 360).toFixed(0)}°`;   // 작업 화면과 같은 기준: → 0°, ↓ 90°
}

async function pollBlade() {
  if (!byId("pane-run").hidden) {
    let rotation = null;
    try {
      const pose = await api("/api/robot/pose");
      const fresh = pose.joints_age_s !== null && pose.joints_age_s <= BLADE_STALE_S;
      if (fresh && Number.isFinite(pose.blade_screen_deg)) rotation = pose.blade_screen_deg;
    } catch { /* 서버·ROS 문제면 빈 원 */ }
    showBlade(rotation);
  }
  setTimeout(pollBlade, BLADE_POLL_MS);
}

// 타일 결과 입력 창: 관통·품질·밀림은 꼭, 확인자·메모는 선택. 자동값(도착 오차 등)은 읽기 전용으로 위에 보여 줌.
let resultTile = null;
function openResult(tile) {
  resultTile = tile;
  const form = byId("result-form");
  form.reset();
  const r = tile.result;
  if (r) {
    form.elements.through.value = String(r.through_checked);
    form.elements.score.value = String(r.quality_score);
    form.elements.slip.value = String(r.slip);
    form.elements.inspector.value = r.inspector || "";
    form.elements.note.value = r.note || "";
  } else {
    form.elements.inspector.value = sessionStorage.getItem("hmi-inspector") || "";
  }
  byId("result-title").textContent = `${tile.tile_no}번 타일 (${shapeLabel(tile.tile_type)}) 결과`;
  const a = tile.auto || {};
  byId("result-auto").textContent = `로봇 자동값 · 도착 오차 최대 ${a.arrive_err_mm == null ? "—" : `${a.arrive_err_mm.toFixed(2)} mm`}`
    + ` · 방향 오차 최대 ${a.dir_err_deg == null ? "—" : `${a.dir_err_deg.toFixed(2)}°`}`
    + ` · 패스 ${a.passes_done == null ? "—" : `${a.passes_done}회`} · 로봇 관통 판정 ${a.through_auto == null ? "예정" : a.through_auto ? "관통" : "덜 잘림"}`;
  byId("result-error").hidden = true;
  byId("result-dialog").showModal();
}

async function saveResult(event) {
  event.preventDefault();
  const form = byId("result-form");
  if (!form.reportValidity() || !resultTile) return;
  const body = {
    through_checked: form.elements.through.value === "1", quality_score: Number(form.elements.score.value),
    slip: form.elements.slip.value === "1", inspector: form.elements.inspector.value, note: form.elements.note.value,
  };
  byId("result-save").disabled = true;
  try {
    await api(`/api/orders/${order.no}/tiles/${resultTile.tile_no}/result`, { method: "PUT",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    if (body.inspector.trim()) sessionStorage.setItem("hmi-inspector", body.inspector.trim());
    byId("result-dialog").close();
    await refreshRun();
    showMessage(`${resultTile.tile_no}번 타일 결과를 저장했어요.`);
  } catch (error) {
    const box = byId("result-error");
    box.textContent = error.status ? error.message : "서버에 연결하지 못했어요. 저장하지 않았어요.";
    box.hidden = false;
  } finally {
    byId("result-save").disabled = false;
  }
}

// 재단 진행 단계 한 줄 (null이면 숨김)
function showRunStage(text) {
  const node = byId("run-stage");
  node.hidden = !text;
  node.textContent = text || "";
}

// 작업 페이지(hmi.js startJobs)와 같은 길: 묶음 저장 → 선마다 follow-line → 1초마다 상태 확인
async function startRun() {
  if (working || !order) return;
  if (byId("robot-link").dataset.connected !== "true") {
    showMessage("로봇이 연결되지 않아 작업을 시작할 수 없어요.", "warn");
    return;
  }
  const tile = currentTile();
  if (!tile) return;
  const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const post = (path, body) => api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  working = true;
  byId("run-start").disabled = true;
  setStep(1);
  try {
    const batch = await post(`/api/orders/${order.no}/tiles/${tile.tile_no}/start`, {});
    await refreshRun();
    for (const [index, line] of batch.lines.entries()) {
      await post("/api/robot/follow-line", { x1: line.x1, y1: line.y1, x2: line.x2, y2: line.y2, line_id: line.line_id });
      let result = { state: "running", lines: [] };
      let stage = null;
      while (result.state === "running") {
        await wait(1000);
        result = await api("/api/robot/follow-line");
        stage = result.stage ? result.stage.text : stage;
        showRunStage(`선 ${index + 1}/${batch.lines.length}${stage ? ` · ${stage}` : " · 시작 중"}`);
      }
      const where = stage ? `선 ${index + 1} ${stage} 단계에서 ` : "";
      if (result.state === "stopped") throw Object.assign(new Error(`${where}비상정지로 작업을 멈췄어요.`), { status: 500 });
      if (result.state !== "done") throw Object.assign(new Error(`${where}멈췄어요: ${result.lines.slice(-1)[0] || "로봇 동작이 중단됐어요."}`), { status: 500 });
    }
    showRunStage(null);
    working = false;
    await refreshRun();
    if (!currentTile()) showMessage(`주문 #${order.no}의 타일을 모두 끝냈어요.`);
    else { setStep(3); showMessage(`${tile.tile_no}번 타일 끝. 다음 타일을 지그에 올리고 "작업 시작"을 누르세요.`); }
    const finished = progress && progress.find((t) => t.tile_no === tile.tile_no);
    if (finished && finished.status === "completed" && !finished.result) openResult(finished);   // 끝나면 바로 결과 입력
  } catch (error) {
    showRunStage(null);
    working = false;
    await refreshRun();
    showMessage(error.status ? error.message : "서버에 연결하지 못했어요.", "bad");
  }
}

async function start() {
  try {
    tiles = (await api("/api/tiles")).types;
    materials = (await api("/api/materials")).materials;
  } catch (error) {
    const box = byId("order-error");
    box.textContent = error.status ? error.message : "서버에 연결하지 못했어요.";
    box.hidden = false;
    return;
  }
  draft = load(KEY_DRAFT);
  order = load(KEY_ORDER, true);   // 예전 랜덤 주문서 값(번호 없음)은 버림
  renderPick();
  renderSheet();
  await refreshRun();
  const tab = sessionStorage.getItem(KEY_TAB);
  showTab(order && (tab === "sheet" || tab === "run") ? tab : "pick");
  byId("order-make").addEventListener("click", makeDraft);
  byId("order-ok").addEventListener("click", confirmDraft);
  byId("to-run").addEventListener("click", () => showTab("run"));
  byId("run-start").addEventListener("click", startRun);
  byId("result-form").addEventListener("submit", saveResult);
  byId("result-cancel").addEventListener("click", () => byId("result-dialog").close());
  for (const button of document.querySelectorAll(".order-tab")) {
    button.addEventListener("click", () => showTab(button.dataset.tab));
  }
  void pollStatus();
  void pollBlade();
}

void start();
