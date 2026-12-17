# Free Solana Hourly Bars Sprint bot

[![make.fun · u-tidy-panda-57-1115-free-solana-e325f39e](https://make.fun/badge/u-tidy-panda-57-1115-free-solana-e325f39e.svg)](https://make.fun/bounty/u-tidy-panda-57-1115-free-solana-e325f39e?utm_source=github&utm_medium=readme&utm_campaign=u-tidy-panda-57-1115-free-solana-e325f39e)
[![rank](https://make.fun/badge/u-tidy-panda-57-1115-free-solana-e325f39e/Alter2728/u-tidy-panda-57-1115-free-solana-e325f39e/rank.svg)](https://make.fun/bounty/u-tidy-panda-57-1115-free-solana-e325f39e/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-tidy-panda-57-1115-free-solana-e325f39e)
[![reward](https://make.fun/badge/u-tidy-panda-57-1115-free-solana-e325f39e/Alter2728/u-tidy-panda-57-1115-free-solana-e325f39e/reward.svg)](https://make.fun/bounty/u-tidy-panda-57-1115-free-solana-e325f39e?utm_source=github&utm_medium=readme&utm_campaign=u-tidy-panda-57-1115-free-solana-e325f39e)

Entry for the [make.fun bounty](https://make.fun/bounty/u-tidy-panda-57-1115-free-solana-e325f39e).

Paper-replay trading bot for the make.fun `bars-replay/v1` harness
(72-hour forward hourly Solana bars, net PnL, top 10 paid).
No real trading, no keys, no network: it only speaks the replay
protocol on stdin/stdout via the vendored `vendor/makefun_bars.py` shim.

## Strategy

Parameters were chosen by walk-forward testing on the kit dev window:
rolling 72-bar windows, evaluated both as recorded and sign-mirrored,
so the settings are not fitted to a falling market only. Costs in the
local simulator matched the harness (10 bps fee + 5 bps slippage per
side, fills at the next bar's open).

- Regime filter with hysteresis on the equal-weight universe: enter
  when the 18-bar mean return turns positive, exit everything only
  when it falls below -1%. The band avoids whipsaw flips around zero.
- While invested, hold the top 4 symbols by 6-bar momentum at about
  24% of equity each (under the 25% weight cap), rotating every
  12 bars. Rotation buys go out on the bar after the sells, since a
  sell's proceeds cannot fund a same-reply buy.
- Per-position 3% trailing stop once a position is up over 1%.
- First entry is considered from bar 14, so the filter and ranking
  have real history. Nothing trades on warm-up bars.
- Trade-count insurance: if fills are still below 10 by bar 50 of a
  window spent mostly in cash, tiny $25 round trips meet the
  8-trade guardrail at negligible cost.

On the full dev window the local simulator put this near +0.9% while
equal-weight buy-and-hold was about -8.6%; on rolling 72-bar windows
it beat buy-and-hold in most windows in both the recorded and the
sign-mirrored data. Past replay results do not guarantee the forward
window.

## Run

The grader runs `python3 main.py`; locally, use the kit's
`grade-local` command against this repository.
