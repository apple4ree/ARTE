"""Read-only, allowlisted projection of saved live-trading records."""
from contextlib import closing
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import sqlite3
import threading
import time

RUNS = Path(os.environ.get('LIVE_MONITOR_RUNS_ROOT', '/home/dgu/tick/open-trading-api/live_trading/runs'))
STALE_SECONDS = 15


def number(value):
    return value if type(value) in (int, float) and math.isfinite(value) else None


def fields(value, names):
    value = value if isinstance(value, dict) else {}
    return {key: number(value.get(key)) for key in names}


def text(value, limit=100):
    return value[:limit] if isinstance(value, str) else None


def strategy_id(status):
    return text(status.get('strategy_id')) or 'UNKNOWN'


def age(stamp, now):
    try:
        parsed = datetime.fromisoformat(stamp.replace('Z', '+00:00'))
        if parsed.tzinfo is None:
            return None
        delta = now - parsed.timestamp()
        return max(0, delta) if delta >= -5 else None
    except (AttributeError, TypeError, ValueError):
        return None


class Reader:
    def __init__(self, root=RUNS):
        self.root = Path(root).resolve()
        self.lock = threading.Lock()
        self.cached = None
        self.cached_key = None
        self.cached_at = 0

    def sessions(self):
        records = []
        for path in self.root.glob('**/status.json'):
            try:
                path.resolve().relative_to(self.root)
                if path.stat().st_size > 2_000_000:
                    continue
                status = json.loads(path.read_text())
                gauges = status.get('gauges') or {}
                if status.get('mode') != 'trade' or gauges.get('fixture_checks') or '_local_test' in str(path):
                    continue
                if gauges.get('broker_environment') not in ('demo', 'real'):
                    continue
                key = path.parent.relative_to(self.root).as_posix()
                records.append((key, path.parent, status))
            except (OSError, ValueError, TypeError, AttributeError):
                continue
        return sorted(records, key=lambda item: item[2].get('updated_at') or '', reverse=True)

    def snapshot(self, key=None, strategy=None):
        with self.lock:
            cache_key = (key, strategy)
            if self.cached is not None and cache_key == self.cached_key and time.monotonic() - self.cached_at < 1:
                return self.cached
            now = time.time()
            sessions = self.sessions()
            options = [{'key': k, 'strategy_id': strategy_id(s), 'state': text(s.get('state')), 'updated_at': text(s.get('updated_at')),
                        'environment': text(s['gauges'].get('broker_environment'))} for k, _, s in sessions]
            result = {'sessions': options, 'served_at': datetime.fromtimestamp(now, timezone.utc).isoformat(),
                      'stale_after_seconds': STALE_SECONDS, 'selected': None}
            if strategy:
                sessions = [item for item in sessions if strategy_id(item[2]) == strategy]
            if not sessions:
                if key or strategy:
                    raise KeyError('Unknown session')
                return result
            selected = next((item for item in sessions if item[0] == key), None) if key else next(
                (item for item in sessions if item[2].get('state') == 'RUNNING'
                 and age(item[2].get('updated_at'), now) is not None
                 and age(item[2].get('updated_at'), now) < STALE_SECONDS), sessions[0])
            if selected is None:
                raise KeyError('Unknown session')
            name, directory, status = selected
            g, counts = status.get('gauges') or {}, status.get('counts') or {}
            source_age = age(status.get('updated_at'), now)
            fresh = source_age is not None and source_age <= STALE_SECONDS
            running = status.get('state') == 'RUNNING' and fresh
            account = g.get('broker_account') or {}
            summary = fields(account.get('summary'), ('dnca_tot_amt', 'tot_evlu_amt', 'evlu_pfls_smtl_amt', 'thdt_tlex_amt', 'scts_evlu_amt'))
            account_stamp = number(account.get('completed_utc_ns'))
            state = text(status.get('state')) or 'UNKNOWN'
            data = {'key': name, 'strategy_id': strategy_id(status), 'state': state,
                'environment': g.get('broker_environment'), 'updated_at': text(status.get('updated_at')),
                'age_seconds': source_age, 'fresh': fresh, 'running': running,
                'feed_connected': bool(g.get('feed_connected')) and running,
                'entry_ready': bool(g.get('execution_feed_ready')) and running and not g.get('execution_feed_requires_recovery')
                    and not g.get('execution_notice_requires_query') and not g.get('recovery_liquidation')
                    and not g.get('reconcile_required') and not g.get('unmatched_fill_notices')
                    and g.get('new_entries_enabled') is not False,
                'recovery_required': bool(g.get('execution_feed_requires_recovery') or g.get('execution_notice_requires_query')
                    or g.get('reconcile_required') or g.get('recovery_liquidation')),
                'settlement': text((g.get('session_settlement') or {}).get('state')),
                'metrics': fields(g, ('cash_23bp_comparison_krw', 'reserved_krw', 'equity_23bp_comparison_krw',
                    'realized_23bp_comparison_pnl_krw', 'active_orders', 'mean_quotes_per_second', 'execution_queue_length',
                    'unmatched_fill_notices')),
                'runtime': fields(status.get('process'), ('cpu_percent_one_core', 'rss_bytes', 'disk_free_bytes')),
                'queues': fields(g, ('execution_queue_length', 'execution_queue_high_water', 'record_queue_length',
                    'record_queue_high_water', 'http_work_in_flight')),
                'counts': fields(counts, ('quote_received', 'ENTRY_SIGNAL', 'ORDER_SENT', 'FILL', 'ORDER_REJECTED',
                    'CANCEL_CONFIRMED', 'FILL_RECOVERED_FROM_QUERY', 'feed_disconnects')),
                'account': {'summary': summary, 'age_seconds': max(0, now - account_stamp / 1e9) if account_stamp else None,
                    'error': bool(g.get('account_observation_error'))},
                'latency': {k: fields((status.get('distributions') or {}).get(k), ('n', 'p50', 'p95', 'p99', 'max'))
                    for k in ('receive_to_process_ms', 'decision_to_send_ms', 'order_ack_ms',
                              'cancel_confirmation_ms', 'api_http_roundtrip_ms')},
                'symbols': [text(s, 6) for s in g.get('selected_symbols', []) if isinstance(s, str)],
                'records_available': False, 'positions': [], 'orders': [], 'events': [], 'pnl_history': [],
                'order_stats': {}, 'closed_trades': [], 'trade_stats': {}, 'quotes': []}
            self.read_records(directory, data)
            result['selected'] = data
            self.cached, self.cached_key, self.cached_at = result, cache_key, time.monotonic()
            return result

    def read_records(self, directory, data):
        database = (directory / 'events.sqlite3').resolve()
        try:
            database.relative_to(self.root)
            with closing(sqlite3.connect(database.as_uri() + '?mode=ro', uri=True, timeout=.2)) as db:
                db.execute('PRAGMA query_only=ON')
                db.execute('BEGIN')
                saved = db.execute("SELECT payload FROM state WHERE name='engine'").fetchone()
                engine = json.loads(saved[0]) if saved else {}
                positions = []
                for symbol, p in engine.get('positions', {}).items():
                    quantity = number(p.get('quantity'))
                    if quantity is None or quantity <= 0:
                        continue
                    bought, value = number(p.get('buy_quantity')), number(p.get('buy_value'))
                    q = engine.get('quotes', {}).get(symbol, {})
                    bid = number((q.get('bid_price') or [None])[0])
                    positions.append({'symbol': text(symbol, 6), 'quantity': quantity,
                        'entry_price': value / bought if bought and value is not None else None,
                        'last_bid': bid, 'quote_seconds': number(q.get('seconds')),
                        'exit_mode': text(p.get('exit_mode')), 'exit_reason': text(p.get('exit_reason'))})
                data['positions'] = positions
                for symbol, q in engine.get('quotes', {}).items():
                    book = {k: [number(v) for v in (q.get(k) or [])[:10]]
                            for k in ('bid_price', 'ask_price', 'bid_qty', 'ask_qty')}
                    data['quotes'].append({'symbol': text(symbol, 6), 'received_utc_ns': number(q.get('received_ns')), **book})
                orders = []
                stats = {side: {'orders': 0, 'quantity': 0, 'filled_quantity': 0, 'filled_orders': 0,
                               'cancelled': 0, 'rejected': 0, 'active': 0} for side in ('BUY', 'SELL')}
                for (payload,) in db.execute('SELECT payload FROM orders'):
                    order = json.loads(payload)
                    side = stats.get(order.get('side'))
                    if side is not None:
                        side['orders'] += 1
                        side['quantity'] += number(order.get('quantity')) or 0
                        side['filled_quantity'] += number(order.get('filled')) or 0
                        if order.get('status') == 'FILLED': side['filled_orders'] += 1
                        elif order.get('status') == 'CANCELLED': side['cancelled'] += 1
                        elif order.get('status') == 'REJECTED': side['rejected'] += 1
                        else: side['active'] += 1
                    if order.get('status') in ('FILLED', 'CANCELLED', 'REJECTED'):
                        continue
                    orders.append({**{k: text(order.get(k)) for k in ('id', 'symbol', 'side', 'kind', 'status')},
                        **fields(order, ('quantity', 'filled', 'price'))})
                data['orders'] = orders
                data['order_stats'] = stats if saved else {}
                data['records_available'] = bool(saved)
                for key, field in [('cash_23bp_comparison_krw', 'cash'), ('realized_23bp_comparison_pnl_krw', 'realized_23bp_pnl')]:
                    if field in engine:
                        data['metrics'][key] = number(engine[field])
                data['metrics']['active_orders'] = len(orders) if saved else None
                for stamp, kind, raw in db.execute("SELECT utc_ns,kind,payload FROM events WHERE kind != 'ACCOUNT_OBSERVED' ORDER BY id DESC LIMIT 60"):
                    payload = json.loads(raw)
                    data['events'].append({'utc_ns': stamp, 'kind': text(kind), 'symbol': text(payload.get('symbol'), 6),
                        'side': text(payload.get('side'), 8), **fields(payload, ('quantity', 'price')),
                        'error_type': text(payload.get('error_type'), 40)})
                # Walk closed positions in order; no account balance is invented.
                total = 0
                trade_stats = {'closed': 0, 'wins': 0, 'losses': 0, 'flat': 0, 'pnl': 0}
                for stamp, raw in db.execute("SELECT utc_ns,payload FROM events WHERE kind='POSITION_CLOSED' ORDER BY id"):
                    payload = json.loads(raw)
                    pnl = number(payload.get('net_23bp_comparison_pnl_krw'))
                    if pnl is not None:
                        total += pnl
                        trade_stats['closed'] += 1
                        trade_stats['wins' if pnl > 0 else 'losses' if pnl < 0 else 'flat'] += 1
                        trade_stats['pnl'] = total
                        data['pnl_history'].append({'utc_ns': stamp, 'pnl': total})
                        data['closed_trades'].append({'utc_ns': stamp, 'symbol': text(payload.get('symbol'), 6),
                            **fields(payload, ('bought_quantity', 'entry_value_krw', 'exit_value_krw', 'net_23bp_comparison_pnl_krw'))})
                data['pnl_history'] = data['pnl_history'][-200:]
                data['closed_trades'] = list(reversed(data['closed_trades'][-50:]))
                data['trade_stats'] = trade_stats if saved else {}
        except (OSError, sqlite3.Error, ValueError, TypeError, AttributeError):
            data['records_available'] = False
            data['positions'], data['orders'], data['events'], data['pnl_history'] = [], [], [], []
            data['quotes'], data['closed_trades'], data['order_stats'], data['trade_stats'] = [], [], {}, {}


READER = Reader()
