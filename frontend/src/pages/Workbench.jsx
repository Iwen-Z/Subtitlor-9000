import { useEffect, useState } from 'react';
import { responseMessage } from '../api.js';
import { AppHeader } from '../components/AppHeader.jsx';

const emptyJob = {
  status: 'idle',
  stage: '空闲',
  logs: [],
  error: null,
};

const sourceLanguageOptions = [
  { value: 'en', label: 'English (en)' },
  { value: 'ja', label: '日本語 (ja)' },
  { value: 'ko', label: '한국어 (ko)' },
  { value: 'zh-Hans', label: '简体中文 (zh-Hans)' },
  { value: 'zh-Hant', label: '繁體中文 (zh-Hant)' },
  { value: 'es', label: 'Español (es)' },
  { value: 'fr', label: 'Français (fr)' },
  { value: 'de', label: 'Deutsch (de)' },
];

const tv5LanguageOptions = sourceLanguageOptions.filter((option) => ['fr', 'en', 'de', 'es'].includes(option.value)).concat([
  { value: 'ar', label: 'العربية (ar)' },
  { value: 'ro', label: 'Română (ro)' },
]);

// This bookmark only reads media resource URLs; it never reads cookies or calls TV5 APIs.
function tv5Bookmarklet() {
  const destination = JSON.stringify(`${window.location.origin}/`);
  const script = `(() => {
    if (!['www.tv5mondeplus.com', 'tv5mondeplus.com'].includes(location.hostname)) {
      alert('请在 TV5MONDE+ 影片播放页使用此书签。'); return;
    }
    const manifest = performance.getEntriesByType('resource').map(r => new URL(r.name)).reverse()
      .find(u => u.protocol === 'https:' && u.hostname === 'vod.tv5mondeplus.com' && u.pathname.endsWith('.mpd'));
    if (!manifest) { alert('尚未找到播放清单，请先播放影片几秒后重试。'); return; }
    manifest.search = ''; manifest.hash = '';
    const target = new URL(${destination});
    target.searchParams.set('new', '1'); target.searchParams.set('tv5', manifest.href);
    window.open(target.href, '_blank', 'noopener,noreferrer');
  })();`;
  return `javascript:${encodeURIComponent(script)}`;
}

export function Workbench() {
  const incomingManifest = new URLSearchParams(window.location.search).get('tv5') || '';
  const [isCreating, setIsCreating] = useState(() => isCreateDialogUrlOpen());
  const [url, setUrl] = useState(incomingManifest);
  const [kind, setKind] = useState(incomingManifest ? 'tv5' : 'youtube');
  const [tv5Languages, setTv5Languages] = useState(['fr', 'en']);
  const [sourceLang, setSourceLang] = useState('en');
  const [jobId, setJobId] = useState(null);
  const [job, setJob] = useState(emptyJob);
  const [projects, setProjects] = useState([]);
  const [isStarting, setIsStarting] = useState(false);
  const [createError, setCreateError] = useState(null);
  const [translationJobs, setTranslationJobs] = useState({});
  const [deleteProject, setDeleteProject] = useState(null);
  const [deleteError, setDeleteError] = useState(null);
  const [isDeleting, setIsDeleting] = useState(false);

  useEffect(() => {
    loadProjects();
  }, []);

  useEffect(() => {
    function syncCreateDialogFromUrl() {
      setIsCreating(isCreateDialogUrlOpen());
    }
    window.addEventListener('popstate', syncCreateDialogFromUrl);
    return () => window.removeEventListener('popstate', syncCreateDialogFromUrl);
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
        if (nextJob.videoId && nextJob.kind !== 'tv5') {
          window.location.pathname = `/projects/${encodeURIComponent(nextJob.videoId)}`;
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

  async function deleteSelectedProject() {
    if (!deleteProject) return;
    setIsDeleting(true);
    setDeleteError(null);
    const response = await fetch(`/api/exports/${encodeURIComponent(deleteProject.videoId)}`, {
      method: 'DELETE',
    });
    setIsDeleting(false);
    if (!response.ok) {
      setDeleteError(await responseMessage(response));
      return;
    }
    setProjects((items) => items.filter((project) => project.videoId !== deleteProject.videoId));
    setDeleteProject(null);
  }

  async function startTranslation(project) {
    setTranslationJobs((jobs) => ({
      ...jobs,
      [project.videoId]: { status: 'queued', stage: '创建翻译任务' },
    }));
    const response = await fetch(`/api/exports/${encodeURIComponent(project.videoId)}/translation-jobs`, {
      method: 'POST',
    });
    if (!response.ok) {
      const message = await responseMessage(response);
      setTranslationJobs((jobs) => ({
        ...jobs,
        [project.videoId]: { status: 'error', stage: message },
      }));
      return;
    }
    const payload = await response.json();
    pollTranslationJob(project.videoId, payload.id);
  }

  async function pollTranslationJob(videoId, translationJobId) {
    const response = await fetch(`/api/exports/${encodeURIComponent(videoId)}/translation-jobs/${encodeURIComponent(translationJobId)}`);
    if (!response.ok) {
      setTranslationJobs((jobs) => ({ ...jobs, [videoId]: { status: 'error', stage: '翻译任务丢失' } }));
      return;
    }
    const job = await response.json();
    setTranslationJobs((jobs) => ({ ...jobs, [videoId]: job }));
    if (job.status === 'done') {
      await loadProjects();
      return;
    }
    if (job.status === 'error') return;
    window.setTimeout(() => pollTranslationJob(videoId, translationJobId), 1200);
  }

  async function startJob(event) {
    event.preventDefault();
    const trimmedUrl = url.trim();
    if (!trimmedUrl) return;
    setIsStarting(true);
    setCreateError(null);
    setJob({ ...emptyJob, status: 'queued', stage: '创建任务中' });
    const response = await fetch('/api/jobs', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ url: trimmedUrl, sourceLang: sourceLang.trim() || 'en', kind, languages: tv5Languages }),
    });
    if (!response.ok) {
      const message = await responseMessage(response);
      setIsStarting(false);
      setCreateError(message);
      setJob({ ...emptyJob, status: 'error', stage: '错误', error: message });
      return;
    }
    const data = await response.json();
    setJobId(data.id);
    closeCreateDialog();
  }

  function openCreateDialog() {
    setCreateError(null);
    setIsCreating(true);
    setCreateDialogUrlOpen(true);
  }

  function closeCreateDialog() {
    setIsCreating(false);
    setCreateDialogUrlOpen(false);
  }

  return (
    <div className="min-h-screen bg-workbench-bg text-workbench-text">
      <AppHeader />

      <main className="mx-auto grid max-w-[1180px] gap-4 p-5">
        <section className="grid gap-4 lg:grid-cols-[340px_1fr]">
          <aside className="panel">
            <PanelHead title="状态" />
            <div className="mx-[18px] mb-[18px] rounded-2xl border border-black/[.07] bg-workbench-bg p-3.5">
              <div className="flex items-center gap-2.5 font-bold">
                <span className={statusDotClass(job.status)} />
                <span>{job.stage || job.status}</span>
              </div>
            </div>

            <PanelHead
              title="项目"
              action={(
                <div className="flex items-center gap-2">
                  <button className="btn-primary" type="button" onClick={openCreateDialog}>新建项目</button>
                  <button className="btn-secondary" type="button" onClick={loadProjects}>刷新</button>
                </div>
              )}
            />
            <div className="grid gap-2.5 px-[18px] pb-[18px]">
              {projects.length === 0 ? (
                <p className="text-sm text-workbench-muted">还没有项目。</p>
              ) : (
                projects.map((project) => {
                  const translationJob = translationJobs[project.videoId];
                  const isTranslating = translationJob?.status === 'queued' || translationJob?.status === 'running';
                  return (
                    <article className="grid gap-2 rounded-2xl border border-black/[.07] bg-workbench-bg p-3 text-workbench-text transition hover:bg-white" key={project.videoId}>
                      <div className="flex items-start justify-between gap-3">
                        {project.kind === 'tv5' ? (
                          <div className="min-w-0">
                            <strong className="block font-bold">{project.title}</strong>
                            <span className="text-sm text-workbench-muted">仅字幕 · 不含视频</span>
                          </div>
                        ) : (
                          <button
                            className="min-w-0 appearance-none border-0 bg-transparent p-0 text-left text-workbench-text"
                            type="button"
                            onClick={() => { window.location.pathname = `/projects/${encodeURIComponent(project.videoId)}`; }}
                          >
                            <strong className="block font-bold">{project.title}</strong>
                            <span className="text-sm text-workbench-muted">{project.videoId} · {project.hasTranslation ? '有中文字幕' : '未生成中文字幕'}</span>
                          </button>
                        )}
                        <button
                          className="shrink-0 appearance-none border-0 bg-transparent p-0 text-xs font-bold text-workbench-muted transition hover:text-workbench-red"
                          type="button"
                          onClick={() => { setDeleteError(null); setDeleteProject(project); }}
                        >
                          删除
                        </button>
                      </div>
                      {project.kind === 'tv5' && (
                        <div className="flex flex-wrap gap-x-3 gap-y-1 text-xs">
                          {(project.subtitleFiles || []).map((file) => (
                            <a className="text-workbench-text underline underline-offset-2" key={file.name} href={file.url} download>{file.name}</a>
                          ))}
                        </div>
                      )}
                      {project.hasOriginal && !project.hasTranslation && (
                        <div className="flex items-center justify-between gap-2">
                          <span className="min-w-0 text-xs text-workbench-muted">{translationJob?.stage || '可从原文字幕生成'}</span>
                          <button className="btn-secondary py-1 text-xs" disabled={isTranslating} type="button" onClick={() => startTranslation(project)}>
                            {isTranslating ? '生成中' : '生成中文字幕'}
                          </button>
                        </div>
                      )}
                    </article>
                  );
                })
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

      {deleteProject && (
        <div className="fixed inset-0 z-40 grid place-items-center bg-black/30 p-4 backdrop-blur-sm">
          <section className="w-full max-w-md rounded-[22px] border border-black/[.07] bg-white p-5 shadow-panel" role="dialog" aria-modal="true" aria-labelledby="delete-project-title">
            <div className="mb-4">
              <h2 className="text-xl font-bold tracking-[-.015em]" id="delete-project-title">删除项目</h2>
              <p className="mt-2 text-sm leading-relaxed text-workbench-muted">
                将删除该项目的本地导出目录，包括视频、字幕、样式文件和导出视频。此操作不可撤销。
              </p>
            </div>
            <div className="grid gap-1.5 rounded-2xl bg-workbench-bg p-3 text-sm">
              <strong className="text-workbench-text">{deleteProject.title}</strong>
              <span className="text-workbench-muted">{deleteProject.videoId}</span>
            </div>
            {deleteError && <div className="mt-3 rounded-[14px] border border-workbench-red/20 bg-workbench-red/10 p-3 font-bold text-workbench-red">{deleteError}</div>}
            <div className="mt-4 flex justify-end gap-2">
              <button className="btn-secondary" disabled={isDeleting} type="button" onClick={() => setDeleteProject(null)}>取消</button>
              <button className="rounded-md bg-workbench-red px-3 py-1.5 text-sm font-medium text-white transition hover:bg-[#B80012] disabled:cursor-not-allowed disabled:opacity-50" disabled={isDeleting} type="button" onClick={deleteSelectedProject}>{isDeleting ? '删除中' : '确认删除'}</button>
            </div>
          </section>
        </div>
      )}

      {isCreating && (
        <div className="fixed inset-0 z-40 grid place-items-center bg-black/30 p-4 backdrop-blur-sm">
          <section className="w-full max-w-xl rounded-[22px] border border-black/[.07] bg-white p-5 shadow-panel" role="dialog" aria-modal="true" aria-labelledby="new-project-title">
            <div className="mb-4 flex items-start justify-between gap-4">
              <div>
                <h2 className="text-xl font-bold tracking-[-.015em]" id="new-project-title">新建项目</h2>
                <p className="mt-1 text-sm text-workbench-muted">{kind === 'tv5' ? '仅提取网站原有字幕，不下载音视频、不调用翻译。' : '输入授权处理的 YouTube 视频地址。'}</p>
              </div>
              <button className="appearance-none border-0 bg-transparent p-0 text-sm font-bold text-workbench-muted transition hover:text-workbench-text" type="button" onClick={closeCreateDialog}>关闭</button>
            </div>
            <form className="grid gap-3" onSubmit={startJob}>
              <Field label="任务类型">
                <select className="input" value={kind} onChange={(event) => { setKind(event.target.value); setUrl(''); setCreateError(null); }}>
                  <option value="youtube">YouTube 视频与中文字幕</option>
                  <option value="tv5">TV5MONDE+ 双语字幕提取</option>
                </select>
              </Field>
              {kind === 'tv5' && (
                <div className="rounded-xl border border-black/[.07] bg-workbench-bg p-3 text-sm leading-relaxed text-workbench-muted">
                  把「<a ref={(node) => { if (node) node.setAttribute('href', tv5Bookmarklet()); }} onClick={(event) => event.preventDefault()} className="font-semibold text-workbench-text underline underline-offset-2" title="拖到书签栏，在 TV5MONDE+ 播放页点击" draggable>提取 TV5 字幕</a>」拖到浏览器书签栏。在 TV5 播放影片后点击该书签，即可带回清单链接。若书签被网站阻止，也可手动粘贴 .mpd 链接；普通影片页链接暂不支持。
                </div>
              )}
              <Field label={kind === 'tv5' ? 'TV5 播放清单 URL（.mpd）' : 'YouTube URL'}>
                <input className="input" autoFocus required value={url} onChange={(event) => setUrl(event.target.value)} placeholder={kind === 'tv5' ? 'https://vod.tv5mondeplus.com/…/.mpd' : 'https://www.youtube.com/watch?v=…'} />
              </Field>
              {kind === 'tv5' ? (
                <div className="grid grid-cols-2 gap-3">
                  {['第一字幕（上方）', '第二字幕（下方）'].map((label, index) => (
                    <Field label={label} key={label}>
                      <select className="input" value={tv5Languages[index]} onChange={(event) => setTv5Languages((previous) => previous.map((language, i) => i === index ? event.target.value : language))}>
                        {tv5LanguageOptions.map((option) => (
                          <option key={option.value} value={option.value} disabled={option.value === tv5Languages[1 - index]}>{option.label}</option>
                        ))}
                      </select>
                    </Field>
                  ))}
                </div>
              ) : (
                <Field label="源语言">
                  <select className="input" value={sourceLang} onChange={(event) => setSourceLang(event.target.value)}>
                    {sourceLanguageOptions.map((option) => (
                      <option key={option.value} value={option.value}>{option.label}</option>
                    ))}
                  </select>
                </Field>
              )}
              {createError && <div className="rounded-[14px] border border-workbench-red/20 bg-workbench-red/10 p-3 font-bold text-workbench-red">{createError}</div>}
              <div className="flex justify-end gap-2">
                <button className="btn-secondary" disabled={isStarting} type="button" onClick={closeCreateDialog}>取消</button>
                <button className="btn-primary" disabled={isStarting} type="submit">{isStarting ? '创建中' : '开始'}</button>
              </div>
            </form>
          </section>
        </div>
      )}
    </div>
  );
}

function isCreateDialogUrlOpen() {
  return new URLSearchParams(window.location.search).get('new') === '1';
}

function setCreateDialogUrlOpen(isOpen) {
  const params = new URLSearchParams(window.location.search);
  if (isOpen) {
    params.set('new', '1');
  } else {
    params.delete('new');
    params.delete('tv5');
  }
  const query = params.toString();
  window.history.pushState(null, '', `${window.location.pathname}${query ? `?${query}` : ''}${window.location.hash}`);
}

function Field({ label, children }) {
  return <label className="block"><span className="mb-1.5 block text-xs font-semibold text-workbench-muted">{label}</span>{children}</label>;
}

function PanelHead({ title, action }) {
  return <div className="flex items-center justify-between gap-3 px-[18px] pb-2.5 pt-4"><h2 className="text-xl font-bold tracking-[-.015em]">{title}</h2>{action}</div>;
}

function statusDotClass(status) {
  const color = status === 'error' ? 'bg-workbench-red shadow-[0_0_0_5px_rgba(215,0,21,.10)]' : 'bg-workbench-muted shadow-[0_0_0_5px_rgba(0,0,0,.06)]';
  return `h-[9px] w-[9px] rounded-full ${color}`;
}
