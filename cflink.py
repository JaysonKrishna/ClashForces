import discord
from discord.ext import commands

import cfapi
from database import link_user, get_cf_handle, get_discord_id


class CFLink(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.command(name="link")
    async def link_account(self, ctx, handle: str):
        """Links your Discord account to a Codeforces handle."""
        handle = handle.strip()

        async with ctx.typing():
            try:
                user_data = await cfapi.fetch_user_info(handle)
            except cfapi.CFAPIError as e:
                return await ctx.send(f"❌ Couldn't reach Codeforces right now ({e}). Try again in a minute.")

        if not user_data:
            return await ctx.send(f"❌ Could not find a Codeforces user named `{handle}`. Please check the spelling.")

        # Codeforces returns the handle exactly as capitalized on the site
        official_handle = user_data["handle"]
        owner = get_discord_id(official_handle)
        if owner and owner != ctx.author.id:
            return await ctx.send(f"❌ `{official_handle}` is already linked to another Discord account.")

        link_user(ctx.author.id, official_handle)
        await ctx.send(f"✅ Successfully linked **{ctx.author.name}** to Codeforces handle: `{official_handle}`")

    @commands.command(name="profile")
    async def show_profile(self, ctx, member: discord.Member = None):
        """Shows the linked Codeforces handle for yourself or another user."""
        target = member or ctx.author
        handle = get_cf_handle(target.id)

        if handle:
            await ctx.send(f"👤 {target.mention} is currently linked to: `{handle}`")
        else:
            await ctx.send(
                f"❓ {target.mention} has not linked an account yet. "
                f"Use `{ctx.clean_prefix}link <handle>` to get started!"
            )


async def setup(bot):
    await bot.add_cog(CFLink(bot))
