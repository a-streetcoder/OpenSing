// The sound. The host chooses where it plays (set.out): in admin, on the computer connected to the speakers, or
// on a TV page, for a TV with its own speakers or a Chromecast. The other pages follow this player's reports.
// Only one page may play: it connects with the "tv" role, and a newer one takes over. Chrome only allows sound
// after a click on the page, so it waits for one when it must (a cast page needs none).
import { connect, voices } from '/party.js';

export function soundPlayer(key, changed) {
  let party, state = null, ac, master, leadGain, lead1Gain, lead2Gain, bvoxGain, fader, sources = [], loadedBuffers = null, startAt = 0, length = 0, loading = 0;
  // off (not started), waiting (for a click), idle, loading, playing, paused, error, or moved (another page took over)
  let phase = 'off';
  let myTake = null; // the take this page has loaded
  let ended = false; // this take has finished, but the server may not know yet
  let fading = false; // true while ending early with a fade-out
  let problem = '', reported = false, parts = [], duet = false, bvox = false, splitDuet = false, gap = null, seenLyricsRev = null, loadingLyricsRev = null, failedLyricsRev = null, appliedLyricsRev = -1;
  const on = () => phase === 'playing' || phase === 'paused';

  // The time being heard. Chrome's audio clock moves in small jumps, so follow the smooth system clock
  // and correct it gradually. Jump straight to the audio clock when paused or more than 0.1 s out.
  function heardTime() {
    const now = performance.now() / 1000;
    const heard = ac.currentTime - (ac.outputLatency || 0);
    if (gap === null || ac.state !== 'running' || Math.abs(heard - now - gap) > 0.1) gap = heard - now;
    else gap += (heard - now - gap) * 0.05;
    return now + gap;
  }
  const position = () => (on() ? heardTime() - startAt : 0);

  // Admin and the TV pages see what's playing. Only changes are sent; the pages work out the time in between.
  function report() {
    reported = !!party?.send({ type: 'player', phase, take: myTake, pos: position(), dur: length, duet: on() && duet, bvox: on() && bvox, error: problem });
  }
  function setPhase(next, error = '') {
    if (phase === next && problem === error) return;
    phase = next;
    problem = error;
    report();
    changed();
  }

  // Both tracks start on the same sample, so they can't drift apart.
  function mix() {
    if (!ac || !state) return;
    master.gain.setTargetAtTime(state.set.volume / 100, ac.currentTime, 0.03);
    bvoxGain.gain.setTargetAtTime(state.set.bvox / 100, ac.currentTime, 0.03);
    const now = ac.currentTime, gain = leadGain.gain, g1 = lead1Gain.gain, g2 = lead2Gain.gain;
    gain.cancelScheduledValues(now);
    g1.cancelScheduledValues(now);
    g2.cancelScheduledValues(now);
    if (!parts.length) {
      g1.setTargetAtTime(0, now, 0.03);
      g2.setTargetAtTime(0, now, 0.03);
      return gain.setTargetAtTime(state.set.lead / 100, now, 0.03);
    }
    // Hybrid duet: solo lines use full-quality lead.m4a; overlapping (who=[0,1]) lines switch to separated lead1/lead2.
    const apply = (who, at) => {
      if (splitDuet && who.length > 1) {
        gain.setTargetAtTime(0, at, 0.03);
        g1.setTargetAtTime(state.set.lead1 / 100, at, 0.03);
        g2.setTargetAtTime(state.set.lead2 / 100, at, 0.03);
      } else {
        gain.setTargetAtTime(Math.max(...who.map((n) => state.set[`lead${n + 1}`])) / 100, at, 0.03);
        g1.setTargetAtTime(0, at, 0.03);
        g2.setTargetAtTime(0, at, 0.03);
      }
    };
    const past = parts.filter(([t]) => startAt + t <= now).length;
    apply(parts[Math.max(0, past - 1)][1], now);
    for (const [t, who] of parts.slice(past)) apply(who, startAt + t);
  }

  function silence() {
    for (const s of sources) { s.onended = null; try { s.stop(); } catch { /* not started */ } }
    sources = [];
  }

  // optional: null if the song doesn't have this file.
  async function getFile(song, name, optional = false, noStore = false) {
    const r = await fetch(`/api/files/${song}/${name}`, { headers: { Authorization: `Bearer ${key}` }, ...(noStore && { cache: 'no-store' }) });
    if (optional && r.status === 404) return null;
    if (!r.ok) throw new Error(`${name} (${r.status})`);
    return r;
  }

  function startSources(offset = 0) {
    if (!loadedBuffers || !ac) return;
    silence();
    const { backing, lead, backingVocals, lead1, lead2 } = loadedBuffers;
    const at = Math.min(Math.max(0, offset), Math.max(0, length - 0.15));
    const when = ac.currentTime + 0.05;
    startAt = when - at;
    mix();
    gap = null;
    fader.gain.cancelScheduledValues(0);
    fader.gain.setValueAtTime(1, ac.currentTime);
    for (const [buffer, out] of [[backing, master], [lead, leadGain], [backingVocals, bvoxGain], [lead1, lead1Gain], [lead2, lead2Gain]]) {
      if (!buffer) continue;
      const s = ac.createBufferSource();
      s.buffer = buffer;
      s.connect(out);
      s.start(when, at);
      sources.push(s);
    }
    sources[0].onended = () => {
      silence();
      ended = true;
      setPhase('idle');
      tellEnded();
    };
  }

  async function playCurrent() {
    const cur = state.current, mine = ++loading, wantTake = state.take, wantRev = state.lyricsRev ?? 0;
    myTake = wantTake;
    seenLyricsRev = null;
    failedLyricsRev = null;
    loadingLyricsRev = wantRev;
    appliedLyricsRev = -1;
    ended = false;
    fading = false;
    loadedBuffers = null;
    parts = []; duet = false; bvox = false; splitDuet = false; length = 0;
    mix();
    setPhase('loading');
    try {
      await ac.resume();
      const sound = (name, optional) => getFile(cur.song, name, optional).then((r) => r && r.arrayBuffer()).then((b) => b && ac.decodeAudioData(b));
      // Backing vocals have their own track in songs made since 2026-12-01. In older ones they're in backing.m4a.
      const [backing, lead, words, backingVocals, lead1, lead2] = await Promise.all([
        sound('backing.m4a'),
        sound('lead.m4a'),
        getFile(cur.song, 'lyrics.json', false, true).then((r) => r.json()),
        sound('bvox.m4a', true),
        sound('lead1.m4a', true),
        sound('lead2.m4a', true),
        new Promise((r) => setTimeout(r, 2500)), // time for the singer to get ready
      ]);
      if (mine !== loading) return; // another song was started while this one loaded
      if (wantTake === state?.take && loadingLyricsRev === wantRev) loadingLyricsRev = null;
      if (wantTake === state?.take && wantRev === (state?.lyricsRev ?? 0)) seenLyricsRev = wantRev;
      if (appliedLyricsRev < wantRev) {
        duet = words.lines.some((l) => l.who !== undefined);
        parts = duet ? voices(words.lines) : [];
        appliedLyricsRev = wantRev;
      }
      splitDuet = duet && !!(lead1 && lead2);
      length = backing.duration;
      bvox = !!backingVocals;
      loadedBuffers = { backing, lead, backingVocals, lead1, lead2 };
      startSources(0);
      setPhase('playing');
      follow(); // it may have been paused while loading
    } catch (e) {
      if (wantTake === state?.take && loadingLyricsRev === wantRev) loadingLyricsRev = null;
      if (mine === loading) setPhase('error', `Couldn’t play this song: ${e.message}`);
    }
  }

  // The host ended the song early. Stopping the audio then ends the song as usual.
  function fadeOut() {
    if (phase !== 'playing' || fading || fader.gain.value < 1) return; // not playing, or already fading
    fading = true;
    const end = ac.currentTime + 4;
    fader.gain.setValueAtTime(1, ac.currentTime);
    fader.gain.linearRampToValueAtTime(0, end);
    for (const s of sources) s.stop(end);
  }

  const tellEnded = () => party.send({ type: 'ended', take: myTake });

  // Makes the sound match what the server says.
  function follow() {
    if (!ac || phase === 'moved' || !state) return;
    if (!state.current || state.take !== myTake) {
      silence();
      loading++; // drops a song that's still loading
      if (state.current && state.playing) return playCurrent();
      myTake = null;
      seenLyricsRev = null;
      loadingLyricsRev = null;
      failedLyricsRev = null;
      appliedLyricsRev = -1;
      loadedBuffers = null;
      ended = false;
      fading = false;
      length = 0;
      setPhase('idle');
    } else if (ended) {
      tellEnded(); // the last message may have been lost
    } else if (on() && state.playing !== (phase === 'playing')) {
      if (state.playing) ac.resume(); else ac.suspend();
      setPhase(state.playing ? 'playing' : 'paused');
    }
  }

  function receive(m) {
    if (m.type === 'fade' && m.take === myTake) return fadeOut();
    if (m.type === 'seek' && m.take === myTake && !fading && loadedBuffers && on() && Number.isFinite(m.pos)) {
      startSources(m.pos);
      report();
      return;
    }
    if (m.type !== 'state') return;
    state = m;
    mix();
    follow();
    if (state.current && state.take === myTake && (state.lyricsRev ?? 0) !== seenLyricsRev && (state.lyricsRev ?? 0) !== loadingLyricsRev) {
      const wantTake = state.take, wantRev = state.lyricsRev ?? 0;
      loadingLyricsRev = wantRev;
      getFile(state.current.song, 'lyrics.json', false, true)
        .then((r) => r.json())
        .then((words) => {
          if (wantTake !== state?.take) return;
          if (loadingLyricsRev === wantRev) loadingLyricsRev = null;
          if (!words || wantRev !== (state?.lyricsRev ?? 0)) return;
          seenLyricsRev = wantRev;
          failedLyricsRev = null;
          const wasDuet = duet;
          duet = words.lines.some((l) => l.who !== undefined);
          parts = duet ? voices(words.lines) : [];
          appliedLyricsRev = wantRev;
          splitDuet = duet && !!(loadedBuffers?.lead1 && loadedBuffers?.lead2);
          mix();
          if (duet !== wasDuet) report();
        })
        .catch(() => {
          if (wantTake !== state?.take) return;
          if (loadingLyricsRev === wantRev) loadingLyricsRev = null;
          if (failedLyricsRev === wantRev) seenLyricsRev = wantRev;
          else failedLyricsRev = wantRev;
        });
    }
    if (!reported) report();
  }

  function linked(up, code) {
    reported = false;
    if (code !== 4000) return;
    silence();
    loading++;
    myTake = null;
    seenLyricsRev = null;
    loadingLyricsRev = null;
    failedLyricsRev = null;
    appliedLyricsRev = -1;
    phase = 'moved';
    changed();
  }

  // Takes the sound once Chrome allows it. Call it again from a click if it's waiting.
  // It also takes the sound back from another page.
  function start() {
    if (phase === 'waiting') return ac.resume();
    if (phase !== 'off' && phase !== 'moved') return;
    if (!ac) {
      ac = new AudioContext();
      master = ac.createGain();
      leadGain = ac.createGain();
      lead1Gain = ac.createGain();
      lead2Gain = ac.createGain();
      bvoxGain = ac.createGain();
      fader = ac.createGain();
      master.connect(fader);
      fader.connect(ac.destination);
      leadGain.connect(master);
      lead1Gain.connect(master);
      lead2Gain.connect(master);
      bvoxGain.connect(master);
      ac.onstatechange = () => { if (phase === 'waiting' && ac.state === 'running') take(); };
    }
    if (ac.state === 'running') return take();
    phase = 'waiting';
    changed();
    ac.resume();
  }
  function take() {
    phase = 'idle';
    party = connect(() => ({ role: 'tv', key }), receive, linked);
    changed();
  }

  // The host moved the sound to another kind of page.
  function stop() {
    if (phase === 'off') return;
    silence();
    loading++;
    myTake = null;
    seenLyricsRev = null;
    loadingLyricsRev = null;
    failedLyricsRev = null;
    appliedLyricsRev = -1;
    ended = false;
    party?.close();
    party = null;
    phase = 'off';
    changed();
  }

  return { start, stop, get phase() { return phase; } };
}
