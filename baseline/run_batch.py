"""baseline 작업 여러 개를 GPU 에 나눠 돌린다. 우리 run 을 지키는 규칙을 여기서 건다.

  · CPU 15 는 쓰지 않는다. 그 코어가 커널에서 멈춰 있어 거기 묶인 프로세스는 영영 안 돈다 (2026-09-30 실측)
  · 작업마다 CPU 스레드 4개, GPU 한 장. /dev/shm 은 쓰지 않는다 (JOBLIB_TEMP_FOLDER 를 디스크로)
  · 여유 메모리가 --start-gb 미만이면 새 작업을 띄우지 않고 기다린다
  · 여유가 --kill-gb 밑으로 내려가거나 작업 하나가 --job-gb 를 넘으면 그 즉시 작업을 죽인다
  · 각 작업은 스스로 oom_score_adj=1000 을 건다 (메모리가 바닥나면 커널이 이것부터 죽인다)

    python baseline/run_batch.py jobs.txt --per-gpu 4
    jobs.txt: 한 줄에 명령 하나 (python 뒤의 인자만. 예: baseline/run_alphaqcm.py --universe b --seed 0)
"""
from __future__ import annotations

import argparse
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PYTHON = "/home/dgu/.conda/envs/alphaforge/bin/python"
CPUS = "0-14,16-63"


def available_gb() -> float:
    with open("/proc/meminfo") as handle:
        return next(int(line.split()[1]) for line in handle if line.startswith("MemAvailable")) / 1e6


def rss_gb(pid: int) -> float:
    try:
        with open(f"/proc/{pid}/status") as handle:
            return next(int(line.split()[1]) for line in handle if line.startswith("VmRSS")) / 1e6
    except (FileNotFoundError, StopIteration):
        return 0.0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("jobs", type=Path)
    parser.add_argument("--gpus", default="0,1")
    parser.add_argument("--per-gpu", type=int, default=4)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--start-gb", type=float, default=60.0)
    parser.add_argument("--kill-gb", type=float, default=30.0)
    parser.add_argument("--job-gb", type=float, default=10.0)
    parser.add_argument("--python", default=PYTHON)
    args = parser.parse_args()
    pending = [line.split() for line in args.jobs.read_text().splitlines() if line.strip() and not line.startswith("#")]
    gpus = args.gpus.split(",")
    running: dict[int, tuple[subprocess.Popen, str, str]] = {}
    logs = HERE / "runs" / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    (HERE / "data" / "tmp").mkdir(parents=True, exist_ok=True)
    started, failed = 0, []
    while pending or running:
        for pid, (proc, gpu, name) in list(running.items()):
            code = proc.poll()
            if code is not None:
                print(f"{time.strftime('%H:%M:%S')} 끝 {name} (gpu {gpu}) exit {code}", flush=True)
                if code != 0:
                    failed.append(name)
                running.pop(pid)
                continue
            if rss_gb(pid) > args.job_gb:
                print(f"{time.strftime('%H:%M:%S')} 죽임 {name}: 메모리 {rss_gb(pid):.1f}GB > {args.job_gb}GB", flush=True)
                proc.send_signal(signal.SIGKILL)
        if available_gb() < args.kill_gb and running:
            print(f"{time.strftime('%H:%M:%S')} 여유 {available_gb():.0f}GB < {args.kill_gb}GB — baseline 작업 전부 죽이고 멈춘다", flush=True)
            for proc, _, _ in running.values():
                proc.send_signal(signal.SIGKILL)
            pending.clear()
        while pending and available_gb() >= args.start_gb:
            load = {g: sum(1 for _, gg, _ in running.values() if gg == g) for g in gpus}
            gpu = min(gpus, key=lambda g: load[g])
            if load[gpu] >= args.per_gpu:
                break
            job = pending.pop(0)
            name = "_".join(a.lstrip("-") for a in job[1:])[:120]
            env = {**os.environ, "CUDA_VISIBLE_DEVICES": gpu, "OMP_NUM_THREADS": str(args.threads),
                   "MKL_NUM_THREADS": str(args.threads), "OPENBLAS_NUM_THREADS": str(args.threads),
                   "JOBLIB_TEMP_FOLDER": str(HERE / "data" / "tmp"), "PYTHONUNBUFFERED": "1"}
            log = open(logs / f"{name}.log", "w")
            proc = subprocess.Popen(["taskset", "-c", CPUS, args.python, *job], cwd=HERE.parent, env=env,
                                    stdout=log, stderr=subprocess.STDOUT)
            running[proc.pid] = (proc, gpu, name)
            started += 1
            print(f"{time.strftime('%H:%M:%S')} 시작 {name} (gpu {gpu}, 여유 {available_gb():.0f}GB)", flush=True)
        time.sleep(10)
    print(f"전부 끝 · 시작 {started} · 실패 {len(failed)} {failed}", flush=True)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
