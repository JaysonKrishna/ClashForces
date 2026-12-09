import asyncio
import random
import time

import discord
from discord.ext import commands, tasks

import cfapi
from database import get_cf_handle

CHALLENGE_TIMEOUT = 120  # seconds the opponent has to !accept
END_TIMEOUT = 60         # seconds the other player has to confirm !end
REFEREE_INTERVAL = 15    # seconds between verdict checks
RECENT_SUBMISSIONS = 10  # submissions per player inspected on each check
MIN_RATING, MAX_RATING = 800, 3500


def problem_key(problem):
    return (problem.get("contestId"), problem.get("index"))


class Duel(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        # channel_id -> pending challenge waiting for !accept
        self.pending = {}
        # channel_id -> duel being set up ("starting") or played ("live")
        self.active_duels = {}
        self.duel_referee.start()

    def cog_unload(self):
        self.duel_referee.cancel()

    # ------------------------------------------
    # Helpers
    # ------------------------------------------
    def channel_busy(self, channel_id):
        return channel_id in self.pending or channel_id in self.active_duels

    def user_busy(self, user_id):
        for c in self.pending.values():
            if user_id in (c["p1_id"], c["p2_id"]):
                return True
        for d in self.active_duels.values():
            if user_id in (d["p1_id"], d["p2_id"]):
                return True
        return False

    async def expire_challenge(self, channel, challenge):
        await asyncio.sleep(CHALLENGE_TIMEOUT)
        if self.pending.get(channel.id) is challenge:
            del self.pending[channel.id]
            await channel.send(
                f"⌛ <@{challenge['p2_id']}> didn't respond within 2 minutes. The duel has been cancelled."
            )

    async def pick_problem(self, rating, handles):
        """Random problem at `rating` that none of the players has already solved."""
        problems = [
            p for p in await cfapi.fetch_problemset()
            if p.get("rating") == rating and "contestId" in p and "*special" not in p.get("tags", [])
        ]
        solved_keys, solved_names = set(), set()
        for handle in handles:
            for sub in await cfapi.fetch_submissions(handle):
                if sub.get("verdict") == "OK":
                    solved_keys.add(problem_key(sub["problem"]))
                    solved_names.add(sub["problem"]["name"])
        fresh = [p for p in problems if problem_key(p) not in solved_keys and p["name"] not in solved_names]
        return random.choice(fresh) if fresh else None

    # ------------------------------------------
    # Commands
    # ------------------------------------------
    @commands.command(name="duel")
    async def initiate_duel(self, ctx, opponent: discord.Member, rating: int = 1200):
        """Challenge another user to a Codeforces duel at a specific rating."""
        p = ctx.clean_prefix
        if ctx.author == opponent:
            return await ctx.send("❌ You cannot duel yourself!")
        if opponent.bot:
            return await ctx.send("❌ You cannot duel a bot!")
        if rating % 100 or not MIN_RATING <= rating <= MAX_RATING:
            return await ctx.send(f"❌ Rating must be a multiple of 100 between {MIN_RATING} and {MAX_RATING}.")
        if self.channel_busy(ctx.channel.id):
            return await ctx.send("❌ There is already a duel or pending challenge in this channel! Wait for it to finish.")
        if self.user_busy(ctx.author.id):
            return await ctx.send("❌ You are already in a duel or have a pending challenge.")
        if self.user_busy(opponent.id):
            return await ctx.send(f"❌ {opponent.mention} is already in a duel or has a pending challenge.")

        challenger_handle = get_cf_handle(ctx.author.id)
        opponent_handle = get_cf_handle(opponent.id)
        if not challenger_handle:
            return await ctx.send(f"❌ You need to link your Codeforces account first! Use `{p}link <handle>`")
        if not opponent_handle:
            return await ctx.send(f"❌ {opponent.mention} hasn't linked their Codeforces account yet!")

        challenge = {
            "p1_id": ctx.author.id,
            "p1_handle": challenger_handle,
            "p2_id": opponent.id,
            "p2_handle": opponent_handle,
            "rating": rating,
        }
        self.pending[ctx.channel.id] = challenge
        await ctx.send(
            f"⚔️ {opponent.mention}, you have been challenged to a **{rating}-rated** duel by {ctx.author.mention}!\n"
            f"Type `{p}accept` in this channel within **2 minutes** to begin, or `{p}decline` to refuse."
        )
        challenge["timer"] = asyncio.create_task(self.expire_challenge(ctx.channel, challenge))

    @commands.command(name="accept")
    async def accept_duel(self, ctx):
        """Accept the duel challenge waiting for you in this channel."""
        challenge = self.pending.get(ctx.channel.id)
        if not challenge or challenge["p2_id"] != ctx.author.id:
            return await ctx.send("❌ There is no challenge waiting for you in this channel.")

        # Move the challenge to active right away so the channel stays reserved while we fetch.
        del self.pending[ctx.channel.id]
        duel = dict(challenge, status="starting")
        self.active_duels[ctx.channel.id] = duel
        rating = duel["rating"]

        msg = await ctx.send(f"✅ Duel accepted! Fetching a {rating}-rated problem neither of you has solved...")
        try:
            problem = await self.pick_problem(rating, [duel["p1_handle"], duel["p2_handle"]])
        except cfapi.CFAPIError as e:
            self.active_duels.pop(ctx.channel.id, None)
            return await msg.edit(content=f"❌ Failed to fetch a problem from Codeforces: {e}")

        if self.active_duels.get(ctx.channel.id) is not duel:
            return  # cancelled while we were fetching
        if not problem:
            del self.active_duels[ctx.channel.id]
            return await msg.edit(content=f"❌ Could not find an unsolved problem with a rating of {rating}.")

        problem_link = f"https://codeforces.com/contest/{problem['contestId']}/problem/{problem['index']}"
        embed = discord.Embed(
            title="⚔️ MATCH STARTED ⚔️",
            description=f"**[{problem['name']}]({problem_link})**\nRating: {rating}",
            color=discord.Color.red(),
        )
        embed.add_field(name="Challenger", value=f"<@{duel['p1_id']}>\n(`{duel['p1_handle']}`)", inline=True)
        embed.add_field(name="Opponent", value=f"<@{duel['p2_id']}>\n(`{duel['p2_handle']}`)", inline=True)
        embed.set_footer(text="The referee is watching. First to get an 'Accepted' verdict wins!")

        duel.update(
            status="live",
            target_key=problem_key(problem),
            target_problem=problem["name"],
            start_time=int(time.time()),
        )
        await msg.edit(content=None, embed=embed)

    @commands.command(name="decline")
    async def decline_duel(self, ctx):
        """Decline a challenge sent to you, or withdraw one you sent."""
        challenge = self.pending.get(ctx.channel.id)
        if not challenge or ctx.author.id not in (challenge["p1_id"], challenge["p2_id"]):
            return await ctx.send("❌ There is no pending challenge involving you in this channel.")
        del self.pending[ctx.channel.id]
        await ctx.send("🚫 The challenge has been cancelled.")

    @commands.command(name="end")
    async def mutually_end_duel(self, ctx):
        """Propose (or confirm) a mutual cancellation of an ongoing duel."""
        duel = self.active_duels.get(ctx.channel.id)
        if not duel or duel["status"] != "live":
            return await ctx.send("❌ There is no active duel in this channel to end.")
        if ctx.author.id not in (duel["p1_id"], duel["p2_id"]):
            return await ctx.send("❌ You are not participating in the current duel.")

        opponent_id = duel["p2_id"] if ctx.author.id == duel["p1_id"] else duel["p1_id"]
        request = duel.get("end_request")
        now = time.monotonic()

        if request and request[0] == opponent_id and now - request[1] <= END_TIMEOUT:
            del self.active_duels[ctx.channel.id]
            return await ctx.send("🛑 **Duel Mutually Cancelled.** The referee has stopped watching.")
        if request and request[0] == ctx.author.id and now - request[1] <= END_TIMEOUT:
            return await ctx.send(f"⏳ You already proposed ending the duel. Waiting for <@{opponent_id}>.")

        duel["end_request"] = (ctx.author.id, now)
        await ctx.send(
            f"⚠️ <@{opponent_id}>, {ctx.author.mention} wants to mutually end the match early.\n"
            f"Type `{ctx.clean_prefix}end` within **{END_TIMEOUT} seconds** to agree and cancel the duel."
        )

    # ==========================================
    # THE LIVE REFEREE ENGINE
    # ==========================================
    def first_accepted(self, submissions, duel):
        """Earliest accepted submission on the duel problem made after the duel started."""
        hits = [
            s for s in submissions
            if s.get("verdict") == "OK"
            and s["creationTimeSeconds"] >= duel["start_time"]
            and (problem_key(s["problem"]) == duel["target_key"] or s["problem"]["name"] == duel["target_problem"])
        ]
        return min(hits, key=lambda s: (s["creationTimeSeconds"], s["id"])) if hits else None

    @tasks.loop(seconds=REFEREE_INTERVAL)
    async def duel_referee(self):
        """Polls Codeforces every 15 seconds to see if anyone solved their duel problem."""
        for channel_id, duel in list(self.active_duels.items()):
            if duel["status"] != "live":
                continue
            try:
                winners = []
                for n in (1, 2):
                    subs = await cfapi.fetch_submissions(duel[f"p{n}_handle"], count=RECENT_SUBMISSIONS)
                    sub = self.first_accepted(subs, duel)
                    if sub:
                        winners.append((sub["creationTimeSeconds"], sub["id"], n))

                # The duel may have been ended with !end while we were waiting on the API.
                if not winners or self.active_duels.get(channel_id) is not duel:
                    continue

                # If both solved since the last check, the earlier submission wins.
                solved_at, _, n = min(winners)
                del self.active_duels[channel_id]

                minutes, seconds = divmod(solved_at - duel["start_time"], 60)
                channel = self.bot.get_channel(channel_id) or await self.bot.fetch_channel(channel_id)
                await channel.send(
                    f"🏆 🏁 **DUEL OVER!** 🏁 🏆\n<@{duel[f'p{n}_id']}> (`{duel[f'p{n}_handle']}`) "
                    f"solved **{duel['target_problem']}** first!\n⏱️ **Time taken:** {minutes}m {seconds}s"
                )
            except Exception as e:
                print(f"Error checking duel in channel {channel_id}: {e}")

    @duel_referee.before_loop
    async def before_referee(self):
        await self.bot.wait_until_ready()


async def setup(bot):
    await bot.add_cog(Duel(bot))
