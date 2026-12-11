# m0609_d4 웹 서버 (Flask)

작업자용 HMI 화면(`/hmi`, 갤럭시 탭 S7+ 가로)과 유지보수용 데이터 분석 화면(`/analysis`, 노트북), 절단 데이터 수집 API를 제공한다.

ROS 2 Jazzy로 동작하는 로봇 측 프로그램이 절단 작업의 데이터를 이 서버에 보낸다. 서버는 **작업 한 회당 SQLite 한 줄**을 저장한다. 눌러보기와 절단의 원본 측정점은 같은 줄의 `trace_json`에 들어가며, API에서 조회하면 `trace` 배열로 반환된다.

## 서버 실행

저장소의 `web` 폴더에서 실행한다.

```bash
cd web
.venv/bin/python -m flask --app app run
```

다른 PC에서 처음 설정한다면 해당 PC에 Python 3.10 이상과 가상환경 도구를 준비한 뒤, 서버 실행 전에 아래 두 줄을 실행한다.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

기본 주소는 `http://127.0.0.1:5000`이다. 서버가 시작될 때 `instance/cutting.db`와 테이블이 없으면 자동으로 생성된다. 다른 DB를 쓰려면 시작할 때 `CUTTING_DB_PATH`에 경로를 지정한다.

다른 조원 PC에서 조회해야 하면 서버 PC의 Wi-Fi IPv4 주소를 확인하고 Flask의 `--host <서버_PC_IP>`로 그 주소에 바인딩한다. 조원은 `http://<서버_PC_IP>:5000`으로 접속한다. 이 방식은 인증을 추가하지 않은 실습용이므로 신뢰하는 실습망에서만 사용한다.

## API 규칙

| API | 역할 |
|---|---|
| `GET /health` | 서버와 DB 응답 확인 |
| `PUT /api/runs/<run_id>` | 완료 또는 중단된 작업 한 회 저장 |
| `GET /api/runs?limit=50&offset=0` | 최신순 작업 목록 조회. 원본 곡선은 상세 조회에서 받는다. |
| `GET /api/runs/<run_id>` | 측정 요약과 두 곡선 조회 |
| `PATCH /api/runs/<run_id>/inspection` | 작업자가 확인한 절단 결과만 갱신 |

- 측정 프로그램에서 작업을 시작할 때 `run_id`를 하나 만든다. 성공적으로 처음 저장하면 HTTP 201이 반환된다. 같은 ID와 같은 측정값으로 재전송하면 기존 한 줄을 그대로 반환한다. 같은 ID에 다른 측정값을 보내면 409가 반환된다.
- `sample_id`와 `status`는 필수다. 완료(`completed`)에는 `probe`와 `cut` 측정점이 각각 한 개 이상 필요하다. 중단(`aborted`)에는 `failure_reason`이 필수이며, 수집된 구간만 보내도 된다. 수집되지 않은 요약값은 생략하거나 `null`로 보낸다.
- 측정점 한 개는 `[작업 시작 후 경과 초, 해당 단계의 진행 방향 변위 mm, 측정 힘 N]`이다. 각 단계의 측정점을 시간순으로 보낸다. 힘 방향과 영점 보정 기준은 비교할 작업끼리 통일한다.
- `status`는 로봇 프로그램의 완료·중단이고, `inspection_result`는 작업자가 확인한 절단 결과다. 검사 결과는 처음에는 `pending`이며, 확인 뒤 `complete`, `incomplete`, `unknown` 중 하나로 갱신한다.
- 로봇 프로그램은 측정 루프에서 데이터만 모으고 작업 종료 후 한 번에 전송한다.
