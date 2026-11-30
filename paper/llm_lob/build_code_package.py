"""익명 코드 묶음 만들기 (제출용). 저장소 경로·사람 이름을 지우고, 사용권 있는 시장 자료와 그 파생물 (격자·렌더러 가중치) 은 넣지 않는다.

    python paper/llm_lob/build_code_package.py

만드는 것 (paper/llm_lob/):
- llm_lob_code.zip: 코드 (llm_lob/*.py, 요청 json), 사전등록서 (ChatReport/07_executable_spec/llm_lob_*), 결과 표 (ChatReport/15_llm_lob),
  원고 표 생성 코드 (make_tables.py), README.md
- llm_lob_responses.zip: LLM 원 응답 기록 (llm_lob/data/**/*.jsonl)
"""
import re
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HERE = Path(__file__).resolve().parent
SCRUB = [(re.compile(r"/home/dgu/tick/databento_us/split"), "<DATA_DIR>"), (re.compile(r"/home/dgu/tick/proj_claude_tick_finance"), "<REPO>"),
         (re.compile(r"/home/dgu[^\s\"']*"), "<PATH>"), (re.compile(r"\bMinseok\b"), "<AUTHOR>")]
CONFIG_SOURCE = 'SOURCE = Path(__import__("os").environ.get("LLM_LOB_DATA", "data/databento_xnas"))      # {date}/{symbol}_XNAS_{date}.parquet'

README = """# Let the LLM Write Constraints, Not Order Books: code and records

Anonymized code, pre-registrations, result tables and raw model responses for the paper.
Code comments and pre-registrations are written in Korean, the language the study was run in. File and function names follow the paper's terms.

## Contents

- `llm_lob/`: all code. Each module's docstring names the study it belongs to and the command to run it.
  Key modules: `grid.py` (one-second book grid from Databento XNAS data), `writer*.py` (agentic path writers), `renderer.py`, `renderer2.py`, `renderer3.py`
  (learned renderers), `constraint.py` (LLM constraint writer), `rule_constraint.py` (keyword-rule baseline), `seqdisc.py` (discriminators), and one
  `*_test.py` per pre-registered study (`agent_test` = 8th, `writer_test` = 9th, `texture_test` = 10th, `novelty` = 11th, `novel_test` = 12th,
  `novel_render` = 13th, `robust_test` = 14th, `final_test` = 15th, `render_test` = 16th, `constraint_test` = 17th, `revise_test` = 18th).
- `preregistrations/`: one folder per study with the frozen pre-registration, deviations and audit scope. Commit hashes refer to the
  original (non-anonymous) repository and cannot be checked here.
- `results/`: every result table (csv) and episode file used in the paper. `make_tables.py` rebuilds the paper's tables and figures from them.
- `framework/analysis_templates/llm_lob_sensitivity.py`: descriptive evaluator, request, cell-coverage and fill-diagnostic reaggregation.
  Run `python framework/analysis_templates/llm_lob_sensitivity.py` on the supplied cached outcomes. This is not a new confirmatory test.
- `framework/analysis_templates/llm_lob_example.py`: illustrative regeneration of the first stored constraint request, using licensed data and renderer weights.
  The observed-market example CSV is excluded. Regeneration requires the data and weights described below.
- `llm_lob_responses.zip` (separate archive): raw model responses, one json line per call, keyed as in the code, so that every score can be
  recomputed without calling the models again.

## Running

1. Market data are licensed and not included. Put Databento XNAS MBP-10 data as `{date}/{symbol}_XNAS_{date}.parquet` under a folder and set
   `LLM_LOB_DATA` to it. Days: library Aug 17 to 21, 2026, development Aug 24 to 28 (NVDA, MSFT), test Aug 31 to Sep 14.
2. `python -m llm_lob.grid` and `python -m llm_lob.newstock grid` build the grid. Renderers are retrained with `python -m llm_lob.renderer train`,
   `python -m llm_lob.renderer2 train` and `python -m llm_lob.renderer3 train big` (GPU, results are not byte-identical across GPUs).
3. Unzip the responses into `llm_lob/data/` and run each study's `score` command. Calls whose responses are present are not repeated.
4. `python paper/llm_lob/make_tables.py results/test_0c061d804279b58d` rebuilds tables and available figures.
"""


def scrub(text):
    for pat, rep in SCRUB:
        text = pat.sub(rep, text)
    return text


def main():
    code = HERE / "llm_lob_code.zip"
    with zipfile.ZipFile(code, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("README.md", README)
        for f in sorted((ROOT / "llm_lob").glob("*.py")) + sorted((ROOT / "llm_lob").glob("requests_*.json")):
            text = f.read_text()
            if f.name == "config.py":
                text = re.sub(r'^SOURCE = Path\(.*$', CONFIG_SOURCE, text, flags=re.M)
            z.writestr(f"llm_lob/{f.name}", scrub(text))
        for d in sorted((ROOT / "ChatReport" / "07_executable_spec").glob("llm_lob_*")):
            for f in sorted(d.rglob("*")):
                if f.is_file():
                    z.writestr(f"preregistrations/{d.name}/{f.relative_to(d)}", scrub(f.read_text()))
        for f in sorted((ROOT / "ChatReport" / "15_llm_lob").rglob("*")):
            if f.is_file() and f.suffix in (".csv", ".json", ".jsonl", ".md", ".txt"):
                if f.name == "example_path.csv":
                    continue  # Contains an observed continuation from licensed market data.
                z.writestr(f"results/{f.relative_to(ROOT / 'ChatReport' / '15_llm_lob')}", scrub(f.read_text()))
        z.writestr("paper/llm_lob/make_tables.py", scrub((HERE / "make_tables.py").read_text()))
        for name in ("llm_lob_sensitivity.py", "llm_lob_example.py"):
            script = ROOT / "framework" / "analysis_templates" / name
            text = script.read_text().replace("ChatReport/15_llm_lob", "results")
            z.writestr(f"framework/analysis_templates/{name}", scrub(text))
    resp = HERE / "llm_lob_responses.zip"
    with zipfile.ZipFile(resp, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted((ROOT / "llm_lob" / "data").rglob("*.jsonl")):
            if "grid" in f.parts or "renderer" in f.parts:
                continue
            z.writestr(str(f.relative_to(ROOT / "llm_lob" / "data")), scrub(f.read_text()))
    for p in (code, resp):
        print(p.name, round(p.stat().st_size / 1e6, 1), "MB")
    # 남은 흔적 검사
    for p in (code, resp):
        with zipfile.ZipFile(p) as z:
            hits = [n for n in z.namelist() if re.search(r"home/dgu|Minseok|damilab|wjlee|cdi6578", z.read(n).decode("utf-8", "ignore"))]
        print(p.name, "identifying strings left in", len(hits), "files", hits[:5])


if __name__ == "__main__":
    main()
