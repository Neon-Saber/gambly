import random
import time

START_CREDIT = 650
CREDIT_LO, CREDIT_HI = 300, 850
RED_FLOOR = -50_000
RED_FEE = 0.03
RED_FEE_CAP = 2_500
DAY = 86400
BILL_CATCHUP = 3
INSURANCE_COST = 60
MAX_IOUS = 5
IOU_LATE_FEE = 0.10
EVENT_CHANCE = 0.07
EVENT_COOLDOWN = 3 * 3600

HOMES = {
    "couch": {"emoji": "🛋️", "label": "your mom's couch", "rent": 0, "util": 0, "earn": 0.0, "move": 0, "credit": 0,
              "blurb": "free. she asks what your plan is every single morning"},
    "studio": {"emoji": "🏚️", "label": "a studio above a laundromat", "rent": 120, "util": 25, "earn": 0.05, "move": 600, "credit": 500,
               "blurb": "smells like dryer sheets 24/7. could be worse"},
    "apartment": {"emoji": "🏢", "label": "a 1 bedroom with a real dishwasher", "rent": 350, "util": 50, "earn": 0.10, "move": 2_500, "credit": 600,
                  "blurb": "the neighbors only fight on weekends"},
    "house": {"emoji": "🏡", "label": "a house in the suburbs", "rent": 900, "util": 90, "earn": 0.16, "move": 9_000, "credit": 660,
              "blurb": "you have a lawn now. the HOA has opinions about it"},
    "penthouse": {"emoji": "🌆", "label": "a penthouse downtown", "rent": 2_600, "util": 160, "earn": 0.25, "move": 35_000, "credit": 720,
                  "blurb": "floor to ceiling windows. the doorman knows your name and judges it"},
}
PHONE = 25

EVENTS = [
    (-1, "car", "your check engine light came on. it was, in fact, the engine", (300, 900)),
    (-1, "car", "flat tire on the highway. the tow guy could smell the desperation", (150, 350)),
    (-1, "car", "speeding ticket. the cop did not care that you were 'vibing'", (150, 400)),
    (-1, "car", "parking ticket. you were there for four minutes", (50, 150)),
    (-1, "car", "got towed from a spot that was 'clearly marked', apparently", (150, 400)),
    (-1, "health", "went to the dentist. three cavities and a lecture about flossing", (200, 600)),
    (-1, "health", "ER visit because you tripped over nothing. the bill was itemized and insulting", (400, 1_200)),
    (-1, "health", "your glasses snapped in half. the new ones cost more than your rent", (150, 450)),
    (-1, "home", "a pipe burst. your landlord says it's 'technically' your problem", (250, 700)),
    (-1, "home", "a raccoon moved into the walls and started a family", (200, 500)),
    (-1, "home", "the AC died in the middle of a heat wave", (250, 600)),
    (-1, "home", "your landlord added a 'convenience fee'. nobody knows what for", (50, 200)),
    (-1, "stuff", "cracked your phone screen. again", (120, 300)),
    (-1, "stuff", "your laptop died mid-update. rest in peace", (300, 800)),
    (-1, "stuff", "the vet says your dog ate a sock. sock removal isn't cheap", (300, 900)),
    (-1, "money", "the IRS sent you a letter. you owe them for a year you forgot existed", (300, 1_000)),
    (-1, "money", "someone stole your identity and bought a jet ski with it", (200, 700)),
    (-1, "money", "forgot to cancel a free trial. it's been charging you for 6 months", (60, 180)),
    (-1, "money", "your friend venmo requested you for a dinner from two years ago", (40, 120)),
    (-1, "money", "the gym you never go to raised its price", (30, 90)),
    (-1, "money", "cousin's wedding. gift, suit rental, gas, open bar that wasn't", (200, 500)),
    (-1, "money", "jury duty. a whole day of no pay and bad coffee", (100, 250)),
    (1, "money", "found a crumpled bill in last winter's jacket", (20, 120)),
    (1, "money", "tax refund came in. the government owed YOU for once", (150, 600)),
    (1, "money", "a class action settlement check showed up. you forgot you were in it", (80, 400)),
    (1, "money", "your grandma mailed you a birthday card with cash in it. it's not your birthday", (50, 200)),
]


def get(a):
    L = a.get("life")
    if not isinstance(L, dict):
        L = a["life"] = {}
    L.setdefault("credit", START_CREDIT)
    L.setdefault("home", "couch")
    L.setdefault("insured", False)
    L.setdefault("bills_t", 0)
    L.setdefault("red_t", 0)
    L.setdefault("event_t", 0)
    L.setdefault("ious", [])
    L.setdefault("last_bill", None)
    if L["home"] not in HOMES:
        L["home"] = "couch"
    return L


def bump_credit(a, n):
    L = get(a)
    L["credit"] = max(CREDIT_LO, min(CREDIT_HI, int(L["credit"] + n)))
    return L["credit"]


def credit_word(s):
    if s >= 780:
        return "excellent"
    if s >= 700:
        return "good"
    if s >= 620:
        return "fair"
    if s >= 520:
        return "rough"
    return "radioactive"


def fine(a, amt):
    amt = max(0, int(amt))
    a["bal"] = max(RED_FLOOR, a.get("bal", 0) - amt)
    return amt


def charge(a, amt):
    amt = max(0, int(amt))
    left = amt
    w = min(max(0, a.get("bal", 0)), left)
    a["bal"] -= w
    left -= w
    b = min(max(0, a.get("bank", 0)), left)
    a["bank"] = a.get("bank", 0) - b
    left -= b
    a["bal"] = max(RED_FLOOR, a["bal"] - left)
    return amt, left


def take_cash(a, amt):
    amt = max(0, int(amt))
    w = min(max(0, a.get("bal", 0)), amt)
    a["bal"] -= w
    b = min(max(0, a.get("bank", 0)), amt - w)
    a["bank"] = a.get("bank", 0) - b
    return w + b


def bills(a):
    L = get(a)
    h = HOMES[L["home"]]
    out = [("📱 phone", PHONE)]
    if h["rent"]:
        out.append((f"{h['emoji']} rent", h["rent"]))
    if h["util"]:
        out.append(("💡 power & water", h["util"]))
    if L["insured"]:
        out.append(("🩺 insurance", INSURANCE_COST))
    return out


def daily_total(a):
    return sum(x for _, x in bills(a))


def run_bills(a, now):
    L = get(a)
    if not L["bills_t"]:
        L["bills_t"] = now
        return None
    days = int((now - L["bills_t"]) // DAY)
    if days <= 0:
        return None
    L["bills_t"] += days * DAY
    days = min(days, BILL_CATCHUP)
    subs = sum(random.randint(8, 30) for _ in range(days))
    total = days * daily_total(a) + subs
    covered = max(0, a.get("bal", 0)) + max(0, a.get("bank", 0)) >= total
    charge(a, total)
    bump_credit(a, 4 * days if covered else -20)
    L["last_bill"] = {"t": now, "amt": total, "days": days, "late": not covered}
    return L["last_bill"]


def run_red(a, now):
    L = get(a)
    if a.get("bal", 0) < 0 and a.get("bank", 0) > 0:
        move = min(a["bank"], -a["bal"])
        a["bank"] -= move
        a["bal"] += move
    if a.get("bal", 0) >= 0:
        L["red_t"] = 0
        return 0
    if not L["red_t"]:
        L["red_t"] = now
        return 0
    days = int((now - L["red_t"]) // DAY)
    if days <= 0:
        return 0
    L["red_t"] += days * DAY
    fee = 0
    for _ in range(min(days, 7)):
        f = min(RED_FEE_CAP, max(5, int(-a["bal"] * RED_FEE)))
        fee += f
        a["bal"] = max(RED_FLOOR, a["bal"] - f)
    bump_credit(a, -6 * min(days, 7))
    return fee


def owed_total(a):
    return sum(d["owed"] for d in get(a)["ious"])


def run_ious(a, users, now, log=None):
    L = get(a)
    keep = []
    for d in L["ious"]:
        lender = users.get(d["to"])
        if lender is None:
            continue
        if not d.get("late") and now >= d["due"]:
            d["late"] = True
            d["owed"] = int(d["owed"] * (1 + IOU_LATE_FEE))
            bump_credit(a, -45)
            got = take_cash(a, d["owed"])
            d["owed"] -= got
            lender["bal"] = lender.get("bal", 0) + got
            if log:
                log(f"{a.get('name', '?')} blew the due date on an IOU to {lender.get('name', '?')}. "
                    f"{got:,} got taken, {d['owed']:,} still owed")
        elif d.get("late") and a.get("bal", 0) > 0 and d["owed"] > 0:
            got = min(a["bal"], d["owed"])
            a["bal"] -= got
            d["owed"] -= got
            lender["bal"] = lender.get("bal", 0) + got
        if d["owed"] > 0:
            keep.append(d)
    L["ious"] = keep


def tick(a, users, log=None, now=None):
    now = now or time.time()
    get(a)
    run_bills(a, now)
    run_ious(a, users, now, log)
    run_red(a, now)


def earn_bonus(a):
    L = a.get("life")
    if not isinstance(L, dict):
        return 0.0
    return HOMES.get(L.get("home"), HOMES["couch"])["earn"]


def move(a, key, now=None):
    now = now or time.time()
    L = get(a)
    if key not in HOMES:
        return {"error": "that's not a place you can live"}
    if key == L["home"]:
        return {"error": "you already live there"}
    h = HOMES[key]
    if L["credit"] < h["credit"]:
        return {"error": f"the landlord ran your credit ({L['credit']}) and laughed. you need {h['credit']}+ for that place"}
    if h["move"] > a.get("bal", 0):
        return {"error": f"deposit and first month is {h['move']:,} up front and your wallet says no"}
    a["bal"] -= h["move"]
    old = L["home"]
    L["home"] = key
    return {"old": old, "cost": h["move"]}


def roll_event(a, now=None, rng=random):
    now = now or time.time()
    L = get(a)
    if now - L["event_t"] < EVENT_COOLDOWN:
        return None
    if rng.random() >= EVENT_CHANCE:
        return None
    L["event_t"] = now
    sign, kind, text, (lo, hi) = rng.choice(EVENTS)
    worth = max(0, a.get("bal", 0)) + max(0, a.get("bank", 0))
    amt = rng.randint(lo, hi) + min(4_000, int(worth * 0.015))
    if sign > 0:
        amt = rng.randint(lo, hi)
        a["bal"] = a.get("bal", 0) + amt
        return {"good": True, "text": text, "amt": amt, "bal": a["bal"]}
    half = L["insured"] and kind in ("car", "health", "home")
    if half:
        amt //= 2
    charge(a, amt)
    return {"good": False, "text": text, "amt": amt, "bal": a["bal"], "insured": half}


def lend(lender, borrower, lender_id, lender_name, amount, rate, days, now=None):
    now = now or time.time()
    L = get(borrower)
    if len(L["ious"]) >= MAX_IOUS:
        return {"error": f"they already owe {MAX_IOUS} different people. nobody should lend them anything"}
    if amount > lender.get("bal", 0):
        return {"error": "the lender doesn't have that much in their wallet anymore"}
    owed = int(amount * (1 + rate / 100))
    lender["bal"] -= amount
    borrower["bal"] = borrower.get("bal", 0) + amount
    d = {"to": str(lender_id), "to_name": lender_name, "owed": owed, "orig": amount, "rate": rate,
         "due": now + days * DAY, "t": now, "late": False}
    L["ious"].append(d)
    return {"iou": d, "lender_bal": lender["bal"], "borrower_bal": borrower["bal"]}


def repay(borrower, lender, lender_id, amount, now=None):
    now = now or time.time()
    L = get(borrower)
    mine = [d for d in L["ious"] if d["to"] == str(lender_id)]
    if not mine:
        return {"error": "you don't owe them anything. weirdly generous of you though"}
    total = sum(d["owed"] for d in mine)
    amount = min(amount, total)
    if amount > borrower.get("bal", 0):
        return {"error": "you can't pay with money you don't have. that's how you got here"}
    borrower["bal"] -= amount
    lender["bal"] = lender.get("bal", 0) + amount
    left = amount
    cleared = 0
    for d in sorted(mine, key=lambda x: x["due"]):
        p = min(left, d["owed"])
        d["owed"] -= p
        left -= p
        if d["owed"] <= 0:
            cleared += 1
            if not d.get("late") and now < d["due"]:
                bump_credit(borrower, 10)
    L["ious"] = [d for d in L["ious"] if d["owed"] > 0]
    still = sum(d["owed"] for d in L["ious"] if d["to"] == str(lender_id))
    return {"paid": amount, "cleared": cleared, "still": still, "bal": borrower["bal"]}


def forgive(borrower, lender_id):
    L = get(borrower)
    gone = sum(d["owed"] for d in L["ious"] if d["to"] == str(lender_id))
    L["ious"] = [d for d in L["ious"] if d["to"] != str(lender_id)]
    return gone


def owed_to(users, uid):
    uid = str(uid)
    out = []
    for bid, u in users.items():
        L = u.get("life")
        if not isinstance(L, dict):
            continue
        for d in L.get("ious", []):
            if d.get("to") == uid and d.get("owed", 0) > 0:
                out.append((bid, u.get("name", "someone"), d))
    return out


def has_debt(u):
    L = u.get("life") if isinstance(u.get("life"), dict) else {}
    return bool((u.get("loan") or {}).get("owed", 0) > 0 or u.get("bal", 0) < 0 or L.get("ious"))


def debt_stub(u):
    L = u.get("life") if isinstance(u.get("life"), dict) else {}
    return {"name": "deleted user", "bal": min(0, u.get("bal", 0)), "bank": 0, "loan": u.get("loan"),
            "life": {"credit": L.get("credit", START_CREDIT), "ious": L.get("ious", []), "red_t": L.get("red_t", 0)}}
