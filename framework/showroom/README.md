# Strategy Atlas 자동 수집

- 실행: `ARTE_PYTHON="$(command -v python)" pm2 startOrRestart framework/showroom/ecosystem.config.cjs --only strategy-atlas-collector --update-env`
- 실행 목록 보존: `pm2 save`. 컨테이너 재생성 후 기존 홈을 연결하고 `pm2 resurrect`로 복원.
- 즉시 1회: `.venv/bin/python framework/showroom/collect.py` (주기 수집기가 실행 중이면 중복 실행하지 않음).
- 상태: `framework/showroom/state/schedule.json`, `state/collector-out.log`, 실험별 `state/*.log`.
- 다음 실행 예정은 마지막 수집 완료 후 12시간. 재시작해도 저장된 예정 시각을 사용하며, 기한이 지났으면 즉시 실행.

`framework/Experiments/*/00_research_context.json`을 탐색한다. 이름에 시각이 없는 KRX 실험은 Research Graph와 research_run.json의 created_at을 사용한다. 이름 끝의 UTC 실행 시각 또는 해당 기록 시각이
`20260915T124317Z` 이상인 실험이 대상이다. 예전 쇼룸 실험과 이후 실험을 함께 보존한다.
Discovery/Validation/Final 각 전략의 완료 요약과 실제 장부가 모두 있을 때 상세 데이터를 게시한다.
진행 중인 실험은 목록에 수집 대기로 표시한다. OOS2 상태는 표시하지만 OOS2 성과는 현재 쇼룸 구간에 포함하지 않는다.

소스 요약 해시 및 장부 크기/수정 시각이 바뀐 경우에만 다시 추출한다. 추출 시 장부 SHA-256을 기록하고,
추출 전후 원본이 달라지면 게시하지 않는다. `data/runs/<실험>/<버전>/`은 이전 결과를 덮어쓰지 않는다.
모든 파일을 복사한 뒤 `data/catalog.json`을 원자적으로 교체한다. 오류 시 직전 결과를 유지하고 오류 상태를 표시한다.
계좌 집계가 INCOMPLETE인 구간도 청산 거래의 실현손익과 미완료 표시를 함께 제공한다.

PM2 예약 수집에서는 SHOWROOM_SKIP_SDK=1로 새 요약 생성을 생략한다. 수동으로 요약을 요청하는 경우 Codex Python SDK(`openai_codex`)는 실험 상태가 달라졌을 때 상태 요약만 생성한다.
기존 Codex 로그인과 `SHOWROOM_CODEX_MODEL`(기본 `gpt-5.6-luna`)을 사용한다.
읽기 전용·승인 거절·셸 및 웹 검색 비활성 설정이며 수집이나 코드 변경을 모델에 맡기지 않는다.
요약은 `state/notes/`에 입력·결과·사용량을 보존한다. 호출 제한 180초. 실패해도 데이터 게시를 계속한다.

실험 결과 수집 사이에는 5분마다 상태 시각과 진행 중인 실험 목록만 갱신한다. status.json에 적힌 프로세스의 실행 인자에서 실험 폴더 이름까지 확인한 실험만 표시한다. 요청함 조회 기준은 서버 Agent의 처리 커서 시각이다. 백업 성공 시각과 함께 읽을 수 없으면 비워 둔다. 조회 시점에 15분 이상 지난 실행 상태는 대시보드에 확인 불가로 표시한다.

수집기는 PM2로 실행되지만 새 컨테이너 자체의 PM2 자동 시작 설정까지 생성하지 않는다.
`/home/dgu` 마운트, Python 환경, Codex 로그인, PM2를 복원해야 한다.
