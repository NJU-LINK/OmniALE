(() => {
  const connect = AudioNode.prototype.connect, taps = new WeakMap();
  window.__auditPCM = {recording: false, blocks: []};
  AudioNode.prototype.connect = function(destination, ...args) {
    const context = this.context;
    if (destination === context.destination) {
      let tap = taps.get(context);
      if (!tap) {
        const bus = context.createGain(); bus.channelCount = 2; bus.channelCountMode = 'explicit';
        const processor = context.createScriptProcessor(2048, 2, 2), mute = context.createGain(); mute.gain.value = 0;
        connect.call(bus, destination); connect.call(bus, processor); connect.call(processor, mute); connect.call(mute, destination);
        processor.onaudioprocess = e => {
          if (window.__auditPCM.recording) window.__auditPCM.blocks.push({
            l: Array.from(e.inputBuffer.getChannelData(0)), r: Array.from(e.inputBuffer.getChannelData(1)),
            rate: context.sampleRate, video: document.querySelector('[data-testid="scene-video"]')?.currentTime
          });
        };
        tap = bus; taps.set(context, tap);
      }
      return connect.call(this, tap, ...args);
    }
    return connect.call(this, destination, ...args);
  };
})();
