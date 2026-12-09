import discord
from discord.ext import commands

class General(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.command(name="commands", aliases=["cmds"])
    async def show_commands(self, ctx):
        """Displays a clean list of all available bot commands."""
        p = ctx.clean_prefix
        
        # Create a visually appealing embed
        embed = discord.Embed(
            title="📜 ClashForces Command List",
            description="Here is everything you can do with the bot:",
            color=discord.Color.blue()
        )
        
        # Category 1: Accounts
        embed.add_field(
            name="👤 Profile & Accounts",
            value=(
                f"`{p}link <handle>` - Link your Discord to your Codeforces account.\n"
                f"`{p}profile [@user]` - See the linked Codeforces handle for yourself or a friend."
            ),
            inline=False
        )
        
        # Category 2: Matchmaking
        embed.add_field(
            name="⚔️ Matchmaking (1v1)",
            value=(
                f"`{p}duel <@user> [rating]` - Challenge someone to a race (default is 1200).\n"
                f"`{p}accept` - Type this within 2 minutes to accept an incoming challenge.\n"
                f"`{p}decline` - Refuse a challenge, or withdraw one you sent.\n"
                f"`{p}end` - Propose (or confirm) a mutual cancellation of an ongoing duel."
            ),
            inline=False
        )
        
        # Category 3: Teams
        embed.add_field(
            name="🛡️ Teams",
            value=(
                f"`{p}team create <name>` / `{p}team join <name>` / `{p}team leave` - Manage your team (max 4).\n"
                f"`{p}team [name]` - Show a team's rating, record and members.\n"
                f"`{p}teams` - Team leaderboard.\n"
                f"`{p}teamduel <team> [rating] [problems] [minutes]` - Challenge a team (defaults: 1200, 3, 45). "
                f"Problems are rated rating, rating+100, ...; most solved wins, ties go to lower total time.\n"
                f"`{p}status` - Live scoreboard of the duel in this channel."
            ),
            inline=False
        )

        embed.set_footer(text="May the fastest coder win!")
        
        # Send it to the chat
        await ctx.send(embed=embed)

# Register the extension
async def setup(bot):
    await bot.add_cog(General(bot))