"""열네 번째 등록 Qwen 작성자 실행기 (deviation_qwen_throughput.md). robust_test.py 는 동결 파일이라 고치지 않는다.

ollama 가 qwen35 구조에서 병렬 요청을 지원하지 않아 (한 번에 하나, 약 20 토큰/초), 생각 (thinking) 을 켜면 경로 하나에 최대 8,700 토큰이 나왔다.
여기서는 생각을 끄고 (think: false), 종목마다 첫 시작점 144개를 먼저, 그다음 둘째 시작점 144개를 돌리며, 끝난 에피소드를 바로 파일에 덧붙인다.

    taskset -c 0-14,16-63 .venv/bin/python -m llm_lob.robust_qwen
"""
from __future__ import annotations

import hashlib
import json
import threading
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

from . import call
from . import config as C
from . import novel_render as NR
from . import robust_test as RT
from . import writer as X
from . import writer4 as W4
from . import writer_test as WT

_lock = threading.Lock()


def ollama(key, model, prompt, log, schema):
    record = {"key": key, "model": RT.QWEN, "spec": {"provider": "ollama", "model": RT.QWEN, "url": RT.OLLAMA, "seed": 0, "think": False},
              "prompt_sha": hashlib.sha256(prompt.encode()).hexdigest()[:16], "started_at": time.time(), "errors": []}
    body = json.dumps({"model": RT.QWEN, "stream": False, "think": False, "options": {"seed": 0}, "format": schema,
                       "messages": [{"role": "system", "content": call.SYSTEM}, {"role": "user", "content": prompt}]}).encode()
    for attempt in range(call.RETRIES + 1):
        try:
            r = json.load(urllib.request.urlopen(urllib.request.Request(RT.OLLAMA, body, {"Content-Type": "application/json"}), timeout=1800))
            if "error" in r:
                raise RuntimeError(r["error"][:300])
            record["response"] = r["message"]["content"]
            record["meta"] = {k: r.get(k) for k in ("eval_count", "prompt_eval_count", "total_duration")}
            break
        except Exception as error:
            record["errors"].append(repr(error)[:500])
            record["response"], record["meta"] = None, {}
            if attempt < call.RETRIES:
                time.sleep(10 * (attempt + 1))
    record["seconds"] = time.time() - record["started_at"]
    with _lock, log.open("a") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    return record


def main(workers=2):
    reqs = WT.requests()
    have = {}
    if RT.LOG.exists():
        for line in RT.LOG.read_text().splitlines():
            r = json.loads(line)
            if r["response"] is not None and r["key"].startswith("writer4|qwen|") and r.get("spec", {}).get("think") is False:
                have[r["key"]] = r
    call.SYSTEM = X.SYSTEM
    call.generate = lambda key, model, prompt, log, schema=None: ollama(key, model, prompt, log, schema)
    W4.LOG = RT.LOG
    for sym in C.SYMBOLS:
        W4.real_uneven(sym)
    out = RT.OUT / "episodes_qwen.jsonl"
    RT.OUT.mkdir(parents=True, exist_ok=True)
    done = {(e["request"], e["symbol"], e["t0"]) for e in map(json.loads, out.read_text().splitlines())} if out.exists() else set()
    jobs = [(s, i, sc) for k in (0, 1) for i, sc in enumerate(reqs) for sym in C.SYMBOLS for s in [NR.starts(sym)[k]]
            if (sc[0], sym, s.t0) not in done]

    def one(job):
        s, i, (sid, text, _) = job
        path, steps = W4.episode(s, i, text, "qwen", have)
        e = {"model": "qwen", "request": sid, "symbol": s.symbol, "date": s.date, "t0": s.t0, "i": i, "steps": steps, "path": path}
        with _lock, out.open("a") as handle:
            handle.write(json.dumps(e) + "\n")
        print("qwen", sid, s.symbol, s.t0, steps, "rows", len(path or []), flush=True)

    with ThreadPoolExecutor(workers) as pool:
        list(pool.map(one, jobs))


if __name__ == "__main__":
    main()
