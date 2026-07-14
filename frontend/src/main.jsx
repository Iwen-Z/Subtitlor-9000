import React, { useEffect, useMemo, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import './styles.css';

const emptyJob = {
  status: 'idle',
  stage: '空闲',
  logs: [],
  error: null,
};

function App() {
  const pathname = window.location.pathname;
  if (pathname.startsWith('/projects/')) {
    return <ProjectPage videoId={decodeURIComponent(pathname.split('/').pop() || '')} />;
  }
  return <Workbench />;
}

function Workbench() {
  const [isCreating, setIsCreating] = useState(false);
  const [url, setUrl] = useState('');
  const [sourceLang, setSourceLang] = useState('en');
  const [jobId, setJobId] = useState(null);
  const [job, setJob] = useState(emptyJob);
  const [projects, setProjects] = useState([]);
  const [isStarting, setIsStarting] = useState(false);

  useEffect(() => {
    loadProjects();
  }, []);

  useEffect(() => {
    if (!jobId) return undefined;
    let cancelled = false;
    let timer = null;

    async function poll() {
      const response = await fetch(`/api/jobs/${jobId}`);
      if (!response.ok || cancelled) return;
      const nextJob = await response.json();
      setJob(nextJob);
      if (nextJob.status === 'done' || nextJob.status === 'error') {
        setIsStarting(false);
        await loadProjects();
        if (nextJob.videoId) {
          window.location.href = `/projects/${encodeURIComponent(nextJob.videoId)}`;
          return;
        }
      } else {
        timer = window.setTimeout(poll, 1000);
      }
    }

    poll();
    return () => {
      cancelled = true;
      if (timer) window.clearTimeout(timer);
    };
  }, [jobId]);

  async function loadProjects() {
    const response = await fetch('/api/exports');
    if (!response.ok) return;
    const data = await response.json();
    setProjects(data.projects || []);
  }

  async function startJob(event) {
    event.preventDefault();
    const trimmedUrl = url.trim();
    if (!trimmedUrl) return;
    setIsStarting(true);
    setJob({ ...emptyJob, status: 'queued', stage: '创建任务中' });
    const response = await fetch('/api/jobs', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url: trimmedUrl, sourceLang: sourceLang.trim() || 'en' }),
    });
    if (!response.ok) {
      setIsStarting(false);
      setJob({ ...emptyJob, status: 'error', stage: '错误', error: await responseMessage(response) });
      return;
    }
    const data = await response.json();
    setJobId(data.id);
  }

  return (
    <div className="min-h-screen bg-workbench-bg text-workbench-text">
      <header className="sticky top-0 z-20 border-b border-black/[.07] bg-white/80 backdrop-blur-xl backdrop-saturate-150">
        <div className="mx-auto flex max-w-[1180px] items-center justify-between gap-4 px-5 py-3">
          <h1 className="text-[22px] font-bold leading-tight tracking-[-.025em]">工作台</h1>
          <button className="btn-primary" type="button" onClick={() => setIsCreating((value) => !value)}>
            新建项目
          </button>
        </div>
      </header>

      <main className="mx-auto grid max-w-[1180px] gap-4 p-5">
        {isCreating && (
          <section className="panel p-[18px]">
            <form className="grid items-end gap-2.5 md:grid-cols-[1fr_120px_auto]" onSubmit={startJob}>
              <Field label="YouTube URL">
                <input className="input" value={url} onChange={(event) => setUrl(event.target.value)} placeholder="https://www.youtube.com/watch?v=..." />
              </Field>
              <Field label="源语言">
                <input className="input" value={sourceLang} onChange={(event) => setSourceLang(event.target.value)} />
              </Field>
              <button className="btn-primary" disabled={isStarting} type="submit">
                开始
              </button>
            </form>
          </section>
        )}

        <section className="grid gap-4 lg:grid-cols-[340px_1fr]">
          <aside className="panel">
            <PanelHead title="状态" />
            <div className="mx-[18px] mb-[18px] rounded-2xl border border-black/[.07] bg-workbench-bg p-3.5">
              <div className="flex items-center gap-2.5 font-bold">
                <span className={statusDotClass(job.status)} />
                <span>{job.stage || job.status}</span>
              </div>
            </div>

            <PanelHead title="项目" action={<button className="btn-secondary" type="button" onClick={loadProjects}>刷新</button>} />
            <div className="grid gap-2.5 px-[18px] pb-[18px]">
              {projects.length === 0 ? (
                <p className="text-sm text-workbench-muted">还没有项目。</p>
              ) : (
                projects.map((project) => (
                  <button
                    className="rounded-2xl border border-black/[.07] bg-workbench-bg p-3 text-left text-workbench-text transition hover:bg-white"
                    key={project.videoId}
                    type="button"
                    onClick={() => { window.location.href = `/projects/${encodeURIComponent(project.videoId)}`; }}
                  >
                    <strong className="block font-bold">{project.title}</strong>
                    <span className="text-sm text-workbench-muted">{project.videoId} · {project.hasTranslation ? '有中文字幕' : '未生成中文字幕'}</span>
                  </button>
                ))
              )}
            </div>
          </aside>

          <section className="panel">
            <PanelHead title="日志" />
            {job.error && <div className="mx-[18px] mb-3 rounded-[14px] border border-workbench-red/20 bg-workbench-red/10 p-3 font-bold text-workbench-red">{job.error}</div>}
            <pre className="mx-[18px] mb-[18px] h-80 overflow-auto rounded-2xl bg-workbench-console p-3.5 text-xs leading-relaxed text-workbench-consoleText">{job.logs?.length ? job.logs.join('\n') : '暂无任务'}</pre>
          </section>
        </section>
      </main>
    </div>
  );
}

function ProjectPage({ videoId }) {
  const [data, setData] = useState(null);
  const [translations, setTranslations] = useState([]);
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);
  const [activeIndex, setActiveIndex] = useState(null);
  const [editingIndex, setEditingIndex] = useState(null);
  const [subtitleStyle, setSubtitleStyle] = useState({
    fontSize: 42,
    textColor: '#FFFFFF',
    outline: 3,
    shadow: 1,
    bottomMargin: 70,
  });
  const [styleDirty, setStyleDirty] = useState(false);
  const [exporting, setExporting] = useState(false);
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
    setSubtitleStyle(payload.style);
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
    setSubtitleStyle((style) => ({ ...style, [key]: value }));
    setStyleDirty(true);
  }

  async function exportStyledVideo() {
    setExporting(true);
    setError(null);
    setExportResult(null);
    const response = await fetch(`/api/exports/${encodeURIComponent(videoId)}/styled-video`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ translations, style: subtitleStyle }),
    });
    setExporting(false);
    if (!response.ok) {
      await loadSubtitleStyle();
      setError(await responseMessage(response));
      return;
    }
    const payload = await response.json();
    setDirty(false);
    setStyleDirty(false);
    setExportResult(payload);
  }

  function syncActiveCue() {
    const video = videoRef.current;
    if (!video || cues.length === 0) return;
    const current = video.currentTime;
    const nextIndex = cues.findIndex((cue) => cue.start <= current && current < cue.end);
    if (nextIndex === -1) return;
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

  return (
    <div className="flex h-screen flex-col overflow-hidden bg-workbench-bg text-workbench-text">
      <header className="shrink-0 border-b border-black/[.07] bg-white/80 backdrop-blur-xl backdrop-saturate-150">
        <div className="mx-auto flex h-12 max-w-[1280px] items-center justify-between gap-4 px-5">
          <a className="font-bold text-workbench-blue no-underline" href="/">← 返回</a>
          <div className="flex items-center gap-2.5">
            <span className={saveStateClass(dirty || styleDirty, saving)}>{saving ? '保存中' : dirty || styleDirty ? '未保存' : '已保存'}</span>
            <button className="btn-primary" disabled={!data || saving || exporting} type="button" onClick={saveSubtitles}>保存</button>
          </div>
        </div>
      </header>

      <main className="mx-auto grid min-h-0 w-full max-w-[1280px] flex-1 gap-4 overflow-hidden p-5 lg:grid-cols-[minmax(320px,42%)_1fr]">
        <aside className="grid min-h-0 content-start gap-4 overflow-auto pr-1">
          <section className="panel p-3.5">
            <div className="mb-3 px-1">
              <h1 className="truncate text-[20px] font-bold leading-tight tracking-[-.02em]">{title}</h1>
              <div className="text-sm text-workbench-muted">{videoId}{data ? ` · ${data.cues.length} 条` : ''}</div>
            </div>
            <video className="block max-h-[52vh] w-full rounded-2xl bg-black" ref={videoRef} controls src={data?.videoUrl || ''} onTimeUpdate={syncActiveCue} />
          </section>
          <section className="panel grid content-start gap-2 p-3.5">
            <h2 className="text-[17px] font-bold tracking-[-.015em]">项目</h2>
            <div className="grid gap-1.5 sm:grid-cols-2 lg:grid-cols-1 xl:grid-cols-2">
              <Metric label="状态" value={saving ? '保存中' : dirty || styleDirty ? '未保存' : '已保存'} />
              <Metric label="文件" value="zh-CN.srt" />
              <Metric label="字幕" value={data ? String(data.cues.length) : '-'} />
              <Metric label="视频" value={exportResult?.styledVideoUrl ? '已导出' : 'source.mp4'} />
            </div>
            {error && <div className="rounded-[14px] border border-workbench-red/20 bg-workbench-red/10 p-3 font-bold text-workbench-red">{error}</div>}
          </section>

          <section className="panel grid content-start gap-2 p-3.5">
            <h2 className="text-[17px] font-bold tracking-[-.015em]">样式</h2>
            <StyleNumber label="字号" value={subtitleStyle.fontSize} min="16" max="96" onChange={(value) => updateStyle('fontSize', value)} />
            <StyleColor label="颜色" value={subtitleStyle.textColor} onChange={(value) => updateStyle('textColor', value)} />
            <StyleNumber label="描边" value={subtitleStyle.outline} min="0" max="12" onChange={(value) => updateStyle('outline', value)} />
            <StyleNumber label="阴影" value={subtitleStyle.shadow} min="0" max="12" onChange={(value) => updateStyle('shadow', value)} />
            <StyleNumber label="底距" value={subtitleStyle.bottomMargin} min="0" max="400" onChange={(value) => updateStyle('bottomMargin', value)} />
            <div className="mt-1 rounded-xl bg-workbench-console px-3 py-2 text-center" style={subtitlePreviewStyle(subtitleStyle)}>
              字幕预览
            </div>
            <button className="btn-primary mt-1" disabled={!data || exporting} type="button" onClick={exportStyledVideo}>
              {exporting ? '导出中' : '导出视频'}
            </button>
            {exportResult?.assUrl && <a className="text-sm font-bold text-workbench-blue no-underline" href={exportResult.assUrl} target="_blank" rel="noreferrer">打开 ASS 字幕</a>}
            {exportResult?.hasStyledVideo && <a className="text-sm font-bold text-workbench-blue no-underline" href={exportResult.styledVideoUrl} target="_blank" rel="noreferrer">打开导出视频</a>}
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
                className={`cursor-pointer rounded-xl border px-2.5 py-2 transition ${index === activeIndex ? 'border-workbench-blue/30 bg-workbench-blue/[.08]' : 'border-black/[.07] bg-white hover:bg-workbench-blue/[.025]'}`}
                key={`${cue.index}-${index}`}
                ref={(node) => { rowRefs.current[index] = node; }}
                onClick={() => seekToCue(index)}
              >
                <div className="flex items-center justify-between gap-3 text-xs leading-snug text-workbench-muted">
                  <span>{cue.timing}</span>
                  <span>#{index + 1}</span>
                </div>
                <div className="mt-1 leading-snug text-[#424245]">{cue.source}</div>
                {editingIndex === index ? (
                  <div className="mt-1.5 grid gap-1.5" onClick={(event) => event.stopPropagation()}>
                    <textarea
                      className="textarea min-h-[64px]"
                      value={translations[index] || ''}
                      onChange={(event) => updateTranslation(index, event.target.value)}
                    />
                    <div className="flex justify-end gap-2">
                      <button className="btn-secondary h-8 px-3 text-sm" type="button" onClick={() => setEditingIndex(null)}>完成</button>
                    </div>
                  </div>
                ) : (
                  <div className="mt-1.5 grid gap-1.5">
                    <div className="rounded-xl bg-workbench-console px-3 py-2 text-center" style={subtitlePreviewStyle(subtitleStyle)}>
                      {translations[index] || '（空）'}
                    </div>
                    <div className="flex justify-end">
                      <button className="btn-secondary h-8 px-3 text-sm" type="button" onClick={(event) => { event.stopPropagation(); setEditingIndex(index); }}>编辑</button>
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

function Field({ label, children }) {
  return <label className="block"><span className="mb-1.5 block text-xs font-semibold text-workbench-muted">{label}</span>{children}</label>;
}

function PanelHead({ title, action }) {
  return <div className="flex items-center justify-between gap-3 px-[18px] pb-2.5 pt-4"><h2 className="text-[17px] font-bold tracking-[-.015em]">{title}</h2>{action}</div>;
}

function Metric({ label, value }) {
  return <div className="rounded-xl border border-black/[.07] bg-workbench-bg px-2.5 py-2"><strong className="mr-2 text-sm">{label}</strong><span className="text-sm text-workbench-muted">{value}</span></div>;
}

function StyleNumber({ label, value, min, max, onChange }) {
  return (
    <label className="grid grid-cols-[54px_1fr_64px] items-center gap-2 text-sm">
      <span className="font-bold">{label}</span>
      <input className="accent-workbench-blue" type="range" min={min} max={max} value={value} onChange={(event) => onChange(Number(event.target.value))} />
      <input className="input h-8 px-2 text-sm" type="number" min={min} max={max} value={value} onChange={(event) => onChange(Number(event.target.value))} />
    </label>
  );
}

function StyleColor({ label, value, onChange }) {
  return (
    <label className="grid grid-cols-[54px_42px_1fr] items-center gap-2 text-sm">
      <span className="font-bold">{label}</span>
      <input className="h-8 w-10 rounded-lg border border-black/10 bg-workbench-input p-1" type="color" value={value} onChange={(event) => onChange(event.target.value)} />
      <input className="input h-8 px-2 text-sm" value={value} onChange={(event) => onChange(event.target.value)} />
    </label>
  );
}

function subtitlePreviewStyle(style) {
  const previewSize = Math.max(14, Math.round(Number(style.fontSize || 42) / 2.6));
  const outline = Number(style.outline || 0);
  const shadow = Number(style.shadow || 0);
  const outlineShadow = outline > 0 ? `0 0 ${Math.max(1, outline)}px rgba(0,0,0,.95)` : '';
  const dropShadow = shadow > 0 ? `${shadow}px ${shadow}px ${shadow + 1}px rgba(0,0,0,.85)` : '';
  return {
    color: style.textColor || '#FFFFFF',
    fontSize: `${previewSize}px`,
    lineHeight: 1.2,
    textShadow: [outlineShadow, dropShadow].filter(Boolean).join(', '),
  };
}

function statusDotClass(status) {
  const color = status === 'error' ? 'bg-workbench-red shadow-[0_0_0_5px_rgba(215,0,21,.12)]' : status === 'done' ? 'bg-workbench-green shadow-[0_0_0_5px_rgba(36,138,61,.12)]' : 'bg-workbench-blue shadow-[0_0_0_5px_rgba(0,113,227,.12)]';
  return `h-[9px] w-[9px] rounded-full ${color}`;
}

function saveStateClass(dirty, saving) {
  const color = saving || dirty ? 'bg-workbench-orange/10 text-workbench-orange' : 'bg-workbench-green/10 text-workbench-green';
  return `inline-flex min-h-8 items-center rounded-full px-3 text-sm font-bold ${color}`;
}

async function responseMessage(response) {
  const text = await response.text();
  try {
    const data = JSON.parse(text);
    return data.detail || text;
  } catch {
    return text;
  }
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

createRoot(document.getElementById('root')).render(<App />);
