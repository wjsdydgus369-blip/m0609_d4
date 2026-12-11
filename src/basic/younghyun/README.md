# M0609 작업 영역 좌표계 도구

격자 재단 실습에서 두산 M0609의 작업 영역을 실측하는 ROS 2 패키지입니다. 티치펜던트로 TCP를 꼭짓점 네 곳에 옮기고 터미널에서 Enter를 누르면, 두산 공식 `GetCurrentPosx` 서비스가 반환한 베이스 좌표를 JSON에 저장합니다. 저장한 좌표로 제어기에 사용자 좌표계를 등록할 수 있습니다.

## 환경과 설치

- ROS 2 Jazzy, Python 3.12, `colcon`
- 두산 `doosan-robot2`의 `dsr_msgs2`가 설치된 작업공간. `--teach`, `--probe`, `--register`, `--execute`는 M0609 브링업이 실행된 상태에서 사용합니다.

저장소 루트에서 아래 명령을 실행합니다. 두 번째 `source` 경로는 사용 중인 두산 작업공간에 맞춥니다.

```bash
source /opt/ros/jazzy/setup.bash
source "$HOME/ws_cobot_pjt/ws_dsr/install/setup.bash"
colcon build --base-paths . --packages-select m0609_workspace
source install/setup.bash
```

기본 서비스 접두사는 `/dsr01/dsr_controller2`입니다. 환경이 다르면 `ros2 service list`에서 `aux_control/get_current_posx`의 전체 이름을 확인하고 `--service-prefix`를 지정합니다.

## 꼭짓점 실측과 좌표계 등록

```bash
ros2 run m0609_workspace m0609_workspace --teach
ros2 run m0609_workspace m0609_workspace --register
```

1. 티치펜던트로 활성 TCP를 **P1 → P2 → P3 → P4** 순서로 작업 영역 둘레를 따라 옮깁니다. 각 점에서 정지한 뒤 `--teach`를 실행한 터미널에서 Enter를 누릅니다.
2. P1이 원점이고 P1에서 P2로 향하는 방향이 `+X`입니다. 재단용 좌표를 측정할 때는 칼끝 TCP를 활성화한 상태에서 실측합니다.
3. 네 점이 검사를 통과하면 `m0609_workspace.json`에 저장됩니다. `--register`는 저장한 좌표를 읽고 공식 `SetUserCartCoord2`와 `CoordTransform`으로 등록 및 변환을 확인한 뒤 좌표계 ID를 출력합니다.

## 실행 옵션

| 옵션 | 동작 |
| --- | --- |
| 옵션 생략 | 저장한 네 점을 읽어 사용자 좌표계에서의 위치를 터미널에 표시 |
| `--teach` | 베이스 기준 네 꼭짓점 실측 및 저장 |
| `--probe PLAN` | 구형 프로브로 기준면을 자동 측정해 네 꼭짓점 저장 |
| `--register` | 제어기에 좌표계 등록 및 네 점 변환 검증 |
| `--execute` | 현재 TCP와 목표점이 영역 안일 때만 `MoveLine`으로 직선 이동. `--target`을 생략하면 터미널에서 목표를 반복 입력 |
| `--workspace-file PATH` | 실측 JSON 경로 지정 |

`--execute`는 `--z-range MIN MAX`로 높이 범위를 지정하거나, `--teach` 또는 `--probe`에서 저장한 높이 범위를 사용합니다. 목표와 높이는 사용자 좌표계 기준 mm입니다. 좌표 범위 검사는 이 프로그램이 보내는 직선 이동 명령의 TCP 위치에 적용됩니다.

## 힘 감지로 네 꼭짓점 자동 측정

1. 움직이지 않게 고정한 **직선 수직 옆면 네 개와 수평 윗면 하나**를 준비합니다. 커터칼을 제거하고 끝이 구형인 프로브를 장착합니다. 활성 TCP는 구의 중심으로 등록하고, 장착 상태에 맞는 공구 무게 설정과 구의 반경을 확인합니다.
2. `edges`에는 위에서 보아 반시계 방향으로 나열한 옆면 네 개를 입력합니다. 면마다 서로 떨어진 두 위치에서, 같은 Z를 유지하며 바깥에서 면 쪽으로 향하는 경로를 지정합니다. `top`은 윗면 안쪽에서 XY를 고정하고 아래로 향하는 경로입니다. 각 경로는 베이스 기준 `[X, Y, Z]`의 시작점·끝점 두 개입니다.
3. 시작점은 접촉하기 전의 공중 위치로 기록합니다. 끝점은 예상 접촉 위치가 탐색 구간 안에 들어오고, 끝까지 이동하는 경우에도 장비에 무리가 없는 위치를 교육장 담당자와 확인해 정합니다. 코드가 허용하는 경로 길이는 0.5 mm 초과, 20 mm 이하입니다.
4. 공중과 접촉 시험에서 공식 `GetToolForce(ref=0)`가 돌려주는 힘을 확인합니다. `contact_n`은 공중에서의 변동보다 크고 반복 확인한 접촉 변화량보다 작게 정합니다. `force_limit_n`은 실측 장비의 허용 하중을 고려해 정하는 프로그램의 절대 힘 중단 기준입니다.

아래 좌표와 힘 값은 모의 검증용 예시입니다. 실기에서는 프로브 및 작업물의 여유가 확인된 경로와 힘 기준값을 사용합니다.

```json
{
  "probe_tcp": "BallProbe",
  "work_tcp": "CutterTip",
  "radius_mm": 2.5,
  "contact_n": 4.0,
  "force_limit_n": 12.0,
  "clearance_z": 180.0,
  "edges": [
    [[[420, -8, 145], [420, 1, 145]], [[480, -8, 145], [480, 1, 145]]],
    [[[508, 20, 145], [499, 20, 145]], [[508, 80, 145], [499, 80, 145]]],
    [[[480, 108, 145], [480, 99, 145]], [[420, 108, 145], [420, 99, 145]]],
    [[[392, 80, 145], [401, 80, 145]], [[392, 20, 145], [401, 20, 145]]]
  ],
  "top": [[450, 50, 159], [450, 50, 150]]
}
```

`probe_tcp`는 측정 중 제어기에서 확인할 이름입니다. `work_tcp`는 결과 JSON에 저장할 작업 TCP 이름이며 생략하면 프로브 이름을 저장합니다. `clearance_z`는 측정 구간 사이에서 수평으로 이동할 여유 높이입니다. 프로브를 그 높이에 놓고 클램프와 공구를 포함한 전체 경로의 여유를 확인한 뒤 `--probe`를 실행합니다. 이 명령을 실행하면 자동 이동이 시작됩니다.

```bash
ros2 run m0609_workspace m0609_workspace --probe probe_plan.json
ros2 run m0609_workspace m0609_workspace --register
```

두산 공식 `TaskComplianceCtrl`과 `MoveLine`으로 탐색하고, `GetToolForce`로 접촉을 감지하면 `MoveStop`으로 정지한 뒤 `GetCurrentPosx`로 프로브 중심을 기록합니다. 옆면의 두 측정점마다 반경을 보정한 직선을 구하고 인접 직선의 교점으로 네 꼭짓점을 계산합니다. 윗면의 높이는 윗면 접촉점에서 프로브 반경을 뺀 값입니다. 네 점이 모두 검증된 경우에만 결과 JSON을 저장합니다.

첫 실기 시험에서는 `--workspace-file m0609_workspace_probe_test.json`을 지정해 별도 파일에 저장합니다. 프린트된 꼭짓점과 가로·세로 치수를 실물과 비교한 뒤, `--register`에도 같은 파일을 지정합니다. 자동 측정과 저장은 모의 ROS 2에서 확인했으며 실제 M0609의 힘 기준과 접촉 위치 편차는 현장에서 검증해야 합니다.

## 저장 위치

- `ros2 run` 기본 경로는 `~/.config/m0609_workspace/m0609_workspace.json`입니다. `XDG_CONFIG_HOME`에 절대 경로를 지정한 환경에서는 해당 경로 아래에 저장합니다.
- 저장소 루트에서 `python3 m0609_workspace.py --teach`로 직접 실행하면 기존처럼 스크립트 옆에 저장합니다. 두 실행 방법에서 동일한 파일을 쓰려면 `--workspace-file`을 지정합니다.

```bash
ros2 run m0609_workspace m0609_workspace --register \
  --workspace-file "$PWD/m0609_workspace.json"
```

`package.xml`에 ROS 2 패키지 정보와 의존성을 정의하고, `setup.py`, `setup.cfg`, `resource/m0609_workspace`로 실행 명령을 설치합니다. 기본 실측 JSON과 빌드 결과는 `.gitignore`에 등록되어 있습니다.
