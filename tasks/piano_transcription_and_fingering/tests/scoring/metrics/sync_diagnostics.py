"""Explain timeline evidence without claiming direct acoustic-onset recognition."""


def window_at(comparison, time):
    rows = comparison.get('windows', [])
    return next((r for r in reversed(rows) if r['time'] <= time < r['time'] + 2), None)


def summarize_sync(geometry, media, standard_piano_mapping, timing_bound=True):
    rows = []
    for event in geometry.get('event_checks', []):
        time = event['planned_onset']
        synthesis = window_at(media.get('synthesis_audio', {}), time)
        mux = window_at(media.get('mux_audio', {}), time)
        supported = bool(timing_bound and standard_piano_mapping and synthesis and mux
            and all(not r.get('silent', True) and r.get('content_match', False)
                    and 'lag_seconds' in r for r in (synthesis, mux)))
        # Positive audio lag means the delivered waveform is later than its source.
        delta = (synthesis['lag_seconds'] + mux['lag_seconds']
                 - event['key_onset_delta_seconds']) if supported else None
        rows.append({'performance_index': event['performance_index'], 'pitch': event['pitch'],
            'time_seconds': time, 'waveform_evidence_sufficient': supported,
            'key_onset_delta_from_midi_seconds': event['key_onset_delta_seconds'],
            'projected_audio_minus_key_seconds': delta,
            'contact_pass': event['contact_pass'], 'performed_cycle_pass': event['performed_cycle_pass']})
    deltas = [abs(r['projected_audio_minus_key_seconds']) for r in rows
              if r['projected_audio_minus_key_seconds'] is not None]
    return {'scored': False, 'timing_bound': timing_bound,
        'scope': 'MIDI-scheduled events plus local resynthesis and mux waveform lags; not independently detected acoustic attacks. Soundfont attack latency is not measured. No fitted global alignment.',
        'packaging_sync_fraction': media.get('mux_audio', {}).get('sync_fraction', 0),
        'source_video_replay_fraction': media.get('video_replay', {}).get('fraction', 0),
        'planned_notes': geometry.get('counts', {}).get('planned', 0),
        'matched_key_events': len(rows), 'waveform_supported_events': len(deltas),
        'contact_supported_events': sum(r['waveform_evidence_sufficient'] and r['contact_pass'] for r in rows),
        'maximum_absolute_projected_lag_seconds': max(deltas) if deltas else None,
        'events': rows}
