// Suggest a fix: words that sound wrong in a Beta language are picked where they are, and a GitHub issue opens with all
// but the better ones filled in (.github/ISSUE_TEMPLATE/translation.yml, docs/translating.md). It carries OpenSing's own
// sentence with its {values}, never what is in them: no singer's name leaves the page.
import { button, el } from './party.js';
import { PLACES, sentence, translate, whose } from './i18n.js';

const ISSUES = 'https://github.com/a-streetcoder/OpenSing/issues/new';
let bar, picking = false;
// The line, above everything: in the dialog that is open, as the page behind it can't be pressed.
const show = (key) => {
  if (key) bar.firstChild.dataset.i18n = key;
  translate(bar);
  const home = [...document.querySelectorAll('dialog:modal')].at(-1) ?? document.body;
  if (bar.parentNode !== home) home.append(bar);
  bar.showPopover();
};
// While picking the line is away, so it covers no words, and the page has a frame.
const pick = (on) => { picking = on; document.documentElement.classList.toggle('picking', on); if (on) bar.hidePopover(); };

// OpenSing's sentence at a place on the page: the key the page gives it, or else the one with its words.
function at(place) {
  for (let n = place, up = 0; n && up < 3; n = n.parentElement, up++) {
    const key = n.dataset.i18n ?? Object.keys(PLACES).map((p) => n.getAttribute(p)).find(Boolean);
    const found = key ? sentence(key) : whose([...n.childNodes].filter((c) => c.nodeType === 3).map((c) => c.data).join(' ')) ?? (up ? null : whose(n.textContent));
    if (found) return found;
  }
  return null;
}

// While picking, a press chooses words and does nothing else.
for (const type of ['pointerdown', 'mousedown', 'click']) {
  document.addEventListener(type, (e) => {
    if (!picking) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    if (type !== 'click') return;
    pick(false);
    const found = at(e.target);
    show(found ? 'language.fix.sent' : 'language.fix.none');
    if (found) open(`${ISSUES}?${new URLSearchParams({ template: 'translation.yml', title: `${found.language}: ${found.key}`, language: found.language, key: found.key, english: found.english, now: found.now })}`, '_blank', 'noopener');
  }, true);
}
window.addEventListener('keydown', (e) => {
  if (!picking || e.key !== 'Escape') return;
  e.preventDefault();
  e.stopImmediatePropagation();
  pick(false);
  show('language.fix.how');
}, true);
// A dialog that opens or closes meanwhile.
document.addEventListener('toggle', (e) => { if (bar?.matches(':popover-open') && e.target.tagName === 'DIALOG') show(); }, true);

export function suggestFixes() {
  if (!bar) {
    const go = button('', () => pick(true)), done = button('', () => bar.hidePopover());
    go.dataset.i18n = 'language.fix.pick';
    done.dataset.i18n = 'language.fix.done';
    go.className = 'primary';
    bar = el('div');
    bar.id = 'suggesting';
    bar.popover = 'manual'; // there while the reader looks for the words
    bar.append(el('p'), go, done);
    bar.firstChild.setAttribute('role', 'status');
  }
  show('language.fix.how');
  bar.querySelector('button').focus();
}
