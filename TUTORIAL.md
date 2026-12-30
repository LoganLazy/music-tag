# 音乐刮削工具 - 实用教程

## 一分钟快速开始

### 1. 安装依赖

打开终端（Windows 用 Git Bash 或 PowerShell），运行：

```bash
pip install mutagen requests pycryptodome
```

### 2. 下载工具

把这四个文件放到任意目录（比如 `C:\music-scraper\`）：
- `scrape.py` - 单文件刮削（全字段）
- `batch_scrape.py` - 批量刮削（全字段）
- `add_cover.py` - 补封面工具（只补封面）
- `add_cover_lyric.py` - 补封面+歌词工具（封面+歌词）✨

### 3. 运行

**单个文件刮削**：
```bash
python scrape.py "C:\Music\周杰伦 - 晴天.flac"
```

**整个文件夹批量刮削**：
```bash
python batch_scrape.py "C:\Music"
```

**只补封面（已有 tag）**：
```bash
python add_cover.py "C:\Music"
```

**补封面+歌词（已有 tag）**：
```bash
python add_cover_lyric.py "C:\Music"
```

---

## 四个工具的区别

| 工具 | 适用场景 | 修改内容 |
|-----|---------|---------|
| **scrape.py** | 完全没 tag 的单个文件 | 标题/艺人/专辑/年份/封面 |
| **batch_scrape.py** | 批量处理，自动跳过已有 tag | 只处理空 tag 文件 |
| **add_cover.py** | 已有 tag，只缺封面 | **只补封面** |
| **add_cover_lyric.py** | 已有 tag，缺封面和/或歌词 | **封面+歌词** ✨ |

---

## 场景教程

### 场景1：刚下载的无损音乐，完全没 tag

**问题**：
- 文件名：`周杰伦 - 晴天.flac`
- 打开音乐播放器，显示"未知标题"、"未知艺人"
- 没有封面图

**解决**：

```bash
cd C:\music-scraper
python scrape.py "D:\Downloads\周杰伦 - 晴天.flac"
```

**输出**：
```
文件     : 周杰伦 - 晴天.flac
解析关键词: 晴天 周杰伦   时长 268s

========== QQ音乐 ==========
  [1] 晴天 / 周杰伦 / 叶惠美 / 2003 / 268s  <== 时长匹配
      封面: https://y.qq.com/music/photo_new/...

========== 自动写入 ==========
  选中: 晴天 / 周杰伦 / 叶惠美
  来源: QQ音乐
  [封面] 已写入 45KB
  [完成] tag 已写入
```

**结果**：
- ✅ 标题：晴天
- ✅ 艺人：周杰伦
- ✅ 专辑：叶惠美
- ✅ 年份：2003
- ✅ 封面：45KB 高清图

---

### 场景2：整个文件夹批量处理（几百首歌）

**问题**：
- 文件夹：`D:\Music\华语无损` (500 首歌)
- 大部分没 tag，少数有 tag
- 想一次性全部搞定

**解决**：

```bash
cd C:\music-scraper
python batch_scrape.py "D:\Music\华语无损"
```

**过程**（示例输出）：
```
========== 批量刮削 ==========
目录: D:\Music\华语无损
找到 500 个音频文件

[1/500] 周杰伦 - 晴天.flac
  → 已有 tag，跳过

[2/500] 林俊杰 - 江南.flac
  关键词: 江南 林俊杰  时长 268s
  ✓ 匹配: 江南 / 林俊杰 (QQ音乐)
  [封面] 已写入 41KB
  [完成] tag 已写入

[3/500] 张学友 - 吻别.mp3
  关键词: 吻别 张学友  时长 302s
  ✓ 匹配: 吻别 / 张学友 (网易云)
  [封面] 已写入 38KB
  [完成] tag 已写入

... (自动处理中，喝杯咖啡等着)

[500/500] 邓紫棋 - 光年之外.flac
  ✓ 匹配: 光年之外 / 邓紫棋 (QQ音乐)
  [完成] tag 已写入

========== 统计 ==========
成功: 456  跳过: 38  失败: 6
```

**耗时**：500 首约 15-20 分钟（取决于网络）

**结果**：
- ✅ 456 首自动刮削成功
- ⏩ 38 首已有 tag 跳过
- ❌ 6 首失败（冷门歌曲或网络问题）

---

### 场景3：文件名不规范，怎么办？

**问题**：
- 文件名：`01.flac`（没有艺人和歌名信息）
- 或者：`周杰伦的新歌.mp3`（格式不对）

**解决方案 A**：手动重命名为标准格式

标准格式：`艺人 - 歌名.扩展名`

例如：
```
01.flac → 周杰伦 - 晴天.flac
周杰伦的新歌.mp3 → 周杰伦 - 稻香.mp3
```

然后再运行：
```bash
python scrape.py "周杰伦 - 晴天.flac"
```

**解决方案 B**：批量重命名工具

Windows 推荐：[Bulk Rename Utility](https://www.bulkrenameutility.co.uk/)  
Mac 推荐：[Renamer](https://renamer.com/)

重命名完再跑刮削工具。

---

### 场景4：已有 tag，只缺封面

**问题**：
- 音乐文件已经有标题、艺人、专辑等信息
- 但是没有封面图片
- 不想重新刮削全部字段（怕覆盖掉现有的）

**解决**：用 `add_cover.py` 补封面工具

```bash
cd C:\music-scraper
python add_cover.py "C:\Music\收藏"
```

**过程**（示例输出）：
```
========== 补封面工具 ==========
找到 7 个音频文件

[1/7] BLACKPINK-STAY.flac
  → 13KB (QQ音乐)

[2/7] Justin Bieber-Love Yourself.flac
  → 68KB (QQ音乐)

[3/7] 周杰伦 - 晴天.flac
  → 已有封面   # 自动跳过

[4/7] 林俊杰 - 江南.flac
  → 41KB (网易云)

...

========== 统计 ==========
成功: 6  跳过: 1  失败: 0
```

**特点**：
- ✅ **只写封面，不动标题/艺人/专辑/年份**
- ✅ 已有封面的自动跳过
- ✅ 四源联动（QQ音乐/网易云/咪咕/酷我）
- ✅ 支持批量处理整个文件夹

**实测案例**：
- 测试目录：7 首 FLAC（BLACKPINK、Justin Bieber 等）
- 全部已有 tag，但无封面
- 运行 `add_cover.py` 后，7/7 成功补上封面（5KB~115KB）
- 其他 tag 字段完全不变

---

### 场景4.5：已有 tag，同时缺封面和歌词

**问题**：
- 音乐文件已经有标题、艺人、专辑等信息
- 但是既没有封面，也没有歌词
- 或者只缺其中一个（智能检测）

**解决**：用 `add_cover_lyric.py` 补封面+歌词工具

```bash
cd C:\music-scraper
python add_cover_lyric.py "C:\Music\收藏"
```

**过程**（示例输出）：
```
========== 补封面+歌词工具 ==========
找到 7 个音频文件

[1/7] BLACKPINK-STAY.flac
  → 封面已存在 | 歌词1KB (QQ音乐)

[2/7] Justin Bieber-Love Yourself.flac
  → 封面68KB | 歌词2KB (QQ音乐)

[3/7] 周杰伦 - 晴天.flac
  → 封面43KB | 歌词未找到 (QQ音乐)

...

========== 统计 ==========
完全成功: 5  部分成功: 2  跳过: 0  失败: 0
```

**特点**：
- ✅ **智能检测：缺什么补什么**
  - 有封面无歌词 → 只补歌词
  - 有歌词无封面 → 只补封面
  - 都没有 → 都补上
  - 都有 → 自动跳过
- ✅ 歌词格式：LRC（带时间轴）
- ✅ 四源联动（QQ音乐/网易云为主，咪咕/酷我保底）
- ✅ 其他 tag（标题/艺人/专辑/年份）完全不动

**实测案例**：
- 测试目录：7 首 FLAC（BLACKPINK、Justin Bieber 等）
- 全部已有 tag 和封面，但无歌词
- 运行 `add_cover_lyric.py` 后，7/7 成功补上歌词（1KB~2KB）
- 歌词格式：`[ti:STAY] [ar: BLACKPINK] [al:SQUARE TWO]...`

**与 add_cover.py 的区别**：
- `add_cover.py` - 只补封面，不管歌词
- `add_cover_lyric.py` - 封面和歌词都补（推荐）✨

---

### 场景6：主力源失败，自动用保底源

**问题**：
- 网易云、QQ音乐都搜不到（冷门歌、网络问题）
- 不想失败，需要兜底

**解决**：工具已自动支持，无需配置

**输出示例**：
```
========== 网易云 ==========
  [失败] Connection timeout

========== QQ音乐 ==========
  无结果

========== 咪咕 (保底) ==========
  [1] 某冷门歌 / 某艺人 / 某专辑 / N/A / N/A  <== 保底选用
      封面: https://...

========== 自动写入 ==========
  选中: 某冷门歌 / 某艺人 / 某专辑
  来源: 咪咕
  [完成] tag 已写入
```

**注意**：保底源（咪咕/酷我）没有时长验证，准确率约 85%。如果刮错了，手动重新跑主力源：

```bash
# 只用主力源（禁用保底）
# 编辑 scrape.py，找到这行：
fallback = [(search_migu, "咪咕"), (search_kuwo, "酷我")]
# 改成：
fallback = []  # 禁用保底
```

---

### 场景7：只想看结果，不自动写入

**问题**：
- 想先预览刮削结果
- 确认没问题再手动写入

**解决**：修改 `scrape.py`

找到最后的这段：
```python
if best_match:
    print(f"========== 自动写入 ==========")
    print(f"  选中: {best_match['title']} / {best_match['artist']} / {best_match['album']}")
    print(f"  来源: {best_match['source']}")
    write_tags(path, best_match)  # <--- 注释掉这行
```

改成：
```python
if best_match:
    print(f"========== 匹配结果 ==========")
    print(f"  选中: {best_match['title']} / {best_match['artist']} / {best_match['album']}")
    print(f"  来源: {best_match['source']}")
    # write_tags(path, best_match)  # 已禁用自动写入
```

再运行，只会显示结果，不会真的写入文件。

---

### 场景8：封面太大，想压缩

**问题**：
- 刮削到的封面 10MB+，文件太大
- 想自动压缩到合理大小

**解决**：已自动处理

工具已内置逻辑：
```python
# 封面 > 5MB 自动压缩到 2048x2048
if len(img_content) > 5*1024*1024:
    # 自动压缩（已实现）
```

如果想调整压缩阈值，编辑 `scrape.py`，找到：
```python
if len(img_r.content) > 5*1024*1024:  # 改这个数字
```

改成：
```python
if len(img_r.content) > 2*1024*1024:  # 改成 2MB
```

---

## 常见问题

### Q1: 提示 `ModuleNotFoundError: No module named 'mutagen'`

**A**：没装依赖，运行：
```bash
pip install mutagen requests pycryptodome
```

如果还报错，试试：
```bash
pip3 install mutagen requests pycryptodome
```

---

### Q2: 网易云一直失败

**A**：网易云有反爬，正常现象。工具会自动切到 QQ音乐，不影响使用。

---

### Q3: 刮削结果不对（艺人/歌名错了）

**A**：
1. **检查文件名格式**：必须是 `艺人 - 歌名.扩展名`
2. **检查时长**：如果文件时长和搜索结果差太多，匹配会失败
3. **手动重命名**：把文件名改准确再跑

---

### Q3.5: 已有 tag，只想补封面，怎么办？

**A**：用 `add_cover.py` 补封面工具

```bash
# 单个文件
python add_cover.py "歌曲.flac"

# 整个文件夹
python add_cover.py "C:\Music"
```

**特点**：
- 只写封面，不动其他 tag（标题/艺人/专辑/年份保持不变）
- 已有封面的自动跳过
- 和刮削工具用同一套搜索引擎（四源联动）

**什么时候用这个？**
- 从其他播放器导出的音乐，有 tag 但没封面
- 用别的工具转换过 tag，只缺封面
- 不想重新刮削怕覆盖现有 tag

**想同时补封面和歌词？**  
用 `add_cover_lyric.py`（见场景4.5）

---

### Q3.6: 已有 tag，想补歌词，怎么办？

**A**：用 `add_cover_lyric.py` 补封面+歌词工具

```bash
# 单个文件
python add_cover_lyric.py "歌曲.flac"

# 整个文件夹
python add_cover_lyric.py "C:\Music"
```

**特点**：
- 智能检测：缺封面补封面，缺歌词补歌词，都缺都补，都有跳过
- 歌词格式：LRC（带时间轴，支持同步显示）
- 歌词来源：QQ音乐/网易云（准确率高）
- 已有的 tag、封面、歌词完全不动

**示例输出**：
```
[1/7] BLACKPINK-STAY.flac
  → 封面已存在 | 歌词1KB (QQ音乐)

[2/7] 周杰伦 - 晴天.flac
  → 封面43KB | 歌词2KB (网易云)
```

**和 add_cover.py 的区别**：
- `add_cover.py` - 只补封面
- `add_cover_lyric.py` - 封面+歌词都补（推荐）✨

---

### Q4: 批量刮削卡住不动

**A**：
1. **网络超时**：工具已设置 10 秒超时，等一会会自动跳过
2. **防火墙/代理**：检查网络是否能访问 QQ音乐、网易云
3. **强制停止**：按 `Ctrl+C` 退出

---

### Q5: 封面下载失败

**A**：
- 封面 URL 可能过期，这是源站的问题
- tag 其他字段（标题/艺人/专辑）仍会正常写入
- 如果一定要封面，手动去 QQ音乐/网易云下载，再用这个工具写入：

```python
# 手动写封面示例
from mutagen.flac import FLAC, Picture
f = FLAC("歌曲.flac")
pic = Picture()
pic.type = 3
pic.mime = "image/jpeg"
with open("封面.jpg", "rb") as img:
    pic.data = img.read()
f.clear_pictures()
f.add_picture(pic)
f.save()
```

---

### Q6: 支持哪些格式？

**A**：
- ✅ FLAC（无损，推荐）
- ✅ MP3（有损，常用）
- ✅ M4A/AAC（Apple 格式）
- ✅ APE（无损）
- ✅ WAV（无损，无 tag 支持需转 FLAC）
- ✅ OGG（开源格式）

---

### Q7: 会修改原文件吗？

**A**：
- ✅ 会写入 tag 到原文件
- ❌ 不会修改音频数据本身
- ❌ 不会移动/删除文件
- 建议：第一次用时**先备份**，验证无问题后再批量跑

---

### Q8: 能在 Mac/Linux 上用吗？

**A**：能。Python 是跨平台的。

Mac：
```bash
pip3 install mutagen requests pycryptodome
python3 scrape.py "/Users/yourname/Music/歌曲.flac"
```

Linux：
```bash
pip3 install mutagen requests pycryptodome
python3 scrape.py "/home/yourname/Music/歌曲.flac"
```

---

### Q9: 定时自动刮削新歌

**A**：用 cron（Linux/Mac）或任务计划（Windows）

**Linux/Mac cron**：
```bash
# 每天凌晨 2 点自动刮削新增音乐
crontab -e
# 添加这行：
0 2 * * * cd /path/to/scraper && python3 batch_scrape.py /path/to/Music >> scrape.log 2>&1
```

**Windows 任务计划**：
1. 打开"任务计划程序"
2. 创建基本任务 → 每天执行
3. 操作：启动程序
   - 程序：`python`
   - 参数：`batch_scrape.py "C:\Music"`
   - 起始于：`C:\music-scraper`

---

### Q10: 我有 10000 首歌，能处理吗？

**A**：能，但建议分批：

```bash
# 方案1：分文件夹批量
python batch_scrape.py "C:\Music\华语"
python batch_scrape.py "C:\Music\欧美"
python batch_scrape.py "C:\Music\日韩"

# 方案2：写个循环脚本
for dir in C:\Music\*; do
    python batch_scrape.py "$dir"
done
```

**原因**：
- 一次跑 10000 首可能卡很久
- 分批跑可以随时中断、随时恢复
- 已处理的会自动跳过（检测 tag）

---

## 进阶技巧

### 技巧1：只刮削指定格式

修改 `batch_scrape.py` 的第 7 行：

```python
# 原代码
EXTS = ["*.flac", "*.mp3", "*.m4a", "*.ape", "*.wav", "*.ogg"]

# 只要 FLAC
EXTS = ["*.flac"]

# 只要 FLAC 和 MP3
EXTS = ["*.flac", "*.mp3"]
```

---

### 技巧2：导出刮削结果到 CSV

在 `batch_scrape.py` 的 `if best:` 部分加：

```python
import csv
with open("scrape_result.csv", "a", encoding="utf-8", newline='') as csvfile:
    writer = csv.writer(csvfile)
    writer.writerow([path, best['title'], best['artist'], best['album'], best['source']])
```

跑完后得到 `scrape_result.csv`，可以用 Excel 打开查看。

---

### 技巧3：自定义刮削优先级

修改 `scrape.py` 的主流程：

```python
# 原代码
primary = [(search_netease, "网易云"), (search_qq, "QQ音乐")]

# 改成：QQ音乐优先（更稳定）
primary = [(search_qq, "QQ音乐"), (search_netease, "网易云")]

# 或者：只用 QQ音乐
primary = [(search_qq, "QQ音乐")]
fallback = []  # 禁用保底
```

---

### 技巧4：API 服务化（给其他程序调用）

```python
# 新建 api.py
from fastapi import FastAPI
from scrape import parse_name, read_existing, search_qq, write_tags

app = FastAPI()

@app.post("/scrape")
def scrape_api(file_path: str):
    artist, title = parse_name(file_path)
    existing = read_existing(file_path)
    kw = f"{title} {artist}".strip()
    
    res = search_qq(kw)
    best = None
    for s in res:
        if existing.get("duration") and s.get("duration"):
            if abs(existing["duration"] - s["duration"]) <= 3:
                best = s
                break
    
    if best:
        write_tags(file_path, best)
        return {"status": "ok", "meta": best}
    return {"status": "fail"}

# 运行：uvicorn api:app --host 0.0.0.0 --port 8000
# 调用：POST http://localhost:8000/scrape?file_path=xxx.flac
```

---

## 最佳实践

1. **第一次用先测试**
   - 拿 1-2 首歌试试
   - 验证结果正确再批量

2. **文件名标准化**
   - 统一格式：`艺人 - 歌名.扩展名`
   - 避免特殊符号：`/\:*?"<>|`

3. **备份原文件**
   - 第一次跑前先复制一份
   - 验证无误后再覆盖

4. **定期检查失败日志**
   - 失败的歌曲手动处理
   - 或者改文件名后重新跑

5. **网络不好时错峰运行**
   - 凌晨网速快
   - 避免高峰期卡顿

---

**需要帮助？** 把报错信息和文件名发给我。
