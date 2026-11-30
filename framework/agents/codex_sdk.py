"""OpenAI-compatible local chat endpoint backed by the Codex Python SDK.

For baseline packages which already use chat completions. No alternate model or
direct OpenAI API fallback is used. Vendor tool execution stays in the caller.
"""
from __future__ import annotations

import argparse
import json
import shutil
import tempfile
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

MODEL = "gpt-5.6-luna"


def prompt_and_schema(body):
    tools = body.get("tools") or []
    prompt = ("Respond as the assistant to the conversation below. Do not inspect files, "
              "use shell commands, browse, or use your own tools. The caller executes any "
              "listed function calls. Preserve the requested response format.\n" +
              json.dumps({"messages": body["messages"], "tools": tools,
                          "tool_choice": body.get("tool_choice")}, ensure_ascii=False))
    if tools:
        prompt += ("\nReturn an envelope with content and tool_calls. For each function call, "
                   "arguments must be a JSON-encoded string conforming to that function's schema. "
                   "Use an empty tool_calls list for a final text response.")
        schema = {
            "type": "object", "properties": {
                "content": {"type": "string"},
                "tool_calls": {"type": "array", "items": {
                    "type": "object", "properties": {
                        "name": {"type": "string", "enum": [t["function"]["name"] for t in tools]},
                        "arguments": {"type": "string"}},
                    "required": ["name", "arguments"], "additionalProperties": False}}},
            "required": ["content", "tool_calls"], "additionalProperties": False,
        }
    else:
        response_format = body.get("response_format") or {}
        schema = response_format.get("json_schema", {}).get("schema")
        if response_format.get("type") == "json_object":
            prompt += "\nReturn only a valid JSON object, with no Markdown fences."
    return prompt, schema


def completion(body, log_dir):
    from openai_codex import ApprovalMode, Codex, CodexConfig, Sandbox

    requested = body.get("model", MODEL).removeprefix("openai/")
    if requested != MODEL:
        raise ValueError(f"This baseline endpoint only accepts {MODEL}; received {requested}")
    if body.get("stream"):
        raise ValueError("Set chat_stream=false; this endpoint returns complete responses")
    call_id = uuid.uuid4().hex
    log_dir = Path(log_dir)
    log_dir.mkdir(parents=True, exist_ok=True)
    record = {"id": call_id, "model": MODEL, "started_at": time.time(), "request": body,
              "transport": "openai_codex", "codex_bin": shutil.which("codex"),
              "unsupported_sampling_parameters": {
                  k: body[k] for k in ("temperature", "top_p", "seed", "max_tokens") if k in body}}
    path = log_dir / f"{call_id}.json"
    path.write_text(json.dumps(record, ensure_ascii=False, indent=2))
    prompt, schema = prompt_and_schema(body)
    try:
        with tempfile.TemporaryDirectory(prefix="table1-sdk-") as directory:
            with Codex(CodexConfig(codex_bin=record["codex_bin"], cwd=directory)) as codex:
                thread = codex.thread_start(
                    model=MODEL, cwd=directory, sandbox=Sandbox.read_only,
                    approval_mode=ApprovalMode.deny_all, ephemeral=True,
                    config={"features": {"shell_tool": False}, "web_search": "disabled"})
                # 상류가 "at capacity" 로 거부하는 일이 있다. 호출자는 이것을 영구 실패로
                # 보고 몇 초 안에 포기한다. 여기서 물러서며 다시 시도한다.
                for attempt in range(6):
                    try:
                        result = thread.run(prompt, output_schema=schema, effort="medium")
                        break
                    except Exception as error:
                        if "at capacity" not in str(error) or attempt == 5:
                            raise
                        record.setdefault("capacity_retries", []).append(attempt + 1)
                        time.sleep(10 * (attempt + 1))
                record["thread_id"] = thread.id
        text = result.final_response or ""
        record["response"] = text
        usage = result.usage.model_dump(mode="json") if result.usage else {}
        record["sdk_usage"] = usage
        message = {"role": "assistant", "content": text}
        finish = "stop"
        if body.get("tools"):
            envelope = json.loads(text)
            message["content"] = envelope["content"] or None
            if envelope["tool_calls"]:
                message["tool_calls"] = [
                    {"id": "call_" + uuid.uuid4().hex, "type": "function", "function": t}
                    for t in envelope["tool_calls"]]
                finish = "tool_calls"
        token_usage = usage.get("last", usage.get("total", usage))
        record["state"] = "COMPLETE"
        return {"id": "chatcmpl-" + call_id, "object": "chat.completion", "created": int(time.time()),
                "model": MODEL, "choices": [{"index": 0, "message": message, "finish_reason": finish}],
                "usage": {"prompt_tokens": token_usage.get("input_tokens", token_usage.get("inputTokens", 0)),
                          "completion_tokens": token_usage.get("output_tokens", token_usage.get("outputTokens", 0)),
                          "total_tokens": token_usage.get("total_tokens", token_usage.get("totalTokens", 0))}}
    except Exception as error:
        record.update(state="ERROR", error=repr(error))
        raise
    finally:
        record["finished_at"] = time.time()
        path.write_text(json.dumps(record, ensure_ascii=False, indent=2))


def embeddings(body):
    """`/v1/embeddings` 는 로컬에서 만든다.

    비교군 일부(R&D-Agent)가 RAG 를 위해 임베딩을 부른다. Codex 는 임베딩을 주지 않으므로
    404 가 나고 그 호출이 LLM 실패로 기록되어 루프가 멈췄다. 여기서는 **결정적 해시 벡터**를
    돌려준다 — 같은 문장은 늘 같은 벡터가 되고, 다른 문장은 거의 직교한다. 유사 사례 검색의
    품질은 떨어지지만 그 기능은 보조이고, 가설 생성·구현·백테스트는 영향을 받지 않는다.
    이 선택은 결과 보고에 적는다.
    """
    import hashlib
    import math

    source = body.get("input")
    items = source if isinstance(source, list) else [source]
    dimensions = int(body.get("dimensions") or 256)
    out = []
    for index, item in enumerate(items):
        text = item if isinstance(item, str) else json.dumps(item, ensure_ascii=False, sort_keys=True)
        digest = hashlib.sha256(text.encode()).digest()
        raw = [((digest[i % len(digest)] ^ (i * 31) % 251) / 255.0) - 0.5 for i in range(dimensions)]
        norm = math.sqrt(sum(x * x for x in raw)) or 1.0
        out.append({"object": "embedding", "index": index, "embedding": [x / norm for x in raw]})
    return {"object": "list", "data": out, "model": body.get("model", MODEL),
            "usage": {"prompt_tokens": 0, "total_tokens": 0}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--log-dir", required=True, type=Path)
    args = parser.parse_args()

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            if self.path not in ("/v1/chat/completions", "/v1/embeddings"):
                self.send_error(404)
                return
            try:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                payload = (embeddings(body) if self.path == "/v1/embeddings"
                           else completion(body, args.log_dir))
                status = 200
            except Exception as error:
                payload = {"error": {"message": str(error), "type": "codex_sdk_error"}}
                status = 500
            encoded = json.dumps(payload).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(encoded)))
            # chat 한 번이 1분 넘게 걸린다. 그 사이 쉬고 있던 연결을 서버가 닫으면,
            # 그것을 풀에 쥐고 있던 호출자가 재사용하다 "Connection error" 로 죽는다.
            # 요청마다 새 연결을 쓰게 못 박는다.
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(encoded)

    print(f"Codex SDK {MODEL}: http://127.0.0.1:{args.port}/v1", flush=True)
    # 한 번에 하나만 받으면, 1분 걸리는 chat 호출이 물려 있는 동안 들어온
    # 임베딩 요청이 연결조차 못 해 호출자가 "Connection error" 로 죽는다.
    class Server(ThreadingHTTPServer):
        # 기본 대기열은 5다. chat 호출이 느려 스레드가 물려 있는 동안 들어온 연결이
        # 그 수를 넘으면 OS 가 거절하고, 호출자는 "Connection error" 로 본다.
        request_queue_size = 128
        daemon_threads = True

    Server(("127.0.0.1", args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()
