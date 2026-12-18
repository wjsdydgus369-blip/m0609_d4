"use strict";
// 주문서 페이지 (/hmi/order): 하위 화면 3개
//   ① 주문 넣기: 시공 계획 페이지(/hmi/plan)에서 "주문서로 보내기"한 조각이 "확인 전" 주문으로 들어온다.
//      draft = {plan: true, pieces: [{name, cuts}], note} (조각 하나 = 타일 1장, 이름 = 조각 번호 LW-03 등, 선 = 그 조각의 선).
//      소재를 고르고 "확인"을 누르면 주문번호를 붙여 ②·③에 반영하고 ②로 넘어간다. 장 수 제한 없음.
//      12-17 사용자 결정: 예전 모양 A~G 무작위 주문(tile.json)은 폐기.
//   ② 주문서: 주문번호·시각·조각별 자를 선·합계.
//   ③ 기계 작업: 주문을 타일 1장씩 차례로 보여 준다. "작업 시작" · "다음 작업" = 지금 타일 1장(safe_arm auto_process.py: 공급소에서 집기 → 사람이 지그에 넣기 → 재단 → 조각 옮기기).
//      선은 서버가 차례로 보내므로(12-17) 다른 페이지로 가도 이어지고, 이 화면은 진행만 보여 준다.
//      타일 상태와 선은 서버 DB 기준.
// "확인"하면 서버 DB(orders, order_items, sheets, parts)에 저장하고 서버가 준 주문번호를 쓴다.
// ③에서 타일이 끝나면 사람이 결과(관통·품질 1~5·밀림·확인자·메모)를 넣는다(타일 1장마다, 사용자 결정).
// 같은 탭에서는 새로고침해도 화면이 유지된다(sessionStorage).
const KEY_DRAFT = "hmi-order-draft", KEY_ORDER = "hmi-order", KEY_TAB = "hmi-order-tab";
const STATUS_POLL_MS = 1000, BLADE_POLL_MS = 200, BLADE_STALE_S = 1;
const SVG = "http://www.w3.org/2000/svg";
const byId = (id) => document.getElementById(id);
let draft = null;      // ①의 아직 확인 전 주문 (시공 계획에서 보낸 조각)
let order = null;      // 확인한 주문
let materials = [];    // 서버 소재 표 [{material_key, name, in_script, base_resist_mean, ...}]
let bestTrial = {};    // 소재 → Optuna 추천 시도(조건 튜닝, /api/cutcell/tuning)

async function api(path, options = {}) {
  const response = await fetch(path, { cache: "no-store", ...options, signal: AbortSignal.timeout(5000) });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw Object.assign(new Error(body.error || `HTTP ${response.status}`), { status: response.status });
  return body;
}

// 시공 계획 조각의 선 (이름 → cuts). 확인 전 draft와 확인한 order의 조각을 모두 기억한다.
const pieceCuts = {};
function rememberPieces(o) { for (const p of (o && o.pieces) || []) pieceCuts[p.name] = p.cuts; }
const cutsOf = (name) => pieceCuts[name] || [];
const lineCount = (name) => cutsOf(name).length;
const picked = (o) => o.pieces.map((p) => [p.name, 1]);
const totalLines = (o) => picked(o).reduce((sum, [name, n]) => sum + n * lineCount(name), 0);
const shapeLabel = (name) => `${name} 조각`;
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

// ① 주문 넣기: 시공 계획에서 보낸 조각을 카드로 보여 준다.
function renderPick() {
  const cards = byId("order-cards");
  cards.replaceChildren();
  byId("pick-note").textContent = draft ? draft.note || "" : "";
  byId("pick-empty").hidden = Boolean(draft);
  for (const [name] of draft ? picked(draft) : []) {
    const card = el("li", { class: "order-card picked" }, cards);
    el("span", { class: "order-name" }, card, name);
    el("span", { class: "order-lines" }, card, `선 ${lineCount(name)}개`);
    card.appendChild(tileSvg(name));
  }
  const list = byId("draft-list");
  list.replaceChildren();
  if (!draft) el("li", { class: "empty" }, list, "시공 계획에서 \"주문서로 보내기\"를 누르면 여기에 들어와요.");
  for (const [name, n] of draft ? picked(draft) : []) {
    const li = el("li", {}, list);
    li.appendChild(tileSvg(name));
    el("span", {}, li, `${name} · 선 ${lineCount(name)}개`);
    el("span", { class: "n" }, li, `× ${n}`);
  }
  renderMaterials();
  byId("draft-tiles").textContent = `${draft ? draft.total : 0}장`;
  byId("draft-lines").textContent = `${draft ? totalLines(draft) : 0}개`;
  const confirmed = draft && order && draft.made_at === order.made_at;
  byId("draft-state").textContent = !draft ? "" : confirmed ? `주문 #${order.no} 확인됨` : "확인 전";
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
  // 12-18 팀원 측정: 추천 조건(Optuna 추천 시도)과 기준 힘(마지막 패스 끄는 힘 평균)
  const tip = byId("material-tip");
  const best = chosen && bestTrial[chosen.material_key];
  const parts = chosen ? [best && `추천 ${best.cut_speed_mm_s} mm/s · 1패스 깊이 ${best.step_mm} mm · 한 줄 ${best.time_s}초`,
    chosen.base_resist_mean !== null && chosen.base_resist_mean !== undefined && `기준 힘 ${chosen.base_resist_mean} N (${chosen.repeat_n}줄, ±${chosen.repeat_std_N})`].filter(Boolean) : [];
  tip.hidden = !parts.length;
  tip.textContent = parts.join("  ·  ");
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
  for (const [text, cls] of [["조각", ""], ["", ""], ["자를 선", "num"], ["수량", "num"]]) el("th", cls ? { class: cls } : {}, headRow, text);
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
let working = false;   // 로봇이 묶음을 실행하는 중(이 주문이든 다른 작업이든)이거나 시작을 보내는 중
let sending = false;
let runNow = null;     // 이 주문의 실행 중인 묶음 (GET /api/robot/run)
const KEY_WATCH = "hmi-order-run";   // 끝나면 알려 줄 묶음 번호 (다른 페이지에 다녀와도 기억)
const KEY_SKIP = "hmi-order-skip";   // 건너뛴 타일 {order, tiles: [번호]}
const skipped = () => {
  try { const s = JSON.parse(sessionStorage.getItem(KEY_SKIP)); return s && s.order === order.no && Array.isArray(s.tiles) ? s.tiles : []; } catch { return []; }
};
const saveSkipped = (tiles) => sessionStorage.setItem(KEY_SKIP, JSON.stringify({ order: order.no, tiles }));

const sequenceOf = (o) => picked(o).flatMap(([name, n]) => Array.from({ length: n }, () => name));
// 지금 타일: 실행 중인 타일 → 없으면 안 끝난 타일 중 건너뛰지 않은 첫 타일 → 건너뛴 것만 남았으면 null
function currentTile() {
  if (!progress) return null;
  if (runNow) return progress.find((tile) => tile.tile_no === runNow.sheet_no);
  const skip = skipped();
  return progress.find((tile) => tile.status !== "completed" && !skip.includes(tile.tile_no)) || null;
}

async function refreshRun() {
  if (!order) return;
  try {
    const detail = await api(`/api/orders/${order.no}`);
    progress = detail.tiles;
    for (const tile of progress) if (Array.isArray(tile.cuts)) pieceCuts[tile.tile_type] = tile.cuts;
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
  const skip = skipped();
  const list = byId("run-list");
  list.replaceChildren();
  for (const tile of tilesState) {
    const li = el("li", now && tile.tile_no === now.tile_no ? { class: "now" } : {}, list);
    el("span", { class: "no" }, li, String(tile.tile_no));
    li.appendChild(tileSvg(tile.tile_type));
    el("span", {}, li, `${tile.tile_type} · 선 ${lineCount(tile.tile_type)}개`);
    // 이 화면이 보내는 중이면 지금 타일은 작업 중 (선 사이·시작 직전에는 서버가 "미완료"로 볼 수 있음)
    const status = (runNow || sending) && now && tile.tile_no === now.tile_no ? "running" : tile.status;
    const [label, tone] = status !== "completed" && status !== "running" && skip.includes(tile.tile_no) ? ["건너뜀", "idle"] : TILE_STATES[status] || [status, "idle"];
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
  const skippedLeft = tilesState.filter((tile) => tile.status !== "completed" && skip.includes(tile.tile_no)).length;
  byId("run-count").textContent = `${done} / ${tilesState.length}장 완료${skippedLeft ? ` · ${skippedLeft}장 건너뜀` : ""}`;
  byId("run-bar").style.width = `${(done / tilesState.length) * 100}%`;
  byId("side-status").textContent = ORDER_STATES[orderStatus] || "계획";
  const info = byId("run-info");
  info.replaceChildren();
  const start = byId("run-start");
  const skipButton = byId("run-skip");
  skipButton.hidden = !progress || !now;
  skipButton.disabled = working;
  if (progress && !now) {
    byId("run-title").textContent = `주문 #${order.no} · ${skippedLeft ? "건너뛴 타일 남음" : "완료"}`;
    drawTile(byId("run-tile"), tilesState[tilesState.length - 1].tile_type);
    el("b", {}, info, skippedLeft ? `${skippedLeft}장 건너뜀` : "모든 타일 완료");
    el("p", {}, info, skippedLeft ? `전체 ${tilesState.length}장 중 ${done}장 완료` : `전체 ${tilesState.length}장`);
    start.textContent = skippedLeft ? "건너뛴 타일 하기" : "모두 완료";
    start.disabled = working || !skippedLeft;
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
  const retry = ["failed", "aborted", "incomplete"].includes(tile.status);
  start.textContent = working ? (runNow || sending ? "작업 중" : "다른 작업 중") : retry ? `이 타일 다시 (${tile.tile_no}번)`
    : done ? `다음 작업 (${tile.tile_no}번 타일)` : "작업 시작";
  start.disabled = working;
  setStep(runNow ? { cut: 1, move: 2 }[runNow.phase] || 0 : 0);
}

function showTab(tab) {
  for (const button of document.querySelectorAll(".order-tab")) {
    button.setAttribute("aria-selected", String(button.dataset.tab === tab));
    if (button.dataset.tab !== "pick") button.disabled = !order;
  }
  for (const name of ["pick", "sheet", "run"]) byId(`pane-${name}`).hidden = name !== tab;
  sessionStorage.setItem(KEY_TAB, tab);
}

async function confirmDraft() {
  if (!draft) return;
  const button = byId("order-ok");
  button.disabled = true;
  let saved;
  try {
    saved = await api("/api/orders", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ pieces: draft.pieces, material_key: draft.material, note: draft.note }) });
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
    const valid = value && pieces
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
// 판·조각은 흡착판(양면테이프)에 붙어 있어 사람이 떼야 한다. 로봇이 움직이는 동안 손을 넣지 않게 "멈추면"이라고 알린다.
const HAND_TEXT = { supply: "로봇이 지그 위에서 멈추면(3초) 판을 떼서 지그에 넣으세요", move: "로봇이 멈추면(2초) 조각을 떼세요" };
function showRunStage(text, hand = false) {
  const node = byId("run-stage");
  node.classList.toggle("hand", hand);
  node.hidden = !text;
  node.textContent = text || "";
}

// 작업 페이지(hmi.js)와 같은 길: 묶음 저장 → 서버에 실행을 맡김 → pollRun이 1초마다 진행을 보여 줌
async function startRun() {
  if (working || !order) return;
  const tile = currentTile();
  if (!tile) {   // 건너뛴 것만 남음: 건너뛰기를 풀고 첫 타일을 보여 준다(바로 자르지 않음)
    saveSkipped([]);
    renderRun();
    return;
  }
  if (byId("robot-link").dataset.connected !== "true") {
    showMessage("로봇이 연결되지 않아 작업을 시작할 수 없어요.", "warn");
    return;
  }
  if (!confirm(`${tile.tile_no}번 타일을 시작할까요?\n\n지그가 비어 있고 공급소에 새 판이 있나요?\n\n로봇이 판을 집어 지그 위에서 3초 멈추면, 손으로 떼서 지그에 넣으세요. 그다음 바로 재단을 시작해요.`)) return;
  const post = (path, body) => api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  working = sending = true;
  renderRun();
  try {
    const batch = await post(`/api/orders/${order.no}/tiles/${tile.tile_no}/start`, {});
    sessionStorage.setItem(KEY_WATCH, String(batch.batch_id));   // 답을 못 받아도 시작됐을 수 있으니 먼저 기억
    await post("/api/robot/run", { batch_id: batch.batch_id });
  } catch (error) {
    if (error.status) sessionStorage.removeItem(KEY_WATCH);   // 서버가 거절함: 시작 안 됨
    showMessage(error.status ? error.message : "서버 답을 못 받았어요. 시작됐을 수 있으니 로봇을 지켜보세요.", "bad");
  } finally {
    sending = working = false;
    await pollRun();
    await refreshRun();
  }
}

function skipTile() {
  const tile = currentTile();
  if (working || !tile) return;
  if (!confirm(`${tile.tile_no}번 타일(${tile.tile_type})을 건너뛸까요? 나중에 다시 할 수 있어요.`)) return;
  saveSkipped([...skipped(), tile.tile_no]);
  renderRun();
}

// 서버의 묶음 진행을 보여 준다. 이 탭에서 시작한 묶음이 끝났으면 한 번 알리고 결과 입력을 띄운다.
async function pollRun() {
  if (sending || !order) return;
  let run;
  try {
    run = await api("/api/robot/run");
  } catch { return; }   // 서버가 끊기면 마지막 상태를 그대로 둔다
  if (sending || !order) return;
  const key = () => `${working} ${runNow && runNow.batch_id} ${runNow && runNow.phase}`;
  const before = key();
  const mine = run.order_id === order.no;
  working = run.state === "running";
  runNow = working && mine ? run : null;
  const line = run.lines && run.phase === "cut" ? `선 ${run.index + 1}/${run.lines.length}` : "";
  const stage = `${line && `${line} · `}${run.stage || "시작 중"}`;
  showRunStage(runNow ? run.hand ? HAND_TEXT[run.phase] : stage : null, Boolean(runNow && run.hand));
  const watch = Number(sessionStorage.getItem(KEY_WATCH)) || null;
  if (watch && !working) {
    sessionStorage.removeItem(KEY_WATCH);
    await refreshRun();
    if (run.batch_id !== watch) showMessage("이 타일의 결과를 서버에서 확인하지 못했어요. 판을 확인하세요.", "warn");
    else finished(run, line);
  } else if (before !== key()) {
    await refreshRun();
  }
}

function finished(run, line) {
  const where = `${[line, run.stage].filter(Boolean).join(" ") || "시작 중"} · `;
  // 재단이 끝난 뒤(조각 옮기기)에 멈추면 타일은 완료로 남는다: 다시 자르지 않는다
  const after = run.phase === "move" && run.lines.every((l) => l.status === "done") ? " 재단은 끝났으니 남은 조각은 사람이 치우세요." : "";
  if (run.state === "stopped") { showMessage(stoppedText(run, where) + after, "bad"); return; }
  // 팀원 12-18: 실패한 단계는 건너뛰고 끝까지 간다 → "끝까지 했지만…"이면 어디서 멈췄는지는 붙이지 않는다
  if (run.state !== "done") { showMessage(`${run.message.startsWith("끝까지") ? "" : `${where}멈췄어요: `}${run.message}${after}`, "bad"); return; }
  const next = currentTile();
  if (next) { setStep(3); showMessage(`${run.sheet_no}번 타일 끝. 공급소에 새 판을 놓고 "다음 작업"을 누르세요.`); }
  else showMessage(skipped().length && progress.some((t) => t.status !== "completed") ? "건너뛴 타일만 남았어요." : `주문 #${order.no}의 타일을 모두 끝냈어요.`);
  const tile = progress && progress.find((t) => t.tile_no === run.sheet_no);
  if (tile && tile.status === "completed" && !tile.result) openResult(tile);   // 끝나면 바로 결과 입력
}

async function start() {
  try {
    materials = (await api("/api/materials")).materials;
    try {   // 추천 조건은 없어도 주문은 되니 실패해도 넘어간다
      for (const study of (await api("/api/cutcell/tuning")).studies) {
        const trial = study.trials.find((t) => t.trial_no === study.best_trial);
        if (trial && study.best_from === "is_best") bestTrial[trial.material_key] = trial;
      }
    } catch { /* 넘어감 */ }
  } catch (error) {
    const box = byId("order-error");
    box.textContent = error.status ? error.message : "서버에 연결하지 못했어요.";
    box.hidden = false;
    return;
  }
  draft = load(KEY_DRAFT);
  order = load(KEY_ORDER, true);   // 예전 A~G 주문(조각 정보 없음)은 버림
  renderPick();
  renderSheet();
  await refreshRun();
  const tab = sessionStorage.getItem(KEY_TAB);
  showTab(order && (tab === "sheet" || tab === "run") ? tab : "pick");
  byId("order-ok").addEventListener("click", confirmDraft);
  byId("to-run").addEventListener("click", () => showTab("run"));
  byId("run-start").addEventListener("click", startRun);
  byId("run-skip").addEventListener("click", skipTile);
  byId("result-form").addEventListener("submit", saveResult);
  byId("result-cancel").addEventListener("click", () => byId("result-dialog").close());
  for (const button of document.querySelectorAll(".order-tab")) {
    button.addEventListener("click", () => showTab(button.dataset.tab));
  }
  void pollStatus();
  void pollBlade();
  void pollRun();
  setInterval(pollRun, STATUS_POLL_MS);
}

void start();
