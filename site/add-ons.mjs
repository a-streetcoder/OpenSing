// Writes the site's add-ons page (site/add-ons/index.html) from addons.json and the add-ons themselves, so the list,
// what each uses and the versions are always the app's. Only the order, the one-line summaries and the pictures are here.
//   node site/add-ons.mjs            writes the page
//   node site/add-ons.mjs --check    fails when it isn't up to date
import { existsSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';

const at = (p) => new URL(p, import.meta.url), json = (p) => JSON.parse(readFileSync(at(p), 'utf8'));
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);
const market = json('../addons.json').addons, about = Object.fromEntries(market.map((a) => [a.name, { ...a, ...json(`../${a.path}/addon.json`) }]));
const words = json('../public/i18n/en.json');

// --- The pictures: a TV, a guest's phone and a card from admin, drawn as the app draws them.
const LINES = ['I opened up the fridge at three a.m.', 'and all I found was a banana', 'so sing it louder, sing it with your friends'];
const sung = (extra = '', tone = 'ember', who = 'Ann') => `<div class="tv ${tone}"><p class="ly">${LINES.map((l, i) => `<span data-t="${l}" style="--n:${i}">${l}</span>`).join('')}</p>${extra}<b class="who">${who}</b><small class="song">Total Eclipse of the Fridge</small><b class="logo">OpenSing</b></div>`;
const between = (body, tone = 'teal') => `<div class="tv ${tone}">${body}<b class="logo">OpenSing</b></div>`;
const phone = (body, tone = 'teal') => `<div class="ph ${tone}"><b class="logo">OpenSing</b>${body}</div>`;
const card = (title, body) => `<div class="ad"><h4>${title}</h4>${body}</div>`;
const say = (big, small = '') => `<p class="say"><b>${big}</b>${small && `<span>${small}</span>`}</p>`;
const song = (title, by, right = '') => `<div class="row"><p><b>${title}</b><span>${by}</span></p>${right}</div>`;
const btn = (t, on) => `<i class="btn${on ? ' on' : ''}">${t}</i>`;
const slide = (t, v, p) => `<div class="sl"><p><span>${t}</span><b>${v}</b></p><i style="--p:${p}%"></i></div>`;
const float = (list) => list.map(([e, who, x, d, y]) => `<span class="rx" style="--x:${x}%;--d:${d}s;--y:${y}%">${e}<small>${who}</small></span>`).join('');
const sparks = [[28, 34, '#ffd23f', 0], [66, 26, '#ff4fa3', 0.7], [48, 62, '#4fd1ff', 1.4]].map(([x, y, c, d]) =>
  Array.from({ length: 10 }, (_, i) => `<i class="spark" style="left:${x}%;top:${y}%;background:${c};--a:${i * 36}deg;--d:${d}s"></i>`).join('')).join('');
const words3 = (a, b, c) => `<div class="steps"><p>${a}</p><p>${b}</p><p>${c}</p></div>`;

const GROUPS = [
  { id: 'tv', title: 'On the TV', line: 'What the room sees while someone sings, and in the breaks.', tone: 'berry', of: {
    'live-reactions': ['Guests tap an emoji, and it floats up the TV.', sung(float([['🔥', 'Luca', 26, 0, 20], ['👏', 'Nonna', 12, 1.4, 4], ['😂', 'Bea', 19, 2.8, 12], ['🙌', 'Marta', 8, 4.2, 26]]))],
    fireworks: ['Applause as a song starts, fireworks when it has been sung.', between(`${sparks}${say('Bravo, Ann!')}`, 'night')],
    'banana-party': ['A banana look for the TV, and singers rated from 1 to 5 bananas.', between(say('Top bananas', 'Ann 4.8 🍌 · Kev 4.1 🍌 · Bea 3.9 🍌'), 'gold')],
    'banana-welcome': ['A banana for every new singer, and a count of the songs waiting.', between(`${say('Next: Bea')}<b class="pill">4 songs in the bunch</b>${float([['🍌', 'Gio', 14, 0, 18]])}`)],
    'banana-trivia': ['Something about the next artist, between songs.', between(say('Next: Kev', '🍌 A line about the next song’s artist, from Wikipedia'), 'night')],
  } },
  { id: 'phones', title: 'On guests’ phones', line: 'More to do than wait for a turn. Nobody installs anything.', tone: 'mint', of: {
    'party-link': ['Guests join from anywhere, not only your Wi-Fi.', card('Party link', `<div class="seg">${btn('Wi-Fi only')}${btn('Open to anywhere', 1)}</div><p>Your own free address on the internet, for as long as the party lasts.</p>`)],
    'banana-catch': ['A game for guests waiting to sing: catch the falling bananas.', phone('<div class="game"><b>Caught 12</b><i style="--x:18%;--d:0s">🍌</i><i style="--x:62%;--d:.9s">🍌</i><i style="--x:40%;--d:1.8s">🍌</i></div>')],
    'banana-bar': ['Guests order from the bar with their song.', phone(`${song('Short Banana', 'Test Bunch')}<label>From the banana bar</label><p class="field">Banana split</p>${btn('Add song', 1)}`)],
    'banana-votes': ['One vote each: a song with enough of them moves up.', phone(`${song('Livin’ on a Pear', 'Kev', btn('Ripe!', 1))}${song('Peel Me Maybe', 'Bea', btn('Ripe!'))}${song('Short Banana', 'Ann', btn('Ripe!'))}`)],
    'banana-skip': ['A demo of paying to sing next. Test money only.', phone(`${song('Peel Me Maybe', 'You, 5th in the queue')}${btn('Skip the queue', 1)}<p>Stripe test keys only. No real money moves.</p>`)],
  } },
  { id: 'queue', title: 'The queue', line: 'Who sings, what is allowed in, and what happens in between.', tone: 'gel', of: {
    'banana-lounge': ['Music between songs, so the room never goes quiet.', between(`${say('Next: Marta', 'music until the song starts')}<div class="eq">${Array.from({ length: 14 }, (_, i) => `<i style="--d:${(i * 37 % 10) / 10}s"></i>`).join('')}</div>`, 'ember')],
    'banana-key': ['Moves a song up or down, for the singer’s voice.', card('Kev, Peel Me Maybe', `<div class="keys">${['−3', '−2', '−1', '0', '+1', '+2', '+3'].map((k) => btn(k, k === '−2')).join('')}</div><p>The words stay in time, and the guide voice moves too.</p>`)],
    'banana-bouncer': ['No song twice in an hour, and you decide on second helpings.', card('At the door', `${song('Peel Me Maybe', 'Bea asks for it', btn('Sung already'))}${song('Livin’ on a Pear', 'Kev asks for a second', btn('You decide', 1))}`)],
  } },
  { id: 'sound', title: 'Microphones and sound', line: 'For voices played through the computer.', tone: 'ember', of: {
    'banana-tune': ['Pulls a wobbly voice toward the right note.', card('Mic 1', slide('Reverb', '30%', 30) + slide('Banana tune', '65%', 65))],
    'banana-pitch': ['A score at the end: how close each singer was.', between(say('Pitch: Ann 82, Ben 74', 'measured against the guide voice'), 'berry')],
    tremolo: ['A voice that wobbles in loudness, on purpose.', card('Mic 1', slide('Tremolo', '50%', 50) + slide('Wobbles a second', '6', 33))],
    'banana-limiter': ['When everyone sings at once, the speakers don’t crackle.', card('Whole mix', slide('Banana limiter', '100%', 100))],
    'banana-room': ['Plays the party on another pair of speakers too.', card('Outputs', `<div class="sw"><span>Another room</span><i></i></div>${slide('Song', '100%', 100)}${slide('Voices', '100%', 100)}`)],
    'banana-pack': ['Three microphone presets and a song list that fills itself.', card('Banana pack', `<p class="now">Bananas</p><div class="seg">${btn('Ripe', 1)}${btn('Green')}${btn('Banana phone')}</div><p>One song list, three sounds for the microphones.</p>`)],
    'banana-desk': ['The right settings for a Focusrite Scarlett 2i2.', card('Scarlett 2i2', '<p class="file">Mic 1: front input 1</p><p class="file">Mic 2: front input 2</p><p class="file on">Voices: outputs 1 and 2</p>')],
    'banana-mic': ['A pretend microphone, for trying effects without one.', card('Microphones', `<p class="field">Banana mic (pretend)</p><div class="eq">${Array.from({ length: 14 }, (_, i) => `<i style="--d:${(i * 53 % 10) / 10}s"></i>`).join('')}</div>`)],
  } },
  { id: 'making', title: 'Making songs', line: 'How a song from your folder becomes karaoke.', tone: 'night', of: {
    'modal-maker': ['Makes songs on a rented graphics card, for a few cents each.', card('Peel Me Maybe', words3('Sent to Modal', 'Vocals out', 'Every word timed') + '<p>On your own Modal account.</p>')],
    'lrc-songs': ['Uses the .lrc words you already have.', card('Your folder', '<p class="file">Short Banana.mp3</p><p class="file on">Short Banana.lrc</p><p>The words come from the file, already timed.</p>')],
    'banana-words': ['Reads the words from a text file next to the song.', card('Your folder', '<p class="file">Short Banana.mp3</p><p class="file on">Short Banana.txt</p><p>One line of the song per line. OpenSing does the timing.</p>')],
    'banana-credits': ['Sorts out “feat.” and TITLES IN CAPITALS.', card('Credits', '<p class="was">PEEL ME MAYBE (FEAT. KEV)</p><p class="now">Peel Me Maybe</p><p>Singers: Ann, Kev</p>')],
    'banana-smoothie': ['Quietens the music that leaks into the voices.', card('Clean-up', '<div class="sw"><span>Quieter where nobody sings</span><i class="on"></i></div><div class="sw"><span>Fade in and out</span><i class="on"></i></div>' + slide('How strong', '50%', 50))],
    'banana-split': ['Takes the voice out in a second. Fast and rough.', card('Peel Me Maybe', words3('No download', 'One second', 'Rough, but singing') + '<p>For a computer without a graphics card, in a hurry.</p>')],
  } },
  { id: 'songs', title: 'Your saved songs', line: 'Keeping them tidy, and sharing them.', tone: 'amber', of: {
    'banana-crate': ['Swap finished songs through a shared folder.', card('Saved songs', `${song('Livin’ on a Pear', '3:08', btn('Put in crate', 1))}${song('Peel Me Maybe', '5:06', btn('Put in crate'))}`)],
    'banana-peel': ['Peels “(Official Video)” off a title.', card('Saved songs', `<p class="was">Livin’ on a Pear (Official Video) HD</p><p class="now">Livin’ on a Pear</p>${btn('Peel', 1)}`)],
    'banana-twins': ['Finds songs you saved twice.', card('Banana twins', `${song('Peel Me Maybe', 'saved twice')}${btn('Find twins', 1)}`)],
    'banana-folders': ['Counts the music files in a folder, and finds your words in their names.', card('Banana folders', '<p class="file">Music / Party</p><p>Its card counts the bananas in the folder.</p>')],
  } },
];
const LANG = { id: 'languages', title: 'Languages', tone: 'mint' };

// A new add-on must be given its place here, and a removed one taken away: the page never leaves one out in silence.
const placed = GROUPS.flatMap((g) => Object.keys(g.of)), listed = market.filter((a) => a.category !== 'languages').map((a) => a.name);
const lost = [...listed.filter((n) => !placed.includes(n)).map((n) => `${n} has no place in site/add-ons.mjs`), ...placed.filter((n) => !listed.includes(n)).map((n) => `${n} is no longer in addons.json`)];
if (lost.length) { console.error(lost.join('\n')); process.exit(1); }

const cap = (s) => s && s[0].toUpperCase() + s.slice(1);
const uses = (a) => cap(a.permissions?.length ? new Intl.ListFormat('en-GB').format(a.permissions.map((p) => words[`addons.perm.${p}`].text)) : '');
const entry = (name, [line, scene]) => {
  const a = about[name], text = a.description.replace(/^Needs OpenSing [\d.]+\. /, '');
  return `<details class="ad-on" name="add-on" id="${name}">
      <summary><h3>${esc(a.title)}</h3><p>${line}</p></summary>
      <div class="body"><p>${esc(text)}</p>
        <dl><div><dt>Uses</dt><dd>${esc(uses(a) || (a.pack ? 'Nothing: it has no code' : 'Nothing beyond OpenSing’s own parts'))}</dd></div><div><dt>Needs</dt><dd>${a.opensing ? `OpenSing ${a.opensing} or newer` : 'Any OpenSing with add-ons'}</dd></div><div><dt>Kind</dt><dd>${a.category === 'core' ? 'Ready for a party' : 'An example to use, copy or change'}</dd></div></dl>
        <p class="go"><b>To add it:</b> open <b>Add-ons</b> in OpenSing, find ${esc(a.title)} and press <b>Add</b>. <a href="https://github.com/a-streetcoder/OpenSing/tree/main/${a.path}">See its code</a></p>
        <div class="here"></div></div>
      <template>${scene}</template>
    </details>`;
};
const section = (g) => `<section class="group ${g.tone}" id="${g.id}" aria-labelledby="h-${g.id}">
    <header><h2 id="h-${g.id}">${g.title}</h2><p>${g.line}</p></header>
    ${Object.entries(g.of).map(([n, x]) => entry(n, x)).join('\n    ')}
  </section>`;

const KEYS = ['guest.name', 'guest.colour', 'guest.code', 'guest.join'];
const langs = market.filter((a) => a.category === 'languages').map((a) => {
  const { code, name, texts } = about[a.name].language, said = (k) => (texts[k]?.text ?? words[k].text);
  return { code, name, english: new Intl.DisplayNames('en', { type: 'language' }).of(code.replace('-x-banana', '')), fun: a.name === 'banana-language', texts: KEYS.map(said), pack: a.name };
}).sort((a, b) => a.fun - b.fun || a.english.localeCompare(b.english));
const language = (l) => `<li><button type="button" id="${l.pack}" lang="${l.code}" data-t="${esc(JSON.stringify(l.texts))}"><b>${esc(l.name)}</b><span lang="en">${l.fun ? 'For the bunch' : esc(l.english)}</span></button></li>`;
const n = listed.length, m = langs.length;

const page = readFileSync(at('add-ons.template.html'), 'utf8').replace(/\{\{(\w+)\}\}/g, (_, k) => ({
  n, m, real: m - 1,
  rail: [...GROUPS.map((g) => [g, Object.keys(g.of).length]), [LANG, m]].map(([g, c]) => `<li><a href="#${g.id}">${g.title}<span>${c}</span></a></li>`).join('\n      '),
  groups: GROUPS.map(section).join('\n  '), languages: langs.map(language).join('\n      '),
})[k]);
const out = at('add-ons/index.html');
if (process.argv.includes('--check')) {
  if (!existsSync(out) || readFileSync(out, 'utf8').replace(/\r\n/g, '\n') !== page.replace(/\r\n/g, '\n')) { console.error('site/add-ons/index.html is out of date: node site/add-ons.mjs'); process.exit(1); }
  console.log("The site's add-ons page is up to date");
} else { mkdirSync(at('add-ons/'), { recursive: true }); writeFileSync(out, page); console.log(`${n} add-ons and ${m} languages`); }
