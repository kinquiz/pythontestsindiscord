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
    log.warning("[AUTOROLE] Handler started for %s", member)

    if member.bot:
        log.warning("[AUTOROLE] Ignored: member is a bot")
        return

    with open(CONFIG_PATH, encoding="utf-8") as f:
        cfg = json.load(f).get("autorole", {})

    log.warning("[AUTOROLE] Config: %s", cfg)

    if not cfg.get("enabled"):
        log.warning("[AUTOROLE] Disabled in config")
        return

    roles = []
    for role_id in cfg.get("role_ids", []):
        role = member.guild.get_role(int(role_id))
        if role is None:
            log.warning("[AUTOROLE] Role not found: %s", role_id)
        else:
            log.warning("[AUTOROLE] Found role: %s (%s)", role.name, role.id)
            roles.append(role)

    if not roles:
        log.warning("[AUTOROLE] No roles to assign")
        return

    try:
        await member.add_roles(*roles, reason="Autorole")
        log.warning("[AUTOROLE] Successfully assigned roles to %s", member)
    except discord.Forbidden:
        log.exception("[AUTOROLE] Permission denied while assigning roles")
    except discord.HTTPException:
        log.exception("[AUTOROLE] Discord API error")

async def setup(bot: commands.Bot):
    await bot.add_cog(AutoRole(bot))
