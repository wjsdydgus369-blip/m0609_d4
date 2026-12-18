로봇 재단 기록을 웹 DB에도 같이 쌓으려고 해! 네 컴퓨터에서 한 번만 해 주면 돼 (10분 정도, 로봇 안 움직임)

**뭐가 바뀌냐면**
line_cut이 끝나면 지금처럼 `logs/cut_log.db`에 기록하고, 같은 기록을 웹 서버(172.24.1.190:5000)에도 보내.
- 로봇 동작은 하나도 안 바뀌어 (db_log.py 기록 부분만)
- 서버가 꺼져 있거나 와이파이가 끊겨도 재단에는 영향 없어. 못 보낸 건 남겨 뒀다가 다음 실행 때 같이 보내 (기다리는 건 최대 3초)
- 지금까지 쌓인 기록도 같이 보내져 (같은 기록은 두 번 안 들어감)

첨부: `db_log_push.patch` (db_log.py, params.py 고치는 파일. 네 safe_arm 7ea7fbd 기준)

---

**1. 우리 서버에 접속되는지 확인**
```
curl -s -m 5 http://172.24.1.190:5000/api/robot/run; echo " <- 끝"
```
`{"state":...` 같은 글자가 나오면 OK. `<- 끝`만 나오면 여기서 멈추고 나한테 알려 줘.

**2. 로봇 코드 폴더로 이동** (db_log.py 있는 곳)
```
cd $(dirname $(find ~ -path "*cutter/logic/db_log.py" -not -path "*/install/*" | head -1)) && pwd
```

**3. 백업**
```
cp db_log.py db_log.py.bak && cp params.py params.py.bak
```

**4. 첨부한 patch 적용** (`~/Downloads/db_log_push.patch`는 받은 위치로 바꿔 줘)
```
patch -p0 --dry-run < ~/Downloads/db_log_push.patch
```
`checking file db_log.py`, `checking file params.py`만 나오면 진짜 적용:
```
patch -p0 < ~/Downloads/db_log_push.patch
```
dry-run에서 FAILED가 나오면 적용하지 말고 그 글자 그대로 보내 줘 (네가 그 뒤에 db_log.py나 params.py를 고쳤으면 그럴 수 있어).

**5. 지금까지 쌓인 기록 보내기** (로봇 안 움직임)
```
python3 db_log.py --push
```
`보낸 기록 N개`가 나오면 성공.

**6. 웹에 들어왔는지 확인**
```
curl -s http://172.24.1.190:5000/api/robot/runs | head -c 500; echo
```

끝! 이제부터는 평소처럼 line_cut / auto_process 돌리면 자동으로 쌓여.

---

**되돌리고 싶으면**
- 잠깐 끄기: params.py에서 `WEB_URL = ""`
- 원래대로: `cp db_log.py.bak db_log.py && cp params.py.bak params.py`

**참고**: 비상정지나 움직이기 전 중단으로 끝난 선, auto_process의 집기·옮기기는 원래 cut_log.db에 안 남아서 이번에도 안 가. 그것도 남기게 고쳐도 되는지는 따로 물어볼게.
