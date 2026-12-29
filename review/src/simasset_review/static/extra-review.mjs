// Isaac extra results have no validated mapping between clip frames and physics steps.
export function extraKind(run) {
  const kind=run.extra_kind ?? run.config?.kind ?? run.raw_meta?.kind;
  return ['parts','surface','volume'].includes(kind)?kind:null;
}
export function isExtra(run) {
  return Boolean(extraKind(run) || run.test_type==='joint' ||
    run.protocol_version?.startsWith('isaac-extra-') ||
    run.artifacts?.some(file=>file.filename==='result.json'));
}

export const kindLabels={parts:'복수 강체',surface:'표면 연체',volume:'체적 연체'};
export const replayLabels={parts:'부품 자세 재생',soft:'연체 변형 재생'};
export function videoMessage(run) {
  const status=run.video_status ?? run.raw_meta?.video_status;
  return ({
    bake_failed:'재생 장면 생성 실패',
    render_failed:'영상 렌더링 실패',
    not_requested:'영상 요청 안 함',
    pending:'영상 생성 미완료',
    frames_ready:'프레임 생성 완료 · 등록된 영상 없음',
  })[status] ?? '등록된 영상 없음';
}

// Use recorded display units. In particular, a joint can be linear or angular.
export function extraFields(run) {
  const kind=extraKind(run);
  const unit=run.raw_meta?.metrics?.unit ?? run.metrics?.unit;
  const jointUnit=['mm','deg'].includes(unit)?unit:null;
  return run.test_type==='joint' ? [
    ['goal',unit==='deg'?'목표 각도':'목표 위치',jointUnit],
    ['final',unit==='deg'?'최종 각도':'최종 위치',jointUnit],['miss','목표 오차',jointUnit],
  ] : kind==='parts' ? [
    ['root_tilt_deg','기준 부품 기울기','deg'],['max_floor_penetration_mm','최대 바닥 관통','mm'],
    ['settle_time_s','정지 시간','s'],
  ] : [
    ['max_stretch_p99_pct','최대 신장률 (P99)','%'],
    kind==='surface'?['final_area_change_pct','최종 면적 변화율','%']:['final_volume_change_pct','최종 부피 변화율','%'],
    ['settle_time_s','정지 시간','s'],
  ];
}

export function extraMetrics(run) {
  return extraFields(run).map(([key,label,expected])=>{
    const item=run.metrics.find(m=>m.metric_name===key);
    const raw=item?.raw_value;
    const value=item?.valid && item.raw_unit===expected && expected &&
      (typeof raw==='number' || (typeof raw==='string' && raw.trim())) ? Number(raw) : null;
    return Number.isFinite(value)
      ? {key,label,unit:expected,value,reason:''}
      : {key,label,unit:'',value:null,reason:'미측정'};
  });
}

export const softFields = {
  node_speed_rms_mm_s:{title:'절점 속력 RMS',short:'절점 속력',unit:'mm/s'},
  lowest_node_z_mm:{title:'가장 낮은 절점 높이',short:'최저 높이',unit:'mm'},
  below_limit_s:{title:'속력 기준 미만 연속 시간',short:'기준 미만 시간',unit:'s'},
};
