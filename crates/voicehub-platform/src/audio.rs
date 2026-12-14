use std::sync::Arc;
use std::sync::atomic::{AtomicBool, Ordering};
use std::thread::{self, JoinHandle};
use std::time::Duration;

use cpal::traits::{DeviceTrait, HostTrait, StreamTrait};
use serde::{Deserialize, Serialize};

use crate::PlatformError;

pub const TARGET_SAMPLE_RATE: u32 = 16_000;
pub const CHUNK_SAMPLES: usize = 1_600; // 100 ms @ 16 kHz

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct InputDeviceInfo {
    pub index: usize,
    pub name: String,
    pub is_default: bool,
}

pub fn list_input_devices() -> Result<Vec<InputDeviceInfo>, PlatformError> {
    let host = cpal::default_host();
    let default_name = host.default_input_device().and_then(|d| d.name().ok());

    let devices = host
        .input_devices()
        .map_err(|e| PlatformError::Audio(e.to_string()))?;

    let mut out = Vec::new();
    for (idx, dev) in devices.enumerate() {
        let name = dev.name().unwrap_or_else(|_| format!("Input #{idx}"));
        let is_default = default_name.as_deref() == Some(name.as_str());
        out.push(InputDeviceInfo {
            index: idx,
            name,
            is_default,
        });
    }
    Ok(out)
}

/// Streaming down-mixer and linear resampler from `in_rate` / `channels` to 16 kHz mono f32.
#[derive(Debug, Clone)]
pub struct LinearResampler {
    in_rate: u32,
    out_rate: u32,
    channels: usize,
    pos: f64,
    prev_sample: f32,
    has_prev: bool,
}

impl LinearResampler {
    pub fn new(in_rate: u32, out_rate: u32, channels: usize) -> Self {
        Self {
            in_rate: in_rate.max(1),
            out_rate: out_rate.max(1),
            channels: channels.max(1),
            pos: 0.0,
            prev_sample: 0.0,
            has_prev: false,
        }
    }

    pub fn push_interleaved(&mut self, samples: &[f32]) -> Vec<f32> {
        let ch = self.channels;
        let frames = samples.len() / ch;
        if frames == 0 {
            return Vec::new();
        }

        let mut mono = Vec::with_capacity(frames);
        for frame in samples.chunks_exact(ch) {
            let sum: f32 = frame.iter().copied().sum();
            mono.push(sum / ch as f32);
        }

        if self.in_rate == self.out_rate {
            return mono;
        }

        let step = self.in_rate as f64 / self.out_rate as f64;
        let mut out = Vec::with_capacity(((frames as f64 / step) as usize) + 2);

        if !self.has_prev {
            self.prev_sample = mono[0];
            self.has_prev = true;
        }

        let len = mono.len() as f64;
        while self.pos < len {
            let idx = self.pos.floor() as isize;
            let frac = (self.pos - idx as f64) as f32;
            let s0 = if idx < 0 {
                self.prev_sample
            } else {
                mono[idx as usize]
            };
            let next_idx = idx + 1;
            let s1 = if (next_idx as usize) < mono.len() {
                mono[next_idx as usize]
            } else {
                break;
            };
            out.push(s0 + (s1 - s0) * frac);
            self.pos += step;
        }

        self.prev_sample = *mono.last().unwrap_or(&0.0);
        self.pos -= len;
        out
    }
}

/// Normalized RMS microphone level in `[0.0, 1.0]` for the 60 FPS overlay waveform.
pub fn compute_rms_level(samples: &[f32]) -> f32 {
    if samples.is_empty() {
        return 0.0;
    }
    let sum_sq: f64 = samples.iter().map(|&s| f64::from(s) * f64::from(s)).sum();
    let rms = (sum_sq / samples.len() as f64).sqrt() as f32;
    (rms * 6.0).clamp(0.0, 1.0)
}

pub type AudioChunkCallback = Arc<dyn Fn(Vec<f32>, f32) + Send + Sync>;

pub struct AudioRecorder {
    stop_flag: Arc<AtomicBool>,
    handle: Option<JoinHandle<()>>,
}

impl AudioRecorder {
    pub fn start(
        device_index: Option<usize>,
        on_chunk: AudioChunkCallback,
        on_error: Arc<dyn Fn(String) + Send + Sync>,
    ) -> Result<Self, PlatformError> {
        let stop_flag = Arc::new(AtomicBool::new(false));
        let stop_worker = Arc::clone(&stop_flag);
        let (ready_tx, ready_rx) = std::sync::mpsc::channel::<Result<(), PlatformError>>();

        let handle = thread::Builder::new()
            .name("voicehub-audio-in".to_string())
            .spawn(move || {
                let host = cpal::default_host();
                let device = match device_index {
                    Some(idx) => host
                        .input_devices()
                        .ok()
                        .and_then(|mut it| it.nth(idx))
                        .or_else(|| host.default_input_device()),
                    None => host.default_input_device(),
                };

                let Some(device) = device else {
                    let _ =
                        ready_tx.send(Err(PlatformError::Audio("Микрофон не найден".to_string())));
                    return;
                };

                let supported = match device.default_input_config() {
                    Ok(cfg) => cfg,
                    Err(e) => {
                        let _ = ready_tx.send(Err(PlatformError::Audio(e.to_string())));
                        return;
                    }
                };

                let sample_rate = supported.sample_rate().0;
                let channels = supported.channels() as usize;
                let sample_format = supported.sample_format();
                let stream_config: cpal::StreamConfig = supported.into();

                let mut resampler = LinearResampler::new(sample_rate, TARGET_SAMPLE_RATE, channels);
                let mut pending = Vec::<f32>::with_capacity(CHUNK_SAMPLES * 2);
                let cb_err = Arc::clone(&on_error);

                let stream_res = match sample_format {
                    cpal::SampleFormat::F32 => device.build_input_stream(
                        &stream_config,
                        move |data: &[f32], _| {
                            let resampled = resampler.push_interleaved(data);
                            pending.extend_from_slice(&resampled);
                            while pending.len() >= CHUNK_SAMPLES {
                                let chunk: Vec<f32> = pending.drain(..CHUNK_SAMPLES).collect();
                                let level = compute_rms_level(&chunk);
                                on_chunk(chunk, level);
                            }
                        },
                        move |err| cb_err(err.to_string()),
                        None,
                    ),
                    cpal::SampleFormat::I16 => device.build_input_stream(
                        &stream_config,
                        move |data: &[i16], _| {
                            let f32s: Vec<f32> =
                                data.iter().map(|&s| f32::from(s) / 32768.0).collect();
                            let resampled = resampler.push_interleaved(&f32s);
                            pending.extend_from_slice(&resampled);
                            while pending.len() >= CHUNK_SAMPLES {
                                let chunk: Vec<f32> = pending.drain(..CHUNK_SAMPLES).collect();
                                let level = compute_rms_level(&chunk);
                                on_chunk(chunk, level);
                            }
                        },
                        move |err| cb_err(err.to_string()),
                        None,
                    ),
                    cpal::SampleFormat::U16 => device.build_input_stream(
                        &stream_config,
                        move |data: &[u16], _| {
                            let f32s: Vec<f32> = data
                                .iter()
                                .map(|&s| (f32::from(s) - 32768.0) / 32768.0)
                                .collect();
                            let resampled = resampler.push_interleaved(&f32s);
                            pending.extend_from_slice(&resampled);
                            while pending.len() >= CHUNK_SAMPLES {
                                let chunk: Vec<f32> = pending.drain(..CHUNK_SAMPLES).collect();
                                let level = compute_rms_level(&chunk);
                                on_chunk(chunk, level);
                            }
                        },
                        move |err| cb_err(err.to_string()),
                        None,
                    ),
                    other => {
                        let _ = ready_tx.send(Err(PlatformError::Audio(format!(
                            "Неподдерживаемый формат сэмплов: {other:?}"
                        ))));
                        return;
                    }
                };

                let stream = match stream_res {
                    Ok(s) => s,
                    Err(e) => {
                        let _ = ready_tx.send(Err(PlatformError::Audio(e.to_string())));
                        return;
                    }
                };

                if let Err(e) = stream.play() {
                    let _ = ready_tx.send(Err(PlatformError::Audio(e.to_string())));
                    return;
                }

                let _ = ready_tx.send(Ok(()));
                while !stop_worker.load(Ordering::Relaxed) {
                    thread::sleep(Duration::from_millis(20));
                }
                drop(stream);
            })
            .map_err(|e| PlatformError::Audio(e.to_string()))?;

        match ready_rx.recv() {
            Ok(Ok(())) => Ok(Self {
                stop_flag,
                handle: Some(handle),
            }),
            Ok(Err(e)) => {
                let _ = handle.join();
                Err(e)
            }
            Err(_) => {
                let _ = handle.join();
                Err(PlatformError::Audio(
                    "Поток захвата аудио завершился неожиданно".to_string(),
                ))
            }
        }
    }

    pub fn stop(&mut self) {
        self.stop_flag.store(true, Ordering::Relaxed);
        if let Some(handle) = self.handle.take() {
            let _ = handle.join();
        }
    }
}

impl Drop for AudioRecorder {
    fn drop(&mut self) {
        self.stop();
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn resamples_48khz_stereo_to_16khz_mono() {
        let mut resampler = LinearResampler::new(48_000, 16_000, 2);
        // 4800 stereo frames = 9600 samples = 100 ms -> expect ~1600 mono frames
        let mut input = Vec::with_capacity(4_800 * 2);
        for _ in 0..4_800 {
            input.push(0.5);
            input.push(-0.1);
        }
        let out = resampler.push_interleaved(&input);
        assert!((1598..=1602).contains(&out.len()), "got {}", out.len());
        assert!((out[0] - 0.2).abs() < 1e-4);
    }

    #[test]
    fn rms_level_bounds() {
        assert_eq!(compute_rms_level(&[]), 0.0);
        assert_eq!(compute_rms_level(&[0.0; 100]), 0.0);
        assert_eq!(compute_rms_level(&[1.0; 100]), 1.0);
        let mid = compute_rms_level(&[0.05; 100]);
        assert!((mid - 0.3).abs() < 1e-5);
    }
}
