from __future__ import annotations

import hashlib
import json
import os
import subprocess
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

import numpy as np


REPO = Path(__file__).resolve().parents[1]


def _env_path(name: str, default: str) -> Path:
    return Path(os.environ.get(name, default)).expanduser()


def execution_workers(default: int | None = None) -> int:
    
    raw = os.environ.get("FRAMEWORK_WORKERS")
    if raw is None:
        if default is not None:
            return int(default)
        return min(8, max(1, int(os.cpu_count() or 1) // 8))
    try:
        workers = int(raw)
    except ValueError as error:
        raise ValueError("FRAMEWORK_WORKERS must be a positive integer") from error
    if workers < 1:
        raise ValueError("FRAMEWORK_WORKERS must be at least 1")
    return workers


def research_run_slots(default: int | None = None) -> int:
    
    raw = os.environ.get("FRAMEWORK_RUN_SLOTS")
    if raw is None:
        if default is not None:
            return int(default)
        cores = max(1, int(os.cpu_count() or 1))
        return min(4, max(1, cores // max(1, execution_workers() * 2)))
    try:
        slots = int(raw)
    except ValueError as error:
        raise ValueError("FRAMEWORK_RUN_SLOTS must be a positive integer") from error
    if slots < 1:
        raise ValueError("FRAMEWORK_RUN_SLOTS must be at least 1")
    return slots




TICK_ROOT = _env_path("TICK_ROOT", "~/tick/tickdata_krx")


BACKTEST_CACHE_ROOT = _env_path(
    "BACKTEST_CACHE_ROOT", str(REPO / "framework/BacktestCache/data_pair_v9"))




PROFIT_CACHE = _env_path("PROFIT_CACHE", str(REPO / "framework/ProfitRegion"))



from . import market as _market
FEE_BPS = _market.fee_bps(23.0)
PRIMARY_HORIZON_SECONDS = 30
PATH_SECONDS = (5, 10, 15, 20, 30)
EARLY_WINDOW_SECONDS = 10.0






LIMIT_ENTRY = True
LIMIT_EXIT = True



ENTRY_ORDER_MAX_SECONDS = 10.0
ENTRY_ORDER_MAX_TICKS = 100



FEATURE_PROFILE_ENTRY_QUEUE_FRACTION = 0.20



EXIT_MAX_HOLD_SECONDS = 900.0



EXIT_ORDER_RESTS_TO_HORIZON = True



TRAILING_DRAWDOWN_GROSS_BPS = -30.0

EXIT_LIMIT_REST_SECONDS = 60.0





STOP_GROSS_BPS = -120.0





MIN_DECISIONS = 200
MIN_DECISION_FRACTION = 0.10
QUANTILES = (0.10, 0.20, 0.25, 0.40, 0.50, 0.75, 0.80, 0.90)
MIN_REFERENCE_SAMPLES = 200


REFINEMENT_MIN_FILLS = 30


ENTRY_REFINEMENT_POLICY_VERSION = "feedback-full-entry-expression.v13"


class BlockOverlap(ValueError):
    pass


@dataclass(frozen=True)
class Blocks:
    

    discovery: tuple[str, ...]
    validation: tuple[str, ...] = ()
    oos: tuple[str, ...] = ()
    reference: tuple[str, ...] = ()
    replication: tuple[str, ...] = ()

    def validate(self) -> None:
        
        named = {
            "discovery": set(self.discovery),
            "validation": set(self.validation),
            "oos": set(self.oos),
        }
        for left in ("discovery", "validation"):
            for right in ("validation", "oos"):
                if left == right:
                    continue
                shared = named[left] & named[right]
                if shared:
                    raise BlockOverlap(
                        f"{left} and {right} share dates: {sorted(shared)}"
                    )
        if self.replication:
            outside = set(self.replication) - set(self.discovery)
            if outside:
                raise BlockOverlap(
                    f"Reproduction dates fall outside Discovery: {sorted(outside)}. "
                    "evaluation·OOS Using it means that period is no longer held out"
                )
            if set(self.replication) == set(self.discovery):
                raise BlockOverlap(
                    "Reproduction dates equal Discovery dates. Remeasuring on the data used to select candidates "
                    "cannot screen anything out"
                )

    @property
    def reference_pool(self) -> tuple[str, ...]:
        
        return tuple(sorted({*self.reference, *self.discovery, *self.validation, *self.oos}))


DEFAULT_BLOCKS = Blocks(
    discovery=("20260316", "20260317", "20260318", "20260319", "20260320"),
    validation=("20260330", "20260331", "20260401"),
    oos=("20260413", "20260414", "20260415"),
    reference=("20260316",),
    replication=(),
)




def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat()


def clean(value: Any) -> Any:
    
    if isinstance(value, Mapping):
        return {str(key): clean(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean(item) for item in value]
    if isinstance(value, np.generic):
        return clean(value.item())
    if isinstance(value, float) and not np.isfinite(value):
        return None
    if isinstance(value, Path):
        return str(value)
    return value


def write_json(path: Path, value: Any) -> None:
    
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(
        json.dumps(clean(value), ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        encoding="utf-8",
    )
    temporary.replace(path)


def read_json(path: Path) -> Any:
    return json.loads(Path(path).read_text(encoding="utf-8"))


def sha256_json(value: Any) -> str:
    
    payload = json.dumps(
        clean(value), ensure_ascii=False, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def git_snapshot(repo: Path = REPO) -> dict[str, Any]:
    

    def run(*args: str) -> str:
        completed = subprocess.run(
            ["git", *args], cwd=repo, text=True, capture_output=True, check=False
        )
        return completed.stdout.rstrip("\n")

    status = run("status", "--porcelain=v1", "--untracked-files=all")
    return {
        "head": run("rev-parse", "HEAD"),
        "branch": run("rev-parse", "--abbrev-ref", "HEAD"),
        "dirty": bool(status),
        "status_sha256": hashlib.sha256(status.encode()).hexdigest(),
    }




def run_manifest(output: Path, extra: Mapping[str, Any] | None = None) -> dict[str, Any]:
    
    from . import catalog, universe

    return {
        "schema": "framework_run_manifest.v1",
        "created_at": now_utc(),
        "output": str(output),
        "git": git_snapshot(),
        "tick_root": str(TICK_ROOT),

        **catalog.provenance(),
        "universe_sha256": universe.members_sha256(),
        "execution": {
            "limit_entry": LIMIT_ENTRY, "limit_exit": LIMIT_EXIT,
            "entry_order_max_seconds": ENTRY_ORDER_MAX_SECONDS,
            "entry_order_max_ticks": ENTRY_ORDER_MAX_TICKS,
            "exit_order_rests_to_horizon": EXIT_ORDER_RESTS_TO_HORIZON,
            "exit_max_hold_seconds": EXIT_MAX_HOLD_SECONDS,
            "stop_gross_bps": STOP_GROSS_BPS,
            "trailing_drawdown_gross_bps": TRAILING_DRAWDOWN_GROSS_BPS,
            "exit_limit_rest_seconds": EXIT_LIMIT_REST_SECONDS,
            "cancel_on_price_change": False,
        },
        "costs": {
            "fee_bps": FEE_BPS,
            "primary_horizon_seconds": PRIMARY_HORIZON_SECONDS,
            "path_seconds": list(PATH_SECONDS),
            "early_window_seconds": EARLY_WINDOW_SECONDS,
        },
        "sample_floor": {
            "min_decisions": MIN_DECISIONS,
            "min_decision_fraction": MIN_DECISION_FRACTION,
            "denominator": "scorable_decisions",
        },
        "thresholds": {
            "quantiles": list(QUANTILES),
            "min_reference_samples": MIN_REFERENCE_SAMPLES,
            "policy": "prior_valid_day_per_symbol",
        },
        **(dict(extra) if extra else {}),
    }
