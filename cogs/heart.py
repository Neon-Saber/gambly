import time

import discord
from discord import Option
from discord.ext import commands

import love
import mind
import store
from casino_kit import Kit, bar

DATE_CHOICES = [discord.OptionChoice(name=f"{d['label']} ({d['cost']:,})", value=k) for k, d in love.DATES.items()]
RING_CHOICES = [discord.OptionChoice(name=f"{r['label']} ({r['cost']:,})", value=k) for k, r in love.RINGS.items()]


def hm(secs):
    secs = int(max(0, secs))
    h, m = secs // 3600, (secs % 3600) // 60
    return f"{h}h {m}m" if h else f"{max(1, m)}m"


class Ask(discord.ui.View):
    def __init__(self, cog, space, asker, target, kind, ring=None):
        super().__init__(timeout=300)
        self.cog, self.space, self.asker, self.target, self.kind, self.ring = cog, space, asker, target, kind, ring
        self.msg = None

    async def interaction_check(self, i):
        if i.user.id != self.target.id:
            await i.response.send_message("this isn't your moment", ephemeral=True)
            return False
        return True

    async def on_timeout(self):
        for b in self.children:
            b.disabled = True
        if self.msg:
            try:
                await self.msg.edit(content=f"⌛ {self.target.display_name} left {self.asker.display_name} on read", view=self)
            except discord.HTTPException:
                pass

    def done(self):
        self.stop()
        for b in self.children:
            b.disabled = True

    @discord.ui.button(label="yes", style=discord.ButtonStyle.success, emoji="💞")
    async def yes(self, button, i):
        out = await self.cog.pair_up(self.space, self.asker, self.target, self.kind, self.ring)
        self.done()
        if out.get("error"):
            return await i.response.edit_message(content=f"❌ {out['error']}", view=self)
        if self.kind == "date":
            text = (f"💞 **{self.target.display_name} said yes.** {self.asker.mention} and {self.target.mention} are officially a thing. "
                    f"take each other out with `/date night` or the spark fades")
        else:
            r = out["ring"]
            text = (f"💍 **{self.target.display_name} said YES.** {self.asker.mention} and {self.target.mention} are married. "
                    f"{r['emoji']} {r['label']}. you both earn 5% more while the spark's alive, and you take the edge off each other's stress")
        await i.response.edit_message(content=text, view=self)

    @discord.ui.button(label="no", style=discord.ButtonStyle.secondary)
    async def no(self, button, i):
        self.done()
        if self.kind == "marry":
            await self.cog.ouch(self.space, self.asker, 10)
        msg = "said no. brutal" if self.kind == "date" else "said no to the ring. in front of everyone. the ring stays in your pocket"
        await i.response.edit_message(content=f"💔 {self.target.display_name} {msg}", view=self)


class Heart(commands.Cog):
    mind_g = discord.SlashCommandGroup("mind", "stress, anxiety, depression and taking care of your head")
    date_g = discord.SlashCommandGroup("date", "find someone, take them out, try not to mess it up")
    marry_g = discord.SlashCommandGroup("marry", "put a ring on it (or take it off)")

    def __init__(self, bot):
        self.bot = bot
        self.kit = Kit(bot)
        self.c = bot.casino
        self.seen = {}

    def space(self, ctx):
        return self.c.get_space(ctx)

    async def two(self, space, x, y, fn):
        f = self.c.econ_file_for(space)
        async with store.locked(f):
            econ = self.c.loadEcon(f)
            a = self.c.acct(econ, space, x)
            b = self.c.acct(econ, space, y)
            out = fn(a, b)
            if not (isinstance(out, dict) and out.get("error")):
                self.c.save(econ, f)
        return out

    async def ouch(self, space, who, amt):
        await self.kit.with_account(space, who, lambda a: mind.bump(a, amt))

    async def pair_up(self, space, asker, target, kind, ring):
        now = time.time()
        if kind == "date":
            def fn(a, b):
                err = love.pair(a, b, asker.id, target.id, asker.display_name, target.display_name, now)
                return {"error": err} if err else {}
        else:
            def fn(a, b):
                return love.marry(a, b, asker.id, target.id, ring, now)
        out = await self.two(space, asker, target, fn)
        if not out.get("error"):
            self.c.log_event(space.name, f"{asker.display_name} and {target.display_name} " + ("started dating" if kind == "date" else "got married"))
        return out

    async def off(self, ctx, key):
        if ctx.guild is None or self.c.get_guild_cfg(self.c.loadCfg(), ctx.guild).get(key, True):
            return False
        what = "the stress and mental health stuff is" if key == "mind_enabled" else "dating and marriage are"
        await self.kit.reply(ctx, content=f"{what} turned off in this server", ephemeral=True)
        return True

    def guild_only(self, ctx):
        return ctx.guild is not None

    async def need_guild(self, ctx):
        if ctx.guild is None:
            await self.kit.reply(ctx, content="romance is a server thing. you need someone to date", ephemeral=True)
            return True
        if self.c.is_banned(ctx.author, self.space(ctx)):
            await self.kit.reply(ctx, content="the house banned you. you know what you did", ephemeral=True)
            return True
        return False

    def partner_member(self, ctx, a):
        L = love.peek(a)
        return ctx.guild.get_member(int(L["with"])) if L and ctx.guild else None

    async def _mind(self, ctx, who):
        if await self.off(ctx, "mind_enabled"):
            return
        who = who or ctx.author
        space = self.space(ctx)
        now = time.time()
        a = await self.kit.with_account(space, who, lambda a: a)
        m = mind.get(a)
        m.pop("new_episode", None)
        st = mind.state(a, now)
        color = {"okay": 0x2ECC71, "stressed": 0xF1C40F, "anxious": 0xE67E22, "depressed": 0x5865F2}[st]
        e = discord.Embed(title=f"🧠 {who.display_name}'s head", color=color)
        e.add_field(name="stress", value=f"{bar(int(m['stress']), 100)} {int(m['stress'])} · {mind.word(m['stress'])}", inline=False)
        if st == "depressed":
            e.description = (f"🌧️ **depressive episode**, about {hm(m['episode_until'] - now)} left. everything feels heavier: "
                             f"earnings and begging down 25%, a bit less lucky. stress also fades half as fast.\n"
                             f"therapy shortens it, meds soften it, and it does end.")
        elif st == "anxious":
            e.description = "😰 **anxious.** cooldowns run 15% longer and you're a little less lucky. if this sticks around too long it can turn into a depressive episode"
        elif st == "stressed":
            e.description = "😮‍💨 **stressed.** nothing's broken yet. this is the time to rest"
        else:
            e.description = "🙂 doing alright"
        why = mind.pressures(a, now)
        if m["lose_streak"] >= mind.STREAK_FROM:
            why.append((f"lost {m['lose_streak']} in a row", 0))
        if m["rebound"] > 1:
            why.append(("coming down off something", 0))
        if why:
            e.add_field(name="what's weighing on you", value="\n".join(f"• {w}" for w, _ in why), inline=False)
        helps = []
        s = love.support(a, now)
        if s > 1:
            helps.append(f"your partner's got your back, stress fades {s:g}x faster")
        if m["meds_until"] > now:
            helps.append(f"meds active for {hm(m['meds_until'] - now)}")
        if helps:
            e.add_field(name="what's helping", value="\n".join(f"• {h}" for h in helps), inline=False)
        if who == ctx.author:
            nxt = [f"`/mind therapy` {self.kit.chips(mind.therapy_cost(a))} · " + ("ready" if not mind.left(m["therapy_t"], mind.THERAPY_WAIT, now) else hm(mind.left(m["therapy_t"], mind.THERAPY_WAIT, now))),
                   "`/mind rest` free · " + ("ready" if not mind.left(m["rest_t"], mind.REST_WAIT, now) else hm(mind.left(m["rest_t"], mind.REST_WAIT, now))),
                   "`/mind talk @friend` free · " + ("ready" if not mind.left(m["talk_t"], mind.TALK_WAIT, now) else hm(mind.left(m["talk_t"], mind.TALK_WAIT, now))),
                   f"`/mind meds` {self.kit.chips(mind.MEDS_COST)} · only when things are heavy"]
            e.add_field(name="what you can do", value="\n".join(nxt), inline=False)
        e.set_footer(text=(mind.HELP if st in ("depressed", "anxious") else f"therapy sessions: {m['sessions']} · episodes: {m['episodes']}"))
        await self.kit.reply(ctx, embed=e, ephemeral=who == ctx.author and isinstance(ctx, discord.ApplicationContext))

    async def _therapy(self, ctx):
        if await self.off(ctx, "mind_enabled"):
            return
        out = await self.kit.with_account(self.space(ctx), ctx.author, lambda a: mind.therapy(a))
        if out.get("error"):
            return await self.kit.reply(ctx, content=out["error"], ephemeral=True)
        text = f"🛋️ one session down ({self.kit.chips(out['cost'])}). you talked, they listened, stress is at **{int(out['stress'])}** now."
        if out["over"]:
            text += " the fog's lifting. the episode's over"
        elif out["shortened"]:
            text += f" the episode's {hm(out['shortened'])} shorter. keep showing up"
        await self.kit.reply(ctx, content=text)

    async def _rest(self, ctx):
        if await self.off(ctx, "mind_enabled"):
            return
        out = await self.kit.with_account(self.space(ctx), ctx.author, lambda a: mind.rest(a))
        if out.get("error"):
            return await self.kit.reply(ctx, content=out["error"], ephemeral=True)
        await self.kit.reply(ctx, content=f"🛌 you took a mental health day. phone off, blinds shut, 14 hours of sleep. stress is at **{int(out['stress'])}**")

    async def _meds(self, ctx):
        if await self.off(ctx, "mind_enabled"):
            return
        out = await self.kit.with_account(self.space(ctx), ctx.author, lambda a: mind.meds(a))
        if out.get("error"):
            return await self.kit.reply(ctx, content=out["error"], ephemeral=True)
        await self.kit.reply(ctx, content=f"💊 picked up your prescription ({self.kit.chips(out['cost'])}). for the next {mind.MEDS_HOURS}h, anxiety and depression only hit half as hard. it's not a cure, it's a floor")

    async def _talk(self, ctx, user):
        if await self.off(ctx, "mind_enabled"):
            return
        if await self.need_guild(ctx):
            return
        if user.bot or user.id == ctx.author.id:
            return await self.kit.reply(ctx, content="talking to yourself counts, but not here. pick a real person", ephemeral=True)
        out = await self.two(self.space(ctx), ctx.author, user, lambda a, b: mind.talk(a, b))
        if out.get("error"):
            return await self.kit.reply(ctx, content=out["error"], ephemeral=True)
        await self.kit.reply(ctx, content=f"🫂 {ctx.author.mention} vented to {user.mention} for an hour. they listened. "
                                          f"{ctx.author.display_name}'s stress is down to **{int(out['stress'])}**, and helping out took a bit off {user.display_name}'s too",
                             allowed_mentions=discord.AllowedMentions(users=[user]))

    async def _ask(self, ctx, user):
        if await self.off(ctx, "dating_enabled"):
            return
        if await self.need_guild(ctx):
            return
        if user.bot or user.id == ctx.author.id:
            return await self.kit.reply(ctx, content="you can't date yourself. well. not here", ephemeral=True)
        econ = self.c.loadEcon(self.c.econ_file_for(self.space(ctx)))
        err = love.can_pair(self.c.acct(econ, self.space(ctx), ctx.author), self.c.acct(econ, self.space(ctx), user))
        if err:
            return await self.kit.reply(ctx, content=err, ephemeral=True)
        v = Ask(self, self.space(ctx), ctx.author, user, "date")
        v.msg = await self.kit.reply(ctx, content=f"🌹 {user.mention}, {ctx.author.display_name} is asking you out. yes?", view=v)

    async def _propose(self, ctx, ring):
        if await self.off(ctx, "dating_enabled"):
            return
        if await self.need_guild(ctx):
            return
        ring = (ring or "").lower()
        econ = self.c.loadEcon(self.c.econ_file_for(self.space(ctx)))
        a = self.c.acct(econ, self.space(ctx), ctx.author)
        them = self.partner_member(ctx, a)
        if ring not in love.RINGS:
            return await self.kit.reply(ctx, content="rings: " + " · ".join(f"`{k}` {r['emoji']} {r['label']} {self.kit.chips(r['cost'])}" for k, r in love.RINGS.items()), ephemeral=True)
        if not them:
            return await self.kit.reply(ctx, content="you need to be dating someone (who's still here) before you propose", ephemeral=True)
        err = love.can_marry(a, self.c.acct(econ, self.space(ctx), them), ctx.author.id, them.id, ring)
        if err:
            return await self.kit.reply(ctx, content=err, ephemeral=True)
        r = love.RINGS[ring]
        v = Ask(self, self.space(ctx), ctx.author, them, "marry", ring)
        v.msg = await self.kit.reply(ctx, content=f"💍 {ctx.author.display_name} just got down on one knee in front of everyone with a "
                                                  f"**{r['label']}** {r['emoji']}. {them.mention}, will you marry them?", view=v)

    async def _night(self, ctx, kind):
        if await self.off(ctx, "dating_enabled"):
            return
        if await self.need_guild(ctx):
            return
        kind = (kind or "nice").lower()
        econ = self.c.loadEcon(self.c.econ_file_for(self.space(ctx)))
        them = self.partner_member(ctx, self.c.acct(econ, self.space(ctx), ctx.author))
        if not them:
            return await self.kit.reply(ctx, content="you're not seeing anyone. `/date ask` first", ephemeral=True)
        out = await self.two(self.space(ctx), ctx.author, them, lambda a, b: love.date(a, b, ctx.author.id, them.id, kind))
        if out.get("error"):
            return await self.kit.reply(ctx, content=out["error"], ephemeral=True)
        d = out["date"]
        await self.kit.reply(ctx, content=f"{d['emoji']} {ctx.author.mention} took {them.mention} out for {d['label']} ({self.kit.chips(d['cost'])}). "
                                          f"spark's at **{int(out['spark'])}** ({love.word(out['spark'])}) and you both feel a lot less stressed",
                             allowed_mentions=discord.AllowedMentions(users=[them]))

    async def _gift(self, ctx, raw):
        if await self.off(ctx, "dating_enabled"):
            return
        if await self.need_guild(ctx):
            return
        space = self.space(ctx)
        econ = self.c.loadEcon(self.c.econ_file_for(space))
        a = self.c.acct(econ, space, ctx.author)
        them = self.partner_member(ctx, a)
        if not them:
            return await self.kit.reply(ctx, content="you're not seeing anyone. `/give` works for friends", ephemeral=True)
        try:
            amount = self.c.parse_amount_core(raw, max(0, a["bal"]))
        except ValueError as e:
            return await self.kit.reply(ctx, content=str(e), ephemeral=True)
        out = await self.two(space, ctx.author, them, lambda a, b: love.gift(a, b, ctx.author.id, them.id, amount))
        if out.get("error"):
            return await self.kit.reply(ctx, content=out["error"], ephemeral=True)
        self.c.log_event(space.name, f"{ctx.author.display_name} gifted {them.display_name} {amount:,}")
        await self.kit.reply(ctx, content=f"🎁 {ctx.author.mention} surprised {them.mention} with {self.kit.chips(amount)}. spark's at **{int(out['spark'])}**",
                             allowed_mentions=discord.AllowedMentions(users=[them]))

    async def _split(self, ctx):
        if await self.need_guild(ctx):
            return
        space = self.space(ctx)
        econ = self.c.loadEcon(self.c.econ_file_for(space))
        a = self.c.acct(econ, space, ctx.author)
        L = love.peek(a)
        if not L:
            return await self.kit.reply(ctx, content="you're single. there's nobody to leave", ephemeral=True)
        them = self.partner_member(ctx, a)
        if them:
            out = await self.two(space, ctx.author, them, lambda a, b: love.split(a, b))
        else:
            out = await self.kit.with_account(space, ctx.author, lambda a: love.split(a, None))
        if out.get("error"):
            return await self.kit.reply(ctx, content=out["error"], ephemeral=True)
        self.c.log_event(space.name, f"{ctx.author.display_name} and {out['name']} " + ("got divorced" if out["married"] else "broke up"))
        if out["married"]:
            text = (f"📄 {ctx.author.display_name} filed for divorce from {out['name']}. the lawyers took {self.kit.chips(out['fee'])} from you "
                    f"(and their lawyer billed them too). nobody wins. stress is way up for both of you")
        else:
            text = f"💔 {ctx.author.display_name} broke up with {out['name']}. it's not you, it's them. or it's you. it hurts either way"
        await self.kit.reply(ctx, content=text)

    async def _partner(self, ctx, who):
        if await self.off(ctx, "dating_enabled"):
            return
        who = who or ctx.author
        space = self.space(ctx)
        now = time.time()
        econ = self.c.loadEcon(self.c.econ_file_for(space))
        a = self.c.acct(econ, space, who)
        L = love.peek(a)
        if not L:
            ex = love.get(a)["exes"]
            return await self.kit.reply(ctx, content=f"💤 {who.display_name} is single" + (f" ({ex} ex{'es' if ex != 1 else ''} behind them)" if ex else "")
                                                     + ". `/date ask @someone` to change that")
        s = love.spark_now(L, now)
        e = discord.Embed(title=f"{'💍' if L['status'] == 'married' else '💞'} {who.display_name} & {L['name']}", color=0xF783AC)
        e.add_field(name="status", value=("married" if L["status"] == "married" else "dating") + f" since <t:{int(L['married_t'] or L['since'])}:R>", inline=True)
        e.add_field(name="spark", value=f"{bar(int(s), 100)} {int(s)} · {love.word(s)}", inline=False)
        if L["ring"]:
            r = love.RINGS[L["ring"]]
            e.add_field(name="ring", value=f"{r['emoji']} {r['label']}", inline=True)
        perks = []
        if love.support(a, now) > 1:
            perks.append(f"stress fades {love.support(a, now):g}x faster")
        if love.earn_bonus(a, now):
            perks.append("+5% on everything you earn")
        if s < love.ROUGH_AT:
            perks.append("⚠️ things are rocky, and it's stressing you both out. go on a date")
        elif s < love.PERK_AT:
            perks.append("the spark's too low for perks right now")
        e.add_field(name="what it does", value="\n".join(perks) or "nothing yet", inline=False)
        e.set_footer(text="spark fades a little every day. /date night and /date gift keep it going")
        await self.kit.reply(ctx, embed=e)

    @commands.Cog.listener()
    async def on_command_completion(self, ctx):
        await self.nudge(ctx)

    @commands.Cog.listener()
    async def on_application_command_completion(self, ctx):
        await self.nudge(ctx)

    async def nudge(self, ctx):
        if ctx.author.bot or ctx.guild is None:
            return
        k = (ctx.guild.id, ctx.author.id)
        if time.time() - self.seen.get(k, 0) < 600:
            return
        self.seen[k] = time.time()
        try:
            space = self.space(ctx)
            econ = self.c.loadEcon(self.c.econ_file_for(space))
            a = econ.get(str(space.id), {}).get("users", {}).get(str(ctx.author.id))
            if not isinstance(a, dict) or not (a.get("mind") or {}).get("new_episode"):
                return
            await self.kit.with_account(space, ctx.author, lambda a: mind.get(a).pop("new_episode", None))
            text = (f"🌧️ {ctx.author.display_name}, you've been under a lot for a while and it's caught up with you. "
                    f"you're in a depressive episode: everything's a bit harder for a couple of days. "
                    f"`/mind` shows what helps.\n-# {mind.HELP}")
            if isinstance(ctx, discord.ApplicationContext):
                await ctx.followup.send(text, ephemeral=True)
            else:
                await ctx.send(text)
        except Exception:
            pass

    @mind_g.command(name="status", description="how your head's doing")
    async def mind_s(self, ctx, user: Option(discord.Member, "who", required=False) = None):
        await self._mind(ctx, user)

    @mind_g.command(name="therapy", description="book a session. lowers stress and shortens depressive episodes")
    async def therapy_s(self, ctx):
        await self._therapy(ctx)

    @mind_g.command(name="rest", description="take a mental health day. free, once every 8h")
    async def rest_s(self, ctx):
        await self._rest(ctx)

    @mind_g.command(name="meds", description="pick up a prescription. halves anxiety and depression for 24h")
    async def meds_s(self, ctx):
        await self._meds(ctx)

    @mind_g.command(name="talk", description="vent to someone. helps you, and helps them a little too")
    async def talk_s(self, ctx, user: Option(discord.Member, "who to talk to")):
        await self._talk(ctx, user)

    @date_g.command(name="ask", description="ask someone out")
    async def ask_s(self, ctx, user: Option(discord.Member, "who")):
        await self._ask(ctx, user)

    @date_g.command(name="night", description="take your partner out. keeps the spark alive, calms you both down")
    async def night_s(self, ctx, kind: Option(str, "what kind of date", choices=DATE_CHOICES, required=False) = "nice"):
        await self._night(ctx, kind)

    @date_g.command(name="gift", description="send your partner chips")
    async def gift_s(self, ctx, amount: Option(str, "how much")):
        await self._gift(ctx, amount)

    @date_g.command(name="breakup", description="end it")
    async def breakup_s(self, ctx):
        await self._split(ctx)

    @marry_g.command(name="propose", description="propose to who you're dating")
    async def propose_s(self, ctx, ring: Option(str, "the ring", choices=RING_CHOICES)):
        await self._propose(ctx, ring)

    @marry_g.command(name="divorce", description="file for divorce. the lawyers take a cut from both of you")
    async def divorce_s(self, ctx):
        await self._split(ctx)

    @commands.slash_command(name="partner", description="who someone's with and how it's going")
    async def partner_s(self, ctx, user: Option(discord.Member, "who", required=False) = None):
        await self._partner(ctx, user)

    @commands.command(name="mind", aliases=["head", "stress"])
    async def mind_p(self, ctx, user: discord.Member = None):
        await self._mind(ctx, user)

    @commands.command(name="therapy")
    async def therapy_p(self, ctx):
        await self._therapy(ctx)

    @commands.command(name="rest", aliases=["mentalhealthday"])
    async def rest_p(self, ctx):
        await self._rest(ctx)

    @commands.command(name="meds")
    async def meds_p(self, ctx):
        await self._meds(ctx)

    @commands.command(name="talk", aliases=["vent"])
    async def talk_p(self, ctx, user: discord.Member):
        await self._talk(ctx, user)

    @commands.group(name="date", invoke_without_command=True)
    async def date_p(self, ctx, user: discord.Member = None):
        if user is None:
            return await ctx.send(f"`{ctx.prefix}date @someone` to ask them out · `{ctx.prefix}date night [cheap|nice|fancy]` · "
                                  f"`{ctx.prefix}date gift <amount>` · `{ctx.prefix}date breakup`")
        await self._ask(ctx, user)

    @date_p.command(name="ask")
    async def ask_p(self, ctx, user: discord.Member):
        await self._ask(ctx, user)

    @date_p.command(name="night")
    async def night_p(self, ctx, kind: str = "nice"):
        await self._night(ctx, kind)

    @date_p.command(name="gift")
    async def gift_p(self, ctx, amount: str):
        await self._gift(ctx, amount)

    @date_p.command(name="breakup")
    async def breakup_p(self, ctx):
        await self._split(ctx)

    @commands.command(name="datenight")
    async def datenight_p(self, ctx, kind: str = "nice"):
        await self._night(ctx, kind)

    @commands.command(name="breakup")
    async def breakup_top(self, ctx):
        await self._split(ctx)

    @commands.command(name="propose")
    async def propose_p(self, ctx, ring: str = None):
        await self._propose(ctx, ring)

    @commands.command(name="divorce")
    async def divorce_p(self, ctx):
        await self._split(ctx)

    @commands.command(name="partner", aliases=["relationship", "rel", "spouse"])
    async def partner_p(self, ctx, user: discord.Member = None):
        await self._partner(ctx, user)


def setup(bot):
    bot.add_cog(Heart(bot))
