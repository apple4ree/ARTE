"""학습 비교군 다섯 개(Linear · LSTM · PatchTST · DQN · DDPG)를 10종목 1분 데이터로 돌린다.

입력 (종목 · 분마다 한 줄)
  · OHLCV: 1·5·20분 수익, 고저폭, 시가 대비 종가, log 거래량, VWAP 대비 종가 (data/a10/bars_1min.parquet)
  · 호가창: ARTE 와 같은 정의의 feature 37개 + 분당 틱 수 (data/a10/lob_features_1min.parquet)
  · 종목마다 학습 구간의 중앙값·사분위 범위로 표준화한다 (검증·테스트 통계는 쓰지 않는다). ±5 로 자르고 빈 값은 0

목표와 선택
  · Linear · LSTM · PatchTST: 20분 뒤 종가 수익을 같은 분 종목들 사이에서 표준화한 값을 맞춘다
  · DQN (산다/안 산다) · DDPG (보유 비중 0~1): 다음 1분 수익 × 보유 − 편도 2.5bp × 비중 변화 를 보상으로 배운다
  · 모두 검증 구간으로만 고른다 (Linear 는 규제 세기, 신경망은 조기 종료, 강화학습은 검증 보상 최고 시점)
  · 출력은 점수다. 강화학습은 "지금 산다" 쪽 선호(DQN 은 Q(산다) − Q(안 산다), DDPG 는 행동값)를 점수로 쓴다.
    공통 평가(evaluate.py)가 점수로 같은 방식의 매매를 한다

    CUDA_VISIBLE_DEVICES=0 taskset -c 0-14,16-63 ~/.conda/envs/alphaforge/bin/python baseline/run_learned.py --model lstm --seed 0
"""
from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path

import numpy as np
import pandas as pd
import torch
from torch import nn

HERE = Path(__file__).resolve().parent
DATA = HERE / "data" / "a10"
SPLITS = {"train": ("2026-08-17", "2026-08-21 23:59"), "valid": ("2026-08-24", "2026-08-28 15:29"),
          "test": ("2026-08-31", "2026-09-04 15:29")}
HORIZON = 20          # 분 단위 예측 지평. 표본 간격이 바뀌어도 벽시계 길이는 같다
SEQ = 30
SECONDS = 60          # 표본 간격(초). --seconds 로 바뀐다
COST_SIDE = 2.5e-4


def load() -> tuple[pd.DataFrame, list[str]]:
    """표본 간격만 바꾸고 나머지는 그대로 둔다.

    OHLCV 파생 feature 와 예측 지평은 **벽시계 길이**로 고정한다 (1·5·20분, 20분 앞).
    그래야 1분과 1초 결과의 차이가 "해상도" 하나에서만 온다. 호가 feature 는 간격마다
    새로 계산한 패널을 쓰고, 분 단위로만 변하는 OHLCV 는 과거 방향으로 붙인다.
    """
    bars = pd.read_parquet(DATA / "bars_1min.parquet")
    bars = bars[bars["instrument"] != "SPY"].sort_values(["instrument", "datetime"])
    g = bars.groupby("instrument")["close"]
    day = bars.groupby(["instrument", bars["datetime"].dt.date])["close"]
    ohlcv = pd.DataFrame({
        "r1": g.pct_change(1), "r5": g.pct_change(5), "r20": g.pct_change(20),
        "hl": (bars["high"] - bars["low"]) / bars["close"], "co": bars["close"] / bars["open"] - 1,
        "logvol": np.log1p(bars["volume"]), "vwapdev": bars["close"] / bars["vwap"] - 1,
    })
    minute = pd.concat([bars[["datetime", "instrument", "close"]], ohlcv], axis=1)
    minute["fwd"] = day.shift(-HORIZON) / bars["close"] - 1          # 같은 날 안에서만
    minute["next1"] = day.shift(-1) / bars["close"] - 1

    tag = "1min" if SECONDS == 60 else f"{SECONDS}s"
    lob = pd.read_parquet(DATA / f"lob_features_{tag}.parquet")
    lob["ticks"] = np.log1p(lob["ticks"])
    if SECONDS == 60:
        frame = minute.merge(lob, on=["datetime", "instrument"], how="left")
    else:
        # 호가 패널이 기준 격자다. 분 단위 OHLCV 는 그 분이 시작된 뒤부터 쓴다 (미래를 안 본다).
        frame = pd.merge_asof(
            lob.sort_values("datetime"), minute.drop(columns=["fwd", "next1"]).sort_values("datetime"),
            on="datetime", by="instrument", direction="backward")
        frame = frame.dropna(subset=["close"]).reset_index(drop=True)
        # label 은 **그 초의 중간가** 기준이다. 분 종가를 쓰면 기준점이 최대 59초 묵는다.
        ahead = HORIZON * 60 // SECONDS
        by_day = frame.groupby(["instrument", frame["datetime"].dt.date])["mid"]
        frame["fwd"] = by_day.shift(-ahead) / frame["mid"] - 1
        frame["next1"] = by_day.shift(-1) / frame["mid"] - 1
    features = [c for c in frame.columns
                if c not in ("datetime", "instrument", "close", "fwd", "next1", "mid")]
    frame["split"] = None
    for name, (start, end) in SPLITS.items():
        frame.loc[(frame["datetime"] >= start) & (frame["datetime"] <= end), "split"] = name
    frame = frame.dropna(subset=["split"]).reset_index(drop=True)
    train = frame[frame["split"] == "train"]
    med = train.groupby("instrument")[features].median()
    iqr = (train.groupby("instrument")[features].quantile(0.75) - train.groupby("instrument")[features].quantile(0.25))
    iqr = iqr.where(iqr > 1e-12, 1.0)
    x = (frame[features] - med.loc[frame["instrument"]].to_numpy()) / iqr.loc[frame["instrument"]].to_numpy()
    frame[features] = x.clip(-5, 5).fillna(0.0).astype("float32")
    target = frame.groupby("datetime")["fwd"].transform(lambda s: (s - s.mean()) / (s.std() + 1e-12))
    frame["target"] = target.clip(-3, 3)
    return frame, features


def ic(frame: pd.DataFrame, score: np.ndarray) -> float:
    d = frame.assign(score=score).dropna(subset=["fwd"])
    return float(d.groupby("datetime").apply(lambda g: g["score"].corr(g["fwd"]) if len(g) > 2 else np.nan).mean())


def sequences(frame: pd.DataFrame, features: list[str]) -> np.ndarray:
    """분마다 그 종목의 직전 SEQ 분(자기 포함) 입력. 앞이 모자라면 0 으로 채운다."""
    values = frame[features].to_numpy(np.float32)
    out = np.zeros((len(frame), SEQ, len(features)), np.float32)
    for _, index in frame.groupby("instrument").indices.items():
        index = np.sort(index)
        v = values[index]
        padded = np.vstack([np.zeros((SEQ - 1, v.shape[1]), np.float32), v])
        windows = np.lib.stride_tricks.sliding_window_view(padded, (SEQ, v.shape[1]))[:, 0]
        out[index] = windows
    return out


class LSTM(nn.Module):
    def __init__(self, n):
        super().__init__()
        self.rnn = nn.LSTM(n, 64, batch_first=True)
        self.head = nn.Linear(64, 1)

    def forward(self, x):
        return self.head(self.rnn(x)[0][:, -1]).squeeze(-1)


class PatchTST(nn.Module):
    """채널 독립 패치 트랜스포머 (Nie et al., 2023). 채널마다 시간축을 패치로 잘라 같은 인코더에 통과시키고 합친다."""

    def __init__(self, n, patch=5, d=32):
        super().__init__()
        self.patch, self.count = patch, SEQ // patch
        self.embed = nn.Linear(patch, d)
        self.position = nn.Parameter(torch.zeros(1, self.count, d))
        layer = nn.TransformerEncoderLayer(d, 4, 64, dropout=0.1, batch_first=True)
        self.encoder = nn.TransformerEncoder(layer, 2)
        self.head = nn.Linear(n * self.count * d, 1)

    def forward(self, x):
        b, t, n = x.shape
        z = x.permute(0, 2, 1).reshape(b * n, self.count, self.patch)
        z = self.encoder(self.embed(z) + self.position)
        return self.head(z.reshape(b, -1)).squeeze(-1)


def fit_neural(model_name, frame, features, seed, device):
    torch.manual_seed(seed)
    np.random.seed(seed)
    seq = sequences(frame, features)
    parts = {k: np.flatnonzero(frame["split"].to_numpy() == k) for k in SPLITS}
    fit_index = parts["train"][np.isfinite(frame["target"].to_numpy()[parts["train"]])]
    model = (LSTM if model_name == "lstm" else PatchTST)(len(features)).to(device)
    optimizer = torch.optim.Adam(model.parameters(), lr=1e-3, weight_decay=1e-5)
    x_all = torch.tensor(seq)
    y = torch.tensor(frame["target"].to_numpy(np.float32))

    def predict(index):
        model.eval()
        out = []
        with torch.no_grad():
            for i in range(0, len(index), 4096):
                out.append(model(x_all[index[i:i + 4096]].to(device)).cpu().numpy())
        return np.concatenate(out)

    best, best_state, bad, history = -np.inf, None, 0, []
    for epoch in range(30):
        model.train()
        order = np.random.permutation(fit_index)
        for i in range(0, len(order), 512):
            batch = order[i:i + 512]
            loss = ((model(x_all[batch].to(device)) - y[batch].to(device)) ** 2).mean()
            optimizer.zero_grad()
            loss.backward()
            optimizer.step()
        valid_ic = ic(frame.iloc[parts["valid"]], predict(parts["valid"]))
        history.append({"epoch": epoch, "valid_ic": valid_ic})
        if valid_ic > best:
            best, bad = valid_ic, 0
            best_state = {k: v.detach().clone() for k, v in model.state_dict().items()}
        else:
            bad += 1
            if bad >= 5:
                break
    model.load_state_dict(best_state)
    return {k: predict(v) for k, v in parts.items() if k != "train"}, {"valid_ic": best, "history": history}


def fit_linear(frame, features):
    parts = {k: frame["split"].to_numpy() == k for k in SPLITS}
    train = parts["train"] & np.isfinite(frame["target"].to_numpy())
    x = frame[features].to_numpy(np.float64)
    x1 = np.hstack([x, np.ones((len(x), 1))])
    best = None
    for alpha in (1.0, 10.0, 100.0, 1000.0, 10000.0):
        a = x1[train]
        w = np.linalg.solve(a.T @ a + alpha * np.eye(a.shape[1]), a.T @ frame["target"].to_numpy()[train])
        valid_ic = ic(frame[parts["valid"]], x1[parts["valid"]] @ w)
        if best is None or valid_ic > best[0]:
            best = (valid_ic, alpha, w)
    valid_ic, alpha, w = best
    return {k: x1[parts[k]] @ w for k in ("valid", "test")}, {"valid_ic": valid_ic, "alpha": alpha}


def fit_rl(model_name, frame, features, seed, steps, threads):
    import gymnasium as gym
    from stable_baselines3 import DDPG, DQN
    from stable_baselines3.common.callbacks import BaseCallback
    from stable_baselines3.common.noise import NormalActionNoise
    torch.set_num_threads(threads)
    episodes = {k: [g.sort_values("datetime") for _, g in frame[frame["split"] == k].groupby(["instrument", frame["datetime"].dt.date])]
                for k in SPLITS}

    class Market(gym.Env):
        def __init__(self, days, continuous, rng):
            self.days, self.continuous, self.rng = days, continuous, rng
            self.observation_space = gym.spaces.Box(-6, 6, (len(features) + 1,), np.float32)
            self.action_space = (gym.spaces.Box(0.0, 1.0, (1,), np.float32) if continuous else gym.spaces.Discrete(2))
            self.cursor = 0

        def _obs(self):
            return np.r_[self.x[self.t], self.position].astype(np.float32)

        def reset(self, seed=None, options=None):
            day = self.days[self.rng.integers(len(self.days))] if options is None else self.days[options["day"]]
            self.x = day[features].to_numpy(np.float32)
            self.r = np.nan_to_num(day["next1"].to_numpy(np.float32))
            self.t, self.position = 0, 0.0
            return self._obs(), {}

        def step(self, action):
            target = float(np.clip(action[0], 0, 1)) if self.continuous else float(action)
            reward = target * self.r[self.t] - COST_SIDE * abs(target - self.position)
            self.position, self.t = target, self.t + 1
            done = self.t >= len(self.x) - 1
            return self._obs(), float(reward * 1e4), done, False, {}

    continuous = model_name == "ddpg"
    env = Market(episodes["train"], continuous, np.random.default_rng(seed))
    if continuous:
        agent = DDPG("MlpPolicy", env, seed=seed, device="cpu", learning_starts=2000, buffer_size=200_000,
                     action_noise=NormalActionNoise(np.zeros(1), 0.2 * np.ones(1)), verbose=0)
    else:
        agent = DQN("MlpPolicy", env, seed=seed, device="cpu", learning_starts=2000, buffer_size=200_000,
                    exploration_fraction=0.3, target_update_interval=2000, verbose=0)

    def valid_return(policy):
        total = 0.0
        venv = Market(episodes["valid"], continuous, np.random.default_rng(0))
        for i in range(len(venv.days)):
            obs, _ = venv.reset(options={"day": i})
            done = False
            while not done:
                action, _ = policy.predict(obs, deterministic=True)
                obs, reward, done, _, _ = venv.step(action)
                total += reward
        return total / 1e4

    state = {"best": -np.inf, "path": None, "history": []}
    save = HERE / "runs" / "tmp" / f"{model_name}_{seed}_{os.getpid()}"

    class Pick(BaseCallback):
        def _on_step(self):
            if self.num_timesteps % 20_000 == 0:
                value = valid_return(self.model)
                state["history"].append({"steps": self.num_timesteps, "valid_return": value})
                if value > state["best"]:
                    state["best"] = value
                    self.model.save(save)
            return True

    import signal

    def stop(signum, frame):   # 멈추라고 하면 지금까지 검증 최고 시점으로 점수를 낸다
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    try:
        agent.learn(total_timesteps=steps, callback=Pick())
    except KeyboardInterrupt:
        state["stopped_at"] = int(agent.num_timesteps)
    if state["path"] is None and not save.with_suffix(".zip").is_file():
        agent.save(save)       # 검증을 한 번도 못 했으면 지금 상태를 쓴다
    agent = (DDPG if continuous else DQN).load(save, device="cpu")

    def scores(split):
        x = frame.loc[frame["split"] == split, features].to_numpy(np.float32)
        obs = torch.tensor(np.hstack([x, np.zeros((len(x), 1), np.float32)]))
        with torch.no_grad():
            if continuous:
                return agent.actor(obs).squeeze(-1).numpy()
            q = agent.q_net(obs).numpy()
            return q[:, 1] - q[:, 0]

    return {k: scores(k) for k in ("valid", "test")}, {"valid_return": state["best"], "history": state["history"],
                                                       "stopped_at": state.get("stopped_at")}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", choices=("linear", "lstm", "patchtst", "dqn", "ddpg"), required=True)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--steps", type=int, default=200_000, help="강화학습 학습 단계")
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--seconds", type=int, default=60,
                        help="표본 간격(초). 60 이 기존 분봉, 1 이면 초 단위")
    args = parser.parse_args()
    Path("/proc/self/oom_score_adj").write_text("1000")
    globals()["SECONDS"] = int(args.seconds)
    torch.set_num_threads(args.threads)
    (HERE / "runs" / "tmp").mkdir(parents=True, exist_ok=True)
    started = time.time()
    frame, features = load()
    device = "cuda" if torch.cuda.is_available() else "cpu"
    if args.model == "linear":
        scores, info = fit_linear(frame, features)
    elif args.model in ("lstm", "patchtst"):
        scores, info = fit_neural(args.model, frame, features, args.seed, device)
    else:
        scores, info = fit_rl(args.model, frame, features, args.seed, args.steps, args.threads)
    tag = "" if args.seconds == 60 else f"_{args.seconds}s"
    out = HERE / "runs" / args.model / f"a10{tag}" / f"s{args.seed}"
    out.mkdir(parents=True, exist_ok=True)
    for split, values in scores.items():
        part = frame.loc[frame["split"] == split, ["datetime", "instrument"]].assign(score=values)
        part.set_index(["datetime", "instrument"]).to_parquet(out / f"scores_{split}.parquet")
    (out / "result.json").write_text(json.dumps({**vars(args), **info, "features": features, "splits": SPLITS,
                                                 "minutes": round((time.time() - started) / 60, 1)}, indent=1, default=float))
    print(f"끝 {args.model} s{args.seed} · 검증 {info.get('valid_ic', info.get('valid_return'))} · "
          f"{(time.time() - started) / 60:.1f}분 → {out}", flush=True)


if __name__ == "__main__":
    main()
