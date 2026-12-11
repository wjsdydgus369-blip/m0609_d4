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

document.getElementById("popup-close").addEventListener("click", () => showMessage(""));
