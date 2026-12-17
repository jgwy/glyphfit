# 命令与配置

## 运行环境

在技能目录执行。Python 3.10 或更新版本。使用已有环境时先试 `doctor`。新环境只需在安装依赖时访问软件源。以下为 macOS 和 Linux 示例。

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt
python scripts/glyphfit.py doctor
```

Windows 可用 `py -3 -m venv .venv`，再用 `.venv\Scripts\python.exe` 代替下面的 `python`。按需安装 `python -m pip install freetype-py wordfreq`。Apple CoreText 需要 macOS 和命令行开发工具。Pillow 的默认示例字体只用于可打印 ASCII。中文请提供能覆盖目标字表的本地字体，或在 Mac 上选 CoreText。

所有数据命令仅在本地运行。用新的工作目录保存每一轮结果。命令默认向标准输出写 JSON，`--out 文件` 改为写新文件。输出文件已存在时请选择新名称。命令行可能记入历史记录，私有文本使用文件输入。

## 最小实验

```sh
python scripts/glyphfit.py demo cases
python scripts/glyphfit.py probe cases/mean.png
python scripts/glyphfit.py anchor cases/sample.png cases/clear.png --block 6 6
python scripts/glyphfit.py fit cases/mean.png --model cases/sweep.json --candidates cases/lines.txt --save-model cases/frozen.json
python scripts/glyphfit.py decode cases/mean.png --model cases/frozen.json --slots cases/slots.json --report cases/check.html
```

`demo` 使用空目录。它生成清晰行、均值格子、两种点采样和一行平滑模糊。编码使用独立的数组操作和 Pillow 滤镜。解码得到字体、字符数和字表，未读候选句文件。比较 `sample.json` 和 `offset.json` 的取样点以及 `summary.json` 的同分位置。要生成全新中文示例可用 `demo zh-cases --font FONT_FILE`，字体集合使用首个字面。

## 换成自己的图片

`--roi L T R B` 取经过 EXIF 方向校正的原图区域，左上包含，右下不包含。输入已是局部图时省略。透明像素按白底合成。对漫画、彩色字体或特殊色域，额外核对各颜色通道。默认读第一帧，HEIC 等格式可先在本机转无损 PNG。避免聊天软件二次发送或缩放。

`probe` 的 `levels` 给出图内最小、最大灰度、边缘中位数和相对边缘灰度显著变化的包围框 `contrast_box`。边缘最好只含背景。用清晰参考文字估计真实前景色与字形框。

以下命令假设已经裁好一行。先读 `probe`，再根据输出和已知样字创建 `model.json`。下方数值仅为合成示例，实际参数须重测。

```sh
python scripts/glyphfit.py probe line.png
python scripts/glyphfit.py measure --font FONT_FILE --size 28 --text "山林有光，星河远"
```

```json
{
  "mode": "mean", "block": [7, 7], "phase": [2, 4],
  "x": 9, "baseline": 34, "size": 28, "pitch": 28,
  "fg": 28, "bg": 246,
  "sweep": {"x": [8, 9, 10], "baseline": [33, 34, 35]}
}
```

把一组已知文字或合理候选放入 UTF-8 文件，每行一个，开头和结尾的空格参与排版。只标定位置时可用一条已知样字。先前知道的短语适合放在同一行的上下文中比较。

```sh
python scripts/glyphfit.py fit line.png --model model.json --font FONT_FILE --candidates lines.txt --save-model fixed.json --report compare.html
```

- `fit` 对 `sweep` 取笛卡尔积，`sweep_leaders` 为各参数组的最优文本，`ranking` 用获选的同一组参数重算所有候选。移动到另一张图时重新计算局部 `x`、`baseline` 和 `phase`。有清晰样例就先用 `mode: clear` 标定字体，再换目标遮挡模型。
- `--font` 文件相对当前工作目录，JSON 中的 `font` 相对该 JSON 文件。CoreText 使用字体名或 `system`。单次搜索使用一个字体，换字体分别运行。普通输出只列字体文件名，`--save-model` 为便于重用会包含完整本机字体路径。
- `--report` 是单文件 HTML，显示观测、模拟、重排与误差。灰色掩码不计分。报告、输出 JSON、字表和标定文件可能包含私有信息，保持本地。

### 无整句候选

指定字符个数或每个字位的允许字符。固定 `pitch` 或显式 `steps` 会启用带重叠的字形搜索。以下任选其一。

```sh
python scripts/glyphfit.py decode line.png --model fixed.json --length 8 --common-zh 1800 --wordfreq zh
python scripts/glyphfit.py decode line.png --model fixed.json --length 8 --charset gb2312
python scripts/glyphfit.py decode line.png --model fixed.json --slots slots.json --alphabet-file alphabet.txt --beam 128
```

- `--common-zh N` 从本地可选的 wordfreq 词频表累加汉字频率，取前 N 个字并附常见中文标点。`--charset gb2312` 枚举 GB2312 汉字区及常见标点。自备字表可用 `--alphabet-file`，换行剔除，空格保留。先小后大，注意生僻字、繁体字和字体缺字。
- `slots.json` 是字符串数组，例如 `["蓝绿","色",null,"船","，","0123456789","朵","云"]`。每项给一个字位的选择集，`null` 使用共享字表。空格、数字、标点各占一位。这里计 Unicode 码点，组合 emoji、上下文连字和复杂文字请用整句 `fit`。
- `--beam` 控制保留的前缀数量，`--top` 控制显示条数。固定间距搜索用 `--noise` 设置灰度噪声尺度，`--stride 1` 可用更密的平滑图采样，最终误差仍用全部有效观测。长行或大字表可按带上下文的片段拆分。
- 不设 `pitch` 和 `steps` 时按自然排版搜索，适合小字表和比例英文。先用 `--alphabet "abcdefghijklmnopqrstuvwxyz "` 或 `--charset latin`，数字用 `--charset digits`。大字表逐前缀排版很慢，中文先固定字距搜索，再用自然排版整句比较。
- `--wordfreq zh` 或 `--wordfreq en` 用本地公开词频提出额外候选。也可用 `--lexicon words.txt` 指定自建词表，每行一个词及可选制表符和正权重。固定字距时依据字符、相邻字频率和局部误差提出路径。自然排版时按空格切词，只在相对最佳 RMSE 不超过 `--slack` 的保留行中按词频重排。结果在 `language_candidates` 中单列，所有建议都重新渲染。词频数据不随仓库发布。
- 每个字位的 `positions` 从零开始。`indistinguishable` 是在这次搜索采样下与所选字等效的候选数，包含所选字本身。`equivalent_glyphs` 列出这组等效字符，`top_ties` 仅统计留到最终打分的同分行数。可增加 `--top` 显示更多行，增大 `--beam` 保留更多组合。`options` 是固定邻字的局部建议，数量由 `--alternatives` 控制。连续模糊还会给出 `context_candidate`。

### 连续模糊的多半径搜索

把以下内容保存为 `cases/blur-search.json`，可对刚生成的合成英文样本直接运行。实际使用时先将几何和颜色换成当前样本的估计值。搜索先试少量半径，再在误差最低处细化。

```json
{
  "mode": "gaussian", "size": 36, "pitch": 36, "x": 12,
  "baseline": 42, "bg": 244, "fg": 18,
  "sweep": {"mode": ["gaussian", "box3"], "sigma": [3, 4.5, 5.25, 6, 7.5]}
}
```

```sh
python scripts/glyphfit.py decode cases/gaussian.png --model cases/blur-search.json --slots cases/slots.json --save-model cases/blur-fixed.json --out cases/search.json
python scripts/glyphfit.py fit cases/gaussian.png --model cases/blur-fixed.json --candidates cases/lines.txt --report cases/blur.html
```

`decode` 在每组参数上重新搜索。`sweep_leaders` 记录各组首选。若不同档位给出不同句子，将合理读法都写入候选文件，分别用有竞争力的固定模型做 `fit`。保持相同背景、有效区域与计分方式。

### 清晰参照

把两个相同物理像素尺寸的区域配准，取清晰参照里内容相同的文字或图标。对比采样方式时，尽量覆盖格子内不同位置的笔画。

```sh
python scripts/glyphfit.py anchor covered.png known.png --block 9 9 --phase 2 4 --gammas 1 1.2
```

两张图可分别加 `--roi` 和 `--ref-roi`，加 `--ignore L T R B` 可反复排除不同内容。输出按交替格的训练误差排序，另看 `heldout_rmse`。只有当清晰参照精确配准时，`tap` 才能解释为格内的真实抽样位置。边界残格被略过。

## 全部模型字段

| 字段 | 含义 |
| --- | --- |
| `mode` | 必填，`mean`、`sample`、`gaussian`、`box3` 或 `clear` |
| `size`, `x`, `baseline` | 必填。字号、首字排版原点和基线。坐标均为当前裁切内的像素，可为负数或小数 |
| `engine`, `font`, `index` | `pillow` 默认，`freetype` 可控微调，`coretext` 仅 Mac。字体集合索引从 0 开始 |
| `scale`, `flags` | 默认比例 1。CoreText 按点和每点像素，其他后端按 size × scale 像素。微调选项见设备页 |
| `pitch`, `steps` | 二选一，等宽步长或逐位步长数组，单位像素，末位可省略。两者都省略则保留自然排版 |
| `fg`, `bg` | 前景、背景灰度，默认 24、255。深色界面也支持亮字 |
| `block`, `phase`, `tap` | 正整数格宽高、格起点余数、格内抽样偏移。接受单值或 [x,y]。默认 8、0、0 |
| `partial` | `drop` 略过残格。确认编辑器按可见区域取均值时，`mean` 可用 `clip` |
| `sigma` | 模糊标准差，像素单值或 [水平,垂直]，默认 4。`box3` 近似到离散核 |
| `gamma`, `ink_power` | 灰度混合指数和字形覆盖率指数，默认均为 1。只在标定数据支持时调整 |
| `ignore` | 掩码数组，如 `[[0,0,9,12]]`。格子模式排除与掩码相交的整个格子 |
| `sweep` | 用于 `fit` 或 `decode`。每个字段传值列表，如 `{"tap":[[0,0],[3,3]]}` |

`insufficient_signal` 表示观测近似平坦或首选不胜过纯背景，`tie` 表示至少两个候选同分，`single_candidate` 表示目前只评了一条。即便是 `ranked`，仍需检查模型是否成立、正确文字是否可能在候选集外。负结果可以直接交付。
