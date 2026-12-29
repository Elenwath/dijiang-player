# 帝江声轨

Windows 本地音乐播放器 · 作者 [elenwath](https://github.com/Elenwath)

听一场音乐会，可以从第一个音开始。帝江声轨能识别掌声、校音和可能的返场，标出演奏范围与乐章起点，方便你直接跳到想听的段落。播放时，源石随节奏旋转，在重音处迸开。进入「内化宇宙」，曲库会展开成一幅三维星图。点一首喜欢的歌，调节游走温度，让下一首延续眼下的风格，或带你去听另一类音乐。

[下载 Windows 源码包](https://github.com/Elenwath/dijiang-player/archive/refs/heads/main.zip) · [使用指南](docs/guide.md) · [安装与排错](docs/troubleshooting.md) · [数据与致谢](docs/credits.md)

![深色模式下的内化宇宙，星图与演奏进度同时可见](docs/images/universe.png)

*界面截图使用虚构曲名和演示数据。仓库不包含录音。*

## 第一次使用

适用于 Windows 10 / 11 x64。这里提供源码和启动脚本，首次安装需要联网。准备一个可写的目录，例如 `D:\DijiangPlayer`。

1. 安装 [Python 3.12 的 Windows 64 位版本](https://www.python.org/downloads/release/python-31210/)，保留 Python Launcher。也可用 64 位 Python 3.11。
2. 下载上方的 ZIP，**完整解压**。打开能看到 `setup.cmd` 和 `play.cmd` 的那一层目录。
3. 从 [FFmpeg 下载页](https://ffmpeg.org/download.html#build-windows) 选 Windows 构建。将解压出来的 `ffmpeg.exe`、`ffprobe.exe` 放入播放器根目录下新建的 `bin` 文件夹。两者已在 PATH 中时可跳过这步。
4. 双击 **`setup.cmd`**。安装完成后，把本地音频放进同一目录下的 **`Downloads`**，可以保留专辑子文件夹。
5. 双击 **`play.cmd`**。以后只需运行它。安装完成后可断网使用。

只想先听歌？在播放器文件夹中打开终端，运行 `.\setup.cmd --basic`。基础版保留播放、手动标记、乐章、星图和小窗功能，跳过自动识别演奏范围所需的 PyTorch 和模型。以后再运行 `setup.cmd` 即可补齐。

## 可以试试

![歌单模式中可以直接操作演奏范围和乐章标记](docs/images/library-light.png)

| 想做什么 | 怎么操作 |
| --- | --- |
| 只听音乐会的正式演出 | 选择「演奏段」，用两个黄色标记修正开头和结尾。切到「播放整首」可听完整录音。 |
| 从某个乐章开始 | 点进度条上的白点跳转，拖动白点保存新位置。 |
| 看音乐怎样驱动晶体 | 低频推动波纹，节奏影响碎片自转，重音触发爆发。按 `Ctrl+M` 进入小窗。 |
| 从喜欢的歌出发找下一首 | 按 `Ctrl+G` 进入内化宇宙，右键新曲确认标签，点源石播放。调高温度可增加跨组机会。 |
| 整理曲库 | 按 `Ctrl+N` 新建歌单，`Ctrl+R` 拖动排序，`Ctrl+S` 保存。`F2` 修改当前曲目的显示名。 |

演奏范围和乐章位置是估计值，可以手动校正。标记、歌单、显示名与标签都保存在 `data`，不会改写原音频。更新前请先备份 `data` 和 `Downloads`。

本仓库只包含独立播放器。请自行准备有权使用的本地音频。
