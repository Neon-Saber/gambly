import hashlib
import math
import os
import random
import time

import discord
from discord import Option
from discord.ext import commands

import life
import vices
from casino_kit import Kit
from cogs.economy_plus import bump_quests, fmt_wait

GIGS = {
    "deliver": {"emoji": "🛵", "title": "GrubRunner delivery", "wait": 1200, "pay": (60, 180), "drive": True,
                "lines": ["dropped off 3 burritos to a guy who opened the door shirtless",
                          "delivered sushi to a dorm and got tipped in exposure",
                          "ran a pizza up 6 flights because the elevator's been broken since 2019",
                          "delivered one (1) soda to a man who lives across the street from the store",
                          "brought 40 nuggets to a house party at 3am and got offered a beer pong spot"],
                "events": [(1.8, "the customer tipped like they were laundering money"),
                           (0, "they marked it 'never arrived' while literally holding the bag. you got nothing"),
                           (1.4, "a dog chased you two blocks. you were faster. hazard pay"),
                           (0.5, "you ate some of the fries and they docked you for it")]},
    "rideshare": {"emoji": "🚗", "title": "RydeShare", "wait": 1500, "pay": (80, 220), "drive": True,
                  "lines": ["drove a guy to the airport who talked about crypto the entire time",
                            "picked up a bachelorette party. you know too much now",
                            "drove a dude 4 minutes to a bar he could see from his house",
                            "gave a ride to someone who whispered 'follow that car'. you did not",
                            "drove a grandma to bingo. she tipped in butterscotch and cash"],
                  "events": [(-0.6, "a passenger threw up in the back seat. cleaning fee came out of your pocket"),
                             (2.5, "your passenger was a minor celebrity. huge tip and a signed napkin"),
                             (0.3, "1-star review for 'bad vibes'. the app cut your pay"),
                             (1.5, "surge pricing hit. you're basically a CEO now")]},
    "repo": {"emoji": "🚛", "title": "repo man", "wait": 2400, "pay": (150, 400), "drive": True,
             "lines": ["towed a leased BMW from a guy who 'definitely made the payment'",
                       "repossessed a jet ski in the middle of a pool party",
                       "hooked up a food truck mid lunch rush. people booed",
                       "took back a minivan with three car seats and a lot of regret"],
             "events": [(0.4, "the owner chased you down the block in a bathrobe and you dropped half the paperwork"),
                        (1.7, "there was cash in the glovebox. finder's fee"),
                        (-0.5, "the owner's cousin is a lawyer. you paid to make it go away")]},
    "scrap": {"emoji": "🔩", "title": "scrapping", "wait": 600, "pay": (20, 90),
              "lines": ["dragged a dead washing machine to the scrapyard",
                        "collected 400 cans from behind a frat house",
                        "sold a shopping cart full of hubcaps, no questions asked",
                        "stripped a busted microwave for parts",
                        "hauled an old radiator out of your landlord's basement"],
              "events": [(-0.4, "cut your hand on a rusty pipe. the tetanus shot wasn't free"),
                         (3, "found something vintage in the pile worth way more than scrap"),
                         (0.5, "the scrapyard guy lowballed you and you just took it")]},
    "oddjob": {"emoji": "🧰", "title": "odd jobs", "wait": 900, "pay": (40, 160),
               "lines": ["walked six dogs at once and only lost one of them for a minute",
                         "wore a hot dog costume outside a car dealership for 4 hours",
                         "sat in a focus group about new chip flavors",
                         "helped someone carry a couch up a spiral staircase",
                         "built a bunk bed from instructions in a language that doesn't exist",
                         "sold plasma and got a free cookie",
                         "babysat twins. one of them is evil",
                         "waited in line 6 hours for a sneaker drop for a rich kid",
                         "did a stranger's taxes off a YouTube tutorial",
                         "mowed a lawn shaped like a sad triangle"],
               "events": [(2, "they liked you so much they paid double"),
                          (0.5, "they 'forgot their wallet'. you got half"),
                          (1.3, "you got a tip and a slice of cake")]},
    "stream": {"emoji": "📺", "title": "streaming", "wait": 1800, "pay": (0, 120),
               "lines": ["streamed for 3 hours to 4 viewers, 2 of them bots",
                         "did a 'just chatting' stream and just... chatted",
                         "played a horror game and screamed so loud a neighbor called",
                         "rated viewers' setups and roasted every single one",
                         "speedran a game badly and called it 'a vibe'"],
               "events": [(15, "a clip of you went viral. donations are pouring in"),
                          (0, "you forgot to unmute for 2 hours. nobody told you"),
                          (2, "a whale dropped a fat donation and made you say their name 50 times")]},
}
GIG_EVENT_CHANCE = 0.3
VIRAL_ODDS = 0.04

FLIPS = {
    "beater": {"label": "a 2006 sedan with a 'minor' rattle", "cost": 1_500, "range": (0.5, 1.7)},
    "sedan": {"label": "a lightly used SUV with one weird smell", "cost": 6_000, "range": (0.6, 1.55)},
    "sports": {"label": "a sports car with a suspicious past", "cost": 20_000, "range": (0.5, 1.65)},
}
FLIP_WAIT = 3600

RACE_WAIT = 600
RACE_WIN = 0.47
RACE_MAX = 100_000
RIVALS = ["a kid in his mom's Civic", "a guy whose spoiler is bigger than his car", "a soccer mom who does NOT play around",
          "a retired stunt driver with nothing to lose", "a pizza guy on the clock", "some dude in a rented Lambo"]

CONTRACTS = [
    {"tier": 1, "name": "scare off a rival food truck", "odds": 0.80, "pay": (400, 800), "heat": 1},
    {"tier": 1, "name": "collect a debt for the loan shark", "odds": 0.72, "pay": (500, 1_000), "heat": 1},
    {"tier": 1, "name": "repo a lambo from a crypto bro", "odds": 0.70, "pay": (600, 1_100), "heat": 1},
    {"tier": 1, "name": "drive a 'package' across town. don't open it", "odds": 0.68, "pay": (650, 1_200), "heat": 1},
    {"tier": 2, "name": "steal the getaway car for someone else's heist", "odds": 0.55, "pay": (1_400, 2_600), "heat": 2},
    {"tier": 2, "name": "swap a crooked mayor's briefcase at a fundraiser", "odds": 0.52, "pay": (1_600, 3_000), "heat": 2},
    {"tier": 2, "name": "lift a hard drive from a tech CEO's mansion", "odds": 0.50, "pay": (1_800, 3_200), "heat": 2},
    {"tier": 2, "name": "rig the city's hot dog eating contest", "odds": 0.58, "pay": (1_200, 2_200), "heat": 1},
    {"tier": 3, "name": "hit an armored truck on the freeway", "odds": 0.38, "pay": (3_500, 6_000), "heat": 3},
    {"tier": 3, "name": "boost a yacht right out of the marina", "odds": 0.34, "pay": (4_000, 6_500), "heat": 3},
    {"tier": 3, "name": "clean out a cartel accountant's safe house", "odds": 0.32, "pay": (4_500, 7_000), "heat": 3},
]
REP_FOR_TIER = {1: 0, 2: 5, 3: 15}
CONTRACT_WAIT = 2700
GEAR_PCT = 0.10
HEAT_DECAY = 1800
HEAT_MAX = 5
BUST_BASE = 0.15
BUST_PER_STAR = 0.10
BAIL_PCT = 0.08
BAIL_MIN = 300
BAIL_CAP = 25_000
JAIL_SECS = 1200
BRIBE_PER_STAR = 1_500
CONTRACT_LINES_WIN = ["clean. nobody saw a thing", "you were in and out before the coffee got cold",
                      "messy, loud, and somehow it worked", "the fixer says that's the smoothest job he's seen all week"]
CONTRACT_LINES_FAIL = ["it went sideways fast", "your getaway driver took a wrong turn into a cop's driveway",
                       "turns out they had cameras. a lot of cameras", "someone talked"]

STOCKS = {
    "GRUB": {"name": "GrubRunner", "base": 60, "vol": 0.25, "blurb": "the delivery app that's never made a profit"},
    "RYDE": {"name": "RydeShare", "base": 45, "vol": 0.22, "blurb": "taxis but your driver has a podcast"},
    "BONK": {"name": "Bonkcoin", "base": 5, "vol": 0.80, "blurb": "a meme coin with a dog on it. what could go wrong"},
    "SLCK": {"name": "Slick Petroleum", "base": 120, "vol": 0.12, "blurb": "oil. boring, reliable, kinda evil"},
    "MEGA": {"name": "MegaMart", "base": 90, "vol": 0.10, "blurb": "big box store where dreams go to die"},
    "SHRK": {"name": "Shark Capital", "base": 200, "vol": 0.18, "blurb": "the loan shark went public somehow"},
    "NEON": {"name": "Neon Casinos", "base": 150, "vol": 0.20, "blurb": "betting on the house. galaxy brain"},
    "FIZZ": {"name": "Fizzle Energy", "base": 25, "vol": 0.35, "blurb": "energy drinks with 'legal' amounts of caffeine"},
}
TICK = 900
FEE = 0.02
MAX_SHARES = 100_000
SALT = hashlib.sha256((os.getenv("GAMBLY_DATA_KEY") or "gambly-market").encode()).hexdigest()[:16]
SPARK = "▁▂▃▄▅▆▇█"


def tick_now(now=None):
    return int((now or time.time()) // TICK)


def price(sym, tick=None):
    s = STOCKS[sym]
    tick = tick_now() if tick is None else tick
    r = random.Random(f"{SALT}:{sym}")
    p1, p2 = r.uniform(0, 6.283), r.uniform(0, 6.283)
    per1, per2 = r.uniform(40, 120), r.uniform(8, 30)
    n = random.Random(f"{SALT}:{sym}:{tick}").gauss(0, 1)
    x = s["vol"] * (0.9 * math.sin(6.283 * tick / per1 + p1) + 0.5 * math.sin(6.283 * tick / per2 + p2) + 0.35 * n)
    return max(0.01, round(s["base"] * math.exp(x), 2))


def spark(sym, n=12):
    t = tick_now()
    vals = [price(sym, t - i) for i in range(n - 1, -1, -1)]
    lo, hi = min(vals), max(vals)
    if hi - lo < 1e-9:
        return SPARK[3] * n
    return "".join(SPARK[int((v - lo) / (hi - lo) * 7)] for v in vals)


def hs(a):
    h = a.get("hustle")
    if not isinstance(h, dict):
        h = {}
        a["hustle"] = h
    h.setdefault("last", {})
    h.setdefault("heat", 0.0)
    h.setdefault("heat_t", 0)
    h.setdefault("rep", 0)
    h.setdefault("jail", 0)
    h.setdefault("done", 0)
    return h


def heat(a, now=None):
    now = now or time.time()
    h = hs(a)
    return max(0.0, h["heat"] - (now - h["heat_t"]) / HEAT_DECAY)


def add_heat(a, n, now=None):
    now = now or time.time()
    h = hs(a)
    h["heat"] = min(HEAT_MAX, heat(a, now) + n)
    h["heat_t"] = now


def stars(n):
    full = int(math.ceil(n - 0.05)) if n > 0.05 else 0
    return "⭐" * full + "☆" * (HEAT_MAX - full)


def jailed(a, now=None):
    return hs(a)["jail"] - (now or time.time())


def gig_left(a, key, wait, now=None):
    now = now or time.time()
    return hs(a)["last"].get(key, 0) + wait * vices.mods(a, now)["cd"] - now


def run_gig(a, key, uid, rebirth, now=None, roll=None):
    now = now or time.time()
    g = GIGS[key]
    out = {}
    j = jailed(a, now)
    if j > 0:
        out["jail"] = j
        return out
    left = gig_left(a, key, g["wait"], now)
    if left > 0:
        out["left"] = left
        return out
    h = hs(a)
    h["last"][key] = now
    if g.get("drive"):
        lost = vices.drunk_crash(a, now)
        if lost is not None:
            out["crash"] = lost
            return out
    vm = vices.mods(a, now)
    base = random.randint(*g["pay"])
    line = random.choice(g["lines"])
    ev = None
    roll = random.random() if roll is None else roll
    if key == "stream" and roll < VIRAL_ODDS:
        ev = g["events"][0]
    elif roll < GIG_EVENT_CHANCE:
        pool = g["events"][1:] if key == "stream" else g["events"]
        ev = random.choice(pool)
    mult = ev[0] if ev else 1
    if key == "stream" and mult == 15:
        base = max(base, 60)
    if mult >= 0:
        value = int(base * mult * rebirth * vm["earn"])
    else:
        value = -life.fine(a, int(base * -mult))
    if value >= 0:
        a["bal"] += value
    h["done"] += 1
    bump_quests(a, uid, "hustle")
    out.update(value=value, line=line, event=ev[1] if ev else None, bal=a["bal"], burnt=vices.grind(a, now),
               notes=vm["notes"])
    return out


def flip(a, tier, uid=None, now=None):
    now = now or time.time()
    f = FLIPS[tier]
    out = {}
    j = jailed(a, now)
    if j > 0:
        return {"jail": j}
    left = gig_left(a, "flip", FLIP_WAIT, now)
    if left > 0:
        return {"left": left}
    if a["bal"] < f["cost"]:
        return {"poor": f["cost"]}
    hs(a)["last"]["flip"] = now
    m = random.uniform(*f["range"])
    sold = int(f["cost"] * m)
    a["bal"] += sold - f["cost"]
    hs(a)["done"] += 1
    if uid:
        bump_quests(a, uid, "hustle")
    out.update(cost=f["cost"], sold=sold, mult=m, bal=a["bal"])
    return out


def race(a, amount, now=None, roll=None):
    now = now or time.time()
    j = jailed(a, now)
    if j > 0:
        return {"jail": j}
    left = gig_left(a, "race", RACE_WAIT, now)
    if left > 0:
        return {"left": left}
    if amount <= 0 or amount > a["bal"]:
        return {"poor": amount}
    hs(a)["last"]["race"] = now
    lost = vices.drunk_crash(a, now)
    if lost is not None:
        return {"crash": lost}
    roll = random.random() if roll is None else roll
    win = roll < RACE_WIN
    a["bal"] += amount if win else -amount
    add_heat(a, 1, now)
    return {"win": win, "rival": random.choice(RIVALS), "bal": a["bal"], "heat": heat(a, now)}


def board(a, now=None, rng=None):
    rep = hs(a)["rep"]
    ok = [c for c in CONTRACTS if rep >= REP_FOR_TIER[c["tier"]]]
    rng = rng or random
    return rng.sample(ok, min(3, len(ok)))


def do_contract(a, c, uid, rebirth, now=None, roll=None, bust_roll=None):
    now = now or time.time()
    j = jailed(a, now)
    if j > 0:
        return {"jail": j}
    left = gig_left(a, "contract", CONTRACT_WAIT, now)
    if left > 0:
        return {"left": left}
    gear = int(c["pay"][1] * GEAR_PCT)
    if a["bal"] < gear:
        return {"poor": gear}
    h = hs(a)
    h["last"]["contract"] = now
    a["bal"] -= gear
    vm = vices.mods(a, now)
    hot = heat(a, now)
    odds = max(0.05, min(0.95, c["odds"] - 0.05 * hot + vm["luck"]))
    roll = random.random() if roll is None else roll
    out = {"gear": gear, "odds": odds}
    if roll < odds:
        pay = int(random.randint(*c["pay"]) * rebirth * vm["earn"])
        a["bal"] += pay
        h["rep"] += 2 if c["tier"] == 3 else 1
        add_heat(a, c["heat"], now)
        h["done"] += 1
        bump_quests(a, uid, "hustle")
        out.update(win=True, pay=pay, line=random.choice(CONTRACT_LINES_WIN))
    else:
        bust = BUST_BASE + BUST_PER_STAR * hot
        add_heat(a, c["heat"], now)
        bust_roll = random.random() if bust_roll is None else bust_roll
        out.update(win=False, line=random.choice(CONTRACT_LINES_FAIL))
        if bust_roll < bust:
            bail = max(BAIL_MIN, min(BAIL_CAP, int(max(0, a["bal"]) * BAIL_PCT)))
            life.fine(a, bail)
            h["jail"] = now + JAIL_SECS
            h["heat"], h["heat_t"] = 0.0, now
            out.update(busted=True, bail=bail)
    out.update(bal=a["bal"], heat=heat(a, now), rep=h["rep"], burnt=vices.grind(a, now))
    return out


def bribe(a, now=None):
    now = now or time.time()
    hot = heat(a, now)
    if hot < 0.05:
        return {"error": "you've got zero heat. bribing a cop for nothing is just donating"}
    cost = int(math.ceil(hot) * BRIBE_PER_STAR)
    if a["bal"] < cost:
        return {"error": f"the cop wants {cost:,} chips and you don't have it. lay low and let it cool off"}
    a["bal"] -= cost
    h = hs(a)
    h["heat"], h["heat_t"] = 0.0, now
    return {"cost": cost, "bal": a["bal"]}


def holdings(a):
    s = a.get("stocks")
    if not isinstance(s, dict):
        s = {}
        a["stocks"] = s
    return s


def buy_stock(a, sym, qty, now=None):
    if sym not in STOCKS:
        return {"error": "that ticker doesn't exist. check `/stocks market`"}
    if qty < 1:
        return {"error": "buy at least 1 share"}
    pos = holdings(a).get(sym, {"qty": 0, "cost": 0})
    if pos["qty"] + qty > MAX_SHARES:
        return {"error": f"you can't hold more than {MAX_SHARES:,} shares of one company. the SEC is watching. allegedly"}
    p = price(sym, tick_now(now))
    cost = int(math.ceil(p * qty * (1 + FEE)))
    if cost > a["bal"]:
        return {"error": f"{qty:,} {sym} costs {cost:,} chips with the broker fee. your wallet says no"}
    a["bal"] -= cost
    holdings(a)[sym] = {"qty": pos["qty"] + qty, "cost": pos["cost"] + cost}
    return {"price": p, "cost": cost, "qty": holdings(a)[sym]["qty"], "bal": a["bal"]}


def sell_stock(a, sym, qty, now=None):
    pos = holdings(a).get(sym)
    if sym not in STOCKS or not pos or pos["qty"] <= 0:
        return {"error": "you don't own any of that"}
    qty = pos["qty"] if qty is None else qty
    if qty < 1 or qty > pos["qty"]:
        return {"error": f"you've got {pos['qty']:,} shares. sell between 1 and that"}
    p = price(sym, tick_now(now))
    got = int(math.floor(p * qty * (1 - FEE)))
    basis = int(pos["cost"] * qty / pos["qty"])
    left = pos["qty"] - qty
    if left:
        holdings(a)[sym] = {"qty": left, "cost": pos["cost"] - basis}
    else:
        holdings(a).pop(sym)
    a["bal"] += got
    return {"price": p, "got": got, "profit": got - basis, "qty": qty, "left": left, "bal": a["bal"]}


class ContractBoard(discord.ui.View):
    def __init__(self, cog, owner, picks):
        super().__init__(timeout=90)
        self.cog, self.owner, self.picks = cog, owner, picks
        self.message = None
        self.done = False
        for i, c in enumerate(picks):
            b = discord.ui.Button(label=f"take #{i + 1}", style=[discord.ButtonStyle.success, discord.ButtonStyle.primary,
                                                                  discord.ButtonStyle.danger][c["tier"] - 1])
            b.callback = self._go(c)
            self.add_item(b)

    def _go(self, c):
        async def cb(i):
            if i.user.id != self.owner.id:
                return await i.response.send_message("get your own fixer", ephemeral=True)
            if self.done:
                return await i.response.defer()
            self.done = True
            for x in self.children:
                x.disabled = True
            text = await self.cog.run_contract(i.user, self.cog.kit.space_of(i), c)
            await i.response.edit_message(content=text, embed=None, view=None)
            self.stop()
        return cb

    async def on_timeout(self):
        if not self.done and self.message:
            try:
                await self.message.edit(content="you left the fixer on read. the jobs went to someone else", embed=None, view=None)
            except discord.HTTPException:
                pass


class Hustles(commands.Cog):
    hustle = discord.SlashCommandGroup("hustle", "side gigs, shady contracts and other ways to pay rent")
    stocks = discord.SlashCommandGroup("stocks", "a totally real stock market full of totally real companies")

    def __init__(self, bot):
        self.bot = bot
        self.kit = Kit(bot)
        self.c = bot.casino

    async def _acct(self, ctx, fn):
        space = self.c.get_space(ctx)
        if self.c.is_banned(ctx.author, space):
            await self.kit.reply(ctx, content="the house banned you. you know what you did", ephemeral=True)
            return None
        return await self.kit.with_account(space, ctx.author, fn)

    async def _gig(self, ctx, key):
        uid = str(ctx.author.id)
        rb = self.c.rebirth_mult
        out = await self._acct(ctx, lambda a: run_gig(a, key, uid, rb(a)))
        if out is None:
            return
        g = GIGS[key]
        if "jail" in out:
            return await self.kit.reply(ctx, content=f"🚔 you're in county for another **{fmt_wait(out['jail'])}**. no hustling from a cell", ephemeral=True)
        if "left" in out:
            return await self.kit.reply(ctx, content=f"{g['emoji']} you just did that. try again in **{fmt_wait(out['left'])}**", ephemeral=True)
        if "crash" in out:
            return await self.kit.reply(ctx, content=f"🚑 you went to work drunk and wrapped the car around a pole. you're out for a while "
                                                      f"and the hospital took {self.kit.chips(out['crash'])}. don't drink and drive, even in a fake casino")
        v = out["value"]
        money = f"+{self.kit.chips(v)}" if v >= 0 else f"-{self.kit.chips(-v)}"
        e = discord.Embed(title=f"{g['emoji']} {g['title']}", color=0x3BD671 if v > 0 else 0xED4245 if v < 0 else 0xF5C542,
                          description=f"you {out['line']}." + (f"\n**{out['event']}.**" if out["event"] else "")
                                      + f"\n\n{money} · wallet {self.kit.chips(out['bal'])}")
        if out["notes"]:
            e.set_footer(text="under the influence of: " + ", ".join(out["notes"]))
        if out["burnt"]:
            e.add_field(name="😮‍💨 burnt out", value="you've been hustling nonstop. -25% on earnings for an hour")
        await self.kit.reply(ctx, embed=e)

    async def run_contract(self, member, space, c):
        uid = str(member.id)
        rb = self.c.rebirth_mult
        out = await self.kit.with_account(space, member, lambda a: do_contract(a, c, uid, rb(a)))
        if "jail" in out:
            return f"🚔 you're locked up for another **{fmt_wait(out['jail'])}**"
        if "left" in out:
            return f"the fixer's not picking up. try again in **{fmt_wait(out['left'])}**"
        if "poor" in out:
            return f"you need {self.kit.chips(out['poor'])} for gear and you're short. come back with money"
        top = f"**{c['name']}**\ngear cost you {self.kit.chips(out['gear'])} · odds were {int(out['odds'] * 100)}%\n\n"
        if out["win"]:
            self.c.log_event(space.name, f"{member.display_name} pulled off a contract: {c['name']} (+{out['pay']:,})")
            text = top + f"✅ {out['line']}. **+{self.kit.chips(out['pay'])}**"
        else:
            text = top + f"❌ {out['line']}. the gear's gone."
            if out.get("busted"):
                self.c.log_event(space.name, f"{member.display_name} got busted on a contract (bail {out['bail']:,})")
                text += (f"\n🚔 **BUSTED.** bail was {self.kit.chips(out['bail'])} and you're stuck in county for "
                         f"**{fmt_wait(JAIL_SECS)}**. your heat's wiped at least")
        text += f"\n\nwanted {stars(out['heat'])} · rep {out['rep']} · wallet {self.kit.chips(out['bal'])}"
        if out.get("burnt"):
            text += "\n😮‍💨 you're burnt out. -25% on earnings for an hour"
        return text

    async def _contracts(self, ctx):
        space = self.c.get_space(ctx)
        if self.c.is_banned(ctx.author, space):
            return await self.kit.reply(ctx, content="the house banned you. you know what you did", ephemeral=True)
        econ = self.c.loadEcon(self.c.econ_file_for(space))
        a = self.c.acct(econ, space, ctx.author)
        j = jailed(a)
        if j > 0:
            return await self.kit.reply(ctx, content=f"🚔 you're in county for another **{fmt_wait(j)}**. the fixer doesn't do prison visits", ephemeral=True)
        left = gig_left(a, "contract", CONTRACT_WAIT)
        if left > 0:
            return await self.kit.reply(ctx, content=f"the fixer's not picking up. try again in **{fmt_wait(left)}**", ephemeral=True)
        picks = board(a)
        rep = hs(a)["rep"]
        hot = heat(a)
        e = discord.Embed(title="📞 the fixer has work", color=0x2B2D31,
                          description="pick one. gear costs 10% of the top payout up front, win or lose. "
                                      "every job adds heat, and heat makes everything harder.")
        for i, c in enumerate(picks):
            odds = max(0.05, min(0.95, c["odds"] - 0.05 * hot))
            e.add_field(name=f"#{i + 1} · {'💰' * c['tier']} {c['name']}",
                        value=f"pays {self.kit.chips(c['pay'][0])}-{self.kit.chips(c['pay'][1])} · ~{int(odds * 100)}% · +{c['heat']}⭐",
                        inline=False)
        nxt = next((t for t in (2, 3) if rep < REP_FOR_TIER[t]), None)
        e.set_footer(text=f"wanted {stars(hot)} · rep {rep}" + (f" · bigger jobs at {REP_FOR_TIER[nxt]} rep" if nxt else ""))
        await self.kit.reply(ctx, embed=e, view=ContractBoard(self, ctx.author, picks))

    async def _flip(self, ctx, tier):
        tier = (tier or "beater").lower()
        if tier not in FLIPS:
            return await self.kit.reply(ctx, content="beater, sedan or sports. pick a lot", ephemeral=True)
        uid = str(ctx.author.id)
        out = await self._acct(ctx, lambda a: flip(a, tier, uid))
        if out is None:
            return
        if "jail" in out:
            return await self.kit.reply(ctx, content=f"🚔 you're in county for another **{fmt_wait(out['jail'])}**", ephemeral=True)
        if "left" in out:
            return await self.kit.reply(ctx, content=f"you're still trying to offload the last one. **{fmt_wait(out['left'])}**", ephemeral=True)
        if "poor" in out:
            return await self.kit.reply(ctx, content=f"that one's {self.kit.chips(out['poor'])} and your wallet's light", ephemeral=True)
        f = FLIPS[tier]
        net = out["sold"] - out["cost"]
        if out["mult"] < 0.8:
            how = random.choice(["it was a flood car. the carpet was still wet", "the transmission died on the test drive. you sold it for parts"])
        elif out["mult"] < 1.1:
            how = random.choice(["sold it on marketplace for about what you paid. 'is this still available' x40", "broke about even. the buyer paid in exact change"])
        else:
            how = random.choice(["a guy who thinks 'needs TLC' means 'tender loving care' paid full asking", "detailed it, slapped on new rims, doubled down on the lies. profit",
                                 "sold it to a teenager whose parents had no idea"])
        e = discord.Embed(title="🚙 flipped a car", color=0x3BD671 if net > 0 else 0xED4245,
                          description=f"bought {f['label']} for {self.kit.chips(out['cost'])}.\n{how}.\n\n"
                                      f"sold for {self.kit.chips(out['sold'])} · {'+' if net >= 0 else '-'}{self.kit.chips(abs(net))} · wallet {self.kit.chips(out['bal'])}")
        await self.kit.reply(ctx, embed=e)

    async def _race(self, ctx, raw):
        amt = await self.kit.parse(ctx, raw)
        if amt is None:
            return
        if amt > RACE_MAX:
            return await self.kit.reply(ctx, content=f"nobody's racing for more than {self.kit.chips(RACE_MAX)}. pink slips are a myth", ephemeral=True)
        out = await self._acct(ctx, lambda a: race(a, amt))
        if out is None:
            return
        if "jail" in out:
            return await self.kit.reply(ctx, content=f"🚔 you're in county for another **{fmt_wait(out['jail'])}**", ephemeral=True)
        if "left" in out:
            return await self.kit.reply(ctx, content=f"your engine's still smoking. **{fmt_wait(out['left'])}**", ephemeral=True)
        if "poor" in out:
            return await self.kit.reply(ctx, content="you don't have that kind of money", ephemeral=True)
        if "crash" in out:
            return await self.kit.reply(ctx, content=f"🚑 drunk street racing went exactly how you'd think. hospital, bill was {self.kit.chips(out['crash'])}")
        if out["win"]:
            text = f"🏁 you smoked {out['rival']} off the line. **+{self.kit.chips(amt)}**"
        else:
            text = f"🏁 {out['rival']} left you in the dust. **-{self.kit.chips(amt)}**"
        await self.kit.reply(ctx, content=text + f"\nthe cops heard it though. wanted {stars(out['heat'])} · wallet {self.kit.chips(out['bal'])}")

    async def _bribe(self, ctx):
        out = await self._acct(ctx, lambda a: bribe(a))
        if out is None:
            return
        if out.get("error"):
            return await self.kit.reply(ctx, content=out["error"], ephemeral=True)
        await self.kit.reply(ctx, content=f"🍩 you slipped a cop {self.kit.chips(out['cost'])} and a box of donuts. heat's gone. wallet {self.kit.chips(out['bal'])}")

    async def _status(self, ctx):
        space = self.c.get_space(ctx)
        econ = self.c.loadEcon(self.c.econ_file_for(space))
        a = self.c.acct(econ, space, ctx.author)
        h = hs(a)
        now = time.time()
        e = discord.Embed(title=f"📋 {ctx.author.display_name}'s hustle", color=0x2B2D31)
        e.add_field(name="wanted", value=stars(heat(a, now)), inline=True)
        e.add_field(name="rep", value=str(h["rep"]), inline=True)
        e.add_field(name="jobs done", value=f"{h['done']:,}", inline=True)
        if jailed(a, now) > 0:
            e.description = f"🚔 in county for another {fmt_wait(jailed(a, now))}"
        waits = dict((k, g["wait"]) for k, g in GIGS.items())
        waits.update(flip=FLIP_WAIT, race=RACE_WAIT, contract=CONTRACT_WAIT)
        names = {"race": "streetrace", "contract": "contracts"}
        lines = []
        for k, w in waits.items():
            left = gig_left(a, k, w, now)
            lines.append(f"`{names.get(k, k)}` " + ("✅ ready" if left <= 0 else f"⏳ {fmt_wait(left)}"))
        e.add_field(name="what's ready", value="\n".join(lines), inline=False)
        await self.kit.reply(ctx, embed=e, ephemeral=isinstance(ctx, discord.ApplicationContext))

    @hustle.command(name="deliver", description="deliver food for GrubRunner. tips not guaranteed")
    async def deliver(self, ctx):
        await self._gig(ctx, "deliver")

    @hustle.command(name="rideshare", description="drive strangers around for RydeShare")
    async def rideshare(self, ctx):
        await self._gig(ctx, "rideshare")

    @hustle.command(name="repo", description="tow cars from people who stopped paying")
    async def repo(self, ctx):
        await self._gig(ctx, "repo")

    @hustle.command(name="scrap", description="haul junk to the scrapyard for pocket change")
    async def scrap(self, ctx):
        await self._gig(ctx, "scrap")

    @hustle.command(name="oddjob", description="random odd jobs. dog walking, couch moving, plasma, whatever")
    async def oddjob(self, ctx):
        await self._gig(ctx, "oddjob")

    @hustle.command(name="stream", description="go live and pray for donations")
    async def stream(self, ctx):
        await self._gig(ctx, "stream")

    @hustle.command(name="flip", description="buy a junk car, lie about it, sell it")
    async def flip_cmd(self, ctx, lot: Option(str, "which lot", choices=[discord.OptionChoice(name=f"{k} ({v['cost']:,})", value=k) for k, v in FLIPS.items()])):
        await self._flip(ctx, lot)

    @hustle.command(name="streetrace", description="race a stranger for money. cops will hear")
    async def streetrace(self, ctx, amount: Option(str, "how much (or 'all')")):
        await self._race(ctx, amount)

    @hustle.command(name="contracts", description="call the fixer for shady jobs. big money, big heat")
    async def contracts(self, ctx):
        await self._contracts(ctx)

    @hustle.command(name="bribe", description="pay off a cop to drop your wanted level")
    async def bribe_cmd(self, ctx):
        await self._bribe(ctx)

    @hustle.command(name="status", description="your heat, rep and what's off cooldown")
    async def status(self, ctx):
        await self._status(ctx)

    @commands.command(name="deliver")
    async def deliver_p(self, ctx):
        await self._gig(ctx, "deliver")

    @commands.command(name="rideshare", aliases=["ryde"])
    async def rideshare_p(self, ctx):
        await self._gig(ctx, "rideshare")

    @commands.command(name="repo", aliases=["tow"])
    async def repo_p(self, ctx):
        await self._gig(ctx, "repo")

    @commands.command(name="scrap")
    async def scrap_p(self, ctx):
        await self._gig(ctx, "scrap")

    @commands.command(name="oddjob", aliases=["odd"])
    async def oddjob_p(self, ctx):
        await self._gig(ctx, "oddjob")

    @commands.command(name="stream")
    async def stream_p(self, ctx):
        await self._gig(ctx, "stream")

    @commands.command(name="flipcar")
    async def flip_p(self, ctx, lot: str = "beater"):
        await self._flip(ctx, lot)

    @commands.command(name="streetrace", aliases=["srace"])
    async def race_p(self, ctx, amount: str):
        await self._race(ctx, amount)

    @commands.command(name="contracts", aliases=["fixer"])
    async def contracts_p(self, ctx):
        await self._contracts(ctx)

    @commands.command(name="bribe")
    async def bribe_p(self, ctx):
        await self._bribe(ctx)

    @commands.command(name="hustle", aliases=["heat"])
    async def status_p(self, ctx):
        await self._status(ctx)

    async def _market(self, ctx):
        t = tick_now()
        e = discord.Embed(title="📈 the stock market", color=0x2B2D31,
                          description="prices move every 15 minutes. the broker takes 2% each way. none of this is financial advice, "
                                      "it's fake money in a discord bot")
        for sym, s in STOCKS.items():
            p, prev, hour = price(sym, t), price(sym, t - 1), price(sym, t - 4)
            ch = (p - prev) / prev * 100
            e.add_field(name=f"{'🟢' if ch >= 0 else '🔴'} {sym} · {s['name']}",
                        value=f"**{p:,.2f}** ({ch:+.1f}%, 1h {(p - hour) / hour * 100:+.1f}%)\n`{spark(sym)}`\n*{s['blurb']}*", inline=True)
        nxt = (t + 1) * TICK - time.time()
        e.set_footer(text=f"next move in {fmt_wait(nxt)}")
        await self.kit.reply(ctx, embed=e)

    async def _buy(self, ctx, sym, qty):
        sym = (sym or "").upper()
        out = await self._acct(ctx, lambda a: buy_stock(a, sym, qty))
        if out is None:
            return
        if out.get("error"):
            return await self.kit.reply(ctx, content=out["error"], ephemeral=True)
        await self.kit.reply(ctx, content=f"📈 bought {qty:,} **{sym}** at {out['price']:,.2f}. {self.kit.chips(out['cost'])} with the fee. "
                                          f"you own {out['qty']:,} now. wallet {self.kit.chips(out['bal'])}")

    async def _sell(self, ctx, sym, raw):
        sym = (sym or "").upper()
        raw = (raw or "all").lower().replace(",", "")
        if raw != "all" and not raw.isdigit():
            return await self.kit.reply(ctx, content="give me a number of shares or `all`", ephemeral=True)
        qty = None if raw == "all" else int(raw)
        out = await self._acct(ctx, lambda a: sell_stock(a, sym, qty))
        if out is None:
            return
        if out.get("error"):
            return await self.kit.reply(ctx, content=out["error"], ephemeral=True)
        pr = out["profit"]
        mood = "diamond hands paid off" if pr > 0 else "you bought high and sold low. classic" if pr < 0 else "broke even. thrilling"
        await self.kit.reply(ctx, content=f"📉 sold {out['qty']:,} **{sym}** at {out['price']:,.2f} for {self.kit.chips(out['got'])}. "
                                          f"{'+' if pr >= 0 else '-'}{self.kit.chips(abs(pr))}, {mood}. wallet {self.kit.chips(out['bal'])}")

    async def _portfolio(self, ctx):
        space = self.c.get_space(ctx)
        econ = self.c.loadEcon(self.c.econ_file_for(space))
        a = self.c.acct(econ, space, ctx.author)
        hold = {k: v for k, v in (a.get("stocks") or {}).items() if k in STOCKS and v.get("qty")}
        e = discord.Embed(title=f"💼 {ctx.author.display_name}'s portfolio", color=0x2B2D31)
        if not hold:
            e.description = "nothing. you're not invested in anything, including yourself. `/stocks market` to start"
            return await self.kit.reply(ctx, embed=e)
        t = tick_now()
        total = paid = 0
        for sym, pos in hold.items():
            val = int(price(sym, t) * pos["qty"] * (1 - FEE))
            total += val
            paid += pos["cost"]
            d = val - pos["cost"]
            e.add_field(name=f"{sym} × {pos['qty']:,}", value=f"worth {self.kit.chips(val)}\n{'🟢 +' if d >= 0 else '🔴 -'}{self.kit.chips(abs(d))}", inline=True)
        d = total - paid
        e.description = f"if you sold everything right now: **{self.kit.chips(total)}** ({'+' if d >= 0 else '-'}{self.kit.chips(abs(d))})"
        await self.kit.reply(ctx, embed=e)

    @stocks.command(name="market", description="what everything's trading at")
    async def market(self, ctx):
        await self._market(ctx)

    @stocks.command(name="buy", description="buy shares. what could go wrong")
    async def sbuy(self, ctx, ticker: Option(str, "which company", choices=[discord.OptionChoice(name=f"{k} · {v['name']}", value=k) for k, v in STOCKS.items()]),
                   shares: Option(int, "how many", min_value=1, max_value=MAX_SHARES)):
        await self._buy(ctx, ticker, shares)

    @stocks.command(name="sell", description="sell shares, hopefully for more than you paid")
    async def ssell(self, ctx, ticker: Option(str, "which company", choices=[discord.OptionChoice(name=f"{k} · {v['name']}", value=k) for k, v in STOCKS.items()]),
                    shares: Option(str, "how many, or 'all'", required=False) = "all"):
        await self._sell(ctx, ticker, shares)

    @stocks.command(name="portfolio", description="what you own and how bad it's going")
    async def portfolio(self, ctx):
        await self._portfolio(ctx)

    @commands.command(name="stocks", aliases=["market"])
    async def market_p(self, ctx):
        await self._market(ctx)

    @commands.command(name="sbuy")
    async def sbuy_p(self, ctx, ticker: str, shares: int):
        await self._buy(ctx, ticker, shares)

    @commands.command(name="ssell")
    async def ssell_p(self, ctx, ticker: str, shares: str = "all"):
        await self._sell(ctx, ticker, shares)

    @commands.command(name="portfolio", aliases=["pf"])
    async def portfolio_p(self, ctx):
        await self._portfolio(ctx)


def setup(bot):
    bot.add_cog(Hustles(bot))
