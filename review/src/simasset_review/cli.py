import argparse
import json
from pathlib import Path
from subprocess import CalledProcessError

from pydantic import ValidationError

from .db import Settings, initialize, import_bundle
from .batch import audit, discover
from .bundle import InvalidBundle
from .prepare_replay import prepare
from .prepare_extra import prepare_extra
from .reviewers import configure, read_roster
from .rubrics import tag_judgments
from .round_report import read_report_input
from .independent_reviews import apply_round, close_round, read_round, reopen_round, round_candidates


def main():
    parser=argparse.ArgumentParser(description='SimAsset 결과 가져오기·조회·판정')
    sub=parser.add_subparsers(dest='command',required=True)
    sub.add_parser('init-db')
    picker=sub.add_parser('reviewers',help='평가자 선택 시범 설정과 기존 선택 초기화')
    mode=picker.add_mutually_exclusive_group(required=True)
    mode.add_argument('--enable',type=Path,metavar='ROSTER.json',help='활성 평가자 전체 명단을 적용합니다.')
    mode.add_argument('--disable',action='store_true',help='공동 평가와 이름 선택을 중단합니다.')
    rounds=sub.add_parser('review-rounds',help='개인 평가 회차와 고정 배정을 관리합니다.')
    operation=rounds.add_mutually_exclusive_group(required=True)
    operation.add_argument('--apply',type=Path,metavar='MANIFEST.json',help='새 회차를 열고 배정을 적용합니다.')
    operation.add_argument('--check',type=Path,metavar='MANIFEST.json',help='배정과 고정 파일을 쓰기 없이 검증합니다.')
    operation.add_argument('--list-targets',metavar='NAMESPACE',nargs='+',help='등록된 에셋·실행 ID와 공통규약을 JSON으로 읽습니다. 실행 묶음을 여러 개 줄 수 있습니다.')
    operation.add_argument('--close',metavar='ROUND_ID',help='회차 제출을 마감하고 판정 이력을 보존합니다.')
    operation.add_argument('--hold',metavar='ROUND_ID',help='회차 제출을 마감하고 공개를 보류합니다.')
    operation.add_argument('--reopen',metavar='ROUND_ID',help='마감한 회차를 다시 열어 개인 의견을 받습니다.')
    tagger=sub.add_parser('tag-rubrics',help='확정된 팀 결론에 걸린 루브릭을 연결합니다.')
    tagger.add_argument('path',type=Path,metavar='TAGS.json')
    tagger.add_argument('--check',action='store_true',help='저장하지 않고 검증만 합니다.')
    imp=sub.add_parser('import')
    imp.add_argument('paths',nargs='+',type=Path)
    imp.add_argument('--namespace',required=True)
    imp.add_argument('--origin',required=True,choices=['team_shared','local_reproduction','fixture'])
    imp.add_argument('--recursive',action='store_true')
    check=sub.add_parser('audit',help='DB 입력 전에 예상 실행·파일·ID·단위를 대조합니다.')
    check.add_argument('path',type=Path)
    check.add_argument('--expected',type=Path,help='예상 실행 목록 JSON (schema_version=1)')
    extra=sub.add_parser('prepare-extra',help='Isaac Sim 추가 검사 결과에서 중간 PNG를 제외한 적재용 복사본을 만듭니다.')
    extra.add_argument('path',type=Path)
    extra.add_argument('destination',type=Path)
    extra.add_argument('--expected',type=Path,help='출력 폴더 기준 예상 실행 목록 JSON')
    replay=sub.add_parser('prepare-replay',help='체크섬이 있는 물리 기록과 자세 재생을 새 적재용 폴더로 복사합니다.')
    replay.add_argument('backup',type=Path,help='SHA256SUMS가 있는 복원 백업의 루트')
    replay.add_argument('destination',type=Path,help='백업 외부의 새 출력 폴더')
    replay.add_argument('--pair',action='append',nargs=2,required=True,metavar=('PHYSICS','REPLAY'),
                        help='백업 기준 물리 실행과 재생 폴더의 상대 경로. 실행마다 반복합니다.')
    report=sub.add_parser('round-report',help='저장한 공개 비교 응답으로 오프라인 집계 JSON을 만듭니다.')
    report.add_argument('path',type=Path,metavar='SNAPSHOT.json')
    server=sub.add_parser('serve')
    server.add_argument('--port',type=int,default=8765)
    args=parser.parse_args()
    if args.command in ('audit','prepare-replay','prepare-extra'):
        try:
            if args.command=='prepare-replay':
                report=prepare(args.backup,args.destination,args.pair)
            elif args.command=='prepare-extra':
                report=prepare_extra(args.path,args.destination,args.expected)
            else:
                report=audit(args.path,args.expected)
        except (InvalidBundle,OSError,CalledProcessError) as e:
            print(json.dumps({'ready_for_import':False,'code':getattr(e,'code','file_io'),
                              'message':str(e)},ensure_ascii=False,indent=2))
            raise SystemExit(2)
        print(json.dumps(report,ensure_ascii=False,indent=2))
        if not report['ready_for_import']: raise SystemExit(2)
        return
    if args.command=='round-report':
        try:
            report=read_report_input(args.path)
        except ValidationError as error:
            parser.error(f'집계 입력 JSON의 형식을 확인해주세요. 오류 {error.error_count()}개')
        except (ValueError,OSError) as error:
            parser.error(str(error))
        print(json.dumps(report,ensure_ascii=False,indent=2,allow_nan=False))
        return
    settings=Settings.load()
    if args.command=='init-db':
        initialize(settings); print('로컬 review 스키마 준비 완료')
    elif args.command=='reviewers':
        try:
            roster=None if args.disable else read_roster(args.enable)
            configure(settings,roster)
        except (ValueError,OSError) as error:
            parser.error(str(error))
        print('평가자 선택 시범 꺼짐' if roster is None else f'평가자 선택 시범 켜짐 · {len(roster)}명')
    elif args.command=='review-rounds':
        try:
            if args.apply or args.check:
                manifest = read_round(args.apply or args.check)
                apply_round(settings, manifest, check_only=args.check is not None)
                operation = '검증 완료' if args.check else '회차 시작'
                print(f'개인 평가 {operation} · {manifest.round_id} · 에셋 {len(manifest.targets)}개')
            elif args.list_targets is not None:
                print(json.dumps(round_candidates(settings,args.list_targets),ensure_ascii=False,indent=2))
            elif args.reopen:
                reopen_round(settings, args.reopen)
                print(f'개인 평가 회차 다시 열기 · {args.reopen}')
            else:
                round_id = args.hold or args.close
                close_round(settings, round_id, hold=args.hold is not None)
                print(f'개인 평가 회차 {"공개 보류" if args.hold else "종료"} · {round_id}')
        except ValidationError as error:
            parser.error(error.json(include_input=False, include_context=False, include_url=False))
        except (ValueError,OSError) as error:
            parser.error(str(error))
    elif args.command=='tag-rubrics':
        try:
            count=tag_judgments(settings,args.path,check_only=args.check)
        except (KeyError,ValueError,OSError) as error:
            parser.error(str(error))
        print(f'루브릭 연결 {"검증 완료" if args.check else "저장"} · 에셋 {count}개')
    elif args.command=='import':
        paths=discover(args.paths,args.recursive)
        results=[]
        for p in paths:
            results.append({'source':str(p),**import_bundle(settings,p,args.namespace,args.origin)})
        print(json.dumps(results,ensure_ascii=False,indent=2))
        if not results or any(x['status'] in ('invalid','conflict') for x in results):
            raise SystemExit(2)
    else:
        import uvicorn
        from .api import create_app
        uvicorn.run(create_app(settings),host='127.0.0.1',port=args.port)


if __name__=='__main__': main()
