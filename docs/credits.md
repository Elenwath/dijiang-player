# 数据来源与致谢

[返回首页](../README.md) · [使用指南](guide.md) · [安装与排错](troubleshooting.md)

**帝江声轨**由 [elenwath](https://github.com/Elenwath) 制作。项目的命名和视觉设计受《明日方舟》与《明日方舟：终末地》启发，是独立制作的非官方播放器。仓库中的晶体、星图和转场均为播放器的渲染素材，未随附曲库或演出录音。

## 演奏段检测

完整版使用 Google 的 [YAMNet 声音事件模型](https://github.com/tensorflow/models/tree/master/research/audioset/yamnet)。安装脚本从官方地址获取预训练权重，使用 h5py 读取，并通过 PyTorch 在本机 CPU 上推理。播放器将模型给出的掌声、音乐和管弦乐等分数与频谱、停顿和持续时间等线索结合，用于估计演奏边界。模型的事件分数无法直接说明某个时间点是否为正式开演或返场。

乐章标记另行读取章节信息和 CUE 文件，必要时根据音频结构估计。手动调整结果保存在本机。

## 标签关联

`app/repertoire.npz` 来自[纽约爱乐乐团公开的演出记录](https://github.com/nyphilarchive/PerformanceHistory)，原始元数据按 [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/) 提供。播放器使用本地统计表，未打包完整节目单。

筛选后保留 14,967 份含作曲者记录的节目单，索引包含至少出现 12 次的 335 个署名。程序比较这些署名在同场作曲者、指挥、独奏者和乐器方面的重叠，辅助判断两个不同标签的关联程度。这份统计反映该乐团的选曲历史，不能代表所有音乐。曲库中已确认的标签搭配、用户设定的标签与音频权重也会影响距离。

## 源石的颜色

`app/stellar.json` 保存了从 [Gunn–Stryker 恒星光谱图集](https://www.stsci.edu/hst/instrumentation/reference-data-for-calibration-and-tools/astronomical-catalogs/gunn-stryker-atlas-list.html) 中 175 条光谱计算得到的连续色表。换算参考 [CIE 1931 2° 标准观察者配色函数](https://www.cie.co.at/datatable/cie-1931-colour-matching-functions-2-degree-observer)。显示时会对暖端的色彩做少量调整。分组颜色只用于辨认曲群，不表示歌曲对应某颗恒星或具体温度。

## 运行组件

- [Python](https://www.python.org/) 和 [PyQt5](https://www.riverbankcomputing.com/software/pyqt/intro) 提供桌面界面与音频输出。
- [FFmpeg 和 ffprobe](https://ffmpeg.org/) 读取媒体信息并解码本地音频。
- [NumPy](https://numpy.org/) 与 [SciPy](https://scipy.org/) 用于频谱、重音、节奏及相似度分析。
- [PyTorch](https://pytorch.org/) 与 [h5py](https://www.h5py.org/) 支持本地声音事件识别。

以上依赖、模型与参考数据的许可信息见各自项目。安装脚本获取 Python 依赖和可选模型，FFmpeg 由使用者自行安装。
