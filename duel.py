"""1v1 and team duels, plus the live referee that polls Codeforces for verdicts.

Both kinds of duel share one model: a match has two sides, each with one or more
members, and a list of problems. Every problem goes to the side whose member got
it Accepted first. A 1v1 duel is simply a match with one player per side and one
problem.
"""
import asyncio
import random
import time

import discord
from discord.ext import commands, tasks

import cfapi
import database as db
from teams import MAX_TEAM_SIZE

CHALLENGE_TIMEOUT = 120  # seconds to !accept
END_TIMEOUT = 60         # seconds to confirm !end
REFEREE_INTERVAL = 15    # seconds between verdict checks
JUDGING_GRACE = 30       # seconds after the time limit to wait for late verdicts
RECENT_SUBMISSIONS = 10  # submissions per player inspected on each check
MIN_RATING, MAX_RATING = 800, 3500
MAX_PROBLEMS = 5
MIN_MINUTES, MAX_MINUTES = 10, 180


def problem_key(problem):
    return (problem.get("contestId"), problem.get("index"))


def fmt_duration(seconds):
    minutes, seconds = divmod(max(0, int(seconds)), 60)
    return f"{minutes}m {seconds}s"


def problem_link(p):
    return f"https://codeforces.com/contest/{p['key'][0]}/problem/{p['key'][1]}"


class Duel(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        # channel_id -> match (status "pending", "starting" or "live")
        self.matches = {}
        self.duel_referee.start()

    def cog_unload(self):
        self.duel_referee.cancel()

    # ------------------------------------------
    # Helpers
    # ------------------------------------------
    def user_busy(self, user_id):
        return any(self.side_of(m, user_id) is not None for m in self.matches.values())

    def team_busy(self, team_name):
        name = team_name.lower()
        return any(s["team"] and s["team"].lower() == name for m in self.matches.values() for s in m["sides"])

    @staticmethod
    def side_of(match, user_id):
        for i, side in enumerate(match["sides"]):
            if any(uid == user_id for uid, _ in side["members"]):
                return i
        return None

    @staticmethod
    def scores(match):
        return [sum(1 for p in match["problems"] if p["solved_by"] and p["solved_by"]["side"] == i) for i in (0, 1)]

    async def expire_challenge(self, channel, match):
        await asyncio.sleep(CHALLENGE_TIMEOUT)
        if self.matches.get(channel.id) is match and match["status"] == "pending":
            del self.matches[channel.id]
            await channel.send(f"⌛ **{match['sides'][1]['name']}** didn't accept within 2 minutes. The challenge has been cancelled.")

    async def pick_problems(self, ratings, handles):
        """One random problem per rating that none of the players has already solved."""
        problemset = await cfapi.fetch_problemset()
        solved_keys, solved_names = set(), set()
        for handle in handles:
            for sub in await cfapi.fetch_submissions(handle):
                if sub.get("verdict") == "OK":
                    solved_keys.add(problem_key(sub["problem"]))
                    solved_names.add(sub["problem"]["name"])

        chosen = []
        for rating in ratings:
            fresh = [
                p for p in problemset
                if p.get("rating") == rating and "contestId" in p
                and "*special" not in p.get("tags", [])
                and problem_key(p) not in solved_keys and p["name"] not in solved_names
                and all(p["name"] != c["name"] for c in chosen)
            ]
            if not fresh:
                return None
            p = random.choice(fresh)
            chosen.append({"key": problem_key(p), "name": p["name"], "rating": rating, "solved_by": None})
        return chosen

    def validate_ratings(self, rating, count):
        top = rating + 100 * (count - 1)
        if rating % 100 or rating < MIN_RATING or top > MAX_RATING:
            if count == 1:
                return f"❌ Rating must be a multiple of 100 between {MIN_RATING} and {MAX_RATING}."
            return (f"❌ With {count} problems the ratings run from {rating} to {top}; "
                    f"they must be multiples of 100 between {MIN_RATING} and {MAX_RATING}.")
        return None

    async def open_challenge(self, ctx, match, announcement):
        self.matches[ctx.channel.id] = match
        await ctx.send(announcement)
        match["timer"] = asyncio.create_task(self.expire_challenge(ctx.channel, match))

    def scoreboard_embed(self, match, title, color):
        a, b = match["sides"]
        team = match["kind"] == "team"
        embed = discord.Embed(title=title, color=color)
        lines = []
        for i, p in enumerate(match["problems"], 1):
            line = f"**[{f'P{i}: ' if team else ''}{p['name']}]({problem_link(p)})** — {p['rating']}"
            s = p["solved_by"]
            if s:
                line += f"\n  ✅ {match['sides'][s['side']]['name']} (`{s['handle']}`, {fmt_duration(s['time'] - match['start_time'])})"
            lines.append(line)
        embed.description = "\n".join(lines)
        for side in (a, b):
            members = "\n".join(f"<@{uid}> (`{h}`)" for uid, h in side["members"])
            embed.add_field(name=side["name"], value=members, inline=True)
        if team:
            sa, sb = self.scores(match)
            embed.add_field(name="Score", value=f"**{a['name']} {sa} – {sb} {b['name']}**", inline=False)
        if match["duration"]:
            left = match["start_time"] + match["duration"] - time.time()
            embed.set_footer(text=f"Time left: {fmt_duration(left)}" if left > 0 else "Time is up — waiting for final verdicts.")
        else:
            embed.set_footer(text="The referee is watching. First to get an 'Accepted' verdict wins!")
        return embed

    # ------------------------------------------
    # Challenges
    # ------------------------------------------
    @commands.command(name="duel")
    async def initiate_duel(self, ctx, opponent: discord.Member, rating: int = 1200):
        """Challenge another user to a 1v1 Codeforces duel at a specific rating."""
        p = ctx.clean_prefix
        if ctx.author == opponent:
            return await ctx.send("❌ You cannot duel yourself!")
        if opponent.bot:
            return await ctx.send("❌ You cannot duel a bot!")
        error = self.validate_ratings(rating, 1)
        if error:
            return await ctx.send(error)
        if ctx.channel.id in self.matches:
            return await ctx.send("❌ There is already a duel or pending challenge in this channel! Wait for it to finish.")
        if self.user_busy(ctx.author.id):
            return await ctx.send("❌ You are already in a duel or have a pending challenge.")
        if self.user_busy(opponent.id):
            return await ctx.send(f"❌ {opponent.mention} is already in a duel or has a pending challenge.")

        challenger_handle = db.get_cf_handle(ctx.author.id)
        opponent_handle = db.get_cf_handle(opponent.id)
        if not challenger_handle:
            return await ctx.send(f"❌ You need to link your Codeforces account first! Use `{p}link <handle>`")
        if not opponent_handle:
            return await ctx.send(f"❌ {opponent.mention} hasn't linked their Codeforces account yet!")

        match = {
            "kind": "1v1",
            "status": "pending",
            "sides": [
                {"name": ctx.author.display_name, "team": None, "members": [(ctx.author.id, challenger_handle)]},
                {"name": opponent.display_name, "team": None, "members": [(opponent.id, opponent_handle)]},
            ],
            "ratings": [rating],
            "duration": None,
        }
        await self.open_challenge(ctx, match, (
            f"⚔️ {opponent.mention}, you have been challenged to a **{rating}-rated** duel by {ctx.author.mention}!\n"
            f"Type `{p}accept` in this channel within **2 minutes** to begin, or `{p}decline` to refuse."
        ))

    @commands.command(name="teamduel")
    async def initiate_team_duel(self, ctx, opponent_team: str, rating: int = 1200, problems: int = 3, minutes: int = 45):
        """Challenge another team: `problems` problems rated rating, rating+100, ... within `minutes`."""
        p = ctx.clean_prefix
        my_team = db.get_user_team(ctx.author.id)
        if not my_team:
            return await ctx.send(f"❌ You need to be in a team first. Use `{p}team create <name>` or `{p}team join <name>`.")
        their_team = db.get_team_name(opponent_team)
        if not their_team:
            return await ctx.send(f"❌ There is no team called `{opponent_team}`.")
        if their_team == my_team:
            return await ctx.send("❌ Your team cannot duel itself!")
        if not 1 <= problems <= MAX_PROBLEMS:
            return await ctx.send(f"❌ A team duel has between 1 and {MAX_PROBLEMS} problems.")
        if not MIN_MINUTES <= minutes <= MAX_MINUTES:
            return await ctx.send(f"❌ The time limit must be between {MIN_MINUTES} and {MAX_MINUTES} minutes.")
        error = self.validate_ratings(rating, problems)
        if error:
            return await ctx.send(error)
        if ctx.channel.id in self.matches:
            return await ctx.send("❌ There is already a duel or pending challenge in this channel! Wait for it to finish.")

        sides = []
        for team in (my_team, their_team):
            members = db.get_team_members(team)
            if len(members) > MAX_TEAM_SIZE:
                return await ctx.send(f"❌ **{team}** has more than {MAX_TEAM_SIZE} members.")
            busy = [uid for uid, _ in members if self.user_busy(uid)]
            if busy or self.team_busy(team):
                return await ctx.send(f"❌ **{team}** (or one of its members) is already in a duel or has a pending challenge.")
            sides.append({"name": team, "team": team, "members": members})

        match = {
            "kind": "team",
            "status": "pending",
            "sides": sides,
            "ratings": [rating + 100 * i for i in range(problems)],
            "duration": minutes * 60,
        }
        pings = " ".join(f"<@{uid}>" for uid, _ in sides[1]["members"])
        rating_text = f"{rating}" if problems == 1 else f"{rating}–{match['ratings'][-1]}"
        await self.open_challenge(ctx, match, (
            f"🛡️ {pings}\n**{my_team}** challenges **{their_team}** to a team duel: "
            f"**{problems} problem{'s' if problems > 1 else ''}** rated {rating_text}, **{minutes} minutes**.\n"
            f"Any member of **{their_team}** can type `{p}accept` within **2 minutes** to begin, or `{p}decline` to refuse."
        ))

    @commands.command(name="accept")
    async def accept_duel(self, ctx):
        """Accept the challenge waiting for you (or your team) in this channel."""
        match = self.matches.get(ctx.channel.id)
        if not match or match["status"] != "pending" or self.side_of(match, ctx.author.id) != 1:
            return await ctx.send("❌ There is no challenge waiting for you in this channel.")

        match["status"] = "starting"  # keeps the channel and players reserved while we fetch
        handles = [h for side in match["sides"] for _, h in side["members"]]
        msg = await ctx.send("✅ Challenge accepted! Picking problems none of you has solved...")
        try:
            problems = await self.pick_problems(match["ratings"], handles)
        except cfapi.CFAPIError as e:
            self.matches.pop(ctx.channel.id, None)
            return await msg.edit(content=f"❌ Failed to fetch problems from Codeforces: {e}")

        if self.matches.get(ctx.channel.id) is not match:
            return
        if not problems:
            del self.matches[ctx.channel.id]
            return await msg.edit(content="❌ Could not find enough unsolved problems at those ratings.")

        match.update(status="live", problems=problems, start_time=int(time.time()))
        title = "⚔️ MATCH STARTED ⚔️" if match["kind"] == "1v1" else "🛡️ TEAM DUEL STARTED 🛡️"
        await msg.edit(content=None, embed=self.scoreboard_embed(match, title, discord.Color.red()))

    @commands.command(name="decline")
    async def decline_duel(self, ctx):
        """Decline a challenge sent to you, or withdraw one you sent."""
        match = self.matches.get(ctx.channel.id)
        if not match or match["status"] != "pending" or self.side_of(match, ctx.author.id) is None:
            return await ctx.send("❌ There is no pending challenge involving you in this channel.")
        del self.matches[ctx.channel.id]
        await ctx.send("🚫 The challenge has been cancelled.")

    @commands.command(name="end")
    async def mutually_end_duel(self, ctx):
        """Propose (or confirm) a mutual cancellation of an ongoing duel."""
        match = self.matches.get(ctx.channel.id)
        if not match or match["status"] != "live":
            return await ctx.send("❌ There is no active duel in this channel to end.")
        side = self.side_of(match, ctx.author.id)
        if side is None:
            return await ctx.send("❌ You are not participating in the current duel.")

        other = match["sides"][1 - side]
        request = match.get("end_request")
        now = time.monotonic()
        if request and now - request[1] <= END_TIMEOUT:
            if request[0] != side:
                del self.matches[ctx.channel.id]
                return await ctx.send("🛑 **Duel Mutually Cancelled.** The referee has stopped watching. Ratings are unchanged.")
            return await ctx.send(f"⏳ Your side already proposed ending the duel. Waiting for **{other['name']}**.")

        match["end_request"] = (side, now)
        pings = " ".join(f"<@{uid}>" for uid, _ in other["members"])
        await ctx.send(
            f"⚠️ {pings}, {ctx.author.mention} wants to mutually end the match early.\n"
            f"Type `{ctx.clean_prefix}end` within **{END_TIMEOUT} seconds** to agree and cancel the duel."
        )

    @commands.command(name="status")
    async def match_status(self, ctx):
        """Show the scoreboard of the duel in this channel."""
        match = self.matches.get(ctx.channel.id)
        if not match or match["status"] != "live":
            return await ctx.send("❌ There is no active duel in this channel.")
        await ctx.send(embed=self.scoreboard_embed(match, "📊 Live Scoreboard", discord.Color.blurple()))

    # ==========================================
    # THE LIVE REFEREE ENGINE
    # ==========================================
    def result(self, match, now):
        """None while the match goes on; otherwise 0 or 1 (winning side) or "draw"."""
        sa, sb = self.scores(match)
        remaining = sum(1 for p in match["problems"] if not p["solved_by"])
        expired = match["duration"] and now >= match["start_time"] + match["duration"] + JUDGING_GRACE
        # Over when every problem is taken, time is up, or the leader can no longer be caught.
        if not (remaining == 0 or expired or abs(sa - sb) > remaining):
            return None
        if sa != sb:
            return 0 if sa > sb else 1
        # Equal score: lower total solve time wins (like ICPC penalty).
        penalty = [
            sum(p["solved_by"]["time"] - match["start_time"] for p in match["problems"]
                if p["solved_by"] and p["solved_by"]["side"] == i)
            for i in (0, 1)
        ]
        if penalty[0] == penalty[1]:
            return "draw"
        return 0 if penalty[0] < penalty[1] else 1

    async def check_match(self, channel_id, match):
        deadline = match["start_time"] + match["duration"] if match["duration"] else float("inf")
        claims = []
        for side_idx, side in enumerate(match["sides"]):
            for uid, handle in side["members"]:
                for s in await cfapi.fetch_submissions(handle, count=RECENT_SUBMISSIONS):
                    t = s["creationTimeSeconds"]
                    if s.get("verdict") != "OK" or not match["start_time"] <= t <= deadline:
                        continue
                    for pi, p in enumerate(match["problems"]):
                        # Name match also catches the Div. 1 / Div. 2 copy of the same problem.
                        if not p["solved_by"] and (problem_key(s["problem"]) == p["key"] or s["problem"]["name"] == p["name"]):
                            claims.append((t, s["id"], side_idx, uid, handle, pi))

        # The duel may have been ended with !end while we were waiting on the API.
        if self.matches.get(channel_id) is not match:
            return

        new_solves = []
        for t, _, side_idx, uid, handle, pi in sorted(claims):
            p = match["problems"][pi]
            if not p["solved_by"]:
                p["solved_by"] = {"side": side_idx, "uid": uid, "handle": handle, "time": t}
                new_solves.append((pi, p))

        outcome = self.result(match, time.time())
        if not new_solves and outcome is None:
            return
        channel = self.bot.get_channel(channel_id) or await self.bot.fetch_channel(channel_id)

        if match["kind"] == "1v1":
            if outcome is None:
                return
            del self.matches[channel_id]
            s = match["problems"][0]["solved_by"]
            return await channel.send(
                f"🏆 🏁 **DUEL OVER!** 🏁 🏆\n<@{s['uid']}> (`{s['handle']}`) solved "
                f"**{match['problems'][0]['name']}** first!\n⏱️ **Time taken:** {fmt_duration(s['time'] - match['start_time'])}"
            )

        a, b = match["sides"]
        if new_solves:
            sa, sb = self.scores(match)
            lines = [
                f"✅ **{match['sides'][p['solved_by']['side']]['name']}** — <@{p['solved_by']['uid']}> solved "
                f"**P{pi + 1}: {p['name']}** (+{fmt_duration(p['solved_by']['time'] - match['start_time'])})"
                for pi, p in new_solves
            ]
            lines.append(f"Score: **{a['name']} {sa} – {sb} {b['name']}**")
            await channel.send("\n".join(lines))

        if outcome is None:
            return
        del self.matches[channel_id]
        score_a = 0.5 if outcome == "draw" else 1 - outcome
        changes = db.record_team_result(a["team"], b["team"], score_a)
        sa, sb = self.scores(match)
        if outcome == "draw":
            headline = f"🤝 **TEAM DUEL OVER — DRAW!** {a['name']} {sa} – {sb} {b['name']}"
        else:
            winner, loser = match["sides"][outcome], match["sides"][1 - outcome]
            headline = (f"🏆 🏁 **TEAM DUEL OVER!** 🏁 🏆\n**{winner['name']}** beats **{loser['name']}** "
                        f"{max(sa, sb)} – {min(sa, sb)}!")
        rating_lines = [f"{name}: {old} → {new} ({new - old:+d})" for name, (old, new) in changes.items()]
        await channel.send("\n".join([headline, *rating_lines]))
        final = self.scoreboard_embed(match, "📊 Final Scoreboard", discord.Color.green())
        final.set_footer(text="GG!")
        await channel.send(embed=final)

    @tasks.loop(seconds=REFEREE_INTERVAL)
    async def duel_referee(self):
        """Polls Codeforces every 15 seconds for Accepted verdicts on every live duel."""
        for channel_id, match in list(self.matches.items()):
            if match["status"] != "live":
                continue
            try:
                await self.check_match(channel_id, match)
            except Exception as e:
                print(f"Error checking duel in channel {channel_id}: {e}")

    @duel_referee.before_loop
    async def before_referee(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(Duel(bot))
