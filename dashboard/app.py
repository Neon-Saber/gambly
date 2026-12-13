import csv
import json
import io
import os
import time
from datetime import timedelta
from urllib.parse import urlencode

from pathlib import Path

from markupsafe import Markup
from flask import Flask, Blueprint, jsonify, render_template, request, Response, session, redirect, url_for

try:
    from flask_session import Session as _ServerSession
except ImportError:  # pip install -r requirements.txt not run yet
    _ServerSession = None

import pickle
import store


class _LockedSessions:
    def dump(self, value, f, protocol=pickle.HIGHEST_PROTOCOL):
        f.write(store._fernet().encrypt(pickle.dumps(value, protocol)))

    def load(self, f):
        from cryptography.fernet import InvalidToken
        try:
            return pickle.loads(store._fernet().decrypt(f.read()))
        except (InvalidToken, pickle.UnpicklingError, EOFError, ValueError):
            return None

    def dumps(self, value, protocol=pickle.HIGHEST_PROTOCOL):
        return store._fernet().encrypt(pickle.dumps(value, protocol))

    def loads(self, b):
        try:
            return pickle.loads(store._fernet().decrypt(b))
        except Exception:
            return None

import cog_utils as cu
import gangs as gx
import love
import mind
import vices
import server_layout as sl

from . import data as d
from . import discord_api as dapi
from .auth import (
    bp as auth_bp,
    login_required,
    bot_admin_required,
    guild_access_required,
    current_user,
    is_bot_admin,
    manageable_guild_ids,
)

app_routes = Blueprint("app_routes", __name__)


# ---------------------------------------------------------------- pages ----
@app_routes.route("/")
def landing():
    if current_user():
        return redirect(url_for("app_routes.dashboard_home"))
    return render_template(
        "landing.html",
        bot_name=os.getenv("BOT_NAME", "Gambly"),
        next=request.args.get("next", ""),
    )


LEGAL_PAGES = [
    ("terms", "Terms of Service", "the rules for using the bot and this site"),
    ("privacy", "Privacy Policy", "what gets collected, where it lives, how to delete it"),
    ("cookies", "Cookie Policy", "the one cookie this site sets"),
    ("acceptable-use", "Acceptable Use", "what you can't do with the bot or the dashboard"),
    ("refunds", "Payments & Refunds", "there's nothing to buy, and what that means"),
]
LEGAL_UPDATED = "8 December 2026"


@app_routes.app_context_processor
def site_context():
    u = current_user()
    contact = os.getenv("PRIVACY_CONTACT", "").strip()
    operator = os.getenv("OPERATOR_NAME", "").strip() or "Neon! (@neon.saber on Discord)"
    return {
        "who": operator,
        "reach": (Markup('<a href="mailto:{0}">{0}</a>').format(contact) if contact else "message Neon! (@neon.saber) on Discord"),
        "bot_name": os.getenv("BOT_NAME", "Gambly"),
        "me": u,
        "me_admin": is_bot_admin() if u else False,
        "contact": os.getenv("PRIVACY_CONTACT", "").strip(),
        "operator": operator,
        "legal_pages": LEGAL_PAGES,
        "legal_updated": LEGAL_UPDATED,
        "asset_v": "g7",
    }


@app_routes.route("/legal")
def legal_index():
    return render_template("legal/index.html")


@app_routes.route("/terms")
def terms():
    return render_template("legal/terms.html", page="terms")


@app_routes.route("/tos")
def tos():
    return redirect(url_for("app_routes.terms"), 301)


@app_routes.route("/privacy")
def privacy():
    return render_template("legal/privacy.html", page="privacy")


@app_routes.route("/cookies")
def cookies():
    return render_template("legal/cookies.html", page="cookies")


@app_routes.route("/acceptable-use")
def acceptable_use():
    return render_template("legal/acceptable_use.html", page="acceptable-use")


@app_routes.route("/refunds")
def refunds():
    return render_template("legal/refunds.html", page="refunds")


@app_routes.route("/help")
def help_center():
    import help_data
    return render_template("help.html", sections=help_data.sections(), faq=help_data.FAQ,
                           invite_url=_invite_url())


def _user_data(uid):
    out = {"user_id": uid, "economy": {}, "levels": {}, "warnings": {}}
    for path, label in ((d.econ_file, None), (d.personal_econ_file, "personal app")):
        for gid, g in (d.load(path) or {}).items():
            u = (g.get("users") or {}).get(uid)
            if u:
                out["economy"][gid] = {"server": label or g.get("name") or gid, "account": u}
    for gid, g in (d.load(d.levels_file) or {}).items():
        if isinstance(g, dict) and uid in g:
            out["levels"][gid] = g[uid]
    for gid, g in (d.load(d.BASE / "warnings.json") or {}).items():
        if isinstance(g, dict) and g.get(uid):
            out["warnings"][gid] = g[uid]
    return out


@app_routes.route("/account")
@login_required
def account():
    u = current_user()
    data = _user_data(str(u["id"]))
    names = {}
    for gid, g in (d.load(d.econ_file) or {}).items():
        names[gid] = g.get("name") or gid
    rows = []
    for gid, e in data["economy"].items():
        a = e["account"]
        lv = data["levels"].get(gid) or {}
        rows.append({"gid": gid, "server": e["server"], "bal": a.get("bal", 0), "bank": a.get("bank", 0),
                     "rebirths": a.get("rebirths", 0), "level": lv.get("level"), "warnings": len(data["warnings"].get(gid) or []),
                     "loan": (a.get("loan") or {}).get("owed", 0)})
    for gid, lv in data["levels"].items():
        if gid not in data["economy"]:
            rows.append({"gid": gid, "server": names.get(gid, gid), "bal": None, "bank": None, "rebirths": None,
                         "level": lv.get("level"), "warnings": len(data["warnings"].get(gid) or []), "loan": 0})
    manage = [g for g in (session.get("guilds") or []) if dapi.can_manage(g)]
    return render_template("account.html", rows=rows, manage_count=len(manage),
                           guild_count=len(session.get("guilds") or []),
                           has_data=bool(data["economy"] or data["levels"] or data["warnings"]))


@app_routes.route("/api/me/data")
@login_required
def api_my_data():
    uid = str(current_user()["id"])
    body = json.dumps(_user_data(uid), indent=2, default=str)
    return Response(body, mimetype="application/json",
                    headers={"Content-Disposition": f"attachment; filename=gambly-data-{uid}.json"})


@app_routes.route("/api/me/delete", methods=["POST"])
@login_required
def api_my_delete():
    if (request.get_json() or {}).get("confirm") != "DELETE":
        return jsonify({"error": "type DELETE to confirm"}), 400
    uid = str(current_user()["id"])
    removed = 0
    kept_debt = 0
    for path in (d.econ_file, d.personal_econ_file):
        data = d.load(path) or {}
        hit = False
        for g in data.values():
            if uid in (g.get("users") or {}):
                u = g["users"][uid]
                loan = u.get("loan")
                lf = u.get("life") if isinstance(u.get("life"), dict) else {}
                if (loan and loan.get("owed", 0) > 0) or u.get("bal", 0) < 0 or lf.get("ious"):
                    g["users"][uid] = {"name": "deleted user", "bal": min(0, u.get("bal", 0)), "bank": 0, "loan": loan,
                                       "life": {"credit": lf.get("credit", 650), "ious": lf.get("ious", []), "red_t": lf.get("red_t", 0)}}
                    kept_debt += 1
                else:
                    del g["users"][uid]
                hit = True
                removed += 1
        if hit:
            d.save(path, data)
    for path in (d.levels_file,):
        data = d.load(path) or {}
        hit = False
        for g in data.values():
            if isinstance(g, dict) and uid in g:
                del g[uid]
                hit = True
                removed += 1
        if hit:
            d.save(path, data)
    d.log_event("dashboard", f"a user deleted their own data ({removed} records)", actor=uid)
    return jsonify({"ok": True, "removed": removed, "kept_debt": kept_debt})


@app_routes.route("/invite")
def invite():
    # Set this exact URL as the "Custom URL" under Install Link in the
    # Discord Developer Portal. Discord redirects here whenever someone
    # clicks "Add App" on your bot's profile, and this just forwards them
    # on to the real, guild-locked OAuth2 install URL below.
    return redirect(_invite_url())


@app_routes.route("/dashboard")
@login_required
def dashboard_home():
    bot_guilds = dapi.bot_fetch_my_guilds()
    mine = []
    for g in session.get("guilds") or []:
        if not dapi.can_manage(g):
            continue
        installed = g["id"] in bot_guilds
        mine.append({
            "id": g["id"],
            "name": g["name"],
            "icon": dapi.guild_icon_url(g["id"], g.get("icon")),
            "installed": installed,
        })
    mine.sort(key=lambda g: (not g["installed"], g["name"].lower()))
    invite_url = _invite_url()
    return render_template(
        "guild_picker.html",
        guilds=mine,
        invite_url=invite_url,
        bot_admin=is_bot_admin(),
        bot_name=os.getenv("BOT_NAME", "Gambly"),
    )


@app_routes.route("/dashboard/<gid>")
@guild_access_required
def dashboard_guild(gid):
    # Real bot membership, not just "does data exist for this ID" - a
    # server can have data from someone using a slash command there via
    # Discord's personal app-install without the bot ever joining it, and
    # a bot admin should still be able to look at leftover data for a
    # server like that even though it's not something they can "manage".
    if gid != d.DM_ID and gid not in dapi.bot_fetch_my_guilds() and not is_bot_admin():
        return render_template("errors/not_installed.html", invite_url=_invite_url()), 404
    return render_template("guild.html", gid=gid, bot_name=os.getenv("BOT_NAME", "Gambly"),
                            bot_admin=is_bot_admin())


@app_routes.route("/admin")
@bot_admin_required
def bot_admin_home():
    return render_template("bot_admin.html", bot_name=os.getenv("BOT_NAME", "Gambly"))


def _invite_url():
    client_id = os.getenv("DISCORD_CLIENT_ID", "")
    perms = os.getenv("DISCORD_BOT_PERMISSIONS", "1376805842006")
    perms = str(int(perms) | 128) if perms.isdigit() else perms
    guild_id = os.getenv("GUILD_ID", "").strip()
    params = {"client_id": client_id, "scope": "bot applications.commands", "permissions": perms}
    if guild_id and not is_bot_admin():
        # Locks the install to this one server: Discord pre-selects it and
        # greys out the server picker so it can't be added anywhere else.
        params["guild_id"] = guild_id
        params["disable_guild_select"] = "true"
    return f"https://discord.com/oauth2/authorize?{urlencode(params)}"


# ------------------------------------------------------------------ /me ----
@app_routes.route("/api/me")
@login_required
def api_me():
    u = current_user()
    return jsonify({
        "id": u["id"],
        "username": u.get("global_name") or u["username"],
        "avatar_url": u["avatar_url"],
        "bot_admin": is_bot_admin(),
        "manageable_guilds": sorted(manageable_guild_ids()),
    })


# ----------------------------------------------------- single-guild data ----
@app_routes.route("/api/guild/<gid>")
@guild_access_required
def api_guild(gid):
    econ = d.load(d.econ_path_for(gid))
    cfg = d.load(d.cfg_file)
    g_econ = econ.get(gid, {"name": gid, "users": {}})
    is_personal = gid == d.DM_ID
    g_cfg = None if is_personal else d.guild_cfg(cfg, gid)

    users = []
    now = time.time()
    for uid, u in g_econ.get("users", {}).items():
        loan = u.get("loan")
        try:
            m = u.get("mind") if isinstance(u.get("mind"), dict) else {}
            L = love.peek(u)
            lifeinfo = {"stress": int(m.get("stress", 0) or 0),
                        "mood": ("depressed" if m.get("episode_until", 0) > now else mind.word(m.get("stress", 0) or 0)) if m else None,
                        "partner": L["name"] if L else None, "rel": L["status"] if L else None,
                        "dead": vices.is_dead(u, now), "cause": (u.get("vices") or {}).get("cause") or None,
                        "gang": ((g_econ.get("gangs") or {}).get(u.get("gang")) or {}).get("tag")}
        except Exception:
            lifeinfo = {}
        users.append({
            "id": uid,
            "name": u.get("name", uid),
            "bal": u.get("bal", 0),
            "bank": u.get("bank", 0),
            "loan_owed": loan["owed"] if loan else 0,
            "loan_defaulted": bool(loan and loan.get("defaulted")),
            "is_manager": False if is_personal else uid in [str(m) for m in g_cfg["managers"]],
            "is_banned": False if is_personal else (int(uid) in g_cfg["banned"] if uid.isdigit() else False),
            "daily_streak": u.get("daily_streak", 0),
            "win_streak": u.get("win_streak", 0),
            "business": (u.get("business") or {}).get("tier"),
            "badges": u.get("badges", []),
            "rebirths": u.get("rebirths", 0),
            "life": lifeinfo,
        })
    users.sort(key=lambda u: (-u["rebirths"], -(u["bal"] + u["bank"])))

    resp = {
        "id": gid,
        "name": d.guild_display_name(econ, cfg, gid),
        "icon": None,
        "is_personal": is_personal,
        "users": users,
    }
    if not is_personal:
        live = dapi.bot_fetch_guild(gid)
        if live:
            resp["icon"] = dapi.guild_icon_url(gid, live.get("icon"))
            # Prefer Discord's actual current name over whatever placeholder
            # got stamped into config.json before we'd ever seen this
            # server - fixes servers showing "unknown server" in the crumb
            # when they're installed but have no recorded activity yet.
            if live.get("name"):
                resp["name"] = live["name"]
        resp.update({
            "prefix": g_cfg.get("prefix", "!"),
            "manager_role": g_cfg.get("manager_role"),
            "jackpot": g_cfg.get("jackpot", 500),
            "tax_pct": g_cfg.get("tax_pct", 0),
            "server_pot": g_cfg.get("server_pot", 0),
            "testmode": g_cfg.get("testmode", False),
            "bounties": g_cfg.get("bounties", {}),
            "lottery_pot": g_cfg.get("lottery", {}).get("pot", 0),
            "staff_role_id": g_cfg.get("staff_role_id"),
            "ticket_category_id": g_cfg.get("ticket_category_id"),
            "ticket_ping_role_id": g_cfg.get("ticket_ping_role_id"),
            "game_channels": g_cfg.get("game_channels", {}),
            "custom_env": g_cfg.get("custom_env", {}),
            "game_list": sorted(cu.GAME_CHANNEL_ALIASES.keys()),
            "game_groups": {k: v["games"] for k, v in cu.GAME_GROUPS.items()},
            "disabled_games": g_cfg.get("disabled_games", []),
            "week": g_cfg.get("week", {}),
            "setup_style": (g_cfg.get("server_layout") or {}).get("style"),
            "setup_theme": (g_cfg.get("server_layout") or {}).get("theme"),
            "setup_pattern": (g_cfg.get("server_layout") or {}).get("pattern"),
            "setup_cat_pattern": (g_cfg.get("server_layout") or {}).get("cat_pattern"),
            "setup_counts": [len((g_cfg.get("server_layout") or {}).get("channels") or {}),
                             len((g_cfg.get("server_layout") or {}).get("categories") or {}),
                             len((g_cfg.get("server_layout") or {}).get("created_roles") or [])],
            "setup_built": bool((g_cfg.get("server_layout") or {}).get("channels")),
            "setup_status": g_cfg.get("setup_status"),
            "app_id": dapi.CLIENT_ID,
            "welcome_enabled": g_cfg.get("welcome_enabled", False),
            "welcome_channel_id": g_cfg.get("welcome_channel_id"),
            "welcome_message": g_cfg.get("welcome_message"),
            "goodbye_enabled": g_cfg.get("goodbye_enabled", False),
            "goodbye_channel_id": g_cfg.get("goodbye_channel_id"),
            "goodbye_message": g_cfg.get("goodbye_message"),
            "leveling_enabled": g_cfg.get("leveling_enabled", True),
            "level_channel_id": g_cfg.get("level_channel_id"),
            "level_message": g_cfg.get("level_message"),
            "level_roles": g_cfg.get("level_roles", {}),
            "rebirth_roles": g_cfg.get("rebirth_roles", {}),
            "member_count_enabled": g_cfg.get("member_count_enabled", False),
            "member_count_channel_id": g_cfg.get("member_count_channel_id"),
            "member_count_template": g_cfg.get("member_count_template"),
            "status_enabled": g_cfg.get("status_enabled", False),
            "status_channel_id": g_cfg.get("status_channel_id"),
            "vices_enabled": g_cfg.get("vices_enabled", True),
            "mind_enabled": g_cfg.get("mind_enabled", True),
            "dating_enabled": g_cfg.get("dating_enabled", True),
            "gangs_enabled": g_cfg.get("gangs_enabled", True),
            "updates_channel_id": g_cfg.get("updates_channel_id"),
            "logging": {
                log_type: {
                    "enabled": g_cfg.get(f"log_{log_type}_enabled", False),
                    "channel": g_cfg.get(f"log_{log_type}_channel"),
                }
                for log_type in ("message", "mod", "report", "withdraw", "deposit", "ticket")
            },
        })
    return jsonify(resp)


@app_routes.route("/api/guild/<gid>/roles")
@guild_access_required
def api_guild_roles(gid):
    if gid == d.DM_ID:
        return jsonify([])
    return jsonify(dapi.bot_fetch_roles(gid))


@app_routes.route("/api/guild/<gid>/channels")
@guild_access_required
def api_guild_channels(gid):
    if gid == d.DM_ID:
        return jsonify({"text": [], "voice": [], "categories": []})
    return jsonify(dapi.bot_fetch_channels(gid))


@app_routes.route("/api/guild/<gid>/leave", methods=["POST"])
@guild_access_required
def api_guild_leave(gid):
    if gid == d.DM_ID:
        return jsonify({"error": "not applicable"}), 400
    cfg = d.load(d.cfg_file)
    name = cfg.get(gid, {}).get("name", gid)
    ok = dapi.bot_leave_guild(gid)
    if not ok:
        return jsonify({"error": "Discord wouldn't let the bot leave - check the bot token."}), 502
    d.log_event(name, f"removed the bot from this server", actor=current_user()["username"])
    return jsonify({"ok": True})


# --------------------------------------------------- balance / chips ----
@app_routes.route("/api/guild/<gid>/balance", methods=["POST"])
@guild_access_required
def set_balance(gid):
    body = request.get_json() or {}
    uid = str(body.get("user_id"))
    try:
        new_bal = int(body["balance"])
    except (KeyError, TypeError, ValueError):
        return jsonify({"error": "balance must be a number"}), 400
    econ = d.load(d.econ_path_for(gid))
    if gid not in econ or uid not in econ[gid].get("users", {}):
        return jsonify({"error": "no record for that user yet - they need to run a command first"}), 400
    name = econ[gid]["users"][uid].get("name", uid)
    econ[gid]["users"][uid]["bal"] = new_bal
    d.save(d.econ_path_for(gid), econ)
    d.log_event(d.guild_display_name(econ, d.load(d.cfg_file), gid),
                f"set {name}'s wallet to {econ[gid]['users'][uid]['bal']}", actor=current_user()["username"])
    return jsonify({"ok": True, "balance": econ[gid]["users"][uid]["bal"]})


@app_routes.route("/api/guild/<gid>/bank", methods=["POST"])
@guild_access_required
def set_bank(gid):
    body = request.get_json() or {}
    uid = str(body.get("user_id"))
    try:
        new_bank = int(body["bank"])
    except (KeyError, TypeError, ValueError):
        return jsonify({"error": "bank must be a number"}), 400
    econ = d.load(d.econ_path_for(gid))
    if gid not in econ or uid not in econ[gid].get("users", {}):
        return jsonify({"error": "no record for that user yet - they need to run a command first"}), 400
    name = econ[gid]["users"][uid].get("name", uid)
    econ[gid]["users"][uid]["bank"] = new_bank
    d.save(d.econ_path_for(gid), econ)
    d.log_event(d.guild_display_name(econ, d.load(d.cfg_file), gid),
                f"set {name}'s bank to {econ[gid]['users'][uid]['bank']}", actor=current_user()["username"])
    return jsonify({"ok": True, "bank": econ[gid]["users"][uid]["bank"]})


@app_routes.route("/api/guild/<gid>/adjust", methods=["POST"])
@guild_access_required
def adjust_balance(gid):
    body = request.get_json() or {}
    uid = str(body.get("user_id"))
    try:
        amount = int(body["amount"])
    except (KeyError, TypeError, ValueError):
        return jsonify({"error": "amount must be a number"}), 400
    reason = (body.get("reason") or "").strip()
    econ = d.load(d.econ_path_for(gid))
    if gid not in econ or uid not in econ[gid].get("users", {}):
        return jsonify({"error": "no record for that user yet - they need to run a command first"}), 400
    u = econ[gid]["users"][uid]
    u["bal"] = u.get("bal", 0) + amount
    d.save(d.econ_path_for(gid), econ)
    verb = "gave" if amount >= 0 else "took"
    text = f"{verb} {abs(amount)} chips {'to' if amount >= 0 else 'from'} {u.get('name', uid)}, new balance {u['bal']}"
    if reason:
        text += f" (reason: {reason})"
    d.log_event(d.guild_display_name(econ, d.load(d.cfg_file), gid), text, actor=current_user()["username"])
    return jsonify({"ok": True, "balance": u["bal"]})


@app_routes.route("/api/guild/<gid>/bulk_grant", methods=["POST"])
@guild_access_required
def bulk_grant(gid):
    body = request.get_json() or {}
    try:
        amount = int(body["amount"])
    except (KeyError, TypeError, ValueError):
        return jsonify({"error": "amount must be a number"}), 400
    econ = d.load(d.econ_path_for(gid))
    if gid not in econ or not econ[gid].get("users"):
        return jsonify({"error": "no players in that server yet"}), 400
    count = 0
    for u in econ[gid]["users"].values():
        u["bal"] = u.get("bal", 0) + amount
        count += 1
    d.save(d.econ_path_for(gid), econ)
    verb = "granted" if amount >= 0 else "deducted"
    d.log_event(d.guild_display_name(econ, d.load(d.cfg_file), gid),
                f"{verb} {abs(amount)} chips {'to' if amount >= 0 else 'from'} all {count} players",
                actor=current_user()["username"])
    return jsonify({"ok": True, "affected": count})


# ------------------------------------------------------------------ loans ----
@app_routes.route("/api/guild/<gid>/loan/<uid>", methods=["POST"])
@guild_access_required
def edit_loan(gid, uid):
    body = request.get_json() or {}
    econ = d.load(d.econ_path_for(gid))
    if gid not in econ or uid not in econ[gid].get("users", {}):
        return jsonify({"error": "no record for that user"}), 400
    u = econ[gid]["users"][uid]
    if not u.get("loan"):
        return jsonify({"error": "this player doesn't have a loan"}), 400
    if "owed" in body:
        try:
            u["loan"]["owed"] = max(0, int(body["owed"]))
        except (TypeError, ValueError):
            return jsonify({"error": "owed must be a number"}), 400
    if "defaulted" in body:
        u["loan"]["defaulted"] = bool(body["defaulted"])
        u["loan"]["last_grow"] = time.time()
    d.save(d.econ_path_for(gid), econ)
    d.log_event(d.guild_display_name(econ, d.load(d.cfg_file), gid),
                f"edited {u.get('name', uid)}'s loan -> owed {u['loan']['owed']}, defaulted {u['loan']['defaulted']}",
                actor=current_user()["username"])
    return jsonify({"ok": True, "loan": u["loan"]})


@app_routes.route("/api/guild/<gid>/forgive/<uid>", methods=["POST"])
@guild_access_required
def forgive_loan(gid, uid):
    econ = d.load(d.econ_path_for(gid))
    if gid not in econ or uid not in econ[gid].get("users", {}):
        return jsonify({"error": "no record for that user"}), 400
    u = econ[gid]["users"][uid]
    if not u.get("loan"):
        return jsonify({"error": "this player doesn't owe anything"}), 400
    owed = u["loan"]["owed"]
    u["loan"] = None
    d.save(d.econ_path_for(gid), econ)
    d.log_event(d.guild_display_name(econ, d.load(d.cfg_file), gid),
                f"wiped {u.get('name', uid)}'s debt of {owed} clean", actor=current_user()["username"])
    return jsonify({"ok": True})


@app_routes.route("/api/guild/<gid>/reset/<uid>", methods=["POST"])
@guild_access_required
def reset_user(gid, uid):
    econ = d.load(d.econ_path_for(gid))
    if gid not in econ or uid not in econ[gid].get("users", {}):
        return jsonify({"error": "no record for that user"}), 400
    name = econ[gid]["users"][uid].get("name", uid)
    settings = d.load(d.settings_file)
    starting_bal = settings.get("starting_bal", d.SETTING_DEFAULTS["starting_bal"])
    econ[gid]["users"][uid] = d.new_acct(name, starting_bal)
    d.save(d.econ_path_for(gid), econ)
    d.log_event(d.guild_display_name(econ, d.load(d.cfg_file), gid),
                f"reset {name}'s account to a fresh {starting_bal}-chip start", actor=current_user()["username"])
    return jsonify({"ok": True})


# --------------------------------------------------- bans / managers ----
@app_routes.route("/api/guild/<gid>/ban/<uid>", methods=["POST"])
@guild_access_required
def toggle_ban(gid, uid):
    if gid == d.DM_ID:
        return jsonify({"error": "bans don't apply to the personal/DM economy"}), 400
    banned = bool((request.get_json() or {}).get("banned"))
    econ = d.load(d.econ_file)
    cfg = d.load(d.cfg_file)
    g = d.guild_cfg(cfg, gid)
    uid_int = int(uid)
    name = econ.get(gid, {}).get("users", {}).get(uid, {}).get("name", uid)
    if banned and uid_int not in g["banned"]:
        g["banned"].append(uid_int)
    elif not banned and uid_int in g["banned"]:
        g["banned"].remove(uid_int)
    d.save(d.cfg_file, cfg)
    d.log_event(d.guild_display_name(econ, cfg, gid), f"{'banned' if banned else 'unbanned'} {name} from gambling",
                actor=current_user()["username"])
    return jsonify({"ok": True})


@app_routes.route("/api/guild/<gid>/manager/<uid>", methods=["POST"])
@guild_access_required
def toggle_manager(gid, uid):
    if gid == d.DM_ID:
        return jsonify({"error": "managers don't apply to the personal/DM economy"}), 400
    is_mgr = bool((request.get_json() or {}).get("manager"))
    econ = d.load(d.econ_file)
    cfg = d.load(d.cfg_file)
    g = d.guild_cfg(cfg, gid)
    uid_int = int(uid)
    name = econ.get(gid, {}).get("users", {}).get(uid, {}).get("name", uid)
    if is_mgr and uid_int not in g["managers"]:
        g["managers"].append(uid_int)
    elif not is_mgr and uid_int in g["managers"]:
        g["managers"].remove(uid_int)
    d.save(d.cfg_file, cfg)
    d.log_event(d.guild_display_name(econ, cfg, gid),
                f"{'made' if is_mgr else 'removed'} {name} {'a manager' if is_mgr else 'as manager'}",
                actor=current_user()["username"])
    return jsonify({"ok": True})


@app_routes.route("/api/guild/<gid>/manager_role", methods=["POST"])
@guild_access_required
def set_manager_role(gid):
    if gid == d.DM_ID:
        return jsonify({"error": "not available for the personal/DM economy"}), 400
    role_id = (request.get_json() or {}).get("role_id")
    cfg = d.load(d.cfg_file)
    g = d.guild_cfg(cfg, gid)
    g["manager_role"] = int(role_id) if role_id else None
    d.save(d.cfg_file, cfg)
    d.log_event((g.get("name") or gid), f"set manager role id to {g['manager_role']}", actor=current_user()["username"])
    return jsonify({"ok": True, "manager_role": g["manager_role"]})


@app_routes.route("/api/guild/<gid>/prefix", methods=["POST"])
@guild_access_required
def set_prefix(gid):
    if gid == d.DM_ID:
        return jsonify({"error": "not available for the personal/DM economy"}), 400
    prefix = ((request.get_json() or {}).get("prefix", "!"))[:3]
    cfg = d.load(d.cfg_file)
    g = d.guild_cfg(cfg, gid)
    g["prefix"] = prefix
    d.save(d.cfg_file, cfg)
    d.log_event((g.get("name") or gid), f"set command prefix to '{prefix}'", actor=current_user()["username"])
    return jsonify({"ok": True, "prefix": prefix})


@app_routes.route("/api/guild/<gid>/config", methods=["POST"])
@guild_access_required
def set_guild_config(gid):
    if gid == d.DM_ID:
        return jsonify({"error": "not available for the personal/DM economy"}), 400
    body = request.get_json() or {}
    cfg = d.load(d.cfg_file)
    g = d.guild_cfg(cfg, gid)
    changed = []
    if "jackpot" in body:
        g["jackpot"] = max(0, int(body["jackpot"]))
        changed.append(f"jackpot -> {g['jackpot']}")
    if "tax_pct" in body:
        g["tax_pct"] = max(0, min(100, int(body["tax_pct"])))
        changed.append(f"tax_pct -> {g['tax_pct']}")
    if "testmode" in body:
        g["testmode"] = bool(body["testmode"])
        changed.append(f"testmode -> {g['testmode']}")
    if "server_pot" in body:
        g["server_pot"] = max(0, int(body["server_pot"]))
        changed.append(f"server_pot -> {g['server_pot']}")
    if "lottery_pot" in body:
        g["lottery"]["pot"] = max(0, int(body["lottery_pot"]))
        changed.append(f"lottery pot -> {g['lottery']['pot']}")
    d.save(d.cfg_file, cfg)
    if changed:
        d.log_event((g.get("name") or gid), f"updated server settings: {', '.join(changed)}", actor=current_user()["username"])
    return jsonify({"ok": True})


@app_routes.route("/api/guild/<gid>/moderation_config", methods=["POST"])
@guild_access_required
def set_moderation_config(gid):
    if gid == d.DM_ID:
        return jsonify({"error": "not available for the personal/DM economy"}), 400
    body = request.get_json() or {}
    cfg = d.load(d.cfg_file)
    g = d.guild_cfg(cfg, gid)
    changed = []

    def _opt_id(key):
        """None clears it, a digit string sets it, anything else is ignored.
        Stored as a STRING - see config_schema._env_id's docstring for why
        (JS number precision loss on big Discord snowflake IDs)."""
        if key not in body:
            return
        val = body[key]
        new_val = str(int(val)) if val not in (None, "") else None
        if g.get(key) != new_val:
            changed.append(f"{key} -> {new_val}")
        g[key] = new_val

    for key in ("staff_role_id", "ticket_category_id", "ticket_ping_role_id"):
        _opt_id(key)

    log_types = ("message", "mod", "report", "withdraw", "deposit", "ticket")
    for log_type in log_types:
        enabled_key, channel_key = f"log_{log_type}_enabled", f"log_{log_type}_channel"
        if enabled_key in body:
            g[enabled_key] = bool(body[enabled_key])
            changed.append(f"{enabled_key} -> {g[enabled_key]}")
        if channel_key in body:
            _opt_id(channel_key)

    d.save(d.cfg_file, cfg)
    if changed:
        d.log_event((g.get("name") or gid), f"updated moderation/logging settings: {', '.join(changed)}",
                    actor=current_user()["username"])
    return jsonify({"ok": True})


@app_routes.route("/api/guild/<gid>/game_channels", methods=["POST"])
@guild_access_required
def set_game_channels(gid):
    # {"game_channels": {"<game name>": "<channel id>" | null}} - null/""
    # clears the override and falls back to auto-detect-by-name again.
    if gid == d.DM_ID:
        return jsonify({"error": "not available for the personal/DM economy"}), 400
    overrides = (request.get_json() or {}).get("game_channels", {})
    cfg = d.load(d.cfg_file)
    g = d.guild_cfg(cfg, gid)
    gc = g.setdefault("game_channels", {})
    changed = []
    for game in cu.GAME_CHANNEL_ALIASES:
        if game not in overrides:
            continue
        val = overrides[game]
        if val in (None, ""):
            if gc.pop(game, None) is not None:
                changed.append(f"{game} -> auto-detect")
        else:
            try:
                new_val = str(int(val))
            except (TypeError, ValueError):
                continue
            if gc.get(game) != new_val:
                changed.append(f"{game} -> <#{new_val}>")
            gc[game] = new_val
    d.save(d.cfg_file, cfg)
    if changed:
        d.log_event((g.get("name") or gid), f"updated game channel locks: {', '.join(changed)}",
                    actor=current_user()["username"])
    return jsonify({"ok": True, "game_channels": gc})


@app_routes.route("/api/guild/<gid>/disabled_games", methods=["POST"])
@guild_access_required
def set_disabled_games(gid):
    if gid == d.DM_ID:
        return jsonify({"error": "not available for the personal/DM economy"}), 400
    wanted = (request.get_json() or {}).get("disabled_games", [])
    valid = set(cu.GAME_CHANNEL_ALIASES)
    clean = sorted({str(x) for x in wanted if str(x) in valid})
    cfg = d.load(d.cfg_file)
    g = d.guild_cfg(cfg, gid)
    before = set(g.get("disabled_games", []))
    g["disabled_games"] = clean
    d.save(d.cfg_file, cfg)
    off, on = set(clean) - before, before - set(clean)
    if off or on:
        parts = ([f"turned off {', '.join(sorted(off))}"] if off else []) + ([f"turned on {', '.join(sorted(on))}"] if on else [])
        d.log_event((g.get("name") or gid), "; ".join(parts), actor=current_user()["username"])
    return jsonify({"ok": True, "disabled_games": clean})


@app_routes.route("/api/setup/styles")
@login_required
def api_setup_styles():
    return jsonify({
        "styles": sl.STYLES,
        "default_style": sl.DEFAULT_STYLE,
        "themes": {k: {"label": v["label"], "sample": v["sample"]} for k, v in sl.THEMES.items()},
        "default_theme": sl.DEFAULT_THEME,
        "sections": [{"key": s["key"], "title": s["title"], "emoji": s["emoji"],
                      "private": s.get("private", False), "count": len(s["channels"])} for s in sl.SECTIONS],
    })


@app_routes.route("/api/setup/preview")
@login_required
def api_setup_preview():
    style = request.args.get("style", sl.DEFAULT_STYLE)
    games = request.args.get("games", "grouped")
    sections = [s for s in request.args.get("sections", "").split(",") if s] or None
    return jsonify(sl.build_plan(style, sections, games, request.args.get("theme", sl.DEFAULT_THEME),
                                 request.args.get("pattern"), request.args.get("cat_pattern")))


@app_routes.route("/api/guild/<gid>/setup_request", methods=["POST"])
@guild_access_required
def api_setup_request(gid):
    if gid == d.DM_ID:
        return jsonify({"error": "not available for the personal/DM economy"}), 400
    mine = next((x for x in (session.get("guilds") or []) if str(x.get("id")) == str(gid)), {})
    if not (is_bot_admin() or mine.get("owner")):
        return jsonify({"error": "only the server owner can use the server builder"}), 403
    body = request.get_json() or {}
    action = body.get("action", "build")
    style = body.get("style", sl.DEFAULT_STYLE)
    theme = body.get("theme", sl.DEFAULT_THEME)
    if action not in ("build", "restyle", "undo", "roles") or style not in sl.STYLES or theme not in sl.THEMES:
        return jsonify({"error": "bad action or style"}), 400
    games = body.get("game_layout", "grouped")
    if games not in ("grouped", "per-game", "none"):
        games = "grouped"
    sections = [s for s in (body.get("sections") or []) if s in sl.SECTION_KEYS]
    cfg = d.load(d.cfg_file)
    g = d.guild_cfg(cfg, gid)
    status = g.get("setup_status") or {}
    if g.get("setup_request") or (status.get("state") == "running" and time.time() - status.get("ts", 0) < 600):
        return jsonify({"error": "a build is already queued or running"}), 409
    if action == "undo" and not (g.get("server_layout") or {}).get("channels"):
        return jsonify({"error": "nothing to undo - the builder hasn't made anything here"}), 400
    g["setup_request"] = {"action": action, "style": style, "sections": sections, "game_layout": games,
                          "theme": theme, "pattern": sl.clean_pattern(body.get("pattern"), "{name}"),
                          "cat_pattern": sl.clean_pattern(body.get("cat_pattern"), "itle}"),
                          "groups": [x for x in (body.get("groups") or []) if x in sl.ROLE_KIT_KEYS],
                          "panel_channel": str(body.get("panel_channel") or "") if str(body.get("panel_channel") or "").isdigit() else None,
                          "requested_by": current_user()["username"], "ts": time.time()}
    g["setup_status"] = {"state": "queued", "log": ["waiting for the bot to pick this up…"], "ts": time.time(), "action": action}
    d.save(d.cfg_file, cfg)
    d.log_event((g.get("name") or gid), f"queued a server {action} ({style} style)", actor=current_user()["username"])
    return jsonify({"ok": True})


@app_routes.route("/api/guild/<gid>/staff")
@guild_access_required
def api_staff(gid):
    if gid == d.DM_ID:
        return jsonify({"error": "not for the personal ledger"}), 400
    cfg = d.load(d.cfg_file)
    g = d.guild_cfg(cfg, gid)
    kr = (g.get("role_kit") or {}).get("roles") or {}
    live = {r["id"]: r for r in (dapi.bot_fetch_roles(gid) or [])}
    members = dapi.bot_fetch_members(gid)
    groups = []
    found = total = 0
    for gdef in sl.ROLE_KIT:
        rows = []
        for r in gdef["roles"]:
            rid = kr.get(f"{gdef['key']}:{r['slug']}")
            role = live.get(str(rid)) if rid else None
            total += 1
            found += 1 if role else 0
            who = [m["name"] for m in (members or []) if rid and str(rid) in m["roles"]] if gdef["key"] in ("staff", "security", "crew") else None
            rows.append({"key": f"{gdef['key']}:{r['slug']}", "name": role["name"] if role else r["name"],
                         "color": role["color"] if role else r.get("color", 0), "exists": bool(role),
                         "tier": r.get("tier"), "side": r.get("side"), "members": who})
        groups.append({"key": gdef["key"], "title": gdef["title"], "self": gdef.get("self", False), "roles": rows})
    mine = next((x for x in (session.get("guilds") or []) if str(x.get("id")) == str(gid)), {})
    return jsonify({"groups": groups, "found": found, "total": total, "members_loaded": members is not None,
                    "is_owner": bool(is_bot_admin() or mine.get("owner")),
                    "panels": (g.get("role_kit") or {}).get("panels") or {}})


@app_routes.route("/api/guild/<gid>/setup_status")
@guild_access_required
def api_setup_status(gid):
    cfg = d.load(d.cfg_file)
    g = cfg.get(gid) or {}
    return jsonify({"status": g.get("setup_status"), "style": (g.get("server_layout") or {}).get("style")})


@app_routes.route("/api/guild/<gid>/custom_env", methods=["POST"])
@guild_access_required
def set_custom_env(gid):
    # freeform KEY=VALUE lines, same shape as a real .env file - checked by
    # cog_utils.get_custom_setting() before the real environment variable
    # of the same name, per-server, no host/shell access needed.
    if gid == d.DM_ID:
        return jsonify({"error": "not available for the personal/DM economy"}), 400
    raw = (request.get_json() or {}).get("raw", "")
    parsed = {}
    for line in raw.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key = key.strip()
        if key:
            parsed[key] = val.strip()
    cfg = d.load(d.cfg_file)
    g = d.guild_cfg(cfg, gid)
    g["custom_env"] = parsed
    d.save(d.cfg_file, cfg)
    d.log_event((g.get("name") or gid), f"updated custom server env ({len(parsed)} key(s))",
                actor=current_user()["username"])
    return jsonify({"ok": True, "custom_env": parsed})


@app_routes.route("/api/guild/<gid>/welcome_config", methods=["POST"])
@guild_access_required
def set_welcome_config(gid):
    if gid == d.DM_ID:
        return jsonify({"error": "not available for the personal/DM economy"}), 400
    body = request.get_json() or {}
    cfg = d.load(d.cfg_file)
    g = d.guild_cfg(cfg, gid)
    changed = []
    if "welcome_enabled" in body:
        g["welcome_enabled"] = bool(body["welcome_enabled"])
        changed.append(f"welcome_enabled -> {g['welcome_enabled']}")
    if "welcome_channel_id" in body:
        val = body["welcome_channel_id"]
        g["welcome_channel_id"] = str(int(val)) if val not in (None, "") else None
        changed.append(f"welcome_channel_id -> {g['welcome_channel_id']}")
    if "welcome_message" in body:
        g["welcome_message"] = (body["welcome_message"] or "").strip() or None
        changed.append("welcome_message updated")
    if "goodbye_enabled" in body:
        g["goodbye_enabled"] = bool(body["goodbye_enabled"])
        changed.append(f"goodbye_enabled -> {g['goodbye_enabled']}")
    if "goodbye_channel_id" in body:
        val = body["goodbye_channel_id"]
        g["goodbye_channel_id"] = str(int(val)) if val not in (None, "") else None
        changed.append(f"goodbye_channel_id -> {g['goodbye_channel_id']}")
    if "goodbye_message" in body:
        g["goodbye_message"] = (body["goodbye_message"] or "").strip()[:1500] or None
        changed.append("goodbye_message updated")
    d.save(d.cfg_file, cfg)
    if changed:
        d.log_event((g.get("name") or gid), f"updated welcome settings: {', '.join(changed)}",
                    actor=current_user()["username"])
    return jsonify({"ok": True})


@app_routes.route("/api/guild/<gid>/leveling_config", methods=["POST"])
@guild_access_required
def set_leveling_config(gid):
    if gid == d.DM_ID:
        return jsonify({"error": "not available for the personal/DM economy"}), 400
    body = request.get_json() or {}
    cfg = d.load(d.cfg_file)
    g = d.guild_cfg(cfg, gid)
    changed = []
    if "leveling_enabled" in body:
        g["leveling_enabled"] = bool(body["leveling_enabled"])
        changed.append(f"leveling_enabled -> {g['leveling_enabled']}")
    if "level_channel_id" in body:
        val = body["level_channel_id"]
        g["level_channel_id"] = str(int(val)) if val not in (None, "") else None
        changed.append(f"level_channel_id -> {g['level_channel_id']}")
    if "level_message" in body:
        g["level_message"] = (body["level_message"] or "").strip() or None
        changed.append("level_message updated")
    d.save(d.cfg_file, cfg)
    if changed:
        d.log_event((g.get("name") or gid), f"updated leveling settings: {', '.join(changed)}",
                    actor=current_user()["username"])
    return jsonify({"ok": True})


@app_routes.route("/api/guild/<gid>/level_roles", methods=["POST"])
@guild_access_required
def set_level_roles(gid):
    # {"level_roles": {"<level>": "<role id>"}} - full replace, since the
    # dashboard always sends its whole current table back (simplest to
    # reason about, and this table is never big enough for that to matter).
    if gid == d.DM_ID:
        return jsonify({"error": "not available for the personal/DM economy"}), 400
    body = request.get_json() or {}
    raw_roles = body.get("level_roles", {})
    parsed = {}
    for lvl, role_id in raw_roles.items():
        try:
            lvl_int = int(lvl)
            role_int = int(role_id)
        except (TypeError, ValueError):
            continue
        if lvl_int >= 0:
            parsed[str(lvl_int)] = str(role_int)  # string - see config_schema._env_id docstring
    cfg = d.load(d.cfg_file)
    g = d.guild_cfg(cfg, gid)
    g["level_roles"] = parsed
    d.save(d.cfg_file, cfg)
    d.log_event((g.get("name") or gid), f"updated level roles ({len(parsed)} tier(s))",
                actor=current_user()["username"])
    return jsonify({"ok": True, "level_roles": parsed})


@app_routes.route("/api/guild/<gid>/rebirth_roles", methods=["POST"])
@guild_access_required
def set_rebirth_roles(gid):
    # {"rebirth_roles": {"<rebirth count>": "<role id>"}} - same full-replace
    # pattern as level_roles above. Capped at 7 since that's the bot's hard
    # rebirth ceiling (REBIRTH_MAX in bot.py) - anything higher can never
    # actually be reached, so it's rejected here rather than saved as dead config.
    if gid == d.DM_ID:
        return jsonify({"error": "not available for the personal/DM economy"}), 400
    body = request.get_json() or {}
    raw_roles = body.get("rebirth_roles", {})
    parsed = {}
    for cnt, role_id in raw_roles.items():
        try:
            cnt_int = int(cnt)
            role_int = int(role_id)
        except (TypeError, ValueError):
            continue
        if 0 <= cnt_int <= 7:
            parsed[str(cnt_int)] = str(role_int)  # string - see config_schema._env_id docstring
    cfg = d.load(d.cfg_file)
    g = d.guild_cfg(cfg, gid)
    g["rebirth_roles"] = parsed
    d.save(d.cfg_file, cfg)
    d.log_event((g.get("name") or gid), f"updated rebirth roles ({len(parsed)} tier(s))",
                actor=current_user()["username"])
    return jsonify({"ok": True, "rebirth_roles": parsed})


@app_routes.route("/api/guild/<gid>/member_count_config", methods=["POST"])
@guild_access_required
def set_member_count_config(gid):
    if gid == d.DM_ID:
        return jsonify({"error": "not available for the personal/DM economy"}), 400
    body = request.get_json() or {}
    cfg = d.load(d.cfg_file)
    g = d.guild_cfg(cfg, gid)
    changed = []
    if "member_count_enabled" in body:
        g["member_count_enabled"] = bool(body["member_count_enabled"])
        changed.append(f"member_count_enabled -> {g['member_count_enabled']}")
    if "member_count_channel_id" in body:
        val = body["member_count_channel_id"]
        g["member_count_channel_id"] = str(int(val)) if val not in (None, "") else None
        changed.append(f"member_count_channel_id -> {g['member_count_channel_id']}")
    if "member_count_template" in body:
        g["member_count_template"] = (body["member_count_template"] or "").strip() or None
        changed.append("member_count_template updated")
    d.save(d.cfg_file, cfg)
    if changed:
        d.log_event((g.get("name") or gid), f"updated member count settings: {', '.join(changed)}",
                    actor=current_user()["username"])
    return jsonify({"ok": True})


@app_routes.route("/api/guild/<gid>/status_config", methods=["POST"])
@guild_access_required
def set_status_config(gid):
    if gid == d.DM_ID:
        return jsonify({"error": "not available for the personal/DM economy"}), 400
    body = request.get_json() or {}
    cfg = d.load(d.cfg_file)
    g = d.guild_cfg(cfg, gid)
    changed = []
    if "status_enabled" in body:
        g["status_enabled"] = bool(body["status_enabled"])
        changed.append(f"status_enabled -> {g['status_enabled']}")
    if "status_channel_id" in body:
        val = body["status_channel_id"]
        new_id = str(int(val)) if val not in (None, "") else None
        if new_id != g.get("status_channel_id"):
            # the old status_message_id lived in the old channel - clear it
            # so the next cycle posts a fresh message in the new channel
            # instead of trying (and failing) to edit one that isn't there.
            g["status_message_id"] = None
        g["status_channel_id"] = new_id
        changed.append(f"status_channel_id -> {g['status_channel_id']}")
    d.save(d.cfg_file, cfg)
    if changed:
        d.log_event((g.get("name") or gid), f"updated bot status settings: {', '.join(changed)}",
                    actor=current_user()["username"])
    return jsonify({"ok": True})


@app_routes.route("/api/guild/<gid>/life_config", methods=["POST"])
@guild_access_required
def set_life_config(gid):
    if gid == d.DM_ID:
        return jsonify({"error": "not available for the personal/DM economy"}), 400
    body = request.get_json() or {}
    cfg = d.load(d.cfg_file)
    g = d.guild_cfg(cfg, gid)
    changed = []
    for k in ("vices_enabled", "mind_enabled", "dating_enabled", "gangs_enabled"):
        if k in body:
            g[k] = bool(body[k])
            changed.append(f"{k} -> {g[k]}")
    if "updates_channel_id" in body:
        val = body["updates_channel_id"]
        try:
            new_id = str(int(val)) if val not in (None, "") else None
        except (TypeError, ValueError):
            return jsonify({"error": "that channel id isn't a number"}), 400
        if new_id != g.get("updates_channel_id"):
            g["updates_seen"] = None
        g["updates_channel_id"] = new_id
        changed.append(f"updates_channel_id -> {new_id}")
    d.save(d.cfg_file, cfg)
    if changed:
        d.log_event((g.get("name") or gid), f"updated life settings: {', '.join(changed)}", actor=current_user()["username"])
    return jsonify({"ok": True})


@app_routes.route("/api/guild/<gid>/gangs")
@guild_access_required
def api_gangs(gid):
    if gid == d.DM_ID:
        return jsonify({"gangs": [], "wars": []})
    econ = d.load(d.econ_path_for(gid))
    g = econ.get(gid, {"users": {}})
    gx.cleanup(g)
    users = g.get("users", {})
    now = time.time()

    def nm(uid):
        return (users.get(uid) or {}).get("name", uid)
    out = []
    for k, x in gx.all_of(g).items():
        out.append({"key": k, "name": x["name"], "tag": x["tag"], "leader": nm(x["leader"]),
                    "officers": [nm(m) for m in x["officers"]],
                    "members": [nm(m) for m in x["members"] if m != x["leader"] and m not in x["officers"]],
                    "size": len(x["members"]), "bank": x["bank"], "turf": x["turf"], "wins": x["wins"],
                    "losses": x["losses"], "jobs": x["jobs"], "power": int(gx.power(x)), "made": x.get("made", 0),
                    "job_in": gx.wait_left(x["job_t"], gx.JOB_WAIT, now), "war_in": gx.wait_left(x["war_t"], gx.WAR_WAIT, now)})
    out.sort(key=lambda r: (-r["turf"], -r["bank"]))
    w = list(reversed(g.get("gang_wars") or []))[:30]
    for r in w:
        r["by_name"] = nm(r.get("by", ""))
    return jsonify({"gangs": out, "wars": w, "max": gx.MAX_MEMBERS, "turf_cap": gx.TURF_CAP})


@app_routes.route("/api/guild/<gid>/gang/<key>", methods=["POST"])
@guild_access_required
def gang_action(gid, key):
    if gid == d.DM_ID:
        return jsonify({"error": "not available for the personal/DM economy"}), 400
    body = request.get_json() or {}
    act = body.get("action")
    econ = d.load(d.econ_path_for(gid))
    g = econ.get(gid)
    x = gx.all_of(g).get(key) if g else None
    if not x:
        return jsonify({"error": "that gang doesn't exist anymore"}), 404
    if act == "disband":
        gx.disband(g, key)
        what = f"disbanded the gang {x['name']} [{x['tag']}] (stash of {x['bank']} went with it)"
    elif act == "cooldowns":
        x["job_t"] = 0
        x["war_t"] = 0
        what = f"reset job and war cooldowns for {x['name']}"
    elif act == "turf":
        try:
            n = int(body.get("turf"))
        except (TypeError, ValueError):
            return jsonify({"error": "turf has to be a whole number"}), 400
        if not 0 <= n <= 100:
            return jsonify({"error": "turf goes from 0 to 100"}), 400
        x["turf"] = n
        what = f"set {x['name']}'s turf to {n}"
    else:
        return jsonify({"error": "unknown action"}), 400
    d.save(d.econ_path_for(gid), econ)
    d.log_event(d.guild_display_name(econ, d.load(d.cfg_file), gid), what, actor=current_user()["username"])
    return jsonify({"ok": True})


@app_routes.route("/api/guild/<gid>/level_leaderboard")
@guild_access_required
def api_level_leaderboard(gid):
    if gid == d.DM_ID:
        return jsonify([])
    levels = d.load(d.levels_file).get(gid, {})
    ranked = sorted(levels.items(), key=lambda kv: -kv[1].get("total_xp", 0))[:15]
    return jsonify([
        {"id": uid, "name": e.get("name", uid), "level": e.get("level", 0), "total_xp": e.get("total_xp", 0)}
        for uid, e in ranked
    ])


@app_routes.route("/api/guild/<gid>/rebirth_leaderboard")
@guild_access_required
def api_rebirth_leaderboard(gid):
    if gid == d.DM_ID:
        return jsonify([])
    econ = d.load(d.econ_path_for(gid))
    users = econ.get(gid, {}).get("users", {})
    ranked = sorted(
        users.items(),
        key=lambda kv: (-kv[1].get("rebirths", 0), -(kv[1].get("bal", 0) + kv[1].get("bank", 0)))
    )[:15]
    return jsonify([
        {
            "id": uid,
            "name": e.get("name", uid),
            "rebirths": e.get("rebirths", 0),
            "bal": e.get("bal", 0),
            "bank": e.get("bank", 0),
        }
        for uid, e in ranked if e.get("rebirths", 0) > 0
    ])


@app_routes.route("/api/guild/<gid>/bounty", methods=["POST"])
@guild_access_required
def set_bounty(gid):
    if gid == d.DM_ID:
        return jsonify({"error": "not available for the personal/DM economy"}), 400
    body = request.get_json() or {}
    uid = str(body.get("user_id", ""))
    amount = int(body.get("amount", 0) or 0)
    cfg = d.load(d.cfg_file)
    g = d.guild_cfg(cfg, gid)
    econ = d.load(d.econ_file)
    name = econ.get(gid, {}).get("users", {}).get(uid, {}).get("name", uid)
    if amount <= 0:
        g["bounties"].pop(uid, None)
        d.log_event((g.get("name") or gid), f"cleared the bounty on {name}", actor=current_user()["username"])
    else:
        g["bounties"][uid] = amount
        d.log_event((g.get("name") or gid), f"set a {amount}-chip bounty on {name}", actor=current_user()["username"])
    d.save(d.cfg_file, cfg)
    return jsonify({"ok": True, "bounties": g["bounties"]})


@app_routes.route("/api/guild/<gid>/activity")
@guild_access_required
def api_guild_activity(gid):
    cfg = d.load(d.cfg_file)
    econ = d.load(d.econ_path_for(gid))
    name = d.guild_display_name(econ, cfg, gid)
    entries = d.load(d.log_file) if isinstance(d.load(d.log_file), list) else []
    entries = [e for e in entries if e.get("guild") == name]
    q = (request.args.get("q") or "").strip().lower()
    if q:
        entries = [e for e in entries if q in e.get("text", "").lower()]
    return jsonify(list(reversed(entries))[:200])


@app_routes.route("/api/guild/<gid>/export.csv")
@guild_access_required
def export_csv(gid):
    econ = d.load(d.econ_path_for(gid))
    g_econ = econ.get(gid, {"users": {}})
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["user_id", "name", "wallet", "bank", "total", "loan_owed", "loan_defaulted"])
    for uid, u in g_econ.get("users", {}).items():
        loan = u.get("loan")
        w.writerow([uid, u.get("name", ""), u.get("bal", 0), u.get("bank", 0),
                    u.get("bal", 0) + u.get("bank", 0),
                    loan["owed"] if loan else 0, bool(loan and loan.get("defaulted"))])
    fname = f"balances_{gid}.csv"
    return Response(buf.getvalue(), mimetype="text/csv",
                     headers={"Content-Disposition": f"attachment; filename={fname}"})


# ============================================================================
# Bot-admin-only surface: cross-server search, global defaults, DM ledger,
# CSV export of every server. Only reachable if BOT_ADMIN_IDS is set AND the
# logged-in Discord ID is in it - see auth.py. Nothing here is on by default.
# ============================================================================
@app_routes.route("/api/overview")
@bot_admin_required
def api_overview():
    econ = d.load(d.econ_file)
    personal = d.load(d.personal_econ_file)
    cfg = d.load(d.cfg_file)
    bot_guilds = dapi.bot_fetch_my_guilds()
    data_ids = set(econ.keys()) | set(cfg.keys())

    total_players = total_wallet = total_bank = total_debt = defaulted_count = 0
    banned_ids = set()
    for gid, g in cfg.items():
        for uid in g.get("banned", []):
            banned_ids.add((gid, str(uid)))

    for gid, g in list(econ.items()) + [(d.DM_ID, personal.get(d.DM_ID, {}))]:
        for uid, u in g.get("users", {}).items():
            total_players += 1
            total_wallet += u.get("bal", 0)
            total_bank += u.get("bank", 0)
            loan = u.get("loan")
            if loan:
                total_debt += loan.get("owed", 0)
                if loan.get("defaulted"):
                    defaulted_count += 1

    return jsonify({
        "guild_count": len(data_ids | set(bot_guilds.keys())),
        "installed_count": len(bot_guilds),
        # has activity/config data but the bot isn't actually a member -
        # almost always means someone used a slash command there through
        # a personal app install, not a real "add to server"
        "ghost_count": len(data_ids - set(bot_guilds.keys())),
        "total_players": total_players,
        "total_wallet": total_wallet,
        "total_bank": total_bank,
        "total_chips_in_circulation": total_wallet + total_bank,
        "total_debt_owed": total_debt,
        "defaulted_count": defaulted_count,
        "banned_count": len(banned_ids),
    })


@app_routes.route("/api/all_guilds")
@bot_admin_required
def api_all_guilds():
    econ = d.load(d.econ_file)
    cfg = d.load(d.cfg_file)
    personal = d.load(d.personal_econ_file)
    bot_guilds = dapi.bot_fetch_my_guilds()

    out = []
    for gid in set(bot_guilds.keys()) | set(econ.keys()) | set(cfg.keys()):
        installed = gid in bot_guilds
        live = bot_guilds.get(gid)
        name = live["name"] if live else d.guild_display_name(econ, cfg, gid)
        # Nothing anywhere knows this server's real name (not installed, no
        # config/economy record with a name in it) - all we've got is the
        # raw snowflake ID, which is an ugly thing to show as a title.
        unnamed = not live and name == gid
        out.append({
            "id": gid,
            "name": "Unknown server" if unnamed else name,
            "unnamed": unnamed,
            "icon": live["icon"] if live else None,
            "installed": installed,
            "user_count": len(econ.get(gid, {}).get("users", {})),
            "banned_count": len(cfg.get(gid, {}).get("banned", [])),
        })
    if d.DM_ID in personal:
        out.append({
            "id": d.DM_ID, "name": d.guild_display_name(econ, cfg, d.DM_ID), "icon": None,
            "installed": True,
            "user_count": len(personal.get(d.DM_ID, {}).get("users", {})), "banned_count": 0,
        })
    # installed servers first (matches the "Your servers" picker), then alphabetical
    out.sort(key=lambda g: (not g["installed"], g["name"].lower()))
    return jsonify(out)


@app_routes.route("/api/settings")
@bot_admin_required
def api_get_settings():
    return jsonify({**d.SETTING_DEFAULTS, **d.load(d.settings_file)})


@app_routes.route("/api/settings", methods=["POST"])
@bot_admin_required
def api_set_settings():
    body = request.get_json() or {}
    current = d.load(d.settings_file)
    changed = []
    for key in d.SETTING_DEFAULTS:
        if key in body:
            try:
                val = float(body[key])
                if key in ("starting_bal", "daily_amt", "loan_max"):
                    val = int(val)
            except (TypeError, ValueError):
                continue
            if current.get(key) != val:
                changed.append(f"{key} -> {val}")
            current[key] = val
    d.save(d.settings_file, current)
    if changed:
        d.log_event("global", f"updated bot settings: {', '.join(changed)}", actor=current_user()["username"])
    return jsonify({**d.SETTING_DEFAULTS, **current})


@app_routes.route("/api/search")
@bot_admin_required
def api_search():
    q = (request.args.get("q") or "").strip().lower()
    if not q:
        return jsonify([])
    econ = d.load(d.econ_file)
    personal = d.load(d.personal_econ_file)
    cfg = d.load(d.cfg_file)
    results = []
    for gid, g in list(econ.items()) + [(d.DM_ID, personal.get(d.DM_ID, {}))]:
        gname = d.guild_display_name(econ, cfg, gid)
        for uid, u in g.get("users", {}).items():
            name = u.get("name", uid)
            if q in uid.lower() or q in str(name).lower():
                results.append({"guild_id": gid, "guild_name": gname, "user_id": uid,
                                 "name": name, "bal": u.get("bal", 0), "bank": u.get("bank", 0)})
    results.sort(key=lambda r: -(r["bal"] + r["bank"]))
    return jsonify(results[:100])


@app_routes.route("/api/export_all.csv")
@bot_admin_required
def export_all_csv():
    econ = d.load(d.econ_file)
    personal = d.load(d.personal_econ_file)
    cfg = d.load(d.cfg_file)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["guild_id", "guild_name", "user_id", "name", "wallet", "bank", "total", "loan_owed", "loan_defaulted"])
    for gid, g in list(econ.items()) + [(d.DM_ID, personal.get(d.DM_ID, {}))]:
        gname = d.guild_display_name(econ, cfg, gid)
        for uid, u in g.get("users", {}).items():
            loan = u.get("loan")
            w.writerow([gid, gname, uid, u.get("name", ""), u.get("bal", 0), u.get("bank", 0),
                        u.get("bal", 0) + u.get("bank", 0),
                        loan["owed"] if loan else 0, bool(loan and loan.get("defaulted"))])
    return Response(buf.getvalue(), mimetype="text/csv",
                     headers={"Content-Disposition": "attachment; filename=balances_all_servers.csv"})


# ------------------------------------------------------------- app factory ----
def create_app():
    app = Flask(__name__)
    app.secret_key = os.getenv("FLASK_SECRET_KEY")
    if not app.secret_key:
        raise RuntimeError(
            "FLASK_SECRET_KEY is not set. Generate one with:\n"
            "  python -c \"import secrets; print(secrets.token_hex(32))\"\n"
            "and put it in your .env file."
        )
    app.permanent_session_lifetime = timedelta(days=7)
    # Server-side sessions: a logged-in person's guild list from Discord can
    # be too big to fit in a browser cookie (Flask's default), especially
    # for someone in a lot of servers. Filesystem storage needs zero setup
    # for a single-process deploy; point SESSION_TYPE at redis (and set
    # SESSION_REDIS) if you're running multiple dashboard instances behind
    # a load balancer.
    app.config.update(
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.getenv("FLASK_ENV") == "production",
    )
    if _ServerSession:
        session_dir = Path(__file__).parent.parent / ".flask_session"
        session_dir.mkdir(exist_ok=True)
        stype = os.getenv("SESSION_TYPE", "filesystem")
        app.config.update(SESSION_TYPE=stype, SESSION_FILE_DIR=str(session_dir), SESSION_PERMANENT=True)
        if stype == "filesystem" and store.encryption_on():
            from cachelib.file import FileSystemCache
            fc = FileSystemCache(str(session_dir), threshold=500, mode=0o600)
            fc.serializer = _LockedSessions()
            app.config.update(SESSION_TYPE="cachelib", SESSION_CACHELIB=fc)
        _ServerSession(app)
    else:
        print("Flask-Session isn't installed (pip install -r requirements.txt) - "
              "falling back to cookie-based sessions, which can break for accounts "
              "in a lot of Discord servers.")

    app.register_blueprint(auth_bp)
    app.register_blueprint(app_routes)

    @app.errorhandler(403)
    def forbidden(e):
        return render_template("errors/403.html"), 403

    @app.errorhandler(404)
    def not_found(e):
        return render_template("errors/404.html"), 404

    return app