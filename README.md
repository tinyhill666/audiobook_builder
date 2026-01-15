# Audiobook Builder

将多个音频文件合并为带章节标记的有声书（M4A 格式）。

## 功能

- 🎵 支持 MP3 和 M4A 输入格式
- 📖 自动生成章节标记（每个文件一个章节）
- 🖼️ 自动添加封面（支持目录图片或从音频提取内嵌封面）
- ⚡ 并行转码加速（多核 CPU 处理 MP3 转 AAC）
- 🎯 智能编码：AAC 输入直接合并（无转码），MP3 输入自动转码

## 依赖

- Python 3.6+
- FFmpeg（需要在 PATH 中）

```bash
# macOS
brew install ffmpeg

# Ubuntu/Debian
sudo apt install ffmpeg
```

## 使用方法

### 交互模式

```bash
python audiobook_builder.py
```

按提示输入：
- 音频文件目录路径
- 书名（默认使用目录名）
- 作者名（可选）
- 是否启用并行转码

### 命令行模式

```bash
# 基本用法
python audiobook_builder.py /path/to/audio/folder

# 指定书名和作者
python audiobook_builder.py /path/to/folder -t "书名" -a "作者"

# 启用并行转码（MP3 大量文件时推荐）
python audiobook_builder.py /path/to/folder --parallel

# 指定并行进程数
python audiobook_builder.py /path/to/folder --parallel -j 4

# 调整音频码率
python audiobook_builder.py /path/to/folder --bitrate 64k
```

### 参数说明

| 参数 | 说明 |
|------|------|
| `directory` | 音频文件目录（可选，不提供则进入交互模式） |
| `-t, --title` | 书名（默认使用目录名） |
| `-a, --author` | 作者名 |
| `-p, --parallel` | 启用并行转码 |
| `-j, --jobs N` | 并行进程数（默认 min(8, CPU核心数)） |
| `-b, --bitrate` | 音频码率（默认 128k） |

## 输入要求

```
audiobook_folder/
├── 01.mp3          # 音频文件（自然排序）
├── 02.mp3
├── 03.mp3
├── ...
└── cover.jpg       # 封面图片（可选，支持 jpg/jpeg/png）
```

## 输出

在当前目录生成 `书名.m4a`，包含：
- 合并后的音频
- 章节标记（每个源文件一个章节）
- 封面图片
- 元数据（书名、作者）

## 性能对比

| 模式 | 适用场景 | 速度 |
|------|---------|------|
| 普通 | AAC 输入 | 极快（stream copy） |
| 普通 | MP3 输入 | 基准 |
| `--parallel` | MP3 输入 | 快 6-8 倍 |

## License

MIT
