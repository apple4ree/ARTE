"""KS001__D2__R02__FO01 을 얼린 채 남은 5일에 다시 돌린다. 전략·실행 프로필은 그대로."""
import copy, multiprocessing
from pathlib import Path
from framework.config import read_json, write_json
from framework.contracts.artifacts import read_artifact
from framework.workflows import free_research as F

RUN = Path("framework/Experiments/databento_us_split_20260918/research_20261003T025620Z")
ID, DATES = "KS001__D2__R02__FO01", ["20260908", "20260909", "20260910", "20260911", "20260914"]
if __name__ == "__main__":
    multiprocessing.set_start_method("spawn", force=True)
    symbols = read_json(RUN / "launch.json")["symbols"]
    unit = copy.deepcopy(read_artifact(RUN / "04_frozen_strategies.json")["payload"]["units"][ID])
    unit["symbols_by_date"] = {d: symbols for d in DATES}
    out = RUN / "07_oos2_us"
    got = F.replay_variant_batch({ID: unit}, symbols, DATES, out / "batch", 12,
                                 Path("/home/dgu/tick/databento_us/split"))
    for k, s in got.items():
        write_json(out / "units" / k / "summary.json", s)
    print({k: s.get("state") for k, s in got.items()})
