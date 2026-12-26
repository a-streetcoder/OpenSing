// The site's languages (site/words.mjs): who gets which, and how a text goes into a page.
import assert from 'node:assert/strict';
import { attr, choose, html, local } from '../site/words.mjs';

const have = ['it', 'zh-Hant', 'zh-Hans', 'pt-BR', 'de', 'hi', 'ja'], who = (accept, country, chosen) => choose({ accept, country, chosen, have });
assert.equal(who('it-IT,it;q=0.9,en;q=0.8', 'GB'), 'it', 'the browser says Italian');
assert.equal(who('en-US,en;q=0.9', 'IT'), 'it', 'a browser nobody set, in Italy');
assert.equal(who('en-GB,en;q=0.9', 'IT'), 'en', 'British English was meant');
assert.equal(who('en-US,en;q=0.9', 'IN'), 'en', 'English is an everyday choice there');
assert.equal(who('en-US,en;q=0.9', 'CH'), 'en', 'more than one language there');
assert.equal(who('it-IT', 'IT', 'en'), 'en', 'chosen in the menu');
assert.equal(who('en-GB', 'GB', 'ja'), 'ja', 'chosen in the menu');
assert.equal(who('it', 'IT', 'xx'), 'it', 'a cookie with a language there isn’t');
assert.equal(who('zh-TW,zh;q=0.9,en;q=0.8', 'US'), 'zh-Hant');
assert.equal(who('pt-PT', 'PT'), 'pt-BR');
assert.equal(who('sv-SE,en;q=0.8,de;q=0.5', 'SE'), 'en', 'English before German');
assert.equal(who('en;q=0.5,de', 'GB'), 'de', 'the order is q’s');
assert.equal(who(undefined, 'IT'), 'en', 'a search engine');
assert.equal(who(';;q=x,,', 'IT') === undefined, false);

const words = { a: '<b>Hi</b> {who}, <a>one</a> and <a>two</a>', 'language.ja': 'giapponese', l: 'In {language}' };
assert.equal(html('a', { who: '<i>&' }, '/add-ons/ https://x.y/', words, '/it'), '<b>Hi</b> &lt;i&gt;&amp;, <a href="/it/add-ons/">one</a> and <a href="https://x.y/">two</a>');
assert.equal(attr('l', { language: '@language.ja' }, words), 'In giapponese');
assert.deepEqual(['/', '//x.y', '/marketing/', '#own', 'https://x.y'].map((u) => local(u, '/it')), ['/it/', '//x.y', '/marketing/', '#own', 'https://x.y']);
console.log("The site's languages are right");
