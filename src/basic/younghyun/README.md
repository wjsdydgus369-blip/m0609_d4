# M0609 작업 영역 좌표계 도구

격자 재단 실습에서 두산 M0609의 작업 영역을 실측하는 ROS 2 패키지입니다. 티치펜던트로 TCP를 꼭짓점 네 곳에 옮기고 터미널에서 Enter를 누르면, 두산 공식 `GetCurrentPosx` 서비스가 반환한 베이스 좌표를 JSON에 저장합니다. 저장한 좌표로 제어기에 사용자 좌표계를 등록할 수 있습니다.

## 환경과 설치

- ROS 2 Jazzy, Python 3.12, `colcon`
- 두산 `doosan-robot2`의 `dsr_msgs2`가 설치된 작업공간. `--teach`, `--register`, `--execute`는 M0609 브링업이 실행된 상태에서 사용합니다.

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
| `--register` | 제어기에 좌표계 등록 및 네 점 변환 검증 |
| `--execute` | 현재 TCP와 목표점이 영역 안일 때만 `MoveLine`으로 직선 이동. `--target`을 생략하면 터미널에서 목표를 반복 입력 |
| `--workspace-file PATH` | 실측 JSON 경로 지정 |

`--execute`는 `--z-range MIN MAX`로 높이 범위를 지정하거나, `--teach`에서 저장한 높이 범위를 사용합니다. 목표와 높이는 사용자 좌표계 기준 mm입니다. 좌표 범위 검사는 이 프로그램이 보내는 직선 이동 명령의 TCP 위치에 적용됩니다.

## 저장 위치

- `ros2 run` 기본 경로는 `~/.config/m0609_workspace/m0609_workspace.json`입니다. `XDG_CONFIG_HOME`에 절대 경로를 지정한 환경에서는 해당 경로 아래에 저장합니다.
- 저장소 루트에서 `python3 m0609_workspace.py --teach`로 직접 실행하면 기존처럼 스크립트 옆에 저장합니다. 두 실행 방법에서 동일한 파일을 쓰려면 `--workspace-file`을 지정합니다.

```bash
ros2 run m0609_workspace m0609_workspace --register \
  --workspace-file "$PWD/m0609_workspace.json"
```

`package.xml`에 ROS 2 패키지 정보와 의존성을 정의하고, `setup.py`, `setup.cfg`, `resource/m0609_workspace`로 실행 명령을 설치합니다. 기본 실측 JSON과 빌드 결과는 `.gitignore`에 등록되어 있습니다.
