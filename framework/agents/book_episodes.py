"""Discovery 의사결정 직전 호가 흐름. 원본은 유지하고 구간·시간 순서만 연결한다."""
from __future__ import annotations
from pathlib import Path
import numpy as np
from framework import data as tickdata
from framework.config import sha256_json


def access(frame, *, strategy_id, ledger_path, tick_root, allowed_dates, limit=8):
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 8:
        raise ValueError('limit은 1~8 정수여야 한다')
    required = {'symbol', 'date', 'entry_tick', 'status', 'net_bps'}
    if not required <= set(frame.columns):
        return {'episodes': [], 'tick_root': str(Path(tick_root).resolve())}
    keys = ['date', 'symbol', 'entry_tick'] + (['contract_id'] if 'contract_id' in frame else [])
    allowed = frame['entry_tick'].notna() & frame['date'].astype(str).isin(set(map(str, allowed_dates)))
    eligible = frame.loc[allowed, keys + ['status', 'net_bps']]
    eligible = eligible.drop_duplicates(subset=keys).sort_values(['date','symbol','entry_tick'], kind='stable')
    misses = eligible.loc[eligible['status'].eq('UNFILLED')].head(limit // 4)
    fills = eligible.loc[eligible['status'].eq('FILLED') & eligible['net_bps'].notna()]
    selected = misses.to_dict('records')
    # 금액 크기와 무관하게 각 결과군에서 시간순으로 고른다. 대표 표본은 아니다.
    for positive in (False, True):
        group = fills.loc[fills['net_bps'].gt(0).eq(positive)]
        selected.extend(group.head((limit - len(misses) + 1) // 2).to_dict('records'))
    episodes = []
    for row in selected[:limit]:
        identity = {'strategy_id': strategy_id, 'symbol': str(row['symbol']), 'date': str(row['date']),
                    'anchor_tick': int(row['entry_tick']), 'ledger': str(Path(ledger_path).resolve()),
                    'contract_id': str(row.get('contract_id') or '')}
        episode_id = sha256_json(identity)[:24]
        episodes.append({**identity, 'episode_id': episode_id,
                         'diagnostic_outcome': {'stage': 'discovery', 'status': row['status'],
                                                'net_bps': float(row['net_bps']) if row['status'] == 'FILLED' else None},
                         'lookback_seconds': 30.0})
    return {'episodes': episodes, 'tick_root': str(Path(tick_root).resolve()),
            'selection': 'Up to two unfilled cases and early positive/nonpositive fills, at most eight Discovery cases.'}


def observe(access, episode_id):
    if not isinstance(episode_id, str):
        raise ValueError('episode_id는 문자열이어야 한다')
    episode_id = episode_id.removeprefix('book_episode:')
    matches = [e for e in access.get('episodes', []) if e['episode_id'] == episode_id]
    if len(matches) != 1:
        raise ValueError('허용되지 않은 호가 구간 ID')
    episode = matches[0]
    arrays, source_path = tickdata.load(episode['symbol'], episode['date'], Path(access['tick_root']))
    anchor = episode['anchor_tick']
    time = arrays['time_s']
    if not 0 <= anchor < len(time):
        raise ValueError('anchor_tick이 원본 범위를 벗어났다')
    history = np.asarray(time[:anchor+1])
    if not np.all(np.isfinite(history)) or np.any(np.diff(history) < 0):
        raise ValueError('호가 구간의 시간이 유효하지 않거나 시간순이 아니다')
    start = int(np.searchsorted(history, history[-1] - episode['lookback_seconds'], side='left'))
    indices = np.arange(start, anchor + 1)
    if len(indices) < 2:
        raise ValueError('시간 흐름을 비교할 호가가 2개 미만이다')
    bid = arrays['bid_price'][indices, 0]
    ask = arrays['ask_price'][indices, 0]
    for side in ('bid', 'ask'):
        depth = arrays[side+'_qty'][indices, :5]
        if depth.shape[1] != 5 or not np.all(np.isfinite(depth)) or np.any(depth < 0):
            raise ValueError('호가 구간의 잔량 관측이 유효하지 않다')
    bq = arrays['bid_qty'][indices, :5].sum(axis=1)
    aq = arrays['ask_qty'][indices, :5].sum(axis=1)
    if np.any(bq+aq <= 0):
        raise ValueError('양측 잔량 합이 0인 호가는 불균형을 정의할 수 없다')
    imbalance = np.divide(bq-aq, bq+aq, out=np.zeros_like(bq, dtype=float), where=bq+aq>0)
    spread = (ask-bid) / ((ask+bid)/2) * 1e4
    if not (np.all(np.isfinite(imbalance)) and np.all(np.isfinite(spread)) and np.all(bid > 0) and np.all(ask > bid)):
        raise ValueError('호가 구간의 가격·잔량 관측이 유효하지 않다')
    windows = []
    # tick 수 균등이 아니라 실제 시간으로 4등분한다. 빈 시간대는 관측 없음으로 남긴다.
    boundaries = np.linspace(float(time[anchor] - episode['lookback_seconds']), float(time[anchor]), 5)
    for i in range(4):
        mask = (time[indices] >= boundaries[i]) & ((time[indices] <= boundaries[i+1]) if i == 3 else (time[indices] < boundaries[i+1]))
        used = indices[mask]
        row = {'start_seconds': float(boundaries[i]), 'end_seconds': float(boundaries[i+1]), 'quotes': len(used)}
        if len(used):
            row.update({'first_tick': int(used[0]), 'last_tick': int(used[-1]),
                        'mean_depth_imbalance_5': float(np.mean(imbalance[mask])),
                        'mean_spread_bps': float(np.mean(spread[mask]))})
        windows.append(row)
    midpoint = (bid+ask)/2
    # 체결흐름 필드가 없는 데이터는 0으로 꾸미지 않는다.
    volumes = {key: float(np.sum(arrays[key][indices])) for key in ('buy_volume','sell_volume') if key in arrays}
    descriptors = {'observed_quotes': len(indices),
                   'observed_duration_seconds': float(time[anchor]-time[start]),
                   'max_quote_gap_seconds': float(np.max(np.diff(time[indices]))),
                   'imbalance_change': float(imbalance[-1]-imbalance[0]),
                   'spread_change_bps': float(spread[-1]-spread[0]),
                   'mid_move_bps': float((midpoint[-1]/midpoint[0]-1)*1e4), **volumes}
    stat = Path(source_path).stat()
    sampled = indices[np.unique(np.linspace(0, len(indices)-1, min(16,len(indices)), dtype=int))]
    points = [{'tick': int(i), 'seconds_before_anchor': float(time[i]-time[anchor]),
               'bid_price_5': arrays['bid_price'][i,:5].tolist(), 'ask_price_5': arrays['ask_price'][i,:5].tolist(),
               'bid_qty_5': arrays['bid_qty'][i,:5].tolist(), 'ask_qty_5': arrays['ask_qty'][i,:5].tolist()} for i in sampled]
    observation_hash = sha256_json({'windows': windows, 'points': points, 'descriptors': descriptors,
            'volume_semantics': 'Loader-provided volume fields; snapshot adapters may use depth-decrease proxies. Not independently verified trade flow.'})
    return {**episode, 'id': 'book_episode:' + episode_id, 'source': {'path': str(Path(source_path).resolve()), 'size': stat.st_size,
                                'mtime_ns': stat.st_mtime_ns, 'start_tick': start, 'end_tick': anchor,
                                'observation_sha256': observation_hash},
            'boundary': 'Observed quotes end at the entry decision tick; no post-decision quotes. Diagnostic Discovery outcome is separate and is not a decision-time feature. Depth changes alone do not identify cancellations or trades.',
            'windows': windows, 'points': points, 'descriptors': descriptors,
            'volume_semantics': 'Loader-provided volume fields; snapshot adapters may use depth-decrease proxies. Not independently verified trade flow.'}


def find(access, *, imbalance_direction=None, outcome=None, limit=5, reference_episode_id=None):
    if imbalance_direction not in (None, 'increasing', 'decreasing'):
        raise ValueError(f'imbalance_direction은 increasing/decreasing 또는 생략이어야 한다: {imbalance_direction!r}')
    if outcome not in (None, 'positive', 'nonpositive', 'unfilled'):
        raise ValueError(f'outcome은 positive/nonpositive/unfilled 또는 생략이어야 한다: {outcome!r}')
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 8:
        raise ValueError(f'limit 허용 범위는 1~8 정수이다; 받은 값: {limit!r}')
    results, errors = [], []
    reference = observe(access, reference_episode_id) if reference_episode_id is not None else None
    for episode in access.get('episodes', []):
        if reference and episode['episode_id'] == reference['episode_id']:
            continue
        net = episode['diagnostic_outcome']['net_bps']
        cohort = 'unfilled' if net is None else ('positive' if net > 0 else 'nonpositive')
        if outcome and outcome != cohort:
            continue
        try:
            observed = observe(access, episode['episode_id'])
        except (ValueError, FileNotFoundError, OSError) as error:
            errors.append({'episode_id': episode['episode_id'], 'error': str(error)})
            continue
        change = observed['descriptors']['imbalance_change']
        if imbalance_direction and not (change > 0 if imbalance_direction == 'increasing' else change < 0):
            continue
        similarity = {}
        if reference:
            common = [i for i, (a, b) in enumerate(zip(reference['windows'], observed['windows'])) if a['quotes'] and b['quotes']]
            if len(common) < 2 or reference['lookback_seconds'] != observed['lookback_seconds']:
                errors.append({'episode_id': episode['episode_id'], 'error': '흐름 비교에는 같은 길이의 공통 관측 구간이 2개 이상 필요하다'})
                continue
            def flow(value):
                rows = [value['windows'][i] for i in common]
                imbalance = np.asarray([row['mean_depth_imbalance_5'] for row in rows])
                spread = np.asarray([row['mean_spread_bps'] for row in rows])
                return np.column_stack((imbalance-imbalance[0], (spread-spread[0])/max(spread[0], 1.0)))
            similarity = {'similarity': {'reference_episode_id': reference['episode_id'],
                'distance': float(np.sqrt(np.mean((flow(reference)-flow(observed))**2))),
                'compared_windows': common,
                'meaning': 'RMS difference of pre-decision imbalance changes and spread changes divided by max(first spread bps,1); lower is closer. No outcome values used.'}}
        results.append({'id': 'book_episode:' + episode['episode_id'], 'episode_id': episode['episode_id'],
                        'symbol': episode['symbol'], 'date': episode['date'], 'descriptors': observed['descriptors'],
                        'diagnostic_outcome': episode['diagnostic_outcome'], **similarity})
    if reference:
        results.sort(key=lambda row: (row['similarity']['distance'], row['episode_id']))
    return {'results': results[:int(limit)], 'total': len(results), 'errors': errors,
            'selection': access.get('selection'), 'boundary': 'Searches only the allowed sampled Discovery cases, not all market history.'}
