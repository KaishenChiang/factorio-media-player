# factorio-media-player

[English](README.md) · **简体中文**

将本地音视频转换为可在《异星工厂》中播放的蓝图。音频通过波形拟合原版Factorio乐器音样进行重建。

适用于 **Factorio 2.1.25 + Space Age DLC**。

## 《花鳥風月》演示片段

1 分 25 秒游戏内实录，保留开头的操作展示和游戏原声。

https://github.com/user-attachments/assets/45cdc880-6947-43ce-badd-40c516371145

## 下载与使用

**直接使用请下载[Windows程序包](https://github.com/KaishenChiang/factorio-media-player/releases/download/v1.0.3/factorio-media-player-1.0.3-windows.zip)**，解压完整文件夹后双击 `factorio-media-player.exe`。

1. 选择不超过300秒的本地视频或音频文件。

2. 选择输出内容、分辨率、色彩、音频拟合质量和拟合加速方式。
3. 点击生成。蓝图TXT默认保存到输入文件所在目录。
4. 将完整TXT导入Factorio，建造并供电，打开播放开关开始播放。
5. 为了获得最佳观感，游戏内音量设置可勾选**整体音量**和**警报音效**，关闭其它音效，并按 `Ctrl+Shift+F4` 隐藏游戏界面。

> [!WARNING]
> 高质量音频拟合耗时较长，可达小时量级，开始前会显示预计时长。
>
> 蓝图TXT超过100 MB时，复制和导入游戏可能卡顿。

蓝图自带太空平台基座，建议在太空平台上使用，无需电线杆。



### 可选 GPU 加速

GPU加速仅支持兼容的NVIDIA显卡和驱动。若要使用GPU加速：

1. 安装[Python 3.12.10 x64 Windows安装程序](https://www.python.org/ftp/python/3.12.10/python-3.12.10-amd64.exe)。
2. 打开PowerShell，运行下面这条命令。它会自动下载并安装CuPy和所需CUDA组件。

   ```powershell
   py -3.12 -m pip install --user "cupy-cuda13x[ctk]"
   ```

   PowerShell会显示下载和安装进度，请等待命令执行完成。

3. 安装完成后重启转换器并选择“GPU加速”。程序会自动检测已安装环境。

程序包包含运行库、基础依赖、Tk/Tcl和FFmpeg，CPU拟合无需另装Python。程序会从本机Factorio安装中读取音样。媒体、诊断信息、Factorio游戏数据和拟合缓存均留在用户电脑中，缓存默认保存在程序目录下的 `.factorio-media-player` 文件夹。

## 可选参数

| 参数 | 选项 | 影响 |
| --- | --- | --- |
| 输出内容 | 音视频、仅视频、仅音频 | 决定生成的电路部分 |
| 分辨率 | 160×90、128×72、96×54 | 影响灯阵数量和视频ROM大小 |
| 色彩 | RGB555、RGB444、RGB333 | 影响色彩精度和视频ROM大小 |
| 音频拟合质量 | 高质量拟合、快速拟合 | 在耗时和准确度之间取舍 |
| 拟合加速 | GPU加速、仅CPU | GPU加速需NVIDIA CUDA，CPU仍参与处理 |

视频固定为30 FPS。视频ROM先按所选RGB色深量化颜色，再将两帧打包存进常量运算器，并储存相邻帧之间的颜色差分，最后压缩蓝图字符串，这大大减少了视频数据量。更高分辨率、更高色深、更长素材和复杂画面仍会增加蓝图大小与导入内存。

快速拟合速度较快，但出现噪声或瞬态误差的风险更高。

GPU加速仅适用于NVIDIA显卡驱动，通过CUDA与CuPy调用GPU加速计算，拟合准备和部分计算仍由CPU完成。本机《花鳥風月》全曲的高质量拟合仅使用CPU耗时100分钟，使用GPU加速后耗时49分钟，实际用时因电脑性能和素材而异。



## 更多说明与许可证

更多使用信息见[使用说明](docs/USAGE.md)，项目采用[MIT许可证](LICENSE)，第三方组件见[声明](THIRD_PARTY_NOTICES.md)。
