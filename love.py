import time

DAY = 86400
SPARK_START = 60
SPARK_DECAY = 4.0
ROUGH_AT = 15
PERK_AT = 40
MARRY_AFTER = DAY
DATE_WAIT = 2 * 3600
MARRIED_EARN = 0.05
DATES = {
    "cheap": {"label": "gas station hot dogs and a walk", "cost": 200, "spark": 5, "calm": 5, "emoji": "🌭"},
    "nice": {"label": "dinner somewhere with cloth napkins", "cost": 1500, "spark": 12, "calm": 12, "emoji": "🍝"},
    "fancy": {"label": "rooftop dinner, live violin, the works", "cost": 6000, "spark": 25, "calm": 20, "emoji": "🥂"},
}
RINGS = {
    "plastic": {"label": "Gumball Machine Ring", "cost": 50, "spark": 5, "emoji": "🍬"},
    "silver": {"label": "Mall Kiosk Silver", "cost": 5000, "spark": 15, "emoji": "💍"},
    "diamond": {"label": "Three-Month-Salary Diamond", "cost": 50000, "spark": 35, "emoji": "💎"},
}
BREAKUP_STRESS = 15
DIVORCE_STRESS = 30
DUMPED_STRESS = 20
DIVORCE_PCT = 0.10
DIVORCE_CAP = 20000
DIVORCE_MIN = 500


def get(a):
    L = a.get("love")
    if not isinstance(L, dict):
        L = {}
        a["love"] = L
    L.setdefault("with", None)
    L.setdefault("name", "")
    L.setdefault("status", None)
    L.setdefault("since", 0)
    L.setdefault("married_t", 0)
    L.setdefault("spark", 0.0)
    L.setdefault("spark_t", 0)
    L.setdefault("ring", None)
    L.setdefault("date_t", 0)
    L.setdefault("exes", 0)
    return L


def peek(a):
    L = a.get("love")
    return L if isinstance(L, dict) and L.get("with") else None


def spark_now(L, now):
    if not L.get("spark_t"):
        return L.get("spark", 0)
    return max(0.0, L["spark"] - (now - L["spark_t"]) / DAY * SPARK_DECAY)


def settle(L, now):
    L["spark"] = spark_now(L, now)
    L["spark_t"] = now


def rough(a, now=None):
    if a.get("love_off"):
        return False
    L = peek(a)
    return bool(L) and spark_now(L, now or time.time()) < ROUGH_AT


def support(a, now=None):
    if a.get("love_off"):
        return 1.0
    L = peek(a)
    if not L or spark_now(L, now or time.time()) < PERK_AT:
        return 1.0
    return 2.0 if L["status"] == "married" else 1.5


def earn_bonus(a, now=None):
    if a.get("love_off"):
        return 0.0
    L = peek(a)
    if not L or L["status"] != "married" or spark_now(L, now or time.time()) < PERK_AT:
        return 0.0
    return MARRIED_EARN


def word(s):
    return "on fire" if s >= 80 else "solid" if s >= 60 else "fine" if s >= PERK_AT else "fading" if s >= ROUGH_AT else "on the rocks"


def tick(a, users, uid, now=None):
    L = peek(a)
    if not L:
        return None
    other = users.get(str(L["with"])) if isinstance(users, dict) else None
    OL = peek(other) if isinstance(other, dict) else None
    if not OL or str(OL["with"]) != str(uid):
        gone = L["name"]
        clear(a)
        return gone
    return None


def clear(a):
    L = get(a)
    if L["with"]:
        L["exes"] += 1
    for k in ("with", "status", "ring"):
        L[k] = None
    L["name"] = ""
    L["since"] = L["married_t"] = L["spark_t"] = L["date_t"] = 0
    L["spark"] = 0.0


def can_pair(a, b):
    if peek(a):
        return "you're already seeing someone. one at a time"
    if peek(b):
        return "they're already taken"
    return None


def pair(a, b, aid, bid, aname, bname, now=None):
    now = now or time.time()
    err = can_pair(a, b)
    if err:
        return err
    for x, oid, oname in ((a, bid, bname), (b, aid, aname)):
        L = get(x)
        L.update({"with": str(oid), "name": oname, "status": "dating", "since": now, "married_t": 0,
                  "spark": float(SPARK_START), "spark_t": now, "ring": None, "date_t": 0})
    return None


def both(a, b, aid, bid):
    La, Lb = peek(a), peek(b)
    if not La or not Lb or La["with"] != str(bid) or Lb["with"] != str(aid):
        return None
    return La, Lb


def can_marry(a, b, aid, bid, ring, now=None):
    now = now or time.time()
    p = both(a, b, aid, bid)
    if not p:
        return "you two aren't dating"
    La, _ = p
    if La["status"] == "married":
        return "you're already married to them. renew your vows on your own time"
    if now - La["since"] < MARRY_AFTER:
        left = int(MARRY_AFTER - (now - La["since"]))
        return f"you've been dating for like a day. give it another {left // 3600}h {(left % 3600) // 60}m before you propose"
    if ring not in RINGS:
        return "pick a ring: " + ", ".join(RINGS)
    if a.get("bal", 0) < RINGS[ring]["cost"]:
        return f"that ring is {RINGS[ring]['cost']:,} chips. you can't propose with an IOU"
    return None


def marry(a, b, aid, bid, ring, now=None):
    now = now or time.time()
    err = can_marry(a, b, aid, bid, ring, now)
    if err:
        return {"error": err}
    r = RINGS[ring]
    a["bal"] -= r["cost"]
    for x in (a, b):
        L = get(x)
        settle(L, now)
        L["status"] = "married"
        L["married_t"] = now
        L["ring"] = ring
        L["spark"] = min(100.0, L["spark"] + r["spark"])
    return {"ring": r}


def date(a, b, aid, bid, kind, now=None):
    import mind
    now = now or time.time()
    p = both(a, b, aid, bid)
    if not p:
        return {"error": "you two aren't together"}
    d = DATES.get(kind)
    if not d:
        return {"error": "pick a date: " + ", ".join(DATES)}
    La, Lb = p
    w = int(max(La["date_t"], Lb["date_t"]) + DATE_WAIT - now)
    if w > 0:
        return {"error": f"you literally just went out. next date in {w // 60 + 1}m"}
    if a.get("bal", 0) < d["cost"]:
        return {"error": f"that date's {d['cost']:,} chips. maybe go cheaper"}
    a["bal"] -= d["cost"]
    for x, L in ((a, La), (b, Lb)):
        settle(L, now)
        L["spark"] = min(100.0, L["spark"] + d["spark"])
        L["date_t"] = now
        mind.tick(x, now)
        mind.bump(x, -d["calm"])
    return {"date": d, "spark": La["spark"]}


def gift(a, b, aid, bid, amount, now=None):
    now = now or time.time()
    p = both(a, b, aid, bid)
    if not p:
        return {"error": "you can only gift chips to your partner here. for anyone else there's `/give`"}
    if amount < 1:
        return {"error": "a gift of nothing. romantic"}
    if a.get("bal", 0) < amount:
        return {"error": "you don't have that much to give"}
    a["bal"] -= amount
    b["bal"] = b.get("bal", 0) + amount
    up = min(15.0, amount / 200)
    for L in p:
        settle(L, now)
        L["spark"] = min(100.0, L["spark"] + up)
    return {"spark": p[0]["spark"], "amount": amount}


def divorce_fee(a):
    return min(DIVORCE_CAP, max(DIVORCE_MIN, int(max(0, a.get("bal", 0)) * DIVORCE_PCT)))


def split(a, b, now=None):
    import life
    import mind
    now = now or time.time()
    L = peek(a)
    if not L:
        return {"error": "you're single. there's nobody to leave"}
    married = L["status"] == "married"
    fee = 0
    if married:
        fee = life.fine(a, divorce_fee(a))
        if isinstance(b, dict):
            life.fine(b, divorce_fee(b))
    name = L["name"]
    clear(a)
    mind.tick(a, now)
    mind.bump(a, DIVORCE_STRESS if married else BREAKUP_STRESS)
    if isinstance(b, dict) and peek(b):
        clear(b)
        mind.tick(b, now)
        mind.bump(b, DIVORCE_STRESS if married else DUMPED_STRESS)
    return {"married": married, "fee": fee, "name": name}
