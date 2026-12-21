"""Local, cacheable four-stem target preparation for K3 vocal-priority fitting.

This module prepares PCM for the high-quality product path. It does not apply
the K3 high shelf to returned PCM or fit Factorio sounds.
The optional separator runs in a separate Python environment through
``python -m demucs_infer``.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import uuid
from typing import Mapping

import numpy as np
import soundfile as sf

from .converter_dsp import high_shelf_target
from .converter_profile import PROFILE, AUDIO_PROFILE_SHA

RATE = 44_100
TICK_SAMPLES = RATE // 60
TARGET_VERSION = "k3-vocal-priority-exp3db-target-v1"
DEFAULT_GAINS = {
    "vocals": 1.0,
    "drums": 10.0 ** (-3.0 / 20.0),
    "bass": 0.9,
    "other": 0.9,
}
STEM_NAMES = tuple(DEFAULT_GAINS)
DEFAULT_MODEL = "htdemucs"
DEFAULT_OVERLAP = 0.25
DEFAULT_SEGMENT_SECONDS = 7
DEFAULT_SHIFTS = 0


def _canonical_json(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False).encode("utf-8")


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _audio_array(value: np.ndarray, label: str) -> np.ndarray:
    array = np.asarray(value, dtype=np.float32)
    if array.ndim != 2 or array.shape[1] != 2 or array.shape[0] == 0:
        raise ValueError(f"{label} must be a non-empty (samples, 2) stereo array.")
    if not np.all(np.isfinite(array)):
        raise ValueError(f"{label} contains NaN or infinite samples.")
    return np.ascontiguousarray(array)


def _pcm_identity(array: np.ndarray) -> str:
    audio = np.ascontiguousarray(array, dtype=np.float32)
    header = _canonical_json({"dtype": "<f4", "shape": list(audio.shape), "rate": RATE})
    return _sha256_bytes(header + audio.astype("<f4", copy=False).tobytes())


def _default_cache_root() -> Path:
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / "factouh" / "cache" / "vocal-priority"
    return Path.home() / ".cache" / "factouh" / "vocal-priority"


def _validate_source_and_duration(source: np.ndarray, media_ticks: int | None) -> int:
    seconds = len(source) / RATE
    if seconds > 300.0 + 1.0 / RATE:
        raise ValueError("Vocal-priority preparation supports audio up to 300 seconds.")
    minimum_ticks = math.ceil(len(source) / TICK_SAMPLES)
    if media_ticks is None:
        # Video audio is padded to its 30 fps frame grid by the public pipeline.
        media_ticks = 2 * math.ceil(len(source) * 30 / RATE)
    if isinstance(media_ticks, bool) or not isinstance(media_ticks, (int, np.integer)):
        raise ValueError("media_ticks must be an integer.")
    if media_ticks < minimum_ticks or media_ticks <= 0:
        raise ValueError("media_ticks would truncate the source PCM.")
    if media_ticks > 300 * 60:
        raise ValueError("media_ticks exceeds the 300-second media limit.")
    return int(media_ticks)


def _reference_for_k3(source: np.ndarray, media_ticks: int) -> np.ndarray:
    """Match converter_audio.reference_audio, including gain and padded margins."""
    normalized = np.zeros((media_ticks * TICK_SAMPLES, 2), dtype=np.float32)
    count = min(len(source), len(normalized))
    normalized[:count] = source[:count] * float(PROFILE["input_gain"])
    warmup = int(PROFILE["warmup_ticks"])
    tail = int(PROFILE["tail_ticks"])
    return np.pad(normalized, ((warmup * TICK_SAMPLES, tail * TICK_SAMPLES), (0, 0)))


def _rms(audio: np.ndarray) -> float:
    values = np.asarray(audio, dtype=np.float64)
    return float(np.sqrt(np.mean(values * values))) if values.size else 0.0


def mix_stem_target(source: np.ndarray, stems: Mapping[str, np.ndarray],
                    gains: Mapping[str, float] | None = None
                    ) -> tuple[np.ndarray, dict[str, object]]:
    """Apply per-stem gains while preserving the source/separation residual.

    ``target = source + sum((gain[name] - 1) * stem[name])``. The returned PCM
    remains pre-input-gain and pre-high-shelf. No stem is peak/RMS normalized.
    """
    original = _audio_array(source, "source")
    if not isinstance(stems, Mapping) or set(stems) != set(STEM_NAMES):
        raise ValueError(f"stems must contain exactly {', '.join(STEM_NAMES)}.")
    input_weights = dict(DEFAULT_GAINS if gains is None else gains)
    if set(input_weights) != set(STEM_NAMES):
        raise ValueError(f"gains must contain exactly {', '.join(STEM_NAMES)}.")
    weight: dict[str, float] = {}
    for name, value in input_weights.items():
        if isinstance(value, bool) or not np.isfinite(value) or value < 0 or value > 2:
            raise ValueError(f"Gain for {name} must be finite and within 0..2.")
        weight[name] = float(value)
    validated: dict[str, np.ndarray] = {}
    for name in STEM_NAMES:
        part = _audio_array(stems[name], f"{name} stem")
        if part.shape != original.shape:
            raise ValueError(f"{name} stem is not sample-aligned with source PCM.")
        validated[name] = part
    reconstruction = np.zeros_like(original, dtype=np.float64)
    target = original.astype(np.float64)
    for name in STEM_NAMES:
        part = validated[name].astype(np.float64)
        reconstruction += part
        target += (weight[name] - 1.0) * part
    residual = original.astype(np.float64) - reconstruction
    target = np.ascontiguousarray(target, dtype=np.float32)
    report = {
        "method": "source-preserving four-stem remix",
        "gains": weight,
        "stem_order": list(STEM_NAMES),
        "residual_preserved": True,
        "residual_rms": _rms(residual),
        "residual_relative_rms": _rms(residual) / max(_rms(original), 1e-20),
        "source_rms": _rms(original),
        "mixed_rms_before_global_match": _rms(target),
        "per_stem_normalization": False,
        "input_gain_applied_to_returned_pcm": False,
        "k3_high_shelf_applied_to_returned_pcm": False,
    }
    return target, report


def _worker_identity(worker_python: str | os.PathLike[str], model: str,
                     requested_device: str) -> tuple[dict[str, object], str]:
    executable = str(Path(worker_python).expanduser().resolve())
    if not Path(executable).is_file():
        raise FileNotFoundError(f"Demucs worker Python does not exist: {executable}")
    query = r'''
import importlib.metadata as m, json, pathlib, sys
try:
    import torch
    torch_version = torch.__version__
    cuda_version = torch.version.cuda
    cuda_available = bool(torch.cuda.is_available())
except Exception as exc:
    raise SystemExit("PyTorch import failed: " + repr(exc))
try:
    package_version = m.version("demucs-infer")
    import demucs_infer
except Exception as exc:
    raise SystemExit("demucs-infer is unavailable: " + repr(exc))
root = pathlib.Path(demucs_infer.__file__).parent / "remote"
files = (root / "files.txt").read_text(encoding="utf-8")
import yaml
config_path = root / (sys.argv[1] + ".yaml")
if config_path.is_file():
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    signatures = config.get("models", [])
else:
    signatures = [sys.argv[1]]
checkpoints = []
for signature in signatures:
    checkpoint = next((line.strip() for line in files.splitlines()
                       if line.strip().startswith(signature + "-")), None)
    checkpoints.append(checkpoint or signature)
print(json.dumps({"separator": "demucs-infer", "version": package_version,
                  "torch_version": str(torch_version), "cuda_version": cuda_version,
                  "cuda_available": cuda_available, "model": sys.argv[1],
                  "model_signatures": signatures,
                  "checkpoint_filenames": checkpoints,
                  "requested_device": sys.argv[2]}))
'''
    result = subprocess.run([executable, "-c", query, model, requested_device],
                            check=False, capture_output=True, text=True, timeout=60,
                            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if result.returncode:
        raise RuntimeError("The selected worker does not provide a usable local "
                           f"demucs-infer backend. {result.stderr[-2000:]}")
    try:
        info = json.loads(result.stdout.strip().splitlines()[-1])
    except (IndexError, json.JSONDecodeError) as exc:
        raise RuntimeError("Could not read Demucs worker identity.") from exc
    if info.get("model") != model:
        raise ValueError("Unexpected worker model identity.")
    info["worker_python"] = executable
    info["requested_device"] = requested_device
    if requested_device == 'cuda' and not info.get('cuda_available'):
        raise ValueError('已选择CUDA，但四轨分离运行环境的PyTorch不支持可用CUDA。')
    info["resolved_device"] = ("cuda" if requested_device == "auto" and info.get("cuda_available")
                               else "cpu" if requested_device == "auto" else requested_device)
    info["worker_executable_sha256"] = _sha256_file(Path(executable))
    info["model_version_identity"] = info.get("checkpoint_filenames") or info.get("model_signatures")
    return info, executable


def _load_stem_cache(folder: Path, identity: Mapping[str, object], shape: tuple[int, int]
                     ) -> tuple[dict[str, np.ndarray], dict[str, str]] | None:
    manifest_path = folder / "stems.json"
    if not manifest_path.is_file():
        return None
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        if manifest.get("identity") != identity:
            return None
        result = {}
        hashes = {}
        for name in STEM_NAMES:
            path = folder / f"{name}.npy"
            if not path.is_file() or _sha256_file(path) != manifest["files"][name]["sha256"]:
                return None
            array = _audio_array(np.load(path, allow_pickle=False), f"cached {name} stem")
            if array.shape != shape:
                return None
            result[name] = array
            hashes[name] = _pcm_identity(array)
        return result, hashes
    except (OSError, ValueError, KeyError, TypeError, json.JSONDecodeError):
        return None


def _save_stem_cache(folder: Path, identity: Mapping[str, object],
                     stems: Mapping[str, np.ndarray]) -> dict[str, str]:
    folder.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=f".{folder.name}-", dir=folder.parent))
    hashes = {}
    try:
        files = {}
        for name in STEM_NAMES:
            path = staging / f"{name}.npy"
            np.save(path, np.asarray(stems[name], dtype=np.float32), allow_pickle=False)
            files[name] = {"sha256": _sha256_file(path), "pcm_sha256": _pcm_identity(stems[name])}
            hashes[name] = files[name]["pcm_sha256"]
        manifest = {"identity": dict(identity), "files": files}
        (staging / "stems.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        try:
            staging.rename(folder)
        except OSError:
            # Another local process may have completed the same cache key.
            existing = _load_stem_cache(folder, identity, next(iter(stems.values())).shape)
            if existing is not None:
                shutil.rmtree(staging, ignore_errors=True)
                return existing[1]
            if folder.exists():
                quarantine = folder.with_name(f"{folder.name}.invalid-{time.time_ns()}")
                folder.rename(quarantine)
                staging.rename(folder)
            else:
                raise
        return hashes
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise


def _run_demucs_worker(executable: str, source: np.ndarray, model: str,
                       device: str, overlap: float, segment_seconds: int,
                       shifts: int, work_root: Path) -> dict[str, np.ndarray]:
    work_root.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="demucs-input-", dir=work_root) as temp_name:
        temp = Path(temp_name)
        input_path = temp / "source.wav"
        output_path = temp / "output"
        # FLOAT avoids an implicit PCM16 quantization and does not normalize.
        sf.write(input_path, source, RATE, subtype="FLOAT", format="WAV")
        command = [executable, "-m", "demucs_infer", "-n", model,
                   "--shifts", str(shifts), "--segment", str(segment_seconds),
                   "--overlap", str(overlap), "--float32", "--clip-mode", "none",
                   "--device", device, "--out", str(output_path), str(input_path)]
        result = subprocess.run(command, check=False, capture_output=True, text=True,
                                timeout=60 * 60,
                                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        if result.returncode:
            raise RuntimeError("Local Demucs separation failed. " + result.stderr[-4000:])
        stems = {}
        expected = output_path / model / input_path.stem
        for name in STEM_NAMES:
            path = expected / f"{name}.wav"
            if not path.is_file():
                raise RuntimeError(f"Demucs worker did not produce the {name} stem.")
            audio, sample_rate = sf.read(path, dtype="float32", always_2d=True)
            if sample_rate != RATE or audio.shape != source.shape:
                raise ValueError(f"Demucs {name} stem is not aligned 44.1 kHz stereo PCM.")
            stems[name] = _audio_array(audio, f"Demucs {name} stem")
        return stems


def _write_target_cache(folder: Path, identity: Mapping[str, object], target: np.ndarray,
                        report: Mapping[str, object]) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    target_tmp = folder / f".target-{uuid.uuid4().hex}.tmp.npy"
    report_tmp = folder / f".target-report-{uuid.uuid4().hex}.tmp.json"
    try:
        with target_tmp.open("wb") as stream:
            np.save(stream, np.asarray(target, dtype=np.float32), allow_pickle=False)
        report_value = dict(report)
        report_value["cache_identity"] = dict(identity)
        report_value["target_cache_file_sha256"] = _sha256_file(target_tmp)
        report_tmp.write_text(json.dumps(report_value, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(target_tmp, folder / "target.npy")
        os.replace(report_tmp, folder / "target_report.json")
    finally:
        target_tmp.unlink(missing_ok=True)
        report_tmp.unlink(missing_ok=True)


def prepare_vocal_priority(
    source: np.ndarray,
    stems: Mapping[str, np.ndarray] | None = None,
    *,
    worker_python: str | os.PathLike[str] | None = None,
    cache_dir: str | os.PathLike[str] | None = None,
    model: str = DEFAULT_MODEL,
    separator_version: str | None = None,
    media_ticks: int | None = None,
    gains: Mapping[str, float] | None = None,
    device: str = "auto",
    overlap: float = DEFAULT_OVERLAP,
    segment_seconds: int = DEFAULT_SEGMENT_SECONDS,
    shifts: int = DEFAULT_SHIFTS,
) -> tuple[np.ndarray, dict[str, object]]:
    """Separate/remix PCM and match its RMS to the accepted 13-second K3 target.

    Returned PCM is raw-domain remix PCM, with one scalar RMS match applied.
    It does not include converter ``input_gain`` or the final K3 +2 dB high
    shelf. The downstream fitting path must still apply each once as before.

    A supplied ``stems`` mapping bypasses the worker, which makes testing and
    already-separated local material straightforward. Missing stems require an
    explicit isolated worker interpreter. No package or model is installed.
    """
    started = time.perf_counter()
    original = _audio_array(source, "source")
    ticks = _validate_source_and_duration(original, media_ticks)
    if not isinstance(model, str) or not model or any(c not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-" for c in model):
        raise ValueError("model must be a non-empty Demucs model name.")
    if not isinstance(device, str) or device not in ("auto", "cpu", "cuda"):
        raise ValueError("device must be auto, cpu, or cuda.")
    if not np.isfinite(overlap) or not 0 <= overlap < 1:
        raise ValueError("overlap must be finite and within 0..1.")
    if isinstance(segment_seconds, bool) or not isinstance(segment_seconds, int) or not 1 <= segment_seconds <= 7:
        raise ValueError("htdemucs segment_seconds must be an integer within 1..7.")
    if isinstance(shifts, bool) or not isinstance(shifts, int) or shifts < 0:
        raise ValueError("shifts must be a nonnegative integer.")

    source_sha = _pcm_identity(original)
    cache_root = Path(cache_dir) if cache_dir is not None else _default_cache_root()
    cache_root = cache_root.expanduser().resolve()
    separator_seconds = 0.0
    worker_identity_seconds = 0.0
    if stems is None:
        if worker_python is None:
            raise ValueError("Supply aligned stems or an isolated worker_python path.")
        worker_identity_started = time.perf_counter()
        worker_info, executable = _worker_identity(worker_python, model, device)
        worker_identity_seconds = time.perf_counter() - worker_identity_started
        separator_version = str(worker_info["version"])
        resolved_device = str(worker_info["resolved_device"])
        separator_identity: dict[str, object] = {
            "separator": "demucs-infer",
            "version": separator_version,
            "model": model,
            "model_version_identity": worker_info["model_version_identity"],
            "worker_python_sha256": worker_info["worker_executable_sha256"],
            "torch_version": worker_info["torch_version"],
            "cuda_version": worker_info["cuda_version"],
            "device": resolved_device,
            "overlap": float(overlap),
            "segment_seconds": segment_seconds,
            "shifts": shifts,
            "float32_output": True,
            "clip_mode": "none",
        }
        stem_identity = {"version": "demucs-stems-v1", "pcm_sha256": source_sha,
                         "separator": separator_identity}
        stem_key = _sha256_bytes(_canonical_json(stem_identity))
        stem_folder = cache_root / "stems" / stem_key
        cached = _load_stem_cache(stem_folder, stem_identity, original.shape)
        cache_hit = cached is not None
        if cached is None:
            separator_started = time.perf_counter()
            generated = _run_demucs_worker(executable, original, model, resolved_device,
                                           float(overlap), segment_seconds, shifts,
                                           cache_root / "worker-tmp")
            separator_seconds = time.perf_counter() - separator_started
            if set(generated) != set(STEM_NAMES) or any(v.shape != original.shape for v in generated.values()):
                raise ValueError("Separator output is missing stems or is not source-aligned.")
            stem_hashes = _save_stem_cache(stem_folder, stem_identity, generated)
            active_stems = generated
        else:
            active_stems, stem_hashes = cached
        worker_report = {**worker_info, "separator_identity": separator_identity,
                         "stem_cache_key": stem_key, "stem_cache_hit": cache_hit,
                         "stem_pcm_sha256": stem_hashes}
    else:
        if worker_python is not None:
            raise ValueError("Pass either precomputed stems or worker_python, not both.")
        active_stems = dict(stems)
        if set(active_stems) != set(STEM_NAMES):
            raise ValueError(f"stems must contain exactly {', '.join(STEM_NAMES)}.")
        active_stems = {name: _audio_array(active_stems[name], f"{name} stem")
                        for name in STEM_NAMES}
        if any(value.shape != original.shape for value in active_stems.values()):
            raise ValueError("All stems must have exactly the source PCM sample count and channel count.")
        stem_hashes = {name: _pcm_identity(value) for name, value in active_stems.items()}
        separator_identity = {
            "separator": "provided-stems",
            "version": separator_version or "provided",
            "model": model if model != DEFAULT_MODEL else "provided-stems",
        }
        worker_report = {"separator_identity": separator_identity,
                         "stem_cache_hit": None, "stem_pcm_sha256": stem_hashes}

    matched_input, mix_report = mix_stem_target(original, active_stems, gains)
    # Match the accepted 13-second process at the point where the K3 target is
    # measured: after reference_audio's single input gain and +2 dB shelf.
    # The returned raw PCM is scaled, while K3 later applies that shelf once.
    baseline_k3 = high_shelf_target(_reference_for_k3(original, ticks), 2.0)
    mixed_k3 = high_shelf_target(_reference_for_k3(matched_input, ticks), 2.0)
    baseline_rms = _rms(baseline_k3)
    mixed_rms = _rms(mixed_k3)
    if baseline_rms == 0 and mixed_rms == 0:
        global_scale = 1.0
    elif baseline_rms == 0 or mixed_rms <= 1e-20:
        raise ValueError("Global K3 RMS matching is undefined for this stem mix.")
    else:
        global_scale = baseline_rms / mixed_rms
    remixed = np.ascontiguousarray(matched_input * np.float32(global_scale), dtype=np.float32)
    matched_k3 = high_shelf_target(_reference_for_k3(remixed, ticks), 2.0)
    matched_rms = _rms(matched_k3)
    effective_gains = dict(DEFAULT_GAINS if gains is None else gains)
    effective_gains = {name: float(value) for name, value in effective_gains.items()}
    target_key_identity = {
        "target_version": TARGET_VERSION,
        "audio_profile_sha256": AUDIO_PROFILE_SHA,
        "source_pcm_sha256": source_sha,
        "stems_pcm_sha256": stem_hashes,
        "separator": separator_identity,
        "gains": effective_gains,
        "media_ticks": ticks,
        "input_gain_for_rms_calibration": float(PROFILE["input_gain"]),
        "warmup_ticks": int(PROFILE["warmup_ticks"]),
        "tail_ticks": int(PROFILE["tail_ticks"]),
        "calibration_high_shelf_db": 2.0,
        "rms_definition": "global stereo RMS over complete warmup+media+tail K3 target",
    }
    target_key = _sha256_bytes(_canonical_json(target_key_identity))
    target_folder = cache_root / "targets" / target_key
    target_cache_hit = False
    target_path = target_folder / "target.npy"
    target_report_path = target_folder / "target_report.json"
    target_sha = _pcm_identity(remixed)
    if target_path.is_file() and target_report_path.is_file():
        try:
            cached_target = _audio_array(np.load(target_path, allow_pickle=False), "cached target")
            cached_report = json.loads(target_report_path.read_text(encoding="utf-8"))
            if (cached_target.shape == remixed.shape and
                    cached_report.get("cache_identity") == target_key_identity and
                    cached_report.get("target_cache_file_sha256") == _sha256_file(target_path) and
                    cached_report.get("returned_pcm_sha256") == target_sha):
                remixed = cached_target
                target_cache_hit = True
        except (OSError, ValueError, TypeError, json.JSONDecodeError):
            target_cache_hit = False
    report: dict[str, object] = {
        "target_version": TARGET_VERSION,
        "source_pcm_sha256": source_sha,
        "returned_pcm_sha256": target_sha,
        "stem_pcm_sha256": stem_hashes,
        "sample_rate": RATE,
        "channels": 2,
        "samples": len(original),
        "seconds": len(original) / RATE,
        "media_ticks": ticks,
        "gains": effective_gains,
        "separator": worker_report,
        **mix_report,
        "global_rms_match_scale": float(global_scale),
        "rms_calibration": {
            "reference_audio_input_gain": float(PROFILE["input_gain"]),
            "input_gain_applied_to_returned_pcm": False,
            "input_gain_applied_once_for_calibration": True,
            "warmup_ticks": int(PROFILE["warmup_ticks"]),
            "tail_ticks": int(PROFILE["tail_ticks"]),
            "high_shelf_db": 2.0,
            "high_shelf_is_calibration_only": True,
            "high_shelf_applied_to_returned_pcm": False,
            "reference_target_rms_before_match": baseline_rms,
            "remixed_target_rms_before_match": mixed_rms,
            "remixed_target_rms_after_match": matched_rms,
            "rms_relative_error_after_match": abs(matched_rms - baseline_rms) / max(baseline_rms, 1e-20),
        },
        "returned_pcm_peak": float(np.max(np.abs(remixed))),
        "returned_pcm_rms": _rms(remixed),
        "returned_pcm_may_exceed_full_scale": bool(np.max(np.abs(remixed)) > 1.0),
        "no_limiter_or_clipping": True,
        "cache_key": target_key,
        "target_cache_hit": target_cache_hit,
        "worker_identity_seconds": worker_identity_seconds,
        "separator_seconds": separator_seconds,
        "preparation_seconds": time.perf_counter() - started,
        "game_audio_tested": False,
    }
    if not target_cache_hit:
        _write_target_cache(target_folder, target_key_identity, remixed, report)
    return remixed, report

