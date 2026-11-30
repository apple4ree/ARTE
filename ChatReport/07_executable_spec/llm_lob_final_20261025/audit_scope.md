# audit 범위 (결과를 보기 전, 얼린 직후 기록)

과거 부재 지도 `ChatReport/15_llm_lob/final_test/history_counts.csv` 는 결과가 아니라 입력이다 (요청·기준표에서 실제 데이터만으로 계산, 경로·채점 없음).
등록서의 DATA 체크섬에 들어 있으며, 얼리기 전에 결과 폴더에 커밋되어 폴더 단위 audit 의 CHRONOLOGY 가 실패한다.
그래서 이 등록의 audit 은 결과 파일만 결과 경로로 준다:

    sh prereg.sh audit \
      --results ChatReport/15_llm_lob/final_test/final_runs.csv \
      --results ChatReport/15_llm_lob/final_test/final_summary.csv \
      --results ChatReport/15_llm_lob/final_test/final_confirm.csv \
      --results ChatReport/15_llm_lob/final_test/episodes_writer4.jsonl \
      --results ChatReport/15_llm_lob/constraint/constraints_final_gpt_v2.jsonl \
      ChatReport/07_executable_spec/llm_lob_final_20261025/preregistration.md
