ROSEARCH - CLEAN REBUILD

FILES
- app.py: bot startup, discovery scanner, posting, CCU tracker, /forcescan, /graph
- config.py: environment variables
- database.py: SQLite persistence and migrations
- roblox_api.py: Roblox discovery and game data
- claims.py: claim buttons, DM proof, /scout, /setmain
- deals.py: /gcrequest, staff review buttons, /leaderboard
- assistant.py: /scan and Gemini-powered mention assistant
- talent.py: persistent talent-hub application panel
- tickets.py: persistent ticket panel and private support tickets
- requirements.txt: dependencies

BOT-HOSTING STARTUP
Startup file: app.py
Python runtime: use a Python version supported by your host and the installed discord.py/aiohttp wheels.
Install dependencies from requirements.txt.

ENVIRONMENT VARIABLES
DISCORD_TOKEN
NORMAL_CHANNEL_ID
TINY_CHANNEL_ID
PRIORITY_CHANNEL_ID
GC_REVIEW_CHANNEL_ID
TALENT_APPLICATION_CHANNEL_ID
GEMINI_API_KEY
Optional: GEMINI_MODEL, DB_PATH, DISCOVERY_GUILD_ID, DISCOVERY_CATEGORY_NAME, SCAN_INTERVAL_MINUTES, CCU_TRACK_INTERVAL_MINUTES, MAX_POSTS_PER_SCAN

Under `---Gamebot---`, the bot renames `guide`, `games`, `new-games`,
`rising-games`, and `staff-reports` with emoji prefixes, and creates or renames
the discovery channels to `🔹・normal-games`, `🎮・tiny-games`, and
`⭐・priority-games`. The category is created if needed; ticket channels are
not modified. The bot must already be invited to that server with Manage
Channels, View Channels, Send Messages, Embed Links, Attach Files, and thread
permissions.
The scanner runs every two minutes, checks three rotating search terms per
pass, and can post up to `MAX_POSTS_PER_SCAN` eligible games in each CCU
channel per pass.

Use `/ticketpanel` to post a support panel. Its button creates one private
ticket per member under `---Gamebot---`; the opener or staff with Manage
Channels can close it. The category's existing role permissions determine
which staff can access tickets. Existing talent-application panels keep
working, but `/talentpanel` is no longer available.

IMPORTANT
1. Enable Message Content Intent in the Discord Developer Portal for mention and DM proof handling.
2. Give the bot View Channel, Send Messages, Embed Links, Attach Files, Create Public Threads, Send Messages in Threads, and Read Message History permissions.
3. Enable Manage Server for staff who approve/deny GC requests.
4. Do not commit DISCORD_TOKEN or GEMINI_API_KEY to GitHub.
5. Roblox discovery endpoints can change or rate-limit. If Roblox changes its public search API, the discovery method in roblox_api.py may need adjustment.
6. The 7-day chart range is illustrative, not a predictive model.
7. Keep the same persistent rosearch.db file between restarts if you want to retain scout points and history.
