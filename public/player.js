// The sound. The host chooses where it plays (set.out): in admin, on the computer connected to the speakers, or
// on a TV page, for a TV with its own speakers or a Chromecast. The other pages follow this player's reports.
// Only one page may play: it connects with the "tv" role, and a newer one takes over. Chrome only allows sound
// after a click on the page, so it waits for one when it must (a cast page needs none).
import { connect, voices, leadGains } from '/party.js';

export function soundPlayer(key, changed) {
  let party, state = null, ac, master, leadGain, lead1Gain, lead2Gain, bvoxGain, fader, sources = [], loadedBuffers = null, startAt = 0, length = 0, loading = 0;
  // off (not started), waiting (for a click), idle, loading, playing, paused, error, or moved (another page took over)
  let phase = 'off';
  let myTake = null; // the take this page has loaded
  let ended = false; // this take has finished, but the server may not know yet
  let fading = false; // true while ending early with a fade-out
  let songLines = [], songOf = ''; // the song being played's lines, for a change of who sings them (#216)
  let problem = '', reported = false, parts = [], duet = false, bvox = false, splitDuet = false, gap = null, posTimer = null, pendingOffset = null;
  let tune = null; // an add-on's music between songs: { stamp, audio, gain, url }
  let finished = null; // the stamp of the last one this page played to its end, until the server has heard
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
  const position = () => (pendingOffset !== null ? pendingOffset : on() ? heardTime() - startAt : 0);

  // Admin and the TV pages see what's playing. Only changes are sent; the pages work out the time in between.
  // at: when the position was measured, by this page's clock, so the helper's voice mix can leave out the Wi-Fi's delay.
  function report() {
    reported = !!party?.send({ type: 'player', phase, take: myTake, pos: position(), at: Date.now(), dur: length, duet: on() && duet, bvox: on() && bvox, error: problem });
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
    const apply = (pos, at) => {
      const g = leadGains(parts, splitDuet, state.set, pos);
      gain.setTargetAtTime(g.lead, at, 0.03);
      g1.setTargetAtTime(g.lead1, at, 0.03);
      g2.setTargetAtTime(g.lead2, at, 0.03);
    };
    apply(now - startAt, now);
    for (const [t] of parts) if (startAt + t > now) apply(t, startAt + t);
  }

  function silence() {
    for (const s of sources) { s.onended = null; try { s.stop(); } catch { /* not started */ } }
    sources = [];
  }

  // optional: null if the song doesn't have this file. fx: an add-on's effect on the song, whose audio is used instead.
  async function getFile(song, name, optional = false, fx = null) {
    const r = await fetch(fx ? `/api/fx/${song}/${fx}/${name}` : `/api/files/${song}/${name}`, { headers: { Authorization: `Bearer ${key}` } });
    if (optional && r.status === 404) return null;
    if (!r.ok) throw new Error(`${name} (${r.status})`);
    return r;
  }

  function startSources(offset = 0) {
    if (!loadedBuffers || !ac) return;
    pendingOffset = null;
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

  async function playCurrent(initialOffset = 0) {
    const cur = state.current, mine = ++loading;
    myTake = state.take;
    ended = false;
    fading = false;
    loadedBuffers = null;
    parts = []; duet = false; bvox = false; splitDuet = false; length = 0;
    mix();
    setPhase('loading');
    try {
      await ac.resume();
      // An add-on's effect the host chose for it (a key change): its tracks, with the song's own words. It is settled
      // when the song comes up, so loading it again gives the same.
      const fx = cur.fx?.state === 'ready' ? cur.fx.key : null;
      const sound = (name, optional) => getFile(cur.song, name, optional, fx).then((r) => r && r.arrayBuffer()).then((b) => b && ac.decodeAudioData(b));
      // Backing vocals have their own track in songs made since 2026-12-01. In older ones they're in backing.m4a.
      const [backing, lead, words, backingVocals, lead1, lead2] = await Promise.all([
        sound('backing.m4a'),
        sound('lead.m4a'),
        getFile(cur.song, 'lyrics.json').then((r) => r.json()),
        sound('bvox.m4a', true),
        sound('lead1.m4a', true),
        sound('lead2.m4a', true),
        initialOffset > 0 || !state.playing ? Promise.resolve() : new Promise((r) => setTimeout(r, 2500)), // time for the singer to get ready
      ]);
      if (mine !== loading) return; // another song was started while this one loaded
      duet = words.lines.some((l) => l.who !== undefined);
      parts = duet ? voices(words.lines) : [];
      songLines = words.lines;
      songOf = cur.song;
      splitDuet = duet && !!(lead1 && lead2);
      length = backing.duration;
      bvox = !!backingVocals;
      loadedBuffers = { backing, lead, backingVocals, lead1, lead2 };
      if (!state.playing) {
        pendingOffset = Math.min(Math.max(0, initialOffset), Math.max(0, length - 0.15));
        await ac.suspend();
        if (mine !== loading) return;
        setPhase('paused');
      } else {
        startSources(initialOffset);
        setPhase('playing');
      }
      follow(); // it may have been paused or resumed while loading
    } catch (e) {
      if (mine === loading) setPhase('error', { code: 'player.failed', why: e.message });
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
    party?.send({ type: 'fading', take: myTake, pos: position() }); // where it began: the helper's outputs fade from there
  }

  const tellEnded = () => party.send({ type: 'ended', take: myTake });

  // An add-on's music between songs (opensing.break_music), fetched as a song's audio is, at the host's volume.
  // Every state is checked, a fresh one after a reconnect too: a new one, none (the host stops it), or a song playing
  // fades the last one out. One that ended while the message couldn't reach the server is said to have ended again.
  async function music() {
    if (state.music?.stamp === finished) party?.send({ type: 'musicEnded', stamp: finished });
    const want = state.music && state.music.stamp !== finished && !(state.current && state.playing) ? state.music : null;
    if (tune && tune.stamp === want?.stamp) return tune.gain.gain.setTargetAtTime(state.set.volume / 100, ac.currentTime, 0.03);
    hush();
    if (!want || !ac) return;
    const mine = tune = { stamp: want.stamp, audio: new Audio(), gain: ac.createGain() };
    const done = () => { if (tune === mine) { finished = mine.stamp; party?.send({ type: 'musicEnded', stamp: mine.stamp }); } };
    try {
      const r = await fetch(`/api/break-music/${want.addon}`, { headers: { Authorization: `Bearer ${key}` } });
      if (!r.ok) throw new Error(r.status);
      const blob = await r.blob();
      if (tune !== mine) return;
      mine.audio.src = mine.url = URL.createObjectURL(blob);
      mine.audio.loop = want.loop;
      mine.audio.onended = done;
      ac.createMediaElementSource(mine.audio).connect(mine.gain).connect(ac.destination);
      mine.gain.gain.setValueAtTime(0, ac.currentTime);
      mine.gain.gain.setTargetAtTime(state.set.volume / 100, ac.currentTime, 0.3);
      await ac.resume(); // a song paused before the break left it suspended
      await mine.audio.play();
    } catch {
      done(); // so admin doesn't show music that isn't playing
    }
  }
  function hush() {
    const t = tune;
    tune = null;
    if (!t) return;
    t.gain.gain.setTargetAtTime(0, ac.currentTime, 0.3);
    setTimeout(() => { t.audio.pause(); t.gain.disconnect(); if (t.url) URL.revokeObjectURL(t.url); }, 1500);
  }

  // Makes the sound match what the server says.
  function follow() {
    if (!ac || phase === 'moved' || !state) return;
    if (!state.current || state.take !== myTake) {
      pendingOffset = null;
      silence();
      loading++; // drops a song that's still loading
      if (state.current && (state.playing || (state.resumePos ?? 0) > 0)) return playCurrent(state.resumePos || 0);
      myTake = null;
      loadedBuffers = null;
      ended = false;
      fading = false;
      length = 0;
      setPhase('idle');
    } else if (ended) {
      tellEnded(); // the last message may have been lost
    } else if (on() && state.playing !== (phase === 'playing')) {
      if (state.playing) {
        ac.resume();
        if (pendingOffset !== null) {
          const at = pendingOffset;
          pendingOffset = null;
          startSources(at);
        }
      } else ac.suspend();
      setPhase(state.playing ? 'playing' : 'paused');
    }
  }

  function receive(m) {
    if (m.type === 'fade' && m.take === myTake) return fadeOut();
    // The host changed who sings each line of a duet (#216): the voices' mix follows at once.
    if (m.type === 'lineVoices' && m.id === songOf && loadedBuffers && m.who?.length === songLines.length) {
      songLines.forEach((l, i) => { if (m.who[i] === null) delete l.who; else l.who = m.who[i]; });
      duet = songLines.some((l) => l.who !== undefined);
      parts = duet ? voices(songLines) : [];
      splitDuet = duet && !!(loadedBuffers.lead1 && loadedBuffers.lead2);
      return mix();
    }
    if (m.type === 'seek' && m.take === myTake && !fading && Number.isFinite(m.pos)) {
      if (loadedBuffers && on()) {
        if (phase === 'paused') pendingOffset = Math.min(Math.max(0, m.pos), Math.max(0, length - 0.15));
        else startSources(m.pos);
        report();
      }
      return;
    }
    if (m.type !== 'state') return;
    state = m;
    mix();
    follow();
    music();
    if (!reported) report();
  }

  function linked(up, code) {
    reported = false;
    if (!up) hush(); // the next state, once back, starts it again if the break still has it
    if (code !== 4000) return;
    clearInterval(posTimer);
    posTimer = null;
    removeEventListener('pagehide', onUnload);
    pendingOffset = null;
    silence();
    hush();
    loading++;
    myTake = null;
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
  const savePos = () => { if (on()) party?.send({ type: 'pos', take: myTake, pos: position(), at: Date.now() }); };
  const onUnload = () => savePos();

  function take() {
    phase = 'idle';
    clearInterval(posTimer);
    posTimer = setInterval(() => { if (phase === 'playing') savePos(); }, 2000); // also the voice mix's clock: often, so it stays close
    addEventListener('pagehide', onUnload);
    party = connect(() => ({ role: 'tv', key }), receive, linked);
    changed();
  }

  // The host moved the sound to another kind of page.
  function stop() {
    if (phase === 'off') return;
    clearInterval(posTimer);
    posTimer = null;
    removeEventListener('pagehide', onUnload);
    pendingOffset = null;
    silence();
    hush();
    loading++;
    myTake = null;
    ended = false;
    party?.close();
    party = null;
    phase = 'off';
    changed();
  }

  return { start, stop, get phase() { return phase; } };
}
