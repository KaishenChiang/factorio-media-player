"""K3 musical fitting, content-addressed checkpoints and continuous long inputs."""
from pathlib import Path
import hashlib
import json
import math
import os
import re
import numpy as np
import time
from concurrent.futures import ProcessPoolExecutor
from .block_audio import RATE, TICK, PHASES, read_stereo, fit_block_audio, materialize_tracks, render_tracks
from .spectral_audio import refine_spectral
from .joint_audio import joint_refine, suppress_exhausted_sources, envelopes, from_envelopes
from .audio_test_blueprint import allocate_fixed_tracks
from .converter_profile import PROFILE, PROFILE_SHA, AUDIO_PROFILE_SHA

DEPTH, WARMUP, TAIL = 16, 16, 30
_WORKER_BANK = None


def _initialize_audio_worker():
    """Load the immutable sample bank once per spawned worker."""
    global _WORKER_BANK
    _WORKER_BANK = load_bank()


def _system_cpu_load():
    """Sample total Windows CPU load for phase-level worker budgeting."""
    if os.name != 'nt':
        return None
    import ctypes
    import time as _time
    class FileTime(ctypes.Structure):
        _fields_ = [('low', ctypes.c_ulong), ('high', ctypes.c_ulong)]
    def value(item):
        return (int(item.high) << 32) | int(item.low)
    try:
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        first = [FileTime(), FileTime(), FileTime()]
        second = [FileTime(), FileTime(), FileTime()]
        if not kernel.GetSystemTimes(*(ctypes.byref(item) for item in first)):
            return None
        _time.sleep(.12)
        if not kernel.GetSystemTimes(*(ctypes.byref(item) for item in second)):
            return None
        idle = value(second[0]) - value(first[0])
        total = sum(value(second[i]) - value(first[i]) for i in (1, 2))
        return max(0., min(1., 1. - idle / max(1, total)))
    except (AttributeError, OSError, TypeError):
        return None


def auto_audio_workers(*, ticks, backend='cpu'):
    """Choose a safe parallel block count from CPU and currently free RAM."""
    if backend == 'cuda':
        return 1
    cpu_count = os.process_cpu_count() if hasattr(os, 'process_cpu_count') else os.cpu_count()
    cpu_count = max(1, int(cpu_count or 1))
    # Use physical-core estimate when the OS only exposes logical processors.
    cores = max(1, cpu_count // 2) if cpu_count >= 8 else cpu_count
    cap = min(8, cores)
    try:
        from .resource_risk import available_memory_bytes
        available = available_memory_bytes()
    except Exception:
        available = None
    if available:
        # Each in-flight K3 block needs several waveform, STFT and coefficient
        # arrays. Keep a 40% system reserve and about 2 GB per worker.
        memory_cap = max(1, int(max(0, available * .60) // 2_000_000_000))
        cap = min(cap, memory_cap)
    load = _system_cpu_load()
    if load is not None:
        # Reserve CPU capacity when another workload is already active.
        headroom = max(1, math.ceil(cores * max(.15, 1. - load)))
        cap = min(cap, headroom)
    # Short inputs do not have enough independent windows to benefit from
    # process startup and duplicated sample-bank memory.
    chunk_count = max(1, math.ceil(max(1, int(ticks)) / 480))
    cap = min(cap, chunk_count)
    override = os.environ.get('FACTOU_AUDIO_WORKERS')
    if override:
        try:
            cap = min(cap, max(1, int(override)))
        except ValueError:
            pass
    return max(1, cap)

def _fit_chunk_job(payload):
    core_start, lo, hi, local, chunk_folder, local_id, quality, backend, initial = payload
    bank = _WORKER_BANK if _WORKER_BANK is not None else load_bank()
    options = {} if quality is None and backend == 'cpu' and initial is None else dict(quality=quality, backend=backend, initial=initial)
    from threadpoolctl import threadpool_limits
    with threadpool_limits(limits=2):
        fitted, keys, report = fit_short(bank, local, Path(chunk_folder), local_id, log=lambda _: None, **options)
    return core_start, lo, hi, fitted, keys, report

def hash_array(array):
    view = memoryview(np.ascontiguousarray(array)).cast('B')
    digest = hashlib.sha256()
    for offset in range(0, len(view), 8 * 1024 * 1024):
        digest.update(view[offset:offset + 8 * 1024 * 1024])
    return digest.hexdigest()

def game_data():
    candidates = [os.environ.get('FACTORIO_DATA', ''), 'E:/steam/steamapps/common/Factorio/data', 'C:/Program Files (x86)/Steam/steamapps/common/Factorio/data']
    steam_roots = [Path('C:/Program Files (x86)/Steam')]
    if os.name == 'nt':
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r'Software\Valve\Steam') as key:
                steam_roots.append(Path(winreg.QueryValueEx(key, 'SteamPath')[0]))
        except OSError:
            pass
    for steam in steam_roots:
        candidates.append(str(steam / 'steamapps/common/Factorio/data'))
        libraries = steam / 'steamapps/libraryfolders.vdf'
        if libraries.is_file():
            for value in re.findall(r'"path"\s+"([^\"]+)"', libraries.read_text(encoding='utf-8')):
                candidates.append(str(Path(value.replace('\\\\', '\\')) / 'steamapps/common/Factorio/data'))
    for candidate in candidates:
        path = Path(candidate)
        if (path / 'base/prototypes/entity/circuit-network.lua').exists():
            return path
    raise ValueError('找不到Factorio原版音样，请设置FACTORIO_DATA为游戏data目录。游戏音样不会随转换器分发。')

def load_bank(data=None):
    """Discover instrument/note order from installed native Lua, without a probe save."""
    root = game_data() if data is None else Path(data)
    text = (root / 'base/prototypes/entity/circuit-network.lua').read_text(encoding='utf-8')
    headings = list(re.finditer(r'name\s*=\s*"([^\"]+)"\s*,\s*notes\s*=\s*\{', text))
    if len(headings) < 3:
        raise ValueError('当前Factorio乐器原型结构不兼容。')
    bank = []
    for instrument, heading in enumerate(headings):
        end = headings[instrument + 1].start() if instrument + 1 < len(headings) else text.index('water_reflection', heading.end())
        entries = re.findall(r'\{\s*name\s*=\s*"([^\"]+)"\s*,\s*sound\s*=\s*\{\s*filename\s*=\s*"([^\"]+)"([^}]*)\}', text[heading.end():end])
        if not entries:
            raise ValueError('未找到乐器音样，当前游戏原型结构不兼容。')
        if instrument < 2:
            continue
        for note, (name, filename, options) in enumerate(entries):
            if 'modifiers' in options:
                continue
            path = root / filename.replace('__base__/', 'base/').replace('__core__/', 'core/')
            bank.append(dict(instrument=instrument, note=note, name=name, audio=read_stereo(path)[:round(.6 * RATE)], path=str(path)))
    return bank

def bank_hash(bank):
    h = hashlib.sha256()
    for atom in bank:
        h.update(json.dumps([atom['instrument'], atom['note'], atom['name']]).encode())
        h.update(np.ascontiguousarray(atom['audio']).tobytes())
    return h.hexdigest()

def reference_audio(audio, media_ticks):
    normalized = np.zeros((media_ticks * TICK, 2), np.float32)
    count = min(len(audio), len(normalized))
    normalized[:count] = audio[:count] * PROFILE['input_gain']
    return np.pad(normalized, ((WARMUP * TICK, TAIL * TICK), (0, 0)))

def identity(reference, bank, *, quality=None, backend='cpu', initial_sha256=None):
    # Objective, optimizer lineage and numerical library versions are part of
    # the cache identity. A profile-only key previously reused results after
    # solver changes, masking quality experiments and objective corrections.
    import scipy
    source = hashlib.sha256()
    for name in ('converter_audio.py', 'converter_dsp.py', 'joint_audio.py',
                 'block_audio.py', 'spectral_audio.py'):
        source.update(name.encode('utf-8'))
        source.update(Path(__file__).with_name(name).read_bytes())
    method = ('legacy-five-stage' if os.environ.get('FACTOU_LEGACY_AUDIO') == '1' else 'sparse-refined') if quality is None else quality
    solver = dict(objective='k3-time-frequency-quiet-v2', method=method,
                  source_sha256=source.hexdigest(), numpy=np.__version__, scipy=scipy.__version__)
    if quality is not None:
        solver['backend'] = backend
        solver['initial_sha256'] = initial_sha256
        if backend == 'cuda':
            solver['cuda_source_sha256'] = hashlib.sha256(Path(__file__).with_name('cuda_audio.py').read_bytes()).hexdigest()
    return dict(schema=3 if quality is None else 4, profile=PROFILE_SHA if quality is None else AUDIO_PROFILE_SHA, solver=solver, pcm=hash_array(reference),
                bank=bank_hash(bank), shape=list(reference.shape))

def cache_folder(root, ident):
    from .local_paths import internal_path
    key = hashlib.sha256(json.dumps(ident, sort_keys=True).encode()).hexdigest()
    folder = internal_path(Path(root) / key)
    folder.mkdir(parents=True, exist_ok=True)
    return folder

def save_checkpoint(path, coef, keys, ident, origin='fitted'):
    temp = path.with_suffix('.tmp.npz')
    np.savez_compressed(temp, coefficients=coef, keys=keys, identity=json.dumps(ident, sort_keys=True), origin=origin)
    os.replace(temp, path)

def load_checkpoint(path, ident, shape):
    if not path.exists():
        return None
    with np.load(path, allow_pickle=False) as z:
        if json.loads(str(z['identity'])) != ident:
            raise ValueError('音频缓存身份不匹配，请使用新的输出目录。')
        coef, keys = z['coefficients'], z['keys']
        expected = np.array([(sample, age) for age in range(DEPTH) for sample in range(shape[1] // DEPTH)], np.int32)
        if coef.shape != shape or not np.all(np.isfinite(coef)) or np.any(coef < 0) or not np.array_equal(keys, expected):
            raise ValueError('音频缓存内容损坏或尺寸不匹配。')
        return coef, keys, str(z['origin'])

def _fit_short_legacy(bank, reference, folder, ident, log=print, *, refine=None):
    """Recreate the old multi-stage lineage when explicitly requested."""
    from .converter_dsp import source_limits, high_shelf_target
    refine = refine or joint_refine
    started = time.perf_counter()
    ticks = len(reference) // TICK
    keys = np.array([(sample, age) for age in range(DEPTH) for sample in range(len(bank))], np.int32)
    shape = (ticks, len(keys))
    final = load_checkpoint(folder / 'k3.npz', ident, shape)
    if final is not None:
        return *final[:2], dict(cache_hit=True, cache_origin=final[2])
    if not np.any(reference):
        silent = np.zeros(shape, np.float32)
        save_checkpoint(folder / 'k3.npz', silent, keys, ident, 'silent-input')
        return silent, keys, dict(cache_hit=False, cache_origin='silent-input')
    limits, _ = source_limits(bank, ticks, DEPTH)
    seed_checkpoint = load_checkpoint(folder / 'seed.npz', ident, shape)
    if seed_checkpoint is None:
        log('生成波形与频谱初始拟合')
        coef, _, _ = fit_block_audio(bank, reference, voices=80, depth=8)
        spectral, _, _, _, _ = refine_spectral(bank, reference, coef, depth=8, iterations=20, extra_candidates=12)
        small = coef * .4 + spectral * .6
        seed = np.zeros(shape, np.float32)
        seed[:, :small.shape[1]] = small
        save_checkpoint(folder / 'seed.npz', seed, keys, ident)
    else:
        seed = seed_checkpoint[0]
    stages = [
        ('quality', 32, 80, .15, .12, .5, .7, .5, .75, None, 0),
        ('budget128', 8, 90, .15, .12, .5, .7, .5, .75, .99, 0),
        ('calm_hq', 24, 90, .65, .12, .55, .7, .75, 1., .85, .35),
        ('calm176', 8, 90, .65, .12, .55, .7, .75, 1., .85, .35),
        ('k3', 9, 120, .45, .1, .7, .65, .85, 1.1, .85, .35)]
    results = {}
    for name, groups, iterations, smooth, penalty, whitening, anchor, logweight, excess, maximum, edge in stages:
        cached = load_checkpoint(folder / (name + '.npz'), ident, shape)
        if cached is not None:
            results[name] = cached[0]
            continue
        initial = seed if name == 'quality' else results['quality'] if name in ('budget128', 'calm_hq') else results['budget128'] if name == 'calm176' else .7 * results['calm_hq'] + .3 * results['calm176']
        bounded = name in ('calm_hq', 'calm176', 'k3')
        if bounded:
            initial = np.minimum(initial, limits)
        target = high_shelf_target(reference, 2.) if name == 'k3' else reference
        log(f'音频阶段 {name}')
        coef, actual_keys, _, _, report = refine(bank, target, initial, depth=DEPTH, iterations=iterations, smooth=smooth, group_penalty=penalty, max_groups_per_tick=groups, fill_envelope=True, whitening=whitening, anchor_low=anchor, log_weight=logweight, excess_weight=excess, maximum_gain=maximum, gain_limits=limits if bounded else None, edge_weight=edge)
        save_checkpoint(folder / (name + '.npz'), coef, actual_keys, ident,
                        'cold-full-lineage' if name == 'k3' else 'fitted')
        (folder / (name + '.json')).write_text(json.dumps(report, indent=2), encoding='utf-8')
        results[name] = coef
    return results['k3'], keys, dict(cache_hit=False, cache_origin='cold-full-lineage', fit_seconds=time.perf_counter()-started)


def _fit_vocal_refinement(bank, reference, folder, ident, initial, refine, log):
    """The accepted vocal-priority final stage, seeded by original-target K3."""
    from .converter_dsp import source_limits, high_shelf_target
    ticks = len(reference) // TICK
    keys = np.array([(sample, age) for age in range(DEPTH) for sample in range(len(bank))], np.int32)
    shape = (ticks, len(keys))
    cached = load_checkpoint(folder / 'k3.npz', ident, shape)
    if cached is not None:
        return *cached[:2], dict(cache_hit=True, cache_origin=cached[2])
    if initial is None or initial.shape != shape or not np.all(np.isfinite(initial)) or np.any(initial < 0):
        raise ValueError('人声优先细化需要尺寸匹配且有效的原始K3初值。')
    limits, _ = source_limits(bank, ticks, DEPTH)
    log('人声优先K3细化，120轮')
    coef, keys, _, _, report = refine(bank, high_shelf_target(reference, 2.),
        np.minimum(initial, limits), depth=DEPTH, iterations=120,
        smooth=.45, group_penalty=.1, max_groups_per_tick=9, fill_envelope=True,
        whitening=.7, anchor_low=.65, log_weight=.85, excess_weight=1.1,
        maximum_gain=.85, gain_limits=limits, edge_weight=.35)
    save_checkpoint(folder / 'k3.npz', coef, keys, ident, 'vocal-priority-refined-k3-120iter')
    (folder / 'k3.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    return coef, keys, dict(cache_hit=False, cache_origin='vocal-priority-refined-k3-120iter', **report)


def _fast_block_coefficients(bank, reference, ticks, limits, voices, log):
    """Fit a K3-compatible block model and expand its eight-age solve to depth 16.

    The block pursuit is deliberately sparse and local. It keeps the same native
    sample bank, source caps, integer export and 176-sound safety check as the
    accepted path while avoiding repeated global L-BFGS/STFT passes.
    """
    log(f'快速音频拟合，候选起音预算 {voices}')
    raw, _, block_report = fit_block_audio(bank, reference, voices=voices, depth=8)
    samples = len(bank)
    coefficients = np.zeros((ticks, samples * DEPTH), np.float32)
    coefficients[:, :samples * 8] = raw
    coefficients = np.minimum(coefficients, limits)
    # Match K3's accepted per-start polyphony ceiling after the sparse solve.
    # Keep the full age envelope for each selected sample start.
    energies = np.array([max(float(np.mean(atom['audio'][:8 * TICK] ** 2)), 1e-7) for atom in bank])
    for start in range(ticks):
        ages = np.arange(min(DEPTH, ticks - start))
        envelope = np.stack([coefficients[start + age, age * samples:(age + 1) * samples] for age in ages])
        keep = np.argsort(np.sum(envelope ** 2, axis=0) * energies)[-9:]
        discard = np.ones(samples, dtype=bool)
        discard[keep] = False
        envelope[:, discard] = 0
        for age in ages:
            coefficients[start + age, age * samples:(age + 1) * samples] = envelope[age]
    return coefficients, block_report


def fit_short(bank, reference, folder, ident, log=print, *, quality=None, backend='cpu', initial=None):
    """Fast K3 fitting with a resumable cache.

    ``FACTOU_LEGACY_AUDIO=1`` remains available for reproducing the historical
    five-stage optimizer. The default path is the sparse block fit because the
    old global solver scaled to hours on a full song.
    """
    if quality not in (None, 'high', 'fast', 'vocal-refine') or backend not in ('cpu', 'cuda'):
        raise ValueError('Unsupported audio quality or backend')
    refine = joint_refine
    if backend == 'cuda':
        from .cuda_audio import joint_refine_cuda
        refine = joint_refine_cuda
    if quality == 'vocal-refine':
        return _fit_vocal_refinement(bank, reference, folder, ident, initial, refine, log)
    if quality == 'high':
        return _fit_short_legacy(bank, reference, folder, ident, log, refine=refine)
    ticks = len(reference) // TICK
    keys = np.array([(sample, age) for age in range(DEPTH) for sample in range(len(bank))], np.int32)
    shape = (ticks, len(keys))
    final = load_checkpoint(folder / 'k3.npz', ident, shape)
    if final is not None:
        # Keep exact accepted-K3 and already-refined caches immutable. Older
        # sparse-only caches are upgraded below instead of being silently
        # reused as the product default.
        if final[2] in ('accepted-K3-coefficients-imported-after-exact-source-PCM-and-bank-check',
                        'cold-full-lineage', 'fast-refined-k3-12iter'):
            return *final[:2], dict(cache_hit=True, cache_origin=final[2])
    cached_sparse = final[0] if final is not None and final[2] == 'fast-block-k3' else None
    if not np.any(reference):
        silent = np.zeros(shape, np.float32)
        save_checkpoint(folder / 'k3.npz', silent, keys, ident, 'silent-input')
        return silent, keys, dict(cache_hit=False, cache_origin='silent-input')
    if quality is None and os.environ.get('FACTOU_LEGACY_AUDIO') == '1':
        return _fit_short_legacy(bank, reference, folder, ident, log, refine=refine)

    from .converter_dsp import source_limits, high_shelf_target
    limits, risks = source_limits(bank, ticks, DEPTH)
    started = time.time()
    chosen = None
    attempts = []
    if cached_sparse is not None:
        coefficients = cached_sparse
        block_report = dict(method='cached sparse block pursuit seed', cache_reused=True)
        chosen = (coefficients, block_report, None)
    else:
        # 24 gives the best quality seen on the accepted J3/K3 fixture while the
        # fallback keeps dense material inside the fixed 176-speaker safety target.
        for voices in (24, 16, 12, 9):
            coefficients, block_report = _fast_block_coefficients(bank, reference, ticks, limits, voices, log)
            try:
                _, _, tracks, export_report = export_controls(coefficients, keys, bank, reference, max(0, ticks - WARMUP - TAIL))
            except ValueError as exc:
                attempts.append(dict(voices=voices, status='rejected', reason=str(exc), block_fit_seconds=block_report.get('fit_seconds')))
                continue
            attempts.append(dict(voices=voices, status='accepted', peak_enabled=export_report['peak_enabled'],
                                 peak_positive=export_report['peak_positive'], tracks=len(tracks),
                                 block_fit_seconds=block_report.get('fit_seconds')))
            chosen = (coefficients, block_report, export_report)
            break
    if chosen is None:
        raise ValueError('快速拟合无法满足固定176声音预算，请改用 FACTOU_LEGACY_AUDIO=1 诊断。')
    coefficients, block_report, export_report = chosen
    # The sparse solve is only a seed. A short, bounded K3 refinement removes
    # isolated startup pulses and restores complete sample-age envelopes while
    # avoiding the historical multi-stage global solver.
    refine_started = time.time()
    target = reference
    refined, refined_keys, _, _, refinement = refine(
        bank, target, coefficients, depth=DEPTH, iterations=12,
        smooth=.65, group_penalty=.15, whitening=.7, anchor_low=.7,
        max_groups_per_tick=8, fill_envelope=True, log_weight=.9,
        excess_weight=1.2, maximum_gain=.75, gain_limits=limits,
        edge_weight=.5)
    coefficients, keys = refined, refined_keys
    _, _, tracks, export_report = export_controls(
        coefficients, keys, bank, reference, max(0, ticks - WARMUP - TAIL))
    refinement['wall_seconds'] = round(time.time() - refine_started, 2)
    save_checkpoint(folder / 'k3.npz', coefficients, keys, ident, 'fast-refined-k3-12iter')
    report = dict(cache_hit=False, cache_origin='fast-refined-k3-12iter',
                  fit_method='sparse block pursuit seed plus bounded K3 joint refinement',
                  fit_seconds=round(time.time() - started, 2), block_fit=block_report,
                  refinement=refinement, attempts=attempts, source_risks=risks,
                  export=export_report, quality_comparison_required=True,
                  actual_game_tested=False)
    (folder / 'k3.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf-8')
    return coefficients, keys, report

def fit_continuous(bank, reference, folder, ident, log=print, *, quality=None, backend='cpu', initial=None, workers=None):
    """Overlap by sample START, preserving each complete age envelope at a seam."""
    ticks = len(reference) // TICK
    options = {} if quality is None and backend == 'cpu' and initial is None else dict(quality=quality, backend=backend, initial=initial)
    if ticks <= 15 * 60 + WARMUP + TAIL:
        return fit_short(bank, reference, folder, ident, log, **options)
    samples = len(bank)
    if initial is not None and initial.shape != (ticks, DEPTH * samples):
        raise ValueError('Continuous K3 seed shape mismatch')
    path = folder / 'continuous.npy'
    coef = np.lib.format.open_memmap(path, mode='w+', dtype=np.float32, shape=(ticks, DEPTH * samples))
    # Core 480 ticks, context 96 each side, all origins multiples of 3.
    # Complementary overlap weights apply to a sample's complete envelope.
    core, context, blend = 480, 96, 48
    weights = np.zeros(ticks, np.float32)
    parts = []
    jobs = []
    for core_start in range(0, ticks, core):
        lo = max(0, core_start - context)
        hi = min(ticks, core_start + core + context)
        local = reference[lo * TICK:hi * TICK]
        local_id = dict(ident, window=[lo, hi], pcm=hash_array(local), shape=list(local.shape))
        chunk_folder = cache_folder(folder / 'chunks', local_id)
        seed = initial[lo:hi] if initial is not None else None
        jobs.append((core_start, lo, hi, local, str(chunk_folder), local_id, quality, backend, seed))
    default_workers = auto_audio_workers(ticks=ticks, backend=backend)
    workers = max(1, int(workers or default_workers))
    # One resident solver per physical GPU. Independent CPU workers remain
    # available for CPU-only fitting without competing CUDA contexts.
    if backend == 'cuda': workers = 1
    if fit_short.__module__ != __name__: workers = 1
    log(f'音频并行调度 {workers} 个CPU工作进程 / {backend.upper()}。每个拟合阶段开始时按可用内存、CPU逻辑数和块数重新选择。')
    started = time.perf_counter()
    def completed_jobs():
        if workers > 1 and len(jobs) > 1:
            with ProcessPoolExecutor(max_workers=min(workers, len(jobs)), initializer=_initialize_audio_worker) as pool:
                # Bound queued results to one worker batch. Full songs can have
                # gigabytes of coefficients, so never collect all results.
                for offset in range(0, len(jobs), workers):
                    yield from pool.map(_fit_chunk_job, jobs[offset:offset+workers])
        else:
            for core_start, lo, hi, local, chunk_folder, local_id, selected_quality, selected_backend, seed in jobs:
                kw = {} if selected_quality is None and selected_backend == 'cpu' and seed is None else dict(quality=selected_quality, backend=selected_backend, initial=seed)
                fitted, keys, report = fit_short(bank, local, Path(chunk_folder), local_id, log, **kw)
                yield core_start, lo, hi, fitted, keys, report
    for completed, (core_start, lo, hi, fitted, keys, report) in enumerate(completed_jobs(), 1):
        starts = np.arange(lo, hi)
        left = np.clip((starts - (core_start - blend)) / (2 * blend), 0, 1) if core_start else np.ones(len(starts))
        right = np.clip((core_start + core + blend - starts) / (2 * blend), 0, 1) if core_start + core < ticks else np.ones(len(starts))
        w = np.minimum(left, right).astype(np.float32)
        # A coefficient at tick t, age a belongs to start t-a.
        for age in range(DEPTH):
            valid = np.arange(age, hi - lo)
            coef[lo + valid, age * samples:(age + 1) * samples] += fitted[valid, age * samples:(age + 1) * samples] * w[valid - age, None]
        weights[lo:hi] += w
        parts.append(dict(start_tick=lo, end_tick=hi, **report))
        coef.flush()
        elapsed = time.perf_counter() - started
        remaining = elapsed / completed * (len(jobs)-completed)
        log(f'音频 {quality or "K3"} 分块 {completed}/{len(jobs)}，本阶段预计剩余 {remaining*.7/60:.1f}—{remaining*1.6/60:.1f} 分钟（随实际耗时更新）')
        progress = dict(stage=quality or 'K3', backend=backend, workers=workers,
                        completed_chunks=completed, total_chunks=len(jobs), elapsed_seconds=elapsed,
                        remaining_seconds_range=[remaining*.7, remaining*1.6],
                        estimate_scope='Current fitting phase only. Other phases, separation and blueprint export excluded.')
        (folder / 'progress.json').write_text(json.dumps(progress, indent=2), encoding='utf-8')
        if completed == 1 and remaining > 1800:
            log('等待时间提醒，本阶段预计超过30分钟。可考虑可用CUDA或快速K3，已完成分块会保留；不会自动切换音质。')
    # Normalize per complete instance, then enforce K3's 9 starts per tick after blending.
    energies = np.array([max(float(np.mean(atom['audio'][:8 * TICK] ** 2)), 1e-7) for atom in bank])
    for start in range(ticks):
        ages = np.arange(min(DEPTH, ticks - start))
        env = np.stack([coef[start + age, age * samples:(age + 1) * samples] for age in ages]) / max(weights[start], 1e-12)
        env = np.minimum(env, .85)
        scores = np.sum(env ** 2, axis=0) * energies
        keep = np.argsort(scores)[-9:]
        mask = np.ones(samples, bool)
        mask[keep] = False
        env[:, mask] = 0
        for age in ages:
            coef[start + age, age * samples:(age + 1) * samples] = env[age]
    coef.flush()
    return coef, keys, dict(cache_hit=all(p['cache_hit'] for p in parts), cache_origin='continuous-overlap', chunks=parts, fit_seconds=time.perf_counter()-started, backend=backend, workers=workers, seam_acoustic_validation=False)

def export_controls(coefficients, keys, bank, reference, media_ticks):
    from .converter_dsp import statistics
    ticks = len(reference) // TICK
    coef, removed = suppress_exhausted_sources(coefficients, keys, bank)
    ramp = np.ones(ticks, np.float32)
    ramp[:WARMUP] = np.arange(WARMUP) / WARMUP
    ramp[WARMUP:WARMUP + min(3, media_ticks)] = np.array([1/3, 2/3, 1])[:min(3, media_ticks)]
    end = WARMUP + media_ticks
    fade = min(4, media_ticks)
    ramp[end-fade:end] *= np.array([.75, .5, .25, 0])[-fade:]
    ramp[end:] = 0
    def quantize(scale):
        tracks, quant = materialize_tracks(coef * (ramp * scale)[:, None], keys, bank, DEPTH, .01, balanced_start=True)
        for t in tracks:
            t['end_tick'] = min(t['end_tick'], end)
            t['volume'] = t['volume'][:max(0, t['end_tick'] - t['start_tick'])]
            if t['volume']:
                t['volume'].append(0)
                t['end_tick'] += 1
        return [t for t in tracks if t['volume'] and 0 <= t['start_tick'] < end], quant
    scale = 1.
    tracks, quant = quantize(scale)
    peak = max(float(np.abs(render_tracks(bank, tracks, ticks, p, .01)).max()) for p in PHASES)
    for _ in range(5):
        if peak < .99:
            break
        scale *= .94 / peak
        tracks, quant = quantize(scale)
        peak = max(float(np.abs(render_tracks(bank, tracks, ticks, p, .01)).max()) for p in PHASES)
    if peak >= 1:
        raise ValueError('模型峰值无法安全归一化，未输出失真蓝图。')
    lanes = allocate_fixed_tracks(tracks, ticks)
    values = np.stack([v['values'] for v in lanes], axis=1) if lanes else np.empty((ticks, 0), np.int16)
    stats = statistics(tracks, ticks)
    if stats['peak_enabled'] > 153:
        raise ValueError('音频调度超过固定176预设的153条电路声部安全目标。')
    metadata = [{k: v for k, v in lane.items() if k not in ('values', 'instances')} for lane in lanes]
    report = dict(**stats, **quant, removed_exhausted_controls=removed, model_peak=peak, extra_peak_normalization=scale, planned_sound_setting=176, actual_engine_instances_measured=False, terminal_zero_tick=True)
    return values, metadata, tracks, report
