"""정본 CLI. 연구 진입점은 자유 진입 조건 탐색 하나뿐이다."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from .config import TICK_ROOT, REPO, now_utc, write_json
from .workflows.free_research import (REFINEMENT_POPULATIONS, FreeResearchRequest,
                                      run as run_free_research)
from . import experience, memory as agent_memory


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="python -m framework")
    commands = root.add_subparsers(dest="command", required=True)

    research = commands.add_parser(
        "research",
        help=("Agent가 만든 LONG 진입 조건을 Discovery에서 탐색·Refinement한 뒤 "
              "Validation/Final에 고정 재생한다"),
    )
    research.add_argument("--output", required=True, type=Path)
    research.add_argument(
        "--memory", type=Path, default=None,
        help="Agent 메모리 파일. 지난 run 의 동결 unit 과 Validation 결과를 생성·정제 Agent 에 넣고, "
             "이 run 의 결과를 덧붙인다. 기본은 --output 옆 agent_memory.json. 항상 켜져 있다")
    research.add_argument(
        "--memory-past-only", action="store_true",
        help="이번 run 첫날보다 앞선 날짜의 메모리 항목만 Agent 에게 보인다. rolling 실험·등록 run 용. "
             "기본은 이번 run 이 읽는 날을 거친 항목만 뺀다")
    research.add_argument('--trajectory-lookup', default='voluntary',
                         choices=('voluntary', 'conditional', 'conditional_without_analysis'),
                         help='과거 작업 조회: 자발적 조회 또는 오류 시 조건부 조회')
    universe = research.add_mutually_exclusive_group(required=True)
    universe.add_argument("--symbol", action="append")
    universe.add_argument("--all-stocks", action="store_true", help="날짜별 ST 주식 전체, 입력 부재는 별도 기록")
    research.add_argument("--keep-active-share", type=float, default=1.0,
                          help="--all-stocks 에서 시가 단일가 거래대금 위 몇 할만 남기나 (1.0 = 다). 09:00 에 아는 값")
    research.add_argument("--min-open-price", type=float, default=0.0,
                          help="--all-stocks 에서 시가가 이 원 이상인 종목만 (0 = 거르지 않음)")
    research.add_argument("--tick-root", type=Path, default=TICK_ROOT)
    research.add_argument("--discovery-date", action="append", required=True)
    research.add_argument("--market-discovery", action="store_true",
                          help="가설 생성 전에 발굴 구간의 반복되는 시장 패턴을 찾아 Agent에 제공한다")
    research.add_argument("--observation-rounds", type=int, default=0,
                          help="발굴 구간에서 Agent가 관측식과 간격을 설계하고 보완할 횟수 (0이면 끔)")
    research.add_argument("--save-discovery-equity", action="store_true",
                          help="발굴 진입식 후보의 호가별 equity.parquet도 저장한다")
    research.add_argument("--validation-date", action="append", required=True)
    research.add_argument(
        "--final-date", "--backtest-date", dest="final_date", action="append", required=True
    )
    research.add_argument(
        "--strategy-source", type=Path,
        help="Agent 호출 대신 저장된 진입 조건 JSON을 그대로 사용한다",
    )
    research.add_argument("--strategy-count", type=int, default=8)
    research.add_argument("--variants-per-hypothesis", type=int, choices=(2, 3, 4))
    research.add_argument("--oos2-start", help="OOS2 시작일 YYYYMMDD, NAS 호가 스냅샷 추가 평가")
    research.add_argument("--oos2-end", help="OOS2 종료일 YYYYMMDD")
    research.add_argument("--oos2-root", type=Path, default=REPO / "data/nas_orderbook_preprocessed")
    research.add_argument("--model", default="gpt-5.6-luna")
    research.add_argument("--effort", default="medium")
    research.add_argument(
        "--agent-timeout", type=int, default=480,
        help="Agent 호출 하나의 초 단위 한도. 프롬프트가 크고 effort 가 높으면 늘린다",
    )
    research.add_argument(
        "--trials-per-strategy", type=int, default=50,
        help="전략마다 허용할 파라미터 격자 상한. 격자는 전수로 돈다",
    )
    research.add_argument(
        "--spread-floor-bps", type=str, default="",
        help="스프레드 문턱 격자(bps, 쉼표). 기본은 끔. 주면 모든 variant 와 정제 자식에 "
             "spread_to_round_trip_cost_ratio > 문턱 을 덧대고 Optuna 가 unit 마다 문턱을 찾는다 (예전 기본 60)",
    )
    research.add_argument(
        "--spread-floor-ticks", type=str, default="",
        help="스프레드 칸 수 문턱 격자(호가 칸 수, 쉼표). 기본은 끔. 주면 같은 식에 spread_ticks >= 문턱 을 "
             "덧대고 Optuna 가 함께 찾는다 (예전 기본 3,4,5,6,7,8)",
    )
    research.add_argument(
        "--optuna-processes", type=int, default=4,
        help="동시에 실행할 Optuna 백테스트 프로세스 수",
    )
    research.add_argument("--portfolio-mode", choices=("fixed", "compound"), default="fixed",
                          help="초기 1천만원, 기본 fixed 매번 최대 100만원 / compound 평가자산의 10%%")
    research.add_argument("--order-latency-ms", type=float, default=100.0,
                          help="신규·취소·정정 전송 지연(ms). 기본 100은 실측이 아닌 고정 시나리오. 0이면 지연 없음")
    research.add_argument("--exit-profile", choices=("trailing1pct", "trailing900", "trailing", "ask1"), default="trailing1pct",
                          help="trailing1pct 가 기본이다 (2026-10-27): 최고 ASK1 −1%% 추적 지정가, 손절 없이 1,800초. "
                               "trailing900 은 예전 기본으로, 최고 ASK1 −20bp 추적 지정가를 손절 없이 900초까지 ASK1 을 따라 "
                               "재게시하고, 끝나면 시장가. trailing 은 정본(최고 ASK1 −30bp 추적, 손절 −120bp, 지정가 60초). "
                               "ask1 은 매수 체결 직후 그 ASK1 에 매도 지정가를 고정 게시하는 스프레드 포획 청산")
    research.add_argument("--exit-search", action=argparse.BooleanOptionalAction, default=True,
                          help="발굴이 동결한 부모마다 청산 카탈로그 224칸과 --exit-profile 청산을 발굴 날에 전수로 "
                               "재생해 계좌 순이익 최대 청산을 고른다. 정제 자식은 그 청산을 물려받는다. "
                               "끄려면 --no-exit-search")
    research.add_argument(
        "--activity-floor-per-minute", type=str, default="",
        help="활동량 문턱 격자(분당 체결 틱, 쉼표). 예 50,65,80. 모든 variant 와 정제 자식에 "
             "trade_rate_session > 문턱 을 덧대고 Optuna 가 unit 마다 문턱을 찾는다. 기본 끔",
    )
    research.add_argument("--max-open-orders", type=int, default=10,
                          help="동시 주문(포지션+대기 매수) 상한. 기본 10. 같은 틱 신호를 강도순으로 게시하고 "
                               "자리가 차면 더 약한 대기 주문을 빼고 들어간다. 0 이면 끈다(선착순)")
    research.add_argument("--close-guard", action=argparse.BooleanOptionalAction, default=True,
                          help="장 마감 규칙. 15:15 뒤 새 진입을 막고 15:17 부터 보유를 정리(따라가기면 15:19 까지), "
                               "15:19 부터 남은 수량을 시장가로 판다. 끄려면 --no-close-guard")
    research.add_argument("--optuna-seed", type=int, default=1729)
    research.add_argument(
        "--refinement-rounds", type=int, default=1,
        help="Discovery 손실 장부 Refinement 라운드 수, 0은 건너뛰고 최대 10",
    )
    research.add_argument(
        "--refinement-trials-per-strategy", type=int, default=200,
        help="정제 자식 하나의 파라미터 격자 상한. 자식은 새 임계를 선언해 탐색하므로 생성 단계보다 넓다",
    )
    research.add_argument(
        "--refinement-max-proposals", type=int, default=3,
        help="각 Refinement 분기에서 Agent가 만들 최대 진입식 수",
    )
    research.add_argument(
        "--refinement-judgment-date", action="append", default=[],
        help="정제 다음 라운드 부모를 고르는 판정 날짜(여러 번). 주지 않으면 Validation 으로 판정한다. "
             "Discovery·Validation·Final·OOS2 와 겹치면 안 된다")
    research.add_argument(
        "--refinement-beam", type=int, default=1,
        help="다음 라운드로 올릴 자식 수 (처음 --refinement-beam-rounds 번의 넘김만, 그 뒤는 1)")
    research.add_argument("--refinement-beam-rounds", type=int, default=1)
    research.add_argument(
        "--refinement-population", action="append", choices=REFINEMENT_POPULATIONS,
        help="손실 장부 관점. 생략하면 ALL_DECISIONS과 FILLED_ONLY 둘 다 사용",
    )
    research.add_argument(
        "--workers", type=int, default=8,
        help="Optuna 프로세스들이 나눠 쓰는 백테스트 worker 수",
    )

    result = commands.add_parser("result", help="기존 실행의 상태와 Final 계좌 결과를 조회한다")
    result.add_argument("run", type=Path, help="Experiments 아래 실행 ID 또는 실행 디렉터리")
    result.add_argument("--strategy", help="상세 조회할 Final 전략 ID")
    result.add_argument("--json", action="store_true", help="전체 순위를 포함한 JSON 출력")

    memory = commands.add_parser(
        "memory", help="지난 run 의 동결 unit 과 Validation 결과를 Agent 메모리 파일로 모은다")
    memory.add_argument("--experiment", action="append", required=True, type=Path,
                        help="run 출력 디렉터리 (여러 번)")
    memory.add_argument("--out", required=True, type=Path)

    history = commands.add_parser("experience", help="과거 전략의 변경 내용과 Validation 결과를 검색한다")
    history.add_argument("--memory", type=Path, default=REPO / "framework/Experiments" / agent_memory.FILE_NAME)
    history.add_argument("--before", help="이 날짜보다 앞선 기록만 검색 (YYYYMMDD)")
    for key in ("run", "strategy", "role", "model", "tool", "profile-sha256"):
        history.add_argument("--" + key)
    history.add_argument("--feature", action="append", dest="feature_names")
    history.add_argument("--changed-field", choices=experience.CHANGE_FIELDS)
    history.add_argument("--outcome", choices=("positive", "negative", "flat"))
    history.add_argument("--comparison", choices=("improved", "worsened", "unchanged"))
    history.add_argument("--limit", type=int, default=5)
    history.add_argument("--offset", type=int, default=0)

    compose = commands.add_parser(
        "compose", help="1층 run 들의 동결 규칙을 엮은 composite 를 Discovery·Validation 에서 평가한다 (2층)")
    compose.add_argument("--run", action="append", required=True, type=Path, help="1층 run 출력 디렉터리 (여러 번)")
    compose.add_argument("--output", required=True, type=Path)
    compose.add_argument("--spec", type=Path, default=None,
                         help="composite 안 JSON 목록. 없으면 단독 평가와 전처리 표만 만든다")
    compose.add_argument("--max-attempts", type=int, default=30)
    compose.add_argument("--tick-root", type=Path, default=TICK_ROOT)
    compose.add_argument("--workers", type=int, default=8)

    cache = commands.add_parser(
        "common-stock-cache",
        help="연구에 필요한 주식 전종목 raw tick array cache만 준비한다",
    )
    source = cache.add_mutually_exclusive_group(required=True)
    source.add_argument("--listing", type=Path)
    source.add_argument("--stock-batch", action="store_true")
    cache.add_argument("--date", action="append", required=True)
    cache.add_argument("--output", required=True, type=Path)
    cache.add_argument("--tick-root", type=Path, default=TICK_ROOT)
    cache.add_argument("--workers", type=int, default=1)
    return root


def main() -> int:
    cli = parser()
    args = cli.parse_args()
    if args.command == "result":
        from .evaluation.results import display, lookup
        try:
            result = lookup(args.run, args.strategy)
        except (ValueError, OSError, KeyError) as error:
            cli.error(str(error))
        print(json.dumps(result, ensure_ascii=False, indent=2) if args.json else display(result))
        return 0

    if args.command == "research":
        import fcntl
        args.output.mkdir(parents=True, exist_ok=True)
        lock = (args.output / "run.lock").open("a")
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if (args.output / "research_run.json").exists():
            raise ValueError("완료된 실험 폴더를 덮어쓸 수 없다")
        if bool(args.oos2_start) != bool(args.oos2_end):
            raise ValueError("oos2-start와 oos2-end는 함께 지정해야 한다")
        if args.oos2_start and (args.oos2_start > args.oos2_end or args.oos2_start <= max(args.final_date)):
            raise ValueError("OOS2는 Final 뒤의 날짜여야 한다")
        write_json(args.output / "status.json", {"state": "PREPARING_UNIVERSE", "pid": os.getpid(), "updated_at": now_utc()})
        by_date = None
        if args.all_stocks:
            from .modules.common_stock_cache import research_universe
            by_date = research_universe([*args.discovery_date, *args.validation_date, *args.final_date,
                                         *args.refinement_judgment_date],
                args.tick_root, args.output / "universe.json", workers=args.workers)
            if args.keep_active_share < 1.0 or args.min_open_price > 0:
                from .modules.common_stock_cache import opening_filter
                by_date = opening_filter(by_date, args.tick_root, args.output / "universe.json",
                                         keep_active_share=args.keep_active_share,
                                         min_open_price=args.min_open_price, workers=args.workers)
            symbols = tuple(sorted(set().union(*map(set, by_date.values()))))
        else:
            symbols = tuple(args.symbol)
        request = FreeResearchRequest(
                symbols=symbols,
                symbols_by_date=by_date,
                discovery_dates=tuple(args.discovery_date),
                market_discovery=args.market_discovery,
                observation_rounds=args.observation_rounds,
                save_discovery_equity=args.save_discovery_equity,
                validation_dates=tuple(args.validation_date),
                final_dates=tuple(args.final_date),
                strategy_source=args.strategy_source,
                strategy_count=int(args.strategy_count),
                variants_per_hypothesis=args.variants_per_hypothesis,
                model=str(args.model),
                effort=str(args.effort),
                agent_timeout_seconds=int(args.agent_timeout),
                workers=int(args.workers),
                trials_per_strategy=int(args.trials_per_strategy),
                spread_floor_bps=tuple(float(x) for x in args.spread_floor_bps.split(",") if x.strip()),
                spread_floor_ticks=tuple(float(x) for x in args.spread_floor_ticks.split(",") if x.strip()),
                activity_floor_per_minute=tuple(float(x) for x in args.activity_floor_per_minute.split(",") if x.strip()),
                memory_path=str(args.memory) if args.memory else None,
                memory_past_only=bool(args.memory_past_only),
                trajectory_lookup=args.trajectory_lookup,
                optuna_processes=int(args.optuna_processes),
                optuna_seed=int(args.optuna_seed),
                portfolio_mode=args.portfolio_mode,
                exit_profile=args.exit_profile,
                order_latency_ms=args.order_latency_ms,
                exit_search=bool(args.exit_search),
                max_open_orders=(int(args.max_open_orders) or None),
                close_guard=bool(args.close_guard),
                refinement_rounds=int(args.refinement_rounds),
                refinement_max_proposals=int(args.refinement_max_proposals),
                refinement_judgment_dates=tuple(args.refinement_judgment_date),
                refinement_beam=int(args.refinement_beam),
                refinement_beam_rounds=int(args.refinement_beam_rounds),
                refinement_trials_per_strategy=int(args.refinement_trials_per_strategy),
                refinement_populations=tuple(
                    args.refinement_population or REFINEMENT_POPULATIONS),
        )
        try:
            result = run_free_research(request, args.output, root=args.tick_root)
            if args.oos2_start:
                from .workflows import oos2
                dates = sorted(p.name for p in args.oos2_root.iterdir() if p.is_dir()
                               and len(p.name) == 8 and p.name.isdigit()
                               and args.oos2_start <= p.name <= args.oos2_end)
                write_json(args.output / "status.json", {"state": "OOS2_RUNNING", "pid": os.getpid(), "updated_at": now_utc()})
                extra = oos2.run(args.output, dates, args.oos2_root, args.tick_root, workers=args.workers)
                result = {**result, "state": extra["payload"]["state"],
                          "artifacts": {**result["artifacts"], "oos2_replay_set": extra["artifact_id"]}}
            write_json(args.output / "status.json", {"state": result["state"], "pid": os.getpid(), "updated_at": now_utc(), "artifacts": result["artifacts"], "final_accounts": result["final_accounts"]})
        except BaseException as error:
            write_json(args.output / "status.json", {"state": "ERROR", "error": repr(error), "pid": os.getpid(), "updated_at": now_utc()})
            raise
        print(json.dumps({
            "state": result["state"], "artifacts": result["artifacts"],
            "output": str(args.output), "final_accounts": result["final_accounts"],
        }, ensure_ascii=False, indent=2))
        return 0

    if args.command == "memory":
        entries = agent_memory.update(args.out, [row for root in args.experiment
                                                  for row in agent_memory.build_entries(root)])
        print(json.dumps({"out": str(args.out), "entries": len(entries)}, ensure_ascii=False))
        return 0
    if args.command == "experience":
        from .agents.retrieval import access_manifest
        if not args.memory.is_file():
            cli.error(f"메모리 파일이 없다. 먼저 framework memory로 모아줘. {args.memory}")
        if args.before and (len(args.before) != 8 or not args.before.isdigit()):
            cli.error("--before는 YYYYMMDD 형식이어야 한다")
        access = access_manifest({}, agent_memory.load(args.memory), before=args.before)
        filters = {k: v for k, v in vars(args).items() if k not in ("command", "memory", "before")}
        try:
            report = experience.search(access["entries"], **filters)
        except ValueError as error:
            cli.error(str(error))
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    if args.command == "compose":
        from . import composition

        designer = composition.file_designer(args.spec) if args.spec else (lambda context: [])
        memory = composition.run(args.run, args.output, designer, max_attempts=args.max_attempts,
                                 workers=args.workers, root=args.tick_root)
        print(json.dumps({"output": str(args.output), "rules": len(memory["rules"]),
                          "attempts": [{k: a.get(k) for k in ("attempt", "name", "state", "beats_best_single")}
                                       for a in memory["attempts"]]}, ensure_ascii=False, indent=2))
        return 0
    if args.command == "common-stock-cache":
        from .modules import common_stock_cache

        result = common_stock_cache.materialize(
            args.listing,
            args.date,
            profile_store=args.output,
            root=args.tick_root,
            stock_batch=bool(args.stock_batch),
            raw_only=True,
            workers=int(args.workers),
        )
        print(json.dumps({
            "state": result["state"], "scope": result["scope"],
            "manifest": result["manifest"],
        }, ensure_ascii=False, indent=2))
        return 0

    raise ValueError(f"알 수 없는 명령: {args.command}")


if __name__ == "__main__":
    raise SystemExit(main())
