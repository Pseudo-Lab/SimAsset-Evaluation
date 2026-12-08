import {attribute, join, locale, m, setText, t} from './i18n.mjs';
import {format, keyMetrics, seriesSegments} from './view-model.mjs';

// Comparisons share axes, never synthesize observations or convert missing values to zero.
export function chartChoices(series, auxiliary) {
  const choices=[];
  if(auxiliary?.points.length){
    const points=auxiliary.points;
    if('depth_mm' in points[0])choices.push({points,key:'depth_mm',title:'공의 진입 깊이',short:'진입 깊이'});
    if('pad_pen_mm' in points[0])choices.push({points,key:'pad_pen_mm',title:'파지 패드 관통 깊이',short:'패드 관통'});
  }
  if(series.points.length)choices.push(
    {points:series.points,key:'max_pen',title:'접촉 관통 깊이',short:'관통 깊이'},
    {points:series.points,key:'z',title:'질량중심 높이',short:'질량중심'});
  return choices;
}
export function chartDomain(collections, key) {
  let start=Infinity,end=-Infinity,low=Infinity,high=-Infinity;
  for(const points of collections)for(const point of points){
    if(!Number.isFinite(point.t))continue;
    start=Math.min(start,point.t);end=Math.max(end,point.t);
    if(Number.isFinite(point[key])){low=Math.min(low,point[key]);high=Math.max(high,point[key]);}
  }
  const hasValues=Number.isFinite(low);
  if(!Number.isFinite(start)){start=0;end=1;}
  if(!hasValues){low=0;high=0;}
  const span=high-low,padding=span?span*.08:Math.max(Math.abs(high)*.1,1)/2;
  return {start,end,min:low-padding,max:high+padding,hasValues};
}
export function observationAt(points, key, time) {
  const timeline=points.filter(p=>Number.isFinite(p.t));
  if(!timeline.length || !Number.isFinite(time) || time<timeline[0].t || time>timeline.at(-1).t)return null;
  let nearest=timeline[0];
  for(const point of timeline)if(Math.abs(point.t-time)<Math.abs(nearest.t-time))nearest=point;
  return {t:nearest.t,value:Number.isFinite(nearest[key])?nearest[key]:null};
}
export function comparisonOptions(runs, current, pinned) {
  const allowed=pinned && new Set(pinned.map(run=>run.run_id));
  const hash=String(current.config.common_hash || '').toLowerCase();
  return runs.filter(r=>(!allowed || allowed.has(r.run_id)) && r.run_id!==current.run_id && r.test_type===current.test_type
      && String(r.common_hash || '').toLowerCase()===hash)
    .sort((a,b)=>Number(b.asset===current.asset)-Number(a.asset===current.asset)
      || Number(b.condition!==current.config.condition)-Number(a.condition!==current.config.condition)
      || Number(b.videos>0)-Number(a.videos>0));
}
export function clipTime(time,duration) {
  return Number.isFinite(time)&&Number.isFinite(duration)&&duration>0?Math.max(0,Math.min(time,duration)):null;
}

// Playback metadata must be present before reopening a stored clip position.
export function seekClip(video,seconds) {
  const position=clipTime(seconds,video.duration);
  if(position!==null)video.currentTime=position;
}

// Rendered clips use common.video.fps from simasset_env/common/config.yaml.
export const CLIP_FPS=30;
export function frameCount(duration,fps=CLIP_FPS) {
  return Number.isFinite(duration)&&duration>0?Math.max(1,Math.round(duration*fps)):0;
}
export function frameAt(time,duration,fps=CLIP_FPS) {
  const total=frameCount(duration,fps);
  if(!total)return null;
  return Math.max(0,Math.min(total-1,Math.floor((Number.isFinite(time)?time:0)*fps+1e-6)));
}
// Seek to the middle of a frame so the browser shows that frame and not its neighbour.
export function frameTime(frame,duration,fps=CLIP_FPS) {
  const total=frameCount(duration,fps);
  if(!total)return null;
  return Math.min(duration,(Math.max(0,Math.min(total-1,frame))+.5)/fps);
}

const comparisonLabels = {
  sameCondition: ['같은 조건', 'Same condition'],
  differentCondition: ['다른 조건', 'Different condition'],
  unknownCondition: ['조건 미기록', 'Condition unrecorded'],
  pairedPlayback: ['동시 재생', 'Synchronized playback'],
  missingMetric: ['미산출', 'Not calculated'],
  modeMatch: ['운동 모드 일치', 'Motion mode match'],
  kineticFriction: ['동마찰계수', 'Kinetic friction coefficient'],
  simulationTime: ['시뮬레이션 시간 (s)', 'Simulation time (s)'],
  videoView: ['영상 보기 방식', 'Video view'],
  openAssessment: ['평가 열기', 'Open assessment'],
};

// Keep comparison copy local and update bound DOM text on language changes.
export function comparisonText(key) {
  return () => comparisonLabels[key]?.[locale()==='en-US'?1:0] ?? t(key);
}

export function comparisonGroups(runs, current) {
  const groups = {sameCondition: [], differentCondition: [], unknownCondition: []};
  const condition = current.config.condition;
  for (const run of runs) {
    const key = !condition || !run.condition ? 'unknownCondition' :
      run.condition === condition ? 'sameCondition' : 'differentCondition';
    groups[key].push(run);
  }
  return Object.entries(groups).filter(([, candidates]) => candidates.length);
}

function measurement(metric) {
  if (!metric?.valid) return null;
  if (Number.isFinite(metric.metric_value)) return {value: metric.metric_value, unit: ['bool','1'].includes(metric.unit) ? '' : metric.unit ?? ''};
  if (typeof metric.metric_text === 'string' && metric.metric_text !== '') {
    return {value: metric.metric_text, unit: ''};
  }
  return null;
}

export function comparisonMetricRows(runs) {
  const stored = runs.map(run => new Map(run.metrics.map(row => [row.metric_name, row])));
  const headline = runs.map(run => new Map(keyMetrics(run).map(metric => [metric.key, metric])));
  const primary = new Map(headline.flatMap(metrics => [...metrics].map(([key, metric]) => [key, metric.label])));
  if (runs[0]?.test_type === 'incline') {
    primary.set('mode_match', 'modeMatch');
    primary.set('mu_k_eff', 'kineticFriction');
  }
  const order = runs[0]?.test_type === 'incline' ? [...new Set(['mode_match', 'mu_k_eff', ...primary.keys()])] : [...primary.keys()];
  const featured = order.map(key => ({
    key, label: primary.get(key), cells: runs.map((_, index) => {
      const metric = headline[index].get(key);
      if (metric) {
        const {value, unit} = metric;
        return Number.isFinite(value) || (typeof value === 'string' && value !== '') ? {value, unit} : null;
      }
      return measurement(stored[index].get(key));
    }),
  }));
  const remaining = [...new Set(stored.flatMap(metrics => [...metrics.keys()]))].filter(key => !primary.has(key));
  return {
    featured,
    rest: remaining.map(key => ({key, label: key, cells: stored.map(metrics => measurement(metrics.get(key)))})),
  };
}

export function comparisonVideos(runs) {
  const clips = runs.map(run => run.artifacts.filter(item => item.artifact_type === 'video')
    .sort((a, b) => Number(b.filename === 'clip_visual.mp4') - Number(a.filename === 'clip_visual.mp4')));
  const common = clips[0].filter(clip => clips[1].some(item => item.filename === clip.filename));
  // Keep the per-run selectors whenever they expose additional clips.
  const shared = common.length && clips.every(list => list.length === common.length) ? common : [];
  return {clips, paired: clips.every(list => list.length > 0), shared};
}

export function overlayChoices(bundles) {
  const choices = bundles.map(bundle => chartChoices(bundle.series, bundle.auxiliary));
  const definitions = new Map(choices.flat().map(choice => [choice.key, choice]));
  return [...definitions.values()].map(({key, title, short}) => {
    const collections = choices.map(list => list.find(choice => choice.key === key)?.points ?? []);
    return {key, title, short, collections, domain: chartDomain(collections, key)};
  });
}

const svgNamespace = 'http://www.w3.org/2000/svg';
function plotElement(tag, attributes) {
  const element = document.createElementNS(svgNamespace, tag);
  for (const [name, value] of Object.entries(attributes)) attribute(element, name, value);
  return element;
}

function firstAtOrAfter(samples, time, getTime) {
  let start = 0, end = samples.length;
  while (start < end) {
    const index = Math.floor((start + end) / 2);
    if (getTime(samples[index]) < time) start = index + 1;
    else end = index;
  }
  return start;
}

export function renderComparisonPlot(container, choice) {
  const {key, collections, domain, title} = choice;
  const a11yLabel = m('{label} 시계열. 좌우 방향키로 관측값 탐색', {label: m(title)});
  const plot = plotElement('svg', {role: 'img', 'aria-label': a11yLabel, tabindex: 0});
  const readout = document.createElement('output');
  readout.className = 'compare-desk-observations';
  const timelines = collections.map(points => points.filter(point => Number.isFinite(point.t)).sort((a, b) => a.t - b.t));
  const samples = [...new Set(timelines.flatMap(points => points.map(point => point.t)))].sort((a, b) => a - b);
  const series = collections.map(points => seriesSegments(points, key));
  let time = samples[0], scale, cursor, dots;
  container.replaceChildren(plot, readout);

  function inspect(value) {
    time = value;
    if (!scale) return;
    const {x, y} = scale;
    cursor.setAttribute('x1', x(time));
    cursor.setAttribute('x2', x(time));
    const observations = timelines.map((points, index) => {
      const right = firstAtOrAfter(points, time, point => point.t);
      const following = points[right], preceding = points[right - 1];
      // Do not imply a value outside a run's observed interval.
      const sample = following && (following.t === time || preceding)
        ? (preceding && time - preceding.t <= following.t - time ? preceding : following)
        : null;
      const hasValue = Number.isFinite(sample?.[key]);
      dots[index].setAttribute('visibility', hasValue ? 'visible' : 'hidden');
      if (hasValue) {
        dots[index].setAttribute('cx', x(sample.t));
        dots[index].setAttribute('cy', y(sample[key]));
      }
      return hasValue ? `${format(sample[key])} mm (${format(sample.t, 5)} s)` : comparisonText('missingMetric');
    });
    setText(readout, join(`${format(time, 4)} s · A `, observations[0], ' · B ', observations[1]));
  }

  function draw() {
    const width = Math.max(200, plot.clientWidth);
    const height = Math.max(145, plot.clientHeight);
    const left = 46, right = width - 14, top = 12, bottom = height - 29;
    const x = value => left + (value - domain.start) / (domain.end - domain.start || 1) * (right - left);
    const y = value => bottom - (value - domain.min) / (domain.max - domain.min) * (bottom - top);
    scale = {x, y, left, right, width};
    plot.setAttribute('viewBox', `0 0 ${width} ${height}`);
    plot.replaceChildren();
    function label(value, x, y, anchor) {
      const text = plotElement('text', {x, y, 'text-anchor': anchor});
      setText(text, format(value, 3));
      return text;
    }
    for (let i = 0; i <= 4; i++) {
      const value = domain.min + (domain.max - domain.min) * i / 4;
      plot.append(plotElement('line', {class:'compare-desk-gridline', x1:left, x2:right, y1:y(value), y2:y(value)}),
        label(value, left - 6, y(value) + 4, 'end'));
    }
    const ticks = width < 370 ? 3 : 6;
    for (let i = 0; i <= ticks; i++) {
      const seconds = domain.start + (domain.end - domain.start) * i / ticks;
      plot.append(plotElement('line', {class:'compare-desk-gridline', x1:x(seconds), x2:x(seconds), y1:top, y2:bottom}),
        label(seconds, x(seconds), bottom + 16, 'middle'));
      if (domain.start === domain.end) break;
    }
    series.forEach((segments, index) => {
      const className = index ? 'compare-desk-series-b' : 'compare-desk-series-a';
      for (const segment of segments) {
        if (segment.length === 1) {
          plot.append(plotElement('circle', {class:className, cx:x(segment[0].t), cy:y(segment[0][key]), r:3}));
        } else {
          plot.append(plotElement('polyline', {class:className, points:segment.map(point => `${x(point.t)},${y(point[key])}`).join(' ')}));
        }
      }
    });
    cursor = plotElement('line', {class:'compare-desk-cursor', y1:top, y2:bottom});
    dots = series.map((_, index) => plotElement('circle', {class:index?'compare-desk-series-b':'compare-desk-series-a', r:3}));
    plot.append(cursor, ...dots);
    inspect(time);
  }

  function inspectPointer(event) {
    if (!scale) return;
    const rect = plot.getBoundingClientRect();
    if (!rect.width) return;
    const pixel = (event.clientX - rect.left) * scale.width / rect.width;
    const fraction = Math.max(0, Math.min(1, (pixel - scale.left) / (scale.right - scale.left)));
    inspect(domain.start + fraction * (domain.end - domain.start));
  }
  plot.addEventListener('pointermove', inspectPointer);
  plot.addEventListener('pointerdown', inspectPointer);
  plot.addEventListener('keydown', event => {
    if (!['ArrowLeft','ArrowRight','Home','End'].includes(event.key)) return;
    event.preventDefault();
    if (event.key === 'Home') inspect(samples[0]);
    else if (event.key === 'End') inspect(samples.at(-1));
    else {
      const right = firstAtOrAfter(samples, time, sample => sample);
      const next = right + (samples[right] === time ? 1 : 0);
      inspect(event.key === 'ArrowRight' ? samples[next] ?? samples.at(-1) : samples[right - 1] ?? samples[0]);
    }
  });
  const observer = new ResizeObserver(draw);
  observer.observe(plot);
  draw();
  return () => observer.disconnect();
}
