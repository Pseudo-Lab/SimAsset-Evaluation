from io import StringIO
import json

import pytest

from simasset_review.settling import summarize

HEADER = 'namespace,common_version,common_hash,variant_id,test,condition,seed,run_id,execution,source_status\n'
ROW = 'one,4.0,abcd,asset-private,drop,base,0,id-private,completed,unsettled\n'


def test_distinguishes_execution_from_source():
    result = summarize(StringIO(HEADER + ROW
        + 'one,4.0,abcd,asset-private,drop,base,1,b,completed,ok\n'
        + 'one,4.0,abcd,asset-private,drop,base,2,c,completed,unsettled\n'
        + 'one,4.0,abcd,other,drop,base,0,d,completed,diverged\n'
        + 'one,4.0,abcd,other,drop,base,1,e,error,error\n'
        + 'one,4.0,abcd,other,probe,hull,1,f,skipped,not_applicable\n'))
    total = result['total']
    assert (total['runs'], total['completed'], total['unsettled']) == (6, 4, 2)
    assert total['percent_of_completed'] == 50
    assert total['affected_variants'] == 1
    assert total['by_source']['diverged'] == 1
    assert result['conditions'][0]['variants_by_unsettled_count'] == {2: 1}
    assert result['conditions'][1]['percent_of_completed'] is None
    assert 'private' not in json.dumps(result)


@pytest.mark.parametrize('bad', [
    HEADER, 'missing\n', HEADER + ROW.replace('completed', 'skipped'),
    HEADER + ROW.replace('abcd', ''), HEADER + ROW.replace('0,id-', 'bad,id-'),
    HEADER + ROW + ROW.replace('base', 'yaw90'),
    HEADER + ROW + ROW.replace('0,id-', '00,alt-'),
    HEADER + ROW + ROW.replace('abcd', 'efgh').replace('0,id-', '1,alt-'),
    HEADER + ROW + ROW.replace('one', 'two').replace('0,id-', '1,alt-'),
])
def test_rejects_invalid_inventory(bad):
    with pytest.raises(ValueError):
        summarize(StringIO(bad))
