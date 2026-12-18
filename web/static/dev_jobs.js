"use strict";
// 개발자 페이지 "로봇 작업 기록" (12-18). 웹(HMI)으로 실행한 것 + 로봇 컴퓨터에서 직접 실행한 것 모두.
// 로봇 run_log.py가 보낸 실행 로그를 서버(robot_logs.py)가 읽어 robot_jobs · robot_job_steps · transfers로 남긴 것을 보여 줌. 읽기 전용.
// dev.js의 byId · api · el · kst · toast, dev_records.js의 cell · emptyRow · fmt1 · secText · selectOrder · selectStroke를 쓴다.

const JOB = { id: null, kinds: false };
const JOB_KINDS = { auto_process: "자동 공정", line_cut: "재단 1선", home: "홈", material_grip: "자재 집기", line_follow: "공중 따라가기",
  auto_line: "자동 공정 재단(예전)", auto_grip: "자동 공정 집기(예전)", unknown: "모름" };
const JOB_RESULTS = { ok: "정상", partial: "건너뛴 단계 있음", failed: "실패", stopped: "끊김(비상정지 · 강제 종료)", running: "실행 중", unknown: "모름" };
const STEP_KINDS = { stage: "단계", skip: "건너뜀", line: "선", stop: "중단" };
const jobSource = (j) => (j.source && j.source.startsWith("web:") ? `HMI · 묶음 ${j.web_batch_id}` : j.source === "direct" ? "직접 실행" : "모름");

async function loadJobs() {
  const kind = byId("job-kind").value, source = byId("job-source").value;
  const query = new URLSearchParams({ ...(kind && { kind }), ...(source && { source }) });
  let data;
  try {
    data = await api(`/api/robot/jobs?${query}`);
  } catch (error) {
    byId("job-list").replaceChildren(emptyRow(10, error.status ? error.message : "로봇 작업 기록을 받지 못했어요."));
    return;
  }
  if (!JOB.kinds) {   // 종류 고르기: 처음 받은 종류들
    const pick = byId("job-kind");
    for (const k of data.kinds) pick.append(el("option", { value: k.kind }, JOB_KINDS[k.kind] || k.kind));
    JOB.kinds = true;
  }
  byId("job-counts").textContent = data.kinds.length
    ? data.kinds.map((k) => `${JOB_KINDS[k.kind] || k.kind} ${k.n}번(정상 ${k.ok || 0})`).join(" · ") : "";
  const body = byId("job-list");
  if (!data.jobs.length) {
    body.replaceChildren(emptyRow(10, "아직 받은 로봇 작업 기록이 없어요. 로봇 컴퓨터에 run_log.py를 넣으면 실행할 때마다 여기에 쌓여요."));
    return;
  }
  body.replaceChildren(...data.jobs.map((j) => {
    const tr = el("tr", { tabindex: "0", "data-job": j.log_id });
    const res = el("td");
    res.append(el("span", { class: `chip ${j.result}` }, JOB_RESULTS[j.result] || j.result));
    tr.append(cell(kst(j.started_at)), cell(JOB_KINDS[j.kind] || j.kind), cell(jobSource(j)), cell(j.host, "msg"),
      cell(secText(j.duration_s), "num"), cell(j.material || "—"), cell(`${j.stages} · ${j.skips}`, "num" + (j.skips ? " bad-text" : "")),
      cell(j.pieces == null ? (j.transfers ? String(j.transfers) : "—") : String(j.pieces), "num"), res, cell(j.message || "—", "msg"));
    const pick = () => selectJob(j.log_id);
    tr.addEventListener("click", pick);
    tr.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pick(); } });
    tr.classList.toggle("on", j.log_id === JOB.id);
    return tr;
  }));
}

async function selectJob(logId) {
  JOB.id = logId;
  for (const tr of document.querySelectorAll("#job-list [data-job]")) tr.classList.toggle("on", Number(tr.dataset.job) === logId);
  let d;
  try {
    d = await api(`/api/robot/jobs/${logId}`);
  } catch (error) {
    toast(error.status ? error.message : "작업 기록을 받지 못했어요.", true);
    return;
  }
  const j = d.job;
  byId("job-empty").hidden = true;
  for (const node of document.querySelectorAll(".job-detail")) node.hidden = false;
  byId("job-title").textContent = `#${j.log_id} · ${JOB_KINDS[j.kind] || j.kind} · ${jobSource(j)}`;
  const info = [
    ["컴퓨터 · 프로세스", `${j.host} · pid ${j.pid ?? "—"}${j.parent_pid ? ` (부모 ${j.parent_pid})` : ""}`],
    ["시작 → 끝", `${kst(j.started_at)} → ${kst(j.ended_at)} (${secText(j.duration_s)})`],
    ["결과", `${JOB_RESULTS[j.result] || j.result}${j.exit_code != null ? ` · 종료 코드 ${j.exit_code}` : ""}`],
    ["소재 · 선 · 조각", `${j.material || "—"} · ${j.lines ?? "—"} · ${j.pieces ?? "—"}`],
    ["실행 명령", (() => { try { return JSON.parse(j.argv || "[]").join(" ") || "—"; } catch { return j.argv || "—"; } })()],
    ["로그 파일", `${j.file} (${(j.size / 1024).toFixed(1)} KB, 받은 시각 ${kst(j.received_at)})`],
  ];
  byId("job-info").replaceChildren(...info.map(([k, v]) => {
    const row = el("div"); row.append(el("dt", {}, k), el("dd", {}, v)); return row;
  }));
  byId("job-steps").replaceChildren(...(d.steps.length ? d.steps.map((s) => {
    const tr = el("tr");
    tr.append(cell(s.t ? kst(s.t) : "—"), cell(STEP_KINDS[s.kind] || s.kind, s.kind === "stop" || s.kind === "skip" ? "bad-text" : ""), cell(s.text, "msg"));
    return tr;
  }) : [emptyRow(3, "단계 줄이 없어요.")]));
  byId("job-cuts").replaceChildren(...(d.cuts.length ? d.cuts.map((r) => {
    const tr = el("tr", r.stroke_pk ? { tabindex: "0" } : {});
    tr.append(cell(r.started_at ? r.started_at.slice(5, 16).replace("T", " ") : "—"), cell(r.batch || "—", "msg"),
      cell(`(${fmt1(r.x1)}, ${fmt1(r.y1)}) → (${fmt1(r.x2)}, ${fmt1(r.y2)})`), cell(r.material || "—"), cell(String(r.passes ?? "—"), "num"),
      cell(fmt1(r.mat_z, " mm"), "num"), cell(secText(r.total_s), "num"),
      cell(`${r.result || "—"}${r.exit_code ? ` (코드 ${r.exit_code})` : ""}`, r.exit_code ? "bad-text" : ""));
    if (r.stroke_pk) {   // 직접 실행 재단 = 재단 기록 "직접 실행" 목록에 있음 → 힘 그래프로
      const go = async () => { showView("records"); await selectOrder("direct"); await selectStroke(r.stroke_pk); };
      tr.addEventListener("click", go);
      tr.addEventListener("keydown", (e) => { if (e.key === "Enter") go(); });
    }
    return tr;
  }) : [emptyRow(8, "이 작업 동안 끝난 재단 기록이 없어요(재단 기록은 로봇 db_log.py가 보냄).")]));
  const xy = (text) => { try { const p = JSON.parse(text); return p ? `${fmt1(p[0])}, ${fmt1(p[1])}` : "—"; } catch { return "—"; } };
  byId("job-transfers").replaceChildren(...(d.transfers.length ? d.transfers.map((t) => {
    const tr = el("tr");
    tr.append(cell(`${t.piece_no}/${t.piece_total}`), cell(xy(t.pick_pose), "num"), cell(fmt1(t.pick_contact_z_mm), "num"),
      cell(fmt1(t.place_contact_z_mm), "num"), cell(`${TRANSFER_RESULT[t.result] || t.result || "—"}${t.message ? ` · ${t.message}` : ""}`, "msg"));
    return tr;
  }) : [emptyRow(5, "옮기기가 없어요.")]));
  byId("job-log-title").textContent = `${j.file} · 줄 앞 시각은 뺐어요`;
  byId("job-log").textContent = d.text || "(비어 있음)";
}

byId("job-kind").addEventListener("change", () => void loadJobs());
byId("job-source").addEventListener("change", () => void loadJobs());
window.loadJobs = loadJobs;
if (!byId("view-jobs").hidden) void loadJobs();
