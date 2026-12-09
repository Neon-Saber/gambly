import random
import time

import discord
from discord import Option
from discord.ext import commands

import config_schema as cfgschema
import perms
import store
import mind as md
import vices as vx
from casino_kit import Kit, bar

ALLOW = {"mind", "therapy", "rest", "meds", "partner", "relationship", "help", "balance", "profile", "stats", "status", "vstatus", "revive", "rehab", "deletemydata", "report",
         "Report Message", "close-ticket", "leaderboard", "rank", "levels", "games", "achievements",
         "inventory", "shop", "vshop", "collection"}
STAFF_TOPS = {"mod", "casino", "admin", "owner", "setup"}
async def item_auto(ctx):
    t = (ctx.value or "").lower()
    out = [discord.OptionChoice(name=f"{it['label']} · {it['price']:,}", value=k) for k, it in vx.ITEMS.items()
           if not t or t in it["label"].lower() or t in k]
    return out[:25]
HABIT_ICON = {"drug": "💊", "alcohol": "🍺", "nicotine": "🚬"}


def pick(item):
    item = (item or "").lower().strip().replace(" ", "_").replace("-", "_")
    item = vx.OLD_KEYS.get(item, vx.OLD_LABELS.get(item, item))
    if item in vx.ITEMS:
        return item
    norm = {k: it["label"].lower().replace(" ", "_").replace("-", "_") for k, it in vx.ITEMS.items()}
    for k, lab in norm.items():
        if lab == item:
            return k
    if len(item) >= 3:
        hits = [k for k, lab in norm.items() if lab.startswith(item)] or [k for k, lab in norm.items() if item in lab]
        if len(hits) == 1:
            return hits[0]
    return None


def split_buy(text):
    words = (text or "").split()
    for n in range(len(words), 0, -1):
        k = pick(" ".join(words[:n]))
        if not k:
            continue
        rest = words[n:]
        qty = 1
        if rest and rest[0].isdigit():
            qty = int(rest[0])
            rest = rest[1:]
        return k, qty, " ".join(rest) or None
    return None, 1, None


async def flavor_auto(ctx):
    k = pick(ctx.options.get("item") or "")
    fl = vx.ITEMS[k].get("flavors", []) if k else sorted({f for it in vx.ITEMS.values() for f in it.get("flavors", [])})
    t = (ctx.value or "").lower()
    return [f for f in fl if t in f.lower()][:25]


def organ_line(n):
    n = int(n)
    tag = "fine" if n >= 80 else "seen better days" if n >= 60 else "pretty wrecked" if n >= 30 else "on its way out"
    return f"{bar(n, 100)} {n}/100 · {tag}"


class Denied(commands.CheckFailure):
    pass


def fmt_left(secs):
    secs = int(max(0, secs))
    h, m = secs // 3600, (secs % 3600) // 60
    return f"{h}h {m}m" if h else f"{max(1, m)}m"


def is_staff(member):
    try:
        return perms.tier_of(member) >= perms.CASINO_TIER or "dealer" in perms.sides(member)
    except Exception:
        return False


class RiskyUse(discord.ui.View):
    def __init__(self, cog, owner, item, chance):
        super().__init__(timeout=30)
        self.cog, self.owner, self.item, self.chance = cog, owner, item, chance
        self.message = None

    async def interaction_check(self, i):
        if i.user.id != self.owner.id:
            await i.response.send_message("get your own stash", ephemeral=True)
            return False
        return True

    async def on_timeout(self):
        for c in self.children:
            c.disabled = True
        if self.message:
            try:
                await self.message.edit(content="you stared at it for 30 seconds and put it back. growth.", view=self)
            except discord.HTTPException:
                pass

    @discord.ui.button(label="send it", style=discord.ButtonStyle.danger)
    async def go(self, b, i):
        for c in self.children:
            c.disabled = True
        text = await self.cog.do_use(i.user, self.cog.kit.space_of(i), self.item)
        await i.response.edit_message(content=text, view=self)

    @discord.ui.button(label="nah, I'm good", style=discord.ButtonStyle.secondary)
    async def stop_it(self, b, i):
        for c in self.children:
            c.disabled = True
        await i.response.edit_message(content="smart. you put it away and drank some water like an adult.", view=self)


class Vices(commands.Cog):
    vice = discord.SlashCommandGroup("vice", "booze, smokes and drugs. buffs now, problems later")

    def __init__(self, bot):
        self.bot = bot
        self.kit = Kit(bot)
        self.c = bot.casino
        bot.add_check(self.dead_check)

    def cog_unload(self):
        self.bot.remove_check(self.dead_check)

    def enabled(self, space):
        if not isinstance(getattr(space, "id", None), int):
            return True
        return self.c.get_guild_cfg(self.c.loadCfg(), space).get("vices_enabled", True)

    async def dead_check(self, ctx):
        cmd = ctx.command
        if cmd is None:
            return True
        name, top = cmd.name, cmd.qualified_name.split()[0]
        if name in ALLOW or top in STAFF_TOPS or name in perms.MOD_TIERS or name in perms.CASINO_CMDS \
                or name in perms.HOST_CMDS:
            return True
        space = self.c.get_space(ctx)
        if not self.enabled(space):
            return True
        econ = self.c.loadEcon(self.c.econ_file_for(space))
        u = (econ.get(str(space.id)) or {}).get("users", {}).get(str(ctx.author.id))
        if not u or not vx.is_dead(u):
            return True
        msg = (f"💀 you're dead ({u['vices'].get('cause') or 'nobody knows how'}). you're back in "
               f"**{fmt_left(vx.dead_left(u))}**, unless somebody likes you enough to `/revive` you")
        if isinstance(ctx, discord.ApplicationContext):
            await ctx.respond(msg, ephemeral=True)
        else:
            await ctx.send(msg)
        raise Denied()

    async def off_reply(self, ctx, space):
        if self.enabled(space):
            return False
        await self.kit.reply(ctx, content="this server went sober. vices are off", ephemeral=True)
        return True

    async def _shop(self, ctx):
        e = discord.Embed(title="🍸 The Back Room", color=0x2B2D31,
                          description="it all messes with your stats.\n"
                                      "everything builds a habit, and quitting cold means withdrawal. booze eats your liver, "
                                      "smokes eat your lungs, and if you go too hard too fast you wake up in the hospital.")
        for kind, label in (("drug", "💊 pills & powder"), ("roids", "💉 gear"), ("weed", "🌿 weed"), ("alcohol", "🍺 liquor"), ("smoke", "🚬 cigarettes"),
                            ("vape", "💨 disposables"), ("pouch", "🫧 nicotine"), ("patch", "🩹 quitting"), ("misc", "🛒 back counter")):
            lines = []
            for key, it in vx.ITEMS.items():
                if it["kind"] != kind:
                    continue
                cost = []
                if it.get("liver"):
                    cost.append("liver")
                if it.get("lungs"):
                    cost.append("lungs")
                if it.get("strain", 0) >= 25:
                    cost.append("hits hard")
                lines.append(f"{it['emoji']} **{it['label']}** · {self.kit.chips(it['price'])}\n"
                             f"╰ {it['blurb']}" + (f" · *costs you: {', '.join(cost)}*" if cost else "")
                             + (f"\n╰ *{' · '.join(it['flavors'])}*" if it.get("flavors") else ""))
            name = f"{label} · one every {vx.KIND_WAIT[kind] // 60}m, pace yourself" if vx.KIND_WAIT[kind] else f"{label} · no habit, no wait"
            chunk = []
            for ln in lines:
                if chunk and len("\n".join(chunk + [ln])) > 1024:
                    e.add_field(name=name, value="\n".join(chunk), inline=False)
                    name, chunk = "\u200b", []
                chunk.append(ln)
            if chunk:
                e.add_field(name=name, value="\n".join(chunk), inline=False)
        e.add_field(name="🧠 side effects", value="the more hooked you are, the less each hit does (down to 60%). drugs and smokes "
                    "take the edge off your stress, then it comes back worse later. gear is hard on your heart and your head. "
                    "buying pills, powder, gear or weed has a small chance the cops are watching: stash seized, fine on top. "
                    "pick a vape flavor when you buy, or you get whatever's on the shelf", inline=False)
        e.add_field(name="🏥 treatment", value=f"`/vice rehab` cuts every habit in half and patches your organs up. "
                    f"costs 5% of your wallet ({self.kit.chips(vx.REHAB_MIN)} min, {self.kit.chips(vx.REHAB_CAP)} max) "
                    f"and keeps you clean for {vx.REHAB_SECS // 3600}h whether you like it or not", inline=False)
        if len(e) > 5800 or len(e.fields) > 25:
            e.description = e.description[:200]
        e.set_footer(text="/vice buy · /vice use · /vice status · /vice rehab")
        await self.kit.reply(ctx, embed=e)

    async def _buy(self, ctx, item, qty, flav=None):
        space = self.c.get_space(ctx)
        if await self.off_reply(ctx, space):
            return
        item = pick(item)
        if not item:
            return await self.kit.reply(ctx, content="the Back Room doesn't carry that. check `/vice shop`", ephemeral=True)
        fl = vx.flavor(item, flav)
        if fl is False:
            return await self.kit.reply(ctx, content=f"**{vx.ITEMS[item]['label']}** comes in: {', '.join(vx.ITEMS[item]['flavors'])}", ephemeral=True)
        if self.c.is_banned(ctx.author, space):
            return await self.kit.reply(ctx, content="the house banned you. you know what you did", ephemeral=True)
        out = {}

        def fn(a):
            out["err"] = vx.buy(a, item, qty, flav=fl)
            out["bal"] = a["bal"]
            out["have"] = vx.get(a)["inv"].get(item, 0)
        await self.kit.with_account(space, ctx.author, fn)
        it = vx.ITEMS[item]
        if isinstance(out["err"], dict):
            b = out["err"]
            self.c.log_event(space.name, f"{ctx.author.display_name} got busted buying {item} (fined {b['fine']:,})")
            return await self.kit.reply(ctx, content=(f"🚓 the Back Room was a sting. cops took your {qty}x **{it['label']}** "
                                                      f"({self.kit.chips(b['cost'])} gone) and fined you {self.kit.chips(b['fine'])} on top. "
                                                      f"wallet: {self.kit.chips(out['bal'])}"))
        if out["err"]:
            return await self.kit.reply(ctx, content=out["err"], ephemeral=True)
        self.c.log_event(space.name, f"{ctx.author.display_name} bought {qty}x {item} ({self.kit.chips(it['price'] * qty)})")
        name = f"{it['label']}** ({fl})" if fl else f"{it['label']}**"
        await self.kit.reply(ctx, content=f"{it['emoji']} your plug slides you {qty}x **{name} for {self.kit.chips(it['price'] * qty)}. no receipt. "
                                          f"you've got {out['have']} now. wallet: {self.kit.chips(out['bal'])}")

    async def do_use(self, member, space, item):
        out = {}

        def fn(a):
            out.update(vx.use(a, item))
            out["bal"] = a["bal"]
            v = vx.get(a)
            out["addict"] = v["addict"].get(vx.ITEMS[item].get("habit") or "nicotine", 0)
            out["organs"] = dict(v["organs"])
            out["flav"] = vx.flavor_of(a, item)
        await self.kit.with_account(space, member, fn)
        if out.get("error"):
            return out["error"]
        it = vx.ITEMS[item]
        if out.get("died"):
            why = {"liver failure": "your liver finally quit. you collapsed and woke up in the ICU",
                   "lung failure": "your lungs gave out halfway through a cough. you woke up on a ventilator",
                   "heart attack": "your heart just stopped. paramedics got it going again in the back of the ambulance"}[out["died"]]
            self.c.log_event(space.name, f"{member.display_name} died ({out['died']}) and lost {self.kit.chips(out['lost'])}")
            return (f"💀 **{out['died']}.** {why}. you're out for **{fmt_left(vx.DEATH_SECS)}**, and the hospital took "
                    f"{self.kit.chips(out['lost'])}.\nyour friends can `/revive` you sooner")
        if out.get("overdose"):
            self.c.log_event(space.name, f"{member.display_name} overdosed on {item} and lost {self.kit.chips(out['lost'])}")
            return (f"🚑 one more **{it['label']}** was one too many. you hit the floor and woke up in the ER. "
                    f"you're out for **{fmt_left(vx.DEATH_SECS)}**, and the ambulance ride alone cost {self.kit.chips(out['lost'])}.\n"
                    f"if you have friends, they can `/revive` you sooner.")
        if out.get("misc"):
            return self.misc_line(it, out)
        if out.get("patch"):
            return (f"{it['emoji']} patch is on. no nic fits for {it['mins'] // 60}h, and your nicotine habit is down to "
                    f"**{int(out['addict'])}**. keep going, it gets easier")
        if out.get("bad_trip"):
            lines = [f"{it['emoji']} **bad trip.** the walls are breathing and they don't like you. -{abs(out['power']) * 100:.0f}% success for {it['mins']}m"]
        else:
            lines = [f"{it['emoji']} **{it['label']}**" + (f" ({out['flav']})" if out.get("flav") else "") + f": {it['blurb']}."]
        if out.get("weak") and not out.get("bad_trip"):
            lines.append(f"📉 you've built up a tolerance. it only hit about {out['power'] / it['power'] * 100:.0f}% as hard")
        if out["risk"]:
            lines.append(f"⚠️ your heart's doing something weird. that was a {out['risk'] * 100:.0f}% risk. maybe sit down for a bit")
        if out["addict"] >= 70:
            lines.append(f"🪝 you're hooked on {vx.HABITS[it['habit']]} for real now. `/vice rehab` is there when you're ready")
        elif out["addict"] >= 40:
            lines.append(f"🪝 you're starting to need {vx.HABITS[it['habit']]}, not want it. go too long without and you'll feel it")
        if it.get("liver") and out["organs"]["liver"] < 15:
            lines.append("🫀 **your liver is about to fail.** one more bad night and it's over. `/vice rehab`")
        elif it.get("liver") and out["organs"]["liver"] < 60:
            lines.append("🫀 your liver's filing a complaint. ending up in the ER is more likely now")
        if it.get("lungs") and out["organs"]["lungs"] < 15:
            lines.append("🫁 **your lungs are about to give out.** keep this up and you won't wake up from the next coughing fit")
        elif it.get("lungs") and out["organs"]["lungs"] < 60:
            lines.append("🫁 you cough like a 70-year-old trucker now. everything takes longer")
        return "\n".join(lines)

    def misc_line(self, it, out):
        e, lab = it["emoji"], it["label"]
        if it.get("instant") == "lotto":
            if out["won"] >= 20_000:
                return f"{e} **JACKPOT.** you scratched off {self.kit.chips(out['won'])}. quit your job. don't actually"
            if out["won"]:
                return f"{e} you scratched off {self.kit.chips(out['won'])}. not retirement money, but it's something"
            return f"{e} nothing. you scratched it so hard you went through the cardboard"
        if it.get("instant") == "giftcard":
            if out["won"]:
                return f"{e} the cashier didn't even look. it went through for {self.kit.chips(out['won'])}"
            return f"{e} \"this card expired in 2019, sir.\" the line behind you saw everything"
        if it.get("instant") == "mystery":
            if out.get("got_item"):
                g = vx.ITEMS[out["got_item"]]
                return f"{e} you tore it open and found a {g['emoji']} **{g['label']}**. it's in your stash now"
            if out.get("won"):
                return f"{e} under three layers of packing peanuts: {self.kit.chips(out['won'])}"
            return f"{e} it's a brick. somebody put a brick in a box and sold it to you"
        if out.get("dud"):
            return f"{e} *click. click. click.* the **{lab}** isn't feeling it today"
        if out.get("taken"):
            return f"{e} a guy recognized the **{lab}** on your hand and took it back. you didn't argue"
        return f"{e} **{lab}**: {it['blurb']}."

    async def _use(self, ctx, item):
        space = self.c.get_space(ctx)
        if await self.off_reply(ctx, space):
            return
        item = pick(item)
        if not item:
            return await self.kit.reply(ctx, content="you can't use that. check `/vice shop` for what you can ruin yourself with", ephemeral=True)
        econ = self.c.loadEcon(self.c.econ_file_for(space))
        a = self.c.acct(econ, space, ctx.author)
        err = vx.check_use(a, item)
        if err:
            return await self.kit.reply(ctx, content=err, ephemeral=True)
        chance = vx.preview(a, item)
        if chance > 0:
            view = RiskyUse(self, ctx.author, item, chance)
            return await self.kit.reply(ctx, content=f"⚠️ you've had a LOT. another **{vx.ITEMS[item]['label']}** right now is a "
                                                     f"**{chance * 100:.0f}%** chance of an ambulance ride. still want it?", view=view)
        await self.kit.reply(ctx, content=await self.do_use(ctx.author, space, item))

    async def _status(self, ctx, who):
        who = who or ctx.author
        space = self.c.get_space(ctx)
        econ = self.c.loadEcon(self.c.econ_file_for(space))
        a = self.c.acct(econ, space, who)
        now = time.time()
        v = vx.tick(a, now)
        m = vx.mods(a, now)
        dead = v["dead_until"] > now
        worst = max(v["addict"].values())
        low = min(v["organs"].values())
        color = 0x4F545C if dead else 0xE74C3C if worst >= 70 or low < 30 else 0xF1C40F if worst >= 40 or low < 60 else 0x2ECC71
        e = discord.Embed(title=f"🩺 {who.display_name}'s chart", color=color)
        if dead:
            e.description = f"💀 **dead** ({v['cause']}). back in {fmt_left(v['dead_until'] - now)}"
        elif v["rehab_until"] > now:
            e.description = f"🏥 in rehab for another {fmt_left(v['rehab_until'] - now)}. apple juice and group therapy till then"
        wd = vx.withdrawals(v, now)
        habits = []
        for h, lvl in v["addict"].items():
            if lvl < 1:
                continue
            tag = " · **withdrawal, feels like hell**" if h in wd else ""
            habits.append(f"{HABIT_ICON[h]} {vx.HABITS[h]} {bar(int(lvl), 100)} {int(lvl)}{tag}")
        e.add_field(name="habits", value="\n".join(habits) or "clean as a whistle. suspicious", inline=False)
        e.add_field(name="🫀 liver", value=organ_line(v["organs"]["liver"]), inline=True)
        e.add_field(name="🫁 lungs", value=organ_line(v["organs"]["lungs"]), inline=True)
        extra = vx.liver_extra(v, now)
        r = vx.risk(v["strain"], extra)
        e.add_field(name="how hard you've been going", value=f"{bar(int(min(v['strain'], 100)), 100)} {int(v['strain'])}"
                    + (f" · {r * 100:.0f}% ER risk on the next one" if r else ""), inline=False)
        if v["drunk"]:
            e.add_field(name="drunk", value="🍺" * v["drunk"] + (" · do NOT do crime like this" if v["drunk"] >= vx.CRASH_FROM else ""), inline=True)
        fx = [f"{x['label']} · {fmt_left(x['until'] - now)}" for x in v["effects"]]
        e.add_field(name="in your system", value="\n".join(fx) or "nothing", inline=True)
        if len(v["grind"]) >= vx.BURNOUT_AT - 3:
            e.add_field(name="😮‍💨 running on fumes", value=f"{len(v['grind'])} shifts in the last 3h. take a break before you burn out", inline=False)
        shown = {k: m[k] for k in ("luck", "earn", "beg", "cd")}
        e.add_field(name="your numbers right now", value=(f"luck {shown['luck'] * 100:+.0f}% · earnings x{shown['earn']:.2f} · "
                                             f"beg x{shown['beg']:.2f} · cooldowns x{shown['cd']:.2f}"), inline=False)
        if who == ctx.author:
            fls = v.get("flav") or {}
            inv = ", ".join(f"{vx.ITEMS[k]['emoji']} {vx.ITEMS[k]['label']}" + (f" ({fls[k]})" if fls.get(k) else "") + f" x{n}"
                            for k, n in v["inv"].items() if k in vx.ITEMS)
            e.add_field(name="stash", value=inv or "empty. probably for the best", inline=False)
        mm = md.tick(a, now)
        if not a.get("mind_off"):
            e.add_field(name="🧠 head", value=f"{bar(int(mm['stress']), 100)} {int(mm['stress'])} · {md.word(mm['stress'])}"
                        + (" · **depressive episode**" if md.in_episode(mm, now) else "") + " · `/mind` for more", inline=False)
        e.set_footer(text=f"times you've died: {v['deaths']}")
        await self.kit.reply(ctx, embed=e, ephemeral=who == ctx.author and isinstance(ctx, discord.ApplicationContext))

    async def _revive(self, ctx, target):
        if not self.c.need_guild(ctx):
            return await self.kit.reply(ctx, content="you can't do CPR through a DM. reviving is server only", ephemeral=True)
        space = ctx.guild
        if await self.off_reply(ctx, space):
            return
        if target.id == ctx.author.id:
            return await self.kit.reply(ctx, content="you can't revive yourself. that's not how being dead works", ephemeral=True)
        if target.bot:
            return await self.kit.reply(ctx, content="bots don't die. we just get rebooted", ephemeral=True)
        staff = is_staff(ctx.author)
        out = {}
        f = self.c.econ_file_for(space)
        async with store.locked(f):
            econ = self.c.loadEcon(f)
            a = self.c.acct(econ, space, ctx.author)
            b = self.c.acct(econ, space, target)
            now = time.time()
            va, vb = vx.tick(a, now), vx.tick(b, now)
            if va["dead_until"] > now:
                out["err"] = "you're dead too. two corpses can't help each other"
            elif vb["dead_until"] <= now:
                out["err"] = f"{target.display_name} isn't dead. stop slapping them"
            elif not staff and now - va["last_revive"] < vx.REVIVE_WAIT:
                out["err"] = f"you're still sweaty from the last one. try again in {fmt_left(vx.REVIVE_WAIT - (now - va['last_revive']))}"
            elif not staff and a["bal"] < vx.REVIVE_COST:
                out["err"] = f"a revive costs {self.kit.chips(vx.REVIVE_COST)} in shady medical supplies and you can't afford it"
            else:
                if not staff:
                    a["bal"] -= vx.REVIVE_COST
                    va["last_revive"] = now
                vx.revive(b, now)
                self.c.save(econ, f)
        if out.get("err"):
            return await self.kit.reply(ctx, content=out["err"], ephemeral=True)
        self.c.log_event(space.name, f"{ctx.author.display_name} revived {target.display_name}" + (" (staff)" if staff else ""))
        await self.kit.reply(ctx, content=f"💉 {ctx.author.mention} hit {target.mention} with the paddles. they're back. "
                                          + random.choice(["they owe you one", "say thank you", "try not to do that again"])
                                          + ("" if staff else f" ({self.kit.chips(vx.REVIVE_COST)} in supplies)"))

    async def _rehab(self, ctx):
        space = self.c.get_space(ctx)
        if await self.off_reply(ctx, space):
            return
        out = {}

        def fn(a):
            out.update(vx.rehab(a))
            out["bal"] = a["bal"]
        await self.kit.with_account(space, ctx.author, fn)
        if out.get("error"):
            return await self.kit.reply(ctx, content=out["error"], ephemeral=True)
        self.c.log_event(space.name, f"{ctx.author.display_name} checked into rehab ({self.kit.chips(out['cost'])})")
        e = discord.Embed(title="🏥 checked into rehab", color=0x3498DB,
                          description=f"good for you, honestly. every habit gets cut in half, your liver and lungs "
                                      f"get a break, and you're off everything for **{vx.REHAB_SECS // 3600}h**. the beds are terrible.")
        e.add_field(name="the bill", value=self.kit.chips(out["cost"]), inline=True)
        e.add_field(name="wallet", value=self.kit.chips(out["bal"]), inline=True)
        await self.kit.reply(ctx, embed=e)

    async def _toggle(self, ctx, on):
        if not self.c.need_guild(ctx):
            return await self.kit.reply(ctx, content="that's a server thing, not a DM thing", ephemeral=True)
        if perms.tier_of(ctx.author) < 6:
            return await self.kit.reply(ctx, content="floor managers and up. nice try", ephemeral=True)
        async with store.locked(cfgschema.CFG_FILE):
            cfg = self.c.loadCfg()
            self.c.get_guild_cfg(cfg, ctx.guild)["vices_enabled"] = on
            self.c.saveCfg(cfg)
        self.c.log_event(ctx.guild.name, f"{ctx.author.display_name} turned vices {'on' if on else 'off'}")
        await self.kit.reply(ctx, content=("vices are **on**. the Back Room is open" if on else
                                           "vices are **off**. the Back Room's closed, nobody can buy or use anything, and the dead get to play again"))

    async def _crisis(self, ctx):
        if random.random() >= vx.CRISIS_CHANCE or ctx.command is None:
            return
        top = ctx.command.qualified_name.split()[0]
        if top in STAFF_TOPS or ctx.command.name in ALLOW:
            return
        space = self.c.get_space(ctx)
        if not self.enabled(space):
            return
        out = {}

        def fn(a):
            r = vx.maybe_crisis(a, roll=0)
            if r:
                out.update(r)
                out["bal"] = a["bal"]
        try:
            await self.kit.with_account(space, ctx.author, fn)
        except Exception as e:
            print(f"[vices] crisis failed: {e}")
            return
        if not out:
            return
        c = out["crisis"]
        text = (f"🚗 **midlife crisis.** {ctx.author.mention} {c['title']}. {c['text']}"
                + (f"\nthat set you back {self.kit.chips(out['take'])}." if out["take"] else ""))
        self.c.log_event(space.name, f"{ctx.author.display_name} had a midlife crisis ({c['key']}, -{self.kit.chips(out['take'])})")
        try:
            if isinstance(ctx, discord.ApplicationContext):
                await ctx.send_followup(text)
            else:
                await ctx.send(text)
        except discord.HTTPException:
            pass

    @commands.Cog.listener()
    async def on_application_command_completion(self, ctx):
        await self._crisis(ctx)

    @commands.Cog.listener()
    async def on_command_completion(self, ctx):
        await self._crisis(ctx)

    @vice.command(name="shop", description="the Back Room. booze, smokes and drugs")
    async def shop(self, ctx):
        await self._shop(ctx)

    @vice.command(name="buy", description="buy something you shouldn't")
    async def buy(self, ctx, item: Option(str, "what", autocomplete=item_auto),
                  amount: Option(int, "how many (1-20)", min_value=1, max_value=20, required=False) = 1,
                  flavor: Option(str, "vape flavor", required=False, autocomplete=flavor_auto) = None):
        await self._buy(ctx, item, amount, flavor)

    @vice.command(name="use", description="hit something from your stash")
    async def use(self, ctx, item: Option(str, "what", autocomplete=item_auto)):
        await self._use(ctx, item)

    @vice.command(name="status", description="your habits, liver, lungs and whether you're dead")
    async def status(self, ctx, user: Option(discord.Member, "who", required=False) = None):
        await self._status(ctx, user)

    @vice.command(name="rehab", description="get clean. halves your habits and patches your organs")
    async def rehab(self, ctx):
        await self._rehab(ctx)

    @vice.command(name="toggle", description="open or close the back room for this server (floor manager+)")
    async def toggle(self, ctx, state: Option(str, "on or off", choices=["on", "off"])):
        await self._toggle(ctx, state == "on")

    @commands.slash_command(name="revive", description="drag a dead player back to life")
    async def revive(self, ctx, user: Option(discord.Member, "who")):
        await self._revive(ctx, user)

    @commands.command(name="vshop", aliases=["vices"], help="the Back Room. booze, smokes and drugs")
    async def vshop_cmd(self, ctx):
        await self._shop(ctx)

    @commands.command(name="vbuy", help="buy something you shouldn't. vbuy <item> [amount] [flavor]")
    async def vbuy_cmd(self, ctx, *, text: str):
        item, amount, flav = split_buy(text)
        await self._buy(ctx, item or text, amount, flav)

    @commands.command(name="vuse", aliases=["drink", "smoke", "vape", "take", "pin"], help="hit something from your stash")
    async def vuse_cmd(self, ctx, *, item: str):
        await self._use(ctx, item)

    @commands.command(name="vstatus", aliases=["health"], help="your habits, liver, lungs and whether you're dead")
    async def vstatus_cmd(self, ctx, user: discord.Member = None):
        await self._status(ctx, user)

    @commands.command(name="rehab", help="get clean. halves your habits and patches your organs")
    async def rehab_cmd(self, ctx):
        await self._rehab(ctx)

    @commands.command(name="revive", help="drag a dead player back to life")
    async def revive_cmd(self, ctx, user: discord.Member):
        await self._revive(ctx, user)

    @commands.command(name="vicetoggle", help="open or close the back room for this server (floor manager+)")
    async def vicetoggle_cmd(self, ctx, state: str):
        if state.lower() not in ("on", "off"):
            return await ctx.send("`on` or `off`. pick one")
        await self._toggle(ctx, state.lower() == "on")


def setup(bot):
    bot.add_cog(Vices(bot))
