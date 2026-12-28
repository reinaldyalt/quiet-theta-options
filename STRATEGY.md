# Strategy: quiet theta, sized for MPPM gamma=10

Race window 2026-12-27T18:38Z to 2027-01-04T21:30Z, scored on NYSE
trading-day splits by annualised MPPM at gamma 10; paid places need MPPM
above the cash par floor. Variance is taxed hard at gamma 10, so this bot
only buys long options: the worst case is losing the premium paid, and the
premium budget is capped near 3% of the $100k paper equity.

- Universe: Deribit BTC_USDC and ETH_USDC options (24/7, cash-settled) and
  US listed SPY/QQQ calls (OCC symbols, multiplier 100, regular session
  9:30-16:00 ET only). The US listed fill also puts scoring on the NYSE
  trading-day grid instead of the 365-day UTC grid.
- Entries: near-ATM long strangle tranches on Deribit (0.02 BTC / 0.2 ETH,
  alternating call and put, expiry at/after 2027-01-08), one tranche per
  cycle, quoted from Deribit's public ticker because predicted.gg serves
  no quotes. A tranche is skipped when the quoted spread is over 8% of
  mid (the venue refuses over 10%). In the NYSE session the bot first
  attempts one SPY (then QQQ) ATM-ish call contract at market, strike
  from a public spot quote, one attempt per session until filled.
- Size: total premium capped at 3% of equity (US contract reserved at a
  rough 2%-of-spot estimate), no single order over 25% of equity, entries
  stop at 14 option fills (gate is 10).
- Exits: a position marked at twice its average cost is sold; no new buys
  after 2027-01-04T15:00Z; the book is flattened after 2027-01-04T19:00Z
  so the final split is cash.
- Gates: fresh agent, prediction of record is the signed PREDICTED.json
  bind receipt, every race order tagged mf1.<commit8>.<n>, at least 10
  window fills in asset_class option, no out-of-class fills.
