# 音乐刮削工具

给本地 **FLAC、MP3 和 Ogg Vorbis** 补标题、艺术家、专辑、年份、封面和歌词。网页先预览再写入；命令行默认只补缺失字段，不确定的结果留给人工选择。

## 在 Windows 上启动

下载整个项目，在项目目录打开 PowerShell。建议使用 Python 3.12 或更高版本。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\start.bat
```

以后双击 `start.bat` 即可。浏览器会打开 <http://127.0.0.1:8000>，关闭命令行窗口即可停止服务。macOS 和 Linux 的安装方法见[使用教程](TUTORIAL.md)。

## 整理一个文件夹

1. **扫描**：选择文件夹，或粘贴目录路径后点「扫描」。文件名推荐使用 `艺术家 - 歌名.flac`。已有标题、艺人标签优先于文件名。
2. **筛选和预览**：选「缺封面」等条件，批量操作就只补这一项；选「全部歌曲」则补所有缺项。点「批量预览」检查匹配结果。时长不明、歌名或艺人冲突、版本不同的候选不会自动勾选。
3. **核对**：点「查看预览」对照原值与候选值。可以修改关键词重新搜索。手动勾选已有字段会要求再次确认。
4. **写入选中**：只补已勾选歌曲的缺失字段。保存后重新读取，没补齐的显示为「部分」。预览、重试和写入期间都可以暂停、继续或停止。
5. **操作历史与撤销**：在原目录查看网页和命令行的写入、移动记录。可以撤销单首或整个批次。文件被外部修改或原路径已被占用时会跳过并显示原因。

写入修改的是原文件。撤销快照存放在项目目录的 `.music-tag-history.sqlite3`，只保存相关标签、图片、歌词和路径，不是音频备份。扫描只读本地文件；搜索会把歌名和艺人等关键词发给音乐平台，封面和歌词分别按需获取。

## 命令行

以下命令在已激活虚拟环境的终端执行。`--dry` 表示只预览，不改音频，不生成处理报告。

```powershell
python batch_scrape.py "D:\Music" --dry
python fill_all.py "D:\Music"
python retry_failed.py "D:\Music" --dry
python audit.py "D:\Music"
python history.py "D:\Music"
```

`audit.py` 检查的是音乐库标签，代码审计见 [docs/audit.md](docs/audit.md)。

- [完整命令、匹配规则和测试](README_FULL.md)
- [使用教程与常见问题](TUTORIAL.md)
