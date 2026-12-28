"""Quiet Theta Options: defined-risk long options for predicted-options-all-week-01.

Runs outside the make.fun sandbox, on the entrant's own machine, against
predicted.gg paper option markets. One cycle per invocation (ONCE=1) or a loop.

Sizing is built for MPPM at gamma 10, which taxes variance hard: the bot only
buys long options (max loss is the premium), total premium is capped near 3%
of equity, entries are small tranches, and no order may exceed 25% of equity.
Universe: Deribit BTC_USDC / ETH_USDC options around the clock (public Deribit
ticker for quotes; predicted.gg serves none) plus one US listed SPY/QQQ call
contract in the NYSE regular session, which also puts scoring on the NYSE
trading-day grid. Every race order is tagged mf1.<commit8>.<n> and carries
asset_class "option".

Env: CT_API_KEY, RACE_COMMIT8 required. Optional: BOT_STATE_PATH,
POLL_INTERVAL_SEC, DRY_RUN=1 (print orders, send nothing), ONCE=1.
"""

from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
DERIBIT = "https://www.deribit.com/api/v2/public"
UA = "quiet-theta-options/1.0"
PREMIUM_CAP_FRAC = 0.03     # total premium budget, share of equity
MAX_ORDER_FRAC = 0.25       # venue rule: one order at most 25% of equity
TARGET_FILLS = 14           # stop adding at/above this many option fills
SPREAD_MAX_FRAC = 0.08      # refuse quotes wider than 8% of mid (venue: 10%)
NO_NEW_BUYS_AFTER = "2027-01-04T15:00:00Z"
FLATTEN_AFTER = "2027-01-04T19:00:00Z"
# Deribit expiries at/after 2027-01-08, preferred first: the 29 Jan
# monthly bleeds less theta than the 8 Jan weekly over the race window.
DERIBIT_EXPIRIES = ["29JAN27", "8JAN27"]
# (coin, kind, qty per tranche, strike grid step)
TRANCHES = [("BTC", "C", 0.02, 1000.0), ("BTC", "P", 0.02, 1000.0),
            ("ETH", "C", 0.2, 50.0), ("ETH", "P", 0.2, 50.0)]
US_UNDERLYINGS = ["SPY", "QQQ"]          # rotate if a session attempt refuses
US_EXPIRIES = ["270108", "270115"]       # OCC YYMMDD, at/after 2027-01-08
NYSE_HOLIDAYS = {"2026-12-25", "2027-01-01"}
COMMIT8_RE = re.compile(r"^[0-9a-f]{8}$")


def http_json(url, payload=None, key=""):
    headers = {"Accept": "application/json", "User-Agent": UA}
    data = None
    if payload is not None:
        data = json.dumps(payload).encode()
        headers["Content-Type"] = "application/json"
    if key:
        headers["Authorization"] = "Bearer " + key
    last = None
    for attempt in range(3):
        req = Request(url, data=data, headers=headers,
                      method="POST" if payload is not None else "GET")
        try:
            with urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode())
        except (HTTPError, URLError, ConnectionError, TimeoutError) as exc:
            last = exc
            if isinstance(exc, HTTPError) and exc.code < 500:
                body = exc.read().decode(errors="replace")[:300]
                raise RuntimeError(f"HTTP {exc.code} {url}: {body}") from exc
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f"request failed {url}: {last}")


def spread_ok(bid, ask, max_frac=SPREAD_MAX_FRAC):
    """True when the quote is usable: positive, crossed-free, tight enough.

    Mirrors the venue rule (refused over 10% of mid, $0.10 or less always
    allowed) with a stricter 8% cap of our own.
    """
    if bid is None or ask is None or bid <= 0 or ask < bid:
        return False
    spread = ask - bid
    if spread <= 0.10:
        return True
    mid = (ask + bid) / 2.0
    return mid > 0 and spread / mid <= max_frac


def pick_strike(index_price, kind, step):
    """Near-ATM strike on the listed grid: calls round up, puts round down."""
    units = index_price / step
    whole = int(units)
    if kind == "C" and units > whole:
        whole += 1
    strike = whole * step
    return int(strike) if float(strike).is_integer() else strike


def deribit_symbol(coin, expiry, strike, kind):
    return f"{coin}_USDC-{expiry}-{strike:g}-{kind}"


def occ_symbol(underlying, expiry_yymmdd, kind, strike):
    return f"{underlying}{expiry_yymmdd}{kind}{int(round(strike * 1000)):08d}"


def order_tag(commit8, seq):
    return f"mf1.{commit8}.{seq}"


def premium_fits(spent, estimate, equity, cap_frac=PREMIUM_CAP_FRAC):
    """Premium budget and the 25%-of-equity single-order rule, in one gate."""
    return (estimate <= equity * MAX_ORDER_FRAC
            and spent + estimate <= equity * cap_frac)


def nyse_open(now_utc):
    """True inside the NYSE regular session (9:30-16:00 ET, trading days)."""
    et = now_utc.astimezone(ZoneInfo("America/New_York"))
    if et.weekday() >= 5 or et.strftime("%Y-%m-%d") in NYSE_HOLIDAYS:
        return False
    minutes = et.hour * 60 + et.minute
    return 9 * 60 + 30 <= minutes < 16 * 60


def deribit_index(coin):
    doc = http_json(f"{DERIBIT}/get_index_price?index_name={coin.lower()}_usdc")
    return float(doc["result"]["index_price"])


def deribit_ticker(symbol):
    doc = http_json(f"{DERIBIT}/ticker?instrument_name={quote(symbol)}")
    result = doc.get("result") or {}
    return result.get("best_bid_price"), result.get("best_ask_price")


def us_spot(symbol):
    """Last regular-market price from Yahoo's public chart endpoint."""
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
           "?interval=1d&range=5d")
    doc = http_json(url)
    meta = doc["chart"]["result"][0]["meta"]
    return float(meta["regularMarketPrice"])


class Bot:
    def __init__(self):
        self.key = os.environ.get("CT_API_KEY", "").strip()
        self.commit8 = os.environ.get("RACE_COMMIT8", "").strip().lower()
        self.dry = os.environ.get("DRY_RUN", "") == "1"
        if not self.key and not self.dry:
            raise RuntimeError("CT_API_KEY is required")
        if not COMMIT8_RE.match(self.commit8):
            raise RuntimeError("RACE_COMMIT8 must be 8 hex chars of the submitted commit")
        self.state_path = Path(os.environ.get(
            "BOT_STATE_PATH", str(Path.home() / ".quiet-theta-options-state.json")))
        self.state = self._load()

    def _load(self):
        try:
            return json.loads(self.state_path.read_text())
        except (OSError, ValueError):
            return {"seq": int(time.time()), "tranche_idx": 0,
                    "premium_spent": 0.0, "us_filled": False,
                    "us_attempts": 0, "us_last_attempt_day": ""}

    def _save(self):
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state))
        tmp.replace(self.state_path)

    def send(self, order):
        self.state["seq"] += 1
        self._save()  # persist seq before sending: never reuse a client_order_id
        order["client_order_id"] = order_tag(self.commit8, self.state["seq"])
        order.setdefault("asset_class", "option")
        order.setdefault("type", "market")
        order.setdefault("time_in_force", "day")
        if self.dry:
            print("DRY", json.dumps(order))
            return {"order": {"status": "dry-run", "filled_qty": "0"}}
        result = http_json(API + "/v1/orders", payload=order, key=self.key)
        placed = result.get("order") or {}
        print(f"order {order['client_order_id']} {order['side']} "
              f"{order['symbol']} qty={order.get('qty')} -> "
              f"{placed.get('status')} filled={placed.get('filled_qty')}",
              flush=True)
        return result

    def instrument_ok(self, symbol):
        if self.dry and not self.key:
            return True
        try:
            doc = http_json(f"{API}/v1/instruments/{quote(symbol, safe='')}",
                            key=self.key)
        except RuntimeError as exc:
            print(f"{symbol}: instrument lookup failed ({exc})")
            return False
        return bool(doc.get("tradable")) and not doc.get("close_only")

    def deribit_tranche(self, equity, spent):
        coin, kind, qty, step = TRANCHES[self.state["tranche_idx"] % len(TRANCHES)]
        index = deribit_index(coin)
        strike = pick_strike(index, kind, step)
        for expiry in DERIBIT_EXPIRIES:
            symbol = deribit_symbol(coin, expiry, strike, kind)
            try:
                bid, ask = deribit_ticker(symbol)
            except Exception as exc:
                print(f"{symbol}: no Deribit ticker ({exc})")
                continue
            if not spread_ok(bid, ask):
                print(f"{symbol}: spread gate bid={bid} ask={ask}, skipped")
                continue
            estimate = ask * qty  # multiplier 1, premium in USD
            if not premium_fits(spent, estimate, equity):
                print(f"{symbol}: premium ${estimate:.0f} over budget "
                      f"(spent ${spent:.0f} of ${equity * PREMIUM_CAP_FRAC:.0f})")
                return False
            if not self.instrument_ok(symbol):
                print(f"{symbol}: not tradable on predicted.gg, next expiry")
                continue
            print(f"{symbol}: index={index:.0f} bid={bid} ask={ask} "
                  f"premium~${estimate:.0f}")
            result = self.send({"symbol": symbol, "side": "buy",
                                "qty": f"{qty:g}", "position_effect": "open"})
            placed = result.get("order") or {}
            if self.dry or float(placed.get("filled_qty") or 0) > 0:
                self.state["tranche_idx"] += 1
                self.state["premium_spent"] = spent + estimate
                self._save()
                return True
            print(f"{symbol}: not filled ({placed.get('status')}), retry later")
            return False
        return False

    def us_listed_attempt(self, equity, spent, now_utc):
        et_day = now_utc.astimezone(ZoneInfo("America/New_York")).strftime("%Y-%m-%d")
        if self.state.get("us_last_attempt_day") == et_day and not self.dry:
            return False  # one attempt per session; retry next session
        underlying = US_UNDERLYINGS[self.state.get("us_attempts", 0)
                                    % len(US_UNDERLYINGS)]
        spot = us_spot(underlying)
        # No free US option quotes: reserve a rough ATM premium estimate
        # (~2% of spot for one contract) against the budget, then market buy.
        reserve = 0.02 * spot * 100
        if not premium_fits(spent, reserve, equity, cap_frac=0.04):
            print(f"{underlying}: US reserve ${reserve:.0f} over budget")
            return False
        strike = round(spot)
        for expiry in US_EXPIRIES:
            for offset in (0, 5, -5, 1, -1):
                symbol = occ_symbol(underlying, expiry, "C", strike + offset)
                if not self.instrument_ok(symbol):
                    continue
                print(f"{symbol}: spot={spot:.2f} reserve~${reserve:.0f}")
                self.state["us_last_attempt_day"] = et_day
                self.state["us_attempts"] = self.state.get("us_attempts", 0) + 1
                self._save()  # record the attempt before sending
                try:
                    result = self.send({"symbol": symbol, "side": "buy",
                                        "qty": "1", "position_effect": "open"})
                except RuntimeError as exc:
                    print(f"{symbol}: refused ({exc}); retry next session")
                    return True
                placed = result.get("order") or {}
                if self.dry or float(placed.get("filled_qty") or 0) > 0:
                    self.state["us_filled"] = True
                    self.state["premium_spent"] = spent + reserve
                    self._save()
                else:
                    print(f"{symbol}: not filled ({placed.get('status')}); "
                          "retry next session")
                return True
        print(f"{underlying}: no tradable OCC symbol found near spot {spot:.2f}")
        return False

    def sell_position(self, pos, now_utc):
        symbol = pos["symbol"]
        qty = str(pos.get("qty") or "0")
        if float(qty) <= 0:
            return False
        if "_USDC-" in symbol:  # Deribit: quote-check before selling
            try:
                bid, ask = deribit_ticker(symbol)
            except Exception as exc:
                print(f"{symbol}: no ticker for sell ({exc})")
                return False
            if not spread_ok(bid, ask):
                print(f"{symbol}: sell spread gate bid={bid} ask={ask}")
                return False
        elif not nyse_open(now_utc):
            print(f"{symbol}: US listed, session closed, sell deferred")
            return False
        self.send({"symbol": symbol, "side": "sell", "qty": qty,
                   "position_effect": "close"})
        return True

    def cycle(self):
        now_utc = datetime.now(timezone.utc)
        now = now_utc.strftime("%Y-%m-%dT%H:%M:%SZ")
        if self.dry and not self.key:
            equity, positions, fills = 100000.0, [], 0
        else:
            account = http_json(API + "/v1/account", key=self.key)
            equity = float(account.get("equity") or 0)
            if equity <= 0:
                raise RuntimeError("equity unavailable")
            positions = [p for p in http_json(
                API + "/v1/positions", key=self.key).get("items", [])
                if p.get("asset_class") == "option"
                and float(p.get("qty") or 0) > 0]
            orders = http_json(API + "/v1/orders?status=all&limit=100",
                               key=self.key).get("items", [])
            fills = sum(1 for o in orders
                        if o.get("asset_class") == "option"
                        and float(o.get("filled_qty") or 0) > 0
                        and str(o.get("client_order_id", "")).startswith("mf1."))
            if any("_USDC-" not in p["symbol"] for p in positions):
                self.state["us_filled"] = True
        cost_basis = sum(float(p.get("cost_basis") or 0) for p in positions)
        spent = max(float(self.state.get("premium_spent", 0.0)), cost_basis)
        print(f"{now} equity=${equity:.0f} option_fills={fills} "
              f"positions={len(positions)} premium_spent~${spent:.0f} "
              f"nyse_open={nyse_open(now_utc)}")

        # Take profit: a long option marked at twice its average cost is sold.
        for pos in positions:
            avg = float(pos.get("avg_cost") or 0)
            mark = float(pos.get("mark_price") or 0)
            if avg > 0 and mark >= 2 * avg and now < FLATTEN_AFTER:
                print(f"{pos['symbol']}: take-profit mark={mark} avg={avg}")
                self.sell_position(pos, now_utc)

        if now >= FLATTEN_AFTER:
            for pos in positions:
                self.sell_position(pos, now_utc)
            self._save()
            return

        if now >= NO_NEW_BUYS_AFTER:
            print("no new buys after cutoff")
            self._save()
            return
        if fills >= TARGET_FILLS:
            print(f"fill target reached ({fills} >= {TARGET_FILLS})")
            self._save()
            return
        if spent >= equity * PREMIUM_CAP_FRAC:
            print("premium budget spent")
            self._save()
            return

        # US listed fill first when the session is open (NYSE-grid scoring),
        # otherwise one Deribit tranche per cycle.
        if not self.state.get("us_filled") and nyse_open(now_utc):
            if self.us_listed_attempt(equity, spent, now_utc):
                self._save()
                return
        self.deribit_tranche(equity, spent)
        self._save()


def main():
    bot = Bot()
    poll = max(60, int(os.environ.get("POLL_INTERVAL_SEC", "3600")))
    while True:
        try:
            bot.cycle()
        except Exception as exc:  # keep the loop alive across API hiccups
            print(f"cycle error: {exc}", file=sys.stderr, flush=True)
        if os.environ.get("ONCE", "") == "1":
            return 0
        time.sleep(poll)


if __name__ == "__main__":
    raise SystemExit(main())
