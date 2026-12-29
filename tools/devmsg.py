#!/usr/bin/env python3
"""Dev's Message helper for Cushion Kings (GitHub Pages repo ck-pages).

Post a message (shows in the game within minutes, no app update):
  devmsg.py sprint-cars|late-models|both "Way to go, Zach, for setting a new track record on Long Chute!"
  devmsg.py both "Join me tonight at 7PM Pacific Time, code ABCD to race against me" --hours 3
  devmsg.py late-models "Race night tonight!" --until "2026-12-28T19:30-08:00"
Clear a message:
  devmsg.py sprint-cars|late-models|both --clear
Options:
  --hours N     keep it up for N hours after posting (default 4, the game's own default when expiresAt is null)
  --until ISO   keep it up until this time (ISO 8601 with offset, e.g. 2026-12-28T19:30-08:00)
  --platform P  only show on ios, android or web (comma list ok); default all platforms
  --no-push     write and commit only, do not push
  --dry-run     print the JSON that would be written, change nothing
Each post gets a new id, so players who read the previous message see the unread dot again.
"""
import argparse, json, os, secrets, subprocess, sys
from datetime import datetime, timedelta, timezone

REPO = os.environ.get('CK_PAGES_REPO', '/workspace/ck-pages')
GAMES = {'sprint-cars': ['sprint-cars'], 'late-models': ['late-models'], 'both': ['sprint-cars', 'late-models']}
MAX_LEN = 280

def git(*args, check=True):
    return subprocess.run(['git', '-C', REPO, *args], check=check, text=True, capture_output=True)

def iso(dt):
    return dt.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace('+00:00', 'Z')

def main():
    ap = argparse.ArgumentParser(description="Post or clear the Dev's Message in Cushion Kings.", usage=__doc__)
    ap.add_argument('game', choices=list(GAMES))
    ap.add_argument('text', nargs='?', help='message text, up to %d characters; use \\n for a line break' % MAX_LEN)
    ap.add_argument('--clear', action='store_true')
    g = ap.add_mutually_exclusive_group()
    g.add_argument('--hours', type=float)
    g.add_argument('--until')
    ap.add_argument('--platform')
    ap.add_argument('--no-push', action='store_true')
    ap.add_argument('--dry-run', action='store_true')
    a = ap.parse_args()

    if a.clear:
        if a.text or a.hours is not None or a.until or a.platform:
            ap.error('--clear takes no message text or time options')
        data = {}
    else:
        if not a.text or not a.text.strip():
            ap.error('give the message text, or use --clear')
        text = a.text.replace('\\n', '\n').replace('\r\n', '\n').strip()
        if len(text) > MAX_LEN:
            ap.error('message is %d characters; the limit is %d' % (len(text), MAX_LEN))
        now = datetime.now(timezone.utc)
        if a.until:
            try:
                until = datetime.fromisoformat(a.until.replace('Z', '+00:00'))
            except ValueError:
                ap.error('--until must be ISO 8601, e.g. 2026-12-28T19:30-08:00')
            if until.tzinfo is None:
                ap.error('--until needs a time zone offset, e.g. -08:00')
            if until <= now:
                ap.error('--until is in the past')
            exp = iso(until)
        elif a.hours is not None:
            if not (0 < a.hours <= 168):
                ap.error('--hours must be between 0 and 168')
            exp = iso(now + timedelta(hours=a.hours))
        else:
            exp = None  # the game expires it 4 hours after postedAt
        data = {'id': now.strftime('%Y%m%dT%H%M%SZ') + '-' + secrets.token_hex(3), 'text': text, 'postedAt': iso(now), 'expiresAt': exp}
        if a.platform:
            plats = [p.strip().lower() for p in a.platform.split(',') if p.strip()]
            bad = [p for p in plats if p not in ('ios', 'android', 'web', 'all')]
            if bad:
                ap.error('unknown platform: ' + ', '.join(bad))
            data['platform'] = plats if len(plats) > 1 else plats[0]

    body = json.dumps(data, indent=2, ensure_ascii=False) + '\n'
    if a.dry_run:
        for game in GAMES[a.game]:
            print('dev-message/%s.json:' % game)
            print(body)
        return 0

    paths = []
    for game in GAMES[a.game]:
        rel = os.path.join('dev-message', game + '.json')
        full = os.path.join(REPO, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, 'w', encoding='utf-8') as f:
            f.write(body)
        paths.append(rel)
    # Never build on a stale or diverged checkout: fetch, and if this branch is behind its upstream, fast-forward when clean.
    branch = git('rev-parse', '--abbrev-ref', 'HEAD').stdout.strip()
    f = git('fetch', '-q', 'origin', branch, check=False)
    if f.returncode:
        sys.stderr.write(f.stderr)
        print('Could not fetch origin; nothing committed. Check the network and try again.')
        return 1
    behind = git('rev-list', '--count', 'HEAD..origin/' + branch).stdout.strip()
    if behind != '0':
        ahead = git('rev-list', '--count', 'origin/' + branch + '..HEAD').stdout.strip()
        if ahead != '0':
            print('%s is %s commits ahead and %s behind origin/%s; not committing. Sync the repo first.' % (REPO, ahead, behind, branch))
            return 1
        ff = git('merge', '--ff-only', '-q', 'origin/' + branch, check=False)
        if ff.returncode:
            sys.stderr.write(ff.stdout + ff.stderr)
            print('Could not fast-forward %s to origin/%s (local changes in the way?); not committing.' % (REPO, branch))
            return 1
        for game in GAMES[a.game]:  # the fast-forward may have replaced the files just written
            full = os.path.join(REPO, 'dev-message', game + '.json')
            os.makedirs(os.path.dirname(full), exist_ok=True)
            with open(full, 'w', encoding='utf-8') as fh:
                fh.write(body)
    git('add', '--', *paths)
    if git('diff', '--cached', '--quiet', '--', *paths, check=False).returncode == 0:
        print('No change to commit.')
    else:
        verb = 'clear' if a.clear else 'post'
        msg = "Dev's Message: %s %s" % (verb, ' + '.join(GAMES[a.game]))
        ident = []
        if git('config', 'user.email', check=False).returncode or git('config', 'user.name', check=False).returncode:
            ident = ['-c', 'user.name=' + (git('log', '-1', '--format=%an').stdout.strip() or 'Cushion Kings'), '-c', 'user.email=' + (git('log', '-1', '--format=%ae').stdout.strip() or 'devmsg@localhost')]
        r = git(*ident, 'commit', '-m', msg, '--', *paths, check=False)
        if r.returncode:
            sys.stderr.write(r.stdout + r.stderr)
            return 1
        print('Committed:', git('rev-parse', '--short', 'HEAD').stdout.strip(), msg)
    if not a.no_push:
        r = git('push', 'origin', 'HEAD:' + branch, check=False)
        if r.returncode:
            sys.stderr.write(r.stdout + r.stderr)
            print('Push failed; the commit is saved locally. Run: git -C %s push' % REPO)
            return 1
        print('Pushed. Live in a few minutes at:')
    for rel in paths:
        print('  https://mattalansmith3-blip.github.io/cushion-kings/' + rel)
    print(body)
    return 0

if __name__ == '__main__':
    sys.exit(main())
