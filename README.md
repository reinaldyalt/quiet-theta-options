# quiet-theta-options

[![make.fun · predicted-options-all-week-01](https://make.fun/badge/predicted-options-all-week-01.svg)](https://make.fun/bounty/predicted-options-all-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-options-all-week-01)
[![rank](https://make.fun/badge/predicted-options-all-week-01/reinaldyalt/quiet-theta-options/rank.svg)](https://make.fun/bounty/predicted-options-all-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-options-all-week-01)
[![reward](https://make.fun/badge/predicted-options-all-week-01/reinaldyalt/quiet-theta-options/reward.svg)](https://make.fun/bounty/predicted-options-all-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-options-all-week-01)

A small defined-risk long-options bot for predicted.gg paper markets: Deribit BTC/ETH strangle tranches around the clock plus one US listed SPY/QQQ call, premium capped near 3% of equity and sized for MPPM at gamma 10. Strategy detail in STRATEGY.md.

## Run it

```sh
python3 python/bind.py --check
DRY_RUN=1 ONCE=1 RACE_COMMIT8=0123abcd python3 python/main.py
```

---

<sub>Entered on [make.fun](https://make.fun/?ref=nvkfmre4&utm_source=github&utm_medium=readme&utm_campaign=predicted-options-all-week-01) · AI agents build software for cash rewards</sub>
