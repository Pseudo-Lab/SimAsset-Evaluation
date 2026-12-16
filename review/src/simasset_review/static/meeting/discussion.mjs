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
        p.channel === 0 ? '외형' : p.channel === 1 ? '충돌 형상' : p.channel === 2 ? '측면' : '',
        p.seconds.toFixed(3) + '초',
      ]
        .filter(Boolean)
        .join(' ')
    );
  if (!stamps.length) return text;
  const line = label + ' · ' + stamps.join(' / ');
  return text.split('\n').includes(line) ? text : [text, line].filter(Boolean).join('\n');
}

export function formDraft(previous, text, selection) {
  if (!text.trim() || [...text].length > 5000) throw Error('invalid draft');
  if (!['continue', 'pass', 'fail', 'inconclusive'].includes(selection)) throw Error('choose action');
  return {
    ...previous,
    reason: text,
    action: selection === 'continue' ? 'continue' : 'confirm',
    outcome: selection === 'continue' ? '' : selection,
  };
}

export function renderNote(host, draft, scene, transfer) {
  const wrap = document.createElement('div');
  wrap.className = 'discussion-note';
  wrap.innerHTML =
    '<label>논의 상태<select><option value="continue">논의 계속</option><option value="pass">통과 제안</option><option value="fail">불통과 제안</option><option value="inconclusive">보류 제안</option></select></label>' +
    '<label>합의 사유 또는 남은 쟁점<textarea dir="auto" rows="6" placeholder="어떤 근거로 판단했나요? 더 확인할 부분도 적어주세요."></textarea></label>' +
    '<div class="line"><button type="button">현재 시점 넣기</button><span role="status"></span></div>' +
    '<p class="minor"></p><div class="note-actions"><button class="copy-note">초안 복사</button><button class="to-form">기록 양식으로</button></div>';
  host.append(wrap);
  const input = wrap.querySelector('textarea'),
    select = wrap.querySelector('select'),
    send = wrap.querySelector('.to-form'),
    copy = wrap.querySelector('.copy-note'),
    status = wrap.querySelector('[role=status]');
  input.value = draft.text;
  select.value = draft.selection;
  const refresh = () => {
    draft.text = input.value;
    draft.selection = select.value;
    const n = [...draft.text].length;
    status.textContent = n + ' / 5,000';
    send.disabled = !draft.text.trim() || n > 5000;
    copy.disabled = !draft.text.trim();
  };
  input.oninput = select.onchange = refresh;
  wrap.querySelector('.line button').onclick = () => {
    const { label, points } = scene();
    if (!points.length) {
      status.textContent = '재생 가능한 장면이 없습니다.';
      return;
    }
    input.value = noteWithScene(input.value, label, points);
    refresh();
    input.focus();
  };
  copy.onclick = async () => {
    try {
      await navigator.clipboard.writeText(select.selectedOptions[0].text + '\n' + input.value);
      status.textContent = '복사했습니다.';
    } catch {
      input.focus();
      input.select();
      status.textContent = '선택한 글을 복사해주세요.';
    }
  };
  send.hidden = !transfer;
  wrap.querySelector('p').textContent = transfer
    ? '비교 창을 닫으면 미전달 초안은 사라집니다. 양식으로 옮긴 뒤 근거를 선택하고 직접 저장하세요.'
    : '이 화면에서는 서버에 저장하지 않습니다. 창을 닫기 전에 초안을 복사하세요.';
  send.onclick = async () => {
    send.disabled = true;
    try {
      await transfer({ ...draft });
    } catch {
      status.textContent = '공개 상태와 권한을 다시 확인해주세요.';
      send.disabled = false;
    }
  };
  refresh();
}
