# 安装、排错与迁移

[返回首页](../README.md) · [使用指南](guide.md) · [数据与致谢](credits.md)

## 安装后的目录

先完整解压，再从播放器目录运行脚本。应用需要有权写入自己的目录。可放在 D 盘的普通文件夹，避免放进系统程序目录或直接在 ZIP 预览中运行。

```text
DijiangPlayer/
├── setup.cmd
├── play.cmd
├── requirements.txt
├── app/             程序、晶体和转场素材
├── tools/           安装和启动检查
├── bin/             手动放入 ffmpeg.exe 和 ffprobe.exe
├── .venv/           安装时创建的独立 Python 环境
├── Downloads/       自己的音频和子文件夹
└── data/            个人设置、歌单、标记和缓存
```

如需查看完整提示，在文件资源管理器中进入播放器目录，右键选择「在终端中打开」，在 PowerShell 中运行以下命令。各行按需单独使用。

```powershell
.\setup.cmd
.\setup.cmd --basic
.\play.cmd
```

第一行安装完整版，第二行只安装基础播放环境，第三行启动播放器。安装脚本将依赖放进项目内的 `.venv`，不会替换系统里其他项目的 Python 库。首次安装需要访问 Python 软件包索引。完整版另外访问 [PyTorch CPU 软件包索引](https://download.pytorch.org/whl/cpu) 和 [YAMNet 官方权重](https://storage.googleapis.com/audioset/yamnet.h5)。正常播放和分析都在本地完成。

## 安装问题

### 找不到 Python

打开新的终端，输入 `py -3.12 --version` 或 `py -3.11 --version`。没有可用版本时，安装 [Windows 64 位 Python](https://www.python.org/downloads/release/python-31210/) 并保留启动器。脚本先尝试 `py -3.12`、`py -3.11`，再尝试命令行中的 `python`。若只装了其他版本，可以并排安装 3.12。

如果同时装了多个 Python，或默认版本的 ssl、venv、pyexpat 模块加载失败，可在 PowerShell 中临时指定一个完整的解释器。把下面第一行中的路径换成自己电脑上的实际路径，文件夹名可以带空格。

~~~powershell
$env:DIJIANG_PYTHON = 'D:\Python312\python.exe'
.\setup.cmd
~~~

脚本优先复用当前文件夹里的虚拟环境。如果提示 .venv 不完整或移动过安装目录，请先关闭播放器，把项目里的 .venv 改名为 .venv-old，再运行安装脚本。保留 Downloads 和 data 两个文件夹。

### 找不到 FFmpeg 或 ffprobe

到 [FFmpeg 的 Windows 下载入口](https://ffmpeg.org/download.html#build-windows) 选择预编译版本，解压后找到其中的 `bin` 目录。建议将同一个静态构建里的两个程序放到播放目录的 `bin` 里。使用共享库版本时还需保留同目录的相关 DLL。

```powershell
.\bin\ffmpeg.exe -version
.\bin\ffprobe.exe -version
```

使用 PATH 安装的用户可分别运行 `ffmpeg -version` 和 `ffprobe -version`。确认两个命令都能输出版本信息，再重新运行安装。

### 模型或依赖下载中断

可以重试 `.\setup.cmd`。如果只在 PyTorch 或 YAMNet 这一步失败，运行 `.\setup.cmd --basic`，仍可听歌和手动定位演奏段。基础安装不会卸载已有的完整组件。

也可以从 [Google 官方地址](https://storage.googleapis.com/audioset/yamnet.h5) 单独下载权重，放到 `app\yamnet.h5`，然后再次运行安装。安装器会核对以下 SHA-256 值。文件不匹配时，先将它移到别处再重试。

```text
13c3308955bbfaef262f175ac9c40e47b134573a93984f009220dd7cc12a1744
```

### 安装成功但无法启动

先检查是否完整解压了 `app` 文件夹。`minerals.bin` 和 `passage.bin` 是绘制晶体与播放转场需要的素材。打开终端，运行下面两行以查看检查结果和启动日志。

```powershell
.\.venv\Scripts\python.exe -B -s tools\setup.py --check
.\.venv\Scripts\python.exe -B -s app\desktop.py
```

安装文件夹允许带中文和空格。如果仍出现 Qt 平台插件错误，请核对播放器目录中的 .venv 是否由当前路径下的 `setup.cmd` 创建，并检查安全软件是否隔离了 `qwindows.dll`。

如果软件包提示缺少运行库，可检查 [Microsoft Visual C++ x64 运行库](https://learn.microsoft.com/zh-cn/cpp/windows/latest-supported-vc-redist)。如果移动过整个安装目录，请在新位置重新创建 `.venv`，步骤见下文。

## 曲库、标记与选曲

| 现象 | 解决方法 |
| --- | --- |
| 列表是空的 | 把音频复制到 `play.cmd` 旁边的 `Downloads`，等一次自动扫描。检查扩展名和文件大小。隐藏文件、快捷方式和目录链接会跳过。 |
| 曲目无法播放、时长为零 | 检查 FFmpeg 与 ffprobe，用其他本地播放器确认文件完整，检查 Windows 默认输出设备及播放器音量。 |
| 看不到自动检测按钮 | 基础安装只提供手动演奏段标记。运行完整版安装并重新启动。 |
| 掌声仍在，或第一个音被跳过 | 切换到「播放整首」复听，再拖动黄色标记或点击「微调」试听、保存。 |
| 看不到乐章白点 | 等待后台分析，检查同名 CUE 或内嵌章节。缺少可靠分界的曲目可能不会显示白点。 |
| 星图暂时没有歌曲 | 右键「待分类」区的源石确认标签。先确认几首，再缩放查看，双击空白处可恢复全景。 |
| 总听到相似的歌曲 | 适当调高游走温度。已确认歌曲很少时，先给更多歌曲确认标签。 |
| 切换界面后下一首变了 | 星图使用随机游走，歌单使用循环或随机播放。退出时的选择取决于[游走温度](guide.md#控制下一首)。 |

## 备份和升级

1. 关闭播放器。备份整个 **`Downloads`** 和 **`data`**，保留子文件夹及文件名。只复制音频会漏掉歌单和手工标注。
2. 将新版完整解压到一个新目录。按[安装说明](../README.md#第一次使用)准备 FFmpeg，运行 `setup.cmd`。Python 虚拟环境和旧程序文件无需从旧版复制。
3. 在首次启动新版之前，将备份的两个文件夹复制到新版根目录。用 `play.cmd` 启动，核对歌单、演奏标记和显示名称。确认迁移成功后再处理旧目录。

歌曲标识来自它相对 `Downloads` 的路径。整套搬家时保持相对路径即可。单独在资源管理器中给音频改名或移动子目录，播放器可能把它当成新曲目。只想改界面中的名称，请用 `F2`。

`data` 中的 `playlists.json` 保存歌单，`track-titles.json` 保存显示名，`markers.json` 和 `movements.json` 保存演奏范围与乐章，`cluster-tags.json`、`cluster-colors.json` 保存标签与分组配色。`desktop.json` 保存播放和窗口设置。音频分析缓存可以重新生成。

## 反馈问题

在 [GitHub Issues](https://github.com/Elenwath/dijiang-player/issues) 中提供 Windows 版本、Python 版本、基础版或完整版、复现步骤和具体报错。启动错误也可能记录在 `data\desktop-error.log`。公开粘贴前请移除本机路径、用户名和私人曲名。无需上传整个 `data`、曲库或完整录音。
