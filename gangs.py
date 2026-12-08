import random
import re
import time

CREATE_COST = 25_000
MAX_MEMBERS = 12
TURF_BONUS = 0.01
TURF_CAP = 10
JOB_WAIT = 4 * 3600
JOB_PAY = (1500, 5000)
JOB_BUST = 0.30
JOB_BUST_TAKE = 0.15
WAR_WAIT = 6 * 3600
WAR_TAKE = 0.10
WAR_TAKE_CAP = 50_000
WAR_SWING = 0.40
LOSS_STRESS = 6
BUST_STRESS = 3
NAME_RE = re.compile(r"^[A-Za-z0-9 '._-]{2,24}$")
TAG_RE = re.compile(r"^[A-Za-z0-9]{2,4}$")
WAR_LOG = 50


def all_of(g):
    gs = g.get("gangs")
    if not isinstance(gs, dict):
        gs = {}
        g["gangs"] = gs
    return gs


def wars(g):
    w = g.get("gang_wars")
    if not isinstance(w, list):
        w = []
        g["gang_wars"] = w
    return w


def disband(g, k):
    x = all_of(g).pop(k, None)
    if not x:
        return None
    users = g.get("users", {})
    for m in x["members"]:
        if isinstance(users.get(m), dict) and users[m].get("gang") == k:
            users[m].pop("gang", None)
            users[m].pop("turf_b", None)
    return x


def slug(name):
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:24] or "gang"


def find(g, text):
    text = (text or "").strip().lower()
    for k, x in all_of(g).items():
        if text in (k, x["name"].lower(), x["tag"].lower()):
            return k, x
    return None, None


def of(g, a):
    k = a.get("gang")
    x = all_of(g).get(k) if k else None
    return (k, x) if x else (None, None)


def rank(x, uid):
    uid = str(uid)
    return "leader" if x["leader"] == uid else "officer" if uid in x["officers"] else "member" if uid in x["members"] else None


def cleanup(g):
    users = g.get("users", {})
    gs = all_of(g)
    for k in list(gs):
        x = gs[k]
        x["members"] = [m for m in x["members"] if isinstance(users.get(m), dict) and users[m].get("gang") == k]
        x["officers"] = [m for m in x["officers"] if m in x["members"]]
        if not x["members"]:
            del gs[k]
            continue
        if x["leader"] not in x["members"]:
            x["leader"] = (x["officers"] or x["members"])[0]
            x["officers"] = [m for m in x["officers"] if m != x["leader"]]
    for uid, a in users.items():
        if isinstance(a, dict) and a.get("gang") and a["gang"] not in gs:
            a.pop("gang", None)


def bonus(g, a):
    k, x = of(g, a)
    return min(TURF_CAP, x["turf"]) * TURF_BONUS if x else 0.0


def create(g, a, uid, name, tag, now=None):
    now = now or time.time()
    name, tag = (name or "").strip(), (tag or "").strip().upper()
    if of(g, a)[1]:
        return {"error": "you're already in a gang. leave it first"}
    if not NAME_RE.match(name):
        return {"error": "gang names are 2-24 letters, numbers and spaces"}
    if not TAG_RE.match(tag):
        return {"error": "the tag is 2-4 letters or numbers, like `HDLM`"}
    for x in all_of(g).values():
        if x["name"].lower() == name.lower() or x["tag"] == tag:
            return {"error": "a gang with that name or tag already runs this town"}
    k = slug(name)
    while k in all_of(g):
        k += "-"
    if a.get("bal", 0) < CREATE_COST:
        return {"error": f"starting a gang costs {CREATE_COST:,} chips. you're not ready"}
    a["bal"] -= CREATE_COST
    all_of(g)[k] = {"name": name, "tag": tag, "leader": str(uid), "officers": [], "members": [str(uid)], "made": now,
                    "bank": 0, "turf": 0, "wins": 0, "losses": 0, "jobs": 0, "war_t": 0, "job_t": 0}
    a["gang"] = k
    return {"key": k, "gang": all_of(g)[k]}


def can_join(g, a, k):
    x = all_of(g).get(k)
    if not x:
        return "that gang doesn't exist anymore"
    if of(g, a)[1]:
        return "they're already repping another gang"
    if len(x["members"]) >= MAX_MEMBERS:
        return f"the gang's full ({MAX_MEMBERS} max)"
    return None


def join(g, a, uid, k):
    err = can_join(g, a, k)
    if err:
        return {"error": err}
    x = all_of(g)[k]
    x["members"].append(str(uid))
    a["gang"] = k
    return {"gang": x}


def leave(g, a, uid):
    k, x = of(g, a)
    if not x:
        return {"error": "you're not in a gang"}
    uid = str(uid)
    x["members"] = [m for m in x["members"] if m != uid]
    x["officers"] = [m for m in x["officers"] if m != uid]
    a.pop("gang", None)
    if not x["members"]:
        a["bal"] = a.get("bal", 0) + x["bank"]
        cash = x["bank"]
        del all_of(g)[k]
        return {"disbanded": True, "name": x["name"], "cash": cash}
    new = None
    if x["leader"] == uid:
        x["leader"] = (x["officers"] or x["members"])[0]
        x["officers"] = [m for m in x["officers"] if m != x["leader"]]
        new = x["leader"]
    return {"name": x["name"], "new_leader": new}


def kick(g, actor, target_uid, target):
    k, x = of(g, actor["a"])
    if not x:
        return {"error": "you're not in a gang"}
    r, t = rank(x, actor["uid"]), rank(x, target_uid)
    if t is None:
        return {"error": "they're not in your gang"}
    if r == "member" or (r == "officer" and t != "member") or str(target_uid) == str(actor["uid"]):
        return {"error": "you don't outrank them"}
    x["members"] = [m for m in x["members"] if m != str(target_uid)]
    x["officers"] = [m for m in x["officers"] if m != str(target_uid)]
    if isinstance(target, dict):
        target.pop("gang", None)
    return {"name": x["name"]}


def promote(g, a, uid, target_uid, up=True):
    k, x = of(g, a)
    if not x or rank(x, uid) != "leader":
        return {"error": "only the leader hands out stripes"}
    t = rank(x, target_uid)
    if t is None or str(target_uid) == str(uid):
        return {"error": "they need to be in your gang (and not you)"}
    target_uid = str(target_uid)
    if up and t == "officer":
        x["officers"].remove(target_uid)
        x["officers"].append(x["leader"])
        x["leader"] = target_uid
        return {"leader": True}
    if up:
        x["officers"].append(target_uid)
        return {"officer": True}
    if t != "officer":
        return {"error": "they're not an officer"}
    x["officers"].remove(target_uid)
    return {"demoted": True}


def deposit(g, a, amt):
    k, x = of(g, a)
    if not x:
        return {"error": "you're not in a gang"}
    if amt < 1 or a.get("bal", 0) < amt:
        return {"error": "you don't have that much on you"}
    a["bal"] -= amt
    x["bank"] += amt
    return {"bank": x["bank"]}


def withdraw(g, a, uid, amt):
    k, x = of(g, a)
    if not x:
        return {"error": "you're not in a gang"}
    if rank(x, uid) == "member":
        return {"error": "only the leader and officers touch the stash"}
    if amt < 1 or x["bank"] < amt:
        return {"error": f"the stash only has {x['bank']:,}"}
    x["bank"] -= amt
    a["bal"] = a.get("bal", 0) + amt
    return {"bank": x["bank"]}


def wait_left(t, wait, now):
    return max(0, int(t + wait - now))


def job(g, a, uid, now=None, roll=None):
    import mind
    now = now or time.time()
    k, x = of(g, a)
    if not x:
        return {"error": "you're not in a gang"}
    if rank(x, uid) == "member":
        return {"error": "only the leader and officers call jobs"}
    w = wait_left(x["job_t"], JOB_WAIT, now)
    if w:
        return {"error": f"the crew's laying low. next job in {w // 3600}h {(w % 3600) // 60}m"}
    x["job_t"] = now
    roll = random.random() if roll is None else roll
    users = g.get("users", {})
    if roll < JOB_BUST:
        take = int(x["bank"] * JOB_BUST_TAKE)
        x["bank"] -= take
        for m in x["members"]:
            if isinstance(users.get(m), dict):
                mind.bump(users[m], BUST_STRESS)
        return {"bust": True, "take": take, "bank": x["bank"]}
    n = len(x["members"])
    pay = sum(random.randint(*JOB_PAY) for _ in range(n))
    x["bank"] += pay
    x["jobs"] += 1
    return {"pay": pay, "bank": x["bank"], "crew": n}


def power(x):
    return len(x["members"]) * 100 + x["bank"] ** 0.5 + x["turf"] * 50


def odds(att, dfn):
    pa, pd = power(att), power(dfn)
    return pa / max(1, pa + pd)


def war(g, a, uid, target_key, now=None, roll=None):
    import mind
    now = now or time.time()
    k, x = of(g, a)
    if not x:
        return {"error": "you're not in a gang"}
    if rank(x, uid) != "leader":
        return {"error": "only the leader can start a war"}
    y = all_of(g).get(target_key)
    if not y or target_key == k:
        return {"error": "pick another gang to go after"}
    w = wait_left(x["war_t"], WAR_WAIT, now)
    if w:
        return {"error": f"your crew's still patching up. next war in {w // 3600}h {(w % 3600) // 60}m"}
    x["war_t"] = now
    chance = odds(x, y)
    roll = random.random() if roll is None else roll
    swing = (random.random() * 2 - 1) * WAR_SWING
    won = roll < min(0.9, max(0.1, chance + swing * 0.25))
    win, lose = (x, y) if won else (y, x)
    take = min(WAR_TAKE_CAP, int(lose["bank"] * WAR_TAKE))
    lose["bank"] -= take
    win["bank"] += take
    turf = 1 if lose["turf"] > 0 or won else 0
    if lose["turf"] > 0:
        lose["turf"] -= 1
    win["turf"] += turf
    win["wins"] += 1
    lose["losses"] += 1
    users = g.get("users", {})
    for m in lose["members"]:
        if isinstance(users.get(m), dict):
            mind.bump(users[m], LOSS_STRESS)
    log = wars(g)
    log.append({"t": now, "a": k, "an": x["name"], "at": x["tag"], "d": target_key, "dn": y["name"], "dt": y["tag"],
                "won": won, "take": take, "turf": turf, "odds": round(chance, 3), "by": str(uid)})
    del log[:-WAR_LOG]
    return {"won": won, "take": take, "turf": turf, "chance": chance, "them": y["name"], "us": x["name"]}
