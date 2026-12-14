use std::f32::consts::TAU;
use std::sync::Arc;
use std::sync::atomic::{AtomicUsize, Ordering};
use std::thread;
use std::time::Duration;

use cpal::traits::{DeviceTrait, HostTrait, StreamTrait};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SoundKind {
    Start,
    Stop,
    Cancel,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SoundPreset {
    Soft,
    Chime,
    Pop,
    Synth,
    Deep,
}

impl SoundPreset {
    pub fn parse(raw: &str) -> Self {
        match raw.trim().to_ascii_lowercase().as_str() {
            "chime" => Self::Chime,
            "pop" => Self::Pop,
            "synth" => Self::Synth,
            "deep" => Self::Deep,
            _ => Self::Soft,
        }
    }
}

/// Recordings shorter than 300 ms discard silently without playing a stop tone (matches Hex).
pub fn should_play_stop_sound(duration_ms: u64) -> bool {
    duration_ms >= 300
}

fn push_tone_segment(
    out: &mut Vec<f32>,
    phase: &mut f32,
    sample_rate: u32,
    f_start: f32,
    f_end: f32,
    ms: u32,
    gain: f32,
    harmonic: bool,
    decay: f32,
) {
    let samples = ((sample_rate as u64 * u64::from(ms)) / 1000) as usize;
    for i in 0..samples {
        let t = i as f32 / samples as f32;
        let freq = f_start + (f_end - f_start) * t;
        let env = (t * std::f32::consts::PI).sin() * (-decay * t).exp();
        *phase = (*phase + TAU * freq / sample_rate as f32) % TAU;
        let wave = if harmonic {
            (phase.sin() + 0.25 * (2.0 * *phase).sin()) * 0.8
        } else {
            phase.sin()
        };
        out.push(wave * env * gain);
    }
}

/// Generate a cue scaled by `volume` (`0..=100`) using the requested `SoundPreset`.
pub fn synthesize_tone_with_preset(
    kind: SoundKind,
    preset: SoundPreset,
    sample_rate: u32,
    volume: u8,
) -> Vec<f32> {
    if volume == 0 || sample_rate == 0 {
        return Vec::new();
    }
    let gain = (f32::from(volume.min(100)) / 100.0) * 0.18;
    let mut out = Vec::new();
    let mut phase = 0.0f32;

    match preset {
        SoundPreset::Soft => {
            let (f0, f1, ms) = match kind {
                SoundKind::Start => (520.0, 740.0, 95),
                SoundKind::Stop => (660.0, 440.0, 95),
                SoundKind::Cancel => (320.0, 220.0, 115),
            };
            push_tone_segment(
                &mut out,
                &mut phase,
                sample_rate,
                f0,
                f1,
                ms,
                gain,
                false,
                0.0,
            );
        }
        SoundPreset::Chime => {
            let (f0, f1) = match kind {
                SoundKind::Start => (587.0, 880.0),
                SoundKind::Stop => (784.0, 523.0),
                SoundKind::Cancel => (392.0, 261.0),
            };
            push_tone_segment(
                &mut out,
                &mut phase,
                sample_rate,
                f0,
                f0,
                60,
                gain,
                true,
                1.4,
            );
            push_tone_segment(
                &mut out,
                &mut phase,
                sample_rate,
                f1,
                f1,
                60,
                gain,
                true,
                1.4,
            );
        }
        SoundPreset::Pop => {
            let (f0, f1) = match kind {
                SoundKind::Start => (380.0, 960.0),
                SoundKind::Stop => (720.0, 300.0),
                SoundKind::Cancel => (260.0, 150.0),
            };
            push_tone_segment(
                &mut out,
                &mut phase,
                sample_rate,
                f0,
                f1,
                48,
                gain,
                false,
                0.6,
            );
        }
        SoundPreset::Synth => {
            let (f0, f1) = match kind {
                SoundKind::Start => (660.0, 990.0),
                SoundKind::Stop => (880.0, 587.0),
                SoundKind::Cancel => (330.0, 220.0),
            };
            push_tone_segment(
                &mut out,
                &mut phase,
                sample_rate,
                f0,
                f0,
                50,
                gain,
                false,
                0.4,
            );
            let gap_samples = ((sample_rate as u64 * 15) / 1000) as usize;
            out.resize(out.len() + gap_samples, 0.0);
            phase = 0.0;
            push_tone_segment(
                &mut out,
                &mut phase,
                sample_rate,
                f1,
                f1,
                50,
                gain,
                false,
                0.4,
            );
        }
        SoundPreset::Deep => {
            let (f0, f1) = match kind {
                SoundKind::Start => (240.0, 360.0),
                SoundKind::Stop => (320.0, 210.0),
                SoundKind::Cancel => (190.0, 130.0),
            };
            push_tone_segment(
                &mut out,
                &mut phase,
                sample_rate,
                f0,
                f1,
                105,
                gain,
                false,
                0.0,
            );
        }
    }

    out
}

/// Generate a soft dual-tone or low pulse scaled by `volume` (`0..=100`).
pub fn synthesize_tone(kind: SoundKind, sample_rate: u32, volume: u8) -> Vec<f32> {
    synthesize_tone_with_preset(kind, SoundPreset::Soft, sample_rate, volume)
}

/// Play feedback sound on the default output device without blocking the caller.
/// Fails silently if no audio output device is available.
pub fn play_sound_async(kind: SoundKind, volume: u8) {
    play_sound_with_preset_async(kind, SoundPreset::Soft, volume);
}

/// Play feedback sound with a specific preset on the default output device asynchronously.
pub fn play_sound_with_preset_async(kind: SoundKind, preset: SoundPreset, volume: u8) {
    if volume == 0 {
        return;
    }
    thread::spawn(move || {
        let _ = play_blocking(kind, preset, volume);
    });
}

fn play_blocking(kind: SoundKind, preset: SoundPreset, volume: u8) -> Result<(), ()> {
    let host = cpal::default_host();
    let device = host.default_output_device().ok_or(())?;
    let config = device.default_output_config().map_err(|_| ())?;
    let sample_rate = config.sample_rate().0;
    let channels = config.channels() as usize;
    let format = config.sample_format();
    let stream_cfg: cpal::StreamConfig = config.into();

    let samples = Arc::new(synthesize_tone_with_preset(
        kind,
        preset,
        sample_rate,
        volume,
    ));
    if samples.is_empty() {
        return Ok(());
    }
    let total_frames = samples.len();
    let cursor = Arc::new(AtomicUsize::new(0));
    let cur_cb = Arc::clone(&cursor);
    let samples_cb = Arc::clone(&samples);

    let stream = match format {
        cpal::SampleFormat::F32 => device
            .build_output_stream(
                &stream_cfg,
                move |data: &mut [f32], _| {
                    let mut idx = cur_cb.load(Ordering::Relaxed);
                    for frame in data.chunks_mut(channels) {
                        let s = samples_cb.get(idx).copied().unwrap_or(0.0);
                        for ch in frame {
                            *ch = s;
                        }
                        if idx < total_frames {
                            idx += 1;
                        }
                    }
                    cur_cb.store(idx, Ordering::Relaxed);
                },
                |_| {},
                None,
            )
            .map_err(|_| ())?,
        cpal::SampleFormat::I16 => device
            .build_output_stream(
                &stream_cfg,
                move |data: &mut [i16], _| {
                    let mut idx = cur_cb.load(Ordering::Relaxed);
                    for frame in data.chunks_mut(channels) {
                        let s = (samples_cb.get(idx).copied().unwrap_or(0.0) * 32767.0) as i16;
                        for ch in frame {
                            *ch = s;
                        }
                        if idx < total_frames {
                            idx += 1;
                        }
                    }
                    cur_cb.store(idx, Ordering::Relaxed);
                },
                |_| {},
                None,
            )
            .map_err(|_| ())?,
        _ => return Err(()),
    };

    stream.play().map_err(|_| ())?;
    let duration_ms = ((total_frames as u64 * 1000) / u64::from(sample_rate.max(1))) + 60;
    thread::sleep(Duration::from_millis(duration_ms));
    drop(stream);
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn synthesizes_tones_and_respects_volume() {
        assert!(synthesize_tone(SoundKind::Start, 48_000, 0).is_empty());
        let start = synthesize_tone(SoundKind::Start, 48_000, 50);
        let stop = synthesize_tone(SoundKind::Stop, 48_000, 100);
        let cancel = synthesize_tone(SoundKind::Cancel, 48_000, 75);
        assert!(!start.is_empty());
        assert!(!stop.is_empty());
        assert!(!cancel.is_empty());
        assert!(start.iter().all(|&s| s.abs() <= 0.2));
    }

    #[test]
    fn short_taps_skip_stop_sound() {
        assert!(!should_play_stop_sound(0));
        assert!(!should_play_stop_sound(299));
        assert!(should_play_stop_sound(300));
    }

    #[test]
    fn all_sound_presets_synthesize_bounded_waveforms() {
        let presets = [
            ("soft", SoundPreset::Soft),
            ("chime", SoundPreset::Chime),
            ("pop", SoundPreset::Pop),
            ("synth", SoundPreset::Synth),
            ("deep", SoundPreset::Deep),
        ];
        for (name, expected) in presets {
            assert_eq!(SoundPreset::parse(name), expected);
            for kind in [SoundKind::Start, SoundKind::Stop, SoundKind::Cancel] {
                let pcm = synthesize_tone_with_preset(kind, expected, 48_000, 100);
                assert!(!pcm.is_empty());
                assert!(pcm.iter().all(|&s| s.abs() <= 0.2));
            }
        }
        assert_eq!(SoundPreset::parse("unknown"), SoundPreset::Soft);
    }
}
