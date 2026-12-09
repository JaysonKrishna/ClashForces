import re

import discord
from discord.ext import commands

import database as db

MAX_TEAM_SIZE = 4
NAME_RE = re.compile(r"^[A-Za-z0-9_-]{2,20}$")
RESERVED = {"create", "join", "leave", "info"}


class Teams(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    def in_match(self, team_name):
        duel = self.bot.get_cog("Duel")
        return bool(duel and duel.team_busy(team_name))

    async def send_team_info(self, ctx, name):
        stats = db.get_team_stats(name)
        members = db.get_team_members(stats["name"])
        embed = discord.Embed(title=f"🛡️ Team {stats['name']}", color=discord.Color.gold())
        embed.add_field(name="Rating", value=str(stats["rating"]), inline=True)
        embed.add_field(name="Record (W-L-D)", value=f"{stats['wins']}-{stats['losses']}-{stats['draws']}", inline=True)
        embed.add_field(
            name=f"Members ({len(members)}/{MAX_TEAM_SIZE})",
            value="\n".join(f"<@{uid}> (`{handle}`)" for uid, handle in members) or "—",
            inline=False,
        )
        await ctx.send(embed=embed)

    @commands.group(name="team", invoke_without_command=True)
    async def team(self, ctx, name: str = None):
        """Show a team (yours by default)."""
        await self.team_info(ctx, name)

    @team.command(name="info")
    async def team_info(self, ctx, name: str = None):
        """Show a team's rating, record and members (yours by default)."""
        p = ctx.clean_prefix
        if name is None:
            name = db.get_user_team(ctx.author.id)
            if not name:
                return await ctx.send(f"❓ You're not in a team. Use `{p}team create <name>` or `{p}team join <name>`.")
        if not db.get_team_name(name):
            return await ctx.send(f"❌ There is no team called `{name}`.")
        await self.send_team_info(ctx, name)

    @team.command(name="create")
    async def team_create(self, ctx, name: str):
        """Create a new team and join it."""
        p = ctx.clean_prefix
        if not db.get_cf_handle(ctx.author.id):
            return await ctx.send(f"❌ Link your Codeforces account first with `{p}link <handle>`.")
        current = db.get_user_team(ctx.author.id)
        if current:
            return await ctx.send(f"❌ You're already in team **{current}**. Use `{p}team leave` first.")
        if not NAME_RE.match(name) or name.lower() in RESERVED:
            return await ctx.send("❌ Team names must be 2-20 characters: letters, digits, `_` or `-`.")
        if db.get_team_name(name):
            return await ctx.send(f"❌ A team called `{name}` already exists.")
        db.create_team(name, ctx.author.id)
        await ctx.send(f"✅ Created team **{name}** (rating {db.START_RATING}). Teammates can join with `{p}team join {name}`.")

    @team.command(name="join")
    async def team_join(self, ctx, name: str):
        """Join an existing team."""
        p = ctx.clean_prefix
        if not db.get_cf_handle(ctx.author.id):
            return await ctx.send(f"❌ Link your Codeforces account first with `{p}link <handle>`.")
        current = db.get_user_team(ctx.author.id)
        if current:
            return await ctx.send(f"❌ You're already in team **{current}**. Use `{p}team leave` first.")
        team = db.get_team_name(name)
        if not team:
            return await ctx.send(f"❌ There is no team called `{name}`.")
        if len(db.get_team_members(team)) >= MAX_TEAM_SIZE:
            return await ctx.send(f"❌ **{team}** is full ({MAX_TEAM_SIZE} members max).")
        if self.in_match(team):
            return await ctx.send(f"❌ **{team}** is in a match right now. Join after it ends.")
        db.join_team(team, ctx.author.id)
        await ctx.send(f"✅ {ctx.author.mention} joined team **{team}**!")

    @team.command(name="leave")
    async def team_leave(self, ctx):
        """Leave your team. The team is disbanded when its last member leaves."""
        team = db.get_user_team(ctx.author.id)
        if not team:
            return await ctx.send("❌ You're not in a team.")
        if self.in_match(team):
            return await ctx.send(f"❌ **{team}** is in a match right now. Leave after it ends.")
        _, disbanded = db.leave_team(ctx.author.id)
        if disbanded:
            await ctx.send(f"👋 You left **{team}**. It had no members left, so it has been disbanded.")
        else:
            await ctx.send(f"👋 You left **{team}**.")

    @commands.command(name="teams")
    async def leaderboard(self, ctx):
        """Team leaderboard, sorted by rating."""
        rows = db.list_teams()
        if not rows:
            return await ctx.send(f"No teams yet. Create one with `{ctx.clean_prefix}team create <name>`.")
        lines = [
            f"**{i}.** {name} — **{rating}** ({w}-{l}-{d}, {size} member{'s' if size != 1 else ''})"
            for i, (name, rating, w, l, d, size) in enumerate(rows[:15], 1)
        ]
        embed = discord.Embed(title="🏆 Team Leaderboard", description="\n".join(lines), color=discord.Color.gold())
        await ctx.send(embed=embed)


async def setup(bot):
    await bot.add_cog(Teams(bot))
