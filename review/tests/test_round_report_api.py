"""Keep the offline export compatible with the app's publication rules."""
from datetime import datetime, timezone

from simasset_review.independent_reviews import close_round
from simasset_review.round_report import build_report
from test_independent_reviews import case, open_round, submit
from test_reviewer_session import client
from test_shared_reviews import database, detail, selected
from test_team_decisions import frozen_asset, payload, recorder_manifest, save, state


def test_snapshot_separates_individual_votes_from_team_decision(database, client, case, selected):
    variant, personal, run, initial = case
    manifest = recorder_manifest(initial)
    alice, bob, _ = selected
    open_round(database, manifest)

    def snapshot():
        shared = detail(client, variant, manifest, alice)
        assert shared.status_code == 200
        return build_report({
            'schema_version': 1,
            'source': {'kind': 'synthetic', 'label': 'API', 'captured_at': datetime.now(timezone.utc)},
            'cases': [{'variant_id': run['variant_id'], 'shared_review': shared.json(),
                       'team_decision': state(client, variant, manifest, alice)}],
            'run_details': [client.get('/api/runs/' + run['run_id']).json()],
        })

    submit(client, personal, alice, manifest, memo='private memo')
    assert snapshot()['summary']['public_cases'] == 0
    submit(client, personal, bob, manifest)
    close_round(database, manifest['round_id'])
    ready = state(client, variant, manifest, alice)
    fixed = frozen_asset(run)
    save(client, variant, alice, payload(manifest, ready, outcome='fail', evidence_ids=[fixed],
         evidence_points=[{'artifact_id': fixed, 'seconds': 0.002}]))
    report = snapshot()
    assert report['summary']['outcomes']['pass'] == 2
    assert report['summary']['team_outcomes']['fail'] == 1
    assert 'private memo' not in str(report)
