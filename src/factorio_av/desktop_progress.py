"""Estimated desktop progress and safe, user-facing TXT export.

The fractions describe a staged estimate. Objective calls, cache hits and
different block sizes prevent them from being an exact count of total work.
"""
import hashlib
import math
import os
from pathlib import Path
import re
import shutil
import tempfile
import time


BASELINE_STEPS = {'quality':(0.14, .17, 80), 'budget128':(.31, .17, 90),
                  'calm_hq':(.48, .17, 90), 'calm176':(.65, .17, 90),
                  'k3':(.82, .18, 120)}


class ProgressTracker:
    def __init__(self, quality='high', content='av', duration_seconds=None, clock=time.monotonic):
        self.quality = quality
        self.content = content
        self.clock = clock
        self.stage = 'environment'
        self.stage_fraction = None
        self.overall = 0.
        self.started = clock()
        self.stage_started = self.started
        self.chunks = 1
        self.completed = {'baseline':0, 'vocal':0, 'fast':0}
        self.phase_started = {}
        self.phase = 'baseline' if quality == 'high' else 'fast'
        self.step = 'seed'
        self.first_call = None
        self.last_call = None
        self.finalization_allowance = None
        self.total_remaining = None
        self.total_measured_at = None
        self.total_basis = []
        self.baseline_duration = None
        self.has_conversion_work = False
        if duration_seconds is not None:self.set_duration(duration_seconds)

    def set_duration(self, seconds):
        ticks = max(0, int(math.ceil(float(seconds)*60))) + 46
        self.chunks = 1 if ticks <= 946 else max(1, math.ceil(ticks/480))

    def set_prepared(self, report):
        self.has_conversion_work=True
        if report.get('media_ticks') is not None:
            self.set_duration(report['media_ticks']/60)
        # These deliberately wide throughput bounds are provisional allowances
        # for still-unmeasured serialization and disk work. They are never
        # described as a measured engine limit or as a precise prediction.
        risk = report.get('video_preflight_risk') or {}
        metrics = risk.get('metrics') or {}
        items = max(0, float(metrics.get('rom_output_items', 0)))
        txt = max(0, float(metrics.get('txt_bytes', 0)))
        # A single middle estimate avoids the old 3-to-16-hour display. This
        # remains provisional until the first measured solver calls/chunks.
        self.finalization_allowance = [max(20., items/200_000 + txt/25_000_000 + 15.)] * 2
        return self.snapshot('prepared', 1., .2,
            eta=self.finalization_allowance if self.content == 'video' else None,
            scope='blueprint_serialization' if self.content == 'video' else None,
            message_key='progress.prepared')

    def _set_total_remaining(self, remaining, basis):
        self.total_remaining = [max(0., float(value)) for value in remaining]
        self.total_measured_at = self.clock()
        self.total_basis = list(basis)

    def _total_fields(self):
        elapsed = max(0., self.clock()-self.started)
        if self.stage == 'done' and self.has_conversion_work:
            return dict(total_seconds_range=[elapsed, elapsed],
                        remaining_seconds_range=[0., 0.],
                        estimate_scope='full_conversion', estimate_basis=['completed_wall_clock'],
                        estimate_reliability='completed')
        if self.total_remaining is None:
            return dict(total_seconds_range=None, remaining_seconds_range=None,
                        estimate_scope='full_conversion', estimate_basis=[],
                        estimate_reliability='unavailable')
        measured=self.total_measured_at if self.total_measured_at is not None else self.clock()
        passed=max(0., self.clock()-measured)
        # When an estimate has expired, widen it instead of leaving a stuck
        # zero-second countdown while real computation is still running.
        remaining=[max(0., self.total_remaining[0]-passed),
                   max(1., self.total_remaining[1]-passed)]
        if passed > self.total_remaining[1]:
            remaining[1]=max(10., elapsed*.25)
        return dict(total_seconds_range=[elapsed+remaining[0], elapsed+remaining[1]],
                    remaining_seconds_range=remaining, estimate_scope='full_conversion',
                    estimate_basis=list(self.total_basis), estimate_reliability='low')

    def _update_audio_total(self, phase_fraction, elapsed):
        if elapsed < 2. or not .003 <= phase_fraction <= 1.:
            return
        # The current phase is measured on this machine and this input. Future
        # vocal work uses the 120 / 470 iteration-budget ratio with a wide
        # uncertainty multiplier because stage cost and support sizes differ.
        fraction=max(phase_fraction, .003)
        phase_total=elapsed/fraction
        current=max(0., phase_total-elapsed)
        remaining=[current*.5, current*2.5]
        basis=['current_input_audio_phase_elapsed_and_completed_work']
        if self.phase=='baseline' and self.quality=='high':
            self.baseline_duration=phase_total
            future=phase_total*120/470
            remaining[0]+=future*.4
            remaining[1]+=future*3.
            basis.append('remaining_vocal_iteration_budget_with_wide_uncertainty')
        finalization=self.finalization_allowance or [30.,30.]
        remaining=[remaining[i]+finalization[i] for i in range(2)]
        basis.append('provisional_audio_export_blueprint_and_disk_allowance')
        self._set_total_remaining(remaining,basis)

    def snapshot(self, stage=None, fraction=None, overall=None, *, eta=None,
                 scope=None, message_key=None, message_args=None):
        if stage is not None and stage != self.stage:
            self.stage = stage
            self.stage_started = self.clock()
        self.stage_fraction = None if fraction is None else max(0., min(1., fraction))
        if overall is not None:self.overall = max(self.overall, min(1., max(0., overall)))
        return dict(stage=self.stage, stage_fraction=self.stage_fraction,
                    overall_fraction=self.overall, estimated=True,
                    eta_seconds_range=None if eta is None else [max(0., float(v)) for v in eta],
                    eta_scope=scope, message_key=message_key or 'progress.'+self.stage,
                    message_args=message_args or {}, **self._total_fields())

    def _audio(self, local_fraction, *, eta=None, message_key=None, message_args=None):
        self.phase_started.setdefault(self.phase,self.clock())
        completed = self.completed[self.phase]
        phase_fraction = min(1., (completed + max(0., min(1.,local_fraction)))/self.chunks)
        ranges = {'baseline':(.30,.48), 'vocal':(.78,.15), 'fast':(.22,.71)}
        start, span = ranges[self.phase]
        elapsed = self.clock()-self.phase_started[self.phase]
        self._update_audio_total(phase_fraction,elapsed)
        if eta is None and elapsed>=3 and .04<=phase_fraction<.995:
            projected_phase=elapsed/phase_fraction
            remaining=max(0.,projected_phase-elapsed)
            if self.phase=='baseline' and self.quality=='high':
                # Local logs show a separate 120-iteration vocal refinement
                # after the five-stage baseline. Scale it from the measured
                # baseline duration, then replace this estimate at phase change.
                remaining += projected_phase*(120/470)
            final=self.finalization_allowance or [30.,30.]
            remaining += sum(final)/len(final)
            eta=[remaining,remaining]
        elif eta is not None:
            current=sum(eta)/len(eta)
            if self.phase=='baseline' and self.quality=='high' and elapsed>=3 and phase_fraction>=.04:
                current += (elapsed/phase_fraction)*(120/470)
            final=self.finalization_allowance or [30.,30.]
            current += sum(final)/len(final)
            eta=[current,current]
        return self.snapshot('audio_'+self.phase, phase_fraction, start+span*phase_fraction,
            eta=eta, scope='current_audio_phase' if eta is not None else None,
            message_key=message_key or 'progress.audio_'+self.phase, message_args=message_args)

    def observe(self, message):
        text = str(message)
        if text.startswith('探测并解码'):
            self.has_conversion_work=True
            return self.snapshot('decode', None, .04)
        if text.startswith('应用固定J3'):
            return self.snapshot('picture', None, .13)
        if text.startswith('本地四轨分离'):
            return self.snapshot('separation', None, .22)
        if text.startswith('拟合原音轨K3'):
            self.phase='baseline';self.step='seed'
            return self._audio(0.)
        if text.startswith('快速K3拟合'):
            self.phase='fast';self.step='seed'
            return self._audio(0.)
        if text.startswith(('生成波形与频谱初始拟合','快速音频拟合')):
            self.step='seed';self.first_call=None;self.last_call=None
            return self._audio(.01, message_key='progress.audio_seed')
        if text.startswith('人声优先K3细化'):
            if self.phase!='vocal' and 'baseline' in self.phase_started:
                baseline_elapsed=self.clock()-self.phase_started['baseline']
                if baseline_elapsed>=2.:
                    self.baseline_duration=baseline_elapsed
                    future=baseline_elapsed*120/470
                    final=self.finalization_allowance or [1.,20.]
                    self._set_total_remaining([future*.4+final[0],future*3.+final[1]],
                        ['measured_original_K3_phase_duration','remaining_vocal_iteration_budget_with_wide_uncertainty',
                         'provisional_audio_export_blueprint_and_disk_allowance'])
            self.phase='vocal';self.step='vocal';self.first_call=None;self.last_call=None
            return self._audio(0.)
        match=re.match(r'音频阶段 (quality|budget128|calm_hq|calm176|k3)',text)
        if match:
            self.phase='baseline';self.step=match[1]
            self.first_call=None;self.last_call=None
            return self._audio(BASELINE_STEPS[self.step][0])
        match=re.match(r'音频 (high|vocal-refine|fast|K3) 分块 (\d+)/(\d+).*?剩余 ([\d.]+)[—–-]([\d.]+) 分钟',text)
        if match:
            self.phase={'high':'baseline','vocal-refine':'vocal','fast':'fast','K3':'baseline'}[match[1]]
            self.chunks=max(1,int(match[3]))
            self.completed[self.phase]=max(self.completed[self.phase],int(match[2]))
            return self._audio(0.,eta=[float(match[4])*60,float(match[5])*60],
                message_key='progress.audio_chunks',message_args=dict(completed=int(match[2]),total=int(match[3])))
        match=re.match(r'Joint objective call (\d+)',text)
        if match:
            call=int(match[1]);now=self.clock()
            if self.first_call is None:self.first_call=(call,now)
            self.last_call=(call,now)
            if self.phase=='vocal':start,span,budget=0.,1.,120
            elif self.phase=='fast':start,span,budget=.45,.55,12
            elif self.step in BASELINE_STEPS:start,span,budget=BASELINE_STEPS[self.step]
            else:return self.snapshot(message_key='progress.audio_seed')
            fraction=min(.98,call/max(1,budget))
            # Objective calls include line searches. This ETA is deliberately
            # limited to the current solver step, not the complete conversion.
            eta=None
            first_call,first_time=self.first_call
            if call>first_call and now-first_time>=1:
                remaining=max(0,budget-call)*(now-first_time)/(call-first_call)
                eta=[remaining*.6,remaining*1.8]
            value=self._audio(start+span*fraction,message_key='progress.optimizing',
                              message_args=dict(step=self.step,calls=call))
            return value
        if text.startswith('量化音量'):
            if self.total_remaining is not None:
                self._set_total_remaining(self.finalization_allowance or [1.,20.],
                    ['audio_fitting_completed','provisional_audio_export_blueprint_and_disk_allowance'])
            return self.snapshot('audio_export',None,.935)
        if text.startswith('生成原版电路'):
            return self.snapshot('blueprint',None,.96 if self.content!='video' else .40)
        if text.startswith('已生成 '):
            return self.snapshot('txt_export',None,.995)
        return self.snapshot(self.stage,self.stage_fraction,self.overall)


def safe_stem(value, limit=64):
    text = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '_', str(value)).strip(' .') or 'media'
    if text.split('.')[0].upper() in {'CON','PRN','AUX','NUL',*(f'COM{i}' for i in range(1,10)),*(f'LPT{i}' for i in range(1,10))}:
        text='_'+text
    return text[:limit].rstrip(' .') or 'media'


def desktop_work_folder(output, input_file):
    source=Path(input_file).expanduser().resolve()
    key=hashlib.sha256(str(source).casefold().encode('utf-8')).hexdigest()[:10]
    return Path(output)/'.factorio-media-player'/(safe_stem(source.stem,48)+'_'+key)


def legacy_desktop_work_folder(output, input_file):
    """Location used by older builds, retained only for cache migration."""
    return desktop_work_folder(output, input_file)


def app_work_folder(workspace, input_file):
    source=Path(input_file).expanduser().resolve()
    key=hashlib.sha256(str(source).casefold().encode('utf-8')).hexdigest()[:16]
    return Path(workspace)/'jobs'/(safe_stem(source.stem,48)+'_'+key)


def _same_file(left, right):
    if left.stat().st_size != right.stat().st_size:return False
    with left.open('rb') as a,right.open('rb') as b:
        while True:
            x,y=a.read(4*1024*1024),b.read(4*1024*1024)
            if x!=y:return False
            if not x:return True


def export_blueprint_txt(blueprint, input_file, output, *, content='av', resolution='160x90', color='rgb555', quality='high'):
    """Publish a complete TXT without replacing any pre-existing different file."""
    source=Path(blueprint);output=Path(output)
    output.mkdir(parents=True,exist_ok=True)
    # Keep only parameters that affect the selected output, and label
    # single-stream exports explicitly. IDs remain stable across UI languages.
    suffix = [safe_stem(Path(input_file).stem)]
    if content == 'video':
        suffix += [safe_stem(resolution), safe_stem(color), 'only-video']
    elif content == 'audio':
        suffix += [safe_stem(quality), 'only-audio']
    else:
        suffix += [safe_stem(resolution), safe_stem(color), safe_stem(quality)]
    stem='_'.join(suffix)
    with tempfile.NamedTemporaryFile(prefix='.factorio-export-',suffix='.tmp',dir=output,delete=False) as stream:
        temporary=Path(stream.name)
        with source.open('rb') as original:shutil.copyfileobj(original,stream,4*1024*1024)
        stream.flush();os.fsync(stream.fileno())
    try:
        index=1
        while True:
            candidate=output/(stem+('' if index==1 else f' ({index})')+'.txt')
            if candidate.exists():
                if candidate.is_file() and _same_file(source,candidate):return candidate
                index+=1;continue
            try:
                # Same-directory hard links publish an already complete file
                # atomically and fail rather than overwrite a competing file.
                os.link(temporary,candidate)
                return candidate
            except FileExistsError:
                continue
            except OSError:
                # FAT/exFAT may not support hard links. Reserve our own path
                # exclusively before replacing it with the complete temporary.
                try:descriptor=os.open(candidate,os.O_CREAT|os.O_EXCL|os.O_WRONLY)
                except FileExistsError:continue
                os.close(descriptor)
                try:os.replace(temporary,candidate)
                except BaseException:
                    candidate.unlink(missing_ok=True)
                    raise
                return candidate
    finally:
        temporary.unlink(missing_ok=True)
