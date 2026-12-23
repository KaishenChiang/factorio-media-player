"""Public quality selection over the accepted K3 lineage and fast K3 solver."""
from pathlib import Path
import hashlib
import json
import shutil
import time

import numpy as np

from .audio_options import (DEFAULT_AUDIO_DEVICE, validate_audio_options, resolve_audio_device,
                            audio_preflight, separator_python)
from .converter_audio import (load_bank, reference_audio, identity, cache_folder,
                              fit_continuous, export_controls, hash_array)


def fit_release_audio(audio, media_ticks, folder, *, quality='high', device=DEFAULT_AUDIO_DEVICE,
                      worker_python=None, cache_root=None, legacy_cache_roots=(), log=print):
    from .cache_lock import cache_lock
    from .local_paths import internal_path
    validate_audio_options(quality, device)
    root = internal_path(cache_root or Path(folder) / 'audio_cache')
    key = hash_array(audio) + '-' + str(media_ticks) + '-' + quality
    with cache_lock(root / 'locks' / (key + '.lock'), log):
        return _fit_release_audio(audio, media_ticks, folder, quality=quality, device=device,
                                  worker_python=worker_python, cache_root=root,
                                  legacy_cache_roots=legacy_cache_roots, log=log)


def _fit_release_audio(audio, media_ticks, folder, *, quality, device,
                       worker_python, cache_root, legacy_cache_roots, log):
    """Keep original K3 -> vocal-target refinement as the high-quality lineage.

    Fast preserves the prior sparse + 12-iteration path, including its original
    target. It intentionally avoids stem separation. Neither path changes game
    sound limits, playback timing, or the selected video settings.
    """
    validate_audio_options(quality, device)
    started = time.perf_counter()
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    execution = resolve_audio_device(device)
    preflight = audio_preflight(quality, execution, media_ticks/60)
    (folder / 'audio_preflight.json').write_text(json.dumps(preflight, ensure_ascii=False, indent=2), encoding='utf-8')
    if preflight['message']:
        log(preflight['message'])
    log(f'音频采用 {quality} / {execution["backend"]}。CPU参与准备、优化调度和导出。')
    bank = load_bank()
    reference = reference_audio(audio, media_ticks)
    backend = execution['backend']
    target_report = dict(omitted=True, reason='fast K3 retains the previously auditioned original target')
    # Silence needs neither a separation model nor an iterative solve.
    silent = not np.any(reference)
    separator_fallback = False
    if quality == 'high' and not silent and not separator_fallback:
        from .vocal_priority_target import prepare_vocal_priority
        try:
            worker = separator_python(worker_python)
            log('本地四轨分离与人声优先目标准备，复用已完成缓存')
            target_pcm, target_report = prepare_vocal_priority(audio, worker_python=worker,
                cache_dir=cache_root / 'targets', media_ticks=media_ticks, device=device)
            target_reference = reference_audio(target_pcm, media_ticks)
        except Exception as exc:
            # The portable base package deliberately excludes Demucs and model
            # weights. Keep high-quality conversion usable with the accepted
            # global K3 target when optional vocal separation is unavailable.
            separator_fallback = True
            target_report = dict(omitted=True, reason='optional stem separation unavailable',
                                 error=str(exc), fallback='baseline high-quality K3')
            log('未找到可选人声分离环境，继续使用高质量K3基线拟合。')
            target_reference = reference
    else:
        target_reference = reference
    ident = identity(reference, bank, quality=quality, backend=backend)
    _migrate_cache(cache_root / 'coefficients', ident, legacy_cache_roots, log)
    baseline_cache = cache_folder(cache_root / 'coefficients', ident)
    log('拟合原音轨K3系数，可续算已完成阶段' if quality == 'high' else '快速K3拟合，可续算已完成分块')
    coefficients, keys, fit_report = fit_continuous(bank, reference, baseline_cache,
        ident, log, quality=quality, backend=backend)
    stages = dict(baseline=fit_report)
    if quality == 'high' and not silent and not separator_fallback:
        vocal_ident = identity(target_reference, bank, quality='vocal-refine', backend=backend,
                               initial_sha256=hash_array(coefficients))
        _migrate_cache(cache_root / 'coefficients', vocal_ident, legacy_cache_roots, log)
        vocal_cache = cache_folder(cache_root / 'coefficients', vocal_ident)
        coefficients, keys, refinement = fit_continuous(bank, target_reference,
            vocal_cache, vocal_ident, log, quality='vocal-refine', backend=backend,
            initial=coefficients)
        stages['vocal_refinement'] = refinement
    log('量化音量、调度轨道并检查176声音预设安全预算')
    values, lanes, tracks, report = export_controls(coefficients, keys, bank,
                                                    target_reference, media_ticks)
    report.update(quality=quality, execution=execution, target=target_report, stages=stages,
                  separator_fallback=separator_fallback,
                  identity=ident, cache_hit=all(stage['cache_hit'] for stage in stages.values()),
                  total_audio_seconds=time.perf_counter()-started,
                  quality_lineage='original K3 five-stage then vocal-priority 120-iteration refinement' if quality == 'high' else 'original sparse block K3 plus 12-iteration refinement',
                  arbitrary_media_listening_verified=False)
    return values, lanes, tracks, report, preflight


def _migrate_cache(target_root, ident, legacy_roots, log):
    """Copy a validated identity-addressed checkpoint from the old media-local cache."""
    key = hashlib.sha256(json.dumps(ident, sort_keys=True).encode()).hexdigest()
    target = Path(target_root) / key
    if target.exists():
        return False
    for root in legacy_roots or ():
        source = Path(root) / 'coefficients' / key
        if source.is_dir():
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                shutil.copytree(source, target, dirs_exist_ok=True)
            except FileExistsError:
                pass
            log('迁移旧音频拟合缓存，正在校验身份与完整性')
            return True
    return False
