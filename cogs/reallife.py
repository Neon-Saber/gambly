import time

import discord
from discord import Option
from discord.ext import commands

import life
import store
from casino_kit import Kit
from cogs.economy_plus import fmt_wait

EVENT_CMDS = {"work", "crime", "beg", "daily", "weekly", "monthly", "fish", "mine", "hunt", "deliver", "rideshare",
              "repo", "scrap", "oddjob", "stream", "flipcar", "flip", "streetrace", "contracts"}
HOME_CHOICES = [discord.OptionChoice(name=f"{h['label']} ({h['rent']:,}/day)", value=k) for k, h in life.HOMES.items()]


def due_text(d, now):
    if d.get("late"):
        return "**LATE**, getting garnished"
    left = d["due"] - now
    return f"due in {fmt_wait(left)}" if left > 0 else "due now"


class IOUOffer(discord.ui.View):
    def __init__(self, cog, space, lender, borrower, amount, rate, days, asker):
        super().__init__(timeout=180)
        self.cog, self.space = cog, space
        self.lender, self.borrower = lender, borrower
        self.amount, self.rate, self.days = amount, rate, days
        self.asker = asker
        self.who = borrower if asker.id == lender.id else lender
        self.msg = None

    async def interaction_check(self, i):
        if i.user.id != self.who.id:
            await i.response.send_message("this deal isn't yours to take", ephemeral=True)
            return False
        return True

    async def on_timeout(self):
        for c in self.children:
            c.disabled = True
        if self.msg:
            try:
                await self.msg.edit(content="⌛ offer expired. nobody signed anything", view=self)
            except discord.HTTPException:
                pass

    @discord.ui.button(label="deal", style=discord.ButtonStyle.success, emoji="🤝")
    async def yes(self, button, i):
        c = self.cog.c
        f = c.econ_file_for(self.space)
        async with store.locked(f):
            econ = c.loadEcon(f)
            la = c.acct(econ, self.space, self.lender)
            ba = c.acct(econ, self.space, self.borrower)
            out = life.lend(la, ba, self.lender.id, self.lender.display_name, self.amount, self.rate, self.days)
            if "error" not in out:
                c.save(econ, f)
        self.stop()
        for b in self.children:
            b.disabled = True
        if "error" in out:
            return await i.response.edit_message(content=f"❌ {out['error']}", view=self)
        d = out["iou"]
        c.log_event(self.space.name, f"{self.lender.display_name} lent {self.borrower.display_name} {self.amount:,} "
                                     f"({self.rate}% for {self.days}d, owes {d['owed']:,})")
        await i.response.edit_message(
            content=(f"🤝 **deal.** {self.lender.mention} handed {self.borrower.mention} {c.chips(self.amount)}.\n"
                     f"{self.borrower.display_name} owes **{c.chips(d['owed'])}** by <t:{int(d['due'])}:R>. "
                     f"miss it and there's a 10% late fee, a credit hit, and everything they earn goes to {self.lender.display_name} til it's paid"),
            view=self)

    @discord.ui.button(label="nah", style=discord.ButtonStyle.secondary)
    async def no(self, button, i):
        self.stop()
        for b in self.children:
            b.disabled = True
        await i.response.edit_message(content=f"❌ {self.who.display_name} passed on the deal", view=self)


class RealLife(commands.Cog):
    life_g = discord.SlashCommandGroup("life", "rent, bills, credit score and everything else that costs money")
    iou_g = discord.SlashCommandGroup("iou", "borrow from and lend to other people. get it in writing")

    def __init__(self, bot):
        self.bot = bot
        self.kit = Kit(bot)
        self.c = bot.casino

    def _space(self, ctx):
        return self.c.get_space(ctx)

    async def _banned(self, ctx):
        if self.c.is_banned(ctx.author, self._space(ctx)):
            await self.kit.reply(ctx, content="the house banned you. you know what you did", ephemeral=True)
            return True
        return False

    async def _bills(self, ctx):
        space = self._space(ctx)
        a = await self.kit.with_account(space, ctx.author, lambda a: a)
        L = life.get(a)
        h = life.HOMES[L["home"]]
        now = time.time()
        rows = "\n".join(f"{n} · {self.kit.chips(x)}" for n, x in life.bills(a)) + "\n🧾 random subscriptions · 8-30"
        e = discord.Embed(title=f"{h['emoji']} {ctx.author.display_name}'s life", color=0xED4245 if a["bal"] < 0 else 0x2B2D31)
        e.description = f"you live in **{h['label']}**. {h['blurb']}"
        if h["earn"]:
            e.description += f"\n+{int(h['earn'] * 100)}% on everything you earn, because you actually sleep now"
        e.add_field(name="daily bills (autopay)", value=rows, inline=False)
        nxt = L["bills_t"] + life.DAY - now if L["bills_t"] else life.DAY
        e.add_field(name="next bill", value=f"in {fmt_wait(max(0, nxt))}", inline=True)
        e.add_field(name="credit score", value=f"**{L['credit']}** ({life.credit_word(L['credit'])})", inline=True)
        e.add_field(name="insurance", value="✅ covered" if L["insured"] else "❌ none", inline=True)
        lb = L.get("last_bill")
        if lb:
            e.add_field(name="last bill", value=f"{self.kit.chips(lb['amt'])} for {lb['days']} day(s)"
                                                + (" · **couldn't cover it, went into the red**" if lb["late"] else " · paid on time"), inline=False)
        if a["bal"] < 0:
            e.add_field(name="🔴 in the red", value=f"wallet's at {self.kit.chips(a['bal'])}. {int(life.RED_FEE * 100)}% overdraft fee a day "
                                                    f"and your credit drops til you're back above 0. you can't bet while you're negative", inline=False)
        if L["ious"]:
            e.add_field(name="🧾 you owe", value="\n".join(f"{d['to_name']}: {self.kit.chips(d['owed'])} · {due_text(d, now)}" for d in L["ious"]), inline=False)
        e.set_footer(text="bills come out of your wallet, then your bank. if neither covers it you go negative")
        await self.kit.reply(ctx, embed=e)

    async def _move(self, ctx, where):
        if await self._banned(ctx):
            return
        where = (where or "").lower().strip()
        if where not in life.HOMES:
            lines = [f"`{k}` {h['emoji']} {h['label']} · {h['rent']:,}/day rent · {h['move']:,} to move in · "
                     f"credit {h['credit']}+ · +{int(h['earn'] * 100)}% earnings" for k, h in life.HOMES.items()]
            return await self.kit.reply(ctx, embed=discord.Embed(title="🏠 places you could live", description="\n".join(lines),
                                                                 color=0x2B2D31))
        out = await self.kit.with_account(self._space(ctx), ctx.author, lambda a: life.move(a, where))
        if out.get("error"):
            return await self.kit.reply(ctx, content=out["error"], ephemeral=True)
        h = life.HOMES[where]
        cost = f" deposit and first month was {self.kit.chips(out['cost'])}." if out["cost"] else ""
        await self.kit.reply(ctx, content=f"📦 you moved out of {life.HOMES[out['old']]['label']} and into **{h['label']}**.{cost} "
                                          f"rent's {self.kit.chips(h['rent'])} a day now. {h['blurb']}")

    async def _insure(self, ctx, state):
        def fn(a):
            L = life.get(a)
            if state in ("on", "off"):
                L["insured"] = state == "on"
            return L["insured"]
        on = await self.kit.with_account(self._space(ctx), ctx.author, fn)
        await self.kit.reply(ctx, content=(f"🩺 insurance is **{'on' if on else 'off'}**. "
                                           + (f"{self.kit.chips(life.INSURANCE_COST)} a day, and car, health and home disasters cost half"
                                              if on else "you're living on the edge. car, health and home stuff costs full price")))

    async def _offer(self, ctx, lender, borrower, raw, rate, days):
        if await self._banned(ctx):
            return
        if ctx.guild is None:
            return await self.kit.reply(ctx, content="IOUs are a server thing, you need someone to owe", ephemeral=True)
        other = borrower if lender.id == ctx.author.id else lender
        if other.bot or other.id == ctx.author.id:
            return await self.kit.reply(ctx, content="pick a real person who isn't you", ephemeral=True)
        try:
            amount = self.c.parse_amount_core(raw, await self.kit.balance(self._space(ctx), lender) if lender.id == ctx.author.id else 10 ** 15)
        except ValueError as e:
            return await self.kit.reply(ctx, content=str(e), ephemeral=True)
        rate = max(0, min(50, int(rate or 0)))
        days = max(1, min(7, int(days or 3)))
        econ = self.c.loadEcon(self.c.econ_file_for(self._space(ctx)))
        ba = self.c.acct(econ, self._space(ctx), borrower)
        L = life.get(ba)
        owed = int(amount * (1 + rate / 100))
        risk = " ⚠️ **their credit is trash. good luck.**" if L["credit"] < 520 else ""
        if lender.id == ctx.author.id:
            text = (f"💸 {borrower.mention}, {lender.display_name} wants to lend you **{self.kit.chips(amount)}**.\n"
                    f"you'd owe **{self.kit.chips(owed)}** ({rate}% on top) within **{days} day(s)**.")
        else:
            text = (f"🙏 {lender.mention}, {borrower.display_name} wants to borrow **{self.kit.chips(amount)}** from you.\n"
                    f"they'd pay back **{self.kit.chips(owed)}** ({rate}% on top) within **{days} day(s)**.")
        text += f"\n{borrower.display_name}'s credit score: **{L['credit']}** ({life.credit_word(L['credit'])}).{risk}"
        v = IOUOffer(self, self._space(ctx), lender, borrower, amount, rate, days, ctx.author)
        v.msg = await self.kit.reply(ctx, content=text, view=v)

    async def _pay(self, ctx, user, raw):
        if await self._banned(ctx):
            return
        space = self._space(ctx)
        f = self.c.econ_file_for(space)
        async with store.locked(f):
            econ = self.c.loadEcon(f)
            a = self.c.acct(econ, space, ctx.author)
            la = self.c.acct(econ, space, user)
            mine = sum(d["owed"] for d in life.get(a)["ious"] if d["to"] == str(user.id))
            try:
                amount = self.c.parse_amount_core(raw, min(mine, max(0, a["bal"])) if mine else 0)
            except ValueError as e:
                out = {"error": str(e) if mine else "you don't owe them anything"}
            else:
                out = life.repay(a, la, user.id, amount)
                if "error" not in out:
                    self.c.save(econ, f)
        if out.get("error"):
            return await self.kit.reply(ctx, content=out["error"], ephemeral=True)
        self.c.log_event(space.name, f"{ctx.author.display_name} paid {user.display_name} back {out['paid']:,}")
        tail = "all square. your credit score thanks you" if not out["still"] else f"still owe {self.kit.chips(out['still'])}"
        await self.kit.reply(ctx, content=f"🧾 {ctx.author.mention} paid {user.mention} back {self.kit.chips(out['paid'])}. {tail}. wallet {self.kit.chips(out['bal'])}")

    async def _list(self, ctx):
        space = self._space(ctx)
        econ = self.c.loadEcon(self.c.econ_file_for(space))
        a = self.c.acct(econ, space, ctx.author)
        g = econ.get(str(space.id), {}).get("users", {})
        now = time.time()
        e = discord.Embed(title="🧾 the IOU pile", color=0x2B2D31)
        mine = life.get(a)["ious"]
        e.add_field(name="you owe", inline=False,
                    value="\n".join(f"{d['to_name']}: {self.kit.chips(d['owed'])} · {due_text(d, now)}" for d in mine) or "nobody. look at you")
        theirs = life.owed_to(g, ctx.author.id)
        e.add_field(name="owed to you", inline=False,
                    value="\n".join(f"{nm}: {self.kit.chips(d['owed'])} · {due_text(d, now)}" for _, nm, d in theirs) or "nobody owes you a thing")
        e.set_footer(text="late IOUs get a 10% fee, and everything the borrower earns goes to the lender til it's paid")
        await self.kit.reply(ctx, embed=e, ephemeral=isinstance(ctx, discord.ApplicationContext))

    async def _forgive(self, ctx, user):
        gone = await self.kit.with_account(self._space(ctx), user, lambda a: life.forgive(a, ctx.author.id))
        if not gone:
            return await self.kit.reply(ctx, content=f"{user.display_name} doesn't owe you anything", ephemeral=True)
        self.c.log_event(self._space(ctx).name, f"{ctx.author.display_name} wrote off {user.display_name}'s IOU ({gone:,})")
        await self.kit.reply(ctx, content=f"🕊️ {ctx.author.mention} tore up {user.mention}'s IOU. {self.kit.chips(gone)} forgiven. that's growth")

    async def _maybe_event(self, ctx, name):
        if name not in EVENT_CMDS or ctx.author.bot:
            return
        space = self._space(ctx)
        if self.c.is_banned(ctx.author, space):
            return
        out = await self.kit.with_account(space, ctx.author, lambda a: life.roll_event(a))
        if not out:
            return
        if out["good"]:
            text = f"🍀 **life happened (the good kind):** {out['text']}. +{self.kit.chips(out['amt'])}"
        else:
            text = f"📉 **life happened:** {out['text']}. -{self.kit.chips(out['amt'])}"
            if out.get("insured"):
                text += " (insurance covered half)"
            if out["bal"] < 0:
                text += f"\n🔴 that put you in the red: {self.kit.chips(out['bal'])}"
        self.c.log_event(space.name, f"{ctx.author.display_name}: life event ({'+' if out['good'] else '-'}{out['amt']:,})")
        try:
            if isinstance(ctx, discord.ApplicationContext):
                await ctx.followup.send(text)
            else:
                await ctx.send(text)
        except discord.HTTPException:
            pass

    @commands.Cog.listener()
    async def on_command_completion(self, ctx):
        await self._maybe_event(ctx, ctx.command.name if ctx.command else "")

    @commands.Cog.listener()
    async def on_application_command_completion(self, ctx):
        await self._maybe_event(ctx, ctx.command.name if ctx.command else "")

    @life_g.command(name="bills", description="your rent, bills, credit score and what you owe")
    async def bills_s(self, ctx):
        await self._bills(ctx)

    @life_g.command(name="move", description="move somewhere nicer (or back to your mom's)")
    async def move_s(self, ctx, place: Option(str, "where to", choices=HOME_CHOICES, required=False) = None):
        await self._move(ctx, place)

    @life_g.command(name="insurance", description="turn insurance on or off. boring, until it isn't")
    async def insure_s(self, ctx, state: Option(str, "on or off", choices=["on", "off"], required=False) = None):
        await self._insure(ctx, state)

    @iou_g.command(name="lend", description="offer someone a loan. you set the interest")
    async def lend_s(self, ctx, user: Option(discord.Member, "who to lend to"), amount: Option(str, "how much"),
                     interest: Option(int, "% on top (0-50)", min_value=0, max_value=50, required=False) = 10,
                     days: Option(int, "days to pay it back (1-7)", min_value=1, max_value=7, required=False) = 3):
        await self._offer(ctx, ctx.author, user, amount, interest, days)

    @iou_g.command(name="borrow", description="ask someone to spot you. they have to say yes")
    async def borrow_s(self, ctx, user: Option(discord.Member, "who to ask"), amount: Option(str, "how much"),
                       interest: Option(int, "% you'll pay on top (0-50)", min_value=0, max_value=50, required=False) = 10,
                       days: Option(int, "days you need (1-7)", min_value=1, max_value=7, required=False) = 3):
        await self._offer(ctx, user, ctx.author, amount, interest, days)

    @iou_g.command(name="pay", description="pay someone back what you owe them")
    async def pay_s(self, ctx, user: Option(discord.Member, "who you owe"), amount: Option(str, "how much, or 'all'", required=False) = "all"):
        await self._pay(ctx, user, amount)

    @iou_g.command(name="list", description="who you owe and who owes you")
    async def list_s(self, ctx):
        await self._list(ctx)

    @iou_g.command(name="forgive", description="tear up what someone owes you")
    async def forgive_s(self, ctx, user: Option(discord.Member, "who's off the hook")):
        await self._forgive(ctx, user)

    @commands.command(name="bills", aliases=["life"])
    async def bills_p(self, ctx):
        await self._bills(ctx)

    @commands.command(name="move", aliases=["moveto"])
    async def move_p(self, ctx, place: str = None):
        await self._move(ctx, place)

    @commands.command(name="insurance", aliases=["insure"])
    async def insure_p(self, ctx, state: str = None):
        await self._insure(ctx, (state or "").lower())

    @commands.command(name="lend")
    async def lend_p(self, ctx, user: discord.Member, amount: str, interest: int = 10, days: int = 3):
        await self._offer(ctx, ctx.author, user, amount, interest, days)

    @commands.command(name="borrow")
    async def borrow_p(self, ctx, user: discord.Member, amount: str, interest: int = 10, days: int = 3):
        await self._offer(ctx, user, ctx.author, amount, interest, days)

    @commands.command(name="payback", aliases=["pb"])
    async def pay_p(self, ctx, user: discord.Member, amount: str = "all"):
        await self._pay(ctx, user, amount)

    @commands.command(name="ious", aliases=["iou"])
    async def list_p(self, ctx):
        await self._list(ctx)

    @commands.command(name="writeoff")
    async def forgive_p(self, ctx, user: discord.Member):
        await self._forgive(ctx, user)


def setup(bot):
    bot.add_cog(RealLife(bot))
