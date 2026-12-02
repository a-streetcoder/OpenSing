// What the app's pages may ask for besides a new window: start the server and helper again, say whether a song is
// playing, and close the app once the host has said yes. The app asks admin before closing during a song (onClose).
// Settings: save or remove the Modal key, install or update the search add-on, and choose the music folder. These run
// here on the host's computer, so the Modal key never goes through the OpenSing server.
const { contextBridge, ipcRenderer } = require('electron');
contextBridge.exposeInMainWorld('opensing', {
  chrome: process.argv.includes('--opensing-chrome'), // new windows open in Chrome, which can cast; else the default browser
  restart: () => ipcRenderer.send('restart'),
  answer: (choice) => ipcRenderer.send('answer', !!choice), // the setup screen's buttons, for a question main.mjs asked
  playing: (on) => ipcRenderer.send('playing', !!on),
  close: () => ipcRenderer.send('close'),
  onClose: (ask) => ipcRenderer.on('ask-close', () => ask()),
  modalKey: (id, secret) => ipcRenderer.invoke('modal-key', String(id), String(secret)),
  onModalSetup: (show) => ipcRenderer.on('modal-setup', (e, update) => show(update)),
  removeModalKey: () => ipcRenderer.invoke('modal-key-remove'),
  installSearch: () => ipcRenderer.invoke('install-search'),
  chooseFolder: () => ipcRenderer.invoke('choose-folder'),
});
