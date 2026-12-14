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

/// Recordings shorter than 300 ms discard silently without playing a stop tone (matches Hex).
pub fn should_play_stop_sound(duration_ms: u64) -> bool {
    duration_ms >= 300
}

/// Generate a soft dual-tone or low pulse scaled by `volume` (`0..=100`).
pub fn synthesize_tone(kind: SoundKind, sample_rate: u32, volume: u8) -> Vec<f32> {
    if volume == 0 || sample_rate == 0 {
        return Vec::new();
    }
    let gain = (f32::from(volume.min(100)) / 100.0) * 0.18;

    let (segments, seg_ms): (&[(f32, f32)], u32) = match kind {
        SoundKind::Start => (&[(520.0, 740.0)], 95),
        SoundKind::Stop => (&[(660.0, 440.0)], 95),
        SoundKind::Cancel => (&[(320.0, 220.0)], 115),
    };

    let seg_samples = ((sample_rate as u64 * u64::from(seg_ms)) / 1000) as usize;
    if seg_samples == 0 {
        return Vec::new();
    }

    let mut out = Vec::with_capacity(seg_samples * segments.len());
    let mut phase = 0.0f32;

    for &(f_start, f_end) in segments {
        for i in 0..seg_samples {
            let t = i as f32 / seg_samples as f32;
            let freq = f_start + (f_end - f_start) * t;
            // Smooth raised-sine envelope prevents clicks at start/end.
            let env = (t * std::f32::consts::PI).sin();
            phase = (phase + TAU * freq / sample_rate as f32) % TAU;
            out.push(phase.sin() * env * gain);
        }
    }
    out
}

/// Play feedback sound on the default output device without blocking the caller.
/// Fails silently if no audio output device is available.
pub fn play_sound_async(kind: SoundKind, volume: u8) {
    if volume == 0 {
        return;
    }
    thread::spawn(move || {
        let _ = play_blocking(kind, volume);
    });
}

fn play_blocking(kind: SoundKind, volume: u8) -> Result<(), ()> {
    let host = cpal::default_host();
    let device = host.default_output_device().ok_or(())?;
    let config = device.default_output_config().map_err(|_| ())?;
    let sample_rate = config.sample_rate().0;
    let channels = config.channels() as usize;
    let format = config.sample_format();
    let stream_cfg: cpal::StreamConfig = config.into();

    let samples = Arc::new(synthesize_tone(kind, sample_rate, volume));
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
}
