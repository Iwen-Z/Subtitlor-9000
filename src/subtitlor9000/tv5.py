"""Export unencrypted TV5MONDE+ DASH WebVTT tracks, never audio/video."""
from __future__ import annotations

import argparse
import concurrent.futures
import http.client
import json
import re
import struct
import sys
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from defusedxml import ElementTree as ET
from defusedxml.common import DefusedXmlException

NS = {"d": "urn:mpeg:dash:schema:mpd:2011"}
LANGUAGES = {"fr": "Français", "en": "English", "de": "Deutsch", "es": "Español", "ar": "العربية", "ro": "Română"}
ASSET_PATH = re.compile(r"^/tv5monde/tv5mondeplus/assets/([A-Za-z0-9_-]+)/materials/[A-Za-z0-9_-]+/")
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
MAX_SEGMENTS = 10000
Cue = tuple[int, int, str]
Box = tuple[bytes, int, int, int]


class TV5Error(RuntimeError):
    pass


def validate_url(url: str) -> str:
    try:
        parts = urlsplit(url)
        valid = (
            parts.scheme == "https"
            and parts.hostname == "vod.tv5mondeplus.com"
            and parts.port in (None, 443)
            and not parts.username
            and not parts.password
            and not parts.query
            and not parts.fragment
            and ASSET_PATH.match(parts.path)
            and not any(part in (".", "..") for part in parts.path.split("/"))
            and not re.search(r"[%\\\s]", parts.path)
        )
    except ValueError:
        valid = False
    if not valid:
        raise TV5Error("请提供 vod.tv5mondeplus.com 上不含授权参数的 HTTPS .mpd 链接；不支持影片页面地址。")
    return url


def fetch_resource(url: str) -> bytes:
    validate_url(url)
    for attempt in range(3):
        # Connect to one fixed HTTPS host; do not follow redirects to arbitrary hosts.
        connection = http.client.HTTPSConnection("vod.tv5mondeplus.com", timeout=20)
        try:
            connection.request("GET", urlsplit(url).path, headers={"User-Agent": "Subtitlor-9000/0.1"})
            response = connection.getresponse()
            if response.status != 200:
                if attempt == 2 or (response.status != 429 and response.status < 500):
                    raise TV5Error(f"TV5 字幕资源请求失败（HTTP {response.status}）；请重新播放影片获取清单。")
            else:
                data = response.read(MAX_RESPONSE_BYTES + 1)
                if len(data) > MAX_RESPONSE_BYTES:
                    raise TV5Error("字幕资源超过大小限制，已停止。")
                return data
        except (http.client.HTTPException, TimeoutError, OSError) as exc:
            if attempt == 2:
                raise TV5Error("TV5 字幕资源连接失败，请检查网络后重试。") from exc
        finally:
            connection.close()
        time.sleep(attempt + 1)
    raise TV5Error("TV5 字幕资源请求失败。")


@dataclass(frozen=True)
class SubtitleTrack:
    language: str
    timescale: int
    initialization: str
    segments: tuple[str, ...]


def parse_manifest(data: bytes, manifest_url: str, languages: list[str]) -> tuple[str, list[SubtitleTrack]]:
    validate_url(manifest_url)
    match = ASSET_PATH.match(urlsplit(manifest_url).path)
    assert match is not None
    asset_id = match.group(1)
    try:
        # MPDs are UTF-8 XML; refuse DTDs/entities before parsing external content.
        xml = data.decode("utf-8-sig")
        if re.search(r"<!\s*(?:DOCTYPE|ENTITY)", xml, re.IGNORECASE):
            raise TV5Error("播放清单包含不允许的 DTD 或实体声明。")
        root = ET.fromstring(xml, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    except (ET.ParseError, DefusedXmlException, UnicodeDecodeError) as exc:
        raise TV5Error("播放清单不是有效的 UTF-8 DASH XML。") from exc
    periods = root.findall("d:Period", NS)
    if root.get("type") != "static" or len(periods) != 1:
        raise TV5Error("目前仅支持单 Period 的点播清单，不支持直播。")
    period = periods[0]
    base = urljoin(manifest_url, root.findtext("d:BaseURL", default="", namespaces=NS))
    base = urljoin(base, period.findtext("d:BaseURL", default="", namespaces=NS))
    tracks = []
    for language in languages:
        candidates = [a for a in period.findall("d:AdaptationSet", NS) if a.get("lang") == language and a.get("contentType") == "text"]
        if len(candidates) != 1:
            raise TV5Error(f"找不到唯一的 {language} 字幕轨道，请选择影片提供的语言。")
        adaptation = candidates[0]
        representations = adaptation.findall("d:Representation", NS)
        if len(representations) != 1:
            raise TV5Error("不支持此字幕轨道的多 Representation 封装。")
        representation = representations[0]
        if adaptation.find("d:ContentProtection", NS) is not None or representation.find("d:ContentProtection", NS) is not None:
            raise TV5Error("字幕轨道有 DRM 保护，无法提取；不会尝试解密。")
        if representation.get("codecs", adaptation.get("codecs")) != "wvtt":
            raise TV5Error("目前仅支持 DASH wvtt 字幕。")
        representation_id = representation.get("id", "")
        if not re.fullmatch(r"textstream_[A-Za-z0-9_=-]+", representation_id):
            raise TV5Error("字幕 Representation ID 不符合预期。")
        track_base = urljoin(base, adaptation.findtext("d:BaseURL", default="", namespaces=NS))
        track_base = urljoin(track_base, representation.findtext("d:BaseURL", default="", namespaces=NS))
        template = representation.find("d:SegmentTemplate", NS)
        if template is None:
            template = adaptation.find("d:SegmentTemplate", NS)
        if template is None:
            raise TV5Error("字幕轨道缺少 SegmentTemplate。")
        try:
            timescale = int(template.get("timescale", "1"))
            offset = int(template.get("presentationTimeOffset", "0"))
            if timescale <= 0 or offset != 0:
                raise ValueError
            timeline = template.find("d:SegmentTimeline", NS)
            if timeline is None:
                raise ValueError
            def resource_url(pattern: str, track_base: str = track_base, representation_id: str = representation_id) -> str:
                path = pattern.replace("$RepresentationID$", representation_id)
                if "$" in path:
                    raise TV5Error("字幕清单包含不支持的模板变量。")
                url = validate_url(urljoin(track_base, path))
                # A text track must not redirect the downloader to another asset or media type.
                filename = urlsplit(url).path.rsplit("/", 1)[-1]
                if not url.startswith(manifest_url.rsplit("/", 1)[0] + "/") or representation_id not in filename or not filename.endswith(".dash"):
                    raise TV5Error("字幕分段路径不符合预期，已停止。")
                return url
            initialization = resource_url(template.attrib["initialization"])
            segments = []
            timestamp = 0
            for segment in timeline:
                timestamp = int(segment.get("t", str(timestamp)))
                duration = int(segment.attrib["d"])
                repeat = int(segment.get("r", "0"))
                if timestamp < 0 or duration <= 0 or repeat < 0 or len(segments) + repeat + 1 > MAX_SEGMENTS:
                    raise ValueError
                for _ in range(repeat + 1):
                    segments.append(resource_url(template.attrib["media"].replace("$Time$", str(timestamp))))
                    timestamp += duration
            if not segments:
                raise ValueError
        except (KeyError, ValueError) as exc:
            raise TV5Error("不支持此字幕时间轴（仅支持有界、无偏移的时间分段）。") from exc
        tracks.append(SubtitleTrack(language, timescale, initialization, tuple(segments)))
    return asset_id, tracks


def iter_boxes(data: bytes, start: int = 0, end: int | None = None) -> Iterator[Box]:
    end = len(data) if end is None else end
    while start < end:
        if start + 8 > end:
            raise TV5Error("字幕 MP4 box 头部不完整。")
        size, kind = struct.unpack_from(">I4s", data, start)
        header = 8
        if size == 1:
            if start + 16 > end:
                raise TV5Error("字幕 MP4 扩展头部不完整。")
            size = struct.unpack_from(">Q", data, start + 8)[0]
            header = 16
        elif size == 0:
            size = end - start
        if size < header or start + size > end:
            raise TV5Error("字幕 MP4 box 长度无效。")
        yield kind, start, start + header, start + size
        start += size


def child_boxes(data: bytes, container: Box, kind: bytes) -> list[Box]:
    return [box for box in iter_boxes(data, container[2], container[3]) if box[0] == kind]


def one_box(data: bytes, container: Box, kind: bytes) -> Box:
    found = child_boxes(data, container, kind)
    if len(found) != 1:
        raise TV5Error(f"字幕分段缺少唯一的 {kind.decode()} box。")
    return found[0]


def parse_fragment(data: bytes, timescale: int) -> list[Cue]:
    """Read per-sample timing; segment boundaries are not subtitle cue boundaries."""
    try:
        return _parse_fragment(data, timescale)
    except (struct.error, UnicodeDecodeError, IndexError) as exc:
        raise TV5Error("字幕分段损坏或编码不受支持。") from exc


def _parse_fragment(data: bytes, timescale: int) -> list[Cue]:
    result = []
    moofs = child_boxes(data, (b"root", 0, 0, len(data)), b"moof")
    if not moofs:
        raise TV5Error("字幕响应中没有 MP4 分段。")
    media_boxes = child_boxes(data, (b"root", 0, 0, len(data)), b"mdat")
    for moof in moofs:
        for traf in child_boxes(data, moof, b"traf"):
            if child_boxes(data, traf, b"senc"):
                raise TV5Error("字幕分段已加密，无法提取。")
            header = one_box(data, traf, b"tfhd")
            p = header[2]
            flags = int.from_bytes(data[p + 1:p + 4], "big")
            cursor = p + 8
            base = moof[1]
            if flags & 1:
                base = struct.unpack_from(">Q", data, cursor)[0]
                cursor += 8
            elif not flags & 0x20000:
                raise TV5Error("不支持隐式 MP4 数据基址。")
            if flags & 2:
                cursor += 4
            default_duration = default_size = None
            if flags & 8:
                default_duration = struct.unpack_from(">I", data, cursor)[0]
                cursor += 4
            if flags & 16:
                default_size = struct.unpack_from(">I", data, cursor)[0]
            decode_box = one_box(data, traf, b"tfdt")
            p = decode_box[2]
            if data[p] not in (0, 1):
                raise TV5Error("不支持此 tfdt 版本。")
            decode_time = struct.unpack_from(">Q" if data[p] else ">I", data, p + 4)[0]
            payload_pos = None
            runs = child_boxes(data, traf, b"trun")
            if not runs:
                raise TV5Error("字幕分段没有 sample run。")
            for run in runs:
                p = run[2]
                version = data[p]
                flags = int.from_bytes(data[p + 1:p + 4], "big")
                count = struct.unpack_from(">I", data, p + 4)[0]
                if count > 100000:
                    raise TV5Error("字幕分段 sample 数量超过限制。")
                cursor = p + 8
                if flags & 1:
                    payload_pos = base + struct.unpack_from(">i", data, cursor)[0]
                    cursor += 4
                if flags & 4:
                    cursor += 4
                if payload_pos is None:
                    raise TV5Error("字幕分段缺少 sample 数据偏移。")
                for _ in range(count):
                    duration, size, composition = default_duration, default_size, 0
                    if flags & 0x100:
                        duration = struct.unpack_from(">I", data, cursor)[0]
                        cursor += 4
                    if flags & 0x200:
                        size = struct.unpack_from(">I", data, cursor)[0]
                        cursor += 4
                    if flags & 0x400:
                        cursor += 4
                    if flags & 0x800:
                        composition = struct.unpack_from(">i" if version == 1 else ">I", data, cursor)[0]
                        cursor += 4
                    if cursor > run[3] or duration is None or size is None or duration <= 0:
                        raise TV5Error("字幕 sample 信息不完整。")
                    if not any(box[2] <= payload_pos and payload_pos + size <= box[3] for box in media_boxes):
                        raise TV5Error("字幕 sample 超出媒体数据范围。")
                    texts = []
                    for kind, _, begin, end in iter_boxes(data, payload_pos, payload_pos + size):
                        if kind == b"vttc":
                            for subkind, _, subbegin, subend in iter_boxes(data, begin, end):
                                if subkind == b"payl":
                                    text = data[subbegin:subend].decode("utf-8").strip()
                                    if text:
                                        texts.append(text)
                    if texts:
                        start = round((decode_time + composition) * 1000 / timescale)
                        end = round((decode_time + composition + duration) * 1000 / timescale)
                        if start < 0 or end <= start:
                            raise TV5Error("字幕 cue 时间无效。")
                        result.append((start, end, "\n".join(texts)))
                    decode_time += duration
                    payload_pos += size
    return result


def merge_cues(cues: list[Cue]) -> list[Cue]:
    merged: list[Cue] = []
    for start, end, text in sorted(set(cues)):
        if merged and merged[-1][2] == text and start == merged[-1][1]:
            merged[-1] = (merged[-1][0], end, text)
        else:
            merged.append((start, end, text))
    return merged


def bilingual_cues(first: list[Cue], second: list[Cue]) -> list[Cue]:
    # Keep independently timed tracks intact rather than pairing cues by index.
    events: dict[int, list[tuple[int, int, str | None]]] = {}
    for track, cues in enumerate((first, second)):
        for index, (start, end, text) in enumerate(cues):
            events.setdefault(start, []).append((track, index, text))
            events.setdefault(end, []).append((track, index, None))
    active: list[dict[int, str]] = [{}, {}]
    result = []
    times = sorted(events)
    for index, start in enumerate(times[:-1]):
        for track, key, text in events[start]:
            if text is None:
                active[track].pop(key, None)
            else:
                active[track][key] = text
        text = "\n".join(text for track in active for _, text in sorted(track.items()))
        if text:
            result.append((start, times[index + 1], text))
    return merge_cues(result)


def timestamp(milliseconds: int, separator: str = ".") -> str:
    seconds, millis = divmod(milliseconds, 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02}:{minutes:02}:{seconds:02}{separator}{millis:03}"


def serialize_cues(cues: list[Cue], extension: str) -> str:
    lines = ["WEBVTT", ""] if extension == "vtt" else []
    separator = "." if extension == "vtt" else ","
    for index, (start, end, text) in enumerate(cues, 1):
        if extension == "srt":
            lines.append(str(index))
        lines.extend([f"{timestamp(start, separator)} --> {timestamp(end, separator)}", text, ""])
    return "\n".join(lines) + "\n"


def export_subtitles(manifest_url: str, export_root: Path, languages: list[str], log: Callable[[str], None] = print) -> Path:
    manifest_url = validate_url(manifest_url.strip())
    if not urlsplit(manifest_url).path.endswith(".mpd"):
        raise TV5Error("请使用 TV5 播放清单 .mpd 链接，而不是影片页面或 sprite.vtt。")
    if len(languages) != 2 or len(set(languages)) != 2 or any(language not in LANGUAGES for language in languages):
        raise TV5Error("请选择两种不同的字幕语言：fr、en、de、es、ar、ro。")
    log("TV5: 正在读取字幕清单（不下载音视频）")
    asset_id, tracks = parse_manifest(fetch_resource(manifest_url), manifest_url, languages)
    project_id = f"tv5-{asset_id}-{'-'.join(languages)}-{time.time_ns()}"
    out_dir = export_root / project_id
    jobs = []
    for track in tracks:
        init = fetch_resource(track.initialization)
        if b"wvtt" not in init or b"tenc" in init:
            raise TV5Error("字幕初始化数据不是未加密的 wvtt，已停止。")
        jobs.extend((track.language, track.timescale, url) for url in track.segments)
    log(f"TV5: 提取字幕 0/{len(jobs)}")

    def download(job: tuple[str, int, str]) -> tuple[str, list[Cue]]:
        language, scale, url = job
        return language, parse_fragment(fetch_resource(url), scale)

    cues: dict[str, list[Cue]] = {language: [] for language in languages}
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        futures = [pool.submit(download, job) for job in jobs]
        try:
            for done, future in enumerate(concurrent.futures.as_completed(futures), 1):
                language, fragment_cues = future.result()
                cues[language].extend(fragment_cues)
                if done % 100 == 0 or done == len(jobs):
                    log(f"TV5: 提取字幕 {done}/{len(jobs)}")
        except BaseException:
            for future in futures:
                future.cancel()
            raise
    for language in languages:
        cues[language] = merge_cues(cues[language])
        if not cues[language]:
            raise TV5Error(f"{language} 字幕轨道没有有效对白，未写入导出文件。")
    outputs = dict(cues)
    pair = "-".join(languages)
    outputs[pair] = bilingual_cues(cues[languages[0]], cues[languages[1]])
    files = {f"subtitles.{language}.{ext}": serialize_cues(track_cues, ext) for language, track_cues in outputs.items() for ext in ("vtt", "srt")}
    metadata = {
        "kind": "tv5", "video_id": project_id, "title": f"TV5MONDE+ · {asset_id}",
        "uploader": "TV5MONDE+", "languages": languages,
        "subtitle_counts": {language: len(track_cues) for language, track_cues in cues.items()},
    }
    # Do not persist playback URLs, cookies, tokens, or misleading original/Chinese files.
    export_root.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(exist_ok=False)
    try:
        for name, content in files.items():
            (out_dir / name).write_text(content, encoding="utf-8")
        (out_dir / "metadata.json").write_text(json.dumps(metadata, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except OSError as exc:
        raise TV5Error(f"写入失败，可能有部分文件保留在 {out_dir}") from exc
    log("TV5: 字幕导出完成（单语及双语 VTT / SRT）")
    return out_dir


def tv5_command(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="subtitlor tv5", description="仅提取 TV5MONDE+ 未加密字幕，不下载音视频、不调用翻译。")
    parser.add_argument("url", help="TV5MONDE+ .mpd 播放清单 URL")
    parser.add_argument("--languages", default="fr,en", help="两种字幕语言，默认 fr,en")
    parser.add_argument("--out-dir", default="exports")
    args = parser.parse_args(argv)
    try:
        result = export_subtitles(args.url, Path(args.out_dir), args.languages.split(","), log=lambda line: print(line, file=sys.stderr, flush=True))
    except (TV5Error, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    print(f"Done: {result}")
    return 0
