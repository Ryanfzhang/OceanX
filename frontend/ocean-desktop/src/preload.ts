import {contextBridge, ipcRenderer, webFrame} from 'electron';
import type {BackendFrame, DesktopBackendLaunch, ModelProviderSetup, OceanDesktopBridge, StagedImageAttachment, WorkspaceSourceKind} from './shared/bridge.js';

const bridge: OceanDesktopBridge = {
  zoom: {
    getZoomFactor: () => webFrame.getZoomFactor(),
    setZoomFactor: (factor) => {
      if (Number.isFinite(factor) && factor > 0) webFrame.setZoomFactor(factor);
    },
  },
  chooseWorkspace: () => ipcRenderer.invoke('ocean:choose-workspace'),
  listProjects: () => ipcRenderer.invoke('ocean:list-projects'),
  readLibrary: (projectPath) => ipcRenderer.invoke('ocean:read-library', projectPath),
  forgetProject: (projectPath: string) => ipcRenderer.invoke('ocean:forget-project', projectPath),
  chooseWorkspaceSource: (allowImages: boolean, kind?: WorkspaceSourceKind) => ipcRenderer.invoke('ocean:choose-workspace-source', allowImages, kind),
  stageImageAttachment: (attachment: StagedImageAttachment) => ipcRenderer.invoke('ocean:stage-image-attachment', attachment),
  startBackend: (options: DesktopBackendLaunch) => ipcRenderer.invoke('ocean:start-backend', options),
  stopBackend: () => ipcRenderer.invoke('ocean:stop-backend'),
  getBackendStatus: () => ipcRenderer.invoke('ocean:get-backend-status'),
  getModelProviderStatus: () => ipcRenderer.invoke('ocean:get-model-provider-status'),
  getMapConfig: () => ipcRenderer.invoke('ocean:get-map-config'),
  configureModelProvider: (setup: ModelProviderSetup) => ipcRenderer.invoke('ocean:configure-model-provider', setup),
  sendBackendFrame: (frame) => ipcRenderer.invoke('ocean:send-backend-frame', frame),
  openArtifactResource: (url) => ipcRenderer.invoke('ocean:open-artifact-resource', url),
  revealPortableExport: (exportId) => ipcRenderer.invoke('ocean:reveal-portable-export', exportId),
  getUpdateStatus: () => ipcRenderer.invoke('ocean:get-update-status'),
  checkForUpdate: () => ipcRenderer.invoke('ocean:check-for-update'),
  installPreparedUpdate: () => ipcRenderer.invoke('ocean:install-prepared-update'),
  onBackendFrame: (listener) => {
    const handler = (_event: Electron.IpcRendererEvent, frame: BackendFrame) => listener(frame);
    ipcRenderer.on('ocean:backend-frame', handler);
    return () => ipcRenderer.removeListener('ocean:backend-frame', handler);
  },
};

contextBridge.exposeInMainWorld('oceanDesktop', bridge);
