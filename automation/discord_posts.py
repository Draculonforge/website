"""Weekly DRACULON-World announcements. Preview by default; --send posts once."""
import argparse
from datetime import date, datetime, time, timedelta
import json
import os
from pathlib import Path
import re
import sys
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from zoneinfo import ZoneInfo

CENTRAL = ZoneInfo('America/Chicago')
def load_community():
    return json.loads(Path(__file__).with_name('community.json').read_text(encoding='utf-8'))


def sunday_for(day):
    return day - timedelta(days=(day.weekday() + 1) % 7)

def moony_plays(day):
    rotation = load_community()['rotation']
    anchor = date.fromisoformat(rotation['anchor'])
    return day >= anchor and (day - anchor).days % rotation['interval_days'] == 0

def start_time(day, clock):
    return int(datetime.combine(day, time.fromisoformat(clock), CENTRAL).timestamp())

def base_payload(title, description):
    return {
        'username': 'Draculon Council',
        'allowed_mentions': {'parse': []},
        'embeds': [{'title': title, 'description': description,
                    'color': 9431584, 'author': {'name': 'DRACULON-World'}}],
    }

def game_payload(day, community=None):
    sunday = sunday_for(day)
    saturday = sunday + timedelta(days=6)
    lines = ['All game dates and times display in your local timezone.', '']
    community = community or load_community()
    for game in community['games']:
        session = sunday + timedelta(days=game['day'])
        clock, title, dm = game['time'], game['title'], game['dm']
        stamp = start_time(session, clock)
        end = f" – <t:{start_time(session, game['end'])}:t>" if game.get('end') else ''
        when = f'<t:{stamp}:F>{end}'
        resumes = date.fromisoformat(game['resume']) if game.get('resume') else None
        if resumes and session < resumes:
            when = f'On hold. Resumes <t:{start_time(resumes, clock)}:F>'
        if game.get('cancel') == session.isoformat():
            when = 'Cancelled this week'
        lines.extend([f'**{title}**', when, f'DM: {dm or "To be confirmed"}'])
        lines.extend(game.get('notes', []))
        lines.append('')
    rotation = community['rotation']
    anchor = date.fromisoformat(rotation['anchor'])
    interval = rotation['interval_days']
    title, dm, clock = rotation['title'], rotation['dm'], rotation['time']
    if rotation.get('cancel') == saturday.isoformat():
        lines.extend([f'**{title} — cancelled this Saturday**', f'DM: {dm}', ''])
    elif saturday >= anchor and (saturday - anchor).days % interval == 0:
        stamp = start_time(saturday, clock)
        lines.extend([f'**{title} — this Saturday**', f'<t:{stamp}:F>', f'DM: {dm}', ''])
    else:
        next_game = anchor if saturday < anchor else saturday + timedelta(days=interval - (saturday - anchor).days % interval)
        stamp = start_time(next_game, clock)
        lines.extend([f'**{title} — no session this Saturday**',
                      f'Next session: <t:{stamp}:F>', f'DM: {dm}', ''])
    lines.extend(['**PLAY-BY-POST**', *community['play_by_post']])
    return base_payload(f'Weekly Games • {sunday:%b %d} – {saturday:%b %d, %Y}', '\n'.join(lines))

def council_payload():
    return base_payload('Meet the Council', load_community()['council_description'])

def send(payload, webhook):
    # Keep credentials out of logs and prevent accidental non-Discord destinations.
    if not re.fullmatch(r'https://discord\.com/api(?:/v\d+)?/webhooks/\d+/[A-Za-z0-9_.-]+', webhook):
        raise ValueError('Missing or invalid Discord webhook secret.')
    request = Request(webhook + '?wait=true', data=json.dumps(payload).encode(),
                      headers={'Content-Type': 'application/json', 'User-Agent': 'DraculonSchedule/1.0'},
                      method='POST')
    try:
        with urlopen(request, timeout=30) as response:
            result = json.load(response)
        if not result.get('id'):
            raise ValueError('Discord did not confirm a message ID. Check the channel before retrying.')
        print('Discord confirmed the post. Message ID:', result['id'])
        return result['id']
    except HTTPError as exc:
        raise ValueError(f'Discord returned HTTP {exc.code}. Check the channel before retrying.') from None
    except (URLError, TimeoutError, OSError):
        raise ValueError('Delivery could not be confirmed. Check Discord before retrying to avoid duplicates.') from None

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--kind', choices=['games', 'council'], required=True)
    parser.add_argument('--date', type=date.fromisoformat, help='Preview date, YYYY-MM-DD')
    parser.add_argument('--send', action='store_true')
    args = parser.parse_args()
    if args.send and args.date:
        parser.error('--date is for previews only')
    day = args.date or datetime.now(CENTRAL).date()
    # Do not resend on a GitHub job rerun; manual fresh runs are deliberate resends.
    if args.send and int(os.getenv('GITHUB_RUN_ATTEMPT', '1')) > 1:
        parser.error('Rerun posting blocked. Check Discord, then start a new manual run if needed.')
    event_path = os.getenv('GITHUB_EVENT_PATH')
    if args.send and os.getenv('GITHUB_EVENT_NAME') == 'schedule' and event_path:
        event = json.loads(Path(event_path).read_text())
        expected = 6 if args.kind == 'games' else 0
        if day.weekday() != expected:
            parser.error('Scheduled run arrived on the wrong day; refusing a stale post.')
    payload = game_payload(day) if args.kind == 'games' else council_payload()
    if args.send:
        send(payload, os.getenv('DISCORD_WEBHOOK', ''))
    else:
        print(json.dumps(payload, ensure_ascii=True, indent=2))

if __name__ == '__main__':
    try:
        main()
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
