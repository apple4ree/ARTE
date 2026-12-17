"""Agent 호출의 공용 경계. Codex 호출 자체와 역할·프롬프트·응답 해시를 한 곳에 남긴다."""

from __future__ import annotations

import hashlib
import inspect
import json
import os
import shutil
import subprocess
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any, Callable, Mapping, Protocol, Sequence

from ..config import sha256_json
from . import loss_ledger, price_path, journal


MODEL = "gpt-5.6-luna"
REASONING_EFFORT = "medium"
# 도구 없이 답하는 Agent 호출의 운영 한도. 도구를 실제로 읽는 생성 호출은 AgentConfig의
# 별도 예산을 쓴다.
AGENT_TIMEOUT_SECONDS = 900


# Test(Final·OOS2) 산출물이 있는 단계 폴더. Agent 에게 가는 값에 이 경로가 실리면 안 된다.
TEST_STAGE_MARKERS = ("06_final", "07_oos2")


class LeakedTestArtifact(RuntimeError):
    """Agent 에게 갈 값에 Test 산출물 경로가 들어 있다."""


def _walk_strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, Mapping):
        for key, item in value.items():
            yield from _walk_strings(key)
            yield from _walk_strings(item)
    elif isinstance(value, (list, tuple, set)):
        for item in value:
            yield from _walk_strings(item)


def assert_no_test_artifact(value: Any, *, where: str) -> None:
    """Agent 에게 가는 값에서 Test 산출물 경로를 막는다.

    메모리에서 Test 숫자를 빼도, Agent 가 `06_final/ledger.parquet` 경로를 알면 도구나 셸로
    직접 읽을 수 있다. codex 는 `--sandbox read-only` 로 도는데 그것은 "쓰기 금지"지
    "읽기 금지"가 아니다 (이 컨테이너에서는 bwrap 이 막혀 셸 자체가 안 돌지만, 그건 환경
    덕분이지 우리가 막은 게 아니다). 그래서 **경로를 알려주지 않는 쪽**을 우리가 보장한다.

    발굴·검증 경로는 통과시킨다 — 정제 Agent 는 발굴 원장을 봐야 한다.
    """
    for text in _walk_strings(value):
        if "/" not in text and "\\" not in text:
            continue
        parts = set(text.replace("\\", "/").split("/"))
        hit = parts & set(TEST_STAGE_MARKERS)
        if hit:
            raise LeakedTestArtifact(
                f"{where} 에 Test 산출물 경로가 있다: {sorted(hit)} · {text[:200]}")


class AgentCallError(RuntimeError):
    """외부 Agent 호출 실패를 다음 Stage가 보존할 수 있는 형태로 남긴다."""

    def __init__(self, message: str, *, code: str, model: str, effort: str,
                 timeout_seconds: int | None = None, stdout_tail: str = "",
                 stderr_tail: str = "", response_present: bool = False, response_tail: str = ""):
        super().__init__(message)
        self.code = code
        self.model = model
        self.effort = effort
        self.timeout_seconds = timeout_seconds
        self.stdout_tail = stdout_tail
        self.stderr_tail = stderr_tail
        self.response_present = response_present
        self.response_tail = response_tail

    def as_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": str(self),
            "model": self.model,
            "effort": self.effort,
            "timeout_seconds": self.timeout_seconds,
            "stdout_tail": self.stdout_tail,
            "stderr_tail": self.stderr_tail,
            "response_present": self.response_present,
            "response_tail": self.response_tail,
            "elapsed_seconds": getattr(self, "elapsed_seconds", None),
            "tool_calls": list(getattr(self, "tool_calls", ())),
            "usage": getattr(self, "usage", None),
        }


def _tail(value: str | bytes | None, limit: int = 500) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        value = value.decode("utf-8", errors="replace")
    return value[-limit:]


class AgentPayload(dict):
    """모델의 JSON 출력과 전송 계층 usage를 섞지 않는다."""
    def __init__(self, value, usage=None, execution_actions=()):
        super().__init__(value)
        self.usage = usage
        self.execution_actions = execution_actions


def run_agent(prompt: str, *, model: str = MODEL, effort: str = REASONING_EFFORT,
              extra_args: Sequence[str] = (),
              timeout_seconds: int = AGENT_TIMEOUT_SECONDS) -> dict[str, Any]:
    """Agent 한 번 호출. 응답 파일만 읽어 로그와 JSON을 섞지 않는다."""
    binary = shutil.which("codex")
    if binary is None:
        raise AgentCallError("codex 실행 파일을 찾지 못했다", code="EXECUTABLE_UNAVAILABLE",
                             model=model, effort=effort)
    with TemporaryDirectory(prefix="hypothesis-generation-") as directory:
        response = Path(directory) / "response.json"
        service_tier = os.environ.get("FRAMEWORK_AGENT_SERVICE_TIER", "fast")
        tier_args = ("-c", f"service_tier={json.dumps(service_tier)}") if service_tier else ()
        try:
            completed = subprocess.run(
                [binary, "exec", "--json", "--ephemeral", "--sandbox", "read-only",
                 "--skip-git-repo-check", "--color", "never", "-C", directory,
                 "-m", model, "-c", f'model_reasoning_effort="{effort}"',
                 *tier_args,
                 *extra_args,
                 "-o", str(response)],
                input=prompt, text=True, capture_output=True,
                timeout=timeout_seconds, check=False)
        except subprocess.TimeoutExpired as error:
            raise AgentCallError(
                f"Codex Agent 호출이 {timeout_seconds}초 안에 끝나지 않았다",
                code="TIMEOUT", model=model, effort=effort, timeout_seconds=timeout_seconds,
                stdout_tail=_tail(error.stdout), stderr_tail=_tail(error.stderr),
                response_present=response.exists(),
            ) from error
        except OSError as error:
            raise AgentCallError(
                f"Codex Agent 호출을 시작할 수 없다: {error}", code="EXECUTION_ERROR",
                model=model, effort=effort, response_present=response.exists(),
            ) from error
        if completed.returncode != 0:
            raise AgentCallError("Codex Agent 호출 실패", code="NONZERO_EXIT",
                                 model=model, effort=effort,
                                 stdout_tail=_tail(completed.stdout),
                                 stderr_tail=_tail(completed.stderr),
                                 response_present=response.exists())
        if not response.exists():
            raise AgentCallError("Codex Agent 응답 파일이 없다", code="MISSING_RESPONSE",
                                 model=model, effort=effort,
                                 stdout_tail=_tail(completed.stdout),
                                 stderr_tail=_tail(completed.stderr))
        body = response.read_text(encoding="utf-8")
        try:
            usage = None
            actions = []
            for line in completed.stdout.splitlines():
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(event, Mapping) and event.get("type") == "turn.completed":
                    usage = event.get("usage")
                if isinstance(event, Mapping) and event.get('type') == 'item.completed':
                    item = event.get('item') or {}
                    if item.get('type') not in ('agent_message', 'reasoning', 'todo_list'):
                        actions.append({key: item[key] for key in ('type', 'server', 'tool') if key in item})
            return AgentPayload(parse_payload(body), usage=usage, execution_actions=tuple(actions))
        except (ValueError, json.JSONDecodeError) as error:
            raise AgentCallError("Codex Agent 응답이 JSON 객체가 아니다",
                                 code="INVALID_RESPONSE", model=model, effort=effort,
                                 stdout_tail=_tail(completed.stdout),
                                 stderr_tail=_tail(completed.stderr),
                                 # 응답 파일은 임시 폴더와 함께 사라진다. 꼬리라도 남겨야 원인을 본다
                                 response_tail=_tail(body, 3000), response_present=True) from error


def parse_payload(text: str) -> dict[str, Any]:
    """모델 출력에서 JSON 객체 하나를 꺼낸다.

    첫 `{` 부터 마지막 `}` 까지를 그냥 자르면, 앞뒤에 설명이 붙거나 객체가 둘 이상일 때
    두 덩어리를 걸쳐 잘라서 깨진다 (실측: 가설 생성 첫 호출이 이것으로 죽었다).
    그래서 `{` 마다 거기서부터 하나만 해독해 보고, **성공한 것 중 가장 큰 것**을 쓴다.
    """
    body = text.strip()
    if body.startswith("```"):
        body = body.split("```", 2)[1]
        body = body.split("\n", 1)[1] if "\n" in body else body
        body = body.rstrip("`").strip()
    decoder = json.JSONDecoder()
    best: dict[str, Any] | None = None
    best_size = -1
    start = body.find("{")
    while start >= 0:
        try:
            value, end = decoder.raw_decode(body, start)
        except json.JSONDecodeError:
            start = body.find("{", start + 1)
            continue
        if isinstance(value, dict) and end - start > best_size:
            best, best_size = value, end - start
        start = body.find("{", max(end, start + 1))
    if best is None:
        raise ValueError(f"JSON 객체를 찾을 수 없다: {text[:200]!r}")
    return best


class Runner(Protocol):
    def run(self, *, role: str, prompt: str, model: str, effort: str,
            tool_context: Mapping[str, Any] | None = None) -> Mapping[str, Any]: ...


@dataclass(frozen=True)
class AgentInvocation:
    role: str
    model: str
    effort: str
    prompt_sha256: str
    response_sha256: str
    tool_calls: tuple[dict[str, Any], ...] = ()
    elapsed_seconds: float = 0.0
    prompt_characters: int = 0
    response_characters: int = 0
    usage: Mapping[str, Any] | None = None
    response_model: str | None = None
    call_id: str | None = None
    strategy_ids: tuple[str, ...] = ()
    execution_actions: tuple[dict[str, Any], ...] | None = None
    evidence_ids: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        value = asdict(self)
        value["tool_calls"] = [dict(item) for item in self.tool_calls]
        value["strategy_ids"] = list(self.strategy_ids)
        value["evidence_ids"] = list(self.evidence_ids)
        if self.execution_actions is not None:
            value['execution_actions'] = [dict(item) for item in self.execution_actions]
        return value


class CodexAgentRunner:
    """기존 Codex 호출기를 시스템 Agent 인터페이스로 감싼 기본 구현.

    `timeout_seconds` 는 도구 없는 호출의 한도다. 프롬프트가 커지고 effort 가 높으면
    기본값으로는 모자랄 수 있어 호출하는 쪽이 정한다.
    """

    def __init__(self, *, timeout_seconds: int | None = None,
                 tool_timeout_seconds: int | None = None):
        self.timeout_seconds = timeout_seconds
        self.tool_timeout_seconds = tool_timeout_seconds

    def run(self, *, role: str, prompt: str, model: str, effort: str,
            tool_context: Mapping[str, Any] | None = None) -> Mapping[str, Any]:
        self.last_tool_calls: tuple[dict[str, Any], ...] = ()
        self.last_usage = None
        self.last_response_model = None
        self.last_execution_actions = None
        if tool_context is None:
            options: dict[str, Any] = {"model": model, "effort": effort}
            if self.timeout_seconds is not None:
                options["timeout_seconds"] = int(self.timeout_seconds)
            result = run_agent(prompt, **options)
            self.last_usage = getattr(result, "usage", None)
            self.last_execution_actions = getattr(result, 'execution_actions', None)
            return result
        with TemporaryDirectory(prefix="hypothesis-research-tools-") as directory:
            accesses = _normalise_tool_context(tool_context)
            arguments: list[str] = []
            call_logs: dict[str, Path] = {}
            for name, access in accesses.items():
                access_path = Path(directory) / f"{name}_access.json"
                call_log = Path(directory) / f"{name}_calls.jsonl"
                if name == "price_path":
                    price_path.write_access_manifest(access_path, access)
                    script = Path(price_path.__file__).resolve()
                elif name == "loss_ledger":
                    loss_ledger.write_access_manifest(access_path, access)
                    script = Path(loss_ledger.__file__).resolve()
                else:
                    from . import retrieval
                    retrieval.write_access_manifest(access_path, access)
                    script = Path(retrieval.__file__).resolve()
                call_logs[name] = call_log
                arguments.extend(_mcp_args(name, script, access_path, call_log))
            options: dict[str, Any] = {"model": model, "effort": effort,
                                       "extra_args": tuple(arguments)}
            budget = self.tool_timeout_seconds or self.timeout_seconds
            if budget is not None:
                options["timeout_seconds"] = int(budget)
            try:
                result = run_agent(prompt, **options)
                self.last_usage = getattr(result, "usage", None)
                self.last_execution_actions = getattr(result, 'execution_actions', None)
                return result
            except AgentCallError as error:
                error.tool_calls = _read_tool_calls(call_logs)
                raise
            finally:
                self.last_tool_calls = _read_tool_calls(call_logs)


def invoke(runner: Runner | Callable[[str], Mapping[str, Any]] | None, *, role: str,
           prompt: str, model: str, effort: str,
           supplied_evidence: Sequence[str] = (),
           prefetched_tools: Sequence[Mapping[str, Any]] = (),
           tool_context: Mapping[str, Any] | None = None) -> tuple[dict[str, Any], AgentInvocation]:
    # Agent 로 나가는 모든 값이 이 문을 지난다. Test 산출물 경로는 여기서 막는다.
    assert_no_test_artifact(prompt, where=f"{role} 프롬프트")
    if tool_context is not None:
        assert_no_test_artifact(tool_context, where=f"{role} 도구 접근권")
    started = time.monotonic()
    scope_metadata = {}
    if tool_context and 'research' in tool_context:
        from . import retrieval
        scope_metadata = {**retrieval.tool_identity(), 'research_access_sha256': sha256_json(tool_context['research'])}
    call_id = journal.record("agent_started", role=role, model=model, effort=effort,
                             prompt_sha256=hashlib.sha256(prompt.encode()).hexdigest(),
                             prompt_characters=len(prompt), **scope_metadata)
    active = runner or CodexAgentRunner()
    try:
        if hasattr(active, "run"):
            arguments = {"role": role, "prompt": prompt, "model": model, "effort": effort}
            if tool_context is not None and _accepts_tool_context(getattr(active, "run")):
                arguments["tool_context"] = tool_context
            response = getattr(active, "run")(**arguments)
        else:
            response = active(prompt)  # 기존 테스트용 단일 인자 callable도 받는다.
        if not isinstance(response, Mapping):
            raise TypeError(f"{role} Agent 응답이 JSON 객체가 아니다")
    except BaseException as error:
        failed_tools = [{k: v for k, v in tool.items() if k != "ledger_rows"}
                        for tool in getattr(active, "last_tool_calls", ()) if isinstance(tool, Mapping)]
        if isinstance(error, AgentCallError):
            error.elapsed_seconds = round(time.monotonic() - started, 6)
            error.tool_calls = tuple(failed_tools)
            error.usage = getattr(active, "last_usage", None)
        journal.record("agent_failed", call_id=call_id, role=role,
                       elapsed_seconds=time.monotonic() - started, error_type=type(error).__name__,
                       error=str(error)[:1000], tool_calls=failed_tools)
        raise
    value = dict(response)
    declared = journal.ledger_ids(value)
    tools = []
    available = set(supplied_evidence)
    for item in (*prefetched_tools, *getattr(active, "last_tool_calls", ())):
        if not isinstance(item, Mapping):
            continue
        tool = dict(item)
        rows = tool.pop("ledger_rows", [])
        if "error" not in tool and tool.get("ledger_scope"):
            returned = set(tool.get("document_ids", []))
            cited = [row for row in rows if row["id"] in declared and row["id"] in returned]
            available.update(row["id"] for row in cited)
            if cited:
                tool["ledger_evidence"] = cited
        journal.record("tool_completed" if "error" not in tool else "tool_failed", call_id=call_id, **tool)
        tool.pop("ledger_evidence", None)
        tools.append(tool)
    invocation = AgentInvocation(
        role=role, model=model, effort=effort, call_id=call_id,
        strategy_ids=tuple(str(row["strategy_id"]) for row in value.get("strategies", [])
                           if isinstance(row, Mapping) and row.get("strategy_id")),
        prompt_sha256=hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:16],
        response_sha256=sha256_json(value)[:16],
        tool_calls=tuple(tools), evidence_ids=tuple(sorted(declared & available)),
        elapsed_seconds=round(time.monotonic() - started, 6),
        prompt_characters=len(prompt),
        response_characters=len(json.dumps(value, ensure_ascii=False)),
        usage=getattr(active, "last_usage", None),
        response_model=getattr(active, "last_response_model", None),
        execution_actions=getattr(active, 'last_execution_actions', None),
    )

    journal.record("agent_completed", call_id=call_id, role=role,
                   supplied_evidence_ids=list(supplied_evidence),
                   unverified_evidence_ids=sorted(declared - available),
                   decision_summary=journal.decision_summary(value), invocation=invocation.as_dict())
    return value, invocation


def _accepts_tool_context(call: Callable[..., Any]) -> bool:
    """기존 mock Runner는 네 인자만 받는다. 실행 중 TypeError를 잡아 숨기지 않는다."""
    try:
        parameters = inspect.signature(call).parameters.values()
    except (TypeError, ValueError):
        # 서명을 못 읽는 callable은 정본 Runner 계약을 따른다고 보고 전달한다.
        return True
    return any(parameter.name == "tool_context" or
               parameter.kind == inspect.Parameter.VAR_KEYWORD for parameter in parameters)


def _normalise_tool_context(context: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    """기존 가격 경로 access manifest 호출도 새 복수 tool 형식으로 읽는다."""
    if context.get("schema") == price_path.ACCESS_SCHEMA:
        return {"price_path": context}
    out: dict[str, Mapping[str, Any]] = {}
    for name in ("price_path", "loss_ledger", "research"):
        value = context.get(name)
        if isinstance(value, Mapping):
            out[name] = value
    if not out:
        raise ValueError("Agent tool context에 읽기 전용 access manifest가 없다")
    return out


def _mcp_args(name: str, script: Path, access_path: Path, call_log: Path) -> tuple[str, ...]:
    """이 호출에만 읽기 전용 연구 MCP를 붙인다. 사용자 전역 설정은 건드리지 않는다."""
    command = json.dumps(str(Path(__import__("sys").executable)))
    arguments = json.dumps([str(script), "--access-manifest", str(Path(access_path)),
                            "--call-log", str(Path(call_log))])
    return (
        "-c", f"mcp_servers.discovery_{name}.command={command}",
        "-c", f"mcp_servers.discovery_{name}.args={arguments}",
        "-c", f'mcp_servers.discovery_{name}.default_tools_approval_mode="writes"',
    )


def _read_tool_calls(call_logs: Mapping[str, Path]) -> tuple[dict[str, Any], ...]:
    """이번 Agent 호출이 실제 MCP를 사용했는지 artifact에 남긴다."""
    records: list[dict[str, Any]] = []
    for server, path in call_logs.items():
        if not path.is_file():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                value = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(value, Mapping):
                records.append({"server": str(server), **dict(value)})
    return tuple(records)
