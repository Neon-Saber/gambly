import random
import time

import life
import mind

ITEMS = {
    "frost": {"kind": "drug", "habit": "drug", "price": 600, "label": "Peruvian Flake", "emoji": "❄️",
              "effect": "luck", "power": 0.12, "mins": 30, "addict": 12, "strain": 35,
              "blurb": "+12% on /crime and /rob for 30m. you'll feel invincible. you aren't"},
    "overdrive": {"kind": "drug", "habit": "drug", "price": 900, "label": "Wake-Ups", "emoji": "💊",
                  "effect": "earn", "power": 0.30, "mins": 30, "addict": 15, "strain": 40,
                  "blurb": "+30% from /work, /crime and gathering for 30m. sleep is for the poor"},
    "jitter": {"kind": "drug", "habit": "drug", "price": 450, "label": "Addy XR 30", "emoji": "⚡",
               "effect": "cd", "power": 0.30, "mins": 45, "addict": 8, "strain": 25,
               "blurb": "cooldowns 30% shorter for 45m. you alphabetized the spice rack at 4am"},
    "kush": {"kind": "weed", "habit": "drug", "price": 220, "label": "Reggie", "emoji": "🌿",
             "effect": "beg", "power": 0.25, "mins": 45, "addict": 4, "strain": 8, "lungs": 1, "relief": 15, "rebound": 4,
             "blurb": "+25% from /beg for 45m and you stop caring about your problems. they're still there"},
    "shrooms": {"kind": "drug", "habit": "drug", "price": 500, "label": "Shrooms", "emoji": "🍄",
                "effect": "luck", "power": 0.08, "mins": 40, "addict": 3, "strain": 20, "relief": 10, "rebound": 3, "trip": 0.2,
                "blurb": "+8% on /crime and /rob for 40m. or a bad trip and -8%. the mushrooms decide"},
    "lager": {"kind": "alcohol", "habit": "alcohol", "price": 120, "label": "Icehouse", "emoji": "🍺",
              "effect": "beg", "power": 0.50, "mins": 20, "addict": 3, "strain": 10, "drunk": 1, "liver": 2,
              "blurb": "+50% from /beg for 20m. liquid confidence, mostly liquid"},
    "whiskey": {"kind": "alcohol", "habit": "alcohol", "price": 350, "label": "Well Whiskey", "emoji": "🥃",
                "effect": "earn", "power": 0.15, "mins": 30, "addict": 5, "strain": 18, "drunk": 2, "liver": 5,
                "blurb": "+15% earnings for 30m. tastes like a tire fire"},
    "cigarette": {"kind": "smoke", "habit": "nicotine", "price": 80, "label": "Single", "emoji": "🚬",
                  "effect": "cd", "power": 0.10, "mins": 20, "addict": 5, "strain": 6, "lungs": 3, "relief": 4, "rebound": 2,
                  "blurb": "cooldowns 10% shorter for 20m. bummed off a guy outside the gas station"},
    "cigar": {"kind": "smoke", "habit": "nicotine", "price": 400, "label": "Backwoods", "emoji": "🟤",
              "effect": "luck", "power": 0.04, "mins": 30, "addict": 3, "strain": 8, "lungs": 4, "relief": 6, "rebound": 1,
              "blurb": "+4% success for 30m. you feel like a mob boss. you look like a guy with a cigar"},
    "breeze": {"kind": "vape", "habit": "nicotine", "price": 160, "label": "Breezy Pro", "emoji": "💨",
               "effect": "cd", "power": 0.10, "mins": 20, "addict": 3, "strain": 4, "lungs": 1,
               "relief": 2, "rebound": 2,
               "flavors": ["Mint", "Watermelon Mint", "Banana Ice", "Gummy Bear", "Grape Menthol"],
               "blurb": "cooldowns 10% shorter for 20m. the gas station classic. dies in two days"},
    "elf": {"kind": "vape", "habit": "nicotine", "price": 180, "label": "Elf Stick BC5000", "emoji": "💨",
            "effect": "cd", "power": 0.12, "mins": 25, "addict": 3, "strain": 4, "lungs": 1.2,
            "relief": 3, "rebound": 2,
            "flavors": ["Blue Razz Lemonade", "Strawberry Kiwi", "Peach Ice", "Cola Ice", "Pink Lemonade"],
            "blurb": "cooldowns 12% shorter for 25m. every middle schooler's first"},
    "lostmary": {"kind": "vape", "habit": "nicotine", "price": 220, "label": "Lost Mary MO5000", "emoji": "💨",
                 "effect": "cd", "power": 0.14, "mins": 30, "addict": 4, "strain": 5, "lungs": 1.4,
                 "relief": 3, "rebound": 2,
                 "flavors": ["Blueberry Ice", "Triple Mango", "Grape Jelly", "Cotton Candy", "Kiwi Passion Fruit Guava"],
                 "blurb": "cooldowns 14% shorter for 30m. shaped like a lighter so your mom doesn't notice"},
    "vape": {"kind": "vape", "habit": "nicotine", "price": 250, "label": "Geek Puff Pulse", "emoji": "💨",
             "effect": "cd", "power": 0.15, "mins": 30, "addict": 4, "strain": 5, "lungs": 1.5,
             "relief": 3, "rebound": 2,
             "flavors": ["Blue Razz Ice", "Miami Mint", "Watermelon Ice", "Sour Apple Ice", "Strawberry Mango"],
             "blurb": "cooldowns 15% shorter for 30m. it has a screen. it shows you how much you've hit it. it's a lot"},
    "jewl": {"kind": "vape", "habit": "nicotine", "price": 300, "label": "Jewl Pod", "emoji": "💨",
             "effect": "cd", "power": 0.18, "mins": 30, "addict": 6, "strain": 6, "lungs": 1.5,
             "relief": 4, "rebound": 3,
             "flavors": ["Virginia Tobacco", "Menthol", "Mango", "Creme Brulee"],
             "blurb": "cooldowns 18% shorter for 30m. salt nic, way more per hit. you'll be hooked by friday"},
    "pouch": {"kind": "pouch", "habit": "nicotine", "price": 180, "label": "Pouches", "emoji": "🫧",
              "effect": "cd", "power": 0.12, "mins": 25, "addict": 6, "strain": 3, "relief": 3, "rebound": 2,
              "blurb": "cooldowns 12% shorter for 25m. no smoke, no smell, gums slowly giving up"},
    "dbol": {"kind": "roids", "habit": "drug", "price": 1400, "label": "Dianabol 50mg", "emoji": "💪",
             "effect": "earn", "power": 0.20, "mins": 120, "addict": 5, "strain": 30, "liver": 3, "rebound": 3,
             "blurb": "+20% from /work, /crime and gathering for 2h. you're huge. your liver isn't"},
    "test": {"kind": "roids", "habit": "drug", "price": 1800, "label": "Test Cyp 200", "emoji": "💉",
             "effect": "cd", "power": 0.20, "mins": 120, "addict": 4, "strain": 25, "rebound": 3,
             "blurb": "cooldowns 20% shorter for 2h. you recover like you're 19 again"},
    "tren": {"kind": "roids", "habit": "drug", "price": 2500, "label": "Tren Ace 100", "emoji": "💉",
             "effect": "luck", "power": 0.10, "mins": 90, "addict": 6, "strain": 45, "liver": 2, "rebound": 8,
             "blurb": "+10% on /crime and /rob for 90m. the roid rage is free, and your stress comes back way worse"},
    "patch": {"kind": "patch", "habit": None, "price": 300, "label": "The Patch", "emoji": "🩹",
              "effect": None, "power": 0, "mins": 360, "addict": 0, "strain": 0, "quit": "nicotine", "cut": 12,
              "blurb": "no nic fits for 6h and your nicotine habit drops by 12. the boring way to quit, and it works"},
    "burner": {"kind": "misc", "price": 1500, "label": "Burner Phone", "emoji": "📱",
               "effect": "luck", "power": 0.05, "mins": 120,
               "blurb": "nobody knows who owns it. +5% on /crime and /rob for 2h"},
    "shades": {"kind": "misc", "price": 40, "label": "Cheap Sunglasses", "emoji": "🕶️",
               "effect": "beg", "power": 0.10, "mins": 60,
               "blurb": "$4 of questionable fashion. +10% from /beg for 1h"},
    "chain": {"kind": "misc", "price": 300, "label": "Fake Gold Chain", "emoji": "📿",
              "effect": "luck", "power": 0.02, "mins": 60,
              "blurb": "looks expensive from a distance. +2% success for 1h"},
    "watch": {"kind": "misc", "price": 800, "label": "Stolen Watch", "emoji": "⌚",
              "effect": "earn", "power": 0.05, "mins": 90,
              "blurb": "probably still has someone's initials. +5% earnings for 90m"},
    "lotto": {"kind": "misc", "price": 100, "label": "Lottery Ticket", "emoji": "🎟️", "instant": "lotto",
              "blurb": "your retirement plan, apparently. scratch it and find out"},
    "giftcard": {"kind": "misc", "price": 2, "label": "Expired Gift Card", "emoji": "💳", "instant": "giftcard",
                 "blurb": "$2.13. take it or leave it. sometimes the register still takes it"},
    "cologne": {"kind": "misc", "price": 150, "label": "Knockoff Cologne", "emoji": "🧴",
                "effect": "beg", "power": 0.15, "mins": 45,
                "blurb": "smells vaguely familiar. +15% from /beg for 45m"},
    "ring": {"kind": "misc", "price": 1200, "label": "Pawn Shop Ring", "emoji": "💍", "takeback": 0.10,
             "effect": "luck", "power": 0.03, "mins": 120,
             "blurb": "the previous owner wants it back. +3% success for 2h, if they don't find you first"},
    "mystery": {"kind": "misc", "price": 500, "label": "Mystery Box", "emoji": "📦", "instant": "mystery",
                "blurb": "could be anything. probably disappointing"},
    "lighter": {"kind": "misc", "price": 20, "label": "Bent Lighter", "emoji": "🔥", "flaky": 0.5,
                "effect": "cd", "power": 0.05, "mins": 30,
                "blurb": "works when it feels like it. cooldowns 5% shorter for 30m when it does"},
    "coffee": {"kind": "misc", "price": 30, "label": "Gas Station Coffee", "emoji": "☕",
               "effect": "cd", "power": 0.08, "mins": 30, "strain": 3,
               "blurb": "technically coffee. cooldowns 8% shorter for 30m"},
    "flip": {"kind": "misc", "price": 250, "label": "Old Flip Phone", "emoji": "📞",
             "effect": "earn", "power": 0.03, "mins": 120,
             "blurb": "somehow still has reception. +3% earnings for 2h, the boss can actually reach you"},
}
LOTTO = [(0.005, 25_000), (0.05, 1_000), (0.25, 150)]
GIFTCARD_WORKS = 0.4
GIFTCARD_PAY = 25
MYSTERY_CHIPS = (0, 1200)
MYSTERY_ITEM = 0.35
OLD_KEYS = {"neon_dust": "frost", "lucky_pills": "overdrive", "rush_gum": "jitter", "beer": "lager"}
OLD_LABELS = {"blue_dream": "frost", "jolt_gum": "jitter", "blue_razz": "vape", "addy": "jitter", "adderall": "jitter",
              "geek_bar": "vape", "geek": "vape", "elf_bar": "elf", "lost_mary": "lostmary", "lost_molly": "lostmary", "lost_molly_mo5k": "lostmary", "nic_pouches": "pouch", "nic_patch": "patch",
              "sunglasses": "shades", "chain": "chain", "watch": "watch", "lottery": "lotto", "ticket": "lotto", "gift_card": "giftcard",
              "box": "mystery", "lighter": "lighter", "coffee": "coffee", "flip_phone": "flip", "burner_phone": "burner", "phone": "burner",  "juul": "jewl", "breeze": "breeze",
              "dianabol": "dbol", "trenbolone": "tren", "testosterone": "test", "roids": "test", "steroids": "test", "blue_static": "frost", "grindset_pills": "overdrive", "twitch_gum": "jitter", "gas_station_mushrooms": "shrooms", "couch_lock_kush": "kush", "gas_station_lager": "lager", "bottom_shelf_whiskey": "whiskey", "corner_store_cigar": "cigar", "blue_razz_vape": "vape", "lip_pillows": "pouch", "nicotine_patch": "patch", "weed": "kush", "pouches": "pouch", "nic_pouch": "pouch",
              "cheap_lager": "lager", "static": "frost", "pills": "overdrive", "gum": "jitter", "loosie": "cigarette",
              "smoke": "cigarette", "cig": "cigarette", "booze": "whiskey", "beer": "lager"}
KIND_WAIT = {"misc": 0, "drug": 600, "roids": 1800, "weed": 300, "alcohol": 180, "smoke": 120, "vape": 120, "pouch": 90, "patch": 3600}
KIND_LABEL = {"misc": "that", "drug": "pills and powder", "roids": "the gear", "weed": "the bong", "alcohol": "the bottle", "smoke": "a smoke", "vape": "the vape",
              "pouch": "another pouch", "patch": "a new patch"}
TOLERANCE_AT = 250
TOLERANCE_FLOOR = 0.6
BUST_CHANCE = 0.04
ORGAN_DEATH_RESET = 20.0
HEART_STRAIN = 90
HEART_ORGAN = 40
HEART_CHANCE = 0.10
BUST_FINE = 2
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
    patched = any(e.get("src") == "patch" and e.get("until", 0) > now for e in v.get("effects", []))
    for h, w in WITHDRAWAL.items():
        if h == "nicotine" and patched:
            continue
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
    out = {"luck": 0.0, "earn": 1.0 + life.earn_bonus(a) + a.get("turf_b", 0), "beg": 1.0, "cd": 1.0, "notes": []}
    v = peek(a)
    if not v:
        return out
    for e in v.get("effects", []):
        if e.get("until", 0) <= now or not e.get("effect"):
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
    mind.apply(a, out, now)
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
    if ITEMS[item]["kind"] == "misc":
        return 0
    return risk(v["strain"] + ITEMS[item].get("strain", 0), liver_extra(v, now))


def check_use(a, item, now=None):
    now = now or time.time()
    v = tick(a, now)
    if v["dead_until"] > now:
        return "you're dead. corpses don't party"
    if v["rehab_until"] > now and ITEMS[item]["kind"] != "misc":
        return f"you're in rehab for another {int((v['rehab_until'] - now) // 60) + 1}m. drink your apple juice"
    if v["inv"].get(item, 0) <= 0:
        return f"you don't have any {ITEMS[item]['label']}. your guy's at `/vice buy`"
    if ITEMS[item].get("quit") and any(e.get("src") == "patch" and e.get("until", 0) > now for e in v["effects"]):
        return "you've already got a patch on. two patches isn't quitting twice as fast, it's just nausea"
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
    if it["kind"] == "misc":
        return misc_use(a, v, item, it, now, roll)
    if it.get("quit"):
        h = it["quit"]
        v["addict"][h] = max(0.0, v["addict"][h] - it["cut"])
        v["effects"] = [e for e in v["effects"] if e.get("src") != "patch"]
        v["effects"].append({"src": "patch", "label": it["label"], "effect": None, "power": 0, "until": now + it["mins"] * 60})
        return {"item": item, "risk": 0, "patch": True, "power": 0}
    before = v["addict"][it["habit"]]
    power = it["power"] * max(TOLERANCE_FLOOR, 1 - before / TOLERANCE_AT)
    v["last_use"][it["habit"]] = now
    v["addict"][it["habit"]] = min(100.0, before + it["addict"])
    v["strain"] += it["strain"]
    if it.get("liver"):
        v["organs"]["liver"] = max(0.0, v["organs"]["liver"] - it["liver"])
    if it.get("lungs"):
        v["organs"]["lungs"] = max(0.0, v["organs"]["lungs"] - it["lungs"])
    if it.get("drunk"):
        v["drunk"] = min(DRUNK_MAX, v["drunk"] + it["drunk"])
        v["drunk_t"] = now
        v["peak_drunk"] = max(v["peak_drunk"], v["drunk"])
    label = it["label"]
    bad = bool(it.get("trip")) and random.random() < it["trip"]
    if bad:
        power, label = -power, "bad trip"
    v["effects"] = [e for e in v["effects"] if e.get("src") != item]
    v["effects"].append({"src": item, "label": label, "effect": it["effect"], "power": power,
                         "until": now + it["mins"] * 60})
    mind.substance(a, it.get("relief", 0) * (0 if bad else 1), it.get("rebound", 0) + (8 if bad else 0), now)
    p = risk(v["strain"], liver_extra(v, now))
    roll = random.random() if roll is None else roll
    out = {"item": item, "risk": p, "power": power, "weak": before >= 40, "bad_trip": bad}
    gone = "liver failure" if v["organs"]["liver"] <= 0 else "lung failure" if v["organs"]["lungs"] <= 0 else None
    if not gone and v["strain"] >= HEART_STRAIN and min(v["organs"].values()) < HEART_ORGAN and random.random() < HEART_CHANCE:
        gone = "heart attack"
    if gone:
        for o in v["organs"]:
            v["organs"][o] = max(v["organs"][o], ORGAN_DEATH_RESET)
        out["died"] = gone
        out["lost"] = kill(a, gone, now)
    elif p and roll < p:
        out["overdose"] = True
        out["lost"] = kill(a, "overdose", now)
    return out


def misc_use(a, v, item, it, now, roll=None):
    roll = random.random() if roll is None else roll
    out = {"item": item, "risk": 0, "power": 0, "misc": True}
    kind = it.get("instant")
    if kind == "lotto":
        won = 0
        for p, amt in LOTTO:
            if roll < p:
                won = amt
                break
        a["bal"] = a.get("bal", 0) + won
        out["won"] = won
        return out
    if kind == "giftcard":
        won = GIFTCARD_PAY if roll < GIFTCARD_WORKS else 0
        a["bal"] = a.get("bal", 0) + won
        out["won"] = won
        return out
    if kind == "mystery":
        if roll < MYSTERY_ITEM:
            pool = [k for k, x in ITEMS.items() if x["kind"] != "misc" and x["price"] <= 1500]
            got = random.choice(pool)
            v["inv"][got] = v["inv"].get(got, 0) + 1
            out["got_item"] = got
        else:
            won = random.randint(*MYSTERY_CHIPS)
            a["bal"] = a.get("bal", 0) + won
            out["won"] = won
        return out
    if it.get("flaky") and roll < it["flaky"]:
        out["dud"] = True
        return out
    if it.get("takeback") and roll > 1 - it["takeback"]:
        out["taken"] = True
        return out
    if it.get("strain"):
        v["strain"] += it["strain"]
    v["effects"] = [e for e in v["effects"] if e.get("src") != item]
    v["effects"].append({"src": item, "label": it["label"], "effect": it["effect"], "power": it["power"],
                         "until": now + it["mins"] * 60})
    out["power"] = it["power"]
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


def flavor(item, text=None):
    fl = ITEMS[item].get("flavors")
    if not fl:
        return None
    t = (text or "").lower().replace("-", " ").strip()
    if t:
        for f in fl:
            if f.lower() == t:
                return f
        hits = [f for f in fl if t in f.lower()]
        if len(hits) == 1:
            return hits[0]
        return False
    return random.choice(fl)


def flavor_of(a, item):
    return (get(a).get("flav") or {}).get(item)


def buy(a, item, qty, roll=None, flav=None):
    it = ITEMS[item]
    cost = it["price"] * qty
    if qty < 1 or qty > 20:
        return "1 to 20 at a time. this isn't Costco"
    if a.get("bal", 0) < cost:
        return f"that's {cost:,} chips and your wallet says no"
    v = get(a)
    a["bal"] -= cost
    roll = random.random() if roll is None else roll
    if it["kind"] in ("drug", "weed", "roids") and roll < BUST_CHANCE:
        fine = life.fine(a, cost * BUST_FINE)
        mind.bump(a, 10)
        return {"bust": True, "fine": fine, "cost": cost}
    v["inv"][item] = v["inv"].get(item, 0) + qty
    if flav:
        v.setdefault("flav", {})[item] = flav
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
