import { useEffect, useState } from 'react';

export function AppHeader({ backHref, backLabel }) {
  const [tasks, setTasks] = useState([]);
  const [isOpen, setIsOpen] = useState(false);

  useEffect(() => {
    let cancelled = false;
    let timer = null;

    async function loadTasks() {
      try {
        const response = await fetch('/api/tasks');
        if (!response.ok || cancelled) return;
        const payload = await response.json();
        setTasks(payload.tasks || []);
      } catch {
        // Keep the header best-effort; task polling should not break the page.
      }
      if (!cancelled) timer = window.setTimeout(loadTasks, 1500);
    }

    loadTasks();
    return () => {
      cancelled = true;
      if (timer) window.clearTimeout(timer);
    };
  }, []);

  const activeCount = tasks.length;

  return (
    <header className="sticky top-0 z-20 border-b border-black/[.07] bg-white/80 backdrop-blur-xl backdrop-saturate-150 lg:shrink-0">
      <div className="mx-auto flex h-12 max-w-[1920px] items-center justify-between gap-4 px-4 sm:px-5">
        <div className="flex min-w-0 items-center gap-3">
          <a className="shrink-0 text-xl font-bold tracking-[-.02em] text-workbench-text no-underline" href="/">Subtitlor-9000</a>
          {backHref && <a className="text-sm font-bold text-workbench-muted no-underline transition hover:text-workbench-text" href={backHref}>{backLabel || '返回'}</a>}
        </div>

        <div className="relative">
          <button
            aria-expanded={isOpen}
            aria-label="任务列表"
            className="relative inline-flex h-8 w-8 items-center justify-center rounded-md border border-black/[.07] bg-white text-base transition hover:bg-workbench-bg focus:outline-none focus:ring-4 focus:ring-black/[.08]"
            type="button"
            onClick={() => setIsOpen((open) => !open)}
          >
            <span aria-hidden="true">⇩</span>
            {activeCount > 0 && (
              <span className="absolute -right-1 -top-1 min-w-4 rounded-full bg-workbench-text px-1 text-[10px] font-bold leading-4 text-white">
                {activeCount}
              </span>
            )}
          </button>

          {isOpen && (
            <div className="absolute right-0 top-10 z-30 w-80 rounded-2xl border border-black/[.07] bg-white p-3 shadow-panel">
              <div className="mb-2 flex items-center justify-between gap-3">
                <h2 className="text-sm font-bold">任务</h2>
                <button className="appearance-none border-0 bg-transparent p-0 text-xs font-bold text-workbench-muted transition hover:text-workbench-text" type="button" onClick={() => setIsOpen(false)}>关闭</button>
              </div>
              {tasks.length === 0 ? (
                <p className="rounded-xl bg-workbench-bg px-3 py-2 text-sm text-workbench-muted">暂无正在进行的任务。</p>
              ) : (
                <div className="grid max-h-[60vh] gap-2 overflow-auto">
                  {tasks.map((task) => <TaskItem task={task} key={`${task.type}-${task.id}`} />)}
                </div>
              )}
            </div>
          )}
        </div>
      </div>
    </header>
  );
}

function TaskItem({ task }) {
  const progress = task.progress === null || task.progress === undefined ? null : Math.min(1, Math.max(0, Number(task.progress || 0)));
  const value = progress === null ? null : Math.round(progress * 1000) / 10;
  const valueText = value === null ? '' : Number.isInteger(value) ? String(value) : value.toFixed(1);
  const label = task.stage || (task.status === 'queued' ? '排队中' : '进行中');
  const content = (
    <>
      <div className="flex items-center justify-between gap-3 text-[11px] font-bold leading-tight">
        <span className="min-w-0 truncate">{task.title || task.videoId || task.id}</span>
        <span className="shrink-0 text-workbench-muted">{task.typeLabel}</span>
      </div>
      <div className="flex items-center justify-between gap-3 text-[11px] leading-tight text-workbench-muted">
        <span className="min-w-0 truncate">{label}</span>
        {valueText && <span className="shrink-0">{valueText}%</span>}
      </div>
      <div className="h-2 overflow-hidden rounded-full bg-black/10" role="progressbar" aria-label={`${task.typeLabel}进度`} aria-valuemin="0" aria-valuemax="100" aria-valuenow={progress === null ? undefined : Math.round(progress * 100)}>
        <div className="h-full rounded-full bg-workbench-muted transition-all duration-300" style={{ width: `${progress === null ? 18 : progress * 100}%` }} />
      </div>
    </>
  );

  if (task.href) {
    return <a className="grid gap-1 rounded-xl border border-black/[.07] bg-workbench-bg p-2.5 text-workbench-text no-underline transition hover:bg-white" href={task.href}>{content}</a>;
  }
  return <div className="grid gap-1 rounded-xl border border-black/[.07] bg-workbench-bg p-2.5 text-workbench-text">{content}</div>;
}
