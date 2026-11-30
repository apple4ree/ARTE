"""framework 패키지.

BLAS 스레드를 1로 둔다. 재생 워커 18개가 각각 코어 수(64)만큼 스레드를 띄워 스핀 대기하며
부하만 부풀렸다(실측 load 721, 실제 CPU 35%). config 가 numpy 를 올리기 전에 정해야 하므로
패키지 진입점인 여기서 정한다. 결과는 바뀌지 않는다 — 원장 계산은 BLAS 축약이 아니다.
"""
import os

for _name in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ.setdefault(_name, "1")
