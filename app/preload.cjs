// What the app's pages may ask for besides a new window: start the server and helper again, say whether a song is
// playing, and close the app once the host has said yes. The app asks admin before closing during a song (onClose).
// Settings: choose the music folder, and install or use an add-on. These run here on the host's computer, so what
// an add-on is told (a key, say) never goes through the OpenSing server.
const { contextBridge, ipcRenderer } = require('electron');
contextBridge.exposeInMainWorld('opensing', {
  chrome: process.argv.includes('--opensing-chrome'), // new windows open in Chrome, which can cast; else the default browser
  restart: () => ipcRenderer.send('restart'),
  answer: (choice) => ipcRenderer.send('answer', !!choice), // the setup screen's buttons, for a question main.mjs asked
  playing: (on) => ipcRenderer.send('playing', !!on),
  close: () => ipcRenderer.send('close'),
  onClose: (ask) => ipcRenderer.on('ask-close', () => ask()),
  words: (lang, texts) => ipcRenderer.send('words', { lang, texts }), // what the app says outside admin, in the host's language (words.mjs)
  // After Update now: { step: 'download', done, total } in bytes, then { step: 'check' }, or { step: 'failed', text }.
  // Every text and error from the app is a key with its values, or words of the computer's own.
  onUpdate: (show) => ipcRenderer.on('update-progress', (e, said) => show(said)),
  // A question from the app, shown in admin's style; ask answers true for yes. Its words are keys (words.mjs).
  onConfirm: (ask) => ipcRenderer.on('confirm', async (e, q) => ipcRenderer.send('confirm-answer', q.id, !!(await ask(q)))),
  chooseFolder: (title) => ipcRenderer.invoke('choose-folder', title), // title: for an add-on's folder field
  // After an update: { version, notes: [{ version, lines }] } for what's new since the last Got it, or null.
  whatsNew: () => ipcRenderer.invoke('whats-new'),
  dismissWhatsNew: () => ipcRenderer.invoke('whats-new-dismiss'),
  // Add-ons (docs/addons.md): what's installed and what the host's marketplaces offer, and changing that. run is a
  // button on an add-on's card.
  addons: {
    list: () => ipcRenderer.invoke('addons-list'),
    addMarket: (source, sure) => ipcRenderer.invoke('addons-market-add', String(source), sure === true),
    removeMarket: (source) => ipcRenderer.invoke('addons-market-remove', String(source)),
    install: (source, name) => ipcRenderer.invoke('addons-install', String(source), String(name)),
    remove: (name) => ipcRenderer.invoke('addons-remove', String(name)),
    turn: (name, on) => ipcRenderer.invoke('addons-switch', String(name), !!on),
    folder: (title) => ipcRenderer.invoke('addons-folder', String(title)), // title: the folder window's
    run: (name, action, values) => ipcRenderer.invoke('addons-run', String(name), String(action), values),
    onProgress: (show) => ipcRenderer.on('addon-progress', (e, update) => show(update)), // how far a button's work has got
  },
  // How songs are made (#93): the modes whose models are here (["standard", "fast", ...]), and downloading a mode's
  // models; get answers { ok, error } when it's done, and onProgress gets { mode, text, done, total } on the way.
  models: {
    status: () => ipcRenderer.invoke('models-status'),
    get: (mode) => ipcRenderer.invoke('models-get', String(mode)),
    onProgress: (show) => ipcRenderer.on('models-progress', (e, update) => show(update)),
    // After switching from old to now (#133): what only old's models take ({ bytes, modes: the modes losing their model }
    // or null), and removing them ({ ok, bytes, modes, error }).
    spare: (old, now) => ipcRenderer.invoke('models-spare', String(old), String(now)),
    free: (old, now) => ipcRenderer.invoke('models-free', String(old), String(now)),
  },
  // The first run's rest, after OpenSing opened (#168): { stage, text, done, total, left } on the way, then { ready: true }
  // or { error }. status is the latest of these (null when none is running); retry starts it again after an error.
  setup: {
    status: () => ipcRenderer.invoke('setup-status'),
    retry: () => ipcRenderer.send('setup-retry'),
    onProgress: (show) => ipcRenderer.on('setup-progress', (e, said) => show(said)),
  },
});
