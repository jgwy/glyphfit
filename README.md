# GlyphFit

[English](README.en.md) · [Skill 入口](SKILL.md) · [命令手册](references/commands.md) · [MIT](LICENSE)

**用本地字形匹配，判断打过马赛克或模糊处理的截图还留下了哪些文字线索。**

给智能体一张图和一句「这张也试试」，GlyphFit 会引导它测网格、标定字体、搜索文字，再把候选重新排版、模拟遮挡，逐格或逐像素比较。命令行也可独立运行，无需模型 API。

![合成文字 PAPER KITE 的均值、点采样、连续模糊和取样偏移对照](assets/demo.svg)

上面四行的原文完全相同。合成实验给定字体、位置、字符个数和 27 个可选字符。第二行和第四行只改变了格内取样点，第四行有五个位置出现同分字符。问号表示这些位置需要其他证据。图片由示例数值绘制，不同字体版本可能产生不同结果。

## 在 Codex 中使用

将整个仓库作为一个 [Agent Skill](https://agentskills.io/specification) 安装。以下命令用于 macOS 和 Linux 的用户级目录。

```sh
git clone https://github.com/jgwy/glyphfit.git ~/.agents/skills/glyphfit
cd ~/.agents/skills/glyphfit
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python scripts/glyphfit.py demo cases
```

重新打开会话，附上自有或获授权的截图。也可将仓库放到项目的 `.agents/skills/glyphfit` 下。[Codex 技能目录说明](https://developers.openai.com/codex/skills/)

> 用 $glyphfit 尽量读出这张图。没有上下文。请实际计算，标出有其他读法的字。

> 用 $glyphfit 比对这两张图。第二张是我用同一台手机做的清晰样本，请用相同的界面元素标定。

Windows 可用 `git clone https://github.com/jgwy/glyphfit.git "$HOME/.agents/skills/glyphfit"`。在仓库目录用 `py -3 -m venv .venv`，再执行 `.venv\Scripts\python.exe -m pip install -r requirements.txt`。其他支持 Agent Skills 的工具按各自的技能目录安装。

## 在终端复现

需要 Python 3.10+。基础依赖为 NumPy、Pillow 和 fontTools。上一步的 `demo cases` 会在空目录里生成图片、参数和正确答案。以下解码命令只读取图像、排版模型和字表。

```sh
python scripts/glyphfit.py probe cases/sample.png
python scripts/glyphfit.py anchor cases/sample.png cases/clear.png --block 6 6
python scripts/glyphfit.py decode cases/sample.png --model cases/sample.json --slots cases/slots.json --report cases/sample.html
python scripts/glyphfit.py decode cases/offset.png --model cases/offset.json --slots cases/slots.json --top 3
```

在第四行的结果中查看 `top_ties` 和每个字位的 `equivalent_glyphs`。程序把词表建议列在 `language_candidates`，保留独立的像素排名。误差接近时，可以用另一套参数或同界面样本检验。

**中文示例**需要本机已有的中文字体文件。把下方的 `FONT_FILE` 换成实际路径。可选包 `freetype-py` 提供字形微调控制，`wordfreq` 提供本地词频。

```sh
python -m pip install freetype-py wordfreq
python scripts/glyphfit.py demo zh-cases --font FONT_FILE
python scripts/glyphfit.py decode zh-cases/gaussian.png --model zh-cases/gaussian.json --slots zh-cases/slots.json --wordfreq zh
```

## 从真实图片开始

| 手头材料 | 从哪里开始 |
| --- | --- |
| 只有一张图，连字数也未知 | 用 `probe` 取文字带、网格或字距线索，再按[排版标定](references/layout.md)估计字位 |
| 同一设备、同一组件的清晰图片 | 对齐相同区域，用 `anchor` 测试均值和格内取样点，留出部分格子检验 |
| 有几个猜测，想知道哪个更像 | 用 `fit` 固定参数比较整行，生成 HTML 对照页 |
| 只有局部可读 | 用 `decode` 限定不同位置的字表，枚举数字、标点和候选词 |
| 换台机器后结果不同 | 用 `doctor` 和 `measure` 核对字体、渲染库、基线与字符步长 |

[算法与搜索](references/method.md) 解释平均色块、点采样、连续模糊及同分现象。[设备与微信排版](references/layout.md) 整理了 iOS、Android、Windows 与 Mac 的字体适配和匿名相对尺寸。微信界面数据来自少量样本，复现时请以自己的设备为准。

## 边界与隐私

- 内置模型面向横排单行文字。多行消息、引用和分享卡片按局部独立处理。实色遮盖、过度压缩、字库缺失以及多个字产生相同观测，都可能令部分内容无法判断。
- 脚本在本机读写，分析时无需联网。使用远程智能体时，附件和上下文按该服务的设置处理。HTML 报告、保存的参数、终端输出和候选文件可能含有敏感数据。
- 请仅分析自有或获授权的材料。提交问题时使用合成数据。仓库仅含源码、文档、合成示意图和测试，未打包聊天记录、原始截图、字体或第三方词表。

运行 `python -m unittest discover -s tests -v` 测试。可选后端的测试需要对应平台、依赖和字体。可通过 `GLYPHFIT_TEST_FONT` 指定测试用本地字体路径。

## 作者与许可

**东南大学 张正明**<br>
**Zhengming Zhang from Southeast University**

本项目采用 [MIT 许可证](LICENSE)。第三方依赖、系统字体及可选词频数据保留各自的许可条款。
