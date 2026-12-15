"use strict";
// 주문서 페이지 (/hmi/order): 하위 화면 3개
//   ① 주문 넣기: "주문서 만들기"를 누르면 모양 A~G 개수를 무작위로 정한다(모양마다 0~5개, 전체 2~8장).
//      뽑는 법(사용자 결정): 전체 장수를 2~8에서 고르게 고른 뒤, 그 수만큼 모양을 하나씩 무작위로 뽑는다(5개 찬 모양은 다시 뽑음).
//      "확인"을 누르면 주문번호를 붙여 ②·③에 반영하고 ②로 넘어간다.
//   ② 주문서: 주문번호·시각·모양별 개수·자를 선·합계.
//   ③ 기계 작업: 주문을 타일 1장씩 풀어 차례로 보여 준다. 목록은 모두 "대기"(작업 보내기 연결 전).
//      로봇 연결 여부와 칼날 방향만 실제 값이다.
// "확인"하면 서버 DB(orders, order_items)에 저장하고 서버가 준 주문번호를 쓴다(2026-12-15, 사용자 결정).
// 같은 탭에서는 새로고침해도 화면이 유지된다(sessionStorage).
const TOTAL_MIN = 2, TOTAL_MAX = 8, PER_TYPE_MAX = 5;
const KEY_DRAFT = "hmi-order-draft", KEY_ORDER = "hmi-order", KEY_TAB = "hmi-order-tab";
const STATUS_POLL_MS = 1000, BLADE_POLL_MS = 200, BLADE_STALE_S = 1;
const SVG = "http://www.w3.org/2000/svg";
const byId = (id) => document.getElementById(id);
let tiles = null;      // tile.json types: { A: { cuts: [...] }, ... }
let draft = null;      // ①에서 만든(아직 확인 전) 개수
let order = null;      // 확인한 주문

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
  return { counts, total, made_at: new Date().toISOString() };
}

const lineCount = (name) => tiles[name].cuts.length;
const picked = (o) => Object.entries(o.counts).filter(([, n]) => n > 0);
const totalLines = (o) => picked(o).reduce((sum, [name, n]) => sum + n * lineCount(name), 0);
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
  for (const cut of tiles[name].cuts) {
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
    const count = draft ? draft.counts[name] : 0;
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
  for (const [name, n] of draft ? picked(draft) : []) {
    const li = el("li", {}, list);
    li.appendChild(tileSvg(name));
    el("span", {}, li, `${name} 모양`);
    el("span", { class: "n" }, li, `× ${n}`);
  }
  byId("draft-tiles").textContent = `${draft ? draft.total : 0}장`;
  byId("draft-lines").textContent = `${draft ? totalLines(draft) : 0}개`;
  const confirmed = draft && order && draft.made_at === order.made_at;
  byId("draft-state").textContent = !draft ? "" : confirmed ? `주문 #${order.no} 확인됨` : "확인 전";
  byId("order-make").disabled = false;
  byId("order-ok").disabled = !draft || confirmed;
}

// ② 주문서
function renderSheet() {
  const paper = byId("paper");
  paper.replaceChildren();
  if (!order) return;
  const head = el("header", {}, paper);
  const left = el("div", {}, head);
  el("h2", {}, left, "타일 재단 주문서");
  el("div", { class: "sub" }, left, "150 × 150 mm 바닥 타일");
  const meta = el("div", { class: "meta" }, head);
  meta.append("주문번호 ");
  el("b", {}, meta, `#${order.no}`);
  el("br", {}, meta);
  meta.append(timeText(order.confirmed_at));
  const table = el("table", {}, paper);
  const headRow = el("tr", {}, el("thead", {}, table));
  for (const [text, cls] of [["모양", ""], ["", ""], ["자를 선", "num"], ["수량", "num"]]) el("th", cls ? { class: cls } : {}, headRow, text);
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
  byId("side-tiles").textContent = `${order.total}장`;
  byId("side-lines").textContent = `${totalLines(order)}개`;
}

// ③ 기계 작업: 모양 순서(A→G)대로 타일 1장씩
function renderRun() {
  if (!order) return;
  const sequence = picked(order).flatMap(([name, n]) => Array.from({ length: n }, () => name));
  const list = byId("run-list");
  list.replaceChildren();
  sequence.forEach((name, index) => {
    const li = el("li", index === 0 ? { class: "now" } : {}, list);
    el("span", { class: "no" }, li, String(index + 1));
    li.appendChild(tileSvg(name));
    el("span", {}, li, `${name} · 선 ${lineCount(name)}개`);
    el("span", { class: "badge" }, li, "대기");
  });
  byId("run-count").textContent = `0 / ${sequence.length}장 완료`;
  byId("run-title").textContent = `주문 #${order.no} · 1번 타일`;
  drawTile(byId("run-tile"), sequence[0]);
  const info = byId("run-info");
  info.replaceChildren();
  el("b", {}, info, `1번 타일 · ${sequence[0]} 모양`);
  el("p", {}, info, `자를 선 ${lineCount(sequence[0])}개`);
  el("p", {}, info, `전체 ${sequence.length}장 중 첫 번째`);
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
      body: JSON.stringify({ counts: draft.counts }) });
  } catch (error) {
    renderPick();
    showMessage(error.status ? error.message : "서버에 연결하지 못했어요. 주문을 저장하지 않았어요.", "bad");
    return;
  }
  order = { ...draft, no: saved.order_id, confirmed_at: saved.created_at };
  sessionStorage.setItem(KEY_ORDER, JSON.stringify(order));
  renderPick();
  renderSheet();
  renderRun();
  showTab("sheet");
}

function load(key, needsNo = false) {
  try {
    const value = JSON.parse(sessionStorage.getItem(key));
    const valid = value && value.counts && Object.keys(value.counts).every((name) => name in tiles)
      && (!needsNo || (Number.isInteger(value.no) && typeof value.confirmed_at === "string"));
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

function startRun() {
  const connected = byId("robot-link").dataset.connected === "true";
  showMessage(connected ? "작업 보내기는 아직 연결되지 않았어요." : "로봇이 연결되지 않아 작업을 시작할 수 없어요.", "warn");
}

async function start() {
  try {
    tiles = (await api("/api/tiles")).types;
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
  renderRun();
  const tab = sessionStorage.getItem(KEY_TAB);
  showTab(order && (tab === "sheet" || tab === "run") ? tab : "pick");
  byId("order-make").addEventListener("click", makeDraft);
  byId("order-ok").addEventListener("click", confirmDraft);
  byId("to-run").addEventListener("click", () => showTab("run"));
  byId("run-start").addEventListener("click", startRun);
  for (const button of document.querySelectorAll(".order-tab")) {
    button.addEventListener("click", () => showTab(button.dataset.tab));
  }
  void pollStatus();
  void pollBlade();
}

void start();
