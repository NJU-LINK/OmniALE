(() => {
 const connect=AudioNode.prototype.connect, taps=new WeakMap();
 window.__pcm={recording:false,blocks:[],contexts:[]};
 AudioNode.prototype.connect=function(destination,...args){
  const context=this.context;
  if(destination===context.destination){
   let tap=taps.get(context);
   if(!tap){
    const bus=context.createGain();bus.channelCount=2;bus.channelCountMode='explicit';
    const processor=context.createScriptProcessor(2048,2,2),mute=context.createGain();mute.gain.value=0;
    connect.call(bus,context.destination);connect.call(bus,processor);connect.call(processor,mute);connect.call(mute,context.destination);
    processor.onaudioprocess=e=>{if(!window.__pcm.recording)return;const l=e.inputBuffer.getChannelData(0),r=e.inputBuffer.getChannelData(1);let ll=0,rr=0,cross=0,n=0;for(let i=0;i<l.length;i++){ll+=l[i]*l[i];rr+=r[i]*r[i];if(i&&l[i-1]<0&&l[i]>=0)cross++;n++;}window.__pcm.blocks.push({ll,rr,cross,n,rate:context.sampleRate,video:document.querySelector('[data-testid="scene-video"]')?.currentTime??null});};
    tap={bus,processor,mute};taps.set(context,tap);window.__pcm.contexts.push(context);
   }
   return connect.call(this,tap.bus,...args);
  }
  return connect.call(this,destination,...args);
 };
})();
