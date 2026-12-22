// The words of the pages (public/i18n/*.json, docs/translating.md): each file is right, every key is there, and no
// English is written straight into a page.
// node test/i18n.check.mjs <page> lists what is left in one.
import assert from 'node:assert/strict';
import { existsSync, mkdtempSync, readdirSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { parse as parseJs } from 'acorn';
import { fullAncestor, simple } from 'acorn-walk';
import { parse as parseHtml, parseFragment } from 'parse5';
import { checkLanguage, fillIn, fingerprint, fromIssues, needs, todo } from '../addons/translate.mjs';
import { hostLang, inEnglish, inHosts, keepWords, question, readWords } from '../app/words.mjs';
import { PLACES, builtIn, languages, said, speak, suits, t, whose } from '../public/i18n.js';

const PUBLIC = path.join(path.dirname(fileURLToPath(import.meta.url)), '..', 'public');
const PAGES = ['index.html', 'tv.html', 'cast.html', 'admin.html', 'party.js', 'player.js', 'frames.js', 'suggest.js', '../app/loading.html'];
// Text that is the same in every language.
const EXCEPT = new Set(['OpenSing', 'OpenSing …', 'Space', 'OpenSing TV', 'Bearer …', 'Escape', 'Enter', 'Backspace', 'Electron', 'Mac', 'Safari', 'Chrome', 'Ctrl+K', '… ms', '…… dB',
  'Dry', 'Karaoke', 'Big hall', 'Long echo', 'Warm voice', 'Retro radio']); // the built-in presets' names in the code: shown through BUILT_IN

// The text in a page that someone would read or hear, and the keys it uses.
const readable = (s) => /\p{L}{2}/u.test(s) && !s.startsWith('<svg ') && !/^[…-]+(Out|Doing|Panel)$/.test(s) && !EXCEPT.has(s.trim());
const ATTRS = Object.values(PLACES), KEY_FOR = Object.fromEntries(Object.entries(PLACES).map(([key, a]) => [a, key]));
const PROPS = new Set(['textContent', 'innerText', 'innerHTML', 'placeholder', 'title', 'ariaLabel', 'alt', 'tip']);
const CALLS = { el: [1], button: [0, 2], status: [0, 1], say: [0], notice: [0, 1], alert: [0], confirm: [0] }; // the arguments people see
// Anywhere else in the code, a string that reads like a sentence or a label: "Up next", "Queue", "or add a song".
const PROSE = /^\P{L}*\p{Lu}\p{Ll}{2,}(?![\w-]*[-_\p{Lu}])|\p{Lu}\p{Ll}+.* |\p{Ll}{2,} \p{Ll}{2,} \p{Ll}/u;
const UNSEEN = new Set(['querySelector', 'querySelectorAll', 'closest', 'matches', 'warn', 'error', 'log', 'debug', 't', 'Error']); // nobody reads what these are given
export function readPage(source, html) {
  const text = [], uses = [], seen = new Set();
  const walk = (n, from = 0) => {
    const attrs = Object.fromEntries((n.attrs ?? []).map((a) => [a.name, a.value])), line = from + n.sourceCodeLocation?.startLine;
    const given = Object.keys(attrs).filter((a) => /^data-[a-z]+$/.test(a)).map((a) => a.slice(5)); // data-n="2": the {n} of its texts
    for (const [a, key] of Object.entries(attrs)) if ((a === 'data-i18n' || PLACES[a]) && !key.includes('…')) uses.push({ line, key, given, html: true });
    for (const a of ATTRS) if (attrs[a] && readable(attrs[a]) && !attrs[KEY_FOR[a]]) text.push({ line, text: attrs[a] });
    if (n.nodeName === 'style') return;
    for (const c of n.childNodes ?? []) {
      if (c.nodeName !== '#text') walk(c, from);
      else if (n.nodeName === 'script') { if (!attrs.src) script(c.value, c.sourceCodeLocation.startLine - 1); }
      else if (readable(c.value) && attrs['data-i18n'] === undefined) text.push({ line: from + c.sourceCodeLocation.startLine, text: c.value.trim() });
    }
  };
  const script = (code, from) => {
    const tree = parseJs(code, { ecmaVersion: 'latest', sourceType: 'module', locations: true, allowReturnOutsideFunction: true });
    const at = (n) => from + n.loc.start.line;
    // The strings a value can turn out to be, whichever way it goes. Not what is inside another call: t('key').
    const found = (n, looks = () => true) => {
      const words = n.type === 'TemplateLiteral' ? n.quasis.map((q) => q.value.cooked).join('…') : n.value;
      const piece = typeof words === 'string' && /^<(?!svg)[a-z]/.test(words); // of a page, made in the code
      if (typeof words !== 'string' || (!piece && (!readable(words) || !looks(words))) || seen.has(`${from} ${n.start}`)) return;
      seen.add(`${from} ${n.start}`);
      if (piece) { walk(parseFragment(words, { sourceCodeLocationInfo: true }), at(n) - 1); return; }
      text.push({ line: at(n), text: words });
    };
    const strings = (n, take = found) => {
      if (!n) return;
      const each = (x) => strings(x, take);
      if (n.type === 'Literal') take(n);
      else if (n.type === 'TemplateLiteral') { take(n); n.expressions.forEach(each); }
      else if (n.type === 'ConditionalExpression') { each(n.consequent); each(n.alternate); }
      else if (n.type === 'LogicalExpression') { if (n.operator !== '&&') each(n.left); each(n.right); }
      else if (n.type === 'BinaryExpression' && n.operator === '+') { each(n.left); each(n.right); }
      else if (n.type === 'ArrayExpression') n.elements.forEach(each);
      else if (n.type === 'MemberExpression' && n.object.type === 'ObjectExpression') n.object.properties.forEach((p) => each(p.value)); // { a: 'x', b: 'y' }[which]
    };
    const name = (n) => n.type === 'Identifier' ? n.name : n.type === 'MemberExpression' && !n.computed ? n.property.name : '';
    simple(tree, {
      AssignmentExpression(n) { if (PROPS.has(name(n.left))) strings(n.right); },
      Property(n) { if (!n.computed && PROPS.has(n.key.name)) strings(n.value); },
      CallExpression(n) {
        const f = name(n.callee), a = n.arguments;
        if (f === 't' && a[0]) {
          const given = !a[1] ? [] : a[1].type === 'ObjectExpression' && a[1].properties.every((p) => p.type === 'Property' && !p.computed) ? a[1].properties.map((p) => p.key.name ?? p.key.value) : null;
          strings(a[0], (k) => { if (typeof k.value === 'string') uses.push({ line: at(k), key: k.value, given }); });
        } else if (f === 'setAttribute' && ATTRS.includes(a[0]?.value)) strings(a[1]);
        else if (f === 'append' || f === 'replaceChildren' || f === 'prepend') a.forEach((x) => strings(x));
        else if (Object.hasOwn(CALLS, f)) for (const i of CALLS[f]) strings(a[i]);
      },
    });
    fullAncestor(tree, (n, _, above) => {
      if (n.type !== 'Literal' && n.type !== 'TemplateLiteral') return;
      if (!above.some((a) => (a.type === 'CallExpression' || a.type === 'NewExpression') && UNSEEN.has(name(a.callee)))) found(n, (s) => PROSE.test(s));
    });
  };
  if (!html) script(source, 0);
  else walk(parseHtml(source, { sourceCodeLocationInfo: true }));
  return { text, uses };
}

export function checkUses(where, uses, english) {
  const wrong = [];
  for (const { line, key, given, html } of uses) {
    if (!english[key]) { wrong.push(`${where}:${line} "${key}" isn't in en.json`); continue; }
    if (!given) continue;
    const { values } = needs(english[key].text, 'en');
    for (const v of values.keys()) if (!given.includes(v)) wrong.push(`${where}:${line} "${key}" needs {${v}}`);
    if (!html) for (const v of given) if (!values.has(v)) wrong.push(`${where}:${line} "${key}" has no {${v}}`);
  }
  return wrong;
}

if (process.argv[2]) {
  const f = process.argv[2];
  for (const { line, text } of readPage(readFileSync(path.join(PUBLIC, f), 'utf8'), f.endsWith('.html')).text) console.log(`public/${f}:${line}  ${text}`);
  process.exit();
}

// The check itself, on small pages first: what it must find, and what it must leave alone.
{
  const { text, uses } = readPage(`<p data-i18n="a.b">Old</p><p>Hello</p><input placeholder="Search" data-i18n-placeholder="a.c"><button aria-label="Close" data-tip="Go">×</button><style>p { color: red }</style>
<script>
const n = el('p', busy ? 'Working' : \`\${n} songs\`, 'note'); n.className = 'plain'; n.textContent = t('a.b', { n: 1 });
b.setAttribute('aria-label', 'Next' + x); b.setAttribute('role', 'button'); row.append('or', el('b', t(way === 'up' ? 'a.d' : 'a.e'), t({ on: 'a.f' }[way])));
console.warn('not for people'); Object.assign(b, { title: name || 'No name' }); location.hash = 'tab';
box.innerHTML = \`<p data-i18n="a.g" data-n="\${k}"></p><b>\${x} apples</b>\`; const all = [1].map((k) => \`<i data-i18n="a.h"></i>\`); const why = up ? 'Up next' : 'plain-id'; const STEPS = { a: 'Getting the audio' }; document.querySelector('#Big kbd one'); n.className = 'note wide'; b.type = 'ArrowDown';
</script>`, true);
  assert.deepEqual(text.map((x) => x.text).sort(), ['Hello', 'Close', 'Go', 'Working', '… songs', 'Next', 'or', 'No name', 'Up next', 'Getting the audio', '… apples'].sort());
  assert.deepEqual(text.find((x) => x.text === 'Next').line, 4, 'where it is in the file');
  assert.deepEqual(uses.map((x) => x.key).sort(), ['a.b', 'a.b', 'a.c', 'a.d', 'a.e', 'a.f', 'a.g', 'a.h']);
  assert.deepEqual(uses.find((x) => x.key === 'a.g').given, ['n']);
  const en = { 'a.b': { text: '{n, plural, one {# song} other {# songs}} by {who}' }, 'a.c': { text: 'Search' } };
  assert.deepEqual(checkUses('p', [{ line: 1, key: 'a.b', given: ['n', 'x'] }, { line: 2, key: 'no', given: [] }, { line: 3, key: 'a.b', given: null }], en),
    ['p:1 "a.b" needs {who}', 'p:1 "a.b" has no {x}', 'p:2 "no" isn\'t in en.json']);
  const of = fingerprint(en['a.b']), say = (code, text, more) => checkLanguage(code, { 'a.b': { text, of, by: 'ai', ...more } }, en);
  assert.deepEqual(say('it', '{n, plural, one {# canzone} many {# di canzoni} other {# canzoni}} di {who}'), { wrong: [], stale: ['a.c'] });
  assert.deepEqual(say('ja', '{who}の{n, plural, other {#曲}}').wrong, [], 'Japanese has one form');
  assert.match(say('it', '{n, plural, other {# canzoni}} di {who}').wrong.join(), /no form "one"/);
  assert.deepEqual(say('it', '{n} canzoni di {who}').wrong, ['it a.b: {n} is a plural in English']);
  assert.deepEqual(say('ja', '{who}の{n}曲').wrong, []);
  assert.equal(needs('{n, plural, one {{n} song} other {{n} songs}}', 'en').values.get('n'), 'plural', 'also when it is used again inside');
  assert.equal(say('it', '{n', { of: '00000000' }).wrong.length, 1, 'broken, and out of date');
  assert.match(say('it', 'x', { of: '' }).wrong.join(), /fingerprint/);
  assert.match(say('ja', '{n, plural, one {#} other {#}}').wrong.join(), /form "one" that ja doesn't use.*\{who\} is missing/);
  assert.equal(say('it', '{n, plural, one {# di {who}').wrong.length, 1, 'broken');
  assert.deepEqual(say('it', 'vecchia', { of: '00000000', by: 'person' }), { wrong: [], stale: ['a.c', 'a.b'] }, 'a person’s translation is kept, and marked');
  // The translator's file, and putting it back (addons/translate.mjs).
  const [by, old] = [en['a.b'], { code: 'ja', name: '日本語', texts: { 'a.b': { text: '{who}の{n}曲', of: '00000000', by: 'person' }, 'a.c': { text: '検索', of: fingerprint(en['a.c']), by: 'person' }, 'a.gone': { text: 'x', of, by: 'ai' } } }];
  const file = todo(old, en);
  assert.deepEqual(file.texts, { 'a.b': { en: by.text, was: '{who}の{n}曲', of, text: '' } }, 'only what is out of date');
  assert.deepEqual(Object.keys(todo(old, en, true).texts), ['a.b', 'a.c'], 'or all of it');
  assert.deepEqual(fillIn(old, file, en).language.texts, { 'a.b': old.texts['a.b'], 'a.c': old.texts['a.c'] }, 'nothing filled in: nothing changed, and what nothing says goes');
  file.texts['a.b'].text = '{who}さんの{n}曲';
  const byAi = { ...old, texts: { ...old.texts, 'a.b': { ...old.texts['a.b'], by: 'ai' } } };
  assert.deepEqual(fillIn(byAi, file, en).language.texts['a.b'], { text: '{who}さんの{n}曲', of, by: 'ai' });
  assert.deepEqual([fillIn(old, file, en).kept, fillIn(old, file, en).language.texts['a.b']], [['a.b'], old.texts['a.b']], 'a person’s, also when its English changed');
  assert.match(fillIn({ ...byAi, texts: { 'a.b': { ...byAi.texts['a.b'], text: '{n}と{who}' } } }, file, en, true).wrong.join(), /translation changed after/, 'corrected meanwhile');
  assert.match(fillIn(old, { code: 'ja', texts: { 'a.b': 'x' } }, en).wrong.join(), /no "text"/);
  const again = { code: 'ja', texts: { 'a.c': { text: 'さがす', was: '検索', of: fingerprint(en['a.c']) } } };
  assert.deepEqual([fillIn(old, again, en).kept, fillIn(old, again, en).language.texts['a.c'].text], [['a.c'], '検索'], 'a person’s text isn’t written over by an AI’s');
  assert.equal(fillIn(old, again, en, true).language.texts['a.c'].text, 'さがす', 'a person may');
  again.texts['a.c'].text = '';
  assert.equal(fillIn({ ...old, texts: { 'a.c': { ...old.texts['a.c'], by: 'ai' } } }, again, en, true).language.texts['a.c'].by, 'person', 'left empty by a person: it was right');
  file.texts['a.b'].text = '{who}の曲';
  assert.match(fillIn(byAi, file, en).wrong.join(), /\{n\} is missing/);
  assert.match(fillIn(old, { ...file, code: 'it' }, en).wrong.join(), /this is for it/);
  assert.match(fillIn(old, { code: 'ja', texts: { 'a.c': { text: 'x', of: '00000000' } } }, en).wrong.join(), /English changed/);
  const issue = (number, key, better, language = 'ja') => ({ number, body: `### Language\r\n\r\n${language}\r\n\r\n### Key\r\n\r\n${key}\r\n\r\n### Words now\r\n\r\nx\r\n\r\n### Better words\r\n\r\n${better}` });
  const { odd, file: theirs } = fromIssues(old, en, [issue(9, 'a.c', 'さがす'), issue(4, 'a.c', '検\n\n### Key\n\na.b'), issue(5, 'a.b', 'x', 'it'), issue(6, '_No response_', 'x'), { number: 7, body: null }]);
  assert.deepEqual([odd, Object.keys(theirs.texts), theirs.texts['a.c'].text, theirs.texts['a.c'].issue], [[6, 7], ['a.c'], 'さがす', 9]);
  assert.equal(fillIn(old, theirs, en, true).language.texts['a.c'].text, 'さがす');
  assert.notEqual(fingerprint({ text: 'Up', note: 'your turn' }), fingerprint({ text: 'Up' }));
}

// The pages' side (public/i18n.js), with files of its own: which language, falling back, and the pretend one.
{
  const files = { languages: { it: { name: 'Italiano', stamp: 1 }, 'pt-BR': {}, 'zh-Hans': {}, 'zh-Hant': {}, fil: {}, th: {} },
    en: { hi: { text: "It's {name}" }, n: { text: '{n, plural, =0 {none} one {# song} other {# songs}}' }, only: { text: 'Only <b> English' }, off: { text: 'Fine {x}' }, brand: { text: 'OpenSing sings' }, 'list.italy': { text: 'Italy' } },
    it: { hi: 'Ecco {name}', n: '{n, plural, =0 {niente} one {# canzone} many {# di canzoni} other {# canzoni}}', off: 'Male {y}', brand: '{x, select, no {OpenSing} other {BananaSing}}', 'list.italy': 'Italia' } };
  globalThis.fetch = async (url) => { const f = files[path.basename(url.pathname, '.json')]; return { ok: !!f, status: 404, json: async () => f }; };
  globalThis.document = { documentElement: {}, querySelectorAll: () => [] };
  const warned = [], warn = console.warn;
  console.warn = (m, ...more) => warned.push([m, ...more].join(' '));
  const have = ['en', ...Object.keys(files.languages)];
  for (const [wanted, code] of Object.entries({ 'it-CH': 'it', 'pt-PT': 'pt-BR', 'zh-TW': 'zh-Hant', 'zh-HK': 'zh-Hant', 'zh-CN': 'zh-Hans', zh: 'zh-Hans', tl: 'fil', 'xx-!': 'en', 'de-DE': 'en' })) assert.equal(suits([wanted], have), code, wanted);
  assert.equal(suits(['de', 'it'], have), 'it', 'the next one they know');
  const all = fetch, timer = setTimeout;
  let refused = 0;
  globalThis.fetch = async (url) => (refused++ < 2 ? { ok: false, status: 503 } : all(url));
  globalThis.setTimeout = (f) => timer(f, 1);
  assert.equal(await speak(['en-GB']), 'en', 'the English is asked for until it comes');
  [globalThis.fetch, globalThis.setTimeout] = [all, timer];
  assert.equal(t('hi', { name: '{Al} <b>' }), "It's {Al} <b>");
  assert.deepEqual([0, 1, 1200].map((n) => t('n', { n })), ['none', '1 song', '1,200 songs']);
  // The party's messages: a key and its values are said, and all else is left as it came.
  assert.deepEqual(JSON.parse('{"text":{"code":"n","n":1},"step":"An add-on’s words","party":{"code":"BANANA"}}', (_, v) => said(v)), { text: '1 song', step: 'An add-on’s words', party: { code: 'BANANA' } });
  // An add-on's own words bring their English, for a language that hasn't got them or has them broken.
  files.it['addon.votes.n'] = '{n, plural, one {# voto} many {# di voti} other {# voti}}';
  files.it['addon.votes.bad'] = '{n';
  const its = (key, more) => said({ code: `addon.votes.${key}`, en: '{n, plural, one {# vote} other {# votes}}', n: 2, ...more });
  assert.deepEqual([its('n'), its('n', { n: 1 }), its('n', { most: 3 }), its('n', { en: '{nn', most: 2 }), its('n', { en: 'a\nb', lines: 1 })], ['2 votes', '1 vote', '2 v', '{n', 'a']);
  assert.equal(await speak(['it-IT']), 'it');
  assert.deepEqual([its('n'), its('bad'), its('gone')], ['2 voti', '2 votes', '2 votes']);
  assert.equal(document.documentElement.lang, 'it');
  assert.equal(t('n', { n: 2 }), '2 canzoni');
  assert.deepEqual(['Italy', 'My Italy', 'Only <b> English'].map((x) => builtIn('list', x)), ['Italia', 'My Italy', 'Only <b> English'], 'only what came with OpenSing');
  assert.equal(t('only'), 'Only <b> English', 'not translated yet');
  assert.equal(t('off', { x: 1 }), 'Fine 1', 'a broken translation is shown in English');
  assert.equal(t('brand', { x: 1 }), 'OpenSing sings', 'OpenSing keeps its name');
  assert.deepEqual(['Ecco Al (2)', ' 3 di\n canzoni ', '1 canzone', 'Ann', 'Italia'].map((x) => whose(x)?.key), ['hi', 'n', 'n', undefined, 'list.italy'], 'whose words these are');
  assert.deepEqual(['Ecco Giovanni Battista', 'x'.repeat(701)].map(whose), [null, null], 'mostly someone’s own words');
  assert.deepEqual(whose('Ecco Al'), { language: 'it', key: 'hi', english: "It's {name}", now: 'Ecco {name}' }, 'without the name in them');
  assert.equal(languages.it.name, 'Italiano');
  assert.equal(t('nothing'), 'nothing');
  assert.equal(await speak(['en-XA']), 'en-XA');
  assert.match(t('n', { n: 5 }), /^\[5 šöñgš ~{3}\]$/);
  assert.match(t('hi', { name: 'Al' }), /^\[Ît'š Al ~+\]$/, 'names stay as they are');
  assert.equal(await speak(['th']), 'en', 'a language whose file can’t be had');
  assert.equal(warned.length, 4, warned.join('\n'));
  // A slow language chosen before a quick one doesn't come out on top.
  const quick = fetch;
  globalThis.fetch = async (url) => { if (/languages\/it$/.test(url.pathname)) await new Promise((r) => { setTimeout(r, 50); }); return quick(url); };
  const slow = speak(['it']);
  await speak(['pt-BR']).catch(() => {});
  await speak(['en']);
  await slow;
  assert.equal(document.documentElement.lang, 'en');
  files.languages = undefined;
  assert.equal(await speak(['it']), 'en', 'without the list of languages, English');
  assert.equal(t('hi', { name: 'Al' }), "It's Al");
  // Every sentence of our own packs is found by its words: itself, or another that says the same.
  const real = JSON.parse(readFileSync(new URL('../public/i18n/en.json', import.meta.url), 'utf8'));
  for (const name of ['italian', 'japanese']) {
    const { language } = JSON.parse(readFileSync(new URL(`../addons/language-${name}/addon.json`, import.meta.url), 'utf8'));
    const texts = Object.fromEntries(Object.entries(language.texts).map(([k, w]) => [k, w.text]));
    globalThis.fetch = async (url) => Response.json(/en\.json/.test(url) ? real : /languages\/./.test(url) ? texts : { [language.code]: { name: language.name, stamp: 1 } });
    const own = await import(`../public/i18n.js?${name}`);
    assert.equal(await own.speak([language.code]), language.code);
    const found = Object.values(texts).filter((w) => /\p{L}{2}/u.test(w.replace(/\{\w+\}/g, '')) && !/plural|select/.test(w)).map((w) => [w, own.whose(w.replaceAll("''", "'").replace(/\{\w+\}/g, '7'))?.now]);
    assert.deepEqual(found.filter(([, now]) => !now), [], 'found by its words');
    const others = found.filter(([w, now]) => now !== w);
    assert.ok(others.length < 12, `another sentence with the same words: ${others.join(' | ')}`);
  }
  console.warn = warn;
}

// The app's side (app/words.mjs): what admin handed over, kept for the next start. English for what isn't right.
{
  const dir = mkdtempSync(path.join(tmpdir(), 'opensing-words-')), file = path.join(dir, 'words.json');
  readWords(file);
  assert.deepEqual([hostLang(), inHosts({ code: 'app.starting' })], ['en', 'Starting the party…'], 'none yet');
  keepWords(file, { lang: 'it', texts: { 'app.starting': 'Si parte…', 'app.again': 'Di nuovo {x}', 'app.failed': 'BananaSing è giù', 'app.log': '{text} Vedi {where}.', 'app.stopped': 'Ferma', 'guest.cancel': 'No', 'app.nothing': 'x', 'app.ready': 7 } });
  assert.equal(question({ code: 'app.starting' }), 'Si parte… (Starting the party…)', 'someone else’s translation');
  const kept = readFileSync(file, 'utf8');
  keepWords(file, { sure: true, lang: 'it', texts: { 'app.starting': 'Via!', 'app.log': '{text} {text} {where}' } });
  assert.equal(question({ code: 'app.starting' }), 'Via!');
  assert.equal(inHosts({ code: 'app.log', text: 'a', where: 'b' }), 'a The full log is in b.', 'a value twice');
  writeFileSync(file, kept);
  readWords(file);
  assert.equal(inHosts({ code: 'app.starting' }), 'Si parte…');
  assert.equal(inHosts({ code: 'app.log', text: { code: 'app.stopped', number: 3 }, where: 'C:/{a}' }), 'It stopped with code 3. Your songs and queue are safe. Vedi C:/{a}.', 'one in another');
  assert.deepEqual(['app.again', 'app.failed', 'app.ready', 'guest.cancel'].map((code) => inHosts({ code })), ['Start again', 'OpenSing couldn’t start', 'Getting ready…', 'Cancel'], 'a value there isn’t, the name lost, no text, not the app’s');
  assert.equal(inEnglish({ code: 'app.starting' }), 'Starting the party…', 'the log stays in English');
  assert.equal(inHosts('disk full'), 'disk full');
  keepWords(file, { lang: 'en', texts: {} });
  assert.equal(inHosts({ code: 'app.starting' }), 'Starting the party…', 'the pack is gone');
  keepWords(file, { lang: 'it', texts: { 'app.again': 'Di nuovo' } });
  writeFileSync(file, '{');
  readWords(file);
  assert.equal(inHosts({ code: 'app.again' }), 'Start again');
  rmSync(dir, { recursive: true });
}

// The files there are, and the pages.
const read = (f) => JSON.parse(readFileSync(path.join(PUBLIC, 'i18n', f), 'utf8'));
const english = read('en.json'), wrong = [];
for (const [key, { text }] of Object.entries(english)) {
  if (!/^[a-z][a-zA-Z0-9]*(\.[a-zA-Z0-9]+)+$/.test(key)) wrong.push(`en ${key}: a key is like guest.queue.empty`);
  try { wrong.push(...needs(text, 'en').wrong.map((x) => `en ${key}: ${x}`)); } catch (e) { wrong.push(`en ${key}: ${e.message}`); }
}
for (const f of readdirSync(path.join(PUBLIC, 'i18n'))) if (f !== 'en.json') wrong.push(`public/i18n/${f}: only English is built in. A language is a pack, in addons/`);
const ADDONS = path.join(PUBLIC, '../addons');
for (const name of readdirSync(ADDONS).filter((n) => existsSync(path.join(ADDONS, n, 'addon.json')))) {
  const { language } = JSON.parse(readFileSync(path.join(ADDONS, name, 'addon.json'), 'utf8'));
  const own = path.join(ADDONS, name, 'i18n'); // an add-on's own words (docs/addons.md): every one used, and right in each language
  if (existsSync(own)) {
    const file = (f) => JSON.parse(readFileSync(path.join(own, f), 'utf8')), its = file('en.json');
    for (const [key, { text }] of Object.entries(its)) try { wrong.push(...needs(text, 'en').wrong.map((x) => `${name} ${key}: ${x}`)); } catch (e) { wrong.push(`${name} ${key}: ${e.message}`); }
    for (const f of readdirSync(own).filter((x) => x !== 'en.json')) {
      const { wrong: bad, stale } = checkLanguage(f.replace('.json', ''), file(f), its);
      wrong.push(...bad.map((x) => `${name}: ${x}`), ...stale.map((k) => `${name} ${f}: ${k} is to translate`));
    }
  }
  if (!language) continue;
  if (Intl.getCanonicalLocales(language.code)[0] !== language.code) wrong.push(`${name}: ${language.code} is written ${Intl.getCanonicalLocales(language.code)[0]}`);
  const its = checkLanguage(language.code, language.texts, english);
  wrong.push(...its.wrong.map((x) => `${name}: ${x}`));
  if (its.stale.length) console.log(`${name}: ${its.stale.length} to translate`);
}
const sources = [];
for (const f of PAGES) {
  const source = readFileSync(path.join(PUBLIC, f), 'utf8'), { text, uses } = readPage(source, f.endsWith('.html'));
  sources.push(source);
  wrong.push(...checkUses(`public/${f}`, uses, english));
  wrong.push(...text.map((x) => `public/${f}:${x.line} "${x.text}" is written in the page: put it in en.json`));
}
// What the party, the player and the helper say for people: { code: 'key', ...values } and Said("key", value=...).
const inJs = (source) => {
  const uses = [];
  simple(parseJs(source, { ecmaVersion: 'latest', sourceType: 'module', locations: true }), { ObjectExpression(n) {
    const code = n.properties.find((p) => p.key?.name === 'code')?.value;
    for (const c of code?.type === 'ConditionalExpression' ? [code.consequent, code.alternate] : [code]) {
      if (typeof c?.value === 'string' && /^\w+(\.\w+)+$/.test(c.value)) uses.push({ line: n.loc.start.line, key: c.value, given: n.properties.map((p) => p.key.name).filter((k) => k !== 'code') });
    }
  } });
  return uses;
};
assert.deepEqual(inJs("x = { code: y ? 'a.b' : 'a.c', n }; z = { code: 'ABC' }").map((u) => [u.key, u.given]), [['a.b', ['n']], ['a.c', ['n']]]);
const inPython = (source) => [...source.matchAll(/\bSaid\("([\w.]+)"/g)].map((m) => {
  let end = m.index + 4, depth = 0;
  do { depth += { '(': 1, ')': -1 }[source[end]] ?? 0; end++; } while (depth && end < source.length);
  return { line: source.slice(0, m.index).split('\n').length, key: m[1], given: [...source.slice(m.index, end).matchAll(/, (\w+)=(?!=)/g)].map((x) => x[1]) };
});
assert.deepEqual(inPython('x\nraise E(Said("a.b", n=max(1, round(x["l"] / 60)), who=y))'), [{ line: 2, key: 'a.b', given: ['n', 'who'] }]);
const ROOT = path.join(PUBLIC, '..');
for (const f of ['src/index.js', 'public/player.js', 'app/addons.mjs', 'app/main.mjs', ...readdirSync(path.join(ROOT, 'helper')).filter((x) => x.endsWith('.py')).map((x) => `helper/${x}`)]) {
  const source = readFileSync(path.join(ROOT, f), 'utf8');
  sources.push(source);
  wrong.push(...checkUses(f, f.endsWith('.py') ? inPython(source) : inJs(source), english));
}
// What helper/libraries.py says that the app knows by its English (app/words.mjs, known).
const LIBRARIES = readFileSync(path.join(ROOT, 'helper/libraries.py'), 'utf8');
for (const k of ['addons.libs.getting', 'addons.libs.noBuild']) if (!LIBRARIES.includes(`"${english[k].text}"`)) wrong.push(`helper/libraries.py doesn't say ${k}`);
const MODES = ['standard', 'fast', 'ultra'].map((m) => `song.noModel.${m}`); // Said(f"song.noModel.{mode}")
for (const k of MODES) if (!english[k]) wrong.push(`helper/make.py: "${k}" isn't in en.json`);
// Known by their English (public/i18n.js, builtIn): the first lists' names, and what each add-on here does.
const LISTS = Object.keys(JSON.parse(readFileSync(path.join(ROOT, 'src/lists.json'), 'utf8')));
const DOES = JSON.parse(readFileSync(path.join(ROOT, 'addons.json'), 'utf8')).addons.map((a) => a.description);
for (const [kind, texts] of [['list.', LISTS], ['market.', DOES]]) {
  const keys = Object.keys(english).filter((k) => k.startsWith(kind));
  for (const x of texts) if (!keys.some((k) => english[k].text === x)) wrong.push(`en.json has no ${kind}* for "${x.slice(0, 60)}"`);
  for (const k of keys) if (!texts.includes(english[k].text)) wrong.push(`en ${k}: nothing has this text now`);
}
for (const key of Object.keys(english)) if (!MODES.includes(key) && !/^(list|market)\./.test(key) && !sources.some((s) => new RegExp(`['"\`]${key.replaceAll('.', '\\.')}['"\`]`).test(s))) wrong.push(`en ${key}: nothing uses it`);
assert.deepEqual(wrong, []);
console.log('i18n: ok');
