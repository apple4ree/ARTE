# NAS 시장 데이터 사용 설명서

이 문서는 신한 i Indi 수집기가 NAS에 저장한 KRX 주식 10단계 호가와 체결 데이터를 조회하고 분석하는 방법을 설명한다.

기준일: 2026-10-25

## 1. SSH로 NAS 접속

SSH 접속 계정은 `damilab`이다. 비밀번호는 명령어에 쓰지 않고 SSH가 물어볼 때 직접 입력한다.

### 1.1 같은 내부망에서 접속

Windows PowerShell, macOS Terminal 또는 Linux 터미널을 열고 다음 명령을 실행한다.

```bash
ssh damilab@192.168.0.2
```

기본 SSH 포트 `22`를 명시하려면 다음과 같이 입력해도 된다.

```bash
ssh -p 22 damilab@192.168.0.2
```

### 1.2 외부에서 고정 IP로 접속

외부망에서는 포트 `2024`를 사용한다.

```bash
ssh -p 2024 damilab@210.94.185.151
```

공유기·기관 방화벽 또는 NAS 방화벽 정책이 바뀌면 외부 접속이 차단될 수 있다. 같은 기관 내부에서 공인 IP를 사용할 때도 위 명령을 먼저 시도하되, 접속되지 않으면 내부 주소 `192.168.0.2`를 사용한다.

### 1.3 최초 접속 화면

처음 접속하면 다음과 비슷한 메시지가 표시된다.

```text
The authenticity of host '...' can't be established.
Are you sure you want to continue connecting (yes/no/[fingerprint])?
```

접속 대상 주소가 위 주소와 일치하는지 확인한 후 `yes`를 입력한다. 이어서 다음 프롬프트가 나오면 NAS 계정 비밀번호를 입력한다.

```text
damilab@... password:
```

비밀번호 입력 중에는 화면에 글자나 `*`가 나타나지 않는 것이 정상이다. 입력 후 `Enter`를 누른다.

### 1.4 데이터 폴더로 이동

로그인 후 다음 명령을 차례대로 실행한다.

```bash
cd /volume3/damil_nas_4/data
pwd
ls -lh
```

`pwd` 결과가 다음과 같으면 올바른 폴더다.

```text
/volume3/damil_nas_4/data
```

최근 날짜별 원본 파일 확인:

```bash
ls -lh orderbook_SH_v2_all_*.csv | tail
ls -lh trades_SC_v1_all_*.csv | tail
```

변환된 날짜와 특정 종목 파일 확인:

```bash
ls -1 tickdata_krx
ls -lh tickdata_krx/20261023/005930_20261023.parquet
cat tickdata_krx/20261023/_manifest.json
```

SSH 접속을 끝낼 때는 다음을 입력한다.

```bash
exit
```

### 1.5 파일 한 개를 내 컴퓨터로 받기

`scp` 명령은 SSH 터미널 안이 아니라 **내 컴퓨터의 새 PowerShell/터미널**에서 실행한다.

내부망에서 삼성전자 Parquet 파일 받기:

```bash
scp damilab@192.168.0.2:/volume3/damil_nas_4/data/tickdata_krx/20261023/005930_20261023.parquet .
```

외부망에서 받기에는 포트 옵션이 대문자 `-P`임에 주의한다.

```bash
scp -P 2024 damilab@210.94.185.151:/volume3/damil_nas_4/data/tickdata_krx/20261023/005930_20261023.parquet .
```

마지막의 `.`은 현재 폴더에 저장한다는 뜻이다. 하루 전체 원본 CSV는 15GB 이상일 수 있으므로 필요한 종목의 Parquet을 우선 받는다.

### 1.6 접속 오류 확인

| 증상 | 확인할 내용 |
|---|---|
| `Connection timed out` | IP·포트, 현재 네트워크, 공유기/기관/NAS 방화벽 |
| `Connection refused` | DSM에서 SSH 서비스가 실행 중인지, 포트가 맞는지 |
| `Permission denied` | 계정명이 `damilab`인지, 비밀번호와 SSH 권한이 맞는지 |
| 호스트 키 경고 | NAS 재설치·주소 재사용 여부를 확인한 후 기존 키를 정리 |
| 접속은 되지만 파일을 못 읽음 | 공유 폴더 및 파일의 `damilab` 읽기 권한 확인 |

Windows에서 `ssh` 명령을 찾을 수 없으면 Windows 설정의 선택적 기능에서 OpenSSH Client 설치 여부를 확인한다. 현재 수집 PC에는 `C:\Windows\System32\OpenSSH\ssh.exe`가 설치되어 있다.

## 2. 가장 먼저 선택할 데이터

일반적인 종목 단위 분석에는 **Parquet 파일 사용을 권장**한다.

| 목적 | 권장 파일 | 이유 |
|---|---|---|
| 한 종목의 호가·체결 분석 | `tickdata_krx/YYYYMMDD/종목코드_YYYYMMDD.parquet` | 종목별로 분리되어 작고 빠름 |
| 전체 시장·전체 종목 분석 | 날짜별 원본 CSV | 모든 종목이 한 파일에 들어 있음 |
| 수집 원본 검증·장애 조사 | 날짜별 원본 CSV | i Indi 원본 필드가 그대로 보존됨 |
| 기존 `tickdata_krx` 연구 코드 연동 | Parquet | 60열 표준 스키마로 변환되어 있음 |

원본 CSV가 최종 원천 데이터이고, Parquet은 원본에서 만든 분석용 파생 데이터다.

## 3. NAS 경로와 파일 구조

### Windows

```text
\\192.168.0.2\damil_nas_4\data
```

Python에서는 UNC 경로 대신 다음과 같이 `/`를 사용하면 다루기 편하다.

```python
NAS = "//192.168.0.2/damil_nas_4/data"
```

### NAS 내부 Linux/SSH

```text
/volume3/damil_nas_4/data
```

### 주요 파일

```text
data/
  orderbook_SH_v2_all_YYYYMMDD.csv
  trades_SC_v1_all_YYYYMMDD.csv
  tickdata_krx/
    YYYYMMDD/
      005930_YYYYMMDD.parquet
      000660_YYYYMMDD.parquet
      ...
      _manifest.json
  tickdata_krx_tools/
  merge_market_data_daily.log
  convert_tickdata_krx_daily.log
```

- `orderbook_SH_v2_all_YYYYMMDD.csv`: 해당 날짜의 전체 종목 KRX 10단계 호가
- `trades_SC_v1_all_YYYYMMDD.csv`: 해당 날짜의 전체 종목 체결
- `tickdata_krx/YYYYMMDD/*.parquet`: 날짜·종목별로 호가와 체결을 합친 분석용 파일
- `_manifest.json`: 변환 원본, 행 수, 종목 수, 스키마 및 변환 규칙

수집 중에는 `_HHMMSS_segmentN.csv` 파일이 생성된다. 이 파일은 아직 기록 중이거나 재시작 조각일 수 있으므로 분석 입력으로 사용하지 않는다. 매일 15:45 병합 작업이 끝난 뒤 생성되는 `..._YYYYMMDD.csv`를 사용한다.

## 4. 데이터 생성 흐름

1. Windows 수집기가 장중 SH 호가와 SC 체결 이벤트를 NAS에 기록한다.
2. 수집기 재시작 시 새 `segmentN` 파일이 생긴다.
3. NAS의 `market data daily merge` 작업이 평일 15:45에 같은 날짜의 조각을 파일 하나로 합친다.
4. `tickdata_krx daily conversion` 작업이 병합 성공을 확인한 뒤 종목별 Parquet을 만든다.
5. 원본 CSV는 삭제하지 않고 유지한다.

Parquet 변환은 NAS에서 하루치에 수 시간 이상 걸릴 수 있다. 해당 날짜 디렉터리가 없거나 `_manifest.json`이 없다면 변환이 아직 끝나지 않았거나 실패한 것이다. 이때는 원본 CSV를 사용하고 `convert_tickdata_krx_daily.log`를 확인한다.

2026-10-25 현재 Parquet으로 확인된 날짜는 `20261007`, `20261014`, `20261022`, `20261023`이다. 다른 날짜의 원본 CSV가 존재하더라도 Parquet이 자동으로 소급 생성된 것은 아니다.

## 5. 원본 호가 CSV

호가 파일의 각 행은 **변경분(delta)이 아니라 해당 시점의 10단계 호가 상태 전체**다.

### 식별·시간 열

| 열 | 의미 |
|---|---|
| `timestamp_local` | Windows 수집기가 이벤트를 받은 로컬 시각, 밀리초 단위 |
| `event_type` | 현재 실시간 행은 보통 `realtime` |
| `tr`, `rttype` | i Indi 실시간 유형. 정상 호가는 `SH` |
| `isin_code` | ISIN 코드 |
| `short_code` | 6자리 종목코드. 문자열로 읽어 앞자리 0을 보존해야 함 |
| `quote_time` | 거래소 호가 시각. 기본 형식 `HHMMSS` |
| `market_period` | i Indi 원본 장 구분 코드 |

### 10단계 호가 열

각 레벨 `1`부터 `10`까지 다음 네 열이 반복된다.

```text
askN       매도 N호가 가격
bidN       매수 N호가 가격
askN_size  매도 N호가 잔량
bidN_size  매수 N호가 잔량
```

추가 열:

| 열 | 의미 |
|---|---|
| `total_ask_size` | 총 매도호가 잔량 |
| `total_bid_size` | 총 매수호가 잔량 |
| `after_hours_ask_size` | 시간외 매도 잔량 |
| `after_hours_bid_size` | 시간외 매수 잔량 |
| `auction_type` | i Indi 원본 단일가/예상체결 관련 코드 |
| `expected_price` | 예상 체결가 |
| `expected_volume` | 예상 체결량 |
| `block_trade_side` | i Indi 원본 대량매매 방향 코드 |
| `mid_price` 이하 | i Indi가 제공한 중간가 관련 원본 필드 |

`market_period`, `auction_type`, `block_trade_side` 등 코드형 필드는 임의로 숫자의 의미를 추정하지 말고 i Indi 원본 코드로 취급한다.

## 6. 원본 체결 CSV

| 열 | 의미 |
|---|---|
| `timestamp_local` | 수집 PC가 이벤트를 받은 시각 |
| `short_code` | 6자리 종목코드 |
| `trade_time` | 거래소 체결 시각. 앞 6자리는 `HHMMSS`, 뒤 숫자는 세부 시각 |
| `last_price` | 체결가 |
| `change_type` | 전일 대비 부호를 결정하는 i Indi 원본 코드 |
| `change` | 전일 대비 값. 원본 CSV에서는 코드와 함께 해석 |
| `change_rate` | 등락률 |
| `cumulative_volume` | 누적 거래량 |
| `cumulative_value` | 누적 거래대금 |
| `trade_qty` | 해당 이벤트의 체결량 |
| `open_price`, `high_price`, `low_price` | 당일 시가·고가·저가 |
| `best_ask`, `best_bid` | 체결 이벤트에 포함된 최우선 매도·매수호가 |
| `execution_strength` | 체결강도 |
| `quote_trade_type` | 체결 위치 기반 원본 방향 코드 |
| `aggressor_side` | i Indi가 제공한 원본 방향 코드 |

원본 `quote_trade_type`의 현재 변환 규칙은 다음과 같다.

| `quote_trade_type` | 의미 | Parquet `askbid_type` |
|---:|---|---:|
| `1` | 매도호가에서 체결, 매수 주도 | `2` |
| `2` | 매수호가에서 체결, 매도 주도 | `1` |
| `0` | 단일가 또는 방향 미확정 | `0` |

분석 코드에서는 원본 `aggressor_side`보다 위 규칙으로 정규화된 Parquet의 `askbid_type`을 우선 사용하는 편이 안전하다.

## 7. Parquet 스키마

종목별 Parquet에는 호가와 체결이 함께 들어 있다.

| `data_type` | 행 종류 |
|---:|---|
| `12` | SH 10단계 호가 |
| `11` | SC 체결 |

중요 열:

| 열 | 의미 |
|---|---|
| `issue_code` | 종목코드를 정수로 저장. 출력할 때 6자리 0 채우기 필요 |
| `idx` | 종목·날짜 안에서 만든 합성 순번. 거래소 전역 순번이 아님 |
| `time` | 가능한 거래소 시각 |
| `local_time` | `HHMMSSuuuuuu` 형태의 숫자. 원본 정밀도는 밀리초이며 마지막 세 자리는 0 |
| `current_price` | 체결가. 체결행에서 사용 |
| `trading_volume` | 개별 체결량 |
| `askbid_type` | `1` 매도 주도, `2` 매수 주도, `0` 미확정/단일가 |
| `ask1`, `bid1` | 체결행에 포함된 최우선 호가 |
| `askN_price`, `bidN_price` | 호가행의 N단계 가격 |
| `askN_quantity`, `bidN_quantity` | 호가행의 N단계 잔량 |
| `total_ask_quantity`, `total_bid_quantity` | 호가 총잔량 |
| `expected_price`, `expected_volume` | 단일가 예상 체결 정보 |

호가행에서 체결 전용 열은 0이고, 체결행에서 10단계 호가 전용 열은 0이다. 같은 로컬 밀리초 안에서는 SH 호가가 SC 체결보다 먼저 배치되지만, 서로 다른 두 원본 스트림의 실제 이벤트 순서는 복원할 수 없다.

## 8. 가장 간단한 Python 사용법

현재 PC에는 `pandas`와 `pyarrow`가 있으므로 종목별 Parquet은 바로 읽을 수 있다.

```python
import pandas as pd

date = "20261023"
code = "005930"
path = f"//192.168.0.2/damil_nas_4/data/tickdata_krx/{date}/{code}_{date}.parquet"

df = pd.read_parquet(path)
df["code"] = df["issue_code"].astype(str).str.zfill(6)

quotes = df[df["data_type"] == 12].copy()
trades = df[df["data_type"] == 11].copy()

print(len(quotes), len(trades))
print(trades[["time", "current_price", "trading_volume", "askbid_type"]].head())
```

필요한 열만 읽으면 메모리 사용량이 줄어든다.

```python
columns = [
    "issue_code", "data_type", "idx", "time", "local_time",
    "current_price", "trading_volume", "askbid_type",
    "ask1_price", "bid1_price", "ask1_quantity", "bid1_quantity",
]
df = pd.read_parquet(path, columns=columns)
```

체결행만 읽을 수도 있다.

```python
trades = pd.read_parquet(
    path,
    filters=[("data_type", "=", 11)],
)
```

## 9. 호가 지표 계산 예제

```python
q = quotes[(quotes["ask1_price"] > 0) & (quotes["bid1_price"] > 0)].copy()

q["spread"] = q["ask1_price"] - q["bid1_price"]
q["mid_price_calc"] = (q["ask1_price"] + q["bid1_price"]) / 2

denom = q["bid1_quantity"] + q["ask1_quantity"]
q["level1_imbalance"] = (
    (q["bid1_quantity"] - q["ask1_quantity"]) / denom.where(denom != 0)
)
```

10단계 전체 불균형은 각 단계 잔량을 합산해서 계산한다.

```python
ask_cols = [f"ask{i}_quantity" for i in range(1, 11)]
bid_cols = [f"bid{i}_quantity" for i in range(1, 11)]

q["ask_depth10"] = q[ask_cols].sum(axis=1)
q["bid_depth10"] = q[bid_cols].sum(axis=1)
depth = q["ask_depth10"] + q["bid_depth10"]
q["depth_imbalance10"] = (
    (q["bid_depth10"] - q["ask_depth10"]) / depth.where(depth != 0)
)
```

## 10. 체결과 직전 호가 결합

체결 시각과 호가 시각을 완전히 같은 값으로 조인하지 않는다. 수신 시각인 `local_time`을 기준으로 체결 직전의 가장 가까운 호가를 붙인다.

```python
q = quotes[
    ["local_time", "ask1_price", "bid1_price", "ask1_quantity", "bid1_quantity"]
].sort_values("local_time")

t = trades[
    ["local_time", "time", "current_price", "trading_volume", "askbid_type"]
].sort_values("local_time")

events = pd.merge_asof(
    t,
    q,
    on="local_time",
    direction="backward",
)
```

재시작이나 통신 지연 구간을 가로질러 오래된 호가가 붙는 것을 막으려면 허용 시간 차이를 추가해야 한다. `local_time`은 일반 Unix 시간이 아니므로, 정밀한 허용 시간 계산이 필요하면 먼저 문자열/시간형으로 변환한다.

## 11. 대용량 원본 CSV 읽기

하루 원본은 보통 15GB 이상이므로 `pd.read_csv()`로 전체를 한 번에 메모리에 올리지 않는다. 청크 단위로 원하는 종목만 추출한다.

```python
import pandas as pd

date = "20261023"
code = "005930"
path = f"//192.168.0.2/damil_nas_4/data/orderbook_SH_v2_all_{date}.csv"

parts = []
for chunk in pd.read_csv(
    path,
    dtype={"short_code": "string", "quote_time": "string"},
    chunksize=1_000_000,
):
    selected = chunk[chunk["short_code"] == code]
    if not selected.empty:
        parts.append(selected)

samsung_quotes = pd.concat(parts, ignore_index=True)
```

여러 날짜·전체 시장을 반복 분석한다면 원본 CSV를 매번 스캔하지 말고 필요한 날짜를 Parquet으로 변환해서 사용한다.

## 12. 데이터 정상 여부 확인

분석 전에 다음을 확인한다.

1. 날짜별 원본 호가와 체결 파일이 모두 존재하는지 확인한다.
2. 호가 파일이 헤더 크기 수준인 약 612바이트, 체결 파일이 약 351바이트라면 실데이터가 없는 날로 처리한다.
3. Parquet은 `_manifest.json`의 `rows`, `quote_rows`, `trade_rows`, `symbols`를 확인한다.
4. 첫 시각과 마지막 시각이 원하는 장 구간을 포함하는지 확인한다.
5. `timestamp_local` 또는 `local_time` 차이가 큰 구간을 찾아 수집 재시작 공백을 표시한다.
6. 동일 값의 연속 호가도 원본 이벤트이므로 임의로 중복 제거하지 않는다.
7. 종목코드는 항상 6자리 문자열로 복원한다.

Parquet 검증 예제:

```python
import json
from pathlib import Path

date = "20261023"
root = Path(f"//192.168.0.2/damil_nas_4/data/tickdata_krx/{date}")
manifest = json.loads((root / "_manifest.json").read_text(encoding="utf-8"))

print("rows:", manifest["rows"])
print("quote_rows:", manifest["quote_rows"])
print("trade_rows:", manifest["trade_rows"])
print("symbols:", manifest["symbols"])
```

## 13. 수동 Parquet 변환

NAS의 변환 도구는 다음 위치에 있다.

```text
/volume3/damil_nas_4/data/tickdata_krx_tools
```

날짜 하나를 수동 변환하는 명령:

```bash
PYTHONPATH=/volume3/damil_nas_4/data/tickdata_krx_tools/lib \
/bin/python3 /volume3/damil_nas_4/data/tickdata_krx_tools/convert_nas_tickdata_krx.py \
  --data-dir /volume3/damil_nas_4/data \
  --output-dir /volume3/damil_nas_4/data/tickdata_krx \
  --date 20261023
```

주의사항:

- 15:45 병합 완료 후 실행한다.
- 해당 날짜의 `_segmentN.csv`가 남아 있으면 변환기가 중단된다.
- 동시에 두 변환을 실행하지 않는다.
- NAS 계정에 원본 CSV 읽기 및 출력 디렉터리 쓰기 권한이 필요하다.
- 원본이 바뀌지 않았다면 기존 `_manifest.json`을 확인하고 변환을 건너뛴다.

## 14. 분석 시 핵심 주의사항

- 이 데이터는 KRX `SH` 호가다. NXT 또는 KRX/NXT 통합 호가가 아니다.
- `timestamp_local`은 거래소 시각이 아니라 수집 PC 수신 시각이다.
- SH 호가와 SC 체결은 별도 스트림이라 동일 밀리초 안의 정확한 상호 순서는 알 수 없다.
- `idx`는 변환기가 만든 종목별 순번이며 거래소 시퀀스가 아니다.
- 수집기 재시작 구간에는 데이터 공백이 있을 수 있다.
- 장 시작 전 예상체결 호가와 정규장 호가를 구분하려면 `quote_time`, `market_period`, `auction_type`을 함께 본다.
- 체결 방향 연구에서는 단일가의 `askbid_type=0`을 별도로 처리한다.
- 결측 원본 필드는 Parquet 변환 시 0으로 채워지므로, 0이 실제 값인지 해당 행 종류에서 적용되지 않는 필드인지 `data_type`으로 구분한다.

## 15. 권장 분석 절차

1. 연구 날짜와 종목을 정한다.
2. 해당 날짜의 `_manifest.json`과 원본 CSV 크기로 데이터 존재 여부를 확인한다.
3. Parquet이 있으면 종목별 파일을 읽고, 없으면 원본 CSV를 청크 방식으로 읽는다.
4. `data_type`으로 호가와 체결을 분리한다.
5. 수집 시각의 큰 공백을 표시하거나 해당 구간을 제외한다.
6. 호가 스프레드·중간가·불균형을 계산한다.
7. 체결에는 직전 호가를 `merge_asof`로 결합한다.
8. 결과를 만들 때 사용한 날짜, 원본 파일 크기, manifest 버전과 공백 처리 규칙을 함께 기록한다.

