"""eval/ 폴더(패키지 아님)의 run_eval.py를 테스트에서 가져온다."""

import importlib.util
from pathlib import Path

_p = Path(__file__).resolve().parents[1] / "eval" / "run_eval.py"
_spec = importlib.util.spec_from_file_location("run_eval", _p)
run_eval = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(run_eval)
