"""Export a bounded, saved ARTE lineage for the explanatory page. Never runs research."""
from pathlib import Path
from datetime import datetime, timezone
import hashlib
import json
import sys
import pyarrow.parquet as pq

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
from framework import catalog, exits
RUN = REPO / 'framework/Experiments/allstocks_2x3_fo3_r2_d2_v2_o2_nas18_trailing900_exitsearch_lat100_ind_20261023T163600Z'
OUT = Path(__file__).parent / 'dist/arte/data/story.json'
PARENT = 'KS001__L1'
CHILD = PARENT + '__R01__FO01'


def read(path):
    doc = json.loads(path.read_text())
    return doc.get('payload', doc)


def fingerprint(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    context = read(RUN / '00_research_context.json')
    knowledge = read(RUN / '01_knowledge_strategies.json')
    frozen = read(RUN / '04_frozen_strategies.json')
    discovery = read(RUN / '02_discovery/discovery_artifact.json')
    agent_path = RUN / f'03_refinement/rounds/01/FILLED_ONLY/{PARENT}/agent_result.json'
    agent = read(agent_path)['agent']
    optimization_path = agent_path.parent / 'candidates' / CHILD / 'optimization.json'
    optimization = read(optimization_path)
    parent, child = frozen['units'][PARENT], frozen['units'][CHILD]
    ledger_path = Path(parent['discovery_summary']['metrics']['portfolio']['artifacts']['ledger'])
    cols = ['contract_id', 'symbol', 'date', 'entry_tick', 'fill_tick', 'exit_tick', 'status',
            'entry_price', 'exit_price', 'executed_quantity', 'net_pnl_krw', 'exit_reason']
    ledger = pq.read_table(ledger_path, columns=cols).to_pandas()
    filled = ledger.loc[ledger.status.eq('FILLED')]
    states = {}
    for stage in ('05_validation', '06_final'):
        counts = {}
        for key in frozen['units']:
            state = read(RUN / stage / 'units' / key / 'summary.json')['state']
            counts[state] = counts.get(state, 0) + 1
        states[stage] = counts
    metrics = parent['discovery_summary']['metrics']
    assert len(filled) == metrics['fills']
    units = []
    for item in (parent, child):
        strategy = item['strategy']
        units.append({
            'id': strategy['strategy_id'], 'title': strategy['title'],
            'rationale': strategy.get('rationale'), 'expression': strategy['entry_expression'],
            'parameter_specs': strategy['parameters'], 'parameters': item['parameters'],
            'contract_hash': item['discovery_summary']['contract_sha256'],
            'frozen_hash': item['discovery_summary']['frozen_strategy_sha256'],
            'lineage': item.get('refinement_lineage'),
        })
    paths = [RUN / name for name in ('00_research_context.json', '01_knowledge_strategies.json',
             '02_discovery/discovery_artifact.json', '04_frozen_strategies.json')]
    paths += [agent_path, optimization_path, ledger_path]
    sources = ['framework/__main__.py', 'framework/workflows/free_research.py',
               'framework/agents/refinement.py', 'framework/memory.py',
               'framework/agents/strategy.py', 'framework/diagnose.py', 'framework/exits.py']
    sources += [str(path.relative_to(REPO)) for path in sorted((REPO / 'framework/catalog').rglob('*.py'))]
    vocabulary = catalog.agent_vocabulary(policy=catalog.agent_causal_policy(), visibility='grounding_visible')
    profile = catalog.DEFAULT_PROFILE
    catalog_snapshot = {
        **vocabulary,
        'profile': {'id': profile.profile_id, 'date_range': list(profile.date_range)},
        'entry_prices': list(catalog.ENTRY_PRICES),
        'exit_catalog': exits.exit_catalog(),
    }
    output = {
        'meta': {'run_id': RUN.name, 'record_date': '2026-10-23',
                 'source_checked_at': datetime.now(timezone.utc).isoformat(),
                 'scope': 'One saved parent and its first refinement proposal; historical record, not a profitability claim.',
                 'source_files': [{'path': name, 'sha256': fingerprint(REPO / name)} for name in sources],
                 'artifacts': [{'path': str(path.relative_to(RUN)), 'sha256': fingerprint(path)} for path in paths]},
        'record': {
            'dates': {name: context[name + '_dates'] for name in ('discovery', 'validation', 'final')},
            'agent': context['agent'], 'generation_source': knowledge['source'],
            'hypotheses': knowledge['hypothesis_count'], 'initial_candidates': len(discovery['units']),
            'frozen_count': len(frozen['units']),
            'refined_count': sum(bool(unit.get('refinement_lineage')) for unit in frozen['units'].values()),
            'parent_trials': discovery['units'][PARENT]['completed_trials'],
            'child_trials': optimization['optimization']['completed_trials'],
            'exit_search': context['optimizer']['exit_search'],
            'validation_used_during_refinement': not frozen['frozen_before_validation'],
            'frozen_before_final': frozen['frozen_before_final'], 'stage_states': states,
            'counts': {key: metrics[key] for key in ('scorable', 'orders', 'rejected_orders', 'fills', 'partial_entries')},
        },
        'catalog': catalog_snapshot,
        'parent': units[0], 'child': units[1],
        'feedback': agent['feedback'],
        'proposals': [{'hypothesis': x['hypothesis'], 'mechanism': x.get('mechanism'),
                       'entry_expression': x.get('entry_expression')} for x in agent['payload']['proposals']],
        'ledger_rows': json.loads(filled.head(4).to_json(orient='records', force_ascii=False, double_precision=12)),
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(output, ensure_ascii=False, indent=2, allow_nan=False) + '\n')
    print(json.dumps({'path': str(OUT.relative_to(REPO)), 'parent': PARENT, 'child': CHILD,
                      'frozen': output['record']['frozen_count'], 'states': states,
                      'generation_source': knowledge['source']}, ensure_ascii=False))


if __name__ == '__main__':
    main()
