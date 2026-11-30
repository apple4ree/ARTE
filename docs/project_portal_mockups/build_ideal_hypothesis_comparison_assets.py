#!/usr/bin/env python3
"""Stage the human-authored H01-H09 originals and their comparison data for the portal."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
SITE = ROOT / "docs/project_portal_mockups/hybrid_site"
KO_SOURCE = ROOT / "docs/research/tick_profit_hypotheses_H01-H09.md"
EN_SOURCE = ROOT / "docs/research/tick_profit_hypotheses_H01-H09_EN.md"
REPORT_SOURCE = SITE / "generation-agent-input-mode-report.json"
GENERATED_SOURCES = [
    (
        "Feature Profile · MK01 · repeat 01",
        "수익·실패 feature 요약을 읽어 실제로 생성한 가설 원문",
        ROOT / "iterations/generation_agent_input_comparison_clean_safe_20260316_20260320_v1/runs/feature_profile/MK01/all_dates/repeat_01/hypothesis_proposals.json",
        "generated-hypotheses-feature-profile-MK01-r01.json",
    ),
    (
        "수익 가격경로 · MK01 · repeat 01",
        "수익으로 label된 BID1·ASK1 경로만 읽어 실제로 생성한 가설 원문",
        ROOT / "iterations/generation_agent_input_comparison_clean_safe_20260316_20260320_v1/runs/profit_paths/MK01/all_dates/repeat_01/hypothesis_proposals.json",
        "generated-hypotheses-profit-paths-MK01-r01.json",
    ),
    (
        "수익 + 실패 가격경로 · MK01 · repeat 01",
        "수익·실패 BID1·ASK1 경로를 대조해 실제로 생성한 가설 원문",
        ROOT / "iterations/generation_agent_input_comparison_clean_safe_20260316_20260320_v1/runs/profit_and_loss_paths/MK01/all_dates/repeat_01/hypothesis_proposals.json",
        "generated-hypotheses-profit-loss-paths-MK01-r01.json",
    ),
    (
        "원시 가격 전체 · MK01 · 5일 · repeat 02",
        "label 없이 5일 BID1·ASK1 원시 경로를 읽어 실제로 생성한 가설 원문",
        ROOT / "iterations/generation_agent_input_comparison_clean_safe_20260316_20260320_v1/runs/raw_price_days/MK01/days_5/repeat_02/hypothesis_proposals.json",
        "generated-hypotheses-raw-price-MK01-days5-r02.json",
    ),
]


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def stage_exact(source: Path, destination_name: str) -> Path:
    destination = SITE / destination_name
    destination.write_bytes(source.read_bytes())
    if sha256(source) != sha256(destination):
        raise RuntimeError(f"byte-exact copy failed: {source}")
    return destination


def main() -> None:
    ko_copy = stage_exact(KO_SOURCE, "tick-profit-hypotheses-H01-H09.ko.md")
    en_copy = stage_exact(EN_SOURCE, "tick-profit-hypotheses-H01-H09.en.md")
    generated_originals = []
    for label, description, source, destination_name in GENERATED_SOURCES:
        destination = stage_exact(source, destination_name)
        generated_originals.append({
            "label": label,
            "description": description,
            "source_path": str(source.relative_to(ROOT)),
            "staged_path": destination.name,
            "sha256": sha256(source),
        })
    report = json.loads(REPORT_SOURCE.read_text(encoding="utf-8"))
    audit = report["abstraction_audit"]
    total = report["experiment"]["completed_hypotheses"]
    if (total, audit["with_explicit_entry_rule"], audit["with_explicit_exit_rule"]) != (978, 0, 0):
        raise RuntimeError("comparison baseline changed; refresh the human-vs-generated analysis")

    payload = {
        "schema": "ideal_hypotheses_vs_generation.v1",
        "title": "사람이 쓴 이상 가설 H01-H09와 현재 생성 가설의 직접 비교",
        "scope": {
            "ideal": "H01-H09는 사람 작성 연구 후보이며 수익성 검증 완료 전략이 아니다.",
            "generated": "비교 대상은 2026-03-16~20, 4개 입력 방식에서 생성된 discovery-only 가설 978개다.",
            "not_a_profitability_comparison": "두 쪽 모두 이 표만으로 수익성이 증명되지는 않는다. 여기서는 가설 명세의 차이만 비교한다.",
        },
        "summary": "핵심 차이는 말투가 아니라 가설의 닫힘 정도다. 이상 가설은 관측 순서와 확인 trigger, 다음 틱 실행, 무효화·청산, 비교 시험을 한 episode 안에 묶는다. 현재 생성 가설은 관측 단서와 가능한 시장 설명은 풍부하지만, 그 설명을 언제 한 번의 거래로 실행·중단할지 비워 둔다.",
        "ideal_structure": {
            "count": 9,
            "sections_per_hypothesis": [
                "핵심 가설 / Core Hypothesis",
                "예상 관측 순서 / Expected Observable Sequence",
                "진입 규칙 / Entry Rule",
                "무효화 및 청산 / Invalidation and Exit",
                "수익 원천 / Source of Profit",
                "메커니즘 검증 / Mechanism Tests",
                "주요 위험 / Main Risks",
            ],
            "shared_execution": "다음 틱 ask1 매수, bid1 청산, 왕복 23bps와 추가 슬리피지 차감, episode당 1회 시도라는 공통 실행 계약을 문서 첫머리에 둔다.",
        },
        "generated_originals": generated_originals,
        "generated_structure": {
            "count": total,
            "with_falsification_text": audit["with_falsification_text"],
            "with_execution_assumption_text": audit["with_execution_assumption_text"],
            "with_explicit_entry_rule": audit["with_explicit_entry_rule"],
            "with_explicit_exit_rule": audit["with_explicit_exit_rule"],
            "mechanism_count": 91,
            "note": "현재 산출물에는 observed_clues, market_chain, alternative_explanations, failure_modes, falsification_requirements, execution_chain_assumptions가 있다. 단, 이는 연구 메모의 문장 필드이고 확정 주문 규칙은 아니다.",
        },
        "dimensions": [
            {
                "dimension": "가설의 기본 단위",
                "ideal": "원인 상태 → 확인 신호 → 한 번의 진입 → 무효화 또는 청산으로 닫힌 episode.",
                "generated": "관측 단서 → 가능한 경제적 설명 → 이후 가격 조정 가능성의 연관 메모.",
                "meaning": "현재 생성본은 설명을 만든다. 이상안은 설명이 맞을 때만 거래하게 만드는 상태 기계다.",
            },
            {
                "dimension": "시간 순서",
                "ideal": "H01-H09 모두 setup과 confirmation을 분리한다. H01·H06·H09는 특히 '그 상태만으로 진입 금지, 후속 확인 뒤 진입'을 명시한다.",
                "generated": "978개 모두 설정 조건과 확인 조건의 순서, 지속 시간, episode 경계가 확정돼 있지 않다.",
                "meaning": "같은 feature가 한 틱에 함께 보였다는 사실과, 앞선 원인이 뒤의 확인을 만들었다는 사실은 다르다.",
            },
            {
                "dimension": "문턱값과 논리식",
                "ideal": "정확한 값은 D0 분위수 또는 사전 정의 탐색공간에서 정하고 동결한다는 규칙을 둔다. 어떤 조건을 같이 요구하는지도 적는다.",
                "generated": "확정 진입 규칙 0/978. 임계값, AND·OR, 제외 조건이 비어 있다.",
                "meaning": "이상안도 숫자를 아직 임의로 고정하지 않는다. 대신 숫자를 정할 위치와 재사용하면 안 되는 경계를 정한다.",
            },
            {
                "dimension": "실행 가격과 중단",
                "ideal": "공통으로 next-tick ask1 진입, bid1 청산, 23bps 비용, 주문 크기 제한, episode 1회 시도를 둔다. 각 H에는 별도 무효화·청산 조건이 있다.",
                "generated": "실행 가정 문장은 978/978에 있지만 확정 청산 규칙은 0/978이다. 대체로 비용·fill을 나중에 확인해야 한다는 경고로 끝난다.",
                "meaning": "실행 위험을 언급하는 것과, 손익 계산 가능한 행동을 지정하는 것은 다른 일이다.",
            },
            {
                "dimension": "메커니즘 반증",
                "ideal": "각 H는 matched control, dose-response, 선후관계, 실제 bid1 경로 중 해당 시험을 적어 둔다.",
                "generated": "반증 문장은 978/978에 있으나, 후보별 rule·control·평가량으로 결박돼 있지 않다.",
                "meaning": "현재 생성본도 반대 설명을 알고 있다. 이상안은 그 반대 설명을 이기지 못하면 버리는 측정 실험까지 적는다.",
            },
            {
                "dimension": "데이터가 모자랄 때의 태도",
                "ideal": "공격적 체결, 주문 ID, 큐 순번처럼 안 보이는 것은 proxy 또는 제외 대상으로 밝힌다. H02·H06·H08은 특히 관측 한계를 위험에 남긴다.",
                "generated": "네 입력 방식은 주어진 요약표·BID1/ASK1 경로·label 안에서 설명을 만들었다. raw 가격 입력은 order-flow나 깊은 호가의 원인을 직접 구분할 수 없다.",
                "meaning": "가설 품질은 문장을 길게 쓰는 문제가 아니라, 필요한 관측값이 실제로 있는지 먼저 정하는 문제다.",
            },
            {
                "dimension": "수익성 주장",
                "ideal": "9개 모두 연구 후보이며, next-tick bid1/ask1·23bps·미관측 D1/D2 검증 전에는 수익 알고리즘이 아니라고 명시한다.",
                "generated": "978개도 discovery-only이며 수익성 판정 산출물이 아니다.",
                "meaning": "이 비교의 결론은 '이상안이 더 수익성 있다'가 아니다. '백테스트 가능한 가설의 입력 명세가 더 닫혀 있다'다.",
            },
        ],
        "mappings": [
            {
                "id": "H01",
                "title_ko": "매도 충격 흡수 후 반등",
                "title_en": "Rebound After Sell-Shock Absorption",
                "ideal_path": "강한 매도·하락 → 추가 매도에도 신저가 없음 → bid 회복·매도 약화 → microprice/OFI 매수 전환 → 다음 틱 매수.",
                "closest_generated": "가장 흔한 '매도 압력 흡수·소진 → 반등' 가족. Feature Profile 90개 중 47개가 이 전이다.",
                "generated_example": "MK01_H01, Broad sell-pressure exhaustion and rebound: 낮은 depth OFI·최근 수익률·microprice velocity가 future quality-Profit과 함께 나타났고, 이후 상향 조정 가능성으로 해석.",
                "gap": "가장 가까운 가족이지만, 현재 예시는 공격적 매도·신저가 저항·bid 회복·최초 매수 확인의 순서를 한 거래 규칙으로 묶지 않는다.",
                "source": "runs/feature_profile/MK01/all_dates/repeat_01/hypothesis_proposals.json · MK01_H01",
            },
            {
                "id": "H02",
                "title_ko": "지속되는 매도에도 하락하지 않는 Failed Breakdown",
                "title_en": "Failed Breakdown Despite Persistent Selling",
                "ideal_path": "누적 매도·하락 → 단위 매도량당 하락폭 감소와 bid 고정 → 첫 양수 OFI/매수 확인 → 다음 틱 매수.",
                "closest_generated": "H01과 같은 흡수·반등 가족 및 'Bidward book rebalancing during a short markdown'류.",
                "generated_example": "MK01_H03은 하락 중 bidward imbalance 변화를 관찰하지만, 지속 매도량과 downside impact의 비율을 계산하지 않는다.",
                "gap": "'많은 매도에도 안 내려감'을 매도량으로 정규화하지 않으면, 단순 저변동·호가 정체와 흡수를 구분할 수 없다.",
                "source": "runs/feature_profile/MK01/all_dates/repeat_01/hypothesis_proposals.json · MK01_H03",
            },
            {
                "id": "H03",
                "title_ko": "분할 매수 주문의 지속에 따른 상승 추종",
                "title_en": "Continuation of a Split Buy Program",
                "ideal_path": "여러 창의 반복 매수 흐름 → ask 회복보다 매수 흐름이 빠름·bid 유지 → 다음 틱 매수.",
                "closest_generated": "수익 경로·원시 가격의 가격 모멘텀 지속 가족. 원시 가격 전체 683개 중 217개가 가격 모멘텀 지속으로 분류됐다.",
                "generated_example": "현재 가격경로 예시는 상승 또는 단기 반등의 모양을 말하지만, 여러 비중첩 창의 공격적 매수와 미완료 주문 흐름을 확인하지 않는다.",
                "gap": "과거 가격이 올랐다는 모양은 이미 끝난 상승일 수 있다. H03은 '후속 매수가 남아 있음'이라는 별도 원인을 요구한다.",
                "source": "generation-agent-input-mode-report.json · mechanism_analysis/raw price row",
            },
            {
                "id": "H04",
                "title_ko": "얇은 매도호가 통로에서의 상방 유동성 공백",
                "title_en": "Upward Liquidity Vacuum in a Thin Ask Corridor",
                "ideal_path": "L1-L5 ask 얇음·gap 큼·bid 유지·안전 spread → 매수/양수 OFI 시작 → ask 미보충 → 다음 틱 매수.",
                "closest_generated": "ask-side queue·depth 변화 또는 가격 모멘텀 설명이 가장 가깝다.",
                "generated_example": "MK01_H02는 ask queue arrival와 하락을 'ask-side liquidity replenishment'로 해석하지만, L1-L5 ask 공백과 동일 매수량 대비 큰 실행가격 충격을 검사하지 않는다.",
                "gap": "H04의 핵심은 매수 강도가 아니라 즉시 실행 가능한 매도 유동성의 부족이다. 현재 생성본은 이 두 원인을 분리하지 않는다.",
                "source": "runs/feature_profile/MK01/all_dates/repeat_01/hypothesis_proposals.json · MK01_H02",
            },
            {
                "id": "H05",
                "title_ko": "장기 매수 흐름 안의 단기 눌림 후 재상승",
                "title_en": "Resumption After a Short Pullback Within Persistent Buy Flow",
                "ideal_path": "장기 매수 flow·상승 추세 → 짧은 매도·제한된 눌림 → L2-L10 bid 유지 → 단기 매수 재확인 → 다음 틱 매수.",
                "closest_generated": "수익 가격경로의 'Short pullback within a still-higher twenty-tick context'가 표면 모양으로 가장 가깝다.",
                "generated_example": "MK01-DP-02는 5틱 pullback과 20틱 상승을 적지만, profit-only 표본이라 보통 pullback과 구별되는지 알 수 없다고 스스로 적는다.",
                "gap": "H05는 장기 상태와 단기 trigger를 나누고, 깊은 bid 유지로 추세 종료를 걸러낸다. 현재 예시는 두 가격 변화만 본다.",
                "source": "runs/profit_paths/MK01/all_dates/repeat_01/hypothesis_proposals.json · MK01-DP-02",
            },
            {
                "id": "H06",
                "title_ko": "깊은 호가 변화가 최우선 호가 재평가를 선행",
                "title_en": "Deep-Book Changes Lead Best-Quote Repricing",
                "ideal_path": "L2-L10 매수 우위·L1 중립 → 깊은 호가가 L1 쪽으로 이동 → L1 microprice 전환 → 다음 틱 매수.",
                "closest_generated": "Feature Profile의 off-best-book imbalance·depth OFI 설명.",
                "generated_example": "MK01_H03은 short markdown 중 off-best-book imbalance가 bidward가 된다고 해석한다.",
                "gap": "현재 예시는 깊은 호가 변화가 L1 변화보다 먼저였는지, L1 확인 뒤에도 bid1 수익이 남는지를 요구하지 않는다.",
                "source": "runs/feature_profile/MK01/all_dates/repeat_01/hypothesis_proposals.json · MK01_H03",
            },
            {
                "id": "H07",
                "title_ko": "스프레드 확대 후 매수호가 복구에 따른 가격 정상화",
                "title_en": "Price Normalization After Spread Widening and Bid Recovery",
                "ideal_path": "bid 하락형 spread 확대·작은 매도 → bid depth/price 복구 → spread가 bid 상승으로 축소 → 다음 틱 매수.",
                "closest_generated": "Feature Profile의 'Spread-change deterioration may identify stressed but reversible states'.",
                "generated_example": "MK02_H03은 spread 변화와 negative microprice velocity를 가역적 stress로 해석하지만, spread가 ask 하락이 아니라 bid 복구로 좁혀졌는지 구별하지 않는다.",
                "gap": "spread의 숫자만으로는 수익이 아니다. H07은 넓은 spread에서 매수하지 않고, 안전한 실행조건이 회복된 다음에만 진입한다.",
                "source": "runs/feature_profile/MK02/all_dates/repeat_01/hypothesis_proposals.json · MK02_H03",
            },
            {
                "id": "H08",
                "title_ko": "동일한 매수량의 가격 충격 가속",
                "title_en": "Acceleration in Price Impact per Unit of Buying",
                "ideal_path": "반복 매수 OFI → buy OFI당 bid/mid 반응 증가 → ask depth 감소·bid 유지 → 다음 틱 매수.",
                "closest_generated": "가격 모멘텀 지속 가족이 표면상 가깝지만, impact 상태를 별도 feature로 만들지 않았다.",
                "generated_example": "현재 978개 분류에서 buy OFI로 정규화한 price-response/impact 메커니즘은 확인되지 않았다.",
                "gap": "H08은 '더 많이 샀다'와 '같은 매수량이 더 크게 움직였다'를 나눈다. 후자가 없으면 모멘텀과 유동성 취약성을 분리할 수 없다.",
                "source": "generation-agent-input-mode-mechanisms.json · 978개 semantic mechanism index",
            },
            {
                "id": "H09",
                "title_ko": "L1과 깊은 호가의 불일치 해소",
                "title_en": "Resolution of an L1-versus-Deep-Book Disagreement",
                "ideal_path": "L1 매도 우위·L5/L10 매수 우위 → 매도에도 best bid 유지 → microprice 매수 전환 → 다음 틱 매수.",
                "closest_generated": "top-of-book/off-best-book imbalance 및 bidward book recovery 설명.",
                "generated_example": "MK01_H03은 imbalance 변화를 포착하지만 L1 약세와 deep-book 강세의 동시 불일치, 그리고 그 해소를 분리하지 않는다.",
                "gap": "한 개 imbalance 수치가 좋아졌다는 것만으로는 어느 레벨의 정보가 이겼는지 알 수 없다. H09는 불일치 자체와 해소 trigger를 신호로 쓴다.",
                "source": "runs/feature_profile/MK01/all_dates/repeat_01/hypothesis_proposals.json · MK01_H03",
            },
        ],
        "sources": [
            {"label": "한국어 이상 가설 원문", "path": "docs/research/tick_profit_hypotheses_H01-H09.md", "sha256": sha256(KO_SOURCE), "staged_path": ko_copy.name},
            {"label": "English ideal hypotheses original", "path": "docs/research/tick_profit_hypotheses_H01-H09_EN.md", "sha256": sha256(EN_SOURCE), "staged_path": en_copy.name},
            {"label": "현재 978개 가설 집계", "path": "docs/project_portal_mockups/hybrid_site/generation-agent-input-mode-report.json", "sha256": sha256(REPORT_SOURCE)},
            {"label": "현재 생성 가설 대표 원문", "path": "iterations/generation_agent_input_comparison_clean_safe_20260316_20260320_v1/runs/feature_profile/MK01/all_dates/repeat_01/hypothesis_proposals.json"},
            {"label": "수익 경로 대표 원문", "path": "iterations/generation_agent_input_comparison_clean_safe_20260316_20260320_v1/runs/profit_paths/MK01/all_dates/repeat_01/hypothesis_proposals.json"},
        ],
    }
    output = SITE / "ideal-hypotheses-vs-generation-comparison.json"
    output.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {ko_copy.relative_to(ROOT)} ({ko_copy.stat().st_size} bytes)")
    print(f"wrote {en_copy.relative_to(ROOT)} ({en_copy.stat().st_size} bytes)")
    for row in generated_originals:
        print(f"wrote {Path(row['staged_path']).name}")
    print(f"wrote {output.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
