local destination = assert(os.getenv('SLK_BUILD_DIR'))..'/readback.tsv'
local handle = assert(io.open(destination, 'w'))

local function row(...)
  handle:write(table.concat({...}, '\t'), '\n')
end

local function bit(value)
  return value and 1 or 0
end

local function info(track, key)
  local value = reaper.GetMediaTrackInfo_Value(track, key)
  return math.tointeger(value) or value
end

local function track_name(track)
  local _, name = reaper.GetTrackName(track)
  -- Quote characters that might otherwise be interpreted as TSV separators.
  return name:gsub('[%%\t\r\n]', function(ch) return string.format('%%%02X', ch:byte()) end)
end

local function read_fx(track, index, chain_enabled)
  local _, identifier = reaper.TrackFX_GetNamedConfigParm(track, index, 'fx_ident')
  local _, kind = reaper.TrackFX_GetNamedConfigParm(track, index, 'fx_type')
  local loaded = identifier ~= '' and not (kind == 'VST' or kind == 'LV2' or kind == 'CLAP')
      or reaper.TrackFX_GetNumParams(track, index) > 0
  if identifier == '' then
    local _, display = reaper.TrackFX_GetFXName(track, index)
    identifier = display:gsub('^JS: ', '')
  end
  local enabled = reaper.TrackFX_GetEnabled(track, index)
  local offline = reaper.TrackFX_GetOffline(track, index)
  local bypass = reaper.TrackFX_GetParamFromIdent(track, index, ':bypass')
  local envelope = bypass >= 0 and reaper.GetFXEnvelope(track, index, bypass, false)
  local automated = false
  if envelope and info(track, 'I_AUTOMODE') ~= 0 and reaper.GetGlobalAutomationOverride() ~= 0 then
    local _, chunk = reaper.GetEnvelopeStateChunk(envelope, '', false)
    automated = chunk:match('\nACT 1') ~= nil
  end
  local active = chain_enabled and enabled and not offline
  local _, children = reaper.TrackFX_GetNamedConfigParm(track, index, 'container_count')
  if children == '' then
    row('fx', identifier, bit(enabled), bit(offline), reaper.TrackFX_GetFXGUID(track, index),
        bit(active), bit(loaded), bit(automated))
  else
    for child=0,tonumber(children)-1 do
      local _, address = reaper.TrackFX_GetNamedConfigParm(track, index, 'container_item.'..child)
      read_fx(track, tonumber(address), active)
    end
  end
end

local function read_midi(take, start_time, end_time, looped)
  local keyswitch = reaper.GetTakeName(take):match('^%[keyswitch%]') ~= nil
  local status, packed = reaper.MIDI_GetAllEvts(take, '')
  assert(status)
  local period
  if looped then
    local length, in_qn = reaper.GetMediaSourceLength(reaper.GetMediaItemTake_Source(take))
    if in_qn and length > 0 then
      local start_qn = reaper.MIDI_GetProjQNFromPPQPos(take, 0)
      local rate = reaper.GetMediaItemTakeInfo_Value(take, 'D_PLAYRATE')
      period = reaper.MIDI_GetPPQPosFromProjQN(take, start_qn + length / rate)
    end
  end
  local tolerance = 0.00005
  local first_tick = reaper.MIDI_GetPPQPosFromProjTime(take, start_time - tolerance)
  local last_tick = reaper.MIDI_GetPPQPosFromProjTime(take, end_time + tolerance)
  local tick, offset = 0, 1
  while offset <= #packed do
    local delta, flags, message, next_offset = string.unpack('i4Bs4', packed, offset)
    tick = tick + delta
    offset = next_offset
    if #message > 0 and flags & 2 == 0 then
      local first_loop, last_loop = 0, 0
      if period and period > 0 then
        first_loop = math.max(0, math.ceil((first_tick - tick) / period))
        last_loop = math.floor((last_tick - tick) / period)
      end
      for loop=first_loop,last_loop do
        local played_tick = tick + loop * (period or 0)
        if played_tick >= first_tick and played_tick <= last_tick then
          local time = reaper.MIDI_GetProjTimeFromPPQPos(take, played_tick)
          -- Preserve source events at the right boundary, including note-offs.
          -- A repeat beginning at that boundary is outside the item.
          if loop == 0 or time < end_time - 1.e-9 then
            local hex = message:gsub('.', function(ch) return string.format('%02x', ch:byte()) end)
            row('event', string.format('%.12f', time), hex, keyswitch and 'keyswitch' or '')
          end
        end
      end
    end
  end
end

local function read_item(track, item)
  local all_takes = reaper.GetMediaItemInfo_Value(item, 'B_ALLTAKESPLAY') ~= 0
  local muted = reaper.GetMediaItemInfo_Value(item, 'B_MUTE') ~= 0
  local lane = reaper.GetMediaItemInfo_Value(item, 'C_LANEPLAYS')
  local playing = not muted and lane >= 0 and (info(track, 'I_FREEMODE') ~= 2 or lane > 0)
  local active = reaper.GetActiveTake(item)
  local position = reaper.GetMediaItemInfo_Value(item, 'D_POSITION')
  local length = reaper.GetMediaItemInfo_Value(item, 'D_LENGTH')
  local looped = reaper.GetMediaItemInfo_Value(item, 'B_LOOPSRC') ~= 0
  row('item', bit(muted), bit(all_takes), lane)
  for i=0,reaper.CountTakes(item)-1 do
    local take = reaper.GetTake(item, i)
    local source = reaper.GetMediaItemTake_Source(take)
    if reaper.TakeIsMIDI(take) then
      if playing and (all_takes or take == active) then
        read_midi(take, position, position + length, looped)
      end
    elseif source and reaper.GetMediaSourceType(source, '') ~= 'EMPTY' then
      row('audio_take')
    end
  end
end

row('state', 2)
local master = reaper.GetMasterTrack(0)
row('master', info(master, 'B_MUTE'), info(master, 'D_VOL'), reaper.Master_GetPlayRate(0))
for i=0,reaper.CountTempoTimeSigMarkers(0)-1 do
  local ok, time, _, _, bpm, num, den, linear = reaper.GetTempoTimeSigMarker(0, i)
  assert(ok)
  row('tempo', string.format('%.12f', time), string.format('%.12f', bpm), num, den, bit(linear))
end
for i=0,reaper.CountTracks(0)-1 do
  local track = reaper.GetTrack(0, i)
  local parent = reaper.GetParentTrack(track)
  local offset = info(track, 'I_PLAY_OFFSET_FLAG')
  row('track', track_name(track), info(track, 'I_NCHAN'), info(track, 'B_MAINSEND'),
      info(track, 'B_MUTE'), info(track, 'D_VOL'), info(track, 'I_SOLO'),
      parent and track_name(parent) or '', info(track, 'C_MAINSEND_OFFS'),
      info(track, 'C_MAINSEND_NCH'), offset & 1 == 0 and info(track, 'D_PLAY_OFFSET') or 0)
  for j=0,reaper.GetTrackNumSends(track, 0)-1 do
    local function send(key)
      local value = reaper.GetTrackSendInfo_Value(track, 0, j, key)
      return type(value) == 'number' and (math.tointeger(value) or value) or value
    end
    row('send', track_name(send('P_DESTTRACK')), send('I_SRCCHAN'), send('I_DSTCHAN'),
        send('I_MIDIFLAGS'), send('I_SENDMODE'), send('B_MUTE'), send('D_VOL'))
  end
  for j=0,reaper.TrackFX_GetCount(track)-1 do
    read_fx(track, j, info(track, 'I_FXEN') ~= 0)
  end
  for j=0,reaper.CountTrackMediaItems(track)-1 do
    read_item(track, reaper.GetTrackMediaItem(track, j))
  end
end
handle:close()
