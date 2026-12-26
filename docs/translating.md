# Translating OpenSing

Every sentence of OpenSing is in `public/i18n/en.json`, once. Every other language is a
[language pack](addons.md#a-language), an add-on with no code, in a folder of `addons` such as
`addons/language-italian`.

## Helping

A language says **Beta** in the menus while a native speaker hasn't checked it: an AI translated it. You can help
without knowing how to program.

- **One sentence is off?** Press **Suggest a fix** under the menu of languages, press **Pick** when you are at the
  sentence, and tap it. GitHub opens with all but the better words filled in. You need a (free) GitHub account. Names of
  singers and songs are never sent. Without OpenSing at hand,
  [write it here](https://github.com/a-streetcoder/OpenSing/issues/new?template=translation.yml).
- **You'd like to check a whole language?** Open an issue and say which. You get a file with every sentence: the English, where
  it is, and the translation. Write the better one where it needs it, and leave the rest empty.

An add-on's own words come with the add-on, in its `i18n` folder:
[Your words in other languages](addons.md#your-words-in-other-languages).

## The commands

```
npm run translate                      how far each language is
npm run translate -- it                writes translate-it.json: what is missing or out of date
npm run translate -- it --all          the same with every sentence, for a check of the whole language
npm run translate -- it translate-it.json            puts the filled-in file in the pack
npm run translate -- it translate-it.json --person   the same, when a person wrote or checked it
npm run translate -- it --issues       writes translate-it.json from the "Translation fix" issues, for you to read
npm run translate -- ko --new Korean 한국어          starts a pack for a new language
```

The file has all a translator needs, an AI or a person: the rules, the pack's own words for things that must be the same
everywhere (`terms`), and for each sentence the English, a note and the old translation. Give the whole file to the
translator and put back what they return. A mistake, such as a lost `{value}` or a missing plural form, is refused and
nothing changes. No service or key is needed. Only `--issues` needs something: the
[GitHub command](https://cli.github.com), signed in.

- With `--person`, a sentence left empty was right as it was, and is marked as checked.
- A person's translation is only ever replaced by a person's. When its English changes, it is listed again for a person
  to look at, and shown until then.
- After putting a file in, run `node addons/market.mjs`. It needs the helper's Python (`helper/.venv`). A new
  pack's description also goes in `en.json`, as `market.languageKorean`: the check says so.

A language loses **Beta** when no more than a tenth of its sentences are waiting for a person's check, missing, or out of
date. It gets it back when more than that are.

## The files

`en.json` is the English. `note` is for the translator: where the text is, and how long it may be.

```json
"guest.queue.count": { "text": "{n, plural, one {# song} other {# songs}}", "note": "Above the queue on a phone. Short." }
```

A pack's `addon.json` has the same keys, under `language`. A key that isn't there is shown in English.

```json
"language": { "code": "it", "name": "Italiano", "texts": {
"guest.queue.count": { "text": "{n, plural, one {# canzone} many {# di canzoni} other {# canzoni}}", "of": "1a2b3c4d", "by": "ai" }
} }
```

- `text` is an [ICU message](https://unicode-org.github.io/icu/userguide/format_parse/messages/). Keep each `{value}`
  as it is, and give the plural forms your language has. An apostrophe right before a `{` is written twice.
- `of` is a fingerprint of the English text and note it was made from. When those change, the check says it is to be
  translated again. The old one is shown until then.
- `by` is `"ai"` or `"person"`. A person's translation is never written over.

`code` is like `it`, `fil`, `zh-Hans`, `zh-Hant` or `pt-BR`. `name` is how the language calls itself.

A pack changes sentences and nothing else: OpenSing's name, logo, colours and layout aren't texts, and a sentence with
"OpenSing" in it is shown in English if the translation leaves the name out.

## The website

The words of opensing.app are in `site/i18n`: `en.json` in the same form as the app's, and a file for each language with
only `code`, `name` and `texts`. They aren't in the packs, so a new sentence on the website is no update for a host. What
the add-ons do and use is taken from the packs.

```
npm run translate -- it --site                           writes translate-site-it.json (the first time, all of it)
npm run translate -- it translate-site-it.json --site    puts it in site/i18n/it.json
node site/build.mjs                                      puts the English in the pages, and the rest where the Worker reads it
```

- In a page of the site an element says its key: `data-i18n="site.home.pitch"`. What is inside it is written by the build.
  Its attributes are `data-i18n-aria`, `data-i18n-placeholder` and `data-i18n-content`, its values `data-v`.
- A text can have `<b>`, `<em>` and `<a>`: a translation needs the same ones. Where the links go is in the page (`data-a`).
- No plurals there: only `{values}`.
- Each language has its own address, such as `opensing.app/it/`. Who comes to one without a language gets the one they chose
  in the menu, else their browser's, else, when that is only English as it comes from the factory, their country's
  (`site/words.mjs`).

## Who sees which language

A guest's phone uses its own language if the host has its pack, or the one chosen where they enter their name. The TV
and admin use the host's choice (Settings, Language), or else the language of the computer OpenSing runs on. After a
change of language admin draws again what its script wrote (`inHostsWords` in `admin.html`): a new text that isn't drawn
with every state belongs there too.

## In a page

```js
import { speak, t } from '/i18n.js';
await speak(navigator.languages);                    // a page in the host's language: hostSpeaks(redraw), called with each state
box.textContent = t('guest.queue.count', { n: 3 });
```

In HTML: `data-i18n="key"` for an element's text, `data-i18n-placeholder`, `data-i18n-aria` and `data-i18n-tip` for its
attributes. Write whole sentences with values in them, never a sentence put together from pieces: other languages put
the words in another order.

`speak(['en-XA'])` is a pretend language: accents on every letter, and 40% longer. Text without accents isn't in
`en.json` yet, and text that doesn't fit won't fit in German either.

## The check

`node test/i18n.check.mjs` (part of `npm run check`) looks for missing keys and values, wrong plural forms, broken
messages, keys no page uses, and English written straight into a page. `node test/i18n.check.mjs index.html` lists what
one page has of that.

## What the party and the helper say

`src/index.js`, the player and the helper don't write sentences for people. They send a key of `en.json` with its values,
and each page says it in its own language:

- `{ code: 'guest.full', n: 5 }` in JavaScript, wherever the message had a text (`text`, `error`, `step`);
- `Said("song.savedTooBig", file=name)` in Python (`helper/make.py`). It is also the English sentence, for the log.

`party.js` puts the words in as a message arrives. An add-on's own words are plain text, and are shown as they are. A detail
that isn't for everyone (an error's own text) goes in a value, such as `why`, and stays in English.
