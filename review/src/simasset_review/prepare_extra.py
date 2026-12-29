"""Stage Isaac extra runs for import without copying intermediate PNG sequences."""
from pathlib import Path
import re
import shutil
import tempfile
import unicodedata

from .batch import audit, discover
from .bundle import fail, read_json


def prepare_extra(source: Path, destination: Path, expected: Path | None = None):
    if source.is_symlink() or not source.is_dir():
        fail('invalid_path', '추가 검사 출력 폴더를 지정해주세요.')
    source = source.resolve()
    if destination.is_symlink() or destination.exists() or destination.resolve().is_relative_to(source):
        fail('invalid_path', '원본 밖에 아직 없는 새 출력 경로를 지정해주세요.')
    destination = destination.resolve()
    runs = discover([source], recursive=True)
    if any(p.is_symlink() or not (p/'result.json').is_file() for p in runs):
        fail('missing_file', 'result.json이 없는 실행 또는 다른 형식이 있습니다. 원본에서 audit 결과를 확인해주세요.')
    destination.parent.mkdir(parents=True, exist_ok=True)
    skipped = 0
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        stage = Path(temp)/'batch'
        for run in runs:
            target = stage/unicodedata.normalize('NFC', run.relative_to(source).as_posix())
            target.mkdir(parents=True, exist_ok=False)
            result = run/'result.json'
            if result.is_symlink():
                fail('symlink', '심볼릭 링크가 포함된 결과는 준비할 수 없습니다.')
            failed_render = read_json(result).get('video_status') == 'render_failed'
            size = count = 0
            for item in sorted(run.rglob('*')):
                if item.is_symlink():
                    fail('symlink', '심볼릭 링크가 포함된 결과는 준비할 수 없습니다.')
                if item.is_dir() or item.name == '.DS_Store':
                    continue
                if not item.is_file():
                    fail('invalid_path', '일반 파일만 가져올 수 있습니다.')
                rel = unicodedata.normalize('NFC', item.relative_to(run).as_posix())
                if re.fullmatch(r'frames_visual/[0-9]{5}\.png', rel):
                    if not failed_render and not (run/'clip_visual.mp4').is_file():
                        fail('missing_file', 'PNG가 남아 있지만 MP4가 없습니다. 영상 인코딩 결과를 확인해주세요.')
                    skipped += 1
                    continue
                size += item.stat().st_size
                count += 1
                if size > 256 * 1024 * 1024 or count > 100:
                    fail('bundle_too_large', '실행 한 건의 파일 100개 또는 256 MiB 제한을 초과했습니다.')
                out = target/rel
                out.parent.mkdir(parents=True, exist_ok=True)
                with item.open('rb') as src, out.open('xb') as dst:
                    shutil.copyfileobj(src, dst)
        report = audit(stage, expected)
        report.update(root=str(destination), skipped_png=skipped)
        if report['ready_for_import']:
            stage.rename(destination)
        return report
