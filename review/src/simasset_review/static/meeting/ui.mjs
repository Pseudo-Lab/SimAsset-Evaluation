export const $ = (id) => document.getElementById(id),
  esc = (s) => String(s).replace(/[&<>"']/g, (c) => '&#' + c.charCodeAt(0) + ';');
const paths = {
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
export const names = {
  libero_white_bowl_sim: '흰 그릇',
  libero_red_bowl_sim: '빨간 그릇',
  libero_akita_black_bowl_sim: '아키타 검정 그릇',
  libero_simple_rack_sim: '선반',
  libero_bbq_sauce_sim: '바비큐 소스',
  libero_basket_sim: '바구니',
  libero_chefmate_8_frypan_sim: '셰프메이트 프라이팬',
  libero_ketchup_sim: '케첩',
  libero_salad_dressing_sim: '샐러드 드레싱',
  libero_glazed_rim_porcelain_ramekin_sim: '도자기 라메킨',
};
export const kr = {
  d00441: '주방 그릇',
  d00290: '달걀 트레이',
  d00329: '프라이팬',
  d00116: '도자기 물병',
  d00228: '유리컵',
  d00048: '병 모양 용기',
  d00274: '식기 건조대',
  n00155: '긴 세면대',
  d00555: '오일',
  d00021: '피망',
  d00981: '나무 주걱',
  n00588: '청소용 철제 양동이',
  d00024: '검은 병',
  n01007: '작은 망치',
  d00205: '조리도구 꽂이',
  d00073: '거름망 그릇',
  d00915: '거품기',
  n00738: '노란 페인트 용기',
  n02102: '플라스틱 양동이',
  d00298: '에스프레소 잔',
  d00904: '채소 그릇',
  d00261: '장식용 램프',
  d00055: '바구니 그릇',
  d00081: '빵 바구니',
  d00054: '그릇',
  n01118: '검은 크레이트',
  n00996: '박스 커터',
  n01535: '모서리 레일',
  n00154: '세면대',
  d00262: '장식용 식물',
  d00375: '허브',
  d00236: '컵형 냄비',
  n00291: '붕대',
  n00765: '페인트 튜브',
  n01973: '양동이',
  d00339: '유리잔',
  n00347: '손톱 (Hand saw)',
  n00372: '탬퍼',
  d00063: '레몬 그릇',
  d00720: '서빙 트레이',
  d00056: '그릇형 용기',
  d00192: '쿠키 용기',
  d00505: '저울',
  d00305: '꽃',
  d00923: '나무 숟가락',
  d00219: '크루아상',
  d00223: '컵 그릇',
  n00831: '팔레트 나이프',
  '000256': '주황색 호이스트',
  d00378: '허브 화분',
  d00493: '수평계',
  n00785: '페인트 튜브 2',
  d00149: '커피잔',
  n00327: '멸균 용기',
  d00234: '머그잔',
  d00217: '크림 피처',
  d00947: '닭다리',
  d00039: '강판',
  n00371: '흡입 기구',
  d00175: '보관용 그릇',
  d00068: '냄비 그릇',
  d00245: '소금 용기',
  n00349: '나이프',
};
export const short = (x) => (x.asset.split('_')[1] || '').split('-')[0],
  name = (x) =>
    names[x.asset] ||
    kr[short(x)] ||
    x.asset
      .replace(/^palatial_([nd]?\d+-)?/, '')
      .replace(/_sim$/, '')
      .replace(/-[0-9a-f]{6}$/, '')
      .replaceAll('-', ' ');
export const fact = (a, b) => '<div class="fact"><span>' + esc(a) + '</span><b>' + esc(b) + '</b></div>';
