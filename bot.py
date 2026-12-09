import asyncio
import traceback

import aiohttp
import discord
from discord.ext import commands

import cfapi
import config
from database import init_db

intents = discord.Intents.default()
intents.message_content = True

bot = commands.Bot(command_prefix=config.BOT_PREFIX, intents=intents)


@bot.event
async def on_ready():
    print(f"Logged in successfully as {bot.user.name}")
    print("ClashForces bot is online and ready!")
    print("------------------------------------")


@bot.event
async def on_command_error(ctx, error):
    if isinstance(error, commands.CommandNotFound):
        return
    if isinstance(error, (commands.MissingRequiredArgument, commands.BadArgument)):
        usage = f"{ctx.clean_prefix}{ctx.command.qualified_name} {ctx.command.signature}".strip()
        return await ctx.send(f"❌ {error}\nUsage: `{usage}`")
    if isinstance(error, commands.CommandInvokeError) and isinstance(error.original, cfapi.CFAPIError):
        return await ctx.send(f"❌ Codeforces API error: {error.original}")
    traceback.print_exception(type(error), error, error.__traceback__)
    await ctx.send("❌ Something went wrong while running that command.")


async def load_extensions():
    for extension in ['cflink', 'teams', 'duel', 'general']:
        try:
            await bot.load_extension(extension)
            print(f"Loaded extension: {extension}.py")
        except Exception as e:
            print(f"Failed to load extension {extension}.py: {e}")


async def main():
    init_db()
    print("Database initialized successfully.")

    async with aiohttp.ClientSession() as session, bot:
        cfapi.set_session(session)
        await load_extensions()
        await bot.start(config.BOT_TOKEN)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
