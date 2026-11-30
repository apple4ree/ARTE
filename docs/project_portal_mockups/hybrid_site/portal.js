(() => {
  'use strict';

  if (window.location.pathname.endsWith('/agentic-hypothesis-code-v2.html')) {
    const stylesheet = document.createElement('link');
    stylesheet.rel = 'stylesheet';
    stylesheet.href = 'report-chart-first.css?v=20260824-v5';
    document.head.append(stylesheet);
    const reportScript = document.createElement('script');
    reportScript.src = 'report-chart-first.js?v=20260824-v1';
    document.head.append(reportScript);
  }

  let state = null;
  let agentMonitorPreview = null;
  const page = document.body.dataset.page || 'advisor';
  const $ = (id) => document.getElementById(id);
  const esc = (value) => String(value ?? '').replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;').replaceAll("'", '&#039;');
  const text = (value) => String(value ?? '').replace(/\s+/g, ' ').trim();
  const compactText = (value, limit = 260) => {
    const cleaned = text(value);
    return cleaned.length > limit ? `${cleaned.slice(0, limit).trim()}...` : cleaned;
  };
  const compactNumber = (value) => {
    const amount = Number(value || 0);
    if (amount >= 1_000_000) return `${(amount / 1_000_000).toFixed(1)}M`;
    if (amount >= 1_000) return `${(amount / 1_000).toFixed(1)}K`;
    return new Intl.NumberFormat('ko-KR').format(amount);
  };
  const glossary = {
    'market microstructure': '시장 미시구조. 호가, 체결, 유동성, 주문흐름처럼 짧은 시간 가격이 움직이는 내부 구조를 보는 관점입니다.',
    'order imbalance': '호가나 주문흐름이 한쪽으로 치우친 상태입니다. 매수/매도 압력 불균형을 뜻합니다.',
    'lineage': '전략이 어떤 입력, Agent 판단, 후보 생성, 검증, 피드백 과정을 거쳐 현재 버전이 됐는지의 이력입니다.',
    'feature': '전략이 시장 상태를 읽기 위해 쓰는 관측값입니다. 예: spread, volume flow, microprice, OBI.',
    'volume flow': '최근 체결량이나 거래 흐름의 강도입니다. 과열 뒤 멈춤, 체결 둔화, 압력 지속 여부를 볼 때 씁니다.',
    'ask queue depth': '매도 호가 쪽 잔량 깊이입니다. 얇으면 위쪽 가격이 비기 쉬울 수 있지만, 실패 구간에서는 추격 매수 위험도 커집니다.',
    'bucket': 'feature 값을 낮음/중간/높음 같은 구간으로 나눈 것입니다. 구간별 forward return을 비교해 단조성과 안정성을 봅니다.',
    'forward return': '현재 시점 이후 정해진 horizon까지 가격이나 순손익이 얼마나 움직였는지 보는 값입니다.',
    'forward net': '진입 이후 일정 시간 뒤의 비용 차감 순손익입니다.',
    'no-queue': '대기열 체결 순서를 보수적으로 반영하지 않은 가정입니다. 실제 체결보다 낙관적일 수 있습니다.',
    'ExperimentCard': 'Discovery 전에 데이터 역할, 특징과 조건 문법, 탐색 예산, 한 번에 바꿀 축과 중단 조건을 고정하는 실험 계약입니다.',
    'CandidateCard': 'Discovery가 찾은 후보의 규칙, 작동 의미, 반증 조건과 출처를 Verification 전에 동결한 후보 명세입니다.',
    'microprice': '최우선 매수/매도 호가와 잔량 불균형을 반영한 미시 가격입니다.',
    'obi_10': '10단계 호가 잔량 불균형. 수식: (매수 1~10단계 잔량 합 − 매도 1~10단계 잔량 합) ÷ (두 합의 합 + 미세값). 값은 −1~+1이며, +이면 최우선뿐 아니라 여러 단계에 걸친 매수 쏠림, −이면 매도 쏠림을 뜻합니다.',
    'microprice_dev': '마이크로프라이스가 중간가에서 벗어난 정도(bps). 마이크로프라이스 = (매도호가×매수잔량 + 매수호가×매도잔량) ÷ (매수잔량+매도잔량)으로, 잔량이 두꺼운 쪽 반대편으로 끌린 잔량 가중 공정가입니다. 편차 수식: (마이크로프라이스 − 중간가) ÷ 중간가 × 10000. +이면 공정가가 중간가보다 위 = 상방 압력.',
    'microprice_dev_bps': '마이크로프라이스가 중간가에서 벗어난 정도(bps). (마이크로프라이스 − 중간가) ÷ 중간가 × 10000. +이면 잔량 가중 공정가가 중간가보다 위 = 상방 압력.',
    'ask_vacuum': '최근 구간에서 최우선 매도호가 잔량이 줄어든 양만 누적한 값. 수식: 최근 N틱에 대해 Σ max(직전 매도잔량 − 현재 매도잔량, 0) — 잔량이 늘어난 틱은 0으로 무시하고 줄어든 양만 더합니다. 클수록 위쪽 매도 유동성이 빠르게 증발한 상태.',
    'ask_vacuum_100': '최근 100틱 동안 최우선 매도호가 잔량이 줄어든 양만 누적한 값. Σ max(직전 매도잔량 − 현재 매도잔량, 0) over 100 ticks. 클수록 위쪽 매도 유동성이 빠르게 증발.',
    '체결 유동성': '얼마나 크고 활발하게 사고팔 수 있는가를 종합한 점수. 호가에 쌓인 깊이(5단계 총잔량·최우선 매수/매도 잔량), 거래대금, 분당 체결·호가갱신 건수, 틱 수를 각각 표준화해 평균낸 값. 높을수록 유동성이 풍부한 종목.',
    '스프레드 비용': '즉시 거래할 때 드는 비용의 크기와 불안정성을 종합한 점수. 중앙 스프레드, 꼬리(상위 10%) 스프레드, 스프레드 변동성을 표준화해 평균낸 값. 높을수록 진입·청산 시 넘어야 할 비용이 큼.',
    '실현 변동성': '짧은 구간에서 가격(중간가)이 얼마나 크게 흔들리는가를 종합한 점수. 1틱·5틱·20틱 실현변동성, 중간가 범위, 극단 수익(20틱 절대수익 상위 1%)을 표준화해 평균낸 값. 높을수록 단기 진폭이 큼.',
    '실현변동성': '짧은 구간에서 가격(중간가)이 얼마나 크게 흔들리는가. 1틱·5틱·20틱 실현변동성 등을 종합. 높을수록 단기 진폭이 큼.',
    '체결·주문 흐름 활동': '체결·호가·주문 흐름이 얼마나 활발한가를 종합한 점수. 분당 체결·호가갱신·시장 이벤트 건수, 최근 주문흐름 강도를 표준화해 평균낸 값. 높을수록 거래가 바쁜 종목.',
    '흐름 활동': '체결·호가·주문 흐름의 활발함을 종합한 점수. 분당 체결·호가갱신·시장 이벤트 건수, 최근 주문흐름 강도를 표준화해 평균. 높을수록 거래가 바쁨.',
    '매도호가 취약성': '위쪽 매도호가가 얼마나 쉽게 무너지는가를 종합한 점수. 최우선 매도 잔량이 얇을수록, 5단계 중 최우선 비중이 작을수록, 최근 소진·공백이 클수록, 얇은 매도 상태가 자주 나타날수록 높음. 높을수록 작은 매수에도 매도호가가 소진되기 쉬움.',
    '호가 이동성': '호가가 얼마나 자주 위아래로 움직이는가를 종합한 점수. 최우선 매수/매도 호가가 1000틱당 위로·아래로 이동한 빈도를 표준화해 평균낸 값. 높을수록 호가가 자주 바뀌는 종목.',
    'z-표준화': '단위·규모가 다른 여러 지표를 같은 잣대로 비교·군집하기 위해, 각 지표를 평균 0·표준편차 1로 맞추는 정규화. 표준화 후 값은 "그 지표가 유니버스 평균보다 몇 표준편차 위/아래"를 뜻한다(예: +1.63 = 평균보다 1.63σ 위).',
    'held-out': '모델 선택이나 튜닝에 쓰지 않은 별도 검증 구간입니다.',
    'train-only': '평가 구간을 보지 않고 학습 구간만으로 후보를 고르는 방식입니다.',
    'coverage': '검증이 몇 종목, 몇 날짜, 몇 표본에 걸쳐 이뤄졌는지의 범위입니다.',
    'selector': '조건에 따라 어떤 전략을 켜고 끌지 고르는 선택기입니다.',
    'regime': '장중 시간대, 변동성, 추세/횡보 같은 시장 상태 구간입니다.',
    'setup': '거래 후보가 될 만한 사전 시장 상태입니다.',
    'trigger': 'setup 이후 실제 진입을 발생시키는 조건입니다.',
    'gate': '후보를 통과/탈락시키는 검증 기준 또는 필터입니다.',
    'spread': '최우선 매수 호가와 매도 호가의 차이입니다.',
    'liquidity': '원하는 가격에 큰 충격 없이 사고팔 수 있는 유동성입니다.',
    'slippage': '의도한 가격과 실제 체결 가격의 차이입니다.',
    'maker': '호가창에 주문을 걸어 유동성을 공급하는 주문 방식입니다.',
    'taker': '이미 걸린 호가를 즉시 체결해 유동성을 가져가는 주문 방식입니다.',
    'fill': '주문이 실제로 체결되는 것입니다.',
    'fill count': '실제로 발생한 체결 건수입니다. 주문 행동 수나 거래대금 회전율과 같은 값이 아닙니다.',
    'turnover': '일정 기간 얼마나 많은 거래량이나 포지션 변화가 발생했는지 나타내는 회전율입니다. 논문마다 정의가 달라 실제 체결 건수로 바로 환산하면 안 됩니다.',
    'stride': '진입 후보를 검사할 행 사이의 간격입니다. 현재 구현에서는 초 단위 시간이 아니라 데이터 행 개수로 정의됩니다.',
    'decision clock': '전략이 새로운 진입이나 주문 행동을 선택할 수 있는 시점 규칙입니다. 시장 관측 주기나 실제 체결 빈도와는 별개입니다.',
    'snapshot': '특정 순간의 호가장 상태를 한 장면처럼 저장한 데이터입니다. snapshot 사이에서 일어난 주문·취소·체결 순서는 사라질 수 있습니다.',
    'timestamp': '각 관측이 실제로 기록된 시각입니다. 행 번호 간격과 달리 실제 경과 시간을 계산할 수 있습니다.',
    'cooldown': '진입이나 청산 뒤 일정 기간 신규 진입을 막는 규칙입니다. 겹치는 포지션과 과도한 재진입을 제한합니다.',
    'latency': '신호 발생, 주문 전송, 체결 확인 사이의 지연 시간입니다.',
    'tail': '평균을 크게 움직이는 극단적인 일부 거래나 표본입니다.',
    'LOB': 'Limit Order Book. 호가창 데이터입니다.',
    'VAMP': 'Volume Adjusted Mid Price 계열 가격 지표로, 호가 잔량을 반영한 미시 가격 신호입니다.',
    'OBI': 'Order Book Imbalance. 호가 잔량의 매수/매도 불균형입니다.',
    'OFI': 'Order Flow Imbalance. 체결과 호가 변화에서 나온 주문흐름 불균형입니다.',
    'PF': 'Profit Factor. 총이익을 총손실로 나눈 값이며 1보다 크면 이익 쪽이 큽니다.',
    'bps': 'Basis points. 1bp는 0.01%입니다. 23bps는 0.23%입니다.',
    'eval': '평가 구간입니다. 후보가 학습 밖 데이터에서 버티는지 확인합니다.',
    'train': '학습 또는 후보 발굴 구간입니다.',
    'backtest': '과거 데이터로 전략을 실행해 성과를 검증하는 과정입니다.',
    'fee': '거래 수수료입니다. 초단기 전략에서는 수익성을 크게 좌우합니다.',
    'mid': '최우선 매수/매도 호가의 중간 가격입니다.',
    'thin': '호가 잔량이 얇아 작은 주문에도 가격이 움직이기 쉬운 상태입니다.',
    'ask': '매도 호가입니다.',
    'bid': '매수 호가입니다.',
    'rolling': '시간이 지나며 검증 창을 이동시키는 방식입니다.',
    'session': '장중 시간대별 구간입니다.',
    'Optuna': '하이퍼파라미터 탐색 도구입니다. 조건값을 자동으로 찾아봅니다.',
    'KIS': '한국투자증권 API 또는 실거래 연동 환경을 가리킵니다.',
    'exact oracle sweep': '한 진입 시점을 고정한 뒤, 이후 가능한 모든 청산 시점을 계산해 “가장 좋았던 청산 위치”를 찾는 분석입니다. 미래를 보는 후보 생성 도구라서 성능으로 직접 주장하면 안 됩니다.',
    'exact sweep': '가능한 경우를 하나씩 빠짐없이 계산하는 전수 탐색입니다.',
    'oracle': '실제 전략이 알 수 없는 미래 정보를 이용해 “사후적으로 가장 좋았던 선택”을 표시하는 분석용 기준입니다.',
    'oracle exit': '미래 가격을 모두 본 뒤 사후적으로 고른 가장 좋은 청산 위치입니다. 실제 매매 규칙은 아닙니다.',
    'oracle-neighborhood feature': '사후적으로 좋았던 청산 위치 주변에서 반복적으로 보인 시장 특징입니다. 이후 실제 규칙 후보를 만들 때 참고합니다.',
    'oracle-free': '미래를 미리 본 oracle 정보를 쓰지 않고, 그 시점까지 관측된 정보만으로 다시 실행한다는 뜻입니다.',
    'oracle-free replay': '미래를 보지 않는 실제 규칙만으로 과거 데이터를 다시 실행해 보는 검증입니다.',
    'first-fire': '조건이 처음 충족되는 순간 바로 행동하는 규칙입니다. 사후에 가장 좋아 보이는 시점을 고르지 않습니다.',
    'first-fire rule': '정해둔 조건이 처음 켜지는 시점에 청산하거나 진입하는 규칙입니다.',
    'deterministic': 'LLM 판단이나 임의 선택 없이, 같은 입력이면 항상 같은 결과가 나오는 규칙 기반 방식입니다.',
    'deterministic exit rule': '미리 정한 조건으로만 청산하는 규칙입니다. 미래 가격을 보고 청산 위치를 고르지 않습니다.',
    'full-universe': '일부 종목만 골라 보지 않고, 가능한 전체 종목 집합을 대상으로 본다는 뜻입니다.',
    'full-universe no-queue net': '전체 종목에서 대기열 체결 순서를 반영하지 않고 계산한 순손익입니다. 시장 전체 진단용이지 최종 성능값은 아닙니다.',
    'worst100': '가장 나쁘게 나온 거래 100건만 따로 본 표본입니다. 문제 분석에는 유용하지만 선택편향이 커서 성능 주장에는 부적절합니다.',
    'worst100 oracle gap': '가장 나쁜 100건에서 실제 청산 결과와 사후적으로 가장 좋았던 청산 결과의 차이입니다. exit 개선 여지가 있는지 보는 진단값입니다.',
    'lifecycle': '진입 후 거래가 target, stop, timeout, trail 등 어떤 경로로 끝났는지 쪼개 보는 분석입니다.',
    'lifecycle count': '각 거래가 어떤 종료 이유로 끝났는지 센 개수입니다. 예: timeout 몇 건, stop 몇 건.',
    'MFE': 'Maximum Favorable Excursion. 진입 후 청산 전까지 가장 유리하게 움직였던 최대 수익 폭입니다.',
    'MAE': 'Maximum Adverse Excursion. 진입 후 청산 전까지 가장 불리하게 움직였던 최대 손실 폭입니다.',
    'MFE/MAE': '거래 중 최대 유리 움직임과 최대 불리 움직임을 함께 보는 지표입니다. 청산이 늦었는지, 진입이 나빴는지 분리할 때 씁니다.',
    'missed opportunity': '진입 후 수익 기회가 있었지만 현재 청산 규칙이 그 기회를 잡지 못한 경우입니다.',
    'post-exit opportunity': '청산한 뒤에도 가격이 더 유리하게 움직인 경우입니다. 너무 빨리 나왔는지 볼 때 씁니다.',
    'frozen threshold': '검증 전에 기준값을 고정해 두고, 결과를 본 뒤 문턱값을 바꾸지 않는 방식입니다.',
    'frozen threshold 후보': '결과를 본 뒤 조정하지 않도록 기준값을 미리 고정한 후보 규칙입니다.',
    'held-out/OOS': '후보를 만들 때 보지 않은 별도 기간이나 종목에서 다시 검증한다는 뜻입니다.',
    'OOS': 'Out-of-sample. 후보를 만들 때 쓰지 않은 별도 데이터 구간입니다.',
    'liquid 층화': '유동성이 충분한 표본과 부족한 표본을 나눠서 성능이 어디에서만 나오는지 확인하는 방식입니다.',
    'execution gate': '실제로 주문이 체결될 가능성이 낮거나 유동성이 너무 부족한 후보를 걸러내는 검증 관문입니다.',
    'executability': '신호가 좋아 보여도 실제 주문으로 실행 가능한지 보는 성질입니다.',
    'fill plausibility': '해당 가격과 호가 상황에서 실제로 체결됐을 법한지 보는 검증입니다.',
    'haircut': '수익을 일정 비율로 깎아 보수적으로 보는 처리입니다. 여기서는 임의 haircut보다 유동성/체결가능성 검증을 선호합니다.',
    'net bps': '거래 비용을 뺀 뒤의 순손익을 bp 단위로 표시한 값입니다.',
    'conditioned_eval': '특정 조건을 만족하는 경우에만 후보를 평가하는 절차입니다.',
    'robustness gate': '한 기간이나 소수 종목에서만 좋아 보이는 후보를 걸러내는 안정성 검증 기준입니다.',
    'entry_i': '분석 대상이 되는 특정 진입 tick입니다. i번째 진입 시점이라는 뜻으로 쓰입니다.',
    'exit_i': '분석 대상이 되는 특정 청산 tick입니다.',
    'tick': '호가나 체결 데이터가 갱신되는 가장 작은 시간 단위의 관측점입니다.',
    'horizon': '진입 후 어디까지 미래 구간을 볼지 정한 최대 탐색 범위입니다.',
    'price impact': '주문이나 거래 흐름 때문에 가격이 밀리는 정도입니다.',
    'ask vacuum': '매도 호가 쪽 잔량이 비어 있어 가격이 위로 움직이기 쉬운 상태를 비유적으로 부르는 말입니다.',
    'signed flow': '매수 방향인지 매도 방향인지 부호를 붙여 본 주문흐름입니다.',
    'maker buy fill pressure': '매수 maker 주문이 체결될 만한 압력이 커지는 상태를 나타내는 후보 지표입니다.',
    '사후 최적 청산': '미래 가격을 모두 본 뒤 “여기서 팔았으면 가장 좋았다”고 표시한 청산 위치입니다. 실제 전략이 미리 알 수 있는 값은 아니며, 후보를 만들기 위한 힌트입니다.',
    '고정 청산 규칙': '결과를 본 뒤 청산 위치를 고르는 것이 아니라, 미리 정한 조건이 켜지면 그대로 청산하는 규칙입니다.',
    '별도 검증 구간': '후보를 만들 때 보지 않은 기간이나 종목입니다. 여기서도 버텨야 과최적화 가능성이 낮아집니다.',
    '대기열 체결 순서': '같은 가격에 먼저 걸린 주문부터 체결되는 순서입니다. 이 순서를 모르면 실제 체결 가능성을 과대평가할 수 있습니다.',
    '체결 가능성': '신호가 발생했을 때 실제 주문이 원하는 가격에서 체결될 수 있는지의 가능성입니다.',
    '최대 수익/손실 구간': '진입 후 청산 전까지 가장 유리했던 순간과 가장 불리했던 순간을 함께 보는 표현입니다.',
    '청산 경로': '진입 이후 거래가 목표가, 손절, 시간 만료, trailing 청산 등 어떤 이유로 끝났는지의 흐름입니다.',
    '진입 후보': '아직 실전 전략으로 확정되지 않은 진입 조건입니다. 이후 검증과 체결 가능성 확인이 필요합니다.',
    '호가 차이': '최우선 매수 호가와 매도 호가 사이의 가격 차이입니다. 영어로 spread라고도 합니다.',
    '매도 호가': '팔려는 주문이 걸려 있는 가격입니다. ask라고도 합니다.',
    '주문흐름': '시장에 들어오는 매수/매도 주문의 방향과 강도입니다.',
  };
  const glossaryTerms = Object.keys(glossary).sort((a, b) => b.length - a.length);

  const viewForPage = () => page || 'advisor';

  async function loadState() {
    const query = new URLSearchParams({view: viewForPage()});
    if (page === 'llm-minutes') {
      const params = new URLSearchParams(window.location.search);
      const hash = decodeURIComponent((window.location.hash || '').replace(/^#/, ''));
      const id = params.get('id') || hash;
      if (id) query.set('id', id);
    }
    const res = await fetch(`/api/state?${query.toString()}`, {cache: 'no-store'});
    const data = await res.json();
    if (!res.ok || data.ok === false) throw new Error(data.error || `${res.status} ${res.statusText}`);
    state = data;
    if (page === 'llm-minutes') {
      try {
        const monitorRes = await fetch('/api/agent-monitor-preview', {cache: 'no-store'});
        agentMonitorPreview = monitorRes.ok ? await monitorRes.json() : null;
      } catch (_error) {
        agentMonitorPreview = null;
      }
    }
    updateGlobalUpdated();
    routeRender();
  }

  function updateGlobalUpdated() {
    const target = $('globalUpdated');
    if (!target) return;
    const value = state?.meta?.updated_at || '';
    target.textContent = value ? `수정됨 ${value.slice(11, 16)}` : '저장 대기';
  }

  function meetingEntries() {
    const advisor = state?.advisor || {};
    if (Array.isArray(advisor.meetings) && advisor.meetings.length) return advisor.meetings;
    if (advisor.meeting && Object.keys(advisor.meeting).length) return [{id: 'meeting-current', title: '현재 미팅', ...advisor.meeting}];
    return [];
  }

  function selectedMeeting() {
    const params = new URLSearchParams(window.location.search);
    const hash = decodeURIComponent((window.location.hash || '').replace(/^#/, ''));
    const id = params.get('id') || (hash.startsWith('meeting-') ? hash : '');
    const rows = meetingEntries();
    return rows.find((entry) => entry.id === id) || rows[0] || null;
  }

  function renderAdvisor() {
    const target = $('meetingPostList');
    if (!target) return;
    const rows = meetingEntries();
    if (!rows.length) return empty(target, '등록된 미팅 글이 없습니다.');
    target.innerHTML = rows.map((entry) => `
      <article class="meeting-post-row">
        <a href="${esc(entry.href || `meeting.html?id=${encodeURIComponent(entry.id || '')}`)}">
          <span>${esc(entry.date || entry.created_at || '날짜 없음')}</span>
          <strong>${esc(entry.title || '제목 없는 미팅')}</strong>
          <p>${esc(compactText(entry.summary || entry.prep || entry.notes || '요약 없음'))}</p>
        </a>
        <span class="status-pill">${esc(entry.status || '검토 요청')}</span>
      </article>`).join('');
  }

  function renderMeeting() {
    const target = $('todayMeetingPage');
    if (!target) return;
    const meeting = selectedMeeting();
    if (!meeting) return empty(target, '표시할 미팅이 없습니다.');
    const tabs = Array.isArray(meeting.lifecycle_tabs) ? meeting.lifecycle_tabs.filter((tab) => tab && (tab.title || tab.body)) : [];
    const body = tabs.length ? renderTabbedMeeting(tabs) : renderPlainMeeting(meeting);
    target.innerHTML = `
      <article class="meeting-detail">
        <div class="meeting-detail-head">
          <a class="small-btn" href="advisor.html">목록으로</a>
          <div><span>${esc(meeting.date || meeting.created_at || '')}</span><h2>${esc(meeting.title || '미팅')}</h2><p>${esc(meeting.summary || '')}</p></div>
          <span class="status-pill">${esc(meeting.status || '검토 요청')}</span>
        </div>
        ${body}
      </article>`;
    attachMeetingTabs();
  }

  function renderTabbedMeeting(tabs) {
    return `<nav class="meeting-tabbar" aria-label="미팅 섹션">${tabs.map((tab, idx) => `<button class="meeting-tab ${idx === 0 ? 'active' : ''}" type="button" data-tab="${esc(tab.slug || `tab-${idx}`)}">${esc(tab.title || `섹션 ${idx + 1}`)}</button>`).join('')}</nav>
      <div class="meeting-tab-panels">${tabs.map((tab, idx) => `<section class="meeting-tab-panel ${idx === 0 ? 'active' : ''}" data-panel="${esc(tab.slug || `tab-${idx}`)}"><section class="panel meeting-main-markdown"><article class="markdown-body">${renderMarkdown(tab.body || '')}</article></section></section>`).join('')}</div>`;
  }

  function renderPlainMeeting(meeting) {
    const parts = [['미팅 준비', meeting.prep], ['메모', meeting.notes], ['결정 사항', meeting.decisions], ['다음 액션', meeting.next_actions]].filter(([, body]) => String(body || '').trim());
    return `<section class="panel meeting-main-markdown"><article class="markdown-body">${parts.length ? parts.map(([title, body]) => `<h2>${esc(title)}</h2>${renderMarkdown(body)}`).join('') : '<p>본문이 없습니다.</p>'}</article></section>`;
  }

  function attachMeetingTabs() {
    const tabs = [...document.querySelectorAll('[data-tab]')];
    tabs.forEach((tab) => tab.addEventListener('click', () => {
      const key = tab.dataset.tab;
      tabs.forEach((button) => button.classList.toggle('active', button === tab));
      document.querySelectorAll('[data-panel]').forEach((panel) => panel.classList.toggle('active', panel.dataset.panel === key));
    }));
  }

  function renderGenericList() {
    const target = $('pageList');
    if (!target) return;
    const rows = rowsForPage();
    if (!rows.length) return empty(target, '표시할 항목이 없습니다.');
    target.innerHTML = `<div class="readonly-list">${rows.map(renderReadonlyCard).join('')}</div>`;
  }

  function aiReportEntries() {
    const wrap = state?.ai_reports || {};
    return Array.isArray(wrap.entries) ? wrap.entries : [];
  }

  function selectedAiReport(rows) {
    const params = new URLSearchParams(window.location.search);
    const hash = decodeURIComponent((window.location.hash || '').replace(/^#/, ''));
    const id = params.get('id') || hash;
    if (!id) return null;
    return rows.find((entry) => entry.id === id || entry.title === id) || null;
  }

  function renderAiReports() {
    const target = $('aiReports');
    if (!target) return;
    const rows = aiReportEntries();
    if (!rows.length) return empty(target, '등록된 AI 보고서가 없습니다.');
    const current = selectedAiReport(rows);
    target.innerHTML = current ? renderAiReportDetail(current) : renderAiReportBoard(rows);
    attachMeetingTabs();
  }

  function renderAiReportBoard(rows) {
    const sorted = [...rows].sort((a, b) => String(b.date || b.created_at || '').localeCompare(String(a.date || a.created_at || '')));
    return `<section class="meeting-board-shell ai-report-board-shell">
      <div class="panel meeting-post-list-panel">
        <div class="jsec">AI Report Posts</div>
        <h2>AI 보고서 목록</h2>
        <div class="meeting-post-list">${sorted.map((entry) => `
          <article class="meeting-post-row ai-report-post-row">
            <a href="ai-reports.html?id=${encodeURIComponent(entry.id || '')}">
              <span>${esc([entry.date || entry.created_at || '날짜 없음', entry.status].filter(Boolean).join(' · '))}</span>
              <strong>${esc(entry.title || entry.id || '제목 없는 AI 보고서')}</strong>
              <p>${esc(compactText(entry.summary || entry.body || '요약 없음', 230))}</p>
            </a>
            <span class="status-pill">${esc(entry.status || '보고서')}</span>
          </article>`).join('')}</div>
      </div>
    </section>`;
  }

  function renderAiReportDetail(report) {
    const tabs = Array.isArray(report.lifecycle_tabs) ? report.lifecycle_tabs.filter((tab) => tab && (tab.title || tab.body)) : [];
    const body = tabs.length ? renderTabbedMeeting(tabs) : renderPlainAiReport(report);
    return `<article class="meeting-detail ai-report-detail">
      <div class="meeting-detail-head">
        <a class="small-btn" href="ai-reports.html">목록으로</a>
        <div><span>${esc(report.date || report.created_at || '')}</span><h2>${esc(report.title || 'AI 보고서')}</h2><p>${esc(report.summary || '')}</p></div>
        <span class="status-pill">${esc(report.status || '보고서')}</span>
      </div>
      ${body}
    </article>`;
  }

  function renderPlainAiReport(report) {
    const body = report.body || report.notes || report.summary || '';
    const artifacts = report.artifacts ? `<h2>산출물</h2>${renderMarkdown(report.artifacts)}` : '';
    return `<section class="panel meeting-main-markdown"><article class="markdown-body">${body ? renderMarkdown(body) : '<p>본문이 없습니다.</p>'}${artifacts}</article></section>`;
  }

  function renderLlmMinutes() {
    const target = $('pageList');
    if (!target) return;
    const rows = rowsForPage();
    if (!rows.length) return empty(target, '생성된 회의록이 없습니다.');
    const selected = selectedMinutes(rows);
    const minutesState = state?.meeting_minutes || {};
    target.innerHTML = selected ? renderMinutesDetail(selected) : renderMinutesBoard(rows, minutesState.rollup || minutesState);
    if (!selected) bindMinutesAgentMonitor();
  }

  function selectedMinutes(rows) {
    const params = new URLSearchParams(window.location.search);
    const hash = decodeURIComponent((window.location.hash || '').replace(/^#/, ''));
    const key = params.get('id') || hash;
    if (!key) return null;
    return rows.find((row) => row.id === key || row.date === key || row.title === key) || null;
  }

  function minutesHref(item) {
    const id = item.id || item.date || item.title || '';
    return `llm-minutes.html?id=${encodeURIComponent(id)}`;
  }

  function renderMinutesBoard(rows, rollup = {}) {
    const totals = rows.reduce((acc, row) => {
      const metrics = row.metrics || {};
      acc.codex += Number(metrics.codex_sessions || 0);
      acc.claude += Number(metrics.claude_sessions || 0);
      acc.events += Number(metrics.events || 0);
      acc.tools += Number(metrics.tool_calls || 0);
      if (isSessionMinutes(row)) acc.sessionMinutes += 1;
      else acc.meetingMinutes += 1;
      return acc;
    }, {codex: 0, claude: 0, events: 0, tools: 0, sessionMinutes: 0, meetingMinutes: 0});
    return `<section class="minutes-board">
      <div class="minutes-board-head">
        <div>
          <h2>회의록 보드</h2>
          <p>Codex/Claude Code 세션 회의록과 교수님 미팅 회의록을 함께 관리합니다. 카드를 열면 결정 사항, 방향과 목표, 다음 액션을 볼 수 있습니다.</p>
        </div>
        <span class="status-pill">${esc(rows.length)}개</span>
      </div>
      <section class="minutes-kpis board">
        ${minutesKpi('회의록', rows.length)}
        ${minutesKpi('세션 회의록', totals.sessionMinutes)}
        ${minutesKpi('미팅 회의록', totals.meetingMinutes)}
        ${minutesKpi('Codex', totals.codex)}
        ${minutesKpi('Claude', totals.claude)}
      </section>
      ${renderMinutesRollup(rollup)}
      <div class="minutes-board-list">${rows.map(renderMinutesBoardCard).join('')}</div>
    </section>`;
  }

  function renderMinutesRollup(rollup) {
    const trajectory = Array.isArray(rollup?.trajectory) ? rollup.trajectory : [];
    const experiments = Array.isArray(rollup?.experiment_results) ? rollup.experiment_results : [];
    const todos = Array.isArray(rollup?.todo_list) ? rollup.todo_list : [];
    const agentMonitor = renderMinutesAgentMonitor();
    if (!agentMonitor && !trajectory.length && !experiments.length && !todos.length) return '';
    return `<section class="minutes-rollup">
      <div class="minutes-rollup-head">
        <div>
          <h3>누적 회의록 분석</h3>
          <p>${esc(rollup.summary || '회의록 누적본을 기준으로 연구 흐름, 실험 결과, ToDo를 정리합니다.')}</p>
        </div>
        <span class="status-pill">${esc(rollup.updated_at || '갱신 대기')}</span>
      </div>
      ${agentMonitor}
      ${trajectory.length ? `<section class="minutes-rollup-block"><h4>연구 trajectory</h4><div class="minutes-trajectory">${trajectory.slice(-8).map((row) => `
        <article>
          <span>${esc([row.date, row.kind].filter(Boolean).join(' · '))}</span>
          <strong>${esc(row.title || '회의록')}</strong>
          <p>${esc(compactText(row.focus || '', 220))}</p>
        </article>`).join('')}</div></section>` : ''}
      ${experiments.length ? `<section class="minutes-rollup-block"><h4>누적 실험 결과</h4><div class="minutes-result-grid">${experiments.slice(0, 6).map((row) => `
        <article>
          <h4>${esc(row.title || '실험 결과')}</h4>
          <dl>
            <dt>날짜</dt><dd>${esc(row.date || '-')}</dd>
            <dt>결과</dt><dd>${esc(row.result || '')}</dd>
            <dt>근거</dt><dd>${esc(row.evidence || '')}</dd>
            <dt>해석</dt><dd>${esc(row.interpretation || '')}</dd>
          </dl>
        </article>`).join('')}</div></section>` : ''}
      ${todos.length ? `<section class="minutes-rollup-block"><h4>누적 ToDo</h4><div class="minutes-todo-list">${todos.slice(0, 12).map((row) => `
        <article class="${esc(row.priority || 'normal')}">
          <span>${esc([row.priority === 'high' ? '중요' : '일반', row.source].filter(Boolean).join(' · '))}</span>
          <strong>${esc(row.task || '')}</strong>
          <p>${esc((row.dates || []).slice(0, 4).join(', '))}</p>
        </article>`).join('')}</div></section>` : ''}
    </section>`;
  }

  function renderMinutesAgentMonitor() {
    const sessions = Array.isArray(agentMonitorPreview?.sessions) ? agentMonitorPreview.sessions : [];
    const tasks = Array.isArray(agentMonitorPreview?.tasks) ? agentMonitorPreview.tasks : [];
    if (!sessions.length || !tasks.length) return '';
    const sessionsByKey = new Map(sessions.map((session) => [session.key, session]));
    const first = sessionsByKey.get(tasks[0]?.sessionKey) || sessions[0];
    const viewerUrl = `mindwalk-preview.html?session=${encodeURIComponent(first.key)}&embed=1`;
    const generated = agentMonitorPreview.generated_at
      ? new Date(agentMonitorPreview.generated_at).toLocaleString('ko-KR')
      : '생성 시각 미상';
    return `<section class="minutes-rollup-block minutes-agent-monitor">
      <div class="minutes-agent-monitor-head">
        <div>
          <span class="minutes-agent-kicker">회의록 × 업무 × 실행 경로</span>
          <h4>Agent Work Monitor</h4>
          <p>회의에서 정한 일이 Codex와 Claude Code를 거쳐 어떤 파일 탐색·수정·검증으로 이어졌는지 재생합니다.</p>
        </div>
        <div class="minutes-agent-actions">
          <span>매일 00:05 갱신 · 추가 토큰 없음</span>
          <a class="guide" href="mindwalk-guide.html">사용 설명서</a>
          <a id="minutesAgentOpen" href="${viewerUrl}" target="_blank" rel="noopener">전체 화면 ↗</a>
        </div>
      </div>
      <div class="minutes-agent-tasks">${tasks.map((task, index) => {
        const session = sessionsByKey.get(task.sessionKey) || {};
        const actions = session.actions || {};
        const metrics = session.metrics || {};
        return `<button class="minutes-agent-task${index === 0 ? ' active' : ''}" type="button" data-agent-session="${esc(task.sessionKey)}">
          <span class="minutes-agent-source">${session.harness === 'codex' ? 'Codex' : 'Claude Code'}</span>
          <strong>${esc(task.title || session.title || '에이전트 업무')}</strong>
          <p>${esc(compactText(task.summary || session.summary || '', 150))}</p>
          <span class="minutes-agent-metrics">
            <i>${esc(session.eventCount || 0)} events</i>
            <i>검증 ${esc(actions.verify || 0)}</i>
            <i>토큰 ${esc(compactNumber(session.tokens?.total))}</i>
            <i class="${Number(metrics.edits_after_last_verify || 0) === 0 ? 'ok' : 'warn'}">검증 후 수정 ${esc(metrics.edits_after_last_verify || 0)}</i>
          </span>
        </button>`;
      }).join('')}</div>
      <div class="minutes-agent-viewer-head">
        <div><strong id="minutesAgentTitle">${esc(first.title || '세션 실행 경로')}</strong><span id="minutesAgentMeta">${esc([first.harness, first.model, `${first.eventCount || 0} events`].filter(Boolean).join(' · '))}</span></div>
        <span>${esc(generated)} 스냅샷</span>
      </div>
      <div class="minutes-agent-viewer"><iframe id="minutesAgentFrame" src="${viewerUrl}" title="Mindwalk 에이전트 작업 경로" loading="lazy"></iframe></div>
    </section>`;
  }

  function bindMinutesAgentMonitor() {
    const root = document.querySelector('.minutes-agent-monitor');
    if (!root || !agentMonitorPreview) return;
    const sessions = new Map((agentMonitorPreview.sessions || []).map((session) => [session.key, session]));
    root.querySelectorAll('[data-agent-session]').forEach((button) => {
      button.addEventListener('click', () => {
        const key = button.dataset.agentSession;
        const session = sessions.get(key);
        if (!session) return;
        root.querySelectorAll('[data-agent-session]').forEach((item) => item.classList.toggle('active', item === button));
        const url = `mindwalk-preview.html?session=${encodeURIComponent(key)}&embed=1`;
        const frame = $('minutesAgentFrame');
        const open = $('minutesAgentOpen');
        const title = $('minutesAgentTitle');
        const meta = $('minutesAgentMeta');
        if (frame) frame.src = url;
        if (open) open.href = url;
        if (title) title.textContent = session.title || '세션 실행 경로';
        if (meta) meta.textContent = [session.harness, session.model, `${session.eventCount || 0} events`].filter(Boolean).join(' · ');
      });
    });
  }

  function isSessionMinutes(item) {
    const kind = text(item.minutes_kind || item.type).toLowerCase();
    return /세션|llm|codex|claude/.test(kind) || Boolean(item.metrics?.codex_sessions || item.metrics?.claude_sessions);
  }

  function minutesKindLabel(item) {
    if (item.minutes_kind) return item.minutes_kind;
    return isSessionMinutes(item) ? '세션 회의록' : (item.type || '미팅 회의록');
  }

  function renderMinutesBoardCard(item) {
    const metrics = item.metrics || {};
    const workstreams = Array.isArray(item.workstreams) ? item.workstreams : [];
    const title = item.title || item.id || '회의록';
    const chips = isSessionMinutes(item)
      ? [
          ['Codex', metrics.codex_sessions ?? '-'],
          ['Claude', metrics.claude_sessions ?? '-'],
          ['Events', metrics.events ?? '-'],
        ]
      : [
          ['분량', metrics.duration_min ? `${metrics.duration_min}분` : '-'],
          ['참석자', metrics.participants ?? '-'],
          ['액션', (item.next_actions || []).length || '-'],
        ];
    return `<a class="minutes-board-card" href="${minutesHref(item)}">
      <div class="readonly-meta">${esc([item.date, minutesKindLabel(item), item.status].filter(Boolean).join(' · '))}</div>
      <strong>${esc(title)}</strong>
      <p>${esc(compactText(item.summary || '', 180))}</p>
      <div class="metric-chip-row">
        ${chips.map(([key, value]) => `<span><b>${esc(key)}</b>${esc(value)}</span>`).join('')}
      </div>
      ${workstreams.length ? `<div class="minutes-card-tags">${workstreams.slice(0, 3).map((item) => `<span>${esc(item.title || '작업')}</span>`).join('')}</div>` : ''}
    </a>`;
  }

  function renderMinutesDetail(item) {
    return `<a class="algo-back" href="llm-minutes.html">← 회의록 보드</a><div class="minutes-list">${renderMinutesEntry(item)}</div>`;
  }

  function renderMinutesEntry(item) {
    if (!isSessionMinutes(item)) return renderMeetingMinutesEntry(item);
    return renderSessionMinutesEntry(item);
  }

  function renderSessionMinutesEntry(item) {
    const metrics = item.metrics || {};
    return `<article class="minutes-entry">
      <header class="minutes-head">
        <div>
          <div class="readonly-meta">${esc([item.date, minutesKindLabel(item), item.status].filter(Boolean).join(' · '))}</div>
          <h2>${esc(item.title || item.id || '회의록')}</h2>
          <p>${esc(item.summary || '')}</p>
        </div>
        <span class="status-pill">${esc(minutesKindLabel(item))}</span>
      </header>
      ${minutesKpiSection(item)}
      ${minutesGlossary(item)}
      ${minutesSection('결정 사항', item.decisions)}
      ${minutesSection('변경/처리 내용', item.changes)}
      ${minutesDirection(item.research_direction)}
      ${minutesSection('연구/실험 요약', item.research_summary)}
      ${minutesResearchFigures(item.research_figures)}
      ${minutesResearchResults(item.research_results)}
      ${minutesResearchThreads(item.research_threads)}
      ${minutesWorkstreams(item.workstreams)}
      ${minutesSection('리스크와 확인 필요 사항', item.risks)}
      ${minutesSection('다음 액션', item.next_actions)}
      ${minutesSessions(item.sessions)}
    </article>`;
  }

  function renderMeetingMinutesEntry(item) {
    return `<article class="minutes-entry meeting-minutes-entry">
      <header class="minutes-head">
        <div>
          <div class="readonly-meta">${esc([item.date, minutesKindLabel(item), item.status].filter(Boolean).join(' · '))}</div>
          <h2>${esc(item.title || item.id || '미팅 회의록')}</h2>
          <p>${esc(item.summary || '')}</p>
        </div>
        <span class="status-pill">${esc(minutesKindLabel(item))}</span>
      </header>
      ${minutesKpiSection(item)}
      ${minutesGlossary(item)}
      ${meetingDirection(item.research_direction)}
      ${meetingDiscussionAnalysis(item.discussion_analysis)}
      ${meetingTodoGrid(item)}
      ${minutesSection('결정 사항', item.decisions)}
      ${meetingWorkstreams(item.workstreams)}
      ${meetingDiscussionEvidence(item)}
    </article>`;
  }

  function minutesKpi(label, value) {
    return `<article><span>${esc(label)}</span><b>${esc(value ?? '-')}</b></article>`;
  }

  function minutesKpiSection(item) {
    const metrics = item.metrics || {};
    if (isSessionMinutes(item)) {
      return `<section class="minutes-kpis">
        ${minutesKpi('Codex', metrics.codex_sessions)}
        ${minutesKpi('Claude', metrics.claude_sessions)}
        ${minutesKpi('이벤트', metrics.events)}
        ${minutesKpi('사용자 메시지', metrics.user_messages)}
        ${minutesKpi('도구 호출', metrics.tool_calls)}
      </section>`;
    }
    return `<section class="minutes-kpis">
      ${minutesKpi('참석자', metrics.participants)}
      ${minutesKpi('분량', metrics.duration_min ? `${metrics.duration_min}분` : '-')}
      ${minutesKpi('결정', (item.decisions || []).length)}
      ${minutesKpi('액션', (item.next_actions || []).length)}
      ${minutesKpi('주요 논점', (item.workstreams || []).length)}
    </section>`;
  }

  function minutesSection(title, items) {
    const rows = Array.isArray(items) ? items.filter(Boolean) : [];
    if (!rows.length) return '';
    return `<section class="minutes-section">
      <h3>${esc(title)}</h3>
      <ul>${rows.map((item) => `<li>${esc(item)}</li>`).join('')}</ul>
    </section>`;
  }

  function minutesDirection(items) {
    const rows = Array.isArray(items) ? items.filter(Boolean) : [];
    if (!rows.length) return '';
    return `<section class="minutes-section minutes-direction">
      <h3>방향과 목표</h3>
      <div class="minutes-result-grid">${rows.map((item) => `
        <article>
          <h4>${esc(item.title || '방향')}</h4>
          <dl>
            <dt>목표</dt><dd>${esc(item.goal || '')}</dd>
            <dt>개선 방향</dt><dd>${esc(item.improvement || '')}</dd>
            <dt>이유</dt><dd>${esc(item.why || '')}</dd>
          </dl>
        </article>`).join('')}</div>
    </section>`;
  }

  function meetingDirection(items) {
    const rows = Array.isArray(items) ? items.filter(Boolean) : [];
    if (!rows.length) return '';
    return `<section class="minutes-section minutes-direction">
      <h3>현재 밀고 갈 것</h3>
      <div class="minutes-result-grid">${rows.map((item) => `
        <article>
          <h4>${esc(item.title || '방향')}</h4>
          <dl>
            <dt>목표</dt><dd>${esc(item.goal || '')}</dd>
            <dt>밀고 갈 방향</dt><dd>${esc(item.improvement || '')}</dd>
            <dt>이유</dt><dd>${esc(item.why || '')}</dd>
          </dl>
        </article>`).join('')}</div>
    </section>`;
  }

  function meetingTodoGrid(item) {
    const blocks = [
      ['해야 할 것', item.next_actions, 'next'],
      ['현재 부족한 것', item.risks, 'risk'],
      ['개선해야 할 것', item.changes, 'improve'],
    ].filter(([, rows]) => Array.isArray(rows) && rows.length);
    if (!blocks.length) return '';
    return `<section class="minutes-section">
      <h3>실행 정리</h3>
      <div class="minutes-workstreams meeting-action-grid">${blocks.map(([title, rows, tone]) => `
        <article class="${esc(tone)}">
          <div class="minutes-workstream-top"><strong>${esc(title)}</strong><span>${esc(rows.length)}개</span></div>
          <ul>${rows.map((row) => `<li>${esc(row)}</li>`).join('')}</ul>
        </article>`).join('')}</div>
    </section>`;
  }

  function meetingDiscussionAnalysis(items) {
    const rows = Array.isArray(items) ? items.filter(Boolean) : [];
    if (!rows.length) return '';
    return `<section class="minutes-section">
      <h3>논의 내용 상세 분석</h3>
      <div class="minutes-result-grid">${rows.map((item) => `
        <article>
          <h4>${esc(item.title || '분석')}</h4>
          <dl>
            <dt>쟁점</dt><dd>${esc(item.issue || '')}</dd>
            <dt>분석</dt><dd>${esc(item.analysis || '')}</dd>
            <dt>의미</dt><dd>${esc(item.implication || '')}</dd>
            <dt>조치</dt><dd>${esc(item.action || '')}</dd>
          </dl>
        </article>`).join('')}</div>
    </section>`;
  }

  function meetingWorkstreams(items) {
    const rows = Array.isArray(items) ? items.filter(Boolean) : [];
    if (!rows.length) return '';
    return `<section class="minutes-section">
      <h3>논의 축</h3>
      <div class="minutes-workstreams">${rows.map((item) => `
        <article>
          <div class="minutes-workstream-top"><strong>${esc(item.title || '논의')}</strong><span>${esc(item.session_count ?? 1)}개</span></div>
          <p>${esc(item.topic || '')}</p>
          ${(item.actions || []).length ? `<ul>${item.actions.map((action) => `<li>${esc(action)}</li>`).join('')}</ul>` : ''}
        </article>`).join('')}</div>
    </section>`;
  }

  function meetingDiscussionEvidence(item) {
    const resultRows = Array.isArray(item.research_results) ? item.research_results.filter(Boolean) : [];
    const threadRows = Array.isArray(item.research_threads) ? item.research_threads.filter(Boolean) : [];
    if (!resultRows.length && !threadRows.length && !item.body) return '';
    return `<section class="minutes-section">
      <h3>논의 근거와 세부 메모</h3>
      ${resultRows.length ? `<div class="minutes-result-grid">${resultRows.map((row) => `
        <article>
          <h4>${esc(row.title || '근거')}</h4>
          <dl>
            <dt>요지</dt><dd>${esc(row.result || '')}</dd>
            <dt>근거</dt><dd>${esc(row.evidence || '')}</dd>
            <dt>해석</dt><dd>${esc(row.interpretation || '')}</dd>
            <dt>주의</dt><dd>${esc(row.caveat || '')}</dd>
          </dl>
        </article>`).join('')}</div>` : ''}
      ${threadRows.length ? `<div class="minutes-workstreams">${threadRows.map((row) => `
        <article>
          <div class="minutes-workstream-top"><strong>${esc(row.title || '세부 논점')}</strong><span>${esc(row.status || '메모')}</span></div>
          <p>${esc(row.intent || '')}</p>
          <ul>
            ${row.method ? `<li>${esc(row.method)}</li>` : ''}
            ${row.finding ? `<li>${esc(row.finding)}</li>` : ''}
            ${row.meaning ? `<li>${esc(row.meaning)}</li>` : ''}
          </ul>
        </article>`).join('')}</div>` : ''}
    </section>`;
  }

  function minutesGlossary(item) {
    const haystack = JSON.stringify({
      summary: item.summary,
      decisions: item.decisions,
      changes: item.changes,
      research_direction: item.research_direction,
      research_summary: item.research_summary,
      research_results: item.research_results,
      research_threads: item.research_threads,
      research_figures: item.research_figures,
      risks: item.risks,
      next_actions: item.next_actions,
    }).toLowerCase();
    const priority = [
      '사후 최적 청산', '고정 청산 규칙', '별도 검증 구간', '대기열 체결 순서',
      '체결 가능성', '최대 수익/손실 구간', '청산 경로', '진입 후보',
      '호가 차이', '매도 호가', '주문흐름', 'tick',
      'exact oracle sweep', 'oracle-neighborhood feature', 'oracle-free replay', 'held-out/OOS',
      'full-universe no-queue net', 'worst100 oracle gap', 'lifecycle count', 'execution gate',
      'liquid 층화', 'deterministic exit rule', 'first-fire rule', 'MFE/MAE',
      'no-queue', 'OOS', 'held-out', 'bps', 'PF', 'microprice', 'VAMP', 'OBI',
    ];
    const rows = priority
      .filter((term) => haystack.includes(term.toLowerCase()) && glossary[term])
      .slice(0, 12);
    if (!rows.length) return '';
    return `<section class="minutes-section minutes-glossary">
      <h3>읽기 전 용어</h3>
      <div class="minutes-glossary-grid">${rows.map((term) => `
        <article>
          <strong>${esc(term)}</strong>
          <p>${esc(glossary[term])}</p>
        </article>`).join('')}</div>
    </section>`;
  }

  function minutesWorkstreams(items) {
    const rows = Array.isArray(items) ? items.filter(Boolean) : [];
    if (!rows.length) return '';
    return `<section class="minutes-section">
      <h3>작업 흐름</h3>
      <div class="minutes-workstreams">${rows.map((item) => `
        <article>
          <div class="minutes-workstream-top"><strong>${esc(item.title || '작업')}</strong><span>${esc(item.session_count ?? 0)} 세션</span></div>
          <p>${esc(item.topic || '')}</p>
          ${(item.requests || []).length ? `<div class="minutes-mini-block"><b>요청</b><ul>${item.requests.map((request) => `<li>${esc(request)}</li>`).join('')}</ul></div>` : ''}
          ${(item.actions || []).length ? `<ul>${item.actions.map((action) => `<li>${esc(action)}</li>`).join('')}</ul>` : ''}
        </article>`).join('')}</div>
    </section>`;
  }

  function minutesResearchThreads(items) {
    const rows = Array.isArray(items) ? items.filter(Boolean) : [];
    if (!rows.length) return '';
    return `<section class="minutes-section">
      <h3>연구 흐름</h3>
      <div class="minutes-research-grid">${rows.map((item) => `
        <article>
          <div class="minutes-research-top"><strong>${esc(item.title || '연구 항목')}</strong><span>${esc(item.status || '진행')}</span></div>
          <dl>
            <dt>의도</dt><dd>${esc(item.intent || '')}</dd>
            <dt>방법</dt><dd>${esc(item.method || '')}</dd>
            <dt>관찰</dt><dd>${esc(item.finding || '')}</dd>
            <dt>해석</dt><dd>${esc(item.meaning || '')}</dd>
          </dl>
        </article>`).join('')}</div>
    </section>`;
  }

  function minutesResearchResults(items) {
    const rows = Array.isArray(items) ? items.filter(Boolean) : [];
    if (!rows.length) return '';
    return `<section class="minutes-section">
      <h3>연구 결과</h3>
      <div class="minutes-result-grid">${rows.map((item) => `
        <article>
          <h4>${esc(item.title || '결과')}</h4>
          <dl>
            <dt>결과</dt><dd>${esc(item.result || '')}</dd>
            <dt>근거</dt><dd>${esc(item.evidence || '')}</dd>
            <dt>해석</dt><dd>${esc(item.interpretation || '')}</dd>
            <dt>주의</dt><dd>${esc(item.caveat || '')}</dd>
          </dl>
        </article>`).join('')}</div>
    </section>`;
  }

  function minutesResearchFigures(items) {
    const rows = Array.isArray(items) ? items.filter(Boolean) : [];
    if (!rows.length) return '';
    return `<section class="minutes-section">
      <h3>연구 도식</h3>
      <div class="minutes-figure-grid">${rows.map(renderMinutesFigure).join('')}</div>
    </section>`;
  }

  function renderMinutesFigure(item) {
    const kind = item.kind || 'pipeline';
    const body = kind === 'timeline'
      ? minutesTimelineFigure(item)
      : kind === 'gate'
        ? minutesGateFigure(item)
        : minutesPipelineFigure(item);
    return `<figure class="minutes-figure ${esc(kind)}">
      <figcaption>
        <span>${esc(item.label || 'Figure')}</span>
        <strong>${esc(item.title || '연구 도식')}</strong>
        ${item.caption ? `<p>${esc(item.caption)}</p>` : ''}
      </figcaption>
      ${body}
    </figure>`;
  }

  function minutesPipelineFigure(item) {
    const stages = Array.isArray(item.stages) ? item.stages : [];
    if (!stages.length) return '<div class="minutes-figure-empty">표시할 단계가 없습니다.</div>';
    return `<div class="minutes-pipeline-figure">${stages.map((stage, idx) => `
      <article>
        <b>${idx + 1}</b>
        <strong>${esc(stage.title || `Stage ${idx + 1}`)}</strong>
        <span>${esc(stage.body || '')}</span>
      </article>`).join('')}</div>`;
  }

  function minutesTimelineFigure(item) {
    const segments = Array.isArray(item.segments) ? item.segments : [];
    if (!segments.length) return '<div class="minutes-figure-empty">표시할 구간이 없습니다.</div>';
    return `<div class="minutes-timeline-figure">${segments.map((segment) => `
      <article class="${esc(segment.tone || 'hold')}">
        <i></i>
        <strong>${esc(segment.title || '구간')}</strong>
        <span>${esc(segment.body || '')}</span>
      </article>`).join('')}</div>`;
  }

  function minutesGateFigure(item) {
    const lanes = Array.isArray(item.lanes) ? item.lanes : [];
    if (!lanes.length) return '<div class="minutes-figure-empty">표시할 기준이 없습니다.</div>';
    return `<div class="minutes-gate-figure">${lanes.map((lane) => `
      <article class="${esc(lane.tone || 'mid')}">
        <strong>${esc(lane.title || '기준')}</strong>
        <ul>${(lane.items || []).map((row) => `<li>${esc(row)}</li>`).join('')}</ul>
        <span>${esc(lane.verdict || '')}</span>
      </article>`).join('')}</div>`;
  }

  function minutesSessions(items) {
    const rows = Array.isArray(items) ? items.filter(Boolean) : [];
    if (!rows.length) return '';
    return `<section class="minutes-section">
      <h3>세션 인벤토리</h3>
      <div class="minutes-table-wrap"><table class="minutes-table">
        <thead><tr><th>도구</th><th>시간</th><th>사용자 메시지</th><th>도구 호출</th></tr></thead>
        <tbody>${rows.map((item) => `<tr>
          <td>${esc(item.source || '-')}</td>
          <td>${esc(item.time || '-')}</td>
          <td>${esc(item.user_messages ?? '-')}</td>
          <td>${esc(item.tool_calls ?? '-')}</td>
        </tr>`).join('')}</tbody>
      </table></div>
    </section>`;
  }

  function algorithmRows() {
    return state?.algorithm_board?.entries || [];
  }

  function renderAlgorithmBoard() {
    const rows = algorithmRows();
    const updated = $('algoLastUpdated');
    if (updated) updated.textContent = state?.meta?.updated_at ? `수정됨 ${state.meta.updated_at}` : '수정 시간 없음';
    const selected = selectedAlgorithm(rows);
    const boardView = $('algoBoardView');
    const detailView = $('algoDetailView');
    if (selected && boardView && detailView) {
      boardView.hidden = true;
      detailView.hidden = false;
      renderAlgorithmDetail(selected, rows);
      return;
    }
    if (boardView) boardView.hidden = false;
    if (detailView) {
      detailView.hidden = true;
      detailView.innerHTML = '';
    }
    renderAlgorithmKpis(rows);
    renderAlgorithmStatusBoard(rows);
    renderAlgorithmFamilyBars(rows);
    renderAlgorithmFeatured(rows);
    renderAlgorithmFilters(rows);
    renderAlgorithmTable(rows);
    renderAlgorithmEvidence(rows);
    attachAlgorithmTabs();
  }

  function selectedAlgorithm(rows) {
    const params = new URLSearchParams(window.location.search);
    const id = params.get('id') || decodeURIComponent((window.location.hash || '').replace(/^#/, ''));
    if (!id) return null;
    return rows.find((row) => row.id === id || row.name === id) || null;
  }

  function renderAlgorithmKpis(rows) {
    const target = $('algoKpis');
    if (!target) return;
    const families = new Set(rows.map((row) => text(row.family)).filter(Boolean));
    const live = rows.filter((row) => algoStatusBucket(row) === '실거래 관찰').length;
    const verify = rows.filter((row) => ['검증 중', '재검증 필요'].includes(algoStatusBucket(row))).length;
    const best = rows.map(algoPrimaryMetric).filter((v) => Number.isFinite(v)).sort((a, b) => b - a)[0];
    const cards = [
      ['등록 후보', rows.length, '현재 보드에 남긴 알고리즘'],
      ['검증 큐', verify, '재검증/검증 중 상태'],
      ['실거래 관찰', live, '체결·로그 계측 대상'],
      ['최고 핵심 bps', Number.isFinite(best) ? formatMetric(best) : '-', '후보별 대표 성과'],
      ['계열 수', families.size, '중복되지 않는 family'],
    ];
    target.innerHTML = cards.map(([label, value, desc]) => `
      <article>
        <span>${esc(label)}</span>
        <b>${esc(value)}</b>
        <small>${esc(desc)}</small>
      </article>`).join('');
  }

  function renderAlgorithmStatusBoard(rows) {
    const target = $('algoStatusBoard');
    if (!target) return;
    const groups = groupBy(rows, (row) => algoStatusBucket(row));
    const order = ['실거래 관찰', '검증 중', '재검증 필요', '기타'];
    target.innerHTML = order.filter((label) => groups.has(label)).map((label) => {
      const items = groups.get(label);
      return `<section class="algo-status-col">
        <h3><span class="algo-state-dot ${algoStatusClass(label)}"></span>${esc(label)} <small>${items.length}</small></h3>
        ${items.map((item) => `<a href="${algoDetailHref(item)}" class="algo-mini-row"><strong>${esc(item.name || item.title || item.id || '후보')}</strong><span>${esc(compactText(item.hypothesis || item.evidence || '', 86))}</span></a>`).join('')}
      </section>`;
    }).join('') || '<div class="empty-card">등록된 후보가 없습니다.</div>';
  }

  function renderAlgorithmFamilyBars(rows) {
    const target = $('algoFamilyBars');
    if (!target) return;
    if (!rows.length) return empty(target, '표시할 계열이 없습니다.');
    const counts = [...groupBy(rows, (row) => text(row.family) || '미분류').entries()]
      .sort((a, b) => b[1].length - a[1].length);
    const max = Math.max(...counts.map(([, items]) => items.length), 1);
    target.innerHTML = counts.map(([family, items]) => `
      <div class="algo-bar-row">
        <span>${esc(family)}</span>
        <div class="algo-bar-track"><i style="width:${Math.max(8, (items.length / max) * 100)}%"></i></div>
        <b>${items.length}</b>
      </div>`).join('');
  }

  function renderAlgorithmFeatured(rows) {
    const target = $('algoFeatured');
    if (!target) return;
    const ranked = rows.filter(isFeaturedEligible).sort((a, b) => algoRankScore(b) - algoRankScore(a)).slice(0, 3);
    if (!ranked.length) return empty(target, '우선 검토 후보가 없습니다.');
    target.innerHTML = ranked.map((row) => `
      <a id="${esc(row.id || '')}" href="${algoDetailHref(row)}" class="algo-feature-card">
        <div class="readonly-meta">${esc([row.date, row.market, row.family].filter(Boolean).join(' · '))}</div>
        <h3>${esc(row.name || row.title || row.id || '후보')}</h3>
        <div class="metric-chip-row">${renderAlgoMetricChips(row, 5)}</div>
        <p>${esc(compactText(row.hypothesis || row.evidence || '', 220))}</p>
        <div class="algo-card-foot">
          <span class="status-pill ${algoStatusClass(row)}">${esc(algoStatusLabel(row))}</span>
          <span>${esc(compactText(row.market || row.family || '', 110))}</span>
        </div>
      </a>`).join('');
  }

  function renderAlgorithmFilters(rows) {
    const statusTarget = $('algoStatusFilter');
    const familyTarget = $('algoFamilyFilter');
    if (!statusTarget || !familyTarget) return;
    const statuses = ['전체', ...new Set(rows.map((row) => algoStatusBucket(row)).filter(Boolean))];
    const families = ['전체', ...new Set(rows.map((row) => text(row.family)).filter(Boolean))];
    statusTarget.innerHTML = statuses.map((label, idx) => `<button class="${idx === 0 ? 'active' : ''}" type="button" data-filter-kind="status" data-filter-value="${esc(label)}">${esc(label)}</button>`).join('');
    familyTarget.innerHTML = families.map((label, idx) => `<button class="${idx === 0 ? 'active' : ''}" type="button" data-filter-kind="family" data-filter-value="${esc(label)}">${esc(compactText(label, 22))}</button>`).join('');
    document.querySelectorAll('[data-filter-kind]').forEach((button) => button.addEventListener('click', () => {
      const parent = button.parentElement;
      parent.querySelectorAll('button').forEach((item) => item.classList.toggle('active', item === button));
      renderAlgorithmTable(rows);
      renderAlgorithmStrategyCards(rows);
      applyGlossaryTooltips($('algoBoardView'));
    }));
    renderAlgorithmStrategyCards(rows);
  }

  function filteredAlgorithmRows(rows) {
    const status = document.querySelector('[data-filter-kind="status"].active')?.dataset.filterValue || '전체';
    const family = document.querySelector('[data-filter-kind="family"].active')?.dataset.filterValue || '전체';
    return rows.filter((row) => {
      if (status !== '전체' && algoStatusBucket(row) !== status) return false;
      if (family !== '전체' && text(row.family) !== family) return false;
      return true;
    }).sort((a, b) => algoRankScore(b) - algoRankScore(a));
  }

  function renderAlgorithmStrategyCards(rows) {
    const target = $('algoStrategyCards');
    if (!target) return;
    const filtered = filteredAlgorithmRows(rows);
    target.innerHTML = filtered.map((row) => {
      const primary = algoPrimaryMetric(row);
      const pf = algoMetric(row, ['profit_factor', 'pf']);
      return `<a class="algo-strategy-card" href="${algoDetailHref(row)}">
        <div class="algo-strategy-top">
          <strong>${esc(row.name || row.title || row.id || '후보')}</strong>
          <span class="algo-badge ${algoStatusClass(row)}">${esc(algoStatusLabel(row))}</span>
        </div>
        <p>${esc(compactText(row.hypothesis || row.why_profit || '', 150))}</p>
        <div class="algo-strategy-meta">
          <span>${esc(row.family || '미분류')}</span>
          <span>${esc(row.market || '시장 없음')}</span>
        </div>
        <div class="algo-strategy-pnl">
          <div><span>대표 bps</span><b class="${metricClass(primary)}">${esc(formatMetric(primary))}</b></div>
          <div><span>PF</span><b>${esc(formatMetric(pf, 2))}</b></div>
        </div>
        ${renderAlgoMetricSpark(row)}
      </a>`;
    }).join('') || '<div class="empty-card">조건에 맞는 후보가 없습니다.</div>';
  }

  function renderAlgorithmTable(rows) {
    const target = $('algoTableBody');
    if (!target) return;
    const filtered = filteredAlgorithmRows(rows);
    const count = $('algoTableCount');
    if (count) count.textContent = `${filtered.length} / ${rows.length} 후보`;
    target.innerHTML = filtered.map((row) => `
      <tr>
        <td><a href="${algoDetailHref(row)}"><strong>${esc(row.name || row.title || row.id || '후보')}</strong><small>${esc(row.market || '')}</small></a></td>
        <td><span class="algo-badge ${algoStatusClass(row)}">${esc(algoStatusLabel(row))}</span></td>
        <td>${esc(row.family || '-')}</td>
        <td class="${metricClass(algoPrimaryMetric(row))}">${esc(formatMetric(algoPrimaryMetric(row)))}</td>
        <td>${esc(formatMetric(algoMetric(row, ['profit_factor', 'pf']), 2))}</td>
        <td>${esc(row.metrics?.coverage || row.metrics?.eval_positive || row.metrics?.train_eval_positive || '-')}</td>
      </tr>`).join('') || '<tr><td colspan="6">조건에 맞는 후보가 없습니다.</td></tr>';
  }

  function renderAlgorithmEvidence(rows) {
    const target = $('algoEvidenceGrid');
    if (!target) return;
    if (!rows.length) return empty(target, '근거를 표시할 후보가 없습니다.');
    target.innerHTML = rows.map((row) => `
      <article class="algo-card algo-evidence-card">
        <div class="readonly-meta">${esc([row.date, row.market, row.family].filter(Boolean).join(' · '))}</div>
        <h2><a href="${algoDetailHref(row)}">${esc(row.name || row.title || row.id || '후보')}</a></h2>
        <section>
          <h3>수익 가설</h3>
          <p>${esc(compactText(row.why_profit || row.hypothesis || '', 360))}</p>
        </section>
        <section>
          <h3>근거</h3>
          <p>${esc(compactText(row.evidence || '', 360))}</p>
        </section>
        <section>
          <h3>리스크</h3>
          <p>${esc(compactText(row.risk || '', 360))}</p>
        </section>
        <div class="metric-chip-row">${renderAlgoMetricChips(row, 8)}</div>
      </article>`).join('');
  }

  function attachAlgorithmTabs() {
    document.querySelectorAll('[data-algo-tab]').forEach((tab) => tab.addEventListener('click', () => {
      const key = tab.dataset.algoTab;
      document.querySelectorAll('[data-algo-tab]').forEach((button) => button.classList.toggle('active', button === tab));
      document.querySelectorAll('[data-algo-panel]').forEach((panel) => panel.classList.toggle('active', panel.dataset.algoPanel === key));
    }));
  }

	  function renderAlgorithmDetail(row, rows) {
    const target = $('algoDetailView');
    if (!target) return;
    const title = row.name || row.title || row.id || '알고리즘';
    const primary = algoPrimaryMetric(row);
    const pf = algoMetric(row, ['profit_factor', 'pf']);
    const heldout = algoMetric(row, ['heldout_mean_bps']);
    const sample = algoSampleMetric(row);
    const metrics = row.metrics || {};
    const related = rows.filter((item) => item !== row).slice(0, 3);
    target.innerHTML = `
      <a class="algo-back" href="algorithm-board.html">← 수익 알고리즘 보드</a>
      <section class="algo-detail-head">
        <div>
          <div class="readonly-meta">${esc([row.date, row.market, row.family].filter(Boolean).join(' · '))}</div>
          <h1>${esc(title)}</h1>
          <p>${esc(compactText(row.hypothesis || row.why_profit || '', 360))}</p>
          <div class="algo-detail-badges">
            <span class="algo-badge ${algoStatusClass(row)}">${esc(algoStatusLabel(row))}</span>
            <span class="algo-badge neutral">${esc(row.family || '미분류')}</span>
            <span class="algo-badge neutral">${esc(row.market || '시장 없음')}</span>
          </div>
        </div>
      </section>

      <section class="algo-market-layout">
        <article class="algo-market-chart">
          <div class="algo-chart-head">
            <div>
              <span>Primary Chart</span>
              <h2>대표 차트와 거래 구간</h2>
            </div>
            <span class="algo-badge ${algoStatusClass(row)}">${esc(algoStatusLabel(row))}</span>
          </div>
          ${renderAlgoLeadChart(row)}
        </article>
        <aside class="algo-market-side">
          <section>
            <h3>핵심 지표</h3>
            <div class="algo-market-metrics">
              ${algoDetailKpi('대표 bps', formatMetric(primary), metricClass(primary), algoPrimaryMetricLabel(row))}
              ${algoDetailKpi('Profit Factor', formatMetric(pf, 2), '', '1 초과면 이익 거래 우세')}
              ${algoDetailKpi('Held-out', formatMetric(heldout), metricClass(heldout), '별도 기간 재현성')}
              ${algoDetailKpi('표본/커버리지', sample || '-', '', 'coverage, n, promoted 등')}
            </div>
          </section>
          <section>
            <h3>현재 해석</h3>
            <p>${esc(compactText(row.evidence || row.why_profit || row.hypothesis || '해석 설명이 필요합니다.', 320))}</p>
          </section>
          <section>
            <h3>리스크</h3>
            <p>${esc(compactText(row.risk || 'held-out, 체결 가능성, tail 의존 여부를 추가 확인해야 합니다.', 260))}</p>
          </section>
        </aside>
      </section>

	      <div class="algo-detail-trio">
	        <article class="gain"><span>수익 가설</span><p>${esc(compactText(row.why_profit || row.hypothesis || '', 220))}</p></article>
	        <article class="fail"><span>실패 조건</span><p>${esc(compactText(row.risk || '리스크 설명이 필요합니다.', 220))}</p></article>
	        <article class="ops"><span>현재 판정</span><p>${esc(compactText([algoStatusLabel(row), row.verdict, row.promotion_state, row.risk].filter(Boolean).join(' · ') || '판정 정보가 필요합니다.', 220))}</p></article>
	      </div>

	      <section class="algo-detail-section">
	        <h2><span>①</span>5분 설명</h2>
	        ${renderFiveMinuteBrief(row)}
	      </section>

	      <section class="algo-detail-section">
	        <h2><span>②</span>생성·검증 흐름</h2>
	        ${renderAlgorithmLineage(row)}
	      </section>

	      <section class="algo-detail-section">
	        <h2><span>③</span>단계별 데이터 흐름</h2>
	        ${renderAlgorithmDataFlow(row)}
	      </section>

	      <section class="algo-detail-section">
	        <h2><span>④</span>Feature 실증 보고서</h2>
	        ${renderFeatureEvidenceReport(row)}
	      </section>

	      <section class="algo-detail-section">
	        <h2><span>⑤</span>Interactive Investigation</h2>
	        ${renderInvestigationPanel(row)}
	      </section>

	      <section class="algo-detail-section">
	        <h2><span>⑥</span>차트 해석</h2>
	        ${renderVisualInsights(row, {skipFirstArtifact: true})}
	      </section>

	      <section class="algo-detail-section">
	        <h2><span>⑦</span>평가 손익 분해</h2>
	        <div class="algo-pnl-layout">
	          <article class="algo-card">
	            <h3>성과 구성</h3>
            <div class="algo-waterfall">${renderAlgoWaterfall(row)}</div>
          </article>
          <article class="algo-card">
            <h3>핵심 지표</h3>
            <div class="metric-chip-row large">${renderAlgoMetricChips(row, 14)}</div>
            <p class="algo-note">현재 이 보드는 후보 평가 지표를 기반으로 합니다. 실제 실거래 월별 손익이 연결되면 이 영역이 계좌/전략별 손익 곡선으로 확장됩니다.</p>
          </article>
        </div>
	      </section>

	      <section class="algo-detail-section">
	        <h2><span>⑧</span>전략 설명</h2>
	        <div class="algo-mechanics">
	          ${algoMechanicStep('Setup', row.hypothesis || '시장 상태를 정의해야 합니다.')}
	          ${algoMechanicStep('Edge', row.why_profit || '왜 비용 차감 후 기대값이 남는지 설명이 필요합니다.')}
          ${algoMechanicStep('Evidence', row.evidence || '검증 산출물이 필요합니다.')}
          ${algoMechanicStep('Gate', row.risk || '승격 전 held-out, 유동성, tail 의존 여부를 확인해야 합니다.')}
        </div>
	      </section>

	      <section class="algo-detail-section">
	        <h2><span>⑨</span>수익 가설 검토</h2>
	        ${renderHypothesisReview(row)}
	      </section>

	      <section class="algo-detail-section">
	        <h2><span>⑩</span>강점과 약점</h2>
	        ${renderStrengthWeakness(row)}
	      </section>

	      <section class="algo-detail-section">
	        <h2><span>⑪</span>다른 후보</h2>
	        <div class="algo-related">${related.map((item) => `<a href="${algoDetailHref(item)}"><strong>${esc(item.name || item.id || '후보')}</strong><span>${esc(algoStatusLabel(item))}</span></a>`).join('')}</div>
	      </section>`;
	    attachAlgorithmInvestigation();
	  }

	  function renderFiveMinuteBrief(row) {
	    const title = row.name || row.title || row.id || '알고리즘';
	    const features = algoFeatureTerms(row).slice(0, 5);
	    const featureLine = features.length ? features.map((item) => item.label).join(', ') : '핵심 feature 정리 필요';
	    return `<div class="algo-brief-layout">
	      <article class="algo-brief-main">
	        <span>5-minute thesis</span>
	        <h3>${esc(title)}</h3>
	        <p>${esc(fiveMinutePitch(row))}</p>
	        <div class="algo-brief-claims">
	          <section><b>관찰 feature</b><span>${esc(featureLine)}</span></section>
	          <section><b>반복되는 종목군</b><span>${esc(strategyUniverseText(row))}</span></section>
	          <section><b>현재 판정</b><span>${esc(currentVersionText(row))}</span></section>
	        </div>
	      </article>
	      <aside class="algo-brief-checklist">
	        ${briefCheckItem('왜 작동하나', row.why_profit || row.hypothesis, '시장 현상과 비용 차감 기대값을 설명해야 합니다.')}
	        ${briefCheckItem('언제 실패하나', row.risk, 'held-out 붕괴, 체결 불가, tail 의존, 특정 종목군 과적합을 적어야 합니다.')}
	        ${briefCheckItem('무엇을 더 봐야 하나', nextInvestigationQuestion(row), '다음 검증 질문이 필요합니다.')}
	      </aside>
	    </div>`;
	  }

	  function briefCheckItem(title, value, fallback) {
	    return `<section>
	      <b>${esc(title)}</b>
	      <p>${esc(compactText(value || fallback, 190))}</p>
	    </section>`;
	  }

	  function fiveMinutePitch(row) {
	    const hypothesis = compactText(row.hypothesis || row.why_profit || '아직 한 문장 가설이 비어 있습니다.', 170);
	    const edge = compactText(row.why_profit || row.evidence || '수익이 나는 이유를 보강해야 합니다.', 160);
	    const risk = compactText(row.risk || '실패 조건과 반증 기준을 추가해야 합니다.', 120);
	    return `${hypothesis} 이 전략을 설득하려면 핵심은 “${edge}”입니다. 단, ${risk}`;
	  }

	  function strategyUniverseText(row) {
	    const metrics = row.metrics || {};
	    return metrics.coverage || metrics.nsym || metrics.eval_positive || metrics.train_eval_positive || row.market || '유동성/변동성/종목군 기준 연결 필요';
	  }

	  function currentVersionText(row) {
	    const bits = [algoStatusLabel(row), row.verdict, row.promotion_state, algoPrimaryMetricLabel(row)]
	      .filter(Boolean)
	      .map(text)
	      .filter(Boolean);
	    return bits.join(' · ') || '현재 버전 설명 필요';
	  }

	  function nextInvestigationQuestion(row) {
	    const terms = algoFeatureTerms(row);
	    if (terms.length) return `${terms[0].label}가 강해질수록 forward return이 일관되게 좋아지는지, 실패 trade에서는 무엇이 달랐는지 확인해야 합니다.`;
	    return '성공/실패 거래와 상승/하락/전환 구간의 feature 차이를 먼저 확인해야 합니다.';
	  }

	  function renderAlgorithmLineage(row) {
	    const steps = [
	      ['Feature 관찰', algoFeatureObservation(row)],
	      ['가설', row.hypothesis || row.why_profit || '시장 현상 가설을 한 문장으로 연결해야 합니다.'],
	      ['조건식', algoConditionSummary(row)],
	      ['후보 생성', algoCandidateGenerationText(row)],
	      ['검증', algoValidationText(row)],
	      ['피드백', algoFeedbackText(row)],
	      ['현재 버전', currentVersionText(row)],
	    ];
	    return `<div class="algo-lineage">
	      ${steps.map(([title, body], idx) => `<article>
	        <b>${idx + 1}</b>
	        <strong>${esc(title)}</strong>
	        <p>${esc(compactText(body, 190))}</p>
	      </article>`).join('')}
	    </div>`;
	  }

	  function algoFeatureObservation(row) {
	    const terms = algoFeatureTerms(row);
	    if (terms.length) return terms.map((item) => `${item.label}: ${item.role}`).join(' · ');
	    return '전략 이름, 가설, metric에서 핵심 feature를 추출하지 못했습니다. spread, volume flow, microprice, OBI 같은 관측 feature를 연결해야 합니다.';
	  }

	  function algoConditionSummary(row) {
	    const explicit = row.condition || row.conditions || row.rule || row.strategy_spec;
	    if (explicit) return typeof explicit === 'string' ? explicit : JSON.stringify(explicit);
	    const id = text(row.id || row.name);
	    const parts = id
	      .split(/(?:-and-|_and_| and |\^|,)/i)
	      .map((part) => part.replace(/^algo-active-/, '').replace(/^algo-/, '').replace(/-/g, ' ').trim())
	      .filter((part) => /q\d+|spread|flow|queue|micro|vamp|obi|regime|maker|bid|ask/i.test(part))
	      .slice(0, 5);
	    if (parts.length) return parts.join(' + ');
	    return '조건식 원문 또는 StrategySpec 연결 필요';
	  }

	  function algoCandidateGenerationText(row) {
	    const metrics = row.metrics || {};
	    const pieces = [];
	    if (metrics.deflation_n_trials) pieces.push(`${formatDisplayValue(metrics.deflation_n_trials, 'trials')} trials`);
	    if (metrics.n || metrics.final_n) pieces.push(`표본 ${formatDisplayValue(metrics.n || metrics.final_n, 'n')}`);
	    if (metrics.nsym) pieces.push(`종목 ${formatDisplayValue(metrics.nsym, 'nsym')}`);
	    if (row.last_verified_run_id) pieces.push(`run ${row.last_verified_run_id}`);
	    if (pieces.length) return `현재 row에 남은 생성 단서: ${pieces.join(' · ')}. 후보 생성 round, 입력 profile, 통과/탈락 history를 추가로 붙여야 합니다.`;
	    return '어떤 profile, seed 종목군, 후보 수, feedback round에서 나왔는지 history 연결 필요';
	  }

	  function algoValidationText(row) {
	    const metrics = row.metrics || {};
	    const parts = [];
	    const primary = algoPrimaryMetric(row);
	    const heldout = algoMetric(row, ['heldout_mean_bps', 'oos_mean_bps']);
	    const pf = algoMetric(row, ['profit_factor', 'pf']);
	    if (Number.isFinite(primary)) parts.push(`${algoPrimaryMetricLabel(row)} ${formatMetric(primary)}`);
	    if (Number.isFinite(pf)) parts.push(`PF ${formatMetric(pf, 2)}`);
	    if (Number.isFinite(heldout)) parts.push(`held-out/OOS ${formatMetric(heldout)}`);
	    if (metrics.coverage) parts.push(`coverage ${metrics.coverage}`);
	    return parts.length ? parts.join(' · ') : 'train/eval/held-out/OOS 검증 수치 연결 필요';
	  }

	  function algoFeedbackText(row) {
	    if (row.feedback) return typeof row.feedback === 'string' ? row.feedback : JSON.stringify(row.feedback);
	    if (row.risk) return row.risk;
	    const heldout = algoMetric(row, ['heldout_mean_bps', 'oos_mean_bps']);
	    if (Number.isFinite(heldout) && heldout < 0) return '별도 검증 구간이 음수라 후보를 줄이거나 조건을 재검토해야 합니다.';
	    return '성공/실패 trade contrast와 다음 round 개선 지시를 연결해야 합니다.';
	  }

	  function renderAlgorithmDataFlow(row) {
	    const rows = Array.isArray(row.data_flow) && row.data_flow.length ? row.data_flow : inferredAlgorithmDataFlow(row);
	    return `<div class="algo-data-flow">
	      ${rows.map((item, idx) => `<article>
	        <div class="algo-data-flow-top"><b>${idx + 1}</b><span>${esc(item.stage || item.title || `단계 ${idx + 1}`)}</span></div>
	        <dl>
	          <dt>들어온 데이터</dt><dd>${esc(compactText(item.input || item.inbound || "입력 데이터 설명 필요", 170))}</dd>
	          <dt>처리/판단</dt><dd>${esc(compactText(item.process || item.transform || "이 단계에서 무엇을 판단했는지 설명 필요", 180))}</dd>
	          <dt>넘긴 데이터</dt><dd>${esc(compactText(item.output || item.outbound || "다음 단계로 넘긴 데이터 설명 필요", 170))}</dd>
	          <dt>근거 위치</dt><dd>${esc(compactText(item.evidence || item.artifact || "근거 artifact 연결 필요", 150))}</dd>
	        </dl>
	      </article>`).join("")}
	    </div>`;
	  }

	  function inferredAlgorithmDataFlow(row) {
	    const metrics = row.metrics || {};
	    const run = row.last_verified_run_id || "run id 연결 필요";
	    const condition = algoConditionSummary(row);
	    const artifacts = compactText(text(row.artifacts || row.report || "artifact 경로 연결 필요"), 140);
	    const universe = [metrics.n_symbols || metrics.nsym, metrics.n_days, metrics.coverage].filter(Boolean).join(" · ") || row.market || "종목/날짜 범위 설명 필요";
	    const candidateCounts = [
	      metrics.deflation_n_trials ? `${metrics.deflation_n_trials} trial 보정` : "trial 수 연결 필요",
	      metrics.n_promoted ? `${metrics.n_promoted} promoted` : "승격 후보 수 연결 필요",
	      metrics.n_pass ? `${metrics.n_pass} pass` : "gate 통과 수 연결 필요",
	    ].join(" · ");
	    const validation = [
	      algoPrimaryMetricLabel(row),
	      Number.isFinite(algoPrimaryMetric(row)) ? `${formatMetric(algoPrimaryMetric(row))} bps` : "mean bps 연결 필요",
	      Number.isFinite(algoMetric(row, ["median_bps", "eval_median_bps"])) ? `median ${formatMetric(algoMetric(row, ["median_bps", "eval_median_bps"]))}` : "median 필요",
	      Number.isFinite(algoMetric(row, ["profit_factor", "pf"])) ? `PF ${formatMetric(algoMetric(row, ["profit_factor", "pf"]), 2)}` : "PF 필요",
	    ].filter(Boolean).join(" · ");
	    return [
	      {
	        stage: "원천 시장 데이터",
	        input: `${row.market || "KRX tick / LOB"}에서 종목·날짜별 10-level 호가, 체결, 가격 경로를 읽은 데이터입니다.`,
	        process: "거래 가능한 bid/ask 기준으로 수익 후보를 볼 수 있게 tick sequence와 feature 계산 대상 구간을 정합니다.",
	        output: `분석 대상 universe: ${universe}. 이 범위가 작으면 전략 일반화 근거가 약합니다.`,
	        evidence: artifacts,
	      },
	      {
	        stage: "Feature 관찰 데이터",
	        input: "spread, volume flow, queue depth, microprice, book skew 같은 원천 feature와 quantile bucket입니다.",
	        process: "성공/실패 또는 forward net이 다른 구간에서 어떤 feature가 반복적으로 달라지는지 봅니다.",
	        output: `후보 조건 재료: ${algoFeatureObservation(row)}`,
	        evidence: row.feature_evidence ? "feature_evidence row" : "feature_evidence 구조화 연결 필요",
	      },
	      {
	        stage: "후보 조건 데이터",
	        input: "feature bucket과 사람이 읽을 수 있는 가설을 조건 조합 또는 StrategySpec 후보로 바꾼 데이터입니다.",
	        process: "단일/쌍/삼중 조건, setup/trigger, 추가 gate를 만들고 비용 차감 후 남는 후보만 추립니다.",
	        output: `현재 조건식: ${condition}. ${candidateCounts}`,
	        evidence: run,
	      },
	      {
	        stage: "검증 결과 데이터",
	        input: "후보 조건을 train/eval/OOS 또는 held-out split에서 다시 실행한 거래 단위 결과입니다.",
	        process: "평균만 보지 않고 median, PF, t-stat, 표본 수, 종목/날짜 분산, pass_gate를 같이 봅니다.",
	        output: `검증 요약: ${validation}. verdict=${row.verdict || metrics.verdict || "판정 연결 필요"}`,
	        evidence: row.proof_stage || row.label_type || run,
	      },
	      {
	        stage: "피드백/다음 전달 데이터",
	        input: "검증에서 살아남은 이유, 깨진 이유, 다음 단계가 봐야 할 리스크와 보강 지시입니다.",
	        process: "PASS는 execution proof로 넘기고, FAIL/SKIP은 실패 memory로 남겨 같은 family 반복을 줄입니다.",
	        output: row.next_action || algoFeedbackText(row),
	        evidence: row.feedback ? "feedback field" : "handoff_log / feedback artifact 연결 필요",
	      },
	    ];
	  }


	  function renderFeatureEvidenceReport(row) {
	    const features = algoFeatureTerms(row).slice(0, 5);
	    return `<div class="algo-feature-report">
	      <article class="algo-feature-card-wide">
	        <div class="algo-report-head">
	          <div>
	            <span>Feature evidence</span>
	            <h3>조건이 진짜 가격 경로와 연결되는가</h3>
	          </div>
	          <small>${esc(features.length ? `${features.length}개 feature 감지` : 'feature 연결 필요')}</small>
	        </div>
	        ${renderFeatureEvidenceRows(row, features)}
	      </article>
	      <article class="algo-feature-card-wide">
	        <div class="algo-report-head">
	          <div>
	            <span>Bucket / segment</span>
	            <h3>구간별 확인표</h3>
	          </div>
	          <small>상승·하락·전환·성공·실패 비교</small>
	        </div>
	        ${renderFeatureSegmentMatrix(row, features)}
	      </article>
	    </div>`;
	  }

	  function renderFeatureEvidenceRows(row, features) {
	    const explicit = Array.isArray(row.feature_evidence) ? row.feature_evidence : [];
	    const rows = explicit.length ? explicit : (features.length ? features : algoFeatureTerms({name: 'spread volume flow microprice OBI'})).map((item) => ({
	      feature: item.label,
	      observation: item.role,
	      bucket: 'bucket별 forward return 연결 필요',
	      success: '성공 trade에서 강도/방향이 반복되는지 확인',
	      failure: '손실 trade와 하락/전환 구간에서 같은 feature가 어떻게 달라지는지 확인',
	      status: '검증 설계',
	    }));
	    return `<div class="algo-feature-evidence-list">${rows.map((item) => `
	      <section>
	        <strong>${esc(item.feature || item.label || 'feature')}</strong>
	        <dl>
	          <dt>관찰</dt><dd>${esc(item.observation || item.role || '')}</dd>
	          <dt>Bucket</dt><dd>${esc(item.bucket || item.bucket_result || 'q10/q20/q50/q80/q90별 forward return 필요')}</dd>
	          <dt>성공</dt><dd>${esc(item.success || item.win || '성공 거래 feature contrast 필요')}</dd>
	          <dt>실패</dt><dd>${esc(item.failure || item.loss || '실패 거래 feature contrast 필요')}</dd>
	        </dl>
	        <span>${esc(item.status || '검증 필요')}</span>
	      </section>`).join('')}</div>`;
	  }

	  function renderFeatureSegmentMatrix(row, features) {
	    const explicit = Array.isArray(row.feature_heatmap) ? row.feature_heatmap : [];
	    const cols = (features.length ? features : algoFeatureTerms({name: 'spread volume flow microprice OBI'})).slice(0, 5);
	    const segments = explicit.length ? explicit : [
	      {segment: '상승 구간', values: ['반복?', '강도?', '방향?', '동행?', '확인']},
	      {segment: '하락 구간', values: ['반증', '누수', '역방향', '약화?', '확인']},
	      {segment: '전환 구간', values: ['초입', '둔화', '회복', '기울기', '확인']},
	      {segment: '성공 trade', values: ['높음?', '낮음?', '얇음?', '우호', '정렬']},
	      {segment: '실패 trade', values: ['과열?', '정체?', '함정?', '불리', '누수']},
	    ];
	    return `<div class="algo-heatmap-wrap"><table class="algo-heatmap">
	      <thead><tr><th>구간</th>${cols.map((item) => `<th>${esc(item.label)}</th>`).join('')}</tr></thead>
	      <tbody>${segments.map((rowItem, rowIdx) => `<tr>
	        <td>${esc(rowItem.segment || rowItem.name || '-')}</td>
	        ${cols.map((col, colIdx) => {
	          const raw = Array.isArray(rowItem.values) ? rowItem.values[colIdx] : rowItem[col.key] || rowItem[col.label];
	          return `<td><span class="${heatTone(rowIdx, colIdx)}">${esc(raw || '필요')}</span></td>`;
	        }).join('')}
	      </tr>`).join('')}</tbody>
	    </table></div>
	    <p class="algo-note">실제 feature bucket 데이터가 연결되면 이 표는 q 구간별 forward return, trade 수, 성공/실패 contrast로 대체됩니다.</p>`;
	  }

	  function heatTone(rowIdx, colIdx) {
	    return ['good', 'mid', 'warn', 'neutral'][(rowIdx + colIdx) % 4];
	  }

	  function renderInvestigationPanel(row) {
	    return `<div class="algo-investigation">
	      <article class="algo-investigation-chart">
	        <div class="algo-report-head">
	          <div>
	            <span>Trade window zoom</span>
	            <h3>거래 구간 확대 조사</h3>
	          </div>
	          <small>대표/성공/실패 이미지를 전환</small>
	        </div>
	        ${renderInvestigationImage(row)}
	      </article>
	      <aside class="algo-investigation-side">
	        <section>
	          <h3>조건 민감도</h3>
	          ${renderThresholdInvestigation(row)}
	        </section>
	        <section>
	          <h3>조사 체크리스트</h3>
	          <ul>
	            <li>조건이 켜진 초록 구간에서 실제 매수/매도 위치가 논리적인가</li>
	            <li>q10/q20/q30처럼 문턱을 바꾸면 trade 수와 forward return이 어떻게 변하는가</li>
	            <li>성공 trade와 실패 trade에서 같은 feature가 반대로 움직이는가</li>
	            <li>특정 종목군에서만 작동하는 과적합은 아닌가</li>
	          </ul>
	        </section>
	      </aside>
	    </div>`;
	  }

	  function renderInvestigationImage(row) {
	    const artifacts = row.visual_artifacts || [];
	    const first = artifacts[0];
	    if (!first) return '<div class="empty-card">확대 조사에 사용할 거래 구간 이미지가 없습니다.</div>';
	    return `<div class="algo-zoom">
	      <figure>
	        <img data-algo-zoom-main src="${esc(first.url)}" alt="${esc(first.title || 'trade window')}" loading="eager">
	        <figcaption data-algo-zoom-caption><b>${esc(first.title || '대표 차트')}</b><span>${esc(first.caption || '')}</span></figcaption>
	      </figure>
	      <div class="algo-zoom-thumbs">${artifacts.slice(0, 6).map((item, idx) => `
	        <button type="button" class="${idx === 0 ? 'active' : ''}" data-algo-zoom-thumb data-src="${esc(item.url)}" data-title="${esc(item.title || '차트')}" data-caption="${esc(item.caption || '')}">
	          ${esc(item.title || `차트 ${idx + 1}`)}
	        </button>`).join('')}</div>
	    </div>`;
	  }

	  function renderThresholdInvestigation(row) {
	    const thresholds = [
	      {key: 'q10', label: '엄격', body: '거래 수는 줄지만 더 극단적인 feature 구간만 남깁니다.'},
	      {key: 'q20', label: '기본', body: '현재 active combo에서 자주 쓰이는 수준의 문턱입니다.'},
	      {key: 'q30', label: '넓게', body: '거래 수는 늘지만 실패 구간이 섞이는지 확인해야 합니다.'},
	    ];
	    return `<div class="algo-threshold-box">
	      <div class="algo-threshold-buttons">${thresholds.map((item, idx) => `
	        <button type="button" class="${idx === 1 ? 'active' : ''}" data-algo-threshold="${esc(item.key)}">${esc(item.key)} · ${esc(item.label)}</button>`).join('')}</div>
	      <div class="algo-threshold-panels">${thresholds.map((item, idx) => `
	        <article class="${idx === 1 ? 'active' : ''}" data-algo-threshold-panel="${esc(item.key)}">
	          <strong>${esc(item.key)} ${esc(item.label)}</strong>
	          <p>${esc(item.body)} ${esc(thresholdMetricHint(row, item.key))}</p>
	        </article>`).join('')}</div>
	    </div>`;
	  }

	  function thresholdMetricHint(row, key) {
	    const primary = algoPrimaryMetric(row);
	    if (!Number.isFinite(primary)) return '아직 이 문턱별 forward return 데이터가 연결되지 않았습니다.';
	    if (key === 'q10') return `대표 지표 ${formatMetric(primary)} bps가 더 적은 trade에서도 유지되는지 확인합니다.`;
	    if (key === 'q20') return `대표 지표 ${formatMetric(primary)} bps의 기준 문턱으로 보고 성공/실패 trade를 비교합니다.`;
	    return `문턱을 넓혔을 때 ${formatMetric(primary)} bps가 손실 trade 유입으로 희석되는지 봅니다.`;
	  }

	  function attachAlgorithmInvestigation() {
	    document.querySelectorAll('[data-algo-threshold]').forEach((button) => {
	      button.addEventListener('click', () => {
	        const key = button.dataset.algoThreshold;
	        const root = button.closest('.algo-threshold-box');
	        if (!root) return;
	        root.querySelectorAll('[data-algo-threshold]').forEach((item) => item.classList.toggle('active', item === button));
	        root.querySelectorAll('[data-algo-threshold-panel]').forEach((panel) => panel.classList.toggle('active', panel.dataset.algoThresholdPanel === key));
	      });
	    });
	    document.querySelectorAll('[data-algo-zoom-thumb]').forEach((button) => {
	      button.addEventListener('click', () => {
	        const root = button.closest('.algo-zoom');
	        if (!root) return;
	        const main = root.querySelector('[data-algo-zoom-main]');
	        const caption = root.querySelector('[data-algo-zoom-caption]');
	        if (main) {
	          main.src = button.dataset.src || main.src;
	          main.alt = button.dataset.title || main.alt;
	        }
	        if (caption) {
	          caption.innerHTML = `<b>${esc(button.dataset.title || '차트')}</b><span>${esc(button.dataset.caption || '')}</span>`;
	        }
	        root.querySelectorAll('[data-algo-zoom-thumb]').forEach((item) => item.classList.toggle('active', item === button));
	      });
	    });
	  }

	  function algoFeatureTerms(row) {
	    const source = text([
	      row.id,
	      row.name,
	      row.family,
	      row.hypothesis,
	      row.why_profit,
	      row.evidence,
	      JSON.stringify(row.metrics || {}),
	    ].filter(Boolean).join(' ')).toLowerCase();
	    const catalog = [
	      {key: 'spread', label: 'spread bps', re: /spread|호가 차이|스프레드/, role: '거래 비용과 maker 보상 여지를 함께 봅니다.'},
	      {key: 'vol_flow', label: 'volume flow', re: /vol[_ -]?flow|volume flow|체결량|거래 흐름|lowflow/, role: '체결 흐름이 과열 후 멈췄는지, 압력이 지속되는지 봅니다.'},
	      {key: 'ask_depth', label: 'ask queue depth', re: /ask.*queue|ask.*depth|thin ask|ask queue|매도 호가|ask-queue/, role: '위쪽 매도 잔량이 얇아지는지 확인합니다.'},
	      {key: 'microprice', label: 'microprice', re: /microprice|micro/, role: '호가 잔량을 반영한 미시 가격이 진입 방향과 맞는지 봅니다.'},
	      {key: 'obi', label: 'OBI', re: /\\bobi\\b|imbalance|book skew|불균형/, role: '호가 잔량의 매수/매도 불균형을 봅니다.'},
	      {key: 'vamp', label: 'VAMP', re: /\\bvamp\\b|vamp5/, role: '잔량을 반영한 가격 압력 신호가 같은 방향인지 봅니다.'},
	      {key: 'maker_pressure', label: 'maker fill pressure', re: /maker.*pressure|maker buy fill|fill pressure/, role: 'maker 주문이 체결될 만한 압력과 체결 후 불리함을 함께 봅니다.'},
	      {key: 'regime', label: 'regime', re: /regime|selector|session|레짐/, role: '같은 primitive가 특정 장세나 시간대에서만 유효한지 봅니다.'},
	    ];
	    const rows = catalog.filter((item) => item.re.test(source));
	    return rows.length ? rows : catalog.slice(0, 4).map((item) => ({...item, role: `${item.role} 현재 row에는 명시 연결이 부족해 우선 검증 후보로 표시합니다.`}));
	  }

  function renderAlgoLeadChart(row) {
    const artifact = (row.visual_artifacts || [])[0];
    if (artifact) {
      return `<figure class="algo-lead-figure">
        <img src="${esc(artifact.url)}" alt="${esc(artifact.title || '대표 차트')}" loading="eager">
        <figcaption><b>${esc(artifact.title || '대표 차트')}</b><span>${esc(artifact.caption || '이 알고리즘의 대표 거래 구간 또는 진단 차트입니다.')}</span></figcaption>
      </figure>`;
    }
    return `<div class="algo-lead-fallback">
      ${renderAlgoNetChart(row)}
      <p>연결된 대표 이미지가 없어 현재 metrics로 만든 임시 순손익 차트를 먼저 보여줍니다.</p>
    </div>`;
  }

  function algoDetailKpi(label, value, cls, sub) {
    return `<article><span>${esc(label)}</span><b class="${esc(cls || '')}">${esc(value)}</b><small>${esc(sub || '')}</small></article>`;
  }

  function algoMechanicStep(title, body) {
    return `<article><b>${esc(title)}</b><p>${esc(compactText(body, 240))}</p></article>`;
  }

  function renderHypothesisReview(row) {
    const judgement = hypothesisJudgement(row);
    const cards = [
      ['이론적 타당성', judgement.label, judgement.tone, hypothesisTheoryText(row, judgement)],
      ['시장 미시구조 관점', microstructureVerdict(row).label, microstructureVerdict(row).tone, microstructureText(row)],
      ['실증 근거 관점', empiricalVerdict(row).label, empiricalVerdict(row).tone, empiricalText(row)],
      ['재현성 관점', robustnessVerdict(row).label, robustnessVerdict(row).tone, robustnessText(row)],
      ['실행 가능성 관점', executionVerdict(row).label, executionVerdict(row).tone, executionText(row)],
      ['반증 조건', falsificationVerdict(row).label, falsificationVerdict(row).tone, falsificationText(row)],
    ];
    return `<div class="algo-review-grid">${cards.map(([title, verdict, tone, body]) => `
      <article class="${esc(tone)}">
        <div class="algo-review-head">
          <h3>${esc(title)}</h3>
          <span>${esc(verdict)}</span>
        </div>
        <p>${esc(body)}</p>
      </article>`).join('')}</div>`;
  }

  function hypothesisJudgement(row) {
    const primary = algoPrimaryMetric(row);
    const heldout = algoMetric(row, ['heldout_mean_bps']);
    const hasTheory = Boolean(text(row.why_profit || row.hypothesis));
    const hasEvidence = Boolean(text(row.evidence));
    if (!hasTheory) return {label: '가설 보강 필요', tone: 'warn'};
    if (Number.isFinite(heldout) && heldout < 0) return {label: '조건부 타당', tone: 'warn'};
    if (Number.isFinite(primary) && primary > 0 && hasEvidence) return {label: '이론상 타당', tone: 'good'};
    if (hasEvidence) return {label: '검토 가능', tone: 'neutral'};
    return {label: '근거 부족', tone: 'warn'};
  }

  function hypothesisTheoryText(row, judgement) {
    const theory = row.why_profit || row.hypothesis || '';
    if (!theory) return '수익이 왜 발생하는지 설명하는 구조적 가설이 아직 부족합니다. 단순 성과 수치보다 먼저 시장 현상과 비용 차감 후 기대값의 연결을 써야 합니다.';
    return `${judgement.label}: ${compactText(theory, 230)}`;
  }

  function microstructureVerdict(row) {
    const source = text([row.hypothesis, row.why_profit, row.family].filter(Boolean).join(' ')).toLowerCase();
    if (/spread|liquidity|유동성|order imbalance|imbalance|호가|flow|micro|maker|adverse|pressure|레짐|regime|selector|교차자산/.test(source)) {
      return {label: '구조 있음', tone: 'good'};
    }
    return {label: '구조 명시 약함', tone: 'warn'};
  }

  function microstructureText(row) {
    const source = row.hypothesis || row.why_profit || '';
    if (!source) return '호가, 유동성, 주문흐름, 레짐 같은 시장 구조와 연결된 설명이 필요합니다.';
    return compactText(source, 230);
  }

  function empiricalVerdict(row) {
    const primary = algoPrimaryMetric(row);
    const pf = algoMetric(row, ['profit_factor', 'pf']);
    if ((Number.isFinite(primary) && primary > 0) || (Number.isFinite(pf) && pf > 1)) return {label: '양수 근거 있음', tone: 'good'};
    if (row.evidence) return {label: '정성 근거 있음', tone: 'neutral'};
    return {label: '실증 근거 부족', tone: 'warn'};
  }

  function empiricalText(row) {
    const bits = [];
    const primary = algoPrimaryMetric(row);
    const pf = algoMetric(row, ['profit_factor', 'pf']);
    if (Number.isFinite(primary)) bits.push(`대표 bps ${formatMetric(primary)}`);
    if (Number.isFinite(pf)) bits.push(`PF ${formatMetric(pf, 2)}`);
    if (row.metrics?.coverage) bits.push(`coverage ${row.metrics.coverage}`);
    if (row.evidence) bits.push(compactText(row.evidence, 190));
    return bits.length ? bits.join(' · ') : '평가 수치나 실험 설명이 아직 연결되지 않았습니다.';
  }

  function robustnessVerdict(row) {
    const heldout = algoMetric(row, ['heldout_mean_bps']);
    if (Number.isFinite(heldout) && heldout < 0) return {label: '재현성 취약', tone: 'bad'};
    if (row.metrics?.coverage || row.metrics?.train_eval_positive || row.metrics?.eval_positive) return {label: '검증 범위 있음', tone: 'neutral'};
    return {label: '범위 불명확', tone: 'warn'};
  }

  function robustnessText(row) {
    const metrics = row.metrics || {};
    const heldout = algoMetric(row, ['heldout_mean_bps']);
    const parts = [];
    if (Number.isFinite(heldout)) parts.push(`held-out mean ${formatMetric(heldout)} bps`);
    if (metrics.coverage) parts.push(`coverage ${metrics.coverage}`);
    if (metrics.final_n) parts.push(`final n=${metrics.final_n}`);
    if (metrics.win_rate) parts.push(`win rate ${metrics.win_rate}`);
    return parts.length ? parts.join(' · ') : '날짜, 종목, 유동성 층화 기준의 재현성 근거가 더 필요합니다.';
  }

  function executionVerdict(row) {
    const source = text([row.market, row.status, row.risk, row.why_profit].filter(Boolean).join(' ')).toLowerCase();
    if (/live|실거래|probe|fill|maker|liquidity|유동성|체결/.test(source)) return {label: '체결 관점 있음', tone: 'neutral'};
    return {label: '체결 검토 필요', tone: 'warn'};
  }

  function executionText(row) {
    const source = [row.market, row.status].filter(Boolean).join(' · ');
    const risk = row.risk ? compactText(row.risk, 170) : '';
    return [source, risk].filter(Boolean).join(' · ') || '실제 주문 방식, fill 가능성, 슬리피지, latency/log 품질 검토가 아직 부족합니다.';
  }

  function falsificationVerdict(row) {
    const heldout = algoMetric(row, ['heldout_mean_bps']);
    if ((Number.isFinite(heldout) && heldout < 0) || row.risk) return {label: '반증 조건 있음', tone: 'warn'};
    return {label: '반증 조건 필요', tone: 'neutral'};
  }

  function falsificationText(row) {
    if (row.risk) return compactText(row.risk, 230);
    return '어떤 조건에서 이 가설을 버릴지 명시해야 합니다. 예: held-out 음수, 유동성 층화 붕괴, 체결 불가, 소수 tail 승리 의존.';
  }

  function renderStrengthWeakness(row) {
    return `<div class="algo-sw">
      <article class="strength">
        <h3>강점</h3>
        <ul>${algoListItems(algorithmStrengths(row))}</ul>
      </article>
      <article class="weakness">
        <h3>약점 · 주의</h3>
        <ul>${algoListItems(algorithmWeaknesses(row))}</ul>
      </article>
    </div>`;
  }

  function algoListItems(items) {
    return items.map((item) => `<li>${esc(item)}</li>`).join('');
  }

  function algorithmStrengths(row) {
    const metrics = row.metrics || {};
    const strengths = [];
    const primary = algoPrimaryMetric(row);
    const pf = algoMetric(row, ['profit_factor', 'pf']);
    if (Number.isFinite(primary) && primary > 0) strengths.push(`대표 평가 지표가 ${formatMetric(primary)} bps로 양수입니다.`);
    if (Number.isFinite(pf) && pf > 1) strengths.push(`Profit Factor가 ${formatMetric(pf, 2)}로 1을 넘습니다.`);
    if (metrics.coverage) strengths.push(`커버리지가 ${metrics.coverage}로 기록되어 종목/날짜 범위를 확인할 수 있습니다.`);
    if (metrics.eval_positive || metrics.train_eval_positive) strengths.push(`양수 평가 표본이 ${metrics.eval_positive || metrics.train_eval_positive}로 남아 있습니다.`);
    if (row.why_profit) strengths.push(compactText(row.why_profit, 150));
    if (row.evidence) strengths.push(compactText(row.evidence, 150));
    return uniqueList(strengths).slice(0, 5).length ? uniqueList(strengths).slice(0, 5) : ['강점 분석을 만들 수 있는 평가 지표가 아직 부족합니다.'];
  }

  function algorithmWeaknesses(row) {
    const metrics = row.metrics || {};
    const weaknesses = [];
    const heldout = algoMetric(row, ['heldout_mean_bps']);
    const primary = algoPrimaryMetric(row);
    if (Number.isFinite(heldout) && heldout < 0) weaknesses.push(`Held-out 평균이 ${formatMetric(heldout)} bps로 별도 기간 재현성이 약합니다.`);
    if (Number.isFinite(primary) && primary <= 0) weaknesses.push(`대표 평가 지표가 ${formatMetric(primary)} bps라 수익 후보로 보기 어렵습니다.`);
    if (metrics.final_n && Number(metrics.final_n) <= 30) weaknesses.push(`최종 표본 수가 ${metrics.final_n}개로 작아 tail 의존 가능성이 큽니다.`);
    if (metrics.win_rate && Number(String(metrics.win_rate).replace(/[^\d.-]/g, '')) < 50) weaknesses.push(`승률이 ${metrics.win_rate}로 낮아 평균 수익이 소수 큰 승리에 의존할 수 있습니다.`);
    if (row.risk) weaknesses.push(compactText(row.risk, 180));
    if (!row.visual_artifacts?.length) weaknesses.push('거래 구간 이미지가 연결되지 않아 어떤 장면에서 켜지는지 시각 검증이 부족합니다.');
    return uniqueList(weaknesses).slice(0, 5).length ? uniqueList(weaknesses).slice(0, 5) : ['약점 분석을 만들 수 있는 리스크/held-out 지표가 아직 부족합니다.'];
  }

  function uniqueList(items) {
    return [...new Set(items.map((item) => text(item)).filter(Boolean))];
  }

  function renderVisualInsights(row, options = {}) {
    return `<div class="algo-visual-grid">
      <article class="algo-visual-card">
        <h3>평가 순손익 흐름</h3>
        ${renderAlgoNetChart(row)}
        <p>실제 계좌 손익이 아니라 후보 평가에서 나온 비용 차감 net bps입니다. 양수 구간이 유지되는지와 held-out에서 무너지는지를 같이 봅니다.</p>
      </article>
      <article class="algo-visual-card">
        <h3>거래가 발생하는 장면</h3>
        ${renderTradeLifecycle(row)}
        <p>이 알고리즘은 setup이 먼저 생기고, trigger/gate를 통과한 뒤에만 거래 후보가 됩니다. 실패 구간은 이 흐름 중 어느 단계가 깨지는지 확인하는 용도입니다.</p>
      </article>
      ${renderVisualGallery(row, options)}
    </div>`;
  }

  function renderAlgoNetChart(row) {
    const items = algoWaterfallItems(row);
    if (!items.length) return '<div class="empty-card">표시할 평가 순손익 지표가 없습니다.</div>';
    const max = Math.max(...items.map((item) => Math.abs(item.value)), 1);
    const chartWidth = 560;
    const chartHeight = 210;
    const pad = 34;
    const zeroY = chartHeight / 2;
    const step = (chartWidth - pad * 2) / Math.max(items.length, 1);
    const bars = items.map((item, idx) => {
      const h = Math.max(4, Math.abs(item.value) / max * 76);
      const x = pad + idx * step + step * 0.18;
      const y = item.value >= 0 ? zeroY - h : zeroY;
      const cls = item.value >= 0 ? 'pos' : 'neg';
      return `<g>
        <rect class="${cls}" x="${x.toFixed(1)}" y="${y.toFixed(1)}" width="${(step * 0.58).toFixed(1)}" height="${h.toFixed(1)}" rx="5"></rect>
        <text class="value" x="${(x + step * 0.29).toFixed(1)}" y="${item.value >= 0 ? y - 7 : y + h + 16}" text-anchor="middle">${esc(formatMetric(item.value))}</text>
        <text class="label" x="${(x + step * 0.29).toFixed(1)}" y="${chartHeight - 12}" text-anchor="middle">${esc(item.label)}</text>
      </g>`;
    }).join('');
    return `<svg class="algo-net-chart" viewBox="0 0 ${chartWidth} ${chartHeight}" role="img" aria-label="평가 순손익 bps 차트">
      <line class="zero" x1="${pad}" y1="${zeroY}" x2="${chartWidth - pad}" y2="${zeroY}"></line>
      <text class="axis" x="${pad}" y="${zeroY - 7}">0 bps</text>
      ${bars}
    </svg>`;
  }

  function renderTradeLifecycle(row) {
    const labels = [
      ['Setup', lifecycleSetupLabel(row)],
      ['Trigger', lifecycleTriggerLabel(row)],
      ['Gate', lifecycleGateLabel(row)],
      ['Trade Window', lifecycleTradeLabel(row)],
    ];
    return `<div class="algo-lifecycle">${labels.map(([title, body], idx) => `
      <article>
        <b>${idx + 1}</b>
        <strong>${esc(title)}</strong>
        <span>${esc(body)}</span>
      </article>`).join('')}</div>`;
  }

  function lifecycleSetupLabel(row) {
    return compactText(row.hypothesis || row.family || '거래 전 시장 상태', 76);
  }

  function lifecycleTriggerLabel(row) {
    const source = text([row.name, row.hypothesis].filter(Boolean).join(' ')).toLowerCase();
    if (/thin|ask|bid|vamp|micro|lowflow|flow/.test(source)) return '호가/유동성 조건이 특정 방향으로 기울어지는 순간';
    if (/selector|regime/.test(source)) return '시간대나 최근 레짐이 해당 primitive를 켜는 순간';
    if (/maker|spread/.test(source)) return 'spread 보상과 adverse selection 회피 조건이 맞는 순간';
    return '정의된 trigger 조건이 setup 이후 발생하는 순간';
  }

  function lifecycleGateLabel(row) {
    const metrics = row.metrics || {};
    return metrics.coverage || metrics.win_rate || metrics.profit_factor ? 'coverage, PF, held-out, 유동성 조건으로 통과 여부 확인' : '별도 검증 기준으로 통과 여부 확인';
  }

  function lifecycleTradeLabel(row) {
    if ((row.visual_artifacts || []).length) return '아래 거래 구간 이미지에서 실제 후보 구간 확인';
    if (isActiveCandidate(row)) return 'publisher 산출물에 markout/trade-window 차트 연결 필요';
    return '거래 구간 이미지 연결이 필요함';
  }

  function renderVisualGallery(row, options = {}) {
    const allArtifacts = row.visual_artifacts || [];
    const artifacts = options.skipFirstArtifact ? allArtifacts.slice(1) : allArtifacts;
    if (!artifacts.length) {
      if (allArtifacts.length && options.skipFirstArtifact) return '';
      if (isActiveCandidate(row)) return renderVisualArtifactBacklog(row);
      return `<article class="algo-visual-card full">
        <h3>거래 구간 이미지 없음</h3>
        <p>아직 이 후보에 연결된 차트 이미지가 없습니다. trade window, montage, selector decomposition 같은 이미지를 연결하면 어떤 때 거래가 이루어지는지 더 쉽게 볼 수 있습니다.</p>
      </article>`;
    }
    return `<article class="algo-visual-card full">
      <h3>거래 구간과 진단 이미지</h3>
      <div class="algo-image-grid">${artifacts.map((item) => `
        <figure>
          <img src="${esc(item.url)}" alt="${esc(item.title || 'visual artifact')}" loading="lazy">
          <figcaption><b>${esc(item.title || '차트')}</b><span>${esc(item.caption || '')}</span></figcaption>
        </figure>`).join('')}</div>
    </article>`;
  }

  function renderVisualArtifactBacklog(row) {
    const metrics = row.metrics || {};
    const cards = [
      ['Markout curve', '진입 이후 tick/horizon별 비용 차감 경로'],
      ['Win/Loss trade window', '양수·음수 대표 구간의 호가창과 체결 후보 위치'],
      ['Coverage heatmap', '날짜·종목·레짐별로 조건이 얼마나 켜졌는지'],
      ['Failure slice', 'held-out, tail, liquidity에서 깨지는 조건'],
    ];
    const run = row.last_verified_run_id || row.proof_stage || row.label_type || '';
    return `<article class="algo-visual-card full">
      <h3>자동 시각화 산출물 대기</h3>
      <p>이 active 후보는 구조화된 publisher 경로로 올라왔지만 아직 대표 이미지가 연결되지 않았습니다. 위 순손익 차트는 현재 metrics로 임시 생성한 것이고, 아래 산출물이 붙어야 실제 거래 장면을 안정적으로 볼 수 있습니다.</p>
      <div class="algo-artifact-plan">${cards.map(([title, body]) => `
        <section>
          <strong>${esc(title)}</strong>
          <span>${esc(body)}</span>
        </section>`).join('')}</div>
      <div class="metric-chip-row large">
        ${run ? `<span><b>run</b>${esc(run)}</span>` : ''}
        ${metrics.n ? `<span><b>n</b>${esc(metrics.n)}</span>` : ''}
        ${metrics.nsym ? `<span><b>nsym</b>${esc(metrics.nsym)}</span>` : ''}
        ${metrics.deflation_n_trials ? `<span><b>trials</b>${esc(metrics.deflation_n_trials)}</span>` : ''}
      </div>
    </article>`;
  }

  function isActiveCandidate(row) {
    const promotion = text(row.promotion_state).toLowerCase();
    const market = text(row.market).toLowerCase();
    const id = text(row.id).toLowerCase();
    return row.active_route_verified === true || promotion === 'candidate' || promotion === 'promoted' || id.startsWith('algo-active-') || /active deterministic/.test(market);
  }

  function renderAlgoWaterfall(row) {
    const items = algoWaterfallItems(row);
    const max = Math.max(...items.map((item) => Math.abs(item.value)).filter(Number.isFinite), 1);
    return items.map((item) => {
      const width = Math.max(6, Math.min(100, Math.abs(item.value) / max * 100));
      return `<div class="algo-water-row">
        <span>${esc(item.label)}</span>
        <div><i class="${item.value < 0 ? 'negbar' : 'posbar'}" style="width:${width}%"></i></div>
        <b class="${metricClass(item.value)}">${esc(formatMetric(item.value))}</b>
      </div>`;
    }).join('') || '<div class="empty-card">분해할 수치가 없습니다.</div>';
  }

  function algoWaterfallItems(row) {
    const metrics = row.metrics || {};
    const candidates = [
      ['base_mean_bps', '기반 신호'],
      ['plus_regime_mean_bps', '+ 레짐 게이트'],
      ['plus_regime_crossasset_mean_bps', '+ 교차자산 게이트'],
      ['eval_mean_bps', 'Eval mean'],
      ['eval_median_bps', 'Eval median'],
      ['heldout_mean_bps', 'Held-out mean'],
      ['mean_bps', 'Mean bps'],
    ];
    const seen = new Set();
    return candidates.flatMap(([key, label]) => {
      if (seen.has(key)) return [];
      seen.add(key);
      const value = algoMetric(row, [key]);
      return Number.isFinite(value) ? [{label, value}] : [];
    });
  }

  function algoSampleMetric(row) {
    const metrics = row.metrics || {};
    return metrics.coverage || metrics.eval_positive || metrics.train_eval_positive || metrics.final_n || metrics.promoted_rules || metrics.strict || '';
  }

  function algoPrimaryMetricLabel(row) {
    const metrics = row.metrics || {};
    if (metrics.eval_mean_bps != null) return 'eval_mean_bps';
    if (metrics.plus_regime_crossasset_mean_bps != null) return 'plus_regime_crossasset_mean_bps';
    if (metrics.mean_bps != null) return 'mean_bps';
    if (metrics.heldout_mean_bps != null) return 'heldout_mean_bps';
    return '대표 평가 지표';
  }

  function groupBy(rows, keyFn) {
    const map = new Map();
    rows.forEach((row) => {
      const key = keyFn(row) || '기타';
      if (!map.has(key)) map.set(key, []);
      map.get(key).push(row);
    });
    return map;
  }

  function algoStatusBucket(rowOrStatus) {
    const row = typeof rowOrStatus === 'object' && rowOrStatus ? rowOrStatus : null;
    const verdict = text(row?.verdict).toUpperCase();
    const promotion = text(row?.promotion_state).toLowerCase();
    const passGate = row?.metrics?.pass_gate;
    if (promotion === 'rejected' || verdict === 'FAIL' || passGate === false) return '재검증 필요';
    if (promotion === 'candidate' || promotion === 'promoted' || verdict === 'PASS') return '검증 중';
    if (promotion === 'live' || promotion === 'production') return '실거래 관찰';
    const value = text(row ? row.status : rowOrStatus);
    if (/실거래|관찰|live/i.test(value)) return '실거래 관찰';
    if (/검증 중|promote|승격/i.test(value)) return '검증 중';
    if (/재검증|reject|기각/i.test(value)) return '재검증 필요';
    return value || '기타';
  }

  function algoStatusLabel(rowOrStatus) {
    const row = typeof rowOrStatus === 'object' && rowOrStatus ? rowOrStatus : null;
    if (!row) return text(rowOrStatus) || '상태 없음';
    const verdict = text(row.verdict).toUpperCase();
    const promotion = text(row.promotion_state).toLowerCase();
    if (promotion === 'rejected' || verdict === 'FAIL' || row.metrics?.pass_gate === false) return '기각';
    if (promotion === 'candidate' || verdict === 'PASS') return '검증 중';
    if (promotion === 'promoted') return '승격 후보';
    if (promotion === 'live' || promotion === 'production') return '실거래 관찰';
    return row.status || '상태 없음';
  }

  function algoStatusClass(rowOrStatus) {
    const value = algoStatusBucket(rowOrStatus);
    if (value === '실거래 관찰') return 'live';
    if (value === '검증 중') return 'watch';
    if (value === '재검증 필요') return 'review';
    return 'neutral';
  }

  function algoDetailHref(row) {
    const id = row.id || row.name || '';
    return `algorithm-board.html?id=${encodeURIComponent(id)}`;
  }

  function algoMetric(row, keys) {
    const metrics = row.metrics || {};
    for (const key of keys) {
      const raw = metrics[key];
      if (raw == null || raw === '') continue;
      const cleaned = typeof raw === 'number' ? String(raw) : String(raw).replace(/[^\d.-]/g, '');
      if (!cleaned || cleaned === '-' || cleaned === '.' || cleaned === '-.') continue;
      const value = Number(cleaned);
      if (Number.isFinite(value)) return value;
    }
    return NaN;
  }

  function algoPrimaryMetric(row) {
    return algoMetric(row, ['eval_mean_bps', 'plus_regime_crossasset_mean_bps', 'mean_bps', 'heldout_mean_bps', 'base_mean_bps']);
  }

  function algoRankScore(row) {
    const primary = algoPrimaryMetric(row);
    const heldout = algoMetric(row, ['heldout_mean_bps', 'oos_mean_bps']);
    const pf = algoMetric(row, ['profit_factor', 'pf']);
    const verdict = text(row.verdict).toUpperCase();
    const promotion = text(row.promotion_state).toLowerCase();
    const passGate = row.metrics?.pass_gate;
    let score = Number.isFinite(heldout) ? heldout * 3 : (Number.isFinite(primary) ? primary : 0);
    if (Number.isFinite(primary) && Number.isFinite(heldout)) score += Math.min(primary, 40) * 0.35;
    if (Number.isFinite(pf)) score += Math.min(Math.max(pf, 0), 5);
    if (row.active_route_verified === true) score += 8;
    if (row.active_route_verified === false) score -= 25;
    if (promotion === 'candidate' || verdict === 'PASS') score += 12;
    if (promotion === 'promoted') score += 18;
    if (Number.isFinite(heldout) && heldout < 0) score -= 160 + Math.abs(heldout) * 8;
    if (passGate === false || verdict === 'FAIL' || promotion === 'rejected') score -= 1000;
    if (algoStatusBucket(row) === '재검증 필요') score -= 80;
    if (row.visual_artifacts && row.visual_artifacts.length) score += 3;
    return score;
  }

  function isFeaturedEligible(row) {
    const heldout = algoMetric(row, ['heldout_mean_bps', 'oos_mean_bps']);
    const verdict = text(row.verdict).toUpperCase();
    const promotion = text(row.promotion_state).toLowerCase();
    if (Number.isFinite(heldout) && heldout < 0) return false;
    if (verdict === 'FAIL' || promotion === 'rejected' || row.metrics?.pass_gate === false) return false;
    return algoStatusBucket(row) !== '재검증 필요';
  }

  function formatMetric(value, digits = 2) {
    if (!Number.isFinite(value)) return '-';
    return `${value > 0 ? '+' : ''}${value.toFixed(digits).replace(/\.00$/, '')}`;
  }

  function formatDisplayValue(value, key = '') {
    if (value == null || value === '') return '-';
    if (typeof value === 'boolean') return value ? 'true' : 'false';
    const numeric = typeof value === 'number'
      ? value
      : (/^[+-]?\d+(?:\.\d+)?$/.test(String(value).trim()) ? Number(String(value).trim()) : NaN);
    if (!Number.isFinite(numeric)) return String(value);
    const metricKey = String(key || '').toLowerCase();
    const signed = /bps|mean|median|net|pnl|expectancy|return|gap|score|edge|alpha/.test(metricKey);
    const decimalMetric = /bps|mean|median|net|pnl|expectancy|return|gap|score|edge|alpha|pf|factor|rate|pct|ratio|share|drawdown|loss|profit/.test(metricKey);
    if (!decimalMetric && Number.isInteger(numeric)) return numeric.toLocaleString('en-US');
    const digits = /rate|pct|ratio|share/.test(metricKey) ? 1 : 2;
    const body = numeric.toLocaleString('en-US', {
      minimumFractionDigits: decimalMetric ? digits : 0,
      maximumFractionDigits: digits,
    });
    return signed && numeric > 0 ? `+${body}` : body;
  }

  function metricClass(value) {
    if (!Number.isFinite(value)) return 'neutral';
    if (value > 0) return 'pos';
    if (value < 0) return 'neg';
    return 'neutral';
  }

  function renderAlgoMetricSpark(row) {
    const values = algoWaterfallItems(row).map((item) => item.value);
    if (!values.length) return '';
    const max = Math.max(...values.map((value) => Math.abs(value)), 1);
    return `<div class="algo-spark">${values.map((value) => `<i class="${value < 0 ? 'negbar' : 'posbar'}" style="height:${Math.max(12, Math.abs(value) / max * 36)}px"></i>`).join('')}</div>`;
  }

  function renderAlgoMetricChips(row, limit) {
    const entries = Object.entries(row.metrics || {}).slice(0, limit);
    if (!entries.length) return '<span><b>metrics</b>-</span>';
    return entries.map(([key, value]) => `<span><b>${esc(key)}</b>${esc(formatDisplayValue(value, key))}</span>`).join('');
  }

  function renderHome() {
    renderHomeStats();
    renderHomeCalendar();
    renderHomeWeeklyTimeline();
  }

  async function renderHomeWeeklyTimeline() {
    const target = $('homeWeeklyTimeline');
    if (!target) return;
    try {
      const response = await fetch('portal-weekly-pages.json?v=20260803-v2', {cache: 'no-store'});
      if (!response.ok) throw new Error(`${response.status} ${response.statusText}`);
      const catalog = await response.json();
      const weeks = Array.isArray(catalog.weeks) ? catalog.weeks : [];
      $('weeklyPageCount').textContent = `${Number(catalog.page_count || 0).toLocaleString('ko-KR')}개 페이지 · ${weeks.length}개 주차`;
      target.innerHTML = weeks.map((week, weekIndex) => `
        <details class="weekly-block" ${weekIndex < 2 ? 'open' : ''}>
          <summary>
            <div><strong>${esc(week.label)}</strong><span>${esc(week.week_start)}–${esc(week.week_end)}</span></div>
            <b>${esc(week.page_count)}개 페이지</b>
          </summary>
          <div class="weekly-tasks">${(week.tasks || []).map((task, taskIndex) => `
            <article class="weekly-task ${esc(task.origin_class || 'historical')}">
              <header class="weekly-task-head">
                <div class="weekly-task-labels">
                  <span>${esc(task.track_label || `연구축 ${String(taskIndex + 1).padStart(2, '0')}`)}</span>
                  ${task.session_origin ? `<em>${esc(task.session_origin)}</em>` : ''}
                </div>
                <h3>${esc(task.task)}</h3>
                ${task.context ? `<p>${esc(task.context)}</p>` : ''}
              </header>
              <div class="weekly-page-list">${(task.pages || []).map((row) => `
                <a class="weekly-page-link ${row.featured ? 'featured' : ''} ${row.status === 'ARCHIVE' ? 'archive' : row.status === 'PENDING' ? 'pending' : ''}" href="${esc(row.href)}">
                  <strong>${row.featured ? '<em>MAIN</em>' : ''}${esc(row.title)}</strong><time datetime="${esc(row.created_date)}">${esc(String(row.created_date || '').slice(5).replace('-', '/'))}</time>
                  <p>${esc(row.description)}</p>
                </a>`).join('')}</div>
            </article>`).join('')}</div>
        </details>`).join('') || '<div class="empty-card">주차별로 표시할 페이지가 없습니다.</div>';
    } catch (error) {
      target.innerHTML = `<div class="empty-card error-card">주차별 페이지 목록을 불러오지 못했습니다: ${esc(error.message)}</div>`;
    }
  }

  function renderHomeStats() {
    const target = $('homeStats');
    if (!target) return;
    const s = state || {};
    const stats = [
      ['미팅', s.advisor?.meetings?.length || 0],
      ['이슈', s.issues?.entries?.length || 0],
      ['알고리즘', s.algorithm_board?.entries?.length || 0],
    ];
    target.innerHTML = stats.map(([label, value]) => `<article><b>${esc(value)}</b><span>${esc(label)}</span></article>`).join('');
  }

  function renderHomeCalendar() {
    const target = $('homeCalendar');
    if (!target) return;
    const rows = calendarRows(state || {}).filter((item) => eventDate(item));
    if (!rows.length) return empty(target, '캘린더에 표시할 날짜 항목이 없습니다.');
    renderMonthCalendar(target, rows, selectedCalendarMonth(rows, 'home'), {
      titleEl: $('homeCalendarTitle'),
      mode: 'home',
    });
  }

  function renderCalendarPage() {
    const target = $('pageList');
    if (!target) return;
    const rows = calendarRows(state || {}).filter((item) => eventDate(item));
    if (!rows.length) return empty(target, '캘린더에 표시할 날짜 항목이 없습니다.');
    const monthKey = selectedCalendarMonth(rows, 'page');
    target.innerHTML = `<section class="calendar-page-shell">
      <div class="calbox"><div id="pageCalendar" class="month-calendar"></div><p class="calendar-legend"><span class="dot meeting"></span> 미팅 <span class="dot issue"></span> 이슈 <span class="dot task"></span> 회의록</p></div>
    </section>`;
    renderMonthCalendar($('pageCalendar'), rows, monthKey, {mode: 'page'});
  }

  function selectedCalendarMonth(rows, mode) {
    const params = new URLSearchParams(window.location.search);
    const queryMonth = mode === 'page' ? params.get('month') : '';
    if (/^\d{4}-\d{2}$/.test(queryMonth || '')) return queryMonth;
    const latest = rows.map(eventDate).filter(Boolean).sort().at(-1) || new Date().toISOString().slice(0, 7);
    return latest.slice(0, 7);
  }

  function shiftMonth(monthKey, delta) {
    const [year, month] = monthKey.split('-').map(Number);
    const date = new Date(Date.UTC(year, month - 1 + delta, 1));
    return `${date.getUTCFullYear()}-${String(date.getUTCMonth() + 1).padStart(2, '0')}`;
  }

  function renderMonthCalendar(target, rows, monthKey, options = {}) {
    const [year, month] = monthKey.split('-').map(Number);
    if (options.titleEl) options.titleEl.textContent = `${year}년 ${month}월 캘린더`;
    const firstDay = new Date(Date.UTC(year, month - 1, 1)).getUTCDay();
    const daysInMonth = new Date(Date.UTC(year, month, 0)).getUTCDate();
    const byDate = new Map();
    rows.forEach((item) => {
      const date = eventDate(item);
      if (!date.startsWith(`${year}-${String(month).padStart(2, '0')}-`)) return;
      if (!byDate.has(date)) byDate.set(date, []);
      byDate.get(date).push(item);
    });

    const cells = [];
    for (let i = 0; i < firstDay; i += 1) cells.push('<div class="cal-cell muted-cell"></div>');
    for (let day = 1; day <= daysInMonth; day += 1) {
      const date = `${year}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`;
      const items = byDate.get(date) || [];
      cells.push(`
        <div class="cal-cell ${items.length ? 'has-events' : ''}">
          <div class="cal-day">${day}</div>
          <div class="cal-events">
            ${items.slice(0, 3).map(renderCalendarEvent).join('')}
            ${items.length > 3 ? `<span class="cal-more">+${items.length - 3}</span>` : ''}
          </div>
        </div>
      `);
    }
    const prev = shiftMonth(monthKey, -1);
    const next = shiftMonth(monthKey, 1);
    target.innerHTML = `<div class="cal-toolbar">
      <button type="button" data-cal-month="${prev}" aria-label="이전 달">‹</button>
      <strong>${year}년 ${month}월</strong>
      <button type="button" data-cal-month="${next}" aria-label="다음 달">›</button>
    </div><div class="cal-weekdays">${['일', '월', '화', '수', '목', '금', '토'].map((d) => `<span>${d}</span>`).join('')}</div><div class="cal-grid">${cells.join('')}</div>`;
    target.querySelectorAll('[data-cal-month]').forEach((button) => {
      button.addEventListener('click', () => {
        const nextMonth = button.dataset.calMonth;
        if (options.mode === 'page') {
          const url = new URL(window.location.href);
          url.searchParams.set('month', nextMonth);
          window.history.replaceState({}, '', url);
          renderCalendarPage();
        } else {
          renderMonthCalendar(target, rows, nextMonth, options);
        }
      });
    });
  }

  function rowsForPage() {
    const s = state || {};
    const map = {
      'algorithm-board': s.algorithm_board?.entries || [],
      issues: s.issues?.entries || [],
      board: s.board?.tasks || [],
      'llm-minutes': s.meeting_minutes?.entries || [],
      calendar: calendarRows(s),
      'advisor-decisions': s.advisor?.decisions || [],
      'advisor-shares': s.advisor?.shares || [],
      'advisor-feedback': s.advisor?.feedback || [],
    };
    return map[page] || [];
  }

  function calendarRows(s) {
    const rows = [];
    (s.advisor?.meetings || []).forEach((m) => rows.push({...m, type: '미팅'}));
    (s.issues?.entries || []).forEach((m) => rows.push({...m, type: '이슈'}));
    (s.meeting_minutes?.entries || []).forEach((m) => rows.push({...m, type: '회의록'}));
    return rows.sort((a, b) => String(b.date || b.created_at || '').localeCompare(String(a.date || a.created_at || '')));
  }

  function eventDate(item) {
    const date = String(item.date || item.created_at || '').slice(0, 10);
    return /^\d{4}-\d{2}-\d{2}$/.test(date) ? date : '';
  }

  function eventHref(item) {
    if (item.type === '미팅' && item.id) return `meeting.html?id=${encodeURIComponent(item.id)}`;
    if (item.type === '이슈') return 'issues.html';
    if (item.type === '회의록') return minutesHref(item);
    return 'calendar.html';
  }

  function eventClass(item) {
    if (item.type === '미팅') return 'meeting';
    if (item.type === '이슈') return 'issue';
    return 'task';
  }

  function renderCalendarEvent(item) {
    const title = item.title || item.name || item.topic || item.id || item.type || '항목';
    return `<a class="cal-event ${eventClass(item)}" href="${eventHref(item)}">${esc(title)}</a>`;
  }

  function renderReadonlyCard(item) {
    const title = item.title || item.name || item.topic || item.strategy || item.agent || item.iteration_id || item.id || '제목 없음';
    const meta = [item.date || item.created_at, item.status, item.stage, item.family, item.type, item.symbol, item.role].filter(Boolean).join(' · ');
    const body = page === 'llm-minutes'
      ? (item.body || item.summary || '')
      : (item.summary || item.body || item.hypothesis || item.evidence || item.text || item.narrative || item.interpretation || item.review || item.next || item.next_action || item.request || '');
    const bodyLimit = page === 'llm-minutes' ? 9000 : 1200;
    const metrics = item.metrics && typeof item.metrics === 'object'
      ? `<div class="metric-chip-row">${Object.entries(item.metrics).slice(0, 8).map(([k, v]) => `<span><b>${esc(k)}</b>${esc(formatDisplayValue(v, k))}</span>`).join('')}</div>`
      : '';
    const href = (page === 'calendar' || page === 'index') && item.id && item.type ? eventHref(item) : '';
    const heading = href ? `<a href="${href}">${esc(title)}</a>` : esc(title);
    return `<article class="readonly-card"><div class="readonly-meta">${esc(meta)}</div><h2>${heading}</h2>${metrics}<div class="markdown-body compact-body">${renderMarkdown(compactText(body, bodyLimit))}</div>${renderExtra(item)}</article>`;
  }

  function renderExtra(item) {
    const fields = [];
    if (item.why_profit) fields.push(['수익 가설', item.why_profit]);
    if (item.risk) fields.push(['리스크', item.risk]);
    if (item.next_action) fields.push(['다음 액션', item.next_action]);
    if (item.artifacts && page !== 'llm-minutes') fields.push(['산출물', item.artifacts]);
    if (!fields.length) return '';
    return `<div class="extra-fields">${fields.map(([k, v]) => `<section><h3>${esc(k)}</h3><div class="markdown-body compact-body">${renderMarkdown(compactText(v, 900))}</div></section>`).join('')}</div>`;
  }

  function empty(target, message) {
    target.innerHTML = `<div class="empty-card">${esc(message)}</div>`;
  }

  function inlineMarkdown(value) {
    return esc(value).replace(/`([^`]+)`/g, '<code>$1</code>').replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>').replace(/\[([^\]]+)\]\(([^)]+)\)/g, '<a href="$2">$1</a>');
  }

  function renderMarkdown(source) {
    const lines = String(source || '').replace(/\r\n/g, '\n').split('\n');
    const out = [];
    let paragraph = [];
    let list = null;
    const flushParagraph = () => { if (paragraph.length) { out.push(`<p>${inlineMarkdown(paragraph.join(' '))}</p>`); paragraph = []; } };
    const flushList = () => { if (list) { out.push(`<${list.type}>${list.items.map((item) => `<li>${inlineMarkdown(item)}</li>`).join('')}</${list.type}>`); list = null; } };
    for (let i = 0; i < lines.length; i += 1) {
      const trimmed = lines[i].trim();
      if (!trimmed) { flushParagraph(); flushList(); continue; }
      if (trimmed.startsWith('```')) {
        flushParagraph(); flushList();
        const code = [];
        i += 1;
        while (i < lines.length && !lines[i].trim().startsWith('```')) { code.push(lines[i]); i += 1; }
        out.push(`<pre><code>${esc(code.join('\n'))}</code></pre>`);
        continue;
      }
      if (trimmed.startsWith(':::codecompare')) {
        flushParagraph(); flushList();
        const title = trimmed.replace(/^:::codecompare\s*/, '');
        const code = [];
        i += 1;
        while (i < lines.length && lines[i].trim() !== ':::') { code.push(lines[i]); i += 1; }
        const [left, right = ''] = code.join('\n').split('---right---');
        out.push(`<div class="code-compare"><div class="code-compare-title">${esc(title)}</div><pre><code>${esc(left.trim())}</code></pre><pre><code>${esc(right.trim())}</code></pre></div>`);
        continue;
      }
      if (/^#{1,4}\s+/.test(trimmed)) {
        flushParagraph(); flushList();
        const depth = Math.min(trimmed.match(/^#+/)[0].length, 4);
        out.push(`<h${depth}>${inlineMarkdown(trimmed.replace(/^#{1,4}\s+/, ''))}</h${depth}>`);
        continue;
      }
      if (/^!\[[^\]]*\]\([^)]+\)/.test(trimmed)) {
        flushParagraph(); flushList();
        const match = trimmed.match(/^!\[([^\]]*)\]\(([^)]+)\)/);
        out.push(`<figure><img src="${esc(match[2])}" alt="${esc(match[1])}"><figcaption>${esc(match[1])}</figcaption></figure>`);
        continue;
      }
      if (trimmed.includes('|') && i + 1 < lines.length && /^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$/.test(lines[i + 1])) {
        flushParagraph(); flushList();
        const tableLines = [trimmed];
        i += 2;
        while (i < lines.length && lines[i].trim().includes('|')) { tableLines.push(lines[i].trim()); i += 1; }
        i -= 1;
        out.push(renderTable(tableLines));
        continue;
      }
      const bullet = trimmed.match(/^[-*]\s+(.+)$/);
      const numbered = trimmed.match(/^\d+\.\s+(.+)$/);
      if (bullet || numbered) {
        flushParagraph();
        const type = bullet ? 'ul' : 'ol';
        if (!list || list.type !== type) flushList();
        if (!list) list = {type, items: []};
        list.items.push((bullet || numbered)[1]);
        continue;
      }
      paragraph.push(trimmed);
    }
    flushParagraph(); flushList();
    return out.join('\n');
  }

  function renderTable(lines) {
    const cells = (line) => line.replace(/^\||\|$/g, '').split('|').map((cell) => cell.trim());
    const header = cells(lines[0]);
    const rows = lines.slice(1).map(cells);
    return `<table><thead><tr>${header.map((cell) => `<th>${inlineMarkdown(cell)}</th>`).join('')}</tr></thead><tbody>${rows.map((row) => `<tr>${row.map((cell) => `<td>${inlineMarkdown(cell)}</td>`).join('')}</tr>`).join('')}</tbody></table>`;
  }

  function applyGlossaryTooltips(root = document.querySelector('.content')) {
    if (page === 'llm-minutes') return;
    if (!root || !document.createTreeWalker || !glossaryTerms.length) return;
    const counts = new Map();
    const pattern = new RegExp(`(^|[^A-Za-z0-9_])(${glossaryTerms.map(escapeRegExp).join('|')})(?![A-Za-z0-9_])`, 'gi');
    const skipSelector = 'a,button,code,pre,script,style,input,textarea,select,.term-tip,.metric-chip-row,.minutes-rollup';
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
      acceptNode(node) {
        const value = node.nodeValue || '';
        if (!value.trim() || value.length > 1600) return NodeFilter.FILTER_REJECT;
        const parent = node.parentElement;
        if (!parent || parent.closest(skipSelector)) return NodeFilter.FILTER_REJECT;
        pattern.lastIndex = 0;
        return pattern.test(value) ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT;
      },
    });
    const nodes = [];
    while (nodes.length < 180) {
      const node = walker.nextNode();
      if (!node) break;
      nodes.push(node);
    }
    nodes.forEach((node) => linkGlossaryNode(node, pattern, counts));
  }

  function linkGlossaryNode(node, pattern, counts) {
    const value = node.nodeValue || '';
    const frag = document.createDocumentFragment();
    let cursor = 0;
    let changed = false;
    pattern.lastIndex = 0;
    for (const match of value.matchAll(pattern)) {
      const full = match[0];
      const prefix = match[1] || '';
      const term = match[2];
      const start = match.index + prefix.length;
      const key = glossaryKey(term);
      if (!key || (counts.get(key) || 0) >= 8) continue;
      if (start > cursor) frag.appendChild(document.createTextNode(value.slice(cursor, start)));
      const span = document.createElement('span');
      span.className = 'term-tip';
      span.tabIndex = 0;
      span.dataset.tip = glossary[key];
      span.textContent = value.slice(start, start + term.length);
      frag.appendChild(span);
      counts.set(key, (counts.get(key) || 0) + 1);
      cursor = start + term.length;
      changed = true;
    }
    if (!changed) return;
    if (cursor < value.length) frag.appendChild(document.createTextNode(value.slice(cursor)));
    node.parentNode.replaceChild(frag, node);
  }

  function glossaryKey(term) {
    const lower = String(term || '').toLowerCase();
    return glossaryTerms.find((key) => key.toLowerCase() === lower);
  }

  function escapeRegExp(value) {
    return String(value).replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  }

  function attachChrome() {
    document.querySelector('.menu')?.addEventListener('click', () => document.body.classList.toggle('nav-open'));
    document.body.insertAdjacentHTML('beforeend', '<div class="nav-scrim"></div>');
    document.querySelector('.nav-scrim')?.addEventListener('click', () => document.body.classList.remove('nav-open'));
  }

  function routeRender() {
    if (page === 'index') renderHome();
    else if (page === 'advisor') renderAdvisor();
    else if (page === 'meeting') renderMeeting();
    else if (page === 'algorithm-board') renderAlgorithmBoard();
    else if (page === 'llm-minutes') renderLlmMinutes();
    else if (page === 'calendar') renderCalendarPage();
    else if (page === 'ai-reports') renderAiReports();
    else renderGenericList();
    applyGlossaryTooltips();
  }

  document.addEventListener('DOMContentLoaded', async () => {
    attachChrome();
    try { await loadState(); }
    catch (err) { document.querySelector('.content')?.insertAdjacentHTML('afterbegin', `<div class="empty-card error-card">저장 API를 불러오지 못했습니다: ${esc(err.message)}</div>`); }
  });
})();
