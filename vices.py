import random
import time

ITEMS = {
    "neon_dust": {"kind": "drug", "price": 600, "label": "Neon Dust", "emoji": "✨",
                  "effect": "luck", "power": 0.12, "mins": 30, "addict": 12, "strain": 35,
                  "blurb": "+12% success on /crime and /rob for 30m"},
    "lucky_pills": {"kind": "drug", "price": 900, "label": "Lucky Pills", "emoji": "💊",
                    "effect": "earn", "power": 0.30, "mins": 30, "addict": 15, "strain": 40,
                    "blurb": "+30% from /work, /crime and gathering for 30m"},
    "rush_gum": {"kind": "drug", "price": 450, "label": "Rush Gum", "emoji": "🫧",
                 "effect": "cd", "power": 0.30, "mins": 45, "addict": 8, "strain": 25,
                 "blurb": "work, crime, beg and gather cooldowns 30% shorter for 45m"},
    "beer": {"kind": "alcohol", "price": 120, "label": "Cheap Beer", "emoji": "🍺",
             "effect": "beg", "power": 0.50, "mins": 20, "addict": 3, "strain": 10, "drunk": 1,
             "blurb": "+50% from /beg for 20m, a bit tipsy"},
    "whiskey": {"kind": "alcohol", "price": 350, "label": "Whiskey", "emoji": "🥃",
                "effect": "earn", "power": 0.15, "mins": 30, "addict": 5, "strain": 18, "drunk": 2,
                "blurb": "+15% earnings for 30m, pretty drunk"},
    "cigarette": {"kind": "smoke", "price": 80, "label": "Cigarette", "emoji": "🚬",
                  "effect": "cd", "power": 0.10, "mins": 20, "addict": 4, "strain": 6,
                  "blurb": "cooldowns 10% shorter for 20m"},
    "vape": {"kind": "vape", "price": 250, "label": "Vape", "emoji": "💨",
             "effect": "cd", "power": 0.15, "mins": 30, "addict": 3, "strain": 5,
             "blurb": "cooldowns 15% shorter for 30m"},
}
KIND_WAIT = {"drug": 600, "alcohol": 180, "smoke": 120, "vape": 120}
KIND_LABEL = {"drug": "drugs", "alcohol": "alcohol", "smoke": "smoking", "vape": "vaping"}

ADDICT_DECAY_PER_HOUR = 2.0
WITHDRAWAL_AFTER = 7200
STRAIN_DECAY_PER_MIN = 1.5
DRUNK_DECAY_SECS = 1200
DRUNK_MAX = 4
DRUNK_LUCK_HIT = 0.05
RISK_FROM = 75
DEATH_SECS = 1800
DEATH_TAKE = 0.10
DEATH_TAKE_CAP = 50_000
REVIVE_COST = 750
REVIVE_WAIT = 1800
CRISIS_CHANCE = 0.004
CRISIS_WAIT = 7 * 86400
CRISIS_MIN_WORTH = 5000

CAPS = {"luck": (-0.20, 0.20), "earn": (0.5, 1.5), "beg": (0.5, 2.0), "cd": (0.6, 1.5)}

CRISES = [
    {"key": "sports_car", "title": "bought a sports car", "take": 0.08, "take_cap": 25_000,
     "effect": "earn", "power": 0.10, "hours": 3,
     "text": "you panic-bought a red sports car. feels great though, +10% earnings for 3h"},
    {"key": "quit_job", "title": "quit your job", "take": 0, "take_cap": 0,
     "effect": "earn", "power": -0.50, "hours": 3,
     "text": "you rage-quit to \"find yourself\". earnings are halved for 3h"},
    {"key": "new_hobby", "title": "picked up a new hobby", "take": 0.03, "take_cap": 8_000,
     "effect": "cd", "power": -0.25, "hours": 3,
     "text": "you bought a whole drum kit. cooldowns are 25% longer for 3h while you practice"},
    {"key": "tattoo", "title": "got a giant tattoo", "take": 0.04, "take_cap": 10_000,
     "effect": "luck", "power": 0.05, "hours": 3,
     "text": "you got a huge back tattoo. you feel lucky, +5% success for 3h"},
]


def get(a):
    v = a.get("vices")
    if not isinstance(v, dict):
        v = {}
        a["vices"] = v
    v.setdefault("addict", 0.0)
    v.setdefault("addict_t", 0)
    v.setdefault("strain", 0.0)
    v.setdefault("strain_t", 0)
    v.setdefault("drunk", 0)
    v.setdefault("drunk_t", 0)
    v.setdefault("effects", [])
    v.setdefault("last", {})
    v.setdefault("last_use", 0)
    v.setdefault("inv", {})
    v.setdefault("dead_until", 0)
    v.setdefault("cause", "")
    v.setdefault("crisis_t", 0)
    v.setdefault("deaths", 0)
    v.setdefault("last_revive", 0)
    return v


def tick(a, now=None):
    now = now or time.time()
    v = get(a)
    if v["addict_t"]:
        v["addict"] = max(0.0, v["addict"] - (now - v["addict_t"]) / 3600 * ADDICT_DECAY_PER_HOUR)
    v["addict_t"] = now
    if v["strain_t"]:
        v["strain"] = max(0.0, v["strain"] - (now - v["strain_t"]) / 60 * STRAIN_DECAY_PER_MIN)
    v["strain_t"] = now
    if v["drunk"] and v["drunk_t"]:
        sober = int((now - v["drunk_t"]) // DRUNK_DECAY_SECS)
        if sober:
            v["drunk"] = max(0, v["drunk"] - sober)
            v["drunk_t"] += sober * DRUNK_DECAY_SECS
    v["effects"] = [e for e in v["effects"] if e.get("until", 0) > now]
    if v["dead_until"] and v["dead_until"] <= now:
        v["dead_until"] = 0
        v["cause"] = ""
    return v


def peek(a, now=None):
    v = a.get("vices")
    if not isinstance(v, dict):
        return None
    return v


def is_dead(a, now=None):
    v = peek(a)
    return bool(v and v.get("dead_until", 0) > (now or time.time()))


def dead_left(a, now=None):
    v = peek(a)
    return max(0, int((v or {}).get("dead_until", 0) - (now or time.time())))


def withdrawal(v, now):
    if v["addict"] < 40 or now - v.get("last_use", 0) < WITHDRAWAL_AFTER:
        return 0.0
    return 0.20 if v["addict"] >= 70 else 0.10


def mods(a, now=None):
    now = now or time.time()
    out = {"luck": 0.0, "earn": 1.0, "beg": 1.0, "cd": 1.0, "notes": []}
    v = peek(a)
    if not v:
        return out
    for e in v.get("effects", []):
        if e.get("until", 0) <= now:
            continue
        p = e.get("power", 0)
        if e["effect"] == "luck":
            out["luck"] += p
        elif e["effect"] == "earn":
            out["earn"] += p
            out["beg"] += p
        elif e["effect"] == "beg":
            out["beg"] += p
        elif e["effect"] == "cd":
            out["cd"] -= p
        out["notes"].append(e.get("label", e["effect"]))
    drunk = v.get("drunk", 0)
    if drunk and v.get("drunk_t"):
        drunk = max(0, drunk - int((now - v["drunk_t"]) // DRUNK_DECAY_SECS))
    if drunk:
        out["luck"] -= DRUNK_LUCK_HIT * drunk
        out["notes"].append(f"drunk x{drunk}")
    addict = v.get("addict", 0)
    if v.get("addict_t"):
        addict = max(0.0, addict - (now - v["addict_t"]) / 3600 * ADDICT_DECAY_PER_HOUR)
    w = withdrawal({"addict": addict, "last_use": v.get("last_use", 0)}, now)
    if w:
        out["earn"] -= w
        out["beg"] -= w
        out["notes"].append(f"withdrawal -{int(w * 100)}%")
    for k, (lo, hi) in CAPS.items():
        out[k] = min(hi, max(lo, out[k]))
    return out


def risk(strain):
    if strain >= 100:
        return min(0.75, 0.25 + (strain - 100) / 100)
    if strain >= RISK_FROM:
        return (strain - RISK_FROM) / 250
    return 0.0


def preview(a, item, now=None):
    now = now or time.time()
    v = tick(a, now)
    it = ITEMS[item]
    return risk(v["strain"] + it["strain"])


def check_use(a, item, now=None):
    now = now or time.time()
    v = tick(a, now)
    if v["dead_until"] > now:
        return "you're dead, you can't use anything right now"
    if v["inv"].get(item, 0) <= 0:
        return f"you don't have any {ITEMS[item]['label']}, get some with `/vice buy`"
    kind = ITEMS[item]["kind"]
    left = v["last"].get(kind, 0) + KIND_WAIT[kind] - now
    if left > 0:
        return f"slow down, you can use {KIND_LABEL[kind]} again in {int(left // 60) + 1}m"
    return None


def use(a, item, now=None, roll=None):
    now = now or time.time()
    err = check_use(a, item, now)
    if err:
        return {"error": err}
    v = get(a)
    it = ITEMS[item]
    v["inv"][item] -= 1
    if v["inv"][item] <= 0:
        v["inv"].pop(item)
    v["last"][it["kind"]] = now
    v["last_use"] = now
    v["addict"] = min(100.0, v["addict"] + it["addict"])
    v["strain"] = v["strain"] + it["strain"]
    if it.get("drunk"):
        v["drunk"] = min(DRUNK_MAX, v["drunk"] + it["drunk"])
        v["drunk_t"] = now
    v["effects"] = [e for e in v["effects"] if e.get("src") != item]
    v["effects"].append({"src": item, "label": it["label"], "effect": it["effect"], "power": it["power"],
                         "until": now + it["mins"] * 60})
    p = risk(v["strain"])
    roll = random.random() if roll is None else roll
    out = {"item": item, "risk": p}
    if p and roll < p:
        out["overdose"] = True
        out["lost"] = kill(a, "overdose", now)
    return out


def kill(a, cause, now=None):
    now = now or time.time()
    v = get(a)
    lost = min(int(max(0, a.get("bal", 0)) * DEATH_TAKE), DEATH_TAKE_CAP)
    a["bal"] = max(0, a.get("bal", 0) - lost)
    v["dead_until"] = now + DEATH_SECS
    v["cause"] = cause
    v["deaths"] += 1
    v["effects"] = []
    v["strain"] = 0.0
    v["drunk"] = 0
    return lost


def revive(a, now=None):
    now = now or time.time()
    v = get(a)
    if v["dead_until"] <= now:
        return False
    v["dead_until"] = 0
    v["cause"] = ""
    v["strain"] = 0.0
    return True


def buy(a, item, qty):
    it = ITEMS[item]
    cost = it["price"] * qty
    if qty < 1 or qty > 20:
        return "you can buy 1 to 20 at a time"
    if a.get("bal", 0) < cost:
        return f"that's {cost:,} chips and you don't have that much in your wallet"
    v = get(a)
    a["bal"] -= cost
    v["inv"][item] = v["inv"].get(item, 0) + qty
    return None


def maybe_crisis(a, now=None, roll=None, pick=None):
    now = now or time.time()
    v = get(a)
    if v["dead_until"] > now or now - v["crisis_t"] < CRISIS_WAIT:
        return None
    if a.get("bal", 0) + a.get("bank", 0) < CRISIS_MIN_WORTH and not a.get("rebirths"):
        return None
    roll = random.random() if roll is None else roll
    if roll >= CRISIS_CHANCE:
        return None
    c = pick or random.choice(CRISES)
    take = min(int(max(0, a.get("bal", 0)) * c["take"]), c["take_cap"])
    a["bal"] = max(0, a.get("bal", 0) - take)
    v["crisis_t"] = now
    v["effects"] = [e for e in v["effects"] if e.get("src") != "crisis"]
    v["effects"].append({"src": "crisis", "label": "midlife crisis", "effect": c["effect"], "power": c["power"],
                         "until": now + c["hours"] * 3600})
    return {"crisis": c, "take": take}
