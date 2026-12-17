"use strict";

// HMI 공용 안내 팝업: 화면 가운데에 띄우고 10초 뒤 자동으로 닫는다. 닫기 버튼으로 바로 끌 수 있다.
// tone: "" 일반(파랑), "warn" 경고(주황), "bad" 오류(빨강). 빈 문자열을 넘기면 닫는다.
const POPUP_MS = 10000;
let popupTimer;

function showMessage(text, tone = "") {
  const popup = document.getElementById("popup");
  clearTimeout(popupTimer);
  if (!text) { popup.hidden = true; return; }
  document.getElementById("popup-text").textContent = text;
  popup.className = "popup" + (tone ? " " + tone : "");
  popup.hidden = false;
  const bar = document.getElementById("popup-bar");
  bar.classList.remove("run");
  void bar.offsetWidth; // 카운트다운 막대를 처음부터 다시 시작
  bar.classList.add("run");
  popupTimer = setTimeout(() => { popup.hidden = true; }, POPUP_MS);
}

// 비상정지로 끝난 실행의 안내: 정지 신호에 답이 없었으면(stop_ok === false) "멈췄다"고 하지 않고 물리 비상정지를 안내한다.
function stoppedText(result, where = "") {
  return result.stop_ok === false
    ? "로봇이 정지 신호에 답하지 않았어요. 아직 움직일 수 있으니 물리 비상정지 버튼을 누르세요."
    : `${where}비상정지로 작업을 멈췄어요.`;
}

// 킥백 잠금 안내(작업 페이지·주문서): /api/status의 kickback_lock이 있으면 위쪽에 계속 띄운다. 웹에서는 풀 수 없다.
function showKickLock(lock) {
  let bar = document.getElementById("kick-lock");
  if (!lock) { if (bar) bar.hidden = true; return; }
  if (!bar) {
    bar = document.createElement("div");
    bar.id = "kick-lock";
    bar.className = "kick-lock";
    bar.setAttribute("role", "alert");
    document.body.append(bar);
  }
  const when = lock.time ? `${lock.time} ` : "";
  const where = Array.isArray(lock.line) ? ` · 선 (${lock.line.join(", ")})` : "";
  bar.textContent = lock.raw
    ? `킥백 잠금: ${lock.raw} — 칼·자재·고정 확인 후 노트북에서 ./safe_arm.sh kick-ack`
    : `킥백 잠금 (${when}${lock.material || ""}${where}): 재단이 멈춰 있어요. 칼·자재·고정을 확인한 뒤 노트북에서 ./safe_arm.sh kick-ack 로 풀어 주세요.`;
  bar.hidden = false;
}

document.getElementById("popup-close").addEventListener("click", () => showMessage(""));
