"""Load the decision rubric and link confirmed asset judgments to it."""
import json
from pathlib import Path
from uuid import UUID

from psycopg.types.json import Jsonb

RUBRIC_FILE = Path(__file__).with_name('rubric.json')
OTHER_REASON = 'other_observation'   # anything no rubric covers yet; needs a memo


def load_rubrics(conn):
    """Make review_rubrics match rubric.json. A rubric already used by a judgment cannot be removed."""
    data = json.loads(RUBRIC_FILE.read_text(encoding='utf-8'))
    version = data['rubric_version']
    for position, rubric in enumerate(data['rubrics'], 1):
        conn.execute("""INSERT INTO review_rubrics
            (rubric_version,rubric_id,position,category,name,criterion,threshold,tests,outcome,rules)
            VALUES (%(version)s,%(rubric_id)s,%(position)s,%(category)s,%(name)s,%(criterion)s,%(threshold)s,%(tests)s,%(outcome)s,%(rules)s)
            ON CONFLICT (rubric_version,rubric_id) DO UPDATE SET position=EXCLUDED.position,category=EXCLUDED.category,
            name=EXCLUDED.name,criterion=EXCLUDED.criterion,threshold=EXCLUDED.threshold,tests=EXCLUDED.tests,
            outcome=EXCLUDED.outcome,rules=EXCLUDED.rules""", {**rubric, 'version': version, 'position': position,
                'rules': Jsonb({key: rubric[key] for key in ('test_types', 'checks')})})
    conn.execute('DELETE FROM review_rubrics WHERE rubric_version=%s AND NOT rubric_id=ANY(%s)',
                 (version, [rubric['rubric_id'] for rubric in data['rubrics']]))


def has_rubric_schema(conn):
    # The app can start before init-db adds these tables.
    return conn.execute("SELECT to_regclass('review.asset_judgment_rubrics') IS NOT NULL AS ready").fetchone()['ready']


def rubric_options(conn):
    if not has_rubric_schema(conn):
        return []
    version = json.loads(RUBRIC_FILE.read_text(encoding='utf-8'))['rubric_version']
    return conn.execute("""SELECT rubric_id,name,criterion,outcome FROM review_rubrics
        WHERE rubric_version=%s ORDER BY position""", (version,)).fetchall()


def round_rubrics(conn, version):
    """Rubrics offered as reasons in a round: its own version, or the current file for older rounds."""
    fields = ('rubric_id', 'category', 'name', 'criterion', 'outcome')
    if has_rubric_schema(conn):
        rows = conn.execute("""SELECT rubric_id,category,name,criterion,outcome,to_jsonb(r)->'rules' AS rules
            FROM review_rubrics r WHERE rubric_version=%s ORDER BY position""", (version,)).fetchall()
        if rows and all(row['rules'] for row in rows):
            return [{**{field: row[field] for field in fields}, **row['rules']} for row in rows]
    data = json.loads(RUBRIC_FILE.read_text(encoding='utf-8'))
    return [{field: rubric[field] for field in (*fields, 'test_types', 'checks')} for rubric in data['rubrics']]


def attach_rubrics(conn, judgments):
    """Add the matched rubric names to each decision row that is about to be shown."""
    names = {}
    if judgments and has_rubric_schema(conn):
        for row in conn.execute("""SELECT m.judgment_id,r.name FROM asset_judgment_rubrics m
                JOIN review_rubrics r USING(rubric_version,rubric_id)
                WHERE m.judgment_id=ANY(%s) ORDER BY m.position""", ([j['judgment_id'] for j in judgments],)).fetchall():
            names.setdefault(row['judgment_id'], []).append(row['name'])
    for judgment in judgments:
        judgment['rubrics'] = names.get(judgment['judgment_id'], [])


def tag_judgments(settings, path, *, check_only=False):
    """Replace the rubrics of each listed asset's latest team decision; all or nothing.

    The file holds {"rubric_version": "v2", "round_id": "...", "tags": {variant_id: [rubric_id, ...]}}
    with the main reason first.
    """
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    version, tags = data['rubric_version'], data['tags']
    with settings.connect() as conn:
        known = {row['rubric_id']: row['outcome'] for row in conn.execute(
            'SELECT rubric_id,outcome FROM review_rubrics WHERE rubric_version=%s', (version,)).fetchall()}
        decisions = {str(row['variant_id']): row for row in conn.execute("""SELECT d.variant_id,j.judgment_id,j.outcome
            FROM asset_review_decisions d JOIN asset_judgments j USING(judgment_id) WHERE d.round_id=%s""",
            (data['round_id'],)).fetchall()}
        for variant_id, rubrics in tags.items():
            decision = decisions.get(str(UUID(variant_id)))
            if not decision:
                raise ValueError(f'{variant_id}: 이 회차에 확정된 팀 결론이 없습니다.')
            if len(set(rubrics)) != len(rubrics) or not set(rubrics) <= known.keys():
                raise ValueError(f'{variant_id}: 루브릭이 중복됐거나 {version}에 없습니다.')
            fails = any(known[rubric] == 'fail' for rubric in rubrics)
            if fails and decision['outcome'] == 'pass' or not fails and decision['outcome'] == 'fail':
                raise ValueError(f'{variant_id}: 루브릭이 팀 결론({decision["outcome"]})과 맞지 않습니다.')
            conn.execute('DELETE FROM asset_judgment_rubrics WHERE judgment_id=%s', (decision['judgment_id'],))
            for position, rubric in enumerate(rubrics, 1):
                conn.execute("""INSERT INTO asset_judgment_rubrics(judgment_id,rubric_version,rubric_id,position)
                    VALUES (%s,%s,%s,%s)""", (decision['judgment_id'], version, rubric, position))
        if check_only:
            conn.rollback()
    return len(tags)
