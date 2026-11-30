"""AlphaQCM(ICML 2025) 을 우리 1분봉으로 돌린다. vendor/AlphaQCM 은 고치지 않고 여기서 갈아끼운다.

바꾸는 것 (나머지는 원본 그대로)
  · 데이터: Qlib 일봉(CSI) → baseline/data/<universe>/qlib 의 1분봉. 원본의 "하루" 가 "1분 봉" 이 된다.
    연산자 창(10·20·30·40·50)과 라벨 Ref(close, -20) / close - 1 이 모두 분 단위가 된다
  · 구간: 학습 08-17~08-21 · 검증 08-24~08-28 · 테스트 08-31~09-04 (우리 run 과 같은 날)
    학습 시작은 앞 100분을 과거 창(max_backtrack)으로 쓰느라 11:10, 테스트 끝은 라벨 30분 앞 15:29
  · 결과는 **검증 IC 최고 시점의 알파 풀**만 쓴다. 원본은 테스트 IC 최고 시점도 test_best_table.csv 로
    저장하는데, 그건 테스트를 보고 고른 것이라 쓰지 않는다
  · 그 시점의 앙상블 점수를 검증·테스트 전 구간에 저장한다 (scores_valid/test.parquet). 공통 평가와
    우리 엔진 집행에 쓴다
  · 학습 단계 수는 --steps 로 줄일 수 있다 (원본 2,000,000)

    CUDA_VISIBLE_DEVICES=0 OMP_NUM_THREADS=4 taskset -c 0-14,16-63 \\
      ~/.conda/envs/alphaforge/bin/python baseline/run_alphaqcm.py --universe b --model qrdqn --seed 0
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
VENDOR = HERE / "vendor" / "AlphaQCM"
sys.path.insert(0, str(VENDOR))
# joblib 은 큰 배열을 기본으로 /dev/shm 에 둔다. 우리 run 의 메모리 계산이 거기 여유를 보고 배치를 정하므로 막는다
os.environ.setdefault("JOBLIB_TEMP_FOLDER", str(HERE / "data" / "tmp"))

import pandas as pd  # noqa: E402
import torch  # noqa: E402
import yaml  # noqa: E402

FREQ = "1min"
PERIODS = {
    "train": ("2026-08-17 11:10:00", "2026-08-21 15:59:00"),
    "valid": ("2026-08-24 09:30:00", "2026-08-28 15:29:00"),
    "test": ("2026-08-31 09:30:00", "2026-09-04 15:29:00"),
}


def patch_stock_data(provider: Path) -> None:
    from alphagen_qlib import stock_data as S

    def _init_qlib(cls) -> None:
        if cls._qlib_initialized:
            return
        import qlib
        qlib.init(provider_uri=str(provider), region="us", kernels=1)
        cls._qlib_initialized = True

    def _load_exprs(self, exprs):
        from qlib.data import D
        from qlib.data.dataset.loader import QlibDataLoader
        exprs = exprs if isinstance(exprs, list) else [exprs]
        cal = D.calendar(freq=FREQ)
        start = cal.searchsorted(pd.Timestamp(self._start_time))
        end = cal.searchsorted(pd.Timestamp(self._end_time))
        if start - self.max_backtrack_days < 0 or end + self.max_future_days >= len(cal):
            raise ValueError(f"{self._start_time}~{self._end_time}: 과거 {self.max_backtrack_days}봉·미래 "
                             f"{self.max_future_days}봉을 달력 안에서 확보할 수 없다")
        if cal[end] != pd.Timestamp(self._end_time):
            end -= 1
        return QlibDataLoader(config=exprs, freq=FREQ).load(
            self._instrument, cal[start - self.max_backtrack_days], cal[end + self.max_future_days])

    S.StockData._init_qlib = classmethod(_init_qlib)
    S.StockData._load_exprs = _load_exprs


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--universe", default="b")
    parser.add_argument("--model", choices=("qrdqn", "iqn", "fqf"), default="qrdqn")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--pool", type=int, default=20)
    parser.add_argument("--std-lam", type=float, default=1.0)
    parser.add_argument("--steps", type=int, default=200_000)
    parser.add_argument("--threads", type=int, default=4)
    args = parser.parse_args()
    # 메모리가 바닥나면 커널이 우리 run 워커(20~45GB)가 아니라 이 작업을 먼저 죽이게 한다
    Path("/proc/self/oom_score_adj").write_text("1000")
    torch.set_num_threads(args.threads)
    (HERE / "data" / "tmp").mkdir(parents=True, exist_ok=True)
    patch_stock_data(HERE / "data" / args.universe / "qlib")

    from alphagen.data.expression import Feature, FeatureType, Ref
    from alphagen.models.alpha_pool import AlphaPool
    from alphagen.rl.env.wrapper import AlphaEnv
    from alphagen_qlib.calculator import QLibStockDataCalculator
    from alphagen_qlib.stock_data import StockData
    from fqf_iqn_qrdqn.agent import FQCMAgent, IQCMAgent, QRQCMAgent

    config = yaml.safe_load((VENDOR / "qcm_config" / f"{args.model}.yaml").read_text())
    config["num_steps"] = args.steps
    out = HERE / "runs" / "alphaqcm" / args.universe / f"{args.model}_p{args.pool}_l{args.std_lam:g}_s{args.seed}"
    out.mkdir(parents=True, exist_ok=True)
    close = Feature(FeatureType.CLOSE)
    target = Ref(close, -20) / close - 1
    data = {k: StockData(instrument="all", start_time=s, end_time=e) for k, (s, e) in PERIODS.items()}
    calc = {k: QLibStockDataCalculator(v, target) for k, v in data.items()}
    pool = AlphaPool(capacity=args.pool, calculator=calc["train"], ic_lower_bound=None, l1_alpha=5e-3)
    env = AlphaEnv(pool=pool, device=torch.device("cuda"), print_expr=False)
    env.pool = pool   # 원본은 env.pool 을 부른다. gymnasium 1.x 래퍼는 속성을 넘겨주지 않는다
    agent_class = {"qrdqn": QRQCMAgent, "iqn": IQCMAgent, "fqf": FQCMAgent}[args.model]
    agent = agent_class(env=env, valid_calculator=calc["valid"], test_calculator=calc["test"], log_dir=str(out),
                        seed=args.seed, std_lam=args.std_lam, cuda=True, **config)
    started = time.time()
    original = agent.save_exprs

    def save_exprs(save_dir, valid_ic, test_ic, set_indice):
        original(save_dir, valid_ic, test_ic, set_indice)
        if set_indice != "valid":
            return
        state = agent.env.pool.state
        with torch.no_grad():
            for split in ("valid", "test"):
                values = calc[split].make_ensemble_alpha(state["exprs"], state["weights"])
                data[split].make_dataframe(values, ["score"]).to_parquet(out / f"scores_{split}.parquet")
        (out / "best.json").write_text(json.dumps({
            "selected_by": "valid IC", "steps": int(agent.steps), "minutes": round((time.time() - started) / 60, 1),
            "valid_ic": float(valid_ic), "test_ic": float(test_ic), "n_exprs": len(state["exprs"]),
            "exprs": [str(e) for e in state["exprs"]], "weights": [float(w) for w in state["weights"]],
        }, indent=1))

    agent.save_exprs = save_exprs
    (out / "run.json").write_text(json.dumps({**vars(args), "periods": PERIODS, "freq": FREQ,
                                              "target": "Ref(close,-20)/close-1 (20 minutes)",
                                              "vendor_commit": "dffc695", "config": config}, indent=1))
    agent.run()
    print(f"끝 {(time.time() - started) / 60:.1f}분 → {out}", flush=True)


if __name__ == "__main__":
    main()
