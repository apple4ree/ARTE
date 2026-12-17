"""실행 trajectory와 사람이 읽는 작업일지. 공개된 판단 요약만 기록한다."""
from contextvars import ContextVar
from contextlib import contextmanager
from datetime import datetime, timezone
from functools import wraps
import inspect
import json
import os
import re
from pathlib import Path
import uuid
import fcntl

_destination = ContextVar('agent_journal', default=None)
_attempt = ContextVar('agent_attempt', default=None)


def destination():
    return _destination.get() or Path(os.environ.get('FRAMEWORK_JOURNAL_DIR', str(Path.home() / '.cache/tick-finance/agent-journal')))


@contextmanager
def scope(path):
    token = _destination.set(Path(path))
    try:
        yield
    finally:
        _destination.reset(token)


def record(event, **data):
    root = destination()
    root.mkdir(parents=True, exist_ok=True)
    value = {'id': uuid.uuid4().hex, 'at': datetime.now(timezone.utc).isoformat(), 'event': event, 'attempt_id': _attempt.get(), **data}
    # 여러 프로세스의 JSONL/Markdown 순서가 같도록 함께 잠근다.
    with (root / '.journal.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with (root / 'trajectory.jsonl').open('a+b') as handle:
            handle.seek(0, os.SEEK_END)
            if handle.tell():
                handle.seek(-1, os.SEEK_END)
                if handle.read(1) != b'\n':
                    handle.write(b'\n')
                    value['previous_tail_unterminated'] = True
            handle.write((json.dumps(value, ensure_ascii=False, default=str) + '\n').encode('utf-8'))
            handle.flush()
            os.fsync(handle.fileno())
        with (root / 'work_log.md').open('a', encoding='utf-8') as handle:
            names = {"run_started": "실행 시작", "run_completed": "실행 완료", "run_failed": "실행 실패",
                     "agent_started": "Agent 작업 시작", "agent_completed": "Agent 작업 완료", "agent_failed": "Agent 작업 실패",
                     "tool_completed": "도구 사용", "tool_failed": "도구 실패", "stage": "진행 단계",
                     "retrieval_completed": "관련 실험 조회", "refinement_completed": "정제 판단",
                     "refinement_round_cleanup": "정제 라운드 장부 정리",
                     "refinement_selection": "다음 정제 전략 선택", "checkpoint_reused": "저장된 작업 재사용"}
            handle.write(f"\n### {value['at']} · {names.get(event, event)}\n\n")
            handle.write(f"기록 ID: `{value['id']}`\n\n")
            display = {key: item for key, item in data.items() if key != "invocation"}
            if value.get('previous_tail_unterminated'):
                display['previous_tail_unterminated'] = True
            if "invocation" in data:
                display.update({key: data["invocation"].get(key) for key in ("elapsed_seconds", "usage")})
            labels = {"role": "작업", "model": "모델", "state": "결과", "decision_summary": "판단 요약",
                      "document_ids": "참고 자료", "tool": "사용 도구", "arguments": "조회 조건",
                      "elapsed_seconds": "소요 시간(초)", "usage": "토큰 사용량", "error": "오류",
                      "removed_files": "정리한 파일 수", "removed_bytes": "정리한 파일 크기(바이트)",
                      "query": "검색어", "call_id": "연결된 호출", "attempt": "실행 시도"}
            for key, item in display.items():
                text = item if isinstance(item, str) else json.dumps(item, ensure_ascii=False, default=str)
                handle.write(f"- {labels.get(key, key)}: {str(text).replace(chr(10), ' ')[:2000]}\n")
    from framework.research_graph import ingest
    ingest(root, value)
    return value['id']


def ledger_ids(output):
    """거래 ID는 개별 응답 또는 개별 제안 안에서만 추출한다."""
    text = json.dumps(output, ensure_ascii=False)
    return set(re.findall(r'\b(?:decision|group|fill):[A-Za-z0-9_:-]+', text))


def decision_summary(output):
    # 프롬프트·내부 사고 원문은 기록하지 않는다. 최종 응답에 공개된 짧은 설명만 사용한다.
    keys = ('decision_summary', 'state', 'title', 'observation', 'loss_mechanism', 'rival_explanation', 'prediction',
            'hypothesis', 'mechanism', 'rationale', 'reason', 'evidence_features')
    result = {key: str(output[key])[:600] for key in keys if output.get(key) is not None}
    if output.get('evidence_ids'):
        result['evidence_ids'] = sorted(ledger_ids(output['evidence_ids']))
    for key in ('strategies', 'proposals'):
        if isinstance(output.get(key), list):
            result[key] = [decision_summary(row) for row in output[key] if isinstance(row, dict)]
    return result


def record_run(function):
    signature = inspect.signature(function)
    @wraps(function)
    def wrapped(*args, **kwargs):
        bound = signature.bind(*args, **kwargs)
        if bound.arguments.get('inspect_only', False):
            return function(*args, **kwargs)
        output = Path(bound.arguments['output'])
        with scope(output):
            attempt = uuid.uuid4().hex
            attempt_token = _attempt.set(attempt)
            record('run_started', operation=function.__name__, attempt=attempt)
            try:
                result = function(*args, **kwargs)
            except BaseException as error:
                record('run_failed', attempt=attempt, error_type=type(error).__name__, error=str(error)[:1000])
                raise
            else:
                record('run_completed', attempt=attempt, state=result.get('state') if isinstance(result, dict) else None)
                return result
            finally:
                from framework.research_graph import export
                try:
                    export(output)
                finally:
                    _attempt.reset(attempt_token)
    return wrapped


def artifact_saved(path, artifact=None):
    from framework.config import sha256_file
    path = Path(path).resolve()
    try:
        relative = str(path.relative_to(destination().resolve()))
    except ValueError:
        relative = str(path)
    record('artifact_saved', path=relative, sha256=sha256_file(path),
           artifact_id=(artifact or {}).get('artifact_id'), kind=(artifact or {}).get('kind'),
           parents=(artifact or {}).get('parents'),
           stage=Path(relative).parts[0])
