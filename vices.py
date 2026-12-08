import random
import time

import life

ITEMS = {
    "frost": {"kind": "drug", "habit": "drug", "price": 600, "label": "Blue Static", "emoji": "❄️",
              "effect": "luck", "power": 0.12, "mins": 30, "addict": 12, "strain": 35,
              "blurb": "+12% on /crime and /rob for 30m. you'll feel invincible. you aren't"},
    "overdrive": {"kind": "drug", "habit": "drug", "price": 900, "label": "Grindset Pills", "emoji": "💊",
                  "effect": "earn", "power": 0.30, "mins": 30, "addict": 15, "strain": 40,
                  "blurb": "+30% from /work, /crime and gathering for 30m. sleep is for the poor"},
    "jitter": {"kind": "drug", "habit": "drug", "price": 450, "label": "Twitch Gum", "emoji": "⚡",
               "effect": "cd", "power": 0.30, "mins": 45, "addict": 8, "strain": 25,
               "blurb": "cooldowns 30% shorter for 45m. you can hear colors"},
    "lager": {"kind": "alcohol", "habit": "alcohol", "price": 120, "label": "Gas Station Lager", "emoji": "🍺",
              "effect": "beg", "power": 0.50, "mins": 20, "addict": 3, "strain": 10, "drunk": 1, "liver": 2,
              "blurb": "+50% from /beg for 20m. liquid confidence, mostly liquid"},
    "whiskey": {"kind": "alcohol", "habit": "alcohol", "price": 350, "label": "Bottom-Shelf Whiskey", "emoji": "🥃",
                "effect": "earn", "power": 0.15, "mins": 30, "addict": 5, "strain": 18, "drunk": 2, "liver": 5,
                "blurb": "+15% earnings for 30m. tastes like a tire fire"},
    "cigarette": {"kind": "smoke", "habit": "nicotine", "price": 80, "label": "Loosie", "emoji": "🚬",
                  "effect": "cd", "power": 0.10, "mins": 20, "addict": 5, "strain": 6, "lungs": 3,
                  "blurb": "cooldowns 10% shorter for 20m. bummed off a guy outside the gas station"},
    "vape": {"kind": "vape", "habit": "nicotine", "price": 250, "label": "Blue Razz Vape", "emoji": "💨",
             "effect": "cd", "power": 0.15, "mins": 30, "addict": 4, "strain": 5, "lungs": 1.5,
             "blurb": "cooldowns 15% shorter for 30m. smells like a candy factory exploded"},
}
OLD_KEYS = {"neon_dust": "frost", "lucky_pills": "overdrive", "rush_gum": "jitter", "beer": "lager"}
OLD_LABELS = {"cheap_lager": "lager", "static": "frost", "pills": "overdrive", "gum": "jitter", "loosie": "cigarette",
              "smoke": "cigarette", "cig": "cigarette", "booze": "whiskey", "beer": "lager"}
KIND_WAIT = {"drug": 600, "alcohol": 180, "smoke": 120, "vape": 120}
KIND_LABEL = {"drug": "the hard stuff", "alcohol": "the bottle", "smoke": "a smoke", "vape": "the vape"}
HABITS = {"drug": "drugs", "alcohol": "alcohol", "nicotine": "nicotine"}

ADDICT_DECAY_PER_HOUR = 2.0
WITHDRAWAL_AFTER = 7200
WITHDRAWAL = {
    "drug": {"stat": "earn", "mild": 0.10, "bad": 0.20, "label": "the comedown"},
    "alcohol": {"stat": "luck", "mild": 0.04, "bad": 0.08, "label": "the shakes"},
    "nicotine": {"stat": "cd", "mild": 0.10, "bad": 0.20, "label": "nic fit"},
}
STRAIN_DECAY_PER_MIN = 1.5
DRUNK_DECAY_SECS = 1200
DRUNK_MAX = 4
DRUNK_LUCK_HIT = 0.05
HANGOVER_FROM = 3
HANGOVER_SECS = 3600
ORGAN_HEAL_PER_HOUR = 1.5
RISK_FROM = 75
DEATH_SECS = 1800
DEATH_TAKE = 0.10
DEATH_TAKE_CAP = 50_000
REVIVE_COST = 750
REVIVE_WAIT = 1800
CRASH_FROM = 3
CRASH_CHANCE = 0.08
BURNOUT_WINDOW = 3 * 3600
BURNOUT_AT = 12
BURNOUT_SECS = 3600
REHAB_SECS = 2 * 3600
REHAB_WAIT = 6 * 3600
REHAB_MIN = 1000
REHAB_PCT = 0.05
REHAB_CAP = 25_000
CRISIS_CHANCE = 0.004
CRISIS_WAIT = 7 * 86400
CRISIS_MIN_WORTH = 5000

CAPS = {"luck": (-0.25, 0.20), "earn": (0.4, 1.5), "beg": (0.4, 2.0), "cd": (0.6, 1.6)}

CRISES = [
    {"key": "sports_car", "title": "bought a sports car", "take": 0.08, "take_cap": 25_000,
     "effect": "earn", "power": 0.10, "hours": 3,
     "text": "you panic-bought a red convertible and a leather jacket. the confidence is real though, +10% earnings for 3h"},
    {"key": "quit_job", "title": "quit their job", "take": 0, "take_cap": 0,
     "effect": "earn", "power": -0.50, "hours": 3,
     "text": "you told your boss off and walked out to \"find yourself\". earnings are halved for 3h"},
    {"key": "new_hobby", "title": "picked up a new hobby", "take": 0.03, "take_cap": 8_000,
     "effect": "cd", "power": -0.25, "hours": 3,
     "text": "you bought a full drum kit. your neighbors hate you and cooldowns are 25% longer for 3h"},
    {"key": "tattoo", "title": "got a giant tattoo", "take": 0.04, "take_cap": 10_000,
     "effect": "luck", "power": 0.05, "hours": 3,
     "text": "you got a wolf howling at the moon tattooed across your whole back. somehow you feel lucky, +5% success for 3h"},
]


def get(a):
    v = a.get("vices")
    if not isinstance(v, dict):
        v = {}
        a["vices"] = v
    old = v.get("addict")
    if not isinstance(old, dict):
        v["addict"] = {"drug": float(old or 0), "alcohol": 0.0, "nicotine": 0.0}
    for h in HABITS:
        v["addict"].setdefault(h, 0.0)
    v.setdefault("addict_t", 0)
    v.setdefault("strain", 0.0)
    v.setdefault("strain_t", 0)
    v.setdefault("drunk", 0)
    v.setdefault("drunk_t", 0)
    v.setdefault("peak_drunk", 0)
    v.setdefault("effects", [])
    v.setdefault("last", {})
    v.setdefault("last_use", 0)
    v["last_use"] = v["last_use"] if isinstance(v["last_use"], dict) else {"drug": v["last_use"]} if v["last_use"] else {}
    v.setdefault("inv", {})
    for o, n in OLD_KEYS.items():
        if o in v["inv"]:
            v["inv"][n] = v["inv"].get(n, 0) + v["inv"].pop(o)
    for e in v["effects"]:
        if e.get("src") in OLD_KEYS:
            e["src"] = OLD_KEYS[e["src"]]
        if e.get("src") in ITEMS:
            e["label"] = ITEMS[e["src"]]["label"]
    v.setdefault("organs", {"liver": 100.0, "lungs": 100.0})
    v.setdefault("organs_t", 0)
    v.setdefault("dead_until", 0)
    v.setdefault("cause", "")
    v.setdefault("crisis_t", 0)
    v.setdefault("deaths", 0)
    v.setdefault("last_revive", 0)
    v.setdefault("grind", [])
    v.setdefault("rehab_until", 0)
    v.setdefault("rehab_t", 0)
    return v


def _hangover(v, now):
    v["effects"] = [e for e in v["effects"] if e.get("src") != "hangover"]
    v["effects"].append({"src": "hangover", "label": "hangover", "effect": "cd", "power": -0.20,
                         "until": now + HANGOVER_SECS})


def tick(a, now=None):
    now = now or time.time()
    v = get(a)
    if v["addict_t"]:
        drop = (now - v["addict_t"]) / 3600 * ADDICT_DECAY_PER_HOUR
        for h in v["addict"]:
            v["addict"][h] = max(0.0, v["addict"][h] - drop)
    v["addict_t"] = now
    if v["strain_t"]:
        v["strain"] = max(0.0, v["strain"] - (now - v["strain_t"]) / 60 * STRAIN_DECAY_PER_MIN)
    v["strain_t"] = now
    if v["organs_t"]:
        heal = (now - v["organs_t"]) / 3600 * ORGAN_HEAL_PER_HOUR
        for o in v["organs"]:
            v["organs"][o] = min(100.0, v["organs"][o] + heal)
    v["organs_t"] = now
    if v["drunk"] and v["drunk_t"]:
        sober = int((now - v["drunk_t"]) // DRUNK_DECAY_SECS)
        if sober:
            v["drunk"] = max(0, v["drunk"] - sober)
            v["drunk_t"] += sober * DRUNK_DECAY_SECS
            if v["drunk"] == 0:
                if v["peak_drunk"] >= HANGOVER_FROM:
                    _hangover(v, v["drunk_t"])
                v["peak_drunk"] = 0
    v["effects"] = [e for e in v["effects"] if e.get("until", 0) > now]
    v["grind"] = [t for t in v["grind"] if now - t < BURNOUT_WINDOW]
    if v["dead_until"] and v["dead_until"] <= now:
        v["dead_until"] = 0
        v["cause"] = ""
    return v


def peek(a):
    v = a.get("vices")
    return v if isinstance(v, dict) else None


def is_dead(a, now=None):
    v = peek(a)
    return bool(v and v.get("dead_until", 0) > (now or time.time()))


def dead_left(a, now=None):
    v = peek(a)
    return max(0, int((v or {}).get("dead_until", 0) - (now or time.time())))


def withdrawals(v, now):
    out = {}
    addict = v.get("addict") if isinstance(v.get("addict"), dict) else {"drug": v.get("addict") or 0}
    last = v.get("last_use") if isinstance(v.get("last_use"), dict) else {"drug": v.get("last_use") or 0}
    drop = (now - v["addict_t"]) / 3600 * ADDICT_DECAY_PER_HOUR if v.get("addict_t") else 0
    if v.get("rehab_until", 0) > now:
        return out
    for h, w in WITHDRAWAL.items():
        lvl = max(0.0, addict.get(h, 0) - drop)
        if lvl < 40 or now - last.get(h, 0) < WITHDRAWAL_AFTER:
            continue
        out[h] = w["bad"] if lvl >= 70 else w["mild"]
    return out


def organ_hits(v, now):
    organs = v.get("organs") or {}
    heal = (now - v["organs_t"]) / 3600 * ORGAN_HEAL_PER_HOUR if v.get("organs_t") else 0
    lungs = min(100.0, organs.get("lungs", 100.0) + heal)
    liver = min(100.0, organs.get("liver", 100.0) + heal)
    out = {"cd": 0.0, "beg": 0.0, "risk": 0.0}
    if lungs < 30:
        out["cd"], out["beg"] = 0.25, 0.25
    elif lungs < 60:
        out["cd"] = 0.10
    if liver < 30:
        out["risk"] = 30
    elif liver < 60:
        out["risk"] = 15
    return out, lungs, liver


def mods(a, now=None):
    now = now or time.time()
    out = {"luck": 0.0, "earn": 1.0 + life.earn_bonus(a), "beg": 1.0, "cd": 1.0, "notes": []}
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
    for h, amt in withdrawals(v, now).items():
        w = WITHDRAWAL[h]
        if w["stat"] == "earn":
            out["earn"] -= amt
            out["beg"] -= amt
        elif w["stat"] == "luck":
            out["luck"] -= amt
        elif w["stat"] == "cd":
            out["cd"] += amt
        out["notes"].append(w["label"])
    hits, lungs, liver = organ_hits(v, now)
    if hits["cd"]:
        out["cd"] += hits["cd"]
        out["beg"] -= hits["beg"]
        out["notes"].append("bad lungs")
    for k, (lo, hi) in CAPS.items():
        out[k] = min(hi, max(lo, out[k]))
    return out


def risk(strain, extra=0):
    s = strain + extra
    if s >= 100:
        return min(0.75, 0.25 + (s - 100) / 100)
    if s >= RISK_FROM:
        return (s - RISK_FROM) / 250
    return 0.0


def liver_extra(v, now):
    return organ_hits(v, now)[0]["risk"]


def preview(a, item, now=None):
    now = now or time.time()
    v = tick(a, now)
    return risk(v["strain"] + ITEMS[item]["strain"], liver_extra(v, now))


def check_use(a, item, now=None):
    now = now or time.time()
    v = tick(a, now)
    if v["dead_until"] > now:
        return "you're dead. corpses don't party"
    if v["rehab_until"] > now:
        return f"you're in rehab for another {int((v['rehab_until'] - now) // 60) + 1}m. drink your apple juice"
    if v["inv"].get(item, 0) <= 0:
        return f"you don't have any {ITEMS[item]['label']}. your guy's at `/vice buy`"
    kind = ITEMS[item]["kind"]
    left = v["last"].get(kind, 0) + KIND_WAIT[kind] - now
    if left > 0:
        return f"slow down, you can hit {KIND_LABEL[kind]} again in {int(left // 60) + 1}m"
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
    v["last_use"][it["habit"]] = now
    v["addict"][it["habit"]] = min(100.0, v["addict"][it["habit"]] + it["addict"])
    v["strain"] += it["strain"]
    if it.get("liver"):
        v["organs"]["liver"] = max(0.0, v["organs"]["liver"] - it["liver"])
    if it.get("lungs"):
        v["organs"]["lungs"] = max(0.0, v["organs"]["lungs"] - it["lungs"])
    if it.get("drunk"):
        v["drunk"] = min(DRUNK_MAX, v["drunk"] + it["drunk"])
        v["drunk_t"] = now
        v["peak_drunk"] = max(v["peak_drunk"], v["drunk"])
    v["effects"] = [e for e in v["effects"] if e.get("src") != item]
    v["effects"].append({"src": item, "label": it["label"], "effect": it["effect"], "power": it["power"],
                         "until": now + it["mins"] * 60})
    p = risk(v["strain"], liver_extra(v, now))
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
    v["peak_drunk"] = 0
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
        return "1 to 20 at a time. this isn't Costco"
    if a.get("bal", 0) < cost:
        return f"that's {cost:,} chips and your wallet says no"
    v = get(a)
    a["bal"] -= cost
    v["inv"][item] = v["inv"].get(item, 0) + qty
    return None


def rehab_cost(a):
    return min(REHAB_CAP, max(REHAB_MIN, int(max(0, a.get("bal", 0)) * REHAB_PCT)))


def rehab(a, now=None):
    now = now or time.time()
    v = tick(a, now)
    if v["dead_until"] > now:
        return {"error": "you're dead. rehab doesn't take corpses, wait it out or get revived"}
    if v["rehab_until"] > now:
        return {"error": "you're already in rehab. go do your group session"}
    if now - v["rehab_t"] < REHAB_WAIT:
        return {"error": f"you were in rehab like five minutes ago. they'll take you back in {int((REHAB_WAIT - (now - v['rehab_t'])) // 60) + 1}m"}
    if max(v["addict"].values()) < 20 and min(v["organs"].values()) >= 80:
        return {"error": "you're doing fine. rehab isn't taking people who just want the free apple juice"}
    cost = rehab_cost(a)
    if a.get("bal", 0) < cost:
        return {"error": f"rehab costs {cost:,} chips and you don't have it. getting clean isn't cheap"}
    a["bal"] -= cost
    for h in v["addict"]:
        v["addict"][h] = v["addict"][h] / 2
    for o in v["organs"]:
        v["organs"][o] = min(100.0, v["organs"][o] + 25)
    v["effects"] = [e for e in v["effects"] if e.get("src") in ("crisis", "burnout")]
    v["strain"] = 0.0
    v["drunk"] = 0
    v["peak_drunk"] = 0
    v["rehab_until"] = now + REHAB_SECS
    v["rehab_t"] = now
    return {"cost": cost}


def grind(a, now=None):
    now = now or time.time()
    v = get(a)
    v["grind"] = [t for t in v["grind"] if now - t < BURNOUT_WINDOW] + [now]
    if len(v["grind"]) < BURNOUT_AT or any(e.get("src") == "burnout" and e["until"] > now for e in v["effects"]):
        return False
    v["effects"].append({"src": "burnout", "label": "burnout", "effect": "earn", "power": -0.25,
                         "until": now + BURNOUT_SECS})
    v["grind"] = []
    return True


def drunk_crash(a, now=None, roll=None):
    now = now or time.time()
    v = peek(a)
    if not v:
        return None
    drunk = v.get("drunk", 0)
    if drunk and v.get("drunk_t"):
        drunk = max(0, drunk - int((now - v["drunk_t"]) // DRUNK_DECAY_SECS))
    if drunk < CRASH_FROM:
        return None
    roll = random.random() if roll is None else roll
    if roll >= CRASH_CHANCE:
        return None
    return kill(a, "drunk driving crash", now)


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
