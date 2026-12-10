import numpy as np
import av
import torch as t
import jukebox.utils.dist_adapter as dist
from jukebox.data.mand_process import seg_name2char, lyric_process
import math
from operator import itemgetter
import copy
import os
import pydub
import librosa
import random
import typing as tp
import encodec.binary as binary
from pathlib import Path
import io
import torch.nn.functional as F
import torchaudio.transforms as Trans

try:
    import moxing as mox
    mox.file.shift('os', 'mox')
except ImportError:
    pass

def add_dynamic_noise_by_rms(
    waveform: t.Tensor, 
    frame_length: int = 2048, 
    hop_length: int = 512, 
    # noise_gain: float = 0.05,
    noise_gain: float = 0.1,
    min_noise_level: float = 0.01,
    max_noise_level: float = 0.1,
    alpha = 0.5,
    rng=None,
    **kwargs
) -> t.Tensor:
    # 1. 深度克隆防止原地污染
    noisy_waveform = waveform.clone()
    
    # 2. 计算时域滑窗 RMS 能量
    power = waveform ** 2
    pad_len = frame_length // 2
    padded_power = F.pad(power.unsqueeze(0), (pad_len, pad_len), mode='reflect')
    avg_power = F.avg_pool1d(padded_power, kernel_size=frame_length, stride=hop_length).squeeze(0)
    rms = t.sqrt(avg_power)  # 形状: [Channels, Num_Frames]
    
    rms = rms ** alpha
    # 3. 将帧级别的 RMS 能量图【线性对齐上采样】还原回采样点级别 [Channels, Time]
    # 这一步让能量曲线变得连续平滑，完全没有阶跃断层
    rms_upsampled = F.interpolate(
        rms.unsqueeze(0), 
        size=waveform.shape[-1], 
        mode='linear', 
        align_corners=False
    ).squeeze(0)
    
    # 4. 【核心创新点】计算自适应的标准差矩阵 (Dynamic Std Dev)
    # 噪声强度 = 局部真实 RMS * 增益因子。同时用 torch.clamp 锁死最低和最高噪声边界
    dynamic_std = rms_upsampled * noise_gain
    # dynamic_std = torch.clamp(dynamic_std, min=min_noise_level, max=0.05)
    dynamic_std = t.clamp(dynamic_std, min=min_noise_level, max=max_noise_level)
    
    # return rms_upsampled, dynamic_std, dynamic_std_clamp
    # 5. 生成标准高斯白噪声 (均值0, 标准差1)
    if rng is None:
        pure_noise = t.randn_like(waveform)
    else:
        pure_noise = t.from_numpy(rng.normal(0, 1, size=waveform.shape))
    
    # 6. 将白噪声乘以【自适应标准差矩阵】，动态叠加到原音频
    # 这一步实现了：能量大的地方乘大数，能量小的地方乘小数
    noisy_waveform += pure_noise * dynamic_std
    
    # 7. 安全防护：防止浮点数溢出导致的物理爆音
    noisy_waveform = t.clamp(noisy_waveform, min=-1.0, max=1.0)
    
    return noisy_waveform


def joint_scale_for_vocal_acc(vocal_array, acc_array, target_scale=0.7):
    """
    Args:
        vocal_tensor (torch.Tensor): 原始未padding的人声，形状 [T_vocal, C]
        acc_tensor (torch.Tensor):   已padding的伴奏，形状 [T_acc, C]
        add_noise_fn (function):     人声加噪函数
        target_scale (float):        联动归一化的目标峰值，默认 0.7
    """
    vocal = np.array(vocal_array, dtype=np.float32, copy=True)
    acc = np.array(acc_array, dtype=np.float32, copy=True)
    
    # 2. NumPy 同样会自动展平并求出全局最大绝对值
    max_vocal = np.max(np.abs(vocal))
    max_acc = np.max(np.abs(acc))
    
    # 3. 找出大盘真正的“能量老大”并计算共享系数
    global_max = np.max([max_vocal, max_acc])
    if global_max == 0:
        global_max = 1.0
        
    scale_factor = target_scale / global_max

    # 4. 同比例缩放，利用 NumPy 广播机制应用到所有采样点
    vocal_normed = vocal * scale_factor
    acc_normed = acc * scale_factor

    return vocal_normed, acc_normed


def add_adaptive_gaussian_noise(waveform, sample_rate, window_ms=30, hop_ms=10, min_sigma=0.01, sigma_scale=0.4078, rng=None, **kwargs):
    """
    为音频添加自适应局部音量的高斯噪声。
    
    参数:
    ----------
    waveform : torch.Tensor
        输入的音频张量，形状为 (channels, num_samples) 或 (num_samples,)
    sample_rate : int
        音频采样率 (如 16000, 48000)
    window_ms : int
        滑动计算 RMS 的窗口大小（毫秒），默认 30ms 捕捉瞬态音量
    hop_ms : int
        滑动窗口的步长（毫秒），默认 10ms
        
    返回:
    ----------
    noise : torch.Tensor
        生成的自适应时变高斯噪声 (与原音频形状一致)
    noisy_waveform : torch.Tensor
        加噪后的音频 (经过 [-1.0, 1.0] 安全限幅)
    """
    # 确保 waveform 为 2D 张量 (channels, samples)
    if waveform.dim() == 1:
        waveform = waveform.unsqueeze(0)
        
    channels, num_samples = waveform.shape
    
    # 1. 计算滑动窗口对应的采样点数
    win_length = int(sample_rate * window_ms / 1000)
    hop_length = int(sample_rate * hop_ms / 1000)
    
    # 2. 计算局部短时 RMS 
    # 使用一维平均池化对平方后的波形进行滑动平均，再开根号
    waveform_squared = t.pow(waveform, 2)
    
    # padding 确保前后音量对齐
    pad_len = win_length // 2
    padded_squared = F.pad(waveform_squared.unsqueeze(1), (pad_len, pad_len), mode='reflect')
    
    avg_power = F.avg_pool1d(
        padded_squared, 
        kernel_size=win_length, 
        stride=hop_length
    )
    
    # 得到低采样率下的短时 RMS (防止数值溢出加了 1e-8)
    short_time_rms = t.sqrt(avg_power + 1e-8) # 形状: (channels, 1, num_frames)
    
    # 3. 将其扩展（线性插值上采样）回整个原始音频长度
    # align_corners=False 可以保证时间轴无漂移地对齐
    expanded_rms = F.interpolate(
        short_time_rms, 
        size=num_samples, 
        mode='linear', 
        align_corners=False
    ).squeeze(1) # 形状还原为: (channels, num_samples)
    
    # 4. 根据公式 y = 0.4078 * rms 计算每个时刻的高斯噪声标准差 (sigma)
    adaptive_sigma = sigma_scale * expanded_rms
    
    adaptive_sigma = t.clamp(adaptive_sigma, min=min_sigma)
    
    # 5. 生成标准高斯噪声并乘以自适应标准差
    if rng is None:
        standard_noise = t.randn_like(waveform)
    else:
        standard_noise = t.from_numpy(rng.normal(0, 1, size=waveform.shape).astype(np.float32))
    adaptive_noise = standard_noise.to(adaptive_sigma.device) * adaptive_sigma
    
    # 6. 叠加噪声并进行 [-1.0, 1.0] 的安全裁剪，防止浮点破音
    noisy_waveform = waveform + adaptive_noise
    noisy_waveform = t.clamp(noisy_waveform, -1.0, 1.0)
    
    return  noisy_waveform

def augment_select_valiation_time(waveform, sr, st, ed, segments, rng=None):
    """
    自适应乐段筛选与安全时序区间采样 - 【深度防御规范版】
    
    Returns:
        - (start_idx, end_idx, actual_start_sec, actual_end_sec) 如果成功命中并采样
        - None 如果未命中有效乐段或长度不足
    """
    total_samples = waveform.shape[-1]
    
    # 1. 定义可用的乐段标签
    valid_labels = ['verse', 'chorus', 'bridge', 'pre-chorus']

    valid_sections = []
    for seg in segments:
        if seg['label'] not in valid_labels:
            continue
            
        seg_start = seg['start']
        seg_end = seg['end']

        if seg_start < ed and seg_end > st:

            calibrated_start = max(st, seg_start)
            calibrated_end = min(ed, seg_end)
            
            valid_sections.append({
                'label': seg['label'],
                'start': calibrated_start,
                'end': calibrated_end
            })

    if valid_sections:

        long_enough_sections = [seg for seg in valid_sections if (seg['end'] - seg['start']) >= 1.0]
        if not long_enough_sections:
            return None
        
        chosen_section = random.choice(long_enough_sections) if rng is None else rng.choice(long_enough_sections)
        seg_start_global = chosen_section['start']
        seg_end_global = chosen_section['end']
        seg_duration = seg_end_global - seg_start_global

        min_duration = max(1.0, total_samples * 0.15 / sr)
        if min_duration >= seg_duration:
            min_duration = 1.0  # 强制退回1秒安全线

        available_duration = seg_duration - min_duration
        if available_duration > 0:
            start_offset = random.uniform(0, available_duration) if rng is None else rng.uniform(0, available_duration)
            actual_start_global = seg_start_global + start_offset

            remaining_space = seg_end_global - actual_start_global
            if rng is None:
                actual_end_global = actual_start_global + random.uniform(min_duration, remaining_space)        
            else:
                actual_end_global = actual_start_global + rng.uniform(min_duration, remaining_space)

            actual_start_sec = actual_start_global - st
            actual_end_sec = actual_end_global - st
        else:
            actual_start_sec = seg_start_global - st
            actual_end_sec = seg_end_global - st
    else:
        return None

    start_idx = int(actual_start_sec * sr)
    end_idx = int(actual_end_sec * sr)

    start_idx = max(0, min(start_idx, total_samples - 1))
    end_idx = max(start_idx + 1, min(end_idx, total_samples))

    actual_start_sec = start_idx / sr
    actual_end_sec = end_idx / sr
    
    return start_idx, end_idx, actual_start_sec, actual_end_sec

def augment_dynamic_time_stretch(waveform, sr, speed_list=None,rng=None, crossfade_ms=20):
    device = waveform.device
    waveform = waveform
    total_samples = waveform.shape[-1]
    one_sec_samples = sr
    chunks = [waveform[:, i : i + one_sec_samples] for i in range(0, total_samples, one_sec_samples)]
    total_chunks = len(chunks)
    
    if speed_list is not None:
        actual_speed_list = list(speed_list)
        if len(actual_speed_list) < total_chunks:
            actual_speed_list += [1.0] * (total_chunks - len(actual_speed_list))
        actual_speed_list = actual_speed_list[:total_chunks]
    else:
        local_rng = rng if rng is not None else random.Random()
        actual_speed_list = [local_rng.uniform(0.8, 1.2) for _ in range(total_chunks)]

    n_fft, hop_length = 1024, 256
    spectrogram = Trans.Spectrogram(n_fft=n_fft, hop_length=hop_length, power=None).to(device)
    inverse_spectrogram = Trans.InverseSpectrogram(n_fft=n_fft, hop_length=hop_length).to(device)
    stretch = Trans.TimeStretch(hop_length=hop_length, n_freq=n_fft // 2 + 1).to(device)

    processed_chunks = []
    for chunk, speed in zip(chunks, actual_speed_list):
        if abs(speed - 1.0) < 1e-4 or chunk.shape[-1] < 1024:
            processed_chunks.append(chunk)
            continue
        with t.no_grad():
            spec = spectrogram(chunk)
            stretched_spec = stretch(spec, speed)
            augmented_segment = inverse_spectrogram(stretched_spec)
        processed_chunks.append(augmented_segment)

    fade_len = int(sr * (crossfade_ms / 1000.0))
    if fade_len <= 0 or len(processed_chunks) <= 1:
        waveform_augmented = t.cat(processed_chunks, dim=-1)
    else:
        fade_in = t.linspace(0.0, 1.0, fade_len, device=device)
        fade_out = t.linspace(1.0, 0.0, fade_len, device=device)
        output_chunks = [processed_chunks[0]]
        for i in range(1, len(processed_chunks)):
            prev_chunk, curr_chunk = output_chunks[-1], processed_chunks[i]
            actual_fade = min(fade_len, prev_chunk.shape[-1], curr_chunk.shape[-1])
            if actual_fade <= 0:
                output_chunks.append(curr_chunk)
                continue
            overlap_prev = prev_chunk[:, -actual_fade:] * fade_out[-actual_fade:]
            overlap_curr = curr_chunk[:, :actual_fade] * fade_in[:actual_fade]
            merged_overlap = overlap_prev + overlap_curr
            output_chunks[-1] = prev_chunk[:, :-actual_fade]
            output_chunks.append(merged_overlap)
            output_chunks.append(curr_chunk[:, actual_fade:])
        waveform_augmented = t.cat(output_chunks, dim=-1)

    return waveform_augmented, actual_speed_list


def augment_local_time_stretch(waveform, sr, st, ed, segments, speed_factor, start_sec=None, end_sec=None, device="cpu", rng=None,):
    """
    函数一：局部变速 (Time Stretch)

    Args:
        waveform: 被截取过的音频张量
        sr: 采样率
        st: 截取的起始时间（秒，相对于原整首歌）
        ed: 截取的结束时间（秒，相对于原整首歌）
        segments: 原始音频的乐段列表，格式为 [{"label": xx, "start": xx, "end": xx}, ...]
                     注意：乐段中的start/end时间点都是相对于原整首歌的
        speed_factor: 变速倍数
        start_sec: 指定变速起始点（秒，相对于截取音频），如果为None则自动选择
        end_sec: 指定变速结束点（秒，相对于截取音频），如果为None则自动选择
        device: 计算设备

    Returns:
        waveform_augmented: 变速后的音频（若未命中有效乐段则为原音频）
        actual_start_sec: 变速前的起始时间（相对于截取音频，若未变速则返回 0.0）
        actual_end_sec: 变速前的结束时间（相对于截取音频，若未变速则返回 0.0）
    """
        
    waveform = waveform.to(device)

    if start_sec is not None and end_sec is not None:
        if start_sec == end_sec:
            return waveform, start_sec, end_sec
        start_idx, end_idx, actual_start_sec, actual_end_sec = int(start_sec * sr), int(end_sec * sr), start_sec,end_sec
    else:
        result = augment_select_valiation_time(waveform, sr, st, ed, segments, rng)
        if result is None:
            return waveform, 0.0, 0.0
        start_idx, end_idx, actual_start_sec, actual_end_sec = result

    segment = waveform[:, start_idx:end_idx]

    n_fft = 1024
    hop_length = 256
    spectrogram = Trans.Spectrogram(n_fft=n_fft, hop_length=hop_length, power=None).to(device)
    inverse_spectrogram = Trans.InverseSpectrogram(n_fft=n_fft, hop_length=hop_length).to(device)
    stretch = Trans.TimeStretch(hop_length=hop_length, n_freq=n_fft // 2 + 1).to(device)

    spec = spectrogram(segment)
    stretched_spec = stretch(spec, speed_factor)
    augmented_segment = inverse_spectrogram(stretched_spec)

    # 4. 拼回原音频（拼接会导致后面的音频时间戳整体发生位移）
    waveform_augmented = t.cat(
        [waveform[:, :start_idx], augmented_segment, waveform[:, end_idx:]],
        dim=-1,
    )

    return waveform_augmented, actual_start_sec, actual_end_sec

def augment_local_pitch_shift(waveform, sr, st, ed, segments, n_steps, start_sec=None, end_sec=None, rng=None,):
    """
    函数二：局部变调 (Pitch Shift)

    Args:
        waveform: 被截取过的音频张量
        sr: 采样率
        st: 截取的起始时间（秒，相对于原整首歌）
        ed: 截取的结束时间（秒，相对于原整首歌）
        segments: 原始音频的乐段列表，格式为 [{"label": xx, "start": xx, "end": xx}, ...]
                     注意：乐段中的start/end时间点都是相对于原整首歌的
        n_steps: 变调半音数
        start_sec: 指定变调起始点（秒，相对于截取音频），如果为None则自动选择
        end_sec: 指定变调结束点（秒，相对于截取音频），如果为None则自动选择
        device: 计算设备

    Returns:
        waveform_augmented: 变调后的音频
        actual_start_sec: 变调前的起始时间（相对于截取音频）
        actual_end_sec: 变调前的结束时间（相对于截取音频）
                          注意：变调不改变时间长度，但此值用于指定对其他音频进行相同位置的变调
    """
    
    if start_sec is not None and end_sec is not None:
        start_idx, end_idx, actual_start_sec, actual_end_sec = int(start_sec * sr), int(end_sec * sr), start_sec,end_sec
    else:
        result = augment_select_valiation_time(waveform, sr, st, ed, segments, rng)
        if result is None:
            return waveform, 0.0, 0.0
        start_idx, end_idx, actual_start_sec, actual_end_sec = result

    segment = waveform[:, start_idx:end_idx]

    # 6. 增加 batch 维度：[channels, samples] -> [1, channels, samples]
    augmented_segment = librosa.effects.pitch_shift(segment.numpy(), sr=sr, n_steps=n_steps)
    waveform_augmented = waveform.clone()
    waveform_augmented[:, start_idx:end_idx] = t.from_numpy(augmented_segment)

    return waveform_augmented, actual_start_sec, actual_end_sec

def get_time_sec(tm):
    if isinstance(tm, float):
        return tm
    min, sec = map(float, tm.split(':'))
    return min * 60 + sec

def read_mp3(f, normalized=True):
    """MP3 to numpy array"""
    a = pydub.AudioSegment.from_mp3(f)
    y = np.array(a.get_array_of_samples())
    if a.channels == 2:
        y = y.reshape((-1, 2))
    if normalized:
        return np.float32(y) / 2**15, a.frame_rate
    else:
        return y, a.frame_rate


def filter_lyric_list(lyric_lst, total_time, beg=None, end=None, start2seg=None, use_lyric_process=True):
    pure_lyric_lst = list(map(itemgetter('text'), lyric_lst))
    processed_lyric_lst = lyric_process(pure_lyric_lst) if use_lyric_process else pure_lyric_lst
    assert len(lyric_lst) == len(processed_lyric_lst)
    if beg is None and end is None:
        return lyric_lst
    start2seg = start2seg or {}
    prev_res, res, next_res = [], [], []
    for ele, txt in zip(copy.deepcopy(lyric_lst), processed_lyric_lst):
        if not txt:
            continue
        b, e = get_time_sec(ele['beg']), get_time_sec(ele['end']) if 'end' in ele else total_time
        ele['text'] = txt
        for st, nm in start2seg.items():
            if math.isclose(b, st):
                ele['text'] = seg_name2char.get(nm, '') + txt
        if beg and e <= beg:
            prev_res.append(ele)
        elif end and b > end:
            next_res.append(ele)
        else:
            res.append(ele)
    return prev_res, res, next_res

def lyric_filter(txt):
    return not (':' in txt or '：' in txt or  ' - ' in txt or '未经许可' in txt)
        

def get_back_shift(lyric_lst, total_time, beg, filename, use_lyric_process=True):
    # lyric_lst = list(map(lambda x : lyric_filter(x['text']), lyric_lst))
    ori_lyric_lst = lyric_lst
    lyric_lst = copy.deepcopy(lyric_lst)
    pure_lyric_lst = list(map(itemgetter('text'), lyric_lst))
    processed_lyric_lst = lyric_process(pure_lyric_lst) if use_lyric_process else pure_lyric_lst
    assert len(pure_lyric_lst) == len(processed_lyric_lst)
    for i, e in enumerate(lyric_lst):
        e['text'] = processed_lyric_lst[i]
    lyric_lst = list(filter(lambda x : bool(x['text']), lyric_lst))
    prev_end = 0.0
    for i, ele in enumerate(lyric_lst):
        b, e = get_time_sec(ele['beg']), get_time_sec(ele['end']) if 'end' in ele else float(total_time)
        # print(b, e)
        if beg < e and i == 0:
            return beg
        elif (prev_end <= beg < b) or (beg >= e and i == len(lyric_lst) - 1):
            return 0.
        elif b <= beg < e:
            # assert prev_end <= b, (prev_end, b, lyric_lst, total_time, beg)
            l, u = min(prev_end, b), max(prev_end, b)
            new_beg = random.uniform(l, u)
            return beg - new_beg
        else:
            prev_end = e
    raise Exception(f'Interval Not Found {(lyric_lst, ori_lyric_lst)} {total_time} {beg} {filename}')


def get_back_shift_left(lyric_lst, total_time, beg, filename, use_lyric_process=True):
    # lyric_lst = list(map(lambda x : lyric_filter(x['text']), lyric_lst))
    ori_lyric_lst = lyric_lst
    lyric_lst = copy.deepcopy(lyric_lst)
    pure_lyric_lst = list(map(itemgetter('text'), lyric_lst))
    processed_lyric_lst = lyric_process(pure_lyric_lst) if use_lyric_process else pure_lyric_lst
    assert len(pure_lyric_lst) == len(processed_lyric_lst)
    for i, e in enumerate(lyric_lst):
        e['text'] = processed_lyric_lst[i]
    lyric_lst = list(filter(lambda x : bool(x['text']), lyric_lst))
    prev_end = 0.0
    for i, ele in enumerate(lyric_lst):
        b, e = get_time_sec(ele['beg']), get_time_sec(ele['end']) if 'end' in ele else float(total_time)
        # print(b, e)
        if beg < e and i == 0:
            return beg
        elif (prev_end <= beg < b) or (beg >= e and i == len(lyric_lst) - 1):
            return 0.
        elif b <= beg < e:
            # assert prev_end <= b, (prev_end, b, lyric_lst, total_time, beg)
            l, u = min(prev_end, b), max(prev_end, b)
            # new_beg = random.uniform(l, u)
            new_beg = l
            return beg - new_beg
        else:
            prev_end = e
    raise Exception(f'Interval Not Found {(lyric_lst, ori_lyric_lst)} {total_time} {beg} {filename}')

def s3_process(func, item):
    def cached_func(file, *args, **kwargs):
        tmp_file = None
        if file.startswith('s3://'):
            local_rank = dist.get_local_rank()
            tmp_file = f'/cache/auds{local_rank}/' + file.removeprefix('s3://')
            tmp_dir = os.path.dirname(tmp_file)
            if not os.path.exists(tmp_file):
                os.makedirs(tmp_dir, exist_ok=True)
                mox.file.copy(file, tmp_file)
            file = tmp_file
        res = func(file, *args, **kwargs)
        if tmp_file is not None:
            os.remove(tmp_file)
            # print(f"[Clean] 已刪除暫存音檔: {tmp_file}", flush=True)
        return res
    return cached_func

# @s3_process
def get_duration_sec(file, dur_dir='', cache=False):
    # dur_path = os.path.join('/team5/w00800320/datasets/hw-lyric-durs', os.path.basename(file) + '.dur')
    dur_dir = dur_dir or os.path.dirname(file)
    # '/team5/common/datasets/hwmusic_all_durs'
    dur_path = os.path.join(dur_dir, os.path.basename(file).replace('_vocals', '') + '.dur')
    if os.path.exists(dur_path):
        with open(dur_path, 'r') as f:
            duration = float(f.readline().strip('\n'))
        return duration
    else:
        # with open(file, 'rb') as audiof:
        audiof = open(file, 'rb')
        container = av.open(audiof)
        audio = container.streams.get(audio=0)[0]
        duration = audio.duration * float(audio.time_base)
        if cache:
            with open(dur_path, 'w') as f:
                f.write(str(duration) + '\n')
        audiof.close()
        return duration


def load_mp3_wo_av(file, sr, offset, duration, resample=True, approx=False, time_base='samples', check_duration=True):
    if time_base == 'sec':
        offset = offset * sr
        duration = duration * sr

    aud, ori_sr = read_mp3(file)
    audio_duration = aud.shape[0] / ori_sr
    if approx:
        if offset + duration > audio_duration*sr:
            # Move back one window. Cap at audio_duration
            offset = np.min(audio_duration*sr - duration, offset - duration)
    else:
        if check_duration:
            assert offset + duration <= audio_duration*sr, f'End {offset + duration} beyond duration {audio_duration*sr} \
                                                             due to {file}'
    offset = int(offset / sr * ori_sr)
    duration = int(duration) #duration = int(duration * sr) # Use units of time_out ie 1/sr for returning
    sig = np.zeros((2, duration), dtype=np.float32)
    size = 1024
    total_read = 0
    for start in range(offset, aud.shape[0], size): # Only first audio stream
        frame = aud[start : start+size, :]
        # print('PRE RE:', frame.shape)
        if resample:
            frame = librosa.resample(frame, orig_sr=ori_sr, target_sr=sr, res_type='sinc_fastest')
        # print('POST RE:', frame.shape)
        frame = frame.T
        read = frame.shape[-1]
        if total_read + read > duration:
            read = duration - total_read
        sig[:, total_read:total_read + read] = frame[:, :read]
        total_read += read
        if total_read == duration:
            break
    assert total_read <= duration, f'Expected {duration} frames, got {total_read}'
    return sig, sr


def decompress_from_file_24k(path, sr, offset, duration, encodec_num_codebooks=2,  resample=True, approx=False, time_base='samples', check_duration=True, raw_to_tokens=None, use_mucodec=False):
    compressed = Path(path).read_bytes()
    fo = io.BytesIO(compressed)
    metadata = binary.read_ecdc_header(fo)
    model_name = metadata['m']
    audio_length = metadata['al']
    num_codebooks = metadata['nc']
    use_lm = metadata['lm']
    assert isinstance(audio_length, int)
    assert isinstance(num_codebooks, int)
    assert not use_lm
    segment_length = audio_length
    frame_rate, sample_rate, bits_per_codebook, cardinality = (75, 24000, 10, 1024) if not use_mucodec else (25, 48000, 14, 16384)
    total_segment_length = min(audio_length, segment_length)
    total_frame_length = int(math.ceil(total_segment_length * frame_rate / sample_rate))
    frame_length = int(math.ceil(duration * frame_rate / sample_rate))
    frame_length = min(frame_length, total_frame_length)
    unpacker = binary.BitUnpacker(bits_per_codebook, fo)
    frame = np.zeros((encodec_num_codebooks, frame_length), dtype=np.int64)
    start_frame_index = int(math.ceil(offset * frame_rate / sample_rate))
    end_frame_index = start_frame_index + frame_length
    for t in range(total_frame_length):
        if t >= end_frame_index:
            break
        code_list: tp.List[int] = []
        for k in range(num_codebooks):
            code = unpacker.pull()
            if code is None:
                raise EOFError("The stream ended sooner than expected.")
            if k < encodec_num_codebooks:
                code_list.append(code)
        codes = np.array(code_list, dtype=np.int64)
        if t >= start_frame_index:
            frame[:, t-start_frame_index] = codes
    frame = frame + np.arange(encodec_num_codebooks)[:, None] * cardinality
    frame = frame.T.flatten()
    return frame, sample_rate, np.array(len(frame) * raw_to_tokens)

# @s3_process
def load_audio(file, sr, offset, duration, encodec_num_codebooks=2, resample=True, approx=False, time_base='samples', check_duration=False, raw_to_tokens=None, use_mucodec=None):
    if time_base == 'sec':
        offset = offset * sr
        duration = duration * sr
    # Loads at target sr, stereo channels, seeks from offset, and stops after duration
    # with open(file, 'rw') as audiof:
    # audiof = open(file, 'rb')
    container = av.open(file)
    audio = container.streams.get(audio=0)[0] # Only first audio stream
    audio_duration = audio.duration * float(audio.time_base)
    if approx:
        if offset + duration > audio_duration*sr:
            # Move back one window. Cap at audio_duration
            offset = np.min(audio_duration*sr - duration, offset - duration)
    else:
        if check_duration:
            pass
            # assert offset + duration <= audio_duration*sr, f'End {offset + duration} beyond duration {audio_duration*sr} \
            #                                                  due to {file}'
    if resample:
        resampler = av.AudioResampler(format='fltp', layout='stereo', rate=sr)
    else:
        assert sr == audio.sample_rate
    seek_time = offset / sr
    offset = int(max(0, seek_time) / audio.time_base) #int(offset / float(audio.time_base)) # Use units of time_base for seeking
    duration = int(duration) #duration = int(duration * sr) # Use units of time_out ie 1/sr for returning
    sig = np.zeros((2, duration), dtype=np.float32)
    container.seek(offset, stream=audio)
    total_read = 0
    for frame in container.decode(audio=0): # Only first audio stream
        if resample:
            frame.pts = None
            frame = resampler.resample(frame)
        if isinstance(frame, list) and len(frame) == 1:
            frame = frame[0]
        if not frame:
            # print('ATTRFALSE:', file, offset, duration)
            continue
        frame = frame.to_ndarray(format='fltp') # Convert to floats and not int16
        read = frame.shape[-1]
        if total_read + read > duration:
            read = duration - total_read
        sig[:, total_read:total_read + read] = frame[:, :read]
        total_read += read
        if total_read == duration:
            break
    assert total_read <= duration, f'Expected {duration} frames, got {total_read}'
    # audiof.close()
    if raw_to_tokens:
        total_read = total_read // raw_to_tokens * raw_to_tokens
        sig[:, total_read:] = 0
    return sig, sr, np.array(total_read)

lf0_idx = np.concatenate([np.zeros(1), np.linspace(np.log(40), np.log(1200), num=1023)])

def get_f0(quant_lf0):
    lf0 = np.array([lf0_idx[tmp] for tmp in quant_lf0])
    f0 = np.exp(lf0)
    f0[f0<1.5] = 0
    return f0

def get_lf0(quant_lf0):
    lf0 = np.array([lf0_idx[tmp] for tmp in quant_lf0])
    return lf0

def downsample_f0(lf0):
    # 先转成f0，降采样后再转回lf0
    f0 = np.exp(lf0)
    f0[f0<1.5] = 0
    if len(f0)%8:
        pad = np.ones([8-len(f0)%8], dtype=f0.dtype) * f0[-1]
        f0 = np.concatenate([f0, pad])
    f0_ds = np.mean(f0.reshape(-1, 8), 1)
    lf0 = np.log(f0_ds)
    lf0[lf0<0] = 0
    return lf0

def test_simple_loader():
    import librosa
    from tqdm import tqdm

    collate_fn = lambda batch: t.stack([t.from_numpy(b) for b in batch], dim=0)

    def get_batch(file, loader):
        y1, sr = loader(file, sr=44100, offset=0.0, duration=6.0, time_base='sec')
        y2, sr = loader(file, sr=44100, offset=20.0, duration=6.0, time_base='sec')
        return [y1, y2]

    def load(file, loader):
        batch = get_batch(file, loader)  # np
        x = collate_fn(batch)  # torch cpu
        x = x.to('cuda', non_blocking=True)  # torch gpu
        return x

    files = librosa.util.find_files('/root/data/', ['mp3', 'm4a', 'opus'])
    print(files[:10])
    loader = load_audio
    print("Loader", loader.__name__)
    x = t.randn(2, 2).cuda()
    x = load(files[0], loader)
    for i,file in enumerate(tqdm(files)):
        x = load(file, loader)
        if i == 100:
            break

def test_dataset_loader():
    from tqdm import tqdm
    from torch.utils.data import DataLoader
    from torch.utils.data.distributed import DistributedSampler
    from jukebox.utils.audio_utils import audio_preprocess, audio_postprocess
    from jukebox.hparams import setup_hparams
    from jukebox.data.files_dataset import FilesAudioDataset
    hps = setup_hparams("teeny", {})
    hps.sr = 22050  # 44100
    hps.hop_length = 512
    hps.labels = False
    hps.channels = 2
    hps.aug_shift = False
    hps.bs = 2
    hps.nworkers = 2 # Getting 20 it/s with 2 workers, 10 it/s with 1 worker
    print(hps)
    dataset = hps.dataset
    root = hps.root
    from tensorboardX import SummaryWriter
    sr = {22050: '22k', 44100: '44k', 48000: '48k'}[hps.sr]
    writer = SummaryWriter(f'{root}/{dataset}/logs/{sr}/logs')
    dataset = FilesAudioDataset(hps)
    print("Length of dataset", len(dataset))

    # Torch Loader
    collate_fn = lambda batch: t.stack([t.from_numpy(b) for b in batch], 0)
    sampler = DistributedSampler(dataset)
    train_loader = DataLoader(dataset, batch_size=hps.bs, num_workers=hps.nworkers, pin_memory=False, sampler=sampler,
                              drop_last=True, collate_fn=collate_fn)

    dist.barrier()
    sampler.set_epoch(0)
    for i, x in enumerate(tqdm(train_loader)):
        x = x.to('cuda', non_blocking=True)
        for j, aud in enumerate(x):
            writer.add_audio('in_' + str(i*hps.bs + j), aud, 1, hps.sr)
        print("Wrote in")
        x = audio_preprocess(x, hps)
        x = audio_postprocess(x, hps)
        for j, aud in enumerate(x):
            writer.add_audio('out_' + str(i*hps.bs + j), aud, 1, hps.sr)
        print("Wrote out")
        dist.barrier()
        break

if __name__ == '__main__':
    from jukebox.utils.dist_utils import setup_dist_from_mpi
    setup_dist_from_mpi(port=29500)
    test_dataset_loader()

