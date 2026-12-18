"use strict";
// 개발자 페이지 "재단 기록" (팀원 재단셀 설계안 화면 A~E, 12-16). 읽기 전용, dev.js의 byId·api·el·kst·chip·toast를 쓴다.
//   A 주문 목록 → 주문을 누르면  B 판 배치와 경로 · E 선마다 판정 · C 절단선 표 → 선을 누르면 D 힘 그래프
//   맨 아래: 정지 이력(전체).
// 값 옆 표시: 실측(로봇이 재거나 사람이 확인) / 추정(계획 때 계산) / 예정(아직 데이터 없음).

const REC = { order: null, sheet: null, stroke: null, detail: null };
const PASS_COLORS = ["#338ced", "#e76624", "#00a888"];   // 패스 1·2·3 (dataviz 기본 다크 1~3번, 색약 검사 통과)
const STROKE_NAMES = { waiting: "대기", running: "작업 중", completed: "완료", failed: "실패", aborted: "중단" };
const RESULT_TEXT = { ok: "정상", estop: "비상정지", error: "시작 전 멈춤", lift_failed: "칼 올리기 실패", stop_failed: "정지 신호 실패" };
const SVGNS = "http://www.w3.org/2000/svg";
const fmt1 = (v, unit = "") => (v === null || v === undefined ? "—" : `${Number(v).toFixed(1)}${unit}`);
const secText = (s) => {
  if (s === null || s === undefined) return "—";
  return s >= 90 ? `${Math.floor(s / 60)}분 ${Math.round(s % 60)}초` : `${s.toFixed(1)}초`;
};
const tag = (kind) => el("span", { class: `tag ${kind}` }, { measured: "실측", estimate: "추정", planned: "예정" }[kind]);
const recSvg = (tagName, attrs = {}, parent = null, text = null) => {
  const node = document.createElementNS(SVGNS, tagName);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  if (text !== null) node.textContent = text;
  if (parent) parent.appendChild(node);
  return node;
};
const cell = (text, cls) => el("td", cls ? { class: cls } : {}, text);
const emptyRow = (span, text) => {
  const tr = el("tr", { class: "none" });
  tr.append(el("td", { colspan: span }, text));
  return tr;
};
const orderKey = (v) => (v === "direct" ? "direct" : Number(v));   // 주문 번호, 0 = 작업 페이지, "direct" = 로봇 직접 실행
const placeOf = (r) => (r.origin === "direct" ? `직접 실행(${r.robot_host || "?"}) · ${r.robot_batch || "묶음 없음"}` : "작업 페이지");
const resultLabel = (s) => (s.result ? RESULT_TEXT[s.result] || s.result : STROKE_NAMES[s.status] || s.status);

async function loadRecords() {
  try {
    const data = await api("/api/cutcell/orders");
    renderOrderList(data);
    const stops = await api("/api/cutcell/anomalies");
    renderStops(stops.anomalies);
    if (REC.order !== null) await selectOrder(REC.order, true);
  } catch (error) {
    toast(error.status ? error.message : "재단 기록을 받지 못했어요.", true);
  }
}

// ── A 주문 목록 ──
function renderOrderList({ orders, free, direct }) {
  const rows = orders.map((o) => {
    const tr = el("tr", { tabindex: "0", "data-order": o.order_id });
    tr.append(cell(`#${o.order_id}`), cell(o.material_key || "정해지지 않음", o.material_key ? "" : "msg"),
      cell(`${o.item_count}종 · ${o.qty_total}장`, "num"), cell(`${o.sheets_done}/${o.total_tiles}`, "num"));
    const state = el("td"); state.append(chip(o.status, ORDER_NAMES)); tr.append(state);
    tr.append(cell(o.est_known ? secText(o.est_total_s) : "—", "num"), cell(o.sheets_done ? secText(o.actual_total_s) : "—", "num"),
      cell(String(o.stops), "num" + (o.stops ? " bad-text" : "")));
    return tr;
  });
  if (free.strokes) {
    const tr = el("tr", { tabindex: "0", "data-order": "0" });
    tr.append(cell("작업 페이지"), cell("CURRENT", "msg"), cell(`선 ${free.strokes}개`, "num"), cell("—", "num"),
      cell("—"), cell("—", "num"), cell("—", "num"), cell(String(free.stops), "num" + (free.stops ? " bad-text" : "")));
    rows.push(tr);
  }
  if (direct && direct.strokes) {   // 12-18: 로봇에서 직접 실행한 재단(HMI 밖). 로봇이 보낸 기록을 서버가 옮김
    const tr = el("tr", { tabindex: "0", "data-order": "direct" });
    tr.append(cell(`직접 실행 (${direct.hosts || "로봇"})`), cell("로봇 기록", "msg"), cell(`선 ${direct.strokes}개 · 묶음 ${direct.batches}`, "num"),
      cell("—", "num"), cell("—"), cell("—", "num"), cell("—", "num"), cell(String(direct.stops), "num" + (direct.stops ? " bad-text" : "")));
    rows.push(tr);
  }
  if (!rows.length) {
    const tr = el("tr", { class: "none" });
    tr.append(el("td", { colspan: 8 }, "아직 주문이 없어요."));
    rows.push(tr);
  }
  const body = byId("rec-orders");
  body.replaceChildren(...rows);
  for (const tr of body.querySelectorAll("[data-order]")) {
    tr.classList.toggle("on", orderKey(tr.dataset.order) === REC.order);
    const pick = () => selectOrder(orderKey(tr.dataset.order));
    tr.addEventListener("click", pick);
    tr.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); } });
  }
}

async function selectOrder(orderId, keepStroke = false) {
  const changed = REC.order !== orderId;
  REC.order = orderId;
  for (const tr of document.querySelectorAll("#rec-orders [data-order]")) tr.classList.toggle("on", orderKey(tr.dataset.order) === orderId);
  let detail;
  try {
    detail = await api(orderId === "direct" ? "/api/cutcell/orders/0?origin=direct" : `/api/cutcell/orders/${orderId}`);
  } catch (error) {
    toast(error.status ? error.message : "주문 기록을 받지 못했어요.", true);
    return;
  }
  REC.detail = detail;
  byId("rec-detail-empty").hidden = true;
  for (const node of document.querySelectorAll(".rec-detail")) node.hidden = false;
  byId("rec-order-title").textContent = detail.order
    ? `B · 주문 #${detail.order.order_id} · ${detail.order.material_key || "소재 없음"}`
    : orderId === "direct" ? "B · 로봇에서 직접 실행한 선 (마지막 묶음)" : "B · 작업 페이지에서 넣은 선";
  if (changed) { REC.sheet = detail.sheets.length ? detail.sheets[0].sheet_no : null; }
  if (changed || !keepStroke) REC.stroke = null;
  renderSheetPick();
  renderSheet();
  renderStrokeTable();
  renderVerdicts();
  if (REC.stroke) void selectStroke(REC.stroke); else clearForces();
}

// ── B 판 배치와 경로 ──
function renderSheetPick() {
  const box = byId("rec-sheets");
  box.replaceChildren();
  for (const sheet of REC.detail.sheets) {
    const done = sheet.actual_total_s !== null;
    const b = el("button", { type: "button", role: "tab", "aria-selected": String(sheet.sheet_no === REC.sheet) },
      `${sheet.sheet_no} · ${sheet.tile_type}${done ? " ✓" : ""}`);
    b.addEventListener("click", () => { REC.sheet = sheet.sheet_no; renderSheetPick(); renderSheet(); });
    box.append(b);
  }
  box.hidden = !REC.detail.sheets.length;
}

function sheetStrokes() {
  // 그 판의 마지막 시도(묶음)의 선들. 작업 페이지면 마지막 묶음.
  const all = REC.detail.strokes.filter((s) => (REC.detail.order ? s.sheet_no === REC.sheet : true));
  const last = Math.max(...all.map((s) => s.batch_id), -1);
  return all.filter((s) => s.batch_id === last);
}

function plannedLines() {
  // 아직 시도 전인 판은 주문 당시 선(order_items.cuts_json)을 그린다
  const sheet = REC.detail.sheets.find((s) => s.sheet_no === REC.sheet);
  const item = sheet && REC.detail.items.find((i) => i.item_no === sheet.item_no);
  return item ? JSON.parse(item.cuts_json).map((c, i) => ({ seq: i + 1, screen: [...c.from, ...c.to], status: "waiting" })) : [];
}

function renderSheet() {
  const svg = byId("rec-tile");
  svg.replaceChildren();
  const defs = recSvg("defs", {}, svg);
  const marker = recSvg("marker", { id: "rec-arrow", viewBox: "0 0 10 10", refX: "9", refY: "5", markerWidth: "5", markerHeight: "5", orient: "auto-start-reverse" }, defs);
  recSvg("path", { d: "M0 0 L10 5 L0 10 z", class: "arrow-head" }, marker);
  recSvg("rect", { class: "board", x: 0, y: 0, width: 150, height: 150, rx: 1 }, svg);
  for (let v = 30; v < 150; v += 30) {
    recSvg("line", { class: "tile-grid", x1: v, y1: 0, x2: v, y2: 150 }, svg);
    recSvg("line", { class: "tile-grid", x1: 0, y1: v, x2: 150, y2: v }, svg);
  }
  let lines = sheetStrokes();
  if (!lines.length && REC.detail.order) lines = plannedLines();
  let prev = null;
  for (const s of lines) {
    const [x1, y1, x2, y2] = s.screen;
    if (prev) recSvg("line", { class: "air-move", x1: prev[0], y1: prev[1], x2: x1, y2: y1 }, svg);
    recSvg("line", { class: `stroke-line ${s.status}${s.mode === "air" ? " air-mode" : ""}`, x1, y1, x2, y2, "marker-end": "url(#rec-arrow)" }, svg);
    recSvg("circle", { class: "seq-dot", cx: x1, cy: y1, r: 6 }, svg);
    recSvg("text", { class: "seq-label", x: x1, y: y1 + 3 }, svg, String(s.seq));
    prev = [x2, y2];
  }
  const info = byId("rec-sheet-info");
  info.replaceChildren();
  const row = (name, value, kind) => {
    const div = el("div");
    const dd = el("dd", {}, value);
    if (kind) dd.prepend(tag(kind), " ");
    div.append(el("dt", {}, name), dd);
    info.append(div);
  };
  const sheet = REC.detail.sheets.find((s) => s.sheet_no === REC.sheet);
  if (sheet) {
    row("판", `${sheet.sheet_no}번 · ${sheet.tile_type} 모양 · 150 × 150 mm`);
    row("예상 시간", secText(sheet.est_total_s), "estimate");
    row("실제 시간", secText(sheet.actual_total_s), sheet.actual_total_s === null ? null : "measured");
    const q = sheet.quality_score;
    row("사람 결과", sheet.checked_at
      ? `관통 ${sheet.through_checked ? "예" : "아니오"} · 품질 ${q}점 · 밀림 ${sheet.slip ? "있음" : "없음"}${sheet.inspector ? ` · ${sheet.inspector}` : ""}`
      : "아직 입력 안 함", sheet.checked_at ? "measured" : null);
    if (sheet.note) row("메모", sheet.note);
  } else {
    row("선", `최근 ${REC.detail.strokes.length}개 중 마지막 묶음`);
  }
  // 공중 이동 비교: 이 판(order.py 계산) + 팀원 벤치마크 (둘 다 추정)
  renderSheetTravel(sheet);
}

const METHOD_NAMES = { input: "입력순", nn2opt: "최근접 + 2-opt", ortools: "OR-Tools" };
function hbarRows(bars, chosen) {
  const max = Math.max(...bars.map(([, v]) => v || 0)) || 1;
  return bars.map(([key, v]) => {
    const div = el("div", { class: "hbar" });
    const track = el("span", { class: "hbar-track" });
    if (v !== null && v !== undefined) track.append(el("i", { style: `width:${(v / max) * 100}%` }));
    div.append(el("span", { class: "hbar-name" }, `${METHOD_NAMES[key]}${key === chosen ? " ✓" : ""}`), track,
      el("b", {}, v === null || v === undefined ? "—" : `${v.toFixed(1)}초`));
    return div;
  });
}

function renderSheetTravel(sheet) {
  const note = byId("rec-travel-note"), box = byId("rec-travel-sheet");
  box.replaceChildren();
  if (!sheet) { note.textContent = "작업 페이지 선은 경로 비교를 하지 않아요(주문서만)."; return; }
  const path = REC.detail.order && REC.detail.order.path_json ? JSON.parse(REC.detail.order.path_json) : null;
  const item = path && path.items ? path.items[String(sheet.item_no)] : null;
  if (sheet.travel_input_s === null) {
    note.textContent = item && item.error ? `이 판: 경로 계산 실패 — ${item.error}`
      : "이 판: 경로 계산 중이거나 아직 없어요(주문을 만들면 order.py가 뒤에서 계산).";
    return;
  }
  const order = item && item.order ? item.order.map((o) => `${o.line}${o.reverse ? "(역)" : ""}`).join(" → ") : "—";
  note.textContent = `이 판 (${sheet.tile_type} 모양, 팀원 order.py · 시작 = 자재 원점·칼날 0°): 추천 순서 ${order}`
    + `${sheet.solve_s !== null ? ` · OR-Tools 계산 ${sheet.solve_s.toFixed(1)}초` : ""} · 실제로 자르는 순서는 그대로예요.`;
  box.replaceChildren(...hbarRows([["input", sheet.travel_input_s], ["nn2opt", sheet.travel_nn2opt_s],
    ["ortools", sheet.travel_ortools_s]], sheet.chosen_method));
}

// ── C 절단선 표 ──
function renderStrokeTable() {
  const body = byId("rec-strokes");
  const strokes = REC.detail.strokes;
  const rows = strokes.map((s) => {
    const tr = el("tr", { tabindex: "0", "data-stroke": s.stroke_pk, class: s.mode === "air" ? "air-row" : "" });
    const depths = s.passes.map((p) => (p.depth_target_mm === null ? "—" : p.depth_target_mm.toFixed(1))).join(" → ");
    tr.append(cell(s.sheet_no ? String(s.sheet_no) : s.origin === "direct" ? `${s.robot_batch || "묶음 없음"}` : "—", s.origin === "direct" ? "msg" : ""), cell(s.attempt ? String(s.attempt) : "—", "num"), cell(String(s.seq), "num"),
      cell(`(${s.start_x.toFixed(0)}, ${s.start_y.toFixed(0)}) → (${s.end_x.toFixed(0)}, ${s.end_y.toFixed(0)})`),
      cell(fmt1(s.length_mm, " mm"), "num"),
      cell(`${s.planned_passes ?? "—"} / ${s.passes_done ?? "—"}`, "num"), cell(depths ? `${depths} mm` : "—"),
      cell(s.cut_speed_mm_s ? `${s.cut_speed_mm_s} mm/s · ${s.op_speed_pct ?? "—"}%` : "—", "num"),
      cell(secText(s.est_time_s), "num"), cell(secText(s.actual_time_s), "num"), cell(s.arrive_err_mm == null ? "—" : `${s.arrive_err_mm.toFixed(2)} mm`, "num"),
      cell(s.dir_err_deg == null ? "—" : `${s.dir_err_deg.toFixed(2)}°`, "num"),
      cell(s.through_auto == null ? "—" : s.through_auto ? "관통" : "덜 잘림", s.through_auto === 0 ? "bad-text" : ""));
    const res = el("td");
    res.append(el("span", { class: `chip ${s.result === "ok" ? "completed" : s.status}` }, s.mode === "air" ? `공중 · ${resultLabel(s)}` : resultLabel(s)));
    tr.append(res);
    const verdict = el("td");
    verdict.append(verdictChip(s));
    tr.append(verdict);
    return tr;
  });
  if (!rows.length) {
    const tr = el("tr", { class: "none" });
    tr.append(el("td", { colspan: 15 }, "아직 자른 선이 없어요."));
    rows.push(tr);
  }
  body.replaceChildren(...rows);
  for (const tr of body.querySelectorAll("[data-stroke]")) {
    tr.classList.toggle("on", Number(tr.dataset.stroke) === REC.stroke);
    const pick = () => selectStroke(Number(tr.dataset.stroke));
    tr.addEventListener("click", pick);
    tr.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); } });
  }
  // 합계: 끝난 선만 예상 vs 실제, 시간 구성
  const done = strokes.filter((s) => s.actual_time_s !== null && s.est_time_s !== null);
  const sum = (list, key) => list.reduce((a, s) => a + (s[key] || 0), 0);
  const foot = el("tr");
  const prep = REC.detail.prep_s;
  foot.append(el("td", { colspan: 8 }, done.length
    ? `끝난 선 ${done.length}개 합계 · 예상 구성: 끌기 ${secText(sum(done, "est_time_s") - prep * done.length)} + 선당 준비 ${prep}초 × ${done.length} · 공중 이동 예정`
    : "합계: 끝난 선 없음"), cell(done.length ? secText(sum(done, "est_time_s")) : "—", "num"),
  cell(done.length ? secText(sum(done, "actual_time_s")) : "—", "num"), el("td", { colspan: 5 }));
  byId("rec-strokes-sum").replaceChildren(foot);
}

function verdictChip(s) {
  if (s.anomalies.length) {
    const a = s.anomalies[0];
    return el("span", { class: `chip ${a.level === "stop" ? "failed" : "aborted"}`, title: a.message || "" },
      `${a.level === "stop" ? "정지" : "주의"} · ${a.code}`);
  }
  if (s.result === "ok") return el("span", { class: "chip completed" }, "정상");
  return el("span", { class: "chip" }, "—");
}

// ── E 선마다 판정 ──
function renderVerdicts() {
  const list = byId("rec-verdicts");
  const strokes = REC.detail.strokes.filter((s) => s.status !== "waiting");
  if (!strokes.length) { list.replaceChildren(el("li", { class: "none" }, "아직 판정할 선이 없어요.")); return; }
  list.replaceChildren(...strokes.map((s) => {
    const li = el("li");
    li.append(el("span", { class: "v-name" }, `${s.sheet_no ? `판 ${s.sheet_no}` : placeOf(s)}${s.attempt > 1 ? ` (시도 ${s.attempt})` : ""} · 선 ${s.seq}`), verdictChip(s));
    const a = s.anomalies[0];
    const why = a ? a.message : s.result === "ok" ? "끝까지 정상" : s.message || resultLabel(s);
    li.append(el("span", { class: "v-why" }, why || ""));
    return li;
  }));
}

// ── D 힘 그래프 ──
function clearForces() {
  byId("rec-force-title").textContent = "D · 위 표에서 선을 고르세요";
  byId("rec-force").replaceChildren();
  byId("rec-force-legend").replaceChildren();
  byId("rec-pass-table").replaceChildren();
  renderReference();
}

function renderReference() {
  const ref = (REC.forces && REC.forces.reference) || { pass1_max_n: 18.8, pass3_max_n: 7.5 };
  const box = byId("rec-reference");
  box.replaceChildren(...[["어제 1패스 최대 끄는 힘", ref.pass1_max_n], ["어제 3패스 최대 끄는 힘", ref.pass3_max_n]].map(([n, v]) => {
    const div = el("div");
    div.append(el("dt", {}, n), el("dd", {}, `${v} N`));
    return div;
  }));
}

async function selectStroke(strokePk) {
  REC.stroke = strokePk;
  for (const tr of document.querySelectorAll("#rec-strokes [data-stroke]")) tr.classList.toggle("on", Number(tr.dataset.stroke) === strokePk);
  try {
    REC.forces = await api(`/api/cutcell/strokes/${strokePk}/forces`);
  } catch (error) {
    toast(error.status ? error.message : "힘 기록을 받지 못했어요.", true);
    return;
  }
  const s = REC.forces.stroke;
  byId("rec-force-title").textContent = `D · 선 #${s.stroke_pk}${s.sheet_no ? ` · 판 ${s.sheet_no}` : ""} · 순서 ${s.seq} · 점 ${REC.forces.points.length}개`
    + (REC.forces.thinned_every > 1 ? ` (${REC.forces.thinned_every}개마다 1개)` : "");
  byId("rec-pass-table").replaceChildren(...(REC.forces.passes.length ? REC.forces.passes.map((p) => {
    const tr = el("tr");
    const name = el("td");
    name.append(el("span", { class: "dot", style: `background:${PASS_COLORS[(p.pass_no - 1) % 3]}` }), `패스 ${p.pass_no}${p.result && p.result !== "ok" ? ` · ${p.result}` : ""}`);
    tr.append(name, cell(`${fmt1(p.resist_mean)} / ${fmt1(p.resist_max)}`, "num"), cell(`${fmt1(p.lat_mean)} / ${fmt1(p.lat_max)}`, "num"),
      cell(fmt1(p.fz_mean), "num"), cell(p.z_min === null ? "—" : `${p.z_min.toFixed(2)} mm`, "num"), cell(secText(p.duration_s), "num"));
    return tr;
  }) : [emptyRow(6, "패스 기록 없음")]));
  renderReference();
  drawForces();
}

function niceTicks(min, max, count = 5) {
  const span = max - min || 1;
  const raw = span / count;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 5, 10].map((m) => m * mag).find((v) => span / v <= count) || 10 * mag;
  const ticks = [];
  for (let v = Math.ceil(min / step) * step; v <= max + 1e-9; v += step) ticks.push(Number(v.toFixed(6)));
  return ticks;
}

function drawForces() {
  const svg = byId("rec-force");
  const tip = byId("rec-force-tip");
  tip.hidden = true;
  svg.replaceChildren();
  const data = REC.forces;
  if (!data) return;
  const width = svg.clientWidth || 700, height = 300;
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  const m = { l: 44, r: 118, t: 12, b: 30 };
  const pts = data.points;
  const legend = byId("rec-force-legend");
  if (!pts.length) {
    legend.replaceChildren();
    recSvg("text", { class: "empty-label", x: width / 2, y: height / 2, "text-anchor": "middle" }, svg,
      data.stroke.mode === "air" ? "공중 따라가기라 힘 기록이 없어요." : "힘 기록(CSV)이 없어요.");
    return;
  }
  const passes = [...new Set(pts.map((p) => p.pass_no))].sort((a, b) => a - b);
  const contact = data.stroke.contact_force_n, stop = data.stroke.side_limit_n;
  const values = pts.flatMap((p) => [p.f_along, p.f_side]).filter((v) => v !== null);
  const yMax = Math.max(...values, contact || 0, stop || 0) * 1.05;
  const yMin = Math.min(0, ...values) * 1.05;
  const xMax = Math.max(...pts.map((p) => p.dist_mm)) || 1;
  const X = (v) => m.l + (v / xMax) * (width - m.l - m.r);
  const Y = (v) => m.t + (1 - (v - yMin) / (yMax - yMin)) * (height - m.t - m.b);
  for (const v of niceTicks(yMin, yMax)) {
    recSvg("line", { class: "grid", x1: m.l, x2: width - m.r, y1: Y(v), y2: Y(v) }, svg);
    recSvg("text", { class: "axis-label", x: m.l - 6, y: Y(v) + 4, "text-anchor": "end" }, svg, String(v));
  }
  for (const v of niceTicks(0, xMax, 6)) {
    recSvg("text", { class: "axis-label", x: X(v), y: height - 10, "text-anchor": "middle" }, svg, String(v));
  }
  recSvg("text", { class: "axis-label", x: width - m.r, y: height - 10, "text-anchor": "start", dx: 6 }, svg, "거리 mm");
  recSvg("text", { class: "axis-label", x: 4, y: m.t + 4 }, svg, "N");
  // 기준선: 접촉 판정, 수평 힘 정지 기준 (이름은 오른쪽 끝에)
  for (const [value, name, cls] of [[contact, `접촉 판정 ${contact} N`, "ref-contact"], [stop, `수평 힘 정지 ${stop} N`, "ref-stop"]]) {
    if (value === null || value === undefined) continue;
    recSvg("line", { class: `ref-line ${cls}`, x1: m.l, x2: width - m.r, y1: Y(value), y2: Y(value) }, svg);
    recSvg("text", { class: "ref-label", x: width - m.r + 6, y: Y(value) + 4 }, svg, name);
  }
  // 패스마다 끄는 힘(실선)·옆 힘(점선)
  const series = [];
  for (const k of passes) {
    const color = PASS_COLORS[(k - 1) % 3];
    const own = pts.filter((p) => p.pass_no === k);
    for (const [key, dash] of [["f_along", null], ["f_side", "5 4"]]) {
      const d = own.filter((p) => p[key] !== null).map((p, i) => `${i ? "L" : "M"}${X(p.dist_mm).toFixed(1)} ${Y(p[key]).toFixed(1)}`).join(" ");
      if (d) recSvg("path", { class: "force-line", d, stroke: color, ...(dash ? { "stroke-dasharray": dash } : {}) }, svg);
    }
    series.push({ k, color, own });
  }
  // 이상 지점: 이벤트가 결과 이유인 점
  for (const p of pts.filter((q) => q.event && q.event !== "cut_end")) {
    const v = p.f_along ?? 0;
    recSvg("circle", { class: "anomaly-mark", cx: X(p.dist_mm), cy: Y(v), r: 6 }, svg);
    recSvg("text", { class: "anomaly-label", x: X(p.dist_mm), y: Y(v) - 10, "text-anchor": "middle" }, svg, p.event);
  }
  legend.replaceChildren(...series.map(({ k, color }) => {
    const span = el("span", { class: "lg" });
    span.append(el("span", { class: "dot", style: `background:${color}` }), `패스 ${k}`);
    return span;
  }), el("span", { class: "lg" }, "— 실선 끄는 방향 힘 · - - 점선 옆 힘"));
  // 십자선 + 툴팁
  const cross = recSvg("line", { class: "crosshair", y1: m.t, y2: height - m.b, visibility: "hidden" }, svg);
  const hit = recSvg("rect", { class: "hit", x: m.l, y: m.t, width: width - m.l - m.r, height: height - m.t - m.b }, svg);
  hit.addEventListener("mousemove", (event) => {
    const box = svg.getBoundingClientRect();
    const px = (event.clientX - box.left) * (width / box.width);
    const dist = ((px - m.l) / (width - m.l - m.r)) * xMax;
    cross.setAttribute("x1", px); cross.setAttribute("x2", px); cross.setAttribute("visibility", "visible");
    tip.replaceChildren(el("b", {}, `${dist.toFixed(1)} mm`));
    for (const { k, color, own } of series) {
      const near = own.reduce((best, p) => (Math.abs(p.dist_mm - dist) < Math.abs(best.dist_mm - dist) ? p : best), own[0]);
      const row = el("div");
      const name = el("span");
      name.append(el("span", { class: "dot", style: `background:${color}` }), `패스 ${k}`);
      row.append(name, el("span", {}, `끄는 ${fmt1(near.f_along)} · 옆 ${fmt1(near.f_side)} · fz ${fmt1(near.fz)} N`));
      tip.append(row);
    }
    tip.hidden = false;
    const left = (px / width) * box.width;
    tip.style.left = `${Math.min(left + 14, box.width - tip.offsetWidth - 4)}px`;
    tip.style.top = "36px";
  });
  hit.addEventListener("mouseleave", () => { tip.hidden = true; cross.setAttribute("visibility", "hidden"); });
}

// ── 정지 이력 ──
function renderStops(list) {
  const body = byId("rec-stops");
  if (!list.length) {
    const tr = el("tr", { class: "none" });
    tr.append(el("td", { colspan: 8 }, "정지 기록이 없어요."));
    body.replaceChildren(tr);
    return;
  }
  body.replaceChildren(...list.map((a) => {
    const tr = el("tr");
    tr.append(cell(kst(a.created_at)),
      cell(`${a.order_id ? `#${a.order_id} · 판 ${a.sheet_no}` : placeOf(a)} · 선 ${a.seq}`),
      cell(`${a.level === "stop" ? "정지" : "주의"} · ${a.code}`), cell(a.pass_no ? String(a.pass_no) : "—", "num"),
      cell(a.x === null ? "—" : `(${a.x.toFixed(1)}, ${a.y.toFixed(1)})`, "num"),
      cell(a.fx_at === null ? "—" : `${fmt1(a.fx_at)} / ${fmt1(a.fy_at)} / ${fmt1(a.fz_at)}`, "num"),
      cell(a.value === null ? "—" : `${fmt1(a.value)} / ${fmt1(a.threshold)}`, "num"),
      cell(a.source === "live" ? "실기" : "기존 로그 재판정"));
    return tr;
  }));
}

// ── 재단 메뉴: DB 소재 기준값 ──
async function loadDbMaterials() {
  try {
    const data = await api("/api/materials");
    byId("db-materials").replaceChildren(...data.materials.map((m) => {
      const tr = el("tr");
      const name = el("td", {}, m.name);
      if (!m.in_script) name.append(" ", tag("planned"));
      tr.append(name, cell(m.thickness_mm === null ? "—" : `${m.thickness_mm} mm`, "num"),
        cell(m.depth_per_pass_mm === null ? "—" : `${m.depth_per_pass_mm} mm`, "num"),
        cell(m.base_resist_mean === null ? "—" : `${m.base_resist_mean} / ${m.base_resist_max} N`, "num"),
        cell(m.repeat_n ? `${m.repeat_n} · ${m.repeat_mean_N} ± ${m.repeat_std_N} N` : "—", "num"));
      return tr;
    }));
  } catch (error) {
    toast(error.status ? error.message : "소재 표를 받지 못했어요.", true);
  }
}

new ResizeObserver(() => { if (REC.forces && !byId("view-records").hidden) drawForces(); }).observe(byId("rec-force"));

// ── 시스템 메뉴: 이벤트 (화면 비상정지 · 로봇 알람 · 연결 끊김) ──
// 실제로 쌓이는 종류만 (stop_command · operator_abort는 DB 규칙에만 있고 기록하는 곳 없음, 12-17 정리)
const EVENT_NAMES = {
  estop_pressed: "화면 비상정지", script_abort: "스크립트 중단", robot_alarm: "로봇 알람",
  robot_disconnected: "로봇 연결 끊김", signal_lost: "관절 신호 끊김", signal_back: "관절 신호 돌아옴",
};
const BAD_EVENTS = new Set(["robot_alarm", "robot_disconnected", "signal_lost"]);
async function loadEvents() {
  const body = byId("sys-events");
  try {
    const { events } = await api("/api/cutcell/events");
    if (!events.length) { body.replaceChildren(emptyRow(5, "이벤트가 없어요.")); return; }
    body.replaceChildren(...events.map((e) => {
      const tr = el("tr");
      const where = e.stroke_pk ? `${e.order_id ? `#${e.order_id} · 판 ${e.sheet_no}` : placeOf(e)} · 선 ${e.seq}` : "—";
      tr.append(cell(kst(e.occurred_at)), cell(EVENT_NAMES[e.kind] || e.kind, BAD_EVENTS.has(e.kind) ? "bad-text" : ""),
        cell(e.reason || "—", "msg"), cell(where),
        cell(e.success === null ? "—" : e.success ? "보냄" : "실패", e.success === 0 ? "bad-text" : ""));
      return tr;
    }));
  } catch (error) {
    body.replaceChildren(emptyRow(5, error.status ? error.message : "이벤트를 받지 못했어요."));
  }
}

// ── 옮기기 메뉴 (12-18: 서버가 자동 공정 로그에서 조각마다 저장) ──
// [이름, DB 열, 저장하는지]. 로그에 없는 값(내린 거리 · fx · fy · 대기 시간)은 예정
const TRANSFER_FIELDS = [
  ["타일 · 조각 번호", "batch_id · piece_no / piece_total", true], ["집기 · 놓기 위치 (베이스 x, y)", "pick_pose · place_pose", true],
  ["집기 · 놓기 닿은 높이", "pick_contact_z_mm · place_contact_z_mm", true], ["집기 · 놓기 수직 힘 변화 (공중 기준)", "pick_fz · place_fz", true],
  ["결과 · 메시지 (done · skipped · failed · aborted)", "result · message", true], ["시작 · 끝 시각", "started_at · ended_at", true],
  ["내린 거리", "pick_descent_mm · place_descent_mm", false], ["수평 힘 fx · fy", "pick_fx · fy · place_fx · fy", false],
  ["대기 시간", "wait_s", false], ["접촉 판정 힘", "contact_force_n", false],
];
const TRANSFER_RESULT = { done: "옮김", skipped: "건너뜀", failed: "실패", aborted: "비상정지", running: "진행 중" };
async function loadTransfers() {
  byId("tr-fields").replaceChildren(...TRANSFER_FIELDS.map(([name, column, saved]) => {
    const tr = el("tr"), state = el("td"); state.append(saved ? tag("measured") : tag("planned"));
    tr.append(cell(name), cell(column, "msg"), state); return tr;
  }));
  const body = byId("tr-list");
  try {
    const { transfers } = await api("/api/cutcell/transfers");
    if (!transfers.length) { body.replaceChildren(emptyRow(8, "옮기기 기록이 없어요. 자동 공정(주문서 · 로봇 직접 실행)에서 조각을 옮기면 여기에 남아요.")); return; }
    const one = (v, unit = "") => (v === null || v === undefined ? "—" : `${fmt1(v)}${unit}`);
    const xy = (text) => { try { const p = JSON.parse(text); return p ? `${fmt1(p[0])}, ${fmt1(p[1])}` : "—"; } catch { return "—"; } };
    body.replaceChildren(...transfers.map((t) => {
      const tr = el("tr");
      const from = t.source === "direct" ? `직접 실행(${t.robot_host || "?"}) · 작업 #${t.robot_log_id}`
        : t.order_id ? `HMI · #${t.order_id} · 판 ${t.sheet_no}` : t.batch_id ? `HMI · 묶음 ${t.batch_id}` : "—";
      const where = `${from}${t.piece_no ? ` · 조각 ${t.piece_no}/${t.piece_total}` : ""}`;
      tr.append(cell(kst(t.started_at || t.received_at)), cell(where), cell(xy(t.pick_pose), "num"),
        cell(one(t.pick_contact_z_mm), "num"), cell(one(t.pick_fz, "N"), "num"),
        cell(one(t.place_contact_z_mm), "num"), cell(one(t.place_fz, "N"), "num"),
        cell(`${TRANSFER_RESULT[t.result] || t.result || "—"}${t.message ? ` · ${t.message}` : ""}`, "msg"));
      return tr;
    }));
  } catch (error) {
    body.replaceChildren(emptyRow(8, error.status ? error.message : "옮기기 기록을 받지 못했어요."));
  }
}

if (!byId("view-system").hidden) void loadEvents();
