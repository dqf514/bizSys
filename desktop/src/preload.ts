import { contextBridge, ipcRenderer } from 'electron'

export interface DesktopNotifyPayload {
  title: string
  body?: string
  route?: string
}

export interface DesktopBridge {
  isDesktop: boolean
  getInfo: () => Promise<{ version: string; serverUrl: string; platform: string }>
  showNotification: (payload: DesktopNotifyPayload) => Promise<{ shown: boolean }>
  onNavigate: (callback: (route: string) => void) => () => void
  openServerSetup: () => Promise<void>
}

const bridge: DesktopBridge = {
  isDesktop: true,
  getInfo: () => ipcRenderer.invoke('desktop:get-info'),
  showNotification: (payload) => ipcRenderer.invoke('desktop:notify', payload),
  openServerSetup: async () => {
    await ipcRenderer.invoke('desktop:open-server-setup')
  },
  onNavigate: (callback) => {
    const listener = (_event: Electron.IpcRendererEvent, route: unknown) => {
      if (typeof route === 'string') callback(route)
    }
    ipcRenderer.on('desktop:navigate', listener)
    return () => {
      ipcRenderer.removeListener('desktop:navigate', listener)
    }
  },
}

contextBridge.exposeInMainWorld('bizsysDesktop', bridge)
