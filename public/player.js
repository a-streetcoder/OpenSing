// The sound. The host chooses where it plays (set.out): in admin, on the computer connected to the speakers, or
// on a TV page, for a TV with its own speakers or a Chromecast. The other pages follow this player's reports.
// Only one page may play: it connects with the "tv" role, and a newer one takes over. Chrome only allows sound
// after a click on the page, so it waits for one when it must (a cast page needs none).
import { connect, voices } from '/party.js';

export function soundPlayer(key, changed) {
  let party, state = null, ac, master, leadGain, bvoxGain, fader, pitchNode = null, pitchReady = null, sources = [], startAt = 0, length = 0, loading = 0;
  // off (not started), waiting (for a click), idle, loading, playing, paused, error, or moved (another page took over)
  let phase = 'off';
  let myTake = null; // the take this page has loaded
  let ended = false; // this take has finished, but the server may not know yet
  let problem = '', reported = false, parts = [], duet = false, bvox = false, gap = null;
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
    const param = pitchNode?.parameters?.get('semitones');
    if (param) param.setValueAtTime(state.current?.key ?? 0, ac.currentTime);
    const now = ac.currentTime, gain = leadGain.gain;
    gain.cancelScheduledValues(now);
    if (!parts.length) return gain.setTargetAtTime(state.set.lead / 100, now, 0.03);
    // In a duet, the volume follows whoever is singing. When both are, use the higher one.
    const level = (who) => Math.max(...who.map((n) => state.set[`lead${n + 1}`])) / 100;
    const past = parts.filter(([t]) => startAt + t <= now).length;
    gain.setTargetAtTime(level(parts[Math.max(0, past - 1)][1]), now, 0.03);
    for (const [t, who] of parts.slice(past)) gain.setTargetAtTime(level(who), startAt + t, 0.03);
  }

  function silence() {
    for (const s of sources) { s.onended = null; try { s.stop(); } catch { /* not started */ } }
    sources = [];
  }

  // optional: null if the song doesn't have this file.
  async function getFile(song, name, optional = false) {
    const r = await fetch(`/api/files/${song}/${name}`, { headers: { Authorization: `Bearer ${key}` } });
    if (optional && r.status === 404) return null;
    if (!r.ok) throw new Error(`${name} (${r.status})`);
    return r;
  }

  async function playCurrent() {
    const cur = state.current, mine = ++loading;
    myTake = state.take;
    ended = false;
    parts = []; duet = false; bvox = false; length = 0;
    mix();
    setPhase('loading');
    try {
      await ac.resume();
      await pitchReady;
      const sound = (name, optional) => getFile(cur.song, name, optional).then((r) => r && r.arrayBuffer()).then((b) => b && ac.decodeAudioData(b));
      // Backing vocals have their own track in songs made since 2026-12-01. In older ones they're in backing.m4a.
      const [backing, lead, words, backingVocals] = await Promise.all([
        sound('backing.m4a'),
        sound('lead.m4a'),
        getFile(cur.song, 'lyrics.json').then((r) => r.json()),
        sound('bvox.m4a', true),
        new Promise((r) => setTimeout(r, 2500)), // time for the singer to get ready
      ]);
      if (mine !== loading) return; // another song was started while this one loaded
      duet = words.lines.some((l) => l.who !== undefined);
      parts = duet ? voices(words.lines) : [];
      length = backing.duration;
      startAt = ac.currentTime + 0.1;
      mix();
      gap = null;
      fader.gain.cancelScheduledValues(0);
      fader.gain.setValueAtTime(1, ac.currentTime);
      bvox = !!backingVocals;
      for (const [buffer, out] of [[backing, master], [lead, leadGain], [backingVocals, bvoxGain]]) {
        if (!buffer) continue;
        const s = ac.createBufferSource();
        s.buffer = buffer;
        s.connect(out);
        s.start(startAt);
        sources.push(s);
      }
      sources[0].onended = () => {
        silence();
        ended = true;
        setPhase('idle');
        tellEnded();
      };
      setPhase('playing');
      follow(); // it may have been paused while loading
    } catch (e) {
      if (mine === loading) setPhase('error', `Couldn’t play this song: ${e.message}`);
    }
  }

  // The host ended the song early. Stopping the audio then ends the song as usual.
  function fadeOut() {
    if (phase !== 'playing' || fader.gain.value < 1) return; // not playing, or already fading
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
      ended = false;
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
    if (m.type !== 'state') return;
    state = m;
    mix();
    follow();
    if (!reported) report();
  }

  function linked(up, code) {
    reported = false;
    if (code !== 4000) return;
    silence();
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
      bvoxGain = ac.createGain();
      fader = ac.createGain();
      master.connect(fader);
      fader.connect(ac.destination);
      leadGain.connect(master);
      bvoxGain.connect(master);
      pitchReady = (async () => {
        if (!ac.audioWorklet) return;
        const [wasmBytes] = await Promise.all([
          fetch('/vendor/rubberband.wasm').then((r) => r.arrayBuffer()),
          ac.audioWorklet.addModule('/pitch-worklet.js'),
        ]);
        const wasmModule = await WebAssembly.compile(wasmBytes);
        pitchNode = new AudioWorkletNode(ac, 'pitch-shift', {
          numberOfInputs: 1,
          numberOfOutputs: 1,
          outputChannelCount: [2],
          processorOptions: { wasmModule },
        });
        master.disconnect(fader);
        master.connect(pitchNode);
        pitchNode.connect(fader);
        mix();
      })().catch(() => {});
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
    ended = false;
    party?.close();
    party = null;
    phase = 'off';
    changed();
  }

  return { start, stop, get phase() { return phase; } };
}
