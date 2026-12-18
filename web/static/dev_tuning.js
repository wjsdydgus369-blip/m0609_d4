"use strict";
// 개발자 페이지 "조건 튜닝" (Optuna, 12-16). DB tuning_trials를 그대로 보여 준다.
// 12-18: 보이는 최적 시도의 끌기 속도를 로봇에 적용 · materials.py로 되돌리기 (속도만, 패스 수는 그대로 — 사용자 결정).
// dev.js의 byId·api·el·toast, dev_records.js의 recSvg·cell·emptyRow·tag·fmt1·secText·niceTicks를 쓴다.

const TUNE = { data: null, study: null };
const TUNE_STATES = { COMPLETE: "기록됨", RUNNING: "실행 기다림", FAIL: "실패", PRUNED: "중단", WAITING: "대기" };

async function loadTuning() {
  try {
    TUNE.data = await api("/api/cutcell/tuning");
  } catch (error) {
    toast(error.status ? error.message : "조건 튜닝 기록을 받지 못했어요.", true);
    return;
  }
  const names = TUNE.data.studies.map((s) => s.study);
  if (!names.includes(TUNE.study)) TUNE.study = names[names.length - 1] ?? null;
  renderTuning();
}

function currentStudy() {
  return TUNE.data.studies.find((s) => s.study === TUNE.study) || null;
}

function renderTuning() {
  const { studies } = TUNE.data;
  const picker = byId("tune-studies");
  picker.replaceChildren(...studies.map((s) => {
    const button = el("button", { type: "button", role: "tab", "aria-selected": String(s.study === TUNE.study) }, s.study ?? "(이름 없음)");
    button.addEventListener("click", () => { TUNE.study = s.study; renderTuning(); });
    return button;
  }));
  picker.hidden = studies.length < 2;

  const study = currentStudy();
  const trials = study ? study.trials : [];
  const best = study && study.best_trial !== null ? trials.find((t) => t.trial_no === study.best_trial) : null;

  // 현재 최적 조건
  const rows = byId("tune-best");
  const row = (name, value, kind) => {
    const div = el("div"), dd = el("dd", {}, value);
    if (kind) dd.prepend(tag(kind), " ");
    div.append(el("dt", {}, name), dd);
    return div;
  };
  if (!best) {
    rows.replaceChildren(row("상태", trials.length ? "아직 조건을 지킨 시도가 없어요." : "실험 결과 없음", "planned"));
  } else {
    const done = trials.filter((t) => t.state === "COMPLETE" || t.time_s !== null).length;
    rows.replaceChildren(row("연구", `${study.study}${best.material_key ? ` · ${best.material_key}` : ""}`),
      row("끄는 속도", `${fmt1(best.cut_speed_mm_s)} mm/s`, "measured"),
      row("1회 깊이", `${Number(best.step_mm).toFixed(2)} mm`, "measured"),
      row("시간", secText(best.time_s), "measured"),
      row("품질 · 밀림", `${best.quality ?? "—"} / 5 · ${best.slip === null ? "—" : best.slip ? "밀림" : "없음"}`),
      row("시도", `#${best.trial_no} (기록된 시도 ${done}개 중)${study.best_from === "computed" ? " · 웹이 계산" : " · 팀원 추천"}`));
  }

  renderRobotSpeed(best);
  drawTuneChart(trials, best);
  renderTrialTable(trials, best);
}

// 로봇이 지금 끄는 속도와 적용 · 되돌리기 버튼 (12-18). 속도는 반올림하지 않고 그대로(10.05를 10.1로 보이지 않게)
const mmS = (v) => (v === null || v === undefined ? "—" : String(Number(v)));
function renderRobotSpeed(best) {
  const robot = TUNE.data.robot || { materials: {} };
  const key = best ? best.material_key : (currentStudy()?.trials[0]?.material_key ?? null);
  const info = key ? robot.materials[key] : null;
  const text = byId("tune-robot");
  const apply = byId("tune-apply"), revert = byId("tune-revert");
  text.replaceChildren();
  if (!info) {
    text.textContent = key ? `${key}은(는) 로봇 소재 표(materials.py)에 없어요.` : "";
    apply.disabled = revert.disabled = true;
    return;
  }
  text.append(`로봇 ${key} 끌기 속도 지금 `, el("b", {}, `${mmS(info.now)} mm/s`),
    info.applied ? ` (조건 튜닝 #${info.applied.trial_no} 적용 · ${kst(info.applied.created_at)}, materials.py ${mmS(info.script)})` : " (materials.py 값)");
  const same = best && info.now === best.cut_speed_mm_s;
  const outside = robot.range && best && !(robot.range[0] <= best.cut_speed_mm_s && best.cut_speed_mm_s <= robot.range[1]);
  apply.disabled = !best || best.feasible !== 1 || !robot.range || same || outside;
  apply.title = !robot.range ? "설치된 로봇 코드가 속도 바꾸기를 아직 몰라요." : outside ? `로봇 허용 범위 ${robot.range[0]}~${robot.range[1]} mm/s 밖` : same ? "이미 이 속도예요." : "";
  apply.textContent = best ? `#${best.trial_no} 속도 ${mmS(best.cut_speed_mm_s)} mm/s 로봇에 적용` : "이 속도 로봇에 적용";
  revert.disabled = !info.applied;
  apply.onclick = () => changeSpeed("/api/cutcell/tuning/apply", { study: TUNE.study, trial_no: best.trial_no },
    `${key} 끌기 속도를 ${mmS(info.now)} → ${mmS(best.cut_speed_mm_s)} mm/s로 바꿀까요?\n\n` +
    `· 근거: ${TUNE.study} #${best.trial_no} (기록된 시도 ${best ? currentStudy().trials.length : 0}개)\n` +
    "· 다음 작업부터 적용 · 패스 수와 깊이는 materials.py 그대로\n· 데이터가 아직 적으니 처음 몇 줄은 지켜봐 주세요.");
  revert.onclick = () => changeSpeed("/api/cutcell/tuning/revert", { material_key: key },
    `${key} 끌기 속도를 materials.py 값 ${mmS(info.script)} mm/s로 되돌릴까요?`);
}

async function changeSpeed(path, body, question) {
  if (!confirm(question)) return;
  const buttons = [byId("tune-apply"), byId("tune-revert")];
  buttons.forEach((b) => { b.disabled = true; });
  try {
    const result = await api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    TUNE.data.robot = result.robot;
    toast(`${result.material_key} 끌기 속도: ${mmS(result.robot.materials[result.material_key].now)} mm/s (다음 작업부터)`);
  } catch (error) {
    toast(error.status ? error.message : "서버에 연결하지 못했어요.", true);
  }
  renderTuning();
}

function trialKind(t) {
  if (t.time_s === null || t.time_s === undefined) return "wait";
  return t.feasible === 1 ? "ok" : "bad";
}

function renderTrialTable(trials, best) {
  const body = byId("tune-trials");
  if (!trials.length) {
    body.replaceChildren(emptyRow(9, "실험 결과 없음 (예정)"));
    return;
  }
  body.replaceChildren(...trials.slice().reverse().map((t) => {
    const tr = el("tr", best && t.trial_no === best.trial_no ? { class: "best" } : {});
    const kind = trialKind(t);
    tr.append(cell(`#${t.trial_no}`, "num"), cell(t.material_key || "—"), cell(fmt1(t.cut_speed_mm_s), "num"),
      cell(t.step_mm === null ? "—" : Number(t.step_mm).toFixed(2), "num"), cell(t.state === "FAIL" ? `실패 (${fmt1(t.time_s)}초로 기록)` : secText(t.time_s), "num"),
      cell(t.quality === null ? "—" : `${t.quality} / 5`, "num"), cell(t.slip === null ? "—" : t.slip ? "밀림" : "없음", t.slip ? "bad-text" : ""),
      cell(kind === "wait" ? "—" : kind === "ok" ? (best && t.trial_no === best.trial_no ? "충족 · 최적" : "충족") : "위반", kind === "bad" ? "bad-text" : ""),
      cell(TUNE_STATES[t.state] || t.state || "—"));
    return tr;
  }));
}

function drawTuneChart(trials, best) {
  const svg = byId("tune-chart"), tip = byId("tune-tip");
  tip.hidden = true;
  svg.replaceChildren();
  const width = svg.clientWidth || 700, height = 320;
  svg.setAttribute("viewBox", `0 0 ${width} ${height}`);
  const m = { l: 52, r: 20, t: 14, b: 40 };

  const legend = byId("tune-legend");
  legend.replaceChildren(...[["ok", "조건 충족"], ["bad", "조건 위반"], ["wait", "결과 기다림"], ["best", "최적"]].map(([k, text]) => {
    const span = el("span", { class: "lg" }); span.append(el("i", { class: `dot ${k}` }), text); return span;
  }));
  // 축 범위 = 들어온 값만 (탐색 범위는 아직 안 정해짐, 12-16 팀원 답)
  const xs = trials.map((t) => t.cut_speed_mm_s).filter(Number.isFinite);
  const ys = trials.map((t) => t.step_mm).filter(Number.isFinite);
  if (!xs.length || !ys.length) {
    recSvg("text", { class: "empty-label", x: width / 2, y: height / 2, "text-anchor": "middle" }, svg, "실험 결과 없음 (예정)");
    return;
  }
  const xMin = Math.min(...xs) - 0.5, xMax = Math.max(...xs) + 0.5;
  const yMin = Math.min(...ys) - 0.25, yMax = Math.max(...ys) + 0.25;
  const X = (v) => m.l + (v - xMin) / (xMax - xMin) * (width - m.l - m.r);
  const Y = (v) => height - m.b - (v - yMin) / (yMax - yMin) * (height - m.t - m.b);

  for (const v of niceTicks(xMin, xMax, 6)) {
    recSvg("line", { class: "grid", x1: X(v), x2: X(v), y1: m.t, y2: height - m.b }, svg);
    recSvg("text", { class: "axis-label", x: X(v), y: height - m.b + 16, "text-anchor": "middle" }, svg, String(v));
  }
  for (const v of niceTicks(yMin, yMax, 5)) {
    recSvg("line", { class: "grid", x1: m.l, x2: width - m.r, y1: Y(v), y2: Y(v) }, svg);
    recSvg("text", { class: "axis-label", x: m.l - 8, y: Y(v) + 4, "text-anchor": "end" }, svg, v.toFixed(2));
  }
  recSvg("text", { class: "axis-label", x: (m.l + width - m.r) / 2, y: height - 6, "text-anchor": "middle" }, svg, "끄는 속도 (mm/s)");
  recSvg("text", { class: "axis-label", x: 12, y: m.t + 4 }, svg, "깊이 (mm)");
  for (const t of trials) {
    if (!Number.isFinite(t.cut_speed_mm_s) || !Number.isFinite(t.step_mm)) continue;
    const cx = X(t.cut_speed_mm_s), cy = Y(t.step_mm), kind = trialKind(t);
    recSvg("circle", { class: `tune-${kind}`, cx, cy, r: 6 }, svg);
    if (best && t.trial_no === best.trial_no) recSvg("circle", { class: "tune-best", cx, cy, r: 11 }, svg);
    const hit = recSvg("circle", { class: "tune-hit", cx, cy, r: 14 }, svg);
    hit.addEventListener("pointerenter", () => showTuneTip(t, cx, cy, width));
    hit.addEventListener("pointerleave", () => { tip.hidden = true; });
  }
}

function showTuneTip(t, cx, cy, width) {
  const tip = byId("tune-tip");
  const line = (k, v) => { const d = el("div"); d.append(el("span", {}, k), el("span", {}, v)); return d; };
  tip.replaceChildren(el("b", {}, `시도 #${t.trial_no}`), line("속도", `${fmt1(t.cut_speed_mm_s)} mm/s`),
    line("1회 깊이", `${Number(t.step_mm).toFixed(2)} mm`), line("시간", t.state === "FAIL" ? "실패" : secText(t.time_s)),
    line("품질", t.quality === null ? "—" : `${t.quality} / 5`), line("밀림", t.slip === null ? "—" : t.slip ? "밀림" : "없음"),
    line("조건", trialKind(t) === "wait" ? "—" : t.feasible === 1 ? "충족" : "위반"));
  tip.hidden = false;
  const svg = byId("tune-chart");
  const scale = svg.clientWidth / width || 1;
  tip.style.left = `${Math.min(cx * scale + 14, svg.clientWidth - tip.offsetWidth - 4)}px`;
  tip.style.top = `${Math.max(0, cy * scale - tip.offsetHeight - 10)}px`;
}
