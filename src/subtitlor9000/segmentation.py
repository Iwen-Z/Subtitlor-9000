"""Time-anchored subtitle translation and alignment of independently timed tracks."""
from __future__ import annotations

import json
import re
from collections import defaultdict
from dataclasses import dataclass
from typing import TypedDict


class SubtitleError(ValueError):
    pass


def milliseconds(clock: str) -> int:
    match = re.fullmatch(r'(\d+):([0-5]\d):([0-5]\d)[,.](\d{1,3})', clock.strip())
    if not match:
        raise SubtitleError(f'Invalid subtitle timestamp: {clock}')
    h, m, s, ms = match.groups()
    return ((int(h) * 60 + int(m)) * 60 + int(s)) * 1000 + int(ms.ljust(3, '0'))


def span(cue):
    a, b = cue['timing'].split('-->')
    return milliseconds(a), milliseconds(b)


def timing(a, b):
    def stamp(ms):
        seconds, ms = divmod(ms, 1000)
        minutes, seconds = divmod(seconds, 60)
        hours, minutes = divmod(minutes, 60)
        return f'{hours:02}:{minutes:02}:{seconds:02},{ms:03}'
    return f'{stamp(a)} --> {stamp(b)}'


def intervals(tracks):
    """Yield half-open intervals with all active cue positions in each track."""
    events = defaultdict(list)
    for track, items in enumerate(tracks):
        for index, (start, end) in enumerate(items):
            if start < end:
                events[start].append((track, index, True))
                events[end].append((track, index, False))
    active = [set() for _ in tracks]
    times = sorted(events)
    for start, end in zip(times[:-1], times[1:], strict=True):
        for track, index, adding in events[start]:
            if adding:
                active[track].add(index)
            else:
                active[track].discard(index)
        if any(active):
            yield start, end, [sorted(indices) for indices in active]


class AlignedRow(TypedDict):
    timing: str
    sourceIndices: list[int]
    translationIndices: list[int]


def aligned_rows(original, translated) -> list[AlignedRow]:
    tracks = [[span(cue) for cue in track] for track in (original, translated)]
    return [
        {'timing': timing(a, b), 'sourceIndices': source, 'translationIndices': zh}
        for a, b, (source, zh) in intervals(tracks)
    ]


@dataclass(frozen=True)
class Unit:
    text: str
    start: int
    end: int
    sound: bool
    word_timed: bool = False


def asr_units(words):
    units = []
    prefix = []
    for start, end, text in words:
        # A model may assign no duration to a function word. Keep the text, but
        # do not expose it as a possible zero-duration subtitle to the translator.
        if start == end:
            if units and units[-1].end == start:
                last = units.pop()
                units.append(Unit(last.text + ' ' + text, last.start, last.end, False, True))
            else:
                prefix.append(text)
            continue
        units.append(Unit(' '.join([*prefix, text]), start, end, False, True))
        prefix.clear()
    if prefix and units:
        last = units.pop()
        units.append(Unit(' '.join([last.text, *prefix]), last.start, last.end, False, True))
    return units


def source_units(cues, duration_ms):
    # Rolling captions commonly end after the next utterance has started. Use the
    # next distinct onset as a bound, not overlapping windows as word timestamps.
    starts = defaultdict(list)
    sounds = []
    for cue in cues:
        a, b = span(cue)
        if duration_ms is not None:
            b = min(b, duration_ms)
        text = cue['text'].strip()
        if not text or b <= a:
            continue
        group = starts[a]  # Sound onsets also bound the preceding spoken caption.
        if re.fullmatch(r'(?:\[[^\]]+\]|【[^】]+】|［[^］]+］|[♪♫]+)', text):
            sounds.append((a, b, text))
        else:
            group.append((b, text))
    speech = []
    onsets = sorted(starts)
    for i, start in enumerate(onsets):
        group = starts[start]
        if group:
            end = max(b for b, _ in group)
            if i+1 < len(onsets):
                end = min(end, onsets[i+1])
            speech.append((start, end, ' '.join(t for _, t in group)))
    blocks = []
    for a,b,(spoken,labels) in intervals([[(a,b) for a,b,_ in speech], [(a,b) for a,b,_ in sounds]]):
        # Never resume an interrupted rolling dialogue. Sound labels may resume in gaps.
        key = ('speech', spoken[0]) if spoken else ('sound', ' '.join(dict.fromkeys(sounds[j][2] for j in labels)))
        if blocks and blocks[-1][1] == a and blocks[-1][2] == key:
            blocks[-1] = (blocks[-1][0], b, key)
        else:
            blocks.append((a, b, key))
    units = []
    for a,b,(kind,value) in blocks:
        if kind == 'sound':
            units.append(Unit(value, a, b, True))
            continue
        # Keep word anchors in spaced scripts, and permit cuts inside unspaced CJK text.
        words = re.findall(r'[\u3040-\u30ff\u3400-\u9fff]|[^\s\u3040-\u30ff\u3400-\u9fff]+', speech[value][2])
        if len(words) > b-a:
            words = [speech[value][2]]
        edges = [a + (b-a)*j//len(words) for j in range(len(words)+1)]
        units.extend(Unit(word, x, y, False) for word,x,y in zip(words, edges[:-1], edges[1:], strict=True))
    return units


def required_cut(left, right):
    gap = right.start - left.end
    return (gap >= 700 if left.word_timed and right.word_timed else gap > 0) or left.sound or right.sound


def batches(units, limit=180):
    i = 0
    while i < len(units):
        end = min(i+limit, len(units))
        if end < len(units):
            for j in range(end, i+limit//2, -1):
                if required_cut(units[j-1], units[j]) or re.search(r'[.!?。！？]$', units[j-1].text):
                    end = j
                    break
        yield i, end
        i = end


def segment_prompt(batch, cuts, before, after, reference=None):
    context = {}
    if reference:
        language, cues = reference
        start, end = batch[0].start, batch[-1].end
        matches = [[a, b, cue['text']] for cue in cues for a, b in [span(cue)] if a < end and b > start]
        if matches:
            context['manual_reference'] = {'language': language, 'cues': matches}
    return ('Translate the target passage into natural Simplified Chinese film subtitles. Read it as a whole. '
            'Group words by meaning, not input cue count. Prefer readable 2–4 second lines where speech permits. '
            'Each target item is [position, word, start_ms, end_ms]; positions are numbered from 1. '
            'Return ONLY a JSON array of objects {"last": inclusive final word position, "zh": string}. '
            'Cover every word once in order. End a subtitle at EVERY required cut. Translate bracketed sounds briefly. '
            'When a sentence continues across music, leave its ending for the later subtitle; do not translate the '
            'same ending twice. Context is for interpretation only. A manual_reference, if present, is another language\'s '
            'caption track for the same time window. Use it only to clarify meaning or names. Translate the target, '
            'not the reference; never take timing or additional dialogue from it. Preserve facts and uncertainty.\n'
            + json.dumps({'context_before': before, 'target': [[j, u.text, u.start, u.end] for j, u in enumerate(batch, 1)],
                          'required_cuts': sorted(cuts), 'context_after': after, **context}, ensure_ascii=False))


def decode_rows(raw, size, cuts):
    raw = raw.strip()
    if raw.startswith('```'):
        raw = raw.partition('\n')[2].removesuffix('```').strip()
    try:
        rows = json.loads(raw)
    except ValueError as exc:
        raise SubtitleError('Invalid subtitle JSON') from exc
    if not isinstance(rows, list):
        raise SubtitleError('Expected a subtitle array')
    ends = set()
    prev = 0
    for row in rows:
        if not isinstance(row, dict):
            raise SubtitleError('Expected a subtitle object')
        last, zh = row.get('last'), row.get('zh')
        if type(last) is not int or not prev < last <= size or not isinstance(zh, str) or not zh.strip():
            raise SubtitleError('Invalid word coverage or empty translation')
        ends.add(last)
        prev = last
    if not cuts <= ends:
        raise SubtitleError(f'Missing required word boundaries: {sorted(cuts-ends)}')
    return rows


def batch_prompt(units, i, end, reference):
    batch = units[i:end]
    cuts = {j for j in range(1, len(batch)) if required_cut(batch[j - 1], batch[j])} | {len(batch)}
    prompt = segment_prompt(batch, cuts, ' '.join(u.text for u in units[max(0, i - 24):i]),
                            ' '.join(u.text for u in units[end:end + 24]), reference)
    return prompt, cuts


def translation_ranges(units, cues, reference):
    if not reference:
        yield from batches(units)
        return
    cue_ends = {span(cue)[1] for cue in cues}
    i = 0
    while i < len(units):
        low, high = i, min(i + 180, len(units))
        while low < high:
            mid = (low + high + 1) // 2
            prompt, _ = batch_prompt(units, i, mid, reference)
            if len(prompt) <= 3000:
                low = mid
            else:
                high = mid - 1
        if low == i:
            raise SubtitleError('Reference and context for one source word exceed the translation budget')
        end = low
        if end < len(units):
            for j in range(end, i + (end - i) // 2, -1):
                boundary = units[j - 1].end in cue_ends or required_cut(units[j - 1], units[j])
                # Right context can grow when a batch ends earlier.
                if boundary and len(batch_prompt(units, i, j, reference)[0]) <= 3000:
                    end = j
                    break
        yield i, end
        i = end


def translated_units(cues, translator, duration_ms=None, *, reference=None, words=None):
    units = asr_units(words) if words is not None else source_units(cues, duration_ms)
    if not units:
        raise SubtitleError('No timed source text to translate')
    ranges = list(translation_ranges(units, cues, reference))
    for number, (i, end) in enumerate(ranges, 1):
        batch = units[i:end]
        prompt, cuts = batch_prompt(units, i, end, reference)
        if translator.name == 'mock':
            rows, start = [], 0
            for j, unit in enumerate(batch, 1):
                if j in cuts or unit.end-batch[start].start >= 3000:
                    rows.append({'last': j, 'zh': '[待翻译] ' + ' '.join(u.text for u in batch[start:j])})
                    start = j
        else:
            try:
                raw = translator.request_json(prompt)
                try:
                    rows = decode_rows(raw, len(batch), cuts)
                except SubtitleError as exc:
                    correction = prompt + '\nCorrect the invalid output: ' + str(exc)
                    rows = decode_rows(translator.request_json(correction), len(batch), cuts)
            except SubtitleError as exc:
                raise SubtitleError(f'Subtitle batch {number}/{len(ranges)}: {exc}') from exc
            except RuntimeError as exc:
                if translator.name != 'pi':
                    raise
                raise SubtitleError(f'Pi subtitle batch {number}/{len(ranges)}: {exc}') from exc
        start = 0
        for row in rows:
            last = row['last']
            zh = '\n'.join(line.strip() for line in row['zh'].splitlines() if line.strip())
            yield Unit(zh, batch[start].start, batch[last-1].end, batch[start].sound)
            start = last


def translated_blocks(cues, translator, duration_ms=None, *, reference=None, words=None):
    pending = None
    for cue in translated_units(cues, translator, duration_ms, reference=reference, words=words):
        # A short response like “是的，很幸福” should not flash for half a second
        # if it fits in the neighbouring spoken subtitle without crossing a pause.
        if (pending and not required_cut(pending, cue)
                and min(pending.end - pending.start, cue.end - cue.start) < 1000
                and cue.end - pending.start <= 4500 and len(pending.text) + len(cue.text) <= 32):
            pending = Unit(pending.text + '\n' + cue.text, pending.start, cue.end, False)
        else:
            if pending:
                yield timing(pending.start, pending.end), pending.text
            pending = cue
    if pending:
        yield timing(pending.start, pending.end), pending.text
