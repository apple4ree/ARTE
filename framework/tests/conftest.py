"""반복 테스트의 모의 Agent 기록을 실제 개별 호출 기록과 분리한다."""
import pytest


@pytest.fixture(autouse=True)
def isolate_agent_journal(tmp_path, monkeypatch):
    monkeypatch.setenv('FRAMEWORK_JOURNAL_DIR', str(tmp_path / 'agent_journal'))
