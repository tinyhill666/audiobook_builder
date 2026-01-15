# CLAUDE.md - Audiobook Builder 架构说明

## 核心类

### `AudiobookBuilder`

主类，负责整个构建流程。

**属性：**
- `input_dir` - 输入目录路径
- `audio_files` - 排序后的音频文件列表
- `cover_image` - 封面图片路径
- `book_title` / `book_author` - 元数据
- `can_stream_copy` - 是否可跳过转码

## 处理流程

```
1. scan_directory()
   ├── 查找 mp3/m4a 文件（自然排序）
   ├── 查找封面图片（jpg/png）
   └── [fallback] extract_embedded_cover() 从音频提取

2. analyze_audio_files()  [并行]
   ├── ThreadPoolExecutor 并行调用 ffprobe
   ├── 获取每个文件的 duration 和 codec
   └── 判断 can_stream_copy（全是 AAC 则 True）

3. 生成临时文件
   ├── create_concat_list() → ffmpeg_inputs.txt
   └── generate_metadata_file() → ffmpeg_metadata.txt（含章节）

4. [可选] parallel_transcode()
   ├── 条件：--parallel 且需要转码
   ├── ProcessPoolExecutor 并行转码 MP3 → 临时 AAC
   └── 更新 files_to_concat 为临时文件

5. FFmpeg 合并
   ├── -f concat 合并音频
   ├── -map_metadata 添加元数据
   ├── 添加封面（如有）
   └── -c:a copy 或 -c:a aac 编码

6. 清理临时文件
```

## 关键函数

| 函数 | 作用 |
|------|------|
| `get_file_info()` | ffprobe 获取时长和编码格式 |
| `extract_embedded_cover()` | ffmpeg 提取内嵌封面 |
| `parallel_transcode()` | 多进程并行转 AAC |
| `generate_metadata_file()` | 生成 FFMETADATA1 章节文件 |

## 并行策略

| 阶段 | 方式 | 原因 |
|------|------|------|
| 分析 | `ThreadPoolExecutor` | I/O 密集（ffprobe） |
| 转码 | `ProcessPoolExecutor` | CPU 密集（ffmpeg 编码） |
| 合并 | 单进程 | FFmpeg 内部已优化 |

## 编码决策

```python
if all_files_are_aac:
    use "-c:a copy"      # 无转码，极快
else:
    use "-c:a aac -b:a 128k"  # 转码
```

## 章节格式

```ini
;FFMETADATA1
title=书名
artist=作者

[CHAPTER]
TIMEBASE=1/1000
START=0
END=180000
title=第一章

[CHAPTER]
...
```
