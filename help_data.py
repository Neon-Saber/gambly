HELP_TEXT = (
    "**money**\n"
    "`balance [user]` · `daily` (come back every day, up to +45%) · `work` · `crime` (better pay, worse odds) · `beg` · "
    "`stats [user]` · `profile [user]` · `achievements` · `hide` (hides your bank from snoops)\n\n"
    "**bank & loans**\n"
    "`deposit <amt>` / `withdraw <amt>` - nobody can rob the bank, and it pays a little interest\n"
    "`loan <amt>` (20% vig, 24h) · `repay <amt>` · `invest <amt> <days>` - miss the deadline and the shark empties "
    "your wallet and bank, then the rest grows 5% a day\n\n"
    "**free chips**\n"
    "`/claim weekly` · `/claim monthly` · `/claim spin` (free daily spin) · `quests` (3 a day) · `trivia` · "
    "`/gather fish|mine|hunt` (every 10 min, sells on the spot) · `/gather collection`\n\n"
    "**side hustles**\n"
    "`/hustle deliver` · `/hustle rideshare` · `/hustle repo` · `/hustle scrap` · `/hustle oddjob` · `/hustle stream` - "
    "real-life gigs, each on its own timer. `/hustle flip` buys a junk car and sells it to someone dumber. "
    "`/hustle streetrace <amt>` bets on a race (the cops hear it). `/hustle contracts` gets you shady jobs from the fixer: "
    "big money, but every job adds ⭐ wanted heat, and if you fail with heat on you, you get busted, pay bail and sit in county. "
    "`/hustle bribe` makes the heat go away, for a price. rep from contracts unlocks bigger jobs. `/hustle status` shows it all\n\n"
    "**stocks**\n"
    "`/stocks market` · `/stocks buy` · `/stocks sell` · `/stocks portfolio` - fake companies, prices move every 15 minutes, "
    "2% broker fee each way. buy low, sell high, cry often\n\n"
    "**real life**\n"
    "your wallet can go negative now. fines, bail, bills and bad luck can put you **in the red**: no betting til you're back above 0, "
    "a 3% overdraft fee a day, and your bank covers the hole automatically if it can.\n"
    "`/life bills` - rent, phone, power, insurance, your **credit score** (300-850) and what you owe. bills autopay daily · "
    "`/life move` - your mom's couch is free, a penthouse is 2,600 a day. nicer places need better credit and boost everything you earn · "
    "`/life insurance` - halves car, health and home disasters. while you work and hustle, life happens: flat tires, dentist bills, "
    "IRS letters, the occasional tax refund\n"
    "`/iou lend @user <amt>` · `/iou borrow @user <amt>` - real loans between people, with interest and a deadline (1-7 days). "
    "`/iou pay` · `/iou list` · `/iou forgive`. miss the deadline and it's +10%, your credit tanks, and everything you earn goes "
    "to them til it's paid\n\n"
    "**your data**\n"
    "`deletemydata` wipes your game account and level for good, no staff needed. warnings, mod records and whatever you owe the shark stay\n\n"
    "**classic games**\n"
    "`coinflip <amt> <heads/tails>` · `slots <amt>` · `jackpot` · `dice <amt> <1-6>` · `roulette <amt> <red/black/green/0-36>` · "
    "`allin <red/black/green>` · `blackjack <amt>` · `war <amt>` · `hilo <amt>` · `crash <amt> <x>` · `mines <amt> [mines]` · "
    "`plinko <amt>` · `horserace <amt> <horse>` · `scratch` · `wheel <amt>` · `keno <amt> <numbers>` · "
    "`baccarat <amt> <player/banker/tie>` · `rps <amt> <pick>` · `ladder <amt> <1-6>`\n\n"
    "**/play games** (or `@Gambly <game>`)\n"
    "cups · dragontiger · sicbo · sevens · revolver · chests · diceduel · cardguess · target · craps · threecard · "
    "bingo · towers · balloon · videopoker · rocket · penalty · doors - `/games` shows what each one pays\n"
    "amounts take `250`, `15k`, `1.5m` or `all`. most games have their own table, the bot will tell you where\n\n"
    "**multiplayer** (main server only)\n"
    "`duel <user> <amt>` · `/play tictactoe` · `/play connect4` · `/play heist` · `lottery` · `buyticket <n>`\n\n"
    "**shop** (Sal's Pawn & Pharmacy)\n"
    "`shop` · `buy <item>` · `use <item>` · `pawn <item>` (Sal gives you half) · `inventory` · `craft vault` (3 rottweilers make a panic room)\n\n"
    "**business & upgrades**\n"
    "`business` · `buybusiness <tier>` · `collect` - your business makes money every hour, even while you sleep\n"
    "`upgrades` · `buyupgrade <name>` - perks you keep for life\n\n"
    "**rebirth**\n"
    "`rebirth` - once you're rich enough, burn it all down for a permanent earnings and luck boost (7 max). badges stay\n\n"
    "**vices & life**\n"
    "`/vice shop` · `/vice buy <item>` · `/vice use <item>` · `/vice status` · `/vice rehab` - fake booze, smokes "
    "and pills that juice your stats for a while. every one builds a habit, and quitting cold means withdrawal. booze "
    "wrecks your liver, smoking wrecks your lungs, and too much too fast lands you in the hospital. doing crime hammered "
    "can kill you, and grinding nonstop burns you out. rehab cuts your habits in half and patches you up. "
    "dead players sit out 30m unless someone uses `revive <user>`. and every so often, a midlife crisis hits. "
    "the more hooked you are the less each hit does, mushrooms can go bad, gear (steroids) hits your heart and your head hard, the back counter has junk with no habit attached (lottery tickets, mystery boxes, burner phones), buying pills, powder, gear or weed can get you busted, "
    "and a `/vice buy patch` is how you quit nicotine without the shakes. let your liver or lungs hit zero and they give out, "
    "and going way too hard on a wrecked body can stop your heart\n\n"
    "**gangs**\n"
    "`/gang create <name> <tag>` (25,000 chips) · `/gang invite @user` · `/gang leave` · `/gang kick @user` · `/gang promote @user` · "
    "`/gang demote @user` · `/gang deposit <amt>` · `/gang withdraw <amt>` · `/gang job` · `/gang war <gang>` · `/gang info [gang]` · `/gang list` - "
    "run a crew of up to 12. jobs every 4h fill the shared stash (bigger crew, bigger score, but they can go bad). "
    "the leader can start a turf war every 6h. winners take 10% of the losing stash and a piece of turf, and every piece "
    "of turf is +1% earnings for everyone in the gang (up to +10%). officers recruit, kick, call jobs and touch the stash\n\n"
    "**head & heart**\n"
    "`/mind status` · `/mind therapy` · `/mind rest` · `/mind meds` · `/mind talk @user` - you've got a stress meter now. "
    "losing streaks, big losses, debt, late IOUs, withdrawal and breakups push it up. stay stressed and you get anxious "
    "(longer cooldowns), stay overwhelmed long enough and a depressive episode hits (you earn less for a couple of days). "
    "therapy, rest, meds, talking to people and a good relationship all bring it down\n"
    "`/date ask @user` · `/date night [cheap|nice|fancy]` · `/date gift <amt>` · `/date breakup` · `/marry propose <ring>` · "
    "`/marry divorce` · `/partner [user]` - a partner makes stress fade faster, marriage adds +5% earnings, "
    "the spark fades unless you go out, and divorce lawyers bill you both\n\n"
    "**social** (main server only)\n"
    "`give <user> <amt>` · `rob <user>` · `bounty <user> <amt>` · `bounties` · `leaderboard` · `debtors`\n\n"
    "**levels**\n"
    "`rank [user]` · `levels` - talk in chat to level up. rank roles show up on their own\n\n"
    "**tickets & reports**\n"
    "open a ticket from the ticket panel · `close-ticket` inside it · `report <member> <reason>` or right click a "
    "message → Apps → Report Message\n\n"
    "**roles**\n"
    "grab colors, pings and pronouns from the buttons in the roles channel\n\n"
    "**security · trial+** (`/mod`)\n"
    "`warn` · `warnings` · `mute` · `unmute` · `purge` · `ticket-add` · `ranks` · `automod` (head+ flips it on/off)\n"
    "mutes max 1h and purges max 25 until security\n\n"
    "**security · junior+**\n"
    "`slowmode`\n\n"
    "**security · security+**\n"
    "`kick` · `lock` · `unlock` - mutes up to 1d (senior 7d, head 28d)\n\n"
    "**security · senior+**\n"
    "`clearwarns`\n\n"
    "**security · head+**\n"
    "`ban` · `unban`\n\n"
    "**casino staff** (`/casino` - dealers + floor managers)\n"
    "`addchips` · `removechips` · `setbalance` · `forgive` · `ban` / `unban` (from the tables) · `reset` · `giveaway` (hosts too)\n\n"
    "**admin** (`/admin` - floor managers+)\n"
    "`role give/take` (pit boss+ for staff ranks) · `ticket-panel` · `announce-channel` · `diag` · `test-welcome` · "
    "`test-levelup` · `prefix` (pit boss+)\n\n"
    "**owner** (`/owner` + `/setup` - the server owner only)\n"
    "`/setup build` · `/setup roles` · `/setup restyle` · `/setup preview` · `/setup undo` · `/setup onboarding` · `/owner managers` · "
    "`/owner testmode` · `/owner wipe-economy`\n\n"
    "**rules for staff**\n"
    "you can't touch anyone your rank or higher. 😴 On Break switches your staff commands off till you take it off. "
    "durations take `10m`, `2h`, `3d`, `1w` or combos like `1h30m`"
)

GROUPS = [
    ("economy", "Economy", "everyone", ["money", "bank & loans", "free chips", "side hustles", "stocks", "real life", "your data"]),
    ("games", "Games", "everyone", ["classic games", "/play games", "multiplayer"]),
    ("shop", "Shop & business", "everyone", ["shop", "business & upgrades", "rebirth", "vices", "gangs", "head & heart"]),
    ("server", "Server", "members of the main server", ["social", "levels", "tickets & reports", "roles"]),
    ("security", "Security staff", "trial security and up", ["security"]),
    ("staff", "Casino staff & admins", "dealers, floor managers and up", ["casino staff", "admin", "rules for staff"]),
    ("owner", "Owner", "the server owner", ["owner"]),
]

FAQ = [
    ("Is any of this real money?",
     "No. Chips are fake. You can't buy them, sell them or cash them out, and trading them for real money or real stuff gets you banned. Every loss here is imaginary, which is the healthiest kind of gambling."),
    ("How do I get chips?",
     "/daily every day, /claim spin, your three /quests, /trivia, and /gather fish, mine or hunt every 10 minutes. /work and /crime pay too, and /hustle has delivery, rideshare, repo jobs, car flipping and shady contracts. /stocks if you like pain. /beg if you've got no shame."),
    ("A game told me to play it somewhere else. Why?",
     "Every game has its own table so the chat isn't wall-to-wall bets. The bot tells you where to go. Staff can move tables around on the Games page."),
    ("I can't see some slash commands.",
     "Staff commands only show up for staff. Personal app commands can take a few minutes to show up after a restart. If a whole command is missing, staff may have switched it off on the Games page."),
    ("What's the personal app?",
     "Add the bot to your own Discord account and play in DMs, group chats or other servers. It uses a separate wallet, so going broke there doesn't touch your main server money."),
    ("Who can use staff commands?",
     "Depends on your rank, from Trial Security up to the owner. /mod ranks in Discord, or the Staff & roles page here, shows exactly who can do what. Nobody can touch someone ranked the same or higher."),
    ("How do I delete my data?",
     "Run /deletemydata in Discord, or hit Delete my data on your Account page here. Either one wipes your balances and levels for good. Warnings and mod records stay so staff can still do their job, and so does any loan you haven't paid, so you start at 0 and still owe it. Think a warning's wrong? Open a ticket."),
    ("Where do I use commands?",
     "In bot commands, or the channel built for it: daily and quests in daily, work and crime in work, deposits and loans in bank, shopping in shop, and every game at its own table. Use one in the wrong place and the bot points you to the right one."),
    ("Why did my command get deleted in general?",
     "General, media, memes and the other chat channels are for talking, so commands there get deleted and the bot sends you to bot commands. Staff commands like warn and purge work anywhere, but games and earning stay in their channels for everyone, staff included."),
    ("How do I quit a habit?",
     "Stay off it and it fades, but the withdrawal sucks while it does. /vice rehab cuts every habit in half and patches up your liver and lungs. It costs 5% of your wallet and keeps you clean for 2 hours, whether you like it or not."),
    ("I died. What now?",
     "Too much too fast, or doing /crime while hammered, puts you in the hospital. You lose a chunk of your wallet (never the bank) and sit out 30 minutes. Anyone in the server can /revive you sooner for a fee, if anyone likes you. Help, balance and your status still work while you're out."),
    ("Can I add the bot to my own server?",
     "Not as a server bot. It's locked to this server and leaves anywhere else. The personal app still works everywhere."),
]


FAQ_SECTIONS = [
    ("💰 chips & dying", ["Is any of this real money?", "How do I get chips?", "How do I quit a habit?", "I died. What now?"]),
    ("📍 where stuff goes", ["Where do I use commands?", "Why did my command get deleted in general?",
                            "A game told me to play it somewhere else. Why?", "I can't see some slash commands."]),
    ("🛡️ staff & rules", ["Who can use staff commands?"]),
    ("📱 the app & your data", ["What's the personal app?", "Can I add the bot to my own server?", "How do I delete my data?"]),
]


def faq_embeds(color, guild=None):
    answers = dict(FAQ)
    out = []
    for i, (title, qs) in enumerate(FAQ_SECTIONS):
        e = discord_embed(title=title, color=color)
        if i == 0:
            e.description = "the questions we're sick of answering. still stuck? open a ticket."
        for q in qs:
            if q in answers:
                e.add_field(name=q, value=answers[q][:1024], inline=False)
        out.append(e)
    out[-1].set_footer(text=(guild.name + " · " if guild else "") + "/help <command> explains anything")
    return out


STAFF_GUIDE = [
    ("📋 the basics", [
        ("before anything", "read the rules channel, you're the one enforcing it. be fair, keep your cool, and never punish someone you're mid-argument with. hand it off."),
        ("on break", "grab the 😴 On Break role when you're away. it switches your staff commands off till you take it off, so nobody thinks you're ghosting them."),
        ("ranks", "you can't touch anyone your rank or higher. if someone above you is the problem, take it to the owner."),
    ]),
    ("🎫 tickets & reports", [
        ("tickets", "answer in the ticket, not DMs, so there's a paper trail. hit the close button once it's sorted. `/mod ticket-add` pulls someone else in."),
        ("reports", "reports land in the report logs. read the actual message before you act, and warn first unless it's serious."),
        ("appeals", "if someone appeals your call, let somebody else look at it. you don't get to judge your own homework."),
    ]),
    ("🔨 handing out punishments", [
        ("usual order", "talk → `warn` → `mute` → `kick` → `ban`. skip straight to the end for spam bots, slurs, NSFW or raids."),
        ("give a reason", "reasons are optional, but everything lands in mod logs and a real reason saves you an argument later. skip it and the log just says \"no reason provided\"."),
        ("chips", "don't touch people's chips as punishment unless it's cheating or alts. that's casino staff's job, with `/casino`."),
    ]),
    ("📍 where to run things", [
        ("staff commands", "staff commands work in any channel. games and earning still go in their own channels, same as everyone. no VIP lane."),
        ("chat channels", "general, media, memes and the rest are command-free for members. the bot deletes theirs and points them to bot commands."),
        ("help", "`/help warn` (or any command) shows exactly how it works. `/mod ranks` lists what every rank can do."),
    ]),
]


def staff_guide_embeds(color, guild=None):
    import perms
    out = []
    ranks = discord_embed(title="🪜 what each rank can do", color=color,
                          description="every rank also gets everything below it.")
    for t in range(1, 10):
        cmds = sorted(c for c, need in perms.MOD_TIERS.items() if need == t)
        if t == perms.CASINO_TIER:
            cmds += ["/casino " + c for c in sorted(perms.CASINO_CMDS)]
        if cmds:
            ranks.add_field(name=perms.TIERS[t], value=" · ".join(f"`{c}`" for c in cmds)[:1024], inline=False)
    for title, rows in STAFF_GUIDE:
        e = discord_embed(title=title, color=color)
        for name, text in rows:
            e.add_field(name=name, value=text, inline=False)
        out.append(e)
    out.insert(1, ranks)
    out[-1].set_footer(text="confused? ask in staff chat, nobody's judging. much.")
    return out


def discord_embed(**kw):
    import discord
    return discord.Embed(**kw)


def sections():
    import re
    secs = []
    for block in HELP_TEXT.split("\n\n"):
        m = re.match(r"\*\*(.+?)\*\*(.*)", block, re.S)
        if m:
            secs.append((m.group(1).strip(), m.group(2).strip()))
    out = []
    for key, title, who, wanted in GROUPS:
        items = []
        for name, body in secs:
            if any(name.lower().startswith(w) for w in wanted):
                first, _, rest = body.partition("\n")
                note = first.strip().replace("`", "") if first.strip().startswith("(") else ""
                text = rest if note else body
                cmds = re.findall(r"`([^`]+)`", text)
                items.append({"title": name, "note": note.strip("() "), "text": re.sub(r"`([^`]+)`", r"\1", text).strip(),
                              "cmds": cmds})
        out.append({"key": key, "title": title, "who": who, "items": items})
    return out
