// Builds what is made of the site, so nothing is written twice:
//   index.html                  the English (i18n/en.json) in the elements with a data-i18n key
//   add-ons/                    the add-ons directory and a page for each add-on, from addons.json and the add-ons themselves
//   words/<code>.json           each language's words for the Worker: i18n/<code>.json, and from its pack what the add-ons do
//   node site/build.mjs            writes them
//   node site/build.mjs --check    fails when they aren't up to date, or a text or its key is wrong
// Here are only the order of the add-ons and their pictures. The look is index.html's and add-ons/style.css, kept by hand.
import { existsSync, mkdirSync, readFileSync, readdirSync, rmSync, writeFileSync } from 'node:fs';
import { checkLanguage } from '../addons/translate.mjs';
import { ATTRS, attr, html } from './words.mjs';

const at = (p) => new URL(p, import.meta.url), json = (p) => JSON.parse(readFileSync(at(p), 'utf8'));
const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' })[c]);
const market = json('../addons.json').addons, about = Object.fromEntries(market.map((a) => [a.name, { ...a, ...json(`../${a.path}/addon.json`) }]));
const app = json('../public/i18n/en.json'), site = json('i18n/en.json');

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
  { id: 'tv', tone: 'berry', of: {
    'live-reactions': sung(float([['🔥', 'Luca', 32, 0, 3], ['👏', 'Nonna', 20, 1.4, 0], ['😂', 'Bea', 44, 2.8, 1], ['🙌', 'Marta', 8, 4.2, 4]])),
    fireworks: between(`${sparks}${say('Bravo, Ann!')}`, 'night'),
    'banana-party': between(say('Top bananas', 'Ann 4.8 🍌 · Kev 4.1 🍌 · Bea 3.9 🍌'), 'gold'),
    'banana-welcome': between(`${say('Next: Bea')}<b class="pill">4 songs in the bunch</b>${float([['🍌', 'Gio', 14, 0, 18]])}`),
    'banana-trivia': between(say('Next: Kev', '🍌 A line about the next song’s artist, from Wikipedia'), 'night'),
  } },
  { id: 'phones', tone: 'mint', of: {
    'party-link': card('Party link', `<div class="seg">${btn('Wi-Fi only')}${btn('Open to anywhere', 1)}</div><p>Your own free address on the internet, for as long as the party lasts.</p>`),
    'banana-catch': phone('<div class="game"><b>Caught 12</b><i style="--x:18%;--d:0s">🍌</i><i style="--x:62%;--d:.9s">🍌</i><i style="--x:40%;--d:1.8s">🍌</i></div>'),
    'banana-bar': phone(`${song('Short Banana', 'Test Bunch')}<label>From the banana bar</label><p class="field">Banana split</p>${btn('Add song', 1)}`),
    'banana-votes': phone(`${song('Livin’ on a Pear', 'Kev', btn('Ripe!', 1))}${song('Peel Me Maybe', 'Bea', btn('Ripe!'))}${song('Short Banana', 'Ann', btn('Ripe!'))}`),
    'banana-skip': phone(`${song('Peel Me Maybe', 'You, 5th in the queue')}${btn('Skip the queue', 1)}<p>Stripe test keys only. No real money moves.</p>`),
  } },
  { id: 'queue', tone: 'gel', of: {
    'banana-lounge': between(`${say('Next: Marta', 'music until the song starts')}<div class="eq">${Array.from({ length: 14 }, (_, i) => `<i style="--d:${(i * 37 % 10) / 10}s"></i>`).join('')}</div>`, 'ember'),
    'banana-key': card('Kev, Peel Me Maybe', `<div class="keys">${['−3', '−2', '−1', '0', '+1', '+2', '+3'].map((k) => btn(k, k === '−2')).join('')}</div><p>The words stay in time, and the guide voice moves too.</p>`),
    'banana-bouncer': card('At the door', `${song('Peel Me Maybe', 'Bea asks for it', btn('Sung already'))}${song('Livin’ on a Pear', 'Kev asks for a second', btn('You decide', 1))}`),
  } },
  { id: 'sound', tone: 'ember', of: {
    'banana-tune': card('Mic 1', slide('Reverb', '30%', 30) + slide('Banana tune', '65%', 65)),
    'banana-pitch': between(say('Pitch: Ann 82, Ben 74', 'measured against the guide voice'), 'berry'),
    tremolo: card('Mic 1', slide('Tremolo', '50%', 50) + slide('Wobbles a second', '6', 33)),
    'banana-limiter': card('Whole mix', slide('Banana limiter', '100%', 100)),
    'banana-room': card('Outputs', `<div class="sw"><span>Another room</span><i></i></div>${slide('Song', '100%', 100)}${slide('Voices', '100%', 100)}`),
    'banana-pack': card('Banana pack', `<p class="now">Bananas</p><div class="seg">${btn('Ripe', 1)}${btn('Green')}${btn('Banana phone')}</div><p>One song list, three sounds for the microphones.</p>`),
    'banana-desk': card('Scarlett 2i2', '<p class="file">Mic 1: front input 1</p><p class="file">Mic 2: front input 2</p><p class="file on">Voices: outputs 1 and 2</p>'),
    'banana-mic': card('Microphones', `<p class="field">Banana mic (pretend)</p><div class="eq">${Array.from({ length: 14 }, (_, i) => `<i style="--d:${(i * 53 % 10) / 10}s"></i>`).join('')}</div>`),
  } },
  { id: 'making', tone: 'night', of: {
    'modal-maker': card('Peel Me Maybe', words3('Sent to Modal', 'Vocals out', 'Every word timed') + '<p>On your own Modal account.</p>'),
    'lrc-songs': card('Your folder', '<p class="file">Short Banana.mp3</p><p class="file on">Short Banana.lrc</p><p>The words come from the file, already timed.</p>'),
    'banana-words': card('Your folder', '<p class="file">Short Banana.mp3</p><p class="file on">Short Banana.txt</p><p>One line of the song per line. OpenSing does the timing.</p>'),
    'banana-credits': card('Credits', '<p class="was">PEEL ME MAYBE (FEAT. KEV)</p><p class="now">Peel Me Maybe</p><p>Singers: Ann, Kev</p>'),
    'banana-smoothie': card('Clean-up', '<div class="sw"><span>Quieter where nobody sings</span><i class="on"></i></div><div class="sw"><span>Fade in and out</span><i class="on"></i></div>' + slide('How strong', '50%', 50)),
    'banana-split': card('Peel Me Maybe', words3('No download', 'One second', 'Rough, but singing') + '<p>For a computer without a graphics card, in a hurry.</p>'),
  } },
  { id: 'songs', tone: 'amber', of: {
    'banana-crate': card('Saved songs', `${song('Livin’ on a Pear', '3:08', btn('Put in crate', 1))}${song('Peel Me Maybe', '5:06', btn('Put in crate'))}`),
    'banana-peel': card('Saved songs', `<p class="was">Livin’ on a Pear (Official Video) HD</p><p class="now">Livin’ on a Pear</p>${btn('Peel', 1)}`),
    'banana-twins': card('Banana twins', `${song('Peel Me Maybe', 'saved twice')}${btn('Find twins', 1)}`),
    'banana-folders': card('Banana folders', '<p class="file">Music / Party</p><p>Its card counts the bananas in the folder.</p>'),
  } },
];

// A new add-on must be given its place here, and a removed one taken away: the pages never leave one out in silence.
const placed = GROUPS.flatMap((g) => Object.keys(g.of)), listed = market.filter((a) => a.category !== 'languages').map((a) => a.name);
const lost = [...listed.filter((n) => !placed.includes(n)).map((n) => `${n} has no place in site/build.mjs`), ...placed.filter((n) => !listed.includes(n)).map((n) => `${n} is no longer in addons.json`)];
if (lost.length) { console.error(lost.join('\n')); process.exit(1); }

// --- The words of a language: { key: text }. From the site's own file, and from the app's pack what the add-ons do and use.
const upper = (t, code) => t && t[0].toLocaleUpperCase(code) + t.slice(1);
// "Needs OpenSing 0.2.7. " starts what an add-on does; its page has that in a line of its own.
const does = (t) => {
  const rest = t.replace(/^[^.。।។။]*OpenSing[^.。।។။]*\d+\.\d+\.\d+(?:(?: ขึ้นไป)?\s(?=[฀-๿])|[^.。।។။\s]*[.。।។။]|[^.。।។။]*[.。।។။])\s*/u, ''); // Thai has no full stop
  if (/^.{0,40}OpenSing.{0,10}\d+\.\d+\.\d+/u.test(rest)) throw new Error(`"Needs OpenSing" is still in: ${rest.slice(0, 80)}`);
  return rest;
};
const doesKey = Object.fromEntries(market.map((a) => [a.name, Object.keys(app).find((k) => k.startsWith('market.') && app[k].text === a.description)]));
function wordsFor(code, own, theirs) {
  const say = (k) => theirs[k]?.text ?? app[k].text, list = new Intl.ListFormat(code), names = new Intl.DisplayNames(code, { type: 'language' });
  return { ...Object.fromEntries(Object.keys(site).map((k) => [k, own[k]?.text ?? site[k].text])),
    ...Object.fromEntries(market.filter((a) => a.category !== 'languages').flatMap((a) => [[`does.${a.name}`, does(say(doesKey[a.name]))],
      ...(a.permissions?.length ? [[`uses.${a.name}`, upper(list.format(a.permissions.map((p) => say(`addons.perm.${p}`))), code)]] : [])])),
    ...Object.fromEntries(packs.filter((l) => !l.fun).map((l) => [`language.${l.code}`, names.of(l.code)])) };
}
const packs = market.filter((a) => a.category === 'languages').map((a) => ({ ...about[a.name], ...about[a.name].language, name: a.name, native: about[a.name].language.name, fun: a.name === 'banana-language' }));
const en = wordsFor('en', site, app);
const translated = readdirSync(at('i18n/')).filter((f) => f !== 'en.json').map((f) => json(`i18n/${f}`)).sort((a, b) => en[`language.${a.code}`].localeCompare(en[`language.${b.code}`]));

// An element's or an attribute's words: the key for the Worker, and the English.
const data = (v) => (v ? ` data-v="${esc(JSON.stringify(v))}"` : '');
const w = (tag, key, { v, a, ...more } = {}) => `<${tag}${Object.entries(more).map(([k, x]) => ` ${k}="${x}"`).join('')} data-i18n="${key}"${data(v)}${a ? ` data-a="${a}"` : ''}>${html(key, v, a, en)}</${tag}>`;
const wAttr = (from, key, v) => `${from}="${key}"${data(v)} ${ATTRS[from]}="${esc(attr(key, v, en))}"`;

// --- Every add-on, ready for its tile and its page.
const addons = GROUPS.flatMap((g) => Object.entries(g.of).map(([name, scene]) => ({ ...about[name], name, scene, group: g, example: about[name].category === 'examples' })));
const KEYS = ['guest.name', 'guest.colour', 'guest.code', 'guest.join'];
const langs = packs.map((l) => {
  const [who, colour, tv, join] = KEYS.map((k) => esc(l.texts[k]?.text ?? app[k].text));
  const dots = ['#ff8a65', '#32c6d2', '#f5b82e', '#7dcf5c', '#f28cc0', '#8fb2ff'].map((c) => `<i style="--c:${c}"></i>`).join('');
  return { ...l, scene: phone(`<label>${who}</label><p class="field">Nonna</p><label>${colour}</label><div class="dots">${dots}</div><label>${tv}</label><p class="field">K7QPMX</p>${btn(join, 1)}`).replace('<div class="ph', `<div lang="${l.code}" class="ph`) };
}).sort((a, b) => a.fun - b.fun || en[`language.${a.code}`].localeCompare(en[`language.${b.code}`]));

const GITHUB = 'https://github.com/a-streetcoder/OpenSing', GUIDE = `${GITHUB}/blob/main/docs/addons-for-assistants.md`;
const options = `<option value="en">English</option>${translated.map((l) => `<option value="${l.code}">${esc(l.name)}</option>`).join('')}`;
const home = readFileSync(at('index.html'), 'utf8').replace(/\r\n/g, '\n'), picker = /\n  \/\/ The language: remembered[^]*?\n  \}\);\n/.exec(home)[0]; // the menu works the same on every page
const shell = (path, title, what, v, body, script = '') => `<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
${w('title', title, { v })}
<meta name="description" ${wAttr('data-i18n-content', what, v)}>
<meta name="theme-color" content="#0d1714">
<meta property="og:title" ${wAttr('data-i18n-content', title, v)}>
<meta property="og:description" ${wAttr('data-i18n-content', what, v)}>
<meta property="og:image" content="https://opensing.app/poster.jpg">
<meta property="og:url" content="https://opensing.app${path}">
<link rel="canonical" href="https://opensing.app${path}">
<link rel="icon" href="/icon.svg" type="image/svg+xml">
<link rel="preload" href="/fonts/anybody.woff2" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="/add-ons/style.css">
<!-- Made by site/build.mjs: change that, not this page. -->
</head>
<body>
<header class="top wrap">
  <a class="box" href="/" ${wAttr('data-i18n-aria', 'site.nav.home')}>OpenSing</a>
  <nav class="bar">${w('a', 'site.nav.addons', { class: 'tab', href: '/add-ons/', 'aria-current': path === '/add-ons/' ? 'page' : 'true' })}
    <select class="dropdown" id="language" ${wAttr('data-i18n-aria', 'site.nav.language')}>${options}</select>
    ${w('a', 'site.nav.get', { class: 'quiet get', href: '/#pitch' })}</nav>
</header>
<main>
${body}
</main>
${w('p', 'site.beta', { a: `${GITHUB}/blob/main/docs/translating.md#helping`, class: 'auto wrap' }).replace('<p', '<p data-translated hidden')}
<footer class="wrap">
  <a class="box" href="/">OpenSing</a>
  ${w('span', 'site.foot.made', { class: 'made' })}
  ${w('a', 'site.foot.source', { href: GITHUB })}
  ${w('a', 'site.foot.how', { href: `${GITHUB}/blob/main/docs/addons.md` })}
</footer>
<script>${picker}${script}</script>
</body>
</html>
`;
const tile = (a) => `<li data-group="${a.group.id}" data-text="${esc(`${a.title} ${en[`site.line.${a.name}`]} ${en[`does.${a.name}`]}`.toLowerCase())}"><a class="tile ${a.group.tone}" href="/add-ons/${a.name}/"><div class="screen" aria-hidden="true">${a.scene}</div><div><h3>${esc(a.title)}${a.example ? w('span', 'site.addons.example', { class: 'mark' }) : ''}</h3>${w('p', `site.line.${a.name}`)}</div></a></li>`;
const tiles = (list) => `<ul class="tiles">\n    ${list.map(tile).join('\n    ')}\n  </ul>`;
const fact = (label, value) => `<div>${w('dt', label)}${value}</div>`;
const facts = (a) => `<dl class="facts">${fact('site.one.uses', w('dd', a.permissions?.length ? `uses.${a.name}` : a.pack ? 'site.one.uses.words' : 'site.one.uses.none'))}${fact('site.one.needs', a.opensing ? w('dd', 'site.one.needs.version', { v: { version: a.opensing } }) : w('dd', 'site.one.needs.any'))}${fact('site.one.version', `<dd>${esc(a.version)}</dd>`)}${fact('site.one.price', w('dd', 'site.one.price.free'))}</dl>`;
const howto = (title) => `<section>${w('h2', 'site.one.add')}<ol class="add">${w('li', 'site.one.add.open')}${w('li', 'site.one.add.find', { v: { title } })}${w('li', 'site.one.add.press')}</ol></section>`;
const code = (a) => `${GITHUB}/tree/main/${a.path}`;

function addonPage(a) {
  const near = addons.filter((b) => b.group === a.group && b !== a).sort((x, y) => x.example - y.example).slice(0, 3);
  return shell(`/add-ons/${a.name}/`, a.example ? 'site.one.name.example' : 'site.one.name', `site.line.${a.name}`, { title: a.title }, `<article>
  <div class="one wrap ${a.group.tone}">${w('a', 'site.one.back', { class: 'back', href: '/add-ons/' })}
    <div class="hero"><div>${a.example ? w('span', 'site.addons.example', { class: 'kind' }) : ''}<h1>${esc(a.title)}</h1>${w('p', `site.line.${a.name}`, { class: 'lead' })}</div><div class="screen" aria-hidden="true">${a.scene}</div></div></div>
  <div class="about wrap"><div><section>${w('h2', 'site.home.does')}${w('p', `does.${a.name}`)}</section>${howto(a.title)}</div>
    <div>${facts(a)}${a.example ? `<section class="example">${w('h2', 'site.one.example')}${w('p', 'site.one.example.more', { a: `${code(a)} ${GUIDE}` })}</section>` : w('p', 'site.one.code', { a: code(a), class: 'code' })}</div></div>
</article>
<section class="shelf more wrap">${w('h2', `site.group.${a.group.id}`)}
  ${tiles(near)}</section>`);
}
function languagePage(l) {
  const v = l.fun ? { language: 'Banana' } : { language: `@language.${l.code}` };
  return shell(`/add-ons/${l.name}/`, 'site.language.name', 'site.language.does', v, `<article>
  <div class="one wrap mint">${w('a', 'site.one.back.languages', { class: 'back', href: '/add-ons/#languages' })}
    <div class="hero"><div><h1 lang="${l.code}">${esc(l.native)}</h1>${l.fun ? w('p', 'site.language.banana', { class: 'lead' }) : w('p', 'site.language.more', { class: 'lead', v })}</div><div class="screen" aria-hidden="true">${l.scene}</div></div></div>
  <div class="about wrap"><div><section>${w('h2', 'site.home.does')}${w('p', 'site.language.does')}${l.fun ? '' : w('p', 'site.language.beta')}</section>${howto(l.title)}</div>
    <div>${facts(l)}${w('p', 'site.one.words', { a: code(l), class: 'code' })}</div></div>
</article>`);
}

const core = addons.filter((a) => !a.example), examples = addons.filter((a) => a.example);
const chip = (id, key) => w('button', key, { type: 'button', 'data-show': id, 'aria-pressed': !id });
const shelf = (id, title, list) => `<section class="shelf wrap" id="${id}">${w('h2', title)}${w('p', `${title}.more`)}
  ${list}</section>`;
const index = shell('/add-ons/', 'site.addons.name', 'site.addons.what', undefined, `<section class="open wrap">
  <div>${w('h1', 'site.addons.title')}${w('p', 'site.addons.title.more')}</div>
  <form class="find" role="search" onsubmit="return false">${w('label', 'site.addons.find', { for: 'q' })}<input id="q" type="search" ${wAttr('data-i18n-placeholder', 'site.addons.find.such')} autocomplete="off" spellcheck="false"></form>
</section>
<div class="chips wrap" role="group" ${wAttr('data-i18n-aria', 'site.addons.show')}>
  ${[chip('', 'site.addons.all'), ...GROUPS.map((g) => chip(g.id, `site.group.${g.id}`)), chip('languages', 'site.addons.languages')].join('\n  ')}
</div>
${w('div', 'site.addons.none', { a: '#own', class: 'none wrap', id: 'none', role: 'status' }).replace('<div', '<div hidden')}
${shelf('ready', 'site.addons.ready', tiles(core))}
${shelf('examples', 'site.addons.examples', tiles(examples))}
${shelf('languages', 'site.addons.languages', `<ul class="langs">
    ${langs.map((l) => `<li data-group="languages" data-text="${esc(`${l.native} ${l.fun ? '' : en[`language.${l.code}`]} ${l.title}`.toLowerCase())}"><a href="/add-ons/${l.name}/"><b lang="${l.code}">${esc(l.native)}</b>${l.fun ? w('span', 'site.language.bunch') : w('span', `language.${l.code}`)}</a></li>`).join('\n    ')}
  </ul>`)}
<section class="own wrap" id="own"><div>${w('h2', 'site.addons.own')}${w('p', 'site.addons.own.more')}</div>
  ${w('a', 'site.addons.own.go', { class: 'do', href: GUIDE })}</section>`, `
  // The search and the buttons work together: a tile stays when it is in the chosen group and has every word, in this
  // language or in English.
  const all = (q, el = document) => [...el.querySelectorAll(q)], items = all('[data-group]'), chips = all('.chips button'), q = document.getElementById('q');
  const text = new Map(items.map((li) => [li, (li.dataset.text + ' ' + all('h3, h3 + p, .langs span', li).map((x) => x.textContent).join(' ')).toLowerCase()]));
  let group = '';
  function sift() {
    const want = q.value.toLowerCase().split(/[\\s,、，၊]+/).filter(Boolean);
    for (const li of items) li.hidden = (group && li.dataset.group !== group) || !want.every((w) => text.get(li).includes(w));
    for (const s of all('.shelf')) s.hidden = !all('[data-group]', s).some((li) => !li.hidden);
    document.getElementById('none').hidden = items.some((li) => !li.hidden);
  }
  q.addEventListener('input', sift);
  for (const b of chips) b.addEventListener('click', () => { group = b.dataset.show; for (const c of chips) c.setAttribute('aria-pressed', c === b); sift(); });
  sift();
`);

// The first page, its English put in. An element with a key holds nothing with its own tag inside.
const homeNow = home.replace(/(<select[^>]*id="language"[^>]*>)[^]*?(<\/select>)/, `$1${options}$2`)
  .replace(/(<(\w+)\b[^>]*?\bdata-i18n="([^"]+)"[^>]*>)[^]*?(<\/\2>)/g, (_, open, tag, key, close) => open + html(key, undefined, /data-a="([^"]*)"/.exec(open)?.[1], en) + close)
  .replace(/<[^>]*\bdata-i18n-[^>]*>/g, (el) => Object.entries(ATTRS).reduce((x, [from, to]) => { const key = new RegExp(`${from}="([^"]+)"`).exec(x)?.[1]; return !key ? x : x.replace(new RegExp(` ${to}="[^"]*"`), '').replace(`${from}="${key}"`, `${from}="${key}" ${to}="${esc(en[key])}"`); }, el));

const files = { 'index.html': homeNow, 'add-ons/index.html': index, ...Object.fromEntries(addons.map((a) => [`add-ons/${a.name}/index.html`, addonPage(a)])), ...Object.fromEntries(langs.map((l) => [`add-ons/${l.name}/index.html`, languagePage(l)])),
  'words/languages.json': `${JSON.stringify(Object.fromEntries(translated.map((l) => [l.code, l.name])), null, 2)}\n`,
  ...Object.fromEntries(translated.map((l) => [`words/${l.code}.json`, `${JSON.stringify(wordsFor(l.code, l.texts, packs.find((p) => p.code === l.code)?.texts ?? {}), null, 1)}\n`])) };

// --- What is wrong with the texts: as for the app (addons/translate.mjs), and nothing without words or said by nobody.
const wrong = [], pages = Object.entries(files).filter(([f]) => f.endsWith('.html')), used = new Set(pages.flatMap(([, x]) => [...x.matchAll(/data-i18n(?:-\w+)?="([^"]+)"/g)].map((m) => m[1])));
for (const k of used) if (en[k] === undefined) wrong.push(`${k}: a page asks for it, and it isn't in i18n/en.json`);
for (const k of Object.keys(site)) if (!used.has(k)) wrong.push(`${k}: no page uses it`);
for (const l of translated) {
  const { wrong: bad, stale } = checkLanguage(l.code, l.texts, site);
  wrong.push(...bad);
  if (stale.length) console.log(`${l.code}: ${stale.length} to translate (npm run translate -- ${l.code} --site)`);
}
if (wrong.length) { console.error(wrong.join('\n')); process.exit(1); }

// --- Written, or checked.
const had = [...readdirSync(at('add-ons/'), { withFileTypes: true }).filter((d) => d.isDirectory() && !files[`add-ons/${d.name}/index.html`]).map((d) => `add-ons/${d.name}`),
  ...(existsSync(at('words/')) ? readdirSync(at('words/')).filter((f) => !files[`words/${f}`]).map((f) => `words/${f}`) : [])];
if (process.argv.includes('--check')) {
  const read = (p) => { try { return readFileSync(at(p), 'utf8').replace(/\r\n/g, '\n'); } catch { return ''; } };
  const old = [...Object.keys(files).filter((p) => read(p) !== files[p]), ...had];
  if (old.length) { console.error(`The site is out of date (${old.join(', ')}): node site/build.mjs`); process.exit(1); }
  console.log('The site is up to date');
} else {
  for (const d of had) rmSync(at(d), { recursive: true });
  for (const [p, text] of Object.entries(files)) { mkdirSync(new URL('.', at(p)), { recursive: true }); writeFileSync(at(p), text); }
  console.log(`${core.length} add-ons, ${examples.length} examples, ${langs.length} language packs; the site itself in ${translated.length + 1} languages`);
}
