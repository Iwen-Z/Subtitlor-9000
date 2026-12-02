import { useEffect, useMemo, useRef, useState } from 'react';
import { responseMessage } from '../api.js';
import { AppHeader } from '../components/AppHeader.jsx';

const DEFAULT_SUBTITLE_STYLE = {
  version: 2,
  fontSize: 42,
  translationScale: 1,
  bold: true,
  textColor: '#FFFFFF',
  outline: 8,
  shadow: 0,
  bottomMargin: 36,
};

export function ProjectPage({ videoId }) {
  const [data, setData] = useState(null);
  const [sources, setSources] = useState([]);
  const [translations, setTranslations] = useState([]);
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const [activeIndex, setActiveIndex] = useState(null);
  const [editingIndex, setEditingIndex] = useState(null);
  const [subtitleStyle, setSubtitleStyle] = useState(DEFAULT_SUBTITLE_STYLE);
  const [styleDirty, setStyleDirty] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [exportJobId, setExportJobId] = useState(null);
  const [, setExportProgress] = useState(null);
  const [exportResult, setExportResult] = useState(null);
  const [videoScale, setVideoScale] = useState(1);
  const [isStylePopoverOpen, setIsStylePopoverOpen] = useState(false);
  const videoRef = useRef(null);
  const rowRefs = useRef([]);
  const previousActiveIndex = useRef(null);

  useEffect(() => {
    loadSubtitles();
  }, [videoId]);

  useEffect(() => {
    const video = videoRef.current;
    if (!video) return undefined;
    updateVideoScale();
    const resizeObserver = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(updateVideoScale);
    resizeObserver?.observe(video);
    window.addEventListener('resize', updateVideoScale);
    return () => {
      resizeObserver?.disconnect();
      window.removeEventListener('resize', updateVideoScale);
    };
  }, [data?.videoUrl]);

  useEffect(() => {
    function warnBeforeUnload(event) {
      if (!dirty && !styleDirty) return;
      event.preventDefault();
      event.returnValue = '';
    }
    window.addEventListener('beforeunload', warnBeforeUnload);
    return () => window.removeEventListener('beforeunload', warnBeforeUnload);
  }, [dirty, styleDirty]);

  useEffect(() => {
    if (!exportJobId) return undefined;
    let cancelled = false;
    let timer = null;

    async function pollExportJob() {
      let response;
      try {
        response = await fetch(`/api/exports/${encodeURIComponent(videoId)}/styled-video-jobs/${encodeURIComponent(exportJobId)}`);
      } catch {
        if (!cancelled) timer = window.setTimeout(pollExportJob, 1200);
        return;
      }
      if (cancelled) return;
      if (!response.ok) {
        setExporting(false);
        setExportJobId(null);
        setError(await responseMessage(response));
        return;
      }
      const job = await response.json();
      setExportProgress(job);
      if (job.status === 'done') {
        setExporting(false);
        setExportJobId(null);
        setDirty(false);
        setStyleDirty(false);
        setExportResult(job.result);
        return;
      }
      if (job.status === 'error') {
        setExporting(false);
        setExportJobId(null);
        setError(job.error || '导出失败');
        await loadSubtitleStyle();
        return;
      }
      timer = window.setTimeout(pollExportJob, 800);
    }

    pollExportJob();
    return () => {
      cancelled = true;
      if (timer) window.clearTimeout(timer);
    };
  }, [exportJobId, videoId]);

  const cues = useMemo(() => {
    return (data?.cues || []).map((cue) => ({
      ...cue,
      source: cue.sourceIndices.map((i) => sources[i]).filter(Boolean).join('\n'),
      translation: cue.translationIndices.map((i) => translations[i]).filter(Boolean).join('\n'),
      ...parseTiming(cue.timing),
    }));
  }, [data, sources, translations]);

  async function loadSubtitles() {
    const response = await fetch(`/api/exports/${encodeURIComponent(videoId)}/subtitles`);
    if (!response.ok) {
      setError(await responseMessage(response));
      return;
    }
    const nextData = await response.json();
    setData(nextData);
    setSources(nextData.sources);
    setTranslations(nextData.translations);
    document.title = `${nextData.title} - 字幕校对`;
    await loadSubtitleStyle();
    await loadLatestExportJob();
  }

  async function loadSubtitleStyle() {
    const response = await fetch(`/api/exports/${encodeURIComponent(videoId)}/subtitle-style`);
    if (!response.ok) return;
    const payload = await response.json();
    setSubtitleStyle(normalizeSubtitleStyle(payload.style));
    setExportResult(payload.hasAss || payload.hasStyledVideo ? payload : null);
  }

  async function loadLatestExportJob() {
    const response = await fetch(`/api/exports/${encodeURIComponent(videoId)}/styled-video-jobs/latest`);
    if (!response.ok) return;
    const payload = await response.json();
    const job = payload.job;
    if (!job) return;
    setExportProgress(job);
    if (job.status === 'queued' || job.status === 'running') {
      setExporting(true);
      setExportJobId(job.id);
      return;
    }
    if (job.status === 'done') {
      setExporting(false);
      setExportResult(job.result);
    }
  }

  function updateSource(index, value) {
    setSources((items) => items.map((item, itemIndex) => (itemIndex === index ? value : item)));
    setDirty(true);
  }

  function updateTranslation(index, value) {
    setTranslations((items) => items.map((item, itemIndex) => (itemIndex === index ? value : item)));
    setDirty(true);
  }

  async function saveSubtitles() {
    setSaving(true);
    setError(null);
    const subtitleResponse = await fetch(`/api/exports/${encodeURIComponent(videoId)}/subtitles`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ sources, translations }),
    });
    if (!subtitleResponse.ok) {
      setSaving(false);
      setError(await responseMessage(subtitleResponse));
      return false;
    }
    const styleResponse = await fetch(`/api/exports/${encodeURIComponent(videoId)}/subtitle-style`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(subtitleStyle),
    });
    setSaving(false);
    if (!styleResponse.ok) {
      setError(await responseMessage(styleResponse));
      return false;
    }
    setDirty(false);
    setStyleDirty(false);
    return true;
  }

  function updateStyle(key, value) {
    setSubtitleStyle((style) => normalizeSubtitleStyle({ ...style, [key]: value }));
    setStyleDirty(true);
  }

  function updateVideoScale() {
    const video = videoRef.current;
    if (!video) return;
    const box = video.getBoundingClientRect();
    if (!video.videoHeight || !video.videoWidth || !box.height) return;
    const pictureHeight = Math.min(box.height, box.width * video.videoHeight / video.videoWidth);
    setVideoScale(pictureHeight / 1080);
  }

  async function exportStyledVideo() {
    setExporting(true);
    setError(null);
    setExportResult(null);
    setExportProgress({ status: 'queued', stage: '准备导出', progress: 0 });
    const response = await fetch(`/api/exports/${encodeURIComponent(videoId)}/styled-video-jobs`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ sources, translations, style: subtitleStyle }),
    });
    if (!response.ok) {
      setExporting(false);
      setExportProgress(null);
      await loadSubtitleStyle();
      setError(await responseMessage(response));
      return;
    }
    const payload = await response.json();
    setExportJobId(payload.id);
  }

  function syncActiveCue() {
    const video = videoRef.current;
    if (!video || cues.length === 0) return;
    const current = video.currentTime;
    const nextIndex = cues.findIndex((cue) => cue.start <= current && current < cue.end);
    if (nextIndex === -1) {
      setActiveIndex(null);
      previousActiveIndex.current = null;
      return;
    }
    setActiveIndex(nextIndex);
    if (previousActiveIndex.current === nextIndex) return;
    previousActiveIndex.current = nextIndex;
    if (document.activeElement?.tagName === 'TEXTAREA') return;
    rowRefs.current[nextIndex]?.scrollIntoView({ block: 'center', behavior: 'smooth' });
  }

  function seekToCue(index) {
    const video = videoRef.current;
    const cue = cues[index];
    if (!video || !cue) return;
    video.currentTime = cue.start;
    setActiveIndex(index);
    previousActiveIndex.current = index;
  }

  const title = data?.title || '字幕校对';
  const activeCue = activeIndex === null ? null : cues[activeIndex];
  const activeSourceSubtitle = activeCue?.source || '';
  const activeTranslatedSubtitle = activeCue?.translation || '';
  const hasVideoSubtitle = Boolean(activeSourceSubtitle || activeTranslatedSubtitle);

  return (
    <div className="min-h-screen bg-workbench-bg text-workbench-text lg:flex lg:h-screen lg:flex-col lg:overflow-hidden">
      <AppHeader />

      <main className="mx-auto grid w-full max-w-[1920px] items-start gap-4 p-4 sm:p-5 lg:min-h-0 lg:flex-1 lg:grid-cols-[minmax(0,1fr)_360px] lg:overflow-hidden xl:grid-cols-[minmax(0,1fr)_390px] 2xl:grid-cols-[minmax(0,1fr)_420px]">
        <div className="grid min-w-0 gap-4 lg:min-h-0 lg:content-start lg:overflow-auto lg:pr-1">
          <div className="relative overflow-hidden rounded-[18px] bg-black">
            <video className="block max-h-[78vh] w-full" ref={videoRef} controls src={data?.videoUrl || ''} onLoadedMetadata={updateVideoScale} onTimeUpdate={syncActiveCue} />
            {hasVideoSubtitle && (
              <div className="pointer-events-none absolute inset-0 z-10 flex items-end justify-center px-4" style={{ paddingBottom: `${scaledStyleValue(subtitleStyle.bottomMargin, videoScale)}px` }}>
                <div className="max-w-[92%] whitespace-pre-wrap text-center" style={videoSubtitleStyle(subtitleStyle, videoScale)}>
                  {activeSourceSubtitle && <div>{activeSourceSubtitle}</div>}
                  {activeTranslatedSubtitle && (
                    <div style={{
                      ...videoSubtitleStyle(subtitleStyle, videoScale * subtitleStyle.translationScale),
                      marginTop: activeSourceSubtitle && subtitleStyle.translationScale !== 1
                        ? scaledStyleValue(subtitleStyle.fontSize * 0.16, videoScale) : 0,
                    }}>{activeTranslatedSubtitle}</div>
                  )}
                </div>
              </div>
            )}
          </div>

          <section className="panel grid gap-3 p-4">
            <h1 className="min-w-0 text-2xl font-bold leading-tight tracking-[-.02em]">{title}</h1>
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex min-w-0 flex-wrap items-center gap-2">
                <div className="text-sm text-workbench-muted">{videoId}{data ? ` · ${data.translations.length} 条字幕` : ''}</div>
                <span className={saveStateClass(dirty || styleDirty, saving)}>{saving ? '保存中' : dirty || styleDirty ? '未保存' : '已保存'}</span>
                <ProjectInfoButton
                  data={data}
                  dirty={dirty}
                  exporting={exporting}
                  exportResult={exportResult}
                  saving={saving}
                  styleDirty={styleDirty}
                  videoId={videoId}
                />
              </div>
              <div className="flex flex-wrap items-center gap-2.5 sm:justify-end">
                <button className="btn-primary" disabled={!data || saving || exporting} type="button" onClick={saveSubtitles}>保存</button>
                <button className="btn-secondary" disabled={!data || saving || exporting} type="button" onClick={exportStyledVideo}>{exporting ? '导出中' : '导出视频'}</button>
              </div>
            </div>
            {(exportResult?.assUrl || exportResult?.hasStyledVideo) && (
              <div className="flex flex-wrap gap-3">
                {exportResult?.assUrl && <a className="text-xs font-bold text-workbench-text underline decoration-black/25 underline-offset-2 transition hover:decoration-black/60" href={exportResult.assUrl} target="_blank" rel="noreferrer">打开 ASS 字幕</a>}
                {exportResult?.hasStyledVideo && <a className="text-xs font-bold text-workbench-text underline decoration-black/25 underline-offset-2 transition hover:decoration-black/60" href={exportResult.styledVideoUrl} target="_blank" rel="noreferrer">打开导出视频</a>}
              </div>
            )}
          </section>

          {error && <div className="rounded-[14px] border border-workbench-red/20 bg-workbench-red/10 p-3 font-bold text-workbench-red">{error}</div>}

        </div>

        <aside className="panel flex min-h-[360px] min-w-0 flex-col lg:h-full lg:min-h-0">
          <div className="flex shrink-0 items-center justify-between gap-3 border-b border-black/[.07] bg-white/90 px-4 py-3.5 backdrop-blur-lg">
            <div>
              <h2 className="text-xl font-bold tracking-[-.015em]">字幕</h2>
              <div className="text-sm text-workbench-muted">时间轴 / 原文 / 中文</div>
            </div>
            <div className="flex items-center gap-2">
              <span className="rounded-full bg-black/[.04] px-2.5 py-1 text-xs font-bold text-workbench-muted">{translations.length} 条</span>
              <div className="relative">
                <button
                  aria-expanded={isStylePopoverOpen}
                  aria-label="字幕样式设置"
                  className="inline-flex h-7 w-7 items-center justify-center rounded-md border border-black/[.07] bg-white text-sm transition hover:bg-workbench-bg focus:outline-none focus:ring-4 focus:ring-black/[.08]"
                  type="button"
                  onClick={() => setIsStylePopoverOpen((open) => !open)}
                >
                  <span aria-hidden="true">🖌</span>
                </button>
                {isStylePopoverOpen && (
                  <div className="absolute right-0 top-9 z-30 grid w-[320px] gap-2 rounded-2xl border border-black/[.07] bg-white p-3 shadow-panel">
                    <div className="flex items-center justify-between gap-3">
                      <h3 className="font-bold">字幕样式</h3>
                      <button className="text-xs font-bold text-workbench-muted transition hover:text-workbench-text" type="button" onClick={() => setIsStylePopoverOpen(false)}>关闭</button>
                    </div>
                    <div className="grid grid-cols-2 gap-2">
                      <StyleNumber label="字号" value={subtitleStyle.fontSize} min="8" max="96" onChange={(value) => updateStyle('fontSize', value)} />
                      <StyleText label="颜色" value={subtitleStyle.textColor} onChange={(value) => updateStyle('textColor', value)} />
                      <StyleNumber label="描边" value={subtitleStyle.outline} min="0" max="24" onChange={(value) => updateStyle('outline', value)} />
                      <StyleNumber label="阴影" value={subtitleStyle.shadow} min="0" max="24" onChange={(value) => updateStyle('shadow', value)} />
                      <StyleNumber label="底距" value={subtitleStyle.bottomMargin} min="0" max="400" onChange={(value) => updateStyle('bottomMargin', value)} />
                    </div>
                    <div className="rounded-xl bg-workbench-console px-3 py-2 text-center" style={subtitlePreviewStyle(subtitleStyle)}>
                      字幕预览
                    </div>
                  </div>
                )}
              </div>
            </div>
          </div>
          <div className="grid max-h-[70vh] min-h-0 content-start gap-1.5 overflow-auto overscroll-contain p-2 lg:max-h-none lg:flex-1">
            {cues.map((cue, index) => (
              <article
                className={`group/cue relative cursor-pointer rounded-xl border px-2.5 py-2 transition ${index === activeIndex ? 'border-black/30 bg-black/[.07] shadow-[inset_3px_0_0_rgba(0,0,0,.72)]' : 'border-black/[.07] bg-white hover:bg-black/[.025]'}`}
                key={cue.timing}
                ref={(node) => { rowRefs.current[index] = node; }}
                onClick={() => seekToCue(index)}
              >
                <div className="flex items-center justify-between gap-3 text-xs leading-snug text-workbench-muted">
                  <span>{cue.timing}</span>
                  <span className="flex items-center gap-2">
                    <span>#{index + 1}</span>
                    {editingIndex === index ? (
                      <button className="appearance-none border-0 bg-transparent p-0 font-bold text-workbench-muted transition hover:text-workbench-text" type="button" onClick={(event) => { event.stopPropagation(); setEditingIndex(null); }}>完成</button>
                    ) : (
                      <button className="appearance-none border-0 bg-transparent p-0 font-bold text-workbench-muted opacity-60 transition hover:text-workbench-text hover:opacity-100 group-hover/cue:opacity-100" type="button" onClick={(event) => { event.stopPropagation(); setEditingIndex(index); }}>编辑</button>
                    )}
                  </span>
                </div>
                {editingIndex === index ? (
                  <div className="mt-1.5 grid gap-1.5" onClick={(event) => event.stopPropagation()}>
                    {cue.sourceIndices.map((i) => (
                      <label key={i} className="grid gap-1">
                        <span className="text-xs font-bold text-workbench-muted">原文</span>
                        <textarea className="textarea min-h-[64px] text-workbench-source" value={sources[i]} onChange={(event) => updateSource(i, event.target.value)} />
                      </label>
                    ))}
                    {cue.translationIndices.map((i) => (
                      <label key={i} className="grid gap-1">
                        <span className="text-xs font-bold text-workbench-muted">中文</span>
                        <textarea className="textarea min-h-[64px]" value={translations[i]} onChange={(event) => updateTranslation(i, event.target.value)} />
                      </label>
                    ))}
                  </div>
                ) : (
                  <>
                    <div className="mt-1 leading-snug text-workbench-source">{cue.source}</div>
                    <div className="mt-1.5 rounded-xl bg-workbench-bg px-3 py-2 leading-snug text-workbench-text">
                      {cue.translation || '（空）'}
                    </div>
                  </>
                )}
              </article>
            ))}
          </div>
        </aside>
      </main>
    </div>
  );
}


function ProjectInfoButton({ videoId, data, dirty, styleDirty, saving, exporting, exportResult }) {
  const status = saving ? '保存中' : dirty || styleDirty ? '未保存' : '已保存';
  const video = exporting ? '导出中' : exportResult?.styledVideoUrl ? '已导出' : 'source.mp4';

  return (
    <span className="group relative inline-flex align-middle">
      <button
        aria-label="查看项目信息"
        className="inline-flex h-5 w-5 items-center justify-center rounded-full border border-black/[.07] bg-workbench-bg text-xs font-bold text-workbench-muted transition hover:border-black/20 hover:bg-white hover:text-workbench-text focus:outline-none focus:ring-4 focus:ring-black/[.08]"
        type="button"
      >
        <span aria-hidden="true">i</span>
      </button>
      <span className="pointer-events-none absolute left-0 top-7 z-20 w-64 rounded-2xl border border-black/[.07] bg-white p-3 text-sm font-normal leading-normal opacity-0 shadow-panel transition group-hover:pointer-events-auto group-hover:opacity-100 group-focus-within:pointer-events-auto group-focus-within:opacity-100">
        <span className="mb-2 block font-bold text-workbench-text">项目信息</span>
        <span className="grid gap-1.5">
          <ProjectInfoRow label="状态" value={status} />
          <ProjectInfoRow label="文件" value="zh-CN.srt" />
          <ProjectInfoRow label="字幕" value={data ? `${data.translations.length} 条` : '-'} />
          <ProjectInfoRow label="视频" value={video} />
          <ProjectInfoRow label="ID" value={videoId} />
        </span>
      </span>
    </span>
  );
}

function ProjectInfoRow({ label, value }) {
  return (
    <span className="grid grid-cols-[44px_1fr] gap-2 rounded-xl bg-workbench-bg px-2.5 py-1.5">
      <strong className="text-xs text-workbench-text">{label}</strong>
      <span className="min-w-0 truncate text-xs text-workbench-muted">{value}</span>
    </span>
  );
}

function StyleNumber({ label, value, min, max, onChange }) {
  return (
    <label className="grid grid-cols-[36px_1fr] items-center gap-1.5 text-xs">
      <span className="font-bold">{label}</span>
      <input className="input h-7 px-2 text-xs" type="number" min={min} max={max} value={value} onChange={(event) => onChange(Number(event.target.value))} />
    </label>
  );
}

function StyleText({ label, value, onChange }) {
  return (
    <label className="grid grid-cols-[36px_1fr] items-center gap-1.5 text-xs">
      <span className="font-bold">{label}</span>
      <input className="input h-7 px-2 text-xs" value={value} onChange={(event) => onChange(event.target.value)} />
    </label>
  );
}

function normalizeSubtitleStyle(style) {
  return {
    ...DEFAULT_SUBTITLE_STYLE,
    ...style,
    version: 2,
    fontSize: Math.min(96, Math.max(8, Number(style.fontSize || DEFAULT_SUBTITLE_STYLE.fontSize))),
    outline: Math.min(24, Math.max(0, Number(style.outline || 0))),
    shadow: Math.min(24, Math.max(0, Number(style.shadow || 0))),
    bottomMargin: Math.min(400, Math.max(0, Number(style.bottomMargin || DEFAULT_SUBTITLE_STYLE.bottomMargin))),
  };
}

function subtitlePreviewStyle(style) {
  return videoSubtitleStyle(style, 0.5);
}

function videoSubtitleStyle(style, scale = 1) {
  return {
    ...subtitleTextStyle(style, scale),
    fontWeight: style.bold ? 700 : 400,
    fontSize: `${scaledStyleValue(style.fontSize, scale)}px`,
  };
}

function subtitleTextStyle(style, scale = 1) {
  const outline = scaledStyleValue(style.outline, scale);
  const shadow = scaledStyleValue(style.shadow, scale);
  const dropShadow = shadow > 0 ? `${shadow}px ${shadow}px ${shadow + 1}px rgba(0,0,0,.5)` : '';
  return {
    color: style.textColor || '#FFFFFF',
    fontFamily: '"Hiragino Sans GB", "Noto Sans CJK SC", "PingFang SC", sans-serif',
    lineHeight: 1.2,
    paintOrder: 'stroke fill',
    textShadow: dropShadow,
    WebkitTextStroke: outline > 0 ? `${outline}px #000000` : undefined,
  };
}

function scaledStyleValue(value, scale) {
  return Math.max(0, Math.round(Number(value || 0) * scale * 10) / 10);
}

function saveStateClass(dirty, saving) {
  const color = saving || dirty ? 'bg-black/[.08] text-workbench-text' : 'bg-black/[.04] text-workbench-muted';
  return `inline-flex min-h-8 items-center rounded-full px-3 text-sm font-bold ${color}`;
}

function parseTiming(timing) {
  const [rawStart, rawEnd] = String(timing || '').split('-->').map((part) => part.trim());
  return { start: parseTimestamp(rawStart), end: parseTimestamp(rawEnd) };
}

function parseTimestamp(value) {
  const match = String(value || '').match(/^(\d+):(\d{2}):(\d{2})[,.](\d{1,3})/);
  if (!match) return 0;
  const [, hours, minutes, seconds, millis] = match;
  return Number(hours) * 3600 + Number(minutes) * 60 + Number(seconds) + Number(millis.padEnd(3, '0')) / 1000;
}
