import {useEffect, useRef, useState} from 'react';
import {BarChart3, BookOpen, ChevronDown, ChevronRight, Image as ImageIcon, MessageSquare, Sparkles, Timer} from 'lucide-react';

import {requestClock} from '../request-clock.js';
import {presentTranscript, type PresentedTranscriptGroup} from '../conversation-presentation.js';
import {agentDisplayName} from '../agent-display-name.js';
import {CompactLogMarkdown, InlineMarkdown, MessageMarkdown, referencedResultKeys, type MarkdownResultLink} from '../message-markdown.js';
import type {PendingInteraction} from '../pending-interaction.js';
import {isAnalysisNotebook, isDataResult, isStaticFigure, resultsForRequest, taskResultRefKey, taskResultsForRequest} from '../types.js';
import type {DeliveryManifest, ResearchTask, TaskOutput, TaskResultRecord, TeamSnapshot, TranscriptItem} from '../types.js';
import {useUiLanguage} from '../i18n.js';
import {currentStep, stepLabel, type RequestActivity} from '../request-activity.js';
import {AgentCollaborationCanvas, timerClock} from './AgentCollaborationCanvas.js';
import {AnswerReviewBox} from './AnswerReviewBox.js';
import type {LibraryRequest} from './dialogs/ResearchLibraryDialog.js';
import {InteractionDrawer} from './InteractionDrawer.js';

function text(item: TranscriptItem): string {
  return `${item.text}${item.interrupted ? ' (interrupted)' : ''}`;
}

function plainInlineMarkdown(value: string): string {
  return value.replace(/[*_~`]/g, '').replace(/\s+/g, ' ').trim();
}

const TEAM_CANVAS_KEY = 'oceanx.team-canvas-collapsed.v1';

/** Whether the user folded or opened a team's canvas for this request; null when they never chose. */
function rememberedCanvasCollapsed(requestId: string | null | undefined): boolean | null {
  if (!requestId || typeof window === 'undefined') return null;
  try {
    const stored = JSON.parse(window.localStorage.getItem(TEAM_CANVAS_KEY) ?? '{}') as Record<string, unknown>;
    return typeof stored[requestId] === 'boolean' ? stored[requestId] : null;
  } catch {
    return null;
  }
}

function rememberCanvasCollapsed(requestId: string | null | undefined, collapsed: boolean): void {
  if (!requestId || typeof window === 'undefined') return;
  try {
    const stored = JSON.parse(window.localStorage.getItem(TEAM_CANVAS_KEY) ?? '{}') as Record<string, boolean>;
    const entries = Object.entries(stored).filter(([key]) => key !== requestId);
    window.localStorage.setItem(TEAM_CANVAS_KEY, JSON.stringify(Object.fromEntries([...entries, [requestId, collapsed]].slice(-200))));
  } catch {
    // A restricted storage context keeps the default: open while running, folded when done.
  }
}

export function taskResultKeys(result: TaskResultRecord): string[] {
  const {task_id: taskId, result_id: resultId, version} = result.result_ref;
  const paddedVersion = String(version).padStart(4, '0');
  const outputPath = typeof result.content?.output_path === 'string' ? result.content.output_path : null;
  const resultKey = typeof result.content?.result_key === 'string' ? result.content.result_key : null;
  return [
    taskResultRefKey(result.result_ref),
    `${taskId}/${resultId}@v${paddedVersion}`,
    `${taskId}/${resultId}`,
    `${resultId}@v${version}`,
    `${resultId}@v${paddedVersion}`,
    resultId,
    ...(resultKey ? [resultKey] : []),
    ...(outputPath ? [outputPath] : []),
    ...(result.execution_output_names ?? []),
  ];
}

function shortExpertRole(profileId: string | null | undefined, semanticRole: string): string {
  if (profileId === 'literature_reproduction_expert') return 'Search';
  if (profileId === 'ocean_process_expert') return 'Ocean';
  if (profileId === 'statistical_inference_expert') return 'Statistics';
  if (profileId === 'scientific_discussion_partner') return 'Discussion';
  return agentDisplayName(profileId, semanticRole).replace(/\s+Expert$/i, '') || 'Expert';
}

function researchNode(value: string | null | undefined): string | null {
  return value?.match(/\bB\d+(?:\.\d+)*\b/)?.[0] ?? null;
}

/** Return stable, task-local aliases while preserving raw Agent ids as link targets. */
export function resultOwnerDisplayAliases(team: TeamSnapshot | null): Map<string, string> {
  const aliases = new Map<string, string>();
  if (!team) return aliases;

  const nodes = new Map<string, string | null>();
  for (const todo of team.todos ?? []) {
    const node = researchNode(todo.question);
    if (!node) continue;
    for (const identity of [todo.expert_key, todo.agent_run_id]) {
      if (!identity) continue;
      const previous = nodes.get(identity);
      nodes.set(identity, previous === undefined || previous === node ? node : null);
    }
  }

  const roleCounts = new Map<string, number>();
  for (const agent of team.agents) {
    if (agent.authority === 'coordinator') continue;
    const role = shortExpertRole(agent.profile_id, agent.semantic_role);
    const ordinal = (roleCounts.get(role) ?? 0) + 1;
    roleCounts.set(role, ordinal);
    const identities = [agent.agent_id, agent.expert_key, agent.agent_run_id]
      .filter((value): value is string => Boolean(value));
    const explicitNode = researchNode(agent.task_goal);
    for (const identity of identities) {
      aliases.set(identity, explicitNode ?? nodes.get(identity) ?? `${role} ${ordinal}`);
    }
  }
  return aliases;
}

function resultKeyLabels(keys: string[], ownerAliases: Map<string, string>): Record<string, string> {
  return Object.fromEntries(keys.flatMap((key) => {
    const separator = key.indexOf('/');
    if (separator < 1 || separator === key.length - 1) return [];
    const alias = ownerAliases.get(key.slice(0, separator));
    return alias ? [[key, `${alias} · ${key.slice(separator + 1)}`]] : [];
  }));
}

function timestamp(value?: string): number | null {
  if (!value) return null;
  const parsed = new Date(value).getTime();
  return Number.isFinite(parsed) ? parsed : null;
}

function clockDuration(milliseconds: number): string {
  const totalSeconds = Math.max(0, Math.floor(milliseconds / 1_000));
  const seconds = totalSeconds % 60;
  const totalMinutes = Math.floor(totalSeconds / 60);
  const minutes = totalMinutes % 60;
  const hours = Math.floor(totalMinutes / 60);
  return hours
    ? `${String(hours).padStart(2, '0')}:${String(minutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`
    : `${String(totalMinutes).padStart(2, '0')}:${String(seconds).padStart(2, '0')}`;
}

function completedDuration(milliseconds: number): string {
  const totalSeconds = Math.max(0, Math.floor(milliseconds / 1_000));
  if (totalSeconds < 60) return `${totalSeconds}s`;
  const seconds = totalSeconds % 60;
  const totalMinutes = Math.floor(totalSeconds / 60);
  if (totalMinutes < 60) return `${totalMinutes}m ${String(seconds).padStart(2, '0')}s`;
  const hours = Math.floor(totalMinutes / 60);
  return `${hours}h ${String(totalMinutes % 60).padStart(2, '0')}m`;
}

type ResearchLogEntry =
  | {kind: 'coordinator'; item: TranscriptItem; occurredAt: number; ordinal: number}
  | {kind: 'expert'; agent: TeamSnapshot['agents'][number]; title: string; occurredAt: number; ordinal: number};

function expertDisplayName(agent: TeamSnapshot['agents'][number]): string {
  return agentDisplayName(agent.profile_id, agent.semantic_role);
}

export function chronologicalResearchLog(
  process: TranscriptItem[],
  experts: Array<{agent: TeamSnapshot['agents'][number]; title: string}>,
): ResearchLogEntry[] {
  const entries: ResearchLogEntry[] = [
    ...process.map((item, ordinal) => ({
      kind: 'coordinator' as const,
      item,
      occurredAt: timestamp(item.created_at) ?? Number.MAX_SAFE_INTEGER,
      ordinal,
    })),
    ...experts.map(({agent, title}, index) => ({
      kind: 'expert' as const,
      agent,
      title,
      occurredAt: timestamp(agent.updated_at ?? agent.created_at ?? undefined) ?? Number.MAX_SAFE_INTEGER,
      ordinal: process.length + index,
    })),
  ];
  return entries.sort((left, right) => left.occurredAt - right.occurredAt || left.ordinal - right.ordinal);
}

function requestTimeBounds(group: PresentedTranscriptGroup): {startedAt: number | null; endedAt: number | null; finalAt: number | null} {
  const candidates = [...group.userItems, ...group.processItems, ...(group.finalItem ? [group.finalItem] : [])]
    .map((item) => timestamp(item.created_at))
    .filter((value): value is number => value !== null);
  const userCandidates = group.userItems
    .map((item) => timestamp(item.created_at))
    .filter((value): value is number => value !== null);
  const startedAt = userCandidates.length ? Math.min(...userCandidates) : (candidates.length ? Math.min(...candidates) : null);
  const finalAt = timestamp(group.finalItem?.created_at);
  const stoppedAt = !group.active && candidates.length ? Math.max(...candidates) : null;
  return {startedAt, endedAt: finalAt ?? stoppedAt, finalAt};
}

function useRequestNow(running: boolean): number {
  const [, tick] = useState(0);
  useEffect(() => {
    if (!running) return;
    const interval = window.setInterval(() => tick(value => value + 1), 1_000);
    return () => window.clearInterval(interval);
  }, [running]);
  return requestClock.now();
}

function RequestElapsedTime({group, workflow}: {
  group: PresentedTranscriptGroup;
  workflow: ResearchTask['workflow'];
}): React.JSX.Element | null {
  const {text: uiText} = useUiLanguage();
  const {startedAt, endedAt, finalAt} = requestTimeBounds(group);
  const now = useRequestNow(group.active && startedAt !== null);
  if (startedAt === null) return null;
  const elapsed = Math.max(0, (group.active ? now : endedAt ?? startedAt) - startedAt);
  // A final message may contain an execution error. Only the matching
  // workflow can certify completion, including after a page reload.
  const state = workflow && workflow.request_id === group.requestId ? workflow.state : null;
  const failed = state === 'failed' || state === 'incomplete';
  let status = uiText('Elapsed', '用时');
  if (state === 'failed') status = uiText('Failed after', '执行失败，用时');
  else if (state === 'incomplete') status = uiText('Incomplete after', '未完成，用时');
  else if (state === 'cancelled' || group.finalItem?.interrupted || finalAt === null)
    status = uiText('Stopped after', '已停止，用时');
  else if (state === 'completed') status = uiText('Completed in', '已完成，用时');
  const label = group.active
    ? `${uiText('Running', '运行中')} · ${clockDuration(elapsed)}`
    : `${status} ${completedDuration(elapsed)}`;
  return <p className={`request-elapsed-time${group.active ? ' running' : failed ? ' failed' : ''}`}>{label}</p>;
}

function Working({
  group,
  streaming,
  team,
  requestActivity,
  workflow,
  waitingForInput = false,
  hiddenProcessItemId = null,
  onOpenReport,
}: {
  group: PresentedTranscriptGroup;
  streaming: string;
  team: TeamSnapshot | null;
  requestActivity: RequestActivity | null;
  workflow: ResearchTask['workflow'];
  waitingForInput?: boolean;
  hiddenProcessItemId?: string | null;
  onOpenReport: (path: string, title: string) => void;
}): React.JSX.Element | null {
  const {text: uiText} = useUiLanguage();
  const traceRef = useRef<HTMLDivElement>(null);
  // A team's canvas is open while it works and folds to its header once the answer is in,
  // unless the user opened or folded it for this request before.
  const [canvasCollapsed, setCanvasCollapsed] = useState(() => rememberedCanvasCollapsed(group.requestId) ?? !group.active);
  const [stepsOpen, setStepsOpen] = useState(false);
  const process = group.processItems.filter((item) =>
    (item.role === 'assistant' || item.role === 'system') && item.item_id !== hiddenProcessItemId,
  );
  const live = group.active && streaming && text(process.at(-1) ?? {item_id: '', role: 'assistant', text: ''}) !== streaming ? streaming : '';
  const matchingTeam = team && (team.request_id === group.requestId || (group.active && !team.request_id)) ? team : null;
  const reportPaths = new Set<string>();
  const expertResults = group.active ? (matchingTeam?.todos ?? []).flatMap((todo) => {
    if (!todo.report_path) return [];
    reportPaths.add(todo.report_path);
    const participant = matchingTeam?.agents.find((agent) =>
      agent.authority !== 'coordinator'
      && ((todo.expert_key && agent.expert_key === todo.expert_key)
        || (!todo.expert_key && agent.profile_id === todo.profile_id)),
    );
    const reportPreview = todo.report_title
      || (participant?.report_path === todo.report_path ? participant.report_title : null)
      || uiText('Research result', '研究结果');
    const branch = todo.question.match(/\bB\d+(?:\.\d+)*\b/)?.[0];
    const reportTitle = branch && !reportPreview.includes(branch)
      ? `${branch} · ${reportPreview}`
      : reportPreview;
    const agent: TeamSnapshot['agents'][number] = {
      ...(participant ?? {
        semantic_role: agentDisplayName(todo.profile_id, 'Expert'),
        authority: 'expert' as const,
        status: todo.state === 'result_returned' ? 'completed' as const : 'incomplete' as const,
        activity: reportTitle,
      }),
      agent_id: `report:${todo.todo_id}`,
      profile_id: todo.profile_id,
      expert_key: todo.expert_key,
      agent_run_id: todo.agent_run_id,
      task_goal: todo.question,
      report_path: todo.report_path,
      report_title: reportTitle,
      created_at: todo.created_at,
      updated_at: todo.updated_at,
    };
    return [{agent, title: reportTitle}];
  }) : [];
  if (group.active) {
    for (const agent of matchingTeam?.agents ?? []) {
      if (agent.authority === 'coordinator' || !agent.report_path || reportPaths.has(agent.report_path)) continue;
      expertResults.push({agent, title: agent.report_title || uiText('Research result', '研究结果')});
    }
  }
  const researchLog = chronologicalResearchLog(process, expertResults);
  // A native Expert can already be running while the Coordinator has no
  // durable transcript turn or returned report yet.  Keep the activity area
  // visible during that interval and project the current Team activities into
  // it instead of making the whole log disappear.
  const currentActivities = (matchingTeam?.agents ?? [])
    .filter((agent) => !['completed', 'incomplete', 'blocked', 'failed', 'skipped'].includes(agent.status) && agent.activity.trim())
    .sort((left, right) =>
      (timestamp(left.updated_at ?? left.created_at ?? undefined) ?? Number.MAX_SAFE_INTEGER)
      - (timestamp(right.updated_at ?? right.created_at ?? undefined) ?? Number.MAX_SAFE_INTEGER),
    );
  // The backend sends a team only once the research team works on the request; until then the
  // single agent works alone, and its notes and activity line need no speaker label.
  const speaker = matchingTeam ? 'Coordinator:' : 'OceanX:';
  // One line says what happens now. A team's members and their work are in the canvas above;
  // a single agent's recent tool steps fold under the line behind Details.
  const steps = group.active && !matchingTeam && requestActivity?.requestId === group.requestId ? requestActivity.calls : [];
  const latest = currentActivities.at(-1);
  const nowLine = !group.active || waitingForInput ? null : matchingTeam
    ? latest
      ? {speaker: latest.authority === 'coordinator' ? 'Coordinator:' : `${expertDisplayName(latest)}:`, text: latest.activity}
      : {speaker, text: uiText('Preparing the first research update…', '正在准备第一条研究动态…')}
    : {speaker, text: currentStep(requestActivity, workflow, group.requestId, uiText)};
  // A finished team shows its notes again when the user opens its card.
  const showResearchLog = group.active || Boolean(matchingTeam && !canvasCollapsed);
  const hasLiveTrace = group.active && Boolean(researchLog.length || live || currentActivities.length);
  const timing = requestTimeBounds(group);
  useEffect(() => {
    setCanvasCollapsed(rememberedCanvasCollapsed(group.requestId) ?? !group.active);
    setStepsOpen(false);
  }, [group.active, group.key, group.requestId]);
  useEffect(() => {
    if (traceRef.current) traceRef.current.scrollTop = traceRef.current.scrollHeight;
  }, [process.length, live, expertResults.length]);
  const now = useRequestNow(group.active && matchingTeam !== null && timing.startedAt !== null);
  if (!group.active && !matchingTeam) {
    // A finished single agent keeps its working notes behind one fold above the answer.
    const notes = process.filter((item) => text(item).trim());
    return notes.length ? <details className="process-notes">
      <summary>{uiText(`Working notes (${notes.length})`, `过程说明（${notes.length}）`)}</summary>
      <div className="process-notes-body">{notes.map((item) => <div className="research-log-content" key={item.item_id}><CompactLogMarkdown content={text(item)} /></div>)}</div>
    </details> : null;
  }
  const status = group.active ? 'working' : matchingTeam?.status ?? 'completed';
  const elapsed = timing.startedAt === null ? null : Math.max(0, (group.active ? now : timing.endedAt ?? timing.startedAt) - timing.startedAt);
  const timerLabel = group.active && elapsed !== null ? timerClock(elapsed) : null;
  // A finished team that did not complete says so on its header, which stays visible when the card is folded.
  const outcomeLabel = group.active ? null : {
    incomplete: uiText('Partial result', '部分结果'),
    blocked: uiText('Blocked', '受阻'),
    failed: uiText('Failed', '失败'),
  }[status as 'incomplete' | 'blocked' | 'failed'] ?? null;
  return <><section className={`working-stream ${group.active ? 'active' : 'completed'} status-${status}${matchingTeam ? ' has-team' : ' solo'}${canvasCollapsed ? ' details-collapsed' : ''}${hasLiveTrace ? ' has-trace' : ''}`}>
    {matchingTeam ? <header className="working-stream-header"><i /><span>{uiText('Research team', '研究团队')}</span>{timerLabel ? <small className="working-stream-timer"><Timer size={12} />{timerLabel}</small> : null}{outcomeLabel ? <small>{outcomeLabel}</small> : null}
      <button
        className="working-stream-toggle"
        type="button"
        aria-expanded={!canvasCollapsed}
        aria-label={canvasCollapsed ? uiText('View team', '查看团队') : uiText('Hide team', '收起团队')}
        title={canvasCollapsed ? uiText('View team', '查看团队') : uiText('Hide team', '收起团队')}
        onClick={() => {rememberCanvasCollapsed(group.requestId, !canvasCollapsed); setCanvasCollapsed(!canvasCollapsed);}}
      >
        {canvasCollapsed ? <ChevronRight size={15} /> : <ChevronDown size={15} />}
      </button>
    </header> : null}
    <div className="working-stream-content">
      {matchingTeam && !canvasCollapsed ? <AgentCollaborationCanvas snapshot={matchingTeam} /> : null}
      {showResearchLog ? <section className="live-research-log" aria-label={uiText('Research activity', '研究动态')}>
        {researchLog.length ? <div className="live-research-log-body" ref={traceRef} aria-live="polite">
          {researchLog.map((entry) => entry.kind === 'coordinator'
            ? <article className={`research-log-entry ${entry.item.role === 'system' ? 'system' : 'coordinator'}`} key={entry.item.item_id}>
              {matchingTeam ? <strong>{entry.item.role === 'system' ? 'OceanX:' : speaker}</strong> : null}
              <div className="research-log-content"><CompactLogMarkdown content={text(entry.item)} /></div>
            </article>
            : <article className="research-log-entry expert-result" key={`result:${entry.agent.agent_id}:${entry.agent.report_path}`}>
              <strong>{expertDisplayName(entry.agent)}:</strong>
              <div className="research-log-content"><InlineMarkdown content={entry.title} /> <button
                  className="research-report-link"
                  type="button"
                  title={entry.agent.report_path!}
                  aria-label={`${uiText('Open report', '打开正文')}: ${plainInlineMarkdown(entry.title)}`}
                  onClick={() => onOpenReport(entry.agent.report_path!, entry.title)}
                >{uiText('Open report', '打开报告')} ›</button></div>
            </article>)}
        </div> : null}
        {nowLine ? <div className="activity-bar" aria-live="polite">
          {matchingTeam ? <strong>{nowLine.speaker}</strong> : null}
          <span title={nowLine.text}>{nowLine.text}</span>
          {steps.length ? <button className="activity-steps-toggle" type="button" aria-expanded={stepsOpen} onClick={() => setStepsOpen((open) => !open)}>
            {uiText('Details', '详情')}{stepsOpen ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
          </button> : null}
        </div> : null}
        {nowLine && stepsOpen && steps.length ? <ol className="activity-steps">
          {steps.map((step) => <li className={step.status} key={step.callId}>
            <span>{stepLabel(step.toolName, uiText)}</span>{step.purpose || step.target ? <small title={step.purpose || step.target}>{step.purpose || step.target}</small> : null}
          </li>)}
        </ol> : null}
      </section> : null}
    </div>
  </section>
  {/* Text the model is writing streams in as prose where the answer appears. */}
  {live ? <article className="message assistant streaming-answer" aria-live="polite"><MessageMarkdown content={live} /></article> : null}</>;
}

/** One result under an answer, or under a request still running: a figure shows its preview. */
function ResultRow({result, thumbnail, onOpen}: {
  result: TaskResultRecord;
  thumbnail?: string;
  onOpen: () => void;
}): React.JSX.Element {
  const {text: uiText} = useUiLanguage();
  const figure = isStaticFigure(result);
  return <button className={`result-${result.kind}`} type="button" onClick={onOpen}>
    {thumbnail ? <img className="result-thumbnail" src={thumbnail} alt="" />
      : result.kind === 'interactive_view' ? <BarChart3 size={16} /> : figure ? <ImageIcon size={16} /> : <BookOpen size={16} />}
    <span><strong>{result.kind === 'interactive_view' ? uiText('Interactive View', '交互视图') : figure ? uiText('Figure', '图') : result.kind === 'table' ? uiText('Table', '表格') : isDataResult(result) ? uiText('Data file', '数据文件') : uiText('Research Report', '研究报告')}</strong><small>{result.title}</small></span>
  </button>;
}

function InlinePaperSelection({
  interaction,
  summary,
  answer,
  onAnswer,
  onSubmit,
}: {
  interaction: PendingInteraction;
  summary: TranscriptItem | null;
  answer: string;
  onAnswer: (answer: string) => void;
  onSubmit: (answer?: string) => void;
}): React.JSX.Element {
  const interactionRef = useRef<HTMLElement>(null);

  useEffect(() => {
    interactionRef.current?.scrollIntoView({block: 'nearest', behavior: 'smooth'});
  }, [interaction.interactionId]);

  return <article className="message assistant coordinator-checkpoint" ref={interactionRef}>
    {summary ? <MessageMarkdown content={text(summary)} /> : null}
    <InteractionDrawer
      interaction={interaction}
      answer={answer}
      onAnswer={onAnswer}
      onSubmit={onSubmit}
    />
  </article>;
}

export function ConversationTranscript({
  loading,
  transcript,
  streaming,
  activeRequestId,
  task,
  workspacePath,
  outputs,
  manifests,
  taskResults,
  team,
  teamSnapshots = {},
  requestActivity = null,
  pendingInteraction = null,
  interactionAnswer = '',
  onInteractionAnswer = () => undefined,
  onInteractionSubmit = () => undefined,
  onOpenResult,
  onOpenTaskResult,
  onOpenTaskResultFile = () => undefined,
  onOpenReport = () => undefined,
  thumbnails = {},
  onReviewRequest, advisorModel, onUseFeedback, onAdvisorSetup,
}: {
  advisorModel?: string;
  onUseFeedback?: (note: string) => void;
  onAdvisorSetup?: () => void;
  onReviewRequest?: LibraryRequest;
  loading: boolean;
  transcript: TranscriptItem[];
  streaming: string;
  activeRequestId: string | null;
  task: ResearchTask | null;
  workspacePath: string | null;
  outputs: TaskOutput[];
  manifests: DeliveryManifest[];
  taskResults: TaskResultRecord[];
  team: TeamSnapshot | null;
  teamSnapshots?: Readonly<Record<string, TeamSnapshot>>;
  requestActivity?: RequestActivity | null;
  pendingInteraction?: PendingInteraction | null;
  interactionAnswer?: string;
  onInteractionAnswer?: (answer: string) => void;
  onInteractionSubmit?: (answer?: string) => void;
  onOpenResult: (output: TaskOutput) => void;
  onOpenTaskResult: (result: TaskResultRecord, featureId?: string) => void;
  onOpenTaskResultFile?: (result: TaskResultRecord, file: TaskResultRecord['files'][number]) => void;
  onOpenReport?: (path: string, title: string) => void;
  /** Preview URLs of figure results, by result key. */
  thumbnails?: Readonly<Record<string, string>>;
}): React.JSX.Element {
  const {text: uiText} = useUiLanguage();
  if (loading) return <div className="empty-state" role="status"><p>{uiText('Loading task…', '正在加载任务…')}</p></div>;
  const groups = presentTranscript(transcript, activeRequestId);
  const hasActive = groups.some((group) => group.active);
  const taskScopedResults = taskResults
    .filter((result) => result.kind === 'interactive_view' || result.kind === 'report' || isStaticFigure(result) || isDataResult(result));
  // Older self-describing .nc files predate request ownership metadata. Keep
  // them visible after a backend restart by attaching them only to the latest
  // completed exchange instead of silently filtering every figure out.
  const legacyResultGroupKey = [...groups].reverse().find((group) => group.finalItem)?.key ?? null;
  // A saved image names no request; it belongs to the last request that had started when it was saved.
  const starts = groups.map((group) => ({key: group.key, start: requestTimeBounds(group).startedAt}));
  const resultOwner = (result: TaskResultRecord): string | null => {
    const saved = Date.parse(result.created_at);
    if ((!isStaticFigure(result) && !isDataResult(result)) || Number.isNaN(saved)) return legacyResultGroupKey;
    return [...starts].reverse().find((group) => group.start !== null && group.start <= saved)?.key ?? legacyResultGroupKey;
  };
  return <>
    {groups.map((group) => {
      const historicalTeam = group.requestId ? teamSnapshots[group.requestId] : null;
      const groupTeam = historicalTeam
        ?? (team && (team.request_id === group.requestId || (group.active && !team.request_id)) ? team : null);
      const groupHasTeam = Boolean(groupTeam);
      const paperSelection = group.active && pendingInteraction?.kind === 'paper_selection'
        ? pendingInteraction
        : null;
      const checkpointSummary = paperSelection
        ? [...group.processItems].reverse().find((item) => item.role === 'assistant' && text(item).trim()) ?? null
        : null;
      const requestResults = [
        ...taskResultsForRequest(taskResults, group.requestId),
        ...taskResults.filter((result) => !result.origin_request_id && resultOwner(result) === group.key),
      ];
      const directResults = requestResults
        .filter((result) => result.kind === 'interactive_view' || result.kind === 'report' || isStaticFigure(result) || isDataResult(result));
      const analysisNotebooks = requestResults.filter(isAnalysisNotebook);
      const supplementaryNotebooks = requestResults.flatMap((result) => {
        if (result.kind !== 'file' || result.content.role !== 'supplementary_figure_notebook') return [];
        const declared = typeof result.content.file === 'string' ? result.content.file : null;
        const file = result.files.find((item) => declared && item.path === declared)
          ?? result.files.find((item) => item.path.endsWith('.ipynb'));
        return file ? [{result, file}] : [];
      });
      const skillUpdates = requestResults.filter((result) => result.content.role === 'skill_update');
      const legacyResults = directResults.length ? [] : resultsForRequest(outputs, manifests, group.requestId);
      const final = group.finalItem ? text(group.finalItem) : '';
      const referencedKeys = referencedResultKeys(final);
      const ownerAliases = resultOwnerDisplayAliases(groupTeam);
      // Result references are durable at task scope.  A follow-up report may
      // cite a view produced by an earlier request, so link resolution must
      // not be artificially restricted to the current request group.
      const taskResultLinks: MarkdownResultLink[] = taskScopedResults.map((result) => {
        const keys = taskResultKeys(result);
        return {
          keys,
          keyLabels: resultKeyLabels(keys, ownerAliases),
          label: result.title,
          summary: result.summary,
          kind: result.kind,
          features: Array.isArray(result.content.features) ? result.content.features as Array<{id: string; label: string}> : [],
          onOpen: (featureId) => onOpenTaskResult(result, featureId),
        };
      });
      const taskResultKeySet = new Set(taskResultLinks.flatMap((link) => link.keys));
      const unresolvedByAgent = new Map<string, string[]>();
      for (const key of referencedKeys) {
        if (taskResultKeySet.has(key)) continue;
        const owner = key.split('/')[0];
        if (!owner) continue;
        unresolvedByAgent.set(owner, [...(unresolvedByAgent.get(owner) ?? []), key]);
      }
      const reportFallbackLinks: MarkdownResultLink[] = (groupTeam?.agents ?? []).flatMap((agent) => {
        if (!agent.report_path) return [];
        const identities = [agent.agent_id, agent.expert_key, agent.agent_run_id]
          .filter((value): value is string => Boolean(value));
        const keys = identities.flatMap((identity) => unresolvedByAgent.get(identity) ?? []);
        if (!keys.length) return [];
        const title = agent.report_title || `${expertDisplayName(agent)} report`;
        return [{
          keys: [...new Set(keys)],
          keyLabels: resultKeyLabels(keys, ownerAliases),
          label: title,
          summary: uiText('Open the Expert report that owns this cited output.', '打开拥有该引用结果的 Expert 报告。'),
          kind: 'report' as const,
          onOpen: () => onOpenReport(agent.report_path!, title),
        }];
      });
      const resultLinks = [...taskResultLinks, ...reportFallbackLinks];
      const unreferencedResults = directResults.filter((result) =>
        !taskResultKeys(result).some((key) => referencedKeys.has(key)),
      );
      const hasRecoveredFigures = unreferencedResults.some((result) =>
        result.kind === 'interactive_view' && !result.origin_request_id,
      );
      const links = legacyResults.map(({entry, output}) => ({
        ref: entry.open_ref,
        label: entry.kind === 'interactive_view' ? `Interactive View — ${entry.title}` : `Research Report — ${entry.title}`,
        onOpen: () => onOpenResult(output),
      }));
      return <section className="conversation-exchange" key={group.key}>
        {group.userItems.map((item) => <article className="message user" key={item.item_id}><MessageMarkdown content={text(item)} /></article>)}
        {!group.active || !groupHasTeam ? <RequestElapsedTime group={group} workflow={task?.workflow} /> : null}
        <Working
          group={group}
          streaming={streaming}
          team={groupTeam}
          requestActivity={requestActivity}
          workflow={task?.workflow}
          waitingForInput={Boolean(group.active && pendingInteraction)}
          hiddenProcessItemId={checkpointSummary?.item_id ?? null}
          onOpenReport={onOpenReport}
        />
        {group.active && !group.finalItem && directResults.length ? <section className="interim-results" aria-label={uiText('Results so far', '目前的结果')}>
          <p>{uiText('Results so far', '目前的结果')}</p>
          <div className="message-artifact-actions">
            {directResults.map((result) => <ResultRow key={taskResultRefKey(result.result_ref)} result={result}
              thumbnail={thumbnails[taskResultRefKey(result.result_ref)]} onOpen={() => onOpenTaskResult(result)} />)}
          </div>
        </section> : null}
        {paperSelection ? <InlinePaperSelection
          interaction={paperSelection}
          summary={checkpointSummary}
          answer={interactionAnswer}
          onAnswer={onInteractionAnswer}
          onSubmit={onInteractionSubmit}
        /> : null}
        {group.finalItem ? <article className="message assistant"><MessageMarkdown content={final} artifactLinks={links} resultLinks={resultLinks} />
          {skillUpdates.length ? <section className="skill-updates" aria-label="OceanX learned from this task">
            <header><Sparkles size={18} /><div><h3>{uiText('OceanX learned from this task', 'OceanX 从本次任务中学习了经验')}</h3><p>{uiText('Skill Curator reviewed these reusable practices after the research round ended.', 'Skill Curator 在研究回合结束后审核了这些可复用经验。')}</p></div></header>
            {skillUpdates.map((result) => <article key={taskResultRefKey(result.result_ref)}>
              <strong>{typeof result.content.skill_name === 'string' ? result.content.skill_name : result.title}</strong>
              <small>{typeof result.content.operation === 'string' && result.content.operation === 'update' ? uiText('Updated', '已更新') : uiText('Created', '已创建')} · {uiText('version', '版本')} {typeof result.content.version === 'number' ? result.content.version : 1}</small>
              <p>{result.summary}</p>
            </article>)}
          </section> : null}
          {supplementaryNotebooks.length || analysisNotebooks.length ? <section className="supplementary-materials" aria-label={uiText('Supplementary Materials', '补充材料')}>
            <strong>{uiText('Supplementary Materials:', '补充材料：')}</strong>
            <ul>{analysisNotebooks.map((result) => <li key={taskResultRefKey(result.result_ref)}>
              <button className="supplementary-material-link" type="button" onClick={() => onOpenTaskResult(result)} title={uiText('Open notebook', '打开 notebook')}>
                <strong>{uiText('Analysis notebook', '分析 notebook')}</strong>
                {typeof result.content.runs === 'number' ? <small>{uiText(`${result.content.runs} code runs`, `${result.content.runs} 次运行`)}</small> : null}
              </button>
            </li>)}{supplementaryNotebooks.map(({result, file}) => <li key={taskResultRefKey(result.result_ref)}>
              <button className="supplementary-material-link" type="button" onClick={() => onOpenTaskResultFile(result, file)} title={uiText('Open notebook', '打开 notebook')}>
                <strong>{file.path.split(/[\\/]/).filter(Boolean).at(-1) ?? file.path}</strong>
              </button>
            </li>)}</ul>
          </section> : null}
          {unreferencedResults.length || legacyResults.length ? <details className="additional-results" open={hasRecoveredFigures}>
            <summary>{uiText('Additional Results', '其他结果')} ({unreferencedResults.length + legacyResults.length})</summary>
            <div className="message-artifact-actions">
              {unreferencedResults.map((result) => <ResultRow key={taskResultRefKey(result.result_ref)} result={result}
                thumbnail={thumbnails[taskResultRefKey(result.result_ref)]} onOpen={() => onOpenTaskResult(result)} />)}
              {legacyResults.map(({entry, output}) => <button key={entry.entry_id} className={`result-${entry.kind}`} onClick={() => onOpenResult(output)}>
                {entry.kind === 'interactive_view' ? <BarChart3 size={16} /> : <BookOpen size={16} />}
                <span><strong>{entry.kind === 'interactive_view' ? uiText('Interactive View', '交互视图') : uiText('Research Report', '研究报告')}</strong><small>{entry.title}</small></span>
              </button>)}
            </div>
          </details> : null}
          {onReviewRequest && task && !activeRequestId && !task.active_request_id && group === groups.at(-1)
            && (!task.workflow || task.workflow.state === 'completed') && group.finalItem.role === 'assistant' && !group.finalItem.interrupted && final.trim()
            ? <AnswerReviewBox key={task.task_id + group.finalItem.item_id} taskId={task.task_id}
                answerId={group.finalItem.item_id} request={onReviewRequest} advisorModel={advisorModel}
                onUseFeedback={onUseFeedback} onAdvisorSetup={onAdvisorSetup} /> : null}
        </article> : null}
      </section>;
    })}
    {activeRequestId && !hasActive ? <>
      <Working group={{key: activeRequestId, requestId: activeRequestId, userItems: [], processItems: [], finalItem: null, active: true}} streaming={streaming} team={team} requestActivity={requestActivity} workflow={task?.workflow} waitingForInput={Boolean(pendingInteraction)} onOpenReport={onOpenReport} />
    </> : null}
    {!task && !workspacePath ? <div className="empty-state"><MessageSquare size={34} /><p>{uiText('Open a project to begin.', '打开一个项目以开始。')}</p></div> : null}
    {!task && workspacePath ? <div className="empty-state"><MessageSquare size={34} /><p>{uiText('Create or select a research task.', '创建或选择一个研究任务。')}</p></div> : null}
  </>;
}
