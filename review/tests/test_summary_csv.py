import csv
import json
from uuid import UUID

import pytest

from conftest import edit_meta
from simasset_review.batch import audit
from simasset_review.db import get_run, import_bundle


STAMP = {'common_version': '4.0', 'common_hash': 'd567b2b5'}


def write_rows(bundle, rows):
    with (bundle/'summary.csv').open('w', newline='', encoding='utf-8') as f:
        csv.writer(f).writerows(rows)


@pytest.fixture
def stamped_summary(bundle):
    with (bundle/'summary.csv').open(newline='', encoding='utf-8') as f:
        header, *rows = csv.reader(f)
    header[1:1] = list(STAMP)
    for row in rows:
        row[1:1] = list(STAMP.values())
    write_rows(bundle, [header, *rows])
    return bundle, [header, *rows]


def test_audit_compares_the_csv_stamp_with_the_planned_protocol(stamped_summary, tmp_path):
    source, _ = stamped_summary
    target = dict(path=source.name, asset_id='cube', test='incline', seed=0,
                  condition='ramp45deg', track_metrics=['mu_k_eff'], **STAMP)
    plan = tmp_path/'plan.json'
    for stamp, matches in [(STAMP, True), ({'common_hash':'11111111'}, False),
                           ({'common_version':'4.1'}, False)]:
        plan.write_text(json.dumps({'schema_version':1, 'runs':[{**target, **stamp}]}))
        report = audit(tmp_path, plan)
        assert report['expected_coverage_verified'] is matches
        assert report['records'][0]['common_hash'] == STAMP['common_hash']
        if matches:
            assert report['metric_counts']['incline']['mu_k_eff']['absent'] == 1
        else:
            assert report['issue_counts'] == {'expected_stamp': 1}


@pytest.mark.parametrize('meta_has_stamp', [False, True])
def test_stamped_summary_is_audited_and_imported_with_its_provenance(
    database, stamped_summary, namespace, meta_has_stamp,
):
    source, _ = stamped_summary
    if meta_has_stamp:
        edit_meta(source/'meta.json', lambda m: m.update(git_dirty=False, **STAMP))
    original_meta = json.loads((source/'meta.json').read_text())
    report = audit(source)
    assert report['ready_for_import']

    result = import_bundle(database, source, namespace, 'fixture')
    assert result['status'] == 'imported', result
    detail = get_run(database, UUID(result['run_id']))
    assert {key: detail['config'][key] for key in STAMP} == STAMP
    assert detail['raw_meta'] == original_meta
    assert not any('공통규약' in message for message in result['warnings'])


@pytest.mark.parametrize('key,replacement', [('common_version', '4.1'), ('common_hash', '12345678')])
def test_stamped_summary_rejects_a_different_meta_stamp(stamped_summary, key, replacement):
    source, _ = stamped_summary
    edit_meta(source/'meta.json', lambda m: m.update({**STAMP, key: replacement}))
    report = audit(source)
    assert report['records'][0]['code'] == 'metadata_mismatch'


@pytest.mark.parametrize(('row_index', 'column_index', 'replacement', 'code'), [
    (0, 2, 'unexpected_hash', 'csv_columns'),
    (1, 1, '', 'invalid_common_stamp'),
    (1, 2, 'not-hex', 'invalid_common_stamp'),
    (2, 1, '4.1', 'mixed_run'),
    (2, 2, '12345678', 'mixed_run'),
])
def test_stamped_summary_rejects_bad_columns_or_stamps(
    stamped_summary, row_index, column_index, replacement, code,
):
    source, rows = stamped_summary
    rows[row_index][column_index] = replacement
    write_rows(source, rows)
    report = audit(source)
    assert report['records'][0]['code'] == code
