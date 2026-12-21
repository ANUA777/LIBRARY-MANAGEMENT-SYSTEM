"""Living workflow reports rendered from persisted governance state.

The reports are derived data: they are never edited by hand and never take part in
approved artifact hashing. Both renderers consume the same view model so the Markdown
and HTML files cannot drift apart.
"""
import html
import os
import re
import tempfile
from pathlib import Path

REPORT_FILES = ('workflow-state.md', 'workflow-summary.html')
EVENT_LIMIT = 100
APPROVAL_EVENTS = {'register': 'Registered for approval', 'human_approval': 'Human approval',
                   'pending_invalidated': 'Pending approval invalidated', 'rework': 'Rework (approvals invalidated)',
                   'authorized_rework': 'Human-authorized rework'}
STORY_RE = re.compile(r'[A-Z][A-Z0-9]+-[1-9][0-9]*')


def _text(value, default='-'):
    return default if value is None or value == '' else str(value)


def _stage_name(stages, number):
    if number is None:
        return '-'
    return stages[number - 1]['agent'] if isinstance(number, int) and 1 <= number <= len(stages) else 'unknown'


def _event_detail(event):
    skip = {'action', 'time', 'stage'}
    return '; '.join(f'{k}={v}' for k, v in event.items() if k not in skip)[:300]


def _revision_text(question):
    revisions = question.get('revisions') or []
    if not revisions:
        return '-'
    parts = [f"Original: {_text(question.get('original_answer'))}"]
    for r in revisions:
        late = ' (invalidated pending approval)' if r.get('invalidated_digest') else ''
        parts.append(f"{r.get('id')} {r.get('revised_at')}{late} by {_text(r.get('revised_by'), 'unspecified')}: "
                     f"{r.get('revised_answer')} - rationale: {r.get('rationale')}")
    return ' || '.join(parts)


def _derive_next_action(state, stages):
    status, cur = state.get('status'), state.get('stage', 1)
    release = (state.get('release') or {}).get('publication_status', 'not_started')
    recorded = state.get('next_action')
    if recorded and recorded.get('stage') == cur and recorded.get('status') == status:
        return recorded['text'], 'recorded'
    if status == 'ready':
        return f'Start stage {cur} ({_stage_name(stages, cur)})', 'derived'
    if status == 'running':
        return f'Finish stage {cur} ({_stage_name(stages, cur)}) and register its artifact', 'derived'
    if status == 'awaiting_approval':
        digest = ((state.get('pending') or {}).get('digest') or '')[:12]
        return f'Human approval of stage {cur} (digest {digest})', 'derived'
    if status == 'blocked':
        return 'Blocked: human intervention required before work can continue', 'derived'
    if status == 'complete':
        if release == 'published':
            return 'None: governance and release publication are both complete', 'derived'
        return f'Governance complete; release publication is {release}', 'derived'
    return 'Not determined', 'derived'


def build(state, config):
    """Return a renderer-neutral view model for one workflow state."""
    stages = config['stages']
    cur, status = state.get('stage', 1), state.get('status', '')
    approvals = state.get('approvals') or {}
    events = state.get('events') or []
    release = state.get('release') or {}
    publication = release.get('publication_status', 'not_started')
    questions = state.get('questions') or []
    handovers = state.get('handovers') or []

    approved_at = {}
    for key, approval in approvals.items():
        approved_at[str(key)] = next(
            (e.get('time') for e in reversed(events)
             if e.get('action') == 'human_approval' and str(e.get('stage')) == str(key)
             and e.get('digest') == approval.get('digest')), None)

    tracker = []
    for i, spec in enumerate(stages, 1):
        if str(i) in approvals:
            label, css = 'Approved', 'approved'
        elif i == cur and status != 'complete':
            label, css = {'ready': ('Ready', 'current'), 'running': ('In progress', 'current'),
                          'awaiting_approval': ('Awaiting approval', 'awaiting'),
                          'blocked': ('Blocked', 'blocked')}.get(status, (status or 'Unknown', 'current'))
        else:
            label, css = 'Pending', 'pending'
        tracker.append(dict(number=i, agent=spec['agent'], artifact=spec['artifact'], label=label, css=css,
                            approved_at=approved_at.get(str(i))))

    approved_numbers = sorted(int(k) for k in approvals)
    last_approved = (f'{approved_numbers[-1]} ({_stage_name(stages, approved_numbers[-1])})'
                     if approved_numbers else 'None')
    next_action, next_source = _derive_next_action(state, stages)
    open_questions = [q for q in questions if q.get('status') == 'open']
    governance = {'complete': 'Complete', 'blocked': 'Blocked'}.get(status, 'In progress')
    summary = [
        ('Story', state.get('story')),
        ('Current stage', 'All stages approved' if status == 'complete' else f'{cur} ({_stage_name(stages, cur)})'),
        ('Status', status),
        ('Governance', governance),
        ('Release publication', publication),
        ('Last approved stage', last_approved),
        ('Next action', f'{next_action} [{next_source}]'),
        ('Retries (current stage)', f"{state.get('retries', 0)} of {config.get('transient_retries', '?')}"),
        ('Reworks used', f"{state.get('reworks', 0)} of {config.get('defect_iterations', '?')}"),
        ('Human-authorized reworks', state.get('human_reworks', 0)),
        ('Open questions', len(open_questions)),
        ('Last activity', events[-1].get('time') if events else None),
    ]

    sections = []
    artifact_rows = []
    for key in sorted(approvals, key=int):
        for path, digest in sorted((approvals[key].get('files') or {}).items()):
            if Path(path).name not in REPORT_FILES:
                artifact_rows.append(['Approved', key, path, digest])
    pending = state.get('pending') or {}
    for path, digest in sorted((pending.get('files') or {}).items()):
        if Path(path).name not in REPORT_FILES:
            artifact_rows.append(['Pending approval', cur, path, digest])
    sections.append(dict(key='artifacts', title='Registered artifacts',
                         headers=['State', 'Stage', 'Path', 'SHA-256'], rows=artifact_rows, code=(2, 3),
                         empty='No artifacts registered.'))

    sections.append(dict(
        key='approvals', title='Approval history', headers=['Time', 'Event', 'Stage', 'Agent', 'Digest'],
        rows=[[e.get('time'), APPROVAL_EVENTS[e['action']], e.get('stage', e.get('target')),
               _stage_name(stages, e.get('stage', e.get('target'))), _text(e.get('digest'))]
              for e in events if e.get('action') in APPROVAL_EVENTS],
        code=(4,), empty='No approvals or registrations yet.'))
    sections.append(dict(
        key='invalidated', title='Invalidated approvals (retained for audit)',
        headers=['Stage', 'Agent', 'Digest', 'Invalidated', 'Cause', 'Reason'],
        rows=[[i.get('stage'), _stage_name(stages, i.get('stage')), i.get('digest'), i.get('invalidated_at'),
               i.get('cause'), _text(i.get('reason'))] for i in state.get('invalidated_approvals') or []],
        code=(2,), empty='No approvals have been invalidated.'))

    open_rows = [[q['id'], 'Question', q.get('stage'), q.get('question'), q.get('asked_at')]
                 for q in open_questions]
    if handovers:
        for blocker in handovers[-1].get('blockers') or []:
            open_rows.append([handovers[-1]['id'], 'Blocker', handovers[-1].get('stage'), blocker,
                              handovers[-1].get('time')])
    sections.append(dict(key='open', title='Open questions and blockers',
                         headers=['Reference', 'Type', 'Stage', 'Detail', 'Since'], rows=open_rows,
                         empty='None recorded.'))

    sections.append(dict(
        key='questions', title='Questions and clarifications',
        headers=['ID', 'Stage', 'Status', 'Blocking', 'Question', 'Current clarification', 'Asked', 'Resolved',
                 'Revision history'],
        rows=[[q['id'], q.get('stage'), q.get('status'), 'Yes' if q.get('blocking') else 'No', q.get('question'),
               _text(q.get('answer')), f"{_text(q.get('asked_at'))} {q.get('asked_by') or ''}".strip(),
               f"{_text(q.get('answered_at'))} {q.get('answered_by') or ''}".strip() if q.get('answered_at') else '-',
               _revision_text(q)]
              for q in questions],
        empty='None recorded.'))

    sections.append(dict(
        key='decisions', title='Decisions',
        headers=['ID', 'Stage', 'Kind', 'Title', 'Decision', 'Rationale', 'Decided by', 'Recorded', 'Status'],
        rows=[[d['id'], d.get('stage'), d.get('kind'), d.get('title'), d.get('decision'), d.get('rationale'),
               _text(d.get('decided_by')), d.get('time'),
               f"Superseded by {d['superseded_by']}" if d.get('superseded_by') else 'Active']
              for d in state.get('decisions') or []],
        empty='None recorded.'))

    history = [e for e in events if e.get('action') in ('failure', 'rework', 'escalate', 'authorized_rework')]
    sections.append(dict(
        key='history', title='Failure, retry and rework history',
        headers=['Time', 'Event', 'Stage / target', 'Reason'],
        rows=[[e.get('time'), e.get('action'), _text(e.get('target', e.get('stage'))), _text(e.get('reason'))]
              for e in history],
        empty='No failures, retries or reworks.'))

    sections.append(dict(
        key='sessions', title='Session history',
        headers=['ID', 'Agent', 'Model', 'Stage', 'Started', 'Ended', 'Outcome', 'Summary'],
        rows=[[x['id'], x.get('agent'), _text(x.get('model'), 'Not recorded'), x.get('stage'), x.get('started_at'),
               _text(x.get('ended_at'), 'Open'), _text(x.get('outcome')), _text(x.get('summary'))]
              for x in state.get('sessions') or []],
        empty='No sessions recorded.'))

    sections.append(dict(
        key='handovers', title='Handover notes',
        headers=['ID', 'Recorded', 'Session', 'Stage', 'Notes', 'Next action', 'Blockers'],
        rows=[[h['id'], h.get('time'), _text(h.get('session')), h.get('stage'), h.get('notes'),
               _text(h.get('next_action')), '; '.join(h.get('blockers') or []) or '-'] for h in handovers],
        empty='No handover notes recorded.'))

    sections.append(dict(
        key='integrations', title='Integration status',
        headers=['ID', 'Recorded', 'System', 'Operation', 'Outcome', 'Verified', 'External ID', 'URL', 'Detail'],
        rows=[[i['id'], i.get('time'), i.get('system'), i.get('operation'), i.get('outcome'),
               'Yes' if i.get('verified') else 'No', _text(i.get('external_id')), _text(i.get('url')),
               _text(i.get('detail'))] for i in state.get('integrations') or []],
        empty='No integration outcomes recorded.'))

    sections.append(dict(
        key='release', title='Release publication',
        headers=['Recorded', 'Publication status', 'Integration'],
        rows=[[h.get('time'), h.get('status'), _text(h.get('integration'))] for h in release.get('history') or []],
        empty='No release publication activity recorded (status: not_started).'))

    sections.append(dict(
        key='imports', title='Checkpoint imports',
        headers=['Imported', 'Mode', 'Checkpoint exported', 'Signing key', 'Events at import', 'State digest'],
        rows=[[i.get('time'), i.get('mode'), _text(i.get('exported_at')), _text(i.get('key_id')), i.get('events'),
               _text(i.get('source_digest'))] for i in state.get('imports') or []],
        code=(5,), empty='This workflow was not restored from a checkpoint.'))

    shown = events[-EVENT_LIMIT:]
    sections.append(dict(
        key='events', title=f'Execution events (last {len(shown)} of {len(events)})',
        headers=['Time', 'Event', 'Stage', 'Detail'],
        rows=[[e.get('time'), e.get('action'), _text(e.get('stage')), _text(_event_detail(e))] for e in shown],
        empty='No events.'))

    return dict(story=state.get('story'), status=status, governance=governance, publication=publication,
                summary=summary, tracker=tracker, sections=sections)


def _md(value):
    text = re.sub(r'\s+', ' ', _text(value, '')).strip()
    for src, dst in (('\\', '\\\\'), ('|', '\\|'), ('<', '&lt;'), ('>', '&gt;'), ('`', "'"), ('[', '\\['), (']', '\\]')):
        text = text.replace(src, dst)
    return text or '-'


def _md_table(headers, rows, code=()):
    lines = ['| ' + ' | '.join(headers) + ' |', '| ' + ' | '.join('---' for _ in headers) + ' |']
    for row in rows:
        cells = [f'`{_md(c)}`' if i in code else _md(c) for i, c in enumerate(row)]
        lines.append('| ' + ' | '.join(cells) + ' |')
    return lines


def render_markdown(view):
    lines = [f"# Workflow state: {_md(view['story'])}", '',
             '> Generated from persisted governance state. Do not edit; regenerate with the `refresh_reports` tool. '
             'This file is not an approved artifact and is excluded from artifact hashing.', '',
             '## Summary', '', '| Field | Value |', '| --- | --- |']
    lines += [f'| {_md(k)} | {_md(v)} |' for k, v in view['summary']]
    lines += ['', '## Stage tracker', ''] + _md_table(
        ['#', 'Agent', 'Artifact', 'State', 'Approved at (UTC)'],
        [[t['number'], t['agent'], t['artifact'], t['label'], _text(t['approved_at'])] for t in view['tracker']])
    for section in view['sections']:
        lines += ['', f"## {section['title']}", '']
        lines += (_md_table(section['headers'], section['rows'], section.get('code', ()))
                  if section['rows'] else [section['empty']])
    return '\n'.join(lines) + '\n'


CSS = """
:root{color-scheme:light dark;--bg:#fff;--fg:#1f2328;--muted:#59636e;--line:#d1d9e0;--ok:#1a7f37;--cur:#0969da;
--wait:#9a6700;--bad:#cf222e;--soft:#f6f8fa}
@media (prefers-color-scheme:dark){:root{--bg:#0d1117;--fg:#e6edf3;--muted:#9198a1;--line:#3d444d;--ok:#3fb950;
--cur:#4493f8;--wait:#d29922;--bad:#f85149;--soft:#151b23}}
body{font:14px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif;margin:0;padding:24px;background:var(--bg);color:var(--fg)}
main{max-width:1200px;margin:0 auto}h1{margin:0 0 4px}h2{margin:32px 0 8px;font-size:18px}
.note{color:var(--muted);margin:0 0 16px}
.badges{display:flex;gap:8px;flex-wrap:wrap;margin:8px 0 16px}
.badge{border:1px solid var(--line);border-radius:12px;padding:2px 10px;background:var(--soft)}
.stages{list-style:none;display:flex;gap:8px;padding:0;margin:0;flex-wrap:wrap}
.stages li{flex:1 1 130px;border:1px solid var(--line);border-top-width:4px;border-radius:6px;padding:8px;background:var(--soft)}
.stages .n{font-weight:600}.stages .s{display:block;font-weight:600}.stages small{color:var(--muted)}
.approved{border-top-color:var(--ok)}.current{border-top-color:var(--cur)}.awaiting{border-top-color:var(--wait)}
.blocked{border-top-color:var(--bad)}.pending{border-top-color:var(--line)}
dl{display:grid;grid-template-columns:max-content 1fr;gap:4px 16px;margin:0}dt{color:var(--muted)}dd{margin:0}
table{border-collapse:collapse;width:100%;font-size:13px}caption{text-align:left;position:absolute;left:-9999px}
th,td{border:1px solid var(--line);padding:4px 8px;text-align:left;vertical-align:top;overflow-wrap:anywhere}
th{background:var(--soft)}code{font-family:ui-monospace,Consolas,monospace;font-size:12px}
.empty{color:var(--muted);font-style:italic}
"""


def _h(value):
    return html.escape(_text(value, ''), quote=True)


def _html_table(section):
    head = ''.join(f'<th scope="col">{_h(h)}</th>' for h in section['headers'])
    code = section.get('code', ())
    body = ''.join('<tr>' + ''.join(
        f'<td><code>{_h(c)}</code></td>' if i in code else f'<td>{_h(c)}</td>' for i, c in enumerate(row)) + '</tr>'
        for row in section['rows'])
    return (f"<table><caption>{_h(section['title'])}</caption><thead><tr>{head}</tr></thead>"
            f'<tbody>{body}</tbody></table>')


def render_html(view):
    stages = ''.join(
        f"<li class=\"{_h(t['css'])}\"><span class=\"n\">Stage {t['number']}</span> {_h(t['agent'])}"
        f"<span class=\"s\">{_h(t['label'])}</span><small>{_h(t['artifact'])}</small><br>"
        f"<small>{_h(_text(t['approved_at'], 'Not approved'))}</small></li>" for t in view['tracker'])
    summary = ''.join(f'<dt>{_h(k)}</dt><dd>{_h(v)}</dd>' for k, v in view['summary'])
    parts = []
    for section in view['sections']:
        body = _html_table(section) if section['rows'] else f"<p class=\"empty\">{_h(section['empty'])}</p>"
        parts.append(f"<section id=\"{_h(section['key'])}\"><h2>{_h(section['title'])}</h2>{body}</section>")
    story = _h(view['story'])
    return (
        '<!DOCTYPE html>\n<html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'">'
        f'<title>Workflow summary: {story}</title><style>{CSS}</style></head><body><main>'
        f'<h1>Workflow summary: {story}</h1>'
        '<p class="note">Generated from persisted governance state. Do not edit; regenerate with the '
        '<code>refresh_reports</code> tool. Not an approved artifact.</p>'
        f"<div class=\"badges\"><span class=\"badge\">Governance: {_h(view['governance'])}</span>"
        f"<span class=\"badge\">Status: {_h(view['status'])}</span>"
        f"<span class=\"badge\">Release publication: {_h(view['publication'])}</span></div>"
        f'<section id="progress"><h2>Stage progression</h2><ol class="stages">{stages}</ol></section>'
        f'<section id="summary"><h2>Summary</h2><dl>{summary}</dl></section>'
        + ''.join(parts) + '</main></body></html>\n')


def atomic_write(path, text):
    """Replace path with text via a same-directory temp file; return False if unchanged."""
    path = Path(path)
    data = text.encode('utf-8')
    if path.is_file() and path.read_bytes() == data:
        return False
    fd, tmp = tempfile.mkstemp(prefix=f'.{path.name}.', suffix='.tmp', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return True


def report_paths(root, story):
    if not STORY_RE.fullmatch(story or ''):
        raise ValueError('Invalid story ID')
    base = Path(root).resolve()
    folder = (base / 'docs' / 'stories' / story).resolve()
    folder.relative_to(base)
    return folder, {name: folder / name for name in REPORT_FILES}


def write_reports(root, state, config):
    """Render both reports from state, then replace each file atomically."""
    folder, paths = report_paths(root, state.get('story'))
    view = build(state, config)
    rendered = {'workflow-state.md': render_markdown(view), 'workflow-summary.html': render_html(view)}
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in rendered.items():
        atomic_write(paths[name], text)
    return {name: str(paths[name]) for name in REPORT_FILES}
