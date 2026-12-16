import json
import sqlite3

import pytest

from framework.workspace import backtests as jobs
from framework.workspace import journal, worker


BODY = '/arte backtest\n' + json.dumps(dict(run='baseline', strategy='BL_ALWAYS', symbols=['000020'],
    dates=['20260316'], request_id='6a37f541-c10d-47a4-93ba-f1ac9822ca42'))


@pytest.mark.parametrize('field,value', [('dates',['20260231']),('symbols','005930'),('run','../escape'),
                                           ('strategy','/root'),('symbols',[]),('request_id',2)])
def test_invalid_request(field, value):
    spec = json.loads(BODY.splitlines()[1])
    spec[field] = value
    with pytest.raises(ValueError):
        jobs.parse('/arte backtest\n' + json.dumps(spec))


def test_poll_recovers_post_and_deduplicates(monkeypatch, tmp_path):
    issues = [dict(id=f'I{i}',number=i,title='백테스트',url=f'https://github.com/o/r/issues/{i}',
                   author={'login':'writer'},lastEditedAt=None,body=BODY) for i in (1,2)]
    db = sqlite3.connect(':memory:')
    comments = {1:[], 2:[]}
    runs = []
    def api(path, payload=None):
        if path == 'user':
            return {'login':'server'}
        if path.endswith('/permission'):
            return {'permission':'write'}
        n = int(path.split('/issues/')[1].split('/')[0])
        if '/comments?' in path:
            return comments[n]
        if path.endswith('/labels'):
            return []
        return {'state':'open', 'labels':[{'name':'arte-backtest'}], 'body':BODY}
    def post(n, text):
        url = issues[n-1]['url'] + '#issuecomment-' + str(len(comments[n])+1)
        comments[n].append(dict(body=text, user={'login':'server'},html_url=url))
        if n == 1 and 'arte-result:' in text:
            raise TimeoutError
        return url
    def execute(spec, output):
        runs.append(output)
        return {'state':'BACKTEST_COMPLETE','metrics':{'fills':4,'portfolio':{'state':'INCOMPLETE','net_pnl_krw':100}}}
    monkeypatch.setattr(jobs,'connection',lambda *_: iter(issues))
    monkeypatch.setattr(jobs,'gh',api)
    monkeypatch.setattr(jobs,'post',post)
    monkeypatch.setattr(jobs,'execute',execute)
    monkeypatch.setattr(jobs,'ROOT',tmp_path)
    with pytest.raises(TimeoutError):
        jobs.poll(db)
    jobs.poll(db)
    jobs.poll(db)
    assert len(runs) == 1 and len(comments[1]) == 2
    assert '확정 계좌 순손익 미집계' in comments[1][-1]['body']
    assert '기존 실행 · #1' in comments[2][-1]['body']
    assert db.execute("SELECT count(*) FROM backtests WHERE phase='done'").fetchone()[0] == 2


def test_automatic_history_uses_verified_matching_comment_and_removes_stale_index():
    db = sqlite3.connect(':memory:')
    journal.create_index(db)
    issue = dict(id='I1',number=1,title='거래 장부 정리',body='요청',url='/1',
                 labels={'nodes':[{'name':'arte-journal'}]},author={'login':'writer'})
    first = dict(id='C1',body='### 작업 일지\n#### 5. 추적 요약\n라운드 거래 장부 압축',url='/1#1',
                 author={'login':'writer'},editor=None,lastEditedAt=None)
    journal.index_thread(db,issue,[first],'server',worker.COMMAND)
    hits = journal.related_journals(db,5,'라운드 장부를 압축해줘')
    assert hits == {1:'/1#1'}
    assert not journal.related_journals(db,5,'모바일')
    allowed = True
    def api(path,payload=None):
        if '/dependencies/' in path:
            return []
        if path.endswith('/permission'):
            return {'permission':'write' if allowed else 'read'}
        n = payload['variables']['number']
        return {'data':{'repository':{'issue':{'comments':{'nodes':[first] if n==1 else [],
            'pageInfo':{'hasPreviousPage':False}}}}}}
    history = journal.prior_journals(api,'o/r',5,'','server',hits)
    assert [(x['일지 원문'],x['연결 방식']) for x in history] == [('/1#1','관련 일지 자동 검색')]
    allowed = False
    assert not journal.prior_journals(api,'o/r',5,'','server',hits)
    journal.index_thread(db,issue,[],'server',worker.COMMAND)
    assert not journal.related_journals(db,5,'거래 장부')
