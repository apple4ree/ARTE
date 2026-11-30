from __future__ import annotations

import hashlib
import inspect
import json
import os
import time
from dataclasses import asdict, dataclass
from typing import Any, Callable, Mapping, Protocol, Sequence

from openai import OpenAI, APIError, APITimeoutError

from ..config import sha256_json
from . import loss_ledger, price_path


MODEL = "gpt-5.6-luna"
REASONING_EFFORT = "medium"


AGENT_TIMEOUT_SECONDS = 900



TEST_STAGE_MARKERS = ("06_final", "07_oos2")


class LeakedTestArtifact(RuntimeError):
    pass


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
    
    for text in _walk_strings(value):
        if "/" not in text and "\\" not in text:
            continue
        parts = set(text.replace("\\", "/").split("/"))
        hit = parts & set(TEST_STAGE_MARKERS)
        if hit:
            raise LeakedTestArtifact(
                f"{where} contains a Test artifact path: {sorted(hit)} · {text[:200]}")


class AgentCallError(RuntimeError):
    

    def __init__(self, message: str, *, code: str, model: str, effort: str,
                 timeout_seconds: int | None = None, stdout_tail: str = "",
                 stderr_tail: str = "", response_present: bool = False):
        super().__init__(message)
        self.code = code
        self.model = model
        self.effort = effort
        self.timeout_seconds = timeout_seconds
        self.stdout_tail = stdout_tail
        self.stderr_tail = stderr_tail
        self.response_present = response_present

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
        }


def _tail(value: str | bytes | None, limit: int = 500) -> str:
    if value is None:
        return ""
    if isinstance(value, bytes):
        value = value.decode("utf-8", errors="replace")
    return value[-limit:]


def run_agent(prompt: str, *, model: str = MODEL, effort: str = REASONING_EFFORT,
              timeout_seconds: int = AGENT_TIMEOUT_SECONDS) -> dict[str, Any]:
    return APIAgentRunner(timeout_seconds=timeout_seconds).run(
        role="agent", prompt=prompt, model=model, effort=effort)


def parse_payload(text: str) -> dict[str, Any]:
    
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
        raise ValueError(f"Cannot find a JSON object: {text[:200]!r}")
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

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


class APIAgentRunner:
    def __init__(self, *, timeout_seconds: int | None = None,
                 tool_timeout_seconds: int | None = None):
        self.timeout_seconds = timeout_seconds
        self.tool_timeout_seconds = tool_timeout_seconds

    def run(self, *, role: str, prompt: str, model: str, effort: str,
            tool_context: Mapping[str, Any] | None = None) -> Mapping[str, Any]:
        self.last_tool_calls: tuple[dict[str, Any], ...] = ()
        assert_no_test_artifact(prompt, where=f"{role} prompt")
        if tool_context is not None:
            assert_no_test_artifact(tool_context, where=f"{role} tools")
        key = os.environ.get("OPENAI_API_KEY", "").strip()
        if not key:
            raise AgentCallError("OPENAI_API_KEY is not set", code="MISSING_API_KEY",
                                 model=model, effort=effort)
        budget = int((self.tool_timeout_seconds if tool_context else None)
                     or self.timeout_seconds or AGENT_TIMEOUT_SECONDS)
        deadline = time.monotonic() + budget
        tools, handlers = _api_tools(tool_context) if tool_context else ([], {})
        history: list[Any] = [{"role": "user", "content": prompt}]
        calls: list[dict[str, Any]] = []
        with OpenAI(api_key=key, max_retries=0, timeout=budget) as client:
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise AgentCallError("Agent API call timed out", code="TIMEOUT",
                                         model=model, effort=effort, timeout_seconds=budget)
                try:
                    response = client.with_options(timeout=remaining).responses.create(
                        model=model, input=history, tools=tools,
                        instructions="Return a single JSON object as the final response.",
                        reasoning={"effort": effort}, store=False,
                        include=["reasoning.encrypted_content"],
                        text={"format": {"type": "json_object"}})
                except APITimeoutError:
                    raise AgentCallError("Agent API call timed out", code="TIMEOUT",
                                         model=model, effort=effort, timeout_seconds=budget) from None
                except APIError as error:
                    status = getattr(error, "status_code", None)
                    raise AgentCallError(f"OpenAI API request failed (HTTP {status})",
                                         code="API_REQUEST_FAILED", model=model, effort=effort) from None
                if response.status != "completed":
                    raise AgentCallError("OpenAI API response did not complete",
                                         code="INCOMPLETE_RESPONSE", model=model, effort=effort)
                history.extend(response.output)
                tool_calls = [item for item in response.output if item.type == "function_call"]
                if not tool_calls:
                    try:
                        return parse_payload(response.output_text)
                    except (ValueError, json.JSONDecodeError):
                        raise AgentCallError("OpenAI API response is not a JSON object",
                                             code="INVALID_RESPONSE", model=model, effort=effort,
                                             response_present=True) from None
                for call in tool_calls:
                    try:
                        if call.name not in handlers:
                            raise ValueError("Tool is not available in this Discovery context")
                        arguments = json.loads(call.arguments)
                        if not isinstance(arguments, dict):
                            raise ValueError("Tool arguments must be an object")
                        arguments = {name: value for name, value in arguments.items() if value is not None}
                        namespace, function, access = handlers[call.name]
                        value = function(access, **arguments)
                        calls.append({"server": namespace, "tool": call.name, "arguments": arguments})
                        self.last_tool_calls = tuple(calls)
                    except (ValueError, TypeError, KeyError):
                        value = {"error": "Tool call rejected: use an available tool and an allowed Discovery case"}
                    history.append({"type": "function_call_output", "call_id": call.call_id,
                                    "output": json.dumps(value, ensure_ascii=False)})


def invoke(runner: Runner | Callable[[str], Mapping[str, Any]] | None, *, role: str,
           prompt: str, model: str, effort: str,
           tool_context: Mapping[str, Any] | None = None) -> tuple[dict[str, Any], AgentInvocation]:

    assert_no_test_artifact(prompt, where=f"{role} prompt")
    if tool_context is not None:
        assert_no_test_artifact(tool_context, where=f"{role} tool access permissions")
    active = runner or APIAgentRunner()
    if hasattr(active, "run"):
        arguments = {"role": role, "prompt": prompt, "model": model, "effort": effort}
        if tool_context is not None and _accepts_tool_context(getattr(active, "run")):
            arguments["tool_context"] = tool_context
        response = getattr(active, "run")(**arguments)
    else:
        response = active(prompt)
    if not isinstance(response, Mapping):
        raise TypeError(f"{role} Agent response must be a JSON object")
    value = dict(response)
    return value, AgentInvocation(
        role=role, model=model, effort=effort,
        prompt_sha256=hashlib.sha256(prompt.encode("utf-8")).hexdigest()[:16],
        response_sha256=sha256_json(value)[:16],
        tool_calls=tuple(dict(item) for item in getattr(active, "last_tool_calls", ())
                         if isinstance(item, Mapping)),
    )


def _accepts_tool_context(call: Callable[..., Any]) -> bool:
    
    try:
        parameters = inspect.signature(call).parameters.values()
    except (TypeError, ValueError):

        return True
    return any(parameter.name == "tool_context" or
               parameter.kind == inspect.Parameter.VAR_KEYWORD for parameter in parameters)


def _normalise_tool_context(context: Mapping[str, Any]) -> dict[str, Mapping[str, Any]]:
    
    if context.get("schema") == price_path.ACCESS_SCHEMA:
        return {"price_path": context}
    out: dict[str, Mapping[str, Any]] = {}
    for name in ("price_path", "loss_ledger"):
        value = context.get(name)
        if isinstance(value, Mapping):
            out[name] = value
    if not out:
        raise ValueError("Agent tool context requires a read-only access manifest")
    return out


def _api_tools(context: Mapping[str, Any]):
    accesses = _normalise_tool_context(context)
    definitions: list[dict[str, Any]] = []
    handlers: dict[str, Any] = {}
    for namespace, access in accesses.items():
        module = price_path if namespace == "price_path" else loss_ledger
        if access.get("schema") != module.ACCESS_SCHEMA:
            raise ValueError("Discovery tool access manifest has the wrong schema")
        for tool in module.TOOLS:
            name = tool["name"]
            definitions.append({"type": "function", "name": name,
                                "description": tool["description"],
                                "parameters": tool["inputSchema"], "strict": False})
            handlers[name] = (namespace, getattr(module, name), access)
    return definitions, handlers
