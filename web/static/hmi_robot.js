// 로봇 현재 자세 화면: /api/robot/pose를 0.2초마다 읽어 관절 각도와 칼끝 위치를 보여 준다 (읽기 전용).
const POLL_MS = 200;
const STALE_S = 1.0;   // 이보다 오래된 값은 흐리게 표시
const POSX_POLL_HZ = 5; // 서버(robot_monitor.py)가 위치 서비스를 부르는 주기

const byId = (id) => document.getElementById(id);
const fixed = (value, digits) => (value === null || value === undefined ? "–" : value.toFixed(digits));

function setLink(id, kind, text) {
  const node = byId(id);
  node.className = "link" + (kind ? " " + kind : "");
  node.textContent = text;
}

function fillValues(listId, values, digits, stale) {
  const items = byId(listId).querySelectorAll("dd");
  items.forEach((dd, i) => { dd.textContent = values ? fixed(values[i], digits) : "–"; });
  byId(listId).classList.toggle("stale", Boolean(stale));
}

function ageText(age) {
  if (age === null || age === undefined) return "받은 적 없음";
  return age < 1 ? "방금" : `${age.toFixed(1)}초 전`;
}

function render(pose) {
  const error = byId("ros-error");
  error.hidden = !pose.ros_error;
  error.textContent = pose.ros_error || "";

  const jointsStale = pose.joints_age_s === null || pose.joints_age_s > STALE_S;
  fillValues("joints", pose.joints_deg && pose.joints_deg.map((j) => j.deg), 2, jointsStale);
  setLink("joints-state", pose.joints_deg ? (jointsStale ? "bad" : "ok") : "bad",
    pose.joints_deg ? (jointsStale ? "끊김" : "수신 중") : "수신 없음");

  const posxStale = pose.posx_age_s === null || pose.posx_age_s > STALE_S;
  fillValues("posx", pose.posx, 2, posxStale);
  setLink("posx-state", pose.posx ? (posxStale ? "bad" : "ok") : "bad",
    pose.posx ? (posxStale ? "끊김" : `수신 중 · 자세 ${pose.posx_sol ?? "–"}`) : "수신 없음");

  byId("src-joint").textContent = pose.joint_topic;
  byId("src-joint-state").textContent = pose.joints_deg ? (jointsStale ? "끊김" : "수신 중") : "기다리는 중";
  byId("src-joint-rate").textContent = pose.joints_rate_hz ? `${pose.joints_rate_hz.toFixed(0)} Hz` : "–";
  byId("src-joint-age").textContent = ageText(pose.joints_age_s);

  byId("src-posx").textContent = pose.posx_service;
  byId("src-posx-state").textContent = pose.posx_error
    || (pose.posx_service_ready ? (posxStale ? "응답 늦음" : "응답 중") : "서비스 못 찾음");
  byId("src-posx-rate").textContent = pose.posx_service_ready ? `${POSX_POLL_HZ} Hz로 읽기` : "–";
  byId("src-posx-age").textContent = ageText(pose.posx_age_s);

  byId("ros-env").textContent =
    `ROS_DOMAIN_ID ${pose.domain_id ?? "설정 없음"} · discovery server ${pose.discovery_server ?? "사용 안 함"}`;
}

async function poll() {
  try {
    const response = await fetch("/api/robot/pose", { cache: "no-store" });
    if (!response.ok) throw new Error(String(response.status));
    render(await response.json());
    setLink("server-link", "ok", "서버 연결됨");
  } catch {
    setLink("server-link", "bad", "서버 연결 끊김");
    byId("joints").classList.add("stale");
    byId("posx").classList.add("stale");
  } finally {
    setTimeout(poll, POLL_MS);
  }
}

poll();
