"""Asset-level reasons name the test condition they came from ("incline:ramp45deg")."""
from simasset_review.independent_reviews import shared_evidence
from simasset_review.reviewers import configure
from test_independent_reviews import case, open_round, submit  # noqa: F401  (fixture)
from test_reviewer_session import ROSTER, client, choose  # noqa: F401  (fixture)


def test_condition_reasons_must_come_from_runs_of_the_round(database, client, case):
    _, path, run, manifest = case
    configure(database, ROSTER)
    open_round(database, manifest)
    alice = choose(client)
    condition = f"{run['test_type']}:{run['config']['condition']}"
    submit(client, path, alice, manifest, outcome='fail', reasons=['bogus'], expected=409)   # not in this round's rubric
    submit(client, path, alice, manifest, outcome='fail', reasons=['drop:base'], expected=409)
    saved = submit(client, path, alice, manifest, outcome='fail', reasons=[condition, 'stability'])
    history = client.get(path, headers=alice).json()['assignment']['history']
    assert history[0]['review_id'] == saved['review_id']
    assert history[0]['reasons'] == [condition, 'stability']   # the first one is the main reason


def test_evidence_chosen_under_a_condition_reason_is_shown_under_that_reason():
    runs = [{'run_id': 'r1', 'test_type': 'drop', 'condition': 'base', 'seed': 0, 'common_hash': 'h',
             'artifacts': [{'artifact_id': 'a1', 'filename': 'video.mp4', 'artifact_type': 'video'}]},
            {'run_id': 'r2', 'test_type': 'spin', 'condition': 'geom_axis_min', 'seed': 0, 'common_hash': 'h',
             'artifacts': [{'artifact_id': 'a2', 'filename': 'video.mp4', 'artifact_type': 'video'}]}]
    reviews = [{'reasons': ['drop:base', 'spin:geom_axis_min'], 'evidence_ids': ['a1', 'a2'], 'evidence_points': []},
               {'reasons': ['stability'], 'evidence_ids': ['a1'], 'evidence_points': []}]
    shared = shared_evidence(runs, reviews)
    marks = {a['artifact_id']: a['references'][0]['reasons'] for r in shared['runs'] for a in r['artifacts']}
    assert marks == {'a1': ['drop:base', 'stability'], 'a2': ['spin:geom_axis_min']}


def test_scenes_merge_both_clips_count_reviewers_and_skip_files_without_a_timeline():
    clip = lambda aid, name: {'artifact_id': aid, 'filename': name, 'artifact_type': 'video'}
    runs = [{'run_id': 'r1', 'test_type': 'drop', 'condition': 'base', 'seed': 0, 'common_hash': 'h',
             'artifacts': [clip('vis', 'clip_visual.mp4'), clip('col', 'clip_collision.mp4'),
                           {'artifact_id': 'meta', 'filename': 'meta.json', 'artifact_type': 'config_snapshot'},
                           {'artifact_id': 'ts', 'filename': 'timeseries.csv', 'artifact_type': 'trajectory'}]},
            {'run_id': 'r2', 'test_type': 'spin', 'condition': 'geom_axis_max', 'seed': 0, 'common_hash': 'h',
             'artifacts': [clip('spin', 'clip_visual.mp4')]}]
    at = lambda aid, seconds: {'artifact_id': aid, 'seconds': seconds}
    reviews = [
        # One reviewer citing both clips at one second counts once.
        {'reasons': ['drop:base'], 'evidence_ids': ['vis', 'col', 'meta'], 'evidence_points': [at('vis', 1.2), at('col', 1.2)]},
        {'reasons': ['drop:base'], 'evidence_ids': ['col'], 'evidence_points': [at('col', 1.2)]},
        {'reasons': ['drop:base'], 'evidence_ids': ['vis', 'ts'], 'evidence_points': [at('vis', 1.2), at('ts', 0.5)]},
        {'reasons': ['spin:geom_axis_max'], 'evidence_ids': ['spin', 'col'], 'evidence_points': [at('spin', 2.5)]},
    ]
    shared = shared_evidence(runs, reviews)
    assert [(s['run_id'], s['artifact_ids'], s['seconds'], s['reviews']) for s in shared['scenes']] == [
        ('r1', ['vis', 'col'], 1.2, 3),
        ('r1', ['ts'], 0.5, 1),
        ('r1', ['col'], None, 1),
        ('r2', ['spin'], 2.5, 1),
    ]
    assert shared['scenes'][0]['reasons'] == ['drop:base']
    cited = {a['artifact_id']: a['cited'] for r in shared['runs'] for a in r['artifacts']}
    assert cited == {'vis': 2, 'col': 3, 'meta': 1, 'ts': 1, 'spin': 1}
