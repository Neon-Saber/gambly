import copy

import discord
from discord.ext import commands

SAME = {
    "hustle flip": "flipcar", "hustle status": "hustle",
    "stocks market": "stocks", "stocks buy": "sbuy", "stocks sell": "ssell",
    "life bills": "bills", "life insurance": "insurance", "life move": "move",
    "iou pay": "payback", "iou list": "ious", "iou forgive": "writeoff", "iou lend": "lend", "iou borrow": "borrow",
    "vice shop": "vshop", "vice buy": "vbuy", "vice use": "vuse", "vice status": "vstatus", "vice rehab": "rehab",
    "vice toggle": "vicetoggle",
    "casino ban": "banuser", "casino unban": "unbanuser",
    "mod ticket-add": "add-to-ticket", "mod ranks": "ranks",
    "admin role give": "role give", "admin role take": "role take", "admin announce-channel": "setannounce",
    "admin prefix": "setprefix", "admin test-welcome": "welcome test", "admin test-levelup": "level test",
    "owner managers": "setmanager", "owner wipe-economy": "reset everyone",
    "updates channel": "updateschannel", "updates off": "updateschannel",
    "mind status": "mind", "marry propose": "propose", "marry divorce": "divorce",
    "setup build": "setup",
}


def exact(bot, q):
    c = bot.get_command(q)
    return c is not None and c.qualified_name == q


def slash_subs(bot):
    out = []
    for top in bot.pending_application_commands:
        if isinstance(top, discord.SlashCommandGroup):
            out += [c.qualified_name for c in top.walk_commands() if isinstance(c, discord.SlashCommand)]
    return out


def build_routes(bot):
    routes, missing = {}, []
    for q in slash_subs(bot):
        if exact(bot, q):
            continue
        tgt = SAME.get(q) or q.split()[-1]
        if tgt == q or bot.get_command(tgt.split()[0]) is None:
            if q.split()[0] == "setup":
                continue
            missing.append(q)
            continue
        routes[tuple(q.split())] = tgt
    return routes, missing


class Typed(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.routes = {}
        self.missing = []
        self.orig = bot.get_context
        bot.get_context = self.get_context

    def cog_unload(self):
        self.bot.get_context = self.orig

    def refresh(self):
        self.routes, self.missing = build_routes(self.bot)

    @commands.Cog.listener()
    async def on_ready(self):
        self.refresh()
        if self.missing:
            print(f"[typed] no typed version for: {', '.join(self.missing)}")

    def route(self, text):
        if not self.routes:
            self.refresh()
        words = text.split()
        for n in (3, 2):
            if len(words) < n:
                continue
            key = tuple(w.lower() for w in words[:n])
            tgt = self.routes.get(key)
            if tgt and not exact(self.bot, " ".join(key)):
                rest = text.split(None, n)
                return tgt + (" " + rest[n] if len(rest) > n else "")
        return None

    async def get_context(self, message, *, cls=commands.Context):
        ctx = await self.orig(message, cls=cls)
        if not ctx.prefix or not message.content:
            return ctx
        body = message.content[len(ctx.prefix):].lstrip()
        new = self.route(body)
        if not new:
            return ctx
        m = copy.copy(message)
        m.content = ctx.prefix + new
        return await self.orig(m, cls=cls)


def setup(bot):
    bot.add_cog(Typed(bot))
