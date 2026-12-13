import json, os, random, time, asyncio, traceback, re, contextlib, signal, sys
from pathlib import Path

from dotenv import load_dotenv
load_dotenv()  # must run before any of our own modules import (store.py reads
                # UPSTASH_REDIS_REST_URL/TOKEN from the environment at import
                # time, so this has to happen first or it never sees .env)

import discord
from discord.ext import commands, tasks
from discord import Option

import config_schema as cfgschema
import logging_utils
import embeds
import cog_utils as cu
import store
import vices
import life
import gangs
import love
import mind
from cogs.moderation import load_warnings, save_warnings

TOKEN = os.getenv("DISCORD_TOKEN", "PUT_YOUR_BOT_TOKEN_HERE")

# ---------------- single-server lock ----------------
# this build is locked to one server. set GUILD_ID in .env to your server's
# ID (right-click the server icon in Discord with Developer Mode on ->
# "Copy Server ID"). slash commands sync ONLY to this guild (near-instant,
# instead of the up-to-an-hour wait for global commands), and on_ready will
# make the bot leave any other server it somehow ends up in.
#
# everything else that used to be read straight from the environment here
# (STAFF_ROLE_ID, MOD_LOG_CHANNEL_ID, TICKET_CATEGORY_ID, etc.) now lives in
# config.json instead, via config_schema.py / logging_utils.py - the .env
# values for those still work, but only as the one-time DEFAULT the first
# time this guild's config gets created. after that the dashboard's
# Moderation & Logging tab is the source of truth, live, no restart needed.
GUILD_ID = os.getenv("GUILD_ID", "").strip()
GUILD_ID = int(GUILD_ID) if GUILD_ID.isdigit() else None
OWNERS = {int(i) for i in os.getenv("BOT_ADMIN_IDS", "").replace(" ", "").split(",") if i.isdigit()}
_owners_loaded = False

# economy numbers - been tweaking these since testing on my server, ppl kept
# hitting the daily too easy so bumped the cooldown back up
starting_bal = 1000
daily_amt = 250
DAILY_WAIT = 86400
WORK_WAIT = 3600
ROB_WAIT = 3600 * 3
CRIME_WAIT = 2700  # 45m - riskier than /work so shorter isn't fair, keeping it close
BEG_WAIT = 300  # 5m - tiny amount so no real reason to gate it hard
econ_file = Path(__file__).parent / "economy.json"
# separate ledger for anywhere there's no server attached - straight DMs,
# group DMs, and (via user-install) servers Discord won't hand us guild-level
# member data for. one shared "personal" bucket, keyed by user id, so your
# personal balance follows you between every DM/group chat instead of each
# one starting fresh.
personal_econ_file = Path(__file__).parent / "personal_economy.json"
cfg_file = Path(__file__).parent / "config.json"  # kept for reference; config_schema.py (CFG_FILE) is now the actual source of truth
log_file = Path(__file__).parent / "activity.json"
settings_file = Path(__file__).parent / "settings.json"
history_file = Path(__file__).parent / "balance_history.json"

# loan/shop numbers
LOAN_MAX = starting_bal * 2
LOAN_INTEREST = 0.20
LOAN_TERM = 86400  # 24h to pay it back before the house comes collecting
BANK_INTEREST = 0.02  # small daily interest on whatever's sitting in the bank

# hilo: payout per correct guess is odds-based (see HiLo.guess), not flat -
# HILO_HOUSE_EDGE is the edge taken off the mathematically fair payout for
# whatever the actual odds were on that specific guess (~8%, similar to the
# other games here). HILO_MAX_ROUNDS/MAX_POT_MULTIPLE are a hard backstop
# on top of that - even with fair odds a long streak is still *possible*,
# just increasingly rare, so these exist purely so a math mistake here or
# in some future change can't reproduce the runaway-pot exploit again.
HILO_HOUSE_EDGE = 0.08
HILO_MAX_ROUNDS = 25
HILO_MAX_POT_MULTIPLE = 500  # pot can never exceed 500x the original bet

# rebirth - a prestige reset. once your bal+bank clears the requirement you
# can cash it all in to permanently boost your earnings AND your luck (both
# grow with every rebirth, no cap), unlock higher business tiers and rarer
# shop items, and start climbing again from a clean slate. rebirths reset
# EVERYTHING economy-side (bal, bank, loan, business, investments, upgrades,
# shop inventory, streaks) - only your badge case and the rebirth count
# itself survive. requirement grows each time so it stays a real milestone.
REBIRTH_BASE_REQUIREMENT = 10_000
REBIRTH_GROWTH = 2.2  # each rebirth needs this much more net worth than the last
REBIRTH_MULT_PER = 0.5  # +50% to /work, /crime, and /collect earnings per rebirth (1.5x, 2x, 2.5x, ...)
REBIRTH_LUCK_PER = 0.0105  # +1.05 percentage points of success chance per rebirth on /crime, /rob, /beg
REBIRTH_LUCK_CAP = 0.35  # hard ceiling so luck alone can never make those a sure thing
REBIRTH_MAX = 7  # hard cap - at 7 that's a 4.5x earnings multiplier and +7.35% luck, kept intentionally modest


def rebirth_requirement(count):
    return int(REBIRTH_BASE_REQUIREMENT * (REBIRTH_GROWTH ** count))


def rebirth_mult(a):
    return 1 + REBIRTH_MULT_PER * a.get("rebirths", 0)


def rebirth_luck(a):
    return min(REBIRTH_LUCK_CAP, REBIRTH_LUCK_PER * a.get("rebirths", 0))


# business tiers / shop items / upgrades that only unlock once you've
# rebirthed enough times - the "more content the more you rebirth" hook.
# anything not listed here has no rebirth requirement (0).
BUSINESS_REBIRTH_REQ = {"empire": 1, "conglomerate": 2, "syndicate": 3, "monopoly": 4, "cartel": 5}
SHOP_REBIRTH_REQ = {"platinum_shield": 1, "midas_touch": 2}
UPGRADE_REBIRTH_REQ = {"empire_visionary": 1}


async def grant_rebirth_roles(guild, member, rebirths, g_cfg):
    # stacking rewards, same pattern as leveling's role grants: hand out
    # every configured role at or below the rebirth count just reached that
    # the member doesn't already have. never removes anything.
    rebirth_roles = g_cfg.get("rebirth_roles", {})
    if not rebirth_roles:
        return
    to_add = []
    for cnt_str, role_id in rebirth_roles.items():
        try:
            if int(cnt_str) > rebirths:
                continue
        except (TypeError, ValueError):
            continue
        role = guild.get_role(int(role_id)) if role_id else None
        if role and role not in member.roles:
            to_add.append(role)
    if to_add:
        try:
            await member.add_roles(*to_add, reason=f"reached {rebirths} rebirth(s)")
        except discord.Forbidden:
            print(f"[rebirth] missing permission to grant rebirth roles in '{guild.name}' - "
                  f"check the bot's role position and Manage Roles permission")


SHOP = {
    "shield": {"price": 300, "label": "Rottweiler", "emoji": "🐕",
               "desc": "nobody can /rob you for 24h. he bites"},
    "charm": {"price": 200, "label": "Grandma's Rosary", "emoji": "📿",
              "desc": "doubles your next /daily. she's praying for you, god knows why"},
    "insurance": {"price": 400, "label": "Bootleg Insurance", "emoji": "📄",
                  "desc": "the next person who robs you gets nothing. the fine print is in crayon"},
    "vault": {"price": 0, "label": "Panic Room", "emoji": "🚪",
              "desc": "made from 3 rottweilers and some drywall. 48h rob-proof and half the vig on your loan. can't be bought"},
    "lockpick": {"price": 250, "label": "Bobby Pin", "emoji": "📌",
                 "desc": "your next /rob is a sure thing. a rottweiler still eats you though"},
    "energy_drink": {"price": 150, "label": "Gas Station Energy Drink", "emoji": "🥫",
                     "desc": "resets /work and /crime cooldowns. your heart will file a complaint"},
    "stopwatch": {"price": 200, "label": "Burner Phone", "emoji": "📱",
                  "desc": "new number, new you. resets your /rob cooldown"},
    "fake_id": {"price": 300, "label": "Sketchy Fake ID", "emoji": "🪪",
                "desc": "says you're 34 and from Delaware. skip the fine next time /crime goes bad"},
    "getaway_bike": {"price": 350, "label": "Stolen BMX", "emoji": "🚲",
                     "desc": "pedal off and skip the fine next time a /rob goes bad"},
    "four_leaf_clover": {"price": 550, "label": "Lucky Clover", "emoji": "🍀",
                         "desc": "+50% on your next /work or /crime. probably just a regular clover with three friends"},
    "piggy_bank": {"price": 450, "label": "Coffee Can Savings", "emoji": "🥫",
                   "desc": "doubles the bank interest on your next /daily. boomer finance, but it works"},
    "platinum_shield": {"price": 900, "label": "Pit Bull With Issues", "emoji": "🐶",
                        "desc": "72h of nobody robbing you. needs 1 rebirth"},
    "midas_touch": {"price": 3000, "label": "Rigged Horseshoe", "emoji": "🧲",
                    "desc": "doubles your next /work, /crime or /collect. needs 2 rebirths"},
    "steel_vault": {"price": 1200, "label": "Doomsday Bunker", "emoji": "🛖",
                    "desc": "7 days rob-proof. comes with canned beans"},
    "lucky_dice": {"price": 400, "label": "Loaded Dice", "emoji": "🎲",
                   "desc": "your next /crime can't fail. don't ask how"},
    "overtime_pass": {"price": 550, "label": "Unpaid Intern", "emoji": "🧑‍💼",
                      "desc": "your next /collect ignores the 24h cap. he's doing it for the exposure"},
    "night_vision": {"price": 350, "label": "Creepy Binoculars", "emoji": "🔭",
                     "desc": "see exactly how much your next /rob target was holding"},
    "debt_relief": {"price": 700, "label": "Bankruptcy Lawyer", "emoji": "⚖️",
                    "desc": "knocks 25% off what you owe the loan shark. bills by the hour, somehow worth it"},
}


def item_name(key, table=None):
    it = (table or SHOP).get(key) or UPGRADES.get(key) or {}
    return f"{it['emoji']} {it['label']}" if it.get("emoji") else it.get("label", key)


ITEM_ALIASES = {"dog": "shield", "rottweiler": "shield", "rosary": "charm", "pin": "lockpick", "bobby_pin": "lockpick",
                "energy": "energy_drink", "phone": "stopwatch", "burner": "stopwatch", "id": "fake_id", "bmx": "getaway_bike",
                "bike": "getaway_bike", "clover": "four_leaf_clover", "can": "piggy_bank", "pitbull": "platinum_shield",
                "pit_bull": "platinum_shield", "horseshoe": "midas_touch", "bunker": "steel_vault", "dice": "lucky_dice",
                "loaded_dice": "lucky_dice", "intern": "overtime_pass", "binoculars": "night_vision", "lawyer": "debt_relief",
                "panic_room": "vault"}


def find_item(raw, table):
    k = (raw or "").lower().strip().replace(" ", "_").replace("-", "_").replace("'", "")
    if k in table:
        return k
    if ITEM_ALIASES.get(k) in table:
        return ITEM_ALIASES[k]
    for key, it in table.items():
        if it.get("label", "").lower().replace(" ", "_").replace("-", "_").replace("'", "") == k:
            return key
    return None


def item_choices(table):
    return [discord.OptionChoice(name=v.get("label", k), value=k) for k, v in table.items()]

# permanent one-time upgrades - bought separately from the consumable SHOP
# above since they're never used up or pawned, just owned forever once bought
UPGRADES = {
    "briefcase": {"price": 800, "label": "Pleather Briefcase", "emoji": "💼",
                  "desc": "+25% on every /work. people take you seriously now, for some reason"},
    "resume": {"price": 1200, "label": "Lied-On Résumé", "emoji": "📃",
               "desc": "15 minutes off your /work cooldown. you're \"proficient in Excel\" now"},
    "silver_tongue": {"price": 1500, "label": "Gift of Gab", "emoji": "👅",
                      "desc": "+20% on every /crime. you could sell sand in the desert"},
    "thick_skin": {"price": 1000, "label": "Cousin Who's a Lawyer", "emoji": "🧑‍⚖️",
                   "desc": "every /crime fine is cut in half. he's not technically licensed in this state"},
    "getaway_car": {"price": 2200, "label": "Hotwired Civic", "emoji": "🚗",
                    "desc": "45 minutes off your /rob cooldown. the check engine light has been on since 2014"},
    "loyalty_card": {"price": 1800, "label": "Banker's Golf Buddy", "emoji": "⛳",
                     "desc": "double the bank interest on every /daily. you let him win, he lets you win"},
    "loan_shark_friend": {"price": 2500, "label": "Loan Shark's Godson", "emoji": "🦈",
                          "desc": "half the vig on every /loan. stacks with the panic room"},
    "empire_visionary": {"price": 6000, "label": "LinkedIn Thought Leader", "emoji": "🧠",
                         "desc": "+15% on every /collect. needs 1 rebirth and an unbearable personality"},
}

# passive-income businesses - buy a tier, income builds up hourly whether
# you're online or not, claim it anytime with /collect. buying a higher tier
# fully replaces (and auto-collects) whatever you had before.
BUSINESS_TIERS = {
    "stand": {"price": 500, "hourly": 15, "label": "Lemonade Stand (Health Code Pending)"},
    "shop": {"price": 2500, "hourly": 60, "label": "Corner Store With a Back Room"},
    "casino": {"price": 10000, "hourly": 300, "label": "Basement Poker Night"},
    "empire": {"price": 40000, "hourly": 1000, "label": "Strip Mall Casino"},
    "conglomerate": {"price": 150000, "hourly": 3500, "label": "Riverboat Casino"},
    "syndicate": {"price": 350000, "hourly": 10000, "label": "Offshore Sportsbook"},
    "monopoly": {"price": 900000, "hourly": 25000, "label": "Vegas Strip Resort"},
    "cartel": {"price": 2200000, "hourly": 58000, "label": "Casino Barge in International Waters"},
}
BUSINESS_ORDER = ["stand", "shop", "casino", "empire", "conglomerate", "syndicate", "monopoly", "cartel"]
BUSINESS_CAP_HOURS = 24  # income stops piling up after this long uncollected

GAME_COMMANDS = {"coinflip", "slots", "dice", "roulette", "blackjack", "allin", "war", "hilo", "crash", "mines",
                  "plinko", "horserace", "poker", "wheel", "keno", "baccarat", "rps", "ladder"}
HOLIDAY_SYMS = {"🎄": 40, "🎁": 25, "⛄": 15, "🦌": 10, "🔔": 5, "⭐": 2}


# ---------------- shorthand amount parsing for prefix (!) AND slash (/) commands ----------------
# used to be prefix-only ("!bet 15k" / "!deposit 1.5m" / "!give @user 2b"),
# with slash options left as Discord's plain int field - so /bet couldn't
# take "15k" or "all" the way !bet could. parse_amount_core is now the one
# place that logic lives; the Amount converter (prefix) and the
# parse_slash_amount* helpers (slash) both just call into it with whatever
# balance "all" should resolve against, so both interfaces genuinely accept
# identical input instead of two versions that drift out of sync.
AMOUNT_SUFFIXES = {"k": 1_000, "m": 1_000_000, "b": 1_000_000_000}
MAX_BET_AMOUNT = 10 ** 15  # sanity ceiling, independent of anyone's real balance - nobody legitimately needs more than this in one command


def parse_amount_core(raw, balance):
    """Pure parsing, no ctx/IO - easier to reason about and test in
    isolation than a converter. Returns an int or raises ValueError with a
    message that's safe to show directly to whoever typed it."""
    raw = str(raw).strip().lower().replace(",", "").replace("_", "").replace(" ", "")
    if not raw:
        raise ValueError("how much? `250`, `15k`, `1.5m` or `all`")
    if raw in ("all", "max", "everything"):
        if balance <= 0:
            raise ValueError("\"all\" of nothing is still nothing")
        return balance
    mult = AMOUNT_SUFFIXES.get(raw[-1])
    num_part = raw[:-1] if mult else raw
    mult = mult or 1
    try:
        value = float(num_part)
    except ValueError:
        raise ValueError(f"`{raw}` isn't a number. try `250`, `15k`, `1.5m`, `1b` or `all`")
    value = int(value * mult)
    if value <= 0:
        raise ValueError("nice try. it has to be more than zero")
    if value > MAX_BET_AMOUNT:
        raise ValueError(f"calm down, Bezos. max is {MAX_BET_AMOUNT:,}")
    return value


class Amount(commands.Converter):
    async def convert(self, ctx, argument):
        space = get_space(ctx)
        econ = loadEcon(econ_file_for(space))
        a = acct(econ, space, ctx.author)
        try:
            return parse_amount_core(argument, a["bal"])
        except ValueError as e:
            raise commands.BadArgument(str(e))


async def parse_slash_amount(ctx, raw):
    """Slash-side counterpart to Amount - 'all' resolves to wallet balance.
    Covers every slash command that bets/spends/moves wallet chips (games,
    give, bounty, invest, deposit). Replies with a specific ephemeral error
    and returns None on anything invalid; the caller bails out on None."""
    space = get_space(ctx)
    econ = loadEcon(econ_file_for(space))
    a = acct(econ, space, ctx.author)
    try:
        return parse_amount_core(raw, a["bal"])
    except ValueError as e:
        await reply(ctx, content=str(e), ephemeral=True)
        return None


async def parse_slash_amount_bank(ctx, raw):
    """Same as parse_slash_amount but 'all' resolves to BANK balance - only
    !withdraw/withdraw actually pulls from that pool, so it's the one place
    'all' has to mean something other than the wallet."""
    space = get_space(ctx)
    econ = loadEcon(econ_file_for(space))
    a = acct(econ, space, ctx.author)
    try:
        return parse_amount_core(raw, a.get("bank", 0))
    except ValueError as e:
        await reply(ctx, content=str(e), ephemeral=True)
        return None


async def parse_slash_amount_loan(ctx, raw):
    """Same again but 'all' resolves to the full remaining loan owed, not
    any balance - repaying is bounded by what you owe, not what you have."""
    space = get_space(ctx)
    econ = loadEcon(econ_file_for(space))
    a = acct(econ, space, ctx.author)
    loan = a.get("loan")
    owed = loan["owed"] if loan else 0
    try:
        return parse_amount_core(raw, owed)
    except ValueError as e:
        await reply(ctx, content=str(e), ephemeral=True)
        return None


# ---------------- runtime-tunable settings, editable from the admin panel ----------------
# these are the knobs that used to be hardcoded constants above. the constants
# still exist as fallback defaults so the bot works fine with no settings.json
# at all, but the admin panel can override them without touching code/restarting
def loadSettings():
    return store.load(settings_file)


def get_setting(key, default):
    return loadSettings().get(key, default)


# ---------------- lightweight in-memory anti-spam guard ----------------
# not persisted on purpose - just needs to survive between two clicks a
# second apart, resets are fine on bot restart
last_action = {}


def spam_check(member):
    now = time.time()
    last = last_action.get(member.id, 0)
    last_action[member.id] = now
    return (now - last) >= 1.5


def pop_rig(guild, user):
    # dev/testing aid only: when the server owner turns testmode on with
    # ?testmode, THEIR OWN bets always win so payout math/embeds/balance
    # updates can be checked quickly. everyone else's games (including other
    # admins) are always fair random - this never touches other players'
    # outcomes. listed in ?help, logged on toggle so it's never silent.
    if not guild:
        return None
    gcfg = get_guild_cfg(loadCfg(), guild)
    if gcfg.get("testmode") and is_owner(user, guild):
        return "win"
    return None


# ---------------- server tax + weekly tournament stat tracking ----------------
async def take_tax(guild, delta):
    """positive delta only - skims tax_pct into the server pot, returns what's
    left. (this used to be defined but never actually called anywhere, so the
    tax_pct dashboard setting silently did nothing - it's wired into the
    games' win paths now.) async because store.locked is async - see store.py."""
    if delta <= 0:
        return delta
    async with store.locked(cfgschema.CFG_FILE):
        all_cfg = loadCfg()
        g = get_guild_cfg(all_cfg, guild)
        pct = g.get("tax_pct", 0)
        if pct <= 0:
            return delta
        tax = int(delta * pct / 100)
        if tax > 0:
            g["server_pot"] = g.get("server_pot", 0) + tax
            saveCfg(all_cfg)
    return delta - tax


def record_game(guild, member, net):
    # feeds both the weekly tournament (biggest single win) and the activity
    # count (most active gambler) - checked/reset by the background loop
    all_cfg = loadCfg()
    g = get_guild_cfg(all_cfg, guild)
    wk = g.setdefault("week", {"period_start": time.time(), "biggest_win": None, "activity": {}})
    uid = str(member.id)
    wk["activity"][uid] = wk["activity"].get(uid, 0) + 1
    if net > 0 and (wk["biggest_win"] is None or net > wk["biggest_win"]["amount"]):
        wk["biggest_win"] = {"user_id": uid, "name": member.display_name, "amount": net}
    saveCfg(all_cfg)


def award(a, key, label, guild_name=None):
    badges = a.setdefault("badges", [])
    if key not in badges:
        badges.append(key)
        if guild_name:
            log_event(guild_name, f"{a['name']} unlocked the '{label}' badge")


def check_bet_badges(a, guild_name, bet_amount, bal_before, net):
    # called after a game resolves - bal_before is the balance BEFORE the bet
    # was placed, net is win/loss amount (positive = won, negative = lost)
    if bet_amount >= 5000:
        award(a, "whale", "Whale", guild_name)
    if bal_before <= 50 and a["bal"] >= 2000:
        award(a, "comeback_kid", "Back From the Dead", guild_name)
    mind.on_bet(a, bet_amount, bal_before, net)
    if net > 0:
        a["win_streak"] = a.get("win_streak", 0) + 1
        if a["win_streak"] >= 5:
            award(a, "win_streak", "Heater", guild_name)
    else:
        a["win_streak"] = 0

debug = False

# need message_content for the prefix commands to actually read what people type,
# and members so @mentions/name lookups resolve properly. gotta turn both of these
# on in the dev portal under Bot > Privileged Gateway Intents or none of this works
INTENT_LEVEL = int(os.getenv("GAMBLY_INTENTS", "2") or 2)
intents = discord.Intents.default()
intents.message_content = INTENT_LEVEL >= 2 and os.getenv("GAMBLY_MESSAGE_CONTENT", "1") != "0"
intents.members = INTENT_LEVEL >= 1
CONTENT_OK = intents.message_content
if not CONTENT_OK:
    print("[intents] running WITHOUT message content - typed commands only work as @Gambly <command>, slash works as normal")
if not intents.members:
    print("[intents] running WITHOUT the members intent - welcomes, member counts and name lookups will be spotty")


def get_prefix(bot_, message):
    return commands.when_mentioned(bot_, message)


def typed_prefix(guild=None):
    return f"@{bot.user.name} " if bot.user else "@Gambly "


bot = commands.Bot(
    command_prefix=get_prefix,
    intents=intents,
    help_command=None,
    # single-server build: register slash commands to just this guild so
    # they show up within seconds instead of the up-to-an-hour global sync.
    # falls back to a global sync if GUILD_ID isn't set yet.
    auto_sync_commands=False,
    # guild-install ONLY. the original multi-server version of this bot also
    # allowed user-install (Discord's "Apps" tab -> add to your own account,
    # then use its slash commands anywhere, including servers the bot was
    # never added to, and DMs). that's incompatible with the single-server
    # lock this build adds - a user-installed command bypasses the lock
    # completely, since it doesn't require the bot to be a member of
    # anywhere - and mixing the two integration types is also what was
    # causing the "Unknown Integration" errors and commands vanishing after
    # sync. guild-install matches how every command here actually expects
    # to run (ctx.guild, moderation permissions, per-guild config, etc.).
    default_command_integration_types={discord.IntegrationType.guild_install},
)


# ---------------- per-game channel locking (global check on every command) ----------------
class GameChannelLocked(commands.CheckFailure):
    """Raised (instead of a plain False) so on_application_command_error
    can recognize this specific case and not pile a generic "something
    broke" message on top of the "play that in #channel instead" message
    the check below already sent."""
    pass


async def _game_channel_check(ctx):
    cmd_name = ctx.command.name if ctx.command else None
    if not cmd_name or cmd_name not in cu.GAME_CHANNEL_ALIASES:
        return True  # not a channel-locked game - never blocked
    if not ctx.guild:
        return True  # DMs/group chats have no channels to lock to

    all_cfg = loadCfg()
    g = get_guild_cfg(all_cfg, ctx.guild)
    if cmd_name in (g.get("disabled_games") or []):
        await cu.respond(ctx, f"`{cmd_name}` is closed. staff pulled the plug on it", ephemeral=True)
        raise GameChannelLocked()
    channel_id, changed = cu.resolve_game_channel(ctx.guild, g, cmd_name)
    if changed:
        saveCfg(all_cfg)

    if channel_id is None or ctx.channel.id == channel_id:
        return True

    await cu.respond(ctx, f"wrong table. that game lives in <#{channel_id}>", ephemeral=True)
    raise GameChannelLocked()


bot.add_check(_game_channel_check)

ANYWHERE = {"report", "Report Message", "close-ticket", "deletemydata"}
STAFF_TOPS = {"mod", "casino", "admin", "owner", "setup"}
STAFF_ONLY = {"welcome", "level", "diag", "testmode", "reset", "setbalance", "setmanager", "setprefix", "setannounce",
              "addchips", "removechips", "banuser", "unbanuser", "forgive", "giveaway", "wipe-economy", "status"}


async def _channel_rules_check(ctx):
    if not ctx.guild or ctx.command is None or ctx.command.name in ANYWHERE:
        return True
    g = get_guild_cfg(loadCfg(), ctx.guild)
    quiet = {str(c) for c in (g.get("quiet_channels") or [])}
    homes = g.get("cmd_channels") or {}
    if not quiet and not homes:
        return True
    import perms
    name = ctx.command.name
    top = ctx.command.qualified_name.split()[0]
    if top in STAFF_TOPS or name in STAFF_ONLY or name in perms.MOD_TIERS or name in perms.CASINO_CMDS \
            or name in perms.HOST_CMDS:
        return True
    here = str(getattr(ctx.channel, "parent_id", None) or ctx.channel.id) if isinstance(ctx.channel, discord.Thread) else str(ctx.channel.id)
    home = homes.get(top) or homes.get(name)
    if home and ctx.guild.get_channel(int(home)) is None:
        home = None
    if home:
        if here == str(home):
            return True
        msg = f"wrong room, take it to <#{home}>"
    elif here in quiet:
        cc = g.get("commands_channel")
        msg = f"not in here. bot stuff goes in <#{cc}>" if cc and ctx.guild.get_channel(int(cc)) else "not in here, this channel is for talking"
    else:
        return True
    if isinstance(ctx, discord.ApplicationContext):
        await ctx.respond(msg, ephemeral=True)
    else:
        await ctx.send(f"{ctx.author.mention} {msg}", delete_after=8)
        if here in quiet:
            try:
                await ctx.message.delete()
            except discord.HTTPException:
                pass
    raise GameChannelLocked()


bot.add_check(_channel_rules_check)


async def _tier_check(ctx):
    if isinstance(ctx, discord.ApplicationContext) or ctx.guild is None or ctx.command is None:
        return True
    import perms
    name = ctx.command.name
    if name in perms.MOD_TIERS or name in perms.CASINO_CMDS or name in perms.HOST_CMDS:
        ok, why = perms.allowed(ctx.author, name)
        if not ok:
            await ctx.send(why)
            raise GameChannelLocked()
    return True


bot.add_check(_tier_check)


# ---------------- "space" abstraction: server vs. personal (DM/group chat) ----------------
# every economy/config function below (ensure_guild, acct, get_guild_cfg, log_event,
# take_tax, record_game, is_banned, is_manager, is_owner, pop_rig...) only ever touches
# .id and .name on whatever "guild-shaped" thing you hand it. that's on purpose - it
# means a real discord.Guild AND this little stand-in both work everywhere those
# functions get called, with zero changes to the functions themselves.
#
# when there's no real guild (a DM, a group DM, or a user-installed slash command run
# somewhere Discord won't give us guild data), everyone gets bucketed into this single
# shared "personal" space instead. balances there live in personal_economy.json,
# completely separate from any server's economy.json, and follow you across every DM.
class PersonalSpace:
    id = "dm"
    name = "Direct Messages"
    owner_id = None  # nobody "owns" the DM space, so is_owner() always says no

    def get_member(self, user_id):
        return None  # no member cache outside a real guild - callers fall back to stored names


PERSONAL_SPACE = PersonalSpace()


def get_space(ctx):
    """the guild-or-personal-space for wherever this command was run"""
    return ctx.guild if ctx.guild else PERSONAL_SPACE


def is_real_guild(space):
    return isinstance(space, discord.Guild)


def econ_file_for(space):
    return personal_econ_file if not is_real_guild(space) else econ_file


# ---------------- economy save/load ----------------
# balances are now split per-server, economy.json looks like:
# { "<guild id>": { "name": "cool server", "users": { "<user id>": {...} } } }
# storing the guild/user names alongside the numbers so the admin panel can
# show real names without needing its own discord connection
def loadEcon(file=None):
    # file defaults to the server ledger so every pre-existing call site that
    # doesn't pass one (guild-only commands) behaves exactly like before
    file = file or econ_file
    return store.load(file)


def save(econ, file=None):
    file = file or econ_file
    store.save(file, econ)


def ensure_guild(econ, guild):
    gid = str(guild.id)
    if gid not in econ:
        econ[gid] = {"name": guild.name, "users": {}}
    else:
        econ[gid]["name"] = guild.name  # keep it fresh if the server gets renamed
    return econ[gid]


def new_acct(name):
    return {
        "name": name, "bal": get_setting("starting_bal", starting_bal), "bank": 0,
        "hide_bank": False,
        "last_daily": 0, "last_work": 0, "last_rob": 0, "last_crime": 0, "last_beg": 0,
        "loan": None, "shield_until": 0, "charm": False, "insurance": False, "lockpick": False,
        "fake_id": False, "getaway_bike": False, "clover": False, "piggy_bank": False, "midas": False,
        "lucky_dice": False, "overtime_pass": False, "night_vision": False,
        "inv": {"shield": 0, "charm": 0, "vault": 0, "insurance": 0, "lockpick": 0, "energy_drink": 0,
                "stopwatch": 0, "fake_id": 0, "getaway_bike": 0, "four_leaf_clover": 0, "piggy_bank": 0,
                "platinum_shield": 0, "midas_touch": 0, "steel_vault": 0, "lucky_dice": 0,
                "overtime_pass": 0, "night_vision": 0, "debt_relief": 0},
        "vault_interest_until": 0,
        "investments": [],
        "badges": [],
        "daily_streak": 0,
        "win_streak": 0,
        "business": None,
        "upgrades": {},
        "rebirths": 0,
    }


def check_loan(u, guild_name):
    # runs every time an account is touched. two jobs:
    # 1) if a loan just went past due, the house helps itself to whatever's
    #    sitting in wallet+bank
    # 2) if it's ALREADY defaulted, the remaining debt compounds 5%/day til
    #    it's paid off - staying defaulted isn't a free pass
    loan = u.get("loan")
    if not loan:
        return

    if loan.get("defaulted"):
        last_grow = loan.get("last_grow", loan.get("due", time.time()))
        days = int((time.time() - last_grow) // 86400)
        if days >= 1:
            grown = int(loan["owed"] * (1.05 ** days))
            if grown > loan["owed"]:
                loan["owed"] = grown
                loan["last_grow"] = last_grow + days * 86400
                log_event(guild_name, f"{u['name']}'s defaulted debt grew to {chips(loan['owed'])}")
        return

    if time.time() < loan["due"]:
        return
    owed = loan["owed"]
    avail = max(0, u["bal"]) + u["bank"]
    if avail >= owed:
        from_bal = min(max(0, u["bal"]), owed)
        u["bal"] -= from_bal
        u["bank"] -= (owed - from_bal)
        u["loan"] = None
        log_event(guild_name, f"the shark collected {chips(owed)} from {u['name']}'s wallet and bank, loan's paid")
    else:
        if u["bal"] > 0:
            u["bal"] = 0
        u["bank"] = 0
        loan["owed"] = owed - avail
        loan["defaulted"] = True
        loan["last_grow"] = time.time()
        award(u, "survived_default", "Kneecaps Intact", guild_name)
        log_event(guild_name, f"{u['name']} defaulted. got cleaned out and still owes {chips(loan['owed'])}, growing 5% a day")


def check_investments(u, guild_name):
    # matured investments pay out automatically the next time the account's
    # touched, no need for a separate /collect command
    still_locked = []
    for inv in u.get("investments", []):
        if time.time() >= inv["matures"]:
            u["bal"] += inv["payout"]
            log_event(guild_name, f"{u['name']}'s investment paid out {chips(inv['payout'])}")
        else:
            still_locked.append(inv)
    u["investments"] = still_locked


_FLAGS = {}


def life_flags(guild):
    if not is_real_guild(guild):
        return True, True
    gid = guild.id
    hit = _FLAGS.get(gid)
    if hit and time.time() - hit[0] < 60:
        return hit[1]
    try:
        g = get_guild_cfg(loadCfg(), guild)
        v = (g.get("mind_enabled", True), g.get("dating_enabled", True))
    except Exception:
        v = (True, True)
    _FLAGS[gid] = (time.time(), v)
    return v


def acct(econ, guild, member):
    g = ensure_guild(econ, guild)
    uid = str(member.id)
    if uid not in g["users"]:
        g["users"][uid] = new_acct(member.display_name)
    else:
        u = g["users"][uid]
        u["name"] = member.display_name  # refresh in case they changed nick
        u.setdefault("last_work", 0)
        u.setdefault("last_rob", 0)
        u.setdefault("last_crime", 0)
        u.setdefault("last_beg", 0)
        u.setdefault("bank", 0)
        u.setdefault("hide_bank", False)
        u.setdefault("loan", None)
        u.setdefault("shield_until", 0)
        u.setdefault("charm", False)
        u.setdefault("insurance", False)
        u.setdefault("lockpick", False)
        u.setdefault("fake_id", False)
        u.setdefault("getaway_bike", False)
        u.setdefault("clover", False)
        u.setdefault("piggy_bank", False)
        u.setdefault("midas", False)
        u.setdefault("lucky_dice", False)
        u.setdefault("overtime_pass", False)
        u.setdefault("night_vision", False)
        u.setdefault("inv", {"shield": 0, "charm": 0, "vault": 0, "insurance": 0, "lockpick": 0, "energy_drink": 0})
        u["inv"].setdefault("insurance", 0)
        u["inv"].setdefault("lockpick", 0)
        u["inv"].setdefault("energy_drink", 0)
        u["inv"].setdefault("stopwatch", 0)
        u["inv"].setdefault("fake_id", 0)
        u["inv"].setdefault("getaway_bike", 0)
        u["inv"].setdefault("four_leaf_clover", 0)
        u["inv"].setdefault("piggy_bank", 0)
        u["inv"].setdefault("platinum_shield", 0)
        u["inv"].setdefault("midas_touch", 0)
        u["inv"].setdefault("steel_vault", 0)
        u["inv"].setdefault("lucky_dice", 0)
        u["inv"].setdefault("overtime_pass", 0)
        u["inv"].setdefault("night_vision", 0)
        u["inv"].setdefault("debt_relief", 0)
        u.setdefault("vault_interest_until", 0)
        u.setdefault("investments", [])
        u.setdefault("badges", [])
        u.setdefault("business", None)
        u.setdefault("upgrades", {})
        u.setdefault("daily_streak", 0)
        u.setdefault("win_streak", 0)
        u.setdefault("rebirths", 0)
        check_loan(u, g["name"])
        check_investments(u, g["name"])
        life.tick(u, g["users"], lambda t: log_event(g["name"], t))
        m_on, d_on = life_flags(guild)
        for k, on in (("mind_off", m_on), ("love_off", d_on)):
            if on:
                u.pop(k, None)
            else:
                u[k] = True
        love.tick(u, g["users"], uid)
        mind.tick(u)
        tb = gangs.bonus(g, u)
        if tb:
            u["turf_b"] = tb
        else:
            u.pop("turf_b", None)
        if u["bal"] + u["bank"] >= 10000:
            award(u, "high_roller", "High Roller", g["name"])
    return g["users"][uid]


def chips(n):
    return f"🪙 {n:,} chips"


def broke():
    return random.choice(["you can't bet chips you don't have", "the house doesn't take IOUs", "that bet bounced",
                          "check your wallet, then check it again", "nice try, the cashier can count"])


# ---------------- activity log, mostly for the admin panel ----------------
# not every coinflip, just the stuff worth an admin actually seeing:
# loans, shop buys, bans, manager changes, resets
def log_event(guild_name, text):
    entries = store.load(log_file, default=[])
    entries.append({"ts": time.time(), "guild": guild_name, "text": text})
    entries = entries[-500:]  # keep it from growing forever
    store.save(log_file, entries)


# ---------------- per-server config (prefix, managers, bans) ----------------
def loadCfg():
    return cfgschema.load_cfg()


def saveCfg(c):
    cfgschema.save_cfg(c)


def get_guild_cfg(all_cfg, guild):
    # `guild` is either a real discord.Guild or the PersonalSpace stand-in
    # (see PersonalSpace above) - both have .id and .name, which is all
    # ensure_guild() needs. centralized in config_schema.py now so the bot
    # and the dashboard can't drift out of sync on what fields exist/default to.
    return cfgschema.ensure_guild(all_cfg, guild.id, guild.name)


def is_manager(member, guild):
    # admins are always managers, no need to set anything up for that
    if member.guild_permissions.administrator:
        return True
    import perms
    if perms.tier_of(member) >= perms.CASINO_TIER or perms.sides(member) & {"dealer", "host"}:
        return True
    g = get_guild_cfg(loadCfg(), guild)
    if member.id in g["managers"]:
        return True
    if g["manager_role"] and any(r.id == g["manager_role"] for r in member.roles):
        return True
    return False


def is_owner(member, guild):
    return guild.owner_id == member.id


def is_banned(member, space):
    # only an explicit manager-issued ban locks someone out of the games.
    # defaulting on a loan used to also trigger this automatically, but
    # that meant a bad bet could wipe someone's wallet AND lock them out
    # of every game with no way to earn their way back out except grinding
    # /work, /crime, /beg - unfair for something that isn't rule-breaking.
    # the debt still compounds daily in check_loan() until it's paid off,
    # that's punishment enough; being in debt no longer bans you from playing.
    g = get_guild_cfg(loadCfg(), space)
    return member.id in g["banned"]


# helper so i dont have to write ctx.respond vs ctx.send branches everywhere,
# slash commands use ApplicationContext (.respond), prefix commands use
# regular Context (.send). both take content/embed/view so this just picks the right one.
#
# `embeds` (plural) is for when a single embed would blow past Discord's
# 4096-char description cap (see chunk_help_text/HELP_TEXT below) - pass a
# list of embeds instead of a single `embed`. only one of embed/embeds should
# be given at a time.
async def reply(ctx, content=None, embed=None, embeds=None, view=None, ephemeral=False):
    # BUG FIX: this used to not return/track the sent message at all, so
    # every game view (HiLo/BJ/Mines/Duel/AllIn) had no way to reach its own
    # message later. That's what made a game "stop responding" once its
    # view's timeout elapsed (45s/60s/120s) - discord.py silently stops
    # routing button clicks to a timed-out view, but with no on_timeout
    # handler AND no message reference to edit even if one existed, the
    # buttons just sat there looking clickable forever with nothing behind
    # them. This gets busier-looking the more concurrent activity there is,
    # since players are more likely to get pulled into other commands and
    # wander past their own game's timeout window before clicking back in -
    # but the root cause is the dead view, not the traffic itself.
    #
    # ctx.respond() (slash commands) doesn't reliably hand back a real
    # discord.Message the same way ctx.send() (prefix commands) does across
    # pycord versions/paths, so original_response() is used to normalize
    # both to an editable Message.
    if hasattr(ctx, "respond"):
        if embeds is not None:
            await ctx.respond(content=content, embeds=embeds, view=view, ephemeral=ephemeral)
        else:
            await ctx.respond(content=content, embed=embed, view=view, ephemeral=ephemeral)
        try:
            msg = await ctx.interaction.original_response()
        except Exception:
            msg = None
    else:
        if embeds is not None:
            msg = await ctx.send(content=content, embeds=embeds, view=view)
        else:
            msg = await ctx.send(content=content, embed=embed, view=view)
    if view is not None:
        view.message = msg
    return msg


def need_guild(ctx):
    # most economy commands now work fine outside a server (see get_space /
    # PersonalSpace above) - this is only for the genuinely server-only stuff:
    # multiplayer commands (give/rob/duel/bounty) that need another real
    # member, guild-wide views (leaderboard/debtors/bounties), and admin/
    # management commands (setprefix, banuser, setmanager, etc.)
    return ctx.guild is not None


@tasks.loop(hours=1)
async def weekly_tournament_check():
    # runs hourly, only actually pays out once 7 days have passed since a
    # server's "week" tracking period started. resets the tracker after.
    all_cfg = loadCfg()
    changed = False
    for gid, g in list(all_cfg.items()):
        if gid == PERSONAL_SPACE.id:
            continue  # no weekly tournament for the personal/DM space, it's solo
        wk = g.get("week")
        if not wk or time.time() - wk.get("period_start", time.time()) < 7 * 86400:
            continue
        guild = bot.get_guild(int(gid))
        if not guild:
            continue
        econ = loadEcon()
        payouts = []
        biggest = wk.get("biggest_win")
        if biggest:
            member = guild.get_member(int(biggest["user_id"]))
            if member:
                a = acct(econ, guild, member)
                prize = 1000
                a["bal"] += prize
                payouts.append(f"🏆 biggest hit: {member.display_name} took the house for a ride (+{chips(prize)})")
        activity = wk.get("activity", {})
        if activity:
            top_uid = max(activity, key=activity.get)
            member = guild.get_member(int(top_uid))
            if member:
                a = acct(econ, guild, member)
                prize = 500
                a["bal"] += prize
                payouts.append(f"🎰 biggest degenerate: {member.display_name}, who should probably go outside (+{chips(prize)})")
        save(econ)
        g["week"] = {"period_start": time.time(), "biggest_win": None, "activity": {}}
        changed = True
        channel_id = g.get("announce_channel")
        if channel_id and payouts:
            channel = guild.get_channel(channel_id)
            if channel:
                try:
                    await channel.send("**this week at the tables**\n" + "\n".join(payouts) + "\nnew week starts now. the house always wins eventually")
                except discord.Forbidden:
                    pass
    if changed:
        saveCfg(all_cfg)


@weekly_tournament_check.before_loop
async def before_weekly_tournament_check():
    await bot.wait_until_ready()


import hashlib

_CMD_HASH_FILE = Path(__file__).parent / ".command_hash.json"


HOME_ONLY = {"mod", "casino", "admin", "owner", "setup", "report", "Report Message", "rank", "levels", "status",
             "close-ticket", "leaderboard", "give", "rob", "bounty", "bounties", "duel", "debtors", "lottery", "buyticket", "revive"}


def scope_commands():
    everywhere = {discord.IntegrationType.guild_install, discord.IntegrationType.user_install}
    ctxs = {discord.InteractionContextType.guild, discord.InteractionContextType.bot_dm,
            discord.InteractionContextType.private_channel}
    for c in bot.pending_application_commands:
        if GUILD_ID and c.name in HOME_ONLY:
            c.guild_ids = [GUILD_ID]
            c.integration_types = None
            c.contexts = None
        else:
            c.guild_ids = None
            c.integration_types = set(everywhere)
            c.contexts = set(ctxs)


def _command_hashes(scope):
    hashes = {}
    for c in bot.pending_application_commands:
        if bool(c.guild_ids) != (scope == "guild"):
            continue
        d = c.to_dict()
        for k in ("contexts", "integration_types"):
            if isinstance(d.get(k), list):
                d[k] = sorted(d[k])
        blob = json.dumps(d, sort_keys=True, default=str)
        hashes[c.name] = hashlib.sha256(blob.encode()).hexdigest()
    return hashes


def _load_cached_hashes():
    if not _CMD_HASH_FILE.exists():
        return {}, {}
    try:
        cached = json.loads(_CMD_HASH_FILE.read_text())
    except Exception:
        return {}, {}
    if "guild" in cached:
        return cached.get("guild", {}), cached.get("global", {})
    return cached.get("commands", {}), {}


def _save_cached_hashes(guild_h, global_h):
    _CMD_HASH_FILE.write_text(json.dumps({"guild": guild_h, "global": global_h}))


async def _sync_commands_incrementally(new_hashes, old_hashes):
    to_create = [name for name in new_hashes if name not in old_hashes]
    to_delete = [name for name in old_hashes if name not in new_hashes]
    to_edit = [name for name in new_hashes
               if name in old_hashes and new_hashes[name] != old_hashes[name]]
    if not (to_create or to_delete or to_edit):
        return
    remote = await bot.http.get_guild_commands(bot.application_id, GUILD_ID)
    remote_ids = {c["name"]: c["id"] for c in remote}
    local_by_name = {c.name: c for c in bot.pending_application_commands if c.guild_ids}
    for name in to_create:
        await bot.http.upsert_guild_command(bot.application_id, GUILD_ID, local_by_name[name].to_dict())
    for name in to_edit:
        remote_id = remote_ids.get(name)
        if remote_id is None:
            await bot.http.upsert_guild_command(bot.application_id, GUILD_ID, local_by_name[name].to_dict())
        else:
            await bot.http.edit_guild_command(bot.application_id, GUILD_ID, int(remote_id), local_by_name[name].to_dict())
    for name in to_delete:
        remote_id = remote_ids.get(name)
        if remote_id is not None:
            await bot.http.delete_guild_command(bot.application_id, GUILD_ID, int(remote_id))
    untouched = len(new_hashes) - len(to_create) - len(to_edit)
    print(f"server commands: {len(to_create)} created, {len(to_edit)} edited, {len(to_delete)} deleted, {untouched} untouched")


async def _register_ids():
    local = {c.name: c for c in bot.pending_application_commands}
    remote = []
    try:
        remote += await bot.http.get_global_commands(bot.application_id)
    except Exception as e:
        print(f"couldn't fetch global commands: {e}")
    if GUILD_ID:
        try:
            remote += await bot.http.get_guild_commands(bot.application_id, GUILD_ID)
        except Exception as e:
            print(f"couldn't fetch server commands: {e}")
        extra = []
        for gid in kept_servers():
            if bot.get_guild(int(gid)) is None:
                continue
            try:
                extra += await bot.http.get_guild_commands(bot.application_id, int(gid))
            except Exception as e:
                print(f"couldn't fetch commands for {gid}: {e}")
    n = 0
    for r in remote:
        c = local.get(r["name"])
        if c is not None:
            c.id = int(r["id"])
            bot._application_commands[c.id] = c
            n += 1
    for r in (extra if GUILD_ID else []):
        c = local.get(r["name"])
        if c is not None:
            bot._application_commands[int(r["id"])] = c
    print(f"linked {n} commands")


async def sync_everything(force=False):
    guild_h, global_h = _command_hashes("guild"), _command_hashes("global")
    old_guild, old_global = _load_cached_hashes()
    if GUILD_ID and (force or guild_h != old_guild):
        print(f"syncing server commands to {GUILD_ID}...")
        if force:
            await bot.http.bulk_upsert_guild_command(bot.application_id, GUILD_ID,
                                                     [c.to_dict() for c in bot.pending_application_commands if c.guild_ids])
        else:
            await _sync_commands_incrementally(guild_h, old_guild)
    if GUILD_ID and (force or guild_h != old_guild):
        for gid in kept_servers():
            if bot.get_guild(int(gid)) is None:
                continue
            try:
                await sync_server(int(gid))
            except Exception as e:
                print(f"couldn't sync commands to {gid}: {e}")
    if force or global_h != old_global:
        print(f"syncing {len(global_h)} personal-app commands (can take a few minutes to show up everywhere)...")
        await bot.http.bulk_upsert_global_commands(bot.application_id,
                                                   [c.to_dict() for c in bot.pending_application_commands if not c.guild_ids])
    if guild_h == old_guild and global_h == old_global and not force:
        print(f"commands unchanged ({len(guild_h)} server / {len(global_h)} personal) - skipping sync")
    _save_cached_hashes(guild_h, global_h)


@bot.event
async def on_connect():
    try:
        await sync_everything()
    except Exception as e:
        print(f"sync failed ({e}) - trying a full one")
        try:
            await sync_everything(force=True)
        except Exception as e2:
            print(f"full sync failed too: {e2}")
    await _register_ids()


def kept_servers():
    d = store.load("servers", {})
    return d if isinstance(d, dict) else {}


def keep_server(guild, by):
    d = kept_servers()
    d[str(guild.id)] = {"name": guild.name, "by": str(by), "at": int(time.time())}
    store.save("servers", d)


def forget_server(gid):
    d = kept_servers()
    if d.pop(str(gid), None) is not None:
        store.save("servers", d)


def allowed_here(guild, kept=None):
    if not GUILD_ID or guild.id == GUILD_ID:
        return True
    return str(guild.id) in (kept if kept is not None else kept_servers())


async def load_owners():
    global _owners_loaded
    if _owners_loaded:
        return
    try:
        info = await bot.application_info()
        if info.team:
            OWNERS.update(m.id for m in info.team.members)
        elif info.owner:
            OWNERS.add(info.owner.id)
        _owners_loaded = True
    except discord.HTTPException as e:
        print(f"couldn't look up the app owner: {e}")


async def who_added(guild):
    for wait in (0, 3, 6):
        if wait:
            await asyncio.sleep(wait)
        try:
            async for e in guild.audit_logs(limit=10, action=discord.AuditLogAction.bot_add):
                if e.target and e.target.id == bot.user.id and e.user:
                    return e.user.id
        except discord.Forbidden:
            return "no audit log"
        except discord.HTTPException:
            pass
    return None


async def sync_server(gid):
    await bot.http.bulk_upsert_guild_command(bot.application_id, gid,
                                             [c.to_dict() for c in bot.pending_application_commands if c.guild_ids])


@bot.event
async def on_guild_join(guild):
    if not allowed_here(guild):
        await load_owners()
        by = await who_added(guild)
        if isinstance(by, int) and by in OWNERS:
            keep_server(guild, by)
            print(f"joined '{guild.name}' ({guild.id}), added by the owner - keeping it")
        elif guild.owner_id in OWNERS:
            keep_server(guild, guild.owner_id)
            print(f"joined '{guild.name}' ({guild.id}), it's the owner's server - keeping it")
        else:
            why = "couldn't read the audit log to see who added me" if by == "no audit log" else f"added by {by or 'someone unknown'}"
            print(f"joined '{guild.name}' ({guild.id}) but {why} - leaving")
            try:
                await guild.leave()
            except discord.HTTPException as e:
                print(f"couldn't leave {guild.id}: {e}")
            return
    print(f"joined {guild.name}, syncing commands")
    try:
        if GUILD_ID and guild.id != GUILD_ID:
            await sync_server(guild.id)
        else:
            await sync_everything(force=True)
        await _register_ids()
    except Exception as e:
        print(f"sync after join failed: {e}")


@bot.event
async def on_guild_remove(guild):
    if GUILD_ID and guild.id != GUILD_ID:
        forget_server(guild.id)


@bot.event
async def on_ready():
    print(f"{bot.user} is up")
    if debug:
        print("debug on")

    # wipe any GLOBAL slash commands left over from this application's past
    # (this project started life as a multi-server bot, which very likely
    # did at least one global sync before GUILD_ID/debug_guilds existed).
    # global commands and this build's guild-only commands are two separate
    # lists as far as Discord is concerned - registering the guild ones
    # does NOT remove old global ones with the same names, and having both
    # active at once is exactly what causes "Unknown Integration" errors
    # and commands seeming to randomly vanish/duplicate. safe to run every
    # startup - if there's nothing global left, this is a single harmless
    # no-op API call.

    # single-server lock: bail out of anywhere that isn't the configured
    # server. covers someone accepting an invite link that got shared/leaked,
    # or the bot being re-added somewhere by mistake.
    if GUILD_ID:
        kept = kept_servers()
        for g in list(bot.guilds):
            if not allowed_here(g, kept):
                print(f"not configured for '{g.name}' ({g.id}) - leaving")
                try:
                    await g.leave()
                except discord.HTTPException as e:
                    print(f"couldn't leave {g.id}: {e}")
    else:
        print("WARNING: GUILD_ID isn't set in .env - the bot will accept any server. "
              "Set GUILD_ID once you know your server's ID and restart.")

    if not weekly_tournament_check.is_running():
        weekly_tournament_check.start()
    if not lottery_draw_loop.is_running():
        lottery_draw_loop.start()


# ================= COGS (moderation + tickets + reports + message logs) =================
# kept out of this file on purpose - this file is already huge, and the
# gambling logic above shouldn't have to be scrolled past to find/edit the
# mod, ticket, report, or logging commands.
import types as _types
bot.casino = _types.SimpleNamespace(
    get_space=get_space, is_banned=is_banned, econ_file_for=econ_file_for,
    loadEcon=loadEcon, save=save, acct=acct, take_tax=take_tax, record_game=record_game,
    check_bet_badges=check_bet_badges, chips=chips, reply=reply, log_event=log_event,
    parse_slash_amount=parse_slash_amount, parse_amount_core=parse_amount_core,
    pop_rig=pop_rig, loadCfg=loadCfg, saveCfg=saveCfg, get_guild_cfg=get_guild_cfg,
    is_manager=is_manager, spam_check=spam_check, need_guild=need_guild,
    rebirth_mult=rebirth_mult, GAME_COMMANDS=GAME_COMMANDS, BUSINESS_TIERS=BUSINESS_TIERS,
)

for _ext in ("cogs.moderation", "cogs.tickets", "cogs.reports", "cogs.logging_events", "cogs.leveling", "cogs.welcome", "cogs.server_stats", "cogs.diagnostics", "cogs.bot_status",
             "cogs.games_plus", "cogs.economy_plus", "cogs.hustles", "cogs.reallife", "cogs.heart", "cogs.updates", "cogs.automod", "cogs.server_setup", "cogs.staff", "cogs.vices", "cogs.gangs", "cogs.typed"):
    try:
        bot.load_extension(_ext)
        print(f"loaded {_ext}")
    except Exception as e:
        print(f"FAILED to load {_ext}: {e}")


# ================= HELP =================
from help_data import HELP_TEXT


def chunk_help_text(text, limit=4000):
    """Splits HELP_TEXT on its '\\n\\n' section breaks and packs sections
    into chunks that stay under Discord's 4096-char embed description cap
    (4000 used instead of 4096 to leave a little headroom). Keeps whole
    sections together instead of hard-cutting mid-sentence."""
    sections = text.split("\n\n")
    chunks = []
    current = ""
    for section in sections:
        candidate = f"{current}\n\n{section}" if current else section
        if len(candidate) > limit and current:
            chunks.append(current)
            current = section
        else:
            current = candidate
    if current:
        chunks.append(current)
    return chunks


def build_help_embeds():
    chunks = chunk_help_text(HELP_TEXT)
    return [
        discord.Embed(
            title="commands" if i == 0 else None,
            description=chunk,
            color=discord.Color.blurple(),
        )
        for i, chunk in enumerate(chunks)
    ]


HELP_CATS = [
    ("home", "🏠", "Home", [], "all"),
    ("econ", "💰", "Economy", ["money", "bank & loans", "free chips", "your data"], "all"),
    ("games", "🎲", "Games", ["classic games", "/play games", "multiplayer"], "all"),
    ("shop", "🛒", "Shop & Biz", ["shop", "business & upgrades", "rebirth", "vices"], "all"),
    ("server", "🏡", "Server", ["social", "levels", "tickets & reports", "roles"], "server"),
    ("security", "🛡️", "Security", ["security"], "mod"),
    ("staff", "🎰", "Casino & Admin", ["casino staff", "admin", "rules for staff"], "staff"),
    ("owner", "👑", "Owner", ["owner"], "owner"),
]


def help_sections():
    out = []
    for block in HELP_TEXT.split("\n\n"):
        m = re.match(r"\*\*(.+?)\*\*(.*)", block, re.S)
        if m:
            out.append((m.group(1).strip(), m.group(2)))
    return out


def help_cats_for(member, guild):
    import perms
    t = perms.tier_of(member) if guild is not None else 0
    sd = perms.sides(member) if guild is not None else set()
    ok = {"all": True, "server": guild is not None, "mod": guild is not None and t >= 1,
          "staff": guild is not None and (t >= 1 or bool(sd)), "owner": guild is not None and t >= 9}
    return [c for c in HELP_CATS if ok[c[4]]]


def help_page(key, prefix="!", cats=None, in_dm=False):
    cats = cats or HELP_CATS
    _, emoji, label, wanted, _ = next(c for c in HELP_CATS if c[0] == key)
    e = discord.Embed(title=f"{emoji} {label}", color=0xFF6AD5)
    if key == "home":
        e.description = ("hit a button, pick your poison\n\n"
                         + (f"use slash commands, or @ me first like `{prefix}work`\n" if not in_dm else
                            "you're playing on the personal app. this wallet is separate from the main server's, "
                            "and the social, levels and staff stuff only works over there\n")
                         + "amounts take `250`, `15k`, `1.5m` or `all`\n\n"
                         "broke already? `/daily`, `/claim spin` and `/quests` are free money")
        e.add_field(name="the menu", value="\n".join(f"{c[1]} **{c[2]}**" for c in cats if c[0] != "home"))
    else:
        parts = []
        for title, body in help_sections():
            if any(title.lower().startswith(w) for w in wanted):
                body = body.strip("\n")
                first, _, rest = body.partition("\n")
                head = f"**{title}**" + (f" {first.strip()}" if first.strip() else "")
                parts.append(head + ("\n" + rest if rest else ""))
        e.description = "\n\n".join(parts)[:4000]
    e.set_footer(text="buttons die in 3 min")
    return e


class HelpView(discord.ui.View):
    def __init__(self, author_id, prefix="!", cats=None, in_dm=False, current="home"):
        super().__init__(timeout=180)
        self.author_id, self.prefix, self.in_dm = author_id, prefix, in_dm
        self.cats = cats or HELP_CATS
        self.message = None
        for i, c in enumerate(self.cats):
            b = discord.ui.Button(label=c[2], emoji=c[1], row=i // 4,
                                  style=discord.ButtonStyle.primary if c[0] == current else discord.ButtonStyle.secondary)
            b.callback = self.go(c[0], b)
            self.add_item(b)

    def go(self, key, button):
        async def cb(interaction):
            page = help_page(key, self.prefix, self.cats, self.in_dm)
            if interaction.user.id != self.author_id:
                return await interaction.response.send_message(embed=page, ephemeral=True)
            for item in self.children:
                item.style = discord.ButtonStyle.primary if item is button else discord.ButtonStyle.secondary
            await interaction.response.edit_message(embed=page, view=self)
        return cb

    async def on_timeout(self):
        for item in self.children:
            item.disabled = True
        if self.message:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass


HELP_ALIASES = {
    "home": ["home", "menu", "pages", "all"],
    "econ": ["econ", "economy", "eco", "money", "bank", "cash", "chips", "earn"],
    "games": ["games", "game", "gamble", "gambling", "play"],
    "shop": ["shop", "shop & biz", "biz", "business", "store", "items"],
    "server": ["server", "community"],
    "security": ["security", "mod", "mods", "moderation"],
    "staff": ["staff", "casino", "admin", "admins", "casino & admin"],
    "owner": ["owner", "setup"],
}
GROUP_WORDS = ("mod", "casino", "admin", "owner", "play")


def cat_of(title):
    t = title.lower()
    return next((c for c in HELP_CATS if any(t.startswith(w) for w in c[3])), None)


def help_items():
    out = []
    for title, body in help_sections():
        cat = cat_of(title)
        if title.lower().startswith("/play"):
            line = body.strip("\n").split("\n")[1].split(" - ")[0]
            names = [n.strip() for n in line.split("·") if n.strip()]
        else:
            names = re.findall(r"`([^`]+)`", body)
        for n in names:
            out.append((n.lstrip("/!"), n.startswith("/"), title, cat))
    return out


def find_slash(name, parent=None):
    todo = list(bot.pending_application_commands)
    while todo:
        c = todo.pop(0)
        subs = getattr(c, "subcommands", None)
        if subs:
            todo.extend(subs)
        elif c.name == name and getattr(c, "description", None) and (
                parent is None or getattr(getattr(c, "parent", None), "name", None) == parent):
            return c
    return None


def help_lookup(ctx, topic, prefix, cats, in_dm):
    q = re.sub(r"\s+", " ", topic.lower().strip().lstrip("/!"))
    allowed = {c[0] for c in cats}
    for key, words in HELP_ALIASES.items():
        if q in words or q == key:
            if key not in allowed:
                return None, None, "staff only, sorry. no peeking behind the counter" if key != "server" else "that page only works in the main server"
            return help_page(key, prefix, cats, in_dm), key, None

    parts = q.split()
    if len(parts) > 1 and parts[0] in GROUP_WORDS:
        parts = parts[1:]
        q = " ".join(parts)
    pc = bot.get_command(parts[0]) if parts else None
    if pc is not None and len(parts) == 1:
        q = pc.name
    items = help_items()
    hits = [i for i in items if i[0] == q or i[0].startswith(q + " ") or i[0].startswith(q + "/")]
    if not hits:
        hits = [i for i in items if i[0].split()[0].split("/")[0] == q.split()[0]]

    if not hits:
        sec = [(t, b) for t, b in help_sections() if t.lower() == q or t.lower().split(" (")[0] == q]
        if sec:
            title, body = sec[0]
            cat = cat_of(title)
            if cat and cat[0] not in allowed:
                return None, None, "staff only. nice try though"
            e = discord.Embed(title=f"{cat[1] if cat else '📖'} {title[:1].upper() + title[1:]}", color=0xFF6AD5,
                              description=body.strip()[:4000])
            e.set_footer(text=f"{prefix}help for the whole menu")
            return e, cat[0] if cat else "home", None

    ok = [h for h in hits if h[3] is None or h[3][0] in allowed]
    if hits and not ok:
        if all(h[3] and h[3][0] == "server" for h in hits):
            return None, None, "that one only works in the main server"
        return None, None, "that's a staff command. you're a customer"

    qp = q.split()
    slash = find_slash(qp[1], qp[0]) if len(qp) > 1 else None
    slash = slash or find_slash(qp[0])
    if not ok and pc is None and slash is None:
        names = sorted({i[0].split()[0] for i in items} | {c.name for c in bot.commands})
        close = __import__("difflib").get_close_matches(q.split()[0], names, n=3, cutoff=0.6)
        tip = f" did you mean {', '.join(f'`{c}`' for c in close)}?" if close else ""
        return None, None, f"no idea what `{topic}` is.{tip} `{prefix}help` has everything"

    name = q if len(qp) > 1 and len(ok) == 1 else qp[0]
    desc = (slash.description if slash else None) or (pc.help or pc.brief if pc else None) or ""
    e = discord.Embed(title=f"{'/' if ok and all(h[1] for h in ok) else prefix}{name}", color=0xFF6AD5,
                      description=desc[:300] or None)
    usage = []
    for item, is_slash, title, cat in ok:
        u = ("/" if is_slash else prefix) + item
        if " " not in item and pc is not None and pc.signature and pc.name == item:
            u += " " + pc.signature
        if u not in usage:
            usage.append(u)
    if not usage and pc is not None:
        usage.append(f"{prefix}{pc.qualified_name} {pc.signature}".strip())
    if usage:
        e.add_field(name="usage", value="\n".join(f"`{u}`" for u in usage[:8]), inline=False)
    where = []
    for _, _, title, cat in ok:
        line = f"{cat[1]} {cat[2]} · {title}" if cat else title
        if line not in where:
            where.append(line)
    if where:
        e.add_field(name="lives in", value="\n".join(where[:4]), inline=False)
    if pc is not None and pc.aliases:
        e.add_field(name="lazy version", value=" · ".join(f"`{prefix}{a}`" for a in pc.aliases[:8]), inline=False)
    e.set_footer(text="<> required · [] optional · " + f"{prefix}help for the whole menu")
    return e, (ok[0][3][0] if ok and ok[0][3] else None), None


async def send_help(ctx, topic=None):
    prefix = typed_prefix(ctx.guild)
    cats = help_cats_for(ctx.author, ctx.guild)
    in_dm = ctx.guild is None
    if topic and topic.strip():
        e, key, err = help_lookup(ctx, topic, prefix, cats, in_dm)
        if err:
            return await reply(ctx, content=err, ephemeral=True)
        view = HelpView(ctx.author.id, prefix, cats, in_dm, current=key) if key and e.footer.text == "buttons die in 3 min" else None
        return await reply(ctx, embed=e, view=view)
    await reply(ctx, embed=help_page("home", prefix, cats, in_dm), view=HelpView(ctx.author.id, prefix, cats, in_dm))


@bot.slash_command(name="help", description="everything this place lets you lose money on")
async def help_slash(ctx, topic: Option(str, "a page or a command, like games or rob", required=False, default=None)):
    await send_help(ctx, topic)


@bot.command(name="help")
async def help_cmd(ctx, *, topic: str = None):
    await send_help(ctx, topic)


# ================= ECONOMY =================
async def do_balance(ctx, who):
    space = get_space(ctx)
    econ = loadEcon(econ_file_for(space))
    a = acct(econ, space, who)
    save(econ, econ_file_for(space))
    desc = chips(a["bal"])
    if a.get("hide_bank"):
        # hidden means hidden to EVERYONE checking via !bal/!balance,
        # including the account owner themselves - it always reads as a
        # plain 0 here, with no "(hidden)" tag or other tell, regardless
        # of the real number. The dashboard is unaffected by this flag
        # (it reads economy.json directly) and only staff have access to
        # it, so the real amount is still visible there.
        desc += f"\nbank: {chips(0)}"
    elif a.get("bank"):
        desc += f"\nbank: {chips(a['bank'])}"
    loan = a.get("loan")
    if loan:
        tag = "⚠️ defaulted, " if loan.get("defaulted") else ""
        desc += f"\n{tag}owes the shark {chips(loan['owed'])}"
    L = life.get(a)
    if a["bal"] < 0:
        desc = "🔴 **in the red** " + desc + "\noverdraft fees hit daily til you're back above 0. anything you earn fills the hole first"
    if L["ious"]:
        desc += f"\n🧾 owes people {chips(life.owed_total(a))} ({len(L['ious'])} IOU{'s' if len(L['ious']) != 1 else ''})"
    desc += f"\n{life.HOMES[L['home']]['emoji']} credit score **{L['credit']}** ({life.credit_word(L['credit'])})"
    e = discord.Embed(title=who.display_name, description=desc, color=discord.Color.red() if a["bal"] < 0 else discord.Color.gold())
    e.set_thumbnail(url=who.display_avatar.url)
    await reply(ctx, embed=e)


@bot.slash_command(name="balance", description="see how broke you are")
async def balance(ctx, user: Option(discord.Member, "who", required=False) = None):
    await do_balance(ctx, user or ctx.author)


@bot.command(name="balance", aliases=["bal"])
async def balance_cmd(ctx, user: discord.Member = None):
    await do_balance(ctx, user or ctx.author)


async def do_hide(ctx):
    space = get_space(ctx)
    econ = loadEcon(econ_file_for(space))
    a = acct(econ, space, ctx.author)
    a["hide_bank"] = not a.get("hide_bank", False)
    save(econ, econ_file_for(space))
    if a["hide_bank"]:
        msg = "🙈 bank's hidden. anyone who checks, you included, sees 0. staff can still see the real number, so don't get cute"
    else:
        msg = "👁️ bank's visible again. flex away"
    await reply(ctx, content=msg, ephemeral=True)


@bot.slash_command(name="hide", description="hide your bank balance from nosy people")
async def hide_slash(ctx):
    await do_hide(ctx)


@bot.command(name="hide")
async def hide_cmd(ctx):
    await do_hide(ctx)


async def do_daily(ctx):
    space = get_space(ctx)
    econ = loadEcon(econ_file_for(space))
    a = acct(econ, space, ctx.author)
    left = DAILY_WAIT - (time.time() - a["last_daily"])
    if left > 0:
        h, m = int(left / 3600), int((left % 3600) / 60)
        await reply(ctx, content=f"you already took today's handout. come back in {h}h {m}m", ephemeral=True)
        return
    amt = get_setting("daily_amt", daily_amt)
    now = time.time()
    if a.get("last_daily", 0) > 0 and (now - a["last_daily"]) <= DAILY_WAIT * 2:
        a["daily_streak"] = a.get("daily_streak", 0) + 1
    else:
        a["daily_streak"] = 1
    streak = a["daily_streak"]
    streak_bonus_pct = min(streak - 1, 9) * 5  # +5%/day, caps at +45% on a 10-day streak
    amt = int(amt * (1 + streak_bonus_pct / 100))
    streak_note = f" (day {streak} in a row, +{streak_bonus_pct}%)" if streak_bonus_pct else ""
    extra = ""
    if a.get("charm"):
        amt *= 2
        a["charm"] = False
        extra = " (grandma's rosary doubled it)"
    a["bal"] += amt
    a["last_daily"] = now
    interest_note = ""
    if a["bank"] > 0:
        rate = get_setting("bank_interest", BANK_INTEREST)
        if a["upgrades"].get("loyalty_card"):
            rate *= 2
        piggy = a.get("piggy_bank")
        if piggy:
            rate *= 2
            a["piggy_bank"] = False
        interest = int(a["bank"] * rate)
        if interest > 0:
            a["bank"] += interest
            note_bits = []
            if a["upgrades"].get("loyalty_card"):
                note_bits.append("golf buddy")
            if piggy:
                note_bits.append("coffee can")
            bonus = f" ({' + '.join(note_bits)} bonus)" if note_bits else ""
            interest_note = f"\nthe bank coughed up {chips(interest)} in interest{bonus}"
    save(econ, econ_file_for(space))
    await reply(ctx, content=f"here's your allowance: +{chips(amt)}{extra}{streak_note}. wallet: {chips(a['bal'])}{interest_note}")


@bot.slash_command(name="daily", description="free chips once a day, no questions asked")
async def daily(ctx):
    await do_daily(ctx)


@bot.command(name="daily")
async def daily_cmd(ctx):
    await do_daily(ctx)


async def do_work(ctx):
    space = get_space(ctx)
    econ = loadEcon(econ_file_for(space))
    a = acct(econ, space, ctx.author)
    vm = vices.mods(a)
    cooldown = int((WORK_WAIT - (900 if a["upgrades"].get("resume") else 0)) * vm["cd"])  # resume upgrade: -15m
    left = cooldown - (time.time() - a["last_work"])
    if left > 0:
        m = int(left / 60)
        await reply(ctx, content=f"your back still hurts from the last shift. {m}m till you can clock in again", ephemeral=True)
        return
    earned = random.randint(50, 150)
    briefcase_note = ""
    if a["upgrades"].get("briefcase"):
        earned = int(earned * 1.25)
        briefcase_note = " (pleather briefcase)"
    if a.get("clover"):
        earned = int(earned * 1.5)
        a["clover"] = False
        briefcase_note += " (lucky clover)"
    if a.get("rebirths"):
        earned = int(earned * rebirth_mult(a))
        briefcase_note += f" (rebirth x{a['rebirths']})"
    if vm["earn"] != 1:
        earned = int(earned * vm["earn"])
        briefcase_note += f" ({', '.join(vm['notes'])})"
    if a.get("midas"):
        earned *= 2
        a["midas"] = False
        briefcase_note += " (rigged horseshoe, doubled)"
    a["bal"] += earned
    a["last_work"] = time.time()
    burnt = vices.grind(a)
    save(econ, econ_file_for(space))
    jobs = ["delivered DoorDash on a dying scooter", "walked a dog that hated you", "waited tables and got tipped in coupons",
            "mowed a lawn for a guy who watched the whole time", "fixed your aunt's printer. again",
            "held a sign outside a mattress store", "did a double at the car wash", "assembled IKEA furniture for a stranger",
            "babysat a kid who bit you", "worked a shift at the gas station and saw things"]
    await reply(ctx, content=f"you {random.choice(jobs)} and made {chips(earned)}{briefcase_note}. wallet: {chips(a['bal'])}"
                + ("\n😮‍💨 you've been grinding like a lunatic and burnt out. -25% on earnings for an hour. go outside" if burnt else ""))


@bot.slash_command(name="work", description="honest work for dishonest money")
async def work(ctx):
    await do_work(ctx)


@bot.command(name="work")
async def work_cmd(ctx):
    await do_work(ctx)


async def do_crime(ctx):
    space = get_space(ctx)
    econ = loadEcon(econ_file_for(space))
    a = acct(econ, space, ctx.author)
    vm = vices.mods(a)
    left = CRIME_WAIT * vm["cd"] - (time.time() - a["last_crime"])
    if left > 0:
        m = int(left / 60)
        await reply(ctx, content=f"cops are still sniffing around. lay low for {m}m", ephemeral=True)
        return
    a["last_crime"] = time.time()
    crashed = vices.drunk_crash(a)
    if crashed is not None:
        save(econ, econ_file_for(space))
        log_event(space.name, f"{ctx.author.display_name} drove the getaway car drunk and found a lamppost")
        await reply(ctx, content=f"🚑 you were hammered behind the wheel of the getaway car and found the one lamppost on the street. "
                                 f"you're out for {vices.DEATH_SECS // 60}m and the ambulance billed you {chips(crashed)}. "
                                 f"someone can `/revive` you if they actually like you")
        return
    vices.grind(a)
    used_dice = bool(a.get("lucky_dice"))
    if used_dice:
        a["lucky_dice"] = False
    if used_dice or random.random() < (0.6 + rebirth_luck(a) + vm["luck"]):
        earned = random.randint(200, 500)
        note = ""
        if a["upgrades"].get("silver_tongue"):
            earned = int(earned * 1.2)
            note += " (gift of gab)"
        if a.get("clover"):
            earned = int(earned * 1.5)
            a["clover"] = False
            note += " (lucky clover)"
        if a.get("rebirths"):
            earned = int(earned * rebirth_mult(a))
            note += f" (rebirth x{a['rebirths']})"
        if vm["earn"] != 1:
            earned = int(earned * vm["earn"])
            note += f" ({', '.join(vm['notes'])})"
        if a.get("midas"):
            earned *= 2
            a["midas"] = False
            note += " (rigged horseshoe, doubled)"
        a["bal"] += earned
        crimes = ["pickpocketed a tourist taking a selfie", "ran a raffle with no prize", "hustled a drunk guy at pool",
                  "sold \"designer\" bags out of a trunk", "returned a stolen TV to Walmart for store credit",
                  "ran a fake GoFundMe for your fake cat", "stole copper wire from a building site",
                  "scalped tickets to a church play", "flipped catalytic converters"]
        await reply(ctx, content=f"you {random.choice(crimes)} and walked away with {chips(earned)}{note}. wallet: {chips(a['bal'])}")
    else:
        if a.get("fake_id"):
            a["fake_id"] = False
            await reply(ctx, content=f"cop ran your fake ID and somehow bought it. no fine, Mr. Delaware. wallet: {chips(a['bal'])}")
        else:
            fine = random.randint(100, 300)
            if a["upgrades"].get("thick_skin"):
                fine = fine // 2
            life.fine(a, fine)
            await reply(ctx, content=random.choice([
                f"caught red-handed. the judge wasn't amused, {chips(fine)} fine",
                f"you tripped over your own getaway. {chips(fine)} fine",
                f"a mall cop tackled you. a MALL COP. {chips(fine)} fine",
                f"your accomplice snitched in under a minute. {chips(fine)} fine"]) + f". wallet: {chips(a['bal'])}")
    save(econ, econ_file_for(space))


@bot.slash_command(name="crime", description="better money than /work, worse odds of staying out of trouble")
async def crime(ctx):
    await do_crime(ctx)


@bot.command(name="crime")
async def crime_cmd(ctx):
    await do_crime(ctx)


async def do_beg(ctx):
    space = get_space(ctx)
    econ = loadEcon(econ_file_for(space))
    a = acct(econ, space, ctx.author)
    vm = vices.mods(a)
    left = BEG_WAIT * vm["cd"] - (time.time() - a["last_beg"])
    if left > 0:
        m = int(left / 60) + 1
        await reply(ctx, content=f"have some dignity for {m}m, then beg again", ephemeral=True)
        return
    a["last_beg"] = time.time()
    if random.random() < max(0.0, 0.1 - rebirth_luck(a)):
        save(econ, econ_file_for(space))
        await reply(ctx, content=random.choice(["everyone suddenly got really into their phones", "a guy said \"get a job\" and kept walking",
                                                "a pigeon was the only one who stopped"]) + ". wallet: " + chips(a["bal"]))
        return
    earned = int(random.randint(5, 40) * vm["beg"])
    a["bal"] += earned
    save(econ, econ_file_for(space))
    lines = ["a stranger tossed you change without making eye contact", "a lady said \"don't spend it on booze\". no promises",
             "you found some chips in a slot machine tray", "a drunk guy gave you his last few chips and a hug",
             "a kid gave you his allowance. you took it"]
    await reply(ctx, content=f"{random.choice(lines)}. +{chips(earned)}, wallet: {chips(a['bal'])}")


@bot.slash_command(name="beg", description="hold out your hand. zero risk, zero dignity")
async def beg(ctx):
    await do_beg(ctx)


@bot.command(name="beg")
async def beg_cmd(ctx):
    await do_beg(ctx)


async def do_give(ctx, user, amount):
    if not need_guild(ctx):
        await reply(ctx, content="that only works in the server, you need someone to do it to", ephemeral=True)
        return
    if user.id == ctx.author.id:
        await reply(ctx, content="moving money from one pocket to the other. groundbreaking", ephemeral=True)
        return
    if user.bot:
        await reply(ctx, content="bots don't eat, keep your money", ephemeral=True)
        return
    # the whole read-modify-write has to happen under one lock, or a give
    # that races with literally any other economy command on either party
    # can get its balance change silently overwritten (see store.locked)
    insufficient = False
    async with store.locked(econ_file):
        econ = loadEcon()
        a, b = acct(econ, ctx.guild, ctx.author), acct(econ, ctx.guild, user)
        if a["bal"] < amount:
            insufficient = True
            bal_snapshot = a["bal"]
        else:
            a["bal"] -= amount
            b["bal"] += amount
            save(econ)
    if insufficient:
        await reply(ctx, content=f"generous of you, but you've only got {chips(bal_snapshot)}", ephemeral=True)
        return
    log_event(ctx.guild.name, f"{ctx.author.display_name} sent {chips(amount)} to {user.display_name}")
    await reply(ctx, content=f"{ctx.author.mention} slipped {user.mention} {chips(amount)}. no questions asked")


@bot.slash_command(name="give", description="hand someone chips, for whatever reason")
async def give(ctx, user: Option(discord.Member, "who to pay"), amount: Option(str, "how much (or 'all')")):
    amount = await parse_slash_amount(ctx, amount)
    if amount is None:
        return
    await do_give(ctx, user, amount)


@bot.command(name="give", aliases=["pay"])
async def give_cmd(ctx, user: discord.Member, amount: Amount):
    if amount < 1:
        await reply(ctx, content="nice try. more than zero", ephemeral=True)
        return
    await do_give(ctx, user, amount)


async def do_rob(ctx, target):
    if not need_guild(ctx):
        await reply(ctx, content="that only works in the server, you need someone to do it to", ephemeral=True)
        return
    if target.id == ctx.author.id:
        await reply(ctx, content="you can't rob yourself. that's just called being bad with money", ephemeral=True)
        return
    if target.bot:
        await reply(ctx, content="bots carry nothing. you'd be mugging a toaster", ephemeral=True)
        return
    econ = loadEcon()
    a, t = acct(econ, ctx.guild, ctx.author), acct(econ, ctx.guild, target)
    if t.get("shield_until", 0) > time.time():
        await reply(ctx, content=f"{target.display_name} has a guard dog and it's looking right at you. not today", ephemeral=True)
        return
    rob_wait = ROB_WAIT - (2700 if a["upgrades"].get("getaway_car") else 0)  # getaway_car upgrade: -45m
    left = rob_wait - (time.time() - a["last_rob"])
    if left > 0:
        m = int(left / 60)
        await reply(ctx, content=f"your face is on a flyer. lay low for {m}m", ephemeral=True)
        return
    if t["bal"] < 100:
        await reply(ctx, content=f"{target.display_name} is too broke to rob. have a heart. or at least standards", ephemeral=True)
        return
    a["last_rob"] = time.time()
    used_lockpick = bool(a.get("lockpick"))
    if used_lockpick:
        a["lockpick"] = False
    night_vision_note = ""
    if a.get("night_vision"):
        a["night_vision"] = False
        night_vision_note = f" ({target.display_name} had {chips(t['bal'])} on hand)"
    if used_lockpick or random.random() < (0.4 + rebirth_luck(a) + vices.mods(a)["luck"]):
        if t.get("insurance"):
            t["insurance"] = False
            save(econ)
            await reply(ctx, content=f"you robbed {target.display_name} clean, then their bootleg insurance robbed you back. you got nothing")
            return
        stolen = random.randint(int(t["bal"] * 0.1), int(t["bal"] * 0.3))
        t["bal"] -= stolen
        a["bal"] += stolen
        bounty_note = ""
        all_cfg = loadCfg()
        g = get_guild_cfg(all_cfg, ctx.guild)
        bounties = g.get("bounties", {})
        tid = str(target.id)
        if bounties.get(tid):
            payout = bounties.pop(tid)
            a["bal"] += payout
            saveCfg(all_cfg)
            log_event(ctx.guild.name, f"{ctx.author.display_name} claimed a {chips(payout)} bounty on {target.display_name}")
            bounty_note = f"\n💰 and there was a price on their head: +{chips(payout)}"
        lockpick_note = " (bobby pin did the work)" if used_lockpick else ""
        save(econ)
        await reply(ctx, content=f"you went through {target.mention}'s pockets and came out with {chips(stolen)}{lockpick_note}. wallet: {chips(a['bal'])}{bounty_note}{night_vision_note}")
    else:
        if a.get("getaway_bike"):
            a["getaway_bike"] = False
            save(econ)
            await reply(ctx, content=f"{target.mention} caught you mid-grab, but you were already gone on a stolen BMX. no fine")
            return
        fine = random.randint(75, 200)
        if a["upgrades"].get("thick_skin"):
            fine = fine // 2
        life.fine(a, fine)
        save(econ)
        red = f" you're **in the red** now ({chips(a['bal'])})" if a["bal"] < 0 else ""
        await reply(ctx, content=f"{target.mention} caught your hand in their pocket and made a scene. {chips(fine)} fine.{red}{night_vision_note}")


@bot.slash_command(name="rob", description="go through someone's pockets. might work, might get fined")
async def rob(ctx, user: Option(discord.Member, "who to rob")):
    await do_rob(ctx, user)


@bot.command(name="rob")
async def rob_cmd(ctx, user: discord.Member):
    await do_rob(ctx, user)


async def do_leaderboard(ctx):
    if not need_guild(ctx):
        await reply(ctx, content="that only works in the server, you need someone to do it to", ephemeral=True)
        return
    econ = loadEcon()
    g = ensure_guild(econ, ctx.guild)
    save(econ)
    ranked = sorted(g["users"].items(), key=lambda kv: kv[1]["bal"], reverse=True)[:10]
    if not ranked:
        await reply(ctx, content="nobody's lost any money yet. give it time")
        return
    medals = ["🥇", "🥈", "🥉"]
    lines = []
    for n, (uid, a) in enumerate(ranked):
        m = ctx.guild.get_member(int(uid))
        nm = m.display_name if m else a.get("name", "user " + uid)
        tag = medals[n] if n < 3 else f"{n + 1}."
        lines.append(f"{tag} {nm} - {chips(a['bal'])}")
    await reply(ctx, embed=discord.Embed(title="💰 fattest wallets", description="\n".join(lines)))


@bot.slash_command(name="leaderboard", description="who's loaded and who's lying about it")
async def leaderboard(ctx):
    await do_leaderboard(ctx)


@bot.command(name="leaderboard", aliases=["lb"])
async def leaderboard_cmd(ctx):
    await do_leaderboard(ctx)


# ================= BANK =================
# money in the bank is safe from /rob and earns a little interest each time
# you claim /daily, but it's not spendable on bets til you move it back
async def do_deposit(ctx, amount):
    space = get_space(ctx)
    econ = loadEcon(econ_file_for(space))
    a = acct(econ, space, ctx.author)
    if amount <= 0 or amount > a["bal"]:
        await reply(ctx, content="you can't deposit money you don't have. that's called fraud", ephemeral=True)
        return
    a["bal"] -= amount
    a["bank"] += amount
    save(econ, econ_file_for(space))
    if is_real_guild(space):
        await logging_utils.send_log(bot, space, "deposit",
                                      embeds.transaction_embed("deposit", ctx.author, amount, a["bal"], a["bank"]))
    await reply(ctx, content=f"stashed {chips(amount)} where the robbers can't get it. wallet {chips(a['bal'])}, bank {chips(a['bank'])}")


@bot.slash_command(name="deposit", description="put chips in the bank where nobody can rob them")
async def deposit(ctx, amount: Option(str, "how much (or 'all')")):
    amount = await parse_slash_amount(ctx, amount)
    if amount is None:
        return
    await do_deposit(ctx, amount)


@bot.command(name="deposit", aliases=["dep"])
async def deposit_cmd(ctx, amount: Amount):
    await do_deposit(ctx, amount)


async def do_withdraw(ctx, amount):
    space = get_space(ctx)
    econ = loadEcon(econ_file_for(space))
    a = acct(econ, space, ctx.author)
    if amount <= 0 or amount > a["bank"]:
        await reply(ctx, content="the bank says you don't have that. the bank is right", ephemeral=True)
        return
    a["bank"] -= amount
    a["bal"] += amount
    save(econ, econ_file_for(space))
    if is_real_guild(space):
        await logging_utils.send_log(bot, space, "withdraw",
                                      embeds.transaction_embed("withdraw", ctx.author, amount, a["bal"], a["bank"]))
    await reply(ctx, content=f"pulled out {chips(amount)}. we both know where it's going. wallet {chips(a['bal'])}, bank {chips(a['bank'])}")


@bot.slash_command(name="withdraw", description="take chips out of the bank, probably to gamble")
async def withdraw(ctx, amount: Option(str, "how much (or 'all')")):
    amount = await parse_slash_amount_bank(ctx, amount)
    if amount is None:
        return
    await do_withdraw(ctx, amount)


@bot.command(name="withdraw", aliases=["wd"])
async def withdraw_cmd(ctx, amount: Amount):
    await do_withdraw(ctx, amount)


# ================= DATA DELETION (Discord Developer Policy requirement) =================
# lets someone wipe their own stored data - required per Discord's Developer
# Policy for any app that collects user data, and specifically called out in
# the Privileged Intent review process. covers everything this bot actually
# stores about a person outside of Discord itself: their casino/economy
# account (balance, bank, inventory, business, achievements) and, in a real
# server, their moderation warning history. does NOT touch anything that
# only exists as ordinary messages in Discord's own systems (e.g. things
# this bot has said about them in a log channel) - deleting those isn't
# meaningfully different from any other message in the server and Discord
# is the system of record for those, not this bot.
async def do_deletemydata(ctx):
    space = get_space(ctx)
    gid = str(space.id)
    uid = str(ctx.author.id)
    removed = []

    econ = loadEcon(econ_file_for(space))
    owed = 0
    if gid in econ and uid in econ[gid].get("users", {}):
        u = econ[gid]["users"][uid]
        if life.has_debt(u):
            owed = (u.get("loan") or {}).get("owed", 0) + life.owed_total(u) + max(0, -u.get("bal", 0))
            econ[gid]["users"][uid] = life.debt_stub(u)
        else:
            del econ[gid]["users"][uid]
        save(econ, econ_file_for(space))
        removed.append("your casino account (wallet, bank, stash, business, badges)")

    if is_real_guild(space):
        lv = store.load(Path(__file__).parent / "levels.json")
        if lv.get(gid, {}).pop(uid, None) is not None:
            store.save(Path(__file__).parent / "levels.json", lv)
            removed.append("your level and xp")

    if removed:
        where = "this server" if is_real_guild(space) else "your personal ledger"
        await reply(ctx, content=f"🗑️ gone: {' and '.join(removed)} for {where}. no undo. "
                                 f"warnings and other mod records stay, so staff can still do their job."
                                 + (f" the {chips(owed)} you owe stays too. nice try, you start at 0 and still owe it." if owed else ""),
                    ephemeral=True)
    else:
        await reply(ctx, content="there's nothing on you here. clean record", ephemeral=True)


@bot.slash_command(name="deletemydata", description="wipe your game data and level for good (mod records stay)")
async def deletemydata(ctx):
    await do_deletemydata(ctx)


@bot.command(name="deletemydata")
async def deletemydata_cmd(ctx):
    await do_deletemydata(ctx)


# ================= LOANS =================
async def do_loan(ctx, amount):
    space = get_space(ctx)
    econ = loadEcon(econ_file_for(space))
    a = acct(econ, space, ctx.author)
    if a.get("loan"):
        owed = a["loan"]["owed"]
        await reply(ctx, content=f"the shark wants his {chips(owed)} back before he lends you another cent", ephemeral=True)
        return
    loan_max = get_setting("loan_max", LOAN_MAX)
    if amount <= 0 or amount > loan_max:
        await reply(ctx, content=f"the shark tops out at {chips(loan_max)}. he's not stupid", ephemeral=True)
        return
    rate = get_setting("loan_interest", LOAN_INTEREST)
    halved = a.get("vault_interest_until", 0) > time.time()
    if halved:
        rate = rate / 2
    upgrade_halved = bool(a.get("upgrades", {}).get("loan_shark_friend"))
    if upgrade_halved:
        rate = rate / 2
    owed = int(amount * (1 + rate))
    a["loan"] = {"owed": owed, "due": time.time() + LOAN_TERM, "defaulted": False}
    a["bal"] += amount
    award(a, "first_loan", "In Too Deep", space.name)
    save(econ, econ_file_for(space))
    log_event(space.name, f"{ctx.author.display_name} borrowed {chips(amount)} from the shark")
    note = " (panic room + godson, quarter vig)" if (halved and upgrade_halved) else (" (panic room, half vig)" if halved else (" (the shark's godson, half vig)" if upgrade_halved else ""))
    await reply(ctx, content=f"🦈 the shark slides you {chips(amount)}. you owe {chips(owed)} ({int(rate*100)}% vig{note}) in 24h, or he takes it out of your wallet and bank himself. wallet {chips(a['bal'])}")


@bot.slash_command(name="loan", description="borrow from the loan shark. 20% vig, 24 hours, don't be late")
async def loan(ctx, amount: Option(int, "how much", min_value=1)):
    await do_loan(ctx, amount)


@bot.command(name="loan")
async def loan_cmd(ctx, amount: Amount):
    await do_loan(ctx, amount)


async def do_repay(ctx, amount):
    space = get_space(ctx)
    econ = loadEcon(econ_file_for(space))
    a = acct(econ, space, ctx.author)
    if not a.get("loan"):
        await reply(ctx, content="you don't owe anybody anything. weird flex but ok", ephemeral=True)
        return
    if amount <= 0 or amount > a["bal"]:
        await reply(ctx, content="you can't pay with money you don't have. the shark checked", ephemeral=True)
        return
    owed = a["loan"]["owed"]
    pay = min(amount, owed)
    a["bal"] -= pay
    a["loan"]["owed"] -= pay
    cleared = a["loan"]["owed"] <= 0
    if cleared:
        a["loan"] = None
        award(a, "paid_in_full", "Squared Up", space.name)
        log_event(space.name, f"{ctx.author.display_name} paid the shark back in full")
    save(econ, econ_file_for(space))
    if cleared:
        await reply(ctx, content=f"paid {chips(pay)} and you're square with the shark. your kneecaps thank you. wallet {chips(a['bal'])}")
    else:
        await reply(ctx, content=f"paid {chips(pay)}. still owe {chips(a['loan']['owed'])}, the shark is counting. wallet {chips(a['bal'])}")


@bot.slash_command(name="repay", description="pay the shark back before he pays you a visit")
async def repay(ctx, amount: Option(str, "how much (or 'all')")):
    amount = await parse_slash_amount_loan(ctx, amount)
    if amount is None:
        return
    await do_repay(ctx, amount)


@bot.command(name="repay")
async def repay_cmd(ctx, amount: Amount):
    await do_repay(ctx, amount)


async def do_debtors(ctx):
    if not need_guild(ctx):
        await reply(ctx, content="that only works in the server, you need someone to do it to", ephemeral=True)
        return
    econ = loadEcon()
    g = ensure_guild(econ, ctx.guild)
    save(econ)
    debtors = []
    for u in g["users"].values():
        loan = u.get("loan")
        if loan and loan.get("owed", 0) > 0:
            debtors.append((u["name"], loan["owed"], loan.get("defaulted", False)))
    if not debtors:
        await reply(ctx, content="nobody owes the shark a cent. suspicious")
        return
    debtors.sort(key=lambda d: -d[1])
    lines = [f"{'💀 ' if d[2] else ''}{d[0]}: owes {chips(d[1])}" for d in debtors[:15]]
    await reply(ctx, embed=discord.Embed(title="🦈 the shark's list", description="\n".join(lines) + "\n\n💀 = defaulted, debt growing daily",
                                         color=discord.Color.gold()))


@bot.slash_command(name="debtors", description="the shark's list of people who owe him")
async def debtors(ctx):
    await do_debtors(ctx)


@bot.command(name="debtors")
async def debtors_cmd(ctx):
    await do_debtors(ctx)


async def do_forgive(ctx, user):
    if not need_guild(ctx):
        await reply(ctx, content="that only works in the server", ephemeral=True)
        return
    if not is_manager(ctx.author, ctx.guild):
        await reply(ctx, content="pit bosses only", ephemeral=True)
        return
    econ = loadEcon()
    a = acct(econ, ctx.guild, user)
    if not a.get("loan"):
        await reply(ctx, content=f"{user.display_name} doesn't owe a thing", ephemeral=True)
        return
    owed = a["loan"]["owed"]
    a["loan"] = None
    save(econ)
    log_event(ctx.guild.name, f"{ctx.author.display_name} forgave {user.display_name}'s debt of {chips(owed)}")
    await reply(ctx, content=f"the house tore up {user.mention}'s {chips(owed)} marker. don't make it a habit")


@bot.slash_command(name="forgive", description="staff: tear up someone's debt")
async def forgive(ctx, user: Option(discord.Member, "who")):
    await do_forgive(ctx, user)


@bot.command(name="forgive")
async def forgive_cmd(ctx, user: discord.Member):
    await do_forgive(ctx, user)


# ================= SHOP =================
BUYABLE = {k: v for k, v in SHOP.items() if v["price"] > 0}


async def do_shop(ctx):
    space = get_space(ctx)
    econ = loadEcon(econ_file_for(space))
    a = acct(econ, space, ctx.author)
    save(econ, econ_file_for(space))
    rebirths = a.get("rebirths", 0)
    lines = []
    for name, item in BUYABLE.items():
        req = SHOP_REBIRTH_REQ.get(name, 0)
        if req > rebirths:
            lines.append(f"{item_name(name)} · 🔒 {req} rebirth{'s' if req != 1 else ''}\n╰ {item['desc']}")
        else:
            lines.append(f"{item_name(name)} · {chips(item['price'])}\n╰ {item['desc']}")
    lines.append(f"{item_name('vault')} · craft it from 3 rottweilers\n╰ {SHOP['vault']['desc']}")
    await reply(ctx, embed=discord.Embed(
        title="🏪 Sal's Pawn & Pharmacy",
        description="\n".join(lines) + "\n\n`/buy` it, `/use` it, `/inventory` to see what you've got. no refunds, only `/pawn`",
        color=0x2B2D31
    ))


@bot.slash_command(name="shop", description="Sal's Pawn & Pharmacy. everything's legal-ish")
async def shop(ctx):
    await do_shop(ctx)


@bot.command(name="shop")
async def shop_cmd(ctx):
    await do_shop(ctx)


async def do_buy(ctx, item):
    space = get_space(ctx)
    item = find_item(item, BUYABLE)
    if not item:
        await reply(ctx, content="Sal doesn't carry that. check `/shop`", ephemeral=True)
        return
    econ = loadEcon(econ_file_for(space))
    a = acct(econ, space, ctx.author)
    req = SHOP_REBIRTH_REQ.get(item, 0)
    if a.get("rebirths", 0) < req:
        await reply(ctx, content=f"Sal keeps the {item_name(item)} under the counter for people with {req} rebirth{'s' if req != 1 else ''}. you've got {a.get('rebirths', 0)}", ephemeral=True)
        return
    price = BUYABLE[item]["price"]
    if a["bal"] < price:
        await reply(ctx, content=f"that's {chips(price)} and you've got {chips(a['bal'])}. Sal doesn't do layaway", ephemeral=True)
        return
    a["bal"] -= price
    a["inv"][item] = a["inv"].get(item, 0) + 1
    save(econ, econ_file_for(space))
    log_event(space.name, f"{ctx.author.display_name} bought a {SHOP[item]['label']} for {chips(price)}")
    await reply(ctx, content=f"{item_name(item)} is yours for {chips(price)}. `/use {item}` when you need it. wallet {chips(a['bal'])}")


@bot.slash_command(name="buy", description="buy something off Sal")
async def buy(ctx, item: Option(str, "which item", choices=item_choices(BUYABLE))):
    await do_buy(ctx, item)


@bot.command(name="buy")
async def buy_cmd(ctx, item: str):
    await do_buy(ctx, item)


async def do_use(ctx, item):
    space = get_space(ctx)
    item = find_item(item, SHOP)
    if not item:
        await reply(ctx, content="that's not a thing. check `/inventory`", ephemeral=True)
        return
    econ = loadEcon(econ_file_for(space))
    a = acct(econ, space, ctx.author)
    if a["inv"].get(item, 0) <= 0:
        await reply(ctx, content=f"you're out of {SHOP[item]['label']}. Sal's got more", ephemeral=True)
        return
    a["inv"][item] -= 1
    if item == "shield":
        a["shield_until"] = time.time() + 86400
        msg = "the rottweiler is on watch for 24h. nobody's robbing you"
    elif item == "charm":
        a["charm"] = True
        msg = "grandma's praying. your next /daily pays double"
    elif item == "insurance":
        a["insurance"] = True
        msg = "you're covered. the next person who robs you walks away with nothing"
    elif item == "vault":
        a["shield_until"] = time.time() + 172800
        a["vault_interest_until"] = time.time() + 172800
        msg = "you're in the panic room for 48h. nobody gets in, and any loan you take in there is half vig"
    elif item == "lockpick":
        a["lockpick"] = True
        msg = "your next /rob can't miss. guard dogs still bite though"
    elif item == "energy_drink":
        a["last_work"] = 0
        a["last_crime"] = 0
        msg = "you can taste colors. /work and /crime are ready again"
    elif item == "stopwatch":
        a["last_rob"] = 0
        msg = "new number, clean slate. /rob is ready again"
    elif item == "fake_id":
        a["fake_id"] = True
        msg = "if your next /crime goes wrong, you're from Delaware now and there's no fine"
    elif item == "getaway_bike":
        a["getaway_bike"] = True
        msg = "BMX is parked outside. if your next /rob goes wrong, you're gone before the fine"
    elif item == "four_leaf_clover":
        a["clover"] = True
        msg = "your next /work or /crime pays 50% more"
    elif item == "piggy_bank":
        a["piggy_bank"] = True
        msg = "coffee can's out. your next /daily interest is doubled"
    elif item == "platinum_shield":
        a["shield_until"] = time.time() + 259200
        msg = "the pit bull is loose for 72h. good luck to anyone who tries"
    elif item == "midas_touch":
        a["midas"] = True
        msg = "your next /work, /crime or /collect pays double"
    elif item == "steel_vault":
        a["shield_until"] = time.time() + 604800
        msg = "you're in the bunker for 7 days. nobody's robbing you, and you have beans"
    elif item == "lucky_dice":
        a["lucky_dice"] = True
        msg = "dice are loaded. your next /crime can't fail"
    elif item == "overtime_pass":
        a["overtime_pass"] = True
        msg = "the intern's on it. your next /collect ignores the 24h cap"
    elif item == "night_vision":
        a["night_vision"] = True
        msg = "binoculars up. your next /rob shows what they were carrying"
    elif item == "debt_relief":
        if not a.get("loan"):
            a["inv"][item] += 1  # nothing to relieve, refund it so it isn't wasted
            save(econ, econ_file_for(space))
            await reply(ctx, content="you don't owe anyone. the lawyer billed you nothing and went home, keep him for later", ephemeral=True)
            return
        cut = int(a["loan"]["owed"] * 0.25)
        a["loan"]["owed"] -= cut
        msg = f"the lawyer talked the shark down {chips(cut)}. you owe {chips(a['loan']['owed'])} now"
    save(econ, econ_file_for(space))
    await reply(ctx, content=f"{item_name(item)}: {msg}. {a['inv'][item]} left")


@bot.slash_command(name="use", description="use something from your stash")
async def use(ctx, item: Option(str, "which item", choices=item_choices(SHOP))):
    await do_use(ctx, item)


@bot.command(name="use")
async def use_cmd(ctx, item: str):
    await do_use(ctx, item)


async def do_craft(ctx, item):
    space = get_space(ctx)
    item = find_item(item, SHOP)
    if item != "vault":
        await reply(ctx, content="the only thing you can build is a panic room (3 rottweilers)", ephemeral=True)
        return
    econ = loadEcon(econ_file_for(space))
    a = acct(econ, space, ctx.author)
    if a["inv"].get("shield", 0) < 3:
        await reply(ctx, content=f"a panic room takes 3 rottweilers. you've got {a['inv'].get('shield', 0)}", ephemeral=True)
        return
    a["inv"]["shield"] -= 3
    a["inv"]["vault"] = a["inv"].get("vault", 0) + 1
    save(econ, econ_file_for(space))
    log_event(space.name, f"{ctx.author.display_name} built a panic room")
    await reply(ctx, content=f"you built a {item_name('vault')}. don't ask what happened to the dogs. `/use vault` when you need it")


@bot.slash_command(name="craft", description="turn 3 rottweilers into a panic room")
async def craft(ctx, item: Option(str, "what to build", choices=[discord.OptionChoice(name="Panic Room", value="vault")])):
    await do_craft(ctx, item)


@bot.command(name="craft")
async def craft_cmd(ctx, item: str):
    await do_craft(ctx, item)


async def do_inventory(ctx):
    space = get_space(ctx)
    econ = loadEcon(econ_file_for(space))
    a = acct(econ, space, ctx.author)
    save(econ, econ_file_for(space))
    lines = [f"{item_name(k)} x{v}" for k, v in a["inv"].items() if v > 0]
    desc = "\n".join(lines) if lines else "nothing but lint. `/shop` is open"
    if a.get("investments"):
        desc += "\n\n📈 money tied up:\n" + "\n".join(
            f"{chips(i['amount'])} -> {chips(i['payout'])} <t:{int(i['matures'])}:R>" for i in a["investments"]
        )
    biz = a.get("business")
    if biz:
        tier = BUSINESS_TIERS[biz["tier"]]
        desc += f"\n\n🏢 {tier['label']} ({chips(tier['hourly'])}/hr, `/collect` it)"
    owned_upgrades = [name for name in UPGRADES if a.get("upgrades", {}).get(name)]
    if owned_upgrades:
        desc += "\n\nfor life: " + ", ".join(item_name(u) for u in owned_upgrades)
    await reply(ctx, embed=discord.Embed(title=f"🎒 {ctx.author.display_name}'s stash", description=desc))


@bot.slash_command(name="inventory", description="what's in your pockets")
async def inventory(ctx):
    await do_inventory(ctx)


@bot.command(name="inventory", aliases=["inv"])
async def inventory_cmd(ctx):
    await do_inventory(ctx)


BADGE_LABELS = {
    "first_loan": "In Too Deep · took a loan from the shark",
    "paid_in_full": "Squared Up · paid the shark back",
    "jackpot_winner": "Jackpot · hit the big one",
    "survived_default": "Kneecaps Intact · defaulted and lived",
    "high_roller": "High Roller · 10k+ to your name",
    "whale": "Whale · bet 5k+ on one hand",
    "comeback_kid": "Back From the Dead · nearly broke to 2k",
    "win_streak": "Heater · 5 wins in a row",
    "rebirth": "Born Again · first rebirth",
    "rebirth_5": "Seen Some Things · 5 rebirths",
    "rebirth_max": f"Final Form · {REBIRTH_MAX} rebirths",
}


async def do_achievements(ctx, who):
    space = get_space(ctx)
    econ = loadEcon(econ_file_for(space))
    a = acct(econ, space, who)
    save(econ, econ_file_for(space))
    badges = a.get("badges", [])
    if not badges:
        desc = "nothing yet. go lose some money"
    else:
        desc = "\n".join(f"🏅 {BADGE_LABELS.get(b, b)}" for b in badges)
    await reply(ctx, embed=discord.Embed(title=f"🏅 {who.display_name}'s trophy case", description=desc))


@bot.slash_command(name="achievements", description="badges you earned by making bad decisions")
async def achievements(ctx, user: Option(discord.Member, "who", required=False) = None):
    await do_achievements(ctx, user or ctx.author)


@bot.command(name="achievements", aliases=["badges"])
async def achievements_cmd(ctx, user: discord.Member = None):
    await do_achievements(ctx, user or ctx.author)


# ================= PAWN SHOP =================
# sell shop items back for half what you paid - lets people convert an
# item they don't need into chips instead of it just sitting in inventory
PAWN_REFUND_PCT = 0.5


async def do_pawn(ctx, item):
    space = get_space(ctx)
    item = find_item(item, SHOP)
    if not item or SHOP[item]["price"] <= 0:
        await reply(ctx, content="Sal won't take that. either it's not real or it's a panic room", ephemeral=True)
        return
    econ = loadEcon(econ_file_for(space))
    a = acct(econ, space, ctx.author)
    if a["inv"].get(item, 0) <= 0:
        await reply(ctx, content=f"you can't pawn a {SHOP[item]['label']} you don't have", ephemeral=True)
        return
    refund = int(SHOP[item]["price"] * PAWN_REFUND_PCT)
    a["inv"][item] -= 1
    a["bal"] += refund
    save(econ, econ_file_for(space))
    await reply(ctx, content=f"Sal looked at your {item_name(item)}, sighed, and gave you {chips(refund)} for it. wallet {chips(a['bal'])}")


@bot.slash_command(name="pawn", description="sell stuff back to Sal for half what you paid")
async def pawn(ctx, item: Option(str, "which item", choices=item_choices(BUYABLE))):
    await do_pawn(ctx, item)


@bot.command(name="pawn")
async def pawn_cmd(ctx, item: str):
    await do_pawn(ctx, item)


# ================= BUSINESSES (passive income) =================
async def do_business(ctx):
    space = get_space(ctx)
    econ = loadEcon(econ_file_for(space))
    a = acct(econ, space, ctx.author)
    save(econ, econ_file_for(space))
    biz = a.get("business")
    lines = []
    if biz:
        tier = BUSINESS_TIERS[biz["tier"]]
        elapsed_h = min((time.time() - biz["last_collect"]) / 3600, BUSINESS_CAP_HOURS)
        pending = int(tier["hourly"] * elapsed_h)
        lines.append(f"you run: **{tier['label']}**, {chips(tier['hourly'])}/hr. sitting in the register: {chips(pending)}")
        lines.append("`/collect` it. after 24h the register's full and the rest walks off")
    else:
        lines.append("you don't own anything. you're an employee")
    lines.append("")
    lines.append("`/buybusiness <tier>` to buy in. upgrading cashes out the old place and sells it:")
    rebirths = a.get("rebirths", 0)
    for tier_key in BUSINESS_ORDER:
        t = BUSINESS_TIERS[tier_key]
        req = BUSINESS_REBIRTH_REQ.get(tier_key, 0)
        if req > rebirths:
            lines.append(f"**{t['label']}** `{tier_key}` · 🔒 {req} rebirth{'s' if req != 1 else ''}")
        else:
            lines.append(f"**{t['label']}** `{tier_key}` · {chips(t['price'])}, makes {chips(t['hourly'])}/hr")
    await reply(ctx, embed=discord.Embed(title="🏢 business opportunities", description="\n".join(lines), color=discord.Color.gold()))


@bot.slash_command(name="business", description="your side hustle and what's for sale")
async def business(ctx):
    await do_business(ctx)


@bot.command(name="business", aliases=["biz"])
async def business_cmd(ctx):
    await do_business(ctx)


async def do_buybusiness(ctx, tier):
    space = get_space(ctx)
    tier = find_item(tier, BUSINESS_TIERS)
    if not tier:
        await reply(ctx, content=f"not for sale. pick one: {', '.join(BUSINESS_ORDER)}", ephemeral=True)
        return
    econ = loadEcon(econ_file_for(space))
    a = acct(econ, space, ctx.author)
    req = BUSINESS_REBIRTH_REQ.get(tier, 0)
    if a.get("rebirths", 0) < req:
        await reply(ctx, content=f"the owners of the **{BUSINESS_TIERS[tier]['label']}** only deal with people on rebirth {req}+. you're on {a.get('rebirths', 0)}", ephemeral=True)
        return
    current = a.get("business")
    if current:
        if BUSINESS_ORDER.index(current["tier"]) >= BUSINESS_ORDER.index(tier):
            await reply(ctx, content=f"you already run the {BUSINESS_TIERS[current['tier']]['label']}. that'd be a downgrade, genius", ephemeral=True)
            return
        # auto-collect whatever built up before switching so nothing's lost
        old_tier = BUSINESS_TIERS[current["tier"]]
        elapsed_h = min((time.time() - current["last_collect"]) / 3600, BUSINESS_CAP_HOURS)
        pending = int(old_tier["hourly"] * elapsed_h)
        a["bal"] += pending
    price = BUSINESS_TIERS[tier]["price"]
    if a["bal"] < price:
        await reply(ctx, content=f"it's {chips(price)} and you've got {chips(a['bal'])}. no bank will finance you, trust me", ephemeral=True)
        return
    a["bal"] -= price
    a["business"] = {"tier": tier, "last_collect": time.time()}
    save(econ, econ_file_for(space))
    log_event(space.name, f"{ctx.author.display_name} bought the {BUSINESS_TIERS[tier]['label']} business")
    await reply(ctx, content=f"🏢 you now own the **{BUSINESS_TIERS[tier]['label']}**. it makes {chips(BUSINESS_TIERS[tier]['hourly'])}/hr, `/collect` whenever. wallet {chips(a['bal'])}")


@bot.slash_command(name="buybusiness", description="buy a business that makes money while you sleep")
async def buybusiness(ctx, tier: Option(str, "which one", choices=[discord.OptionChoice(name=BUSINESS_TIERS[k]["label"], value=k) for k in BUSINESS_ORDER])):
    await do_buybusiness(ctx, tier)


@bot.command(name="buybusiness")
async def buybusiness_cmd(ctx, tier: str):
    await do_buybusiness(ctx, tier)


async def do_collect(ctx):
    space = get_space(ctx)
    econ = loadEcon(econ_file_for(space))
    a = acct(econ, space, ctx.author)
    biz = a.get("business")
    if not biz:
        await reply(ctx, content="collect from what? you don't own anything. `/business`", ephemeral=True)
        return
    tier = BUSINESS_TIERS[biz["tier"]]
    used_overtime = bool(a.get("overtime_pass"))
    cap = 168 if used_overtime else BUSINESS_CAP_HOURS  # overtime_pass raises the cap to 7 days, not truly uncapped
    elapsed_h = min((time.time() - biz["last_collect"]) / 3600, cap)
    earned = int(tier["hourly"] * elapsed_h)
    if earned <= 0:
        await reply(ctx, content="register's empty. give it an hour", ephemeral=True)
        return
    note = ""
    if used_overtime:
        a["overtime_pass"] = False
        note += " (the intern worked all week)"
    if a["upgrades"].get("empire_visionary"):
        earned = int(earned * 1.15)
        note += " (thought leadership)"
    if a.get("rebirths"):
        earned = int(earned * rebirth_mult(a))
        note += f" (rebirth x{a['rebirths']})"
    if a.get("midas"):
        earned *= 2
        a["midas"] = False
        note += " (rigged horseshoe, doubled)"
    a["bal"] += earned
    biz["last_collect"] = time.time()
    save(econ, econ_file_for(space))
    await reply(ctx, content=f"emptied the register at the {tier['label']}: {chips(earned)}{note}. wallet {chips(a['bal'])}")


@bot.slash_command(name="collect", description="empty your business's register")
async def collect(ctx):
    await do_collect(ctx)


@bot.command(name="collect")
async def collect_cmd(ctx):
    await do_collect(ctx)


# ================= PERMANENT UPGRADES =================
async def do_upgrades(ctx):
    space = get_space(ctx)
    econ = loadEcon(econ_file_for(space))
    a = acct(econ, space, ctx.author)
    save(econ, econ_file_for(space))
    lines = []
    rebirths = a.get("rebirths", 0)
    for name, u in UPGRADES.items():
        req = UPGRADE_REBIRTH_REQ.get(name, 0)
        if a.get("upgrades", {}).get(name):
            status = " · ✅ yours"
        elif req > rebirths:
            status = f" · 🔒 {req} rebirth{'s' if req != 1 else ''}"
        else:
            status = f" · {chips(u['price'])}"
        lines.append(f"{item_name(name)}{status}\n╰ {u['desc']}")
    lines.append("\n`/buyupgrade <name>`. buy once, keep forever. Sal won't take these back")
    await reply(ctx, embed=discord.Embed(title="🔧 life upgrades", description="\n".join(lines), color=discord.Color.gold()))


@bot.slash_command(name="upgrades", description="permanent perks for the career criminal")
async def upgrades(ctx):
    await do_upgrades(ctx)


@bot.command(name="upgrades")
async def upgrades_cmd(ctx):
    await do_upgrades(ctx)


async def do_buyupgrade(ctx, name):
    space = get_space(ctx)
    name = find_item(name, UPGRADES)
    if not name:
        await reply(ctx, content="no such upgrade. `/upgrades` has the list", ephemeral=True)
        return
    econ = loadEcon(econ_file_for(space))
    a = acct(econ, space, ctx.author)
    if a.get("upgrades", {}).get(name):
        await reply(ctx, content=f"you already have the {item_name(name)}", ephemeral=True)
        return
    req = UPGRADE_REBIRTH_REQ.get(name, 0)
    if a.get("rebirths", 0) < req:
        await reply(ctx, content=f"{item_name(name)} needs {req} rebirth{'s' if req != 1 else ''}. you're at {a.get('rebirths', 0)}", ephemeral=True)
        return
    price = UPGRADES[name]["price"]
    if a["bal"] < price:
        await reply(ctx, content=f"{chips(price)}. you've got {chips(a['bal'])}. keep grinding", ephemeral=True)
        return
    a["bal"] -= price
    a["upgrades"][name] = True
    save(econ, econ_file_for(space))
    log_event(space.name, f"{ctx.author.display_name} bought the {UPGRADES[name]['label']} upgrade")
    await reply(ctx, content=f"{item_name(name)} is yours for life. {UPGRADES[name]['desc']}. wallet {chips(a['bal'])}")


@bot.slash_command(name="buyupgrade", description="buy a permanent perk")
async def buyupgrade(ctx, name: Option(str, "which upgrade", choices=item_choices(UPGRADES))):
    await do_buyupgrade(ctx, name)


@bot.command(name="buyupgrade")
async def buyupgrade_cmd(ctx, name: str):
    await do_buyupgrade(ctx, name)


# ================= REBIRTH =================
# prestige reset: cash in your net worth once it clears the requirement for
# a permanent, ever-growing boost to earnings + luck, plus access to higher
# business tiers / rarer shop items / upgrades gated behind a rebirth count.
# everything economy-side gets wiped back to a clean slate - only your
# badge case and the rebirth count itself carry over.
async def do_rebirth(ctx):
    space = get_space(ctx)
    econ = loadEcon(econ_file_for(space))
    a = acct(econ, space, ctx.author)
    count = a.get("rebirths", 0)
    if count >= REBIRTH_MAX:
        await reply(ctx, content=(
            f"you're maxed, {REBIRTH_MAX} rebirths deep. **{rebirth_mult(a):.1f}x** earnings "
            f"and **+{rebirth_luck(a) * 100:.2f}%** luck forever. there's nothing left to be reborn into"
        ), ephemeral=True)
        return
    net_worth = a["bal"] + a["bank"]
    req = rebirth_requirement(count)
    if net_worth < req:
        await reply(ctx, content=(
            f"you need {chips(req)} in wallet + bank to start over. you've got {chips(net_worth)}. "
            f"/work, /crime and a /business, or get really lucky"
        ), ephemeral=True)
        return
    new_count = count + 1
    kept_name = a["name"]
    kept_badges = a.get("badges", [])
    fresh = new_acct(kept_name)
    fresh["rebirths"] = new_count
    fresh["badges"] = kept_badges
    for k in ("life", "love", "mind"):
        if isinstance(a.get(k), dict):
            fresh[k] = a[k]
    if a.get("gang"):
        fresh["gang"] = a["gang"]
    if new_count == 1:
        award(fresh, "rebirth", "Born Again", space.name)
    if new_count == 5:
        award(fresh, "rebirth_5", "Seen Some Things", space.name)
    if new_count == REBIRTH_MAX:
        award(fresh, "rebirth_max", "Final Form", space.name)
    a.clear()
    a.update(fresh)
    save(econ, econ_file_for(space))
    log_event(space.name, f"{ctx.author.display_name} burned it all down for rebirth #{new_count}")

    role_note = ""
    if ctx.guild:
        g_cfg = get_guild_cfg(loadCfg(), ctx.guild)
        await grant_rebirth_roles(ctx.guild, ctx.author, new_count, g_cfg)
        if g_cfg.get("rebirth_roles"):
            role_note = " also check your roles, there might be a new one."

    mult = rebirth_mult(a)
    luck_pct = rebirth_luck(a) * 100
    next_line = (f"that's {REBIRTH_MAX}. you're done. there is no higher power."
                 if new_count >= REBIRTH_MAX else
                 f"next time you'll need {chips(rebirth_requirement(new_count))}.")
    await reply(ctx, embed=discord.Embed(
        title="🔥 burned it all down",
        description=(
            f"rebirth **#{new_count}/{REBIRTH_MAX}**. you're back to {chips(starting_bal)} and a dream. "
            f"wallet, bank, loan, business, investments, upgrades and stash are gone.\n\n"
            f"what you keep forever: **{mult:.1f}x** on /work, /crime and /collect, and "
            f"**+{luck_pct:.2f}%** odds on /crime, /rob and /beg.\n\n"
            f"{next_line} new stuff might be open in /shop, /business and /upgrades.{role_note}"
        ),
        color=discord.Color.gold()
    ))


@bot.slash_command(name="rebirth", description="burn your fortune for a permanent earnings and luck boost")
async def rebirth(ctx):
    await do_rebirth(ctx)


@bot.command(name="rebirth", aliases=["prestige"])
async def rebirth_cmd(ctx):
    await do_rebirth(ctx)


# ================= BOUNTIES =================
# anyone can put chips on someone's head - first person to land a
# successful /rob against that target claims the whole pot on top of
# their normal steal
async def do_bounty(ctx, target, amount):
    if not need_guild(ctx):
        await reply(ctx, content="that only works in the server, you need someone to do it to", ephemeral=True)
        return
    if target.id == ctx.author.id:
        await reply(ctx, content="a bounty on yourself is just a really sad fundraiser", ephemeral=True)
        return
    if target.bot:
        await reply(ctx, content="bots dont have bounties", ephemeral=True)
        return
    econ = loadEcon()
    a = acct(econ, ctx.guild, ctx.author)
    if amount <= 0 or amount > a["bal"]:
        await reply(ctx, content=broke(), ephemeral=True)
        return
    a["bal"] -= amount
    save(econ)
    all_cfg = loadCfg()
    g = get_guild_cfg(all_cfg, ctx.guild)
    bounties = g.setdefault("bounties", {})
    tid = str(target.id)
    bounties[tid] = bounties.get(tid, 0) + amount
    saveCfg(all_cfg)
    log_event(ctx.guild.name, f"{ctx.author.display_name} put a {chips(amount)} bounty on {target.display_name}")
    await reply(ctx, content=f"🎯 there's now {chips(bounties[tid])} on {target.mention}'s head. whoever robs them first takes it all")


@bot.slash_command(name="bounty", description="put a price on someone's head. first to rob them collects")
async def bounty(ctx, user: Option(discord.Member, "who"), amount: Option(str, "how much (or 'all')")):
    amount = await parse_slash_amount(ctx, amount)
    if amount is None:
        return
    await do_bounty(ctx, user, amount)


@bot.command(name="bounty")
async def bounty_cmd(ctx, user: discord.Member, amount: Amount):
    await do_bounty(ctx, user, amount)


async def do_bounties(ctx):
    if not need_guild(ctx):
        await reply(ctx, content="that only works in the server, you need someone to do it to", ephemeral=True)
        return
    g = get_guild_cfg(loadCfg(), ctx.guild)
    bounties = g.get("bounties", {})
    if not bounties:
        await reply(ctx, content="no prices on anyone's head. everyone's getting along, gross")
        return
    lines = []
    for uid, amt in sorted(bounties.items(), key=lambda kv: -kv[1]):
        m = ctx.guild.get_member(int(uid))
        nm = m.display_name if m else f"user {uid}"
        lines.append(f"{nm}: {chips(amt)}")
    await reply(ctx, embed=discord.Embed(title="🎯 wanted", description="\n".join(lines) + "\n\nrob them to collect", color=discord.Color.red()))


@bot.slash_command(name="bounties", description="who's got a price on their head")
async def bounties(ctx):
    await do_bounties(ctx)


@bot.command(name="bounties")
async def bounties_cmd(ctx):
    await do_bounties(ctx)


# ================= INVESTMENTS =================
INVEST_RATES = {1: 0.03, 3: 0.10, 7: 0.25}  # days -> total return, better than the bank's daily 2%


async def do_invest(ctx, amount, days):
    space = get_space(ctx)
    if days not in INVEST_RATES:
        await reply(ctx, content=f"the broker only does {', '.join(str(d) for d in INVEST_RATES)} day terms", ephemeral=True)
        return
    econ = loadEcon(econ_file_for(space))
    a = acct(econ, space, ctx.author)
    if amount <= 0 or amount > a["bal"]:
        await reply(ctx, content=broke(), ephemeral=True)
        return
    payout = int(amount * (1 + INVEST_RATES[days]))
    a["bal"] -= amount
    a["investments"].append({"amount": amount, "payout": payout, "matures": time.time() + days * 86400})
    save(econ, econ_file_for(space))
    await reply(ctx, content=f"📈 your guy in a suit locked up {chips(amount)} for {days}d. it comes back as {chips(payout)}, allegedly. `/inventory` to check on it")


@bot.slash_command(name="invest", description="lock chips away with a guy in a suit for better returns")
async def invest(ctx, amount: Option(str, "how much (or 'all')"), days: Option(int, "how many days", choices=list(INVEST_RATES.keys()))):
    amount = await parse_slash_amount(ctx, amount)
    if amount is None:
        return
    await do_invest(ctx, amount, days)


@bot.command(name="invest")
async def invest_cmd(ctx, amount: Amount, days: int):
    await do_invest(ctx, amount, days)


# ================= GAMES =================
# a handful of the simplest games here (coinflip, dice, war, rps) used to pay
# out at PERFECTLY fair odds (0% house edge) while everything else in the
# file (crash, roulette, slots, baccarat, ladder) was deliberately tuned to a
# few percent in the house's favor. That wasn't a design choice, it was an
# oversight - a 0%-edge game is fine in isolation, but across the whole
# economy it means those specific games are a pure, lossless way to move
# chips around forever with nothing ever draining back out. These multipliers
# bring each one in line with the ~3% edge /crash already uses, WITHOUT
# touching the actual odds (still a genuine 50/50 coinflip, a genuine 1-in-6
# dice guess, etc) - just a slightly-under-even payout on the win side, same
# as how a real sportsbook's "even money" bet actually pays out.
COINFLIP_WIN_MULT = 0.94   # 50% chance, so EV = .5*.94 - .5*1 = -3%
DICE_WIN_MULT = 4.8        # 1/6 chance, so EV = 4.8/6 - 5/6 = -3.3%
WAR_WIN_MULT = 0.93        # ~46.2% chance (13/169 ties push), EV ≈ -3.2%
RPS_WIN_MULT = 0.91        # 1/3 chance (1/3 ties push), EV = -3%
async def do_coinflip(ctx, amount, side):
    space = get_space(ctx)
    if is_banned(ctx.author, space):
        await reply(ctx, content="the house banned you. you know what you did", ephemeral=True)
        return
    async with store.locked(econ_file_for(space)):
        econ = loadEcon(econ_file_for(space))
        a = acct(econ, space, ctx.author)
        if amount <= 0 or amount > a["bal"]:
            await reply(ctx, content=broke(), ephemeral=True)
            return
        rig = pop_rig(space, ctx.author)
        if rig == "win":
            result = side
        elif rig == "lose":
            result = "tails" if side == "heads" else "heads"
        else:
            result = random.choice(["heads", "tails"])
        bal_before = a["bal"]
        if result == side:
            # true 50/50 odds, but the payout is ~3% under full double-or-
            # nothing (same house edge crash uses) - a coinflip with a flat
            # 0% edge never gives the house/economy a way to actually take
            # anything, so chips only ever pile up and never drain
            won = await take_tax(space, int(amount * COINFLIP_WIN_MULT))
            a["bal"] += won
            msg = f"🪙 {result}. called it, +{chips(won)}. wallet: {chips(a['bal'])}"
            net = won
        else:
            a["bal"] -= amount
            msg = f"🪙 {result}. " + random.choice(["the coin hates you", "50/50 and you still blew it", "should've picked the other one",
                                                      "physics said no"]) + f", -{chips(amount)}. wallet: {chips(a['bal'])}"
            net = -amount
        check_bet_badges(a, space.name, amount, bal_before, net)
        save(econ, econ_file_for(space))
    await reply(ctx, content=msg)


@bot.slash_command(name="coinflip", description="heads or tails, the dumbest way to double up")
async def coinflip(ctx, amount: Option(str, "bet (or 'all')"), side: Option(str, "pick one", choices=["heads", "tails"])):
    amount = await parse_slash_amount(ctx, amount)
    if amount is None:
        return
    await do_coinflip(ctx, amount, side)


@bot.command(name="coinflip", aliases=["cf"])
async def coinflip_cmd(ctx, amount: Amount, side: str):
    side = side.lower()
    if side not in ("heads", "tails"):
        await reply(ctx, content="it's a coin. heads or tails", ephemeral=True)
        return
    await do_coinflip(ctx, amount, side)


# cherry is common, sevens basically never hit - had to nerf sevens after
# someone got lucky twice in a row and drained half the leaderboard's chips
SYMS = {"🍒": 40, "🍋": 25, "🔔": 15, "⭐": 10, "💎": 5, "7️⃣": 2}


async def do_slots(ctx, amount):
    space = get_space(ctx)
    if is_banned(ctx.author, space):
        await reply(ctx, content="the house banned you. you know what you did", ephemeral=True)
        return
    async with store.locked(econ_file_for(space)):
        econ = loadEcon(econ_file_for(space))
        a = acct(econ, space, ctx.author)
        if amount <= 0:
            await reply(ctx, content="bet something, coward", ephemeral=True)
            return
        if amount > a["bal"]:
            await reply(ctx, content=broke(), ephemeral=True)
            return

        rig = pop_rig(space, ctx.author)
        if rig == "win":
            reels = ["🍒", "🍒", "🍒"]  # modest guaranteed win, not a jackpot
        elif rig == "lose":
            syms = list(SYMS.keys())
            while True:
                reels = random.choices(syms, weights=list(SYMS.values()), k=3)
                if len(set(reels)) == 3:  # no pair, no jackpot
                    break
        else:
            reels = random.choices(list(SYMS.keys()), weights=list(SYMS.values()), k=3)

        # yeah this is just a chain of ifs, i know. works fine, not touching it
        won = 0
        if reels[0] == reels[1] == reels[2]:
            s = reels[0]
            if s == "7️⃣":
                won = amount * 20
            elif s == "💎":
                won = amount * 10
            elif s == "⭐":
                won = amount * 6
            elif s == "🔔":
                won = amount * 4
            else:
                won = amount * 3
        elif reels[0] == reels[1] or reels[1] == reels[2] or reels[0] == reels[2]:
            won = int(amount * 1.2)

        # every non-jackpot spin chips a little into the pool, triple 7s takes
        # the whole thing on top of the normal payout then resets it
        async with store.locked(cfgschema.CFG_FILE):
            all_cfg = loadCfg()
            gcfg = get_guild_cfg(all_cfg, space)
            jackpot_note = ""
            if reels[0] == reels[1] == reels[2] == "7️⃣":
                pool = gcfg["jackpot"]
                won += pool
                gcfg["jackpot"] = 500
                jackpot_note = f"\n🚨 TRIPLE SEVENS. the whole jackpot is yours: +{chips(pool)}. the floor manager is crying"
                log_event(space.name, f"{ctx.author.display_name} hit the slots jackpot for {chips(pool)}")
            else:
                gcfg["jackpot"] += max(1, int(amount * 0.02))
            saveCfg(all_cfg)

        net = won - amount
        if net > 0:
            net = await take_tax(space, net)
            won = amount + net
        a["bal"] = a["bal"] - amount + won
        check_bet_badges(a, space.name, amount, a["bal"] - net, net)
        save(econ, econ_file_for(space))
    await reply(ctx, content=f"[ {' '.join(reels)} ]\n{'paid out' if net>=0 else 'ate'} {chips(abs(net))}. wallet {chips(a['bal'])}{jackpot_note}")


@bot.slash_command(name="slots", description="pull the lever, feel something")
async def slots(ctx, amount: Option(str, "bet (or 'all')")):
    amount = await parse_slash_amount(ctx, amount)
    if amount is None:
        return
    await do_slots(ctx, amount)


@bot.command(name="slots")
async def slots_cmd(ctx, amount: Amount):
    await do_slots(ctx, amount)


async def do_jackpot(ctx):
    space = get_space(ctx)
    g = get_guild_cfg(loadCfg(), space)
    await reply(ctx, content=f"🎰 the jackpot's sitting at {chips(g['jackpot'])}. hit three 7️⃣ on /slots and it's yours")


@bot.slash_command(name="jackpot", description="how fat the slots jackpot is right now")
async def jackpot(ctx):
    await do_jackpot(ctx)


@bot.command(name="jackpot")
async def jackpot_cmd(ctx):
    await do_jackpot(ctx)


async def do_dice(ctx, amount, guess):
    space = get_space(ctx)
    if is_banned(ctx.author, space):
        await reply(ctx, content="the house banned you. you know what you did", ephemeral=True)
        return
    if guess < 1 or guess > 6:
        await reply(ctx, content="it's a die. 1 to 6", ephemeral=True)
        return
    async with store.locked(econ_file_for(space)):
        econ = loadEcon(econ_file_for(space))
        a = acct(econ, space, ctx.author)
        if amount <= 0 or amount > a["bal"]:
            await reply(ctx, content=broke(), ephemeral=True)
            return
        rig = pop_rig(space, ctx.author)
        if rig == "win":
            roll = guess
        elif rig == "lose":
            roll = random.choice([n for n in range(1, 7) if n != guess])
        else:
            roll = random.randint(1, 6)
        bal_before = a["bal"]
        if roll == guess:
            won = await take_tax(space, int(amount * DICE_WIN_MULT))
            a["bal"] += won
            msg = f"🎲 {roll}. psychic. +{chips(won)}, wallet: {chips(a['bal'])}"
            net = won
        else:
            a["bal"] -= amount
            msg = f"🎲 {roll}, not {guess}. -{chips(amount)}, wallet: {chips(a['bal'])}"
            net = -amount
        check_bet_badges(a, space.name, amount, bal_before, net)
        save(econ, econ_file_for(space))
    await reply(ctx, content=msg)


@bot.slash_command(name="dice", description="call the number on one die, pays ~4.8x")
async def dice(ctx, amount: Option(str, "bet (or 'all')"), guess: Option(int, "1-6", min_value=1, max_value=6)):
    amount = await parse_slash_amount(ctx, amount)
    if amount is None:
        return
    await do_dice(ctx, amount, guess)


@bot.command(name="dice")
async def dice_cmd(ctx, amount: Amount, guess: int):
    await do_dice(ctx, amount, guess)


RED_NUMS = {1, 3, 5, 7, 9, 12, 14, 16, 18, 19, 21, 23, 25, 27, 30, 32, 34, 36}


def roulette_color(n):
    if n == 0:
        return "green"
    return "red" if n in RED_NUMS else "black"


async def do_roulette(ctx, amount, choice):
    space = get_space(ctx)
    if is_banned(ctx.author, space):
        await reply(ctx, content="the house banned you. you know what you did", ephemeral=True)
        return
    async with store.locked(econ_file_for(space)):
        econ = loadEcon(econ_file_for(space))
        a = acct(econ, space, ctx.author)
        if amount <= 0 or amount > a["bal"]:
            await reply(ctx, content=broke(), ephemeral=True)
            return

        choice = choice.lower().strip()
        if choice.isdigit() and (int(choice) < 0 or int(choice) > 36):
            await reply(ctx, content="the wheel goes 0 to 36, champ", ephemeral=True)
            return
        if not (choice.isdigit() or choice in ("red", "black", "green")):
            await reply(ctx, content="red, black, green or a number 0-36. it's not that deep", ephemeral=True)
            return

        rig = pop_rig(space, ctx.author)
        if rig == "win":
            if choice.isdigit():
                spin = int(choice)
            elif choice in ("red", "black"):
                spin = random.choice([n for n in range(1, 37) if roulette_color(n) == choice])
            elif choice == "green":
                spin = 0
            else:
                spin = random.randint(0, 36)
        elif rig == "lose":
            if choice.isdigit():
                spin = random.choice([n for n in range(0, 37) if n != int(choice)])
            elif choice in ("red", "black"):
                spin = random.choice([n for n in range(1, 37) if roulette_color(n) != choice])
            elif choice == "green":
                spin = random.randint(1, 36)
            else:
                spin = random.randint(0, 36)
        else:
            spin = random.randint(0, 36)
        color = roulette_color(spin)
        won = 0

        if choice.isdigit():
            if int(choice) == spin:
                won = amount * 35
        elif choice in ("red", "black"):
            if choice == color:
                won = amount * 2
        elif choice == "green":
            # green IS a straight-up bet on 0 (also 1-in-37) - it has to pay
            # the same 35x as any other single-number bet. it used to only
            # pay 14x, which made it a trap: same odds as picking a number,
            # much worse payout, no reason anyone should ever take it.
            if color == "green":
                won = amount * 35

        net = won - amount
        if net > 0:
            net = await take_tax(space, net)
            won = amount + net
        a["bal"] = a["bal"] - amount + won
        save(econ, econ_file_for(space))
        bal_after = a["bal"]
    await reply(ctx, content=f"{ {'red': '🔴', 'black': '⚫', 'green': '🟢'}[color]} the ball drops on {spin} {color}\n{'you hit for' if net>=0 else 'the house takes'} {chips(abs(net))}. wallet {chips(bal_after)}")


@bot.slash_command(name="roulette", description="red, black, green, or one number if you're feeling stupid")
async def roulette(ctx, amount: Option(str, "bet (or 'all')"), choice: Option(str, "red, black, green, or 0-36")):
    amount = await parse_slash_amount(ctx, amount)
    if amount is None:
        return
    await do_roulette(ctx, amount, choice)


@bot.command(name="roulette", aliases=["rl"])
async def roulette_cmd(ctx, amount: Amount, choice: str):
    await do_roulette(ctx, amount, choice)


# ================= ALL IN =================
# quick shortcut for people who don't wanna type out their whole balance -
# red/black pays 2x, green pays 35x like roulette. confirm button so a misclick
# doesn't nuke someone's whole stack
class AllInConfirm(discord.ui.View):
    def __init__(self, author, guild, choice, bet):
        super().__init__(timeout=30)
        self.author = author
        self.guild = guild
        self.choice = choice
        self.bet = bet

    async def interaction_check(self, i):
        if i.user.id != self.author.id:
            await i.response.send_message("hands off, it's not your stack", ephemeral=True)
            return False
        return True

    async def on_timeout(self):
        # disabling in memory alone does nothing to the live Discord message
        # (that only matters on the next edit_message call, which never
        # comes for a game nobody clicked) - has to actually push an edit
        # here or the buttons just sit there looking clickable forever.
        for c in self.children:
            c.disabled = True
        if self.message:
            with contextlib.suppress(discord.HTTPException):
                await self.message.edit(content="you froze up. nothing was bet.", view=self)

    @discord.ui.button(label="Send it", style=discord.ButtonStyle.danger)
    async def confirm(self, b, i):
        spin = random.randint(0, 36)
        color = roulette_color(spin)
        won = (self.bet * 35 if color == "green" else self.bet * 2) if self.choice == color else 0

        async with store.locked(econ_file_for(self.guild)):
            econ = loadEcon(econ_file_for(self.guild))  # reload, balance mighta changed since the confirm popped up
            a = acct(econ, self.guild, self.author)
            a["bal"] = max(0, a["bal"] - self.bet) + won
            save(econ, econ_file_for(self.guild))
            bal_after = a["bal"]

        for c in self.children:
            c.disabled = True
        net = won - self.bet
        result = f"ball drops on {spin} {color}. " + (f"🤑 YOU ABSOLUTE MANIAC. {chips(won)}" if net >= 0 else
                                                       random.choice([f"💀 and just like that, {chips(self.bet)} is gone",
                                                                      f"💀 {chips(self.bet)}, evaporated. call your mom",
                                                                      f"💀 the house thanks you for {chips(self.bet)}"]))
        await i.response.edit_message(content=f"{result}\nwallet: {chips(bal_after)}", view=self)

    @discord.ui.button(label="Chicken out", style=discord.ButtonStyle.secondary)
    async def cancel(self, b, i):
        for c in self.children:
            c.disabled = True
        await i.response.edit_message(content="🐔 bawk. bet's off", view=self)


async def do_allin(ctx, choice):
    space = get_space(ctx)
    if is_banned(ctx.author, space):
        await reply(ctx, content="the house banned you. you know what you did", ephemeral=True)
        return
    choice = choice.lower().strip()
    if choice not in ("red", "black", "green"):
        await reply(ctx, content="all in on red, black or green. pick a color", ephemeral=True)
        return
    econ = loadEcon(econ_file_for(space))
    a = acct(econ, space, ctx.author)
    if a["bal"] <= 0:
        await reply(ctx, content="all in on what? your wallet's empty", ephemeral=True)
        return
    view = AllInConfirm(ctx.author, space, choice, a["bal"])
    odds = " green hits 1 in 37 and pays 35x. this is a terrible idea." if choice == "green" else ""
    await reply(ctx, content=f"every last chip, {chips(a['bal'])}, on **{choice}**.{odds} for real?", view=view)


@bot.slash_command(name="allin", description="your whole wallet on one spin. no notes")
async def allin(ctx, choice: Option(str, "red or black pays 2x, green pays 35x", choices=["red", "black", "green"])):
    await do_allin(ctx, choice)


@bot.command(name="allin")
async def allin_cmd(ctx, choice: str):
    await do_allin(ctx, choice)


# ================= WAR =================
# simplest game in the file on purpose - one card each, higher wins, tie is
# a push (nobody wanted the classic double-down-on-tie escalation, too easy
# to accidentally bet more than you meant to)
def card_disp(n):
    return {11: "J", 12: "Q", 13: "K", 14: "A"}.get(n, str(n))


async def do_war(ctx, amount):
    space = get_space(ctx)
    if is_banned(ctx.author, space):
        await reply(ctx, content="the house banned you. you know what you did", ephemeral=True)
        return
    async with store.locked(econ_file_for(space)):
        econ = loadEcon(econ_file_for(space))
        a = acct(econ, space, ctx.author)
        if amount <= 0 or amount > a["bal"]:
            await reply(ctx, content=broke(), ephemeral=True)
            return

        rig = pop_rig(space, ctx.author)
        if rig == "win":
            mine, dealer = 14, random.randint(2, 13)
        elif rig == "lose":
            mine, dealer = random.randint(2, 13), 14
        else:
            mine, dealer = random.randint(2, 14), random.randint(2, 14)
        if mine == dealer:
            msg = f"you {card_disp(mine)}, dealer {card_disp(dealer)}. tie, push. nobody wins, nobody's happy"
        elif mine > dealer:
            won = await take_tax(space, int(amount * WAR_WIN_MULT))
            a["bal"] += won
            msg = f"you {card_disp(mine)}, dealer {card_disp(dealer)}. you take it, +{chips(won)}"
        else:
            a["bal"] -= amount
            msg = f"you {card_disp(mine)}, dealer {card_disp(dealer)}. dealer smirks, -{chips(amount)}"
        save(econ, econ_file_for(space))
        bal_after = a["bal"]
    await reply(ctx, content=f"{msg}. wallet {chips(bal_after)}")


@bot.slash_command(name="war", description="one card each, high card takes it. a game for simple people")
async def war(ctx, amount: Option(str, "bet (or 'all')")):
    amount = await parse_slash_amount(ctx, amount)
    if amount is None:
        return
    await do_war(ctx, amount)


@bot.command(name="war")
async def war_cmd(ctx, amount: Amount):
    await do_war(ctx, amount)


# ================= HIGHER/LOWER =================
class HiLo(discord.ui.View):
    """guess if the next card's higher or lower, pot grows 1.8x each correct
    guess, cash out whenever or bust and lose the original bet (not the pot -
    you never actually banked the pot's growth til you hit cash out)"""

    def __init__(self, author, guild, amount, current):
        super().__init__(timeout=45)
        self.author = author
        self.guild = guild
        self.amount = amount
        self.pot = amount
        self.current = current
        self.rounds = 0

    async def interaction_check(self, i):
        if i.user.id != self.author.id:
            await i.response.send_message("get your own game", ephemeral=True)
            return False
        return True

    def show(self):
        return f"🃏 **{card_disp(self.current)}** on the table\npot: {chips(self.pot)}\nhigher, lower, or walk away?"

    async def on_timeout(self):
        # no on_timeout meant a stale hilo game just kept showing live
        # buttons forever after 45s - clicking one did nothing (discord.py
        # stops routing interactions to a timed-out view) with zero feedback
        # to the player that the game had already ended. No money's at risk
        # here either way - hilo never escrows the bet up front, only
        # touching balance on a wrong guess or cash out - so a timeout is
        # just a no-op abandonment, safe to close out silently.
        for c in self.children:
            c.disabled = True
        if self.message:
            with contextlib.suppress(discord.HTTPException):
                await self.message.edit(content=self.show() + "\n\n⏱️ you wandered off. game's closed, nothing was bet.", view=self)

    async def _cash_out(self, i, note=""):
        net = self.pot - self.amount
        async with store.locked(econ_file_for(self.guild)):
            econ = loadEcon(econ_file_for(self.guild))
            a = acct(econ, self.guild, self.author)
            a["bal"] += net
            save(econ, econ_file_for(self.guild))
            bal_after = a["bal"]
        for c in self.children:
            c.disabled = True
        sign = "+" if net >= 0 else ""
        await i.response.edit_message(content=f"💸 walked away with {chips(self.pot)} ({sign}{net:,} net){note}. wallet {chips(bal_after)}", view=self)

    async def guess(self, i, direction):
        new = random.randint(2, 14)
        if new == self.current:
            await i.response.edit_message(content=self.show() + f"\n\nanother {card_disp(new)}. push, go again", view=self)
            return
        correct = (direction == "higher") == (new > self.current)
        if correct:
            # payout is proportional to how UNLIKELY this specific guess
            # actually was, not a flat multiplier - "higher" off a low
            # card (near-guaranteed win) barely grows the pot, while a
            # genuinely risky call near the middle grows it close to 2x.
            # A flat multiplier here used to mean a card-counting player
            # could pick whichever direction had the better odds every
            # single round and compound a real mathematical edge forever;
            # a fixed round cap alone wouldn't have fixed that, only
            # capped how far the same exploit could run.
            win_count = (14 - self.current) if direction == "higher" else (self.current - 2)
            fair_multiplier = 12 / win_count  # 12 = non-push outcomes out of 13 possible cards
            round_multiplier = round(fair_multiplier * (1 - HILO_HOUSE_EDGE), 3)
            self.current = new
            self.rounds += 1
            self.pot = min(int(self.pot * round_multiplier), self.amount * HILO_MAX_POT_MULTIPLE)
            if self.rounds >= HILO_MAX_ROUNDS:
                await self._cash_out(i, note=f". that's {HILO_MAX_ROUNDS} rounds, the dealer made you take it")
                return
            await i.response.edit_message(content=self.show(), view=self)
        else:
            self.current = new
            # reload fresh right here instead of reusing the econ snapshot
            # from whenever this game started (could be up to 45s stale) -
            # otherwise this save would silently undo any other economy
            # activity (this player's or anyone else's) that happened while
            # the game was sitting open waiting for a click
            async with store.locked(econ_file_for(self.guild)):
                econ = loadEcon(econ_file_for(self.guild))
                a = acct(econ, self.guild, self.author)
                a["bal"] -= self.amount
                save(econ, econ_file_for(self.guild))
                bal_after = a["bal"]
            for c in self.children:
                c.disabled = True
            await i.response.edit_message(content=self.show() + f"\n\nwrong call. greed got you, -{chips(self.amount)}. wallet {chips(bal_after)}", view=self)

    @discord.ui.button(label="Higher", style=discord.ButtonStyle.success)
    async def higher(self, b, i):
        await self.guess(i, "higher")

    @discord.ui.button(label="Lower", style=discord.ButtonStyle.danger)
    async def lower(self, b, i):
        await self.guess(i, "lower")

    @discord.ui.button(label="Walk away", style=discord.ButtonStyle.secondary)
    async def cashout(self, b, i):
        await self._cash_out(i)


async def do_hilo(ctx, amount):
    space = get_space(ctx)
    if is_banned(ctx.author, space):
        await reply(ctx, content="the house banned you. you know what you did", ephemeral=True)
        return
    econ = loadEcon(econ_file_for(space))
    a = acct(econ, space, ctx.author)
    if amount <= 0 or amount > a["bal"]:
        await reply(ctx, content=broke(), ephemeral=True)
        return
    first = random.randint(2, 14)
    view = HiLo(ctx.author, space, amount, first)
    await reply(ctx, content=view.show(), view=view)


@bot.slash_command(name="hilo", description="higher or lower. know when to walk away (you won't)")
async def hilo(ctx, amount: Option(str, "bet (or 'all')")):
    amount = await parse_slash_amount(ctx, amount)
    if amount is None:
        return
    await do_hilo(ctx, amount)


@bot.command(name="hilo")
async def hilo_cmd(ctx, amount: Amount):
    await do_hilo(ctx, amount)


# ================= CRASH =================
# real crash games tick a multiplier live and you smash a cash-out button
# before it pops - doing that with discord message edits every half second
# gets rate-limited fast on a small bot, so this is the "call your shot"
# version instead: pick your cash-out target up front, the game rolls where
# it actually would've crashed, and you win if the crash point clears it
def crash_roll():
    r = random.random()
    cp = max(1.0, round(0.97 / (1 - r), 2))  # ~3% house edge baked into the curve
    return min(cp, 1000.0)


async def do_crash(ctx, amount, target):
    space = get_space(ctx)
    if is_banned(ctx.author, space):
        await reply(ctx, content="the house banned you. you know what you did", ephemeral=True)
        return
    if target < 1.01:
        await reply(ctx, content="cash out at 1.01x or higher. aim a little, jesus", ephemeral=True)
        return
    econ = loadEcon(econ_file_for(space))
    a = acct(econ, space, ctx.author)
    if amount <= 0 or amount > a["bal"]:
        await reply(ctx, content=broke(), ephemeral=True)
        return

    crash_point = crash_roll()
    if crash_point >= target:
        payout = int(amount * target)
        a["bal"] += payout - amount
        msg = f"🚀 it went to {crash_point}x and you bailed at {target}x like a pro. +{chips(payout - amount)}"
    else:
        a["bal"] -= amount
        msg = f"💥 blew up at {crash_point}x. you were holding out for {target}x. -{chips(amount)}"
    save(econ, econ_file_for(space))
    await reply(ctx, content=f"{msg}. wallet {chips(a['bal'])}")


@bot.slash_command(name="crash", description="pick when you bail. if the rocket blows first, you're toast")
async def crash(ctx, amount: Option(str, "bet (or 'all')"), target: Option(float, "bail at this multiplier, like 2.5", min_value=1.01)):
    amount = await parse_slash_amount(ctx, amount)
    if amount is None:
        return
    await do_crash(ctx, amount, target)


@bot.command(name="crash")
async def crash_cmd(ctx, amount: Amount, target: float):
    await do_crash(ctx, amount, target)


# ================= BLACKJACK =================
def cardval():
    return random.choice([2, 3, 4, 5, 6, 7, 8, 9, 10, 10, 10, 10, 11])


def handtotal(h):
    t = sum(h)
    aces = h.count(11)
    while t > 21 and aces > 0:
        t -= 10
        aces -= 1
    return t


class BJ(discord.ui.View):
    def __init__(self, author, guild, bet, me, dealer):
        super().__init__(timeout=60)
        self.author = author
        self.guild = guild
        self.bet = bet
        self.me = me
        self.dealer = dealer
        self.can_double = True  # only allowed as your very first move

    async def interaction_check(self, i):
        if i.user.id != self.author.id:
            await i.response.send_message("get your own game", ephemeral=True)
            return False
        return True

    def show(self, reveal=False):
        if reveal:
            dside = " ".join(str(c) for c in self.dealer) + f" ({handtotal(self.dealer)})"
        else:
            dside = f"{self.dealer[0]} ?"
        return f"🃏 you: {' '.join(str(c) for c in self.me)} ({handtotal(self.me)})\n🎩 dealer: {dside}\non the felt: {chips(self.bet)}"

    async def on_timeout(self):
        # same dead-view problem as hilo/mines - a hand left open past 60s
        # otherwise sits there with live-looking Hit/Stand buttons that
        # silently do nothing. Bet isn't taken until the hand resolves
        # (see payout()), so an abandoned hand costs nothing - just close it.
        for c in self.children:
            c.disabled = True
        if self.message:
            with contextlib.suppress(discord.HTTPException):
                await self.message.edit(content=self.show(True) + "\n\n⏱️ the dealer got bored and mucked your hand. nothing was bet.", view=self)

    async def payout(self, i, msg, delta):
        # reload fresh instead of the econ snapshot from whenever this hand
        # started - a blackjack hand can sit open a while waiting on
        # hit/stand, and saving a stale copy would silently undo any other
        # economy activity that happened in the meantime
        async with store.locked(econ_file_for(self.guild)):
            econ = loadEcon(econ_file_for(self.guild))
            a = acct(econ, self.guild, self.author)
            a["bal"] += delta
            save(econ, econ_file_for(self.guild))
            bal_after = a["bal"]
        for c in self.children:
            c.disabled = True
        await i.response.edit_message(content=self.show(True) + f"\n\n{msg}. wallet {chips(bal_after)}", view=self)

    @discord.ui.button(label="Hit", style=discord.ButtonStyle.primary)
    async def hit(self, b, i):
        self.can_double = False
        self.me.append(cardval())
        if handtotal(self.me) > 21:
            await self.payout(i, "💥 bust. you just had to hit", -self.bet)
            return
        await i.response.edit_message(content=self.show(), view=self)

    @discord.ui.button(label="Stand", style=discord.ButtonStyle.secondary)
    async def stand(self, b, i):
        while handtotal(self.dealer) < 17:
            self.dealer.append(cardval())
        p, d = handtotal(self.me), handtotal(self.dealer)
        if d > 21 or p > d:
            await self.payout(i, f"✅ you beat the dealer, +{chips(self.bet)}", self.bet)
        elif p == d:
            await self.payout(i, "push. you get your money back and nothing else", 0)
        else:
            await self.payout(i, f"❌ dealer wins. -{chips(self.bet)}", -self.bet)

    @discord.ui.button(label="Double Down", style=discord.ButtonStyle.success)
    async def double(self, b, i):
        if not self.can_double:
            await i.response.send_message("you can only double on your first move, you already hit", ephemeral=True)
            return
        econ = loadEcon(econ_file_for(self.guild))
        a = acct(econ, self.guild, self.author)
        if a["bal"] < self.bet:
            await i.response.send_message("you can't afford to double. know your limits (you don't)", ephemeral=True)
            return
        self.can_double = False
        self.bet *= 2
        self.me.append(cardval())
        if handtotal(self.me) > 21:
            await self.payout(i, "💥 doubled down and busted. legendary stupidity", -self.bet)
            return
        while handtotal(self.dealer) < 17:
            self.dealer.append(cardval())
        p, d = handtotal(self.me), handtotal(self.dealer)
        if d > 21 or p > d:
            await self.payout(i, f"🔥 doubled down and it paid, +{chips(self.bet)}", self.bet)
        elif p == d:
            await self.payout(i, "doubled down for a push. all that stress for nothing", 0)
        else:
            await self.payout(i, f"❌ doubled down and lost double. -{chips(self.bet)}", -self.bet)


async def do_blackjack(ctx, amount):
    space = get_space(ctx)
    if is_banned(ctx.author, space):
        await reply(ctx, content="the house banned you. you know what you did", ephemeral=True)
        return
    async with store.locked(econ_file_for(space)):
        econ = loadEcon(econ_file_for(space))
        a = acct(econ, space, ctx.author)
        if amount <= 0 or amount > a["bal"]:
            await reply(ctx, content=broke(), ephemeral=True)
            return

        me = [cardval(), cardval()]
        dealer = [cardval(), cardval()]
        v = BJ(ctx.author, space, amount, me, dealer)

        if handtotal(me) == 21:
            payout = int(amount * 1.5)
            a["bal"] += payout
            save(econ, econ_file_for(space))
            for c in v.children:
                c.disabled = True
            bal_after = a["bal"]
            await reply(ctx, content=f"🖤 **BLACKJACK**, straight off the deal\n{v.show(True)}\n\n+{chips(payout)}. wallet {chips(bal_after)}", view=v)
            return

    await reply(ctx, content=v.show(), view=v)


@bot.slash_command(name="blackjack", description="21 against a dealer who's seen it all")
async def blackjack(ctx, amount: Option(str, "bet (or 'all')")):
    amount = await parse_slash_amount(ctx, amount)
    if amount is None:
        return
    await do_blackjack(ctx, amount)


@bot.command(name="blackjack", aliases=["bj"])
async def blackjack_cmd(ctx, amount: Amount):
    await do_blackjack(ctx, amount)


# ================= DUEL =================
# direct player-vs-player wager, decided by a coinflip once both sides
# confirm. requester's chips aren't touched until acceptance so nobody can
# challenge someone into a bet they can't cover
class DuelConfirm(discord.ui.View):
    def __init__(self, challenger, opponent, guild, amount):
        super().__init__(timeout=60)
        self.challenger = challenger
        self.opponent = opponent
        self.guild = guild
        self.amount = amount

    async def interaction_check(self, i):
        if i.user.id != self.opponent.id:
            await i.response.send_message("nobody challenged you, sit down", ephemeral=True)
            return False
        return True

    async def on_timeout(self):
        # left unhandled, an unanswered duel challenge kept showing live
        # Accept/Decline buttons forever - clicking either did nothing once
        # the 60s view timeout hit. Chips aren't touched until Accept
        # resolves the duel, so a timeout is a safe no-op to just close out.
        for c in self.children:
            c.disabled = True
        if self.message:
            with contextlib.suppress(discord.HTTPException):
                await self.message.edit(content="🐔 no answer. they're scared. nothing was bet.", view=self)

    @discord.ui.button(label="Accept", style=discord.ButtonStyle.success)
    async def accept(self, b, i):
        async with store.locked(econ_file_for(self.guild)):
            econ = loadEcon(econ_file_for(self.guild))
            chal = acct(econ, self.guild, self.challenger)
            opp = acct(econ, self.guild, self.opponent)
            if chal["bal"] < self.amount or opp["bal"] < self.amount:
                for c in self.children:
                    c.disabled = True
                await i.response.edit_message(content="one of you went broke in the meantime. duel's off", view=self)
                return
            winner = random.choice([self.challenger, self.opponent])
            loser = self.opponent if winner.id == self.challenger.id else self.challenger
            wa = acct(econ, self.guild, winner)
            la = acct(econ, self.guild, loser)
            wa["bal"] += self.amount
            la["bal"] -= self.amount
            save(econ, econ_file_for(self.guild))
        for c in self.children:
            c.disabled = True
        await i.response.edit_message(content=f"⚔️ coin's down. {winner.mention} takes {chips(self.amount)} off {loser.mention}. no rematches, no crying", view=self)

    @discord.ui.button(label="Decline", style=discord.ButtonStyle.secondary)
    async def decline(self, b, i):
        for c in self.children:
            c.disabled = True
        await i.response.edit_message(content="🐔 they said no. coward behavior", view=self)


async def do_duel(ctx, opponent, amount):
    if not need_guild(ctx):
        await reply(ctx, content="that only works in the server, you need someone to do it to", ephemeral=True)
        return
    if opponent.id == ctx.author.id:
        await reply(ctx, content="you can't duel yourself. well you can, but not here", ephemeral=True)
        return
    if opponent.bot:
        await reply(ctx, content="bots don't gamble, they just watch", ephemeral=True)
        return
    if is_banned(ctx.author, ctx.guild):
        await reply(ctx, content="the house banned you. you know what you did", ephemeral=True)
        return
    econ = loadEcon()
    a = acct(econ, ctx.guild, ctx.author)
    if amount <= 0 or amount > a["bal"]:
        await reply(ctx, content=broke(), ephemeral=True)
        return
    view = DuelConfirm(ctx.author, opponent, ctx.guild, amount)
    await reply(ctx, content=f"⚔️ {opponent.mention}, {ctx.author.mention} wants to flip you for {chips(amount)}. you in?", view=view)


@bot.slash_command(name="duel", description="flip a coin against someone for real money")
async def duel(ctx, user: Option(discord.Member, "who to challenge"), amount: Option(str, "wager (or 'all')")):
    amount = await parse_slash_amount(ctx, amount)
    if amount is None:
        return
    await do_duel(ctx, user, amount)


@bot.command(name="duel")
async def duel_cmd(ctx, user: discord.Member, amount: Amount):
    await do_duel(ctx, user, amount)


# ================= SCRATCH TICKET =================
SCRATCH_PRICE = 100
SCRATCH_PRIZES = [0, 50, 100, 150, 250, 500, 1000]
SCRATCH_WEIGHTS = [45, 25, 15, 8, 4, 2, 1]


async def do_scratch(ctx):
    space = get_space(ctx)
    if is_banned(ctx.author, space):
        await reply(ctx, content="the house banned you. you know what you did", ephemeral=True)
        return
    econ = loadEcon(econ_file_for(space))
    a = acct(econ, space, ctx.author)
    if a["bal"] < SCRATCH_PRICE:
        await reply(ctx, content=f"a ticket's {chips(SCRATCH_PRICE)}. you can't even afford gas station gambling", ephemeral=True)
        return
    prize = random.choices(SCRATCH_PRIZES, weights=SCRATCH_WEIGHTS, k=1)[0]
    a["bal"] = a["bal"] - SCRATCH_PRICE + prize
    save(econ, econ_file_for(space))
    result = (f"🤑 {chips(prize)}! quit your job" if prize >= 500 else f"{chips(prize)}. better than nothing" if prize > 0
              else random.choice(["nothing. you scratched it with a quarter you couldn't afford", "nothing. straight in the bin",
                                  "\"try again\". the ticket is mocking you"]))
    await reply(ctx, content=f"🎟️ scratched a {chips(SCRATCH_PRICE)} ticket... {result}. wallet {chips(a['bal'])}")


@bot.slash_command(name="scratch", description=f"{SCRATCH_PRICE}-chip scratcher. gas station gambling at its finest")
async def scratch(ctx):
    await do_scratch(ctx)


@bot.command(name="scratch")
async def scratch_cmd(ctx):
    await do_scratch(ctx)


# ================= HORSE RACING =================
HORSES = [
    {"name": "Not Today Satan", "odds": 2, "old": "thunderbolt"},
    {"name": "Mortgage Payment", "odds": 3, "old": "lucky star"},
    {"name": "Three Legs Larry", "odds": 4, "old": "midnight runner"},
    {"name": "Ex-Wife's Lawyer", "odds": 6, "old": "golden hoof"},
]


async def do_horserace(ctx, amount, horse_name):
    space = get_space(ctx)
    if is_banned(ctx.author, space):
        await reply(ctx, content="the house banned you. you know what you did", ephemeral=True)
        return
    q = horse_name.lower().strip()
    pick = next((h for h in HORSES if q in (h["name"].lower(), h["old"])), None)
    if not pick:
        names = ", ".join(h["name"] for h in HORSES)
        await reply(ctx, content=f"that horse isn't running. today's field: {names}", ephemeral=True)
        return
    econ = loadEcon(econ_file_for(space))
    a = acct(econ, space, ctx.author)
    if amount <= 0 or amount > a["bal"]:
        await reply(ctx, content=broke(), ephemeral=True)
        return
    winner = random.choice(HORSES)
    if winner["name"] == pick["name"]:
        payout = amount * pick["odds"]
        a["bal"] += payout - amount
        msg = f"🏇 **{winner['name']}** by a nose! you had it at {pick['odds']}x, +{chips(payout - amount)}"
    else:
        a["bal"] -= amount
        msg = f"🏇 **{winner['name']}** wins. {pick['name']} " + random.choice(["stopped to eat grass", "is on its way to the glue factory",
                                                                               "went the wrong way", "never really wanted it"]) + f". -{chips(amount)}"
    save(econ, econ_file_for(space))
    await reply(ctx, content=f"{msg}. wallet {chips(a['bal'])}")


@bot.slash_command(name="horserace", description="back a horse. longer odds, bigger payout, sadder horse")
async def horserace(ctx, amount: Option(str, "bet (or 'all')"), horse: Option(str, "which horse", choices=[h["name"] for h in HORSES])):
    amount = await parse_slash_amount(ctx, amount)
    if amount is None:
        return
    await do_horserace(ctx, amount, horse)


@bot.command(name="horserace", aliases=["horse"])
async def horserace_cmd(ctx, amount: Amount, *, horse: str):
    await do_horserace(ctx, amount, horse)


# ================= PLINKO =================
# drop a chip through 8 rows of pegs, it lands in one of 9 slots - edges
# pay big, middle barely breaks even, matches the classic plinko shape
PLINKO_ROWS = 8
PLINKO_MULTS = [5.6, 2.1, 1.4, 0.6, 0.3, 0.6, 1.4, 2.1, 5.6]


async def do_plinko(ctx, amount):
    space = get_space(ctx)
    if is_banned(ctx.author, space):
        await reply(ctx, content="the house banned you. you know what you did", ephemeral=True)
        return
    econ = loadEcon(econ_file_for(space))
    a = acct(econ, space, ctx.author)
    if amount <= 0 or amount > a["bal"]:
        await reply(ctx, content=broke(), ephemeral=True)
        return
    path = [random.randint(0, 1) for _ in range(PLINKO_ROWS)]
    bucket = sum(path)
    mult = PLINKO_MULTS[bucket]
    payout = int(amount * mult)
    a["bal"] += payout - amount
    save(econ, econ_file_for(space))
    slots_row = ["·"] * len(PLINKO_MULTS)
    slots_row[bucket] = "●"
    await reply(ctx, content=f"[ {' '.join(slots_row)} ]\nbounced into the {mult}x slot. {'up' if payout>=amount else 'down'} {chips(abs(payout - amount))}. wallet {chips(a['bal'])}")


@bot.slash_command(name="plinko", description="drop a chip and pray to the pegs")
async def plinko(ctx, amount: Option(str, "bet (or 'all')")):
    amount = await parse_slash_amount(ctx, amount)
    if amount is None:
        return
    await do_plinko(ctx, amount)


@bot.command(name="plinko")
async def plinko_cmd(ctx, amount: Amount):
    await do_plinko(ctx, amount)


# ================= MINES =================
# 20-tile grid (4 rows of 5, 5th row reserved for cash out - discord caps
# views at 25 components). pick tiles, each safe one bumps the multiplier,
# hit a mine and the bet's gone. multiplier math approximates fair odds for
# the chosen mine count then shaves a little off per step for house edge
MINES_TOTAL = 20


def mines_multiplier(mine_count, revealed):
    mult = 1.0
    for i in range(revealed):
        remaining_total = MINES_TOTAL - i
        remaining_safe = (MINES_TOTAL - mine_count) - i
        if remaining_safe <= 0:
            break
        mult *= remaining_total / remaining_safe
    return mult * (0.95 ** revealed)


class MinesTile(discord.ui.Button):
    def __init__(self, idx):
        super().__init__(style=discord.ButtonStyle.secondary, label="❔", row=idx // 5)
        self.idx = idx

    async def callback(self, interaction):
        view: MinesGame = self.view
        if interaction.user.id != view.author.id:
            await interaction.response.send_message("get your own board", ephemeral=True)
            return
        if view.over or self.idx in view.revealed:
            await interaction.response.defer()
            return
        if self.idx in view.mine_positions:
            view.over = True
            for child in view.children:
                if isinstance(child, MinesTile) and child.idx in view.mine_positions:
                    child.label = "💣"
                    child.style = discord.ButtonStyle.danger
                child.disabled = True
            # reload fresh instead of the econ snapshot from whenever this
            # board started (up to 120s stale) - a mines board can sit open
            # a long time between clicks, and saving a stale copy would
            # silently undo any other economy activity from that whole window
            async with store.locked(econ_file_for(view.guild)):
                econ = loadEcon(econ_file_for(view.guild))
                a = acct(econ, view.guild, view.author)
                a["bal"] -= view.amount
                save(econ, econ_file_for(view.guild))
                bal_after = a["bal"]
            await interaction.response.edit_message(content=f"💥 BOOM. you found a mine with your face. -{chips(view.amount)}. wallet {chips(bal_after)}", view=view)
            return
        view.revealed.add(self.idx)
        self.label = "💎"
        self.style = discord.ButtonStyle.success
        self.disabled = True
        view.multiplier = mines_multiplier(view.mine_count, len(view.revealed))
        view.update_cashout_label()
        if len(view.revealed) >= MINES_TOTAL - view.mine_count:
            view.over = True
            for child in view.children:
                child.disabled = True
            async with store.locked(econ_file_for(view.guild)):
                econ = loadEcon(econ_file_for(view.guild))
                a = acct(econ, view.guild, view.author)
                payout = int(view.amount * view.multiplier)
                a["bal"] += payout - view.amount
                save(econ, econ_file_for(view.guild))
                bal_after = a["bal"]
            await interaction.response.edit_message(
                content=f"💎 you cleared the whole damn board. {view.multiplier:.2f}x, +{chips(payout - view.amount)}. wallet {chips(bal_after)}",
                view=view,
            )
            return
        await interaction.response.edit_message(content=view.show(), view=view)


class MinesCashout(discord.ui.Button):
    def __init__(self):
        super().__init__(style=discord.ButtonStyle.primary, label="Get out", row=4)

    async def callback(self, interaction):
        view: MinesGame = self.view
        if interaction.user.id != view.author.id:
            await interaction.response.send_message("get your own board", ephemeral=True)
            return
        if view.over or not view.revealed:
            await interaction.response.defer()
            return
        view.over = True
        for child in view.children:
            child.disabled = True
        async with store.locked(econ_file_for(view.guild)):
            econ = loadEcon(econ_file_for(view.guild))
            a = acct(econ, view.guild, view.author)
            payout = int(view.amount * view.multiplier)
            a["bal"] += payout - view.amount
            save(econ, econ_file_for(view.guild))
            bal_after = a["bal"]
        await interaction.response.edit_message(
            content=f"🏃 got out at {view.multiplier:.2f}x with all your limbs. +{chips(payout - view.amount)}. wallet {chips(bal_after)}",
            view=view,
        )


class MinesGame(discord.ui.View):
    def __init__(self, author, guild, amount, mine_count):
        super().__init__(timeout=120)
        self.author = author
        self.guild = guild
        self.amount = amount
        self.mine_count = mine_count
        self.mine_positions = set(random.sample(range(MINES_TOTAL), mine_count))
        self.revealed = set()
        self.over = False
        self.multiplier = 1.0
        for i in range(MINES_TOTAL):
            self.add_item(MinesTile(i))
        self.cashout_btn = MinesCashout()
        self.add_item(self.cashout_btn)

    def update_cashout_label(self):
        self.cashout_btn.label = f"Get out ({self.multiplier:.2f}x)"

    def show(self):
        return f"💣 {self.mine_count} mines · {chips(self.amount)} riding · {self.multiplier:.2f}x\nstep carefully"

    async def on_timeout(self):
        # a mines board can sit open up to 120s - the longest window of any
        # game here, so it was also the most likely to show this bug: live-
        # looking tiles/cash-out button that silently do nothing once the
        # view times out. Nothing's escrowed until a tile hit or cash-out
        # actually resolves, so an abandoned board costs nothing to close.
        if self.over:
            return
        self.over = True
        for c in self.children:
            c.disabled = True
        if self.message:
            with contextlib.suppress(discord.HTTPException):
                await self.message.edit(content=self.show() + "\n\n⏱️ you froze in the minefield. board closed, nothing was bet.", view=self)


async def do_mines(ctx, amount, mine_count):
    space = get_space(ctx)
    if is_banned(ctx.author, space):
        await reply(ctx, content="the house banned you. you know what you did", ephemeral=True)
        return
    if mine_count < 1 or mine_count > MINES_TOTAL - 1:
        await reply(ctx, content=f"pick 1 to {MINES_TOTAL - 1} mines", ephemeral=True)
        return
    econ = loadEcon(econ_file_for(space))
    a = acct(econ, space, ctx.author)
    if amount <= 0 or amount > a["bal"]:
        await reply(ctx, content=broke(), ephemeral=True)
        return
    view = MinesGame(ctx.author, space, amount, mine_count)
    await reply(ctx, content=view.show(), view=view)


@bot.slash_command(name="mines", description="walk a minefield for money. bail whenever")
async def mines(ctx, amount: Option(str, "bet (or 'all')"), mine_count: Option(int, "how many mines (1-19), more = bigger payout", min_value=1, max_value=MINES_TOTAL - 1) = 5):
    amount = await parse_slash_amount(ctx, amount)
    if amount is None:
        return
    await do_mines(ctx, amount, mine_count)


@bot.command(name="mines")
async def mines_cmd(ctx, amount: Amount, mine_count: int = 5):
    await do_mines(ctx, amount, mine_count)


# ================= WHEEL =================
# single spin, weighted like the slots reel weights up top - the fat
# 0x/0.5x/1x wedges show up way more than the skinny 10x one
WHEEL_SEGMENTS = [(0, 30), (0.5, 22), (1, 20), (1.5, 14), (2, 8), (3, 4), (5, 1.5), (10, 0.5)]


async def do_wheel(ctx, amount):
    space = get_space(ctx)
    if is_banned(ctx.author, space):
        await reply(ctx, content="the house banned you. you know what you did", ephemeral=True)
        return
    econ = loadEcon(econ_file_for(space))
    a = acct(econ, space, ctx.author)
    if amount <= 0 or amount > a["bal"]:
        await reply(ctx, content=broke(), ephemeral=True)
        return
    mult = random.choices([s[0] for s in WHEEL_SEGMENTS], weights=[s[1] for s in WHEEL_SEGMENTS], k=1)[0]
    payout = int(amount * mult)
    bal_before = a["bal"]
    a["bal"] = a["bal"] - amount + payout
    net = payout - amount
    check_bet_badges(a, space.name, amount, bal_before, net)
    save(econ, econ_file_for(space))
    flavor = "🎉 the big wedge!" if mult >= 5 else "the wheel giveth" if net > 0 else "break even. thrilling" if net == 0 else "the wheel taketh"
    await reply(ctx, content=f"🎡 **{mult}x**. {flavor}. {'+' if net >= 0 else '-'}{chips(abs(net))}, wallet {chips(a['bal'])}")


@bot.slash_command(name="wheel", description="spin for 0x to 10x. mostly 0x, let's be honest")
async def wheel(ctx, amount: Option(str, "bet (or 'all')")):
    amount = await parse_slash_amount(ctx, amount)
    if amount is None:
        return
    await do_wheel(ctx, amount)


@bot.command(name="wheel")
async def wheel_cmd(ctx, amount: Amount):
    await do_wheel(ctx, amount)


# ================= KENO =================
# pick 1-5 numbers from 1-40, house draws 10 - payout table is keyed by how
# many you picked since fewer picks means each match is rarer and worth more
KENO_RANGE = 40
KENO_DRAWN = 10
KENO_PAYTABLE = {
    1: {1: 3},
    2: {1: 1, 2: 6},
    3: {2: 2, 3: 12},
    4: {2: 1, 3: 6, 4: 25},
    5: {2: 1, 3: 3, 4: 15, 5: 50},
}


def parse_keno_picks(raw):
    parts = raw.replace(",", " ").split()
    nums = []
    for p in parts:
        if not p.isdigit():
            return None
        n = int(p)
        if n < 1 or n > KENO_RANGE or n in nums:
            return None
        nums.append(n)
    if not (1 <= len(nums) <= 5):
        return None
    return nums


async def do_keno(ctx, amount, raw_numbers):
    space = get_space(ctx)
    if is_banned(ctx.author, space):
        await reply(ctx, content="the house banned you. you know what you did", ephemeral=True)
        return
    picks = parse_keno_picks(raw_numbers)
    if not picks:
        await reply(ctx, content=f"1 to 5 different numbers from 1-{KENO_RANGE}, with spaces. like `4 15 22`", ephemeral=True)
        return
    econ = loadEcon(econ_file_for(space))
    a = acct(econ, space, ctx.author)
    if amount <= 0 or amount > a["bal"]:
        await reply(ctx, content=broke(), ephemeral=True)
        return
    drawn = random.sample(range(1, KENO_RANGE + 1), KENO_DRAWN)
    matched = sorted(set(picks) & set(drawn))
    mult = KENO_PAYTABLE[len(picks)].get(len(matched), 0)
    payout = int(amount * mult)
    bal_before = a["bal"]
    a["bal"] = a["bal"] - amount + payout
    net = payout - amount
    check_bet_badges(a, space.name, amount, bal_before, net)
    save(econ, econ_file_for(space))
    drawn_disp = ", ".join(str(n) for n in sorted(drawn))
    match_note = f"you hit {len(matched)}/{len(picks)}" + (f" ({', '.join(str(m) for m in matched)})" if matched else ". not one")
    await reply(ctx, content=f"🔢 balls: {drawn_disp}\n{match_note}. {'+' if net >= 0 else '-'}{chips(abs(net))}, wallet {chips(a['bal'])}")


@bot.slash_command(name="keno", description="the bingo hall's sad cousin. pick 1-5 numbers from 1-40")
async def keno(ctx, amount: Option(str, "bet (or 'all')"), numbers: Option(str, "your numbers with spaces, like 4 15 22")):
    amount = await parse_slash_amount(ctx, amount)
    if amount is None:
        return
    await do_keno(ctx, amount, numbers)


@bot.command(name="keno")
async def keno_cmd(ctx, amount: Amount, *, numbers: str):
    await do_keno(ctx, amount, numbers)


# ================= BACCARAT =================
# simplified - no card totals, just weighted to roughly match real baccarat
# outcome odds (banker slightly favored, tie is rare)
async def do_baccarat(ctx, amount, choice):
    space = get_space(ctx)
    if is_banned(ctx.author, space):
        await reply(ctx, content="the house banned you. you know what you did", ephemeral=True)
        return
    choice = choice.lower().strip()
    if choice not in ("player", "banker", "tie"):
        await reply(ctx, content="player, banker or tie. that's the whole game", ephemeral=True)
        return
    econ = loadEcon(econ_file_for(space))
    a = acct(econ, space, ctx.author)
    if amount <= 0 or amount > a["bal"]:
        await reply(ctx, content=broke(), ephemeral=True)
        return
    r = random.random()
    outcome = "banker" if r < 0.4586 else ("player" if r < 0.9048 else "tie")
    bal_before = a["bal"]
    net = 0
    if outcome == "tie" and choice == "tie":
        payout = amount * 9  # 8:1 plus stake back
        a["bal"] += payout - amount
        net = payout - amount
        msg = f"🤯 called the tie. 8 to 1, +{chips(net)}. nobody does that"
    elif outcome == "tie":
        msg = f"tie. your {choice} bet pushes, nothing happens"
    elif outcome == choice == "banker":
        won = int(amount * 0.95)  # 5% commission, standard baccarat house rule
        a["bal"] += won
        net = won
        msg = f"banker takes it, so do you. +{chips(won)} after the house skims its 5%"
    elif outcome == choice == "player":
        a["bal"] += amount
        net = amount
        msg = f"player takes it, nice read. +{chips(amount)}"
    else:
        a["bal"] -= amount
        net = -amount
        msg = f"{outcome} wins. wrong side, -{chips(amount)}"
    if net != 0:
        check_bet_badges(a, space.name, amount, bal_before, net)
    save(econ, econ_file_for(space))
    await reply(ctx, content=f"🎴 {msg}. wallet {chips(a['bal'])}")


@bot.slash_command(name="baccarat", description="the James Bond game, minus the tux. player, banker or tie")
async def baccarat(ctx, amount: Option(str, "bet (or 'all')"), choice: Option(str, "pick one", choices=["player", "banker", "tie"])):
    amount = await parse_slash_amount(ctx, amount)
    if amount is None:
        return
    await do_baccarat(ctx, amount, choice)


@bot.command(name="baccarat", aliases=["bacc"])
async def baccarat_cmd(ctx, amount: Amount, choice: str):
    await do_baccarat(ctx, amount, choice)


# ================= ROCK PAPER SCISSORS =================
RPS_BEATS = {"rock": "scissors", "paper": "rock", "scissors": "paper"}


async def do_rps(ctx, amount, choice):
    space = get_space(ctx)
    if is_banned(ctx.author, space):
        await reply(ctx, content="the house banned you. you know what you did", ephemeral=True)
        return
    choice = choice.lower().strip()
    if choice not in RPS_BEATS:
        await reply(ctx, content="rock, paper or scissors. you've played this before", ephemeral=True)
        return
    async with store.locked(econ_file_for(space)):
        econ = loadEcon(econ_file_for(space))
        a = acct(econ, space, ctx.author)
        if amount <= 0 or amount > a["bal"]:
            await reply(ctx, content=broke(), ephemeral=True)
            return
        house = random.choice(list(RPS_BEATS.keys()))
        bal_before = a["bal"]
        if house == choice:
            msg = f"the house threw {house} too. push, try again"
            net = 0
        elif RPS_BEATS[choice] == house:
            won = await take_tax(space, int(amount * RPS_WIN_MULT))
            a["bal"] += won
            msg = f"your {choice} beats {house}. +{chips(won)}"
            net = won
        else:
            a["bal"] -= amount
            msg = f"{house} beats your {choice}. -{chips(amount)}, the house is smug about it"
            net = -amount
        if net != 0:
            check_bet_badges(a, space.name, amount, bal_before, net)
        save(econ, econ_file_for(space))
        bal_after = a["bal"]
    await reply(ctx, content=f"✊ {msg}. wallet {chips(bal_after)}")


@bot.slash_command(name="rps", description="rock paper scissors for money, like a grown adult")
async def rps(ctx, amount: Option(str, "bet (or 'all')"), choice: Option(str, "pick one", choices=["rock", "paper", "scissors"])):
    amount = await parse_slash_amount(ctx, amount)
    if amount is None:
        return
    await do_rps(ctx, amount, choice)


@bot.command(name="rps")
async def rps_cmd(ctx, amount: Amount, choice: str):
    await do_rps(ctx, amount, choice)


# ================= LADDER =================
# pick how many rungs to climb up front (same "call your shot" approach as
# crash instead of a live cash-out button) - each rung has a house-edged
# survive chance, clear every rung for 2x/rung, miss one and lose it all
LADDER_SURVIVE_CHANCE = 0.47  # < 50% so 2x-per-rung still favors the house


async def do_ladder(ctx, amount, rungs):
    space = get_space(ctx)
    if is_banned(ctx.author, space):
        await reply(ctx, content="the house banned you. you know what you did", ephemeral=True)
        return
    if rungs < 1 or rungs > 6:
        await reply(ctx, content="1 to 6 rungs. it's a ladder, not a skyscraper", ephemeral=True)
        return
    econ = loadEcon(econ_file_for(space))
    a = acct(econ, space, ctx.author)
    if amount <= 0 or amount > a["bal"]:
        await reply(ctx, content=broke(), ephemeral=True)
        return
    cleared = 0
    for _ in range(rungs):
        if random.random() < LADDER_SURVIVE_CHANCE:
            cleared += 1
        else:
            break
    bal_before = a["bal"]
    if cleared == rungs:
        payout = amount * (2 ** rungs)
        a["bal"] += payout - amount
        net = payout - amount
        msg = f"🪜 made it up all {rungs} rungs without dying. {2 ** rungs}x, +{chips(net)}"
    else:
        a["bal"] -= amount
        net = -amount
        msg = f"🪜 slipped on rung {cleared + 1} of {rungs} and ate pavement. -{chips(amount)}"
    check_bet_badges(a, space.name, amount, bal_before, net)
    save(econ, econ_file_for(space))
    await reply(ctx, content=f"{msg}. wallet {chips(a['bal'])}")


@bot.slash_command(name="ladder", description="every rung doubles it, one slip and you lose it all")
async def ladder(ctx, amount: Option(str, "bet (or 'all')"), rungs: Option(int, "how high you're going (1-6)", min_value=1, max_value=6)):
    amount = await parse_slash_amount(ctx, amount)
    if amount is None:
        return
    await do_ladder(ctx, amount, rungs)


@bot.command(name="ladder")
async def ladder_cmd(ctx, amount: Amount, rungs: int):
    await do_ladder(ctx, amount, rungs)


# ================= LOTTERY =================
# daily drawing per server - ticket purchases pool into a pot, one ticket is
# drawn at random (weighted by how many you bought) and takes the whole pot.
# runs on the same kind of hourly-check background loop as the weekly
# tournament above.
LOTTERY_TICKET_PRICE = 100
LOTTERY_PERIOD = 86400  # 24h


async def do_lottery_status(ctx):
    if not need_guild(ctx):
        await reply(ctx, content="that only works in the server, you need someone to do it to", ephemeral=True)
        return
    g = get_guild_cfg(loadCfg(), ctx.guild)
    lot = g["lottery"]
    total_tickets = sum(lot["tickets"].values())
    yours = lot["tickets"].get(str(ctx.author.id), 0)
    left = LOTTERY_PERIOD - (time.time() - lot["period_start"])
    h = max(0, int(left / 3600))
    await reply(ctx, content=(
        f"🎟️ the pot: {chips(lot['pot'])}\n"
        f"{total_tickets} tickets in the drum, {yours} of them yours\n"
        f"{chips(LOTTERY_TICKET_PRICE)} a ticket, `/buyticket <count>`\n"
        f"drawing in about {h}h. a tax on people who can't do math"
    ))


@bot.slash_command(name="lottery", description="how big the lottery pot is and how screwed your odds are")
async def lottery(ctx):
    await do_lottery_status(ctx)


@bot.command(name="lottery")
async def lottery_cmd(ctx):
    await do_lottery_status(ctx)


async def do_buyticket(ctx, count):
    if not need_guild(ctx):
        await reply(ctx, content="that only works in the server, you need someone to do it to", ephemeral=True)
        return
    if is_banned(ctx.author, ctx.guild):
        await reply(ctx, content="the house banned you. you know what you did", ephemeral=True)
        return
    if count < 1:
        await reply(ctx, content="zero tickets? bold strategy", ephemeral=True)
        return
    cost = count * LOTTERY_TICKET_PRICE
    econ = loadEcon()
    a = acct(econ, ctx.guild, ctx.author)
    if cost > a["bal"]:
        await reply(ctx, content=f"{count} tickets is {chips(cost)}. you're short. that's how they get you", ephemeral=True)
        return
    a["bal"] -= cost
    save(econ)
    all_cfg = loadCfg()
    g = get_guild_cfg(all_cfg, ctx.guild)
    lot = g["lottery"]
    lot["pot"] += cost
    uid = str(ctx.author.id)
    lot["tickets"][uid] = lot["tickets"].get(uid, 0) + count
    saveCfg(all_cfg)
    log_event(ctx.guild.name, f"{ctx.author.display_name} bought {count} lottery ticket{'s' if count != 1 else ''}")
    await reply(ctx, content=f"🎟️ {count} ticket{'s' if count != 1 else ''} in the drum for {chips(cost)}. pot's at {chips(lot['pot'])}. wallet {chips(a['bal'])}")


@bot.slash_command(name="buyticket", description="buy lottery tickets. more tickets, slightly less terrible odds")
async def buyticket(ctx, count: Option(int, "how many", min_value=1)):
    await do_buyticket(ctx, count)


@bot.command(name="buyticket", aliases=["ticket"])
async def buyticket_cmd(ctx, count: int):
    await do_buyticket(ctx, count)


@tasks.loop(hours=1)
async def lottery_draw_loop():
    all_cfg = loadCfg()
    changed = False
    for gid, g in list(all_cfg.items()):
        if gid == PERSONAL_SPACE.id:
            continue  # no guild-wide lottery for the personal/DM space
        lot = g.setdefault("lottery", {"pot": 0, "tickets": {}, "period_start": time.time()})
        if time.time() - lot.get("period_start", time.time()) < LOTTERY_PERIOD:
            continue
        guild = bot.get_guild(int(gid))
        tickets = lot.get("tickets", {})
        if guild and tickets and lot.get("pot", 0) > 0:
            pool = []
            for uid, n in tickets.items():
                pool.extend([uid] * n)
            winner_id = random.choice(pool)
            member = guild.get_member(int(winner_id))
            if member:
                econ = loadEcon()
                a = acct(econ, guild, member)
                a["bal"] += lot["pot"]
                save(econ)
                log_event(guild.name, f"{member.display_name} won the {chips(lot['pot'])} lottery with {tickets[winner_id]} ticket{'s' if tickets[winner_id] != 1 else ''}")
                channel_id = g.get("announce_channel")
                if channel_id:
                    channel = guild.get_channel(channel_id)
                    if channel:
                        try:
                            await channel.send(f"🎟️ **the lottery's been drawn.** {member.mention} just took home {chips(lot['pot'])}. everyone else, thanks for funding it")
                        except discord.Forbidden:
                            pass
        g["lottery"] = {"pot": 0, "tickets": {}, "period_start": time.time()}
        changed = True
    if changed:
        saveCfg(all_cfg)


@lottery_draw_loop.before_loop
async def before_lottery_draw_loop():
    await bot.wait_until_ready()


# ================= CASINO MANAGER STUFF =================
class ManagerPicker(discord.ui.View):
    """dropdown menu so the owner doesn't have to type an id or role name,
    just pick from the list - or hit the button to spin up a dedicated
    'Casino Staff' role from scratch"""

    def __init__(self, author):
        super().__init__(timeout=60)
        self.author = author

    async def interaction_check(self, i):
        if i.user.id != self.author.id:
            await i.response.send_message("not your menu, hands off", ephemeral=True)
            return False
        return True

    @discord.ui.select(select_type=discord.ComponentType.user_select, placeholder="pick someone to run the floor")
    async def pick_user(self, select, interaction):
        all_cfg = loadCfg()
        g = get_guild_cfg(all_cfg, interaction.guild)
        picked = select.values[0]
        if picked.id not in g["managers"]:
            g["managers"].append(picked.id)
        saveCfg(all_cfg)
        log_event(interaction.guild.name, f"{picked.display_name} got promoted to pit boss")
        await interaction.response.edit_message(content=f"{picked.mention} is a pit boss now. god help us", view=None)

    @discord.ui.select(select_type=discord.ComponentType.role_select, placeholder="or give it to a whole role")
    async def pick_role(self, select, interaction):
        all_cfg = loadCfg()
        g = get_guild_cfg(all_cfg, interaction.guild)
        picked = select.values[0]
        g["manager_role"] = picked.id
        saveCfg(all_cfg)
        log_event(interaction.guild.name, f"everyone with '{picked.name}' is a pit boss now")
        await interaction.response.edit_message(content=f"everyone with {picked.mention} runs the floor now", view=None)

    @discord.ui.button(label="Create 'Casino Staff' Role", style=discord.ButtonStyle.success)
    async def create_role(self, b, interaction):
        existing = discord.utils.get(interaction.guild.roles, name="Casino Staff")
        try:
            role = existing or await interaction.guild.create_role(
                name="Casino Staff", color=discord.Color.gold(), reason="casino bot setup"
            )
        except discord.Forbidden:
            await interaction.response.send_message("I can't make roles. give me Manage Roles and try again", ephemeral=True)
            return
        all_cfg = loadCfg()
        g = get_guild_cfg(all_cfg, interaction.guild)
        g["manager_role"] = role.id
        saveCfg(all_cfg)
        log_event(interaction.guild.name, f"'Casino Staff' role {'reused' if existing else 'created'} and set as the manager role")
        await interaction.response.edit_message(
            content=f"{'found' if existing else 'made'} {role.mention}. hand it to whoever you trust with the money",
            view=None,
        )


@bot.slash_command(name="setmanager", description="owner: pick who runs the floor")
async def setmanager(ctx):
    if not need_guild(ctx):
        await reply(ctx, content="that only works in the server", ephemeral=True)
        return
    if not is_owner(ctx.author, ctx.guild):
        await reply(ctx, content="only the owner hands out the keys", ephemeral=True)
        return
    await ctx.respond("who's running the floor? pick a person, a role, or let me make a Casino Staff role:", view=ManagerPicker(ctx.author))


@bot.command(name="setmanager")
async def setmanager_cmd(ctx):
    if not need_guild(ctx):
        await reply(ctx, content="that only works in the server", ephemeral=True)
        return
    if not is_owner(ctx.author, ctx.guild):
        await reply(ctx, content="only the owner hands out the keys", ephemeral=True)
        return
    await ctx.send("who's running the floor? pick a person, a role, or let me make a Casino Staff role:", view=ManagerPicker(ctx.author))


async def do_testmode(ctx):
    if not need_guild(ctx):
        await reply(ctx, content="that only works in the server, you need someone to do it to", ephemeral=True)
        return
    if not is_owner(ctx.author, ctx.guild):
        await reply(ctx, content="testmode is the owner's toy", ephemeral=True)
        return
    async with store.locked(cfgschema.CFG_FILE):
        all_cfg = loadCfg()
        gcfg = get_guild_cfg(all_cfg, ctx.guild)
        gcfg["testmode"] = not gcfg.get("testmode", False)
        saveCfg(all_cfg)
        new_state = gcfg["testmode"]
    state = "ON" if new_state else "off"
    log_event(ctx.guild.name, f"{ctx.author.display_name} turned testmode {state}. the owner's own bets always win while it's on, everyone else plays fair")
    await reply(ctx, content=f"testmode **{state}**. while it's on your own coinflip, dice, slots, roulette and war bets always win so you can check payouts. everyone else still gets fleeced fair and square.")


@bot.command(name="testmode")
async def testmode_cmd(ctx):
    await do_testmode(ctx)


async def do_setprefix(ctx, prefix):
    if not need_guild(ctx):
        await reply(ctx, content="that only works in the server", ephemeral=True)
        return
    if not is_manager(ctx.author, ctx.guild):
        await reply(ctx, content="pit bosses only", ephemeral=True)
        return
    await reply(ctx, content=f"there's no prefix to change anymore. typed commands start with an @ now, like `{typed_prefix(ctx.guild)}work`, "
                             f"and every command is a slash command too", ephemeral=True)


@bot.slash_command(name="setprefix", description="staff: typed commands use @Gambly now")
async def setprefix(ctx, prefix: Option(str, "like ! ? or .")):
    await do_setprefix(ctx, prefix)


@bot.command(name="setprefix")
async def setprefix_cmd(ctx, prefix: str):
    await do_setprefix(ctx, prefix)


async def do_addchips(ctx, user, amount):
    if not need_guild(ctx):
        await reply(ctx, content="that only works in the server", ephemeral=True)
        return
    if not is_manager(ctx.author, ctx.guild):
        await reply(ctx, content="pit bosses only", ephemeral=True)
        return
    async with store.locked(econ_file):
        econ = loadEcon()
        a = acct(econ, ctx.guild, user)
        a["bal"] += amount
        save(econ)
        new_bal = a["bal"]
    log_event(ctx.guild.name, f"{ctx.author.display_name} gave {user.display_name} {chips(amount)}")
    await reply(ctx, content=f"printed {chips(amount)} for {user.mention}. wallet's at {chips(new_bal)}")


@bot.slash_command(name="addchips", description="staff: print chips for someone")
async def addchips(ctx, user: Option(discord.Member, "who"), amount: Option(int, "how much", min_value=1)):
    await do_addchips(ctx, user, amount)


@bot.command(name="addchips")
async def addchips_cmd(ctx, user: discord.Member, amount: Amount):
    await do_addchips(ctx, user, amount)


async def do_removechips(ctx, user, amount):
    if not need_guild(ctx):
        await reply(ctx, content="that only works in the server", ephemeral=True)
        return
    if not is_manager(ctx.author, ctx.guild):
        await reply(ctx, content="pit bosses only", ephemeral=True)
        return
    async with store.locked(econ_file):
        econ = loadEcon()
        a = acct(econ, ctx.guild, user)
        a["bal"] = max(0, a["bal"] - amount)
        save(econ)
        new_bal = a["bal"]
    log_event(ctx.guild.name, f"{ctx.author.display_name} took {chips(amount)} from {user.display_name}")
    await reply(ctx, content=f"the house took {chips(amount)} off {user.mention}. wallet's at {chips(new_bal)}")


@bot.slash_command(name="removechips", description="staff: take chips off someone")
async def removechips(ctx, user: Option(discord.Member, "who"), amount: Option(int, "how much", min_value=1)):
    await do_removechips(ctx, user, amount)


@bot.command(name="removechips")
async def removechips_cmd(ctx, user: discord.Member, amount: Amount):
    await do_removechips(ctx, user, amount)


async def do_ban(ctx, user, banned):
    if not need_guild(ctx):
        await reply(ctx, content="that only works in the server", ephemeral=True)
        return
    if not is_manager(ctx.author, ctx.guild):
        await reply(ctx, content="pit bosses only", ephemeral=True)
        return
    all_cfg = loadCfg()
    g = get_guild_cfg(all_cfg, ctx.guild)
    if banned:
        if user.id not in g["banned"]:
            g["banned"].append(user.id)
        msg = f"🚫 {user.mention} is 86'd from the tables"
    else:
        if user.id in g["banned"]:
            g["banned"].remove(user.id)
        msg = f"{user.mention} is allowed back in. don't make us regret it"
    saveCfg(all_cfg)
    log_event(ctx.guild.name, f"{ctx.author.display_name} {'banned' if banned else 'unbanned'} {user.display_name} from gambling")
    await reply(ctx, content=msg)


@bot.slash_command(name="banuser", description="staff: 86 someone from the games")
async def banuser(ctx, user: Option(discord.Member, "who")):
    await do_ban(ctx, user, True)


@bot.command(name="banuser")
async def banuser_cmd(ctx, user: discord.Member):
    await do_ban(ctx, user, True)


@bot.slash_command(name="unbanuser", description="staff: let someone back in")
async def unbanuser(ctx, user: Option(discord.Member, "who")):
    await do_ban(ctx, user, False)


@bot.command(name="unbanuser")
async def unbanuser_cmd(ctx, user: discord.Member):
    await do_ban(ctx, user, False)


async def do_reset(ctx, target):
    if not need_guild(ctx):
        await reply(ctx, content="that only works in the server", ephemeral=True)
        return
    if not is_manager(ctx.author, ctx.guild):
        await reply(ctx, content="pit bosses only", ephemeral=True)
        return
    econ = loadEcon()
    g = ensure_guild(econ, ctx.guild)
    g["users"][str(target.id)] = new_acct(target.display_name)
    save(econ)
    log_event(ctx.guild.name, f"{ctx.author.display_name} reset {target.display_name}'s account")
    await reply(ctx, content=f"wiped {target.mention} back to {chips(starting_bal)} and a dream")


class ResetAllConfirm(discord.ui.View):
    """Confirm gate for !reset @everyone / /reset everyone:True - this is
    the single most destructive command in the whole bot (every account in
    the server wiped, no undo) so it gets its own explicit are-you-sure on
    top of the manager-only check, same idea as AllInConfirm but scaled up
    to the whole server instead of one bet."""
    def __init__(self, author, guild, count):
        super().__init__(timeout=30)
        self.author = author
        self.guild = guild
        self.count = count

    async def interaction_check(self, i):
        if i.user.id != self.author.id:
            await i.response.send_message("not your button. seriously, don't touch this one", ephemeral=True)
            return False
        return True

    async def on_timeout(self):
        for c in self.children:
            c.disabled = True
        if self.message:
            with contextlib.suppress(discord.HTTPException):
                await self.message.edit(content="you hesitated. nothing got wiped.", view=self)

    @discord.ui.button(label="Nuke it", style=discord.ButtonStyle.danger)
    async def confirm(self, b, i):
        async with store.locked(econ_file_for(self.guild)):
            econ = loadEcon(econ_file_for(self.guild))
            g = ensure_guild(econ, self.guild)
            for uid, u in g.get("users", {}).items():
                g["users"][uid] = new_acct(u.get("name", "player"))
            save(econ, econ_file_for(self.guild))
        for c in self.children:
            c.disabled = True
        log_event(self.guild.name, f"{self.author.display_name} reset EVERYONE's account ({self.count} players)")
        await i.response.edit_message(content=f"☢️ done. all {self.count} accounts are back to {chips(starting_bal)}. economy's a blank slate.", view=self)

    @discord.ui.button(label="Cancel", style=discord.ButtonStyle.secondary)
    async def cancel(self, b, i):
        for c in self.children:
            c.disabled = True
        await i.response.edit_message(content="called it off. nothing got wiped.", view=self)


async def do_reset_all(ctx):
    if not need_guild(ctx):
        await reply(ctx, content="that only works in the server", ephemeral=True)
        return
    import perms
    if perms.tier_of(ctx.author) < 9:
        await reply(ctx, content="only the owner gets the nuke codes", ephemeral=True)
        return
    if not is_manager(ctx.author, ctx.guild):
        await reply(ctx, content="pit bosses only", ephemeral=True)
        return
    econ = loadEcon()
    g = ensure_guild(econ, ctx.guild)
    count = len(g.get("users", {}))
    if count == 0:
        await reply(ctx, content="there's nobody to wipe. nobody's played yet", ephemeral=True)
        return
    view = ResetAllConfirm(ctx.author, ctx.guild, count)
    await reply(
        ctx,
        content=(f"☢️ this wipes **every account in the server** ({count} players) back to "
                 f"{chips(starting_bal)}. stash, streaks, rebirths, all of it. no undo. you sure?"),
        view=view,
    )


@bot.slash_command(name="reset", description="staff: wipe someone's account (or everyone's)")
async def reset(ctx, user: Option(discord.Member, "who", required=False) = None,
                 everyone: Option(bool, "wipe EVERYONE instead, ignores user", required=False) = False):
    if everyone:
        await do_reset_all(ctx)
        return
    await do_reset(ctx, user or ctx.author)


@bot.command(name="reset")
async def reset_cmd(ctx, user: str = None):
    if user is None:
        await do_reset(ctx, ctx.author)
        return
    everyone_mention = ctx.guild.default_role.mention if ctx.guild else None  # "@everyone"
    if user in ("@everyone", "everyone") or (everyone_mention and user == everyone_mention):
        await do_reset_all(ctx)
        return
    try:
        member = await commands.MemberConverter().convert(ctx, user)
    except commands.MemberNotFound:
        await reply(ctx, content=f"nobody here goes by `{user}`", ephemeral=True)
        return
    await do_reset(ctx, member)


async def do_setbalance(ctx, target, wallet, bank):
    """Manager tool for correcting a specific number without touching the
    rest of the account (inventory, streaks, rebirth, etc) - unlike !reset,
    which wipes the whole profile back to a fresh account. Built for fixing
    balances after an exploit/bug rather than for routine moderation."""
    if not need_guild(ctx):
        await reply(ctx, content="that only works in the server", ephemeral=True)
        return
    if not is_manager(ctx.author, ctx.guild):
        await reply(ctx, content="pit bosses only", ephemeral=True)
        return
    async with store.locked(econ_file_for(ctx.guild)):
        econ = loadEcon(econ_file_for(ctx.guild))
        a = acct(econ, ctx.guild, target)
        before_bal, before_bank = a["bal"], a.get("bank", 0)
        if wallet is not None:
            a["bal"] = wallet
        if bank is not None:
            a["bank"] = bank
        save(econ, econ_file_for(ctx.guild))
    log_event(ctx.guild.name,
              f"{ctx.author.display_name} set {target.display_name}'s balance: "
              f"wallet {before_bal}->{a['bal']}, bank {before_bank}->{a['bank']}")
    await reply(ctx, content=f"{target.mention}'s books now say {chips(a['bal'])} wallet, {chips(a['bank'])} bank")


@bot.slash_command(name="setbalance", description="staff: cook someone's books")
async def setbalance(ctx, user: Option(discord.Member, "who"),
                      wallet: Option(int, "new wallet amount", required=False, min_value=0) = None,
                      bank: Option(int, "new bank amount", required=False, min_value=0) = None):
    if wallet is None and bank is None:
        await reply(ctx, content="set what? give me a wallet or bank number", ephemeral=True)
        return
    await do_setbalance(ctx, user, wallet, bank)


@bot.command(name="setbalance", aliases=["setbal"])
async def setbalance_cmd(ctx, user: discord.Member, field: str, amount: Amount):
    field = field.lower()
    if field in ("wallet", "bal", "balance"):
        await do_setbalance(ctx, user, amount, None)
    elif field == "bank":
        await do_setbalance(ctx, user, None, amount)
    else:
        await reply(ctx, content="`wallet` or `bank`. like `/casino setbalance`", ephemeral=True)


async def do_setannounce(ctx, channel):
    if not need_guild(ctx):
        await reply(ctx, content="that only works in the server", ephemeral=True)
        return
    if not is_manager(ctx.author, ctx.guild):
        await reply(ctx, content="pit bosses only", ephemeral=True)
        return
    all_cfg = loadCfg()
    g = get_guild_cfg(all_cfg, ctx.guild)
    g["announce_channel"] = channel.id
    saveCfg(all_cfg)
    await reply(ctx, content=f"weekly results and lottery draws go in {channel.mention} now")


@bot.slash_command(name="setannounce", description="staff: where weekly results and lottery draws get posted")
async def setannounce(ctx, channel: Option(discord.TextChannel, "channel")):
    await do_setannounce(ctx, channel)


@bot.command(name="setannounce")
async def setannounce_cmd(ctx, channel: discord.TextChannel):
    await do_setannounce(ctx, channel)


# ================= STATS =================
async def do_stats(ctx, who):
    space = get_space(ctx)
    econ = loadEcon(econ_file_for(space))
    a = acct(econ, space, who)
    save(econ, econ_file_for(space))
    g = get_guild_cfg(loadCfg(), space)
    plays_this_week = g.get("week", {}).get("activity", {}).get(str(who.id), 0)
    desc = (
        f"wallet: {chips(a['bal'])}\n"
        f"bank: {chips(a.get('bank', 0))}\n"
        f"/daily streak: {a.get('daily_streak', 0)} days\n"
        f"win streak: {a.get('win_streak', 0)}\n"
        f"badges: {len(a.get('badges', []))}\n"
        f"bets this week: {plays_this_week}" + (" (seek help)" if plays_this_week >= 200 else "")
    )
    await reply(ctx, embed=discord.Embed(title=f"📊 {who.display_name}'s rap sheet", description=desc, color=discord.Color.blurple()))


@bot.slash_command(name="stats", description="someone's gambling rap sheet")
async def stats(ctx, user: Option(discord.Member, "who", required=False) = None):
    await do_stats(ctx, user or ctx.author)


@bot.command(name="stats")
async def stats_cmd(ctx, user: discord.Member = None):
    await do_stats(ctx, user or ctx.author)


# ================= ERROR HANDLING =================
# Everything here is written for the PERSON who triggered it, not whoever's
# reading the console - no "check console", no raw exception text, no
# python-speak. The real exception/traceback still gets printed server-side
# for whoever's watching the logs; the user just never sees any of that.
@bot.event
async def on_application_command_error(ctx, error):
    if isinstance(error, commands.MissingPermissions):
        await ctx.respond("admins only. nice try though", ephemeral=True)
        return
    if isinstance(error, GameChannelLocked) or type(error).__name__ == "Denied":
        return  # already told them which channel to use - nothing more to say
    if isinstance(error, commands.CommandOnCooldown):
        await ctx.respond(f"easy, tiger. {round(error.retry_after)}s", ephemeral=True)
        return
    if isinstance(error, commands.NoPrivateMessage):
        await ctx.respond("that only works in the server", ephemeral=True)
        return
    # print(error) alone only shows the one-line summary ("Command raised an
    # exception: TypeError: ...") - not WHERE it happened. Full traceback so
    # the actual bug is findable from the console instead of guessing.
    traceback.print_exception(type(error), error, error.__traceback__)
    try:
        await ctx.respond("I broke. not your fault, probably. try again in a sec and yell at staff if it keeps happening", ephemeral=True)
    except discord.InteractionResponded:
        pass


@bot.event
async def on_command_error(ctx, error):
    if isinstance(error, commands.MissingPermissions):
        await ctx.send("admins only. nice try though")
        return
    if isinstance(error, GameChannelLocked) or type(error).__name__ == "Denied":
        return  # already told them which channel to use - nothing more to say
    if isinstance(error, commands.CommandNotFound):
        await ctx.send(f"that's not a command. `{typed_prefix(ctx.guild)}help` or `/help` has the real ones")
        return
    if isinstance(error, commands.CommandOnCooldown):
        await ctx.send(f"easy, tiger. {round(error.retry_after)}s")
        return
    if isinstance(error, commands.NoPrivateMessage):
        await ctx.send("that only works in the server")
        return
    if isinstance(error, commands.MemberNotFound):
        await ctx.send(f"nobody here goes by `{error.argument}`. @ them instead")
        return
    if isinstance(error, commands.MissingRequiredArgument):
        await ctx.send(f"you left something out. `{typed_prefix(ctx.guild)}help {ctx.command}` shows how it goes")
        return
    if isinstance(error, commands.BadArgument):
        if str(error) and not str(error).startswith(("Converting", "Member", "Channel", "Role")):
            await ctx.send(str(error))
            return
        await ctx.send(f"that's not what it wants. `{typed_prefix(ctx.guild)}help {ctx.command}` shows the format")
        return
    traceback.print_exception(type(error), error, error.__traceback__)
    await ctx.send("I broke. not your fault, probably. try again in a sec and yell at staff if it keeps happening")


bot.casino.__dict__.update(
    do_addchips=do_addchips, do_removechips=do_removechips, do_setbalance=do_setbalance, do_forgive=do_forgive,
    do_ban=do_ban, do_reset=do_reset, do_reset_all=do_reset_all, do_setannounce=do_setannounce,
    do_setprefix=do_setprefix, do_testmode=do_testmode, ManagerPicker=ManagerPicker)
from cogs.staff import strip_moved
SHORT = {
    "achievements": ["ach"], "add-to-ticket": ["addticket", "ta"], "addchips": ["ac", "addc"], "allin": ["ai"],
    "balloon": ["bln"], "banuser": ["bu"], "bingo": ["bg"], "bounties": ["bts"], "bounty": ["bty"],
    "buybusiness": ["bb", "buybiz"], "buyticket": ["bt"], "buyupgrade": ["bup", "buyup"], "clearwarns": ["cw"],
    "close-ticket": ["close", "ct"], "coinflip": ["flip"], "collect": ["coll"], "crime": ["cr"], "daily": ["d"],
    "debtors": ["debt"], "deletemydata": ["deldata"], "forgive": ["fg"], "giveaway": ["gw"], "help": ["h", "commands"],
    "hilo": ["hl"], "horserace": ["hr"], "invest": ["iv"], "jackpot": ["jp"], "ladder": ["lad"], "level": ["lvl"],
    "levels": ["lvls"], "lottery": ["lotto"], "monthly": ["mo"], "plinko": ["pl"], "purge": ["clear", "prune"],
    "quests": ["q"], "rebirth": ["rb"], "removechips": ["rc", "remc"], "repay": ["rp"], "rocket": ["rkt"],
    "scratch": ["sc"], "setannounce": ["setann"], "setmanager": ["setmgr"], "setprefix": ["prefix"],
    "shop": ["store"], "sicbo": ["sb"], "slowmode": ["sm"], "stats": ["st"], "testmode": ["tm"],
    "ticket-panel": ["tpanel"], "trivia": ["triv"], "unbanuser": ["ubu"], "unmute": ["um"], "upgrades": ["upg", "ups"],
    "warnings": ["warns", "ws"], "weekly": ["wk"], "work": ["w"], "inventory": ["items"], "leaderboard": ["top"],
}


def add_short_names():
    for name, extra in SHORT.items():
        c = bot.get_command(name)
        if c is None:
            continue
        new = [a for a in extra if a not in bot.all_commands]
        if not new:
            continue
        bot.remove_command(c.name)
        c.aliases = list(c.aliases) + new
        bot.add_command(c)


strip_moved(bot)
scope_commands()
add_short_names()


if __name__ == "__main__":
    # ---- graceful shutdown: update the status embed(s) before disconnecting ----
    # bot.run() (what used to be here) handles SIGINT/SIGTERM internally but
    # gives us no hook to run anything before it tears the connection down -
    # so we run our own asyncio loop and register the signal handlers
    # ourselves, which lets us call BotStatus.mark_stopped() (edits every
    # enabled guild's status message to a red "Stopped" state) right before
    # bot.close(). Otherwise the last "Online" post just sits there looking
    # fine while the bot is actually down.
    _STOP_REASON_FILE = Path(__file__).parent / "stop_reason.txt"

    def _resolve_stop_reason():
        """Two ways to supply a reason, since a systemd stop has no console
        to prompt on:
          1. drop one in stop_reason.txt right before stopping, e.g.
             echo "deploying update" > stop_reason.txt && sudo systemctl stop gambly-bot
             (deleted after being read so it can't go stale and get reused
             by a later, unrelated stop)
          2. if this actually IS an interactive terminal (running
             `python bot.py` directly rather than as a service), just type
             one at the prompt when asked
        Falls back to a generic reason if neither is available.
        """
        if _STOP_REASON_FILE.exists():
            reason = _STOP_REASON_FILE.read_text().strip()
            try:
                _STOP_REASON_FILE.unlink()
            except OSError:
                pass
            if reason:
                return reason
        if sys.stdin.isatty():
            try:
                typed = input("reason for stopping (blank for none): ").strip()
                if typed:
                    return typed
            except (EOFError, KeyboardInterrupt):
                pass
        return "no reason given"

    async def _graceful_shutdown():
        # the reason-resolving I/O (reading a file, or blocking on input())
        # runs on a worker thread so it never freezes the event loop while
        # the bot's still otherwise connected and waiting to hear back.
        reason = await asyncio.to_thread(_resolve_stop_reason)
        print(f"[shutdown] stopping - {reason}")
        status_cog = bot.get_cog("BotStatus")
        if status_cog:
            try:
                await status_cog.mark_stopped(reason)
            except Exception as e:
                print(f"[shutdown] couldn't update the status embed(s): {e}")
        await bot.close()

    async def main():
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, lambda: loop.create_task(_graceful_shutdown()))
            except NotImplementedError:
                pass  # e.g. Windows - add_signal_handler isn't supported there; SIGINT still raises KeyboardInterrupt below
        async with bot:
            await bot.start(TOKEN)

    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
    except discord.PrivilegedIntentsRequired:
        if INTENT_LEVEL <= 0:
            raise
        print(f"[intents] discord refused intent level {INTENT_LEVEL}, restarting with {INTENT_LEVEL - 1}")
        os.environ["GAMBLY_INTENTS"] = str(INTENT_LEVEL - 1)
        os.execv(sys.executable, [sys.executable] + sys.argv)