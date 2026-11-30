# Tick-Level Profit Hypothesis Candidates H01–H09

## Purpose

This document presents nine tick-level profit hypothesis candidates that can be tested using L1–L10 order-book snapshots and trade data.

These are not proven profitable algorithms. Each is a **research candidate** with an economic mechanism, an observable path, execution rules, and mechanism tests. Profitability must be evaluated separately on unseen data using leakage-free features and executable prices under realistic trading costs.

Relevant market-microstructure research has reported the following empirical relationships:

- Short-horizon price changes, order-flow imbalance, and market depth: [Cont, Kukanov, Stoikov — The Price Impact of Order Book Events](https://arxiv.org/abs/1011.6402)
- Best-quote imbalance and the direction of the next price move: [Gould, Bonart — Queue Imbalance as a One-Tick-Ahead Price Predictor](https://arxiv.org/abs/1512.03492)
- Information contained in multi-level order-flow imbalance: [Xu, Gould, Howison — Multi-Level Order-Flow Imbalance](https://arxiv.org/abs/1907.06230)
- Order-book recovery after liquidity shocks: [Xu et al. — Limit-order book resiliency after effective market orders](https://arxiv.org/abs/1602.00731)
- Liquidity gaps and large price changes: [Farmer et al. — What Really Causes Large Price Changes?](https://arxiv.org/abs/cond-mat/0312703)
- Persistence of order flow and market impact: [Bouchaud, Farmer, Lillo — How Markets Slowly Digest Changes in Supply and Demand](https://arxiv.org/abs/0809.0822)

These findings provide economic motivation only. They do not establish that any hypothesis below can overcome transaction costs in the KRX market.

---

## Shared Data Assumptions

- Input data: approximately 100 ms L1–L10 order-book snapshots and trade data
- Direction: long-only
- Order IDs and true queue positions are unavailable
- Maker fills that depend on queue position are not treated as the core source of profit
- Features that cannot distinguish new orders, cancellations, and price-level changes are explicitly treated as proxies
- Intraday seasonality is removed or normalized within stock and time-of-day buckets
- Thresholds are selected on D0 using percentiles or a predefined search space, then frozen

## Shared Execution Contract

All hypotheses use the following execution rules in principle.

1. Confirm a signal using only information available at time `t`.
2. Apply at least one tick of latency and buy at the observable `ask1` at `t+1`.
3. Limit order size to a conservative fraction of displayed ask1 quantity.
4. Sell at the observable `bid1` at the exit time.
5. Let entry and exit prices directly incorporate the bid–ask spread.
6. Deduct 23 bps of round-trip trading cost plus an additional latency or slippage penalty.
7. Allow only one entry attempt per signal episode.
8. Do not selectively remove unfilled or otherwise unexecutable attempts from performance accounting.

Per-trade executable PnL is calculated as follows:

```text
gross_bps = 10,000 × (exit_bid1 / entry_ask1 - 1)
net_bps   = gross_bps - 23bps - latency_or_slippage_penalty
```

Overall profitability is evaluated as:

```text
net_bps_per_attempt = sum of net PnL across all attempts / total entry attempts
```

A strong final acceptance criterion is:

```text
LCB95(net_bps_per_attempt) > 0
```

---

# H01 — Rebound After Sell-Shock Absorption

## Core Hypothesis

A short burst of aggressive selling pushes price and OFI downward. However, if the best bid recovers and further selling no longer produces a new low, the sell inventory may be exhausted while passive buy-side liquidity absorbs the shock.

If aggressive selling then weakens and both microprice and short-horizon OFI turn buyward, the temporary sell shock may begin to unwind, producing an upward adjustment in executable prices.

## Expected Observable Sequence

1. `signed_aggr_flow_20` falls into a low stock-and-time-of-day percentile
2. Recent returns and multi-level OFI are negative
3. Additional sell trades fail to produce a new low
4. Bid1 or L1–L3 bid depth recovers
5. Aggressive sell intensity declines
6. Microprice and short-horizon OFI turn positive

## Entry Rule

- Enter only when the temporal sequence from 1 through 6 is observed
- Do not treat simultaneous predicates on one snapshot as sufficient evidence
- Buy at `ask1` on the tick after signal confirmation
- Allow one entry per episode

## Invalidation and Exit

- A new low is formed
- Aggressive selling accelerates again
- Recovered bid depth collapses
- Microprice and short-horizon OFI turn downward again
- Maximum holding period is reached
- Executable `bid1` PnL reaches a predefined cost-safe threshold

## Source of Profit

If the sell shock reflects temporary liquidity demand rather than informed selling, profit arises as price returns toward its previous equilibrium after the shock ends.

## Mechanism Tests

- Future `bid1` paths should be better than matched controls with a similar sell shock but no bid recovery
- Stronger absorption should predict a larger rebound
- Declining sell impact and bid recovery should occur before the rebound

## Main Risks

- Snapshot-based depth recovery may reflect a price-level change rather than genuine new bid supply
- Filled trades may be adversely selected and followed by especially weak prices
- The rebound may be too small to overcome 23 bps plus execution losses

---

# H02 — Failed Breakdown Despite Persistent Selling

## Core Hypothesis

If aggressive selling continues but price stops making new lows, unobserved buy demand may be absorbing the sell flow.

Once sell intensity weakens and the first buyward transition appears, price may reprice upward because it remained resilient despite substantial sell pressure.

## Expected Observable Sequence

1. Price falls materially over a recent window
2. Aggressive sell volume continues to accumulate
3. `downside_impact_per_sell_volume` declines
4. The best bid stops moving downward
5. Microprice moves above the mid-price directionally
6. The first positive OFI or aggressive buy event appears

## Entry Rule

- Require sufficiently large cumulative selling without a new low
- Buy at `ask1` on the tick after the buyward transition in step 6
- Exclude observations where price merely remained unchanged because overall activity was abnormally low

## Invalidation and Exit

- A new low is formed
- Downside impact per unit of selling rises again
- Microprice turns downward
- Buyward confirmation fails
- Maximum holding period is reached

## Source of Profit

The signal is not high sell volume itself. It is the unusually strong absorption revealed when substantial sell volume fails to push price lower.

## Mechanism Tests

- Among observations matched on decline size and sell volume, those with falling downside impact should rebound more strongly
- Falling downside impact should occur before the price rebound
- Incremental effects should remain after controlling for general low-volatility states

## Main Risks

- Price limits, stale quotes, or data resolution may create a false appearance of resistance
- The pattern may reflect only a pause in selling rather than latent buy demand
- The rebound may occur too late to monetize within the intended holding horizon

---

# H03 — Continuation of a Split Buy Program

## Core Hypothesis

A large buyer may split an order to reduce market impact. If aggressive buy flow persists across several horizons while ask-side depth fails to replenish, the parent buy program may still be active.

The intended source of profit is not past price appreciation. It is the additional upward pressure produced by the remaining child orders of an unfinished buy program.

## Expected Observable Sequence

1. `signed_aggr_flow_5`, `signed_aggr_flow_20`, and `signed_aggr_flow_100` are all positive
2. Positive OFI repeats across multiple non-overlapping windows
3. Price has not already entered an extreme upward move
4. Ask-depth recovery is slower than aggressive buy flow
5. Bid depth is stable or increasing
6. Price impact per unit of buying is not collapsing

## Entry Rule

- Enter only when buy flow is aligned across multiple horizons
- Exclude a single large trade or one-tick outlier
- Buy at next-tick `ask1`

## Invalidation and Exit

- Both short- and long-horizon OFI turn negative
- Ask depth replenishes strongly
- Price impact per unit of buying disappears
- The best bid falls while aggressive selling increases
- Maximum holding period is reached

## Source of Profit

Subsequent child orders from an unfinished parent buy program continue to push executable prices upward.

## Mechanism Tests

- Repeated buy flow should predict a stronger future `bid1` path than a single buy shock
- Flow duration or cumulative strength should exhibit a dose-response relationship with future returns
- Order-flow information should retain incremental explanatory power after controlling for past returns

## Main Risks

- The signal may lag an already completed upward move rather than detect unfinished demand
- Persistent buy flow may be fully incorporated into price during the first interval
- Ask-side liquidity may replenish faster than follow-on buying arrives

---

# H04 — Upward Liquidity Vacuum in a Thin Ask Corridor

## Core Hypothesis

When upper ask levels contain little displayed quantity and large gaps, a modest amount of aggressive buying may consume several price levels.

The proposed source of profit is not unusually strong information. It is a shortage of immediately executable sell-side liquidity above the market.

## Expected Observable Sequence

1. Cumulative L1–L5 ask depth is in a low stock-and-time-of-day percentile
2. Ask-side depth concentration is low or price gaps are large
3. L1–L5 bid depth is at or above its normal level
4. The spread remains within a predefined tradable range
5. Aggressive buying or positive OFI begins
6. Ask depth fails to replenish sufficiently after the buy flow

## Entry Rule

- Require both thin ask liquidity and positive order flow
- Limit strategy size to a conservative fraction of observable ask1 quantity
- Buy at next-tick `ask1`

## Invalidation and Exit

- Ask depth replenishes immediately
- Aggressive buying or positive OFI disappears
- Bid depth weakens
- The spread widens sharply
- Upper-book repricing completes or the maximum holding period is reached

## Source of Profit

A sell-side liquidity gap allows small additional buy flow to move executable prices upward disproportionately.

## Mechanism Tests

- For the same buy flow, future price impact should be larger when ask depth is thin
- Thinner ask liquidity should predict a larger price response
- The actual `bid1`, not only the mid-price, should move upward

## Main Risks

- Hidden sell liquidity may exist behind the displayed book
- Thin asks may replenish rapidly immediately before execution
- A few large jumps may dominate average performance
- The strategy's own order may consume ask1 and create unmodeled market impact

---

# H05 — Resumption After a Short Pullback Within Persistent Buy Flow

## Core Hypothesis

If long-horizon buy flow remains intact while a brief sell shock causes only a limited pullback and deeper bid support remains stable, the decline may represent temporary profit-taking or liquidity demand rather than trend termination.

When short-horizon selling ends and buyward confirmation returns, the previous upward flow may resume.

## Expected Observable Sequence

1. Long-horizon `MLOFI_100` and `signed_aggr_flow_100` are positive
2. The medium-horizon executable-price trend is positive
3. Short-horizon `signed_aggr_flow_5` turns negative
4. Price declines by a limited amount
5. L2–L10 bid support remains intact
6. Short-horizon OFI and microprice turn positive again

## Entry Rule

- Enter only when the short-horizon reversal occurs without breaking the long-horizon buy state
- Define the slow parent state separately from the fast trigger
- Buy at `ask1` on the tick after short-horizon confirmation

## Invalidation and Exit

- Long-horizon OFI turns negative
- Deep bid support collapses
- The previous local low is broken
- Short-horizon buying fails to resume
- Maximum holding period is reached

## Source of Profit

The strategy enters at a temporarily discounted price within persistent parent buy flow and profits when that parent flow resumes.

## Mechanism Tests

- Future `bid1` paths should be better than short rebounds without a long-horizon buy state
- The effect should be strongest for limited, rather than severe, pullbacks
- Long-horizon buy flow should visibly resume after entry

## Main Risks

- Long-horizon OFI may be a stale trace of past appreciation rather than forward information
- The short reversal may be a false bounce within a new downtrend
- Slow parent-state features may detect true trend termination too late

---

# H06 — Deep-Book Changes Lead Best-Quote Repricing

## Core Hypothesis

If L2–L10 bid liquidity strengthens and ask liquidity weakens before the same shift reaches L1, liquidity providers may be starting to value immediacy at higher prices.

The strategy does not enter on deep-book changes alone. It waits until actual L1 repricing begins.

## Expected Observable Sequence

1. L2–L10 MLOFI becomes strongly positive
2. L1 imbalance remains approximately neutral
3. L2–L3 bid prices or quantities shift toward L1
4. L2–L5 ask liquidity weakens
5. L1 microprice subsequently turns positive
6. Aggressive selling does not increase

## Entry Rule

- Do not enter using deep-book changes alone
- Require an observable L1 microprice or best-quote transition
- Buy at next-tick `ask1`

## Invalidation and Exit

- Deep bid liquidity disappears sharply
- The L1 transition reverses
- Aggressive selling increases
- L2–L5 ask liquidity replenishes strongly
- Maximum holding period is reached

## Source of Profit

Deep liquidity providers begin repricing upward before that valuation is fully incorporated into the best quote and executable prices.

## Mechanism Tests

- Deep-book changes should add explanatory power beyond an L1-only baseline
- Deep-book changes must temporally precede L1 changes
- Stronger deep-book changes should predict stronger subsequent L1 repricing

## Main Risks

- Snapshots cannot distinguish movement of the same order from additions, cancellations, and price-level changes
- Deep displayed liquidity may have weak intent to trade
- By the time L1 confirms, the opportunity may already be exhausted

The interpretation of deep-book migration is a proxy rather than a directly observed event, so this mechanism should receive lower confidence.

---

# H07 — Price Normalization After Spread Widening and Bid Recovery

## Core Hypothesis

If the spread widens because the bid retreats, but the move is not accompanied by aggressive selling and the bid quickly recovers, the event may reflect a temporary liquidity gap rather than an information-driven decline.

The strategy avoids buying while the spread remains wide. It enters only after actual bid recovery and spread compression reveal that normalization has begun.

## Expected Observable Sequence

1. The spread rapidly moves into a high percentile
2. Widening is driven primarily by a lower bid rather than a higher ask
3. Aggressive sell volume is small relative to the size of the quote shock
4. Bid depth recovers quickly
5. The best bid improves by at least one price level
6. The spread returns toward its normal range

## Entry Rule

- Do not enter while the spread remains abnormally wide
- Require observable bid recovery and spread compression
- Buy at next-tick `ask1`

## Invalidation and Exit

- The spread widens again
- The best bid falls again
- Aggressive selling increases
- Bid depth collapses again
- Normalization completes or the maximum holding period is reached

## Source of Profit

The bid price normalizes after a temporary withdrawal of liquidity provision rather than a change in fundamental information.

## Mechanism Tests

- Recovery should be stronger after spread shocks without aggressive selling than after shocks accompanied by aggressive selling
- The predicted path should occur primarily when spread widening is bid-driven
- Spread compression should occur through bid improvement rather than ask deterioration

## Main Risks

- Recovered bid liquidity may disappear immediately before strategy execution
- Spread compression may occur only because the ask falls
- The residual normalization move may be smaller than 23 bps
- Snapshot data may not cleanly distinguish informational from non-informational quote shocks

---

# H08 — Acceleration in Price Impact per Unit of Buying

## Core Hypothesis

If a similar amount of aggressive buying starts producing larger upward price changes, ask-side liquidity may be weakening and the price-impact coefficient may be rising.

The state variable is the increase in `price response / buy OFI`, not buy volume alone.

## Expected Observable Sequence

1. Recent buy OFI is positive but not dominated by a single extreme event
2. Mid-price or bid-price response per unit of buy OFI increases
3. L1–L5 ask depth declines
4. Bid depth remains stable
5. Buy flow repeats across independent intervals
6. The spread remains within the predefined tradable range

## Entry Rule

- Do not enter on the first upward price move
- Require repeated evidence that the price-impact coefficient has increased
- Buy at next-tick `ask1`

## Invalidation and Exit

- `price_response / buy_OFI` returns to its normal range
- Ask depth replenishes
- OFI turns sellward
- The best bid falls
- Maximum holding period is reached

## Source of Profit

Weakening sell-side liquidity allows the same amount of additional buying to produce a larger upward move in executable prices.

## Mechanism Tests

- After controlling for buy OFI magnitude, high-impact states should produce stronger future returns
- Impact should rise as market depth falls
- The estimated impact increase must not be a mechanical result of reusing the same contemporaneous price change in both the signal and target

## Main Risks

- Signal and target may overlap if contemporaneous prices are reused incorrectly
- Price impact may normalize immediately on the next buy event
- Declining ask depth may be a mechanical consequence of price-level changes
- A small number of price jumps may dominate the mean

---

# H09 — Resolution of an L1-versus-Deep-Book Disagreement

## Core Hypothesis

If L1 appears ask-heavy while the aggregate L2–L10 book remains strongly bid-heavy, and actual aggressive selling still fails to lower the best bid, the L1 weakness may not represent the broader supply–demand state.

If deep bid support remains intact and L1 microprice subsequently turns buyward, the disagreement between the touch and the deeper book may resolve upward.

## Expected Observable Sequence

1. `obi_1 < 0`
2. `obi_5` or `obi_10 > 0`
3. Deep bid concentration remains stable
4. Aggressive selling fails to lower the best bid
5. L1 ask growth does not persist
6. Microprice turns buyward

## Entry Rule

- Do not enter on the L1-versus-deep-book disagreement alone
- Require both price resistance and a buyward microprice transition
- Buy at next-tick `ask1`

## Invalidation and Exit

- Deep bid liquidity is withdrawn
- The best bid falls
- L1 ask liquidity rises sharply
- Microprice turns downward again
- Maximum holding period is reached

## Source of Profit

The temporary disagreement between the best quote and the broader book resolves in the direction of persistent deep bid support.

## Mechanism Tests

- Deep-book information should add explanatory power beyond a simple L1-imbalance baseline
- Rebounds should be stronger when deep bid support persists for longer
- Resistance to aggressive selling should precede the actual rebound

## Main Risks

- Deep displayed bids may represent weak-intent or rapidly cancelable liquidity
- L1 imbalance may predict future prices better than deeper-book imbalance
- Persistent deep bid support may still fail to generate a move large enough to overcome 23 bps

---

# Shared Validation Sequence

Each hypothesis should be evaluated in the following order.

## Stage 1 — Event Availability

- Does the hypothesized state occur often enough to evaluate?
- Is it distributed across stocks and dates rather than concentrated in a few cases?
- Are repeated observations within the same episode deduplicated?

## Stage 2 — Intermediate Path

- Does the proposed cause occur before the trigger?
- Does the expected OFI, depth, and microprice path appear after the trigger?
- Is the future `bid1` path better than that of matched controls?

## Stage 3 — Executability

- Does an opportunity remain after entering at next-tick `ask1`?
- Can observable ask1 depth support the assumed strategy size?
- Does exit at actual `bid1` overcome 23 bps plus execution penalties?

## Stage 4 — Economics

- Is `net_bps_per_attempt > 0`?
- Is the direction stable across dates and stocks?
- Does the structure survive removal or downweighting of the largest winning trades?
- Does performance remain positive under harsher cost and slippage assumptions?

## Stage 5 — Unseen-Data Validation

- Develop the hypothesis and rules on D0
- Freeze the rules and thresholds
- Replay the frozen candidate on D1
- Open D2 only after D1 passes
- Confirm `LCB95(net_bps_per_attempt) > 0` for final acceptance

# Recommended Research Priority

If queue position and order IDs are unavailable, use the following order:

1. H02 — Failed Breakdown
2. H03 — Continuation of a Split Buy Program
3. H08 — Price-Impact Acceleration
4. H01 — Sell-Shock Absorption
5. H04 — Upward Liquidity Vacuum
6. H05 — Pullback Within Persistent Buy Flow
7. H07 — Spread-Shock Normalization
8. H09 — L1-versus-Deep-Book Disagreement
9. H06 — Deep-Book Lead

H06 and H09 should receive lower priority because snapshot data cannot directly establish whether deep displayed liquidity represents durable intent to trade.

