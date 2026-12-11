# D-4 격자 재단 로봇

두산 M0609 협동로봇과 OnRobot RG2 그리퍼를 ROS 2 Jazzy로 제어하는 D-4 팀 프로젝트입니다. 작업자가 화면(HMI)에서 칸 수와 치수를 입력하면 로봇이 고정된 판재를 격자로 재단합니다.

## MVP

A3 커팅매트 위의 판재 한 장을 50 × 50 mm 칸의 3 × 3 격자로 재단하고, 각 칸의 실제 치수를 측정합니다.

구현 순서는 공구·판재 고정 → 직선 한 줄 재단 → 작업 좌표계 검증 → 격자 재단 → HMI 연결입니다. 한 줄 재단의 통과 기준은 공구가 밀리지 않고 테스트 선이 끝까지 잘리는 것입니다.

## 시스템 구조

`HMI → rosbridge → ROS 2 백엔드 → doosan-robot2 → M0609`

- HMI는 격자 조건 입력, 작업 시작·중지 요청, 진행 표시를 담당합니다.
- ROS 2 백엔드는 입력 검증, 절단 경로 생성, 작업 실행, 오류 처리와 실험 기록을 담당합니다.
- 로봇 이동, 힘 제어, 위치·힘 조회에는 설치된 버전에 맞는 두산 공식 DSR API를 우선 사용합니다. 비상정지는 교육장의 기존 PLC가 담당합니다.

## 실물 검증 항목

2026-12-11 기획 자료 기준으로 직선 한 줄 재단이 첫 실물 검증 단계입니다. 칼끝 TCP, 재료별 재단 조건과 비상정지 후 그리퍼 상태는 현장 확인 항목입니다.

실험마다 재료, 실험 조건, 사용한 Git 커밋, 선별 절단 성공 여부, 칸 치수 오차를 기록합니다. 모의 실행 결과와 실물 측정 결과를 구분해 기록합니다.

## 저장소 시작하기

```bash
git clone https://github.com/wjsdydgus369-blip/m0609_d4.git
cd m0609_d4
```

실습 코드는 [팀원별 작업 폴더](https://github.com/wjsdydgus369-blip/m0609_d4/tree/main/src/basic)에서 관리합니다. 프로젝트 패키지가 등록되면 팀 공용 빌드·실행 명령을 이곳에 추가합니다.

## 관련 문서

- [프로젝트 범위와 통과 기준](#mvp)
- [시스템 설계 요약](#시스템-구조)
- [실물 검증과 기록 항목](#실물-검증-항목)
- [D-4 팀 프로젝트 노션](https://app.notion.com/p/D-4-430f32f8c6b480949638ff2e06a65865)


## 팀 작업과 Pull Request

### 1. 본인 브랜치에서 작업하기

저장소 폴더에서 실행합니다. 아래는 `younghyun` 예시입니다. 다른 팀원은 `juhwan`, `taekyum`, `minseok` 중 본인 브랜치 이름을 사용합니다.

```bash
git fetch origin
git switch younghyun
git pull --ff-only
```

### 2. 수정한 파일을 커밋하고 푸시하기

아래는 `src/basic/younghyun/`에서 작업한 예시입니다. `git status`로 수정한 파일을 확인하고, 공동 파일을 수정했다면 해당 파일 경로도 지정합니다.

```bash
git status
git add src/basic/younghyun/
git diff --cached
git commit -m "변경 내용 요약"
git push -u origin younghyun
```

### 3. `main`으로 PR 보내기

1. GitHub 저장소에서 **Pull requests → New pull request**를 누릅니다.
2. **base**는 `main`, **compare**는 본인 브랜치(예: `younghyun`)로 선택합니다.
3. **Files changed**에서 변경 사항을 확인하고, 변경 이유와 테스트 결과를 적은 뒤 **Create pull request**를 누릅니다.
4. 팀 리뷰와 빌드 확인을 마친 PR부터 `main`으로 병합합니다.

GitHub CLI(`gh`)로 로그인한 환경에서는 브라우저 대신 아래 명령으로 PR을 열 수 있습니다.

```bash
gh pr create --base main --head younghyun
```
