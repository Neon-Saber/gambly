import time

import discord
from discord import Option
from discord.ext import commands

import gangs as gx
import store
from casino_kit import Kit


def hm(secs):
    secs = int(max(0, secs))
    h, m = secs // 3600, (secs % 3600) // 60
    return f"{h}h {m}m" if h else f"{max(1, m)}m"


class Invite(discord.ui.View):
    def __init__(self, cog, space, boss, target, key, name):
        super().__init__(timeout=300)
        self.cog, self.space, self.boss, self.target, self.key, self.name = cog, space, boss, target, key, name
        self.msg = None

    async def interaction_check(self, i):
        if i.user.id != self.target.id:
            await i.response.send_message("this invite isn't for you", ephemeral=True)
            return False
        return True

    async def on_timeout(self):
        for b in self.children:
            b.disabled = True
        if self.msg:
            try:
                await self.msg.edit(content=f"⌛ {self.target.display_name} never showed up to the meet", view=self)
            except discord.HTTPException:
                pass

    def done(self):
        self.stop()
        for b in self.children:
            b.disabled = True

    @discord.ui.button(label="i'm in", style=discord.ButtonStyle.danger, emoji="🔫")
    async def yes(self, button, i):
        out = await self.cog.tx(self.space, [self.target], lambda g, a: gx.join(g, a, self.target.id, self.key))
        self.done()
        if out.get("error"):
            return await i.response.edit_message(content=f"❌ {out['error']}", view=self)
        self.cog.c.log_event(self.space.name, f"{self.target.display_name} joined {self.name}")
        await i.response.edit_message(content=f"🔫 {self.target.mention} is repping **{self.name}** now. no backing out", view=self)

    @discord.ui.button(label="nah", style=discord.ButtonStyle.secondary)
    async def no(self, button, i):
        self.done()
        await i.response.edit_message(content=f"{self.target.display_name} said they're good on that", view=self)


class Gangs(commands.Cog):
    gang = discord.SlashCommandGroup("gang", "start a crew, run jobs, take turf")

    def __init__(self, bot):
        self.bot = bot
        self.kit = Kit(bot)
        self.c = bot.casino

    def space(self, ctx):
        return self.c.get_space(ctx)

    async def tx(self, space, members, fn):
        f = self.c.econ_file_for(space)
        async with store.locked(f):
            econ = self.c.loadEcon(f)
            accts = [self.c.acct(econ, space, m) for m in members]
            g = econ[str(space.id)]
            gx.cleanup(g)
            out = fn(g, *accts)
            if not (isinstance(out, dict) and out.get("error")):
                self.c.save(econ, f)
        return out

    def peek(self, space):
        econ = self.c.loadEcon(self.c.econ_file_for(space))
        g = econ.get(str(space.id), {"users": {}})
        gx.cleanup(g)
        return g

    async def guard(self, ctx):
        if ctx.guild is None:
            await self.kit.reply(ctx, content="gangs run servers, not DMs", ephemeral=True)
            return True
        if self.c.is_banned(ctx.author, self.space(ctx)):
            await self.kit.reply(ctx, content="the house banned you. you know what you did", ephemeral=True)
            return True
        try:
            on = self.c.get_guild_cfg(self.c.loadCfg(), ctx.guild).get("gangs_enabled", True)
        except Exception:
            on = True
        if not on:
            await self.kit.reply(ctx, content="gangs are turned off in this server", ephemeral=True)
            return True
        return False

    async def err_or(self, ctx, out):
        if isinstance(out, dict) and out.get("error"):
            await self.kit.reply(ctx, content=out["error"], ephemeral=True)
            return True
        return False

    async def _create(self, ctx, name, tag):
        if await self.guard(ctx):
            return
        out = await self.tx(self.space(ctx), [ctx.author], lambda g, a: gx.create(g, a, ctx.author.id, name, tag))
        if await self.err_or(ctx, out):
            return
        x = out["gang"]
        self.c.log_event(ctx.guild.name, f"{ctx.author.display_name} started a gang: {x['name']} [{x['tag']}]")
        await self.kit.reply(ctx, content=f"🏴 **{x['name']}** [{x['tag']}] is official. {ctx.author.mention} runs it. "
                                          f"that cost {self.kit.chips(gx.CREATE_COST)}. `/gang invite` to build your crew")

    async def _invite(self, ctx, user):
        if await self.guard(ctx):
            return
        if user.bot or user.id == ctx.author.id:
            return await self.kit.reply(ctx, content="pick a real person who isn't you", ephemeral=True)
        g = self.peek(self.space(ctx))
        users = g.get("users", {})
        me = users.get(str(ctx.author.id)) or {}
        k, x = gx.of(g, me)
        if not x:
            return await self.kit.reply(ctx, content="you're not in a gang. `/gang create` one", ephemeral=True)
        if gx.rank(x, ctx.author.id) == "member":
            return await self.kit.reply(ctx, content="only the leader and officers recruit", ephemeral=True)
        err = gx.can_join(g, users.get(str(user.id)) or {}, k)
        if err:
            return await self.kit.reply(ctx, content=err, ephemeral=True)
        v = Invite(self, self.space(ctx), ctx.author, user, k, x["name"])
        v.msg = await self.kit.reply(ctx, content=f"🏴 {user.mention}, {ctx.author.display_name} wants you in **{x['name']}** [{x['tag']}]. you in?", view=v)

    async def _leave(self, ctx):
        if await self.guard(ctx):
            return
        out = await self.tx(self.space(ctx), [ctx.author], lambda g, a: gx.leave(g, a, ctx.author.id))
        if await self.err_or(ctx, out):
            return
        if out.get("disbanded"):
            text = f"🏳️ you were the last one in **{out['name']}**, so it's done. the stash ({self.kit.chips(out['cash'])}) went in your pocket"
        else:
            text = f"🚪 you walked away from **{out['name']}**"
            if out.get("new_leader"):
                m = ctx.guild.get_member(int(out["new_leader"]))
                text += f". {m.mention if m else 'someone'} runs it now"
        self.c.log_event(ctx.guild.name, f"{ctx.author.display_name} left {out['name']}")
        await self.kit.reply(ctx, content=text)

    async def _kick(self, ctx, user):
        if await self.guard(ctx):
            return
        out = await self.tx(self.space(ctx), [ctx.author, user],
                            lambda g, a, b: gx.kick(g, {"a": a, "uid": ctx.author.id}, user.id, b))
        if await self.err_or(ctx, out):
            return
        await self.kit.reply(ctx, content=f"🥾 {user.mention} got kicked out of **{out['name']}**")

    async def _promote(self, ctx, user, up):
        if await self.guard(ctx):
            return
        out = await self.tx(self.space(ctx), [ctx.author], lambda g, a: gx.promote(g, a, ctx.author.id, user.id, up))
        if await self.err_or(ctx, out):
            return
        if out.get("leader"):
            text = f"👑 {user.mention} runs the gang now. {ctx.author.display_name} stepped down to officer"
        elif out.get("officer"):
            text = f"⭐ {user.mention} is an officer now. they can recruit, kick members, call jobs and touch the stash"
        else:
            text = f"{user.mention} lost their stripes"
        await self.kit.reply(ctx, content=text)

    async def _bank(self, ctx, raw, put):
        if await self.guard(ctx):
            return
        space = self.space(ctx)
        econ = self.c.loadEcon(self.c.econ_file_for(space))
        a = self.c.acct(econ, space, ctx.author)
        g = econ[str(space.id)]
        k, x = gx.of(g, a)
        if not x:
            return await self.kit.reply(ctx, content="you're not in a gang", ephemeral=True)
        try:
            amt = self.c.parse_amount_core(raw, max(0, a["bal"]) if put else x["bank"])
        except ValueError as e:
            return await self.kit.reply(ctx, content=str(e), ephemeral=True)
        if put:
            out = await self.tx(space, [ctx.author], lambda g, a: gx.deposit(g, a, amt))
        else:
            out = await self.tx(space, [ctx.author], lambda g, a: gx.withdraw(g, a, ctx.author.id, amt))
        if await self.err_or(ctx, out):
            return
        self.c.log_event(space.name, f"{ctx.author.display_name} {'put' if put else 'took'} {amt:,} {'in' if put else 'out of'} {x['name']}'s stash")
        await self.kit.reply(ctx, content=f"💼 {ctx.author.display_name} {'dropped' if put else 'pulled'} {self.kit.chips(amt)} "
                                          f"{'into' if put else 'out of'} the stash. it's at {self.kit.chips(out['bank'])}")

    async def _job(self, ctx):
        if await self.guard(ctx):
            return
        out = await self.tx(self.space(ctx), [ctx.author], lambda g, a: gx.job(g, a, ctx.author.id))
        if await self.err_or(ctx, out):
            return
        if out.get("bust"):
            text = (f"🚨 **the job went bad.** somebody talked. lawyers and bail ate {self.kit.chips(out['take'])} "
                    f"out of the stash ({self.kit.chips(out['bank'])} left) and the whole crew's shook")
        else:
            text = (f"💰 **clean job.** the crew of {out['crew']} pulled {self.kit.chips(out['pay'])} and stashed it. "
                    f"stash is at {self.kit.chips(out['bank'])}")
        self.c.log_event(ctx.guild.name, f"{ctx.author.display_name} ran a gang job ({'bust' if out.get('bust') else '+' + format(out['pay'], ',')})")
        await self.kit.reply(ctx, content=text)

    async def _war(self, ctx, target):
        if await self.guard(ctx):
            return
        g = self.peek(self.space(ctx))
        k, y = gx.find(g, target)
        if not y:
            return await self.kit.reply(ctx, content="no gang by that name or tag. `/gang list` shows who's out there", ephemeral=True)
        out = await self.tx(self.space(ctx), [ctx.author], lambda g, a: gx.war(g, a, ctx.author.id, k))
        if await self.err_or(ctx, out):
            return
        if out["won"]:
            text = (f"⚔️ **{out['us']} ran {out['them']} off the block.** took {self.kit.chips(out['take'])} from their stash"
                    + (f" and {out['turf']} turf" if out["turf"] else "") + f". ({out['chance'] * 100:.0f}% odds going in)")
        else:
            text = (f"⚔️ **{out['them']} held their ground.** {out['us']} got sent home and lost {self.kit.chips(out['take'])}"
                    + (" and a piece of turf" if out["turf"] else "") + f". ({out['chance'] * 100:.0f}% odds going in)")
        self.c.log_event(ctx.guild.name, f"turf war: {out['us']} vs {out['them']} ({'won' if out['won'] else 'lost'})")
        await self.kit.reply(ctx, content=text)

    async def _info(self, ctx, name):
        if await self.guard(ctx):
            return
        g = self.peek(self.space(ctx))
        if name:
            k, x = gx.find(g, name)
        else:
            k, x = gx.of(g, g.get("users", {}).get(str(ctx.author.id)) or {})
        if not x:
            return await self.kit.reply(ctx, content="no gang found. `/gang list` shows every crew, `/gang create` starts one", ephemeral=True)
        users = g.get("users", {})
        now = time.time()

        def nm(uid):
            m = ctx.guild.get_member(int(uid))
            return m.display_name if m else (users.get(uid) or {}).get("name", uid)
        e = discord.Embed(title=f"🏴 {x['name']} [{x['tag']}]", color=0x2B2D31)
        e.add_field(name="leader", value=nm(x["leader"]), inline=True)
        e.add_field(name="crew", value=f"{len(x['members'])}/{gx.MAX_MEMBERS}", inline=True)
        e.add_field(name="stash", value=self.kit.chips(x["bank"]), inline=True)
        e.add_field(name="turf", value=f"{x['turf']} · +{min(gx.TURF_CAP, x['turf'])}% earnings for everyone in it", inline=True)
        e.add_field(name="record", value=f"{x['wins']}W {x['losses']}L · {x['jobs']} jobs", inline=True)
        e.add_field(name="officers", value=", ".join(nm(m) for m in x["officers"]) or "none", inline=False)
        rest = [nm(m) for m in x["members"] if m != x["leader"] and m not in x["officers"]]
        e.add_field(name="members", value=", ".join(rest)[:1000] or "nobody else yet", inline=False)
        jw, ww = gx.wait_left(x["job_t"], gx.JOB_WAIT, now), gx.wait_left(x["war_t"], gx.WAR_WAIT, now)
        e.set_footer(text=f"next job: {'ready' if not jw else hm(jw)} · next war: {'ready' if not ww else hm(ww)}")
        await self.kit.reply(ctx, embed=e)

    async def _list(self, ctx):
        if await self.guard(ctx):
            return
        g = self.peek(self.space(ctx))
        gs = sorted(gx.all_of(g).values(), key=lambda x: (-x["turf"], -x["bank"]))
        if not gs:
            return await self.kit.reply(ctx, content="no gangs here yet. `/gang create` and be the first")
        lines = [f"**{i}.** {x['name']} [{x['tag']}] · {x['turf']} turf · {len(x['members'])} deep · {self.kit.chips(x['bank'])}"
                 for i, x in enumerate(gs[:15], 1)]
        await self.kit.reply(ctx, embed=discord.Embed(title="🏙️ who runs the city", description="\n".join(lines), color=0x2B2D31))

    @gang.command(name="create", description=f"start a gang ({gx.CREATE_COST:,} chips)")
    async def create_s(self, ctx, name: Option(str, "gang name", max_length=24), tag: Option(str, "2-4 letter tag", max_length=4)):
        await self._create(ctx, name, tag)

    @gang.command(name="invite", description="recruit someone (leader and officers)")
    async def invite_s(self, ctx, user: Option(discord.Member, "who")):
        await self._invite(ctx, user)

    @gang.command(name="leave", description="walk away from your gang")
    async def leave_s(self, ctx):
        await self._leave(ctx)

    @gang.command(name="kick", description="kick someone out (leader and officers)")
    async def kick_s(self, ctx, user: Option(discord.Member, "who")):
        await self._kick(ctx, user)

    @gang.command(name="promote", description="make someone an officer, or hand an officer the whole gang (leader)")
    async def promote_s(self, ctx, user: Option(discord.Member, "who")):
        await self._promote(ctx, user, True)

    @gang.command(name="demote", description="take an officer's stripes (leader)")
    async def demote_s(self, ctx, user: Option(discord.Member, "who")):
        await self._promote(ctx, user, False)

    @gang.command(name="deposit", description="put chips in the gang stash")
    async def deposit_s(self, ctx, amount: Option(str, "how much")):
        await self._bank(ctx, amount, True)

    @gang.command(name="withdraw", description="take chips out of the stash (leader and officers)")
    async def withdraw_s(self, ctx, amount: Option(str, "how much")):
        await self._bank(ctx, amount, False)

    @gang.command(name="job", description="send the crew on a job. bigger crew, bigger score (every 4h)")
    async def job_s(self, ctx):
        await self._job(ctx)

    @gang.command(name="war", description="go after another gang's turf (leader, every 6h)")
    async def war_s(self, ctx, gang: Option(str, "their name or tag")):
        await self._war(ctx, gang)

    @gang.command(name="info", description="a gang's crew, stash and turf")
    async def info_s(self, ctx, gang: Option(str, "name or tag, blank for yours", required=False) = None):
        await self._info(ctx, gang)

    @gang.command(name="list", description="every gang, ranked by turf")
    async def list_s(self, ctx):
        await self._list(ctx)

    @commands.group(name="gang", aliases=["g"], invoke_without_command=True)
    async def gang_p(self, ctx, *, name: str = None):
        await self._info(ctx, name)

    @gang_p.command(name="create")
    async def create_p(self, ctx, tag: str, *, name: str):
        await self._create(ctx, name, tag)

    @gang_p.command(name="invite", aliases=["recruit"])
    async def invite_p(self, ctx, user: discord.Member):
        await self._invite(ctx, user)

    @gang_p.command(name="leave")
    async def leave_p(self, ctx):
        await self._leave(ctx)

    @gang_p.command(name="kick")
    async def kick_p(self, ctx, user: discord.Member):
        await self._kick(ctx, user)

    @gang_p.command(name="promote")
    async def promote_p(self, ctx, user: discord.Member):
        await self._promote(ctx, user, True)

    @gang_p.command(name="demote")
    async def demote_p(self, ctx, user: discord.Member):
        await self._promote(ctx, user, False)

    @gang_p.command(name="deposit", aliases=["dep"])
    async def deposit_p(self, ctx, amount: str):
        await self._bank(ctx, amount, True)

    @gang_p.command(name="withdraw", aliases=["with"])
    async def withdraw_p(self, ctx, amount: str):
        await self._bank(ctx, amount, False)

    @gang_p.command(name="job")
    async def job_p(self, ctx):
        await self._job(ctx)

    @gang_p.command(name="war")
    async def war_p(self, ctx, *, gang: str):
        await self._war(ctx, gang)

    @gang_p.command(name="info")
    async def info_p(self, ctx, *, gang: str = None):
        await self._info(ctx, gang)

    @gang_p.command(name="list", aliases=["top"])
    async def list_p(self, ctx):
        await self._list(ctx)


def setup(bot):
    bot.add_cog(Gangs(bot))
