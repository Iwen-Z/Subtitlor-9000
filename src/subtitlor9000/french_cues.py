"""French review cues: cut only between timed ASR words, preferring acoustic pauses."""
from __future__ import annotations

import math
import re
import statistics
import textwrap
from array import array

from subtitlor9000.segmentation import SubtitleError, timing

Word = tuple[int, int, str]
FRAME_SAMPLES = 320  # 20 ms of 16 kHz mono PCM


def energy_frames(samples: array) -> list[float]:
    levels = []
    for i in range(0, len(samples), FRAME_SAMPLES):
        frame = samples[i:i + FRAME_SAMPLES]
        rms = math.isqrt(sum(s * s for s in frame) // len(frame))
        levels.append(20 * math.log10(max(1, rms) / 32768))
    return levels


def pause_aligned_srt(words: list[Word], levels: list[float]) -> str:
    if not words or not levels:
        raise SubtitleError('Parakeet returned no timed French words or audio')
    previous_end = 0
    for start, end, text in words:
        if not (previous_end <= start <= end <= len(levels) * 20 and text.strip()):
            raise SubtitleError('Invalid French ASR word or timestamp')
        previous_end = end

    # Score joins relative to the local soundtrack: an isolated quiet frame is
    # not a pause, and a fixed silence threshold misses speech over music.
    join_cost = [0.0] * (len(words) + 1)
    gaps = [0] * len(join_cost)
    for j in range(1, len(words)):
        _, end, text = words[j - 1]
        start = words[j][0]
        gaps[j] = start - end
        center = (start + end) // 40
        local = sorted(levels[max(0, center - 75):center + 76])
        quiet = min(statistics.median(levels[k:k + 5])
                    for k in range(max(0, center - 6), min(len(levels), center + 3)))
        contrast = local[int(.75 * len(local))] - quiet
        punct = text.rstrip('»”"')
        punctuation_bonus = 2.7 if punct.endswith(('.', '!', '?', '…')) else 1.1 if punct.endswith((',', ';', ':')) else 0
        cost = 4 - min(2.5, max(0, contrast - 5) / 5) - min(2.5, gaps[j] / 110) - punctuation_bonus
        if re.fullmatch(r'le|la|les|un|une|des|de|du|je|tu|que|qui|pour|à|mon|ma|mes|ce|cette|et', text, re.I):
            cost += 3.5
        join_cost[j] = cost

    # Choose all boundaries together so a good local cut doesn't leave a flash cue.
    costs = [0.0] + [math.inf] * len(words)
    previous = [-1] * len(costs)
    for i, (start, _, _) in enumerate(words):
        if not math.isfinite(costs[i]):
            continue
        chars = -1
        for j in range(i + 1, len(words) + 1):
            seconds = (words[j - 1][1] - start) / 1000
            if j > i + 1 and (gaps[j - 1] >= 700 or seconds > 6.5):
                break
            chars += 1 + len(words[j - 1][2])
            if seconds <= 0:
                continue
            cost = 1 + .20 * (seconds - 3.5) ** 2 + max(0, 1.25 - seconds) * 3 + max(0, chars - 78) * .15
            score = costs[i] + cost + join_cost[j]
            if score < costs[j]:
                costs[j], previous[j] = score, i
    groups = []
    j = len(words)
    while j:
        i = previous[j]
        if i < 0:
            raise SubtitleError('Cannot place French words on a positive-duration timeline')
        text = ' '.join(word for _, _, word in words[i:j])
        lines = textwrap.fill(text, width=43, break_long_words=False, break_on_hyphens=False)
        groups.append(f'{timing(words[i][0], words[j - 1][1])}\n{lines}')
        j = i
    return '\n\n'.join(f'{n}\n{block}' for n, block in enumerate(reversed(groups), 1)) + '\n'
