# ⚔️ ClashForces Bot

A custom Discord bot designed to bring competitive programming directly into your Discord server. Built with Python and `discord.py`, this bot connects to the official Codeforces API to track live problem-solving and host 1v1 and team coding duels.

## ✨ Features
* **Account Linking:** Securely link your Discord account to your Codeforces handle using an SQLite database.
* **Team Duels (`!teamduel`):** Teams of up to 4 race on a set of 1-5 problems (rated `rating`, `rating+100`, ...) under a time limit. Each problem goes to the first team to solve it; most problems wins, ties go to the lower total solve time.
* **Team Ratings:** Every team has an Elo rating (starting at 1500, K=32) and a win/loss/draw record, shown on the `!teams` leaderboard.
* **1v1 Duels (`!duel`):** Challenge server members to a race on a random Codeforces problem at a specific rating. 
* **Live Referee Tracking:** The bot runs an asynchronous background loop checking Codeforces every 15 seconds. It automatically detects when a player gets an "Accepted" verdict, calculates the exact time taken, and crowns the winner.
* **Fair Problem Picks:** The bot only picks problems that neither player has already solved.
* **Mutual Cancellation:** Safely cancel an ongoing duel if a problem is too difficult using the `!end` handshake.
* **Rate-Limit Safe:** All Codeforces API calls share one session and are throttled to 1 request every 2 seconds.

## 🛠️ Tech Stack
* Python 3.12
* `discord.py` (Bot Framework)
* `aiohttp` (Asynchronous API Requests)
* `sqlite3` (Database)

## 🚀 Setup
1. `pip install -r requirements.txt`
2. Copy `config_template.py` to `config.py` and put your bot token in `BOT_TOKEN`.
3. In the Discord Developer Portal, enable the **Message Content** intent for your bot.
4. `python bot.py`

## 📜 Commands
* `!link <handle>` - Link your Codeforces account.
* `!profile [@user]` - View linked Codeforces handles.
* `!duel <@user> [rating]` - Start a 1v1 race.
* `!accept` - Accept an incoming challenge (2-minute timeout).
* `!decline` - Refuse a challenge, or withdraw one you sent.
* `!end` - Propose (or confirm) cancelling an active duel.
* `!status` - Live scoreboard of the duel in this channel.
* `!team create <name>` / `!team join <name>` / `!team leave` - Manage your team.
* `!team [name]` - Show a team's rating, record and members.
* `!teams` - Team leaderboard.
* `!teamduel <team> [rating] [problems] [minutes]` - Challenge another team (defaults: 1200, 3 problems, 45 minutes).
* `!commands` - Display the help menu.