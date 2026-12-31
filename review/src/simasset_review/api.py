from __future__ import annotations

import csv
from datetime import date, datetime
import hashlib
import math
from pathlib import Path, PurePosixPath
import re
import shutil
import tarfile
import tempfile
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from starlette.middleware.trustedhost import TrustedHostMiddleware

from .asset_index import asset_index, condition_index
from .case_api import register as register_case_search
from .case_source import PublishedCases
from .cohort import cohort
from .artifacts import ArtifactIntegrityError, find_artifacts, verified_artifact_path
from .db import Settings, list_runs, list_assets, get_asset_review, get_run, add_judgment, add_asset_judgment, import_bundle, asset_visibility
from .decisions import DecisionForbidden, decision_state, record_team_review
from .independent_reviews import (
    MAX_EVIDENCE_SECONDS, ROUND_ID_PATTERN, ReviewUnavailable, RoundManifest, apply_round, close_round, reopen_round, read_my_review_queue, round_candidates,
    assigned_queues, read_personal_review, read_publication, read_shared_detail, read_shared_queue, save_personal_review,
)
from .ops import read_operations
from .reviewers import InvalidSession, Selection, configure, enabled, parse_roster
from .rubrics import OTHER_REASON

# One run is at most 100 files and 256 MiB (bundle.snapshot); the rest is tar overhead.
UPLOAD_FILES = 100
UPLOAD_BYTES = 256 * 1024 * 1024
UPLOAD_TAR_BYTES = UPLOAD_BYTES + 1024 * 1024
STATIC_DIR = Path(__file__).with_name('static')


def unpack_run(tar_path: Path, target: Path):
    """Extract regular files only, inside target. Anything else in the archive is rejected."""
    count = total = 0
    with tarfile.open(tar_path, mode='r:') as tar:
        for member in tar:
            if member.isdir():
                continue
            name = PurePosixPath(member.name)
            if (not member.isreg() or name.is_absolute() or '..' in name.parts
                    or '\\' in member.name or not name.parts):
                raise ValueError(f'받을 수 없는 항목입니다: {member.name}')
            count += 1
            total += member.size
            if count > UPLOAD_FILES or total > UPLOAD_BYTES:
                raise ValueError('한 결과는 최대 100개 파일, 256 MiB까지 받습니다.')
            path = target/name
            path.parent.mkdir(parents=True, exist_ok=True)
            with tar.extractfile(member) as src, path.open('xb') as dst:
                shutil.copyfileobj(src, dst)
    if not count:
        raise ValueError('파일이 없습니다.')


# Reasons chosen for a fail or hold. The order here is the order they are stored in.
REASONS = ('penetration','stability','motion','cavity','pick')
RUBRIC_ID = re.compile(r'[a-z][a-z0-9_]{0,60}')
# Asset-level reasons name a test condition: "<test>:<condition>", e.g. "drop:base".
CONDITION_REASON = re.compile(r'(settle|drop|incline|spin|pick|probe):[a-z0-9_]{0,40}')
MAX_REASONS = 40


def clean_text(v):
    # PostgreSQL UTF8 accepts all Unicode scalar values except NUL. Reject
    # malformed input before it reaches the driver, without changing valid text.
    if '\x00' in v or any(0xD800 <= ord(c) <= 0xDFFF for c in v):
        raise ValueError('지원하지 않는 제어 문자나 잘못된 유니코드가 있습니다.')
    return v.strip()


class VerdictFields(BaseModel):
    """An outcome and the accompanying reasons or memo."""
    outcome: Literal['pass','fail','inconclusive']
    reasons: list[str] = Field(default_factory=list,max_length=MAX_REASONS)

    @field_validator('reasons')
    @classmethod
    def ordered(cls,v):
        bad = [r for r in v if r not in REASONS and not CONDITION_REASON.fullmatch(r)]
        if bad:
            raise ValueError('알 수 없는 사유입니다: '+', '.join(bad[:3]))
        return [r for r in REASONS if r in v] + sorted({r for r in v if r not in REASONS})

    def require_reason(self, note):
        if self.outcome != 'pass' and not self.reasons and not note:
            raise ValueError('불통과·보류는 사유를 고르거나 메모를 남겨주세요.')
        return self


class Verdict(VerdictFields):
    reviewer: str = Field(min_length=1,max_length=100)

    @field_validator('reviewer')
    @classmethod
    def not_blank(cls,v):
        if not v.strip(): raise ValueError('빈 값은 저장할 수 없습니다.')
        return clean_text(v)


class Judgment(Verdict):
    criterion_key: str = Field(default='overall',min_length=1,max_length=100)
    protocol_version: str = Field(default='review-draft-1',min_length=1,max_length=100)
    rationale: str = Field(default='',max_length=5000)
    evidence_ids: list[UUID] = Field(default_factory=list,max_length=20)
    supersedes_judgment_id: UUID | None = None

    @field_validator('criterion_key','protocol_version')
    @classmethod
    def key_not_blank(cls,v):
        if not v.strip(): raise ValueError('빈 값은 저장할 수 없습니다.')
        return clean_text(v)

    @field_validator('rationale')
    @classmethod
    def memo_text(cls,v): return clean_text(v)

    @model_validator(mode='after')
    def reason_or_memo(self): return self.require_reason(self.rationale)


class AssetScene(BaseModel):
    model_config = ConfigDict(extra='forbid')
    run_id: UUID
    artifact_id: UUID
    seconds: float = Field(ge=0, le=MAX_EVIDENCE_SECONDS, allow_inf_nan=False, strict=True)


class AssetJudgment(Verdict):
    scenes: list[AssetScene] = Field(default_factory=list, max_length=20)
    memo: str = Field(default='',max_length=5000)
    latest_judgment_id: UUID | None = None

    @field_validator('memo')
    @classmethod
    def memo_text(cls,v): return clean_text(v)

    @model_validator(mode='after')
    def reason_or_memo(self): return self.require_reason(self.memo)


class ReviewerChoice(BaseModel):
    reviewer_id: str = Field(pattern=r'^[a-z0-9][a-z0-9_-]{0,63}$')


class RosterChange(BaseModel):
    """enabled=false turns the pilot off; otherwise the whole active roster, as in a roster file."""
    model_config = ConfigDict(extra='forbid')
    enabled: bool
    reviewers: list[dict] = Field(default_factory=list, max_length=200)


class EvidencePoint(BaseModel):
    model_config = ConfigDict(extra='forbid')
    artifact_id: UUID
    seconds: float = Field(ge=0, le=MAX_EVIDENCE_SECONDS, allow_inf_nan=False)


class ReasonEvidence(BaseModel):
    model_config = ConfigDict(extra='forbid')
    reason: str
    run_id: UUID
    artifact_id: UUID
    seconds: float | None = Field(default=None, ge=0, le=MAX_EVIDENCE_SECONDS, allow_inf_nan=False, strict=True)


class DiscussionHint(BaseModel):
    model_config = ConfigDict(extra='forbid')
    adopted: list[UUID] = Field(max_length=20)
    lang: Literal['ko', 'en'] = 'ko'


class PersonalReview(VerdictFields):
    model_config = ConfigDict(extra='forbid')

    round_id: str = Field(pattern=ROUND_ID_PATTERN)
    memo: str = Field(default='', max_length=5000)
    evidence_ids: list[UUID] = Field(default_factory=list, max_length=20)
    evidence_points: list[EvidencePoint] = Field(default_factory=list, max_length=20)
    reason_evidence: list[ReasonEvidence] = Field(default_factory=list, max_length=20)
    supersedes_review_id: UUID | None = None

    @field_validator('reasons')
    @classmethod
    def ordered(cls, value):
        # Rubric IDs are checked against the round when saving. The first one is the main reason.
        bad = [r for r in value if not RUBRIC_ID.fullmatch(r) and not CONDITION_REASON.fullmatch(r)]
        if bad:
            raise ValueError('알 수 없는 사유입니다: '+', '.join(bad[:3]))
        return list(dict.fromkeys(value))

    @field_validator('memo')
    @classmethod
    def memo_text(cls, value):
        return clean_text(value)

    @model_validator(mode='after')
    def reason_or_memo(self):
        if len({point.artifact_id for point in self.evidence_points}) != len(self.evidence_points):
            raise ValueError('근거 파일 하나에는 시점을 하나만 기록할 수 있습니다.')
        links = {(p.reason, p.run_id, p.artifact_id, p.seconds) for p in self.reason_evidence}
        if len(links) != len(self.reason_evidence) or any(p.reason not in self.reasons for p in self.reason_evidence):
            raise ValueError('선택한 사유에 서로 다른 근거만 연결할 수 있습니다.')
        if OTHER_REASON in self.reasons and not self.memo:
            raise ValueError('기타를 선택하면 메모에 내용을 적어주세요.')
        return self.require_reason(self.memo)


class TeamReview(BaseModel):
    model_config = ConfigDict(extra='forbid')

    round_id: str = Field(pattern=ROUND_ID_PATTERN)
    action: Literal['continue', 'confirm']
    reason: str = Field(min_length=1, max_length=5000)
    outcome: Literal['pass', 'fail', 'inconclusive'] | None = None
    confirmed: bool = Field(default=False, strict=True)
    latest_judgment_id: UUID | None
    latest_discussion_id: UUID | None
    publication_at: datetime
    evidence_ids: list[UUID] = Field(default_factory=list, max_length=20)
    evidence_points: list[EvidencePoint] = Field(default_factory=list, max_length=20)
    followup_check: str = Field(default='', max_length=1000)
    followup_reviewer_id: str | None = Field(default=None, pattern=ROUND_ID_PATTERN)
    followup_date: date | None = None

    @field_validator('reason', 'followup_check')
    @classmethod
    def normalize_text(cls, value):
        return clean_text(value)

    @model_validator(mode='after')
    def validate_action(self):
        if not self.reason:
            raise ValueError('사유를 입력해주세요.')
        followup = (self.followup_check, self.followup_reviewer_id, self.followup_date)
        if len({point.artifact_id for point in self.evidence_points}) != len(self.evidence_points):
            raise ValueError('근거 파일 하나에는 시점을 하나만 기록할 수 있습니다.')
        if self.action == 'continue':
            if self.confirmed or self.outcome or self.evidence_ids or self.evidence_points or any(followup):
                raise ValueError('논의 계속에는 팀 판정이나 후속 확인을 저장할 수 없습니다.')
        elif not self.confirmed or not self.outcome or (self.outcome != 'pass' and not self.evidence_ids):
            # A pass may be confirmed without key evidence; fail and hold must cite it.
            raise ValueError('팀 결론과 핵심 근거를 선택하고 확정에 동의해주세요.')
        elif self.outcome == 'inconclusive' and not all(followup):
            raise ValueError('팀 보류에는 다음 확인, 담당, 재확인일이 필요합니다.')
        elif self.outcome != 'inconclusive' and any(followup):
            raise ValueError('후속 확인은 팀 보류에만 기록할 수 있습니다.')
        return self


def selection(request: Request):
    return Selection(request.headers.get('X-Reviewer-Browser', ''), request.headers.get('X-Reviewer-Session', ''))


def drop_tilt(row):
    """Angle of the body's local up axis to world up, in degrees."""
    q = [float(row['q'+axis]) for axis in 'wxyz']
    norm = sum(v*v for v in q)
    if not math.isclose(norm, 1, rel_tol=0, abs_tol=1e-5):
        return None
    cosine = 1 - 2*(q[1]**2 + q[2]**2)/norm
    return math.degrees(math.acos(max(-1, min(1, cosine))))


def create_app(settings: Settings | None = None):
    settings = settings or Settings.load()
    app = FastAPI(title='SimAsset Review',version='0.1.0')
    # Give the whole UI a new path when any file changes. Relative module
    # imports and CSS URLs then inherit the same version as the entry point.
    fingerprint = hashlib.sha256()
    for path in sorted(p for p in STATIC_DIR.rglob('*') if p.is_file()):
        fingerprint.update(path.relative_to(STATIC_DIR).as_posix().encode() + b'\0')
        fingerprint.update(hashlib.sha256(path.read_bytes()).digest())
    static_path = f'/static/v-{fingerprint.hexdigest()[:16]}'
    from .asset_catalog import register_catalog
    register_catalog(app, settings, static_path)
    from .engine_catalog import register_engine_routes
    register_engine_routes(app, static_path)
    register_case_search(app, PublishedCases(settings, selection), settings.state, static_path=static_path)
    app.add_middleware(TrustedHostMiddleware,allowed_hosts=['127.0.0.1','localhost','::1','testserver'])

    @app.exception_handler(RequestValidationError)
    async def invalid_input(request, error):
        # Do not echo invalid surrogate input into a UTF-8 response (or echo an
        # entire private judgment merely to explain a validation failure).
        return JSONResponse({'detail':[
            {key:item[key] for key in ('type','loc','msg')} for item in error.errors()
        ]}, status_code=422)

    @app.middleware('http')
    async def same_origin(request:Request, call_next):
        origin=request.headers.get('origin')
        if request.method not in ('GET','HEAD','OPTIONS') and origin:
            if urlsplit(origin).netloc != request.headers.get('host'):
                return JSONResponse({'detail':'같은 화면에서 요청해주세요.'},status_code=403,
                                    headers={'Cache-Control':'no-store'})
        result=await call_next(request)
        path = request.url.path
        if (path.startswith(('/api/reviewer-session','/api/variants/','/api/ops','/api/meeting-position/'))
                or path in ('/api/asset-index','/api/asset-index/search','/api/catalog','/api/runs','/api/assets','/api/review-visibility','/api/my-review-queue','/api/shared-review-queue')
                or (path.startswith('/api/runs/') and (path.count('/')==3 or path.endswith('/cohort')))):
            result.headers['Cache-Control']='no-store'
        result.headers['X-Content-Type-Options']='nosniff'
        result.headers['Referrer-Policy']='same-origin'
        return result

    @app.exception_handler(InvalidSession)
    async def invalid_session(request, error):
        return JSONResponse({'detail':'평가자를 다시 선택해주세요.'}, status_code=403)

    @app.get('/api/reviewer-session')
    def reviewer_session(request: Request, include_queues: bool = False):
        with settings.connect() as conn:
            if not enabled(conn):
                return {'enabled': False}
            roster = conn.execute('SELECT reviewer_id,name FROM reviewers WHERE active ORDER BY reviewer_id').fetchall()
            key = selection(request)
            try:
                session = key.check(conn) if key.token else None
            except InvalidSession:
                session = None
            result = {'enabled': True, 'reviewers': roster, 'session': session}
            if include_queues and session:
                result['queues'] = assigned_queues(conn, session['reviewer_id'], include_shared=True)
            return result

    @app.post('/api/reviewer-session')
    def choose_reviewer(request: Request, data: ReviewerChoice):
        with settings.connect() as conn:
            return selection(request).start(conn, data.reviewer_id)

    @app.post('/api/reviewer-session/activity')
    def reviewer_activity(request: Request):
        with settings.connect() as conn:
            if not enabled(conn):
                raise InvalidSession
            return selection(request).check(conn, touch=True)

    @app.delete('/api/reviewer-session')
    def end_review(request: Request):
        with settings.connect() as conn:
            selection(request).end(conn)
        return {'session': None}

    def artifact(artifact_id):
        with settings.connect() as conn:
            ar=find_artifacts(conn,[artifact_id]).get(str(artifact_id))
        if not ar: raise HTTPException(404,'근거 파일이 없습니다.')
        try:
            return ar, verified_artifact_path(settings.state/'objects', ar)
        except ArtifactIntegrityError as error:
            raise HTTPException(409,str(error)) from error

    @app.get('/api/asset-index')
    def index_assets(run_id: UUID | None = None):
        return asset_index(settings, run_id)

    @app.get('/api/asset-index/search')
    def search_assets(identifier: str = Query(default='', max_length=256)):
        return condition_index(settings, identifier.strip())

    @app.get('/api/runs')
    def runs(asset:str='',test:str='',version:str='',origin:str='',offset:int=Query(default=0,ge=0),variant_id:UUID|None=None):
        return list_runs(settings,asset,test,version,origin,offset,variant_id=variant_id)

    @app.get('/api/assets')
    def assets():
        return list_assets(settings)

    @app.get('/api/review-visibility')
    def review_visibility():
        with settings.connect() as conn:
            visible = asset_visibility(conn)
            return {'protected_variants': sorted(visible),
                    'visible_team_decisions': {str(file_id): decision for file_id, decision in visible.items() if decision}}

    @app.get('/api/runs/{run_id}')
    def detail(run_id:UUID):
        row=get_run(settings,run_id)
        if not row: raise HTTPException(404,'실행이 없습니다.')
        return row

    @app.get('/api/runs/{run_id}/cohort')
    def run_cohort(run_id: UUID):
        result = cohort(settings, run_id)
        if result is None:
            raise HTTPException(404, '실행이 없습니다.')
        return result

    @app.get('/api/artifacts/{artifact_id}')
    def media(artifact_id:UUID):
        ar,path=artifact(artifact_id)
        inline=ar['mime_type'] in ('video/mp4','video/webm','image/png','image/jpeg')
        return FileResponse(path,media_type=ar['mime_type'],filename=Path(ar['filename']).name,
                            content_disposition_type='inline' if inline else 'attachment')

    @app.get('/api/runs/{run_id}/series')
    def series(run_id:UUID, channel:Literal['asset','probe','pick','soft']='asset'):
        filename = 'timeseries.csv' if channel == 'asset' else f'timeseries_{channel}.csv'
        if channel == 'soft':
            filename = 'soft_steps.csv'
        units = {
            'soft': {'t':'s','node_speed_rms_mm_s':'mm/s','lowest_node_z_mm':'mm','below_limit_s':'s'},
            'asset': {'t':'s','z':'mm','max_pen':'mm'},
            'probe': {'t':'s','depth_mm':'mm','ball_z_mm':'mm','inside_opening':'bool'},
            'pick': {'t':'s','phase':'index','grip_x_mm':'mm','grip_y_mm':'mm','grip_z_mm':'mm',
                     'q_l_mm':'mm','q_r_mm':'mm','pad_contacts':'count','pad_pen_mm':'mm','palm_contact':'bool'},
        }[channel]
        with settings.connect() as conn:
            # Only serve an auxiliary CSV validated by the current test's adapter.
            row=conn.execute('''SELECT ar.artifact_id, p.test_type FROM run_artifacts ar
                JOIN test_runs r USING(run_id) JOIN test_cases c USING(case_id)
                JOIN test_protocols p USING(protocol_id)
                WHERE ar.run_id=%s AND ar.filename=%s AND
                    (%s='asset' OR p.test_type=%s OR
                    (%s='soft' AND p.protocol_version IN ('isaac-extra-v1-surface-none','isaac-extra-v1-volume-none')))''',
                (run_id, filename, channel, channel, channel)).fetchone()
        if not row: return {'points':[],'units':units}
        _,path=artifact(row['artifact_id'])
        drop = channel == 'asset' and row['test_type'] == 'drop'
        rows = []
        with path.open(encoding='utf-8-sig',newline='') as f:
            for x in csv.DictReader(f):
                if channel == 'soft':
                    x['t'] = x['time_s']
                point = {key:float(x[key]) if x[key].strip() else None for key in units}
                if drop:
                    point['tilt_deg'] = drop_tilt(x)
                rows.append(point)
        if drop:
            units['tilt_deg'] = 'deg'
        # Return all validated samples: decimation must not hide brief penetration peaks.
        return {'points':rows,'units':units}

    @app.post('/api/runs/{run_id}/judgments',status_code=201)
    def judge(run_id:UUID,data:Judgment,request:Request):
        try: return add_judgment(settings,run_id,data.model_dump(),selection(request))
        except KeyError as e: raise HTTPException(404,str(e)) from e
        except ValueError as e: raise HTTPException(409,str(e)) from e

    @app.get('/api/variants/{variant_id}')
    def variant(variant_id:UUID):
        review=get_asset_review(settings,variant_id)
        if not review: raise HTTPException(404,'에셋 파일을 찾을 수 없습니다.')
        return review

    @app.post('/api/variants/{variant_id}/judgments',status_code=201)
    def judge_asset(variant_id:UUID,data:AssetJudgment,request:Request):
        try: return add_asset_judgment(settings,variant_id,data.model_dump(),selection(request))
        except KeyError as e: raise HTTPException(404,str(e)) from e
        except ValueError as e: raise HTTPException(409,str(e)) from e

    @app.get('/api/my-review-queue')
    def my_review_queue(request: Request, include_shared: bool = False):
        return read_my_review_queue(settings, selection(request), include_shared=include_shared)

    @app.get('/api/shared-review-queue')
    def shared_review_queue(request: Request, offset: int = Query(default=0, ge=0),
                            limit: int = Query(default=12, ge=0, le=24),
                            sort: str = Query(default='default', pattern='^(default|fail_ratio|fail_ratio_asc)$'),
                            q: str = Query(default='', max_length=200),
                            decision: str = Query(default='all', pattern='^(all|undecided|decided|pass|fail|inconclusive)$')):
        return read_shared_queue(settings, selection(request), offset, limit, sort, q.strip(), decision)

    @app.get('/api/variants/{variant_id}/shared-review')
    def shared_review(variant_id: UUID, request: Request, round_id: str = Query(pattern=ROUND_ID_PATTERN)):
        try:
            from .review_hints import enabled as ai_enabled
            result = read_shared_detail(settings, variant_id, round_id, selection(request))
            if result.get('opinions') and ai_enabled():
                result['ai_enabled'] = True
            return result
        except ReviewUnavailable as error:
            raise HTTPException(404, '조회할 수 있는 공동 검토 사례가 없습니다.') from error

    from .meeting_position import register_positions
    register_positions(app, shared_review, selection)

    @app.get('/api/variants/{variant_id}/review-publication')
    def review_publication(variant_id: UUID, request: Request, round_id: str = Query(pattern=ROUND_ID_PATTERN)):
        return read_publication(settings, variant_id, round_id, selection(request))

    @app.get('/api/variants/{variant_id}/team-decision')
    def team_decision(variant_id: UUID, request: Request, round_id: str = Query(pattern=ROUND_ID_PATTERN)):
        try:
            return decision_state(settings, variant_id, round_id, selection(request))
        except ReviewUnavailable as error:
            raise HTTPException(404, '조회할 수 있는 공동 검토 사례가 없습니다.') from error

    @app.post('/api/variants/{variant_id}/team-decision', status_code=201)
    def save_team_decision(variant_id: UUID, data: TeamReview, request: Request):
        try:
            return record_team_review(settings, variant_id, selection(request), data)
        except ReviewUnavailable as error:
            raise HTTPException(404, '조회할 수 있는 공동 검토 사례가 없습니다.') from error
        except DecisionForbidden as error:
            raise HTTPException(403, '이 파일의 기록 담당만 팀 결론을 저장할 수 있습니다.') from error
        except ValueError as error:
            raise HTTPException(409, str(error)) from error

    @app.get('/api/variants/{variant_id}/personal-review')
    def personal_review(variant_id: UUID, request: Request, round_id: str | None = Query(default=None, pattern=ROUND_ID_PATTERN)):
        try:
            return read_personal_review(settings, variant_id, selection(request), round_id)
        except ReviewUnavailable as error:
            raise HTTPException(404, '조회할 수 있는 개인 평가 배정이 없습니다.') from error

    @app.post('/api/variants/{variant_id}/discussion-hint')
    def discussion_hint(variant_id: UUID, data: DiscussionHint, request: Request,
                        round_id: str = Query(pattern=ROUND_ID_PATTERN)):
        from .discussion_hints import discussion

        before = shared_review(variant_id, request, round_id)
        opinions = before.get('opinions') or []
        if len(opinions) < 2 or not all(o.get('reviewer_id') and o.get('reviewer_name') for o in opinions):
            raise HTTPException(409, 'Closed, published reviews required')
        try:
            answer = discussion(before, {str(item) for item in data.adopted}, data.lang)
        except ValueError as error:
            raise HTTPException(409, 'Evidence is outside the published review') from error
        if shared_review(variant_id, request, round_id) != before:
            raise HTTPException(409, 'Review evidence has changed')
        return answer

    @app.post('/api/variants/{variant_id}/review-hint')
    def review_hint(variant_id: UUID, request: Request, round_id: str = Query(pattern=ROUND_ID_PATTERN)):
        from .review_hints import hint
        def published():
            if not shared_review(variant_id, request, round_id).get('opinions'):
                raise HTTPException(409, 'Closed, published reviews required')

        published()
        assignment = personal_review(variant_id, request, round_id)['assignment']
        try:
            result = hint(settings, variant_id, assignment)
            published()
            return result
        except ArtifactIntegrityError as error:
            raise HTTPException(409, 'Review evidence has changed') from error

    @app.post('/api/variants/{variant_id}/personal-review', status_code=201)
    def submit_personal_review(variant_id: UUID, data: PersonalReview, request: Request):
        try:
            return save_personal_review(settings, variant_id, selection(request), data)
        except ReviewUnavailable as error:
            raise HTTPException(404, '조회할 수 있는 개인 평가 배정이 없습니다.') from error
        except ValueError as error:
            raise HTTPException(409, str(error)) from error

    @app.get('/api/imports')
    def imports():
        with settings.connect() as conn:
            return conn.execute('''SELECT attempt_id,source_namespace,bundle_sha256,run_id,status,
               diagnostics,created_at FROM import_attempts ORDER BY created_at DESC LIMIT 100''').fetchall()

    @app.post('/api/imports')
    async def import_run(request:Request, source:str=Query(min_length=1,max_length=500),
                         namespace:str=Query(min_length=1,max_length=128),
                         origin:Literal['team_shared','local_reproduction']=Query()):
        """Import one run folder sent as an uncompressed tar, so files are kept on this server."""
        if not namespace.strip() or '\x00' in namespace+source:
            raise HTTPException(422,'namespace와 source를 확인해주세요.')
        with tempfile.TemporaryDirectory(prefix='simasset-upload-') as temp:
            tar_path,run=Path(temp)/'run.tar',Path(temp)/'run'
            run.mkdir()
            size=0
            with tar_path.open('wb') as f:
                async for chunk in request.stream():
                    size+=len(chunk)
                    if size>UPLOAD_TAR_BYTES: raise HTTPException(413,'한 결과는 256 MiB까지 받습니다.')
                    await run_in_threadpool(f.write,chunk)
            try: await run_in_threadpool(unpack_run,tar_path,run)
            except (ValueError,tarfile.TarError,OSError) as e:
                raise HTTPException(422,f'결과 묶음을 열 수 없습니다: {e}') from e
            return await run_in_threadpool(import_bundle,settings,run,namespace,origin,'upload:'+source)

    # Operator page. The same functions as `simasset-review reviewers` / `review-rounds`.
    @app.get('/api/ops')
    def operations():
        return read_operations(settings)

    @app.put('/api/ops/reviewers')
    def operations_reviewers(data: RosterChange):
        try:
            configure(settings, parse_roster(data.reviewers) if data.enabled else None)
        except ValueError as error:
            raise HTTPException(409, str(error)) from error
        return read_operations(settings)

    @app.get('/api/ops/candidates')
    def operations_candidates(namespace: list[str] = Query(min_length=1, max_length=50)):
        if any(not 1 <= len(name) <= 128 for name in namespace):
            raise HTTPException(422, '실행 묶음 이름을 확인해주세요.')
        return round_candidates(settings, namespace)

    @app.post('/api/ops/rounds')
    def operations_round(manifest: RoundManifest, check: bool = False):
        try:
            apply_round(settings, manifest, check_only=check)
        except (ValueError, OSError) as error:
            raise HTTPException(409, str(error)) from error
        return {'round_id': manifest.round_id, 'targets': len(manifest.targets), 'checked': check}

    @app.post('/api/ops/rounds/{round_id}/{action}')
    def operations_close(round_id: str, action: Literal['close', 'hold', 'reopen']):
        try:
            if action == 'reopen':
                reopen_round(settings, round_id)
            else:
                close_round(settings, round_id, hold=action == 'hold')
        except ValueError as error:
            raise HTTPException(409, str(error)) from error
        return read_operations(settings)

    @app.get('/api/health')
    def health():
        with settings.connect() as conn: conn.execute('SELECT 1')
        return {'status':'ok','scope':'local-prototype'}

    html = (STATIC_DIR/'index.html').read_text(encoding='utf-8')
    html = html.replace('"/static/', f'"{static_path}/')

    @app.get('/')
    @app.api_route('/static/index.html', methods=['GET', 'HEAD'], include_in_schema=False)
    def index():
        return HTMLResponse(html, headers={'Cache-Control': 'no-store'})

    ops_html = (STATIC_DIR/'ops.html').read_text(encoding='utf-8').replace('"/static/', f'"{static_path}/')

    @app.get('/ops', include_in_schema=False)
    def ops_page():
        return HTMLResponse(ops_html, headers={'Cache-Control': 'no-store'})

    app.mount(static_path, StaticFiles(directory=STATIC_DIR), name='versioned_static')
    app.mount('/static', StaticFiles(directory=STATIC_DIR), name='static')
    return app
