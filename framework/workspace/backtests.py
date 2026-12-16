"""GitHub 요청 한 건을 동결 전략의 로컬 틱 재생으로 연결한다."""
from datetime import date
import fcntl
import json
import re
import sqlite3
from uuid import UUID

from .journal import TEMPLATE
from .worker import API, ROOT, SEGMENT, STATE, connection, gh, post
from ..config import TICK_ROOT, now_utc, write_json
from ..contracts.artifacts import read_artifact

QUEUE = """query($after:String){repository(owner:"apple4ree",name:"ARTE"){
issues(first:50,after:$after,states:OPEN,labels:["arte-backtest"],orderBy:{field:CREATED_AT,direction:ASC}){
pageInfo{endCursor hasNextPage} nodes{number id title body author{login} lastEditedAt url}}}}"""


def parse(body):
    command, _, raw = body.strip().partition("\n")
    if command.strip() != "/arte backtest":
        raise ValueError("첫 줄에 /arte backtest, 다음 줄에 JSON 입력이 필요합니다.")
    spec = json.loads(raw)
    required = {"run", "strategy", "symbols", "dates"}
    if not isinstance(spec, dict) or not required <= spec.keys() <= required | {"request_id"}:
        raise ValueError("입력 필드: run, strategy, symbols, dates, 선택 사항 request_id")
    if not all(isinstance(spec[k], str) and len(spec[k]) <= 220 and re.fullmatch(pattern, spec[k])
               for k, pattern in [('run', rf'{SEGMENT}(?:/{SEGMENT})*'), ('strategy', SEGMENT)]):
        raise ValueError("실행 또는 전략 ID 형식 오류")
    for k, pattern in [('symbols', r'[0-9]{6}'), ('dates', r'[0-9]{8}')]:
        values = spec[k]
        if not isinstance(values, list) or not values or not all(isinstance(v, str) and re.fullmatch(pattern, v) for v in values):
            raise ValueError(f"{k} 목록 형식 오류")
        spec[k] = sorted(set(values))
    for d in spec['dates']:
        date(int(d[:4]), int(d[4:6]), int(d[6:]))
    if 'request_id' in spec:
        if not isinstance(spec['request_id'], str):
            raise ValueError("request_id는 UUID 문자열이어야 합니다.")
        spec['request_id'] = str(UUID(spec['request_id']))
    return spec


def execute(spec, output, root=ROOT, ticks=TICK_ROOT):
    from ..baselines import always_enter
    from ..data import find_parquet
    from ..workflows.free_research import _frozen_strategy, replay_variant
    from ..execution.canonical import portfolio_profile
    if spec['run'] == 'baseline':
        strategy = always_enter()
        if spec['strategy'] != strategy['strategy_id']:
            raise ValueError("baseline의 고정 비교군은 BL_ALWAYS입니다.")
        frozen = _frozen_strategy(strategy, {}, portfolio_profile())
    else:
        source = (root / spec['run'] / '04_frozen_strategies.json').resolve()
        if not source.is_relative_to(root.resolve()) or not source.is_file():
            raise ValueError("동결 전략 파일이 없습니다. NAS 보관 실행은 해당 파일을 서버에 복원해야 합니다.")
        units = read_artifact(source, kind='frozen_strategy_set')['payload']['units']
        if spec['strategy'] not in units:
            raise ValueError("해당 실행에 지정한 동결 전략이 없습니다.")
        frozen = units[spec['strategy']]
    for day in spec['dates']:
        for symbol in spec['symbols']:
            find_parquet(symbol, day, ticks)
            if frozen.get('symbols_by_date') is not None and symbol not in frozen['symbols_by_date'].get(day, []):
                raise ValueError(f"동결 전략의 종목 범위 밖입니다: {day}/{symbol}")
    return replay_variant(frozen, spec['symbols'], spec['dates'], output, 1, ticks, save_equity=False)


def find_comment(issue, kind, actor):
    marker = f"<!-- arte-{kind}:{issue['id']} -->\n"
    endpoint = f"{API}/issues/{issue['number']}/comments"
    page = 1
    while True:
        rows = gh(f"{endpoint}?per_page=100&page={page}")
        for row in rows:
            if row['user']['login'] == actor and row['body'].startswith(marker):
                return row['html_url']
        if len(rows) < 100:
            return None
        page += 1


def comment_once(issue, kind, body, actor):
    existing = find_comment(issue, kind, actor)
    if existing:
        return existing
    return post(issue['number'], f"<!-- arte-{kind}:{issue['id']} -->\n{body}")


def result_text(result):
    if result.get('state') != 'BACKTEST_COMPLETE':
        raise ValueError(str(result.get('errors') or result.get('state') or '코어 결과 없음')[:800])
    metrics = result['metrics']
    portfolio = metrics.get('portfolio') or {}
    account_state = portfolio.get('state') or '미기록'
    if account_state != 'COMPLETE' or not portfolio.get('accounting_identity_ok'):
        pnl = "확정 계좌 순손익 미집계"
    elif portfolio.get('net_pnl_krw') is not None:
        pnl = f"계좌 순손익 {portfolio['net_pnl_krw']:,.0f}원"
    else:
        pnl = "계좌 순손익 미집계"
    return f"코어 재생 완료 · 체결 {metrics.get('fills', '미기록')}건 · {pnl} · 계좌 상태 {account_state}"


def poll(db):
    db.execute("""CREATE TABLE IF NOT EXISTS backtests (
        number INTEGER PRIMARY KEY, author TEXT, request_id TEXT, spec TEXT,
        issue TEXT NOT NULL, phase TEXT NOT NULL, report TEXT, UNIQUE(author,request_id))""")
    pending = db.execute("SELECT issue,phase,report,spec FROM backtests WHERE phase!='done' ORDER BY number LIMIT 1").fetchone()
    if pending:
        raw, phase, report, spec_raw = pending
        issue = json.loads(raw)
    else:
        for issue in connection(QUEUE, ['issues']):
            n = issue['number']
            if db.execute("SELECT 1 FROM backtests WHERE number=?", (n,)).fetchone() or not issue['author']:
                continue
            author = issue['author']['login']
            if gh(f"{API}/collaborators/{author}/permission")['permission'] not in {'admin','maintain','write'}:
                continue
            spec_raw = report = request_id = None
            phase = 'claimed'
            try:
                if issue['lastEditedAt']:
                    raise ValueError('편집된 본문입니다. 확인한 최종 조건으로 새 Issue를 접수해 주세요.')
                spec = parse(issue['body'])
                request_id = spec.pop('request_id', None)
                spec_raw = json.dumps(spec, sort_keys=True)
                previous = db.execute('SELECT number,spec FROM backtests WHERE author=? AND request_id=?',
                                      (author, request_id)).fetchone()
                if previous:
                    reason = '같은 요청 ID의 기존 실행' if previous[1] == spec_raw else '요청 ID와 실행 조건 충돌'
                    raise ValueError(f"{reason} · #{previous[0]}")
            except ValueError as error:
                phase, report, request_id = 'failed', str(error), None
            # 서버 교체로 SQLite가 비어 있어도 GitHub에서 인수한 실행을 재생하지 않는다.
            actor = gh('user')['login']
            if find_comment(issue, 'result', actor):
                phase = 'published'
            elif find_comment(issue, 'claim', actor):
                phase, report = 'failed', '이전 인수 기록이 있으나 로컬 상태가 없습니다. 기존 실행을 확인해 주세요.'
            with db:
                db.execute('INSERT INTO backtests VALUES (?,?,?,?,?,?,?)',
                           (n,author,request_id,spec_raw,json.dumps(issue),phase,report))
            break
        else:
            return
    n = issue['number']
    author = issue['author']['login']
    actor = gh('user')['login']
    output = ROOT / f'issue-backtest-{n}'
    if phase == 'published':
        gh(f'{API}/issues/{n}/labels', payload={'labels': ['arte-journal']})
        with db:
            db.execute("UPDATE backtests SET phase='done' WHERE number=?", (n,))
        return
    if phase == 'claimed':
        claim = comment_once(issue, 'claim', f"### ARTE 서버 인수\n\n백테스트 조건 확인 · 실행 ID `{output.name}`", actor)
        current = gh(f'{API}/issues/{n}')
        permitted = gh(f'{API}/collaborators/{author}/permission')['permission'] in {'admin','maintain','write'}
        if (current['state'] != 'open' or current['body'] != issue['body'] or not permitted
                or 'arte-backtest' not in {v['name'] for v in current['labels']} or output.exists()):
            phase, report = 'failed', '접수 상태·권한·원문이 변경됐거나 실행 경로가 이미 존재합니다.'
        else:
            with db:
                db.execute("UPDATE backtests SET phase='running' WHERE number=?", (n,))
            try:
                output.mkdir(parents=True)
                write_json(output / 'request.json', dict(issue=issue['url'], claim=claim, conditions=json.loads(spec_raw)))
                report = result_text(execute(json.loads(spec_raw), output))
                phase = 'success'
            except Exception as error:
                phase, report = 'failed', f"{type(error).__name__} · {str(error)[:800]}"
    elif phase == 'running':
        # 종료된 코어 산출물이 있으면 회신만 복구한다. 중간에 끊긴 실행은 다시 시작하지 않는다.
        try:
            report = result_text(json.loads((output/'summary.json').read_text()))
            phase = 'success'
        except (ValueError, OSError, KeyError):
            phase, report = 'failed', '재시작 시 완료된 재생 요약을 확인하지 못했습니다. 부분 산출물을 보존했습니다.'
    with db:
        db.execute('UPDATE backtests SET phase=?,report=? WHERE number=?',(phase, report, n))
    ok = phase == 'success'
    heading = '백테스트 완료' if ok else '백테스트 확인 필요'
    origin = issue['url']
    artifact = f"framework/Experiments/{output.name}"
    text = TEMPLATE.substitute(date=now_utc()[:10],task=issue['title'],origin=origin,tags='백테스트',
        actors=f'{author} / ARTE 서버',summary=report,category='동결 전략 재생',progress=heading,
        output=report,references=f"- [요청 원문]({origin})" + (f"\n- 서버 결과 · `{artifact}/summary.json`" if ok else ''),
        symptom='없음' if ok else heading,cause='해당 없음' if ok else report,action=heading,
        followup='결과 확인' if ok else '요청 조건과 입력 파일 확인',tools='ARTE, GitHub CLI',
        skills='미사용',agents='서버 백테스트 작업자 1개',prompt=f'[제출 조건]({origin})',mcp='서버 실행에서 미사용',
        libraries='Python, SQLite',gap='원본 시세와 동결 전략은 서버에서 읽음',improvement='미평가',
        decision='제출 조건으로 기존 코어를 호출하고 완료 상태를 확인',trace=f'{origin} → {heading} → {report}')
    comment_once(issue, 'result', f'### ARTE 서버 회신\n\n{heading}\n\n{text}', actor)
    gh(f'{API}/issues/{n}/labels',payload={'labels':['arte-journal']})
    with db:
        db.execute("UPDATE backtests SET phase='done' WHERE number=?",(n,))


def main():
    STATE.mkdir(parents=True, exist_ok=True)
    with (STATE/'backtest.lock').open('a') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        with sqlite3.connect(STATE/'worker.sqlite',timeout=30) as db:
            poll(db)


if __name__ == '__main__':
    main()
