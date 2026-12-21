# factorio-media-player

[English](README.md) · **简体中文**

将本地视频和音频转换为可在《异星工厂》原版电路中播放的蓝图。音频通过波形拟合原版Factorio乐器音样进行重建。支持目标为 **Factorio 2.1.25 + Space Age DLC**。

## 下载与使用

下载[Windows程序包](https://github.com/KaishenChiang/factorio-media-player/releases/download/v1.0.0/factorio-media-player-1.0.0-windows.zip)，解压完整文件夹后运行 `factorio-media-player.exe`。

1. 选择本地MP4、视频、WAV或其他支持的媒体文件。
2. 选择输出内容、分辨率、色彩、音频拟合质量和拟合设备。
3. 点击生成。蓝图TXT默认保存到输入文件所在目录。
4. 将完整TXT导入Factorio，建造并供电，然后使用播放控制。
5. 为了获得最佳观感，游戏内音量设置只勾选**整体音量**和**警报音效**，关闭其它音效，并按 `Ctrl+Shift+F4` 隐藏游戏界面。

程序包包含运行库、基础依赖、Tk/Tcl和FFmpeg，无需另行安装Python。程序会从本机Factorio安装中读取音样。自动发现失败时，在运行设置中选择Factorio的 `data` 目录。

## 可选参数

| 参数 | 选项 | 影响 |
| --- | --- | --- |
| 输出内容 | 音视频、仅视频、仅音频 | 决定生成的电路部分 |
| 分辨率 | 160×90、128×72、96×54 | 影响灯数量和导入风险 |
| 色彩 | RGB555、RGB444、RGB333 | 影响色彩精度和视频ROM大小 |
| 音频拟合质量 | 高质量拟合、快速拟合 | 在耗时和音频准确度之间取舍 |
| 拟合设备 | 自动选择、GPU加速、仅CPU | 选择可用的CUDA加速 |

视频处理固定为30 FPS。更高分辨率、更高色深、更长素材和复杂画面通常会增加蓝图大小与导入内存。转换器会估算风险并提示，不会静默改变用户选择。

高质量拟合沿用已验收的K3路线。快速拟合跳过可选分离，耗时较短，但出现噪声或瞬态误差的风险更高。缺少可选分离环境时，高质量拟合会继续使用高质量K3基线。

更多说明见[使用说明](docs/USAGE.md)。项目代码采用[MIT许可证](LICENSE)，第三方组件见[第三方声明](THIRD_PARTY_NOTICES.md)。
