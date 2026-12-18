#!/usr/bin/env python3
"""자동 공정 실행 입구 (2026-12-18 모듈화): 본체는 cutter/logic/auto_process.py로 옮김.
예전 명령(python3 test/auto_process.py ...)이 그대로 돌도록 같은 인자로 본체를 실행만 한다. 사용법·종료 코드는 본체 설명 참고."""
import os
import runpy

runpy.run_path(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "cutter", "logic", "auto_process.py"), run_name="__main__")
