# Research Performance Prototype

`02 차트 퍼스트`를 바탕으로 기존 Dami Lab 연구 포털에 연결할 수 있게 확장한 5페이지 정적 프로토타입이다.

## 보기

`index.html`을 연다. `file://`에서도 동작하며, 권장 방식은 상위 `outputs` 폴더에서 정적 서버를 여는 것이다.

```bash
python3 -m http.server 4174 --directory outputs
```

이후 `http://127.0.0.1:4174/research-performance/`로 접속한다.

## 중요

- 기존 `quant-lab` 12개 시안은 수정하지 않았다.
- 공통 가상 데이터와 차트 렌더러만 `../quant-lab/shared/`에서 읽는다.
- 전략명, 성과, 거래, run과 연구 노트는 모두 교체용 예시다.
- 주요 문구·카드·run·노트는 `content.js` 한 파일에서 바꾼다.
- `profile.html`의 대괄호 자리표시자는 배포 전 실제 정보로 교체해야 한다.
- 실제 연결 구조는 `INTEGRATION-GUIDE.md`에 정리했다.
- 검증 결과와 재실행 명령은 `VERIFICATION.md`에 정리했다.

## 콘텐츠 교체 순서

1. `content.js`에서 알고리즘, 전략 카드, 최근 결과, run, 연구 노트와 연구자 정보를 바꾼다.
2. 각 HTML의 `$000,000`, `00.0%`, `[여기에 ...]` 정적 자리표시자를 실제 값으로 바꾼다.
3. 예시 시계열을 실제 데이터로 교체한 뒤에만 `EXAMPLE TEMPLATE` 표기를 제거한다.
