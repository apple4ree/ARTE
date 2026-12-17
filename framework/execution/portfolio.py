"""계좌 재생의 입력 캐시·병렬 실행·산출물 저장. 주문 상태는 portfolio_replay에서 관리한다."""
from __future__ import annotations

from collections import Counter, OrderedDict
from concurrent.futures import ProcessPoolExecutor, as_completed
import multiprocessing as mp
import os
import queue
import shutil
from time import perf_counter
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import numpy as np
import pandas as pd

from ..config import now_utc, sha256_json, write_json
from ..contract import aggregate_declared
# 공개된 호출 경로는 유지하며 같은 클래스·함수를 그대로 노출한다.
from .portfolio_replay import (Replay, CashAccount, EquityCurve, SHARPE_MIN_OBSERVATIONS,
                               _sharpe, tick_size_won, grid_up, _quote_timeline, _TIMELINES)


def publish_ledger(source: Path, output: Path) -> None:
    """Keep both ledger paths, sharing immutable parquet bytes where possible."""
    with TemporaryDirectory(dir=output.parent) as folder:
        tmp = Path(folder) / output.name
        try:
            os.link(source, tmp)
        except OSError:
            shutil.copyfile(source, tmp)
        tmp.replace(output)


def _write_ledger(frame, output):
    # A previous run may have linked this path to another ledger.
    with TemporaryDirectory(dir=output.parent) as folder:
        tmp = Path(folder) / output.name
        frame.to_parquet(tmp, index=False)
        tmp.replace(output)


# fork workers read shared arrays without serializing a whole market for every candidate.
_PREPARED = {}
_INPUT_CACHE = OrderedDict()
# Retain a whole market when it fits, while bounding retained input memory.
_INPUT_CACHE_MAX_BYTES = min(64 * 1024**3,
    os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") // 8)


def _partition_status_counts(frame):
    counts = {}
    for (symbol, date, status), size in frame.groupby(
            ["symbol", "date", "status"], sort=False, observed=True, dropna=False).size().items():
        counts.setdefault((symbol, date), Counter())[status] = int(size)
    return counts


def _signal_parts(contract_id, date, prepared, skipped=None, cash=None):
    """그 날 종목마다의 신호 요약. 재생 경로가 둘이라 한 곳에서 만든다."""
    parts = []
    for symbol, item in sorted(prepared.items()):
        signal = item["signal"]
        parts.append({"contract_id": contract_id, "symbol": symbol, "date": date,
            **({"declared": item["declared"]} if item.get("declared") else {}),
            "raw_signal_ticks": int(signal.sum()),
            "signal_episodes": int(np.sum(signal & ~np.r_[False, signal[:-1]])),
            "blocked_signal_ticks": item["blocked"],
            "skipped_slots_full": int((skipped or {}).get((symbol, date), 0)),
            "skipped_insufficient_cash": int((cash or {}).get((symbol, date), 0))})
    return parts


def _put(prepared, job, result):
    """종목 하나의 재생 입력. 조합 전략이면 구성 규칙들을 한 칸에 모으고, 신호는 시간대 안 신호의 OR."""
    item = {**result, "job": job, "blocked": 0}
    if "member_id" not in job:
        prepared[job["symbol"]] = item
        return
    if job["entry_windows"]:
        clock = item["arrays"]["time_s"]
        inside = np.zeros(len(clock), dtype=bool)
        for start, end in job["entry_windows"]:
            inside |= (clock >= start) & (clock < end)
        item["signal"] = item["signal"] & inside
    slot = prepared.get(job["symbol"])
    if slot is None:
        prepared[job["symbol"]] = {"arrays": item["arrays"], "signal": item["signal"].copy(),
                                   "members": [item], "blocked": 0}
    else:
        slot["signal"] = slot["signal"] | item["signal"]
        slot["members"].append(item)


def _execute_contract(contract_id, dates, output, settings, *, return_frame=False):
    replay = Replay(contract_id, settings)
    parts, missing, errors = [], [], []
    started = perf_counter()
    for date in dates:
        prepared = {}
        for job, result in _PREPARED.get((contract_id, date), []):
            if result.get("error"):
                errors.append(result["error"])
            elif result.get("missing"):
                missing.append(result["missing"])
            else:
                _put(prepared, job, result)
        replay.day(date, prepared)
        parts.extend(_signal_parts(contract_id, date, prepared, replay.skipped_slots_full,
                                      replay.skipped_insufficient_cash))
    return _finalize_contract(replay, contract_id, dates, output, parts, missing, errors,
                              perf_counter() - started, return_frame=return_frame)


MISSING_SHARE_LIMIT = 0.05


def _finalize_contract(replay, contract_id, dates, output, parts, missing, errors, seconds,
                       *, return_frame=False):
    """계약 하나의 원장·주문·자산곡선을 쓰고 요약을 낸다."""
    # 빠진 종목-일이 몇 개뿐이면 계좌는 끝까지 센 것으로 본다 (빠진 것은 manifest 의 missing 에 남는다).
    # 2026-10-28: 상한가 종목 하루치 하나(전일 종가를 못 구함) 때문에 가설 하나의 칸 4개가 모두 점수 없이 버려졌다.
    # 오류가 있거나 빠진 것이 5% 를 넘으면(전부 빠진 경우 포함) 예전처럼 불완전이다
    total = len(parts) + len(missing)
    reasons = []
    if errors:
        reasons.append(f"재생 오류 {len(errors)}건")
    if missing and len(missing) > MISSING_SHARE_LIMIT * total:
        reasons.append(f"종목·날짜 입력 누락 {len(missing)}/{total}")
    summary = replay.summary(dates, bool(reasons))
    if reasons:
        summary["incomplete_reasons"] = reasons
    from . import ledger
    frame = pd.DataFrame(replay.rows) if replay.rows else pd.DataFrame(columns=ledger._ledger_columns())
    by_partition = _partition_status_counts(frame)
    declared = aggregate_declared(parts)
    for part in parts:
        # 종목·날짜별 중간 통계는 계약 집계 후 중복 저장하지 않는다.
        part.pop("declared", None)
        counts = by_partition.get((part["symbol"], part["date"]), Counter())
        part.update(decisions=sum(counts.values()), filled=counts["FILLED"],
                    unfilled=counts["UNFILLED"], censored=counts["CENSORED"])
    folder = Path(output).parent / "portfolio" / sha256_json(contract_id)[:16]
    folder.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(replay.orders).to_parquet(folder / "orders.parquet", index=False)
    _write_ledger(frame, folder / "ledger.parquet")
    summary["artifacts"] = {"orders": str(folder / "orders.parquet"),
                            "ledger": str(folder / "ledger.parquet")}
    if replay.settings.get("save_equity", True):
        equity_path = folder / "equity.parquet"
        replay.curve.frame().to_parquet(equity_path, index=False)
        summary["artifacts"]["equity"] = str(equity_path)
    write_json(folder / "summary.json", summary)
    return {"contract_id": contract_id, "summary": summary, "parts": parts,
            "declared": declared,
            "missing": missing, "errors": errors, "seconds": seconds,
            **({"frame": frame} if return_frame else {})}


def date_chunk_size(dates) -> int:
    """한 번에 메모리에 올릴 날짜 수. 0(기본)이면 예전처럼 단계 전체를 한꺼번에 올린다.

    준비 입력은 종목 수 × 날짜 수에 비례한다. 100종목 × 8일이면 766GB 라 물리 메모리에
    안 들어간다. 날짜는 어차피 순서대로 재생되므로(계좌가 하루를 이어받는다) 하루씩
    올렸다 버리면 77GB 면 된다.
    """
    try:
        value = int(os.environ.get("FRAMEWORK_DATE_CHUNK", "0"))
    except ValueError:
        value = 0
    return max(1, value) if value > 0 else max(1, len(dates))


# 날짜를 스스로 나누기 시작하는 단계 길이. 2일 단계(Discovery·Validation·Final)는 한 번에
# 올려도 들어가는 것이 실측됐고, 한 번에 올려야 입력 캐시를 쓴다
AUTO_CHUNK_MIN_DATES = 3
# 날짜 묶음이 쓸 수 있는 메모리. 한도의 이 비율에서 지금 쓰는 양을 뺀다. 날마다 크기가
# 달라서(같은 종목 수라도 1.5GB·2.4GB 인 날이 있다) 첫날 실측에 여유를 둔다
MEMORY_FRACTION = 0.6


def _memory():
    """(한도, 지금 쓰는 양) 바이트. 컨테이너면 cgroup 값, 아니면 /proc/meminfo."""
    try:
        line = next(l for l in Path("/proc/self/cgroup").read_text().splitlines() if l.startswith("0::"))
        folder = Path("/sys/fs/cgroup") / line[3:].strip().lstrip("/")
        limit = (folder / "memory.max").read_text().strip()
        current = int((folder / "memory.current").read_text())
        if limit != "max":
            return int(limit), current
    except (OSError, StopIteration, ValueError):
        current = None
    info = dict(l.split(":", 1) for l in Path("/proc/meminfo").read_text().splitlines() if ":" in l)
    total = int(info["MemTotal"].split()[0]) * 1024
    used = total - int(info["MemAvailable"].split()[0]) * 1024
    return total, used if current is None else current


class _MemoryBudget:
    """날짜 묶음 크기를 실측 메모리로 정한다. 첫 묶음은 하루, 그 뒤는 남은 여유 ÷ 하루치 실측."""

    def __init__(self):
        self.per_day = None
        self.base = self.peak = 0

    def next_days(self, remaining):
        if self.per_day is None:
            return 1
        limit, current = _memory()
        room = limit * MEMORY_FRACTION - current
        return max(1, min(remaining, int(room // max(self.per_day, 1))))

    def start(self):
        self.base = self.peak = _memory()[1]

    def sample(self):
        self.peak = max(self.peak, _memory()[1])

    def finish(self, days):
        self.sample()
        self.per_day = max(self.per_day or 0, (self.peak - self.base) / max(1, days))


def _stream_worker(contract_id, settings, output, dates, commands, answers):
    """계약 하나를 끝까지 담당하는 살아 있는 프로세스.

    날짜 묶음을 하나씩 받아 재생하고, 아직 붙들고 있는 공유 메모리 폴더를 알려준다.
    계좌 상태(포지션·현금·원장)가 프로세스 안에 그대로 남으므로 묶음 사이에 주고받을
    것이 없다 — 날짜를 나눠 돌려도 한 번에 돌린 것과 같은 계좌가 된다.
    """
    replay = Replay(contract_id, settings)
    parts, missing, errors, owner = [], [], [], {}
    started = perf_counter()
    try:
        while True:
            message = commands.get()
            if message is None:
                break
            chunk_dates, plan, shared_name = message
            for date in chunk_dates:
                prepared = {}
                for payload, index, job in plan.get(date, ()):
                    result = _read_shared(payload)["results"][index]
                    if result.get("error"):
                        errors.append(result["error"])
                    elif result.get("missing"):
                        missing.append(result["missing"])
                    else:
                        _put(prepared, job, result)
                        owner[id(result["arrays"])] = shared_name
                replay.day(date, prepared)
                parts.extend(_signal_parts(contract_id, date, prepared, replay.skipped_slots_full,
                                      replay.skipped_insufficient_cash))
            replay.release_inputs()
            answers.put(("ok", replay.input_owners(owner)))
        answers.put(("done", _finalize_contract(replay, contract_id, dates, output, parts,
                                                missing, errors, perf_counter() - started)))
    except BaseException as error:  # noqa: BLE001 - 부모가 원인을 보고 멈춰야 한다
        import traceback
        answers.put(("error", f"{type(error).__name__}: {error}\n{traceback.format_exc()}"))


class _ContractStream:
    """계약별 워커 한 무리. 날짜 묶음을 같이 전진시킨다."""

    def __init__(self, contract_ids, settings, output, dates, ctx, sample=None):
        self.sample = sample
        self.answers = ctx.Queue()
        self.commands = {cid: ctx.Queue() for cid in contract_ids}
        self.workers = {}
        for cid in contract_ids:
            worker = ctx.Process(target=_stream_worker, daemon=True,
                                 args=(cid, settings, output, dates, self.commands[cid],
                                       self.answers))
            worker.start()
            self.workers[cid] = worker

    def advance(self, chunk_dates, plans, shared_name):
        for cid, queue in self.commands.items():
            queue.put((chunk_dates, plans.get(cid, {}), shared_name))
        return self._collect(len(self.workers))

    def finish(self):
        for queue in self.commands.values():
            queue.put(None)
        results = self._collect(len(self.workers))
        for worker in self.workers.values():
            worker.join(timeout=60)
        return results

    def _collect(self, count):
        out = []
        for _ in range(count):
            while True:
                try:
                    kind, value = self.answers.get(timeout=2)
                    break
                except queue.Empty:
                    if self.sample is not None:
                        self.sample()
            if kind == "error":
                self.terminate()
                raise RuntimeError(f"계약 재생 워커가 실패했다:\n{value}")
            out.append(value)
        return out

    def terminate(self):
        for worker in self.workers.values():
            if worker.is_alive():
                worker.terminate()


def _cache_arrays(cached):
    arrays, seen = [], set()
    def visit(value):
        if isinstance(value, np.ndarray) and id(value) not in seen:
            seen.add(id(value))
            arrays.append(value)
        elif isinstance(value, dict):
            for child in value.values():
                visit(child)
    visit(cached)
    return arrays


def _input_nbytes(cached):
    # Views can retain an entire shared mmap, including candidate signal arrays.
    buffers = {}
    for array in _cache_arrays(cached):
        while isinstance(array.base, np.ndarray):
            array = array.base
        buffers[id(array)] = array.nbytes
    return sum(buffers.values())


def _prepare_shared(group, directory, cache_key=None, pack_all=False):
    """Return small metadata over IPC; keep the large input arrays in shared RAM.

    `pack_all` 이면 부모의 입력 캐시를 **가리키지 않고** 모든 배열을 공유 메모리에 쓴다.
    날짜를 나눠 돌 때 재생 워커는 부모의 캐시를 볼 수 없어서(따로 사는 프로세스다) 참조만
    받으면 풀 수 없다. 캐시는 그대로 쓴다 — 원본을 다시 읽고 feature 를 다시 만드는 비싼
    일을 건너뛰는 게 캐시의 본래 몫이고, 그건 여기서도 유지된다.
    """
    from . import ledger
    cached = _INPUT_CACHE.get(cache_key) if cache_key is not None else None
    if cached is not None:
        group[0]["_prepared_input"] = cached
    base_arrays = ({} if pack_all else
                   {id(value): i for i, value in enumerate(_cache_arrays(cached))})
    result = ledger._one_symbol_day_group(group)
    arrays, known = [], {}
    def pack(value):
        if isinstance(value, np.ndarray):
            key = id(value)
            if key in base_arrays:
                return {"_cached_array": base_arrays[key]}
            if key not in known:
                known[key] = len(arrays)
                arrays.append(value)
            return {"_shared_array": known[key]}
        if isinstance(value, dict):
            return {k: pack(v) for k, v in value.items()}
        if isinstance(value, list):
            return [pack(v) for v in value]
        return value
    packed = pack(result)
    offsets, size = [], 0
    for array in arrays:
        offsets.append(size)
        size += (array.nbytes + 63) // 64 * 64
    path = Path(directory) / (str(group[0]["date"]) + "_" + str(group[0]["symbol"]))
    layouts = []
    if size:
        block = np.memmap(path, dtype=np.uint8, mode="w+", shape=(size,))
        for array, offset in zip(arrays, offsets):
            view = np.ndarray(array.shape, dtype=array.dtype, buffer=block, offset=offset)
            view[...] = array
            layouts.append((array.shape, array.dtype.str, offset))
    return packed, str(path), size, layouts


def _read_shared(payload, cached=None):
    base_arrays = _cache_arrays(cached)
    packed, path, size, layouts = payload
    block = np.memmap(path, dtype=np.uint8, mode="r", shape=(size,)) if size else None
    arrays = [np.ndarray(shape, dtype=np.dtype(dtype), buffer=block, offset=offset)
              for shape, dtype, offset in layouts]
    def unpack(value):
        if isinstance(value, dict):
            if "_shared_array" in value:
                return arrays[value["_shared_array"]]
            if "_cached_array" in value:
                return base_arrays[value["_cached_array"]]
            return {k: unpack(v) for k, v in value.items()}
        if isinstance(value, list):
            return [unpack(v) for v in value]
        return value
    return unpack(packed)


def active_inputs(root: str = "/dev/shm") -> list[str]:
    """지금 **살아 있는 프로세스가 열고 있는** 준비 입력 폴더.

    이 서버는 재생 작업 하나 기준으로 메모리를 잡는다 — 재생 워커가 자기 몫 18GB 를 쓰고
    준비 단계에는 그 위에 100GB 가 더 얹힌다. 두 작업을 겹치면 예산이 두 배가 되어 터진다
    (실측: 돌고 있는 run 옆에 작은 측정을 띄웠더니 여유가 473GB 에서 4GB 가 됐다).

    비어 있지 않으면 다른 작업이 돌고 있다는 뜻이다. 띄우는 쪽이 이것을 보고 멈춰야 한다.
    """
    base = Path(root)
    candidates = sorted(base.glob("framework-inputs-*")) if base.is_dir() else []
    if not candidates:
        return []
    live: set[str] = set()
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            maps = (entry / "maps").read_text()
        except (OSError, PermissionError, ProcessLookupError):
            continue
        for path in candidates:
            if str(path) in maps:
                live.add(str(path))
    live |= {str(path) for path in candidates if _owner_alive(path)}
    return sorted(live)


def _owner_alive(path: Path) -> bool:
    """폴더 이름에 적힌 만든 프로세스(`framework-inputs-<pid>-…`)가 살아 있는가.

    준비 중에는 아직 아무도 그 폴더를 memmap 하지 않아 `/proc/*/maps` 에 안 보인다. 그 틈에 옆 run 의
    정리가 남의 입력을 지웠다 (2026-10-25: 새 run 이 뜨면서 돌던 재생의 입력을 지워 그 재생이 죽었다).
    """
    parts = path.name.split("-")
    if len(parts) < 4 or not parts[2].isdigit():
        return False          # pid 를 적기 전 이름. maps 로만 판단한다
    try:
        os.kill(int(parts[2]), 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    try:     # 거두지 않은 좀비는 죽은 것이다. 그 입력은 아무도 안 쓴다
        return Path(f"/proc/{parts[2]}/stat").read_text().rsplit(")", 1)[1].split()[0] != "Z"
    except (OSError, IndexError):
        return True


def _release_orphan_inputs(root: str = "/dev/shm") -> dict[str, Any]:
    """죽은 run 이 /dev/shm 에 남긴 준비 입력을 지운다.

    준비 입력은 `TemporaryDirectory` 라 정상 종료 때 지워진다. 그런데 run 이 죽거나 kill 되면
    남는다 — 실측으로 100GB 넘게 쌓여 있었고, 그 위에 새 run 이 얹히면서 메모리가 터졌다.
    (그때 `free` 의 `shared` 가 이미 101GB 였는데 아무도 그것을 보지 않았다.)

    **살아 있는 프로세스가 열고 있는 것은 건드리지 않는다.** memmap 은 그 프로세스의
    `/proc/<pid>/maps` 에 경로로 나타나므로, 그것으로 사용 중인지 가른다. 판단이 안 되면 남긴다.
    """
    base = Path(root)
    candidates = sorted(base.glob("framework-inputs-*")) if base.is_dir() else []
    if not candidates:
        return {"scanned": 0, "released": 0, "released_bytes": 0}
    in_use: set[str] = set()
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            maps = (entry / "maps").read_text()
        except (OSError, PermissionError, ProcessLookupError):
            continue
        for path in candidates:
            if str(path) in maps:
                in_use.add(str(path))
    released = released_bytes = 0
    for path in candidates:
        if str(path) in in_use or _owner_alive(path):
            continue
        try:
            size = sum(f.stat().st_size for f in path.rglob("*") if f.is_file())
            shutil.rmtree(path)
        except OSError:
            continue
        released += 1
        released_bytes += size
    return {"scanned": len(candidates), "released": released, "released_bytes": released_bytes}


def build(jobs, dates, output, settings, *, workers=1, frame_sink=None):
    from . import ledger
    global _PREPARED
    output = Path(output)
    dates = sorted(set(dates))
    contract_ids = sorted({j["contract_id"] for j in jobs})
    workers = max(1, int(workers))
    # 한 번에 재생할 계약 수. 계약마다 자기 호가 타임라인을 만들어 들고 있어서(실측 18GB)
    # 메모리가 상한을 정한다. 그래서 기본은 보수적으로 8 이다.
    # 그런데 Optuna 가 한 라운드에 12칸을 내면 8 + 4 로 쪼개져 준비까지 두 번 하게 된다 —
    # 4칸짜리가 8칸짜리와 같은 벽시계를 먹으니 사실상 두 배다. 여유가 있으면 부르는 쪽이
    # `FRAMEWORK_CONTRACT_BATCH` 로 올린다.
    try:
        requested = int(os.environ.get("FRAMEWORK_CONTRACT_BATCH", "8"))
    except ValueError:
        requested = 8
    batch_size = max(4, min(requested if requested > 0 else 8, max(4, workers)))
    if workers > 1 and "fork" not in mp.get_all_start_methods():
        raise RuntimeError("병렬 계좌 실행에는 fork를 지원하는 환경이 필요하다")
    ctx = mp.get_context("fork") if workers > 1 else None
    # 죽은 run 이 남긴 준비 입력부터 치운다. 안 치우면 그 위에 얹혀서 메모리가 터진다
    orphans = _release_orphan_inputs()
    started = perf_counter()
    stats = {"orphan_inputs": orphans,
             "execution_workers": workers, "portfolio_workers": min(workers, len(contract_ids)),
             "contract_symbol_day_jobs": len(jobs), "symbol_day_groups": 0,
             "raw_loads_avoided": 0, "input_cache_hits": 0, "group_load_seconds": 0.0, "group_feature_seconds": 0.0,
             "group_execution_seconds": 0.0, "phase_seconds": {},
             "preparation_wall_seconds": 0.0, "execution_wall_seconds": 0.0}
    cache_bytes = sum(value["_nbytes"] for value in _INPUT_CACHE.values())
    while _INPUT_CACHE and cache_bytes > _INPUT_CACHE_MAX_BYTES:
        cache_bytes -= _INPUT_CACHE.popitem(last=False)[1]["_nbytes"]
    completed = []
    progress = {"contracts": len(contract_ids), "completed_contracts": 0,
                "prepared_symbol_days": 0, "workers": workers}
    progress_path = output.with_name(output.stem + "_progress.json")
    def report(stage):
        write_json(progress_path, {**progress, "stage": stage, "updated_at": now_utc()})
    chunk = date_chunk_size(dates)
    # 날짜를 나눠 돌 때는 계약마다 살아 있는 워커를 두고 같이 전진시킨다. 계좌가 프로세스
    # 안에 남아 있어야 하루를 이어받기 때문이다. 워커가 하나면 나눌 이유가 없다.
    # FRAMEWORK_DATE_CHUNK 를 안 줬고 단계가 길면 묶음 크기를 메모리 실측으로 정한다
    # (18일 × 전종목을 한 번에 올려 549GB 한도를 넘긴 일이 있다, 2026-10-20 OOS2)
    budget = (_MemoryBudget() if chunk == len(dates) and workers > 1
              and len(dates) >= AUTO_CHUNK_MIN_DATES else None)
    streaming = (chunk < len(dates) or budget is not None) and workers > 1
    stats["date_chunks"] = []
    for offset in range(0, len(contract_ids), batch_size):
        batch = contract_ids[offset:offset + batch_size]
        stream = (_ContractStream(batch, settings, output, dates, ctx,
                                  budget.sample if budget else None) if streaming else None)
        retained = {}
        try:
            position = 0
            while position < len(dates):
                size = budget.next_days(len(dates) - position) if budget else (chunk if streaming else len(dates))
                chunk_dates = dates[position:position + size]
                position += size
                stats["date_chunks"].append(len(chunk_dates))
                if budget:
                    budget.start()
                chunk_set = set(chunk_dates)
                grouped = {}
                for job in jobs:
                    if job["contract_id"] in batch and job["date"] in chunk_set:
                        grouped.setdefault((job["date"], job["symbol"]), []).append({**job, "_prepare_only": True})
                groups = [grouped[key] for key in sorted(grouped)]
                # 날짜를 나눠 돌 때는 입력 캐시를 쓰지 않는다. 캐시에 담기는 배열은 그 날의
                # 공유 메모리를 가리키는데, 다음 날로 넘어갈 때 그 파일을 지워도 캐시가 붙들고
                # 있으면 페이지가 끝까지 안 풀린다 (실측: 100GB 가 고정되어 여유가 5GB 까지
                # 떨어졌다). 캐시가 아끼는 것은 원본 읽기와 feature 계산인데 그것은 재생 시간의
                # 몇 % 라, 돌 수 있게 만드는 쪽을 택한다.
                cache_keys = {}
                for group in ([] if streaming else groups):
                    first = group[0]
                    try:
                        path = ledger.tickdata.find_parquet(first["symbol"], first["date"], Path(first["root"]))
                        stat = path.stat()
                        key = (str(path.resolve()), stat.st_size, stat.st_mtime_ns, first.get("input_format", "raw_tick"))
                    except (FileNotFoundError, OSError):
                        continue
                    cache_keys[id(group)] = key
                    if key in _INPUT_CACHE:
                        first["_prepared_input"] = _INPUT_CACHE[key]
                        _INPUT_CACHE.move_to_end(key)
                        stats["input_cache_hits"] += 1
                stats["symbol_day_groups"] += len(groups)
                stats["raw_loads_avoided"] += sum(len(group) - 1 for group in groups)
                _PREPARED = {}
                payloads = {}
                def collect(group, result):
                    nonlocal cache_bytes
                    key = cache_keys.get(id(group))
                    if key is not None:
                        for prepared in result["results"]:
                            if "arrays" in prepared:
                                cached = {name: prepared[name] for name in
                                          ("arrays", "features", "tick_size_bps", "day_profile")}
                                cached["rolling_quantiles"] = result.get("rolling_quantiles", {})
                                size = _input_nbytes(cached)
                                previous = _INPUT_CACHE.pop(key, None)
                                if previous is not None:
                                    cache_bytes -= previous["_nbytes"]
                                if size <= _INPUT_CACHE_MAX_BYTES:
                                    while _INPUT_CACHE and cache_bytes + size > _INPUT_CACHE_MAX_BYTES:
                                        cache_bytes -= _INPUT_CACHE.popitem(last=False)[1]["_nbytes"]
                                    _INPUT_CACHE[key] = {**cached, "path": key[0], "_nbytes": size}
                                    cache_bytes += size
                                break
                    for job, prepared in zip(group, result["results"]):
                        _PREPARED.setdefault((job["contract_id"], job["date"]), []).append((job, prepared))
                    runtime = result["runtime"]
                    stats["group_load_seconds"] += runtime.get("load_seconds", 0.0)
                    stats["group_feature_seconds"] += runtime.get("feature_seconds", 0.0)
                    stats["group_execution_seconds"] += runtime.get("execution_seconds", 0.0)
                    # 준비 안쪽 구간별 초. 진입식·feature·임계·체결·청산 중 어디가 비싼지.
                    for name, seconds in (runtime.get("phase_seconds") or {}).items():
                        stats["phase_seconds"][name] = stats["phase_seconds"].get(name, 0.0) + float(seconds)
                    progress["prepared_symbol_days"] += 1
                report("PREPARING_INPUTS")
                phase = perf_counter()
                shared = TemporaryDirectory(prefix=f"framework-inputs-{os.getpid()}-", dir="/dev/shm")
                held = set()
                try:
                    if workers == 1:
                        for group in groups:
                            collect(group, ledger._one_symbol_day_group(group))
                    else:
                        with ProcessPoolExecutor(max_workers=workers, mp_context=ctx) as pool:
                            pending = {}
                            remaining = iter(groups)
                            def submit_group(group):
                                # Workers inherit cached arrays through fork; never pickle them.
                                clean = [{k: v for k, v in job.items() if k != "_prepared_input"} for job in group]
                                key = cache_keys.get(id(group)) if "_prepared_input" in group[0] else None
                                # 스트리밍 워커는 부모의 캐시를 못 본다 — 배열을 전부 공유 메모리에 쓴다
                                pending[pool.submit(_prepare_shared, clean, shared.name, key,
                                                    streaming)] = group
                            # Bound submissions: a full wakeup pipe can deadlock the
                            # Python 3.10 executor while submit holds its shutdown lock.
                            for _ in range(min(len(groups), 2 * workers)):
                                submit_group(next(remaining))
                            while pending:
                                future = next(as_completed(pending))
                                group = pending.pop(future)
                                payload = future.result()
                                payloads[id(group)] = payload
                                collect(group, _read_shared(payload, group[0].get("_prepared_input")))
                                if budget:
                                    budget.sample()
                                if progress["prepared_symbol_days"] % 25 == 0:
                                    report("PREPARING_INPUTS")
                                group = next(remaining, None)
                                if group is not None:
                                    submit_group(group)
                        del pending
                    if stream is not None:
                        # 워커가 스스로 공유 메모리를 펼친다. 부모는 작은 안내표만 보낸다
                        plans = {}
                        for group in groups:
                            payload = payloads.get(id(group))
                            if payload is None:
                                continue
                            for index, job in enumerate(group):
                                plans.setdefault(job["contract_id"], {}).setdefault(
                                    str(job["date"]), []).append((payload, index, job))
                        stats["preparation_wall_seconds"] += perf_counter() - phase
                        report("REPLAYING_PORTFOLIOS")
                        phase = perf_counter()
                        held = {name for names in stream.advance(list(chunk_dates), plans, shared.name)
                                for name in names}
                        stats["execution_wall_seconds"] += perf_counter() - phase
                    else:
                        for prepared in _PREPARED.values():
                            prepared.sort(key=lambda item: item[0]["symbol"])
                        for contract_id in batch:
                            for date in dates:
                                _quote_timeline(date, {job["symbol"]: prepared for job, prepared
                                    in _PREPARED.get((contract_id, date), []) if "arrays" in prepared})
                        stats["preparation_wall_seconds"] += perf_counter() - phase
                        report("REPLAYING_PORTFOLIOS")
                        phase = perf_counter()
                        if workers == 1 or len(batch) == 1:
                            for contract_id in batch:
                                completed.append(_execute_contract(contract_id, dates, output, settings, return_frame=True))
                                progress["completed_contracts"] += 1
                                report("REPLAYING_PORTFOLIOS")
                        else:
                            # Only IDs cross the process boundary. Inputs stay shared via fork.
                            with ProcessPoolExecutor(max_workers=min(workers, len(batch)), mp_context=ctx) as pool:
                                futures = [pool.submit(_execute_contract, contract_id, dates, output, settings)
                                           for contract_id in batch]
                                for future in as_completed(futures):
                                    completed.append(future.result())
                                    progress["completed_contracts"] += 1
                                    report("REPLAYING_PORTFOLIOS")
                        stats["execution_wall_seconds"] += perf_counter() - phase
                finally:
                    _PREPARED = {}
                    # 아직 포지션이 붙들고 있는 날짜는 남긴다 — 다음 날 호가가 없는 종목의
                    # 시장가 청산이 그 배열의 잔량을 그대로 읽는다
                    if stream is None or shared.name not in held:
                        shared.cleanup()
                    else:
                        retained[shared.name] = shared
                    for name in [n for n in retained if n not in held]:
                        retained.pop(name).cleanup()
                if budget:
                    budget.finish(len(chunk_dates))
            if stream is not None:
                completed.extend(stream.finish())
                progress["completed_contracts"] += len(batch)
                report("REPLAYING_PORTFOLIOS")
                stream = None
        finally:
            if stream is not None:
                stream.terminate()
            for holder in retained.values():
                holder.cleanup()

    completed.sort(key=lambda result: result["contract_id"])
    frames = [result.pop("frame") if "frame" in result else
              pd.read_parquet(result["summary"]["artifacts"]["ledger"]) for result in completed]
    save_combined = settings.get("save_combined_ledger", True)
    if len(frames) == 1:
        frame = frames[0]
        if save_combined:
            publish_ledger(Path(completed[0]["summary"]["artifacts"]["ledger"]), output)
    else:
        frame = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame(columns=ledger._ledger_columns())
        if save_combined:
            _write_ledger(frame, output)
    del frames
    parts = [p for result in completed for p in result["parts"]]
    missing = [e for result in completed for e in result["missing"]]
    errors = [e for result in completed for e in result["errors"]]
    summaries = {result["contract_id"]: result["summary"] for result in completed}
    keys = ("raw_signal_ticks", "signal_episodes", "blocked_signal_ticks", "decisions", "filled", "unfilled", "censored")
    stats["wall_seconds"] = perf_counter() - started
    stats.update(input_cache_entries=len(_INPUT_CACHE), input_cache_bytes=cache_bytes,
                 input_cache_limit_bytes=_INPUT_CACHE_MAX_BYTES)
    stats["portfolio_execution_seconds"] = sum(result["seconds"] for result in completed)
    manifest = {"schema": "canonical_portfolio_ledger.v1", "created_at": now_utc(),
        "output": str(output) if save_combined else None,
        "contracts": sorted(summaries), "dates": dates, "rows": len(frame),
        "declared": {r["contract_id"]: r["declared"] for r in completed if r.get("declared")},
        "by_partition": parts, "totals": {k: sum(p[k] for p in parts) for k in keys},
        "partitions": len(parts), "missing": missing, "errors": errors,
        "entry_execution": "portfolio_cash_and_partial_fills", "portfolio": summaries,
        "portfolio_settings": settings, "runtime": stats}
    if frame_sink is not None:
        frame_sink(frame)
    write_json(output.with_name(output.stem + "_manifest.json"), manifest)
    report("COMPLETE")
    return manifest
