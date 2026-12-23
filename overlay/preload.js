'use strict';
const { contextBridge, ipcRenderer } = require('electron');

// Narrow, typed bridge shared by the orb and chat windows. No filesystem, token or arbitrary endpoints.
const CHANNELS = ['core:events', 'core:state', 'core:stopped', 'busy', 'mic', 'chat:delta', 'chat:status', 'chat:done', 'chat:focus', 'chat:demo', 'chat:speak'];

contextBridge.exposeInMainWorld('iris', {
  info: () => ipcRenderer.invoke('app:info'),
  ask: (text) => ipcRenderer.invoke('chat:ask', String(text)),
  approve: () => ipcRenderer.invoke('chat:approve'),
  reset: () => ipcRenderer.invoke('chat:reset'),
  micToggle: () => ipcRenderer.send('mic:toggle'),
  hush: () => ipcRenderer.send('voice:hush'),
  orbDown: () => ipcRenderer.send('orb:down'),
  orbUp: () => ipcRenderer.send('orb:up'),
  orbMenu: () => ipcRenderer.send('orb:menu'),
  on: (channel, fn) => { if (CHANNELS.includes(channel)) ipcRenderer.on(channel, (_e, d) => fn(d)); },
});
