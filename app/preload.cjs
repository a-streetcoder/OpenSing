// What the app's pages may ask for besides a new window: start the server and helper again, say whether a song is
// playing, and close the app once the host has said yes. The app asks admin before closing during a song (onClose).
// Settings: save or remove the Modal key, choose the music folder, and install or use an add-on. These run
// here on the host's computer, so the Modal key never goes through the OpenSing server.
const { contextBridge, ipcRenderer } = require('electron');
contextBridge.exposeInMainWorld('opensing', {
  chrome: process.argv.includes('--opensing-chrome'), // new windows open in Chrome, which can cast; else the default browser
  restart: () => ipcRenderer.send('restart'),
  answer: (choice) => ipcRenderer.send('answer', !!choice), // the setup screen's buttons, for a question main.mjs asked
  playing: (on) => ipcRenderer.send('playing', !!on),
  close: () => ipcRenderer.send('close'),
  onClose: (ask) => ipcRenderer.on('ask-close', () => ask()),
  // A question from the app, shown in admin's style; ask answers true for yes.
  onConfirm: (ask) => ipcRenderer.on('confirm', async (e, q) => ipcRenderer.send('confirm-answer', q.id, !!(await ask(q)))),
  modalKey: (id, secret) => ipcRenderer.invoke('modal-key', String(id), String(secret)),
  onModalSetup: (show) => ipcRenderer.on('modal-setup', (e, update) => show(update)),
  removeModalKey: () => ipcRenderer.invoke('modal-key-remove'),
  chooseFolder: () => ipcRenderer.invoke('choose-folder'),
  // Add-ons (helper/addons.py): install one from the app's list, or ask an installed one to do something for its card.
  addon: {
    install: (name) => ipcRenderer.invoke('addon-install', String(name)),
    run: (name, word, text) => ipcRenderer.invoke('addon-run', String(name), String(word), String(text ?? '')),
  },
});
