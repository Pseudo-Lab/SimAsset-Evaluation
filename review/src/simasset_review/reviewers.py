"""Optional reviewer selection for a shared login. A selection is not authentication."""
from dataclasses import dataclass, field
from datetime import timedelta
import hashlib
import json
import re
import secrets
import unicodedata

IDLE = timedelta(minutes=60)
MAX_AGE = timedelta(hours=8)


class InvalidSession(Exception):
    """The tab must discard its selection and ask again."""


def read_roster(path):
    """Validate a complete active roster before changing anything in the DB."""
    return parse_roster(json.loads(path.read_text(encoding='utf-8')))


def parse_roster(rows):
    """The same checks for a roster file and for the operator page."""
    if not isinstance(rows, list) or not rows:
        raise ValueError('활성 평가자 명단이 비어 있습니다.')
    roster = {}
    names = set()
    for row in rows:
        if not isinstance(row, dict) or row.keys() != {'reviewer_id', 'name'}:
            raise ValueError('각 항목에 reviewer_id와 name을 지정해주세요.')
        key, name = row['reviewer_id'], row['name']
        if not isinstance(key, str) or not re.fullmatch(r'[a-z0-9][a-z0-9_-]{0,63}', key):
            raise ValueError('평가자 ID는 영문 소문자 또는 숫자로 시작하는 1~64자의 영문 소문자, 숫자, _, -만 허용합니다.')
        if isinstance(name, str):
            name = unicodedata.normalize('NFC', name.strip())
        if not isinstance(name, str) or not name or not name.isprintable() or len(name) > 100:
            raise ValueError('표시 이름은 제어 문자 없이 1~100자로 지정해주세요.')
        if key in roster or name.casefold() in names:
            raise ValueError('중복된 평가자 ID 또는 표시 이름입니다.')
        roster[key] = name
        names.add(name.casefold())
    return roster


def configure(settings, roster):
    """None disables the pilot. Roster changes and revocation commit together."""
    with settings.connect() as conn:
        if not conn.execute("SELECT to_regclass('review.reviewer_settings') AS config").fetchone()['config']:
            raise ValueError('먼저 simasset-review init-db를 실행해주세요.')
        if roster is not None and not roster:
            raise ValueError('활성 평가자 명단이 비어 있습니다.')
        conn.execute('UPDATE reviewer_settings SET enabled=%s', (roster is not None,))
        conn.execute('DELETE FROM reviewer_sessions')
        conn.execute('UPDATE reviewers SET active=false')
        for key, name in (roster or {}).items():
            if conn.execute('SELECT 1 FROM reviewers WHERE name=%s AND reviewer_id<>%s', (name, key)).fetchone():
                raise ValueError('이미 다른 ID에 등록된 표시 이름입니다.')
            conn.execute('''INSERT INTO reviewers VALUES (%s,%s,true)
                ON CONFLICT (reviewer_id) DO UPDATE SET name=excluded.name, active=true''', (key, name))


def enabled(conn):
    # A pre-pilot installation can continue to serve and save without running init-db.
    if not conn.execute("SELECT to_regclass('review.reviewer_settings') AS config").fetchone()['config']:
        return False
    # Serialize changes to the roster with both kinds of judgment, across workers.
    return conn.execute('SELECT enabled FROM reviewer_settings FOR SHARE').fetchone()['enabled']


@dataclass(frozen=True)
class Selection:
    browser_id: str = ''
    token: str = field(default='', repr=False)

    @property
    def digest(self):
        return hashlib.sha256(self.token.encode()).hexdigest()

    def lock(self, conn):
        # A random, origin-scoped browser ID groups tabs for revocation only.
        # Each tab still needs a separate server-issued credential.
        if not re.fullmatch('[0-9a-f]{32}', self.browser_id):
            raise InvalidSession
        conn.execute('SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))', (self.browser_id,))

    def check(self, conn, *, touch=False):
        self.lock(conn)
        row = conn.execute('''SELECT reviewer_id, name, started_at, last_active_at, clock_timestamp() AS now
            FROM reviewer_sessions JOIN reviewers USING(reviewer_id)
            WHERE browser_id=%s AND token_hash=%s AND active FOR UPDATE OF reviewer_sessions''',
            (self.browser_id, self.digest)).fetchone()
        if not row:
            raise InvalidSession
        now = row['now']
        limit = row['started_at'] + MAX_AGE
        if now >= min(limit, row['last_active_at'] + IDLE):
            raise InvalidSession
        if touch:
            conn.execute('UPDATE reviewer_sessions SET last_active_at=%s WHERE token_hash=%s', (now, self.digest))
        expires = min(limit, (now if touch else row['last_active_at']) + IDLE)
        return {'reviewer_id': row['reviewer_id'], 'name': row['name'],
                'expires_in': (expires - now).total_seconds()}

    def start(self, conn, reviewer_id):
        if not enabled(conn):
            raise InvalidSession
        if self.token:
            self.check(conn)
        else:
            self.lock(conn)
        if not conn.execute('SELECT 1 FROM reviewers WHERE active AND reviewer_id=%s', (reviewer_id,)).fetchone():
            raise InvalidSession
        # A second tab may explicitly select the same reviewer. Switching people
        # invalidates all older tokens in this browser, even on a later switch back.
        conn.execute('''DELETE FROM reviewer_sessions WHERE
            (browser_id=%s AND (reviewer_id<>%s OR token_hash=%s))
            OR started_at <= clock_timestamp() - %s OR last_active_at <= clock_timestamp() - %s''',
            (self.browser_id, reviewer_id, self.digest, MAX_AGE, IDLE))
        new = Selection(self.browser_id, secrets.token_urlsafe(32))
        conn.execute('''INSERT INTO reviewer_sessions(token_hash,browser_id,reviewer_id)
            VALUES (%s,%s,%s)''', (new.digest, self.browser_id, reviewer_id))
        return {'token': new.token, 'session': new.check(conn)}

    def end(self, conn):
        if not enabled(conn):
            raise InvalidSession
        self.check(conn)
        conn.execute('DELETE FROM reviewer_sessions WHERE browser_id=%s', (self.browser_id,))

    def authorize(self, conn, name):
        """Called inside the judgment transaction. Keep the lock until commit."""
        if not enabled(conn):
            if self.token or self.browser_id:
                raise InvalidSession
            return None
        session = self.check(conn, touch=True)
        if name != session['name']:
            raise InvalidSession
        return session['reviewer_id']
