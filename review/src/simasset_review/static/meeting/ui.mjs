import {searchText} from '../unicode.mjs';
import assetNames from './asset-names.json' with { type: 'json' };
export const { names, kr } = assetNames;
export const $ = (id) => document.getElementById(id),
  esc = (s) => String(s).replace(/[&<>"']/g, (c) => '&#' + c.charCodeAt(0) + ';');
const paths = {
  panel: 'M3 4h18v16H3ZM15 4v16M8 9l3 3-3 3',
  close: 'M6 6l12 12M18 6L6 18',
  share: 'M9 10l6-4M9 14l6 4M9 12a3 3 0 1 1-6 0 3 3 0 0 1 6 0M21 5a3 3 0 1 1-6 0 3 3 0 0 1 6 0M21 19a3 3 0 1 1-6 0 3 3 0 0 1 6 0',
  link: 'M8 12l-2 2a4 4 0 0 0 6 6l4-4a4 4 0 0 0-1-6 M16 12l2-2a4 4 0 0 0-6-6L8 8a4 4 0 0 0 1 6 M9 15l6-6',
  contract: 'M3 9h6V3M15 3v6h6M3 15h6v6M15 21v-6h6',
  filter: 'M3 6h10m4 0h4M3 12h4m4 0h10M3 18h10m4 0h4M13 4h4v4h-4zM7 10h4v4H7zM13 16h4v4h-4z',
  left: 'M15 5l-7 7 7 7',
  right: 'M9 5l7 7-7 7',
  back: 'M5 5v14M19 5l-11 7 11 7Z',
  next: 'M19 5v14M5 5l11 7-11 7Z',
  search: 'M17 17l5 5M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0',
  rail: 'M3 4h18v16H3ZM9 4v16',
  sun: 'M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0M12 1v2M12 21v2M1 12h2M21 12h2M4 4l1 1M19 19l1 1M19 5l1-1M4 20l1-1',
  moon: 'M21 13A9 9 0 1 1 11 3a8 8 0 0 0 10 10Z',
  external: 'M5 19L19 5M6 5h13v13',
  download: 'M12 3v12M7 10l5 5 5-5M4 16v5h16v-5',
  play: 'M6 4l13 8-13 8Z',
  pause: 'M8 5v14M16 5v14',
  expand: 'M3 9V3h6M15 3h6v6M21 15v6h-6M9 21H3v-6',
  zoom: 'M17 17l5 5M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0M6 10h8M10 6v8',
  clock: 'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0M12 6v6l4 2',
};
export const icon = (k) =>
  '<svg aria-hidden="true" class="ico" viewBox="0 0 24 24" fill="' +
  (k === 'play' ? 'currentColor' : 'none') +
  '" stroke="currentColor" stroke-width="' +
  (k === 'pause' ? 3 : 1.7) +
  '" stroke-linejoin="round" stroke-linecap="round"><path d="' +
  paths[k] +
  '"/></svg>';
export const btn = (key, label, id) =>
  '<button id="' +
  id +
  '" title="' +
  label +
  '" aria-label="' +
  label +
  '" class="icon">' +
  icon(key) +
  '</button>';
export const desc = {
  rg6_160: 'RG6',
  rhp12_106: 'RHP12',
  base: '기본 자세',
  yaw90: '회전 90°',
  tilt30: '기울기 30°',
  single_hull: '단일 볼록체',
  decomposed: '볼록 분해',
  geom_axis_max: '최대 축',
  geom_axis_mid: '중간 축',
  geom_axis_min: '최소 축',
};
export const tests = {
  pick: '집어 옮기기',
  probe: '홈 검사',
  drop: '낙하',
  settle: '가만히 두기',
  incline: '빗면',
  spin: '회전',
};
export const nameRun = (t, c) => esc((tests[t] || t) + ' · ' + (desc[c] || c));
export function short({asset}){
  const match=/^(?:palatial_([nd]?\d+)-.+|([nd]?\d+)(?:_sim(?:_json)?)?)$/i.exec(asset);
  return match?(match[1]||match[2]).toLowerCase():'';
}
export function registeredName(asset){
  return Object.hasOwn(names,asset)?names[asset]:kr[short({asset})];
}
export const name = (x) =>
    registeredName(x.asset) ||
    x.asset
      .replace(/^palatial_([nd]?\d+-)?/, '')
      .replace(/_sim$/, '')
      .replace(/-[0-9a-f]{6}$/, '')
      .replaceAll('-', ' ');
export const fact = (a, b) => '<div class="fact"><span>' + esc(a) + '</span><b>' + esc(b) + '</b></div>';

// Aliases supplement the original identifier and the shared dictionary, in either interface language.
export function matchesAsset(raw, query, display = '') {
  const clean = (value) => searchText(value).replace(/\s+/gu, '');
  const term = clean(query);
  return !term || [raw, display, registeredName(raw)].some(value => value && clean(value).includes(term));
}
