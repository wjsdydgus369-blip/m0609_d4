# 비전리스 타일 재단 자동화 시스템
> **팀명:** LINK
> **팀원:** 김태겸_권민석_김주환_전용현

카메라 없이(비전리스) 지그 좌표와 힘 센서만으로 바닥 타일(폼보드·데코타일)을 자르는 두산 M0609 협동로봇 재단 셀입니다.
작업자가 PC나 태블릿의 웹 브라우저에서 시공 계획·주문서로 자를 조각과 소재를 정하면, 로봇이 **빈손(RG2)으로 자재 집어 지그에 놓기 → 칼날 그리퍼로 재단 → 흡착 그리퍼로 조각 옮기기**를 자동으로 수행하고 결과를 DB에 기록합니다.

---

## 1. 🎨 시스템 설계 및 플로우 차트

### 1-1. 시스템 설계도 (System Architecture)
<p align="center">
  <img src="./images/system_design.png" alt="시스템 설계도" width="800">
</p>

* *설명: 재단 설정과 작업 지시는 PC·태블릿의 웹 브라우저에서 합니다. 웹 서버가 작업을 데이터베이스에 저장하고 로봇 제어 프로그램을 실행합니다. 로봇 제어 프로그램은 공구 무게·TCP를 스스로 설정한 뒤 ROS 2로 두산 로봇 드라이버에 이동·힘 제어를 요청하고, 드라이버가 이더넷으로 M0609 제어기에 전달합니다. 웹 서버의 로봇 상태 모니터는 관절·위치·힘·알람을 받아 화면에 보여 줍니다.*

### 1-2. 플로우 차트 (Flow Chart)
<p align="center">
  <img src="./images/flow_chart.png" alt="플로우 차트" width="520">
</p>

* *설명: 주문서에서 [자동 공정 (주문 끝까지)]을 누르면 남은 타일을 한 장씩 자동 공정(쥔 공구 내려놓기 → 빈손 RG2로 자재 집어 지그에 놓기 → 칼날 그리퍼로 재단 → 흡착 그리퍼로 조각 옮기기 → 공구 보관 → 홈)으로 처리하고 결과를 기록합니다. 예외는 결과에 따라 색으로 나눴습니다: 다시 한 번·건너뜀, 정지 → 재개, 끝 + 정리·홈, 그 자리 정지, 더 움직이지 않음, 시작 안 함. 예외별 자세한 설명은 [`docs/1219/예외상황_정리.md`](docs/1219/예외상황_정리.md)에 있습니다.*

> 그림 원본: `images/system_design.dot`, `images/flow_chart.dot` (Graphviz: `dot -Tpng images/flow_chart.dot -o images/flow_chart.png`)

### 폴더 구조
```
m0609_d4/
├── README.md · requirements.txt
├── images/                 시스템 설계도 · 플로우 차트
├── web/                    Flask 웹 서버 (작업 HMI · 개발자 페이지 · SQLite DB)
├── safe_arm/               로봇 제어 코드
│   ├── safe_arm.sh         통합 실행 파일 (드라이버 · 점검 · 웹 · 정지 · 홈 …)
│   ├── config.env          PC마다 다른 값 (로봇 IP, ROS 도메인 등)
│   └── arm/src/cutter/     재단(line_cut.py) · 자동 공정(test/auto_process.py) · 가짜 로봇 시험(arm/sim)
└── docs/                   12-19 변경 정리(docs/1219), 화면 시안
```

---

## 2. 🖥️ 운영체제 환경 (OS Environment)
이 프로젝트는 다음 환경에서 개발하고 실기 시험했습니다. 다른 버전은 확인하지 않았습니다.

* **OS:** Ubuntu 24.04 LTS
* **ROS Version:** ROS 2 Jazzy
* **Language:** Python 3.12 (ROS 2 시스템 파이썬), JavaScript (웹 화면)
* **Web:** Flask 3 + SQLite
* **IDE:** VS Code
* **브라우저(HMI):** 갤럭시 탭 S7+ 가로 화면 기준

---

## 3. 🛠️ 사용 장비 목록 (Hardware List)

| 장비명 (Model) | 수량 | 비고 |
|:---:|:---:|:---|
| Doosan Robotics M0609 협동로봇 + 제어기 | 1 | 이더넷 `192.168.1.100:12345` |
| 티칭패드 (Teach Pendant) | 1 | 로봇 비상정지 (공구 무게·TCP는 스크립트가 자동 설정) |
| OnRobot RG2 그리퍼 | 1 | 빈손으로 자재를 직접 집음, 칼날 그리퍼 · 흡착 그리퍼를 바꿔 쥠 |
| 칼날 그리퍼 | 1 | 타일 재단 |
| 흡착 그리퍼 | 1 | 잘린 조각 옮기기 |
| 재단 지그 + 커팅매트 | 1 | 150 × 150 mm 타일 고정 |
| 소재 공급대 | 1 | 자재를 세워 두는 곳 |
| 갤럭시 탭 S7+ | 1 | 작업 화면 (웹 브라우저): 재단 설정 · 작업 지시 |
| 노트북 PC (Ubuntu 24.04) | 1 | 웹 서버 · 로봇 스크립트 · 두산 드라이버 실행, 웹 브라우저로 같은 작업 화면 · 개발자 페이지 |

---

## 4. 📦 의존성 (Dependencies)
프로젝트 실행에 필요한 소프트웨어입니다. Python 패키지는 [`requirements.txt`](requirements.txt)에 있습니다.

* **ROS 2 Jazzy** (`ros-jazzy-desktop`) — `rclpy`, `sensor_msgs`, `std_msgs`
* **두산 드라이버 워크스페이스** (`ws_dsr`, RG2 포함) — `m0609_rg2_bringup`, `dsr_msgs2`, `DSR_ROBOT2`
* **Python (시스템 파이썬, apt로 설치)**
  * Flask 3.0.2 (`python3-flask`)
  * pymodbus 3.6.9 (`python3-pymodbus`)
  * numpy 1.26.4 (`python3-numpy`)
* **선택:** ortools 9.15.6755 — 재단 순서 최적화. 없으면 최근접 + 2-opt 계산만 씁니다.

> Ubuntu 24.04는 시스템 파이썬에 `pip install`을 막기 때문에(PEP 668) 위 패키지는 apt로 설치합니다. ROS 2가 시스템 파이썬을 쓰므로 웹 서버도 같은 파이썬으로 실행합니다.

---

## 5. ▶️ 실행 순서 (Usage Guide)
처음 받은 PC 기준입니다. 터미널 명령어를 순서대로 입력하세요.

### Step 0. 설치 (PC마다 처음 한 번)
**① ROS 2 Jazzy**: [공식 설치 안내](https://docs.ros.org/en/jazzy/Installation/Ubuntu-Install-Debs.html)대로 `ros-jazzy-desktop`을 설치합니다.

**② Python 패키지와 드라이버 빌드 도구**
```bash
sudo apt update
sudo apt install git python3-flask python3-pymodbus python3-numpy python3-venv \
  libpoco-dev ros-jazzy-joint-state-publisher-gui ros-jazzy-xacro \
  ros-jazzy-hardware-interface ros-jazzy-ros2-control ros-jazzy-ros2-controllers
```

**③ 두산 드라이버 워크스페이스 (RG2 포함)**
```bash
mkdir -p ~/ws_cobot_pjt/ws_dsr/src && cd ~/ws_cobot_pjt/ws_dsr/src
git clone https://github.com/ahnisinc/cobot_rg2
cd ~/ws_cobot_pjt/ws_dsr
rosdep install -r --from-paths src --ignore-src --rosdistro jazzy -y
source /opt/ros/jazzy/setup.bash && colcon build
```

**④ 이 저장소 받기와 PC 설정**
```bash
git clone https://github.com/wjsdydgus369-blip/m0609_d4.git ~/m0609_d4
cd ~/m0609_d4/safe_arm
chmod +x safe_arm.sh
./safe_arm.sh setup      # ROS 경로 · 드라이버 경로 · 로봇 IP · ROS_DOMAIN_ID 등을 물어보고 config.env에 저장
```
* 로봇과 연결하는 유선 랜은 로봇 제어기(`192.168.1.100`)와 같은 대역으로 설정합니다.
* 같은 망에 다른 조가 있으면 `ROS_DOMAIN_ID`를 다르게 합니다. 디스커버리 서버를 쓰지 않으면 `DISCOVERY_SERVER`는 비워 둡니다.
* **재단 기록 전송 주소 (꼭 확인):** 로봇 스크립트는 재단이 끝날 때마다 기록을 웹 서버로 보냅니다(`POST /api/robot/runs`). 주소는 `safe_arm/arm/src/cutter/cutter/logic/params.py`의 `WEB_URL`이며, 기본값 `http://172.24.1.190:5000`은 **개발 당시 교육장 서버 주소**입니다. 새 환경에서는 기록을 받을 자기 서버 주소로 바꾸거나, 보내지 않으려면 빈 글자(`WEB_URL = ""`)로 바꾸세요. 가짜 로봇 시험(`./safe_arm.sh sim-test`)도 이 주소로 기록을 보냅니다. 보내지 못한 기록은 `logs/cut_log.db`에 남고 재단은 그대로 진행됩니다(한 번에 최대 `PUSH_TIMEOUT_S` = 3초 대기).

**⑤ (선택) 재단 순서 최적화용 OR-Tools**
```bash
cd ~/m0609_d4/safe_arm
python3 -m venv .venv_order && .venv_order/bin/pip install ortools==9.15.6755
```

### Step 1. 로봇 초기화 — 드라이버 실행 (터미널 1, 켜 둔 채로)
로봇 제어기 전원을 켜고 부팅이 끝난 뒤 실행합니다.
```bash
cd ~/m0609_d4/safe_arm
./safe_arm.sh driver real        # 실제 로봇 (에뮬레이터는 driver virtual)
```

### Step 2. 연결 점검 (로봇은 움직이지 않음)
```bash
cd ~/m0609_d4/safe_arm
./safe_arm.sh check              # 드라이버 · 로봇 응답 · 공구 · TCP · 현재 위치
```
공구 무게(`Tool Weight`)와 TCP(`knife_tmp` 칼날 그리퍼 / `GripperDA_v2` 흡착 그리퍼·자재 집기)는 스크립트가 작업마다 직접 설정하므로 티칭패드에서 고를 필요가 없습니다.

### Step 3. 웹 서버 실행 (터미널 2, 켜 둔 채로)
```bash
cd ~/m0609_d4/safe_arm
./safe_arm.sh web ../web 5000    # PC · 태블릿 접속 주소를 출력함
```
* 처음 켜면 `web/instance/cutting.db`가 **빈 DB**로 자동 생성됩니다(소재 기준값 2줄만 `materials.py`에서 채움).

### Step 4. PC · 태블릿 웹 브라우저에서 재단 설정과 작업
PC나 태블릿의 웹 브라우저로 Step 3에서 출력된 주소 `http://<PC IP>:5000/hmi`에 접속합니다.

1. **시공 계획** (`/hmi/plan`): 방을 고르고 미리보기 → 자를 조각을 골라 "주문서로 보내기"
2. **주문서** (`/hmi/order`): ① 주문 넣기 → ② 주문서 확인 → ③ 재단하기에서 **[자동 공정 (주문 끝까지)]**(두 번 눌러 시작): 남은 타일을 끝까지 자동으로 이어 갑니다. 사람이 타일을 지그에 올려 두고 선만 자르려면 **[선만 재단]**
3. 또는 **작업 페이지** (`/hmi`): 소재를 고르고 두 점(재단선)을 입력해 대기열에 넣은 뒤 [작업 시작]
4. 작업 중: [정지] / [재개] = 그 자리에서 멈추고 이어 감, [취소] · [비상정지] = 칼을 곧게 들고 홈으로
5. 결과: 주문서 ③에서 관통 · 밀림 · 품질을 입력하고, 개발자 페이지(`/analysis`)에서 재단 기록 · 힘 그래프 · 분석을 봅니다.

### 정지 · 복구
```bash
./safe_arm.sh stop               # 지금 동작 정지 (move_stop)
./safe_arm.sh home               # 칼을 천천히 들고 홈 자세로
./safe_arm.sh kick-ack           # 킥백으로 멈춘 뒤 칼 · 자재 · 고정을 확인했으면 잠금 해제
```
사람 충돌 보호는 로봇 자체 충돌 감지와 티칭패드의 비상정지 버튼이 맡습니다.

### 로봇 없이 확인하기
```bash
cd ~/m0609_d4/web && python3 -m flask --app app run      # 웹 화면만 보기: http://127.0.0.1:5000/hmi
```

---

## 예외 처리 요약
자세한 표(45가지, 감지 방법 · 로봇 행동 · 화면 문구 · 사람이 할 일 · 실기 확인 여부)는 [`docs/1219/예외상황_정리.md`](docs/1219/예외상황_정리.md)에 있습니다.

| 결과 | 대표 상황 |
|---|---|
| 시작 안 함 | 로봇 연결 끊김, 다른 작업 중, 킥백 잠금 남음, 쥔 공구 모름, 자동 공정 좌표 빠짐, 지그에 걸려 못 자르는 선 |
| 다시 한 번 → 건너뜀 | 재단 중 접촉 못 찾음 · 높이 차이 · 명령 실패 · 드라이버 무응답 |
| 건너뜀 | 흡착 조각 없음 · 안 닿음 · 힘 초과, 5mm 이하 짧은 선 |
| 정지 → 재개 | [정지] 버튼, 자르는 중 힘 한계(단단한 것에 걸림) |
| 끝 + 정리 · 홈 | 투입 소재 없음, [취소] · 화면 [비상정지] |
| 그 자리 정지 | 자재 집기 · 지그 놓기 실패, 공구 집기 · 놓기 실패 → [쥔 공구 제자리] 버튼으로 정리 |
| 더 움직이지 않음 | 킥백(→ `./safe_arm.sh kick-ack`), 정지 실패, 한 패스에서 힘 한계 4번째, 티칭패드 비상정지 · 충돌 |

## 참고 문서
* 로봇 제어 코드 상세: [`safe_arm/README.md`](safe_arm/README.md)
* 웹 서버 · DB 구조: [`web/README.md`](web/README.md), [`web/schema.sql`](web/schema.sql)
* 12-18 ~ 12-19 변경 정리: [`docs/1219/README.md`](docs/1219/README.md)
