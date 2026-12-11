"use strict";

const byId = (id) => document.getElementById(id);
const PAGE_SIZE = 8;
const MODES = { spacing: "간격 기준", equal: "등분 기준" };
const RESULTS = {
  completed: ["성공", "ok"],
  failed: ["실패", "fail"],
  aborted: ["중단", "abort"],
  running: ["진행 중", "run"],
  not_sent: ["미전송", "idle"],
};
const state = { page: 0, total: 0 };
const fmt = (n) => Number(n.toFixed(2)).toString();
const timeParts = new Intl.DateTimeFormat("ko-KR", {
  timeZone: "Asia/Seoul", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
});

async function api(path, options = {}) {
  const response = await fetch(path, { cache: "no-store", ...options, signal: AbortSignal.timeout(5000) });
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw Object.assign(new Error(body.error || `HTTP ${response.status}`), { status: response.status });
  return body;
}

function showMessage(text, tone = "") {
  const box = byId("message");
  box.textContent = text;
  box.className = "message" + (tone ? " " + tone : "");
  box.hidden = !text;
}

// 한국 시간 "12/11 14:05"
function formatTime(iso) {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "—";
  const part = Object.fromEntries(timeParts.formatToParts(date).map(({ type, value }) => [type, value]));
  return `${part.month}/${part.day} ${part.hour}:${part.minute}`;
}

// 입력한 그대로: 간격 "가로 50mm × 3번", 등분 "가로 3등분" (DB의 선 개수 = 등분 수 - 1)
function describe(job) {
  const axis = (label, count, spacing) => job.mode === "equal"
    ? `${label} ${count + 1}등분`
    : count ? `${label} ${fmt(spacing)}mm × ${count}번` : `${label} 0번`;
  return `${axis("가로", job.h_count, job.h_spacing_mm)} · ${axis("세로", job.v_count, job.v_spacing_mm)}`;
}

function cell(row, text, className) {
  const td = row.insertCell();
  td.textContent = text;
  if (className) td.className = className;
  return td;
}

async function load() {
  try {
    const data = await api(`/api/jobs?limit=${PAGE_SIZE}&offset=${state.page * PAGE_SIZE}`);
    state.total = data.total;
    const pages = Math.max(1, Math.ceil(data.total / PAGE_SIZE));
    if (state.page >= pages) { state.page = pages - 1; return load(); }
    const body = byId("rows");
    body.replaceChildren();
    if (!data.jobs.length) {
      const td = body.insertRow().insertCell();
      td.colSpan = 5;
      td.className = "logs-empty";
      td.textContent = "아직 기록이 없어요.";
    }
    for (const job of data.jobs) {
      const row = body.insertRow();
      cell(row, `#${job.job_id}`, "num");
      cell(row, MODES[job.mode] || job.mode);
      cell(row, describe(job), "desc");
      const [label, tone] = RESULTS[job.status] || [job.status, "idle"];
      const badge = document.createElement("span");
      badge.className = `badge ${tone}`;
      badge.textContent = label;
      row.insertCell().append(badge);
      cell(row, formatTime(job.created_at), "time");
    }
    byId("total").textContent = `전체 ${data.total}건`;
    byId("page").textContent = `${state.page + 1} / ${pages}`;
    byId("prev").disabled = state.page === 0;
    byId("next").disabled = state.page >= pages - 1;
    showMessage("");
  } catch (error) {
    showMessage(error.status ? error.message : "서버에 연결하지 못했어요. 잠시 후 다시 시도하세요.", "bad");
  }
}

async function emergencyStop() {
  try {
    await api("/api/estop", { method: "POST" });
    showMessage("비상정지 신호를 보냈어요.", "bad");
  } catch (error) {
    showMessage(error.status ? error.message : "서버에 연결하지 못했어요. 물리 비상정지 버튼을 누르세요.", "bad");
  }
}

byId("prev").addEventListener("click", () => { state.page -= 1; void load(); });
byId("next").addEventListener("click", () => { state.page += 1; void load(); });
byId("estop").addEventListener("click", emergencyStop);
void load();
