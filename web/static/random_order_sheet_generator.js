"use strict";
// 주문서 페이지 (/hmi/order): 하위 화면 3개
//   ① 주문 넣기: 시공 계획 페이지(/hmi/plan)에서 "주문서로 보내기"한 조각이 "확인 전" 주문으로 들어온다.
//      draft = {plan: true, pieces: [{name, cuts}], note} (조각 하나 = 타일 1장, 이름 = 조각 번호 LW-03 등, 선 = 그 조각의 선).
//      소재를 고르고 "확인"을 누르면 주문번호를 붙여 ②·③에 반영하고 ②로 넘어간다. 장 수 제한 없음.
//      12-17 사용자 결정: 예전 모양 A~G 무작위 주문(tile.json)은 폐기.
//   ② 주문서: 주문번호·시각·조각별 자를 선·합계.
//   ③ 기계 작업: 주문을 타일 1장씩 차례로 보여 준다. "작업 시작" = 지금 타일 1장을 로봇에 보냄(실제 재단, safe_arm line_cut.py).
//      타일 상태와 선은 서버 DB 기준.
// "확인"하면 서버 DB(orders, order_items, sheets, parts)에 저장하고 서버가 준 주문번호를 쓴다.
// ③에서 타일이 끝나면 사람이 결과(관통·품질 1~5·밀림·확인자·메모)를 넣는다(타일 1장마다, 사용자 결정).
// 같은 탭에서는 새로고침해도 화면이 유지된다(sessionStorage).
const KEY_DRAFT = "hmi-order-draft", KEY_ORDER = "hmi-order", KEY_TAB = "hmi-order-tab";
const STATUS_POLL_MS = 1000, BLADE_POLL_MS = 200, BLADE_STALE_S = 1;
const SVG = "http://www.w3.org/2000/svg";
const byId = (id) => document.getElementById(id);
let draft = null;      // ①의 아직 확인 전 주문 (시공 계획에서 보낸 조각)
let draftChecked = new Set();   // ① 주문 내용에서 지우려고 고른 조각 번호(목록 순서, 12-18 "몇 개 삭제")
let order = null;      // 확인한 주문
let materials = [];    // 서버 소재 표 [{material_key, name, in_script, ...}]

async function api(path, options = {}) {
  const response = await fetch(path, { cache: "no-store", ...options, signal: AbortSignal.timeout(5000) });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw Object.assign(new Error(body.error || `HTTP ${response.status}`), { status: response.status, body });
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
  const confirmed = draft && order && draft.made_at === order.made_at;
  picked(draft || { pieces: [] }).forEach(([name, n], index) => {
    const li = el("li", {}, list);
    const box = el("input", { type: "checkbox", class: "draft-chk", "aria-label": `${name} 고르기` }, li);
    box.checked = draftChecked.has(index);
    box.disabled = Boolean(confirmed);
    box.addEventListener("change", () => { box.checked ? draftChecked.add(index) : draftChecked.delete(index); renderDraftButtons(confirmed); });
    li.appendChild(tileSvg(name));
    el("span", {}, li, `${name} · 선 ${lineCount(name)}개`);
    el("span", { class: "n" }, li, `× ${n}`);
    // 12-18 사용자 "대기열 삭제 버튼": 확인 전이면 조각 하나씩 뺄 수 있다(확인한 주문은 ② 주문서의 "주문 삭제")
    const rm = el("button", { type: "button", class: "rm", title: confirmed ? "확인한 주문은 ② 주문서에서 \"주문 삭제\"로 지워요" : `${name} 빼기`,
      "aria-label": `${name} 빼기` }, li, "✕");
    rm.disabled = Boolean(confirmed);
    rm.addEventListener("click", () => removePiece(index));
  });
  renderDraftButtons(confirmed);
  renderMaterials();
  byId("draft-tiles").textContent = `${draft ? draft.total : 0}장`;
  byId("draft-lines").textContent = `${draft ? totalLines(draft) : 0}개`;
  byId("draft-state").textContent = !draft ? "" : confirmed ? `주문 #${order.no} 확인됨` : draft.material ? "확인 전" : "확인 전 · 소재를 먼저 고르세요";
  const ok = byId("order-ok");
  ok.disabled = !draft || confirmed || !draft.material;
  // 12-18: 소재를 안 고르면 확인이 꺼져 ③ 작업 시작까지 못 가는데 이유가 안 보였음 → 버튼 글자로 알려 줌
  ok.textContent = draft && !confirmed && !draft.material ? "소재를 먼저 고르세요" : "주문 확정";
}

// 12-18 지난 주문 다시 열기: 주문은 서버 DB에 있지만 화면은 이 탭(sessionStorage)만 기억해서, 탭을 닫거나 다른 PC에서 열면
//   ②·③으로 갈 길이 없었다 → 최근 주문 30개를 골라 다시 연다.
// ①의 "지난 주문"과 ③의 "다른 주문 열기"(12-18)가 같은 목록을 쓴다
const PAST_PICKERS = [["order-past", "order-open", "지난 주문"], ["run-past", "run-open", "다른 주문"]];
async function loadPastOrders() {
  let orders = null;
  try { ({ orders } = await api("/api/orders")); } catch { /* 아래에서 못 읽음으로 표시 */ }
  for (const [selectId, buttonId, word] of PAST_PICKERS) {
    const select = byId(selectId);
    if (!orders) {
      select.replaceChildren(el("option", { value: "" }, null, `${word}을 못 읽었어요`));
      select.disabled = true;
    } else {
      select.replaceChildren(el("option", { value: "" }, null, orders.length ? `${word} ${orders.length}개 중 고르기` : `${word} 없음`));
      for (const o of orders) {
        const failed = o.status !== "completed" && o.last_failed ? " · 실패 → 다시 시도" : "";
        el("option", { value: String(o.order_id) }, select,
          `#${o.order_id}${order && order.no === o.order_id ? " (지금)" : ""} · ${timeText(o.created_at)} · ${(o.tile_types || []).join(", ") || o.material_key || ""} · ${o.done}/${o.total_tiles}장 · ${ORDER_STATES[o.status] || o.status}${failed}`);
      }
      select.disabled = !orders.length;
    }
    byId(buttonId).disabled = true;
  }
}
async function openPastOrder(event) {
  const pick = PAST_PICKERS.find(([, buttonId]) => event && event.currentTarget && event.currentTarget.id === buttonId) || PAST_PICKERS[0];
  const no = Number(byId(pick[0]).value);
  if (!no || working) return;
  let detail;
  try {
    detail = await api(`/api/orders/${no}`);
  } catch (error) {
    showMessage(error.status ? error.message : "서버에 연결하지 못했어요.", "bad");
    return loadPastOrders();
  }
  for (const tile of detail.tiles) if (Array.isArray(tile.cuts)) pieceCuts[tile.tile_type] = tile.cuts;
  const pieces = detail.tiles.map((t) => ({ name: t.tile_type, cuts: cutsOf(t.tile_type) }));
  order = { plan: true, pieces, total: pieces.length, made_at: detail.created_at, note: detail.note || "",
    no: detail.order_id, confirmed_at: detail.created_at, material: detail.material_key };
  sessionStorage.setItem(KEY_ORDER, JSON.stringify(order));
  progress = null;
  renderPick();
  renderSheet();
  await refreshRun();
  showTab(detail.tiles.some((t) => t.status !== "completed") ? "run" : "sheet");
}

// 12-18 대기열 지우기: 확인 전 주문(draft, 이 탭의 sessionStorage에만 있음)에서 조각 하나 빼기 / 모두 비우기. 서버 DB는 건드리지 않는다.
function renderDraftButtons(confirmed) {
  const off = !draft || Boolean(confirmed);
  const why = confirmed ? "확인한 주문은 ② 주문서에서 \"주문 삭제\"로 지워요" : "";
  const clear = byId("draft-clear"), some = byId("draft-remove-checked");
  clear.disabled = off;
  clear.title = why || "주문 내용을 모두 비워요";
  some.disabled = off || !draftChecked.size;
  some.textContent = draftChecked.size ? `고른 ${draftChecked.size}개 지우기` : "고른 것 지우기";
  some.title = why || "체크한 조각만 지워요";
  const all = byId("draft-chk-all");
  const n = draft ? draft.pieces.length : 0;
  all.disabled = off || !n;
  all.checked = n > 0 && draftChecked.size === n;
  all.indeterminate = draftChecked.size > 0 && draftChecked.size < n;
}
function removeChecked() {
  if (!draft || !draftChecked.size || (order && draft.made_at === order.made_at)) return;
  const names = draft.pieces.filter((_, i) => draftChecked.has(i)).map((p) => p.name);
  if (!confirm(`고른 ${names.length}개(${names.slice(0, 6).join(", ")}${names.length > 6 ? " …" : ""})를 주문 내용에서 지울까요?`)) return;
  draft.pieces = draft.pieces.filter((_, i) => !draftChecked.has(i));
  saveDraft();
}
function saveDraft() {
  draftChecked = new Set();   // 목록 순서가 바뀌니 고른 것은 풀어 둔다
  if (draft && draft.pieces.length) {
    draft.total = draft.pieces.length;
    sessionStorage.setItem(KEY_DRAFT, JSON.stringify(draft));
  } else {
    draft = null;
    sessionStorage.removeItem(KEY_DRAFT);
  }
  renderPick();
}
function removePiece(index) {
  if (!draft || (order && draft.made_at === order.made_at)) return;
  draft.pieces.splice(index, 1);
  saveDraft();
}
function clearDraft() {
  if (!draft || (order && draft.made_at === order.made_at)) return;
  if (!confirm(`주문 내용 ${draft.pieces.length}장을 모두 비울까요?\n시공 계획에서 "주문서로 보내기"를 다시 누르면 다시 들어와요.`)) return;
  draft = null;
  saveDraft();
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
  warn.textContent = chosen && !chosen.in_script ? `${chosen.name}은(는) 아직 재단 값(materials.py)이 없어서 재단을 누르면 로봇이 움직이기 전에 멈춰요.` : "";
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
let working = false;
let otherTask = "";   // 12-18: 다른 곳에서 도는 로봇 작업 이름(있으면 ③ 시작을 막음)

const sequenceOf = (o) => picked(o).flatMap(([name, n]) => Array.from({ length: n }, () => name));
const currentTile = () => progress && progress.find((tile) => tile.status !== "completed");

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
  const list = byId("run-list");
  list.replaceChildren();
  // 12-18 타일 빼기: 이 타일과 그 뒤가 모두 작업 전일 때만(서버도 같은 규칙으로 확인), 마지막 1장은 "주문 삭제"로
  const lastTouched = tilesState.map((tile) => tile.status !== "waiting").lastIndexOf(true);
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
    if (progress && tile.status === "waiting" && tile.tile_no - 1 > lastTouched && tilesState.length > 1) {
      const rm = el("button", { type: "button", class: "rm", title: `${tile.tile_no}번 타일 빼기`, "aria-label": `${tile.tile_no}번 타일 빼기` }, li, "✕");
      rm.disabled = working;
      rm.addEventListener("click", () => removeTile(tile));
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
  byId("run-title").textContent = `주문 #${order.no} · ${tile.tile_no}번 타일` + (tile.status === "failed" || tile.status === "aborted" ? " · 지난번 실패 → 다시 시도" : "");
  drawTile(byId("run-tile"), tile.tile_type);
  el("b", {}, info, `${tile.tile_no}번 타일 · ${shapeLabel(tile.tile_type)}`);
  el("p", {}, info, `자를 선 ${lineCount(tile.tile_type)}개`);
  el("p", {}, info, `전체 ${tilesState.length}장 중 ${tile.tile_no}번째`);
  if (!working && ["failed", "aborted", "incomplete"].includes(tile.status)) el("p", { class: "warn" }, info, "다시 누르면 이 타일을 처음부터 다시 해요.");
  start.disabled = working || Boolean(otherTask);
  byId("run-auto").disabled = working || Boolean(otherTask);
  const why = otherTask ? `다른 곳에서 로봇 작업 중이에요 (${otherTask}). 끝나면 켜져요.` : "";
  start.title = why || "지금 타일의 선만 하나씩 재단해요(자재는 사람이 지그에 올림)";
  byId("run-auto").title = why || "공급소 자재 → 지그 정중앙 → 절단 → 조각 옮기기 (두 번 눌러야 시작)";
  if (otherTask && !working) el("p", { class: "warn" }, info, why);
  if (!working) setStep(0);
}

function showTab(tab) {
  for (const button of document.querySelectorAll(".order-tab")) {
    button.setAttribute("aria-selected", String(button.dataset.tab === tab));
    if (button.dataset.tab !== "pick") button.disabled = !order;
  }
  for (const name of ["pick", "sheet", "run"]) byId(`pane-${name}`).hidden = name !== tab;
  sessionStorage.setItem(KEY_TAB, tab);
  if (!working) void loadPastOrders();   // 12-18: 탭을 바꿀 때 주문 목록(상태·실패)을 새로 읽는다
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

// 주문 삭제 (12-18 사용자): 확인을 한 번 받고 DELETE /api/orders/<번호>. 재단 기록은 서버가 남긴다(주문 번호만 비움).
// 12-18 확인한 주문에서 작업 전 타일 1장 빼기 (서버 DELETE /api/orders/<번호>/tiles/<타일>)
async function removeTile(tile) {
  if (!order || working) return;
  if (!confirm(`${tile.tile_no}번 타일(${tile.tile_type})을 #${order.no} 주문에서 뺄까요?\n뒤 타일 번호가 하나씩 당겨져요.`)) return;
  try {
    await api(`/api/orders/${order.no}/tiles/${tile.tile_no}`, { method: "DELETE" });
  } catch (error) {
    showMessage(error.status ? error.message : "서버에 연결하지 못했어요. 타일을 빼지 않았어요.", "bad");
    await refreshRun();
    return;
  }
  await refreshRun();
  if (progress) {   // ②·①도 서버 기준으로 맞춘다
    const sameDraft = draft && draft.made_at === order.made_at;
    order.pieces = progress.map((t) => ({ name: t.tile_type, cuts: cutsOf(t.tile_type) }));
    order.total = order.pieces.length;
    sessionStorage.setItem(KEY_ORDER, JSON.stringify(order));
    if (sameDraft) {
      draft.pieces = order.pieces.slice();
      draft.total = order.total;
      sessionStorage.setItem(KEY_DRAFT, JSON.stringify(draft));
    }
    renderPick();
    renderSheet();
    renderRun();
  }
}

async function deleteOrder() {
  if (!order) return;
  if (!confirm(`#${order.no} 주문을 지울까요?\n주문서·타일 결과는 지워지고, 재단 기록(로봇 로그·DB)은 남아요. 되돌릴 수 없어요.`)) return;
  const button = byId("order-delete");
  button.disabled = true;
  byId("order-delete-run").disabled = true;
  try {
    await api(`/api/orders/${order.no}`, { method: "DELETE" });
  } catch (error) {
    button.disabled = false;
    byId("order-delete-run").disabled = false;
    showMessage(error.status ? error.message : "서버에 연결하지 못했어요. 주문을 지우지 않았어요.", "bad");
    return;
  }
  sessionStorage.removeItem(KEY_ORDER);
  sessionStorage.setItem(KEY_TAB, "pick");
  location.reload();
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
    // 12-18 태스크 간섭: 다른 곳(다른 PC·터미널·다른 탭)에서 로봇 작업 중이면 ③ 시작 버튼을 끄고 이유를 보여 준다
    const other = !working && status.busy ? (status.task_nodes || []).join(", ") || "작업" : "";
    if (other !== otherTask) { otherTask = other; renderRun(); }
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

// 12-19 정지·재개·비상정지 (작업 화면 hmi.js와 같음): 정지 = 긋는 중이면 그 자리, 아니면 패스·선 사이에서 멈춤 / 재개 = 이어 감 / 비상정지 = 멈추고 홈
let shownPauseReason = null;
function setRunPaused(result) {
  if (!byId("run-pause")) return false;   // 옛 화면(버튼 없음)
  const running = working && result && result.state === "running" && !result.home;
  byId("run-pause").disabled = !working || !!(result && result.paused) || (result && result.home);
  byId("run-resume").disabled = !(result && (result.paused || result.pause_pending));
  byId("run-pause").textContent = result && (result.paused || result.pause_pending) ? "정지됨" : "정지";
  if (result && result.paused && result.pause_reason && result.pause_reason !== shownPauseReason) { shownPauseReason = result.pause_reason; showMessage(`⚠ ${result.pause_reason}`, "warn"); }
  if (result && !result.paused) shownPauseReason = null;
  return running;
}
async function pauseRun() {
  try {
    await api("/api/robot/pause", { method: "POST" });
    if (byId("run-pause")) { byId("run-pause").disabled = true; byId("run-resume").disabled = false; byId("run-pause").textContent = "정지됨"; }
    showMessage("정지: 긋는 중이면 그 자리에서, 아니면 지금 패스·선을 마친 뒤 멈춰요. 재개를 누르면 이어 가요.", "warn");
  } catch (error) { showMessage(error.status ? error.message : "서버에 연결하지 못했어요.", "bad"); }
}
async function resumeRun() {
  try {
    await api("/api/robot/resume", { method: "POST" });
    if (byId("run-pause")) { byId("run-resume").disabled = true; byId("run-pause").textContent = "정지"; byId("run-pause").disabled = !working; }
    showMessage("재개: 멈춘 자리부터 이어 가요.");
  } catch (error) { showMessage(error.status ? error.message : "서버에 연결하지 못했어요.", "bad"); }
}
async function estopRun() {
  try {
    const r = await api("/api/estop", { method: "POST" });
    showMessage(r && r.homing ? "비상정지: 멈췄어요. 칼을 곧게 들어 올린 뒤 홈으로 가요(다시 누르면 그 자리에 멈춤)." : "로봇에 정지 신호를 보냈어요.", "bad");
  } catch (error) { showMessage(error.status ? error.message : "서버에 연결하지 못했어요. 물리 비상정지 버튼을 누르세요.", "bad"); }
}
async function waitWhilePaused(wait) {   // 선과 선 사이: 정지가 눌려 있으면 다음 선을 시작하지 않고 기다린다
  let s = await api("/api/robot/follow-line");
  while (s.pause_pending) { setRunPaused(s); showRunStage("정지됨 · 재개를 누르면 다음 선을 시작해요"); await wait(500); s = await api("/api/robot/follow-line"); }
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
      await waitWhilePaused(wait);
      const started = await post("/api/robot/follow-line", { x1: line.x1, y1: line.y1, x2: line.x2, y2: line.y2, line_id: line.line_id });
      if (started && started.skipped) { showMessage(`선 ${index + 1}: ⚠ ${started.why}`, "warn"); continue; }   // 12-18 지그 옆 아주 짧은 선
      let result = { state: "running", lines: [] };
      let stage = null;
      while (result.state === "running") {
        await wait(1000);
        result = await api("/api/robot/follow-line");
        setRunPaused(result);
        stage = result.stage ? result.stage.text : stage;
        showRunStage(`선 ${index + 1}/${batch.lines.length}${stage ? ` · ${stage}` : " · 시작 중"}`);
      }
      const where = stage ? `선 ${index + 1} ${stage} 단계에서 ` : "";
      if (result.state === "stopped") throw Object.assign(new Error(`${where}비상정지로 작업을 멈췄어요.`), { status: 500 });
      if (result.state !== "done") throw Object.assign(new Error(`${where}멈췄어요: ${result.lines.slice(-1)[0] || "로봇 동작이 중단됐어요."}`), { status: 500 });
    }
    showRunStage(null);
    working = false;
    setRunPaused(null);
    await refreshRun();
    if (!currentTile()) showMessage(`주문 #${order.no}의 타일을 모두 끝냈어요.`);
    else { setStep(3); showMessage(`${tile.tile_no}번 타일 끝. 다음 타일을 지그에 올리고 "선만 재단"을 누르세요.`); }
    const finished = progress && progress.find((t) => t.tile_no === tile.tile_no);
    if (finished && finished.status === "completed" && !finished.result) openResult(finished);   // 끝나면 바로 결과 입력
  } catch (error) {
    showRunStage(null);
    working = false;
    setRunPaused(null);
    await refreshRun();
    showMessage(error.status ? error.message : "서버에 연결하지 못했어요.", "bad");
  }
}

// 자동 공정 (12-17 로컬 환경): 이 타일을 묶음으로 저장 → /api/robot/task 한 번(공급소 자재 → 지그 → 절단 → 조각 옮기기).
// 자재는 공급소에서 흡착 그리퍼로 집어 지그 정중앙에 놓는다. 두 번 눌러야 시작. 선 결과는 서버가 끝난 뒤 선마다 남긴다.
let autoArmed = 0;
const AUTO_LABEL = "자동 공정 (주문 끝까지)";
async function startAuto() {
  if (working || !order) return;
  if (byId("robot-link").dataset.connected !== "true") {
    showMessage("로봇이 연결되지 않아 작업을 시작할 수 없어요.", "warn");
    return;
  }
  const tile = currentTile();
  if (!tile) return;
  const button = byId("run-auto");
  if (Date.now() >= autoArmed) {
    try {
      const missing = (await api("/api/robot/materials")).task_missing || [];
      if (missing.length) { showMessage(`자동 공정 좌표가 아직 없어요: ${missing.join(", ")}`, "warn"); return; }
    } catch { /* 서버가 시작할 때 다시 확인한다 */ }
    autoArmed = Date.now() + 5000;
    button.textContent = "한 번 더 누르면 로봇이 움직여요";
    setTimeout(() => { if (!working) button.textContent = AUTO_LABEL; }, 5100);
    return;
  }
  autoArmed = 0;
  button.textContent = AUTO_LABEL;
  const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
  const post = (path, body) => api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  working = true;
  byId("run-start").disabled = true;
  button.disabled = true;
  // 12-19 사용자 "주문서 넣으면 공정 전체를 다 자동으로 이어가게": 타일 하나가 끝나면 다음 타일을 바로 자동 공정으로 이어 간다.
  // 자재는 매번 공급소에서 흡착 그리퍼로 집어 오므로 사람이 지그에 올릴 단계는 없다. 공급소가 비면 투입 소재 확인이 멈추고 알린다.
  // 멈추는 경우: 비상정지·취소, 투입 소재 없음, 자동 공정 실패, 같은 타일이 끝나지 않음(실패한 선이 남음).
  const notes = [];
  let doneTiles = 0;
  try {
    for (let tile = currentTile(); tile; tile = currentTile()) {
      await waitWhilePaused(wait);   // 타일 사이에 정지가 눌려 있으면 다음 타일을 시작하지 않는다
      const total = progress ? progress.length : 0, nth = progress ? progress.findIndex((t) => t.tile_no === tile.tile_no) + 1 : 0;
      setStep(1);
      const batch = await post(`/api/orders/${order.no}/tiles/${tile.tile_no}/start`, {});
      await refreshRun();
      const started = await post("/api/robot/task", { lines: batch.lines.map(({ x1, y1, x2, y2, line_id }) => ({ x1, y1, x2, y2, line_id })), confirm: true,
                                                       keep: tile.keep || undefined });   // 12-19 쓸 부분 영역 → 쓸·버릴 부분을 다른 자리에
      // 12-18: 지그 바로 옆의 아주 짧은 선은 서버가 건너뛴다(완료·건너뜀으로 기록) → 남은 부분은 손으로 떼라고 알려 준다
      if (started && started.skipped && started.skipped.length) notes.push(`${tile.tile_no}번: ${started.skipped.join(" / ")}`);
      let result = { state: "running", lines: [] };
      let stage = null;
      while (result.state === "running") {
        await wait(1000);
        result = await api("/api/robot/follow-line");
        setRunPaused(result);
        stage = result.stage ? result.stage.text : stage;
        showRunStage(`자동 공정 · 타일 ${nth}/${total}${stage ? ` · ${stage}` : " · 시작 중"}`);
      }
      if (result.no_material) throw Object.assign(new Error(`⚠ 투입 소재 없음 (${tile.tile_no}번 타일): 공급소가 비었거나 집기에 실패했어요. 공구를 정리하고 홈으로 갔어요. 자재를 채운 뒤 "자동 공정"을 다시 누르면 남은 타일부터 이어 가요.`), { status: 500 });
      if (result.state === "stopped") throw Object.assign(new Error(`비상정지·취소로 자동 공정을 멈췄어요 (${tile.tile_no}번 타일). 다시 누르면 남은 타일부터 이어 가요.`), { status: 500 });
      if (result.state !== "done") throw Object.assign(new Error(`자동 공정이 멈췄어요 (${tile.tile_no}번 타일): ${result.lines.slice(-1)[0] || "로봇 동작이 중단됐어요."}`), { status: 500 });
      await wait(500);   // 서버가 선 결과를 남길 시간
      await refreshRun();
      doneTiles++;
      const again = currentTile();
      if (again && again.tile_no === tile.tile_no) throw Object.assign(new Error(`${tile.tile_no}번 타일에 못 자른 선이 남아 이어 가지 않고 멈췄어요. 판을 확인한 뒤 다시 누르세요.`), { status: 500 });
    }
    showRunStage(null);
    working = false;
    setRunPaused(null);
    button.disabled = false;
    await refreshRun();
    showMessage(`주문 #${order.no}의 타일을 모두 끝냈어요 (이번에 ${doneTiles}장)${notes.length ? ` · ⚠ ${notes.join(" / ")}` : ""}. 결과는 오른쪽 목록의 "결과 입력"으로 남겨 주세요.`, notes.length ? "warn" : undefined);
  } catch (error) {
    showRunStage(null);
    working = false;
    setRunPaused(null);
    button.disabled = false;
    await wait(500);
    await refreshRun();
    showMessage(error.status ? error.message : "서버에 연결하지 못했어요.", "bad");
  }
}

async function start() {
  try {
    materials = (await api("/api/materials")).materials;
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
  for (const [selectId, buttonId] of PAST_PICKERS) {
    byId(selectId).addEventListener("change", () => { byId(buttonId).disabled = !byId(selectId).value; });
    byId(buttonId).addEventListener("click", openPastOrder);
  }
  void loadPastOrders();
  byId("to-run").addEventListener("click", () => showTab("run"));
  byId("order-delete").addEventListener("click", deleteOrder);
  byId("order-delete-run").addEventListener("click", deleteOrder);
  byId("draft-clear").addEventListener("click", clearDraft);
  byId("draft-remove-checked").addEventListener("click", removeChecked);
  byId("draft-chk-all").addEventListener("change", (e) => {
    draftChecked = e.target.checked && draft ? new Set(draft.pieces.map((_, i) => i)) : new Set();
    renderPick();
  });
  byId("run-start").addEventListener("click", startRun);
  byId("run-auto").addEventListener("click", startAuto);
  byId("run-auto").textContent = AUTO_LABEL;
  byId("run-auto").title = "남은 타일 전부를 차례로: 공급소 자재 → 지그 → 절단 → 조각 옮기기. 투입 소재가 없으면 멈추고 알려요";
  byId("run-pause")?.addEventListener("click", pauseRun);   // 서버를 다시 켜기 전(옛 화면)에는 버튼이 없을 수 있음
  byId("run-resume")?.addEventListener("click", resumeRun);
  byId("run-estop")?.addEventListener("click", estopRun);
  byId("result-form").addEventListener("submit", saveResult);
  byId("result-cancel").addEventListener("click", () => byId("result-dialog").close());
  for (const button of document.querySelectorAll(".order-tab")) {
    button.addEventListener("click", () => showTab(button.dataset.tab));
  }
  void pollStatus();
  void pollBlade();
}

void start();
