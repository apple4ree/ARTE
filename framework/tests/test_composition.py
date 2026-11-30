import pandas as pd

from framework import composition as C


def test_check_rejects_unknown_rules_and_bad_windows():
    problems, members = C.check({"name": "s", "members": {"A": {"windows": [["09:00", "10:30"]]},
                                                         "B": {"windows": [["15:00", "15:30"]]}, "Z": {}}},
                                {"A": {}, "B": {}})
    assert members["A"] == {"windows": [(32400.0, 37800.0)]}
    assert problems == ["B: 시간대 ['15:00', '15:30'] 가 09:00~15:20 안의 [시작, 끝) 이 아니다", "없는 규칙: Z"]
    assert C.check({"name": "s", "members": {}}, {})[0] == ["members 가 비었다"]


def test_trace_counts_buckets_overlap_conflicts_and_slots():
    day = 86400 * 20000
    rows = [("A", "X", "d1", 9 * 3600 + 60, 9 * 3600 + 960, 10.0), ("B", "X", "d1", 9 * 3600 + 300, 9 * 3600 + 600, -5.0),
            ("A", "Y", "d1", 10 * 3600, 10 * 3600 + 900, 20.0), ("B", "Y", "d2", 10 * 3600, 10 * 3600 + 900, 7.0)]
    f = pd.DataFrame(rows, columns=["member_id", "symbol", "date", "fill_time", "exit_time", "net_pnl_krw"])
    f[["fill_time", "exit_time"]] += day
    t = C.trace(f)
    assert t["buckets"]["A"] == {"09:00": {"net_pnl_krw": 10.0, "fills": 1}, "10:00": {"net_pnl_krw": 20.0, "fills": 1}}
    assert t["conflicts"] == {"A|B": 1}
    assert t["slots"]["A"]["09:00"] == 900 / 1800 / 2
    assert set(t["overlap"]) == {"A|B"}
