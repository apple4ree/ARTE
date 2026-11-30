"""AlphaForge(AAAI 2025) 를 우리 1분봉으로 돌린다. vendor/AlphaForge 는 고치지 않고 여기서 갈아끼운다.

두 단계 모두 원본 그대로 부른다: 1단계 train_AFF.main (팩터 동물원 채우기) → 2단계 combine_AFF.main
(매 봉마다 과거 IC 로 팩터를 골라 선형 결합한 예측).

바꾸는 것
  · 데이터: 연도 단위 일봉(CSI) → baseline/data/<universe>/qlib 1분봉. 구간은 우리 run 과 같은 날
    (학습 08-17 11:10~08-21, 검증 08-24~08-28, 테스트 08-31~09-04 15:29). 라벨은 원본 그대로
    Ref(vwap,-21)/Ref(vwap,-1)-1 이라 "21일" 이 "21분" 이 된다
  · 1분봉 원시 필드: 원본은 $money/$volume 으로 vwap 을 만들지만 우리 봉은 vwap 을 바로 준다
  · qlib 을 kernels=1 로 연다 (joblib 병렬이 CPU 64개와 /dev/shm 을 잡지 않게)
  · GPU 번호: 원본은 코드 안에서 CUDA_VISIBLE_DEVICES 를 덮어쓴다. 실행기가 준 번호를 그대로 넘긴다
  · 1단계는 동물원이 --zoo-size 에 찰 때까지 돈다. --stage1-minutes 가 지나면 멈추고 그때까지 저장된
    동물원으로 2단계를 한다 (원본도 매 반복마다 동물원을 저장한다)

출력 runs/alphaforge/<universe>/z<zoo>_s<seed>/  scores_valid.parquet · scores_test.parquet · result.json
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
VENDOR = HERE / "vendor" / "AlphaForge"
sys.path.insert(0, str(VENDOR))
os.environ.setdefault("JOBLIB_TEMP_FOLDER", str(HERE / "data" / "tmp"))

FREQ = "1min"          # --seconds 로 바뀐다 ("1s" 등)
FUTURE_BARS = None     # 목표 지평만큼 미래 봉을 더 읽는다
PERIODS = {
    "train": ("2026-08-17 11:10:00", "2026-08-21 15:59:00"),
    "valid": ("2026-08-24 09:30:00", "2026-08-28 15:29:00"),
    "test": ("2002-08-25 09:30:00", "2003-06-17 15:28:00"),
}


class StageTimeout(Exception):
    pass


def patch(provider: Path):
    from alphagen_qlib import stock_data as S

    def _init_qlib(cls, qlib_path) -> None:
        if cls._qlib_initialized:
            return
        import qlib
        qlib.init(provider_uri=str(provider), region="us", kernels=1)
        cls._qlib_initialized = True

    S.StockData._init_qlib = classmethod(_init_qlib)
    S.change_to_raw_min = lambda features: [f"{f}/100000" if f == "$volume" else f for f in features]

    def get_data(train_start=None, train_end=None, valid_year=None, test_year=None,
                 instruments=None, target=None, freq=None):
        future = 30 if FUTURE_BARS is None else FUTURE_BARS
        make = lambda start, end: S.StockData(instruments, start, end, raw=True, freq=FREQ,
                                              max_future_days=future)
        (train_s, train_e), (valid_s, valid_e), (test_s, test_e) = PERIODS["train"], PERIODS["valid"], PERIODS["test"]
        data = make(train_s, train_e)
        data_valid, data_test = make(valid_s, valid_e), make(test_s, test_e)
        # 원본의 withhead 는 "2년 앞부터". 우리는 학습 시작부터로 둔다
        data_valid_head, data_test_head = make(train_s, valid_e), make(train_s, test_e)
        data_all = make(train_s, test_e)
        return data_all, data, data_valid, data_valid_head, data_test, data_test_head, "us_1min"

    return get_data


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--universe", default="b")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--zoo-size", type=int, default=30)
    parser.add_argument("--n-factors", type=int, default=10)
    parser.add_argument("--stage1-minutes", type=float, default=90.0)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--seconds", type=int, default=60,
                        help="봉 길이(초). 60 이 기존 1분봉, 1 이면 qlib_1s 저장소를 쓴다")
    args = parser.parse_args()
    if args.seconds != 60:
        # Qlib 이 초 주기를 안 받아 가짜 분봉으로 넣는다. 주기 이름은 1min 그대로.
        globals()["PERIODS"] = {
            "train": ("2001-01-02 11:10:00", "2001-10-28 15:59:00"),
            "valid": ("2001-10-29 09:30:00", "2002-08-24 15:59:00"),
            "test": ("2002-08-25 09:30:00", "2003-06-17 15:28:00"),
        }
    Path("/proc/self/oom_score_adj").write_text("1000")
    import torch
    torch.set_num_threads(args.threads)
    (HERE / "data" / "tmp").mkdir(parents=True, exist_ok=True)
    gpu = int(os.environ.get("CUDA_VISIBLE_DEVICES", "0").split(",")[0])
    suffix = "" if args.seconds == 60 else f"_{args.seconds}s"
    out = HERE / "runs" / "alphaforge" / f"{args.universe}{suffix}" / f"z{args.zoo_size}_s{args.seed}"
    out.mkdir(parents=True, exist_ok=True)
    os.chdir(out)   # 원본은 out/<name>/ 에 상대 경로로 쓴다
    store = "qlib" if args.seconds == 60 else f"qlib_{args.seconds}s_as_min"
    get_data = patch(HERE / "data" / args.universe / store)
    import train_AFF
    train_AFF.get_data_by_year = get_data
    if args.seconds != 60:
        # 목표가 봉 단위(Ref(vwap,-21))라 1초 봉에서는 20분이 아니라 20초 앞을 보게 된다.
        # 벽시계 지평을 1분 설정과 같은 20분으로 맞춘다.
        from alphagen.data.expression import Ref
        from alphagen_generic import features as F
        ahead = 20 * 60 // args.seconds
        train_AFF.target = Ref(F.vwap, -(ahead + 1)) / Ref(F.vwap, -1) - 1
        globals()["FUTURE_BARS"] = ahead + 1
        print(f"목표를 {ahead}봉(= 20분) 앞으로 바꿨다", flush=True)
    name = "aff"
    (out / "run.json").write_text(json.dumps({**vars(args), "periods": PERIODS, "freq": FREQ, "gpu": gpu,
                                              "target": f"Ref(vwap,-{20 * 60 // args.seconds + 1})/Ref(vwap,-1)-1 (20 minutes of wall clock)",
                                              "vendor_commit": "d0cfc27"}, indent=1))
    started = time.time()

    def alarm(signum, frame):
        raise StageTimeout()

    signal.signal(signal.SIGALRM, alarm)
    signal.alarm(int(args.stage1_minutes * 60))
    stage1 = "FULL"
    try:
        train_AFF.main(instruments="all", train_end_year=2026, freq=FREQ, seeds=f"[{args.seed}]", cuda=gpu,
                       save_name=name, zoo_size=args.zoo_size)
    except StageTimeout:
        stage1 = "TIME_CAPPED"
    signal.alarm(0)
    stage1_minutes = (time.time() - started) / 60
    zoo_dir = out / "out" / f"{name}_all_2026_{args.seed}"
    if not (zoo_dir / "z_bld_zoo_final.pkl").is_file():
        (out / "result.json").write_text(json.dumps({"stage1": stage1, "stage1_minutes": stage1_minutes,
                                                     "error": "동물원이 비어 있다"}, indent=1))
        raise SystemExit("동물원이 비어 있어 2단계를 못 한다")
    import combine_AFF
    combine_AFF.get_data_by_year = get_data
    combine_AFF.main(instruments="all", train_end_year=2026, freq=FREQ, seeds=f"[{args.seed}]", cuda=gpu,
                     save_name=name, n_factors=args.n_factors, window="inf")
    data_all, data, data_valid, _, data_test, _, _ = get_data(instruments="all")
    tag = f"2026_{args.n_factors}_inf_{args.seed}"
    for split, source, stored in (("valid", data_valid, f"pred_valid_{tag}.pt"), ("test", data_test, f"pred_{tag}.pt")):
        values = torch.load(zoo_dir / stored)
        source.make_dataframe(values, ["score"]).to_parquet(out / f"scores_{split}.parquet")
    zoo = __import__("pandas").read_csv(zoo_dir / "csv_zoo_final.csv")
    (out / "result.json").write_text(json.dumps({
        "stage1": stage1, "stage1_minutes": round(stage1_minutes, 1),
        "total_minutes": round((time.time() - started) / 60, 1), "zoo": len(zoo),
        "zoo_top": zoo.head(10).to_dict("records"),
    }, indent=1, default=str))
    print(f"끝 {stage1} · 동물원 {len(zoo)} · {(time.time() - started) / 60:.1f}분 → {out}", flush=True)


if __name__ == "__main__":
    main()
