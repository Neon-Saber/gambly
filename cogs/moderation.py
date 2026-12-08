"""
Moderation commands - kick, ban, timeout (mute), warnings, purge, slowmode,
channel lock/unlock. Every action logs through logging_utils.send_log() to
whichever channel the "mod" log type is configured to in config.json - set
initially from MOD_LOG_CHANNEL_ID in .env, editable anytime from the
dashboard's Moderation & Logging tab without a restart.

Every command below is available BOTH as a slash command and as a prefix
command (e.g. `/kick` and `!kick`, or whatever prefix this server has set
in the dashboard's Server settings tab - same `command_prefix=get_prefix`
the casino commands already use, no extra wiring needed). Each pair shares
one `_do_*` method so the actual logic only exists once; the two thin
command wrappers just adapt slash vs. prefix response mechanics via
cog_utils.

Permission model:
- Server admins can always use every command here.
- Anyone with the guild's configured staff role (dashboard: Moderation &
  Logging -> Staff role; .env default: STAFF_ROLE_ID) can use everything
  except ban/unban, which need the native "Ban Members" Discord permission
  specifically (administrators have this by default).

Note: the prefix version of /ban doesn't take `delete_days` (awkward to
parse alongside a free-text reason from a plain message) - it always
leaves message history alone. Use the slash command if you need that.
"""
import time
from pathlib import Path
from datetime import timedelta, datetime, timezone

import discord
from discord.ext import commands
from discord import Option

import logging_utils
import embeds
import cog_utils as cu
import perms
import store

NO_REASON = "staff didn't say"

WARNINGS_FILE = Path(__file__).parent.parent / "warnings.json"
MAX_TIMEOUT_SECONDS = 28 * 86400  # Discord's own timeout cap
MAX_SLOWMODE_SECONDS = 21600  # Discord's own slowmode cap (6h)


def load_warnings():
    return store.load(WARNINGS_FILE)


def save_warnings(data):
    store.save(WARNINGS_FILE, data)


def staff_check():
    async def predicate(ctx):
        if not isinstance(ctx.author, discord.Member):
            return False
        ok, why = perms.allowed(ctx.author, ctx.command.name if ctx.command else "", 6)
        if ok:
            return True
        await cu.respond(ctx, why, ephemeral=True)
        raise perms.Denied()
    return commands.check(predicate)


class perms_denied(commands.CheckFailure):
    pass


def _hierarchy_ok(ctx, member):
    return perms.outranks(ctx.author, member)


class Moderation(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def log(self, guild, title, member, reason, color=embeds.COLOR_INFO, extra=None, moderator=None):
        embed = embeds.mod_action_embed(title, member, moderator, reason, color, extra)
        await logging_utils.send_log(self.bot, guild, "mod", embed)

    async def dm_notice(self, member, guild_name, action, reason):
        try:
            embed = discord.Embed(
                title=f"heads up: you got {action} in {guild_name}",
                description=f"**reason:** {reason or NO_REASON}",
                color=embeds.COLOR_SEVERE,
            )
            await member.send(embed=embed)
        except discord.HTTPException:
            pass  # DMs closed, oh well

    async def _require_hierarchy(self, ctx, member, action):
        """Every command below that acts on a specific member's account
        (kick/ban/mute/unmute/warn/clearwarnings/purge-by-member) calls
        this first. Returns False (and already told the user why) if
        blocked - caller just needs to `return` in that case."""
        if _hierarchy_ok(ctx, member):
            return True
        await cu.respond(ctx, f"you can't {action} someone your rank or higher. take it up the chain", ephemeral=True)
        return False

    # ---------------------------------------------------------------- kick --
    async def _do_kick(self, ctx, member, reason):
        reason = (reason or "").strip() or NO_REASON
        if not await self._require_hierarchy(ctx, member, "kick"):
            return
        await self.dm_notice(member, ctx.guild.name, "kicked", reason)
        await ctx.guild.kick(member, reason=f"{ctx.author} ({ctx.author.id}): {reason}")
        await self.log(ctx.guild, "member kicked", member, reason, color=embeds.COLOR_SEVERE, moderator=ctx.author)
        await cu.respond(ctx, f"👢 **{member}** got the boot. {reason}")

    @commands.slash_command(name="kick", description="kick a member from the server")
    @staff_check()
    async def kick(self, ctx, member: Option(discord.Member, "who"),
                   reason: Option(str, "why", required=False) = None):
        await self._do_kick(ctx, member, reason)

    @commands.command(name="kick")
    @staff_check()
    async def kick_cmd(self, ctx, member: discord.Member, *, reason: str = None):
        await self._do_kick(ctx, member, reason)

    # ----------------------------------------------------------------- ban --
    async def _do_ban(self, ctx, user, reason, delete_days=0):
        reason = (reason or "").strip() or NO_REASON
        member = None
        try:
            member = await commands.MemberConverter().convert(ctx, user)
        except commands.BadArgument:
            pass

        if member is not None:
            if not await self._require_hierarchy(ctx, member, "ban"):
                return
            await self.dm_notice(member, ctx.guild.name, "banned", reason)
            await ctx.guild.ban(member, reason=f"{ctx.author} ({ctx.author.id}): {reason}",
                                delete_message_days=delete_days)
            target_display = member
        else:
            try:
                user_id = int(user.strip("<@!>"))
            except ValueError:
                return await cu.respond(ctx, "can't find that person, and that's not a user ID either", ephemeral=True)
            await ctx.guild.ban(discord.Object(id=user_id),
                                reason=f"{ctx.author} ({ctx.author.id}): {reason}",
                                delete_message_days=delete_days)
            target_display = await self.bot.fetch_user(user_id)

        await self.log(ctx.guild, "member banned", target_display, reason, color=embeds.COLOR_SEVERE, moderator=ctx.author)
        await cu.respond(ctx, f"🔨 **{target_display}** is gone. banned. {reason}")

    @commands.slash_command(name="ban", description="ban a member (or a raw user ID) from the server")
    @staff_check()
    async def ban(self, ctx, user: Option(str, "member mention, username, or raw user ID"),
                  reason: Option(str, "why", required=False) = None,
                  delete_days: Option(int, "days of message history to delete", min_value=0, max_value=7, required=False) = 0):
        await self._do_ban(ctx, user, reason, delete_days)

    @commands.command(name="ban")
    @staff_check()
    async def ban_cmd(self, ctx, user: str, *, reason: str = None):
        await self._do_ban(ctx, user, reason, delete_days=0)

    async def _do_unban(self, ctx, user_id):
        try:
            uid = int(str(user_id).strip("<@!>"))
        except ValueError:
            return await cu.respond(ctx, "that's not a user ID. it's a long number, copy it from their profile", ephemeral=True)
        try:
            user = await self.bot.fetch_user(uid)
            await ctx.guild.unban(user, reason=f"unbanned by {ctx.author} ({ctx.author.id})")
        except discord.NotFound:
            return await cu.respond(ctx, "they're not banned here", ephemeral=True)
        await self.log(ctx.guild, "member unbanned", user, None, color=embeds.COLOR_INFO, moderator=ctx.author)
        await cu.respond(ctx, f"✅ **{user}** is unbanned. second chances and all that")

    @commands.slash_command(name="unban", description="lift a ban by user ID")
    @staff_check()
    async def unban(self, ctx, user_id: Option(str, "the banned user's ID")):
        await self._do_unban(ctx, user_id)

    @commands.command(name="unban")
    @staff_check()
    async def unban_cmd(self, ctx, user_id: str):
        await self._do_unban(ctx, user_id)

    # ------------------------------------------------------------- timeout --
    async def _do_mute(self, ctx, member, seconds, reason):
        reason = (reason or "").strip() or NO_REASON
        if not await self._require_hierarchy(ctx, member, "mute"):
            return
        cap = perms.mute_cap(ctx.author)
        if seconds > cap:
            return await cu.respond(ctx, f"your rank tops out at {cu.format_duration(cap)} mutes", ephemeral=True)
        until = discord.utils.utcnow() + timedelta(seconds=seconds)
        await member.timeout(until, reason=f"{ctx.author} ({ctx.author.id}): {reason}")
        human = cu.format_duration(seconds)
        await self.log(ctx.guild, "member muted", member, reason, color=embeds.COLOR_WARN,
                        extra={"duration": human}, moderator=ctx.author)
        await cu.respond(ctx, f"🔇 **{member}** is muted for {human}. {reason}")

    @commands.slash_command(name="mute", description="timeout a member so they can't send messages/talk for a while")
    @staff_check()
    async def mute(self, ctx, member: Option(discord.Member, "who"),
                   duration: Option(str, "how long - e.g. 10m, 2h, 1d (a bare number means minutes)"),
                   reason: Option(str, "why", required=False) = None):
        try:
            seconds = cu.parse_duration(duration, default_unit="m")
        except ValueError as e:
            return await cu.respond(ctx, str(e), ephemeral=True)
        if seconds > MAX_TIMEOUT_SECONDS:
            return await cu.respond(ctx, "Discord caps timeouts at 28 days. if it's that bad, just ban them", ephemeral=True)
        await self._do_mute(ctx, member, seconds, reason)

    @commands.command(name="mute")
    @staff_check()
    async def mute_cmd(self, ctx, member: discord.Member, duration: str, *, reason: str = None):
        try:
            seconds = cu.parse_duration(duration, default_unit="m")
        except ValueError as e:
            return await cu.respond(ctx, str(e), ephemeral=True)
        if seconds > MAX_TIMEOUT_SECONDS:
            return await cu.respond(ctx, "Discord caps timeouts at 28 days. if it's that bad, just ban them", ephemeral=True)
        await self._do_mute(ctx, member, seconds, reason)

    async def _do_unmute(self, ctx, member):
        if not await self._require_hierarchy(ctx, member, "unmute"):
            return
        await member.timeout(None, reason=f"unmuted by {ctx.author} ({ctx.author.id})")
        await self.log(ctx.guild, "member unmuted", member, None, color=embeds.COLOR_INFO, moderator=ctx.author)
        await cu.respond(ctx, f"🔊 **{member}** can talk again")

    @commands.slash_command(name="unmute", description="remove an active timeout from a member")
    @staff_check()
    async def unmute(self, ctx, member: Option(discord.Member, "who")):
        await self._do_unmute(ctx, member)

    @commands.command(name="unmute")
    @staff_check()
    async def unmute_cmd(self, ctx, member: discord.Member):
        await self._do_unmute(ctx, member)

    # -------------------------------------------------------------- warns --
    async def _do_warn(self, ctx, member, reason):
        reason = (reason or "").strip() or NO_REASON
        if not await self._require_hierarchy(ctx, member, "warn"):
            return
        data = load_warnings()
        gid, uid = str(ctx.guild.id), str(member.id)
        data.setdefault(gid, {}).setdefault(uid, [])
        data[gid][uid].append({"reason": reason, "by": ctx.author.id, "at": time.time()})
        save_warnings(data)
        count = len(data[gid][uid])
        await self.dm_notice(member, ctx.guild.name, "warned", reason)
        await self.log(ctx.guild, "member warned", member, reason, color=embeds.COLOR_WARN,
                        extra={"total warnings": str(count)}, moderator=ctx.author)
        await cu.respond(ctx, f"⚠️ **{member}** got warned. that's strike #{count}. {reason}")

    @commands.slash_command(name="warn", description="log a warning against a member")
    @staff_check()
    async def warn(self, ctx, member: Option(discord.Member, "who"), reason: Option(str, "why", required=False) = None):
        await self._do_warn(ctx, member, reason)

    @commands.command(name="warn")
    @staff_check()
    async def warn_cmd(self, ctx, member: discord.Member, *, reason: str = None):
        await self._do_warn(ctx, member, reason)

    async def _do_warnings(self, ctx, member):
        data = load_warnings()
        entries = data.get(str(ctx.guild.id), {}).get(str(member.id), [])
        if not entries:
            return await cu.respond(ctx, f"**{member}** has a clean record. for now", ephemeral=True)
        embed = discord.Embed(title=f"{member}'s rap sheet", color=embeds.COLOR_WARN)
        for i, w in enumerate(entries[-15:], 1):
            when = discord.utils.format_dt(datetime.fromtimestamp(w["at"], tz=timezone.utc), "R")
            embed.add_field(name=f"#{i} — {when}", value=f"{w['reason']} (by <@{w['by']}>)", inline=False)
        await cu.respond(ctx, embed=embed, ephemeral=True)

    @commands.slash_command(name="warnings", description="see a member's warning history")
    @staff_check()
    async def warnings_cmd(self, ctx, member: Option(discord.Member, "who")):
        await self._do_warnings(ctx, member)

    @commands.command(name="warnings")
    @staff_check()
    async def warnings_prefix_cmd(self, ctx, member: discord.Member):
        await self._do_warnings(ctx, member)

    async def _do_clearwarnings(self, ctx, member):
        if not await self._require_hierarchy(ctx, member, "clear warnings for"):
            return
        data = load_warnings()
        gid, uid = str(ctx.guild.id), str(member.id)
        had_any = bool(data.get(gid, {}).get(uid))
        data.setdefault(gid, {})[uid] = []
        save_warnings(data)
        await self.log(ctx.guild, "warnings cleared", member, None, color=embeds.COLOR_INFO, moderator=ctx.author)
        await cu.respond(ctx, f"🧹 **{member}**'s record is wiped clean" if had_any else f"**{member}** was already clean")

    @commands.slash_command(name="clearwarns", description="wipe a member's warning history")
    @staff_check()
    async def clearwarnings(self, ctx, member: Option(discord.Member, "who")):
        await self._do_clearwarnings(ctx, member)

    @commands.command(name="clearwarns", aliases=["clearwarnings"])
    @staff_check()
    async def clearwarnings_cmd(self, ctx, member: discord.Member):
        await self._do_clearwarnings(ctx, member)

    # -------------------------------------------------------------- purge --
    async def _do_purge(self, ctx, amount, member):
        if member is not None and not await self._require_hierarchy(ctx, member, "purge messages from"):
            return
        if amount > perms.purge_cap(ctx.author):
            return await cu.respond(ctx, f"your rank can only purge {perms.purge_cap(ctx.author)} at a time", ephemeral=True)
        await cu.maybe_defer(ctx, ephemeral=True)
        # pycord's own purge() calls check(message) unconditionally - it
        # doesn't special-case check=None like you'd expect, so passing
        # None here (the normal no-target-member case) crashes inside
        # pycord itself with "TypeError: 'NoneType' object is not
        # callable". Always hand it a real callable instead.
        check = (lambda m: m.author.id == member.id) if member else (lambda m: True)
        try:
            deleted = await ctx.channel.purge(limit=amount, check=check)
        except discord.Forbidden:
            # by far the most common real-world cause of purge blowing up -
            # bot role (or a channel-specific permission overwrite) is
            # missing Manage Messages in THIS channel. Surfacing this
            # directly instead of letting it fall through to the generic
            # "something broke, check console" handler saves a console trip
            # for the one purge failure mode that isn't actually a bug.
            await cu.followup(ctx, "❌ I can't delete anything here, I'm missing Manage Messages. "
                                    "check my role's permissions here (server settings or this "
                                    "channel's own permission overwrites can both block it).", ephemeral=True)
            return
        except discord.HTTPException as e:
            await cu.followup(ctx, f"❌ discord said no ({e}). messages older than 14 days can't be bulk-deleted, "
                                    f"so try a smaller amount or delete them by hand.", ephemeral=True)
            return
        detail = f"{len(deleted)} message(s) in #{ctx.channel.name}" + (f" from {member}" if member else "")
        await self.log(ctx.guild, "messages purged", ctx.author, detail, color=embeds.COLOR_INFO, moderator=ctx.author)
        await cu.followup(ctx, f"🧹 deleted {len(deleted)} message(s)", ephemeral=True)

    @commands.slash_command(name="purge", description="bulk-delete recent messages in this channel")
    @staff_check()
    async def purge(self, ctx, amount: Option(int, "how many messages", min_value=1, max_value=100),
                    member: Option(discord.Member, "only delete messages from this member", required=False) = None):
        await self._do_purge(ctx, amount, member)

    @commands.command(name="purge")
    @staff_check()
    async def purge_cmd(self, ctx, amount: int, member: discord.Member = None):
        if amount < 1 or amount > 100:
            return await cu.respond(ctx, "1 to 100 messages. pick a number in there", ephemeral=True)
        # the invoking !purge message itself counts as one to clean up too
        await self._do_purge(ctx, amount + 1, member)

    # ----------------------------------------------------------- slowmode --
    async def _do_slowmode(self, ctx, seconds):
        human = cu.format_duration(seconds)
        await ctx.channel.edit(slowmode_delay=seconds)
        await self.log(ctx.guild, "slowmode changed", ctx.author, f"#{ctx.channel.name} -> {human if seconds else '0s'}",
                        color=embeds.COLOR_INFO, moderator=ctx.author)
        await cu.respond(ctx, f"🐌 {ctx.channel.mention} is on {human} slowmode. everyone breathe" if seconds
                          else f"slowmode's off in {ctx.channel.mention}. go nuts")

    def _parse_slowmode_duration(self, raw):
        """0/off/none/disable all mean "turn it off" - parse_duration()
        rejects a literal 0 (it treats "nothing parsed" as an error), so
        that case is special-cased here before handing off to it."""
        cleaned = str(raw).strip().lower()
        if cleaned in ("0", "off", "none", "disable", "disabled"):
            return 0
        seconds = cu.parse_duration(raw, default_unit="s")
        if seconds > MAX_SLOWMODE_SECONDS:
            raise ValueError(f"Discord caps slowmode at {cu.format_duration(MAX_SLOWMODE_SECONDS)}")
        return seconds

    @commands.slash_command(name="slowmode", description="set this channel's slowmode delay")
    @staff_check()
    async def slowmode(self, ctx, duration: Option(str, "e.g. 10s, 5m, 1h, or 'off' to disable (max 6h)")):
        try:
            seconds = self._parse_slowmode_duration(duration)
        except ValueError as e:
            return await cu.respond(ctx, str(e), ephemeral=True)
        await self._do_slowmode(ctx, seconds)

    @commands.command(name="slowmode")
    @staff_check()
    async def slowmode_cmd(self, ctx, duration: str):
        try:
            seconds = self._parse_slowmode_duration(duration)
        except ValueError as e:
            return await cu.respond(ctx, str(e), ephemeral=True)
        await self._do_slowmode(ctx, seconds)

    # --------------------------------------------------------- lock/unlock --
    async def _do_lock(self, ctx, reason):
        reason = (reason or "").strip() or NO_REASON
        overwrite = ctx.channel.overwrites_for(ctx.guild.default_role)
        overwrite.send_messages = False
        await ctx.channel.set_permissions(ctx.guild.default_role, overwrite=overwrite,
                                           reason=f"locked by {ctx.author}")
        await self.log(ctx.guild, "channel locked", ctx.author, reason, color=embeds.COLOR_WARN,
                        extra={"channel": ctx.channel.mention}, moderator=ctx.author)
        await cu.respond(ctx, f"🔒 {ctx.channel.mention} is locked. {reason}")

    @commands.slash_command(name="lock", description="stop @everyone sending messages in this channel")
    @staff_check()
    async def lock(self, ctx, reason: Option(str, "why", required=False) = None):
        await self._do_lock(ctx, reason)

    @commands.command(name="lock")
    @staff_check()
    async def lock_cmd(self, ctx, *, reason: str = None):
        await self._do_lock(ctx, reason)

    async def _do_unlock(self, ctx):
        overwrite = ctx.channel.overwrites_for(ctx.guild.default_role)
        overwrite.send_messages = None
        await ctx.channel.set_permissions(ctx.guild.default_role, overwrite=overwrite,
                                           reason=f"unlocked by {ctx.author}")
        await self.log(ctx.guild, "channel unlocked", ctx.author, None, color=embeds.COLOR_INFO,
                        extra={"channel": ctx.channel.mention}, moderator=ctx.author)
        await cu.respond(ctx, f"🔓 {ctx.channel.mention} is open again. behave")

    @commands.slash_command(name="unlock", description="let @everyone send messages in this channel again")
    @staff_check()
    async def unlock(self, ctx):
        await self._do_unlock(ctx)

    @commands.command(name="unlock")
    @staff_check()
    async def unlock_cmd(self, ctx):
        await self._do_unlock(ctx)

    # note: MissingPermissions / generic errors are all handled centrally by
    # bot.py's on_application_command_error (slash) and would need
    # on_command_error (prefix) if bot.py adds one later - it doesn't
    # currently define one, so prefix permission errors currently just
    # print to console via discord.py's default behavior rather than
    # replying in-channel. Slash commands (the primary interface) are
    # unaffected either way.


def setup(bot):
    bot.add_cog(Moderation(bot))