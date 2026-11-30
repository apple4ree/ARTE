"""Train GPU baselines alongside rule runs, then evaluate their saved scores."""
from __future__ import annotations

import argparse
import fcntl
import os
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from framework.config import REPO, now_utc, read_json, write_json


def score_directory(method_output):
    import pyarrow.parquet as pq
    scores = list((method_output / "training/runs").rglob("scores_valid.parquet"))
    if len(scores) != 1:
        raise ValueError(f"Expected one trained model, found {len(scores)} score files")
    directory = scores[0].parent
    for split in ("valid", "test"):
        file = pq.ParquetFile(directory / f"scores_{split}.parquet")
        if file.metadata.num_rows == 0 or "score" not in file.schema.names:
            raise ValueError(f"Missing scores in {split}")
    metadata = "best.json" if method_output.name == "alphaqcm" else "result.json"
    result = read_json(directory / metadata)
    if result.get("error"):
        raise ValueError(result["error"])
    return directory


def train(method, output, training_python, env, gpu=None):
    method_output = output / method
    method_output.mkdir(exist_ok=True)
    record_path = method_output / "training_status.json"
    if record_path.exists() and read_json(record_path)["state"] == "COMPLETE":
        return score_directory(method_output)
    if (method_output / "training").exists():
        raise ValueError(f"Preserving unfinished training artifacts: {method_output}")
    command = [str(training_python), "-u", "-m", "framework.workflows.table1_train",
               "--method", method, "--output", str(method_output / "training")]
    child_env = {**env, "CUDA_VISIBLE_DEVICES": "" if gpu is None else str(gpu)}
    record = {"method": method, "gpu": gpu, "command": command, "started_at": now_utc()}
    try:
        with (method_output / "training.log").open("w") as log:
            process = subprocess.Popen(command, cwd=REPO, env=child_env,
                                       stdout=log, stderr=subprocess.STDOUT)
            write_json(record_path, {**record, "state": "RUNNING", "pid": process.pid})
            code = process.wait()
            if code:
                raise subprocess.CalledProcessError(code, command)
        directory = score_directory(method_output)
        write_json(record_path, {**record, "state": "COMPLETE", "pid": process.pid,
                                 "scores": str(directory), "finished_at": now_utc()})
        return directory
    except Exception as error:
        write_json(record_path, {**record, "state": "FAILED", "error": repr(error),
                                 "finished_at": now_utc()})
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parent", required=True, type=Path)
    parser.add_argument("--training-python", required=True, type=Path)
    parser.add_argument("--gpu-train-ahead", action="store_true")
    parser.add_argument("--resume-waiting", action="store_true")
    parser.add_argument("--evaluate-trained-now", action="store_true")
    parser.add_argument("--method", action="append", required=True,
                        choices=("linear", "lstm", "patchtst", "dqn", "ddpg", "alphaforge", "alphaqcm"))
    args = parser.parse_args()
    parent = args.parent.resolve()
    output = parent / "learned_queue"
    output.mkdir(parents=True, exist_ok=True)
    with (output / "run.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        launch_path = output / "launch.json"
        if launch_path.exists():
            if not args.resume_waiting:
                parser.error("Queue already launched; existing artifacts are preserved")
            old = read_json(output / "status.json")
            launch = read_json(launch_path)
            if old["state"] not in ("WAITING_FOR_RULE_BASELINES", "GPU_TRAINING_AND_WAITING_FOR_RULE_BASELINES") or old["completed"] or old["failed"]:
                parser.error("Only an idle waiting queue can be resumed by this command")
            if launch["methods"] != args.method:
                parser.error("Methods must match the original queue")
            launch.setdefault("resumes", []).append({"previous_pid": launch["pid"],
                                                     "resumed_at": now_utc()})
        else:
            launch = {"methods": args.method, "created_at": now_utc()}
        context = read_json(parent / "queue.json")["context"]
        env = {**os.environ, "OPENBLAS_NUM_THREADS": "1", "OMP_NUM_THREADS": "4",
               "CUDA_VISIBLE_DEVICES": "0", "PYTHONPATH": str(REPO),
               "FRAMEWORK_MARKET": str(REPO / "framework/Experiments/databento_us_split_20260918/us_market.json")}
        launch.update(pid=os.getpid(), context=context, training_python=str(args.training_python),
                      gpu_train_ahead=args.gpu_train_ahead)
        write_json(launch_path, launch)
        complete, failed = [], {}

        def status(state, **extra):
            write_json(output / "status.json", {"state": state, "pid": os.getpid(),
                       "completed": complete, "failed": failed, "updated_at": now_utc(), **extra})

        def evaluate_trained(method):
            method_output = output / method
            scores = score_directory(method_output)
            command = [str(REPO / ".venv/bin/python"), "-u", "-m",
                       "framework.workflows.table1_scores", "--scores", str(scores),
                       "--context", context, "--output", str(method_output / "account")]
            write_json(method_output / "commands.json",
                       [read_json(method_output / "training_status.json")["command"], command])
            with (method_output / "account_evaluation.log").open("w") as log:
                subprocess.run(command, cwd=REPO, env=env, stdout=log,
                               stderr=subprocess.STDOUT, check=True)

        if args.evaluate_trained_now:
            ready = [method for method in args.method
                     if (output / method / "training_status.json").exists()
                     and read_json(output / method / "training_status.json")["state"] == "COMPLETE"]
            from concurrent.futures import as_completed
            with ThreadPoolExecutor(max_workers=4) as pool:
                futures = {pool.submit(evaluate_trained, method): method for method in ready}
                status("ACCOUNT_EVALUATION", current=ready)
                for future in as_completed(futures):
                    method = futures[future]
                    try:
                        future.result()
                        complete.append(method)
                    except Exception as error:
                        failed[method] = repr(error)
                    status("ACCOUNT_EVALUATION", current=[m for m in ready if m not in complete and m not in failed])

        pools, training = [], {}
        if args.gpu_train_ahead:
            for gpu, methods in ((0, ("lstm", "alphaforge")), (1, ("patchtst", "alphaqcm"))):
                pool = ThreadPoolExecutor(max_workers=1)
                pools.append(pool)
                for method in methods:
                    if method in args.method and method not in complete and method not in failed:
                        training[method] = pool.submit(train, method, output, args.training_python, env, gpu)
            status("GPU_TRAINING_AND_WAITING_FOR_RULE_BASELINES", training_methods=list(training))
        else:
            status("WAITING_FOR_RULE_BASELINES")
        while read_json(parent / "status.json")["state"] == "RUNNING":
            if (parent / "STOP").exists():
                status("STOPPED")
                return
            time.sleep(30)
        if read_json(parent / "status.json")["state"] != "COMPLETE":
            status("PARENT_FAILED")
            return
        for method in args.method:
            if method in complete or method in failed:
                continue
            if (parent / "STOP").exists():
                status("STOPPED")
                return
            method_output = output / method
            method_output.mkdir(exist_ok=True)
            try:
                status("TRAINING", current=method)
                scores = (training[method].result() if method in training else
                          train(method, output, args.training_python, env,
                                0 if method in ("lstm", "patchtst", "alphaforge", "alphaqcm") else None))
                command = [str(REPO / ".venv/bin/python"), "-u", "-m",
                           "framework.workflows.table1_scores", "--scores", str(scores),
                           "--context", context, "--output", str(method_output / "account")]
                status("ACCOUNT_EVALUATION", current=method)
                write_json(method_output / "commands.json",
                           [read_json(method_output / "training_status.json")["command"], command])
                with (method_output / "account_evaluation.log").open("w") as log:
                    subprocess.run(command, cwd=REPO, env=env, stdout=log,
                                   stderr=subprocess.STDOUT, check=True)
                complete.append(method)
            except Exception as error:
                failed[method] = repr(error)
                status("METHOD_FAILED", current=method)
        for pool in pools:
            pool.shutdown(wait=True)
        status("COMPLETE" if not failed else "FINISHED_WITH_ERRORS")


if __name__ == "__main__":
    main()
