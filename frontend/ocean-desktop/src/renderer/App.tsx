import {useCallback, useEffect, useRef, useState} from 'react';
import {ArrowUp, Check, ImageOff, LoaderCircle, Mic, Square, Trash2, X} from 'lucide-react';

import type {BackendFrame, DesktopUpdateStatus, ModelProviderSetup, ModelProviderStatus, WorkspaceSourceKind} from '../shared/bridge.js';
import {artifactFileName, asRecord, changedResultsTaskId, isActiveForegroundRequest, isTaskCreationReady, parseDesktopRuntimeCapabilities, projectNameFromPath, shouldApplyTaskSnapshot, sourceTitleFromPath} from './app-utils.js';
import {ConversationTranscript, taskResultKeys} from './components/ConversationTranscript.js';
import {InteractionDrawer} from './components/InteractionDrawer.js';
import {DataWorkbench} from './components/DataWorkbench.js';
import {NotebookWorkbench, type NotebookCell} from './components/NotebookWorkbench.js';
import {OceanXWelcome} from './components/OceanXWelcome.js';
import {SourceMenu} from './components/SourceMenu.js';
import {InterfaceZoom} from './components/InterfaceZoom.js';
import {ProjectTaskSidebar} from './components/ProjectTaskSidebar.js';
import {ReportWorkbench} from './components/ReportWorkbench.js';
import {ResultWorkbench} from './components/SpatialWorkbench.js';
import {DesktopSettingsDialog} from './components/dialogs/DesktopSettingsDialog.js';
import {ResearchLibraryDialog} from './components/dialogs/ResearchLibraryDialog.js';
import {ProjectRemoveDialog} from './components/dialogs/ProjectRemoveDialog.js';
import {TaskDeleteDialog} from './components/dialogs/TaskDeleteDialog.js';
import {useUiLanguage} from './i18n.js';
import {isModelProviderReady} from './model-provider.js';
import {pendingInteractionFromPayload, type PendingInteraction} from './pending-interaction.js';
import {paperAcquisitionStorageKey, parsePaperAcquisitionCommand, readPaperAcquisitionMode, type PaperAcquisitionMode} from './paper-acquisition-mode.js';
import {readParallelExperts, writeParallelExperts, type ParallelExperts} from './parallel-experts.js';
import {forgetProject, mergeRememberedProjects, parseProjectCatalog, rememberProject, upsertTaskPreservingOrder, type ProjectCatalogEntry} from './project-catalog.js';
import {revisionFromRequestFailure} from './request-recovery.js';
import {requestId} from './request-id.js';
import {requestClock} from './request-clock.js';
import {updateRequestActivity, type RequestActivity} from './request-activity.js';
import {isAnalysisNotebook, isDataResult, isNetCDFFile, isStaticFigure, staticFigureImage, taskResultRefKey} from './types.js';
import type {AppearanceTheme, ArtifactSummary, ArtifactVersion, DeliveryManifest, DisplayDensity, EventPayload, OceanEvent, RequestContext, ResearchTask, ResolvedAppearanceTheme, ResultDocument, TaskOutput, TaskResultFile, TaskResultRecord, TeamSnapshot, TranscriptItem, Workspace} from './types.js';

type SourceSelection = {kind: 'file' | 'folder'; relativePath?: string; localPath?: string};
type PendingImageAttachment = {fileName: string; mimeType: string; bytes: Uint8Array; previewUrl: string};
// Tools whose completion can leave a new figure, view or report for the running request.
const RESULT_TOOLS = new Set(['execute', 'ocean_expert_run_code', 'task', 'assign_helper']);
type PendingTaskCreate = {projectPath: string; title: string; sources: SourceSelection[]};
type ResultSurface = {kind: 'interactive_view' | 'report' | 'notebook' | 'data'; document: ResultDocument} | null;
type RequestHandler = (result: EventPayload) => void;
type RequestErrorHandler = (message: string, error: EventPayload) => void;
type TaskResultGrantPurpose =
  | 'report_viewer'
  | 'report_notebook'
  | 'report_code'
  | 'report_environment'
  | 'report_inputs'
  | 'report_reproducibility'
  | 'report_image'
  | 'interactive_view_data'
  | 'interactive_view_preview'
  | 'result_file';
const TERMINAL_WORKFLOW_STATES = new Set(['completed', 'incomplete', 'failed', 'cancelled']);
const PROJECT_CATALOG_STORAGE_KEY = 'oceanx.project-catalog.native-v1';
const WORKBENCH_WIDTH_STORAGE_KEY = 'oceanx.workbench-width.v1';

function readWorkbenchWidth(): number | null {
  try {
    const width = Number(window.localStorage.getItem(WORKBENCH_WIDTH_STORAGE_KEY));
    return Number.isFinite(width) && width >= 300 ? width : null;
  } catch {
    return null;
  }
}

function writeWorkbenchWidth(width: number): void {
  try {window.localStorage.setItem(WORKBENCH_WIDTH_STORAGE_KEY, String(width));} catch {/* the width is a convenience */}
}

type DeleteCandidate = {task: ResearchTask; projectPath: string};
type SpeechResult = {isFinal: boolean; 0: {transcript: string}};
type SpeechRecognitionEventLike = Event & {resultIndex: number; results: ArrayLike<SpeechResult>};
type SpeechRecognitionErrorEventLike = Event & {error?: string};
type SpeechRecognitionLike = {
  continuous: boolean;
  interimResults: boolean;
  lang: string;
  start(): void;
  stop(): void;
  abort(): void;
  onresult: ((event: SpeechRecognitionEventLike) => void) | null;
  onerror: ((event: SpeechRecognitionErrorEventLike) => void) | null;
  onend: (() => void) | null;
};
type SpeechRecognitionConstructor = new () => SpeechRecognitionLike;

function speechRecognitionConstructor(): SpeechRecognitionConstructor | null {
  const speechWindow = window as typeof window & {
    SpeechRecognition?: SpeechRecognitionConstructor;
    webkitSpeechRecognition?: SpeechRecognitionConstructor;
  };
  return speechWindow.SpeechRecognition ?? speechWindow.webkitSpeechRecognition ?? null;
}

function optimisticUser(request: string, value: string): TranscriptItem {
  return {item_id: `optimistic_${request}`, request_id: request, role: 'user', text: value, created_at: new Date(requestClock.now()).toISOString()};
}

function reconcile(items: TranscriptItem[], incoming: TranscriptItem): TranscriptItem[] {
  const exact = items.findIndex((item) => item.item_id === incoming.item_id);
  if (exact >= 0) return items.map((item, index) => index === exact ? {...item, ...incoming, created_at: incoming.created_at ?? item.created_at} : item);
  if (incoming.role === 'user' && incoming.request_id) {
    const optimistic = items.findIndex((item) => item.item_id === `optimistic_${incoming.request_id}`);
    // Use the same start time as a restored task once the server confirms it.
    if (optimistic >= 0) return items.map((item, index) => index === optimistic ? {...incoming, created_at: incoming.created_at ?? item.created_at} : item);
  }
  return [...items, incoming].sort((a, b) => (a.sequence ?? Number.MAX_SAFE_INTEGER) - (b.sequence ?? Number.MAX_SAFE_INTEGER));
}

function appearance(): ResolvedAppearanceTheme {
  return window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light';
}

function resultFileName(path: string): string {
  return path.split('/').filter(Boolean).at(-1) ?? path;
}

function declaredResultFile(result: TaskResultRecord, field: string, fallback: (file: TaskResultFile) => boolean): TaskResultFile | undefined {
  const declared = typeof result.content[field] === 'string' ? result.content[field] as string : null;
  return result.files.find((file) => declared && (file.path === declared || resultFileName(file.path) === declared))
    ?? result.files.find(fallback);
}

function directResultDocument(result: TaskResultRecord): ResultDocument {
  return {key: taskResultRefKey(result.result_ref), title: result.title, summary: result.summary, content: result.content};
}

function legacyResultDocument(artifact: ArtifactVersion): ResultDocument {
  return {key: `${artifact.ref.artifact_id}@v${artifact.ref.version}`, title: artifact.title, summary: artifact.summary, content: artifact.content};
}

export function App(): React.JSX.Element {
  const {text} = useUiLanguage();
  const [workspacePath, setWorkspacePath] = useState<string | null>(null);
  const [context, setContext] = useState<RequestContext | null>(null);
  const [workspace, setWorkspace] = useState<Workspace | null>(null);
  const [, setTasks] = useState<ResearchTask[]>([]);
  const [activeTask, setActiveTask] = useState<ResearchTask | null>(null);
  const [taskLoading, setTaskLoading] = useState(false);
  const [transcript, setTranscript] = useState<TranscriptItem[]>([]);
  const [outputs, setOutputs] = useState<TaskOutput[]>([]);
  const [manifests, setManifests] = useState<DeliveryManifest[]>([]);
  const [taskResults, setTaskResults] = useState<TaskResultRecord[]>([]);
  const [team, setTeam] = useState<TeamSnapshot | null>(null);
  const [teamSnapshots, setTeamSnapshots] = useState<Record<string, TeamSnapshot>>({});
  const [activeRequestId, setActiveRequestId] = useState<string | null>(null);
  const [stoppingRequestId, setStoppingRequestId] = useState<string | null>(null);
  const [streaming, setStreaming] = useState('');
  const [requestActivity, setRequestActivity] = useState<RequestActivity | null>(null);
  const [prompt, setPrompt] = useState('');
  const [listening, setListening] = useState(false);
  const [voiceNotice, setVoiceNotice] = useState<string | null>(null);
  const [paperAcquisitionMode, setPaperAcquisitionMode] = useState<PaperAcquisitionMode>('ask_before_download');
  const [newTaskTitle, setNewTaskTitle] = useState('');
  const [projects, setProjects] = useState<ProjectCatalogEntry[]>(() => parseProjectCatalog(window.localStorage.getItem(PROJECT_CATALOG_STORAGE_KEY)));
  const [sourceImporting, setSourceImporting] = useState(false);
  const [pendingImage, setPendingImage] = useState<PendingImageAttachment | null>(null);
  const [pendingInteraction, setPendingInteraction] = useState<PendingInteraction | null>(null);
  const [interactionAnswer, setInteractionAnswer] = useState('');
  const [resultSurface, setResultSurface] = useState<ResultSurface>(null);
  const [resultLoading, setResultLoading] = useState(false);
  const [resultError, setResultError] = useState<string | null>(null);
  const [resultData, setResultData] = useState<unknown>(null);
  const [resultFeatureId, setResultFeatureId] = useState<string | undefined>();
  const [resultPreviewUrl, setResultPreviewUrl] = useState<string | null>(null);
  const [resultFileUrl, setResultFileUrl] = useState<string | null>(null);
  // The editable PDF of the open figure, when it has one (an interactive view's export or a PDF figure).
  const [resultPdfUrl, setResultPdfUrl] = useState<string | null>(null);
  const [notebookCells, setNotebookCells] = useState<NotebookCell[]>([]);
  const [reportMarkdown, setReportMarkdown] = useState('');
  const [reportResources, setReportResources] = useState<Array<{name: string; label: string; url: string; mimeType: string}>>([]);
  const [inlineStatus, setInlineStatus] = useState<string | null>(null);
  const [attachmentNotice, setAttachmentNotice] = useState<string | null>(null);
  const [deleteCandidate, setDeleteCandidate] = useState<DeleteCandidate | null>(null);
  const [projectRemoveCandidate, setProjectRemoveCandidate] = useState<ProjectCatalogEntry | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [libraryOpen, setLibraryOpen] = useState(false);
  const [modelProvider, setModelProvider] = useState<ModelProviderStatus | null>(null);
  const [modelSaving, setModelSaving] = useState(false);
  const [modelError, setModelError] = useState('');
  const [runtime, setRuntime] = useState<ReturnType<typeof parseDesktopRuntimeCapabilities>>(null);
  const [density, setDensity] = useState<DisplayDensity>('comfortable');
  const [parallelExperts, setParallelExpertsState] = useState<ParallelExperts>(() => readParallelExperts(window.localStorage));
  const setParallelExperts = (count: ParallelExperts) => {writeParallelExperts(window.localStorage, count); setParallelExpertsState(count);};
  const [appearanceTheme, setAppearanceTheme] = useState<AppearanceTheme>('system');
  const [systemTheme, setSystemTheme] = useState<ResolvedAppearanceTheme>(appearance);
  const [update, setUpdate] = useState<DesktopUpdateStatus>({configured: false, state: 'unavailable'});

  const handlers = useRef(new Map<string, RequestHandler>());
  const errorHandlers = useRef(new Map<string, RequestErrorHandler>());
  const contextRef = useRef<RequestContext | null>(null);
  const taskRef = useRef<ResearchTask | null>(null);
  const activeRequestRef = useRef<string | null>(null);
  const workspaceRef = useRef<Workspace | null>(null);
  const workspacePathRef = useRef<string | null>(null);
  const projectsRef = useRef<ProjectCatalogEntry[]>(projects);
  const selectedTaskIdRef = useRef<string | null>(null);
  const resultLoadSequence = useRef(0);
  const seenEvents = useRef(new Set<string>());
  const backendCapabilities = useRef(new Set<string>());
  const taskResultDataCache = useRef(new Map<string, unknown>());
  const openResultKey = useRef<string | null>(null);
  // The results already listed for the open task: one that appears later is new, and while a request runs
  // the newest new figure opens in the right panel if nothing is open there.
  const seenResults = useRef<{taskId: string; keys: Set<string>} | null>(null);
  const returnedReports = useRef(0);
  const openTaskResultRef = useRef<(result: TaskResultRecord) => void>(() => undefined);
  const [thumbnails, setThumbnails] = useState<Record<string, string>>({});
  const thumbnailRequests = useRef(new Set<string>());
  const pendingTaskRestore = useRef<string | null>(null);
  const pendingTaskDelete = useRef<string | null>(null);
  const pendingTaskCreate = useRef<PendingTaskCreate | null>(null);
  // PDFs and data folders chosen on the welcome page, kept until the task exists and then imported one at a time.
  const [welcomeSources, setWelcomeSources] = useState<Array<{selection: SourceSelection; name: string}>>([]);
  const queuedSources = useRef<{taskId: string; items: SourceSelection[]} | null>(null);
  const projectActivationGeneration = useRef(0);
  const pendingImageRef = useRef<PendingImageAttachment | null>(null);
  const speechRecognitionRef = useRef<SpeechRecognitionLike | null>(null);

  useEffect(() => {contextRef.current = context;}, [context]);
  useEffect(() => {taskRef.current = activeTask;}, [activeTask]);
  useEffect(() => {activeRequestRef.current = activeRequestId;}, [activeRequestId]);
  useEffect(() => {workspaceRef.current = workspace;}, [workspace]);
  useEffect(() => {workspacePathRef.current = workspacePath;}, [workspacePath]);
  useEffect(() => {projectsRef.current = projects;}, [projects]);
  useEffect(() => {pendingImageRef.current = pendingImage;}, [pendingImage]);
  useEffect(() => () => {
    if (pendingImageRef.current) URL.revokeObjectURL(pendingImageRef.current.previewUrl);
    speechRecognitionRef.current?.abort();
  }, []);
  useEffect(() => {
    if (modelProvider?.expert.imageInputs) setAttachmentNotice(null);
  }, [modelProvider?.expert.imageInputs]);
  useEffect(() => {window.localStorage.setItem(PROJECT_CATALOG_STORAGE_KEY, JSON.stringify(projects));}, [projects]);
  useEffect(() => {
    const key = paperAcquisitionStorageKey(workspacePath, activeTask?.task_id ?? null);
    setPaperAcquisitionMode(readPaperAcquisitionMode(window.localStorage, key));
  }, [activeTask?.task_id, workspacePath]);
  useEffect(() => {
    speechRecognitionRef.current?.abort();
    speechRecognitionRef.current = null;
    setListening(false);
    setVoiceNotice(null);
  }, [activeTask?.task_id, workspacePath]);
  useEffect(() => {
    void window.oceanDesktop.listProjects()
      .then((remembered) => setProjects((current) => mergeRememberedProjects(current, remembered)))
      .catch(() => undefined);
  }, []);
  useEffect(() => {
    const media = window.matchMedia('(prefers-color-scheme: dark)');
    const updateTheme = () => setSystemTheme(media.matches ? 'dark' : 'light');
    media.addEventListener('change', updateTheme);
    return () => media.removeEventListener('change', updateTheme);
  }, []);

  const resolvedTheme = appearanceTheme === 'system' ? systemTheme : appearanceTheme;
  const shellRef = useRef<HTMLElement>(null);
  const [workbenchWidth, setWorkbenchWidth] = useState<number | null>(() => readWorkbenchWidth());
  // The map stays open beside the conversation; the divider between them moves it.
  const resizeWorkbench = (clientX: number, persist: boolean) => {
    const shell = shellRef.current?.getBoundingClientRect();
    const sidebar = shellRef.current?.firstElementChild?.getBoundingClientRect().width ?? 0;
    if (!shell) return;
    const width = Math.round(Math.min(Math.max(shell.right - clientX, 300), shell.width - sidebar - 420));
    setWorkbenchWidth(width);
    if (persist) writeWorkbenchWidth(width);
  };
  const send = useCallback(async (frame: EventPayload): Promise<boolean> => {
    try {await window.oceanDesktop.sendBackendFrame(frame); return true;}
    catch (error) {setInlineStatus(error instanceof Error ? error.message : 'Backend request failed.'); return false;}
  }, []);
  const request = useCallback((type: string, payload: EventPayload, handler?: RequestHandler, task = false, revisions = false, errorHandler?: RequestErrorHandler): string | null => {
    const current = contextRef.current;
    if (!current) return null;
    const id = requestId(type.replaceAll('.', '_'));
    if (handler) handlers.current.set(id, handler);
    if (errorHandler) errorHandlers.current.set(id, errorHandler);
    const targetTask = taskRef.current;
    const frame: EventPayload = {
      protocol_version: 2,
      request_id: id,
      type,
      payload,
      context: task && targetTask ? {...current, task_id: targetTask.task_id} : current,
    };
    if (revisions) {
      frame.expected_workspace_revision = workspaceRef.current?.revision ?? 0;
      if (task && targetTask) frame.expected_task_revision = targetTask.task_revision;
    }
    void send(frame).then((sent) => {
      if (!sent) {
        handlers.current.delete(id);
        errorHandlers.current.delete(id);
        errorHandler?.('Backend request failed.', {});
      }
    });
    return id;
  }, [send]);
  const taskRequest = useCallback((type: string, payload: EventPayload, targetTask: ResearchTask, handler?: RequestHandler, revisions = false): string | null => {
    const current = contextRef.current;
    if (!current) return null;
    const id = requestId(type.replaceAll('.', '_'));
    if (handler) handlers.current.set(id, handler);
    const frame: EventPayload = {
      protocol_version: 2,
      request_id: id,
      type,
      payload,
      context: {...current, task_id: targetTask.task_id},
    };
    if (revisions) {
      frame.expected_workspace_revision = workspaceRef.current?.revision ?? 0;
      frame.expected_task_revision = targetTask.task_revision;
    }
    void send(frame).then((sent) => {if (!sent) handlers.current.delete(id);});
    return id;
  }, [send]);

  const libraryRequest = useCallback((type: string, payload: EventPayload, onResult: (result: EventPayload) => void, onError: (message: string) => void) => {
    if (!type.startsWith('research.library.feedback.')) {
      if (!request(type, payload, onResult, false, false, onError)) onError('Open a project first. / 请先打开项目。');
      return;
    }
    // Lost replies must not permanently disable feedback or trigger a second paid call.
    const id = request(type, payload, (result) => {
      window.clearTimeout(timer);
      onResult(result);
    }, false, false, (message) => {
      window.clearTimeout(timer);
      onError(message);
    });
    if (!id) {onError('Open a project first. / 请先打开项目。'); return;}
    const timer = window.setTimeout(() => {
      if (!handlers.current.delete(id)) return;
      errorHandlers.current.delete(id);
      onError('Reply timed out. Reopen this task to check saved feedback. / 请求超时，请重新打开任务核对建议。');
    }, type.endsWith('.suggest') ? 105_000 : 30_000);
  }, [request]);

  const refreshTasks = useCallback(() => {
    request('task.list', {include_archived: false, limit: 200}, (result) => {
      const next = Array.isArray(result.tasks) ? result.tasks as ResearchTask[] : [];
      setTasks(next);
      const path = workspacePathRef.current;
      if (path) setProjects((current) => rememberProject(current, path, next));
    });
  }, [request]);
  const resetTaskPresentation = useCallback(() => {
    openResultKey.current = null;
    setTranscript([]);
    setOutputs([]);
    setManifests([]);
    setTaskResults([]);
    setTeam(null);
    setTeamSnapshots({});
    setRequestActivity(null);
    setActiveRequestId(null);
    setStoppingRequestId(null);
    setStreaming('');
    setPendingInteraction(null);
    setResultSurface(null);
    setResultLoading(false);
    setResultError(null);
    setResultData(null);
    setResultPreviewUrl(null);
    setResultFileUrl(null); setResultPdfUrl(null);
    setReportMarkdown('');
    setReportResources([]);
    setSourceImporting(false);
    seenResults.current = null;
    returnedReports.current = 0;
    thumbnailRequests.current.clear();
    setThumbnails({});
    setPendingImage((current) => {
      if (current) URL.revokeObjectURL(current.previewUrl);
      return null;
    });
  }, []);
  const openTask = useCallback((taskId: string, optimisticTask?: ResearchTask) => {
    const switching = taskRef.current?.task_id !== taskId;
    selectedTaskIdRef.current = taskId;
    if (switching) resetTaskPresentation();
    if (optimisticTask) {
      taskRef.current = optimisticTask;
      setActiveTask(optimisticTask);
    }
    setTaskLoading((current) => switching || current);
    setInlineStatus(null);
    const id = request(
      'task.open',
      {task_id: taskId},
      undefined,
      false,
      false,
      (message) => {
        if (selectedTaskIdRef.current !== taskId) return;
        setTaskLoading(false);
        setInlineStatus(message);
      },
    );
    if (!id && selectedTaskIdRef.current === taskId) setTaskLoading(false);
  }, [request, resetTaskPresentation]);
  const loadTaskResults = useCallback((taskId: string) => {
    const sequence = ++resultLoadSequence.current;
    request('task.output.list', {task_id: taskId, limit: 500}, (result) => {
      if (selectedTaskIdRef.current !== taskId || sequence !== resultLoadSequence.current) return;
      setOutputs(Array.isArray(result.outputs) ? result.outputs as TaskOutput[] : []);
      setManifests(Array.isArray(result.delivery_manifests) ? result.delivery_manifests as DeliveryManifest[] : []);
      const records = Array.isArray(result.task_results) ? result.task_results as TaskResultRecord[] : [];
      setTaskResults(records);
      const seen = seenResults.current?.taskId === taskId ? seenResults.current.keys : null;
      seenResults.current = {taskId, keys: new Set([...(seen ?? []), ...records.map((record) => taskResultRefKey(record.result_ref))])};
      const fresh = seen ? records.filter((record) => !seen.has(taskResultRefKey(record.result_ref))
        && (record.kind === 'interactive_view' || isStaticFigure(record))) : [];
      if (fresh.length && activeRequestRef.current && openResultKey.current === null) openTaskResultRef.current(fresh.at(-1)!);
    });
  }, [request]);
  const connectReady = useCallback((payload: EventPayload, path: string, restoreTaskId?: string | null) => {
    const clientId = typeof payload.client_id === 'string' ? payload.client_id : null;
    const sessionId = typeof payload.session_id === 'string' ? payload.session_id : null;
    if (!clientId || !sessionId) return;
    backendCapabilities.current = new Set(
      Array.isArray(payload.capabilities)
        ? payload.capabilities.filter((value): value is string => typeof value === 'string')
        : [],
    );
    setRuntime(parseDesktopRuntimeCapabilities(payload.runtime_capabilities));
    const next = {client_id: clientId, session_id: sessionId, workspace_id: 'ws_desktop'} as RequestContext;
    contextRef.current = next; setContext(next);
    const sessionIdRequest = requestId('session_open');
    requestClock.opening(sessionIdRequest);
    void send({protocol_version: 2, request_id: sessionIdRequest, type: 'session.open', payload: {requested_workspace_id: 'ws_desktop'}, context: next});
    const workspaceOpenId = requestId('workspace_open');
    handlers.current.set(workspaceOpenId, (result) => {
      const openedWorkspace = result as unknown as Workspace;
      workspaceRef.current = openedWorkspace;
      setWorkspace(openedWorkspace);
      setProjects((current) => rememberProject(current, path));
      refreshTasks();
      // After an unexpected restart nothing is pending; reopen the selected task so
      // the new backend's snapshot replaces what the exited process left on screen.
      const taskId = restoreTaskId ?? selectedTaskIdRef.current;
      if (taskId) openTask(taskId);
      pendingTaskRestore.current = null;
    });
    void send({protocol_version: 2, request_id: workspaceOpenId, type: 'workspace.open', payload: {path}, context: next});
  }, [openTask, refreshTasks, send]);

  const handleFrame = useCallback((frame: BackendFrame) => {
    if (frame.kind === 'diagnostic') {if (frame.source !== 'backend_log') setInlineStatus(frame.message); return;}
    if (frame.kind === 'exit') {
      // The exited process owned the foreground request; it can no longer finish or stop it.
      setInlineStatus(`Backend exited (${frame.code ?? 0}).`); setContext(null);
      setActiveRequestId(null); setStoppingRequestId(null); setStreaming(''); setPendingInteraction(null); setInteractionAnswer('');
      return;
    }
    const event = frame.payload as OceanEvent;
    if (event.event_id && seenEvents.current.has(event.event_id)) return;
    if (event.event_id) {seenEvents.current.add(event.event_id); if (seenEvents.current.size > 2_000) seenEvents.current.clear();}
    const payload = event.payload ?? {};
    if (event.type === 'system.ready') {
      const currentWorkspacePath = workspacePathRef.current;
      if (currentWorkspacePath) connectReady(payload, currentWorkspacePath, pendingTaskRestore.current);
      return;
    }
    if (event.type === 'request.completed') {
      if (isActiveForegroundRequest(event.request_id, activeRequestRef.current)
          || (event.request_id && projectsRef.current.some(project => project.tasks.some(task => task.active_request_id === event.request_id)))) refreshTasks();
      const handler = event.request_id ? handlers.current.get(event.request_id) : undefined;
      if (event.request_id) {handlers.current.delete(event.request_id); errorHandlers.current.delete(event.request_id);}
      handler?.(asRecord(payload.result));
      if (isActiveForegroundRequest(event.request_id, activeRequestRef.current)) {
        setActiveRequestId(null); setStoppingRequestId(null); setStreaming('');
        const taskId = event.task_id ?? taskRef.current?.task_id;
        if (taskId) openTask(taskId);
      }
      return;
    }
    if (event.type === 'request.failed' || event.type === 'request.cancelled' || event.type === 'system.error') {
      if (isActiveForegroundRequest(event.request_id, activeRequestRef.current)
          || (event.request_id && projectsRef.current.some(project => project.tasks.some(task => task.active_request_id === event.request_id)))) refreshTasks();
      const error = asRecord(payload.error);
      const recoveryState = asRecord(error.details).recovery_state;
      const message = recoveryState === 'awaiting_user_retry'
        ? text('Research paused after model retries. Progress is saved; send “continue” to resume.', '模型重试后仍未恢复，研究已暂停，进度已保存。发送“继续”可恢复。')
        : recoveryState === 'configuration_required'
          ? text('Model API configuration needs attention. Check the API key, permissions and account balance before continuing.', '模型 API 配置需要处理，请检查密钥、权限和账户余额后继续。')
          : typeof error.message === 'string' ? error.message : typeof payload.reason === 'string' ? payload.reason : 'Request did not complete.';
      const errorHandler = event.request_id ? errorHandlers.current.get(event.request_id) : undefined;
      if (event.request_id) {handlers.current.delete(event.request_id); errorHandlers.current.delete(event.request_id);}
      if (errorHandler) errorHandler(message, error);
      else setInlineStatus(message);
      if (isActiveForegroundRequest(event.request_id, activeRequestRef.current)) {
        setActiveRequestId(null); setStoppingRequestId(null); setStreaming('');
        setPendingInteraction(null); setInteractionAnswer('');
        const taskId = event.task_id ?? taskRef.current?.task_id;
        if (taskId) openTask(taskId);
      }
      setTaskLoading(false);
      return;
    }
    if (event.type === 'request.accepted' && payload.request_type === 'session.open' && event.request_id) {
      requestClock.accepted(event.request_id, event.timestamp);
      return;
    }
    if (event.type === 'request.accepted' && payload.request_type === 'session.submit' && event.request_id) {
      // A late acknowledgement from a background task must not own this timer.
      if (event.task_id && event.task_id !== selectedTaskIdRef.current) {refreshTasks(); return;}
      activeRequestRef.current = event.request_id;
      setActiveRequestId(event.request_id); refreshTasks(); return;
    }
    if (event.type === 'workspace.snapshot') {
      const next = payload as unknown as Workspace;
      workspaceRef.current = next;
      setWorkspace(next);
      refreshTasks();
      return;
    }
    if (event.type === 'workspace.changed' && typeof payload.workspace_revision === 'number') {
      const current = workspaceRef.current;
      if (current) {
        const next = {...current, revision: payload.workspace_revision as number};
        workspaceRef.current = next;
        setWorkspace(next);
      }
    }
    if ((event.type === 'artifact.created' || event.type === 'artifact.version.created') && payload.artifact) {
      const artifact = payload.artifact as ArtifactSummary;
      setWorkspace((current) => current ? {...current, artifacts: [artifact, ...current.artifacts.filter((item) => item.ref.artifact_id !== artifact.ref.artifact_id)]} : current);
    }
    if (event.type === 'task.snapshot') {
      const task = {...payload.task as ResearchTask, workflow: (payload.workflow as ResearchTask['workflow']) ?? null};
      if (!shouldApplyTaskSnapshot(selectedTaskIdRef.current, task.task_id)) return;
      const workflowIsTerminal = Boolean(task.workflow && TERMINAL_WORKFLOW_STATES.has(task.workflow.state));
      const snapshotRequestId = workflowIsTerminal ? null : task.active_request_id ?? null;
      activeRequestRef.current = snapshotRequestId;
      taskRef.current = task;
      setTaskLoading(false); setActiveTask(task); setTranscript(Array.isArray(payload.transcript) ? payload.transcript as TranscriptItem[] : []);
      setOutputs(Array.isArray(payload.outputs) ? payload.outputs as TaskOutput[] : []);
      setManifests(Array.isArray(payload.delivery_manifests) ? payload.delivery_manifests as DeliveryManifest[] : []);
      setTaskResults([]);
      const snapshotTeam = payload.team_snapshot
        ? {...payload.team_snapshot as TeamSnapshot, request_id: (payload.team_snapshot as TeamSnapshot).request_id ?? snapshotRequestId ?? task.workflow?.request_id}
        : null;
      const historicalTeams = Array.isArray(payload.team_snapshots)
        ? payload.team_snapshots as TeamSnapshot[]
        : [];
      const teamsByRequest = Object.fromEntries(
        [...historicalTeams, ...(snapshotTeam ? [snapshotTeam] : [])]
          .flatMap((item) => item.request_id ? [[item.request_id, item] as const] : []),
      );
      setTeam(snapshotTeam);
      setTeamSnapshots(teamsByRequest);
      setPendingInteraction(Array.isArray(payload.interactions) ? payload.interactions.map(pendingInteractionFromPayload).find(Boolean) as PendingInteraction | undefined ?? null : null);
      setActiveRequestId(snapshotRequestId);
      if (workflowIsTerminal) setStreaming('');
      loadTaskResults(task.task_id);
      setTasks((current) => {
        const next = upsertTaskPreservingOrder(current, task).filter((item) => item.status !== 'archived');
        const path = workspacePathRef.current;
        if (path) setProjects((catalog) => rememberProject(catalog, path, next));
        return next;
      });
      if (pendingTaskDelete.current === task.task_id) {
        pendingTaskDelete.current = null;
        taskRequest('task.delete', {task_id: task.task_id}, task, () => {
          setActiveTask(null);
          resetTaskPresentation();
          refreshTasks();
        }, true);
      }
      return;
    }
    const visible = !event.task_id || event.task_id === taskRef.current?.task_id;
    if (!visible) {if (event.type === 'request.completed' || event.type === 'request.failed') refreshTasks(); return;}
    if (event.type === 'tool.call.started' || event.type === 'tool.call.completed') {
      setRequestActivity(current => updateRequestActivity(current, event, activeRequestRef.current, text));
    }
    if (event.type === 'tool.call.completed' && RESULT_TOOLS.has(String(payload.tool_name)) && taskRef.current) {
      loadTaskResults(taskRef.current.task_id);  // a figure saved by a script announces nothing itself
    }
    const resultsTaskId = changedResultsTaskId(selectedTaskIdRef.current, event);
    if (resultsTaskId) {
      loadTaskResults(resultsTaskId);
      return;
    }
    if (event.type === 'team.snapshot') {
      const snapshotTeam = {...payload as unknown as TeamSnapshot, request_id: event.request_id ?? (payload.request_id as string | undefined)};
      setTeam(snapshotTeam);
      if (snapshotTeam.request_id) {
        setTeamSnapshots((current) => ({...current, [snapshotTeam.request_id!]: snapshotTeam}));
      }
      const returned = (snapshotTeam.todos ?? []).filter((todo) => todo.state === 'result_returned').length;
      if (returned !== returnedReports.current && taskRef.current) {
        returnedReports.current = returned;
        loadTaskResults(taskRef.current.task_id);  // an Expert that returned may have left figures
      }
    }
    if (event.type === 'transcript.item.appended') setTranscript((current) => reconcile(current, {...payload as unknown as TranscriptItem, created_at: typeof payload.created_at === 'string' ? payload.created_at : event.timestamp, request_id: typeof payload.request_id === 'string' ? payload.request_id : event.request_id ?? null}));
    if (event.type === 'assistant.delta' && event.request_id === activeRequestRef.current && typeof payload.text === 'string') setStreaming((current) => (current + payload.text).slice(-32_000));
    if (event.type === 'assistant.turn.completed' && event.request_id === activeRequestRef.current) setStreaming('');
    if (event.type === 'interaction.requested') {const interaction = pendingInteractionFromPayload(payload); if (interaction) setPendingInteraction(interaction);}
  }, [connectReady, loadTaskResults, openTask, refreshTasks, resetTaskPresentation, taskRequest, text]);

  useEffect(() => window.oceanDesktop.onBackendFrame(handleFrame), [handleFrame]);
  useEffect(() => {
    void window.oceanDesktop.getModelProviderStatus().then(setModelProvider).catch(() => setModelProvider(null));
    void window.oceanDesktop.getUpdateStatus().then(setUpdate).catch(() => undefined);
    void window.oceanDesktop.getBackendStatus().then((status) => {
      if (!status.running || !status.workspacePath) return;
      workspacePathRef.current = status.workspacePath;
      setWorkspacePath(status.workspacePath);
      const ready = status.readyEvent as OceanEvent | null;
      if (ready?.type === 'system.ready') connectReady(ready.payload ?? {}, status.workspacePath);
    }).catch(() => undefined);
  }, [connectReady]);
  useEffect(() => {
    if (!workspacePath || context) return;
    void send({protocol_version: 2, request_id: requestId('handshake'), type: 'system.handshake', payload: {client_kind: 'desktop', client_version: '0.1.0', supported_protocol_versions: [2]}});
  }, [context, send, workspacePath]);

  const activateProject = async (path: string, restoreTaskId: string | null = null) => {
    const optimisticTask = restoreTaskId
      ? projectsRef.current.find((entry) => entry.path === path)?.tasks.find((task) => task.task_id === restoreTaskId)
      : undefined;
    if (path === workspacePathRef.current) {
      if (restoreTaskId && contextRef.current) openTask(restoreTaskId, optimisticTask);
      else if (restoreTaskId) {
        pendingTaskRestore.current = restoreTaskId;
        selectedTaskIdRef.current = restoreTaskId;
        taskRef.current = optimisticTask ?? null;
        setActiveTask(optimisticTask ?? null);
        setTaskLoading(true);
      } else {
        selectedTaskIdRef.current = null;
        taskRef.current = null;
        setActiveTask(null);
        resetTaskPresentation();
      }
      return;
    }
    const activationGeneration = projectActivationGeneration.current + 1;
    projectActivationGeneration.current = activationGeneration;
    pendingTaskRestore.current = restoreTaskId;
    resetTaskPresentation();
    taskResultDataCache.current.clear();
    handlers.current.clear();
    errorHandlers.current.clear();
    pendingTaskCreate.current = null;
    workspacePathRef.current = null;
    workspaceRef.current = null;
    selectedTaskIdRef.current = restoreTaskId;
    taskRef.current = optimisticTask ?? null;
    setProjects((current) => rememberProject(current, path));
    setWorkspacePath(null); setWorkspace(null); setTasks([]); setActiveTask(optimisticTask ?? null); setTaskLoading(Boolean(restoreTaskId)); contextRef.current = null; setContext(null);
    try {
      await window.oceanDesktop.startBackend({workspacePath: path});
    } catch (error) {
      if (projectActivationGeneration.current === activationGeneration) {
        setTaskLoading(false);
        setInlineStatus(error instanceof Error ? error.message : text('Could not start the project backend.', '无法启动项目后端。'));
      }
      return;
    }
    if (projectActivationGeneration.current !== activationGeneration) return;
    workspacePathRef.current = path;
    setWorkspacePath(path);
  };
  const chooseProject = async () => {
    const selected = await window.oceanDesktop.chooseWorkspace();
    if (!selected) return;
    await activateProject(selected);
  };
  const startNewResearch = (projectPath: string) => {
    setNewTaskTitle('');
    void activateProject(projectPath);
  };
  const dispatchTaskCreate = useCallback((pending: PendingTaskCreate): boolean => {
    if (!isTaskCreationReady(
      pending.projectPath,
      workspacePathRef.current,
      Boolean(contextRef.current),
      Boolean(workspaceRef.current),
    )) return false;
    const id = request(
      'task.create',
      {title: pending.title},
      (result) => {
        const task = result.task as ResearchTask | undefined;
        if (!task?.task_id) {
          setNewTaskTitle(pending.title);
          setInlineStatus(text('The backend did not return the created task.', '后端没有返回已创建的任务。'));
          return;
        }
        setTasks((current) => {
          const next = upsertTaskPreservingOrder(current, task);
          setProjects((catalog) => rememberProject(catalog, pending.projectPath, next));
          return next;
        });
        if (pending.sources.length) queuedSources.current = {taskId: task.task_id, items: [...pending.sources]};
        openTask(task.task_id, task);
      },
      false,
      false,
      (message) => {
        if (workspacePathRef.current === pending.projectPath) setNewTaskTitle(pending.title);
        setInlineStatus(message);
      },
    );
    return Boolean(id);
  }, [openTask, request, text]);
  const createTask = () => {
    const title = newTaskTitle.trim();
    const projectPath = workspacePathRef.current;
    if (!title || !projectPath) return;
    const pending = {projectPath, title, sources: welcomeSources.map((source) => source.selection)};
    setWelcomeSources([]);
    if (!dispatchTaskCreate(pending)) {
      // system.ready arrives before workspace.open completes. Keep the user's
      // title and submit once the workspace is actually ready for task writes.
      pendingTaskCreate.current = pending;
      return;
    }
    pendingTaskCreate.current = null;
    setNewTaskTitle('');
  };
  useEffect(() => {
    const pending = pendingTaskCreate.current;
    if (
      !context
      || !workspace
      || !pending
      || pending.projectPath !== workspacePath
      || !dispatchTaskCreate(pending)
    ) return;
    pendingTaskCreate.current = null;
    setNewTaskTitle((current) => current.trim() === pending.title ? '' : current);
  }, [context, dispatchTaskCreate, workspace, workspacePath]);
  const dispatchResearchRequest = (userText: string, task: ResearchTask) => {
    const activePaperMode = readPaperAcquisitionMode(window.localStorage, paperAcquisitionStorageKey(workspacePathRef.current, task.task_id));
    const id = requestId('session_submit');
    activeRequestRef.current = id;
    setTranscript((current) => [...current, optimisticUser(id, userText)]); setPrompt(''); setStreaming(''); setTeam(null); setActiveRequestId(id); setInlineStatus(null);
    void send({protocol_version: 2, request_id: id, type: 'session.submit', payload: {text: userText, context_refs: [], literature_acquisition_mode: activePaperMode, workflow_mode: 'auto', max_parallel_experts: readParallelExperts(window.localStorage)}, context: {...contextRef.current!, task_id: task.task_id}, expected_workspace_revision: workspaceRef.current?.revision ?? 0, expected_task_revision: task.task_revision}).then((sent) => {
      if (sent || taskRef.current?.task_id !== task.task_id || activeRequestRef.current !== id) return;
      activeRequestRef.current = null;
      setActiveRequestId(null);
      setTranscript((current) => current.filter((item) => item.item_id !== `optimistic_${id}`));
      setPrompt((current) => [userText, current].filter(Boolean).join('\n'));
    });
  };
  const toggleVoiceInput = () => {
    if (listening) {
      speechRecognitionRef.current?.stop();
      return;
    }
    const Recognition = speechRecognitionConstructor();
    if (!Recognition) {
      setVoiceNotice(text('Voice input is not supported in this desktop runtime.', '当前桌面运行环境不支持语音输入。'));
      return;
    }
    const recognition = new Recognition();
    const base = prompt.trimEnd();
    const prefix = base ? `${base} ` : '';
    recognition.continuous = true;
    recognition.interimResults = true;
    recognition.lang = navigator.language || 'en-US';
    recognition.onresult = (event) => {
      let finalText = '';
      let interimText = '';
      for (let index = 0; index < event.results.length; index += 1) {
        const result = event.results[index];
        const transcriptText = result?.[0]?.transcript ?? '';
        if (result?.isFinal) finalText += transcriptText;
        else interimText += transcriptText;
      }
      setPrompt(`${prefix}${finalText}${interimText}`.trimStart());
    };
    recognition.onerror = (event) => {
      setListening(false);
      speechRecognitionRef.current = null;
      const denied = event.error === 'not-allowed' || event.error === 'service-not-allowed';
      setVoiceNotice(denied
        ? text('Microphone access is required for voice input.', '语音输入需要麦克风权限。')
        : text('Voice input stopped. Try again.', '语音输入已停止，请重试。'));
    };
    recognition.onend = () => {
      setListening(false);
      speechRecognitionRef.current = null;
    };
    try {
      setVoiceNotice(null);
      speechRecognitionRef.current = recognition;
      recognition.start();
      setListening(true);
    } catch {
      speechRecognitionRef.current = null;
      setListening(false);
      setVoiceNotice(text('Voice input could not start.', '无法启动语音输入。'));
    }
  };
  const updateWorkspaceRevision = (revision: number) => {
    const current = workspaceRef.current;
    if (!current) return;
    const next = {...current, revision};
    workspaceRef.current = next;
    setWorkspace(next);
  };
  const importSource = (
    selected: SourceSelection,
    options: {afterImport?: () => void; reopenTask?: boolean} = {},
    retry = false,
  ) => {
    const selectedPath = selected.relativePath ?? selected.localPath; if (!selectedPath) return;
    const title = sourceTitleFromPath(selectedPath);
    setSourceImporting(true);
    const done = () => {
      setSourceImporting(false);
      refreshTasks();
      if (options.reopenTask !== false && taskRef.current) openTask(taskRef.current.task_id);
      options.afterImport?.();
    };
    const failed: RequestErrorHandler = (message, error) => {
      const revision = revisionFromRequestFailure(error);
      if (!retry && revision !== null) {
        updateWorkspaceRevision(revision);
        importSource(selected, options, true);
        return;
      }
      setSourceImporting(false);
      setInlineStatus(message);
    };
    const id = request(
      'source.import',
      {relative_path: selected.relativePath, local_path: selected.localPath, title},
      done,
      true,
      true,
      failed,
    );
    if (!id) failed(text('Backend is not connected.', '后端未连接。'), {});
  };
  useEffect(() => {
    const queue = queuedSources.current;
    if (!queue || sourceImporting || taskLoading || activeTask?.task_id !== queue.taskId) return;
    const next = queue.items.shift();
    if (!queue.items.length) queuedSources.current = null;
    if (next) importSource(next);
  });
  const clearPendingImage = () => setPendingImage((current) => {
    if (current) URL.revokeObjectURL(current.previewUrl);
    return null;
  });
  const submit = () => {
    const enteredText = prompt.trim(); const task = taskRef.current;
    if (activeRequestRef.current || activeRequestId || (!enteredText && !pendingImage) || !task || task.status === 'archived' || task.active_request_id || sourceImporting) return;
    const userText = enteredText || text('Analyze the attached image.', '请分析所附图片。');
    const paperCommand = parsePaperAcquisitionCommand(userText);
    if (paperCommand && !pendingImage) {
      if (paperCommand.kind === 'set') {
        const key = paperAcquisitionStorageKey(workspacePathRef.current, task.task_id);
        if (key) window.localStorage.setItem(key, paperCommand.mode);
        setPaperAcquisitionMode(paperCommand.mode);
        setInlineStatus(null);
      } else if (paperCommand.kind === 'show') {
        setPaperAcquisitionMode(readPaperAcquisitionMode(window.localStorage, paperAcquisitionStorageKey(workspacePathRef.current, task.task_id)));
        setInlineStatus(null);
      } else {
        setInlineStatus(text('Use /papers ask, /papers auto, or /papers search-only.', '请输入 /papers ask、/papers auto 或 /papers search-only。'));
      }
      setPrompt('');
      return;
    }
    if (!isModelProviderReady(modelProvider)) {setSettingsOpen(true); return;}
    if (listening) speechRecognitionRef.current?.stop();
    if (!pendingImage) {
      dispatchResearchRequest(userText, task);
      return;
    }
    const attachment = pendingImage;
    setSourceImporting(true);
    if (!window.oceanDesktop.stageImageAttachment) {setSourceImporting(false); return;}
    void window.oceanDesktop.stageImageAttachment({
      fileName: attachment.fileName,
      mimeType: attachment.mimeType,
      bytes: attachment.bytes,
    }).then((selected) => {
      importSource(selected, {
        reopenTask: false,
        afterImport: () => {
          if (taskRef.current?.task_id !== task.task_id) return;
          clearPendingImage();
          dispatchResearchRequest(userText, task);
        },
      });
    }).catch((error) => {
      setSourceImporting(false);
      setInlineStatus(error instanceof Error ? error.message : text('Could not add the pasted image.', '无法添加粘贴的图片。'));
    });
  };
  const setPaperModeFromMenu = (mode: PaperAcquisitionMode) => {
    const task = taskRef.current;
    if (!task) return;
    const key = paperAcquisitionStorageKey(workspacePathRef.current, task.task_id);
    if (key) window.localStorage.setItem(key, mode);
    setPaperAcquisitionMode(mode);
    setPrompt('');
    setInlineStatus(null);
  };
  const cancel = () => {
    if (!activeRequestId || stoppingRequestId === activeRequestId) return;
    const targetRequestId = activeRequestId;
    setStoppingRequestId(targetRequestId);
    const cancelRequestId = request(
      'request.cancel',
      {target_request_id: targetRequestId, reason: 'Cancelled from desktop'},
      undefined,
      true,
      false,
      (message) => {
        setStoppingRequestId((current) => current === targetRequestId ? null : current);
        setInlineStatus(message);
      },
    );
    if (!cancelRequestId) setStoppingRequestId(null);
  };
  const answer = (fixed?: string) => {
    const value = fixed ?? interactionAnswer.trim(); if (!pendingInteraction || !value) return;
    request('interaction.respond', {interaction_id: pendingInteraction.interactionId, answer: value}, undefined, true); setPendingInteraction(null); setInteractionAnswer('');
  };
  const chooseSource = async (kind?: WorkspaceSourceKind, beforeTask = false) => {
    try {
      const selected = await window.oceanDesktop.chooseWorkspaceSource(modelProvider?.expert.imageInputs === true, kind); if (!selected) return;
      if (beforeTask) {
        const selectedPath = selected.relativePath ?? selected.localPath;
        if (selectedPath) setWelcomeSources((current) => [...current, {selection: selected, name: sourceTitleFromPath(selectedPath)}]);
        return;
      }
      importSource(selected);
    } catch (error) {
      const message = error instanceof Error ? error.message : text('Could not add the selected source.', '无法添加所选来源。');
      if (message === 'The configured analysis model cannot read images.') {
        setAttachmentNotice(text('Images are unavailable for this model.', '当前模型不支持图片。'));
      } else {
        setInlineStatus(message);
      }
    }
  };
  const pasteIntoPrompt = (event: React.ClipboardEvent<HTMLTextAreaElement>) => {
    const image = Array.from(event.clipboardData.items).find((item) => item.type.startsWith('image/'));
    if (!image) return;
    if (!window.oceanDesktop.stageImageAttachment) {
      if (!event.clipboardData.getData('text/plain')) {
        event.preventDefault();
        setAttachmentNotice(text('Image paste is only supported on desktop.', '仅桌面端支持粘贴图片。'));
      }
      return;
    }
    event.preventDefault();
    if (!modelProvider?.expert.imageInputs) {
      setAttachmentNotice(text('Images are unavailable for this model.', '当前模型不支持图片。'));
      return;
    }
    const file = image.getAsFile();
    if (!file) {
      setAttachmentNotice(text('The pasted image could not be read.', '无法读取粘贴的图片。'));
      return;
    }
    if (!['image/png', 'image/jpeg', 'image/webp', 'image/gif'].includes(file.type) || file.size === 0 || file.size > 16 * 1024 * 1024) {
      setAttachmentNotice(text('Use a PNG, JPEG, WebP, or GIF image under 16 MB.', '请使用小于 16 MB 的 PNG、JPEG、WebP 或 GIF 图片。'));
      return;
    }
    void file.arrayBuffer()
      .then((buffer) => {
        const next = {
          fileName: file.name || 'pasted-image',
          mimeType: file.type,
          bytes: new Uint8Array(buffer),
          previewUrl: URL.createObjectURL(file),
        };
        setPendingImage((current) => {
          if (current) URL.revokeObjectURL(current.previewUrl);
          return next;
        });
        setAttachmentNotice(null);
      })
      .catch(() => setAttachmentNotice(text('The pasted image could not be read.', '无法读取粘贴的图片。')));
  };
  const grant = (artifact: ArtifactVersion, fileName: string, purpose: string): Promise<string> => new Promise((resolve, reject) => {
    const id = request('artifact.resource.grant', {artifact_ref: artifact.ref, file_name: fileName, purpose}, (result) => {
      const token = typeof result.resource_token === 'string' ? result.resource_token : null;
      if (token) resolve(`ocean-artifact://resource/${token}`);
      else reject(new Error('Resource grant was unavailable.'));
    });
    if (!id) reject(new Error('Backend is not connected.'));
  });
  const grantTaskResult = (result: TaskResultRecord, file: TaskResultFile, purpose: TaskResultGrantPurpose): Promise<string> => new Promise((resolve, reject) => {
    const id = request('task_result.resource.grant', {result_ref: result.result_ref, file_name: file.path, purpose}, (value) => {
      const token = typeof value.resource_token === 'string' ? value.resource_token : null;
      if (token) resolve(`ocean-artifact://resource/${token}`);
      else reject(new Error('Task result resource grant was unavailable.'));
    }, true);
    if (!id) reject(new Error('Backend is not connected.'));
  });
  const openTaskResultFile = (result: TaskResultRecord, file: TaskResultFile) => {
    void grantTaskResult(result, file, 'result_file').then((url) => {
      return window.oceanDesktop.openArtifactResource(url);
    }).then((opened) => {
      if (opened.revealed) setInlineStatus('No notebook application is registered, so OceanX revealed the saved file instead.');
    }).catch((error) => {
      setInlineStatus(error instanceof Error ? error.message : 'Supplementary material is unavailable.');
    });
  };
  const openReportResource = (resource: {url: string}) => {
    void window.oceanDesktop.openArtifactResource(resource.url).then((opened) => {
      if (opened.revealed) setInlineStatus('No application is registered for this file, so OceanX revealed it instead.');
    }).catch((error) => {
      setInlineStatus(error instanceof Error ? error.message : 'Report resource is unavailable.');
    });
  };
  const openExpertReport = (path: string, title: string) => {
    if (!activeTask) return;
    const taskId = activeTask.task_id;
    openResultKey.current = path;
    setResultSurface({kind: 'report', document: {key: path, title, content: {}}});
    setReportMarkdown(''); setReportResources([]); setResultError(null); setResultLoading(true);
    const readPage = (offset: number, accumulated: string) => {
      const id = request('task.report.read', {task_id: taskId, report_path: path, offset}, (page) => {
        if (openResultKey.current !== path) return;
        if (typeof page.text !== 'string') {
          setResultError('Report is temporarily unreadable.'); setResultLoading(false); return;
        }
        const markdown = accumulated + page.text;
        if (typeof page.next_offset === 'number' && page.next_offset > offset) readPage(page.next_offset, markdown);
        else {setReportMarkdown(markdown); setResultLoading(false);}
      }, true, false, () => {
        if (openResultKey.current === path) {setResultError('Report is temporarily unreadable.'); setResultLoading(false);}
      });
      if (!id) {setResultError('Backend is not connected.'); setResultLoading(false);}
    };
    readPage(0, '');
  };
  // A saved image opens as the figure itself; its file is also what Download returns. A PDF figure is
  // shown through a picture the backend draws from its first page, and Download returns the PDF.
  const openStaticFigure = (result: TaskResultRecord) => {
    const resultKey = taskResultRefKey(result.result_ref);
    const file = result.files[0];
    const preview = staticFigureImage(result);
    openResultKey.current = resultKey;
    setResultSurface({kind: 'interactive_view', document: directResultDocument(result)});
    setResultLoading(Boolean(file)); setResultError(file ? null : 'Figure file is missing.');
    setResultData(null); setResultPreviewUrl(null); setResultFileUrl(null); setResultPdfUrl(null); setReportMarkdown(''); setReportResources([]);
    if (!file) return;
    void Promise.all([
      grantTaskResult(result, file, 'result_file'),
      preview && preview !== file ? grantTaskResult(result, preview, 'result_file') : Promise.resolve(null),
    ]).then(([url, previewUrl]) => {
      if (openResultKey.current !== resultKey) return;
      setResultFileUrl(url);
      setResultPreviewUrl(preview === file ? url : previewUrl);
      if (file.mime_type === 'application/pdf') setResultPdfUrl(url);
      setResultLoading(false);
    }).catch(() => {
      if (openResultKey.current === resultKey) {setResultError('Figure is unavailable.'); setResultLoading(false);}
    });
  };
  // A small preview of each figure result, for the rows in the conversation.
  useEffect(() => {
    for (const result of taskResults) {
      const key = taskResultRefKey(result.result_ref);
      const preview = declaredResultFile(result, 'preview_file', (file) => file.mime_type.startsWith('image/'));
      // A figure without an image to show (a PDF whose first page could not be drawn) gets no thumbnail.
      if (!preview?.mime_type.startsWith('image/') || thumbnailRequests.current.has(key)) continue;
      thumbnailRequests.current.add(key);
      void grantTaskResult(result, preview, result.kind === 'interactive_view' ? 'interactive_view_preview' : 'result_file')
        .then((url) => setThumbnails((current) => ({...current, [key]: url})))
        .catch(() => undefined);
    }
  });
  // The code every agent ran for one request opens as a notebook; its file is what Download returns.
  const openAnalysisNotebook = (result: TaskResultRecord) => {
    const resultKey = taskResultRefKey(result.result_ref);
    const file = result.files.find((item) => item.path.endsWith('.ipynb'));
    openResultKey.current = resultKey;
    setResultSurface({kind: 'notebook', document: directResultDocument(result)});
    setResultLoading(Boolean(file)); setResultError(file ? null : 'Notebook file is missing.');
    setNotebookCells([]); setResultData(null); setResultPreviewUrl(null); setResultFileUrl(null); setResultPdfUrl(null); setReportMarkdown(''); setReportResources([]);
    if (!file) return;
    void grantTaskResult(result, file, 'result_file').then((url) => {
      if (openResultKey.current !== resultKey) return;
      setResultFileUrl(url);
      return fetch(url).then((response) => response.json()).then((notebook: {cells?: NotebookCell[]}) => {
        if (openResultKey.current !== resultKey) return;
        setNotebookCells(Array.isArray(notebook.cells) ? notebook.cells : []);
        setResultLoading(false);
      });
    }).catch(() => {
      if (openResultKey.current === resultKey) {setResultError('Notebook is unavailable.'); setResultLoading(false);}
    });
  };
  const openDataResult = (result: TaskResultRecord) => {
    const key = taskResultRefKey(result.result_ref);
    const file = declaredResultFile(result, 'data_file', () => true);
    openResultKey.current = key;
    setResultSurface({kind: 'data', document: directResultDocument(result)});
    setResultFileUrl(null); setResultLoading(Boolean(file && !isNetCDFFile(file)));
    setResultError(file ? null : text('Data file is missing.', '数据文件不存在。'));
    if (file && isNetCDFFile(file)) return;
    if (!file) return;
    void grantTaskResult(result, file, 'result_file').then((url) => {
      if (openResultKey.current !== key) return;
      setResultFileUrl(url); setResultLoading(false);
    }).catch(() => {
      if (openResultKey.current === key) {
        setResultError(text('Data file is unavailable.', '数据文件无法打开。')); setResultLoading(false);
      }
    });
  };
  const openTaskResult = (result: TaskResultRecord, featureId?: string) => {
    setResultFeatureId(featureId);
    if (isStaticFigure(result)) {openStaticFigure(result); return;}
    if (isAnalysisNotebook(result)) {openAnalysisNotebook(result); return;}
    if (isDataResult(result)) {openDataResult(result); return;}
    if (result.kind !== 'interactive_view' && result.kind !== 'report') return;
    const kind = result.kind;
    const resultKey = taskResultRefKey(result.result_ref);
    openResultKey.current = resultKey;
    setResultSurface({kind, document: directResultDocument(result)});
    setResultLoading(true); setResultError(null); setResultData(null); setResultPreviewUrl(null); setResultFileUrl(null); setResultPdfUrl(null); setReportMarkdown(''); setReportResources([]);
    if (kind === 'interactive_view') {
      const dataFile = declaredResultFile(result, 'data_file', (file) => file.mime_type === 'application/json' || file.path.endsWith('.nc'));
      const datasetFile = declaredResultFile(result, 'dataset_file', (file) => file.path.endsWith('.nc'));
      const previewFile = declaredResultFile(result, 'preview_file', (file) => file.mime_type.startsWith('image/'));
      if (!dataFile) {setResultLoading(false); setResultError('Interactive data file is missing.'); return;}
      const downloadFile = datasetFile ?? dataFile;
      if (!isNetCDFFile(downloadFile)) void grantTaskResult(result, downloadFile, 'result_file').then((url) => {
        if (openResultKey.current === resultKey) setResultFileUrl(url);
      }).catch(() => undefined);
      if (previewFile) void grantTaskResult(result, previewFile, 'interactive_view_preview').then((url) => {
        if (openResultKey.current === resultKey) setResultPreviewUrl(url);
      }).catch(() => undefined);
      const pdfFile = declaredResultFile(result, 'pdf_file', (file) => file.mime_type === 'application/pdf');
      if (pdfFile) void grantTaskResult(result, pdfFile, 'result_file').then((url) => {
        if (openResultKey.current === resultKey) setResultPdfUrl(url);
      }).catch(() => undefined);
      // Hydration capability is authoritative.  Older saved results may have
      // been conservatively marked as file-only even though their canonical
      // view.json + data.nc pair is fully renderable by the current backend.
      if (backendCapabilities.current.has('task_result.interactive_view.get')) {
        const cached = taskResultDataCache.current.get(resultKey);
        if (cached) {
          setResultData(cached);
          setResultLoading(false);
          return;
        }
        const id = request('task_result.interactive_view.get', {result_ref: result.result_ref}, (value) => {
          const inline = value.data;
          const token = typeof value.resource_token === 'string' ? value.resource_token : null;
          const load = inline && typeof inline === 'object'
            ? Promise.resolve(inline)
            : token
              ? fetch(`ocean-artifact://resource/${token}`).then((response) => {
                  if (!response.ok) throw new Error(`Result data could not be read (${response.status}).`);
                  return response.json() as Promise<unknown>;
                })
              : Promise.reject(new Error('Interactive result data grant was unavailable.'));
          void load.then((data) => {
            taskResultDataCache.current.set(resultKey, data);
            if (taskResultDataCache.current.size > 24) {
              const oldest = taskResultDataCache.current.keys().next().value as string | undefined;
              if (oldest) taskResultDataCache.current.delete(oldest);
            }
            if (openResultKey.current === resultKey) {setResultData(data); setResultLoading(false);}
          }).catch((error) => {
            if (openResultKey.current === resultKey) {
              // A bad optional interactive representation must not hide a
              // valid saved preview or downloadable result.
              if (!previewFile && !downloadFile) setResultError(error instanceof Error ? error.message : 'Could not load interactive result.');
              setResultLoading(false);
            }
          });
        }, true, false, (message) => {
          if (openResultKey.current === resultKey) {
            if (!previewFile && !downloadFile) setResultError(message);
            setResultLoading(false);
          }
        });
        if (!id && openResultKey.current === resultKey) {
          if (!previewFile && !downloadFile) setResultError('Backend is not connected.');
          setResultLoading(false);
        }
      } else {
        setResultLoading(false);
        if (!previewFile && !downloadFile) setResultError('Restart OceanX to load this interactive result with the matching backend.');
      }
      return;
    }
    const reportFile = declaredResultFile(result, 'markdown_file', (file) => file.mime_type === 'text/markdown');
    if (!reportFile) {setResultLoading(false); setResultError('Report file is missing.'); return;}
    const resources = result.files.filter((file) => file.path !== reportFile.path);
    void grantTaskResult(result, reportFile, 'report_viewer')
      .then((url) => fetch(url).then((response) => {
        if (!response.ok) throw new Error(`Report could not be read (${response.status}).`);
        return response.text();
      }))
      .then((value) => {
        if (openResultKey.current !== resultKey) return;
        setReportMarkdown(value);
        setResultLoading(false);
        return Promise.allSettled(resources.map((file) => grantTaskResult(result, file, 'result_file').then((url) => ({
          name: resultFileName(file.path), label: resultFileName(file.path), url, mimeType: file.mime_type,
        })))).then((settled) => {
          if (openResultKey.current !== resultKey) return;
          setReportResources(settled.flatMap((entry) => entry.status === 'fulfilled' ? [entry.value] : []));
        });
      })
      .catch((error) => {
        if (openResultKey.current === resultKey) {
          setResultError(error instanceof Error ? error.message : 'Could not load report.');
          setResultLoading(false);
        }
      });
  };
  const openResult = (output: TaskOutput) => {
    setResultFeatureId(undefined);
    setResultLoading(true); setResultError(null); setResultData(null); setResultPreviewUrl(null); setResultFileUrl(null); setResultPdfUrl(null); setReportMarkdown(''); setReportResources([]);
    request('artifact.get', {ref: output.artifact.ref}, (result) => {
      const artifact = result.artifact as ArtifactVersion | undefined;
      if (!artifact) {setResultLoading(false); setResultError('Artifact was not found.'); return;}
      const kind = artifact.artifact_type === 'interactive_view' ? 'interactive_view' : 'report'; setResultSurface({kind, document: legacyResultDocument(artifact)});
      const files = artifact.files ?? [];
      if (kind === 'interactive_view') {
        const dataFile = files.find((file) => file.mime_type === 'application/json');
        const previewFile = files.find((file) => file.mime_type === 'image/png');
        if (!dataFile || !artifactFileName(dataFile)) {setResultLoading(false); setResultError('Interactive data file is missing.'); return;}
        Promise.all([
          grant(artifact, artifactFileName(dataFile)!, 'interactive_view_data').then((url) => fetch(url).then((response) => response.json())),
          previewFile && artifactFileName(previewFile) ? grant(artifact, artifactFileName(previewFile)!, 'interactive_view_preview') : Promise.resolve(null),
        ]).then(([data, preview]) => {setResultData(data); setResultPreviewUrl(preview); setResultLoading(false);}).catch((error) => {setResultError(error instanceof Error ? error.message : 'Could not load interactive view.'); setResultLoading(false);});
      } else {
        const reportFile = files.find((file) => file.mime_type === 'text/markdown');
        if (!reportFile || !artifactFileName(reportFile)) {setResultLoading(false); setResultError('Report file is missing.'); return;}
        const reportImages = files.filter((file) => file.mime_type === 'image/png' && artifactFileName(file));
        const resourceSpecs = [
          {name: 'analysis.ipynb', purpose: 'report_notebook', label: text('Analysis notebook', '分析 notebook'), mimeType: 'application/x-ipynb+json'},
          {name: 'analysis.py', purpose: 'report_code', label: text('Python source', 'Python 源代码'), mimeType: 'text/x-python'},
          {name: 'requirements.txt', purpose: 'report_environment', label: text('Environment requirements', '环境依赖'), mimeType: 'text/plain'},
          {name: 'inputs.json', purpose: 'report_inputs', label: text('Immutable inputs', '不可变输入'), mimeType: 'application/json'},
          {name: 'reproducibility.json', purpose: 'report_reproducibility', label: text('Method manifest', '方法清单'), mimeType: 'application/json'},
          ...reportImages.map((file, index) => ({name: artifactFileName(file)!, purpose: 'report_image', label: text(`Figure ${index + 1}`, `图 ${index + 1}`), mimeType: 'image/png'})),
        ];
        Promise.all([
          grant(artifact, artifactFileName(reportFile)!, 'report_viewer').then((url) => fetch(url).then((response) => response.text())),
          Promise.all(resourceSpecs.flatMap((spec) => files.some((file) => artifactFileName(file) === spec.name) ? [grant(artifact, spec.name, spec.purpose).then((url) => ({...spec, url}))] : [])),
        ]).then(([value, resources]) => {setReportMarkdown(value); setReportResources(resources); setResultLoading(false);}).catch((error) => {setResultError(error instanceof Error ? error.message : 'Could not load report.'); setResultLoading(false);});
      }
    });
  };
  openTaskResultRef.current = openTaskResult;
  const closeResult = () => {openResultKey.current = null; setResultSurface(null); setResultLoading(false); setNotebookCells([]); setResultData(null); setResultPreviewUrl(null); setResultFileUrl(null); setResultPdfUrl(null); setReportMarkdown(''); setReportResources([]); setResultError(null);};
  const configureModel = (setup: ModelProviderSetup) => {
    setModelSaving(true);
    setModelError('');
    void window.oceanDesktop.configureModelProvider(setup).then((next) => {
      setModelProvider(next);
      if (next.configured) setSettingsOpen(false);
    }).catch(() => setModelError(text('Could not save model settings. Check the endpoints and API keys.',
      '未能保存模型设置，请检查接口地址和密钥。'))).finally(() => setModelSaving(false));
  };
  const deleteTask = () => {
    if (!deleteCandidate) return;
    const {task, projectPath} = deleteCandidate;
    const currentTask = taskRef.current;
    if (projectPath !== workspacePathRef.current || !contextRef.current || currentTask?.task_id !== task.task_id) {
      pendingTaskDelete.current = task.task_id;
      setDeleteCandidate(null);
      void activateProject(projectPath, task.task_id);
      return;
    }
    taskRequest('task.delete', {task_id: currentTask.task_id}, currentTask, () => {
      setActiveTask(null);
      setDeleteCandidate(null);
      resetTaskPresentation();
      refreshTasks();
    }, true);
  };
  const removeProject = async () => {
    const project = projectRemoveCandidate;
    if (!project) return;
    try {
      await window.oceanDesktop.forgetProject(project.path);
      setProjects((current) => forgetProject(current, project.path));
      if (workspacePathRef.current === project.path) {
        await window.oceanDesktop.stopBackend();
        workspacePathRef.current = null;
        selectedTaskIdRef.current = null;
        taskRef.current = null;
        workspaceRef.current = null;
        contextRef.current = null;
        pendingTaskRestore.current = null;
        pendingTaskCreate.current = null;
        handlers.current.clear();
        errorHandlers.current.clear();
        setWorkspacePath(null);
        setContext(null);
        setWorkspace(null);
        setTasks([]);
        setActiveTask(null);
        setTaskLoading(false);
        setNewTaskTitle('');
        resetTaskPresentation();
        setInlineStatus(null);
      }
      setProjectRemoveCandidate(null);
    } catch (error) {
      setInlineStatus(error instanceof Error ? error.message : text('Could not remove project.', '无法移除项目。'));
    }
  };

  const reportAgentKey = resultSurface?.kind === 'report'
    ? resultSurface.document.key.match(/[\\/]agents[\\/]([^\\/]+)[\\/]report\.md$/)?.[1] ?? null
    : null;
  const reportResultLinks = taskResults
    .filter((result) => result.kind === 'interactive_view')
    .filter((result) => !reportAgentKey || reportAgentKey === 'coordinator' || result.content.agent_key === reportAgentKey)
    .map((result) => ({
    keys: taskResultKeys(result), label: result.title, summary: result.summary, kind: result.kind,
    features: Array.isArray(result.content.features) ? result.content.features as Array<{id: string; label: string}> : [],
    onOpen: (featureId?: string) => openTaskResult(result, featureId),
    }));
  const projectName = projectNameFromPath(workspace?.path ?? workspacePath);
  const activeArchived = activeTask?.status === 'archived';
  const status = context ? activeRequestId
    ? stoppingRequestId === activeRequestId ? text('Stopping', '正在停止') : text('Working', '运行中')
    : text('Ready', '已就绪') : workspacePath ? text('Connecting', '连接中') : text('No project', '未选择项目');

  return <main ref={shellRef} className={`ocean-shell density-${density} theme-${resolvedTheme}${activeTask ? '' : ' welcome-mode'}`}
    style={workbenchWidth ? {'--workbench-width': `${workbenchWidth}px`} as React.CSSProperties : undefined}>
    <ProjectTaskSidebar
      projects={projects}
      activeProjectPath={workspacePath}
      activeTaskId={activeTask?.task_id ?? null}
      onNewTask={startNewResearch}
      onChooseProject={() => void chooseProject()}
      onOpenProject={(path) => void activateProject(path)}
      onRemoveProject={setProjectRemoveCandidate}
      onOpenTask={(path, taskId) => void activateProject(path, taskId)}
      onDeleteTask={(path, taskId) => {
        const project = projects.find((entry) => entry.path === path);
        const task = activeTask?.task_id === taskId && workspacePath === path
          ? activeTask
          : project?.tasks.find((entry) => entry.task_id === taskId);
        if (task) setDeleteCandidate({task, projectPath: path});
      }}
      onOpenSettings={() => setSettingsOpen(true)}
      onOpenLibrary={() => setLibraryOpen(true)}
    />
    <section className="conversation-pane">
      <header className="conversation-toolbar">
        <div className="conversation-title">{activeTask && <strong>{activeTask.title}</strong>}</div>
        <div className="conversation-actions">
          {window.oceanDesktop.zoom && <InterfaceZoom zoom={window.oceanDesktop.zoom} />}
          {activeTask && <button onClick={() => setDeleteCandidate({task: activeTask, projectPath: workspacePath ?? ''})} title={text('Delete task', '删除任务')}><Trash2 size={16} /></button>}
        </div>
      </header>
      <div className={`conversation-scroll${activeTask ? '' : ' welcome-scroll'}`}>{activeTask ? <ConversationTranscript onReviewRequest={libraryRequest}
        advisorModel={modelProvider?.advisor?.configured ? modelProvider.advisor.model : undefined}
        onUseFeedback={(note) => setPrompt((current) => [current, note].filter(Boolean).join('\n\n'))}
        onAdvisorSetup={() => setSettingsOpen(true)} loading={taskLoading} transcript={transcript} streaming={streaming} activeRequestId={activeRequestId} requestActivity={requestActivity} task={activeTask} workspacePath={workspacePath} outputs={outputs} manifests={manifests} taskResults={taskResults} team={team} teamSnapshots={teamSnapshots} pendingInteraction={pendingInteraction} interactionAnswer={interactionAnswer} onInteractionAnswer={setInteractionAnswer} onInteractionSubmit={answer} onOpenResult={openResult} onOpenTaskResult={openTaskResult} onOpenTaskResultFile={openTaskResultFile} onOpenReport={openExpertReport} thumbnails={thumbnails} /> : <OceanXWelcome projectName={projectName} hasProject={Boolean(workspacePath)} title={newTaskTitle} onTitle={setNewTaskTitle} onCreateTask={createTask} onChooseProject={() => void chooseProject()} pendingSources={welcomeSources.map((source) => source.name)} sourceBusy={sourceImporting} onAddSource={(kind) => void chooseSource(kind, true)} onRemoveSource={(index) => setWelcomeSources((current) => current.filter((_, position) => position !== index))} />}</div>
      {activeTask ? <div className="composer-wrap">
        {inlineStatus ? <div className="inline-status"><span>{inlineStatus}</span><button onClick={() => setInlineStatus(null)}><X size={14} /></button></div> : null}
        <div className="composer-stack">
          {pendingInteraction && pendingInteraction.kind !== 'paper_selection' ? <InteractionDrawer interaction={pendingInteraction} answer={interactionAnswer} onAnswer={setInteractionAnswer} onSubmit={answer} /> : <div className="composer">{prompt.trimStart().toLowerCase().startsWith('/papers') ? <div className="composer-command-menu" aria-label={text('Paper search modes', '论文检索模式')}>
            {([
              ['ask_before_download', '/papers ask', text('Ask before download', '下载前询问')],
              ['auto_download_open_access', '/papers auto', text('Auto-download open access', '自动下载开放全文')],
              ['search_only', '/papers search-only', text('Search only', '仅搜索')],
            ] as Array<[PaperAcquisitionMode, string, string]>).map(([mode, command, label]) => <button key={mode} type="button" onClick={() => setPaperModeFromMenu(mode)}><span><code>{command}</code><strong>{label}</strong></span>{paperAcquisitionMode === mode ? <Check size={15} /> : null}</button>)}
          </div> : null}{pendingImage ? <div className="composer-attachment-tray"><div className="composer-image-attachment"><img src={pendingImage.previewUrl} alt={pendingImage.fileName} /><button type="button" onClick={clearPendingImage} disabled={sourceImporting} aria-label={text('Remove image', '移除图片')} title={text('Remove image', '移除图片')}><X size={13} /></button></div></div> : null}<textarea value={prompt} disabled={!activeTask || activeArchived || pendingInteraction?.kind === 'paper_selection'} onChange={(event) => setPrompt(event.target.value)} onPaste={pasteIntoPrompt} onKeyDown={(event) => {if (event.key === 'Enter' && !event.shiftKey && !event.nativeEvent.isComposing) {event.preventDefault(); submit();}}} placeholder={pendingInteraction?.kind === 'paper_selection' ? text('Choose papers above to continue', '请在上方选择论文后继续') : activeTask ? text('Ask about this research task', '询问这个研究任务') : text('Select a research task', '选择研究任务')} />
            <div className="composer-actions">
              <div className="attachment-anchor">
                {attachmentNotice ? <div className="attachment-notice" role="status"><ImageOff size={14} /><span>{attachmentNotice}</span><button type="button" onClick={() => setAttachmentNotice(null)} aria-label={text('Dismiss', '关闭')}><X size={12} /></button></div> : null}
                <SourceMenu disabled={!activeTask || pendingInteraction?.kind === 'paper_selection'} busy={sourceImporting} onChoose={(kind) => void chooseSource(kind)} />
              </div>
              <div className="composer-actions-spacer" />
              <div className="voice-anchor">
                {voiceNotice ? <div className="voice-notice" role="status"><span>{voiceNotice}</span><button type="button" onClick={() => setVoiceNotice(null)} aria-label={text('Dismiss', '关闭')}><X size={12} /></button></div> : null}
                <button
                  type="button"
                  className={`voice-button${listening ? ' listening' : ''}`}
                  onClick={toggleVoiceInput}
                  disabled={!activeTask || activeArchived || Boolean(activeRequestId) || sourceImporting || pendingInteraction?.kind === 'paper_selection'}
                  aria-pressed={listening}
                  aria-label={listening ? text('Stop voice input', '停止语音输入') : text('Start voice input', '开始语音输入')}
                  title={listening ? text('Stop voice input', '停止语音输入') : text('Voice input', '语音输入')}
                ><Mic size={17} /></button>
              </div>
              {activeRequestId ? <button className="send-button stop" onClick={cancel} disabled={stoppingRequestId === activeRequestId} aria-label={stoppingRequestId === activeRequestId ? text('Stopping task', '正在停止任务') : text('Stop task', '停止任务')} title={stoppingRequestId === activeRequestId ? text('Stopping…', '正在停止…') : text('Stop task', '停止任务')}>{stoppingRequestId === activeRequestId ? <LoaderCircle className="spin" size={17} /> : <Square size={15} />}</button> : <button className="send-button" onClick={submit} disabled={(!prompt.trim() && !pendingImage) || !activeTask || activeArchived || sourceImporting} aria-label={text('Send', '发送')} title={text('Send', '发送')}><ArrowUp size={17} /></button>}
            </div>
          </div>}
        </div>
      </div> : null}
    </section>
    {activeTask ? <div
      className="workbench-resizer"
      role="separator"
      aria-orientation="vertical"
      aria-label={text('Resize the map panel', '调整地图面板宽度')}
      tabIndex={0}
      onPointerDown={(event) => {
        event.preventDefault();
        event.currentTarget.setPointerCapture(event.pointerId);
      }}
      onPointerMove={(event) => {if (event.currentTarget.hasPointerCapture(event.pointerId)) resizeWorkbench(event.clientX, false);}}
      onPointerUp={(event) => {
        if (!event.currentTarget.hasPointerCapture(event.pointerId)) return;
        event.currentTarget.releasePointerCapture(event.pointerId);
        resizeWorkbench(event.clientX, true);
      }}
      onKeyDown={(event) => {
        if (event.key !== 'ArrowLeft' && event.key !== 'ArrowRight') return;
        event.preventDefault();
        const handle = event.currentTarget.getBoundingClientRect();
        resizeWorkbench(handle.left + handle.width / 2 + (event.key === 'ArrowLeft' ? -24 : 24), true);
      }}
    /> : null}
    {resultSurface?.kind === 'data' ? <DataWorkbench document={resultSurface.document} loading={resultLoading} error={resultError} downloadUrl={resultFileUrl} onClose={closeResult} />
      : resultSurface?.kind === 'notebook' ? <NotebookWorkbench document={resultSurface.document} loading={resultLoading} error={resultError} cells={notebookCells} downloadUrl={resultFileUrl} onClose={closeResult} />
      : resultSurface?.kind === 'report' ? <ReportWorkbench document={resultSurface.document} loading={resultLoading} markdown={reportMarkdown} resources={reportResources} resultLinks={reportResultLinks} error={resultError} onOpenResource={openReportResource} onClose={closeResult} /> : <ResultWorkbench document={resultSurface?.kind === 'interactive_view' ? resultSurface.document : null} loading={resultLoading} data={resultData} featureId={resultFeatureId} previewUrl={resultPreviewUrl} downloadUrl={resultFileUrl} onOpenPdf={resultPdfUrl ? () => openReportResource({url: resultPdfUrl}) : undefined} error={resultError} onClose={closeResult} dark={resolvedTheme === 'dark'} />}
    <DesktopSettingsDialog open={settingsOpen} status={status} projectName={projectName} runtime={runtime} modelProvider={modelProvider} modelProviderSaving={modelSaving} modelError={modelError} displayDensity={density} onDisplayDensity={setDensity} appearanceTheme={appearanceTheme} onAppearanceTheme={setAppearanceTheme} parallelExperts={parallelExperts} onParallelExperts={setParallelExperts} onConfigureModelProvider={configureModel} update={update} onCheckForUpdate={() => void window.oceanDesktop.checkForUpdate().then(setUpdate)} onInstallUpdate={() => void window.oceanDesktop.installPreparedUpdate().then(setUpdate)} onClose={() => {setModelError(''); setSettingsOpen(false);}} />
    {libraryOpen && <ResearchLibraryDialog activePath={context ? workspacePath : null} projects={projects}
      onClose={() => setLibraryOpen(false)} request={libraryRequest} />}
    <TaskDeleteDialog task={deleteCandidate?.task ?? null} onCancel={() => setDeleteCandidate(null)} onConfirm={deleteTask} />
    <ProjectRemoveDialog project={projectRemoveCandidate} onCancel={() => setProjectRemoveCandidate(null)} onConfirm={() => void removeProject()} />
  </main>;
}
