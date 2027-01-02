// Passive taps on the inputs of each live Web Audio destination. Keep the
// player's actual connections intact, including when a source is restarted.
(() => {
  const connect = AudioNode.prototype.connect;
  const disconnect = AudioNode.prototype.disconnect;
  const taps = new Map();
  const players = new Set();
  const routed = new WeakSet();
  const urls = new Map();
  const createURL = URL.createObjectURL;
  URL.createObjectURL = function (object) {
    const url = createURL.call(this, object);
    if (object instanceof Blob) {
      urls.set(url, object);
      if (/^(audio|video)\//.test(object.type)) identify(url);
    }
    return url;
  };
  const play = HTMLMediaElement.prototype.play;
  HTMLMediaElement.prototype.play = function () {
    players.add(this);
    return play.call(this);
  };
  let incomplete = false;
  AudioNode.prototype.connect = function (...args) {
    const result = connect.apply(this, args);
    if (this instanceof MediaElementAudioSourceNode) routed.add(this.mediaElement);
    if (args[0] === this.context.destination && this.context instanceof AudioContext) {
      try {
        if (!taps.has(this.context)) {
          const tap = this.context.createAnalyser();
          tap.fftSize = 32768;
          taps.set(this.context, tap);
        }
        connect.call(this, taps.get(this.context), args[1] || 0);
      } catch { incomplete = true; }
    }
    return result;
  };
  AudioNode.prototype.disconnect = function (...args) {
    const result = disconnect.apply(this, args);
    if (args[0] === this.context.destination && taps.has(this.context)) {
      try { disconnect.call(this, taps.get(this.context), ...args.slice(1)); }
      catch { incomplete = true; }
    }
    return result;
  };
  let seeks = 0;
  document.addEventListener('seeking', e => {
    if (e.target instanceof HTMLVideoElement) ++seeks;
  }, true);
  const identities = new Map();
  function identify(url) {
    if (!url.startsWith('blob:') || identities.has(url)) return;
    identities.set(url, null);
    // A revoked URL can still be playing. Resolve the original bytes outside
    // the switch interval without blocking playback or fetching an expired URL.
    const blob = urls.get(url);
    if (blob) blob.arrayBuffer().then(buf => crypto.subtle.digest('SHA-256', buf))
      .then(buf => identities.set(url, Array.from(new Uint8Array(buf),
        n => n.toString(16).padStart(2, '0')).join(''))).catch(() => {});
  }
  function snapshot(video) {
    const media = new Set([...players, ...document.querySelectorAll('video,audio')]);
    const rows = Array.from(media, m => {
      const url = m.currentSrc || m.src || '';
      identify(url);
      return {url, digest: identities.get(url), time: m.currentTime, paused: m.paused,
        muted: m.muted, volume: m.volume, ready: m.readyState, rate: m.playbackRate,
        video: m === video, hasAudio: m.webkitAudioDecodedByteCount > 0,
        routed: routed.has(m), error: m.error?.code ?? null};
    });
    const streams = [];
    for (const [ctx, tap] of taps) {
      if (ctx.state !== 'running') continue;
      const data = new Float32Array(tap.fftSize);
      tap.getFloatTimeDomainData(data);
      streams.push({rate: ctx.sampleRate, data: Array.from(data.slice(-Math.round(ctx.sampleRate * .20)))});
    }
    return {rows, streams, seeks, time: video.currentTime, wall: performance.now()/1000,
            incomplete, web: taps.size > 0};
  }
  Object.defineProperty(window, '__adSnapshot', {value: snapshot});
})();
