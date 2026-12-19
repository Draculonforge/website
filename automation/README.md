# DRACULON-World Discord announcements

Sunday games and Monday council posts at 3 AM America/Chicago.

Setup: create DISCORD_GAMES_WEBHOOK and DISCORD_COUNCIL_WEBHOOK as GitHub Actions repository secrets. Use channel-specific Discord webhooks. Never commit webhook URLs.

Automatic posts stay off until the repository Actions variable DISCORD_POSTING_ENABLED is set to true. First run manual previews with Send unchecked, then test each channel with Send checked. Remove the old Sapphire repeating rules before enabling this system.

GitHub scheduled jobs can be delayed or dropped. Public repository schedules are disabled after 60 days without repository activity; check Actions periodically.

Dates use Central time with daylight saving adjustments. Discord renders each game in the reader's local timezone. Moony's Saturday rotation starts October 3, 2026, every 14 days. Larry is an admin.

Tests: python -m unittest discover -s automation -v
Preview: python automation/discord_posts.py --kind games

Delivery failures are not automatically retried. Check the channel before a fresh manual run; reruns of the same run cannot post.

## Crimson Shield service

This branch adds a separate staff service. Static hosting by itself leaves the editor locked. The service imports community.json when creating its database. After that, saved edits and delivery history live in SQLite. The original GitHub workflow still reads the file and does not share this history. Never run both publishers for the same announcements.

### Local checks

From the repository root in a Python 3.12 virtual environment with system timezone data, run

```sh
python -m pip install -r automation/requirements.txt
python -m unittest discover -s automation -v
python automation/discord_posts.py --kind games
```

Tests use temporary databases and mock Discord. The CLI preview uses seed data.

### Configuration for a future rollout

* Serve the site and proxy only /shield/ to the API on the same HTTPS origin. A dedicated staff hostname with the same page and assets also works. Do not serve the database, environment files, or logs. Disable logging of callback query strings.
* Set SHIELD_ORIGIN to the exact HTTPS origin without trailing slash. Register its /shield/callback URL with the Discord OAuth application. Provide DISCORD_CLIENT_ID, DISCORD_CLIENT_SECRET, DISCORD_GUILD_ID and DISCORD_ROLE_IDS (comma-separated numeric role IDs). Any listed role grants full editor access. The app reads current membership on every data request using identify and guilds.members.read. It never assigns roles. Sessions expire after one hour.
* Set SHIELD_DB to an absolute persistent SQLite path outside the web root, accessible only by the service account. Protect backups like secrets because the database contains OAuth access tokens. Use a shared local disk for the API and scheduler, with a restrictive umask such as 077.
* From automation/, run `waitress-serve --listen=127.0.0.1:8080 admin:app`. Run `python shield.py` every minute from the same directory with the same database. The scheduler exits without sending unless SHIELD_POSTING_ENABLED=true. Keep that flag consistent across both processes. Only the scheduler needs DISCORD_GAMES_WEBHOOK, DISCORD_COUNCIL_WEBHOOK and DISCORD_EVENTS_WEBHOOK for the destinations used. GitHub secrets are not automatically available to this service.
* Before enabling delivery, verify sign-in and denied access with existing roles, check saved dates and destinations, and coordinate retirement of overlapping GitHub or Sapphire jobs. Both starter rules are paused. Saving enabled rules can queue immediate delivery if due within the last 15 minutes.
* Times are Central. Weekly jobs repeat from the start weekday, skip nonexistent spring-forward times and use the first occurrence at fall-back. Reminders use elapsed minutes. Older missed jobs expire without delivery. Each occurrence is claimed before posting. A crash can leave an unconfirmed record. Check Discord before scheduling a replacement. Editing a delivery time creates a new occurrence. Pausing or deleting a rule cannot recall a claimed post.
