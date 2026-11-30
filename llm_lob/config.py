"""동결 프런티어 API 의 호가 생성 연구 — 고정 설정 전부.

이 파일의 해시를 사전등록서와 결과 파일에 남긴다. 테스트 구간을 돌린 뒤에는 고치지 않는다.
framework/ 는 import 하지 않는다. 원본 parquet 만 읽는다.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
SOURCE = Path("/home/dgu/tick/databento_us/split")      # {date}/{symbol}_XNAS_{date}.parquet
DATA = HERE / "data"                                    # git 제외 (.gitignore 의 /llm_lob/data/)
REPORT = HERE.parent / "ChatReport" / "15_llm_lob"

SYMBOLS = ("NVDA", "MSFT")
# 교체 과거와 유사 구간 검색은 이 창고에서만 가져온다. 개발·테스트보다 항상 앞선다.
LIBRARY = ("20260817", "20260818", "20260819", "20260820", "20260821")
DEV = ("20260824", "20260825", "20260826", "20260827", "20260828")
TEST = ("20260831", "20260901", "20260902", "20260903", "20260904",
        "20260908", "20260909", "20260910", "20260911", "20260914")
SPLITS = {"library": LIBRARY, "dev": DEV, "test": TEST}
assert max(LIBRARY) < min(DEV) and max(DEV) < min(TEST)

TZ = "America/New_York"
SESSION = ("09:30:00", "16:00:00")
# 하루에 칸 셋, 칸마다 시작점 하나. 칸끼리 30분 떨어져 있어 평가 구간이 겹치지 않는다.
SLOTS = (("10:00:00", "11:30:00"), ("12:00:00", "13:30:00"), ("14:00:00", "15:30:00"))
TICK = 0.01
LEVELS = 5
PAST_S = 30
FUTURE_S = 10
SEED = 0

SAMPLES_A = 5           # 실험 A: 시작점·조건·모델마다 생성 횟수
B_STARTS = 20           # 실험 B: 테스트 시작점 중 미리 고른 수
B_PATHS = 3
B_ROUNDS = 6            # 10초 × 6 = 60초
CONDITIONS = ("A0", "A1", "A2", "A3")   # 과거 없음 / 실제 과거 / 교체 과거 / 실제 과거 + 예시 3개
N_EXAMPLES = 3          # A3 예시 수 = 검색 후보 중 가까운 순 3개
K_CANDIDATES = 10       # 고르기 후보 수 = 검색 후보 중 가까운 순 10개 (보여주는 순서는 시드로 섞음)
CONTEXT_S = 10          # 상황 고르기에서 후보마다 보여주는 직전 초 수
# 교체 과거 후보의 표준화 거리 상한. 넘으면 그 시작점은 API 호출 전에 멈춘다.
# 최대 거리는 개발 30개 0.129, 테스트 60개 0.22 (결과를 보지 않고 매칭만 계산).
SWAP_MAX_DIST = 1.0

# 두 모델 모두 구독 CLI 로 부른다 (API 키 없음). 샘플링 값은 두 경로 모두 정할 수 없어 기본값이다.
MODELS = {
    "gpt": {"provider": "codex", "model": "gpt-5.6-luna", "effort": "high"},
    "claude": {"provider": "claude", "model": "claude-opus-5-5", "effort": "high"},
}


def config_hash() -> str:
    """설정과 프롬프트를 함께 해시한다. 프롬프트만 바뀌어도 새 실행 폴더가 되어 옛 응답을 재사용하지 않는다."""
    return hashlib.sha256(b"".join((HERE / f).read_bytes() for f in ("config.py", "prompt.py"))).hexdigest()[:16]
