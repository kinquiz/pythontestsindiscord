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
        if member.bot:
            return
        try:
            with open(CONFIG_PATH, encoding="utf-8") as f:
                cfg = json.load(f).get("autorole", {})
        except (FileNotFoundError, json.JSONDecodeError) as e:
            log.error("Autorole config error: %s", e)
            return
        if not cfg.get("enabled", False):
            return
        roles = []

        for role_id in cfg.get("role_ids", []):
            try:
                role = member.guild.get_role(int(role_id))
            except (ValueError, TypeError):
                log.warning("Invalid role ID: %s", role_id)
                continue
            if role is None:
                log.warning("Autorole: role not found: %s", role_id)
            else:
                roles.append(role)
        if not roles:
            log.warning("Autorole: no valid roles found")
            return
        try:
            await member.add_roles(
                *roles,
                reason="Autorole"
            )
            log.info(
                "Autorole: assigned %s to %s",
                [r.name for r in roles],
                member
            )
        except discord.Forbidden:
            log.error(
                "Autorole: missing permissions or role hierarchy"
            )
        except discord.HTTPException as e:
            log.error("Autorole: Discord API error: %s", e)


async def setup(bot: commands.Bot):
    await bot.add_cog(AutoRole(bot))
