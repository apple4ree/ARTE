"""관측 profile — 이번 데이터에서 feature 값이 어땠는가 (정의와 다른 객체)."""

from __future__ import annotations

import dataclasses
import numbers
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Mapping, Sequence
import numpy as np
from numba import njit
from ..config import FEE_BPS, sha256_json
from .book import Book
from .features import FEATURES, compute_features


def _catalog_hash() -> str:
    from .audit import catalog_hash   # audit 가 profile 을 읽으므로 부를 때 읽는다
    return catalog_hash()


# ---- 관측 통계 (정의가 아니다) -------------------------------------------------

@dataclass(frozen=True)
class FeatureStats:
    """한 feature 가 특정 데이터셋에서 어떤 값을 가졌는가."""

    min: float
    max: float
    p1: float
    p99: float
    observations: int
    cases: int


@dataclass(frozen=True)
class ObservationProfile:
    """카탈로그가 아니라 **데이터**의 성질. 데이터가 바뀌면 이것만 바뀐다.

    `catalog_hash` 는 측정 당시의 카탈로그다. 지금 카탈로그와 다르면
    `audit()` 이 그 사실을 드러낸다.
    """

    profile_id: str
    catalog_hash: str
    dataset_hash: str
    market: str
    date_range: tuple[str, str]
    symbols: tuple[str, ...]
    stats: Mapping[str, FeatureStats]


def measure_profile(
    cases: Iterable[tuple[str, Book]],
    *,
    profile_id: str,
    dataset_hash: str,
    market: str,
    date_range: tuple[str, str],
    symbols: Sequence[str] = (),
    percentiles: tuple[float, float] = (1.0, 99.0),
) -> ObservationProfile:
    """각 feature 의 관측 범위를 데이터에서 잰다.

    카탈로그에 숫자를 손으로 적으면 데이터가 바뀔 때 조용히 썩는다. 이 함수로 다시
    재고, 언제 무엇으로 쟀는지 profile 에 함께 남긴다.

    종목 간 비교가 되는지는 여기서 판단하지 않는다 — `Feature.normalization_scope`
    가 이미 그것을 말한다. 단위 문자열로 추측하던 구 로직은 없앴다.
    """
    collected: dict[str, list[np.ndarray]] = {}
    case_count = 0
    for _, book in cases:
        case_count += 1
        for name, values in compute_features(FEATURES.keys(), book).items():
            finite = values[np.isfinite(values)]
            if len(finite):
                collected.setdefault(name, []).append(finite)
    stats: dict[str, FeatureStats] = {}
    for name, chunks in collected.items():
        vector = np.concatenate(chunks)
        low, high = np.percentile(vector, percentiles)
        stats[name] = FeatureStats(
            min=float(vector.min()), max=float(vector.max()),
            p1=float(low), p99=float(high),
            observations=int(len(vector)), cases=case_count)
    return ObservationProfile(
        profile_id=profile_id, catalog_hash=_catalog_hash(), dataset_hash=dataset_hash,
        market=market, date_range=date_range, symbols=tuple(symbols), stats=stats)


# 실측 관측 범위. `measure_profile()` 가 생성한 값이다. 손으로 고치지 말고 다시 재서
# 갈아끼운다. 반올림하지 않는다 — 반올림하면 다시 재도 이 숫자가 나오지 않아서
# `profile_hash()` 로 대조할 수 없다.
# 측정: 2026-09-04 · 정규장 · 틱 상위 250종목(universe250) × 20260326 하루.
# 250 중 380540 은 그날 파일이 없어 249 케이스 · 10,138,894 틱. 이 날은 프레임워크가
# 발굴·검증·OOS 로 읽은 적이 없는 날이다. 종목 목록을 여기 적는 이유는 그것 없이는
# 이 숫자를 다시 만들 수 없기 때문이다.
DEFAULT_PROFILE_SYMBOLS = (
    "005930", "032820", "003280", "047040", "000660", "090710", "005880", "011930",
    "006910", "039980", "034020", "027360", "005380", "456160", "010170", "005935",
    "009830", "041020", "403870", "322000", "417200", "008350", "001510", "006800",
    "321370", "041910", "010140", "242040", "006340", "187660", "000390", "475150",
    "272210", "047810", "353200", "009150", "000720", "015760", "279570", "007660",
    "357880", "086520", "046120", "042700", "377220", "065170", "024060", "178320",
    "018880", "476830", "038500", "079550", "042660", "035510", "069540", "097230",
    "089030", "393890", "307750", "140410", "000270", "035420", "001440", "085620",
    "067310", "474610", "088350", "012450", "064350", "209640", "402340", "035720",
    "006400", "222800", "412350", "047050", "298380", "048410", "005860", "082920",
    "131970", "004410", "010950", "080220", "263750", "010060", "043260", "095340",
    "105560", "100790", "347700", "003490", "440110", "141080", "003670", "489790",
    "058470", "402490", "098460", "071050", "319660", "006360", "380540", "347850",
    "010820", "247540", "066570", "034220", "278470", "475580", "030530", "357580",
    "004020", "028260", "036930", "217590", "465770", "352820", "076610", "195990",
    "032500", "277880", "051910", "486990", "046890", "001040", "373220", "033160",
    "218410", "078600", "450080", "267270", "096770", "000440", "036170", "052690",
    "425040", "253590", "068270", "277810", "001820", "336260", "017960", "032350",
    "307180", "319400", "222080", "017670", "010120", "004090", "086790", "240810",
    "226950", "025860", "234340", "012330", "105840", "112610", "050890", "007120",
    "011170", "199820", "055550", "007340", "425420", "005490", "306620", "000250",
    "138080", "028670", "066970", "006260", "464080", "087010", "042520", "032830",
    "295310", "282720", "011200", "016360", "368770", "028050", "003160", "083650",
    "290660", "015750", "024740", "329180", "196170", "257720", "178920", "034730",
    "491000", "079950", "490470", "007810", "062040", "053450", "376900", "369370",
    "003530", "316140", "307950", "024850", "080580", "086280", "089970", "058610",
    "018470", "037030", "417500", "226590", "065450", "445680", "356860", "103140",
    "084370", "011780", "432720", "267260", "000150", "327260", "475830", "036540",
    "476060", "439260", "448900", "039200", "095610", "031980", "174900", "103590",
    "005940", "064400", "458350", "338840", "065440", "001550", "213420", "108860",
    "005290", "000990", "039490", "034230", "018000", "452280", "468530", "128940",
    "089230", "298040",
)

DEFAULT_PROFILE = ObservationProfile(
    profile_id="universe250_20260326.v1",
    catalog_hash="6edd7782717dd8a5",  # 호가 칸 수 feature 넷을 더한 뒤의 카탈로그
    dataset_hash=sha256_json({
        "universe": "universe250",
        "universe250_sha256": "fa42a9b5795fa4119136a3a68c8edf76032d8c6e66e74a5bdd24f50a90fcc16c",
        "symbols": list(DEFAULT_PROFILE_SYMBOLS),
        "dates": ["20260326"], "session": "regular"})[:16],
    market="KRX",
    date_range=("20260326", "20260326"),
    symbols=DEFAULT_PROFILE_SYMBOLS,
    stats={name: FeatureStats(**values) for name, values in {
        "ask_1": {"min": 183.0, "max": 3075000.0, "p1": 1483.0, "p99": 1224000.0,
                 "observations": 10138894, "cases": 249},
        "ask_best_price_drop_count_50t": {"min": 0.0, "max": 30.0, "p1": 0.0, "p99": 8.0,
                 "observations": 10138894, "cases": 249},
        "ask_depth_concentration": {"min": 6.092130064540026e-07, "max": 1.0, "p1": 0.00033178500331785003, "p99": 0.6557377049180327,
                 "observations": 10138894, "cases": 249},
        "ask_depth_total_10": {"min": 3.0, "max": 1799828.0, "p1": 236.0, "p99": 408101.7700000033,
                 "observations": 10138894, "cases": 249},
        "ask_depth_total_5": {"min": 3.0, "max": 1332522.0, "p1": 103.0, "p99": 202317.2800000012,
                 "observations": 10138894, "cases": 249},
        "bid_1": {"min": 182.0, "max": 3074000.0, "p1": 1479.0, "p99": 1222000.0,
                 "observations": 10138894, "cases": 249},
        "bid_best_price_drop_count_50t": {"min": 0.0, "max": 34.0, "p1": 0.0, "p99": 8.0,
                 "observations": 10138894, "cases": 249},
        "bid_depth_concentration": {"min": 3.804443971002528e-07, "max": 0.9997182304874612, "p1": 0.0001438021282714984, "p99": 0.5426829268292683,
                 "observations": 10138894, "cases": 249},
        "bid_depth_total_10": {"min": 3.0, "max": 2823725.0, "p1": 316.0, "p99": 1105837.0,
                 "observations": 10138894, "cases": 249},
        "bid_depth_total_5": {"min": 3.0, "max": 2005282.0, "p1": 125.0, "p99": 491539.0,
                 "observations": 10138894, "cases": 249},
        "bid_queue_depth_at_l1": {"min": 1.0, "max": 576598.0, "p1": 1.0, "p99": 58426.0700000003,
                 "observations": 10138894, "cases": 249},
        "book_imbalance": {"min": -0.9999921757942547, "max": 0.9999957555268346, "p1": -0.993514915693904, "p99": 0.9932203389830508,
                 "observations": 10138894, "cases": 249},
        "book_imbalance_velocity": {"min": -1.999973955953494, "max": 1.9998860062122448, "p1": -1.3234439369759265, "p99": 1.3123463165088847,
                 "observations": 10138645, "cases": 249},
        "book_slope_ask": {"min": 4.562012577468676e-06, "max": 4800.0, "p1": 0.00010026726245087534, "p99": 23.391812865497077,
                 "observations": 9881016, "cases": 249},
        "book_slope_bid": {"min": 1.99473191301772e-06, "max": 2333.3333333333335, "p1": 4.4497450796676136e-05, "p99": 15.810276679841897,
                 "observations": 9882306, "cases": 249},
        "deep_depth_imbalance_6_10": {"min": -0.9990913496486552, "max": 1.0, "p1": -0.8776875298614429, "p99": 0.9465648854961832,
                 "observations": 9882306, "cases": 249},
        "microprice_dev_bps": {"min": -164.95898368923287, "max": 642.8862180040205, "p1": -16.00510567857213, "p99": 15.978964401294498,
                 "observations": 10138894, "cases": 249},
        "microprice_velocity": {"min": -1306.855549762555, "max": 1751.7315206558235, "p1": -11.079104619044045, "p99": 10.89211299965646,
                 "observations": 10138645, "cases": 249},
        "mid_price": {"min": 182.5, "max": 3074500.0, "p1": 1481.0, "p99": 1223000.0,
                 "observations": 10138894, "cases": 249},
        "mid_return_100t_bps": {"min": -1636.363636363637, "max": 2188.473520249221, "p1": -72.37635705669487, "p99": 75.68886214507602,
                 "observations": 10138894, "cases": 249},
        "mid_return_20t_bps": {"min": -1486.9176770899805, "max": 1728.9719626168232, "p1": -33.395176252318805, "p99": 34.27592116538092,
                 "observations": 10138894, "cases": 249},
        "mid_return_5t_bps": {"min": -1233.2268370607026, "max": 1728.9719626168232, "p1": -20.470829068577334, "p99": 20.24291497975783,
                 "observations": 10138894, "cases": 249},
        "minute_of_session": {"min": 0.0001294666666581179, "max": 389.9999754500001, "p1": 3.7499623333333147, "p99": 385.42763641666664,
                 "observations": 10138894, "cases": 249},
        "ofi_cks_1": {"min": -480104.0, "max": 469262.0, "p1": -1078.0, "p99": 1000.0,
                 "observations": 10138894, "cases": 249},
        "ofi_depth_10": {"min": -3959997.0, "max": 3846655.0, "p1": -23271.0, "p99": 22845.0,
                 "observations": 10138894, "cases": 249},
        "ofi_depth_5": {"min": -2304733.0, "max": 2256914.0, "p1": -9563.0, "p99": 9170.0,
                 "observations": 10138894, "cases": 249},
        "queue_imbalance_best": {"min": 3.91210287265714e-06, "max": 0.9999978777634173, "p1": 0.00324254215304799, "p99": 0.9966101694915255,
                 "observations": 10138894, "cases": 249},
        "signed_aggr_flow_100": {"min": -1.0, "max": 1.0, "p1": -0.9716349541930938, "p99": 0.9441668477080163,
                 "observations": 10138894, "cases": 249},
        "signed_aggr_flow_20": {"min": -1.0, "max": 1.0, "p1": -0.9999999999999983, "p99": 0.9999999999999984,
                 "observations": 10138894, "cases": 249},
        "spread_bps": {"min": 3.252561392096276, "max": 1407.7025232403719, "p1": 5.121638924455826, "p99": 54.794520547945204,
                 "observations": 10138894, "cases": 249},
        "spread_to_round_trip_cost_ratio": {"min": 0.14141571269983808, "max": 61.204457532190084, "p1": 0.22267995323720982, "p99": 2.3823704586063132,
                 "observations": 10138894, "cases": 249},
        "trade_event_indicator": {"min": 0.0, "max": 1.0, "p1": 0.0, "p99": 1.0,
                 "observations": 10138894, "cases": 249},
        "vamp_10": {"min": 182.9616376481957, "max": 3078285.714285714, "p1": 1478.542927865306, "p99": 1225420.9381740713,
                 "observations": 9880437, "cases": 249},
        "vamp_5": {"min": 183.33147982091148, "max": 3074353.982300885, "p1": 1478.1433217435488, "p99": 1224497.4859190984,
                 "observations": 9881016, "cases": 249},
        "vamp_bbo": {"min": 182.43445546839408, "max": 3074312.5, "p1": 1480.897426046869, "p99": 1222893.391902217,
                 "observations": 10138894, "cases": 249},
        "vol_flow": {"min": 0.0, "max": 794280.0, "p1": 0.0, "p99": 21226.0,
                 "observations": 10138894, "cases": 249},
        # 맥락 feature 넷. 같은 날·같은 249 종목으로 뒤에 쟀다 (관측 9,904,097 틱 — 15:20 마감 뒤 로더 기준).
        "trade_rate_session": {"min": 0.0, "max": 409.2665337851994, "p1": 7.55204918975527, "p99": 383.9482307305048,
                 "observations": 9904097, "cases": 249},
        "spread_ticks_session_mean": {"min": 1.0, "max": 22.333333333333332, "p1": 1.002312736512, "p99": 4.701478754222658,
                 "observations": 9904097, "cases": 249},
        "mid_range_session_bps": {"min": 0.0, "max": 3547.773125237914, "p1": 116.56143759106362, "p99": 2550.4377617053674,
                 "observations": 9904097, "cases": 249},
        "tick_size_bps": {"min": 3.252561392096276, "max": 54.794520547945204, "p1": 4.932182490752158, "p99": 24.067388688327316,
                 "observations": 9904097, "cases": 249},
        # 호가 칸 수 feature. 같은 날·같은 249 종목·같은 로더로 2026-09-14 에 쟀다
        "spread_ticks": {"min": 0.25, "max": 106.0, "p1": 1.0, "p99": 6.0,
                 "observations": 9904097, "cases": 249},
        "mid_return_5t_ticks": {"min": -96.5, "max": 111.0, "p1": -2.0, "p99": 2.0,
                 "observations": 9904097, "cases": 249},
        "mid_return_20t_ticks": {"min": -116.5, "max": 111.0, "p1": -3.0, "p99": 3.5,
                 "observations": 9904097, "cases": 249},
        # 지표 feature 일곱. 같은 날·같은 249 종목·같은 로더로 2026-10-23 에 쟀다. 관측 수가 적은 것은 장 초반 창이 덜 찬 틱이 NaN 이라서다
        "mid_ma_gap_300s_bps": {"min": -2258.5760826328374, "max": 581.5221896188727, "p1": -111.87903546574395, "p99": 133.4929287071107,
                 "observations": 9768201, "cases": 249},
        "mid_ema_gap_60s_600s_bps": {"min": -973.5490348827947, "max": 671.9617323817229, "p1": -174.3684798450116, "p99": 228.24893904939665,
                 "observations": 9617634, "cases": 249},
        "vwap_gap_session_bps": {"min": -2756.9802943168866, "max": 1287.4257491168084, "p1": -557.9197160994447, "p99": 541.5722669727874,
                 "observations": 9897132, "cases": 249},
        "session_range_position": {"min": 0.0, "max": 1.0, "p1": 0.0, "p99": 1.0,
                 "observations": 9900907, "cases": 249},
        "mid_high_gap_900s_bps": {"min": -2637.6146788990827, "max": 0.0, "p1": -435.28064146620807, "p99": 0.0,
                 "observations": 9462530, "cases": 249},
        "realized_vol_300s_bps": {"min": 0.0, "max": 2203.9136939672967, "p1": 0.0, "p99": 267.615461073514,
                 "observations": 9768201, "cases": 249},
        "up_move_share_300s": {"min": 0.0, "max": 1.0, "p1": 0.0, "p99": 0.8333333333333334,
                 "observations": 9634685, "cases": 249},
        # 2026-10-26 추가 feature 26개. 같은 249종목 × 20260326 에서 measure 스크립트로 쟀다 (위 숫자는 그대로)
        "effective_spread_20tr_bps": {"min": 0.0, "max": 868.7615526802219, "p1": 4.892633867869153, "p99": 57.559873876633354,
                 "observations": 9897132, "cases": 249},
        "bid_l1_cancel_share_50t": {"min": 0.0, "max": 1.0, "p1": 0.0, "p99": 1.0,
                 "observations": 9843968, "cases": 249},
        "bid_l1_net_add_50t": {"min": -306.87852937642674, "max": 89.58066990539504, "p1": -1.0918286841036422, "p99": 9.645232815964524,
                 "observations": 9904097, "cases": 249},
        "ask_l1_cancel_share_50t": {"min": 0.0, "max": 1.0, "p1": 0.0, "p99": 1.0,
                 "observations": 9835689, "cases": 249},
        "ask_l1_net_add_50t": {"min": -381.35989228575954, "max": 288.5416666666667, "p1": -1.2179456176181451, "p99": 9.440918800289134,
                 "observations": 9904097, "cases": 249},
        "trade_size_vs_median_20tr": {"min": 0.005813953488372093, "max": 1750.0, "p1": 0.13333333333333333, "p99": 7.833333333333333,
                 "observations": 9891689, "cases": 249},
        "large_trade_imbalance_100tr": {"min": -1.0, "max": 1.0, "p1": -0.8830645657619144, "p99": 0.803030303030303,
                 "observations": 9891689, "cases": 249},
        "vpin_50b": {"min": 0.1853927284764136, "max": 0.9989357192283589, "p1": 0.2829576114906665, "p99": 0.7875235250401489,
                 "observations": 9764288, "cases": 249},
        "price_impact_bps_per_100m_100t": {"min": 0.0, "max": 947559.0371581892, "p1": 0.0, "p99": 225.26015399367552,
                 "observations": 9866303, "cases": 249},
        "seconds_since_last_trade": {"min": 0.0, "max": 487.026758, "p1": 0.0, "p99": 16.546061740000635,
                 "observations": 9897132, "cases": 249},
        "seconds_since_mid_change": {"min": 0.0, "max": 1725.0030939999997, "p1": 0.0, "p99": 348.1936641999959,
                 "observations": 9904097, "cases": 249},
        "transaction_power_session": {"min": 0.0, "max": 383300.0, "p1": 37.410393283411814, "p99": 180.66973738784955,
                 "observations": 9896986, "cases": 249},
        "day_return_pct": {"min": -28.666666666666664, "max": 29.89652623798966, "p1": -10.590823381521053, "p99": 16.021126760563376,
                 "observations": 9904097, "cases": 249},
        "open_gap_pct": {"min": -4.668674698795183, "max": 19.17659804983749, "p1": -3.578336557059958, "p99": 15.436241610738266,
                 "observations": 9904097, "cases": 249},
        "return_since_open_pct": {"min": -28.982300884955748, "max": 33.751902587519034, "p1": -10.22727272727273, "p99": 15.487062404870633,
                 "observations": 9904097, "cases": 249},
        "limit_up_distance_pct": {"min": 0.02844950213372055, "max": 82.24299065420561, "p1": 11.987860394537186, "p99": 45.166959578207376,
                 "observations": 9904097, "cases": 249},
        "limit_down_distance_pct": {"min": 1.869158878504673, "max": 46.059743954480794, "p1": 21.68717047451669, "p99": 39.626288659793815,
                 "observations": 9904097, "cases": 249},
        "static_vi_up_distance_pct": {"min": -17.758179231863437, "max": 54.89096573208725, "p1": -4.751235584843483, "p99": 22.531645569620263,
                 "observations": 9904097, "cases": 249},
        "static_vi_down_distance_pct": {"min": -26.728971962616832, "max": 32.71123755334282, "p1": -0.25316455696202667, "p99": 22.06919275123559,
                 "observations": 9904097, "cases": 249},
        "opening_volume_share": {"min": 0.0002791060473593056, "max": 1.0, "p1": 0.0013214450012579595, "p99": 0.21784368783884936,
                 "observations": 9904097, "cases": 249},
        "next_tick_band_distance_pct": {"min": 0.02500625156289793, "max": 995.890410958904, "p1": 0.6542526421741357, "p99": 294.8667324777888,
                 "observations": 9246712, "cases": 249},
        "own_index_return_60s_bps": {"min": -49.20934977645753, "max": 56.962025316455694, "p1": -24.86016159105034, "p99": 23.91441157960982,
                 "observations": 9877007, "cases": 249},
        "own_index_return_300s_bps": {"min": -96.79732313575526, "max": 72.02284862784056, "p1": -55.02063273727648, "p99": 50.049748243736246,
                 "observations": 9768367, "cases": 249},
        "market_up_share_300s": {"min": 0.0815450643776824, "max": 0.7143971907920406, "p1": 0.11705033164260632, "p99": 0.667577058134998,
                 "observations": 9768367, "cases": 249},
        "market_signed_flow_60s": {"min": -0.6896935695329464, "max": 0.5014006544375897, "p1": -0.5184454493233611, "p99": 0.34186720925986364,
                 "observations": 9904097, "cases": 249},
        "return_rank_300s": {"min": 0.0, "max": 1.0, "p1": 0.007519476023822945, "p99": 0.9929766390533776,
                 "observations": 9768201, "cases": 249},
    }.items()},
)
