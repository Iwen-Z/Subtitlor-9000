# Subtitlor-9000 Project Map

> 活地图：记录仓库结构、模块职责、数据流和稳定接缝。操作命令和使用说明以 `README.md` 为准；视觉规范以 `DESIGN.md` 为准。

## 项目定位

Subtitlor-9000 是一个本地 MVP：把授权的 YouTube 视频下载到本地，获取或转录原始字幕，翻译成简体中文，并提供本地 Web 工作台用于查看、校对字幕样式和导出烧录字幕视频。

主要入口：

- ✅ CLI：`src/subtitlor9000/cli.py`，安装脚本名是 `subtitlor`。
- ✅ Web 后端：`src/subtitlor9000/web.py`，由 `subtitlor web` 启动 FastAPI。
- ✅ Web 前端源码：`frontend/src/`，Vite + React + Tailwind。
- ✅ 前端构建产物：`src/subtitlor9000/static/`，由 Vite build 写入，供 FastAPI 静态托管。

## 顶层结构

```text
.
├── README.md                  ✅ 用户使用、安装和功能说明
├── DESIGN.md                  ✅ Subtitlor Workbench 的 UI 设计系统和交互约束
├── pyproject.toml             ✅ Python 包、依赖、可选 whisper extra、subtitlor 脚本入口
├── package.json               ✅ 前端 npm 脚本和 React/Vite/Tailwind 依赖
├── up.conf                    ✅ 本地开发同时启动 API 和 Vite dev server
├── src/subtitlor9000/
│   ├── cli.py                 ✅ CLI 管线、配置、下载、转录、翻译、SRT 读写
│   ├── web.py                 ✅ FastAPI API、任务状态、字幕编辑、样式和视频导出
│   └── static/                ✅ 前端构建产物，由 `npm run build` 生成/更新
├── frontend/
│   ├── index.html             🔶 Vite HTML 入口
│   └── src/
│       ├── main.jsx           ✅ 根据路径选择工作台首页或项目页
│       ├── api.js             ✅ fetch 错误响应文本解析小工具
│       ├── styles.css         ✅ Tailwind layers、全局 reset、共享按钮/输入类
│       ├── components/
│       │   └── AppHeader.jsx  ✅ 跨页面顶部栏和全局导出任务弹层
│       └── pages/
│           ├── Workbench.jsx  ✅ 首页：创建任务、轮询任务、项目列表、日志
│           └── ProjectPage.jsx ✅ 项目页：视频预览、字幕校对、样式编辑、导出
└── exports/                   ✅ 本地生成项目目录；被 .gitignore 忽略
```

## 核心数据流

### CLI 处理管线

```text
subtitlor <youtube-url>
  -> load_config / resolve_translator / resolve_model
  -> Pipeline.run()
      -> require yt-dlp + ffmpeg
      -> fetch_info() 写 metadata.json
      -> download_video() 写 source.mp4；select_manual_tracks() 只从非自动字幕中选轨
      -> 有所选语言的人工轨则保存为 original.srt；否则从原声本地转录（法语 Parakeet，其余 Whisper）
      -> 可选的其他语言人工轨写 reference.srt，仅按时间区间提供给翻译器；metadata.json 记录来源
      -> build_translator() 选择 mock / gemini / openai / pi
      -> translate_srt() 写 zh-CN.srt
      -> write_upload_draft() 写 upload-draft.md
```

稳定输出目录契约：

```text
exports/<video-id>/
  source.mp4
  original.srt
  reference.srt           # 可选，仅使用 metadata.json 记录的人工参考轨
  zh-CN.srt
  metadata.json
  upload-draft.md
  subtitle-style.json     # Web 工作台保存样式后出现
  zh-CN.ass               # 生成样式字幕后出现
  zh-CN-styled.mp4        # ffmpeg 支持 libass/subtitles 且导出成功后出现
```

### 翻译后端接缝

`src/subtitlor9000/cli.py` 的 `build_translator()` 选择翻译后端；标题翻译使用 `translate_many()`，字幕生成交由 `src/subtitlor9000/segmentation.py` 按连续文本和词级时间锚点分段。现有实现：

- ✅ `MockTranslator`：本地占位翻译。
- ✅ `GeminiTranslator`：使用 `google-genai` 和 `GEMINI_API_KEY`。
- ✅ `OpenAITranslator`：使用 `openai` 和 `OPENAI_API_KEY`。
- ✅ `PiTranslator`：通过 `pi --mode rpc` 启动本地 Pi RPC 子进程；禁用 tools/context/skills/prompt templates/extensions，并要求返回 JSON。

字幕翻译协议：按句意返回译文及其覆盖的最后一个源词位置；程序检查连续覆盖、强制停顿和声音标记边界，再写入独立的中文时间轴。标题仍使用同长度字符串数组。

### Web 工作台数据流

```text
subtitlor web
  -> src/subtitlor9000/web.py 创建 FastAPI app
  -> / 和 /projects/{video_id} 返回构建后的 static/index.html
  -> /assets/* 和 /exports/* 静态托管前端资源与导出文件
```

任务创建与轮询：

```text
Workbench.jsx POST /api/jobs
  -> web.py create_job() 创建内存 Job 并启动后台线程
  -> run_job() 通过当前 Python 解释器执行 `-m subtitlor9000.cli`
  -> 合并 stdout/stderr 到 Job.logs，并用 infer_stage() 推断阶段
  -> Workbench.jsx 轮询 GET /api/jobs/{job_id}
  -> done 且存在 videoId 时跳转 /projects/{video_id}
```

项目查看和编辑：

```text
ProjectPage.jsx
  -> GET /api/exports/{video_id}/subtitles 读取 original.srt + zh-CN.srt
  -> GET /api/exports/{video_id}/subtitle-style 读取 subtitle-style.json 或默认样式
  -> POST /api/exports/{video_id}/subtitles 保存 zh-CN.srt
  -> POST /api/exports/{video_id}/subtitle-style 保存 subtitle-style.json
  -> POST /api/exports/{video_id}/styled-video 保存字幕/样式，写 zh-CN.ass，并尝试 ffmpeg 烧录 zh-CN-styled.mp4
```

## 前后端路由和文件接缝

### FastAPI API

- ✅ `POST /api/jobs`：提交 URL 和源语言，返回内存 job id。
- ✅ `GET /api/jobs/{job_id}`：返回任务状态、阶段、日志、错误和输出 video id。
- ✅ `GET /api/tasks`：返回所有正在进行的后台任务（新建项目处理、补生成中文字幕、样式视频导出），供全局 header 任务弹层轮询。
- ✅ `GET /api/export-jobs`：兼容性导出任务列表，仅返回正在排队或导出中的样式视频导出任务。
- ✅ `GET /api/exports`：扫描 `exports/` 下的项目目录，返回标题、文件存在性和更新时间。
- ✅ `DELETE /api/exports/{video_id}`：删除整个项目导出目录；若同项目存在活动后台任务则拒绝删除。
- ✅ `GET /api/exports/{video_id}/subtitles`：返回原文和中文文本数组、引用对应数组位置的双语显示区间及视频 URL。
- ✅ `POST /api/exports/{video_id}/subtitles`：分别按各自字幕轨的条目保存编辑，不把双语显示区间写成 SRT 条目。
- ✅ `POST /api/exports/{video_id}/translation-jobs` / `GET /api/exports/{video_id}/translation-jobs/{id}`：为已有 `original.srt` 的项目后台生成缺失的 `zh-CN.srt`。
- ✅ `GET/POST /api/exports/{video_id}/subtitle-style`：读取/保存 `subtitle-style.json`。
- ✅ `POST /api/exports/{video_id}/styled-video`：写 `zh-CN.srt`、`subtitle-style.json`、`zh-CN.ass`，然后用 ffmpeg 输出烧录视频。
- ✅ `POST /api/exports/{video_id}/styled-video-jobs` / `GET /api/exports/{video_id}/styled-video-jobs/{id}` / `GET /api/exports/{video_id}/styled-video-jobs/latest`：后台导出样式视频、轮询单个任务、刷新后接回当前视频最近任务。

### 前端路由

- ✅ `/`：`Workbench` 首页，负责新建任务、日志和项目列表。
- ✅ `/projects/{video_id}`：`ProjectPage` 项目页，负责视频预览、字幕逐条编辑、样式和导出。
- ✅ `AppHeader`：跨首页和项目页复用；左侧提供品牌入口，右侧任务图标轮询并展示全局活动后台任务。

`frontend/src/main.jsx` 仅根据 `window.location.pathname` 做简单分流，没有引入前端路由库。

## 关键实现不变量

- ✅ `exports/` 是本地任务输出和 Web 工作台数据源，不是数据库；目录名等于视频 id。
- ✅ Web 后端的 `safe_project_dir(video_id)` 禁止 `/` 和 `..`，并要求目录存在；所有项目 API 都通过它定位导出目录。
- ✅ SRT 解析入口复用 `cli.py` 的 `parse_srt()`；Web 保存和导出时保留各轨自己的 index 和 timing；双语预览与 ASS 共用按时间交集合成的显示区间。
- ✅ Web 任务状态存在进程内 `jobs` 字典，重启服务会丢失正在运行/历史任务状态；已生成项目仍可从 `exports/` 扫描出来。
- ✅ 前端开发代理在 `vite.config.js`：`/api` 和 `/exports` 指向 `http://127.0.0.1:22360`；Vite 构建输出到 `src/subtitlor9000/static`。
- ✅ `up.conf` 同时启动 API 与前端 dev server：API 命令是 `uv run subtitlor web --no-open`，前端命令是 `npm run dev`。
- ✅ UI 可见样式和交互约束不要写进本地图；以 `DESIGN.md` 为源头。

## 勘察状态

- ✅ 已确认：CLI 管线、FastAPI API、React 工作台/项目页、Vite/Tailwind 配置、README/DESIGN 顶层事实。
- 🔶 略读/未深入：`frontend/index.html`、生成的 `src/subtitlor9000/static/assets/*` 产物内容。
- ⬜ 未勘察：打包发布流程、自动化测试体系、跨平台 ffmpeg/libass 兼容矩阵。
