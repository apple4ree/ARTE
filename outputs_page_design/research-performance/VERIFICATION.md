# Research Performance 검증 기록

## 정적 검사

- HTML 5개에 doctype, `lang="ko"`, viewport, title, main landmark 확인
- 모든 로컬 CSS·JavaScript·페이지 링크 대상 존재
- 중복 ID 0
- JavaScript 문법 검사 통과
- 모든 페이지에서 가상 데이터 또는 편집 필요 상태 고지
- 선택형 기간·거래 필터의 `aria-pressed` 동기화
- 키보드 focus ring과 모션 축소 설정 제공

다음 명령으로 다시 실행할 수 있다.

```bash
node outputs/research-performance/verify.mjs
node --check outputs/research-performance/site.js
```

## 브라우저 검사

- 5페이지를 390px와 1024px에서 총 10회 렌더링
- 모든 페이지에서 가로 overflow 0
- 각 페이지의 활성 내비게이션 1개
- 이름 없는 버튼 0, 중복 ID 0, 콘솔 오류 0
- 성과 홈: 누적 성과·낙폭 SVG 2개 렌더링
- 알고리즘: 누적 성과·낙폭·월별 히트맵 SVG 3개 렌더링
- 거래 장부: 5개 대표 거래와 캔들 SVG 렌더링
- `1Y` 기간 선택 후 시각·접근성 상태 동기화
- `최악` 거래 선택 후 `T-0229`, `−$5,820`으로 상세 동기화
- 모바일 성과 홈과 거래 장부 스크린샷 시각 확인

## 템플릿 상태

- 고유 전략명, 연구명, run 번호와 실제처럼 보이는 판정을 제거
- `content.js`에 전략 카드, 최근 결과, run, 연구 노트와 연구자 콘텐츠 집중
- 자산은 `ASSET-A` 형식, 거래는 `TRADE-EX-01` 형식으로 표시
- 모든 성과 수치와 날짜에 `EXAMPLE`, `예시`, 대괄호 자리표시자 사용
- 390px·1024px의 5페이지 10회 검사에서 고유 전략·연구명 노출 0, 빈 동적 영역 0
- 기존 사이트를 수정하거나 배포하지 않음
