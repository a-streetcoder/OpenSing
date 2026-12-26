// Translating OpenSing's language packs (docs/translating.md):
//   npm run translate                       how far each language is
//   npm run translate -- it                 writes translate-it.json: what is missing or out of date, for a translator, an
//                                           AI or a person, to fill in
//   npm run translate -- it --all           the same with every text, for someone to check them all
//   npm run translate -- it done.json       puts the filled-in texts in the pack. --person: a person wrote or checked them
//   npm run translate -- it --issues       writes translate-it.json from the open "Translation fix" issues, to read first
//   npm run translate -- ko --new Korean 한국어     starts a pack, and writes its translate-ko.json
//   --site with any of these: the words of the website (site/i18n) instead. -- it --site starts its file too.
import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { existsSync, mkdirSync, readdirSync, readFileSync, writeFileSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { IntlMessageFormat } from '../public/intl-messageformat.js';

// What a message needs: its values, and the forms of each plural.
export function needs(text, language) {
  const values = new Map(), wrong = [];
  const look = (parts) => {
    for (const p of parts) {
      if (p.type === 0 || p.type === 7) continue; // plain text, and # in a plural
      if (!values.has(p.value) || values.get(p.value) === 'value') values.set(p.value, p.type === 6 ? 'plural' : p.type === 5 ? `select ${Object.keys(p.options).sort()}` : 'value');
      if (p.type === 6) {
        const forms = new Intl.PluralRules(language, { type: p.pluralType }).resolvedOptions().pluralCategories;
        for (const f of forms) if (!p.options[f]) wrong.push(`{${p.value}} has no form "${f}"`);
        for (const f of Object.keys(p.options)) if (!f.startsWith('=') && !forms.includes(f)) wrong.push(`{${p.value}} has a form "${f}" that ${language} doesn't use`);
      }
      if (p.options) for (const o of Object.values(p.options)) look(o.value);
    }
  };
  look(new IntlMessageFormat(text, language, undefined, { ignoreTag: true }).getAst());
  return { values, wrong };
}

// The English a translation was made from: with its note, as a new note can change the right translation.
export const fingerprint = ({ text, note = '' }) => createHash('sha256').update(`${text}\n${note}`).digest('hex').slice(0, 8);

const tags = (text) => (text.match(/<\/?(?:b|em|a)>/g) ?? []).sort().join('');

// Everything wrong with a language's file, and which of its texts are to be translated (again).
export function checkLanguage(code, words, english) {
  const wrong = [], stale = Object.keys(english).filter((k) => !words[k]);
  for (const [key, w] of Object.entries(words)) {
    const say = (text) => wrong.push(`${code} ${key}: ${text}`);
    if (!english[key]) { say('not in en.json'); continue; }
    if (typeof w.text !== 'string' || !w.text) { say('no text'); continue; }
    if (!['ai', 'person'].includes(w.by)) say('"by" says who translated it: "ai" or "person"');
    if (!/^[0-9a-f]{8}$/.test(w.of)) say('"of" is the fingerprint of its English');
    if (english[key].text.includes('OpenSing') && !w.text.includes('OpenSing')) say('OpenSing keeps its name');
    if (tags(w.text) !== tags(english[key].text) && w.of === fingerprint(english[key])) say(`it needs the same tags as the English: ${tags(english[key].text) || 'none'}`);
    try {
      const mine = needs(w.text, code), theirs = needs(english[key].text, 'en');
      for (const x of mine.wrong) say(x);
      if (w.of !== fingerprint(english[key])) { stale.push(key); continue; } // the English changed: its values may have too
      for (const [v, kind] of theirs.values) if (!mine.values.has(v)) say(`{${v}} is missing`);
        else if (kind === 'plural' && mine.values.get(v) !== kind && new Intl.PluralRules(code).resolvedOptions().pluralCategories.length > 1) say(`{${v}} is a plural in English`);
        else if (kind.startsWith('select') && mine.values.get(v) !== kind) say(`{${v}} has other choices than in English`);
      for (const v of mine.values.keys()) if (!theirs.values.has(v)) say(`{${v}} isn't in the English`);
    } catch (e) { say(e.message); }
  }
  return { wrong, stale };
}

// The words that must be the same everywhere: a translator is given what the pack calls them.
const TERMS = ['mode.fast', 'mode.ultra', 'mode.standard', 'admin.song.again', 'admin.live', 'admin.songs', 'admin.sound', 'admin.addons', 'admin.settings', 'queue.title', 'requests.title', 'tv.upNext', 'mics.title', 'mics.ears', 'mics.outs', 'addons.markets', 'app.again', 'guest.tab.more'];
const RULES = ['Fill in "text" with the translation of "en". "note" says where it is and how long it may be; "was" is the translation before the English changed, or the one to check.',
  'OpenSing, StreetCoding, Modal, Cloudflare and the add-ons’ names stay as they are.',
  'Keep every {value} as it is. {n, plural, …} needs the forms of the language, and an apostrophe right before { is written twice.',
  'Write as a friend would at a party: short, plain and polite, for people who are not technical. The bananas are jokes: keep them funny.',
  'Use the words in "terms" for the same things.', 'Keep <b>, <em> and <a> around the same words, in the same order.'];

// The texts for a translator. all: also those that are fine.
export function todo(language, english, all) {
  const { stale } = checkLanguage(language.code, language.texts, english);
  return { code: language.code, name: language.name, rules: RULES,
    terms: Object.fromEntries(TERMS.filter((k) => english[k] && language.texts[k] && !stale.includes(k)).map((k) => [english[k].text, language.texts[k].text])),
    texts: Object.fromEntries((all ? Object.keys(english) : stale).map((k) => [k, { en: english[k].text, ...(english[k].note && { note: english[k].note }), ...(language.texts[k] && { was: language.texts[k].text }), of: fingerprint(english[k]), text: '' }])) };
}

// The pack with the filled-in texts, or what is wrong with them. One left empty stays as it was; with person, that says
// it was right. A person's text is never written over by an AI's: when its English changes, a person looks again.
export function fillIn(language, done, english, person) {
  const texts = { ...language.texts }, wrong = [], kept = [];
  if (done.code !== language.code) return { wrong: [`this is for ${done.code}, not ${language.code}`] };
  for (const [key, x] of Object.entries(done.texts ?? {})) {
    if (typeof x?.text !== 'string') { wrong.push(`${key}: it has no "text"`); continue; }
    const { of, was } = x, mine = texts[key], said = x.text.trim() || (person ? was : '');
    if (!said) continue;
    if (!english[key] || fingerprint(english[key]) !== of) { wrong.push(`${key}: its English changed after the file was written`); continue; }
    if (mine?.by === 'person' && !person) { kept.push(key); continue; }
    if (mine?.text !== was) { wrong.push(`${key}: its translation changed after the file was written`); continue; }
    texts[key] = { text: said, of, by: person ? 'person' : 'ai' };
  }
  for (const key of Object.keys(texts)) if (!english[key]) delete texts[key]; // nothing says it any more
  wrong.push(...checkLanguage(language.code, texts, english).wrong);
  // In en.json's order, so a change is easy to see.
  return { wrong, kept, language: { ...language, texts: Object.fromEntries(Object.keys(english).filter((k) => texts[k]).map((k) => [k, texts[k]])) } };
}

// The file with what people suggested (public/suggest.js, .github/ISSUE_TEMPLATE/translation.yml): for someone to read
// before it is put in the pack. The last suggestion for a text counts; those for a text there isn't are left out.
export function fromIssues(language, english, issues) {
  const all = todo(language, english, true), texts = {}, odd = [];
  for (const { number, body } of [...issues].sort((a, b) => a.number - b.number)) {
    const said = /^### Language\n+(?<Language>.*)\n+### Key\n+(?<Key>.*)\n[^]*?\n### Better words\n(?<better>[^]*)$/.exec((body ?? '').replaceAll('\r', '').trim())?.groups;
    if (said && said.Language.trim() !== language.code) continue;
    const key = said?.Key.trim(), text = said?.better.trim();
    if (!Object.hasOwn(all.texts, key) || !text || text === '_No response_') { odd.push(number); continue; }
    texts[key] = { ...all.texts[key], text, issue: number };
  }
  return { odd, file: { ...all, texts } };
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const here = path.dirname(fileURLToPath(import.meta.url)), app = JSON.parse(readFileSync(path.join(here, '../public/i18n/en.json'), 'utf8'));
  const args = process.argv.slice(2), flags = args.filter((a) => a.startsWith('--')), [code, ...rest] = args.filter((a) => !a.startsWith('--'));
  const site = flags.includes('--site'), folder = path.join(here, '../site/i18n'), english = site ? JSON.parse(readFileSync(path.join(folder, 'en.json'), 'utf8')) : app;
  const appPacks = readdirSync(here).map((n) => path.join(here, n, 'addon.json')).filter((f) => existsSync(f)).map((file) => ({ file, about: JSON.parse(readFileSync(file, 'utf8')) })).filter((p) => p.about.language);
  // The site's files are only the language: { code, name, texts }. A language it hasn't got yet starts from the app's pack.
  const packs = !site ? appPacks : appPacks.map((p) => { const { code, name } = p.about.language, file = path.join(folder, `${code}.json`); return { file, about: { name: `site/i18n/${code}.json`, version: '0.0.0', language: existsSync(file) ? JSON.parse(readFileSync(file, 'utf8')) : { code, name, texts: {} } } }; });
  const save = ({ file, about }) => writeFileSync(file, `${JSON.stringify(site ? about.language : about, null, 2).replace(/\{\n\s+"text": (.*),\n\s+"of": (.*),\n\s+"by": (.*)\n\s+\}/g, '{"text": $1, "of": $2, "by": $3}')}\n`);
  const stop = (why) => { console.error(why); process.exit(1); };
  const write = (pack) => {
    let out = todo(pack.about.language, english, flags.includes('--all'));
    if (site) out.terms = todo(appPacks.find((p) => p.about.language.code === out.code).about.language, app).terms;
    const file = `translate-${site ? 'site-' : ''}${pack.about.language.code}.json`;
    if (existsSync(file)) stop(`${file} is already here, maybe with work in it. Put it in the pack, or move it away first.`);
    if (flags.includes('--issues')) {
      const issues = JSON.parse(execFileSync('gh', ['issue', 'list', '--repo', 'a-streetcoder/OpenSing', '--label', 'translation', '--state', 'open', '--limit', '500', '--json', 'number,body'], { encoding: 'utf8', maxBuffer: 1e8 }));
      const { odd, file: theirs } = fromIssues(pack.about.language, english, issues);
      if (odd.length) console.log(`To look at by hand: #${odd.join(', #')}`);
      if (!Object.keys(theirs.texts).length) stop(`No suggestions for ${pack.about.language.code}.`);
      out = theirs;
    }
    writeFileSync(file, `${JSON.stringify(out, null, 2)}\n`);
    if (flags.includes('--issues')) return console.log(`${file}: ${Object.keys(out.texts).length} suggestions. Read them, take out what isn't better, then: npm run translate -- ${pack.about.language.code} ${file} --person`);
    console.log(`${file}: ${Object.keys(out.texts).length} texts. Fill in each "text", then: npm run translate -- ${pack.about.language.code} ${file}${site ? ' --site' : ''}`);
  };
  let pack = packs.find((p) => p.about.language.code === code);
  if (!code) {
    for (const { about: { language: l } } of packs) {
      const { stale } = checkLanguage(l.code, l.texts, english), by = (who) => Object.entries(l.texts).filter(([k, w]) => w.by === who && !stale.includes(k)).length;
      console.log(`${l.code.padEnd(8)} ${l.name}: ${by('person')} by a person, ${by('ai')} by an AI, ${stale.length} to translate`);
    }
  } else if (flags.includes('--new') && !site) {
    const [title, name] = rest;
    if (pack) stop(`There is a pack for ${code}: ${path.basename(path.dirname(pack.file))}`);
    if (!title || !name) stop('Say its name in English and as its speakers write it: npm run translate -- ko --new Korean 한국어');
    if (Intl.getCanonicalLocales(code)[0] !== code) stop(`${code} is written ${Intl.getCanonicalLocales(code)[0]}`);
    const folder = `language-${title.toLowerCase().replace(/[^a-z0-9]+/g, '-')}`;
    pack = { file: path.join(here, folder, 'addon.json'), about: { name: folder, title: /^[\p{Script=Latin}\s()]+$/u.test(name) ? name : `${name} (${title})`,
      description: `${title} for admin, the TV and the guests' phones. Translated by an AI, not yet checked by a native speaker.`,
      version: '0.9.0', category: 'languages', api: 1, opensing: '0.2.8', pack: true, language: { code, name, texts: {} } } };
    mkdirSync(path.dirname(pack.file));
    save(pack);
    write(pack);
  } else if (!pack) stop(`There is no pack for ${code}. To start one: npm run translate -- ${code} --new <its name in English> <its own name>`);
  else if (!rest.length) write(pack);
  else {
    const { wrong, kept, language } = fillIn(pack.about.language, JSON.parse(readFileSync(rest[0], 'utf8')), english, flags.includes('--person'));
    if (wrong.length) stop(`Nothing was changed.\n${wrong.join('\n')}`);
    const [major, minor] = pack.about.version.split('.');
    save({ file: pack.file, about: { ...pack.about, version: `${major}.${+minor + 1}.0`, language } });
    if (kept.length) console.log(`Kept, as a person wrote them: ${kept.join(', ')}`);
    console.log(`${pack.about.name}${site ? '' : ` ${major}.${+minor + 1}.0`}: ${checkLanguage(code, language.texts, english).stale.length} still to translate. Now run: node ${site ? 'site/build.mjs' : 'addons/market.mjs'}`);
  }
}
