import json
import logging
from pathlib import Path

import discord
from discord.ext import commands

log = logging.getLogger(__name__)
CONFIG_PATH = Path(__file__).resolve().parent.parent / "config.json"

class AutoRole(commands.Cog):
    def __init__(self, bot: commands.Bot):
        self.bot = bot

@commands.Cog.listener()
async def on_member_join(self, member: discord.Member):
    log.info("Event triggered for %s", member)
    if member.bot:
        log.info("Member is a bot, skipping")
        return
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            cfg = json.load(f).get("autorole", {})
    except Exception:
        log.exception("Config loading failed")
        return
    log.info("Config: %s", cfg)
    if not cfg.get("enabled"):
        log.warning("Disabled in config")
        return
    me = member.guild.me
    if me is None:
        log.error("Cannot find bot member")
        return
    log.info(
        "Bot permissions: Manage Roles = %s",
        me.guild_permissions.manage_roles
    )
    roles = []
    for role_id in cfg.get("role_ids", []):
        try:
            role = member.guild.get_role(int(role_id))
        except (ValueError, TypeError):
            log.warning("Invalid role ID: %s", role_id)
            continue
        if role is None:
            log.error("Role not found: %s", role_id)
            continue
        log.info(
            "Role found: %s | Position: %s | "
            "Bot top position: %s",
            role.name,
            role.position,
            me.top_role.position
        )
        roles.append(role)
    if not roles:
        log.error("No valid roles")
        return
    try:
        await member.add_roles(*roles, reason="Autorole")
        log.info("SUCCESS: roles assigned to %s", member)
    except discord.Forbidden:
        log.exception("Forbidden: check permissions and role hierarchy")
    except discord.HTTPException:
        log.exception("Discord API error")

async def setup(bot: commands.Bot):
    await bot.add_cog(AutoRole(bot))
