# Refinement 30개 Discovery 재백테스트 취합

- 날짜: `20260316`
- 종목: 보통주 2,661개
- 실행: LONG, canonical V9, 실제 BID1/ASK1, 23bp, 고정 청산
- 후보: 30개 = ALL_DECISIONS 15개 + LOSS_FILLED_ONLY 15개
- Discovery 순손익 양수: 2개

## 순손익 상위 5개

| 순위 | 후보 | 원천 | 결정 | 체결 | 순손익(bps) | Discovery 양수 |
|---:|---|---|---:|---:|---:|---|
| 1 | `AD__KS006__03` | ALL_DECISIONS | 177 | 56 | 506.10 | 예 |
| 2 | `AD__KS008__03` | ALL_DECISIONS | 524 | 142 | 207.03 | 예 |
| 3 | `AD__KS006__01` | ALL_DECISIONS | 23 | 3 | -43.39 | 아니오 |
| 4 | `LF__KS005__02` | LOSS_FILLED_ONLY | 48 | 5 | -259.30 | 아니오 |
| 5 | `LF__KS004__02` | LOSS_FILLED_ONLY | 38 | 9 | -521.07 | 아니오 |

## 해석 경계

이 결과는 Refinement에 사용한 같은 Discovery 날짜의 재생이다. Validation 결과가 아니며, 후보별 거래가 겹치므로 순손익을 서로 합산하지 않는다.
