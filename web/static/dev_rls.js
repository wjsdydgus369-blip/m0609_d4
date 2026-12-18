"use strict";
// 개발자 페이지 "소재 확인 (RLS)". 끄는 힘 F = k × 깊이^a, 패스마다 k를 RLS로 갱신해 소재를 구분한다.
// 계산은 로봇 스크립트(db_log.py)가 하고, 웹은 rls_estimates(12-18 팀원 측정 CSV + 재단마다 스크립트의 RLS 줄)를 보여 준다.
// dev.js의 byId·api·el·toast, dev_records.js의 cell·emptyRow·tag·fmt1을 쓴다.

// 계산에 필요한 입력 (어디서 오는지 · DB 어디에 있는지). count = /api/cutcell/rls inputs의 키
const RLS_INPUTS = [
  { name: "끄는 방향 저항 F", from: "get_tool_force (서비스, 베이스 기준) → line_cut.py가 진행 방향 성분으로", db: "force_samples.f_along", count: "with_force" },
  { name: "칼끝 위치 · 시간", from: "get_current_posx (서비스) · 스크립트 시계", db: "force_samples.x · y · z · t", count: "with_force" },
  { name: "속도", from: "끈 거리 ÷ 시간 (샘플 사이)", db: "force_samples.dist_mm · t", count: "with_force" },
  { name: "매트 높이", from: "접촉 찾기 (스크립트 MAT_Z 줄)", db: "strokes.mat_z_mm", count: "with_mat_z" },
  { name: "두께", from: "materials.py (소재 표)", db: "materials.thickness_mm", count: "with_thickness" },
  { name: "넣은 소재 (정답)", from: "line_cut.py --material", db: "strokes.material_key", count: "with_material" },
  { name: "깊이", from: "윗면(매트 높이 + 두께) − 칼끝 z", db: "계산", count: null,
    note: "주의: CSV z는 베이스 기준, 매트 높이는 지그 z라 좌표를 맞춰야 함" },
];

// 12-17 도메인 80에서 읽기 전용으로 확인한 결과 (ros2 topic list, 파라미터 use_rt_topic_pub)
const RLS_ROS = [
  ["힘 · 토크", "/dsr01/dsr_controller2/aux_control/get_tool_force", "서비스", "있음. 재단 스크립트가 끌기 중에 직접 불러 CSV에 남김"],
  ["칼끝 위치", "/dsr01/dsr_controller2/aux_control/get_current_posx", "서비스", "있음. 12-17 오후엔 드라이버가 대답하지 않음"],
  ["관절값", "/dsr01/joint_states", "토픽", "있음 (약 110 Hz)"],
  ["힘 · 위치 실시간 토픽", "/rt_topic/external_tcp_force 등", "토픽", "없음. 드라이버 use_rt_topic_pub = False"],
  ["알람", "/dsr01/error", "토픽", "있음 (알람이 날 때만)"],
];

async function loadRls() {
  let data;
  try {
    data = await api("/api/cutcell/rls");
  } catch (error) {
    toast(error.status ? error.message : "RLS 기록을 받지 못했어요.", true);
    return;
  }
  const { inputs, ready, materials, setting } = data;
  // 최근 것부터. 팀원 측정은 패스 1 · 2가 같은 시각(그 줄 시작)이라 같은 시각이면 패스 번호로 (12-18)
  const estimates = [...data.estimates].sort((a, b) =>
    (b.created_at || "").localeCompare(a.created_at || "") || (b.pass_no ?? 0) - (a.pass_no ?? 0));
  byId("rls-lambda").textContent = setting.lambda ?? "—";
  byId("rls-a").textContent = setting.a === undefined || setting.a === null ? "—" : `${setting.a} (고정, 폼보드 22패스로 맞춘 값 · 데코타일에는 잘 안 맞음)`;
  byId("rls-tol").textContent = setting.tol ? `추정 k가 그 소재 기준 k의 ±${Math.round(setting.tol * 100)}% 안이면 그 소재, 밖이면 "다른 소재일 수 있음"(경고만, 멈추지 않음)` : "—";
  byId("rls-inputs").replaceChildren(...RLS_INPUTS.map((item) => {
    const tr = el("tr");
    const name = cell(item.name);
    if (item.note) name.append(el("small", { class: "note-inline" }, ` ${item.note}`));
    const n = item.count ? inputs[item.count] : null;
    const state = el("td");
    state.append(tag(item.count === null ? "planned" : n ? "measured" : "planned"));
    tr.append(name, cell(item.from, "msg"), cell(item.db, "msg"), cell(n === null ? "—" : `${n} / ${inputs.cut_lines}`, "num"), state);
    return tr;
  }));
  byId("rls-ready").textContent = ready.length
    ? ready.map((r) => `${r.material_key} ${r.lines}선 · 샘플 ${r.samples}개`).join(", ")
    : "아직 없어요";
  byId("rls-ros").replaceChildren(...RLS_ROS.map(([what, name, kind, result]) => {
    const tr = el("tr");
    tr.append(cell(what), cell(name, "msg"), cell(kind), cell(result));
    return tr;
  }));

  // 소재별 기준 k: 추정 결과가 있는 만큼만
  // 소재별 k (12-18 사용자 결정): 판별이 맞은 줄만 씀(시작값 · 소재 바꾼 직후처럼 k가 아직 못 따라온 줄은 뺌).
  // 수렴 = 맞은 마지막 RLS_SETTLE_N패스가 그 평균의 ±RLS_SETTLE_TOL 안. 아니면 올라가는 중/내려가는 중.
  const byMaterial = {};
  for (const e of [...estimates].reverse()) if (e.k_est !== null && e.match === 1) (byMaterial[e.material_key] ||= []).push(e.k_est);
  byId("rls-baseline").replaceChildren(...materials.map((m) => {
    const ks = byMaterial[m.material_key] || [];   // 오래된 것 → 최근
    const mean = ks.length ? ks.reduce((a, b) => a + b, 0) / ks.length : null;
    const tr = el("tr");
    const ref = setting.ref[m.material_key];
    tr.append(cell(m.name), cell(ref ?? "—", "num"), cell(String(ks.length), "num"),
      cell(mean === null ? "—" : mean.toFixed(2), "num"), cell(ks.length ? ks[ks.length - 1].toFixed(2) : "—", "num"), settleCell(ks));
    return tr;
  }));

  const judged = estimates.filter((e) => e.match !== null);
  const right = judged.filter((e) => e.match === 1).length;
  const match = byId("rls-match");
  match.replaceChildren();
  for (const [k, v] of [["판별한 패스", `${judged.length}개`], ["맞음", judged.length ? `${right}개 (${Math.round((right / judged.length) * 100)}%)` : "—"],
    ["바꿔 끼우기 시험", "12-17 폼보드 → 데코타일 → 폼보드: 데코타일 둘째 패스부터 알아챔. 다시 폼보드로 오면 k가 늦게 따라옴 → 소재를 바꾸면 RLS를 처음부터"]]) {
    const d = el("div");
    d.append(el("dt", {}, k), el("dd", {}, v));
    match.append(d);
  }
  byId("rls-chart-empty").hidden = estimates.length > 0;
  drawRls(estimates, setting);

  byId("rls-rows").replaceChildren(...(estimates.length ? estimates.map((e) => {
    const tr = el("tr");
    const where = e.stroke_pk === null ? "팀원 측정(웹 밖)"
      : e.origin === "direct" ? `직접 실행(${e.robot_host || "?"}) · ${e.robot_batch || "묶음 없음"} · 선 ${e.stroke_pk}`
      : e.order_id ? `#${e.order_id} · ${e.sheet_no}번 · 선 ${e.stroke_pk}` : `작업 페이지 · 선 ${e.stroke_pk}`;
    const num = (v) => (v === null ? "—" : Number(v).toPrecision(3));
    tr.append(cell(kst(e.created_at)), cell(where), cell(e.pass_no ?? "—", "num"),
      cell(e.material_key || "—"), cell(num(e.k_est), "num"), cell(num(e.a_fixed), "num"), cell(num(e.k_var), "num"),
      cell(e.predicted_material || "—"), cell(e.match === null ? "—" : e.match ? "맞음" : "틀림"));
    return tr;
  }) : [emptyRow(9, "아직 추정 기록이 없어요.")]));
}

// k 변화 그래프: 패스 순서대로 추정 k를 한 줄로 잇고, 점 색 = 실제로 넣은 소재, 테두리 빨강 = 판별 틀림.
// 소재마다 기준 k(점선)와 판별 범위(±RLS_TOL 띠). 점에 마우스를 올리면 시각 · 소재 · k.
const RLS_COLORS = ["var(--blue)", "var(--amber)", "var(--green)", "var(--red)"];
const rlsSvg = (tag, attrs, parent, text) => {   // dev.js el은 HTML만 만들어서 SVG용을 따로
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, value] of Object.entries(attrs)) node.setAttribute(key, value);
  if (text !== undefined) node.textContent = text;
  parent.append(node);
  return node;
};
function drawRls(estimates, setting) {
  const svg = byId("rls-chart");
  svg.replaceChildren();
  svg.hidden = !estimates.length;
  const legend = byId("rls-legend");
  legend.replaceChildren();
  if (!estimates.length) return;
  const rows = [...estimates].reverse();   // 서버는 최근 것부터 → 오래된 것부터
  const keys = [...new Set(rows.map((e) => e.material_key))];
  const color = (key) => RLS_COLORS[keys.indexOf(key) % RLS_COLORS.length];
  const refs = keys.map((k) => [k, setting.ref[k]]).filter(([, r]) => r);
  const tol = setting.tol || 0;
  const values = rows.map((e) => e.k_est).concat(refs.flatMap(([, r]) => [r * (1 - tol), r * (1 + tol)]));
  const top = Math.max(...values) * 1.08, W = 900, H = 260, L = 44, R = 12, T = 10, B = 26;
  const x = (i) => L + (rows.length === 1 ? 0 : (i / (rows.length - 1)) * (W - L - R));
  const y = (v) => T + (1 - v / top) * (H - T - B);
  const add = (tag, attrs, text) => rlsSvg(tag, attrs, svg, text);
  for (const v of [0, top / 4, top / 2, (top * 3) / 4]) {
    add("line", { class: "grid", x1: L, x2: W - R, y1: y(v), y2: y(v) });
    add("text", { class: "axis", x: L - 6, y: y(v) + 4, "text-anchor": "end" }, v.toFixed(1));
  }
  add("text", { class: "axis", x: L, y: H - 6 }, "오래된 것");
  add("text", { class: "axis", x: W - R, y: H - 6, "text-anchor": "end" }, `최근 (${rows.length}패스)`);
  for (const [key, ref] of refs) {
    add("rect", { class: "band", x: L, width: W - L - R, y: y(ref * (1 + tol)), height: y(ref * (1 - tol)) - y(ref * (1 + tol)), fill: color(key) });
    add("line", { class: "ref", x1: L, x2: W - R, y1: y(ref), y2: y(ref), stroke: color(key) });
  }
  add("polyline", { class: "k", stroke: "var(--muted)", points: rows.map((e, i) => `${x(i)},${y(e.k_est)}`).join(" ") });
  rows.forEach((e, i) => {
    const dot = add("circle", { cx: x(i), cy: y(e.k_est), r: 5, fill: color(e.material_key), class: e.match === 0 ? "bad" : "" });
    rlsSvg("title", {}, dot, `${kst(e.created_at)} · ${e.material_key} 패스 ${e.pass_no} · k ${Number(e.k_est).toFixed(2)} · 판별 ${e.predicted_material || "—"}${e.match === 0 ? " (틀림)" : ""}`);
  });
  for (const key of keys) {
    const item = el("span");
    legend.append(item);
    item.append(el("i", { style: `background:${color(key)}` }), document.createTextNode(`${key}${setting.ref[key] ? ` (기준 k ${setting.ref[key]})` : ""}`));
  }
  legend.append(el("span", {}, "빨간 테두리 = 판별 틀림"));
}

const RLS_SETTLE_N = 4;        // 마지막 몇 패스를 보나
const RLS_SETTLE_TOL = 0.05;   // 그 평균의 ±5% 안이면 수렴
function settleCell(ks) {
  const td = el("td");
  if (ks.length < RLS_SETTLE_N) {
    td.append(el("span", { class: "tag planned" }, "데이터 부족"), document.createTextNode(` 맞은 패스 ${ks.length}개 (${RLS_SETTLE_N}개 필요)`));
    return td;
  }
  const last = ks.slice(-RLS_SETTLE_N);
  const mean = last.reduce((a, b) => a + b, 0) / last.length;
  const spread = Math.max(...last.map((k) => Math.abs(k - mean))) / mean;
  const range = `최근 ${RLS_SETTLE_N}패스 ${last[0].toFixed(2)} → ${last[last.length - 1].toFixed(2)}`;
  if (spread <= RLS_SETTLE_TOL) {
    td.append(el("span", { class: "tag measured" }, "수렴"), document.createTextNode(` ${range} (±${(spread * 100).toFixed(1)}%)`));
  } else {
    const way = last[last.length - 1] > last[0] ? "계속 오름" : "계속 내림";
    td.append(el("span", { class: "tag estimate" }, "아직 수렴 안 함"), document.createTextNode(` ${range}, ${way}`));
  }
  return td;
}
