# 命令与处理规则

[安装和启动](README.md) · [常见操作](TUTORIAL.md) · [代码审计与修复记录](docs/audit.md)

## 命令行入口

下表中的脚本均在项目目录执行，前面加 `python`。所有入口都需要指定路径。写入类命令不带 `--dry` 时直接处理可信结果，不会弹出网页确认。

| 命令 | 处理范围 |
|---|---|
| `scrape.py FILE` | 单文件，补标题、艺术家、专辑、年份和封面 |
| `batch_scrape.py ROOT` | 整个目录，补上述五项 |
| `add_cover.py PATH` | 文件或目录，只补封面 |
| `add_cover_lyric.py PATH` | 文件或目录，只补封面和歌词 |
| `fill_lyric.py ROOT` | 整个目录，只补歌词 |
| `fill_all.py ROOT` | 整个目录，补全部六项并输出日志和未完成清单 |
| `retry_failed.py ROOT [清单.json]` | 只处理清单中的未完成项，按六项补缺 |
| `audit.py ROOT` | 只读核对六项覆盖率，报告另存到 `audit_report.txt` |
| `history.py ROOT` | 列出当前目录的操作历史，不写音频 |
| `history.py ROOT --undo ID [ID ...]` | 按编号撤销单条或多条记录，编号来自历史列表 |
| `history.py ROOT --undo-last` | 撤销最近一个未完全撤销的批次，已撤销的歌曲不再处理 |

刮削与核对命令支持 `--dry`。刮削时仍会查询歌曲信息，但不写音频、不取歌词、不下载封面、不生成报告。`audit.py --dry` 只把报告打印到终端。`history.py` 不带撤销选项时只列出记录。

`fill_all.py` 正常结束后在脚本目录生成 `fill_all.log` 和 `fill_all_failed.json`，下次全量运行会更新这两个文件。清单包括根目录和相对路径，记录「部分」「待确认」「失败」。重试默认读取同目录的这份 JSON，校验根目录和所有路径后才开始处理。不兼容旧版非结构化的 `.txt` 日志。

## 匹配与写入

- 检查本地标签，缺标题或艺人时从文件名补足搜索词。`_H`、`_L` 和 `_EM` 质量后缀不会进入默认搜索词。文件名中的版本提示即使在标签里缺失也会参与判断。
- 默认按 QQ 音乐、网易云、咪咕、酷我顺序查找。网页「数据源」设置保存在当前浏览器，不影响命令行。自动匹配按优先级查询；手动匹配并行查询启用的来源，每个来源最多五条，先按可信度和得分排序，同分时按来源顺序排列。没有可核实时长的候选只能人工选择。
- 进程内按来源和关键词缓存最多 512 条搜索结果，5 分钟过期。同一查询在进行时只发一次请求，失败和空结果不缓存。每个文件单独评分。网页「刷新结果」和「重试失败项」绕过已有缓存；「数据源」里的「清空缓存」对连接同一服务的页面生效。
- 排序分是歌名 35、艺人 30、时长 25、专辑及版本 10 的加和，不是匹配正确率。自动处理要求可信且一致的标题、有效时长相差不超过 3 秒、已知艺人一致且版本无冲突。没有专辑标签不阻止命中。只有数字、曲号或占位词的标题需要人工确认。
- 自动处理不会选没有可补字段的候选。手动操作按原值和候选逐字段选择。歌词只从 QQ 音乐或网易云获取，有歌曲 ID 不代表一定有歌词。命令行只缺歌词时，可以从其他同样通过校验的候选继续尝试。
- FLAC 使用 Vorbis 注释和图片块，MP3 使用原生 ID3 帧，Ogg Vorbis 使用 Vorbis 注释及 `metadata_block_picture`。不处理 M4A、AAC、APE、WAV 或 Ogg Opus。
- 封面接受可解码的 JPEG、PNG、WebP，下载上限 16 MiB，像素上限 2500 万。大于 2 MiB 的图片及 WebP 会缩放到不超过 1000 × 1000 并转为 JPEG。压缩后仍超过 2 MiB 则不写入。更换封面时保留封底等其他图片。
- 批量操作跳过隔离目录和链接。移动失败文件时核验当前根目录与文件版本，重名自动加序号，不覆盖已有文件。

## 批量进度与查重

网页预览和重试每组最多同时处理三首，写入逐首进行。断点保存在当前浏览器、当前站点的 IndexedDB 中，包含原目录、文件路径和版本、处理范围、来源顺序、候选元数据与逐首结果。清除站点数据或更换浏览器、主机名、端口后，原断点不可用。浏览器不能保存进度时，页面会提示。

恢复时重新扫描，只处理原任务中版本未变、可读取的文件，不纳入新增歌曲。预览和重试接着查询；写入只恢复勾选，确认后沿用原撤销批次。完成后清除该断点。断点和下方的撤销历史彼此独立。

「完全相同」先按文件大小分组，再分块比较 SHA-256 摘要，包括标签和封面在内。「疑似重复」要求可信的标题、艺人和版本标记一致，组内时长相差不超过 2 秒。每组完全相同的文件只取一个代表参与疑似匹配。这不是音频指纹识别。

## 本地历史

源码版网页和命令行共用项目目录里的 `.music-tag-history.sqlite3`。Windows 单文件版单独使用 `%LOCALAPPDATA%\MusicTag\.music-tag-history.sqlite3`，不会把历史写到临时解压目录。两份数据库不自动迁移或合并。

按当时选定的根目录查看：例如对 `D:\Music\专辑\歌曲.mp3` 单独运行 `scrape.py`，历史归到 `D:\Music\专辑`，而从 `D:\Music` 扫描后批量写入的记录归到 `D:\Music`。

写入前先保存原标签快照。快照保存失败就不改文件，扫描、预览、跳过不记入历史。撤销会检查路径、文件标识、大小和修改时间；同一文件连续修改过时，从新到旧撤销。没有可靠写后版本的中断记录标为「待核对」，不自动恢复。

恢复标签时会在音频同目录生成临时副本，回读验证后再替换原文件，需要一首歌大小的临时空间。恢复的是标签内容，不保证文件字节、ID3 版本或填充完全相同。为避免影响其他路径，硬链接文件不写入也不替换。成功撤销后保留历史条目并释放对应快照，不提供重做。未撤销的快照会占用本地磁盘；删除历史库会丢失这些撤销记录。

## Windows 打包与验收

使用 Windows x64、带 Tcl/Tk 的 64 位 CPython 和独立虚拟环境。本次使用 Python 3.14.7 和 PyInstaller 6.22.3。以下命令在项目根目录执行：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt pyinstaller==6.22.3
.\.venv\Scripts\python.exe build_windows.py
.\.venv\Scripts\python.exe -B tests/check_windows_exe.py dist/MusicTag.exe
```

`product.py` 的 `VERSION` 是网页、命令行、Windows 文件属性和压缩包名的版本来源，使用三段数字。构建脚本按 `WEB_FILES` 嵌入静态资源，在 `dist/` 输出 `MusicTag.exe`、包含程序及源码的版本化 ZIP 和记录两者摘要的 `.sha256` 文件。`build/` 是中间产物。成品使用说明见 [Windows 使用说明](docs/windows.md)。

验收脚本需要本机 FFmpeg 生成静音样本。它把单个 EXE 复制到中文带空格的临时路径，用隔离的数据目录和精简的 PATH 运行，检查端口冲突、网页资源、读写、跨重启撤销及日志。`--diagnose` 只做本地组件检查，不需要 FFmpeg。

网页服务将启动、接口状态、错误数和异常位置写入数据目录中的 `music-tag.log`。单个文件约 1 MiB，另保留最多 3 份轮换日志。不记录请求正文、歌曲路径、搜索词或歌词。

## 开发验证

安装项目依赖后运行：

```sh
python -m unittest discover -s tests -v
node --check app.js
node --check media.js
node --check tasks.js
node --test tests/test_batch.js tests/test_media.js tests/test_tasks.js
```

音频测试用 FFmpeg 生成静音样本，要求 `ffmpeg` 在 PATH 中，否则相关用例会跳过。网络查询及图片响应使用模拟结果。启动工具不需要 Node.js。

完整前端测试使用 Node.js 24、`jsdom` 26 和 `fake-indexeddb` 6。缺少 DOM 或 IndexedDB 时，对应测试会跳过。可以将两个测试包安装在单独目录，将 `NODE_PATH` 指向该目录的 `node_modules`，再运行：

```sh
node --require fake-indexeddb/auto --test tests/test_batch.js tests/test_media.js tests/test_tasks.js
```
