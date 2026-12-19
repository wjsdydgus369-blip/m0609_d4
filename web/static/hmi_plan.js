"use strict";
// 시공 계획 페이지 (/hmi/plan): 팀원 TileCut 시공 계획 화면을 옮긴 것 (12-17, 사용자 결정).
//   방 고르기 → 미리보기(tilecut/planner.js가 타일 배치 · 재단 조각 계산) → "주문서로 보내기".
//   보내면 조각 하나 = 타일 1장, 선 = 그 조각의 재단선(150 × 150 판 좌표)으로 주문서 ① 주문 넣기에 들어간다.
//   소재 고르기 · 확인은 주문서에서 한다. 장 수 제한 없음.
// 타일: 실제 600 × 600 mm를 1:4로 줄여 우리 판 150 × 150 mm에 맞춘다(사용자 결정). 정사각이라 방향 선택은 없음.

const BOARD_MM = 150;
// TileCut settings.schema.json 기본값 그대로, 바꾼 것만 주석.
const S = {
  scale: 4,                      // 바꿈: 1:10 → 1:4 (600 → 150 mm)
  spec_a_w: 600, spec_a_h: 600,  // 규격 A만 씀
  spec_b_w: 600, spec_b_h: 600,  // 규격 B(600 × 1200)는 판에 안 들어가서 안 씀
  grout: 3, min_cut: 10, circle_segments: 8, min_pick: 20,
  jig_w: BOARD_MM, jig_h: BOARD_MM,   // 바꿈: 우리 판 150 × 150을 그대로 지그에 올림
  passes: 3, cut_speed: 8, pick_s: 20, turn_s: 2, peel_s: 5,   // 예상 시간 계산용(화면에 안 보여 줌)
};
const TYPE = { line: "직선", diag: "사선", hole: "따내기", poly: "다각 근사" };
const KEY_DRAFT = "hmi-order-draft", KEY_TAB = "hmi-order-tab", KEY_PLAN = "hmi-plan";
const SVG = "http://www.w3.org/2000/svg";
const byId = (id) => document.getElementById(id);
const P = { cat: "전체", room: null, origin: "corner", pattern: "grid", plan: null, sel: null, chk: new Set() };   // chk: 주문서로 보낼 조각(12-18 사용자 "선택한 것만 보낼 수 있게", 미리보기하면 전부 고름)
let rooms = [];

const num = (v, d = 0) => Number(v).toLocaleString("ko-KR", { minimumFractionDigits: d, maximumFractionDigits: d });
const room = () => rooms.find((r) => r.id === P.room);
const opts = () => ({ spec: "A", ori: "v", pattern: P.pattern, origin: P.origin });
const toBoard = (v) => Math.round(v * (BOARD_MM / S.spec_a_w) * 100) / 100;   // 조각 좌표(실제 mm) → 판 mm
const clampBoard = (v) => Math.min(BOARD_MM, Math.max(0, toBoard(v)));

function el(tag, attrs = {}, parent = null, text = null) {
  const node = tag.startsWith("svg:") ? document.createElementNS(SVG, tag.slice(4)) : document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  if (text !== null) node.textContent = text;
  if (parent) parent.appendChild(node);
  return node;
}

// ── 그림 (TileCut ui.js Draw.thumb · Draw.room을 옮김) ──
const pathOf = (p) => "M" + p.map((q) => q[0].toFixed(1) + " " + q[1].toFixed(1)).join("L") + "Z";

function thumbSvg(r) {
  const [x0, y0, x1, y1] = Planner.bbox(r.outer), m = Math.max(x1 - x0, y1 - y0) * 0.04;
  const svg = el("svg:svg", { viewBox: `${x0 - m} ${y0 - m} ${x1 - x0 + 2 * m} ${y1 - y0 + 2 * m}`, "aria-hidden": "true" });
  el("svg:path", { d: pathOf(r.outer) }, svg);
  return svg;
}

function roomSvg(r, plan) {
  const [x0, y0, x1, y1] = Planner.bbox(r.outer), W = x1 - x0, H = y1 - y0, M = Math.max(W, H);
  const pad = M * 0.085, fs = M * 0.021;
  const svg = el("svg:svg", { viewBox: `${x0 - pad} ${y0 - pad} ${W + 2 * pad} ${H + 2 * pad}`, preserveAspectRatio: "xMidYMid meet",
    role: "img", "aria-label": `${r.name} 시공도` });
  const defs = el("svg:defs", {}, svg);
  const hatch = el("svg:pattern", { id: "hatch", width: M * 0.012, height: M * 0.012, patternUnits: "userSpaceOnUse", patternTransform: "rotate(45)" }, defs);
  el("svg:rect", { width: M * 0.003, height: M * 0.012, fill: "#566174" }, hatch);
  el("svg:path", { class: "floor", d: pathOf(r.outer) }, svg);
  if (plan) {
    const g = el("svg:g", {}, svg);
    for (const t of plan.tiles) {
      const d = pathOf(t.po) + t.holes.map(pathOf).join("");
      if (t.kind === "cut") el("svg:path", { class: `t-cut ${t.piece.type}${P.sel === t.piece.id ? " on" : ""}`, "fill-rule": "evenodd", "data-p": t.piece.id, d }, g);
      else el("svg:path", { class: `t-${t.kind}`, "fill-rule": "evenodd", d }, g);
    }
    for (const t of plan.tiles) {   // 조각 번호 (너무 작은 조각은 생략)
      if (t.kind !== "cut") continue;
      const b = Planner.bbox(t.po), w = b[2] - b[0], h = b[3] - b[1];
      if (Math.min(w, h) < M * 0.03 || t.piece.area < t.w * t.h * 0.2) continue;
      let cx = 0, cy = 0, A = 0;
      t.po.forEach((q, i) => { const n = t.po[(i + 1) % t.po.length], c = q[0] * n[1] - n[0] * q[1]; A += c; cx += (q[0] + n[0]) * c; cy += (q[1] + n[1]) * c; });
      el("svg:text", { class: "pno", x: cx / (3 * A), y: cy / (3 * A), "font-size": Math.min(fs * 1.05, Math.min(w, h) * 0.5) }, svg, String(t.piece.no));
    }
  }
  const cols = r.cols.map((c) => Planner.poly(c, S.circle_segments));
  r.cols.forEach((c, i) => {
    el("svg:path", { class: "col", d: pathOf(cols[i]) }, svg);
    if (c.circle) el("svg:circle", { class: "col-x", fill: "none", "stroke-dasharray": M * 0.008, cx: c.circle[0], cy: c.circle[1], r: c.circle[2] }, svg);
    else { const b = Planner.bbox(c); el("svg:path", { class: "col-x", d: `M${b[0]} ${b[1]}L${b[2]} ${b[3]}M${b[2]} ${b[1]}L${b[0]} ${b[3]}` }, svg); }
  });
  el("svg:path", { class: "wall", d: pathOf(r.outer) }, svg);
  for (const [ax, ay, bx, by, nx, ny] of r.doors) {
    const w = Math.hypot(bx - ax, by - ay), lx = ax + nx * w, ly = ay + ny * w, sw = (nx * (by - ay) - ny * (bx - ax)) > 0 ? 1 : 0;
    el("svg:path", { class: "door-gap", d: `M${ax} ${ay}L${bx} ${by}` }, svg);
    el("svg:path", { class: "door", d: `M${ax} ${ay}L${lx} ${ly}A${w} ${w} 0 0 ${sw} ${bx} ${by}` }, svg);
  }
  const a = y0 - pad * 0.5, b = x0 - pad * 0.5, t = pad * 0.14, dim = el("svg:g", { class: "dim" }, svg);
  for (const [p1, p2, p3, p4] of [[x0, a, x1, a], [x0, a - t, x0, a + t], [x1, a - t, x1, a + t], [b, y0, b, y1], [b - t, y0, b + t, y0], [b - t, y1, b + t, y1]]) {
    el("svg:line", { x1: p1, y1: p2, x2: p3, y2: p4 }, dim);
  }
  el("svg:text", { x: (x0 + x1) / 2, y: a - t * 1.6, "font-size": fs }, dim, num(W));
  el("svg:text", { transform: `translate(${b - t * 1.6} ${(y0 + y1) / 2}) rotate(-90)`, "font-size": fs }, dim, num(H));
  return svg;
}

// 조각 → 판 150 × 150 위 선 [{from, to}] (조각 좌표는 타일 왼쪽 위 원점, y 아래 = 우리 화면 좌표와 같은 방향)
const cutsOf = (p) => p.segs.map(([a, b]) => ({ from: [clampBoard(a[0]), clampBoard(a[1])], to: [clampBoard(b[0]), clampBoard(b[1])] }))
  .filter((c) => c.from[0] !== c.to[0] || c.from[1] !== c.to[1]);

function drawPiece(p) {
  const svg = byId("plan-tile");
  svg.replaceChildren();
  el("svg:rect", { class: "board", x: 0, y: 0, width: BOARD_MM, height: BOARD_MM }, svg);
  if (!p) return;
  const keep = [p.lo, ...p.lh].map((poly) => "M" + poly.map((q) => `${toBoard(q[0])} ${toBoard(q[1])}`).join("L") + "Z").join("");
  el("svg:path", { class: "keep", d: keep, "fill-rule": "evenodd" }, svg);
  for (const c of cutsOf(p)) el("svg:line", { class: "cut", x1: c.from[0], y1: c.from[1], x2: c.to[0], y2: c.to[1] }, svg);
}

// ── 화면 ──
function renderRooms() {
  const cats = ["전체", ...new Set(rooms.map((r) => r.cat))];
  const seg = byId("plan-cats");
  seg.replaceChildren(...cats.map((c) => {
    const b = el("button", { type: "button", "aria-pressed": String(c === P.cat) }, null, c);
    b.addEventListener("click", () => { P.cat = c; renderRooms(); });
    return b;
  }));
  const list = byId("plan-room-list");
  list.replaceChildren(...rooms.filter((r) => P.cat === "전체" || r.cat === P.cat).map((r) => {
    const li = el("li");
    const b = el("button", { type: "button", class: "plan-room", "aria-pressed": String(r.id === P.room) }, li);
    b.appendChild(thumbSvg(r));
    const text = el("span", {}, b);
    el("b", {}, text, r.name);
    el("small", {}, text, r.size);
    b.addEventListener("click", () => { P.room = r.id; P.plan = null; P.sel = null; save(); renderAll(); });
    return li;
  }));
}

function renderOptions() {
  for (const [id, key] of [["plan-origin", "origin"], ["plan-pattern", "pattern"]]) {
    for (const b of byId(id).querySelectorAll("button")) b.setAttribute("aria-pressed", String(b.dataset.v === P[key]));
  }
}

function renderStage() {
  const r = room(), pl = P.plan;
  const head = byId("plan-head");
  head.replaceChildren();
  el("span", { class: "plan-code" }, head, r.code);
  el("h2", {}, head, r.name);
  el("span", { class: "order-hint" }, head, r.size);
  for (const t of r.tags) el("span", { class: "plan-tag" }, head, t);
  if (pl) {
    const legend = el("span", { class: "plan-legend" }, head);
    const sw = (cls, text) => { const s = el("span", {}, legend); el("i", { class: `sw ${cls}` }, s); s.append(text); };
    sw("full", "온장");
    for (const t of ["line", "diag", "hole", "poly"]) if (pl.pieces.some((p) => p.type === t)) sw(t, TYPE[t]);
    if (pl.thin) sw("thin", "최소 폭 미만");
  }
  byId("plan-canvas").replaceChildren(roomSvg(r, pl));
  const foot = byId("plan-foot");
  foot.replaceChildren();
  if (!pl) el("span", { class: "order-hint" }, foot, "\"미리보기\"를 누르면 타일 배치와 재단 조각을 계산해요.");
  // 지그 · 집기 크기 경고는 TileCut 로봇 기준이라 안 보여 줌. 최소 폭 미만(몰탈 마감)만.
  else if (pl.thin) el("span", { class: "plan-tag" }, foot, `최소 폭 미만 ${pl.thin}곳 · 시공 때 몰탈 마감 (주문에 안 들어감)`);
}

function renderSide() {
  const pl = P.plan;
  const cutP = pl ? pl.pieces.filter((p) => !p.fromOffcut) : [];
  const lines = cutP.reduce((s, p) => s + cutsOf(p).length, 0);
  const shared = pl ? pl.pieces.length - cutP.length : 0;
  // 주문 타일 = 재단 조각 수, 절단 길이 = 150 판 기준(실제 길이 ÷ 4)
  const kpi = [["바닥 면적", pl ? `${num(pl.areaM2, 1)} m²` : "–"], ["온장 (안 자름)", pl ? `${pl.full}장` : "–"],
    ["주문 타일", pl ? `${cutP.length}장${shared ? ` (남은 쪽 ${shared})` : ""}` : "–"], ["자를 선", pl ? `${lines}개` : "–"],
    ["절단 길이", pl ? `${num(pl.len / S.scale / 1000, 2)} m` : "–"]];
  byId("plan-kpi").replaceChildren(...kpi.map(([k, v]) => { const d = el("div"); el("dt", {}, d, k); el("dd", {}, d, v); return d; }));
  byId("plan-count").textContent = pl ? `${pl.pieces.length}개` : "";
  const body = byId("plan-list");
  body.replaceChildren();
  if (!pl) el("td", { colspan: 5, class: "none" }, el("tr", {}, body), "미리보기 전이에요.");
  for (const p of pl ? pl.pieces : []) {
    const tr = el("tr", { "data-p": p.id, class: p.id === P.sel ? "on" : "" }, body);
    const box = el("input", { type: "checkbox", class: "plan-chk", "aria-label": `${p.id} 보내기` }, el("td", { class: "chk" }, tr));
    box.checked = P.chk.has(p.id);
    box.disabled = !cutsOf(p).length || !!p.fromOffcut;   // 선이 없는 조각, 다른 조각의 남은 쪽을 쓰는 조각은 안 보냄
    box.addEventListener("click", (e) => { e.stopPropagation(); box.checked ? P.chk.add(p.id) : P.chk.delete(p.id); renderSendState(); });
    el("td", { class: "id" }, tr, p.id);
    const type = el("td", {}, tr);
    el("i", { class: `sw ${p.type}` }, type);
    type.append(TYPE[p.type]);
    el("td", { class: "num" }, tr, `${num(toBoard(p.bw), 1)} × ${num(toBoard(p.bh), 1)}`);
    el("td", { class: "num" }, tr, p.fromOffcut ? `${p.fromOffcut} 남은 쪽` : String(cutsOf(p).length));
  }
  const sel = pl && pl.pieces.find((p) => p.id === P.sel);
  drawPiece(sel);
  byId("plan-tile-text").textContent = sel && sel.fromOffcut
    ? `${sel.id} · ${sel.fromOffcut}를 자르고 남은 쪽을 그대로 써요 (따로 자르지 않음, 판 1장 절약)`
    : sel
    ? `${sel.id} · ${TYPE[sel.type]} · 선 ${cutsOf(sel).length}개 (빨간 선이 자르는 곳, 밝은 곳이 남는 조각)`
    : "조각을 누르면 150 × 150 판에서 자를 선이 보여요.";
  // 12-18 사용자 "주황색 선택한 거 한 개만 보내기": 눌러서 고른(주황) 조각 하나만 체크와 상관없이 바로 보낸다
  let one = byId("plan-send-one");
  if (!one) {
    one = el("button", { id: "plan-send-one", type: "button", class: "order-btn ok plan-send-one" }, byId("plan-tile-text").parentNode);
    one.addEventListener("click", () => { const p = P.plan && P.plan.pieces.find((q) => q.id === P.sel); if (p) send([p]); });
  }
  one.hidden = !sel;
  one.disabled = !sel || !cutsOf(sel).length || !!sel.fromOffcut;
  one.textContent = sel ? (cutsOf(sel).length ? `${sel.id}만 주문서로 보내기` : `${sel.id}는 자를 선이 없어요`) : "";
  renderSendState();
}

// 보낼 조각 수 → 버튼 글자·전체 체크 상태
const sendable = () => (P.plan ? P.plan.pieces.filter((p) => P.chk.has(p.id) && !p.fromOffcut && cutsOf(p).length) : []);
function renderSendState() {
  const pl = P.plan, n = sendable().length, all = pl ? pl.pieces.filter((p) => !p.fromOffcut && cutsOf(p).length).length : 0;
  const send = byId("plan-send");
  send.disabled = !n;
  send.textContent = pl && n < all ? `고른 ${n}개 주문서로 보내기` : "주문서로 보내기";
  const head = byId("plan-chk-all");
  head.disabled = !all;
  head.checked = all > 0 && n === all;
  head.indeterminate = n > 0 && n < all;
}

function renderAll() { renderRooms(); renderOptions(); renderStage(); renderSide(); }

// 12-19 사용자 "가로로 긴 건 4장 쓰는 건 소재 낭비": 판을 곧은 선 하나로 둘로 나눠 한쪽만 쓰는 조각(A)의 남은 쪽이
// 다른 조각(B, 곧은 선 하나로 끝나는 띠)과 폭이 같으면 B는 따로 자르지 않고 A의 남은 쪽을 쓴다(주문에서 빠짐, 판 1장 절약).
const T = S.spec_a_w, TOL = 1.0;   // 실제 mm (판 0.25mm)
function fullCut(p) {   // 판을 끝에서 끝까지 가르는 곧은 선 하나 → { axis, at } (조각이 그 선 한쪽에만 있을 때)
  const full = p.segs.filter(([a, b]) => (Math.abs(a[0] - b[0]) < 0.01 && Math.abs(Math.abs(a[1] - b[1]) - T) < 0.5)
    || (Math.abs(a[1] - b[1]) < 0.01 && Math.abs(Math.abs(a[0] - b[0]) - T) < 0.5));
  if (full.length !== 1) return null;
  const [a] = full[0], axis = Math.abs(a[0] - full[0][1][0]) < 0.01 ? 0 : 1, at = a[axis];
  const [x0, y0, x1, y1] = Planner.bbox(p.lo), lo = axis ? y0 : x0, hi = axis ? y1 : x1;
  if (Math.abs(lo) < 0.01 && Math.abs(hi - at) < 0.01) return { axis, at, spare: T - at };      // 조각이 0~at → 남은 쪽 at~T
  if (Math.abs(lo - at) < 0.01 && Math.abs(hi - T) < 0.01) return { axis, at, spare: at };      // 조각이 at~T → 남은 쪽 0~at
  return null;
}
function shareOffcuts(pl) {
  const used = new Set();
  for (const b of pl.pieces) {
    const fb = b.segs.length === 1 ? fullCut(b) : null;
    if (!fb || b.lh.length) continue;
    const width = T - fb.spare;   // B가 쓰는 폭
    const a = pl.pieces.find((q) => q !== b && !q.fromOffcut && !used.has(q.id) && !pl.pieces.some((r) => r.fromOffcut === q.id) && (() => { const f = fullCut(q); return f && Math.abs(f.spare - width) <= TOL; })());
    if (!a) continue;
    b.fromOffcut = a.id;
    used.add(a.id);
  }
}

// 12-19 사용자 "버릴 부분 쓸 부분 나눠서 구역 이동": 판에서 쓸 부분 = 조각 다각형(구멍 제외) + 이 조각의 남은 쪽을 쓰는 조각(BS-03 등). 판 좌표
function keepOf(p) {
  const polys = [p.lo.map((q) => [toBoard(q[0]), toBoard(q[1])])];
  const holes = p.lh.map((h) => h.map((q) => [toBoard(q[0]), toBoard(q[1])]));
  if (P.plan && P.plan.pieces.some((b) => b.fromOffcut === p.id)) {
    const f = fullCut(p), a = toBoard(f.at), lowSide = Math.abs(Planner.bbox(p.lo)[f.axis] - 0) < 0.01;   // 조각이 0~at이면 남은 쪽은 at~150
    const [s0, s1] = lowSide ? [a, BOARD_MM] : [0, a];
    polys.push(f.axis === 0 ? [[s0, 0], [s1, 0], [s1, BOARD_MM], [s0, BOARD_MM]] : [[0, s0], [BOARD_MM, s0], [BOARD_MM, s1], [0, s1]]);
  }
  return { polys, holes };
}

function compute() {
  P.plan = Planner.compute(room(), opts(), S);
  shareOffcuts(P.plan);
  P.sel = null;
  P.chk = new Set(P.plan.pieces.filter((p) => !p.fromOffcut).map((p) => p.id));
  renderStage();
  renderSide();
}

function select(id, scroll) {
  P.sel = id;
  for (const node of document.querySelectorAll("#plan-canvas .t-cut")) node.classList.toggle("on", node.dataset.p === id);
  renderSide();
  const row = document.querySelector(`#plan-list tr[data-p="${CSS.escape(id)}"]`);
  if (row && scroll) row.scrollIntoView({ block: "nearest" });
}

function save() { sessionStorage.setItem(KEY_PLAN, JSON.stringify({ room: P.room, cat: P.cat, origin: P.origin, pattern: P.pattern })); }

// 주문서로: 주문서 ①의 "아직 확인 전" 주문으로 넣고 이동. 소재 고르기 · 확인은 주문서에서.
function send(only) {
  const pl = P.plan, r = room();
  if (!pl || !pl.pieces.length) return;
  const pieces = (Array.isArray(only) ? only : sendable()).filter((p) => !p.fromOffcut).map((p) => ({ name: p.id, cuts: cutsOf(p), keep: keepOf(p) })).filter((p) => p.cuts.length);
  if (!pieces.length) return;
  const note = `시공 계획 · ${r.name} (${r.size}) · 600×600 1:4 · ${P.pattern === "half" ? "반칸 엇갈림" : "정렬"} · ${P.origin === "center" ? "중앙" : "모서리"} 시작`;
  let draft = { plan: true, pieces, total: pieces.length, made_at: new Date().toISOString(), material: null, note };
  // 12-18: 이미 넣어 둔(확인 전) 주문 내용이 있으면 이어 붙일지 묻는다. 같은 조각 번호는 한 번만(서버가 겹치는 이름을 거절함)
  let old = null;
  try { old = JSON.parse(sessionStorage.getItem(KEY_DRAFT)); } catch { old = null; }
  const confirmedAt = (() => { try { return (JSON.parse(sessionStorage.getItem("hmi-order")) || {}).made_at; } catch { return null; } })();
  if (old && Array.isArray(old.pieces) && old.pieces.length && old.made_at !== confirmedAt
      && confirm(`주문 내용에 이미 ${old.pieces.length}장이 있어요.\n확인 = 이어 붙이기, 취소 = 새로 바꾸기`)) {
    const have = new Set(old.pieces.map((p) => p.name));
    const add = pieces.filter((p) => !have.has(p.name));
    draft = { ...old, pieces: [...old.pieces, ...add], note: old.note && old.note !== note ? `${old.note} + ${r.name}` : note };
    draft.total = draft.pieces.length;
  }
  sessionStorage.setItem(KEY_DRAFT, JSON.stringify(draft));
  sessionStorage.setItem(KEY_TAB, "pick");
  location.href = "/hmi/order";
}

async function start() {
  try {
    const response = await fetch("/static/tilecut/rooms.json", { cache: "no-store" });
    rooms = await response.json();
  } catch {
    showMessage("방 프리셋(rooms.json)을 읽지 못했어요.", "bad");
    return;
  }
  try {
    const saved = JSON.parse(sessionStorage.getItem(KEY_PLAN)) || {};
    if (rooms.some((r) => r.id === saved.room)) Object.assign(P, { room: saved.room, cat: saved.cat || "전체" });
    if (["corner", "center"].includes(saved.origin)) P.origin = saved.origin;
    if (["grid", "half"].includes(saved.pattern)) P.pattern = saved.pattern;
  } catch { /* 깨진 값은 무시 */ }
  P.room ||= rooms[0].id;
  for (const [id, key] of [["plan-origin", "origin"], ["plan-pattern", "pattern"]]) {
    byId(id).addEventListener("click", (e) => {
      const b = e.target.closest("[data-v]");
      if (!b) return;
      P[key] = b.dataset.v;
      save();
      renderOptions();
      if (P.plan) compute();
    });
  }
  byId("plan-preview").addEventListener("click", compute);
  byId("plan-send").addEventListener("click", () => send());
  byId("plan-chk-all").addEventListener("change", (e) => {
    P.chk = e.target.checked && P.plan ? new Set(P.plan.pieces.map((p) => p.id)) : new Set();
    renderSide();
  });
  byId("plan-canvas").addEventListener("click", (e) => { const t = e.target.closest("[data-p]"); if (t) select(t.dataset.p, true); });
  byId("plan-list").addEventListener("click", (e) => { const t = e.target.closest("[data-p]"); if (t) select(t.dataset.p, false); });
  renderAll();
}

start();
