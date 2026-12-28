"""Summarize a single run inventory offline, without publishing run or asset IDs."""
import argparse
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path

from .bundle import STATUSES

REQUIRED = {'namespace', 'common_version', 'common_hash', 'variant_id', 'test',
            'condition', 'seed', 'run_id', 'execution', 'source_status'}


def read_runs(stream):
    reader = csv.DictReader(stream, strict=True)
    headers = reader.fieldnames or []
    if len(headers) != len(set(headers)) or not REQUIRED.issubset(headers):
        raise ValueError('실행 목록의 필수 열이 없거나 중복됩니다.')
    run_ids, keys, stamps = set(), set(), set()
    for row in reader:
        if None in row or any(not (row[k] or '').strip() for k in REQUIRED):
            raise ValueError(f'{reader.line_num}행의 열 수 또는 필수 값 오류')
        item = {k: row[k].strip() for k in REQUIRED}
        stamps.add((item['namespace'], item['common_version'], item['common_hash']))
        if len(stamps) > 1:
            raise ValueError('실행 묶음과 규약 버전·해시가 같은 목록만 사용하세요.')
        if STATUSES.get(item['source_status']) != item['execution']:
            raise ValueError(f'{reader.line_num}행의 원본 상태와 처리 상태를 확인하세요.')
        if not item['seed'].isascii() or not item['seed'].isdigit():
            raise ValueError(f'{reader.line_num}행의 시드 오류')
        key = (item['variant_id'], item['test'], item['condition'], int(item['seed']))
        if item['run_id'] in run_ids or key in keys:
            raise ValueError(f'{reader.line_num}행의 실행 ID 또는 에셋·검사·조건·시드 중복')
        keys.add(key)
        run_ids.add(item['run_id'])
        yield item
    if not run_ids:
        raise ValueError('실행 목록이 비어 있습니다.')


def counts(rows):
    completed = sum(r['execution'] == 'completed' for r in rows)
    affected = [r for r in rows if r['source_status'] == 'unsettled']
    return {
        'runs': len(rows),
        'by_source': dict(sorted(Counter(r['source_status'] for r in rows).items())),
        'completed': completed,
        'unsettled': len(affected),
        'percent_of_completed': round(100 * len(affected) / completed, 2) if completed else None,
        'variants': len({r['variant_id'] for r in rows}),
        'affected_variants': len({r['variant_id'] for r in affected}),
    }


def summarize(stream):
    rows = list(read_runs(stream))
    groups = defaultdict(list)
    for r in rows:
        groups[r['test'], r['condition']].append(r)
    conditions = []
    for (test, condition), group in sorted(groups.items()):
        occurrences = Counter(r['variant_id'] for r in group if r['source_status'] == 'unsettled')
        conditions.append({
            'test': test, 'condition': condition, **counts(group),
            'variants_by_unsettled_count': dict(sorted(Counter(occurrences.values()).items())),
        })
    return {'total': counts(rows), 'conditions': conditions}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('inventory', type=Path)
    args = parser.parse_args()
    try:
        with args.inventory.open(encoding='utf-8-sig', newline='') as stream:
            result = summarize(stream)
    except (ValueError, OSError, csv.Error) as exc:
        parser.error(str(exc))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
