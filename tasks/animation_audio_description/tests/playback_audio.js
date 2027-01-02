// Runs on a separate, clean organizer page. No submitted scripts run here.
async ({cues}) => {
  const rate = 48000;
  const ctx = new OfflineAudioContext(1, 1, rate);
  const tracks = {};
  for (const name of ['base_track', 'ducked_base_track', 'ad_track']) {
    const response = await fetch('/' + name + '.wav');
    const buffer = await ctx.decodeAudioData(await response.arrayBuffer());
    const a = buffer.getChannelData(0);
    if (buffer.numberOfChannels === 2) {
      const b = buffer.getChannelData(1);
      for (let i = 0; i < a.length; i++) a[i] = (a[i] + b[i]) / 2;
    }
    tracks[name] = a;
  }
  const {base_track: base, ducked_base_track: ducked, ad_track: ad} = tracks;
  const mix = ducked.map((x, i) => x + ad[i]);
  const choices = [];
  for (const {start, end} of cues) {
    let best = null;
    for (let t = start + Math.min(.16, (end - start) / 2); t < end; t += .08) {
      let voice = 0, background = 0;
      const center = Math.round(t * rate);
      for (let i = center - 4800; i < center + 4800; i += 6) {
        voice += ad[i] ** 2;
        background += base[i] ** 2;
      }
      // Need a measurable original too: digital silence cannot prove the
      // difference between restoring the original and muting the whole mix.
      const priority = background > 1e-7 ? voice / Math.sqrt(background + .01) : 0;
      if (Number.isFinite(priority) && (!best || priority > best.priority)) best = {t, priority};
    }
    if (best && best.priority > 0) choices.push(best);
  }

  // Coarse search at 4 kHz, then refine around the best lag at full rate.
  function fit(signal, reference, end, delay) {
    const start = Math.round(end * rate) - signal.length;
    let best = {corr: -1, gain: 0, lag: 0};
    function search(lo, hi, step, stride, width) {
      for (let lag = lo; lag <= hi; lag += step) {
        const offset = start + lag;
        if (offset < 0 || offset + signal.length > reference.length) continue;
        let xx = 0, xy = 0, yy = 0;
        for (let i = 0; i <= signal.length - width; i += stride) {
          let x = 0, y = 0;
          for (let j = 0; j < width; j++) {
            x += reference[offset+i+j];
            y += signal[i+j];
          }
          xx += x*x; xy += x*y; yy += y*y;
        }
        const corr = xy / Math.sqrt(xx*yy);
        if (corr > best.corr) best = {corr, gain: xy/xx, lag};
      }
    }
    const center = delay ?? 0;
    const limit = delay == null ? 12000 : 3840;
    search(center-limit, center+limit, 12, 24, 12);
    const coarse = best.lag;
    best.corr = -1;
    search(coarse-16, coarse+16, 1, 2, 1);
    return best;
  }

  window.compareAudio = ({streams, time, delay, direct}) => {
    const y = new Float32Array(9600);
    for (const stream of streams) {
      const samples = stream.data;
      for (let i = 0; i < y.length; i++) {
        const f = i * stream.rate / rate;
        const k = Math.floor(f);
        y[i] += samples[k] + (f-k) * ((samples[k+1] ?? samples[k]) - samples[k]);
      }
    }
    const level = Math.sqrt(y.reduce((v, x) => v + x*x, 0) / y.length);
    if (level <= 1e-6) return {mode: null, level};
    // A synchronized HTML bed plus a Web Audio voice (or vice versa).
    // Only count the exact complementary component at matching gain.
    if (direct === 'ducked' || direct === 'description') {
      const on = fit(y, direct === 'ducked' ? ad : ducked, time, delay);
      const residual = Math.sqrt(Math.max(0, 1 - on.corr ** 2));
      const clear = on.corr >= .90 && residual <= .30 && Math.abs(on.gain - 1) <= .10;
      return {mode: clear ? 'on' : null, level, on, residual};
    }
    const off = fit(y, base, time, delay);
    const on = fit(y, mix, time, delay);
    const [winner, other, mode] = on.corr > off.corr ? [on, off, 'on'] : [off, on, 'off'];
    const residual = Math.sqrt(Math.max(0, 1 - winner.corr ** 2));
    const clear = winner.corr >= .9 && residual <= .30 &&
                  winner.corr - other.corr > .04 && winner.gain > .01;
    return {mode: clear ? mode : null, level, on, off, residual};
  };
  return choices.sort((a,b) => b.priority - a.priority).slice(0, 3).map(x => x.t);
}
