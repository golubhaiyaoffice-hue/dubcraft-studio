use super::{Session, panels};

/// How long (s) the audio clock may stand still during playback before the wall clock takes over.
/// An output stream can open and then never call back (ALSA with a busy or misconfigured device,
/// #136); playback must not freeze on it. Devices that are slow to start (Bluetooth) stay well
/// under this.
pub const AUDIO_STALL_S: f64 = 1.0;

/// How often (s) playback re-opens the output after its stream or device failed, while playing
/// goes on silently on the wall clock. Reopening is what pause/play does by hand; doing it on a
/// timer brings the sound back when the device recovers (#2503).
pub const AUDIO_RETRY_S: f64 = 2.0;

/// Effective sample rate for shuttle playback. The audio device still runs at `device_rate`,
/// so at 2x its output samples represent twice the timeline duration. Reverse and
/// extreme shuttle speeds remain silent rather than asking the mixer for invalid rates.
pub(crate) fn shuttle_mix_rate(device_rate: u32, speed: f64) -> Option<u32> {
    if device_rate == 0 || !speed.is_finite() || !(0.5..=4.0).contains(&speed) {
        return None;
    }
    let rate = (f64::from(device_rate) / speed).round();
    if !(1.0..=f64::from(u32::MAX)).contains(&rate) {
        return None;
    }
    Some(rate as u32)
}

/// The program mix that playback plays: `mix(device_frame, interleaved, channels)` renders the
/// active sequence at device rate `sr` from `device_frame`, with the live project snapshot (edits
/// made while playing are heard), Output Mapping, the 5.1 mixdown and voice-over cues.
pub fn playback_mix(session: &Session, seq_id: filmcraft_project::ItemId, sr: u32) -> impl FnMut(i64, &mut [f32], usize) + Send + 'static {
    playback_mix_for_workspace(session, seq_id, sr, true)
}

pub(crate) fn playback_mix_for_workspace(
    session: &Session, seq_id: filmcraft_project::ItemId, sr: u32, include_review_takes: bool,
) -> impl FnMut(i64, &mut [f32], usize) + Send + 'static {
    use std::sync::Arc;
    let project = session.project.clone();
    let mut provider = session.media.provider(project.clone(), session.services.clone());
    let previews = session.previews.clone();
    // Settings ▸ Audio Hardware ▸ Output Mapping
    let map = [session.prefs.audio_hardware.map_left, session.prefs.audio_hardware.map_right];
    // Preferences ▸ Audio ▸ 5.1 Mixdown Type: how a 5.1 Mix plays on a stereo device
    let mixdown = filmcraft_audio_dsp::channels::Mixdown::from_id(&session.prefs.audio.mixdown_type).unwrap_or_default();
    let cues = panels::voiceover::cues(session, sr);
    previews.live.publish_project(project.clone());
    let mut resampler = None;
    let mut last_snapshot = None;
    let mut visible_mix = project.clone();
    move |cursor: i64, buf: &mut [f32], ch: usize| {
        // the newest project snapshot: mixer moves and other edits are heard while playing
        let latest = previews.live.project().filter(|p| p.sequence(seq_id).is_some()).unwrap_or_else(|| project.clone());
        if last_snapshot.as_ref().is_none_or(|last| !Arc::ptr_eq(last, &latest)) {
            visible_mix = latest.clone();
            if !include_review_takes
                && let Some((slug, review, _)) = &latest.dubbing_sequences
                && *review == seq_id
                && let Some(seq) = latest.sequence(seq_id)
            {
                let hidden: Vec<_> = seq.audio_tracks.iter().filter(|track| crate::dubforge::review_take_lane(track, &latest, slug))
                    .map(|track| track.id).collect();
                if !hidden.is_empty()
                    && let Some(seq) = Arc::make_mut(&mut visible_mix).sequence_mut(seq_id)
                {
                    seq.audio_tracks.retain(|track| !hidden.contains(&track.id));
                }
            }
            provider.project = visible_mix.clone();
            last_snapshot = Some(latest);
            resampler = None;
        }
        let project = &visible_mix;
        let Some(seq) = project.sequence(seq_id) else {
            buf.fill(0.0);
            return;
        };
        let n = buf.len() / ch.max(1);
        let seq_sr = seq.settings.sample_rate;
        // a 5.1 Mix plays as six channels (L, R, C, LFE, Ls, Rs) on a device with at least six
        use filmcraft_audio_dsp::channels::Layout;
        let layout = if ch >= 6 && seq.settings.audio_master == filmcraft_project::AudioChannels::Surround51 { Layout::Surround51 } else { Layout::Stereo };
        let mix = if seq_sr == sr {
            previews.mix_layout(project, seq_id, cursor, n, &provider, filmcraft_engine::previews::MixOutput { layout, mixdown })
        } else {
            // Mix at the sequence rate as one continuous stream, interpolated to the device rate
            // (started afresh when the rate or the channel layout changes while playing).
            let key = (seq_sr, layout);
            if resampler.as_ref().is_none_or(|(k, _)| *k != key) {
                resampler = Some((key, filmcraft_audio_dsp::resample::StreamResampler::new(seq_sr, sr)));
            }
            let Some((_, r)) = resampler.as_mut() else {
                buf.fill(0.0);
                return;
            };
            let channels = r.process(cursor, n, |s0, m| {
                previews.mix_layout(project, seq_id, s0, m, &provider, filmcraft_engine::previews::MixOutput { layout, mixdown }).channels
            });
            filmcraft_frame::AudioBuffer { sample_rate: sr, channels }
        };
        if layout == Layout::Surround51 {
            buf.fill(0.0);
            for (i, frame) in buf.chunks_mut(ch).enumerate() {
                for (c, x) in frame.iter_mut().take(6).enumerate() {
                    *x = mix.channels[c][i];
                }
            }
        } else {
            filmcraft_engine::settings::map_output(&mix.channels[0], &mix.channels[1.min(mix.channels.len() - 1)], buf, ch, map);
        }
        panels::voiceover::mix_cues(buf, ch, cursor, &cues);
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    #[test]
    fn live_mix_reads_media_imported_after_playback_started() {
        let mut session = Session::default();
        session.execute("file.newSequence", json!({"width":16,"height":16})).unwrap();
        let sequence = session.state.active_sequence.unwrap();
        let mut stream = playback_mix(&session, sequence, 48_000);
        let mut samples = [0.; 256];
        stream(0, &mut samples, 2);
        assert!(samples.iter().all(|sample| *sample == 0.));

        let waveform: Vec<_> = (0..48_000).flat_map(|i| {
            let sample = 0.3 * (std::f64::consts::TAU * 440. * f64::from(i) / 48_000.).sin() as f32;
            [sample, sample]
        }).collect();
        let wav = filmcraft_engine::previews::write_wav_f32(&waveform, 48_000);
        let media = filmcraft_engine::commands::import_bytes(&mut session, "/live-take.wav", wav.into(), None).unwrap();
        session.execute("timeline.place", json!({"item":media.0,"audioTrack":"A1","seconds":1.0})).unwrap();
        stream(24_000, &mut samples, 2);
        assert!(samples.iter().all(|sample| *sample == 0.));
        stream(48_000, &mut samples, 2);
        assert!(samples.iter().any(|sample| sample.abs() > 0.05));
        session.execute("mixer.setStrip", json!({"track":"A1","muted":true})).unwrap();
        stream(48_128, &mut samples, 2);
        assert!(samples.iter().all(|sample| sample.abs() < 1e-6));
    }
}
