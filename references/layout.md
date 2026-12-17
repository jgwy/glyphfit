# 设备与微信排版标定

## 从气泡反推文字位置

在原始像素上量值，优先找同一张图或同一设置下可读的一行。相同界面最好有两个不同长度的样本。只靠一个短词，容易把起点偏差误判为字距偏差。自制标尺可选「山水林间有白云」「山水林间，7朵白云」等无关文字。

1. **先找矩形主体。** 在圆角与尖角以外，取几条水平扫描线，找背景到气泡填充色的稳定跃迁，以中位数作左右边。尖角最外端、阴影、头像外沿各自另记。深色、浅色、绿色气泡分别取背景亮度。浅灰引用、链接卡、发送方和接收方分别测量。
2. **再分开排版原点和首笔画。** 字形左边常有留白。若裁切左上角是 `(L,T)`，正文起点可先试 `x = 气泡左直边 + 左内边距 − L`，基线先试 `baseline = 首行基线原图纵坐标 − T`。用 `measure` 的 `ink_box_relative_to_baseline` 把清晰字的墨迹框换回排版原点。对于只保留完整格的裁切，原点或基线可能在图外。
3. **从长行量字距。** 两个相同字在第 i、j 位的横向距离除以 `j−i`，比整行宽除字数受首尾留白影响更小。另测行与行的基线距离、短气泡两端留白、满行换行点。短气泡可粗估 `内容宽 = 主体宽 − 左右内边距`。满宽气泡末行的字数单独估计。
4. **遇到卡片按组件对齐。** 找固定标签、图标、缩略图边框或分割线，先测试对应局部是否只是平移。标题、摘要、页脚可能具有不同字号、灰度和行距。多换一行会让它下面的对应元素整体下移。对照图尺寸不同，先用头像宽和行距独立估计比例，再用相同标签验证。遮挡前已缩放和遮挡后才缩放会给出不同格边。
5. **换一行验证。** 保持字体、比例、内边距和同类标签的基线关系不变，只更新局部坐标。若预测的笔画逐字漂移，回头检查步长。如果某一位之后所有字一起错开，优先查半角符号、数字、空格、表情和字体回退。

## 微信 iOS 的起始范围

下表是少量界面的匿名相对量测与配准结果。它们适合生成首轮搜索参数。客户端版本、屏幕显示设置、字体大小、消息类型与二次截图都会改变数值。没有可据此固定所有机型聊天尺寸的公开规范。横向边距从气泡主体直边算起。

| 局部量 | 约 3× 条件下的起点 | 以点表示的近似值 |
| --- | ---: | ---: |
| 头像可见边长 | 120–123 px | 40–41 pt |
| 单行短消息的气泡高 | 约 120–126 px | 40–42 pt |
| 普通气泡左内边距至正文原点 | 约 36 px | 12 pt |
| 普通汉字行的相邻基线距离 | 约 63 px | 21 pt |
| 灰色引用的相邻基线距离 | 约 51 px | 17 pt |
| 链接卡左直边至标题原点 | 约 30 px | 10 pt |
| 卡片标题的相邻基线距离 | 约 74 px | 约 24.7 pt |
| 卡片次要文字的相邻基线距离 | 约 60 px | 20 pt |

例如把头像边长约 80 px 的同类截图当作 2× 候选，先试 24 px 左内边距和 42 px 行距，再用实际边缘检验。若头像被裁切或圆角严重，改用气泡直边与重复标签。先取相邻几像素试算，误差随位置系统性增加时扩大字号与缩放范围。

## iPhone、iPad 与 Mac

苹果的 [UIScreen.scale](https://developer.apple.com/documentation/uikit/uiscreen/scale) 描述点到设备坐标的比例，[系统字体清单](https://developer.apple.com/fonts/system-fonts/) 包含 PingFang SC 的多种字重。优先试系统排版和对应中文字体，保留西文的系统回退。原生 2×、3× 是常用假设。图片经过转发压缩、录屏或局部缩放后，按测量出的比例修正。

在 Mac 上用公开的 [Core Text](https://developer.apple.com/documentation/coretext/ctline) 接口排整行。下列样句用来测字距和全角标点。

```sh
python scripts/glyphfit.py measure --engine coretext --size 17 --scale 3 --text "山林有光，星河远"
python scripts/glyphfit.py measure --engine coretext --size 14 --scale 3 --text "月落山间，云出岫"
```

一次 macOS 复测得到的普通汉字步长分别约为 50.55 px 和 41.67 px，逗号步长分别约为 51.25 px 和 42.25 px。每个字四舍五入到整数会令长行逐渐错位。保留浮点原点，放到光栅化阶段再处理像素对齐。

- 正文与卡片标题可先试 17 pt，引用与次要文字可先试 14 pt。用 `size`、`scale` 分开建模。同一像素字号可能来自不同逻辑字号，系统字体的字间距也可能随字号改变。
- `engine: coretext` 下默认 `font: system`。可比较 `PingFangSC-Regular` 和 `PingFangSC-Medium`。首次调用从随附 C 源码编译临时动态库。位标志 1、2、4 分别请求平滑、亚像素定位、亚像素量化，默认 6。系统可能回退到其他可用字体，核对一段已知文字。
- `glyph_steps` 逐字形返回。字形可能合并或拆分码点。固定字位只用于初筛，混合文本最终去掉 `pitch` 和 `steps` 做整行 `fit`。

## Windows 与桌面端

[Microsoft YaHei 与 YaHei UI](https://learn.microsoft.com/en-us/typography/font-list/microsoft-yahei) 可作为简中字体候选。TTC 内可能有多个字面，分别确认索引、粗细、字宽。桌面版微信也可能来自 Mac，先看气泡与文字的相对尺寸。Windows 的 [DIP 与 DPI](https://learn.microsoft.com/en-us/windows/win32/learnwin32/dpi-and-device-independent-pixels) 可用于构造字号假设。例如 14 DIP 在 150% 与 175% 的比例下分别是 21 px、24.5 px。用户界面缩放和后续图片缩放也要计入。

```sh
python scripts/glyphfit.py measure --engine freetype --font FONT_FILE --index 0 --size 24.5 --flags 1 --text "山林7点有雾"
```

- `freetype` 的 `flags` 依次为 0 默认、1 忽略微调、2 轻微调、3 强制自动微调、4 自动轻微调。比较 [字形加载选项](https://freetype.org/freetype2/docs/reference/ft2-glyph_retrieval.html)。字号和原点可保留 1/64 px 精度。此后端按码点顺排，无自动回退、字偶距和复杂整形。自然排版的比例英文也可对照 Pillow。
- 同一文件的轮廓在不同版本、构建和 [解释器设置](https://freetype.org/freetype2/docs/reference/ft2-properties.html) 下可能给出不同覆盖率。先记录 `doctor` 中 Pillow 和可选后端各自的 FreeType 版本。用同一个已知字对比灰度、轮廓和总宽。
- [freetype-py](https://github.com/rougier/freetype-py) 的二进制发行包可自带库。若想比对系统版，在**第二个独立虚拟环境**里先安装基础依赖，再运行 `python -m pip install --no-binary=freetype-py freetype-py`。需已有可被动态加载器找到的 FreeType。macOS 上若已用 Homebrew 安装，可仅对这次命令设置 `DYLD_FALLBACK_LIBRARY_PATH="$(brew --prefix freetype)/lib" python scripts/glyphfit.py doctor`。后续命令沿用同一进程环境，核实版本确实变化。保持原环境可对照。

## Android 和厂商字体

[Android 的屏幕密度说明](https://developer.android.com/training/multiscreen/screendensities) 将布局 dp 与文字 sp 分开。[Android 14 的非线性字号缩放](https://developer.android.com/about/versions/14/features) 会让不同字号按不同幅度变化。[AOSP 字体配置](https://source.android.com/docs/core/fonts/custom-font-fallback) 也允许厂商自定义回退顺序。量同一设备的参考样字，优先试实际字体，其次用本地 Noto Sans CJK SC 等近似字形。分别测正文字号、次要字号与数字宽度。机型、截图宽度或单一缩放系数都不足以唯一确定这些参数。
