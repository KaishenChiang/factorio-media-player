# factorio-media-player

[English](README.md) · **简体中文**

将本地视频和音频转换为可在《异星工厂》电路中播放的蓝图，目标环境为 **Factorio 2.1.25 + Space Age官方DLC**。

生成的电路使用灯阵显示画面，使用可编程扬声器播放音频，并用控制电路驱动播放。项目在本地处理媒体。用户媒体、诊断信息、Factorio游戏数据和拟合缓存都会留在用户电脑中。

## 下载

普通Windows用户可直接下载[Windows程序包](https://github.com/KaishenChiang/factorio-media-player/releases/download/v1.0.0/factorio-media-player-1.0.0-windows.zip)，也可以打开[Release页面](https://github.com/KaishenChiang/factorio-media-player/releases)。解压完整文件夹后运行 `factorio-media-player.exe`。

Windows程序包包含程序运行库、基础数值库、Tk/Tcl和该版本随包提供、附独立第三方声明的FFmpeg。用户无需另行安装Python。

用户需要本机安装 **Factorio 2.1.25及官方Space Age DLC**。转换器会通过常见Steam路径自动寻找Factorio的 `data` 目录。若安装在自定义位置，可在运行设置中选择 `data` 目录。项目不会重新分发Factorio游戏文件或音样。

## 基本使用

1. 启动 `factorio-media-player.exe`。
2. 选择MP4或其他支持的本地媒体文件。
3. 选择输出内容、分辨率、色彩、音频拟合质量和拟合设备。
4. 生成蓝图TXT。默认保存到输入文件所在目录。
5. 将完整TXT导入Factorio，建造并供电，然后使用播放控制。

界面支持中文和英文。输出文件名不会随界面语言变化。

## 可选参数

| 参数 | 选项 | 主要影响 |
| --- | --- | --- |
| 输出内容 | 音视频、仅视频、仅音频 | 决定生成哪些电路部分 |
| 分辨率 | 160×90、128×72、96×54 | 影响灯数量和ROM风险 |
| 色彩 | RGB555、RGB444、RGB333 | 影响色彩精度和视频ROM大小 |
| 音频拟合质量 | 高质量拟合、快速拟合 | 在拟合耗时和音频准确度之间取舍 |
| 拟合设备 | 自动选择、GPU加速、仅CPU | 为支持的阶段选择可选CUDA加速 |

视频流程固定为30 FPS。更高分辨率、更高色深、更长视频和复杂画面通常会增加蓝图大小与导入内存。转换器会估算资源并在高风险选项下提示，不会静默降低用户选择的质量。

高质量拟合沿用已验收的K3路线。缺少可选音轨分离环境时，程序仍会使用高质量K3基线并在日志中说明回退。快速拟合跳过分离，速度更快，但保留可听噪声或瞬态误差的风险更高。CUDA只影响转换过程，游戏内播放不使用CUDA。

## 流程

```mermaid
flowchart TB
    input([MP4 / WAV]) --> video[视频帧]
    input --> audio[音频波形]
    video --> image[解码 · 缩放 · 色彩量化 · ROM编码]
    audio --> fit[匹配Factorio原版音样 · 拟合逐tick控制量]
    image --> circuit[Factorio电路：灯 · 组合器 · 扬声器]
    fit --> circuit
    circuit --> blueprint[蓝图JSON]
    blueprint --> output([压缩蓝图TXT])
```

## 兼容性和限制

- 当前验证目标是Factorio 2.1.25和官方Space Age DLC。
- 输入时长上限为300秒。
- 支持RGB555、RGB444和RGB333视频色彩。
- 大型蓝图可能占用较多剪贴板、导入、存档和运行时内存。
- 转换成功不代表在所有工厂规模或客户端配置下都能流畅播放。
- 转换器不会上传媒体，也不会修改Factorio存档和客户端设置。

## 推荐的游戏内音量设置

为了获得最佳观感，游戏内音量设置只勾选**整体音量**和**警报音效**，关闭其它音效。观看播放器时可按 `Ctrl+Shift+F4` 隐藏游戏界面。

## 开发与项目文件

开发安装和构建说明见[docs/BUILDING.md](docs/BUILDING.md)。运行行为和故障排查见[docs/USAGE.md](docs/USAGE.md)。公开源码选择会排除用户媒体、Factorio数据、模型、缓存和私有运行配置。

## 许可证

项目原创代码采用[MIT许可证](LICENSE)。FFmpeg、Python包、原生库、可选CUDA组件、模型代码、模型权重和Factorio素材分别适用各自许可证与声明。请参阅[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)和[docs/DEPENDENCIES.md](docs/DEPENDENCIES.md)。
