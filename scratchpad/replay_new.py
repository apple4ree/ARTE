"""새 엔진으로 재생만 하고 원장을 남긴다. 비교는 따로."""
import json, pathlib, shutil, sys, time
from framework.workflows import free_research as F
from framework.Experiments.databento_us_split_20260918 import us

D = pathlib.Path("framework/Experiments/databento_us_split_20260918/research_20260919T114447Z")
OUT = pathlib.Path("scratchpad/diffout")
units = json.loads((D / "04_frozen_strategies.json").read_text())["payload"]["units"]
dates = sorted(json.loads((D / "launch.json").read_text())["discovery"])
for name, unit in list(units.items())[:int(sys.argv[1] if len(sys.argv) > 1 else 1)]:
    dst = OUT / f"{name}.parquet"
    if dst.exists():
        print(f"{name}: 이미 있음"); continue
    work = OUT / f"work_{name}"
    t = time.monotonic()
    s = F.replay_variant(unit, list(unit["symbols_by_date"][dates[0]]), dates, work, 8, us.SPLIT)
    shutil.copy(s["ledger"], dst)
    json.dump({"reference_ledger": unit["discovery_summary"]["ledger"],
               "reference_contract_id": unit["discovery_summary"]["ledger_contract_id"],
               "dates": dates, "minutes": round((time.monotonic()-t)/60, 1)},
              open(OUT / f"{name}.json", "w"))
    shutil.rmtree(work, ignore_errors=True)
    print(f"{name}: 저장 · {(time.monotonic()-t)/60:.1f}분", flush=True)
