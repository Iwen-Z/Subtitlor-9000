import { useEffect, useMemo, useRef, useState } from 'react';
import { responseMessage } from '../api.js';

export function ProjectPage({ videoId }) {
  const [data, setData] = useState(null);
  const [translations, setTranslations] = useState([]);
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const [activeIndex, setActiveIndex] = useState(null);
  const [editingIndex, setEditingIndex] = useState(null);
  const [subtitleStyle, setSubtitleStyle] = useState({
    fontSize: 12,
    textColor: '#FFFFFF',
    outline: 3,
    shadow: 1,
    bottomMargin: 24,
  });
  const [styleDirty, setStyleDirty] = useState(false);
  const [exporting, setExporting] = useState(false);
  const [exportJobId, setExportJobId] = useState(null);
  const [exportProgress, setExportProgress] = useState(null);
  const [exportResult, setExportResult] = useState(null);
  const videoRef = useRef(null);
  const rowRefs = useRef([]);
  const previousActiveIndex = useRef(null);

  useEffect(() => {
    loadSubtitles();
  }, [videoId]);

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
    return (data?.cues || []).map((cue) => ({ ...cue, ...parseTiming(cue.timing) }));
  }, [data]);

  async function loadSubtitles() {
    const response = await fetch(`/api/exports/${encodeURIComponent(videoId)}/subtitles`);
    if (!response.ok) {
      setError(await responseMessage(response));
      return;
    }
    const nextData = await response.json();
    setData(nextData);
    setTranslations(nextData.cues.map((cue) => cue.translation || ''));
    document.title = `${nextData.title} - 字幕校对`;
    await loadSubtitleStyle();
  }

  async function loadSubtitleStyle() {
    const response = await fetch(`/api/exports/${encodeURIComponent(videoId)}/subtitle-style`);
    if (!response.ok) return;
    const payload = await response.json();
    setSubtitleStyle(normalizeSubtitleStyle(payload.style));
    setExportResult(payload.hasAss || payload.hasStyledVideo ? payload : null);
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
      body: JSON.stringify({ translations }),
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

  async function exportStyledVideo() {
    setExporting(true);
    setError(null);
    setExportResult(null);
    setExportProgress({ status: 'queued', stage: '准备导出', progress: 0 });
    const response = await fetch(`/api/exports/${encodeURIComponent(videoId)}/styled-video-jobs`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ translations, style: subtitleStyle }),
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
  const activeTranslatedSubtitle = activeIndex === null ? '' : translations[activeIndex] || '';
  const hasVideoSubtitle = Boolean(activeSourceSubtitle || activeTranslatedSubtitle);

  return (
    <div className="flex h-screen flex-col overflow-hidden bg-workbench-bg text-workbench-text">
      <header className="shrink-0 border-b border-black/[.07] bg-white/80 backdrop-blur-xl backdrop-saturate-150">
        <div className="mx-auto flex h-12 max-w-[1280px] items-center justify-between gap-4 px-5">
          <a className="font-bold text-workbench-text no-underline transition hover:text-black" href="/">← 返回</a>
          <div className="flex items-center gap-2.5">
            <span className={saveStateClass(dirty || styleDirty, saving)}>{saving ? '保存中' : dirty || styleDirty ? '未保存' : '已保存'}</span>
            <button className="btn-secondary" disabled={!data || saving || exporting} type="button" onClick={exportStyledVideo}>{exporting ? '导出中' : '导出视频'}</button>
            <button className="btn-primary" disabled={!data || saving || exporting} type="button" onClick={saveSubtitles}>保存</button>
          </div>
        </div>
      </header>

      <main className="mx-auto grid min-h-0 w-full max-w-[1280px] flex-1 gap-4 overflow-hidden p-5 lg:grid-cols-[minmax(420px,54%)_minmax(320px,1fr)]">
        <aside className="grid min-h-0 content-start gap-4 overflow-auto pr-1">
          <section className="panel p-3.5">
            <div className="mb-3 px-1">
              <div className="group relative flex min-w-0 items-start gap-2">
                <div className="min-w-0">
                  <h1 className="truncate text-[20px] font-bold leading-tight tracking-[-.02em]">{title}</h1>
                  <div className="text-sm text-workbench-muted">{videoId}{data ? ` · ${data.cues.length} 条` : ''}</div>
                </div>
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
            </div>
            <div className="relative overflow-hidden rounded-2xl bg-black">
              <video className="block max-h-[62vh] w-full" ref={videoRef} controls src={data?.videoUrl || ''} onTimeUpdate={syncActiveCue} />
              {hasVideoSubtitle && (
                <div className="pointer-events-none absolute inset-0 z-10 flex items-end justify-center px-4" style={{ paddingBottom: `${Number(subtitleStyle.bottomMargin || 0)}px` }}>
                  <div className="grid max-w-[92%] gap-1 whitespace-pre-wrap text-center font-bold" style={videoSubtitleStyle(subtitleStyle)}>
                    {activeSourceSubtitle && <div className="text-[.72em] opacity-90">{activeSourceSubtitle}</div>}
                    {activeTranslatedSubtitle && <div>{activeTranslatedSubtitle}</div>}
                  </div>
                </div>
              )}
            </div>
          </section>
          {error && <div className="rounded-[14px] border border-workbench-red/20 bg-workbench-red/10 p-3 font-bold text-workbench-red">{error}</div>}

          <section className="panel grid content-start gap-1.5 p-3">
            <h2 className="px-0.5 text-[15px] font-bold tracking-[-.015em]">样式</h2>
            <div className="grid grid-cols-2 gap-1.5">
              <StyleNumber label="字号" value={subtitleStyle.fontSize} min="8" max="24" onChange={(value) => updateStyle('fontSize', value)} />
              <StyleText label="颜色" value={subtitleStyle.textColor} onChange={(value) => updateStyle('textColor', value)} />
              <StyleNumber label="描边" value={subtitleStyle.outline} min="0" max="12" onChange={(value) => updateStyle('outline', value)} />
              <StyleNumber label="阴影" value={subtitleStyle.shadow} min="0" max="12" onChange={(value) => updateStyle('shadow', value)} />
              <StyleNumber label="底距" value={subtitleStyle.bottomMargin} min="0" max="400" onChange={(value) => updateStyle('bottomMargin', value)} />
            </div>
            <div className="mt-0.5 rounded-xl bg-workbench-console px-3 py-1.5 text-center" style={subtitlePreviewStyle(subtitleStyle)}>
              字幕预览
            </div>
            {exportProgress && <ExportProgress job={exportProgress} />}
            {exportResult?.assUrl && <a className="px-0.5 text-xs font-bold text-workbench-text underline decoration-black/25 underline-offset-2 transition hover:decoration-black/60" href={exportResult.assUrl} target="_blank" rel="noreferrer">打开 ASS 字幕</a>}
            {exportResult?.hasStyledVideo && <a className="px-0.5 text-xs font-bold text-workbench-text underline decoration-black/25 underline-offset-2 transition hover:decoration-black/60" href={exportResult.styledVideoUrl} target="_blank" rel="noreferrer">打开导出视频</a>}
          </section>
        </aside>

        <section className="panel flex min-h-0 min-w-0 flex-col">
          <div className="flex shrink-0 items-center justify-between gap-3 border-b border-black/[.07] bg-white/90 px-4 py-3.5 backdrop-blur-lg">
            <div>
              <h2 className="text-[17px] font-bold tracking-[-.015em]">字幕</h2>
              <div className="text-sm text-workbench-muted">时间轴 / 原文 / 中文</div>
            </div>
            <button className="btn-primary" disabled={!data || saving || exporting} type="button" onClick={saveSubtitles}>保存</button>
          </div>
          <div className="grid min-h-0 flex-1 content-start gap-1.5 overflow-auto p-2">
            {cues.map((cue, index) => (
              <article
                className={`cursor-pointer rounded-xl border px-2.5 py-2 transition ${index === activeIndex ? 'border-black/20 bg-black/[.035]' : 'border-black/[.07] bg-white hover:bg-black/[.025]'}`}
                key={`${cue.index}-${index}`}
                ref={(node) => { rowRefs.current[index] = node; }}
                onClick={() => seekToCue(index)}
              >
                <div className="flex items-center justify-between gap-3 text-xs leading-snug text-workbench-muted">
                  <span>{cue.timing}</span>
                  <span>#{index + 1}</span>
                </div>
                <div className="mt-1 leading-snug text-workbench-source">{cue.source}</div>
                {editingIndex === index ? (
                  <div className="mt-1.5 grid gap-1.5" onClick={(event) => event.stopPropagation()}>
                    <textarea
                      className="textarea min-h-[64px]"
                      value={translations[index] || ''}
                      onChange={(event) => updateTranslation(index, event.target.value)}
                    />
                    <div className="flex justify-end gap-2">
                      <button className="btn-secondary py-1" type="button" onClick={() => setEditingIndex(null)}>完成</button>
                    </div>
                  </div>
                ) : (
                  <div className="mt-1.5 grid gap-1.5">
                    <div className="rounded-xl bg-workbench-console px-3 py-2 text-center" style={subtitlePreviewStyle(subtitleStyle)}>
                      {translations[index] || '（空）'}
                    </div>
                    <div className="flex justify-end">
                      <button className="btn-secondary py-1" type="button" onClick={(event) => { event.stopPropagation(); setEditingIndex(index); }}>编辑</button>
                    </div>
                  </div>
                )}
              </article>
            ))}
          </div>
        </section>
      </main>
    </div>
  );
}

function ExportProgress({ job }) {
  const progress = Math.min(1, Math.max(0, Number(job.progress || 0)));
  const value = Math.round(progress * 1000) / 10;
  const valueText = Number.isInteger(value) ? String(value) : value.toFixed(1);
  const isActive = job.status === 'queued' || job.status === 'running';
  const label = job.stage || (isActive ? '导出中' : '导出完成');

  return (
    <div className="grid gap-1 rounded-xl border border-black/[.07] bg-workbench-bg p-2.5" aria-live="polite">
      <div className="flex items-center justify-between gap-3 text-xs font-bold">
        <span>{label}</span>
        <span className="text-workbench-muted">{valueText}%</span>
      </div>
      <div
        className="h-2 overflow-hidden rounded-full bg-black/10"
        role="progressbar"
        aria-label="导出视频进度"
        aria-valuemin="0"
        aria-valuemax="100"
        aria-valuenow={Math.round(progress * 100)}
      >
        <div className="h-full rounded-full bg-workbench-muted transition-all duration-300" style={{ width: `${progress * 100}%` }} />
      </div>
    </div>
  );
}

function ProjectInfoButton({ videoId, data, dirty, styleDirty, saving, exporting, exportResult }) {
  const status = saving ? '保存中' : dirty || styleDirty ? '未保存' : '已保存';
  const video = exporting ? '导出中' : exportResult?.styledVideoUrl ? '已导出' : 'source.mp4';

  return (
    <div className="shrink-0 pt-0.5">
      <button
        aria-label="查看项目信息"
        className="flex h-6 w-6 items-center justify-center rounded-full border border-black/[.07] bg-workbench-bg text-sm font-bold text-workbench-muted transition hover:border-black/20 hover:bg-white hover:text-workbench-text focus:outline-none focus:ring-4 focus:ring-black/[.08]"
        type="button"
      >
        <span aria-hidden="true">i</span>
      </button>
      <div className="pointer-events-none absolute left-0 top-9 z-20 w-64 rounded-2xl border border-black/[.07] bg-white p-3 text-sm opacity-0 shadow-panel transition group-hover:pointer-events-auto group-hover:opacity-100 group-focus-within:pointer-events-auto group-focus-within:opacity-100">
        <div className="mb-2 font-bold text-workbench-text">项目信息</div>
        <div className="grid gap-1.5">
          <ProjectInfoRow label="状态" value={status} />
          <ProjectInfoRow label="文件" value="zh-CN.srt" />
          <ProjectInfoRow label="字幕" value={data ? `${data.cues.length} 条` : '-'} />
          <ProjectInfoRow label="视频" value={video} />
          <ProjectInfoRow label="ID" value={videoId} />
        </div>
      </div>
    </div>
  );
}

function ProjectInfoRow({ label, value }) {
  return (
    <div className="grid grid-cols-[44px_1fr] gap-2 rounded-xl bg-workbench-bg px-2.5 py-1.5">
      <strong className="text-xs text-workbench-text">{label}</strong>
      <span className="min-w-0 truncate text-xs text-workbench-muted">{value}</span>
    </div>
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
    ...style,
    fontSize: Math.min(24, Math.max(8, Number(style.fontSize || 12))),
  };
}

function subtitlePreviewStyle(style) {
  const previewSize = Math.max(8, Math.round(Number(style.fontSize || 12) / 2));
  return {
    ...subtitleTextStyle(style),
    fontSize: `${previewSize}px`,
  };
}

function videoSubtitleStyle(style) {
  return {
    ...subtitleTextStyle(style),
    fontSize: `${Number(style.fontSize || 12)}px`,
  };
}

function subtitleTextStyle(style) {
  const outline = Number(style.outline || 0);
  const shadow = Number(style.shadow || 0);
  const outlineShadow = outline > 0 ? `0 0 ${Math.max(1, outline)}px rgba(0,0,0,.95)` : '';
  const dropShadow = shadow > 0 ? `${shadow}px ${shadow}px ${shadow + 1}px rgba(0,0,0,.85)` : '';
  return {
    color: style.textColor || '#FFFFFF',
    lineHeight: 1.2,
    textShadow: [outlineShadow, dropShadow].filter(Boolean).join(', '),
  };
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
