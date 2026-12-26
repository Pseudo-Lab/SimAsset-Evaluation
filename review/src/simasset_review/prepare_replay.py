"""Build an importable copy from a checksummed Isaac Sim backup, without DB access."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

from .batch import audit, relative_path
from .bundle import digest, fail, parse, read_json, snapshot
from .run_context import check_batch_path


def _checksums(root):
    if (root/'SHA256SUMS').is_symlink():
        fail('symlink', 'SHA256SUMS는 일반 파일이어야 합니다.')
    raw = (root/'SHA256SUMS').read_bytes()
    checksums = {}
    for line in raw.decode('utf-8').splitlines():
        match = re.fullmatch(r'([0-9a-f]{64})  (.+)', line)
        if not match or match[2] in checksums:
            fail('invalid_backup', 'SHA256SUMS의 경로 또는 해시가 잘못됐거나 중복됩니다.')
        checksums[match[2]] = match[1]
    return checksums, hashlib.sha256(raw).hexdigest()


def _check_path(root, source):
    name = source.relative_to(root).as_posix()
    if any(p.is_symlink() for p in (source, *source.parents) if p.is_relative_to(root)):
        fail('symlink', f'백업 경로에 심볼릭 링크가 있습니다: {name}')
    return name


def _copy_checked(root, source, target, checksums):
    name = _check_path(root, source)
    with source.open('rb') as src, target.open('xb') as dst:
        shutil.copyfileobj(src, dst)
    with target.open('rb') as copied:
        sha = hashlib.file_digest(copied, 'sha256').hexdigest()
    if checksums.get(name) != sha:
        fail('invalid_backup', f'백업에 없거나 SHA-256이 다른 파일입니다: {name}')
    return sha


def _encode(frames, fps, video):
    # Local MP4s produced after restoring the archive are not covered by SHA256SUMS.
    subprocess.run(['ffmpeg', '-nostdin', '-loglevel', 'error', '-xerror', '-n',
                    '-framerate', str(fps), '-i', str(frames/'%05d.png'),
                    '-c:v', 'libx264', '-preset', 'veryfast', '-pix_fmt', 'yuv420p',
                    '-vf', 'pad=ceil(iw/2)*2:ceil(ih/2)*2', str(video)], check=True)


def _prepare_pair(root, stage, physical, replay, checksums, backup_sha):
    _check_path(root, physical)
    _check_path(root, replay)
    with tempfile.TemporaryDirectory(dir=stage.parent) as tmp:
        scratch = Path(tmp)
        bundle = parse(*snapshot(physical, scratch))
        check_batch_path(bundle, physical)
        check_batch_path(bundle, replay)
        if (bundle.simulator != 'Isaac Sim' or len(physical.parts) < 4 or physical.parts[-4:] != replay.parts[-4:]
                or physical.parts[-4] != bundle.meta['batch']):
            fail('invalid_pose_replay', '물리 결과와 재생 폴더의 배치·검사·에셋·조건이 다릅니다.')
        target = stage.joinpath(*physical.parts[-4:])
        if target.exists():
            fail('duplicate_run', '같은 실행 폴더를 두 번 지정했습니다.')
        target.mkdir(parents=True, exist_ok=False)
        hashes = {}
        for item in bundle.manifest:
            name = item['path']
            if '/' in name or name in ('replay.json', 'replay_provenance.json'):
                fail('invalid_pose_replay', '물리 결과에 다른 실행 또는 재생 파일이 들어 있습니다.')
            if checksums.get((physical/name).relative_to(root).as_posix()) != item['sha256']:
                fail('invalid_backup', f'물리 결과의 백업 SHA-256이 다릅니다: {name}')
            shutil.copyfile(bundle.path/name, target/name)
            hashes[name] = item['sha256']
        if {p.name for p in replay.iterdir()} - {'replay.json', 'frames_visual', 'clip_visual.mp4'}:
            fail('invalid_pose_replay', '재생 폴더에 다른 결과 파일이 들어 있습니다.')
        hashes['replay.json'] = _copy_checked(root, replay/'replay.json', target/'replay.json', checksums)
        record = read_json(target/'replay.json')
        if record.get('source_run_id') != bundle.meta['run_id']:
            fail('invalid_pose_replay', '재생 원본 실행 ID가 다릅니다.')
        fps, count = record.get('fps'), record.get('video_frames')
        if type(fps) is not int or not 1 <= fps <= 1000 or type(count) is not int or not 1 <= count <= 100000:
            fail('invalid_pose_replay', '재생 FPS 또는 프레임 수를 확인해주세요.')
        frames = scratch/'frames'
        frames.mkdir()
        names = [f'{i:05d}.png' for i in range(count)]
        source = replay/'frames_visual'
        _check_path(root, source)
        if {p.name for p in source.iterdir()} != set(names):
            fail('invalid_pose_replay', '재생 프레임이 빠졌거나 다른 프레임이 섞였습니다.')
        frame_hashes = [_copy_checked(root, source/name, frames/name, checksums) for name in names]
        video = target/'clip_visual.mp4'
        _encode(frames, fps, video)
        with video.open('rb') as stream:
            hashes[video.name] = hashlib.file_digest(stream, 'sha256').hexdigest()
        proof = dict(source_batch=bundle.meta['batch'], files_sha256=hashes,
                     backup_manifest_sha256=backup_sha, frame_sequence_sha256=digest(frame_hashes))
        (target/'replay_provenance.json').write_text(json.dumps(proof, indent=2)+'\n', encoding='utf-8')


def prepare(root, destination, pairs):
    if destination.is_symlink():
        fail('symlink', '출력 폴더에 심볼릭 링크를 사용할 수 없습니다.')
    root, destination = root.resolve(strict=True), destination.resolve()
    if destination.is_relative_to(root) or destination.exists() or not pairs:
        fail('invalid_path', '백업 외부의 새 출력 폴더와 실행 쌍을 지정해주세요.')
    checksums, backup_sha = _checksums(root)
    with tempfile.TemporaryDirectory(dir=destination.parent) as tmp:
        stage = Path(tmp)/'results'
        for physical, replay in pairs:
            _prepare_pair(root, stage, root/relative_path(physical), root/relative_path(replay),
                          checksums, backup_sha)
        report = audit(stage)
        if not report['ready_for_import'] or report['valid_count'] != len(pairs):
            errors = [r['message'] for r in report['records'] if r['status'] == 'invalid']
            fail('invalid_pose_replay', '재생 묶음 점검 실패: ' + ', '.join(errors))
        stage.rename(destination)
        report['root'] = str(destination)
        return report
