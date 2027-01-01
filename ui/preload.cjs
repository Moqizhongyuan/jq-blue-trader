const { contextBridge, ipcRenderer } = require('electron')
contextBridge.exposeInMainWorld('blueTrader', {
  request: request => ipcRenderer.invoke('trader:request', request)
})
