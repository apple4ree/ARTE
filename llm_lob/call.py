"""API 호출과 원본 응답 저장. 두 모델 모두 구독 CLI 로 부른다 (API 키 없음).

codex: framework/agents/codex_sdk.py 와 같은 설정 (read-only, 승인 거부, ephemeral, shell·웹 검색 끔,
임시 cwd). import 하지 않고 같은 구조를 여기 둔다. 시스템 지시를 바꿀 수 없어 SYSTEM 을 프롬프트 앞에 붙인다.
claude: `claude -p` 에 도구 전부 끔, 시스템 지시 교체, 설정·MCP 안 읽음, 세션 저장 안 함.

응답 내용 때문에 다시 부르지 않는다. 전송 오류만 최대 RETRIES 번, 점점 길게 기다렸다 다시 부르고 기록한다.
기록은 `raw.jsonl` 에 한 줄씩 붙인다. 같은 키가 이미 있으면 부르지 않는다 (끊긴 실행 이어 돌리기).
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import tempfile
import threading
import time
from functools import lru_cache
from pathlib import Path

from . import config as C
from .prompt import SCHEMA, SYSTEM

RETRIES = 5
TIMEOUT_S = 900
_lock = threading.Lock()


def codex(prompt, spec, schema):
    from openai_codex import ApprovalMode, Codex, CodexConfig, Sandbox

    with tempfile.TemporaryDirectory(prefix="llm-lob-") as directory:
        with Codex(CodexConfig(codex_bin=shutil.which("codex"), cwd=directory)) as client:
            thread = client.thread_start(
                model=spec["model"], cwd=directory, sandbox=Sandbox.read_only,
                approval_mode=ApprovalMode.deny_all, ephemeral=True,
                config={"features": {"shell_tool": False}, "web_search": "disabled"})
            result = thread.run(SYSTEM + "\n\n" + prompt, output_schema=schema, effort=spec["effort"])
    usage = result.usage.model_dump(mode="json") if result.usage else {}
    return result.final_response or "", {"usage": usage}


def claude(prompt, spec, schema):
    command = [shutil.which("claude"), "-p", "--model", spec["model"], "--effort", spec["effort"],
               "--tools", "", "--system-prompt", SYSTEM, "--json-schema", json.dumps(schema),
               "--output-format", "json", "--no-session-persistence", "--strict-mcp-config",
               "--setting-sources", ""]
    with tempfile.TemporaryDirectory(prefix="llm-lob-") as directory:
        done = subprocess.run(command, input=prompt, capture_output=True, text=True,
                              cwd=directory, timeout=TIMEOUT_S)
    if done.returncode != 0:
        raise RuntimeError(f"claude exit {done.returncode}: {done.stderr[-500:]} {done.stdout[-500:]}")
    out = json.loads(done.stdout)
    if out.get("is_error"):
        raise RuntimeError(f"claude error: {str(out)[-500:]}")
    text = json.dumps(out["structured_output"]) if out.get("structured_output") is not None else out.get("result", "")
    meta = {k: out.get(k) for k in ("usage", "modelUsage", "total_cost_usd", "duration_ms", "num_turns")}
    return text, meta


@lru_cache(maxsize=None)
def cli_version(provider):
    return subprocess.run([shutil.which(provider), "--version"], capture_output=True, text=True).stdout.strip()


def generate(key, model, prompt, log: Path, schema=SCHEMA):
    spec = C.MODELS[model]
    record = {"key": key, "model": model, "spec": spec, "cli": cli_version(spec["provider"]),
              "prompt_sha": hashlib.sha256(prompt.encode()).hexdigest()[:16],
              "config_hash": C.config_hash(), "started_at": time.time(), "errors": []}
    call = codex if spec["provider"] == "codex" else claude
    for attempt in range(RETRIES + 1):
        try:
            record["response"], record["meta"] = call(prompt, spec, schema)
            break
        except Exception as error:
            record["errors"].append(repr(error)[:500])
            if attempt == RETRIES:
                record["response"], record["meta"] = None, {}
            else:
                time.sleep(10 * (attempt + 1))
    record["seconds"] = time.time() - record["started_at"]
    with _lock, log.open("a") as handle:
        handle.write(json.dumps(record, ensure_ascii=False) + "\n")
    return record
