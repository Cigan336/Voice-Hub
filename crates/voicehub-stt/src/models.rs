use std::fs;
use std::io::{self, Read, Write};
use std::path::{Path, PathBuf};
use std::time::Duration;

use flate2::read::GzDecoder;
use serde::{Deserialize, Serialize};
use voicehub_core::config::default_data_dir;

use crate::SttError;

pub const TINYASR_MODEL_FILENAME: &str = "en-ru-uk.tzf";
pub const TINYASR_VAD_FILENAME: &str = "silero_vad.onnx";
pub const GIGAAM_DEV_FILENAME: &str = "GigaAM-Dev-Q8_0.gguf";
pub const GIGAAM_DEV_10K_FILENAME: &str = "GigaAM-Dev-10K-Q8_0.gguf";

pub const TINYASR_MODEL_GZ_URL: &str =
    "https://raw.githubusercontent.com/dkaraush/tinyasr/main/models/en-ru-uk.tzf.gz";
pub const TINYASR_VAD_GZ_URL: &str =
    "https://raw.githubusercontent.com/dkaraush/tinyasr/main/models/silero_vad.onnx.gz";
pub const GIGAAM_DEV_URL: &str =
    "https://huggingface.co/alesha-pro/GigaAM-Dev-GGUF/resolve/main/GigaAM-Dev-Q8_0.gguf";
pub const GIGAAM_DEV_10K_URL: &str =
    "https://huggingface.co/alesha-pro/GigaAM-Dev-GGUF/resolve/main/GigaAM-Dev-10K-Q8_0.gguf";

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case")]
pub enum ModelKind {
    TinyAsr,
    GigaAmDev,
    GigaAmDev10k,
    CustomGguf { path: PathBuf },
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize, Deserialize)]
pub struct ModelDescriptor {
    pub id: String,
    pub name: String,
    pub description: String,
    pub engine: String,
    pub size_mb: u64,
    pub installed: bool,
    pub path: PathBuf,
}

pub fn default_models_dir() -> PathBuf {
    default_data_dir().join("models")
}

pub fn list_models(models_dir: &Path, custom_path: Option<&Path>) -> Vec<ModelDescriptor> {
    let tinyasr_path = models_dir.join(TINYASR_MODEL_FILENAME);
    let vad_path = models_dir.join(TINYASR_VAD_FILENAME);
    let gigaam_path = models_dir.join(GIGAAM_DEV_FILENAME);
    let gigaam_10k_path = models_dir.join(GIGAAM_DEV_10K_FILENAME);

    let mut out = vec![
        ModelDescriptor {
            id: "tinyasr".to_string(),
            name: "tinyasr (Zipformer RU/EN/UK)".to_string(),
            description: "Лёгкая потоковая модель из Telegram (~0.24 с, пословный стриминг)"
                .to_string(),
            engine: "tinyasr".to_string(),
            size_mb: 32,
            installed: is_nonempty_file(&tinyasr_path) && is_nonempty_file(&vad_path),
            path: tinyasr_path,
        },
        ModelDescriptor {
            id: "gigaam-dev".to_string(),
            name: "GigaAM-Dev (IT-термины, баланс)".to_string(),
            description: "Основная модель для диктовки: чистый русский + IT-термины (MIT)"
                .to_string(),
            engine: "gigaam".to_string(),
            size_mb: 243,
            installed: is_nonempty_file(&gigaam_path),
            path: gigaam_path,
        },
        ModelDescriptor {
            id: "gigaam-dev-10k".to_string(),
            name: "GigaAM-Dev 10K (расширенные термины)".to_string(),
            description: "+10 000 редких IT-терминов; возможны ложные срабатывания на обычной речи"
                .to_string(),
            engine: "gigaam".to_string(),
            size_mb: 243,
            installed: is_nonempty_file(&gigaam_10k_path),
            path: gigaam_10k_path,
        },
    ];

    if let Some(custom) = custom_path
        && !custom.as_os_str().is_empty()
    {
        out.push(ModelDescriptor {
            id: "custom-gguf".to_string(),
            name: format!(
                "Свой GGUF ({})",
                custom
                    .file_name()
                    .and_then(|s| s.to_str())
                    .unwrap_or("model.gguf")
            ),
            description: custom.display().to_string(),
            engine: "gigaam".to_string(),
            size_mb: fs::metadata(custom)
                .map(|m| m.len() / (1024 * 1024))
                .unwrap_or(0),
            installed: is_nonempty_file(custom),
            path: custom.to_path_buf(),
        });
    }

    out
}

pub fn is_nonempty_file(path: &Path) -> bool {
    fs::metadata(path)
        .map(|m| m.is_file() && m.len() > 0)
        .unwrap_or(false)
}

/// Download a file (and optionally gunzip) atomically via a `.part` temporary file.
pub fn download_file_atomic(
    url: &str,
    dest: &Path,
    gunzip: bool,
    progress_cb: Option<&dyn Fn(u64, Option<u64>)>,
) -> Result<PathBuf, SttError> {
    if is_nonempty_file(dest) {
        return Ok(dest.to_path_buf());
    }
    if let Some(parent) = dest.parent() {
        fs::create_dir_all(parent)?;
    }

    let client = reqwest::blocking::Client::builder()
        .timeout(Duration::from_secs(300))
        .build()?;

    let response = client.get(url).send()?.error_for_status()?;
    let total = response.content_length();

    if gunzip {
        let gz_part = dest.with_extension("gz.part");
        let out_part = dest.with_extension("part");
        let stream_res = stream_to_file(response, &gz_part, total, progress_cb);
        if let Err(err) = stream_res {
            let _ = fs::remove_file(&gz_part);
            return Err(err);
        }
        let unpack_res = unpack_gzip_file(&gz_part, &out_part);
        let _ = fs::remove_file(&gz_part);
        if let Err(err) = unpack_res {
            let _ = fs::remove_file(&out_part);
            return Err(err);
        }
        finalize_part(&out_part, dest)
    } else {
        let out_part = dest.with_extension("part");
        if let Err(err) = stream_to_file(response, &out_part, total, progress_cb) {
            let _ = fs::remove_file(&out_part);
            return Err(err);
        }
        finalize_part(&out_part, dest)
    }
}

fn stream_to_file<R: Read>(
    mut reader: R,
    part_path: &Path,
    total: Option<u64>,
    progress_cb: Option<&dyn Fn(u64, Option<u64>)>,
) -> Result<(), SttError> {
    let mut file = fs::File::create(part_path)?;
    let mut buf = [0u8; 64 * 1024];
    let mut downloaded = 0u64;
    loop {
        let n = reader.read(&mut buf)?;
        if n == 0 {
            break;
        }
        file.write_all(&buf[..n])?;
        downloaded += n as u64;
        if let Some(cb) = progress_cb {
            cb(downloaded, total);
        }
    }
    file.flush()?;
    if downloaded == 0 {
        return Err(SttError::Io(io::Error::new(
            io::ErrorKind::UnexpectedEof,
            "Скачанный файл пуст",
        )));
    }
    Ok(())
}

pub fn unpack_gzip_file(gz_path: &Path, out_path: &Path) -> Result<(), SttError> {
    let gz_file = fs::File::open(gz_path)?;
    let mut decoder = GzDecoder::new(gz_file);
    let mut out_file = fs::File::create(out_path)?;
    let copied = io::copy(&mut decoder, &mut out_file)?;
    out_file.flush()?;
    if copied == 0 {
        return Err(SttError::Io(io::Error::new(
            io::ErrorKind::InvalidData,
            "Распакованный gzip-файл пуст",
        )));
    }
    Ok(())
}

fn finalize_part(part: &Path, dest: &Path) -> Result<PathBuf, SttError> {
    if dest.exists() {
        let _ = fs::remove_file(dest);
    }
    if let Err(err) = fs::rename(part, dest) {
        let _ = fs::remove_file(part);
        return Err(SttError::Io(err));
    }
    Ok(dest.to_path_buf())
}

pub type NamedProgressCallback<'a> = &'a dyn Fn(&str, u64, Option<u64>);

pub fn ensure_tinyasr_models(
    models_dir: &Path,
    progress_cb: Option<NamedProgressCallback<'_>>,
) -> Result<(PathBuf, PathBuf), SttError> {
    let asr_dest = models_dir.join(TINYASR_MODEL_FILENAME);
    let vad_dest = models_dir.join(TINYASR_VAD_FILENAME);

    let asr_cb = progress_cb
        .map(|cb| move |done: u64, total: Option<u64>| cb(TINYASR_MODEL_FILENAME, done, total));
    let vad_cb = progress_cb
        .map(|cb| move |done: u64, total: Option<u64>| cb(TINYASR_VAD_FILENAME, done, total));

    let asr = download_file_atomic(
        TINYASR_MODEL_GZ_URL,
        &asr_dest,
        true,
        asr_cb.as_ref().map(|f| f as &dyn Fn(u64, Option<u64>)),
    )?;
    let vad = download_file_atomic(
        TINYASR_VAD_GZ_URL,
        &vad_dest,
        true,
        vad_cb.as_ref().map(|f| f as &dyn Fn(u64, Option<u64>)),
    )?;
    Ok((asr, vad))
}

pub fn ensure_gigaam_model(
    models_dir: &Path,
    variant_10k: bool,
    progress_cb: Option<&dyn Fn(u64, Option<u64>)>,
) -> Result<PathBuf, SttError> {
    let (url, filename) = if variant_10k {
        (GIGAAM_DEV_10K_URL, GIGAAM_DEV_10K_FILENAME)
    } else {
        (GIGAAM_DEV_URL, GIGAAM_DEV_FILENAME)
    };
    let dest = models_dir.join(filename);
    download_file_atomic(url, &dest, false, progress_cb)
}

#[cfg(test)]
mod tests {
    use super::*;
    use flate2::Compression;
    use flate2::write::GzEncoder;

    #[test]
    fn lists_models_and_unpacks_gzip() {
        let dir = std::env::temp_dir().join(format!("voicehub_models_test_{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();

        let models = list_models(&dir, None);
        assert_eq!(models.len(), 3);
        assert!(models.iter().all(|m| !m.installed));

        let gz_path = dir.join("sample.tzf.gz");
        let out_path = dir.join("en-ru-uk.tzf");
        {
            let f = fs::File::create(&gz_path).unwrap();
            let mut enc = GzEncoder::new(f, Compression::default());
            enc.write_all(b"fake-tinyasr-payload").unwrap();
            enc.finish().unwrap();
        }
        unpack_gzip_file(&gz_path, &out_path).unwrap();
        assert_eq!(fs::read(&out_path).unwrap(), b"fake-tinyasr-payload");

        let _ = fs::remove_dir_all(&dir);
    }
}
