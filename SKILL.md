---
name: interview-review-coach
description: 面试录音复盘与答题教练。只要用户提到“面试复盘/回顾”“帮我分析这场面试”“根据录音或逐字稿逐题点评”“切出每道题的现场音频”“结合简历与 JD 给更优回答”，或同时提供面试录音、逐字稿、简历、JD、飞书目标页中的任意组合，就必须使用本 Skill；不限 AI Agent PM，也适用于 AI 产品经理、产品、运营、技术等岗位。输出按面试官真实考察意图合并问题，保留完整问答音频、现场表现、评分、失分原因和可直接复述的优化答案；若用户给出新的素材或目标链接，以最新消息为唯一准绳，禁止复用上一场面试的文档 ID、内容或音频切片。
---

# 面试复盘教练

> **项目主页**：`github.com/vanbuster/interview-coach`
> 所有脚本和模板在项目仓库中维护，本 Skill 为 Agent 执行指令。

## 工作流程

```
录音 → [本地转写] → 完整文本+时间戳 → [LLM 识别问答边界] → 按边界切音频
  → 生成复盘内容 → 创建飞书文档 或 HTML → 嵌入音频片段 → 交付
```

**核心原则**：先完整转写，再从文本中识别问答边界，最后按边界切音频。禁止先切音频再转写。

另外遵守两条最高优先级规则：

1. **本次任务隔离**：当前消息中明确提供的录音、逐字稿、简历、JD 和输出目标，覆盖历史会话与配置中的同类信息。不同面试不得复用 document_id、wiki token、boundaries、segments 或旧复盘正文。
2. **按考察意图分题**：一个主题中的澄清、反问、追问和举例要求属于同一道题。只有面试官切换了核心考察能力，才新建 Q 编号。禁止把每一句带问号的话机械拆成独立问题。

---

### Phase 0：环境检查 + 偏好加载

**环境检查**：

确认以下工具可用：
- `python3 scripts/transcribe.py --help` — 转写
- `python3 scripts/split_audio.py --help` — 切分
- `ffmpeg -version` — 音频处理

如缺少依赖，运行安装脚本：
- macOS / Linux：`bash setup.sh`
- Windows：`powershell -ExecutionPolicy Bypass -File setup.ps1`

**偏好加载（Reflection 机制）**：

检查项目根目录是否存在 `user_config.json`：

```bash
cat user_config.json 2>/dev/null
```

- **如果存在** → 加载已保存偏好（`output_channel` / `model` / `language` / `device` / `compute_type`），后续 Phase 跳过对应询问
- **如果不存在** → 标记为首次运行，后续流程中会询问偏好并保存

配置文件格式：
```json
{
  "version": 1,
  "output_channel": "html",
  "language": "zh",
  "model": "medium",
  "device": "auto",
  "compute_type": "auto",
  "run_count": 3,
  "first_run": "2026-06-01",
  "last_run": "2026-06-06"
}
```

**偏好优先级**：用户本次输入 > user_config.json > 默认值

检测输出通道（决定 Phase 5 用哪种格式）：
- `command -v lark-cli` — 如果可用 → 飞书输出（Tier 1）
- 否则 → HTML 输出（Tier 2，零依赖降级）

---

### Phase 1：信息采集（文件夹扫描）

**核心改进**：用户只需提供素材文件夹路径，Agent 自动扫描识别所有素材。

1. **接受输入**：
   - 文件夹路径（如 `/path/to/智科谷/` 或 `C:\Users\...\智科谷\`）
   - 或逐个文件路径（向后兼容）

2. **自动扫描文件夹**（如果提供了文件夹路径）：

   ```bash
   # 扫描音频文件
   ls /path/to/folder/*.{mp3,m4a,wav,qta} 2>/dev/null
   # 扫描 JD 图片
   ls /path/to/folder/*.{png,jpg,jpeg,webp,heic} 2>/dev/null
   # 扫描面试笔记
   ls /path/to/folder/*.{pdf,txt,md} 2>/dev/null
   ```

   **扫描规则**：
   - **音频**（必须）：
     - 恰好 1 个 → 自动选择，无需询问
     - 多个 → 用 `AskUserQuestion` 让用户选
     - 0 个 → 提示用户提供录音文件路径
   - **JD 图片**（可选）：
     - 找到，或用户明确提供截图路径 → 将原图绝对路径按用户给出/文件名顺序记录为 `jd_image_sources`，并提取内容用于答题建议
     - 用户没有明确说明时，不要把简历头像、作品配图或无关图片误判为 JD
     - 找到一张或多张后 → 最终复盘文档必须把全部原始 JD 图片放在最上方，标题之后、面试基本信息之前；不能只提取文字后丢掉图片
     - 没找到 → 不阻塞，可后续让用户提供
   - **面试笔记**（可选）：
     - PDF → 用 PyPDF2 提取文本
     - TXT/MD → 直接读取
     - 没找到 → 不阻塞

3. **转码**（如需要）：
   ```bash
   ffmpeg -i "input.{ext}" -map 0:0 -acodec libmp3lame -ab 128k "output.mp3"
   ```

4. **建立本次任务清单并锁定输入**：

   在处理前记录并核对：

   ```text
   interview_id: 公司 + 岗位 + 日期
   audio_source: 本次录音绝对路径
   transcript_source: 本次逐字稿路径或“由本次录音生成”
   resume_source: 本次简历路径
   jd_source: 本次 JD 路径/截图
   jd_image_sources: 本次 JD 原图绝对路径列表；无图片则“无”
   output_target: 本次指定的飞书 URL/document_id 或 HTML 目录
   ```

   - 路径相同但文件名、日期或公司不匹配时，暂停并重新核对。
   - 如果用户在后续消息给出新链接或说“覆盖到这个页面”，立即替换 `output_target`，废弃此前解析出的目标 token。
   - 旧项目目录只可作为格式参考，不可作为本次内容来源。

---

### Phase 2：音频转写（本地执行，零 Token 消耗）

```bash
# 自动选择最佳引擎（macOS→mlx-whisper Metal，其余→faster-whisper）
python3 scripts/transcribe.py output.mp3

# NVIDIA GPU 加速（速度提升 3-5x）
python3 scripts/transcribe.py output.mp3 --device cuda --compute-type float16

# 速度优先：large-v3-turbo
python3 scripts/transcribe.py output.mp3 --model large-v3-turbo

# 强制使用 faster-whisper
python3 scripts/transcribe.py output.mp3 --engine faster-whisper

# macOS 可选：SenseVoice（无词级时间戳）
python3 scripts/transcribe.py output.mp3 --engine sensevoice
```

**引擎选择**：`--engine auto`（默认）自动检测最佳引擎。macOS 使用 **mlx-whisper**（Metal 加速，必选最佳实践），Linux/Windows 用 faster-whisper（CTranslate2，CPU + NVIDIA CUDA）。所有 Whisper 引擎提供词级时间戳（~20ms 精度）。

**输出**（与录音同目录）：
- `transcript_full.json` — 完整 JSON（segments 内含 word-level timestamps）
- `transcript_timestamped.txt` — `[MM:SS - MM:SS] 内容` 格式文本
- `transcript_timeline.txt` — 时间轴摘要
- `transcript_words.json` — 词级时间戳索引（用于精确边界定位）

---

### Phase 3：识别主题问答边界（LLM + 词级时间戳精确定位）

**核心**：LLM 识别问答转换文本 → 词级时间戳精确定位到秒。

1. 读取 `transcript_timestamped.txt` 通读全文，理解对话内容

2. 先识别“面试官考察意图”，再确定边界。以下情况保持在同一题内：
   - 对上一回答的澄清，如“具体是什么问题”“能再详细一点吗”；
   - 对同一能力的追问，如 TTS 评测维度、评分标准、主观性控制；
   - 候选人没答清后，面试官换一种说法继续问；
   - 网络卡顿、确认能否听见、口头过渡。

   以下情况才新建一题：
   - 从自我介绍切到某段经历；
   - 从模型评测切到产品方案或业务指标；
   - 从项目经历切到教育背景、到岗时间或反问环节。

3. 为每个主题识别**转换关键句**（面试官首次切入该考察意图的提问），例如：
   - "这个产品的话可以具体讲一下你在这里边主要做什么工作吗"
   - "那你可以说一下产品经理完整的工作流程"
   - "你这边到岗时间是怎么样的"

4. 用 `transcript_words.json` 精确定位每句的时间戳：
   ```python
   # 在词级索引中搜索关键句，返回精确起始秒数
   python3 -c "
   import json
   words = json.load(open('transcript_words.json'))
   query = '这个产品的话可以具体讲一下'
   text_all = ''.join(w['word'] for w in words)
   pos = text_all.find(query)
   if pos >= 0:
       char_count = 0
       for w in words:
           char_count += len(w['word'])
           if char_count > pos:
               print(f'Transition at {w[\"start\"]:.1f}s')
               break
   "
   ```

5. **输出 `boundaries.json`**：
   ```json
   [
     {"id": "Q01", "start": 2.0, "end": 158.0, "question": "自我介绍与经历概览", "intent": "表达结构与岗位匹配"},
     {"id": "Q02", "start": 158.0, "end": 683.0, "question": "美图 TTS 评测体系与优化", "intent": "模型评测与问题解决能力"}
   ]
   ```
   - `start`/`end` 单位为秒，精度到 0.1 秒
   - 每段 `start` = 面试官首次切入该主题的时间；`end` = 下一主题开始时间
   - 每段必须包含该主题的所有追问和候选人的完整回答
   - 17 分钟左右的面试通常应是约 6～10 个主题；若识别出十几到二十多题，必须复查是否机械拆分。该数量只是异常检测信号，不是硬性上限

6. **边界质检**：
   - 连续播放每段开头和结尾 3～5 秒；
   - 开头应以面试官切入主题为主，不能从候选人半句话开始；
   - 结尾不能截断候选人回答；
   - 网络确认或寒暄可并入相邻主题，不单独建题。

---

### Phase 4：按边界切分音频

```bash
python3 scripts/split_audio.py output.mp3 --boundaries boundaries.json --output segments
```

输出 `segments/Q01.mp3`, `segments/Q02.mp3`, ... + `segments_manifest.json`

---

### Phase 5：生成复盘文档 + 输出

> **最终交付物必须是可交互的文档（含可播放音频），禁止仅输出纯文本。**

#### 5.1 生成内容

1. 加载 `boundaries.json` + `transcript_timestamped.txt`
2. 按主题边界提取完整追问链和回答文本，不把同主题追问拆成多个 Q
3. 结合 JD 要求，逐题给出更优解建议
4. **默认采用「训练复盘表」结构。**这是用户已验证偏好的整理方式：先让人一眼看到结论，再让每个主题的原始问答、诊断和可练答案紧挨在一起。不要输出“19 个碎问题 + 文末集中大报告”，也不要用一张大摘要表替代真实逐轮问答。
5. 若 `jd_image_sources` 非空，按以下模板生成内容；图片必须是文档顶部的第一个内容区，不能在结论、基本信息或逐题复盘之后补插。无 JD 图片时省略整个「岗位 JD（原始图片）」区，不放空占位符。

```
# {公司名} {岗位名} 面试复盘

## 岗位 JD（原始图片）
{逐张嵌入 jd_image_sources 原图；全部图片位于此标题下}

## 一、面试基本信息
## 二、结论先行
  - 可用优势 / 核心失分点 / 岗位匹配判断 / 综合表现（训练分，不是面试官官方评价）
## 三、逐题复盘
  ### Q{NN}：{主题标题}（{开始时间}–{结束时间}）
  - 一句可执行的训练提醒（可选；仅在该主题有明显练习动作时写）
  - 该题的内联现场音频
  - `录音问答对照（ASR）`；追问较多时写作 `同一 {主题} 内的逐轮问答（ASR）`
  - `训练评分：x/5` + `现场表现：...`
  - 四列表格：`面试官原始问题 ASR` | `我现场回答 ASR` | `为什么这么问（面试官意图）` | `AI 推荐回答`
  - 四列表头统一使用中性浅灰；禁止给“面试官意图”或“AI 推荐回答”单独使用黄色、蓝色等语义色
  - 每一行是一轮真实的「问一句—答一句」；同主题连续追问保持录音顺序，分别保留，不合并成概述
  - 表格正下方只放**一个浅黄色高亮块**；块内只保留 `我的思考` 标签和可点击填写的空白区域
  - 默认不放 `关键诊断`、`我的理解`、`我的回答`，也不预填分析文字。只有用户明确要求新增或填写时才生成
## 四、面试官释放的信号
## 五、下一次面试前 Checklist
## 六、建议训练顺序
```

注意：Markdown 中**不写**"录音片段"占位符（音频通过 5.3a 或 5.3b 嵌入）。

#### 5.1.1 JD 原图置顶规则

- **飞书文档**：正文先写入唯一标题 `岗位 JD（原始图片）`，位置在文档标题之后、`一、面试基本信息`之前；随后用 `docs +media-insert --type image` 将 `jd_image_sources` 插入该标题下。多张图片必须串行插入；若同一标题作为锚点会导致后插图片排在前面，则按源文件的逆序插入，以确保最终显示顺序与用户提供顺序一致。
- **HTML 文档**：将每张 JD 原图复制到交付目录（例如 `jd/01.png`），并在页面标题之后、基本信息之前渲染 `<section class="jd-images">`。保留原图，不用 OCR 文本、链接或缩略图替代；为每张图片写清晰 alt，如 `岗位 JD 原图 1`。
- **已存在的飞书目标页**：先回读并锁定目标页；用块级插入/移动把 JD 区整体放到文档顶部，避免 `append` 或全文覆盖破坏现有播放器和资源块。
- **真实性**：JD 图片只作为原始岗位材料展示；OCR 提取的岗位要求可用于分析，但不能修改、裁剪、拼接或伪造原图。

### 逐题复盘的不可变字段顺序

每个 Q 必须严格按以下顺序呈现，保证“听得到、看得懂、马上能练”：

1. `Q{NN}：主题（时间段）`；主题按面试官的核心考察意图命名，而不是照搬某一句追问；
2. 一条红色/醒目的训练提醒（如果有）；
3. 紧随 Q 标题的**唯一一个**可播放现场音频；
4. ASR 对照小标题；
5. 含 `训练评分：x/5`、`现场表现` 的浅色 callout；
6. 逐轮四列表格：前两列承载原始 ASR，后两列承载面试官意图与 AI 推荐回答；
7. 紧贴表格的唯一一个 `我的思考` 高亮留白块；
9. 只有确有必要时，才在其后附该项目的补充方法论或 Checklist。

每道题至少包含：

- 每轮问题对应的面试官意图；同主题多轮追问可在第三列纵向合并；
- 现场音频；
- 完整的现场原始问答 ASR（按录音顺序逐轮列出，不用“介绍了/提到”式摘要代替）；
- 评分与现场表现（若用户要求纯留白模板，可只保留评分区标签）；
- 可直接复述的 AI 推荐回答；同主题多轮追问可在第四列纵向合并；
- 涉及简历数字时的“口径待核实项”。

### ASR 表格与表后训练块写法

- `面试官原始问题 ASR`：保留真实提问，可在前面加 `1｜`、`2｜` 等轮次和极短标签；不能改写成分析结论。
- `我现场回答 ASR`：保留该轮真实回答。明显漏录、没答完或听不清时如实标注，不能补写为完整答案。
- 前两列只放原始问答 ASR；诊断、推理和优化措辞不得塞进 ASR 单元格，避免现场证据和训练建议混在一起。
- `为什么这么问（面试官意图）`：解释追问承接关系、真正考察的能力和面试官需要消除的疑问；不得写成泛泛的“考察沟通能力”。
- `AI 推荐回答`：给可直接复述的版本；涉及经历、数字、模型、职责时只使用真实材料或明确标注待核实，不替用户虚构。
- `我的思考`：必须是表格下方唯一一个浅黄色 callout，只保留标签和可点击填写的空行；默认不预填内容。黄色仅用于该思考区，不用于四列表格。
- 用户明确要求 AI 填写时，才在该块中补充思考。对“如何设计评测体系 / 多模态评测 / Benchmark / 评估维度”类问题，按“目标与对象 → 评测维度与可观察标准 → Case 覆盖 → 评分/多人校准 → 问题归因、专项验证与核心集回归”列步骤。不得虚构模型、样本量、线上指标或本人职责。
- 一道主题下有多轮追问时，音频只插一次，覆盖从首次主题问题到下一主题切换前的完整追问链；表内必须保留所有实际轮次。

ASR 中出现姓名、公司、模型名、指标数字或疑似负面表述时，不得仅凭转写下结论。标为“待回听”，并以原音核验后再写入事实判断。

#### 5.2 选择输出渠道（偏好驱动）

**如果有已保存的偏好**（`user_config.json` 中 `output_channel` 存在）：
- 直接使用已保存的渠道，**不询问**
- 告知用户："使用已保存的输出渠道：{html/feishu}，如需更改请说「切换输出渠道」"

**如果是首次运行或无偏好**：

用 `AskUserQuestion` 让用户选择生成渠道：

```
问题：选择复盘文档的输出渠道：
选项：
  - 飞书云文档（在线协作，需 lark-cli 已登录）
  - HTML 网页（本地保存，浏览器直接打开）
```

根据用户选择进入对应通道。无论哪种通道，都保留本地 Markdown 备份。

---

#### 5.3a 飞书通道（需 lark-cli）

**目标页锁定（任何写入前必做）**

1. 从用户最新消息重新解析 URL；Wiki URL 先解析为本次 `document_id`。
2. 回读目标页标题、document_id、revision 和现有正文。
3. 在写入日志中记录 `output_target_url` 与 `document_id`；后续所有更新和音频插入只使用这个 ID。
4. 用户说“覆盖”时，只覆盖已锁定的本次目标页；若标题或正文显示为另一场面试，停止写入并重新核对。
5. 禁止从历史命令、旧产物、剪贴板或上一轮工具返回中复用 document_id。

**创建飞书文档**

```bash
cd "<录音文件所在目录>"  # lark-cli @file 只接受相对路径

lark-cli docs +create \
  --title "{公司名} · {岗位名} 面试复盘" \
  --content @复盘文档.md \
  --doc-format markdown \
  --api-version v2
```

记录返回的 `document_id` 和 `url`。

> 如果遇到代理警告，加 `LARK_CLI_NO_PROXY=1` 前缀。

**嵌入音频片段**

```bash
cd "<录音文件所在目录>"

lark-cli docs +media-insert \
  --doc "<document_id>" \
  --file "./segments/Q01.mp3" \
  --type file \
  --file-view preview \
  --selection-with-ellipsis "Q01：{问题标题关键词}"
```

参数说明：
- `--type file`：作为文件附件插入（支持音频播放）
- `--file-view preview`：渲染为内联播放器，非下载卡片
- `--selection-with-ellipsis`：用每个 Q 标题的**唯一前缀文本**定位插入位置
- `--file`：**必须用相对路径**（`./segments/Q01.mp3`），lark-cli 不接受绝对路径

音频片段**必须串行插入**（每个之间间隔 3 秒），禁止并行。并行插入会导致飞书 API 竞争条件，产生幽灵 block 和重复音频，且无法通过 CLI 清理，只能重建文档。

**置顶嵌入 JD 图片（仅 `jd_image_sources` 非空）**

在插入音频前完成；当前工作目录下使用相对路径：

```bash
lark-cli docs +media-insert \
  --doc "<document_id>" \
  --file "./jd/01.png" \
  --type image \
  --selection-with-ellipsis "岗位 JD（原始图片）"
```

- 所有 JD 图片串行插入；多张时按最终显示顺序倒序调用，随后回读确认页面上显示为原始顺序。
- 不能把 JD 图片作为文档末尾附件、Q 章节配图或仅可下载文件；必须位于 `岗位 JD（原始图片）` 标题下。

**设置公开读权限**

```bash
lark-cli drive permission.public patch \
  --params '{"token":"<document_id>","type":"docx"}' \
  --data '{"external_access_entity":"open","link_share_entity":"tenant_readable","comment_entity":"anyone_can_view"}' \
  --yes
```

注意：`comment_entity` 只接受 `anyone_can_view` 或 `anyone_can_edit`，不接受 `anyone_can_comment`。

**交付**：飞书文档 URL。

---

#### 5.3b HTML 通道（本地保存）

根据 `templates/interview-review-template.html` 生成 HTML 文件。每个 Q 章节内嵌 `<audio>` 播放器：

如果有 JD 图片，先在 `<body>` 标题后、基本信息前插入：

```html
<section class="jd-images">
  <h2>岗位 JD（原始图片）</h2>
  <img src="jd/01.png" alt="岗位 JD 原图 1">
</section>
```

```html
<div class="qa-card">
  <h3>Q01：{问题标题}</h3>
  <audio controls preload="metadata">
    <source src="segments/Q01.mp3" type="audio/mpeg">
  </audio>
  <p class="label">面试官提问</p>
  <p class="content">{提问内容}</p>
  <!-- ... 四列复盘表（两列 ASR + 面试官意图 + AI 推荐回答）→ 单个“我的思考”高亮留白块 ... -->
</div>
```

输出文件：`复盘文档.html`，放在录音文件同目录下（与 `segments/` 文件夹同级）。

用户打开方式：
- 直接浏览器打开 `复盘文档.html`
- 或 zip 打包 `{HTML + segments/}` 分享

**交付**：告知用户 HTML 文件路径，提示浏览器打开即可查看。

---

### Phase 6：保存偏好（Reflection 沉淀）

在交付完成后，保存/更新 `user_config.json`：

1. 读取已有 `user_config.json`（如果存在）
2. 更新字段：
   ```json
   {
     "version": 1,
     "output_channel": "<本次使用的输出渠道>",
     "language": "<本次使用的语言>",
     "model": "<本次使用的模型>",
     "device": "<本次使用的设备>",
     "compute_type": "<本次使用的精度>",
     "run_count": <累计次数 +1>,
     "first_run": "<首次运行日期，不变>",
     "last_run": "<当前日期>"
   }
   ```
3. 写入项目根目录的 `user_config.json`

**写入规则**：
- 每次运行完成后**必须保存**（即使用户未更改偏好，也更新 `last_run` 和 `run_count`）
- 只保存偏好字段，不保存面试内容
- 用户主动说"切换输出渠道"时，也更新此文件

---

## 约束

- **禁止**先用 ffmpeg 按固定时长切分音频再转写。必须完整转写 → 文本分析 → 按内容边界切分
- **禁止**仅输出纯文本/Markdown 作为最终交付。必须包含可播放音频的交互式文档（飞书或 HTML）
- **禁止**在文档中用文字链接代替音频嵌入。每个 Q&A 章节必须包含可播放的内联音频
- **禁止**并行插入音频到飞书文档。必须串行（3s 间隔），避免竞争条件
- **禁止**把同一考察意图下的连续追问机械拆成多题；题目数量异常时必须回看完整逐字稿
- **禁止**复用上一场面试的飞书 token、正文、音频切片或边界文件；当前消息中的新素材和新链接永远优先
- **禁止**只凭 ASR 对姓名、专有名词、数字和诚信相关表述下结论；先回听原音
- 音频转写在本地执行，不消耗 LLM Token
- 更优解必须结合 JD、面试官评价、用户回答，具体可执行
- 只要当前素材包含 JD 原图/截图，必须在最终飞书或 HTML 文档顶部展示全部原图；不能只使用 OCR 后忽略图片
- 所有输出文件整理到专用目录
- lark-cli 的 `@file` 参数必须用相对路径，先 cd 到目标目录再执行
- 飞书文档创建使用 `--api-version v2`，内容格式用 `--doc-format markdown`

## 交付前验收

- [ ] 文档标题、公司、岗位、日期与本次录音一致
- [ ] 对评测体系/多模态评测类题目，推荐列先有「回答思路」再有「可直接复述范文」；范文与材料中的职责、数字、模型边界一致
- [ ] 若提供 JD 原图/截图：`岗位 JD（原始图片）` 位于文档标题之后、面试基本信息之前；图片数与 `jd_image_sources` 一致，且全部为原图
- [ ] document_id 来自用户最新指定链接，并已在写入前回读验证
- [ ] Q 编号按考察意图合并，没有为澄清追问单独编号
- [ ] 每个音频片段开头包含问题、结尾包含完整回答
- [ ] 文档中的每个 Q 与同编号音频一一对应
- [ ] 每个 Q 均按「标题/时间 → 音频 → ASR 小标题 → 训练评分与现场表现 → 逐轮四列复盘表 → 单个“我的思考”高亮留白块」顺序排列
- [ ] 每张逐题表前两列为真实问答 ASR，后两列为面试官意图与 AI 推荐回答；表格下方仅有一个“我的思考”高亮留白块
- [ ] `原始问题 ASR` 与 `我现场回答 ASR` 均为实际转写，不以“介绍了、提到、回答了”等概述替代
- [ ] 音频播放器与对应 Q 的 ASR 表相邻；播放器数、Q 标题数和唯一音频 token 数一致
- [ ] 结论先行、面试官释放的信号、Checklist、训练顺序均存在，且结论明确区分录音事实、训练判断和待核实项
- [ ] 没有混入上一场面试的公司、岗位、回答、数字或建议
- [ ] 高风险 ASR 字段已回听或明确标记待核实

## 依赖

| 工具 | 必需 | 用途 | 安装 |
|------|------|------|------|
| ffmpeg | ✅ | 音频转码/切分 | `brew install ffmpeg` / `apt install ffmpeg` |
| Python 3.10+ | ✅ | 转写脚本 | 系统包管理器 |
| mlx-whisper | ✅ macOS | Whisper 引擎（Metal 加速，最佳实践） | `pip install mlx-whisper` |
| faster-whisper | ✅ Linux/Win | Whisper 引擎 (CTranslate2) | `pip install faster-whisper` |
| mlx-audio | ❌ macOS | SenseVoice 引擎（备选） | `pip install mlx-audio` |
| lark-cli | ❌ 可选 | 飞书文档输出 | `npm install -g lark-cli` |

> 一键安装：`bash setup.sh`（macOS/Linux）或 `powershell -ExecutionPolicy Bypass -File setup.ps1`（Windows）
> macOS 最佳实践：mlx-whisper Metal 加速，33 分钟面试 1.5 分钟转写。
> Linux/Windows：faster-whisper CTranslate2，支持 NVIDIA GPU（`--device cuda`）。
> Reflection 机制：首次运行建立偏好，后续只需提供素材文件夹路径即可自动执行全流程。
