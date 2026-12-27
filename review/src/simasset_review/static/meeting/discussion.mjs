import { citations, compileNote, renderCitations, words } from './decision-evidence.mjs';
import { createDecisionDrawer as mountDrawer } from './discussion-drawer.mjs';

export const createDecisionDrawer = () => mountDrawer(renderNote);

// Only explicit selections within one published case. Never match opinions by position or text.
export function togglePin(pins, item) {
  if (pins.includes(item)) return pins.filter((other) => other !== item);
  return pins.length < 2 ? [...pins, item] : pins;
}

export function noteKey(row) {
  return JSON.stringify([row.round_id, row.variant_id, row.asset_hash]);
}

export function noteWithScene(text, label, points) {
  const stamps = points
    .filter((p) => Number.isFinite(p.seconds) && p.seconds >= 0)
    .map((p) =>
      [
        p.slot,
        p.channel === 0 ? words('외형', 'Visual') : p.channel === 1 ? words('충돌 형상', 'Collision') : p.channel === 2 ? words('측면', 'Side') : '',
        p.seconds.toFixed(3) + words('초', ' s'),
      ]
        .filter(Boolean)
        .join(' ')
    );
  if (!stamps.length) return text;
  const line = label + ' · ' + stamps.join(' / ');
  return text.split('\n').includes(line) ? text : [text, line].filter(Boolean).join('\n');
}

export function formDraft(previous, text, selection, evidence) {
  if (!text.trim() || [...text].length > 5000) throw Error('invalid draft');
  if (!['continue', 'pass', 'fail', 'inconclusive'].includes(selection)) throw Error('choose action');
  return {
    ...previous,
    ...evidence,
    reason: text,
    action: selection === 'continue' ? 'continue' : 'confirm',
    outcome: selection === 'continue' ? '' : selection,
  };
}

export function renderNote(host, draft, scene, transfer, shared, runLabel, assist, update = () => {}) {
  const wrap = document.createElement('div');
  wrap.className = 'discussion-note';
  wrap.innerHTML =
    '<label><span></span><select></select></label>' +
    '<label><span></span><textarea dir="auto" rows="4"></textarea></label>' +
    '<div class="line"><button type="button"></button></div>' +
    '<div class="sources"></div><label class="replace-evidence"><input type="checkbox"><span></span></label>' +
    '<p class="minor"></p><div role="status"></div>' +
    '<div class="note-actions"><button class="copy-note"></button><button class="to-form"></button></div>';
  host.append(wrap);
  const input = wrap.querySelector('textarea'),
    select = wrap.querySelector('select'),
    send = wrap.querySelector('.to-form'),
    copy = wrap.querySelector('.copy-note'),
    status = wrap.querySelector('[role=status]'),
    replace = wrap.querySelector('input'),
    items = citations(shared, runLabel);
  select.previousElementSibling.textContent = words('논의 상태', 'Discussion status');
  select.add(new Option(words('상태 선택', 'Choose status'), ''));
  select.add(new Option(words('논의 계속', 'Continue discussion'), 'continue'));
  select.add(new Option(words('통과 제안', 'Propose pass'), 'pass'));
  select.add(new Option(words('불통과 제안', 'Propose fail'), 'fail'));
  select.add(new Option(words('보류 제안', 'Propose pending'), 'inconclusive'));
  input.previousElementSibling.textContent = words('합의 사유 또는 남은 쟁점', 'Rationale or open questions');
  input.placeholder = words('채택한 근거가 판단에 어떤 영향을 주었나요?', 'How does the evidence support the proposal?');
  input.value = draft.text;
  select.value = draft.selection ?? '';
  copy.textContent = words('초안 복사', 'Copy draft');
  send.textContent = words('기록 양식으로', 'Transfer to form');
  send.hidden = !transfer;
  const previous = draft.evidence?.evidence_ids?.length;
  replace.nextElementSibling.textContent = words(
    '기존 양식의 근거를 이번에 채택한 파일로 교체합니다.',
    'Replace existing form evidence with the adopted files.'
  );
  const refresh = () => {
    draft.text = input.value;
    draft.selection = select.value;
    const { text, error, evidence } = compileNote(draft, items);
    update(evidence);
    const n = [...text].length;
    const needsReplacement = !!(previous && evidence && transfer);
    replace.parentElement.hidden = !needsReplacement;
    status.textContent = [error, n + ' / 5,000'].filter(Boolean).join(' · ');
    send.disabled = !select.value || !draft.text.trim() || n > 5000 || !!error ||
      (needsReplacement && !replace.checked);
    copy.disabled = !draft.text.trim() || !!error;
  };
  input.oninput = select.onchange = replace.onchange = refresh;
  renderCitations(wrap.querySelector('.sources'), draft, items, refresh);
  if (assist) {
    const help = document.createElement('details');
    const title = document.createElement('summary');
    title.textContent = words('AI 논의 도우미', 'AI discussion aid');
    const disclosure = document.createElement('p');
    disclosure.className = 'minor';
    disclosure.textContent = words(
      '요청할 때만 검사 종류와 분류된 쟁점을 OpenAI로 보냅니다. 이름과 원문은 보내지 않습니다. 근거를 채택하면 검토용 문장도 제안합니다.',
      'On request, only test types and issue categories go to OpenAI. Names and notes stay private. Adopt evidence to suggest wording.'
    );
    const ask = document.createElement('button');
    ask.type = 'button';
    ask.textContent = words('차이와 질문 제안받기', 'Suggest differences and questions');
    const output = document.createElement('div');
    output.setAttribute('role','status');
    let revision = 0;
    wrap.querySelector('.sources').addEventListener('change', () => {
      revision++;
      output.replaceChildren();
    });
    ask.onclick = async () => {
      const version = ++revision;
      const {evidence,error} = compileNote(draft,items);
      if (error) {output.textContent = error; return;}
      ask.disabled = true;
      output.textContent = words('확인 중…','Checking…');
      try {
        const answer = await assist(evidence?.evidence_ids ?? []);
        if (version !== revision || !help.isConnected) return;
        if (answer.status !== 'ok') throw Error();
        output.replaceChildren();
        for (const line of [answer.differences, answer.question, answer.draft].filter(Boolean)) {
          const p = document.createElement('p');
          p.textContent = line;
          output.append(p);
        }
        if (answer.draft && evidence) {
          const add = document.createElement('button');
          add.type = 'button';
          add.textContent = words('초안 끝에 추가', 'Append to draft');
          add.onclick = () => {
            input.value = [input.value, answer.draft].filter(Boolean).join('\n');
            refresh();
            add.disabled = true;
          };
          output.append(add);
        }
      } catch {
        if (version === revision) output.textContent = words('제안을 불러오지 못했습니다. 원문과 근거는 그대로 검토할 수 있습니다.', 'Suggestions unavailable. Original notes and evidence remain available.');
      } finally { ask.disabled = false; }
    };
    help.append(title,disclosure,ask,output);
    wrap.querySelector('.sources').before(help);
  }
  const stamp = wrap.querySelector('.line button');
  stamp.textContent = words('현재 재생 시점 넣기', 'Add playback time');
  stamp.onclick = () => {
    const { label, points } = scene();
    if (!points.length) {
      status.textContent = words('재생 가능한 장면이 없습니다.', 'No playable scene.');
      return;
    }
    input.value = noteWithScene(input.value, words('현재 재생', 'Playback') + ' · ' + label, points);
    refresh();
    input.focus();
  };
  copy.onclick = async () => {
    const { text } = compileNote(draft, items);
    try {
      await navigator.clipboard.writeText([select.value && select.selectedOptions[0].text, text].filter(Boolean).join('\n'));
      status.textContent = words('복사했습니다.', 'Copied.');
    } catch {
      status.textContent = words('복사할 수 없습니다. 브라우저 권한을 확인하세요.', 'Copy failed. Check browser permissions.');
    }
  };
  wrap.querySelector('p').textContent = transfer
    ? words(
        '채택한 개인 시점은 팀 양식의 초기값입니다. 양식에서 팀 시점을 확인하고 직접 저장하세요. 논의 계속은 글만 저장합니다.',
        'Adopted times prefill the team form. Check team times and save there. Continuing discussion saves text only.'
      )
    : words('비교 창을 닫기 전에 초안을 복사하세요.', 'Copy the draft before closing the comparison.');
  send.onclick = async () => {
    send.disabled = true;
    try {
      const { text, evidence } = compileNote(draft, items);
      await transfer({ text, evidence, selection: draft.selection });
    } catch {
      refresh();
      status.textContent = words('공개 상태와 권한을 다시 확인해주세요.', 'Check publication status and permissions.');
    }
  };
  refresh();
}
