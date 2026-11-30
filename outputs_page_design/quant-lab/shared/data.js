(function () {
  "use strict";

  function mulberry32(seed) {
    return function () {
      let value = (seed += 0x6d2b79f5);
      value = Math.imul(value ^ (value >>> 15), value | 1);
      value ^= value + Math.imul(value ^ (value >>> 7), value | 61);
      return ((value ^ (value >>> 14)) >>> 0) / 4294967296;
    };
  }

  const random = mulberry32(4182026);
  const pointCount = 684;
  const rawNet = [100];
  const rawBenchmark = [100];

  for (let index = 1; index < pointCount; index += 1) {
    const progress = index / (pointCount - 1);
    const regime = progress < 0.2 ? 0.00065 : progress < 0.365 ? -0.00022 : progress < 0.665 ? 0.00078 : 0.00042;
    const shock = index === Math.round(pointCount * 0.31) ? -0.037 : index === Math.round(pointCount * 0.715) ? -0.045 : 0;
    const strategyReturn = regime + (random() - 0.49) * 0.017 + shock;
    const benchmarkNoise = (random() - 0.5) * 0.014;
    const benchmarkReturn = 0.00031 + 0.337 * (strategyReturn - regime) + Math.sqrt(1 - 0.337 ** 2) * benchmarkNoise + shock * 0.25;
    rawNet.push(rawNet[index - 1] * (1 + strategyReturn));
    rawBenchmark.push(rawBenchmark[index - 1] * (1 + benchmarkReturn));
  }

  function normalizeSeries(values, target) {
    const correction = Math.log(target / values[values.length - 1]);
    return values.map((value, index) => {
      const progress = index / (values.length - 1);
      return Number((value * Math.exp(correction * progress)).toFixed(3));
    });
  }

  const net = normalizeSeries(rawNet, 164.832);
  const crashIndex = Math.round(pointCount * 0.715);
  const declineStart = crashIndex - 10;
  const recoveryEnd = crashIndex + 15;
  const peakBeforeCrash = Math.max(...net.slice(0, declineStart + 1));
  const exactTrough = peakBeforeCrash * (1 - 0.1186);
  const declineOrigin = net[declineStart];
  const recoveryTarget = net[recoveryEnd];

  for (let index = declineStart; index <= crashIndex; index += 1) {
    const progress = (index - declineStart) / (crashIndex - declineStart);
    net[index] = Number((declineOrigin + (exactTrough - declineOrigin) * (progress * progress)).toFixed(3));
  }
  for (let index = crashIndex + 1; index <= recoveryEnd; index += 1) {
    const progress = (index - crashIndex) / (recoveryEnd - crashIndex);
    net[index] = Number((exactTrough + (recoveryTarget - exactTrough) * (1 - Math.pow(1 - progress, 2))).toFixed(3));
  }
  const benchmark = normalizeSeries(rawBenchmark, 128.4);
  const gross = net.map((value, index) => Number((value + (6.522 * index) / (pointCount - 1)).toFixed(3)));
  let peak = net[0];
  const drawdown = net.map((value) => {
    peak = Math.max(peak, value);
    return Number((((value / peak) - 1) * 100).toFixed(2));
  });

  const startDate = new Date("2024-01-02T00:00:00Z");
  const tradingDates = [];
  const cursor = new Date(startDate);
  while (tradingDates.length < pointCount) {
    const day = cursor.getUTCDay();
    if (day !== 0 && day !== 6) tradingDates.push(cursor.toISOString().slice(0, 10));
    cursor.setUTCDate(cursor.getUTCDate() + 1);
  }
  const equity = net.map((value, index) => {
    return {
      date: tradingDates[index],
      net: value,
      gross: gross[index],
      benchmark: benchmark[index],
      drawdown: drawdown[index]
    };
  });

  const candleRandom = mulberry32(9173);
  const candles = [];
  let close = 416.2;
  for (let index = 0; index < 96; index += 1) {
    const drift = index < 25 ? -0.08 : index < 58 ? 0.29 : index < 76 ? 0.1 : -0.17;
    const open = close + (candleRandom() - 0.5) * 0.55;
    close = Math.max(398, open + drift + (candleRandom() - 0.46) * 1.35);
    candles.push({
      index,
      time: `${String(9 + Math.floor((index * 5 + 30) / 60)).padStart(2, "0")}:${String((index * 5 + 30) % 60).padStart(2, "0")}`,
      open: Number(open.toFixed(2)),
      high: Number((Math.max(open, close) + candleRandom() * 0.8).toFixed(2)),
      low: Number((Math.min(open, close) - candleRandom() * 0.8).toFixed(2)),
      close: Number(close.toFixed(2)),
      volume: Math.round(1800 + candleRandom() * 7600)
    });
  }

  const trades = [
    { id: "T-0241", date: "2026-08-14", symbol: "SPY", side: "LONG", entry: 421.36, exit: 429.82, pnl: 11840, returnPct: 2.01, duration: "3h 25m", result: "best", entryIndex: 27, addIndex: 34, partialIndex: 61, exitIndex: 68, note: "개장 후 과매도 회복과 breadth 확산이 동시에 확인된 추세 복귀 거래" },
    { id: "T-0238", date: "2026-08-07", symbol: "QQQ", side: "SHORT", entry: 472.18, exit: 466.72, pnl: 7640, returnPct: 1.16, duration: "1h 50m", result: "normal", entryIndex: 31, addIndex: 39, partialIndex: 57, exitIndex: 64, note: "변동성 확대와 단기 모멘텀 붕괴가 겹친 평균 회귀 구간" },
    { id: "T-0229", date: "2026-07-21", symbol: "SPY", side: "LONG", entry: 427.64, exit: 423.72, pnl: -5820, returnPct: -0.92, duration: "52m", result: "worst", entryIndex: 29, addIndex: null, partialIndex: null, exitIndex: 43, note: "breadth 반등이 이어지지 않아 시간 손절과 가격 손절이 함께 작동" },
    { id: "T-0225", date: "2026-07-10", symbol: "IWM", side: "LONG", entry: 215.42, exit: 217.71, pnl: 3910, returnPct: 1.06, duration: "2h 10m", result: "normal", entryIndex: 24, addIndex: 36, partialIndex: 55, exitIndex: 63, note: "대형주 대비 상대강도 개선과 유동성 회복을 포착" },
    { id: "T-0216", date: "2026-06-24", symbol: "QQQ", side: "LONG", entry: 459.83, exit: 466.04, pnl: 8960, returnPct: 1.35, duration: "4h 05m", result: "normal", entryIndex: 22, addIndex: 32, partialIndex: 62, exitIndex: 71, note: "추세 필터 통과 후 장중 변동성 수축 돌파에 진입" }
  ];

  window.QUANT_DATA = {
    synthetic: true,
    algorithm: {
      name: "Adaptive Breadth Momentum",
      shortName: "ABM-04",
      version: "v2.4.1",
      status: "Research validated",
      mode: "백테스트",
      universe: "미국 지수 ETF · SPY / QQQ / IWM",
      period: "2024.01.02 — 2026.08.14",
      interval: "5분봉 · 일별 리밸런싱",
      direction: "Long / Short",
      updatedAt: "2026.08.22 21:10 KST",
      description: "시장 내부 확산도와 단기 가격 모멘텀의 괴리를 이용해 지수 ETF의 장중 추세 복귀 구간을 찾습니다. 변동성 국면에 따라 진입 임계값과 포지션 크기를 조절하고, 유동성이 얕거나 지표 간 합의가 약한 구간은 거래하지 않습니다. 모든 포지션은 당일 청산하며 비용과 슬리피지를 성과에 반영합니다.",
      hypothesis: "지수 가격보다 구성 종목의 상승·하락 확산도가 먼저 방향을 바꾸는 구간이 존재하며, 변동성으로 정규화한 breadth impulse는 단기 추세의 재개 확률을 유의미하게 높인다.",
      rules: [
        "20일 실현 변동성 백분위로 저·중·고 변동성 국면을 분류",
        "5분 advance/decline impulse와 ETF 잔차 모멘텀이 같은 방향일 때 후보 생성",
        "VWAP 이격과 호가 스프레드가 허용 범위일 때 다음 봉 시가에 진입",
        "0.65R에서 40% 부분 청산, 1.4R 목표 또는 신호 반전 시 전량 청산",
        "일 손실 1.8R 또는 세 번의 연속 손실 도달 시 해당 세션 거래 중지"
      ],
      parameters: [
        ["Breadth lookback", "18 bars"],
        ["Momentum half-life", "7 bars"],
        ["Entry z-score", "±1.35"],
        ["Initial risk", "NAV 0.28%"],
        ["Max gross exposure", "1.40×"],
        ["Slippage model", "0.7 × spread + impact"]
      ]
    },
    metrics: {
      netPnl: 648320,
      grossPnl: 713540,
      fees: 38210,
      slippage: 27010,
      cagr: 21.1,
      sharpe: 1.77,
      sortino: 2.67,
      calmar: 1.78,
      maxDrawdown: -11.86,
      winRate: 58.5,
      profitFactor: 1.68,
      volatility: 8.3,
      trades: 241,
      avgWin: 0.94,
      avgLoss: -0.78,
      expectancy: 0.23,
      avgHolding: "2h 18m",
      maxLossStreak: 6,
      turnover: 7.4,
      exposure: 38.2,
      fillRate: 96.8,
      excessReturn: 36.4,
      correlation: 0.41
    },
    methodology: {
      capital: "$1,000,000",
      benchmark: "SPY Total Return",
      annualization: "252 trading days",
      commission: "$0.0035/share, min $0.35",
      slippage: "spread + square-root market impact",
      validation: "36개월 walk-forward · 6개월 OOS",
      caveat: "표시된 모든 데이터는 UI 검토를 위해 생성한 가상 예시이며 실제 투자 성과가 아닙니다."
    },
    equity,
    candles,
    trades
  };
})();
