// Suggest a fix: words that sound wrong in a Beta language are picked where they are, and a GitHub issue opens with all
// but the better ones filled in (.github/ISSUE_TEMPLATE/translation.yml, docs/translating.md). It carries OpenSing's own
// sentence with its {values}, never what is in them: no singer's name leaves the page.
import { button, el } from './party.js';
import { translate, whose } from './i18n.js';

const ISSUES = 'https://github.com/a-streetcoder/OpenSing/issues/new';
let bar, picking = false;
const tell = (key) => { bar.firstChild.dataset.i18n = key; translate(bar); };
const pick = (on) => { picking = on; document.documentElement.classList.toggle('picking', on); };

// OpenSing's sentence at a place on the page: its own, or the nearest one around it.
function sentence(at) {
  for (let n = at, up = 0; n && up < 4; n = n.parentElement, up++) {
    const own = [...n.childNodes].filter((c) => c.nodeType === 3).map((c) => c.data).join(' ');
    for (const text of [own, n.textContent, n.placeholder, n.getAttribute('aria-label'), n.dataset.tip, n.title]) {
      const found = text && whose(text);
      if (found) return found;
    }
  }
  return null;
}

// While picking, a press chooses words and does nothing else.
for (const type of ['pointerdown', 'mousedown', 'click']) {
  document.addEventListener(type, (e) => {
    if (!picking || bar.contains(e.target)) return;
    e.preventDefault();
    e.stopImmediatePropagation();
    if (type !== 'click') return;
    pick(false);
    const found = sentence(e.target);
    tell(found ? 'language.fix.sent' : 'language.fix.none');
    if (found) open(`${ISSUES}?${new URLSearchParams({ template: 'translation.yml', title: `${found.language}: ${found.key}`, language: found.language, key: found.key, english: found.english, now: found.now })}`, '_blank', 'noopener');
  }, true);
}

export function suggestFixes() {
  if (!bar) {
    const go = button('', () => { tell('language.fix.tap'); pick(true); }), done = button('', () => { pick(false); bar.hidePopover(); });
    go.dataset.i18n = 'language.fix.pick';
    done.dataset.i18n = 'language.fix.done';
    go.className = 'primary';
    bar = el('div');
    bar.id = 'suggesting';
    bar.popover = 'manual'; // above everything, and there while the reader looks for the words
    bar.append(el('p'), go, done);
    bar.firstChild.setAttribute('role', 'status');
    document.body.append(bar);
  }
  tell('language.fix.how');
  bar.showPopover();
}
