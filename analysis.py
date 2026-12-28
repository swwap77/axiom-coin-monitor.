import os

def env(k, d): return float(os.getenv(k, d))

def analyze(m, rug, creator_count=1, name_count=1):
    """Return (status, score, reasons, flags). None means unknown, never zero."""
    reasons, flags, fatal = [], [], []
    mcap, liq, vol = m.get("mcap"), m.get("liq"), m.get("vol24")
    score = 30
    for val, key, floor, label in ((mcap, "MIN_MCAP", 30000, "Market cap"),
                                   (liq, "MIN_LIQ", 10000, "Liquidity"),
                                   (vol, "MIN_VOL", 20000, "24h volume")):
        if val is None:
            flags.append(f"{label} not available")
        elif val >= env(key, floor):
            score += 12; reasons.append(f"{label} ${val:,.0f}")
    buys, sells, ch1 = m.get("buys"), m.get("sells"), m.get("ch1")
    if buys is not None and sells is not None:
        if buys >= 30 and sells == 0: fatal.append("Many buys, zero sells (possible honeypot)")
        elif buys > sells * 1.3 and buys >= 50: score += 8; reasons.append(f"1h buys/sells {buys}/{sells}")
    if ch1 is not None:
        if ch1 <= -60: fatal.append(f"Price down {abs(ch1):.0f}% in 1h")
        elif ch1 > 300: flags.append(f"Extreme 1h pump (+{ch1:.0f}%)")
    if liq and vol and vol / liq > 30: score -= 15; flags.append("Volume over 30x liquidity (possible wash trading)")
    if liq and mcap and liq / mcap < .03: score -= 15; flags.append("Liquidity under 3% of market cap")
    if m.get("socials"): score += 6; reasons.append("Social links listed (not verified)")
    else: flags.append("No social links listed")
    if creator_count > 3: score -= 25; flags.append(f"Creator launched {creator_count} coins seen by this bot")
    if name_count > 1: score -= 10; flags.append(f"Same symbol used by {name_count} detected coins")
    if rug is None:
        flags.append("SAFETY NOT CHECKED (RugCheck unavailable)")
    else:
        if rug.get("rugged"): fatal.append("RugCheck marks it rugged")
        if rug.get("mintAuthority"): fatal.append("Mint authority still active")
        if rug.get("freezeAuthority"): fatal.append("Freeze authority still active")
        for r in rug.get("risks") or []:
            (fatal if r.get("level") == "danger" else flags).append(f"RugCheck: {r.get('name')}")
    score = max(0, min(100, score))
    # A candidate needs real traction: known mcap and volume above the floors.
    traction = (mcap or 0) >= env("MIN_MCAP", 30000) and (vol or 0) >= env("MIN_VOL", 20000) \
        and (liq is None and m.get("dex") == "pumpfun" or (liq or 0) >= env("MIN_LIQ", 10000))
    if fatal: status = "rejected"
    elif traction and score >= env("MIN_SCORE", 60): status = "unverified" if rug is None else "important"
    else: status = "tracking"
    return status, score, reasons, fatal + flags
