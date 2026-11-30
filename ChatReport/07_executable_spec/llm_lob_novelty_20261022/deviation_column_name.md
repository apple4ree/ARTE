# 이탈 기록: 판정표 열 이름 충돌 (2026-10-22)

`novelty.confirm` 이 `pivot_table(index=[..., "writer"], columns="kind")` 뒤 `reset_index()` 에서 멈췄다. 기준표 작성자 열 이름
"writer" 와 방법 값 "writer" 가 같아 열이 겹쳤다 (ValueError: cannot insert writer, already exists). 집계 (부재 칸 수, 방법별 평균,
새로움 거리) 는 멈추기 전에 출력됐다.

동결 파일은 고치지 않는다. `novelty_confirm.py` 가 저장된 `novelty_cells.csv`·`novelty_runs.csv` 를 읽어, 작성자 열 이름만
"author" 로 바꾸고 `novelty.confirm` 과 같은 계산 (N1 요청 묶음 재표집 하한, N2·N3 부호 뒤집기 + Holm 2개, N4) 을 한다.
