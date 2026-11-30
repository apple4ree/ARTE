"""Run existing baseline implementations into a fresh Table 1 output directory."""
import argparse
import importlib.util
import sys
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--method", choices=("linear", "lstm", "patchtst", "dqn", "ddpg", "alphaforge", "alphaqcm"), required=True)
    parser.add_argument("--output", type=Path, required=True)
    # 재학습용. 원본 기본값은 200,000 이다 (AlphaQCM 원 논문은 2,000,000).
    parser.add_argument("--steps", type=int, default=None)
    parser.add_argument("--seed", type=int, default=0)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    source = root / "baseline"
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    (output / "data").symlink_to(source / "data", target_is_directory=True)
    file = source / (f"run_{args.method}.py" if args.method in ("alphaforge", "alphaqcm") else "run_learned.py")
    spec = importlib.util.spec_from_file_location("table1_vendor_runner", file)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    module.HERE = output
    steps = [] if args.steps is None else ["--steps", str(args.steps)]
    if args.method in ("alphaforge", "alphaqcm"):
        sys.argv = [str(file), "--universe", "a10", "--seed", str(args.seed), "--threads", "4", *steps]
    else:
        sys.argv = [str(file), "--model", args.method, "--seed", str(args.seed), "--threads", "4", *steps]
    module.main()


if __name__ == "__main__":
    main()
