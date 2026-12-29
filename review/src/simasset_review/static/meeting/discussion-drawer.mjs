import { renderDecisionMemo, renderTeamCitations, words } from './decision-evidence.mjs';

function element(tag, className, text) {
  const node = document.createElement(tag);
  node.className = className;
  if (text) node.textContent = text;
  return node;
}

function renderHistory(host, decision, discussions, shared, runLabel, select) {
  host.replaceChildren();
  if (decision) {
    const heading = [decision.reviewer, decision.reviewed_at && new Date(decision.reviewed_at).toLocaleString()];
    host.append(element('strong', '', heading.filter(Boolean).join(' · ')));
    if (decision.details?.memo) renderDecisionMemo(host, decision.details.memo, shared);
    renderTeamCitations(host, shared, decision, runLabel, select);
  }
  if (discussions.length) {
    const history = element('details', 'discussion-history');
    const title = words('논의 이력', 'Discussion history') + ' · ' + discussions.length;
    history.append(element('summary', '', title));
    for (const item of discussions) {
      const byline = item.recorder_name + ' · ' + new Date(item.recorded_at).toLocaleString();
      history.append(element('small', '', byline));
      renderDecisionMemo(history, item.note, shared);
    }
    host.append(history);
  }
}

export function decisionSummary(decision, draft, chosenCount) {
  const labels = {
    pass: words('통과', 'Pass'), fail: words('불통과', 'Fail'),
    inconclusive: words('보류', 'Pending'), continue: words('논의 계속', 'Continue'),
  };
  const code = decision?.outcome ?? draft.selection;
  const text = decision?.details?.memo ?? draft.text;
  const count = decision ? decision.details?.evidence?.length ?? 0 : chosenCount;
  const status = labels[code] ?? words('미확정', 'Undecided');
  const title = decision ? words('팀 결론', 'Team decision') : words('결론 초안', 'Decision draft');
  return { title, status, text, count, code };
}

export function createDecisionDrawer(renderNote) {
  const root = element('footer', 'decision-drawer');
  const toggle = element('button', 'drawer-toggle');
  const heading = element('strong', '');
  const badge = element('span', 'badge');
  const memo = element('span', 'drawer-memo');
  const count = element('span', 'drawer-count');
  const action = element('span', 'drawer-action');
  const body = element('section', 'drawer-body');
  body.id = 'decision-body';
  const history = element('div', 'drawer-history');
  const editor = element('div', 'drawer-editor');
  const switcher = element('button', 'drawer-switch');
  toggle.append(heading, badge, memo, count, action);
  toggle.setAttribute('aria-controls', body.id);
  root.append(toggle, body);
  body.append(switcher, history, editor);
  document.body.append(root);
  root.hidden = true;
  let current, showPanel, wasRight = false;

  function expand(open) {
    body.hidden = !open;
    toggle.setAttribute('aria-expanded', String(open));
    action.textContent = open ? words('결론 접기 ⌄', 'Collapse ⌄') : words('결론 펼치기 ⌃', 'Expand ⌃');
  }
  expand(false);
  toggle.onclick = () => expand(body.hidden);
  switcher.onclick = () => showPanel('note');

  return {
    reset() {
      current = undefined;
      wasRight = false;
      root.hidden = true;
      expand(false);
      editor.replaceChildren();
      history.replaceChildren();
    },
    close() {
      if (root.hidden || body.hidden) return false;
      expand(false);
      toggle.focus();
      return true;
    },
    render(options, draft, ...args) {
      const { panel, box, decision, shared, runLabel, select, discussions = [] } = options;
      showPanel = options.showPanel;
      const right = panel === 'note';
      root.hidden = right;
      if (right !== wasRight) {
        expand(!right);
        wasRight = right;
      }
      const destination = right ? box : body;
      if (editor.parentElement !== destination) destination.append(editor);
      if (history.parentElement !== destination) destination.insertBefore(history, editor);
      if (right) {
        switcher.textContent = words('하단으로 이동', 'Move to bottom');
        switcher.onclick = () => showPanel('all');
        box.prepend(switcher);
      } else {
        switcher.textContent = words('오른쪽 탭에서 보기', 'Open in side tab');
        switcher.onclick = () => showPanel('note');
        body.prepend(switcher);
      }
      if (current?.draft === draft && current.decision === decision &&
          current.transfer === !!args[1] && current.discussions === JSON.stringify(discussions)) return;
      current = { draft, decision, transfer: !!args[1], discussions: JSON.stringify(discussions) };
      renderHistory(history, decision, discussions, shared, runLabel, select);
      editor.replaceChildren();
      const update = (evidence) => {
        const summary = decisionSummary(decision, draft, evidence?.evidence_ids.length ?? 0);
        heading.textContent = summary.title;
        badge.textContent = summary.status;
        badge.className = 'badge ' + (summary.code ?? '');
        memo.textContent = summary.text?.split('\n')[0];
        count.textContent = words('근거 ' + summary.count + '개', summary.count + ' evidence files');
      };
      if (!decision) renderNote(editor, draft, ...args, update);
      else update();
    },
  };
}
