"""가설 생성 모델 명부. 어느 회사 모델이든 같은 길로 부른다.

**왜 명부를 파일로 두나.** 모델을 비교하려면 프롬프트·디코딩·반복 횟수가 모델마다 같아야 한다.
코드 곳곳에 모델 이름을 박으면 그게 안 지켜지고, 무엇으로 돌렸는지도 산출물에 안 남는다.
시장 설정(`framework/market.py`)과 같은 방식으로, 명부를 파일에 적고 run 이 그대로 기록한다.

Anthropic·Google·ollama 모두 OpenAI 호환 `/chat/completions` 를 제공하므로 HTTP 클라이언트
하나로 전부 커버된다. 회사별 SDK 를 세 개 붙일 이유가 없다. 지금 쓰는 GPT 는 codex CLI 경로를
그대로 둔다(`provider: "codex"`).

**API 키는 환경변수로만 받는다.** 명부 파일에도, 산출물에도 키가 들어가지 않는다.
키가 없는 모델은 `available()` 이 False 를 내고, 그 모델만 건너뛴다.

    from framework.agents import models
    models.runner_for("claude-opus-5")      # Runner 프로토콜 구현체
"""
from __future__ import annotations

import json
import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping

from .runtime import AgentCallError, parse_payload

SCHEMA = "framework_model_roster.v1"
ROSTER = Path(__file__).with_name("models.json")
# 온도를 0 으로 두지 않는다. 온도 0 도 재현되지 않고(실측: Qwen3-235B 를 온도 0 으로 1,000회
# 생성했더니 서로 다른 완성이 80종), 환원 불가 분산과 편향을 오히려 키운다는 보고가 있다.
# 분산은 온도가 아니라 k회 반복으로 줄인다. 값 자체는 무엇이든 하나로 고정하고 기록하면 된다.
DEFAULT_TEMPERATURE = 0.7
# 모델 하나당 독립 생성 횟수. 반복의 분산 감소는 K=4 에서 이미 한계의 절반, 점근 상한이 2/3 라
# 5 를 넘겨도 얻는 게 거의 없다.
GENERATIONS_PER_MODEL = 5


@dataclass(frozen=True)
class ModelSpec:
    id: str
    family: str
    tier: str
    provider: str
    model: str
    base_url: str | None = None
    api_key_env: str | None = None
    params: Mapping[str, Any] | None = None
    note: str = ""

    def available(self) -> bool:
        """지금 이 기계에서 부를 수 있나. 키가 없으면 그 모델만 빠진다."""
        if self.provider == "codex":
            import shutil

            return shutil.which("codex") is not None
        if self.api_key_env and not os.environ.get(self.api_key_env):
            return False
        return True

    def identity(self) -> dict[str, Any]:
        """산출물에 남길 것. 키는 절대 넣지 않는다 — 환경변수 이름만 적는다."""
        return {"id": self.id, "family": self.family, "tier": self.tier,
                "provider": self.provider, "model": self.model,
                "base_url": self.base_url, "api_key_env": self.api_key_env,
                "params": dict(self.params or {})}


def load(path: str | Path = ROSTER) -> dict[str, ModelSpec]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    if raw.get("schema") != SCHEMA:
        raise ValueError(f"명부 스키마가 {SCHEMA} 가 아니다: {raw.get('schema')}")
    specs = {}
    for entry in raw["models"]:
        spec = ModelSpec(**entry)
        if spec.id in specs:
            raise ValueError(f"명부에 같은 id 가 두 번 있다: {spec.id}")
        specs[spec.id] = spec
    return specs


def spec_for(model_id: str, path: str | Path = ROSTER) -> ModelSpec:
    specs = load(path)
    if model_id not in specs:
        raise ValueError(f"명부에 없는 모델이다: {model_id} (있는 것: {sorted(specs)})")
    return specs[model_id]


def roster_identity(path: str | Path = ROSTER) -> dict[str, Any]:
    """run 산출물에 남길 명부 신원. 어떤 모델이 쓸 수 있었는지까지 적는다."""
    from ..config import sha256_json

    specs = load(path)
    return {
        "schema": SCHEMA,
        "roster_sha256": sha256_json([s.identity() for s in specs.values()])[:16],
        "temperature": DEFAULT_TEMPERATURE,
        "generations_per_model": GENERATIONS_PER_MODEL,
        "models": {name: {**spec.identity(), "available": spec.available()}
                   for name, spec in specs.items()},
    }


class HttpAgentRunner:
    """OpenAI 호환 `/chat/completions` 로 부른다. Anthropic·Google·ollama 가 모두 이 규약을 낸다.

    `Runner` 프로토콜 구현체다. research 검색 도구는 Function Calling으로 실행하며,
    도구 반복 한도·전체 시간 한도·실제 API usage를 기록한다.
    """

    def __init__(self, spec: ModelSpec, *, temperature: float = DEFAULT_TEMPERATURE,
                 timeout_seconds: int = 900):
        self.spec = spec
        self.temperature = float(temperature)
        self.timeout_seconds = int(timeout_seconds)
        self.last_tool_calls: tuple[dict[str, Any], ...] = ()
        self.last_response_model: str | None = None

    def run(self, *, role: str, prompt: str, model: str, effort: str,
            tool_context: Mapping[str, Any] | None = None) -> Mapping[str, Any]:
        import requests

        self.last_tool_calls = ()
        self.last_usage = None
        research = None
        lookup = None
        if tool_context is not None:
            from . import retrieval
            if set(tool_context) != {"research"}:
                raise NotImplementedError("HTTP 경로는 research 검색 도구를 지원한다")
            research = retrieval.ResearchIndex(tool_context["research"])
            if (research.access.get('conditional_lookup') or {}).get('enabled'):
                lookup = retrieval.ConditionalLookup(research)
        key = os.environ.get(self.spec.api_key_env) if self.spec.api_key_env else None
        if self.spec.api_key_env and not key:
            raise AgentCallError(f"{self.spec.api_key_env} 가 비어 있다",
                                 code="MISSING_API_KEY", model=self.spec.model, effort=effort)
        body = {"model": self.spec.model, "temperature": self.temperature,
                "messages": [{"role": "user", "content": prompt}],
                **dict(self.spec.params or {})}
        headers = {"Content-Type": "application/json"}
        if key:
            headers["Authorization"] = f"Bearer {key}"
        if research is not None:
            body["tools"] = [{"type": "function", "function": {
                "name": t["name"], "description": t["description"], "parameters": t["inputSchema"]}}
                for t in retrieval.available_tools(research.access)]
        deadline = time.monotonic() + self.timeout_seconds
        usages, calls = [], []
        for turn in range(9):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise AgentCallError("Agent 검색 호출 시간 초과", code="TIMEOUT",
                                     model=self.spec.model, effort=effort)
            # 마지막 응답은 도구 추가 호출 없이 생성한다.
            if research is not None and turn == 8:
                body["tool_choice"] = "none"
            try:
                reply = requests.post(f"{self.spec.base_url.rstrip('/')}/chat/completions",
                                      json=body, headers=headers, timeout=remaining)
            except requests.RequestException as error:
                raise AgentCallError(f"{self.spec.id} 호출 실패: {error}", code="EXECUTION_ERROR",
                                     model=self.spec.model, effort=effort) from error
            if reply.status_code != 200:
                raise AgentCallError(f"{self.spec.id} 가 {reply.status_code} 를 냈다",
                                     code="NONZERO_EXIT", model=self.spec.model, effort=effort,
                                     stderr_tail=reply.text[-500:])
            payload = reply.json()
            self.last_response_model = payload.get("model")
            if isinstance(payload.get("usage"), Mapping):
                usages.append(dict(payload["usage"]))
            self.last_usage = ({"requests": usages, "totals": {
                key: sum(u.get(key, 0) or 0 for u in usages)
                for key in ("prompt_tokens", "completion_tokens", "total_tokens")
                if any(key in u for u in usages)}} if usages else None)
            try:
                message = payload["choices"][0]["message"]
            except (KeyError, IndexError, TypeError) as error:
                raise AgentCallError(f"{self.spec.id} 응답 모양이 다르다", code="INVALID_RESPONSE",
                                     model=self.spec.model, effort=effort) from error
            requested = message.get("tool_calls") or []
            if requested:
                if research is None or turn == 8 or len(requested) > 10:
                    raise AgentCallError("허용한 도구 호출 한도를 넘었다", code="TOOL_LIMIT",
                                         model=self.spec.model, effort=effort)
                body["messages"].append({key: message[key] for key in ("role", "content", "tool_calls") if key in message})
                for call in requested:
                    started = time.monotonic()
                    function = call.get("function") or {}
                    name = function.get("name")
                    arguments = {}
                    try:
                        arguments = json.loads(function.get("arguments") or "{}")
                        if not isinstance(arguments, dict):
                            raise ValueError("도구 인자는 객체여야 한다")
                        value = retrieval.dispatch(research, name, arguments)
                        record = {"server": "research", "tool": name, "arguments": arguments,
                                  "document_ids": [row["id"] for row in value.get("results", [])] or ([value["id"]] if "id" in value else []),
                                  "mode": value.get("mode"), "reranker": value.get("reranker"),
                                  "warnings": value.get("warnings", []), "partial_errors": value.get("errors", [])}
                    except (ValueError, TypeError, KeyError, OSError) as error:
                        value = {"error": str(error)}
                        record = {"server": "research", "tool": name, "arguments": arguments, "error": str(error),
                                  'error_type': type(error).__name__}
                    if name == "get_book_episode" and "error" not in value:
                        record["book_episode"] = value
                    record["elapsed_seconds"] = time.monotonic() - started
                    value = retrieval.complete_tool(research, lookup, name, arguments, value, record,
                                                     started=started, remaining_seconds=deadline-time.monotonic())
                    calls.append(record)
                    self.last_tool_calls = tuple(calls)
                    body["messages"].append({"role": "tool", "tool_call_id": call["id"],
                                             "content": json.dumps(value, ensure_ascii=False)})
                continue
            text = message.get("content") or ""
            try:
                return parse_payload(text)
            except (ValueError, json.JSONDecodeError) as error:
                raise AgentCallError(f"{self.spec.id} 응답이 JSON 객체가 아니다",
                                     code="INVALID_RESPONSE", model=self.spec.model, effort=effort,
                                     stderr_tail=text[-500:], response_present=True) from error
        raise AgentCallError("Agent 도구 반복 한도 초과", code="TOOL_LIMIT", model=self.spec.model, effort=effort)



def runner_for(model_id: str, *, temperature: float = DEFAULT_TEMPERATURE,
               timeout_seconds: int = 900, path: str | Path = ROSTER):
    """명부의 모델 하나를 부를 Runner. codex 경로는 기존 구현을 그대로 쓴다."""
    spec = spec_for(model_id, path)
    if spec.provider == "codex":
        from .runtime import CodexAgentRunner

        return CodexAgentRunner(timeout_seconds=timeout_seconds)
    return HttpAgentRunner(spec, temperature=temperature, timeout_seconds=timeout_seconds)
