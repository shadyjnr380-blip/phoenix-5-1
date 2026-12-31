import math

def pip_value_usd_per_lot(pair, price, pip):
    if not isinstance(pair, str) or not pair:
        raise ValueError("Invalid currency pair.")
    if not math.isfinite(float(price)) or float(price) <= 0:
        raise ValueError("Invalid price.")
    if not math.isfinite(float(pip)) or float(pip) <= 0:
        raise ValueError("Invalid pip size.")
    price, pip = float(price), float(pip)
    if pair.endswith("USD"):
        return 100000.0 * pip
    if pair.startswith("USD"):
        return 100000.0 * pip / price
    raise ValueError("Unsupported currency pair.")

def size_lots(balance, risk_fraction, entry, stop, pair, pip):
    values = (balance, risk_fraction, entry, stop, pip)
    if not all(math.isfinite(float(v)) for v in values):
        raise ValueError("Risk inputs must be finite.")
    balance, risk_fraction, entry, stop, pip = map(float, values)
    if balance <= 0 or not 0 < risk_fraction <= 1:
        raise ValueError("Invalid balance or risk fraction.")
    if entry <= 0 or stop <= 0 or pip <= 0:
        raise ValueError("Entry, stop and pip must be positive.")
    distance = abs(entry - stop) / pip
    if distance == 0:
        return 0.0, 0.0
    risk_cash = balance * risk_fraction
    pip_value = pip_value_usd_per_lot(pair, entry, pip)
    raw = risk_cash / (distance * pip_value)
    lots = math.floor(raw * 100) / 100
    return max(0.0, lots), risk_cash
