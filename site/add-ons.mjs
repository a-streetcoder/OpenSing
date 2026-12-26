// Writes the site's add-ons directory (site/add-ons/index.html) and a page for each add-on (site/add-ons/<name>/), from
// addons.json and the add-ons themselves, so the list, what each uses and the versions are always the app's. Only the
// order, the one-line summaries and the pictures are here. The look is site/add-ons/style.css, kept by hand.
//   node site/add-ons.mjs            writes the pages
//   node site/add-ons.mjs --check    fails when they aren't up to date
import { mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs';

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
    'live-reactions': ['Guests tap an emoji, and it floats up the TV.', sung(float([['🔥', 'Luca', 32, 0, 3], ['👏', 'Nonna', 20, 1.4, 0], ['😂', 'Bea', 44, 2.8, 1], ['🙌', 'Marta', 8, 4.2, 4]]))],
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

// A new add-on must be given its place here, and a removed one taken away: the pages never leave one out in silence.
const placed = GROUPS.flatMap((g) => Object.keys(g.of)), listed = market.filter((a) => a.category !== 'languages').map((a) => a.name);
const lost = [...listed.filter((n) => !placed.includes(n)).map((n) => `${n} has no place in site/add-ons.mjs`), ...placed.filter((n) => !listed.includes(n)).map((n) => `${n} is no longer in addons.json`)];
if (lost.length) { console.error(lost.join('\n')); process.exit(1); }

// --- Every add-on, ready for its tile and its page.
const cap = (s) => s && s[0].toUpperCase() + s.slice(1);
const uses = (a) => cap(a.permissions?.length ? new Intl.ListFormat('en-GB').format(a.permissions.map((p) => words[`addons.perm.${p}`].text)) : '');
const addons = GROUPS.flatMap((g) => Object.entries(g.of).map(([name, [line, scene]]) => ({ ...about[name], name, line, scene, group: g, example: about[name].category === 'examples' })));
const KEYS = ['guest.name', 'guest.colour', 'guest.code', 'guest.join'];
const langs = market.filter((a) => a.category === 'languages').map((a) => {
  const { code, name, texts } = about[a.name].language, fun = a.name === 'banana-language';
  const [who, colour, tv, join] = KEYS.map((k) => esc(texts[k]?.text ?? words[k].text));
  const dots = ['#ff8a65', '#32c6d2', '#f5b82e', '#7dcf5c', '#f28cc0', '#8fb2ff'].map((c) => `<i style="--c:${c}"></i>`).join('');
  return { ...about[a.name], fun, native: name, english: fun ? 'Banana' : new Intl.DisplayNames('en', { type: 'language' }).of(code), code,
    scene: phone(`<label>${who}</label><p class="field">Nonna</p><label>${colour}</label><div class="dots">${dots}</div><label>${tv}</label><p class="field">K7QPMX</p>${btn(join, 1)}`).replace('<div class="ph', `<div lang="${code}" class="ph`) };
}).sort((a, b) => a.fun - b.fun || a.english.localeCompare(b.english));

const GITHUB = 'https://github.com/a-streetcoder/OpenSing', GUIDE = `${GITHUB}/blob/main/docs/addons-for-assistants.md`;
const shell = (path, title, what, body, script = '') => `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${esc(title)}</title>
<meta name="description" content="${esc(what)}">
<meta name="theme-color" content="#0d1714">
<meta property="og:title" content="${esc(title)}">
<meta property="og:description" content="${esc(what)}">
<meta property="og:image" content="https://opensing.app/poster.jpg">
<meta property="og:url" content="https://opensing.app${path}">
<link rel="canonical" href="https://opensing.app${path}">
<link rel="icon" href="/icon.svg" type="image/svg+xml">
<link rel="preload" href="/fonts/anybody.woff2" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="/add-ons/style.css">
<!-- Made by site/add-ons.mjs: change that, not this page. -->
</head>
<body>
<header class="top wrap">
  <a class="box" href="/" aria-label="OpenSing home">OpenSing</a>
  <a class="quiet" href="/#pitch">Get OpenSing</a>
</header>
<main>
${body}
</main>
<footer class="wrap">
  <a class="box" href="/">OpenSing</a>
  <span class="made">Made with 🍌 while bored</span>
  <a href="${GITHUB}">Source on GitHub</a>
  <a href="${GITHUB}/blob/main/docs/addons.md">How add-ons work</a>
</footer>${script}
</body>
</html>
`;
const tile = (a) => `<li data-group="${a.group.id}" data-text="${esc(`${a.title} ${a.line} ${plain(a)}`.toLowerCase())}"><a class="tile ${a.group.tone}" href="/add-ons/${a.name}/"><div class="screen" aria-hidden="true">${a.scene}</div><div><h3>${esc(a.title)}${a.example ? '<span class="mark">Example</span>' : ''}</h3><p>${a.line}</p></div></a></li>`;
const tiles = (list) => `<ul class="tiles">\n    ${list.map(tile).join('\n    ')}\n  </ul>`;
const plain = (a) => a.description.replace(/^Needs OpenSing [\d.]+\. /, '').replace(/ Translated by an AI, not yet checked by a native speaker\./, '');
const facts = (a) => `<dl class="facts"><div><dt>Uses</dt><dd>${esc(uses(a) || (a.pack || a.language ? 'Nothing: it has no code' : 'Nothing beyond OpenSing’s own parts'))}</dd></div><div><dt>Needs</dt><dd>${a.opensing ? `OpenSing ${a.opensing} or newer` : 'Any OpenSing with add-ons'}</dd></div><div><dt>Version</dt><dd>${esc(a.version)}</dd></div><div><dt>Price</dt><dd>Free, open source</dd></div></dl>`;
const howto = (title) => `<section><h2>Add it</h2><ol class="add"><li>Open <strong>Add-ons</strong> in OpenSing.</li><li>Find <strong>${esc(title)}</strong>.</li><li>Press <strong>Add</strong>.</li></ol></section>`;
const code = (a) => `${GITHUB}/tree/main/${a.path}`;

function addonPage(a) {
  const near = addons.filter((b) => b.group === a.group && b !== a).sort((x, y) => x.example - y.example).slice(0, 3);
  return shell(`/add-ons/${a.name}/`, `${a.title}: ${a.example ? 'an example add-on' : 'an add-on'} for OpenSing`, a.line, `<article>
  <div class="one wrap ${a.group.tone}"><a class="back" href="/add-ons/">All add-ons</a>
    <div class="hero"><div>${a.example ? '<span class="kind">Example</span>' : ''}<h1>${esc(a.title)}</h1><p class="lead">${a.line}</p></div><div class="screen" aria-hidden="true">${a.scene}</div></div></div>
  <div class="about wrap"><div><section><h2>What it does</h2><p>${esc(plain(a))}</p></section>${howto(a.title)}</div>
    <div>${facts(a)}${a.example ? `<section class="example"><h2>It’s an example</h2><p>We made it to show what an add-on can do. It works as it is, and it’s yours to copy and change. <a href="${code(a)}">See its code</a>, or <a href="${GUIDE}">give your AI the guide</a>.</p></section>` : `<p style="margin-top:20px"><a href="${code(a)}">See its code on GitHub</a></p>`}</div></div>
</article>
<section class="shelf more wrap"><h2>${a.group.title}</h2>
  ${tiles(near)}</section>`);
}
function languagePage(l) {
  return shell(`/add-ons/${l.name}/`, `OpenSing in ${l.english}`, `Karaoke with OpenSing in ${l.english}: the TV, guests’ phones and your own controls.`, `<article>
  <div class="one wrap mint"><a class="back" href="/add-ons/#languages">All languages</a>
    <div class="hero"><div><h1 lang="${l.code}">${esc(l.native)}</h1><p class="lead">${l.fun ? 'OpenSing in banana, for the bunch.' : `OpenSing in ${l.english}.`}</p></div><div class="screen" aria-hidden="true">${l.scene}</div></div></div>
  <div class="about wrap"><div><section><h2>What it does</h2><p>${esc(plain(l))}</p>${l.fun ? '' : '<p>An AI translated it and no native speaker has checked it yet, so the app marks it Beta. If something sounds wrong, press <strong>Suggest a fix</strong> in the app.</p>'}</section>${howto(l.title)}</div>
    <div>${facts(l)}<p style="margin-top:20px"><a href="${code(l)}">See its words on GitHub</a></p></div></div>
</article>`);
}

const core = addons.filter((a) => !a.example), examples = addons.filter((a) => a.example);
const index = shell('/add-ons/', 'Add-ons for OpenSing', `${core.length} add-ons, ${examples.length} examples to copy and ${langs.length} languages for OpenSing, the karaoke app that runs on your own music.`, `<section class="open wrap">
  <div><h1>Add something to the party</h1><p>Add-ons change the TV, the phones, the queue and the sound. All free, all added from the <strong style="white-space:nowrap">Add-ons</strong> tab in OpenSing.</p></div>
  <form class="find" role="search" onsubmit="return false"><label for="q">Find an add-on</label><input id="q" type="search" placeholder="fireworks, vote, Italian" autocomplete="off" spellcheck="false"></form>
</section>
<div class="chips wrap" role="group" aria-label="Show">
  ${[['', 'Everything'], ...GROUPS.map((g) => [g.id, g.title]), ['languages', 'Languages']].map(([id, t]) => `<button type="button" data-show="${id}" aria-pressed="${!id}">${t}</button>`).join('\n  ')}
</div>
<div class="none wrap" id="none" role="status" hidden><b>Nobody has made that yet.</b> Try another word, or <a href="#own">write it yourself</a>.</div>
<section class="shelf wrap" id="ready"><h2>Ready for your party</h2><p>Made to be used as they are.</p>
  ${tiles(core)}</section>
<section class="shelf wrap" id="examples"><h2>Examples</h2><p>We made these to show what an add-on can do. They work, and every one is yours to copy and turn into your own.</p>
  ${tiles(examples)}</section>
<section class="shelf wrap" id="languages"><h2>Languages</h2><p>For the TV, guests’ phones and your own controls. English is built in.</p>
  <ul class="langs">
    ${langs.map((l) => `<li data-group="languages" data-text="${esc(`${l.native} ${l.english} ${l.title}`.toLowerCase())}"><a href="/add-ons/${l.name}/"><b lang="${l.code}">${esc(l.native)}</b><span>${l.fun ? 'For the bunch' : esc(l.english)}</span></a></li>`).join('\n    ')}
  </ul></section>
<section class="own wrap" id="own"><div><h2>Not here yet? Write it.</h2><p>Anyone can make an add-on, and an AI can do the typing: point yours at our guide and say what the party needs.</p></div>
  <a class="do" href="${GUIDE}">Open the guide for AIs</a></section>`, `
<script>
  // The search and the buttons work together: a tile stays when it is in the chosen group and has every word.
  const all = (q, el = document) => [...el.querySelectorAll(q)], items = all('[data-group]'), chips = all('.chips button'), q = document.getElementById('q');
  let group = '';
  function sift() {
    const want = q.value.toLowerCase().split(/\\s+/).filter(Boolean);
    for (const li of items) { li.hidden = (group && li.dataset.group !== group) || !want.every((w) => li.dataset.text.includes(w)); }
    for (const s of all('.shelf')) s.hidden = !all('[data-group]', s).some((li) => !li.hidden);
    document.getElementById('none').hidden = items.some((li) => !li.hidden);
  }
  q.addEventListener('input', sift);
  for (const b of chips) b.addEventListener('click', () => { group = b.dataset.show; for (const c of chips) c.setAttribute('aria-pressed', c === b); sift(); });
  sift();
</script>`);

// --- Written, or checked.
const pages = { 'index.html': index, ...Object.fromEntries(addons.map((a) => [`${a.name}/index.html`, addonPage(a)])), ...Object.fromEntries(langs.map((l) => [`${l.name}/index.html`, languagePage(l)])) };
const had = readdirSync(at('add-ons/'), { withFileTypes: true }).filter((d) => d.isDirectory() && !pages[`${d.name}/index.html`]).map((d) => d.name);
if (process.argv.includes('--check')) {
  const read = (p) => { try { return readFileSync(at(`add-ons/${p}`), 'utf8').replace(/\r\n/g, '\n'); } catch { return ''; } };
  const old = [...Object.keys(pages).filter((p) => read(p) !== pages[p]), ...had];
  if (old.length) { console.error(`The site's add-ons pages are out of date (${old.join(', ')}): node site/add-ons.mjs`); process.exit(1); }
  console.log("The site's add-ons pages are up to date");
} else {
  for (const d of had) rmSync(at(`add-ons/${d}/`), { recursive: true });
  for (const [p, html] of Object.entries(pages)) { mkdirSync(new URL('.', at(`add-ons/${p}`)), { recursive: true }); writeFileSync(at(`add-ons/${p}`), html); }
  console.log(`${core.length} add-ons, ${examples.length} examples, ${langs.length} languages`);
}
