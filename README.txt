ROSEARCH - CLEAN REBUILD

FILES
- app.py: bot startup, discovery scanner, posting, CCU tracker, /forcescan, /graph
- config.py: environment variables
- database.py: SQLite persistence and migrations
- roblox_api.py: Roblox discovery and game data
- claims.py: claim tickets, outreach proof, /scout, /setmain
- deals.py: /gcrequest, staff review buttons, /leaderboard
- assistant.py: /scan and Gemini-powered mention assistant
- talent.py: persistent talent-hub application panel
- tickets.py: persistent ticket panel and private support tickets
- program.py: tracked scout referrals, acquisition records, and program announcement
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
The bot also uses the Talenthub guild ID `1556737624956211280`, main guild ID
`1585857401406623777`, and dev guild ID `1586097007116943423`.
Acquisition tickets are created under the `Tickets` category in the main
server. The bot reuses an existing category (case-insensitive name match) and
creates it only if none exists.

Under `---Gamebot---`, the bot renames `guide`, `games`, `new-games`,
`rising-games`, and `staff-reports` with emoji prefixes, and creates or renames
the discovery channels to `🔹・normal-games`, `🎮・tiny-games`, and
`⭐・priority-games`. The category is created if needed; ticket channels are
not modified. The bot must already be invited to that server with Manage
Channels, View Channels, Send Messages, Embed Links, and Attach Files.
The scanner runs every two minutes using RoMonitor's featured-experiences feed
(`https://romonitorstats.com/api/v1/stats/featured-games/get/`). It resolves
RoMonitor place IDs to Roblox universe IDs, then checks current details and
votes before routing eligible games. It can post up to `MAX_POSTS_PER_SCAN`
eligible games in each CCU channel per pass. It screens at 250+ CCU; 250–999
leads are preliminary only and require exceptional owner analytics before
advancing. Scan logs include RoMonitor entry and place-resolution counts.

Use `/ticketpanel` to post the acquisition intake panel. Its modal records the
game/link, owner contact, CCU history, analytics availability, and seller
interest; scouts add screenshots in the private ticket. Closed tickets are
archived for records. Category role permissions control staff access.
Claiming a game from any discovery channel creates a private channel under
`Tickets` with the outreach instructions. Scouts submit the owner's Discord ID
and screenshot together in that ticket within two hours; new leads no longer
create threads for claims.
`/talentpanel` is no longer available; existing talent application panels keep
working. New applications are posted to `TALENT_APPLICATION_CHANNEL_ID`, or
the current server's `#application-review` channel if no channel ID is set.
Staff with Manage Server or Manage Messages in the review channel can accept
or deny each application from its buttons; the decision is saved and the
applicant is notified by DM. Keep `#application-review` private to staff who
should see applicant details.

In the acquisitions server, scouts can use `/scout-invite` and
`/referral-submit`. Referrals stay pending until an executive checks the
invite, activity, and alt status in `/referral-queue`, then qualifies or rejects
them with `/referral-review`. `/scout-referrals` shows proposed cumulative
eligibility; this does not pay Robux. Use `/scout-program` to post the official
announcement, `/acquisition-queue` and `/acquisition-update` to review and
record milestones, and `/acquisition-dashboard` to view pipeline totals.
Acquisition decisions must progress through executive review, qualified
opportunity, terms approval, group-chat approval, and a finalized acquisition
before a reward can be approved or marked paid.
`/scout` includes individual referral and acquisition activity. These commands
do not create or change server roles. On startup, the bot removes only the
six talent skill roles listed by the talent application from the Talenthub and
main servers; it leaves those roles unchanged in the dev server. On each new
Talenthub join, it assigns the existing `Community Member` role. It does not
create roles or alter other roles. Give the bot Manage Roles and place its top
role above the skill roles in Talenthub/main and above `Community Member` in
Talenthub.

IMPORTANT
1. Enable Message Content Intent in the Discord Developer Portal for mention and DM proof handling.
2. Give the bot View Channel, Send Messages, Embed Links, Attach Files, Create Public Threads, Send Messages in Threads, and Read Message History permissions.
3. Enable Manage Server for staff who approve/deny GC requests.
   The bot needs Create Invite in acquisitions channels for `/scout-invite`;
   scouts need the same permission to use it. Staff need Manage Server for
   referral/acquisition reviews, dashboards, and announcement posting.
4. Do not commit DISCORD_TOKEN or GEMINI_API_KEY to GitHub.
5. Roblox discovery endpoints can change or rate-limit. If Roblox changes its public search API, the discovery method in roblox_api.py may need adjustment.
6. The 7-day chart range is illustrative, not a predictive model.
7. Keep the same persistent rosearch.db file between restarts if you want to retain scout points and history.
