"""Recompute Table 3 holding-period MAE and daily benchmark-relative IR.

Run: python -m framework.workflows.table3_risk
Uses the already selected Test artifacts; does not select or run strategies.
"""
import hashlib
import json
from datetime import datetime
from pathlib import Path

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

ROOT = Path(__file__).resolve().parents[2]
RUN = ROOT / 'framework/Experiments/databento_us_split_20260918/research_20261002T034143Z'
T1 = ROOT / 'framework/Experiments/table1_20261001T090728Z'
OUTPUT = ROOT / 'Sandbox_Paper/output/arte_table3_risk_20261008.json'


def read(path):
    return json.loads(Path(path).read_text())


def sources():
    arte = read(RUN / '06_final/final_artifact.json')['payload']['units']['KS001__D1']['metrics']['portfolio']
    result = [('ARTE', arte, Path(arte['artifacts']['ledger']))]
    for key, label in [('ofi', 'Order Flow Imbalance'), ('book', 'Order Book Imbalance'),
                       ('random_search_discovery_pick_RS011', 'Random search'),
                       ('gp_discovery_pick_GP007', 'GP')]:
        account = read(T1 / key / 'result.json')['account']
        result.append((label, account, ROOT / account['artifacts']['ledger']))
    # 분봉 모델도 ARTE·규칙·RS·GP 와 같은 대우로 다시 돌렸다 — 같은 청산 격자를 검증으로
    # 탐색하고, 점수가 갱신되는 1분마다 판단한다. 옛 결과는 learned_queue 에 남아 있다.
    favor = read(T1 / 'favor_matched/result.json')['favor']
    result.append(('FaVOR', favor['account'],
                   T1 / 'favor_matched/test/favor/favor' / favor['exit']
                   / f"top{favor['topk']}/trades.parquet"))
    matched = read(T1 / 'learned_matched/result.json')
    for key, label in [('linear', 'Linear'), ('lstm', 'LSTM'), ('patchtst', 'PatchTST'),
                       ('dqn', 'DQN'), ('ddpg', 'DDPG'), ('alphaforge', 'AlphaForge'),
                       ('alphaqcm', 'AlphaQCM')]:
        chosen = matched[key]
        account = chosen['account']
        trades = (T1 / 'learned_matched/test' / key / key / chosen['exit']
                  / f"top{chosen['topk']}/trades.parquet")
        result.append((label, account, trades))
    return result


def quotes(path):
    """Same quote filtering/order as databento_import.arrays_from_table.

    Read only the columns needed for this metric instead of all ten levels.
    """
    session = json.loads(pq.read_schema(path).metadata[b'databento_us.session'])
    frame = pq.read_table(path, columns=['idx', 'ts_recv', 'bid1_price', 'ask1_price',
        'source_flags', 'source_action'], filters=[('data_type', '=', 12),
        ('ts_recv', '>=', session['open_ns']), ('ts_recv', '<', session['close_ns'])]).to_pandas()
    flags = frame.source_flags.to_numpy()
    bid, ask = frame.bid1_price.to_numpy(), frame.ask1_price.to_numpy()
    valid = ((flags & 128) != 0) & ((flags & 12) == 0)
    valid &= ~frame.source_action.isin(['T', 'F']).to_numpy()
    valid &= np.isfinite(bid) & np.isfinite(ask) & (bid > 0) & (ask > bid)
    frame = frame.loc[valid].reset_index(drop=True)
    assert np.all(np.diff(frame.idx) > 0) and np.all(np.diff(frame.ts_recv) >= 0)
    # Replay clocks use UTC midnight plus local-session seconds.
    date = datetime.strptime(session['date'], '%Y%m%d')
    base = (date - datetime(1970, 1, 1)).days * 86400.
    times = base + (frame.ts_recv.to_numpy() - session['day_start_ns']) / 1e9
    return frame.bid1_price.to_numpy(), frame.ask1_price.to_numpy(), times


def main():
    context = read(RUN / '00_research_context.json')['payload']
    dates, symbols = context['final_dates'], context['symbols']
    profile = context['optimizer']['execution_profile']['portfolio']
    frames, reports = [], {}
    for label, account, path in sources():
        frame = pd.read_parquet(path)
        frame = frame.loc[frame.status.eq('FILLED')].copy()
        assert len(frame) == account['fills']
        assert (frame.fill_date == frame.exit_date).all(), 'Cross-session trade needs explicit path stitching'
        assert set(frame.fill_date) <= set(dates)
        assert np.allclose(frame.entry_value_krw / frame.executed_quantity, frame.entry_price)
        assert np.isclose(frame.net_pnl_krw.sum(), account['net_pnl_krw'], atol=1e-5)
        frame['method'] = label
        frames.append(frame)
        daily = {d['date']: d['return'] for d in account['daily_returns']}
        reports[label] = dict(source=str(path), source_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
            completed_trades=len(frame), daily_returns=[daily[d] for d in dates],
            return_pct=account['total_return'] * 100, max_trade_mae_pct=0., worst_trade=None)
    trades = pd.concat(frames, ignore_index=True)
    first_ask, closing_bid, quote_sources = {}, {}, []
    data_root = Path(context['market']['data_root'])
    for date in dates:
        for symbol in symbols:
            paths = list((data_root / date).glob(f'{symbol}_*.parquet'))
            assert len(paths) == 1
            bid, ask, times = quotes(paths[0])
            quote_sources.append(str(paths[0]))
            if date == dates[0]: first_ask[symbol] = float(ask[0])
            closing_bid[date, symbol] = float(bid[-1])
            subset = trades.loc[(trades.fill_date == date) & (trades.symbol == symbol)]
            for row in subset.itertuples():
                start, end = int(row.fill_tick), int(row.exit_tick)
                assert 0 <= start <= end < len(bid)
                assert abs(times[start] - row.fill_time) < 1e-5
                assert abs(times[end] - row.exit_time) < 1e-5
                low_tick = start + int(np.argmin(bid[start:end + 1]))
                fee = row.cost_krw / row.entry_value_krw
                mae = min(0., 100 * (bid[low_tick] / row.entry_price - 1 - fee))
                report = reports[row.method]
                if mae < report['max_trade_mae_pct']:
                    report['max_trade_mae_pct'] = float(mae)
                    report['worst_trade'] = dict(symbol=symbol, date=date, order_id=int(row.order_id),
                        fill_tick=start, exit_tick=end, low_tick=low_tick,
                        fill_time=row.fill_time, exit_time=row.exit_time, entry_price=row.entry_price,
                        lowest_bid=float(bid[low_tick]), round_trip_fee_pct=100 * fee,
                        completed_net_return_pct=100 * row.net_pnl_krw / row.entry_value_krw)
            print(f'{date} {symbol}: {len(subset)} trades, {len(bid)} quotes', flush=True)

    # Ten equal initial budgets, integer shares, residual cash, no rebalancing.
    initial = profile['initial_cash_krw']
    fees = {s: profile['fee_bps_by_symbol'].get(s, profile['fee_bps']) / 10000 for s in symbols}
    quantities = {s: int(np.floor(initial / len(symbols) / (first_ask[s] * (1 + fees[s])))) for s in symbols}
    cash = initial - sum(quantities[s] * first_ask[s] * (1 + fees[s]) for s in symbols)
    equity = np.array([cash + sum(quantities[s] * closing_bid[d, s] for s in symbols) for d in dates])
    benchmark = equity / np.r_[initial, equity[:-1]] - 1

    # Preserve the exact previously reported AlphaAgent run; no new selection.
    alpha_path = ROOT / 'baseline/vendor/AlphaAgent/git_ignore_folder/RD-Agent_workspace/a0914771ef154fec91cdcab06a902985/ret.parquet'
    alpha = pd.read_parquet(alpha_path)
    mapping = pd.read_csv(ROOT / 'baseline/data/a10/qlib_favor/pseudo_day_map.csv', parse_dates=['pseudo_date', 'datetime'])
    when = alpha.index.to_series().map(dict(zip(mapping.pseudo_date, mapping.datetime)))
    assert when.notna().all() and set(when.dt.strftime('%Y%m%d')) == set(dates)
    net = alpha['return'] - alpha['cost']
    net_daily = (1 + net).groupby(when.dt.strftime('%Y%m%d')).prod() - 1
    total = float((1 + net).prod() - 1)
    assert np.isclose(alpha.account.iloc[-1] / alpha.account.iloc[0] - 1, total, atol=1e-9)
    reports['AlphaAgent'] = dict(source=str(alpha_path), max_trade_mae_pct=None,
        unavailable_reason='No executed-trade ledger or holding-period quote path in this export.',
        daily_returns=[float(net_daily.loc[d]) for d in dates], return_pct=total * 100,
        prior_gross_return_pct=float(((1 + alpha['return']).prod() - 1) * 100))
    for report in reports.values():
        returns = np.array(report['daily_returns'])
        active = returns - benchmark
        report['daily_sharpe'] = float(returns.mean() / returns.std(ddof=1)) if returns.std(ddof=1) > 0 else None
        report['daily_ir'] = float(active.mean() / active.std(ddof=1)) if active.std(ddof=1) > 0 else None
        report['daily_active_returns'] = active.tolist()
    output = dict(dates=dates, symbols=symbols,
        mae_definition='min over completed trades of min(0, 100*(lowest best bid from first fill through final exit / entry VWAP - 1 - round-trip fee / actual entry value)); inclusive quote endpoints; signed percentage.',
        ir_definition='mean(daily net account return - benchmark daily return) / sample standard deviation of that difference; no annualization.',
        benchmark=dict(name='Ten-stock initially equal-budget buy-and-hold', quantities=quantities,
            first_ask=first_ask, round_trip_fees=fees, cash=cash, equity=equity.tolist(),
            daily_returns=benchmark.tolist(), return_pct=float((equity[-1] / initial - 1) * 100)),
        quote_sources=quote_sources, methods=reports)
    OUTPUT.write_text(json.dumps(output, indent=2, allow_nan=False) + '\n')
    print(json.dumps({k: {f: v[f] for f in ('return_pct', 'max_trade_mae_pct', 'daily_sharpe', 'daily_ir')} for k, v in reports.items()}, indent=2))
    print(OUTPUT)


if __name__ == '__main__':
    main()
