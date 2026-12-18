"""Export saved research ledgers for the public showroom; never run a backtest."""
from __future__ import annotations
import argparse
import hashlib
import gzip
import json
from datetime import datetime, timezone
from pathlib import Path
import sys
import numpy as np
import pandas as pd
import pyarrow.parquet as pq

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
from framework.metrics import entry_fill_metrics
from framework.config import TICK_ROOT


def read(path):
    data = json.loads(path.read_text())
    return data.get('payload', data)


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def write(path, data):
    raw = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()
    temp = path.with_suffix('.tmp')
    temp.write_bytes(raw)
    temp.replace(path)
    return hashlib.sha256(raw).hexdigest()


def export_orders(ledger, out, key, stage, ledger_hash):
    filename = f'{key}-{stage}-orders.json.gz'
    fields = ['symbol','order_id','entry_time','entry_order_terminal_status','order_qty',
              'executed_quantity','fill_time','entry_price','bid_1','ask_1']
    path = out / filename
    if path.exists():
        cached = json.loads(gzip.decompress(path.read_bytes()))
        if cached.get('source', {}).get('sha256') == ledger_hash and cached.get('fields') == fields:
            return f'data/{filename}?v={digest(path)[:12]}'
    available = set(pq.ParquetFile(ledger).schema.names)
    frame = pd.read_parquet(ledger, columns=[c for c in fields if c in available]).reindex(columns=fields)
    frame['symbol'] = frame.symbol.astype(str).str.zfill(6)
    frame = frame.sort_values(['entry_time','order_id'])
    rows = json.loads(frame.to_json(orient='values', double_precision=10))
    fm = entry_fill_metrics(frame)
    data = {'strategyId':key, 'stage':stage, 'fields':fields, 'rows':rows,
            'counts':{'attempts':len(frame),'posted':fm['orders'],'rejected':fm['rejected_orders'],
                      'full':fm['entry_fully_filled_orders'],'partial':fm['partial_entries'],
                      'unfilled':fm['orders']-fm['entry_filled_orders']},
            'source':{'ledger':str(ledger.relative_to(REPO)),'sha256':ledger_hash}}
    raw = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(',', ':')).encode()
    temp = path.with_suffix('.tmp')
    temp.write_bytes(gzip.compress(raw, compresslevel=6, mtime=0))
    temp.replace(path)
    return f'data/{filename}?v={digest(path)[:12]}'


def expression(node, params):
    if not isinstance(node, dict):
        if isinstance(node, str) and node.startswith('UNRESOLVED:'):
            key = node.split(':', 1)[1]
            return f'{params.get(key, node)} [{key}]'
        return str(node)
    op = node.get('op')
    if op in ('all', 'any'):
        return '(' + (' AND\n' if op == 'all' else ' OR\n').join(expression(x, params) for x in node['args']) + ')'
    if op == 'compare':
        return f"{expression(node['input'], params)} {node['comparator']} {expression(node['value'], params)}"
    if op == 'primitive':
        return node['primitive_id']
    return json.dumps(node, ensure_ascii=False)


def research_summary(run, strategies):
    """Publish only observations, hypotheses, evaluated paths and aggregate counts."""
    graph = read(run / 'research_graph.json')
    rows = {n['id']: n for n in graph['nodes']}
    known = {n['id'] for n in strategies}
    patterns, schemas, evaluations, events = [], [], [], []
    links = {}
    for edge in graph['edges']:
        if edge['relation'] in ('found', 'implemented_by', 'evaluated_by', 'refined_from'):
            # Replays can cite the same edge in more than one evidence event.
            links.setdefault((edge['source'], edge['relation']), {})[edge['target']] = rows[edge['target']]
    def related(uid, relation, kind):
        return [n['data'] for n in links.get((uid, relation), {}).values() if n['kind'] == kind]

    rounds = []
    parents = {}
    for uid, node in rows.items():
        d = node['data']
        if node['kind'] == 'market_observation':
            plan = d['plan']
            rounds.append({'round': d['round'], 'reason': plan.get('reason'), 'ticks': plan.get('step_ticks')})
            for pat in related(uid, 'found', 'market_pattern'):
                patterns.append({'round': d['round'], **{k: pat.get(k) for k in
                    ('pattern_id', 'changes', 'step_ticks', 'symbol_days', 'occurrences', 'observed_windows')}})
        elif node['kind'] == 'alpha_schema':
            ids = [s['strategy_id'] for s in related(uid, 'implemented_by', 'strategy') if s['strategy_id'] in known]
            schemas.append({'strategies': ids, **{k: d.get(k) for k in
                ('schema_id', 'pattern_id', 'event', 'context', 'qualities', 'direction', 'output')}})
        elif node['kind'] == 'strategy' and d.get('strategy_id') in known:
            sid = d['strategy_id']
            for parent in related(uid, 'refined_from', 'strategy'):
                parents[sid] = parent['strategy_id']
            stages = {'02_discovery':'Discovery', '03_refinement':'Discovery',
                      '05_validation':'Validation', '06_final':'Final'}
            for e in related(uid, 'evaluated_by', 'evaluation'):
                if e.get('stage') not in stages:
                    continue
                overlap = e.get('parent_overlap') or {}
                evaluations.append({'strategy': sid, 'stage': stages[e['stage']], 'at': e.get('at'),
                    'state': e.get('state'), 'match': e.get('pattern_alignment'),
                    'overlap': {k: overlap[k]['fills'] for k in ('kept','dropped','new') if k in overlap},
                    'matrix': (e.get('declared_consistency') or {}).get('matrix')})
        elif node['kind'] == 'event' and d['event'] in ('agent_completed','agent_failed','checkpoint_reused','tool_completed'):
            events.append({k:d.get(k) for k in ('at','event','role','tool')})
    return {'patterns':patterns, 'rounds':rounds, 'schemas':schemas, 'parents':parents,
            'evaluations':sorted(evaluations, key=lambda e:e['at'] or ''),
            'events':sorted(events, key=lambda e:e['at'] or '')}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('run', type=Path)
    parser.add_argument('--url-prefix', default='data')
    parser.add_argument('--output', type=Path, default=Path(__file__).parent / 'dist' / 'data')
    args = parser.parse_args()
    run = args.run.resolve(); out = args.output
    out.mkdir(parents=True, exist_ok=True)
    context = read(run / '00_research_context.json')
    frozen = read(run / '04_frozen_strategies.json')
    refinement = read(run / '03_refinement/refinement_artifact.json')
    universe = read(run / 'universe.json') if (run / 'universe.json').exists() else {'root': TICK_ROOT}
    stages = {'Discovery': context['discovery_dates'], 'Validation': context['validation_dates'], 'Final': context['final_dates']}
    names = {}
    for date in sorted(set(sum(stages.values(), []))):
        for path in (Path(universe['root']) / date).glob('*.parquet'):
            parts = path.stem.split('_', 1)
            if len(parts) == 2:
                names.setdefault(parts[0], parts[1])
    nodes = []
    for key, unit in frozen['units'].items():
        strategy = unit['strategy']; lineage = unit.get('refinement_lineage', {})
        profile = unit.get('execution_profile', {})
        settings = profile.get('portfolio', {})
        node = {'id': key, 'parent': lineage.get('parent_strategy_id'),
                'family': strategy.get('hypothesis_id') or key.split('__')[0],
                'round': int(lineage.get('round', 0)), 'population': lineage.get('population'),
                'title': strategy.get('title', key), 'desc': strategy.get('rationale', ''),
                'representation': strategy.get('representation'), 'parameters': unit['parameters'],
                'parameterKinds': {p['name']:p['kind'] for p in strategy.get('parameters',[])},
                'rule': expression(strategy.get('entry_expression'), unit['parameters']),
                'expression': strategy.get('entry_expression'),
                'exit': profile.get('exit', {}).get('exit_catalog_choice', profile.get('profile_id')),
                'execution': {'initial': settings.get('initial_cash_krw'), 'notional': settings.get('notional_krw'),
                              'feeBps': settings.get('fee_bps'), 'maxOrders': settings.get('max_open_orders'),
                              'latencyMs': settings.get('order_latency_ms')}, 'stages': {}}
        for stage, dates in stages.items():
            summary_path = run / ('05_validation' if stage == 'Validation' else '06_final') / 'units' / key / 'summary.json'
            summary = unit['discovery_summary'] if stage == 'Discovery' else read(summary_path)
            portfolio = summary['metrics']['portfolio']
            ledger = Path(portfolio['artifacts']['ledger'])
            ledger = (REPO / ledger).resolve()
            if not ledger.is_file() or not ledger.is_relative_to(run):
                raise ValueError('Ledger outside its research run or missing')
            ledger_hash = digest(ledger)
            orders_file = export_orders(ledger, out, key, stage, ledger_hash).replace('data/', args.url_prefix.rstrip('/')+'/', 1)
            filename = f'{key}-{stage}.json'
            if (out/filename).exists():
                cached = read(out/filename)
                if cached.get('source', {}).get('sha256') == ledger_hash and all('quantityFillRate' in s for s in cached['symbols']) and 'portfolioState' in cached['stats']:
                    assert np.isclose(cached['source']['reportedNet'], portfolio['net_pnl_krw'], atol=.01)
                    assert cached['stats']['count'] == portfolio['fills']
                    node['stages'][stage] = {**cached['stats'], 'ordersFile': orders_file, 'file': f'{args.url_prefix}/{filename}?v={digest(out/filename)[:12]}'}
                    print(key, stage, 'reused verified export', flush=True)
                    continue
            columns = ['symbol','date','order_id','status','order_qty','executed_quantity','entry_order_terminal_status',
                       'net_pnl_krw','entry_time','fill_time','exit_time','entry_price','exit_price','cost_krw','exit_reason','partial_entry']
            available = set(pq.ParquetFile(ledger).schema.names)
            frame = pd.read_parquet(ledger, columns=[c for c in columns if c in available]).reindex(columns=columns)
            frame['symbol'] = frame.symbol.astype(str).str.zfill(6)
            assert summary['state'] == 'BACKTEST_COMPLETE', key
            fm = entry_fill_metrics(frame)
            assert fm['fill_rate_basis'] == 'ENTRY_FILLED_PER_POSTED_ORDER'
            closed = frame.loc[frame.status.eq('FILLED')].copy().sort_values(['exit_time','symbol','order_id'])
            if len(closed):
                assert closed[['exit_time','fill_time','order_id','entry_price','exit_price','net_pnl_krw']].notna().all().all(), (key, stage)
            assert len(closed) == summary['metrics']['fills'] == portfolio['fills'], key
            net = float(closed.net_pnl_krw.sum())
            if portfolio['state'] == 'COMPLETE':
                assert np.isclose(net, portfolio['net_pnl_krw'], atol=.01, rtol=1e-10), (key, stage, net)
            syms=[]
            for code, rows in frame.groupby('symbol', sort=True):
                fills = rows[rows.status.eq('FILLED')]
                f = entry_fill_metrics(rows)
                syms.append({'code':code,'name':names.get(code, code),'net':float(fills.net_pnl_krw.sum()),
                             'count':len(fills),'wins':int(fills.net_pnl_krw.gt(0).sum()),
                             'orders':f['orders'],'filled':f['entry_filled_orders'],
                             'fillRate':f['fill_rate'],'quantityFillRate':f['quantity_fill_rate'],'partial':f['partial_entries'],'rejected':f['rejected_orders']})
            records=[]
            for row in closed.to_dict('records'):
                def value(k):
                    v=row[k]
                    return None if pd.isna(v) else v
                records.append({'symbol':row['symbol'],'date':str(row['date']),'orderId':int(row['order_id']),
                                'entryTime':value('entry_time'),'fillTime':value('fill_time'),'exitTime':value('exit_time'),
                                'entry':value('entry_price'),'exit':value('exit_price'),
                                'qty':value('executed_quantity'),'orderQty':value('order_qty'),
                                'net':value('net_pnl_krw'),'cost':value('cost_krw'),
                                'reason':str(row['exit_reason']),'partial':bool(row['partial_entry'])})
            stats={'portfolioState':portfolio['state'], 'openPositions':portfolio.get('open_positions',{}), 'accountingIdentityOk':portfolio.get('accounting_identity_ok'), 'reportedNet':portfolio['net_pnl_krw'], 'state':summary['state'],'net':net,'initial':portfolio['initial_cash_krw'],
                   'count':len(closed),'wins':int(closed.net_pnl_krw.gt(0).sum()),
                   'losses':int(closed.net_pnl_krw.lt(0).sum()),'decisions':len(frame),
                   'orders':fm['orders'],'filled':fm['entry_filled_orders'],'partial':fm['partial_entries'],
                   'rejected':fm['rejected_orders'],'fullFilled':fm['entry_fully_filled_orders'],
                   'fillRate':fm['fill_rate'],'quantityFillRate':fm['quantity_fill_rate'],
                   'legacyReportedFillRate':summary['metrics'].get('fill_rate'),
                   'symbolCount':len(syms),'dates':dates}
            payload={'strategyId':key,'stage':stage,'stats':stats,'symbols':syms,'trades':records,
                     'source':{'ledger':str(ledger.relative_to(REPO)), 'sha256':ledger_hash,
                               'summary':str(summary_path.relative_to(REPO)) if stage!='Discovery' else str((run/'04_frozen_strategies.json').relative_to(REPO)),
                               'reportedNet':portfolio['net_pnl_krw'],'fillRateBasis':fm['fill_rate_basis']}}
            filename=f'{key}-{stage}.json'; version=write(out/filename,payload)
            node['stages'][stage]={**stats,'ordersFile':orders_file,'file':f'{args.url_prefix}/{filename}?v={version[:12]}'}
            print(key,stage,'closed',len(closed),'posted',fm['orders'],'filled',fm['entry_filled_orders'],flush=True)
        nodes.append(node)
    children={n['parent'] for n in nodes if n['parent']}
    for n in nodes:n['hasChildren']=n['id'] in children
    status = read(run/'status.json') if (run/'status.json').exists() else {}
    result={'runState':status.get('state','UNKNOWN'), 'runId':run.name,'source':str(run.relative_to(REPO)),
            'exportedAt':datetime.now(timezone.utc).isoformat(), 'frozenSha256':digest(run/'04_frozen_strategies.json'),
            'market':'KRX','stages':stages,'universeCount':len(context['symbols']),
            'roundsRequested':refinement['rounds_requested'],'roundsCompleted':refinement['rounds_completed'],
            'stopReason':refinement.get('stop_reason'), 'selectionPolicy':refinement.get('selection_policy'),
            'frozenBeforeValidation':frozen.get('frozen_before_validation'),
            'fillRateDefinition':'일부라도 체결된 진입 주문 / 제출된 진입 주문. REJECTED 또는 주문수량 0 이하는 제외.',
            'nodes':nodes}
    if (run/'research_graph.json').is_file():
        result['research'] = research_summary(run, nodes)
    write(out/'index.json',result)
    print('EXPORTED',len(nodes),'strategies;',len(nodes)*3,'stage ledgers;',sum(p.stat().st_size for p in out.iterdir() if p.suffix in {'.json', '.gz'}),'bytes')

if __name__ == '__main__':main()
