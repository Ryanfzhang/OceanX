import {useCallback, useEffect, useRef, useState} from 'react';
import {BookOpenCheck, Check, ChevronRight, Code2, FileCheck2, FlaskConical, LoaderCircle, RefreshCw, X} from 'lucide-react';

import {useUiLanguage} from '../../i18n.js';
import type {RememberedProject} from '../../project-catalog.js';
import {markPayload, parseLibrary, summarizeUpdate, type Check as FigureCheck, type EvidenceTask, type Lesson, type Library, type LibraryChange, type LibraryKind, type Mark, type Tool} from '../../research-library.js';
import type {EventPayload} from '../../types.js';
import {ModalDialog} from './ModalDialog.js';

export type LibraryRequest = (
  type: string,
  payload: EventPayload,
  onResult: (result: EventPayload) => void,
  onError: (message: string) => void,
) => void;

function EvidenceList({tasks, label}: {tasks: (EvidenceTask & {calls?: number})[]; label: string}) {
  const {text} = useUiLanguage();
  if (!tasks.length) return null;
  return <details open className="lesson-evidence">
    <summary>{label} ({tasks.length})</summary>
    <ul>{tasks.map((task) => <li key={task.task_key}>
      <code title={task.task_key}>{task.task_key.slice(0, 8)}</code> {task.question || task.task_key}
      {task.calls ? <small> · {task.calls} {text('calls', '次调用')}</small> : null}
    </li>)}</ul>
  </details>;
}

function Implementation({code, test, example}: {code: string; test: string; example?: string}) {
  const {text} = useUiLanguage();
  return <>
    <h4><Code2 size={15} />{text('Implementation', '源代码')}</h4>
    {code ? <pre className="library-code"><code>{code}</code></pre>
      : <p>{text('Source unavailable. Reconnect to an updated backend to review this item.', '缺少源码，请重新连接新版后端后再审核。')}</p>}
    {example && <>
      <h4><FlaskConical size={15} />{text('Example and expected result', '调用示例与预期结果')}</h4>
      <pre className="library-code"><code>{example}</code></pre>
    </>}
    {test && <>
      <h4><FileCheck2 size={15} />{text('Saved test code', '保存的测试代码')}</h4>
      <pre className="library-code"><code>{test}</code></pre>
    </>}
    {!test && !example && <p className="review-meta">{text('No test or example was recorded.', '没有测试或示例记录。')}</p>}
  </>;
}

function ToolDetail({tool}: {tool: Tool}) {
  const {text} = useUiLanguage();
  const status = tool.shown ? text('Listed', '已列出') : tool.status === 'retired'
    ? text('Removed', '已移除') : text('Not listed', '未列出');
  return <>
    <div className="review-label"><span>{tool.learned ? text('Learned', '习得工具') : text('Built in', '内置工具')}</span>{status}</div>
    <h3><code>ao.{tool.signature}</code></h3>
    <p>{tool.summary}</p>
    <div className="review-meta">{tool.tasks
      ? text(`Called in ${tool.tasksCalled} of ${tool.tasks} tasks · ${tool.calls} calls`, `共 ${tool.tasks} 个任务，其中 ${tool.tasksCalled} 个有调用，累计 ${tool.calls} 次`)
      : tool.usageTasks.length ? text('See recorded calls below', '调用记录见下方') : text('No usage recorded yet', '暂无使用记录')}{!tool.learned && ' · oceanx_array_ops.py'}</div>
    {tool.reason && <p>{tool.reason}</p>}
    {tool.replaces.length > 0 && <p>{text('Replaces', '替代函数')} <code>{tool.replaces.join(', ')}</code></p>}
    <EvidenceList tasks={tool.sourceTasks} label={text('Tasks behind this tool', '工具来源任务')} />
    <Implementation code={tool.code} test={tool.test} example={tool.example} />
    <EvidenceList tasks={tool.usageTasks} label={text('Recorded calls by task', '各任务调用记录')} />
  </>;
}

function LessonDetail({lesson, library}: {lesson: Lesson; library: Library}) {
  const {text} = useUiLanguage();
  const skill = library.skills.find((entry) => entry.name === lesson.skill);
  const status = !lesson.active ? text('Removed', '已移除') : lesson.shown ? text('Shown to agents', '向智能体展示') : text('Kept in reserve', '已保留，暂不展示');
  return <>
    <div className="review-label"><span>{lesson.id}</span>{status}</div>
    <h3>{lesson.text}</h3>
    <div className="review-meta">{text(`Shown in ${lesson.tasksShown} tasks · Cited in ${lesson.tasksCited}`, `在 ${lesson.tasksShown} 个任务中展示，${lesson.tasksCited} 个任务中被引用`)}</div>
    {lesson.retiredReason && <p>{lesson.retiredReason}</p>}
    <h4>{text('When to apply', '适用条件')}</h4>
    <p>{lesson.applies_when || text('No condition recorded', '未记录适用条件')}</p>
    <EvidenceList tasks={lesson.evidence_tasks.supporting} label={text('Supporting tasks', '支持证据')} />
    <EvidenceList tasks={lesson.evidence_tasks.counter} label={text('Counterexamples', '反例')} />
    {!lesson.evidence_tasks.supporting.length && !lesson.evidence_tasks.counter.length &&
      <p className="review-meta">{text('No supporting tasks or counterexamples recorded.', '暂无支持任务或反例记录。')}</p>}
    <h4>{text('Skill and audience', '技能与使用角色')}</h4>
    <p><code>{lesson.skill}</code>{skill && <> · {skill.reader === 'coordinator' ? text('Coordinator', '协调者') : text('Experts', '专家')}
      <br />{skill.about}</>}</p>
    {skill && <p className="review-meta">{text(`Up to ${skill.limit} lessons from this skill per task`, `每个任务最多展示该技能的 ${skill.limit} 条经验`)}</p>}
  </>;
}

function CheckDetail({check}: {check: FigureCheck}) {
  const {text} = useUiLanguage();
  const trial = check.status === 'trial';
  return <>
    <div className="review-label"><span>{trial ? text('On trial', '试用中') : check.status === 'listed' ? text('Active', '已启用') : text('Removed', '已移除')}</span>
      {check.byPerson ? text('From your notes', '来自你的批注') : text('From reviewer notes', '来自评审批注')}</div>
    <h3><code>{check.name}</code></h3>
    <p>{check.summary}</p>
    <div className="review-meta">{trial
      ? text(`${check.tasks} tasks · ${check.trialFired} figures flagged · ${check.kept} still flagged at delivery. Trial findings are logged only.`,
        `${check.tasks} 个任务，标记 ${check.trialFired} 张图，交付时仍有 ${check.kept} 张存在问题。试用期间只记录，不向智能体展示。`)
      : text(`${check.tasks} tasks · ${check.fired} figures flagged · ${check.fixed} fixed`, `${check.tasks} 个任务，标记 ${check.fired} 张图，已修复 ${check.fixed} 张`)}</div>
    {check.reason && <p>{check.reason}</p>}
    {check.notes.length > 0 && <><h4>{text('Original notes', '原始批注')}</h4>{check.notes.map((note, i) => <p key={i}>{note}</p>)}</>}
    {check.figures.length > 0 && <p className="review-meta">{check.figures.join(', ')}</p>}
    <Implementation code={check.code} test={check.test} />
  </>;
}

type Entry = {id: string; title: string; human: Mark | null; hidden: boolean} & (
  {kind: 'lesson'; data: Lesson} | {kind: 'tool'; data: Tool} | {kind: 'check'; data: FigureCheck}
);

function ReviewActions({entry, busy, onMark}: {entry: Entry; busy: boolean; onMark: (verdict: Mark) => void}) {
  const {text} = useUiLanguage();
  const builtIn = entry.kind === 'tool' && !entry.data.learned;
  const trial = entry.kind === 'check' && entry.data.status === 'trial';
  const available = entry.kind === 'lesson' ? entry.data.text.trim() : entry.data.code.trim();
  const note = builtIn ? text('Unlisted tools can still be imported.', '移出清单后仍可导入内置工具。')
    : entry.kind === 'lesson' ? text('Removed lessons will not be proposed again.', '移除后不再推荐这条经验。')
    : entry.kind === 'check' ? text('Only active checks send feedback to agents.', '仅已启用的检查器会向智能体反馈。')
    : text('Removed tools are excluded from future runs.', '移除后，新任务不再加载该工具。');
  return <footer className="review-actions">
    <small>{note}</small>
    <button disabled={busy || !available || entry.human === 'wrong'} aria-pressed={entry.human === 'wrong'} onClick={() => onMark('wrong')}>
      <X size={15} />{entry.human === 'wrong'
        ? builtIn ? text('Unlisted', '已移出清单') : text('Removed', '已移除')
        : builtIn ? text('Unlist', '移出清单') : text('Remove', '移除')}</button>
    <button disabled={busy || !available || entry.human === 'right'} aria-pressed={entry.human === 'right'} onClick={() => onMark('right')}>
      <Check size={15} />{entry.human === 'right' ? text('Kept', '已保留') : entry.hidden ? text('Restore', '恢复') : trial ? text('Activate', '启用') : text('Keep', '保留')}</button>
  </footer>;
}

function ChangeList({changes}: {changes: LibraryChange[]}): React.JSX.Element | null {
  const {text} = useUiLanguage();
  if (!changes.length) return null;
  return <details className="lesson-evidence library-changes"><summary>{text('Recent changes', '最近的变更')} ({changes.length})</summary><ul>{changes.map((change, index) => <li key={`${change.at}-${change.item}-${index}`}>
    {change.at ? new Date(change.at).toLocaleString() : ''} · <code>{change.item}</code> {change.change} · {change.by}{change.reason ? ` — ${change.reason}` : ''}
  </li>)}</ul></details>;
}

export function ResearchLibraryDialog({activePath, projects, onClose, request}: {
  activePath: string | null;
  projects: RememberedProject[];
  onClose: () => void;
  request: LibraryRequest;
}): React.JSX.Element | null {
  const {text} = useUiLanguage();
  const [source, setSource] = useState<string | null>(() => activePath ??
    [...projects].sort((a, b) => b.lastOpenedAt - a.lastOpenedAt)[0]?.path ?? null);
  const live = source !== null && source === activePath;
  const [tab, setTab] = useState<LibraryKind | null>(null);
  const [selection, setSelection] = useState<Partial<Record<LibraryKind, string>>>({});
  const [library, setLibrary] = useState<Library | null>(null);
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);

  // An update can finish after the user has switched projects and reopened the library.
  const generation = useRef(0);
  const send = useCallback((kind: 'get' | 'update' | 'mark', payload: EventPayload, after?: (result: EventPayload) => void) => {
    const current = ++generation.current;
    setBusy(true); setNotice(null);
    const receive = (result: EventPayload) => {
      if (current !== generation.current) return;
      const next = parseLibrary(result);
      if (next) setLibrary(next);
      setBusy(false);
      after?.(result);
    };
    const fail = (message: string) => {
      if (current !== generation.current) return;
      setNotice(message);
      setBusy(false);
    };
    if (live) {
      request(`research.library.${kind}`, payload, receive, fail);
    } else {
      const unavailable = text('Cannot read this library. Choose another source or try again.', '无法读取该研究库，请更换来源或重试。');
      if (!window.oceanDesktop.readLibrary || kind !== 'get') return fail(unavailable);
      void window.oceanDesktop.readLibrary(source).then(receive, () => fail(unavailable));
    }
  }, [live, request, source, text]);

  useEffect(() => {
    setLibrary(null);
    setTab(null);
    setSelection({});
    send('get', {});
    return () => {generation.current++;};
  }, [send]);

  const report = (result: EventPayload) => {
    const done = summarizeUpdate(result);
    if (!done) return;
    const needed = library?.minSupport ?? 3;
    if (!done.reviewed) {setNotice(text('No research task finished since the last update.', '上次更新之后没有新完成的研究任务。')); return;}
    // Lessons and tools ask for different numbers of questions, so the tools are always reported.
    const few = done.questions !== null && done.questions < needed
      ? text(`Lessons need finished tasks on at least ${needed} different questions; this project has ${done.questions}. `, `经验需要至少 ${needed} 个不同问题的已完成任务；当前项目只有 ${done.questions} 个。`)
      : '';
    const left = done.tasksLeft
      ? text(` ${done.tasksLeft} finished tasks did not fit this review; the next update reads them first.`, `还有 ${done.tasksLeft} 个已完成的任务这次没读到，下次更新会先读它们。`)
      : '';
    setNotice(few + text(
      `${done.lessonChanges} lesson changes; tools added: ${done.toolsAdded.join(', ') || 'none'}; tools taken off the list: ${done.toolsRemoved.join(', ') || 'none'}; checks put on trial: ${done.checksAdded.join(', ') || 'none'}; ${done.refused} proposals refused by the rules.`,
      `经验变更 ${done.lessonChanges} 条；新增工具：${done.toolsAdded.join('、') || '无'}；移出清单的工具：${done.toolsRemoved.join('、') || '无'}；开始试用的检查器：${done.checksAdded.join('、') || '无'}；${done.refused} 条提议未通过规则。`) + left);
  };
  const update = () => {
    send('update', {review: true}, report);
    // The backend runs the update beside its other work and replies when it is done.
    setNotice(text('Reviewing the finished tasks. This can take several minutes; you can close this dialog and keep working.', '正在审查已完成的任务，可能需要几分钟；可以关闭这个对话框继续使用。'));
  };
  const markItem = (kind: LibraryKind, id: string) => (verdict: Mark) => {
    // Keep the same detail open if the item moves to the retired list.
    setTab(kind);
    setSelection({...selection, [kind]: id});
    send('mark', markPayload(kind, id, verdict));
  };


  const groups: Record<LibraryKind, Entry[]> = {
    lesson: [...(library?.skills.flatMap((s) => s.lessons) ?? []), ...(library?.retired ?? [])].map((data) =>
      ({kind: 'lesson', id: data.id, title: data.text, human: data.human, hidden: !data.active, data})),
    tool: (library?.tools ?? []).map((data) =>
      ({kind: 'tool', id: data.name, title: data.name, human: data.human, hidden: ['retired', 'unlisted'].includes(data.status), data})),
    check: (library?.checks ?? []).map((data) =>
      ({kind: 'check', id: data.name, title: data.name, human: data.human, hidden: data.status === 'retired', data})),
  };
  const current = tab ?? (groups.lesson.length ? 'lesson' : 'tool');
  const items = groups[current];
  const selected = items.find((item) => item.id === selection[current]) ?? items[0];
  const tabs = {lesson: text('Lessons', '经验'), tool: text('Tools', '工具'), check: text('Checks', '检查器')};
  const title = text('Research library', '研究库审核');
  return <ModalDialog ariaLabel={title} className="lessons-dialog" onClose={onClose}>
    <header>
      <div><BookOpenCheck size={20} /><strong>{title}</strong>
        {projects.length > 0 && <select aria-label={text('Library source', '研究库来源')} title={source ?? text('Built-in tools', '内置工具')}
          value={source ?? ''} onChange={(event) => setSource(event.target.value || null)}>
          <option value="">{text('Built-in tools', '内置工具')}</option>
          {projects.map((p) => <option key={p.path} value={p.path} title={p.path}>
            {projects.some((other) => other.path !== p.path && other.name === p.name) ? p.path : p.name}
          </option>)}
        </select>}
      </div>
      <div>
        {library && <small title={library.version ?? undefined}>
          {text(`${library.digests} task records`, `${library.digests} 条任务记录`)}
          {library.lastReviewedAt && ' · ' + text('Last review ', '上次审核 ') + new Date(library.lastReviewedAt).toLocaleString()}
        </small>}
        {live && library ? <button className="review-update" disabled={busy} title={text('Review finished tasks using the model. Automatic review runs at most once a day.', '调用模型审核已完成任务。自动审核每天最多一次。')} onClick={update}>
          {busy ? <LoaderCircle className="spin" size={14} /> : <RefreshCw size={14} />}{text('Update now', '立即更新')}</button>
          : !busy && !library && <button onClick={() => send('get', {})}>{text('Retry', '重试')}</button>}
        <button data-dialog-dismiss onClick={onClose} aria-label={text('Close', '关闭')}><X size={17} /></button>
      </div>
    </header>
    {notice && <p className="review-notice" role="status">{notice}</p>}
    {library ? <>
      <nav className="review-tabs" aria-label={text('Category', '类别')}>
        {(Object.keys(tabs) as LibraryKind[]).map((key) =>
          <button key={key} aria-pressed={current === key} onClick={() => setTab(key)}>{tabs[key]}<span>{groups[key].length}</span></button>)}
      </nav>
      {selected ? <div className="review-body">
        <nav key={current} className="review-list" aria-label={tabs[current]}>
          <div className="review-progress">{text('Reviewed', '已审核')} <span>{items.filter((item) => item.human).length} / {items.length}</span></div>
          {items.map((item) => <button key={item.id} aria-current={selected.id === item.id} onClick={() => setSelection({...selection, [current]: item.id})}>
            <span>{item.kind === 'lesson' && <small>{item.id}</small>}<span>{item.title}</span></span>
            {item.hidden ? <X size={14} aria-label={text('Removed or unlisted', '已移除或移出清单')} /> :
              item.human === 'right' ? <Check size={15} aria-label={text('Kept', '已保留')} /> :
              selected.id === item.id && <ChevronRight size={15} />}
          </button>)}
        </nav>
        <section className="review-detail">
          <article key={current + selected.id}>
            {selected.kind === 'lesson' ? <LessonDetail lesson={selected.data} library={library} />
              : selected.kind === 'tool' ? <ToolDetail tool={selected.data} /> : <CheckDetail check={selected.data} />}
            <ChangeList changes={library.changes.filter((change) => change.kind === current && change.item === selected.id)} />
          </article>
          {live ? <ReviewActions entry={selected} busy={busy} onMark={markItem(current, selected.id)} />
            : <footer className="review-actions"><small>{source
              ? text('Read-only preview. Review decisions apply to the source project.', '只读预览。审核决定保存在来源项目中。')
              : text('Built-in tools are available in every project.', '所有项目都可使用内置工具。')}</small></footer>}
        </section>
      </div> : <div className="review-empty"><BookOpenCheck size={32} />
        <h3>{current === 'lesson' ? text('No lessons yet', '暂无经验') : current === 'check' ? text('No checks yet', '暂无检查器') : text('No tools yet', '暂无工具')}</h3>
        <p>{current === 'lesson' ? text(`Lessons capture guidance from finished tasks on at least ${library.minSupport} different questions. Each lesson includes its scope and evidence.`,
          `完成至少 ${library.minSupport} 个不同问题的研究任务后，系统可提炼经验。每条经验会列出适用条件及证据。`)
          : current === 'check' ? text('Checks are learned from feedback on delivered figures. Name the file and describe the issue in your feedback.', '检查器从交付图的批注中学习。请在反馈中注明文件名和具体问题。')
          : text('Tools are Python helpers for analysis.', '工具是供分析代码调用的 Python 函数。')}</p>
      </div>}
    </> : busy && <div className="review-empty" role="status"><LoaderCircle className="spin" size={22} /><p>{text('Loading library…', '正在读取研究库…')}</p></div>}
  </ModalDialog>;
}
