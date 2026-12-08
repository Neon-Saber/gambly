import random
import time

DECAY = 3.0
DEBT_PRESSURE = 2.0
LATE_PRESSURE = 3.0
WITHDRAWAL_PRESSURE = 2.0
ROUGH_PATCH_PRESSURE = 1.0
REBOUND_RATE = 5.0
ANXIETY_AT = 60
HEAVY_AT = 80
HEAVY_HOURS = 6
EPISODE_HOURS = 48
BIG_LOSS_PCT = 0.25
BIG_LOSS_MIN = 200
STREAK_FROM = 4

THERAPY_WAIT = 4 * 3600
THERAPY_MIN = 400
THERAPY_PCT = 0.02
THERAPY_CAP = 5000
THERAPY_CUT = 20
THERAPY_SHORTEN = 12 * 3600
REST_WAIT = 8 * 3600
REST_CUT = 15
MEDS_COST = 1200
MEDS_HOURS = 24
MEDS_WAIT = 20 * 3600
TALK_WAIT = 2 * 3600
TALK_CUT = 8
TALK_GIVE = 4

HELP = "if any of this hits close to home for real, talking to someone helps. findahelpline.com lists free lines for every country"


def get(a):
    m = a.get("mind")
    if not isinstance(m, dict):
        m = {}
        a["mind"] = m
    m.setdefault("stress", 10.0)
    m.setdefault("t", 0)
    m.setdefault("heavy", 0.0)
    m.setdefault("rebound", 0.0)
    m.setdefault("episode_until", 0)
    m.setdefault("episodes", 0)
    m.setdefault("meds_until", 0)
    m.setdefault("meds_t", 0)
    m.setdefault("therapy_t", 0)
    m.setdefault("sessions", 0)
    m.setdefault("rest_t", 0)
    m.setdefault("talk_t", 0)
    m.setdefault("lose_streak", 0)
    return m


def clamp(m):
    m["stress"] = max(0.0, min(100.0, m["stress"]))


def bump(a, amt):
    m = get(a)
    m["stress"] += amt
    clamp(m)
    return m["stress"]


def decay_mult(a, now):
    import love
    return love.support(a, now)


def pressures(a, now):
    import life
    import vices
    out = []
    if a.get("bal", 0) < 0:
        out.append(("in the red", DEBT_PRESSURE))
    L = a.get("life") if isinstance(a.get("life"), dict) else {}
    if any(d.get("late") for d in L.get("ious", []) or []):
        out.append(("late on an IOU", LATE_PRESSURE))
    v = vices.peek(a)
    if v and v.get("addict_t") and vices.withdrawals(v, now):
        out.append(("withdrawal", WITHDRAWAL_PRESSURE))
    import love
    if love.rough(a, now):
        out.append(("relationship's rocky", ROUGH_PATCH_PRESSURE))
    return out


def in_episode(m, now):
    return m.get("episode_until", 0) > now


def tick(a, now=None):
    now = now or time.time()
    m = get(a)
    if a.get("mind_off"):
        m["t"] = now
        return m
    if not m["t"]:
        m["t"] = now
        return m
    hrs = max(0.0, (now - m["t"]) / 3600)
    m["t"] = now
    if hrs <= 0:
        return m
    push = sum(p for _, p in pressures(a, now))
    rb = min(m["rebound"], REBOUND_RATE * hrs)
    m["rebound"] -= rb
    down = DECAY * decay_mult(a, now) * (0.5 if in_episode(m, now) else 1)
    m["stress"] += (push - down) * hrs + rb
    clamp(m)
    if m["stress"] >= HEAVY_AT:
        m["heavy"] += hrs
    else:
        m["heavy"] = max(0.0, m["heavy"] - hrs * 2)
    if m["heavy"] >= HEAVY_HOURS and not in_episode(m, now):
        m["episode_until"] = now + EPISODE_HOURS * 3600
        m["episodes"] += 1
        m["heavy"] = 0.0
        m["new_episode"] = True
    return m


def state(a, now=None):
    now = now or time.time()
    m = get(a)
    if in_episode(m, now):
        return "depressed"
    if m["stress"] >= ANXIETY_AT:
        return "anxious"
    if m["stress"] >= 35:
        return "stressed"
    return "okay"


def apply(a, out, now):
    m = a.get("mind")
    if not isinstance(m, dict) or a.get("mind_off"):
        m = None
    if m is None:
        import love
        b = love.earn_bonus(a, now)
        if b:
            out["earn"] += b
            out["notes"].append("happily married")
        return
    medded = m.get("meds_until", 0) > now
    k = 0.5 if medded else 1.0
    if in_episode(m, now):
        out["earn"] -= 0.25 * k
        out["beg"] -= 0.25 * k
        out["luck"] -= 0.05 * k
        out["notes"].append("depressive episode" + (" (meds helping)" if medded else ""))
    elif m.get("stress", 0) >= ANXIETY_AT:
        out["cd"] += 0.15 * k
        out["luck"] -= 0.03 * k
        out["notes"].append("anxiety")
    import love
    b = love.earn_bonus(a, now)
    if b:
        out["earn"] += b
        out["notes"].append("happily married")


def substance(a, relief, rebound, now=None):
    if a.get("mind_off"):
        return
    m = tick(a, now)
    m["stress"] -= relief
    m["rebound"] += rebound
    clamp(m)


def on_bet(a, amount, bal_before, net, roll=None):
    if a.get("mind_off"):
        return
    m = get(a)
    if net < 0:
        m["lose_streak"] += 1
        lost = -net
        add = 0
        if lost >= BIG_LOSS_MIN and lost >= BIG_LOSS_PCT * max(1, bal_before):
            add += 6
        if m["lose_streak"] >= STREAK_FROM:
            add += 2
        m["stress"] += add
    elif net > 0:
        m["lose_streak"] = 0
        m["stress"] -= 1
    clamp(m)


def therapy_cost(a):
    return min(THERAPY_CAP, max(THERAPY_MIN, int(max(0, a.get("bal", 0)) * THERAPY_PCT)))


def left(t, wait, now):
    return max(0, int(t + wait - now))


def therapy(a, now=None):
    now = now or time.time()
    m = tick(a, now)
    w = left(m["therapy_t"], THERAPY_WAIT, now)
    if w:
        return {"error": f"your next session is in {w // 3600}h {(w % 3600) // 60}m. your therapist has other clients"}
    if m["stress"] < 20 and not in_episode(m, now):
        return {"error": "you're doing alright. therapy's still good for you, but nothing's weighing on you enough to need it right now"}
    cost = therapy_cost(a)
    if a.get("bal", 0) < cost:
        return {"error": f"a session costs {cost:,} chips and you're short. `/mind rest` and `/mind talk` are free"}
    a["bal"] -= cost
    m["therapy_t"] = now
    m["sessions"] += 1
    m["stress"] -= THERAPY_CUT
    m["heavy"] = 0.0
    shortened = 0
    if in_episode(m, now):
        shortened = min(THERAPY_SHORTEN, m["episode_until"] - now)
        m["episode_until"] -= shortened
    clamp(m)
    return {"cost": cost, "stress": m["stress"], "shortened": shortened, "over": not in_episode(m, now) and shortened > 0}


def rest(a, now=None):
    now = now or time.time()
    m = tick(a, now)
    w = left(m["rest_t"], REST_WAIT, now)
    if w:
        return {"error": f"you already took a day off. you can do it again in {w // 3600}h {(w % 3600) // 60}m"}
    m["rest_t"] = now
    m["stress"] -= REST_CUT
    m["heavy"] = max(0.0, m["heavy"] - 2)
    clamp(m)
    return {"stress": m["stress"]}


def meds(a, now=None):
    now = now or time.time()
    m = tick(a, now)
    w = left(m["meds_t"], MEDS_WAIT, now)
    if w:
        return {"error": f"you took today's dose already. next one in {w // 3600}h {(w % 3600) // 60}m"}
    if not in_episode(m, now) and m["stress"] < ANXIETY_AT:
        return {"error": "your doctor won't write a script for a good mood. come back if things get heavy"}
    if a.get("bal", 0) < MEDS_COST:
        return {"error": f"the pharmacy wants {MEDS_COST:,} chips and insurance won't cover it"}
    a["bal"] -= MEDS_COST
    m["meds_t"] = now
    m["meds_until"] = now + MEDS_HOURS * 3600
    return {"cost": MEDS_COST}


def talk(a, b, now=None):
    now = now or time.time()
    m = tick(a, now)
    w = left(m["talk_t"], TALK_WAIT, now)
    if w:
        return {"error": f"you just vented to someone. give it {w // 60 + 1}m before you trauma dump again"}
    o = tick(b, now)
    m["talk_t"] = now
    m["stress"] -= TALK_CUT
    o["stress"] -= TALK_GIVE
    clamp(m)
    clamp(o)
    return {"stress": m["stress"], "their": o["stress"]}


def word(n):
    return "calm" if n < 20 else "fine" if n < 35 else "stressed" if n < ANXIETY_AT else "anxious" if n < HEAVY_AT else "overwhelmed"
