"""Arus Dua Arah Crypto - live paper crypto bot for predicted-crypto-week-02.

Strategy (winner of an internal tournament of 20+ candidates scored by
annualized MPPM gamma=10 over rolling 7-split windows on hourly Kraken
closes, restricted to the 9 perpetuals actually listed on predicted.gg):
blend momentum. Once per UTC calendar-day split, score each coin by the
average of its 72h, 120h and 168h returns; go long the 2 strongest and
short the 2 weakest perpetuals, equal-weighted to 1.4x gross (0.35x per
leg). Intraday latch: flatten and stay flat for the rest of the split
once the day is up +1.6% or down -0.8% of equity, because MPPM(gamma=10)
punishes variance far more than it rewards open-ended swings.
Long/short keeps the book roughly market-neutral, so the ZEC-style
single-coin concentration that leads the early board is hedged rather
than copied. Flat before the deadline; equity floor latch at 92k.

Paper trading only, on predicted.gg. Every race order is tagged
client_order_id = mf1.<commit8>.<n>. Stdlib only.

Env: CT_API_KEY (required), RACE_COMMIT8 (required), BOT_STATE (path),
BOT_CYCLE_SECONDS (default 600), BOT_DRY_RUN=1 to print signals only.
"""
import json
import math
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg")
KEY = os.environ.get("CT_API_KEY", "")
COMMIT8 = os.environ.get("RACE_COMMIT8", "")
STATE_PATH = os.environ.get("BOT_STATE", "bot-state.json")
CYCLE = int(os.environ.get("BOT_CYCLE_SECONDS", "600"))
DRY = os.environ.get("BOT_DRY_RUN") == "1"

# coin -> (predicted perp symbol, kraken pair, qty_increment)
COINS = {
    "AAVE": ("AAVE-PERP.HYPERLIQUID", "AAVEUSD", 0.01),
    "BTC": ("BTC-PERP.HYPERLIQUID", "XBTUSD", 0.00001),
    "DOGE": ("DOGE-PERP.HYPERLIQUID", "DOGEUSD", 1.0),
    "ETH": ("ETH-PERP.HYPERLIQUID", "ETHUSD", 0.0001),
    "HYPE": ("HYPE-PERP.HYPERLIQUID", "HYPEUSD", 0.01),
    "NEAR": ("NEAR-PERP.HYPERLIQUID", "NEARUSD", 0.1),
    "SOL": ("SOL-PERP.HYPERLIQUID", "SOLUSD", 0.01),
    "XRP": ("XRP-PERP.HYPERLIQUID", "XRPUSD", 1.0),
    "ZEC": ("ZEC-PERP.HYPERLIQUID", "ZECUSD", 0.01),
}
SYMBOL_TO_COIN = {v[0]: k for k, v in COINS.items()}
LOOKBACKS = (72, 120, 168)
TOPK = 2
GROSS = 1.4
LOCK = 0.016
STOP = 0.008
SLICE = 0.18  # max notional per order, fraction of equity (cap is 25%)
EQUITY_FLOOR = 92000.0
DEADLINE = datetime(2027, 1, 4, 21, 54, tzinfo=timezone.utc)


def log(*a):
    print(datetime.now(timezone.utc).isoformat(), *a, flush=True)


def call(method, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(
        API + path, data=data, method=method,
        headers={"Authorization": "Bearer " + KEY,
                 "Content-Type": "application/json",
                 "User-Agent": "predicted-crypto-week-02-starter"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.loads(r.read().decode())
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode())
        except Exception:
            return e.code, {}
    except Exception as e:  # network blip: caller retries next cycle
        log("call error", method, path, repr(e))
        return 0, {}


def kraken_closes(pair):
    url = f"https://api.kraken.com/0/public/OHLC?pair={pair}&interval=60"
    req = urllib.request.Request(url, headers={"User-Agent": "arus-dua-arah-crypto"})
    with urllib.request.urlopen(req, timeout=30) as r:
        j = json.loads(r.read().decode())
    rows = list(j["result"].values())[0]
    return [float(x[4]) for x in rows]


def signals():
    """Return ({coin: signed weight}, {coin: price}) from blend momentum."""
    scores, prices = {}, {}
    for coin, (_, kp, _) in COINS.items():
        closes = kraken_closes(kp)
        prices[coin] = closes[-1]
        scores[coin] = sum(closes[-1] / closes[-1 - lb] - 1.0
                           for lb in LOOKBACKS) / len(LOOKBACKS)
        log("signal", coin, "price", prices[coin],
            "blend_mom_pct", round(scores[coin] * 100, 2))
    ranked = sorted(scores, key=scores.get, reverse=True)
    weights = {}
    for coin in ranked[:TOPK]:
        weights[coin] = GROSS / 2 / TOPK
    for coin in ranked[-TOPK:]:
        weights[coin] = -GROSS / 2 / TOPK
    return weights, prices


def load_state():
    try:
        return json.load(open(STATE_PATH))
    except Exception:
        return {"counter": 0, "split": None, "day_start_equity": None,
                "latched": False, "targets": None}


def save_state(st):
    tmp = STATE_PATH + ".tmp"
    json.dump(st, open(tmp, "w"), indent=1)
    os.replace(tmp, STATE_PATH)


POSITIONS_ATTEMPTS = 5
POSITIONS_BACKOFF = (3, 6, 10, 15)  # seconds between attempts


def positions_notional(prices):
    """{coin: signed USD notional} from /v1/positions, defensively parsed.

    Retries the read a few times within the same cycle: predicted.gg
    intermittently drops GET /v1/positions (IncompleteRead /
    RemoteDisconnected, 2026-12-31 latch flatten stalled for hours),
    and one transient failure should not waste a whole cycle. If every
    attempt fails, returns None and the caller still aborts the cycle
    without orders (guard c30ce233 unchanged).
    """
    status, j = 0, {}
    for attempt in range(1, POSITIONS_ATTEMPTS + 1):
        status, j = call("GET", "/v1/positions")
        if status == 200 and isinstance(j, dict) and isinstance(j.get("items"), list):
            break
        log("positions attempt", attempt, "of", POSITIONS_ATTEMPTS,
            "status", status, json.dumps(j)[:300])
        if attempt < POSITIONS_ATTEMPTS:
            time.sleep(POSITIONS_BACKOFF[attempt - 1])
    else:
        # Unknown positions are NOT flat. Returning {} here made the
        # cycle re-order the full target on top of live positions
        # (2026-12-29 incidents). Signal failure; caller aborts.
        log("positions read failed after", POSITIONS_ATTEMPTS, "attempts")
        return None
    out = {}
    for it in j.get("items", []):
        coin = SYMBOL_TO_COIN.get(it.get("symbol", ""))
        qty = float(it.get("qty", it.get("quantity", 0)) or 0)
        if coin is None or qty == 0:
            continue
        mv = it.get("market_value", it.get("notional"))
        out[coin] = float(mv) if mv not in (None, "", "0") else qty * prices.get(coin, 0.0)
        if qty < 0 and out[coin] > 0:
            out[coin] = -out[coin]
    return out


def place(coin, delta_usd, price, equity, st):
    """Market order(s) moving position by delta_usd, sliced under the cap."""
    if abs(delta_usd) < 500 or price <= 0:
        return
    symbol, _, increment = COINS[coin]
    remaining = delta_usd
    while abs(remaining) >= 500:
        chunk = max(-SLICE * equity, min(SLICE * equity, remaining))
        qty = math.floor(abs(chunk) / price / increment) * increment
        if qty < increment:
            break
        st["counter"] += 1
        body = {"symbol": symbol, "asset_class": "crypto",
                "side": "buy" if chunk > 0 else "sell", "type": "market",
                "qty": f"{qty:.8f}".rstrip("0").rstrip("."),
                "time_in_force": "gtc",
                "client_order_id": f"mf1.{COMMIT8}.{st['counter']}"}
        if DRY:
            log("DRY order", body)
            remaining -= chunk
            continue
        status, j = call("POST", "/v1/orders", body)
        order = j.get("order", j) if isinstance(j, dict) else {}
        log("order", status, symbol, body["side"], body["qty"],
            "filled", order.get("filled_qty"), "status", order.get("status"),
            "avg", order.get("avg_fill_price", order.get("filled_avg_price")),
            json.dumps(j)[:200] if status not in (200, 201, 202) else "")
        if status not in (200, 201, 202):
            break
        remaining -= chunk
        time.sleep(1)


def cycle(st):
    now = datetime.now(timezone.utc)
    status, acct = call("GET", "/v1/account")
    if status != 200:
        log("account status", status)
        return
    equity = float(acct.get("equity", 0))
    key = now.date().isoformat()  # UTC calendar-day split
    if st["split"] != key:
        st.update(split=key, day_start_equity=equity, latched=False, targets=None)
        log("new split", key, "equity", equity)
    day_ret = equity / st["day_start_equity"] - 1.0 if st["day_start_equity"] else 0.0
    log("cycle equity", equity, "day_ret", round(day_ret, 5), "latched", st["latched"])

    minutes_to_deadline = (DEADLINE - now).total_seconds() / 60
    if equity < EQUITY_FLOOR or minutes_to_deadline <= 30:
        st["latched"] = True
        targets = {}
    elif st["latched"]:
        targets = {}
    elif day_ret >= LOCK or day_ret <= -STOP:
        log("latch triggered day_ret", round(day_ret, 5))
        st["latched"] = True
        targets = {}
    elif st["targets"] is None:
        weights, _ = signals()
        st["targets"] = weights
        targets = weights
        log("targets", targets)
    else:
        targets = st["targets"]

    prices = {coin: kraken_closes(kp)[-1] for coin, (_, kp, _) in COINS.items()}
    current = positions_notional(prices)
    if current is None:
        log("positions unknown, aborting cycle without orders")
        save_state(st)
        return
    log("positions", {k: round(v) for k, v in current.items()})
    for coin in COINS:
        want = targets.get(coin, 0.0) * equity
        place(coin, want - current.get(coin, 0.0), prices[coin], equity, st)
    save_state(st)


def main():
    if not KEY or not COMMIT8:
        print("CT_API_KEY and RACE_COMMIT8 are required", file=sys.stderr)
        return 2
    st = load_state()
    log("start commit8", COMMIT8, "state", st)
    while True:
        try:
            cycle(st)
        except Exception as e:
            log("cycle error", repr(e))
        if os.environ.get("BOT_ONCE") == "1":
            break
        time.sleep(CYCLE)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
