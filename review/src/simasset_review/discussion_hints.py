"""Only controlled tags reach the model. Its choice of topic cannot set a team outcome."""
import json
import re

from .review_hints import TEST_LABELS, request_ai, run_hint

OBSERVATIONS = {
    'penetration': ('관통', 'penetration', r'관통|침투|파고들|파고드|penetrat'),
    'mass': ('질량', 'mass', r'무게|질량|\b(?:mass|weight)\b'),
    'movement': ('움직임', 'movement', r'움직|미끄|굴러|motion|slid|roll'),
    'vibration': ('떨림', 'vibration', r'떨|흔들|진동|jitter|vibrat|shak'),
    'contact': ('접촉', 'contact', r'접촉|충돌|contact|collision'),
    'grip': ('파지', 'grip', r'파지|집게|그리퍼|grip|grasp'),
    'stability': ('안정성', 'stability', r'안정|정지|settle|stabil'),
    'rotation': ('회전', 'rotation', r'회전|스핀|rotat|spin'),
    'cavity': ('홈', 'cavity', r'홈 검사|구멍|탐침|cavity|probe'),
}
NEGATION = re.compile(r'않|없|아니|못|안\s+|\b(?:not|no|never|without)\b', re.I)


def tags(shared, adopted):
    runs = {run['run_id']: run for run in shared['runs']}
    selected = {}
    observations = set()
    profiles = set()
    for opinion in shared['opinions']:
        memo = opinion.get('memo') or ''
        topics = tuple(key for key, (_, _, pattern) in OBSERVATIONS.items() if re.search(pattern, memo, re.I))
        observations.update(topics)
        tests = set()
        for point in opinion.get('evidence_points', []):
            run = runs.get(point['run_id'])
            if not run or run['test_type'] not in TEST_LABELS:
                continue
            file = next((a for a in run['artifacts'] if a['artifact_id'] == point['artifact_id']), None)
            if not file or not any(ref['seconds'] == point['seconds'] for ref in file['references']):
                continue
            tests.add(run['test_type'])
            if point['artifact_id'] in adopted:
                selected[point['artifact_id']] = run['test_type']
        profiles.add((topics, bool(NEGATION.search(memo)), tuple(sorted(tests))))
    if adopted != selected.keys():
        raise ValueError('invalid selection')
    return {
        'observations': [{'topics': topics, 'negation_ambiguous': negative, 'tests': tests}
                         for topics, negative, tests in sorted(profiles)],
        'different_topics': len({row[0] for row in profiles if row[0]}) > 1,
        'adopted_tests': sorted(set(selected.values())),
    }, sorted(observations)


def discussion(shared, adopted, lang):
    payload, topics = tags(shared, adopted)

    def generate(model):
        fields = {'focus': {'type': 'string', 'enum': topics or ['scene']}}
        answer = request_ai(json.dumps(payload), model, 'discussion_focus', fields,
                            'Select one observation topic for a neutral question. Prioritize differing topics '
                            'and possible negation. Tags indicate mentions only, never confirmed events.')
        focus = answer['focus']
        english = lang == 'en'
        subject = OBSERVATIONS[focus][int(english)] if focus != 'scene' else ('the scene' if english else '장면')
        question = (f'Which part of the evidence would clarify {subject}?' if english else
                    f'{subject}에 관해 어떤 장면을 함께 확인하면 좋을까요?')
        differences = ''
        if payload['different_topics']:
            labels = ', '.join(OBSERVATIONS[key][int(english)] for key in topics)
            differences = (f'The notes mention different topics ({labels}).' if english else
                           f'의견마다 언급한 관찰 항목이 다릅니다. {labels}')
        if any(row['negation_ambiguous'] for row in payload['observations']):
            differences += (' Check the original wording for negation.' if english else
                            ' 원문에서 부정 표현의 범위를 확인하세요.')
        draft = ''
        if adopted:
            names = ', '.join(test if english else TEST_LABELS[test] for test in payload['adopted_tests'])
            draft = (f'Check the selected evidence from {names} against the same observation criteria.' if english else
                     f'채택한 {names} 근거를 같은 관찰 기준으로 다시 확인합니다.')
        return {'question': question, 'differences': differences.strip(), 'draft': draft}

    return run_hint(generate)
