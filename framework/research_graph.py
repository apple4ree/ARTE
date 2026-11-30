"""실행·작업·전략·자료를 연결하는 로컬 관계 저장소. 원본 산출물은 복사하지 않는다."""
from __future__ import annotations
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import sqlite3

SCHEMA = 'research_graph.v1'


def run_id(root):
    return 'run:' + hashlib.sha256(str(Path(root).resolve()).encode()).hexdigest()[:24]


def connect(root):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(root / 'research_graph.sqlite', timeout=30)
    db.executescript('''CREATE TABLE IF NOT EXISTS nodes(id TEXT PRIMARY KEY, kind TEXT NOT NULL, data TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS edges(source TEXT, relation TEXT, target TEXT, evidence TEXT,
    PRIMARY KEY(source,relation,target,evidence));
    CREATE INDEX IF NOT EXISTS edges_target ON edges(target);
    CREATE TABLE IF NOT EXISTS ingested(id TEXT PRIMARY KEY);''')
    return db


def ingest(root, event):
    with connect(root) as db:
        if db.execute('SELECT 1 FROM ingested WHERE id=?', (event['id'],)).fetchone():
            return
        # 동일 이벤트의 live 기록과 재생이 겹쳐도 한 트랜잭션만 처리한다.
        if db.execute('INSERT OR IGNORE INTO ingested VALUES(?)', (event['id'],)).rowcount == 0:
            return
        def node(identity, kind, data=None):
            existing = db.execute('SELECT data FROM nodes WHERE id=?', (identity,)).fetchone()
            data = {**(json.loads(existing[0]) if existing else {}), **(data or {})}
            db.execute('INSERT INTO nodes VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data',
                       (identity, kind, json.dumps(data or {}, ensure_ascii=False, default=str)))
        def edge(source, relation, target):
            db.execute('INSERT OR IGNORE INTO edges VALUES(?,?,?,?)', (source, relation, target, event['id']))
        rid = run_id(root)
        node(rid, 'run', {'path': str(Path(root).resolve())})
        eid = 'event:' + event['id']
        node(eid, 'event', event)
        edge(rid, 'has_event', eid)
        if event.get('attempt_id'):
            aid = 'attempt:' + event['attempt_id']
            # Do not overwrite the start event's metadata when linking later events.
            db.execute('INSERT OR IGNORE INTO nodes VALUES(?,?,?)', (aid, 'attempt', '{}'))
            edge(rid, 'has_attempt', aid)
            edge(aid, 'has_event', eid)
        call = event.get('call_id') or (event['id'] if event['event'] == 'agent_started' else None)
        if call:
            cid = 'call:' + call
            db.execute('INSERT OR IGNORE INTO nodes VALUES(?,?,?)', (cid, 'agent_call', '{}'))
            edge(rid, 'has_call', cid)
            edge(cid, 'has_event', eid)
            for document in event.get('document_ids', []):
                did = rid + ':document:' + document
                node(did, 'document', {'document_id': document})
                edge(cid, 'retrieved', did)
                if document.startswith('feature:'):
                    node(document, 'feature', {'name': document.split(':',1)[1]})
                    edge(did, 'describes', document)
        if event['event'] == 'artifact_saved':
            artifact = rid + ':artifact:' + event['path']
            node(artifact, 'artifact', {k: event.get(k) for k in ('path', 'sha256', 'artifact_id', 'kind', 'stage')})
            edge(eid, 'produced', artifact)
            edge(rid, 'has_artifact', artifact)
            if event.get('artifact_id'):
                alias = 'artifact_id:' + event['artifact_id']
                node(alias, 'artifact_identity', {'artifact_id': event['artifact_id']})
                edge(alias, 'identifies', artifact)
                for name, parent_id in (event.get('parents') or {}).items():
                    parent = 'artifact_id:' + parent_id
                    node(parent, 'artifact_identity', {'artifact_id': parent_id})
                    edge(alias, 'derived_from', parent)
        if event['event'] in ('strategy_recorded', 'evaluation_recorded'):
            strategy = rid + ':strategy:' + event['strategy_id']
            node(strategy, 'strategy', event.get('strategy') or {'strategy_id': event['strategy_id']})
            edge(rid, 'has_strategy', strategy)
            edge(eid, 'describes', strategy)
            if event.get('parent_strategy_id'):
                parent = rid + ':strategy:' + event['parent_strategy_id']
                db.execute('INSERT OR IGNORE INTO nodes VALUES(?,?,?)', (parent, 'strategy', '{}'))
                edge(strategy, 'refined_from', parent)
            for feature in event.get('features', []):
                fid = 'feature:' + feature
                node(fid, 'feature', {'name': feature})
                edge(strategy, 'uses_feature', fid)
            if event.get('call_ids'):
                for identity in event['call_ids']:
                    cid = 'call:' + identity
                    db.execute('INSERT OR IGNORE INTO nodes VALUES(?,?,?)', (cid, 'agent_call', '{}'))
                    edge(cid, 'produced', strategy)
            if event['event'] == 'evaluation_recorded':
                vid = rid + ':evaluation:' + event['stage'] + ':' + event['strategy_id']
                node(vid, 'evaluation', {k: event.get(k) for k in ('stage', 'metrics', 'state', 'summary_path')})
                edge(strategy, 'evaluated_by', vid)
                edge(eid, 'produced', vid)
                if event.get('summary_path'):
                    path = Path(event['summary_path'])
                    if not path.is_absolute():
                        path = Path(root) / path
                    try:
                        relative = str(path.resolve().relative_to(Path(root).resolve()))
                    except ValueError:
                        relative = str(path)
                    fid = rid + ':artifact:' + relative
                    node(fid, 'artifact', {'path': relative, 'reference_only': not path.is_file()})
                    edge(vid, 'backed_by', fid)
        episode = event.get('book_episode')
        if episode:
            identity = 'book_episode:' + episode['episode_id'] + ':' + (episode.get('source', {}).get('observation_sha256') or 'unknown')[:12]
            node(identity, 'book_episode', {k: episode.get(k) for k in ('episode_id', 'symbol', 'date', 'anchor_tick', 'source', 'boundary', 'descriptors')})
            source = episode.get('source') or {}
            if source.get('path'):
                sid = 'raw_data:' + hashlib.sha256(json.dumps({k: source.get(k) for k in ('path','size','mtime_ns')}, sort_keys=True).encode()).hexdigest()[:24]
                node(sid, 'raw_data', {k: source.get(k) for k in ('path','size','mtime_ns')})
                edge(identity, 'observed_from', sid)
            if call:
                edge('call:' + call, 'observed', identity)
            if episode.get('strategy_id'):
                strategy = rid + ':strategy:' + episode['strategy_id']
                db.execute('INSERT OR IGNORE INTO nodes VALUES(?,?,?)', (strategy, 'strategy', '{}'))
                edge(strategy, 'has_observation', identity)
            previous = None
            for i, window in enumerate(episode.get('windows', [])):
                wid = identity + ':window:' + str(i)
                node(wid, 'book_window', window)
                edge(identity, 'contains', wid)
                if previous:
                    edge(previous, 'precedes', wid)
                previous = wid
        if event.get('trajectory'):
            identity = next((i for i in event.get('document_ids', []) if i.startswith('trajectory:')), None)
            if identity:
                graph = trajectory_graph(identity, event['trajectory'])
                for item in graph['nodes']:
                    node(item['id'], item['kind'], item['data'])
                for item in graph['edges']:
                    edge(item['source'], item['relation'], item['target'])
                if call:
                    edge('call:' + call, 'inspected', identity)


def query(root, node_id=None):
    with connect(root) as db:
        # live 기록 중에도 노드와 관계를 같은 읽기 snapshot에서 가져온다.
        db.execute('BEGIN')
        if node_id:
            edges = db.execute('SELECT source,relation,target,evidence FROM edges WHERE source=? OR target=? ORDER BY source,relation,target', (node_id, node_id)).fetchall()
            ids = {node_id} | {e[i] for e in edges for i in (0, 2)}
            nodes = [row for identity in sorted(ids) for row in db.execute('SELECT id,kind,data FROM nodes WHERE id=?', (identity,))]
        else:
            nodes = db.execute('SELECT id,kind,data FROM nodes ORDER BY id').fetchall()
            edges = db.execute('SELECT source,relation,target,evidence FROM edges ORDER BY source,relation,target,evidence').fetchall()
    return {'schema': SCHEMA, 'nodes': [{'id': i, 'kind': k, 'data': json.loads(d)} for i,k,d in nodes],
            'edges': [dict(zip(('source','relation','target','evidence_event'), row)) for row in edges]}


def trajectory_documents(root, *, allowed_document_ids=(), allowed_book_dates=()):
    """Agent 작업 단위의 공개 기록만 복사한다. 평가 stage·원장·내부 사고는 읽어주지 않는다."""
    from .agents.journal import decision_summary
    from .agents.runtime import assert_no_test_artifact, LeakedTestArtifact
    path = Path(root) / 'trajectory.jsonl'
    if not path.is_file():
        return []
    raw = path.read_bytes()
    calls = {}
    for line in raw.splitlines():
        try:
            event = json.loads(line)
        except (ValueError, UnicodeDecodeError):
            continue
        if not isinstance(event, dict):
            continue
        if event.get('event') == 'agent_started':
            role = str(event.get('role', ''))
            if any(word in role.casefold() for word in ('final', 'oos', 'test_evaluation')):
                continue
            calls[event['id']] = {'start': event, 'tools': [], 'terminal': None}
        elif event.get('call_id') in calls:
            call = calls[event['call_id']]
            if event.get('event') in ('tool_completed', 'tool_failed'):
                call['tools'].append(event)
            elif event.get('event') in ('agent_completed', 'agent_failed'):
                call['terminal'] = event
    docs = []
    allowed = set(allowed_document_ids)
    for call_id, call in calls.items():
        terminal = call['terminal']
        if terminal is None:
            continue  # 미완료 작업은 다음 Agent의 완료 사례가 아니다.
        tools = call['tools'] or terminal.get('tool_calls', [])
        steps = []
        for i, tool in enumerate(tools):
            step = {key: tool[key] for key in ('tool', 'arguments', 'error', 'error_type', 'partial_errors', 'elapsed_seconds',
                    'result_count', 'allowed_book_id', 'full_trajectory_ids', 'response_elapsed_seconds', 'mcp_instance_id') if key in tool}
            if tool.get('auto_lookup'):
                step['auto_lookup'] = {key: tool['auto_lookup'][key] for key in (
                    'trigger', 'status', 'document_ids', 'matched_event_ids', 'elapsed_seconds') if key in tool['auto_lookup']}
            step['position'] = i
            step['event_id'] = tool.get('id', terminal['id'])
            step['document_ids'] = [identity for identity in tool.get('document_ids', []) if identity in allowed]
            episode = tool.get('book_episode')
            if episode and str(episode.get('date')) in set(map(str, allowed_book_dates)):
                step['book_episode'] = {key: episode[key] for key in (
                    'episode_id', 'symbol', 'date', 'anchor_tick', 'source', 'boundary',
                    'windows', 'points', 'descriptors', 'volume_semantics') if key in episode}
            steps.append(step)
        summary = decision_summary(terminal.get('decision_summary') or {})
        definition = {'run': Path(root).name, 'call_id': call_id, 'role': call['start'].get('role'),
                      'status': terminal['event'], 'steps': steps, 'decision_summary': summary,
                      'event_ids': [call_id, *[step['event_id'] for step in steps], terminal['id']],
                      'error': terminal.get('error'),
                      'source': {'path': str(path.resolve()), 'sha256': hashlib.sha256(raw).hexdigest()}}
        metadata = {key: call['start'][key] for key in ('research_access_sha256', 'tool_schema_sha256', 'tool_code_sha256') if key in call['start']}
        if metadata:
            definition['scope_metadata'] = metadata
        try:
            assert_no_test_artifact(definition, where='Trajectory 검색')
        except LeakedTestArtifact:
            continue
        identity = 'trajectory:' + run_id(root).split(':', 1)[1] + ':' + call_id
        search_record = {key: definition[key] for key in ('role', 'status', 'decision_summary', 'error')}
        search_record['steps'] = [{key: value for key, value in step.items() if key not in ('book_episode', 'auto_lookup')} for step in steps]
        text = json.dumps(search_record, ensure_ascii=False)
        doc = {'id': identity, 'kind': 'trajectory', 'text': text, 'definition': definition}
        definition['analysis'] = trajectory_analysis([doc])['cases'][0]
        docs.append(doc)
    return docs


def trajectory_analysis(documents):
    """실제 인자·오류·후속 호출로 작업 패턴을 묶는다. 추론 품질이나 성과 점수가 아니다."""
    cases = []
    patterns = {}
    for doc in documents:
        if doc.get('kind') != 'trajectory':
            continue
        row = doc['definition']
        steps = row['steps']
        seen_errors = Counter()
        error_groups = {}
        recovered, remaining = [], []
        sequence = []
        for i, step in enumerate(steps):
            state = 'error' if step.get('error') else 'partial' if step.get('partial_errors') else 'ok'
            item = str(step.get('tool')) + ':' + state
            if not sequence or sequence[-1] != item:
                sequence.append(item)
            if not step.get('error'):
                continue
            args = json.dumps(step.get('arguments'), sort_keys=True, ensure_ascii=False)
            seen_errors[(step.get('tool'), args, step['error'])] += 1
            error_groups.setdefault((step.get('tool'), step['error']), []).append(i)
            later = next((j for j in range(i+1, len(steps))
                          if steps[j].get('tool') == step.get('tool') and not steps[j].get('error')
                          and not steps[j].get('partial_errors')), None)
            if later is None:
                remaining.append(i)
            else:
                recovered.append({'failed_step': i, 'later_success_step': later,
                                  'arguments_changed': step.get('arguments') != steps[later].get('arguments')})
        repeats = sum(n-1 for n in seen_errors.values())
        repeated_errors = []
        for (tool, error), positions in error_groups.items():
            if len(positions) < 2:
                continue
            first = steps[positions[0]].get('arguments')
            first = first if isinstance(first, dict) else {}
            unchanged = {key: value for key, value in first.items()
                         if all(isinstance(steps[i].get('arguments'), dict) and steps[i]['arguments'].get(key) == value for i in positions[1:])}
            repeated_errors.append({'tool': tool, 'error': error, 'positions': positions, 'unchanged_arguments': unchanged})
        repeated_error_count = sum(len(group['positions'])-1 for group in repeated_errors)
        retrieved = sorted({identity for step in steps for identity in step.get('document_ids', [])})
        attached = sorted({identity for step in steps for identity in (step.get('auto_lookup') or {}).get('document_ids', [])})
        import re
        declared = set(re.findall(r'(?:feature|operator|memory|trajectory):[A-Za-z0-9_:/.-]+',
                                  json.dumps(row.get('decision_summary') or {}, ensure_ascii=False)))
        pattern_id = hashlib.sha256(json.dumps(sequence).encode()).hexdigest()[:16]
        case = {'trajectory_id': doc['id'], 'pattern_id': pattern_id, 'tool_sequence': sequence,
                'error_steps': [i for i, step in enumerate(steps) if step.get('error')],
                'partial_error_count': sum(len(step.get('partial_errors') or []) for step in steps),
                'repeated_failed_requests': repeats, 'later_same_tool_successes': recovered,
                'repeated_tool_errors': repeated_error_count, 'repeated_error_groups': repeated_errors,
                'errors_without_later_same_tool_success': remaining,
                'retrieved_document_ids': retrieved, 'auto_attached_document_ids': attached,
                'declared_ids_not_in_tool_results': sorted(declared-set(retrieved)-set(attached)),
                'summary': f'동일 도구 오류 반복 {repeated_error_count}회, 동일 인자 반복 실패 {repeats}회; 오류 뒤 같은 도구 성공 {len(recovered)}건; 후속 동일 도구 성공이 없는 오류 {len(remaining)}건.'}
        cases.append(case)
        group = patterns.setdefault(pattern_id, {'pattern_id': pattern_id, 'tool_sequence': sequence, 'trajectory_ids': []})
        group['trajectory_ids'].append(doc['id'])
    return {'cases': cases, 'patterns': list(patterns.values()),
            'totals': {'trajectories': len(cases), 'patterns': len(patterns),
                       'error_steps': sum(len(c['error_steps']) for c in cases),
                       'partial_errors': sum(c['partial_error_count'] for c in cases),
                       'repeated_failed_requests': sum(c['repeated_failed_requests'] for c in cases),
                       'repeated_tool_errors': sum(c['repeated_tool_errors'] for c in cases),
                       'later_same_tool_successes': sum(len(c['later_same_tool_successes']) for c in cases),
                       'errors_without_later_same_tool_success': sum(len(c['errors_without_later_same_tool_success']) for c in cases)},
            'boundary': 'Later same-tool success is an observed tool outcome, not proof of a correct answer. Alternate tools can be valid recovery paths. Consecutive identical tool/status steps share a pattern; repeats are counted separately. No profitability or reasoning-quality score.'}


def trajectory_graph(identity, definition):
    """검색한 작업에서 원본·도구 단계·관측 구간으로 이어지는 관계. 원본 파일을 열지는 않는다."""
    nodes = {}
    edges = []
    def add(node_id, kind, data):
        nodes[node_id] = {'id': node_id, 'kind': kind, 'data': data}
        return node_id
    def link(source, relation, target, evidence=None):
        edges.append({'source': source, 'relation': relation, 'target': target, 'evidence_event': evidence})
    add(identity, 'trajectory', definition)
    call = add('call:' + definition['call_id'], 'agent_call',
               {key: definition[key] for key in ('run', 'role', 'status')})
    source = definition['source']
    artifact = add('artifact:' + source['sha256'], 'artifact', source)
    link(identity, 'describes', call)
    link(identity, 'backed_by', artifact)
    previous = None
    for step in definition['steps']:
        sid = add(identity + ':step:' + str(step['position']), 'tool_step', step)
        evidence = step['event_id']
        link(call, 'contains', sid, evidence)
        if previous:
            link(previous, 'precedes', sid, evidence)
        previous = sid
        for document in step['document_ids']:
            add(document, document.split(':', 1)[0], {'document_id': document})
            link(sid, 'retrieved', document, evidence)
        episode = step.get('book_episode')
        if not episode:
            continue
        eid = add('book_episode:' + episode['episode_id'] + ':' + episode['source']['observation_sha256'][:12], 'book_episode', episode)
        link(sid, 'observed', eid, evidence)
        raw = episode['source']
        raw_id = add('raw_data:' + hashlib.sha256(json.dumps({k: raw.get(k) for k in ('path','size','mtime_ns')}, sort_keys=True).encode()).hexdigest()[:24], 'raw_data', raw)
        link(eid, 'observed_from', raw_id, evidence)
        prior_window = None
        for i, window in enumerate(episode['windows']):
            wid = add(eid + ':window:' + str(i), 'book_window', window)
            link(eid, 'contains', wid, evidence)
            if prior_window:
                link(prior_window, 'precedes', wid, evidence)
            prior_window = wid
    return {'schema': SCHEMA, 'nodes': list(nodes.values()), 'edges': edges}


def monitor(root):
    graph = query(root)
    events = [n['data'] for n in graph['nodes'] if n['kind'] == 'event']
    starts = {e['id'] for e in events if e['event'] == 'agent_started'}
    ends = {e.get('call_id') for e in events if e['event'] in ('agent_completed','agent_failed')}
    errors = [e for e in events if e['event'] in ('agent_failed','tool_failed','run_failed')]
    tools = [e for e in events if e['event'] == 'tool_completed']
    completed = [e for e in events if e['event'] == 'agent_completed']
    repetitions = Counter(json.dumps({k: e.get(k) for k in ('call_id','tool','arguments')}, sort_keys=True) for e in tools)
    known = {n['data']['document_id'] for n in graph['nodes'] if n['kind'] == 'document' and n['data'].get('document_id')}
    analysis = trajectory_analysis(trajectory_documents(root, allowed_document_ids=known))
    return {'schema': SCHEMA, 'node_counts': dict(Counter(n['kind'] for n in graph['nodes'])),
            'event_counts': dict(Counter(e['event'] for e in events)), 'unfinished_call_ids': sorted(starts-ends),
            'errors': [{'event_id': e['id'], 'role': e.get('role'), 'error': e.get('error')} for e in errors],
            'repeated_tool_requests': sum(max(0, n-1) for n in repetitions.values()),
            'partial_tool_error_count': sum(len(e.get('partial_errors') or []) for e in tools),
            'unterminated_tail_events': sum(bool(e.get('previous_tail_unterminated')) for e in events),
            'trajectory_analysis': analysis,
            'agent_elapsed_seconds': sum(e.get('invocation',{}).get('elapsed_seconds',0) for e in completed),
            'boundary': 'Unfinished means no recorded terminal event, not proof a process is alive. Repeated queries are not automatically mistakes. No reasoning-quality or profitability score.'}


def export(root):
    from .config import write_json
    root = Path(root)
    write_json(root / 'research_graph.json', query(root))
    write_json(root / 'monitoring_summary.json', monitor(root))


def rebuild(root):
    path = Path(root) / 'trajectory.jsonl'
    valid, skipped = 0, []
    if path.exists():
        with path.open('rb') as handle:
            for number, line in enumerate(handle, 1):
                try:
                    event = json.loads(line)
                except (json.JSONDecodeError, UnicodeDecodeError):
                    skipped.append(number)
                    continue  # retain the original damaged bytes, and report their line numbers
                if not isinstance(event, dict) or not isinstance(event.get('id'), str) or not isinstance(event.get('event'), str):
                    skipped.append(number)
                    continue
                ingest(root, event)
                valid += 1
    export(root)
    return {'valid_records': valid, 'skipped_line_numbers': skipped}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--run', type=Path, required=True)
    parser.add_argument('--node')
    parser.add_argument('--rebuild', action='store_true')
    args = parser.parse_args()
    if not args.run.is_dir():
        parser.error('실행 폴더가 없다')
    recovery = rebuild(args.run) if args.rebuild else None
    result = query(args.run, args.node) if args.node else monitor(args.run)
    if recovery is not None:
        result['rebuild'] = recovery
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
