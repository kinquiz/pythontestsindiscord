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
        log.debug("Autorole handler started for %s", member)

        if member.bot:
            log.debug("Skipping autorole for bot member %s", member)
            return

        with open(CONFIG_PATH, encoding="utf-8") as f:
            cfg = json.load(f).get("autorole", {})

        log.debug("Autorole configuration: %s", cfg)

        if not cfg.get("enabled"):
            log.debug("Autorole is disabled")
            return

        roles = []
        for role_id in cfg.get("role_ids", []):
            role = member.guild.get_role(int(role_id))
            if role is None:
                log.warning("Configured autorole does not exist: %s", role_id)
            else:
                log.debug("Found autorole %s (%s)", role.name, role.id)
                roles.append(role)

        if not roles:
            log.warning("Autorole is enabled but no configured roles could be resolved")
            return

        try:
            await member.add_roles(*roles, reason="Autorole")
            log.info("Assigned autoroles to %s", member)
        except discord.Forbidden:
            log.exception("[AUTOROLE] Permission denied while assigning roles")
        except discord.HTTPException:
            log.exception("[AUTOROLE] Discord API error")

async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(AutoRole(bot))
