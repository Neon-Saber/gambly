import asyncio
from datetime import datetime, timezone

import discord
from discord import Option
from discord.ext import commands, tasks

import changelog
import config_schema as cfgschema
import perms
import store

KEY = "updates"
COLOR = 0x74C0FC


def slash_names(bot):
    out = {}
    for top in bot.pending_application_commands:
        for c in (top.walk_commands() if isinstance(top, discord.SlashCommandGroup) else [top]):
            if isinstance(c, discord.SlashCommand):
                out[c.qualified_name] = c.description or ""
    return out


def all_entries():
    data = store.load(KEY, {})
    es = list(changelog.ENTRIES) + list(data.get("auto", []))
    return sorted(es, key=lambda e: e["at"], reverse=True)


def entry_embed(e):
    em = discord.Embed(title=f"🆕 {e['title']}", description="\n".join(f"• {l}" for l in e["lines"])[:4000], color=COLOR)
    em.set_footer(text=e["at"].split(".")[0])
    return em


class Updates(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.ran = False
        self.again.start()

    def cog_unload(self):
        self.again.cancel()

    @tasks.loop(minutes=10)
    async def again(self):
        if not self.ran:
            return
        try:
            await self.post_all()
        except Exception as e:
            print(f"[updates] couldn't post updates: {e}")

    @again.before_loop
    async def before_again(self):
        await self.bot.wait_until_ready()

    def diff_cmds(self):
        now = slash_names(self.bot)
        if not now:
            return
        data = store.load(KEY, {})
        old = data.get("cmds")
        data["cmds"] = sorted(now)
        if old is not None:
            said = " ".join(" ".join(e["lines"]) for e in changelog.ENTRIES)
            new = [n for n in sorted(now) if n not in old and f"/{n}`" not in said]
            gone = [n for n in old if n not in now and f"/{n}`" not in said]
            if new or gone:
                lines = [f"new: `/{n}`" + (f", {now[n]}" if now[n] else "") for n in new]
                lines += [f"removed: `/{n}`" for n in gone]
                at = datetime.now(timezone.utc).strftime("%Y-%m-%d.%H%M%S")
                title = "new commands" if new and not gone else "commands changed"
                data.setdefault("auto", []).append({"at": at, "title": title, "lines": lines})
                data["auto"] = data["auto"][-30:]
        store.save(KEY, data)

    async def post_all(self):
        es = all_entries()
        if not es:
            return
        newest = es[0]["at"]
        async with store.locked(cfgschema.CFG_FILE):
            cfg = cfgschema.load_cfg()
            todo = []
            for gid, g in cfg.items():
                if not isinstance(g, dict) or not g.get("updates_channel_id"):
                    continue
                seen = g.get("updates_seen")
                if seen and seen >= newest:
                    continue
                fresh = [e for e in es if e["at"] > seen][:5] if seen else es[:1]
                todo.append((gid, g["updates_channel_id"], list(reversed(fresh))))
                g["updates_seen"] = newest
            if todo:
                cfgschema.save_cfg(cfg)
        for gid, ch_id, fresh in todo:
            ch = self.bot.get_channel(int(ch_id))
            if not ch:
                continue
            for e in fresh:
                try:
                    await ch.send(embed=entry_embed(e))
                except discord.HTTPException:
                    break

    @commands.Cog.listener()
    async def on_ready(self):
        if self.ran:
            return
        self.ran = True
        await asyncio.sleep(25)
        try:
            await asyncio.to_thread(self.diff_cmds)
        except Exception as e:
            print(f"[updates] couldn't check commands: {e}")
        try:
            await self.post_all()
        except Exception as e:
            print(f"[updates] couldn't post updates: {e}")

    async def show(self, ctx, n):
        es = all_entries()[:max(1, min(n or 3, 5))]
        reply = ctx.respond if isinstance(ctx, discord.ApplicationContext) else ctx.send
        if not es:
            return await reply("nothing new. suspicious")
        await reply(embeds=[entry_embed(e) for e in es])

    @commands.slash_command(name="whatsnew", description="what changed in the bot lately")
    async def whatsnew(self, ctx, how_many: Option(int, "how many updates (1-5)", min_value=1, max_value=5, required=False) = 3):
        await self.show(ctx, how_many)

    @commands.command(name="whatsnew", aliases=["updates", "changelog", "news"])
    async def whatsnew_p(self, ctx, n: int = 3):
        await self.show(ctx, n)

    upd = discord.SlashCommandGroup("updates", "where bot update posts go")

    async def set_ch(self, ctx, ch):
        reply = ctx.respond if isinstance(ctx, discord.ApplicationContext) else ctx.send
        kw = {"ephemeral": True} if isinstance(ctx, discord.ApplicationContext) else {}
        if not ctx.guild:
            return await reply("that's a server thing", **kw)
        if perms.tier_of(ctx.author) < 6 and not ctx.author.guild_permissions.manage_guild:
            return await reply("management and up only", **kw)
        if ch is not None:
            me = ch.permissions_for(ctx.guild.me)
            if not (me.send_messages and me.embed_links):
                return await reply(f"I can't post embeds in {ch.mention}. give me Send Messages and Embed Links there first", **kw)
        async with store.locked(cfgschema.CFG_FILE):
            cfg = cfgschema.load_cfg()
            g = cfgschema.ensure_guild(cfg, ctx.guild.id, ctx.guild.name)
            g["updates_channel_id"] = str(ch.id) if ch else None
            es = all_entries()
            g["updates_seen"] = es[0]["at"] if es else None
            cfgschema.save_cfg(cfg)
        if ch is None:
            return await reply("📴 update posts are off", **kw)
        await reply(f"📬 bot updates go to {ch.mention} now. here's the latest one", **kw)
        if es:
            try:
                await ch.send(embed=entry_embed(es[0]))
            except discord.HTTPException:
                pass

    @upd.command(name="channel", description="post every bot update in a channel (management)")
    async def upd_channel(self, ctx, channel: Option(discord.TextChannel, "where to post")):
        await self.set_ch(ctx, channel)

    @upd.command(name="off", description="stop posting bot updates (management)")
    async def upd_off(self, ctx):
        await self.set_ch(ctx, None)

    @commands.command(name="updateschannel", aliases=["updatechannel"])
    async def upd_p(self, ctx, channel: discord.TextChannel = None):
        await self.set_ch(ctx, channel)


def setup(bot):
    bot.add_cog(Updates(bot))
