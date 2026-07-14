import { useEffect, useState } from 'react';
import { responseMessage } from '../api.js';

const emptyJob = {
  status: 'idle',
  stage: '空闲',
  logs: [],
  error: null,
};

export function Workbench() {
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

function Field({ label, children }) {
  return <label className="block"><span className="mb-1.5 block text-xs font-semibold text-workbench-muted">{label}</span>{children}</label>;
}

function PanelHead({ title, action }) {
  return <div className="flex items-center justify-between gap-3 px-[18px] pb-2.5 pt-4"><h2 className="text-[17px] font-bold tracking-[-.015em]">{title}</h2>{action}</div>;
}

function statusDotClass(status) {
  const color = status === 'error' ? 'bg-workbench-red shadow-[0_0_0_5px_rgba(215,0,21,.12)]' : status === 'done' ? 'bg-workbench-green shadow-[0_0_0_5px_rgba(36,138,61,.12)]' : 'bg-workbench-blue shadow-[0_0_0_5px_rgba(0,113,227,.12)]';
  return `h-[9px] w-[9px] rounded-full ${color}`;
}
