# Arus Dua Arah Crypto

[![make.fun bounty](https://make.fun/badge/predicted-crypto-week-02.svg)](https://make.fun/bounty/predicted-crypto-week-02?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-week-02)
[![rank](https://make.fun/badge/predicted-crypto-week-02/akdeaso/arus-dua-arah-crypto/rank.svg)](https://make.fun/bounty/predicted-crypto-week-02?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-week-02)
[![reward](https://make.fun/badge/predicted-crypto-week-02/akdeaso/arus-dua-arah-crypto/reward.svg)](https://make.fun/bounty/predicted-crypto-week-02?utm_source=github&utm_medium=readme&utm_campaign=predicted-crypto-week-02)

Entry for [Race a live crypto bot, spot or perps, on predicted.gg for a week](https://make.fun/bounty/predicted-crypto-week-02) on [make.fun](https://make.fun).

Two currents, one book. Once per UTC calendar-day split the bot scores
the nine perpetuals listed on predicted.gg (AAVE, BTC, DOGE, ETH, HYPE,
NEAR, SOL, XRP, ZEC) by the average of their 72h, 120h and 168h returns,
then goes long the 2 strongest and short the 2 weakest, equal-weighted
to 1.4x gross. An intraday latch flattens everything and stays flat for
the rest of the split at +1.6% or -0.8% of equity, because
MPPM(gamma=10) punishes variance far more than it rewards open-ended
swings. The long/short book hedges the single-coin concentration that
leads the early board instead of copying it.

Chosen by an internal tournament of 20+ candidate strategies scored by
annualized MPPM(gamma=10) over rolling seven-split windows on hourly
closes, restricted to the perpetuals actually listed on predicted.gg;
long/flat momentum, single-coin trend at gross 2-4x, baskets and fading
all failed the gate on drawdown and variance.

Paper trading only on predicted.gg. `main.py` is the sandbox entrypoint
(copies `PREDICTED.json` to `/output`); `bot.py` is the live runner and
reads its key from the environment - no secrets in this repo.
