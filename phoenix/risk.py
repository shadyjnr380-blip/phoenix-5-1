import math

def pip_value_usd_per_lot(pair, price, pip):
    """
    Approximate USD-account pip value for USD majors.
    Quote-USD pairs: $10/pip per standard lot.
    USD-base pairs: convert quote-currency pip value through pair price.
    """
    if pair.endswith("USD"):
        return 100000.0*pip
    if pair.startswith("USD"):
        return (100000.0*pip)/price
    raise ValueError("This release sizes only USD-quoted or USD-base major pairs.")

def size_lots(balance, risk_fraction, entry, stop, pair, pip):
    distance_pips=abs(entry-stop)/pip
    if distance_pips <= 0:
        return 0.0, 0.0
    risk_cash=balance*risk_fraction
    pip_value=pip_value_usd_per_lot(pair,entry,pip)
    raw=risk_cash/(distance_pips*pip_value)
    lots=math.floor(raw*100)/100
    return max(0.0,lots), risk_cash
