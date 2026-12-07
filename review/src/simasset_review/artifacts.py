"""Resolve and verify the stored bytes of imported artifacts."""
import hashlib
from pathlib import Path
from uuid import UUID


class ArtifactIntegrityError(ValueError):
    """The artifact is unavailable at its recorded location or has changed."""


def find_artifacts(conn, artifact_ids):
    rows = conn.execute('''SELECT a.*, r.bundle_sha256
        FROM run_artifacts a JOIN test_runs r USING(run_id)
        WHERE a.artifact_id=ANY(%s)''', (artifact_ids,)).fetchall()
    return {str(row['artifact_id']): row for row in rows}


def verified_artifact_path(objects, artifact):
    """Return the verified path in the artifact's own bundle directory."""
    missing = '보관 파일을 찾을 수 없습니다.'
    try:
        root = objects.resolve()
        path = Path(artifact['storage_uri']).resolve(strict=True)
        expected = root / artifact['bundle_sha256'] / artifact['filename']
        if not path.is_relative_to(root) or path != expected or not path.is_file():
            raise ArtifactIntegrityError(missing)
        with path.open('rb') as stored:
            sha256 = hashlib.file_digest(stored, 'sha256').hexdigest()
    except (OSError, RuntimeError) as error:
        raise ArtifactIntegrityError(missing) from error
    if sha256 != artifact['sha256']:
        raise ArtifactIntegrityError('보관 파일이 변경됐습니다. 원본과 대조해야 합니다.')
    return path


def verify_frozen_artifacts(conn, objects, runs, evidence_ids=None):
    """Verify selected files, or all frozen files when evidence_ids is omitted."""
    if evidence_ids is not None and not evidence_ids:
        return
    expected = {artifact['artifact_id']: (run, artifact)
                for run in runs for artifact in run['artifacts']}
    ids = expected.keys() if evidence_ids is None else evidence_ids
    selected = {str(item) for item in ids}
    if not selected <= expected.keys():
        raise ArtifactIntegrityError('회차에 고정된 실행의 근거만 선택할 수 있습니다.')
    if not selected:
        return
    current = find_artifacts(conn, [UUID(item) for item in selected])
    for item in sorted(selected):
        run, frozen = expected[item]
        row = current.get(item)
        if (not row or str(row['run_id']) != run['run_id']
                or row['bundle_sha256'] != run['bundle_sha256']
                or row['filename'] != frozen['filename'] or row['sha256'] != frozen['sha256']):
            raise ArtifactIntegrityError('고정된 근거가 변경되었거나 누락되었습니다. 회차를 확인해주세요.')
        verified_artifact_path(objects, row)
