# ARTE submission code

This package contains the main ARTE research code and a NASDAQ launcher arranged around the manuscript's Discovery, Validation, and Test stages. It is a source package. Market data, experiment outputs, caches, and externally run LLM baselines are supplied separately.

## Setup and execution

Use Python 3.10 or later on Linux. Install the Python dependencies and set `OPENAI_API_KEY` in your local environment. The agents call the OpenAI Responses API directly through the ordinary OpenAI Python client.

The optional Databento download utilities require the `databento` package. Agent calls use `gpt-5.6-luna` with medium reasoning effort by default. Keys are read from the environment and are not written to prompts, settings, or invocation logs.

```bash
cd submission_code
python -m pip install -r requirements.txt
read -rsp 'OpenAI API key: ' OPENAI_API_KEY
export OPENAI_API_KEY
python run_research.py --help
python run_research.py --data-root /path/to/nasdaq/split --output outputs/arte_run
```

The data root uses the existing preprocessed NASDAQ layout: one `YYYYMMDD` directory per session containing the stock quote and aligned trade Parquet files. The input lookup and required columns are defined in `framework/data.py`. The observation profile included in `configs/` contains feature statistics, not raw market records.

The launcher uses the ten stocks and three five-day periods described in the manuscript. It generates four initial entry expressions, allows two refinement rounds, and uses a USD 1,000,000 account with USD 100,000 order notional and the packaged NASDAQ fee settings. `--symbol`, `--workers`, `--model`, `--effort`, `--seed`, and `--refinement-rounds` override these settings. `--strategy-source` loads saved initial strategies; enabled refinement still calls the agent.

Spread and spread-to-cost ratio are catalog features for agent-proposed entry expressions. Rolling-quantile parameters use the preceding 100 observations of the same stock, excluding the current observation.

Agent responses are requested as JSON with `store=False`. Discovery case and price-path tools use function calling and dispatch to the existing local read functions. The model receives only the supplied prompt and tool outputs, with no shell or general filesystem tool. Invocation records contain hashes and permitted tool calls, not API credentials.

## Code map

| Manuscript component | Source |
|---|---|
| Research launcher and NASDAQ execution profile | `run_research.py`, `framework/workflows/us_profile.py`, `configs/us_market.json` |
| Knowledge Agent and Discovery parameter/exit search | `framework/workflows/free_research.py` |
| Trade summaries, Feedback Agent, and Refinement Agent | `framework/agents/loss_ledger.py`, `framework/agents/price_path.py`, `framework/agents/refinement.py` |
| Features, entry expressions, and order execution | `framework/catalog.py`, `framework/contract.py`, `framework/canonical.py`, `framework/portfolio.py`, `framework/fill.py`, `framework/exits.py` |
| Validation selection and rule/search baselines | `framework/workflows/table1.py`, `framework/workflows/table1_search.py`, `framework/workflows/table1_gp.py`, `framework/baselines.py` |

## Research flow and outputs

```text
Knowledge Agent → Discovery → trade summaries / Feedback Agent
                → Refinement Agent → frozen candidates
                → Validation selection → Test
```

The paper launcher selects the frozen candidate with the highest complete Validation account net profit and loss before Test evaluation. Strategy ID breaks ties. This small adaptation is specific to this package. The general `python -m framework research` command retains its original behavior of evaluating all frozen candidates.

Refinement rounds use Discovery account net profit and loss to choose the next current algorithm, requiring at least 30 completed trades. Validation is evaluated after refinement ends and is used only for final candidate selection by the paper launcher.

Sharpe uses the mean daily account return divided by its sample standard deviation, without annualization. The NASDAQ configuration and execution profile use the same 15:55 / 15:57 / 15:59 closing rules.

The output contains `00_research_context.json`, `01_knowledge_strategies.json`, `02_discovery/`, `03_refinement/`, `04_frozen_strategies.json`, `05_validation/selection.json`, and `06_final/`. The source uses `final` for the manuscript's Test stage. The account engine retains some `krw` field names for compatibility; the NASDAQ profile supplies USD values.

The rule and search baseline scripts accept the generated research context. For example:

```bash
FRAMEWORK_MARKET=outputs/arte_run/us_market.json \
python -m framework.workflows.table1 \
  --context outputs/arte_run/00_research_context.json \
  --output outputs/rule_baselines --method ofi --method book
```

This package has been organized from the current local source. It does not include the manuscript's five-run result artifacts or claim to reproduce the reported tables without the original data and run configurations.

Coverage limits: this package includes the full ARTE feedback path and a no-refinement option. It does not implement the other three feedback-input ablations or the manuscript's costed buy-and-hold IR benchmark. The API transport has been changed from the original local runtime; published results have not been rerun with this transport.
