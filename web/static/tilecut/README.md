# TileCut 시공 계획 (팀원 safe_arm UI에서 가져옴, 12-17)

- `planner.js`, `rooms.json`: 팀원 TileCut(`safe_arm/ui/screen/assets`, 12-14 폐기 전 백업 `~/Documents/ChatGPT/web_참고/safe_arm`)에서 **고치지 않고** 그대로 복사.
- 화면(`templates/hmi_plan.html`, `static/hmi_plan.js`)은 TileCut 시공 계획 화면(`service.js` planView, `ui.js` Draw)을 우리 HMI에 맞게 옮긴 것.
- 바꾼 점(사용자 결정 12-17): 타일 600×600을 축척 1:4로 줄여 우리 판 150×150에 맞춤(규격 B 600×1200은 판에 안 들어가서 뺌).
  "작업 시작" 대신 "주문서로 보내기": 조각 하나 = 타일 1장, 선 = 그 조각의 재단선. 장 수 제한 없음.
