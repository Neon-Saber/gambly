import asyncio
import re
import time
from collections import defaultdict, deque
from datetime import timedelta
from pathlib import Path

import discord
from discord import Option
from discord.ext import commands

import config_schema as cfgschema
import embeds
import logging_utils
import perms

URL_RE = re.compile(r"(?:https?://)?((?:[a-z0-9¡-￿-]+\.)+[a-z¡-￿]{2,}|xn--[a-z0-9-]+\.[a-z]{2,})(?=[/\s:?#]|$)", re.I)
SAFE = {"discord.com", "discord.gg", "discordapp.com", "discordapp.net", "discord.media", "discord.new", "discord.gift",
        "discordstatus.com", "discord.dev", "discord.co", "discordmerch.com", "discord.store",
        "steampowered.com", "steamcommunity.com", "steamstatic.com", "steamcontent.com", "steamusercontent.com",
        "steam-chat.com", "steamdeck.com", "discordjs.guide", "discord.js.org", "discordpy.readthedocs.io",
        "tenor.com", "giphy.com", "youtube.com", "youtu.be", "twitch.tv", "x.com", "twitter.com", "reddit.com",
        "imgur.com", "github.com", "google.com", "medal.tv", "discords.com", "discordbotlist.com", "disboard.org", "top.gg",
        "discover.com", "discordservers.com", "discord.me"}
TARGETS = ["discord", "discordapp", "discordnitro", "discordgift", "steamcommunity", "steampowered"]
BAIT_DOMAIN = ("nitro", "gift", "free", "claim", "airdrop", "promo", "drop", "reward", "bonus")
BAIT_TEXT = ("free nitro", "nitro for free", "free discord nitro", "steam gift", "gift you nitro",
             "nitro giveaway", "free skins", "claim your nitro", "3 months of nitro", "i'm leaving cs", "im leaving cs",
             "who wants my skins", "accidentally reported you", "accidentally reported")
EXTRA_FILE = Path(__file__).resolve().parent.parent / "phishing_domains.txt"

RAID_WINDOW = 30
RAID_CHANNELS = 3
RAID_REPEATS = 5
PING_LIMIT = 8
SCAM_TIMEOUT = 3600
SPAM_TIMEOUT = 600


def lev(a, b):
    if abs(len(a) - len(b)) > 2:
        return 9
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def load_extra():
    try:
        return {l.strip().lower() for l in EXTRA_FILE.read_text(encoding="utf-8").splitlines() if l.strip() and not l.startswith("#")}
    except OSError:
        return set()


EXTRA = load_extra()


def domains(text):
    out = []
    for m in URL_RE.finditer(text or ""):
        d = m.group(1).lower().rstrip(".")
        if d.startswith("www."):
            d = d[4:]
        out.append(d)
    return out


def is_safe(d):
    return any(d == s or d.endswith("." + s) for s in SAFE)


def scam_reason(text):
    low = (text or "").lower()
    bait = any(b in low for b in BAIT_TEXT)
    for d in domains(low):
        if is_safe(d):
            continue
        if d in EXTRA or any(d.endswith("." + x) for x in EXTRA):
            return d, "on the known phishing list"
        parts = d.split(".")
        labels = parts[:-1] if len(parts) > 1 else parts
        squashed = "".join(labels).replace("-", "")
        if any(lab.replace("-", "") in TARGETS for lab in labels):
            return d, "pretends to be an official discord/steam domain"
        for lab in labels + [squashed]:
            for t in TARGETS:
                if lab != t and len(lab) >= len(t) - 1 and 0 < lev(lab.replace("-", ""), t) <= 2:
                    return d, f"looks like a fake {t.replace('app', '')} link"
        if any(t in squashed for t in TARGETS) and any(b in d for b in BAIT_DOMAIN):
            return d, "fake discord/steam gift domain"
        if "xn--" in d and (bait or any(t in low for t in ("discord", "steam", "nitro"))):
            return d, "lookalike (punycode) domain"
        if bait:
            return d, "free nitro / skins bait with a link"
    return None


def norm(text):
    return re.sub(r"\s+", " ", (text or "").lower()).strip()


class Automod(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.recent = defaultdict(deque)
        self.cfgs = {}
        self.staff = {}
        self.wiped = {}
        self.swept = 0

    def gcfg(self, guild):
        hit = self.cfgs.get(guild.id)
        if hit and time.time() - hit[0] < 60:
            return hit[1]
        g = cfgschema.ensure_guild(cfgschema.load_cfg(), guild.id, guild.name)
        self.cfgs[guild.id] = (time.time(), g)
        return g

    def on(self, guild):
        return self.gcfg(guild).get("automod_enabled", True)

    def exempt(self, member):
        if not isinstance(member, discord.Member):
            return True
        k = (member.guild.id, member.id)
        hit = self.staff.get(k)
        if hit and time.time() - hit[0] < 120:
            return hit[1]
        try:
            v = perms.tier_of(member) >= 1 or logging_utils.is_staff(member)
        except Exception:
            v = False
        self.staff[k] = (time.time(), v)
        return v

    def looks_like_cmd(self, message):
        t = (message.content or "").lstrip()
        if t.startswith("!") and len(t) > 1:
            return self.bot.get_command(t[1:].split()[0].lower()) is not None
        if not self.bot.user:
            return False
        for m in (f"<@{self.bot.user.id}>", f"<@!{self.bot.user.id}>"):
            if t.startswith(m):
                rest = t[len(m):].split()
                return not rest or self.bot.get_command(rest[0].lower()) is not None
        return False

    async def alert(self, guild, title, member, channel, why, content, extra=None):
        e = embeds.mod_action_embed(f"🛡️ automod: {title}", member, guild.me, why, embeds.COLOR_SEVERE, extra)
        e.add_field(name="channel", value=channel.mention, inline=True)
        if content:
            e.add_field(name="what they sent", value=content[:1000], inline=False)
        if not await logging_utils.send_log(self.bot, guild, "mod", e):
            await logging_utils.send_log(self.bot, guild, "message", e)

    async def wipe(self, msgs):
        by_ch = defaultdict(list)
        for m in msgs:
            by_ch[m.channel].append(m)
        async def one_ch(ch, ms):
            if len(ms) > 1 and hasattr(ch, "delete_messages"):
                try:
                    await ch.delete_messages(ms)
                    return
                except (discord.HTTPException, discord.ClientException, AttributeError, TypeError):
                    pass
            await asyncio.gather(*(self.zap(m) for m in ms))
        await asyncio.gather(*(one_ch(c, ms) for c, ms in by_ch.items()))

    async def timeout(self, member, secs, why):
        try:
            await member.timeout(discord.utils.utcnow() + timedelta(seconds=secs), reason=f"automod: {why}")
            return True
        except (discord.Forbidden, discord.HTTPException):
            return False

    async def zap(self, msg):
        try:
            await msg.delete()
            return True
        except (discord.Forbidden, discord.NotFound, discord.HTTPException):
            return False

    async def check_scam(self, message):
        hit = scam_reason(message.content)
        if not hit:
            return False
        dom, why = hit
        _, timed = await asyncio.gather(self.zap(message), self.timeout(message.author, SCAM_TIMEOUT, f"scam link ({dom})"))
        try:
            await message.author.send(f"🛡️ your account just posted a scam link in **{message.guild.name}** (`{dom}`), so it got deleted "
                                      f"and you're timed out for an hour. if you didn't send that, your account is probably hacked: "
                                      f"change your password, turn on 2FA, and log out of every device in Discord settings.")
        except discord.HTTPException:
            pass
        await self.alert(message.guild, "scam link removed", message.author, message.channel, f"{why}: `{dom}`",
                         message.content, {"timed out": "1h" if timed else "couldn't (check my permissions)"})
        return True

    async def check_pings(self, message):
        n = len({u.id for u in message.mentions if not u.bot}) + len(message.role_mentions)
        if n < PING_LIMIT:
            return False
        _, timed = await asyncio.gather(self.zap(message), self.timeout(message.author, SPAM_TIMEOUT, f"mass ping ({n})"))
        await self.alert(message.guild, "mass ping removed", message.author, message.channel, f"pinged {n} people/roles at once",
                         message.content, {"timed out": "10m" if timed else "couldn't (check my permissions)"})
        return True

    async def check_raid(self, message, now=None):
        now = now or time.time()
        text = norm(message.content)
        if len(text) < 6 and not message.attachments:
            return False
        try:
            if self.looks_like_cmd(message):
                return False
        except Exception:
            pass
        if now - self.swept > 60:
            self.swept = now
            for k in [k for k, q in self.recent.items() if not q or now - q[-1][0] > RAID_WINDOW]:
                del self.recent[k]
            for k in [k for k, v in self.wiped.items() if now >= v[1]]:
                del self.wiped[k]
        key = text or "|".join(a.filename for a in message.attachments)
        w = self.wiped.get((message.guild.id, message.author.id))
        if w and w[0] == key and now < w[1]:
            await self.zap(message)
            return True
        q = self.recent[(message.guild.id, message.author.id)]
        q.append((now, key, message))
        while q and now - q[0][0] > RAID_WINDOW:
            q.popleft()
        same = [m for t, k, m in q if k == key]
        chans = {m.channel.id for m in same}
        if len(chans) < RAID_CHANNELS and len(same) < RAID_REPEATS:
            return False
        q.clear()
        self.wiped[(message.guild.id, message.author.id)] = (key, now + RAID_WINDOW)
        _, timed = await asyncio.gather(self.wipe(same), self.timeout(message.author, SPAM_TIMEOUT, "spam raid"))
        await self.alert(message.guild, "spam wiped", message.author, message.channel,
                         f"same message {len(same)}x across {len(chans)} channel(s) in {RAID_WINDOW}s", message.content,
                         {"deleted": str(len(same)), "timed out": "10m" if timed else "couldn't (check my permissions)"})
        return True

    @commands.Cog.listener()
    async def on_message(self, message):
        if message.author.bot or message.guild is None or not message.content and not message.attachments:
            return
        if self.exempt(message.author) or not self.on(message.guild):
            return
        if await self.check_scam(message):
            return
        if await self.check_pings(message):
            return
        await self.check_raid(message)

    @commands.Cog.listener()
    async def on_message_edit(self, before, after):
        if after.author.bot or after.guild is None or before.content == after.content:
            return
        if self.exempt(after.author) or not self.on(after.guild):
            return
        await self.check_scam(after)

    async def _toggle(self, ctx, state):
        if not ctx.guild:
            return await ctx.respond("that's a server thing", ephemeral=True) if hasattr(ctx, "respond") else await ctx.send("that's a server thing")
        reply = ctx.respond if isinstance(ctx, discord.ApplicationContext) else ctx.send
        kw = {"ephemeral": True} if isinstance(ctx, discord.ApplicationContext) else {}
        cfg = cfgschema.load_cfg()
        g = cfgschema.ensure_guild(cfg, ctx.guild.id, ctx.guild.name)
        if state in ("on", "off"):
            if perms.tier_of(ctx.author) < 5:
                return await reply("Head of Security and up can flip automod", **kw)
            g["automod_enabled"] = state == "on"
            cfgschema.save_cfg(cfg)
            self.cfgs.pop(ctx.guild.id, None)
        on = g.get("automod_enabled", True)
        me = ctx.guild.me.guild_permissions
        miss = [n for n, ok in (("Manage Messages", me.manage_messages), ("Timeout Members", me.moderate_members)) if not ok]
        await reply(f"🛡️ automod is **{'on' if on else 'off'}**. it deletes scam links (fake nitro/steam gifts, lookalike domains), "
                    f"the same message spammed across {RAID_CHANNELS}+ channels, and {PING_LIMIT}+ pings in one message, "
                    f"times the sender out and posts it to the mod log. staff are exempt."
                    + (f"\n⚠️ I'm missing **{', '.join(miss)}**, so I can't fully do my job" if miss else ""), **kw)

    @commands.slash_command(name="automod", description="see or flip the scam-link and spam filter (staff)")
    async def automod(self, ctx, state: Option(str, "turn it on or off", choices=["on", "off"], required=False) = None):
        if perms.tier_of(ctx.author) < 1:
            return await ctx.respond("staff only", ephemeral=True)
        await self._toggle(ctx, state)

    @commands.command(name="automod")
    async def automod_p(self, ctx, state: str = None):
        await self._toggle(ctx, (state or "").lower())


def setup(bot):
    bot.add_cog(Automod(bot))
