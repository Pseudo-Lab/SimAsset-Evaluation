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
    submit(client, path, alice, manifest, outcome='fail', reasons=['bogus'], expected=422)
    submit(client, path, alice, manifest, outcome='fail', reasons=['drop:base'], expected=409)
    saved = submit(client, path, alice, manifest, outcome='fail', reasons=[condition, 'stability'])
    history = client.get(path, headers=alice).json()['assignment']['history']
    assert history[0]['review_id'] == saved['review_id']
    assert history[0]['reasons'] == ['stability', condition]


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
