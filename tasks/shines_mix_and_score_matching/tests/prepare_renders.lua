local directory = assert(os.getenv('SLK_BUILD_DIR'))
local output = assert(os.getenv('SLK_RENDER_DIR'))
local isolated = output..'/isolated'
local script = debug.getinfo(1,'S').source:sub(2)
local data = dofile(directory..'/project_data.lua')
dofile(script:gsub('prepare_renders.lua$', 'readback.lua'))

local function settings(mode, path, pattern)
  for key,value in pairs({RENDER_SETTINGS=mode,RENDER_CHANNELS=2,RENDER_SRATE=44100,
      RENDER_TAILFLAG=0,RENDER_DITHER=0,RENDER_NORMALIZE=0,RENDER_ADDTOPROJ=0,
      RENDER_BOUNDSFLAG=0,RENDER_STARTPOS=0,RENDER_ENDPOS=tonumber(os.getenv('SLK_DURATION')) or data.length+data.tail}) do
    reaper.GetSetProjectInfo(0,key,value,true)
  end
  reaper.GetSetProjectInfo_String(0,'RENDER_FORMAT','ZXZhdxgAAQ==',true)
  reaper.GetSetProjectInfo_String(0,'RENDER_FORMAT2','',true)
  reaper.GetSetProjectInfo_String(0,'RENDER_FILE',path,true)
  reaper.GetSetProjectInfo_String(0,'RENDER_PATTERN',pattern,true)
end

settings(0,output,'mix')
reaper.Main_SaveProjectEx(0,isolated..'/render-mix.rpp',0)
reaper.SetTrackSelected(reaper.GetMasterTrack(0),false)
local selected = 0
for i=0,reaper.CountTracks(0)-1 do
  local track = reaper.GetTrack(0,i)
  local _,name = reaper.GetTrackName(track)
  local voice = name:match('^Voice_(%d%d)$')
  if voice and (tonumber(voice) < 1 or tonumber(voice) > #data.voices) then
    voice = nil
  end
  reaper.SetTrackSelected(track,voice~=nil)
  if voice then
    selected = selected+1
    reaper.GetSetMediaTrackInfo_String(track,'P_NAME','Track_'..voice,true)
  end
end
assert(selected==#data.voices)
settings(3,output..'/stems','$track')
reaper.Main_SaveProjectEx(0,isolated..'/render-stems.rpp',0)
