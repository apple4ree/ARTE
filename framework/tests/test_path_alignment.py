"""Bid-move categories must remain reachable at sub-bp reference costs."""
import pandas as pd
import pytest
from framework import path_alignment as pa


@pytest.mark.parametrize('cost', [0.59375, 1.0, 23.0])
def test_bid_move_partitions_at_zero_and_cost(monkeypatch, cost):
    monkeypatch.setattr(pa.ledger, 'FEE_BPS', cost)
    assert pa._bid_move(None) is None
    assert pa._bid_move(-0.1) == 'NEGATIVE'
    assert pa._bid_move(0.0) == 'NEUTRAL'
    assert pa._bid_move(cost / 2) == 'POSITIVE_UNDER_COST'
    assert pa._bid_move(cost) == 'POSITIVE_UNDER_COST'
    assert pa._bid_move(cost + 0.01) == 'POSITIVE_OVER_COST'
    assert pa._move(0.5) == 'NEUTRAL'
    assert pa._move(-0.5) == 'NEUTRAL'


def test_evaluation_records_distinct_neutral_rules(monkeypatch):
    monkeypatch.setattr(pa.ledger, 'FEE_BPS', 0.59375)
    frame = pd.DataFrame({'status': ['FILLED'], 'bid_move_bps': [0.2]})
    result = pa.evaluate(frame, {'bid_move_bps': 'POSITIVE_UNDER_COST'})
    assert result['schema'] == 'path_alignment.v3'
    assert result['items'][0]['hit'] is True
    assert result['thresholds']['bid_move_dead_zone_bps'] == 0.0
    assert result['thresholds']['move_dead_zone_bps'] == 1.0


def test_fill_rate_uses_posted_orders_and_counts_open_entry_fills():
    frame = pd.DataFrame({
        'status': ['CENSORED', 'UNFILLED'] + ['UNFILLED'] * 8,
        'order_qty': [10] * 10, 'executed_quantity': [2] + [0] * 9,
        'entry_order_terminal_status': ['cancelled_timeout'] * 2 + ['REJECTED_SLOTS_FULL'] * 8})
    assert pa.observe(frame)['fill_rate'] == 'HIGH'  # 1 / 2, not 0 / 10.
    assert pa.observe(frame, unfilled_available=False)['fill_rate'] is None
