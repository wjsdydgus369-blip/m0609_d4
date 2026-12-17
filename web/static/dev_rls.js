"use strict";
// 개발자 페이지 "소재 확인 (RLS)" (12-17, 틀). 저항 F = k × 깊이 × 속도^a, 자르는 중 k를 RLS로 갱신해 소재를 구분한다.
// 추정 계산 코드는 아직 없음(망각 계수 · a · 기준 k 미정). 지금은 입력 데이터가 얼마나 모였는지와 rls_estimates를 그대로 보여 준다.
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
  const { inputs, ready, materials, estimates } = data;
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
  const byMaterial = {};
  for (const e of estimates) if (e.k_est !== null) (byMaterial[e.material_key] ||= []).push(e.k_est);
  byId("rls-baseline").replaceChildren(...materials.map((m) => {
    const ks = byMaterial[m.material_key] || [];
    const mean = ks.length ? ks.reduce((a, b) => a + b, 0) / ks.length : null;
    const variance = ks.length > 1 ? ks.reduce((a, k) => a + (k - mean) ** 2, 0) / (ks.length - 1) : null;
    const tr = el("tr");
    tr.append(cell(m.name), cell(fmt1(m.thickness_mm, " mm"), "num"), cell(String(ks.length), "num"),
      cell(mean === null ? "—" : mean.toPrecision(3), "num"), cell(variance === null ? "—" : variance.toPrecision(3), "num"));
    return tr;
  }));

  const judged = estimates.filter((e) => e.match !== null);
  const right = judged.filter((e) => e.match === 1).length;
  const match = byId("rls-match");
  match.replaceChildren();
  for (const [k, v] of [["판별한 패스", `${judged.length}개`], ["맞음", judged.length ? `${right}개 (${Math.round((right / judged.length) * 100)}%)` : "—"],
    ["바꿔 끼우기 시험", "예정 (자투리 판, 다른 소재로 바꿨을 때 k가 따라가는지)"]]) {
    const d = el("div");
    d.append(el("dt", {}, k), el("dd", {}, v));
    match.append(d);
  }
  byId("rls-chart-empty").hidden = estimates.length > 0;

  byId("rls-rows").replaceChildren(...(estimates.length ? estimates.map((e) => {
    const tr = el("tr");
    const where = e.order_id ? `#${e.order_id} · ${e.sheet_no}번 · 선 ${e.stroke_pk}` : `선 ${e.stroke_pk}`;
    const num = (v) => (v === null ? "—" : Number(v).toPrecision(3));
    tr.append(cell(kst(e.created_at)), cell(where), cell(e.pass_no ?? "—", "num"),
      cell(e.material_key || "—"), cell(num(e.k_est), "num"), cell(num(e.a_fixed), "num"), cell(num(e.k_var), "num"),
      cell(e.predicted_material || "—"), cell(e.match === null ? "—" : e.match ? "맞음" : "틀림"));
    return tr;
  }) : [emptyRow(9, "아직 추정 기록이 없어요.")]));
}
