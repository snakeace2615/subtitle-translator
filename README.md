# Subtitle Translator

使用 DeepSeek API 将带时间轴的原文字幕翻译为中文字幕。这个仓库只负责翻译，不读取视频，
也不执行语音识别。

生产翻译使用 DeepSeek V4.1 Flash（API 模型名 `deepseek-flash`）的 OpenAI 兼容
Chat Completions 接口，显式关闭
思考模式并启用 JSON 输出。输入和输出均为 `subtitle-document/v1` JSON，时间轴和片段 ID
保持不变。

## 运行条件

提取端用 Silero VAD 两次检查均未检测到人声时，会写入 `status=no_speech` 和 `output=null`。
扫描和指定视频翻译都将此状态计入 `skipped`，不会读取可能残留的原文字幕、请求翻译或改写 SRT。
正常任务仍只接受状态为 `complete` 的 `subtitle-document/v1`。升级时先更新翻译端，再启用提取端预检测。

翻译端不会调用 Qwen3-ASR，也不会自行创建提取任务。运行批处理前需要满足：

- 提取端已经在 `/home/simon/subtitle-output/jobs/` 中生成状态为 `complete` 的
  `extract.state.json` 和有效的 `source.subtitle.json`。
- 已创建可用的 DeepSeek API Key，账户具备足够余额，并确认字幕文本允许发送到 DeepSeek。
- `/home/simon/modeling-video` 已挂载且可写，以便在视频旁边原子发布 SRT；程序不会修改
  视频文件。

手工集成测试前可以用官方模型列表接口确认模型标识：

```bash
curl https://api.deepseek.com/models \
  -H "Authorization: Bearer $SUBTITLE_TRANSLATOR_LLM_API_KEY"
```

返回结果必须包含 `deepseek-flash`。

## 安装与配置

```bash
cd /home/simon/ai/subtitle-translator/subtitle-translator
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e '.[dev]'
cp .env.example .env
```

至少填写 `.env` 中的 `SUBTITLE_TRANSLATOR_LLM_API_KEY`，并检查共享数据目录、媒体根目录
和挂载配置。API 密钥及机器特有的路径只放在 `.env` 中，不要提交到仓库。API Key 为空、
仍为本地占位值、模型不是 `deepseek-flash` 或思考模式未关闭时，生产批处理会在修改任务
状态前终止。

## 从 V4 Flash 迁移到 V4.1 Flash

已有部署需将 `.env` 中的 `SUBTITLE_TRANSLATOR_LLM_MODEL` 改为 `deepseek-flash`，
并重启正在运行的 API 服务；CLI 在下次启动时读取新配置。API 地址和密钥沿用原配置，
仍显式关闭思考模式并使用 JSON 输出。

根据 [DeepSeek 官方更新说明](https://api-docs.deepseek.com/updates/)，旧模型名
`deepseek-v4-flash` 只是暂时路由到 V4.1 Flash。本项目使用正式名称 `deepseek-flash`，
不再接受旧名称。

模型名称参与翻译 profile 指纹计算：原先以旧模型名生成的译文和断点进度不会作为新模型
结果复用，再次处理这些任务时会重新翻译。建议先使用带视频路径的 `translate-one` 验证；
直接运行全量 `scan` 会重新翻译符合条件的旧模型任务。升级代码和配置本身不会修改已有
字幕或任务状态。

## 批量翻译

直接运行默认命令，或显式使用 `scan`：

```bash
subtitle-translator
# 等价命令
subtitle-translator scan
```

默认命令会扫描一次共享任务目录，顺序翻译所有符合条件的任务，输出 JSON 汇总后退出。
它不会轮询目录，也不会常驻后台。示例汇总：

```json
{
  "status": "complete",
  "discovered": 3,
  "completed": 1,
  "skipped": 1,
  "failed": 0,
  "busy": 1
}
```

退出码含义：

- `0`：本次运行没有失败任务。
- `1`：至少一个任务处理失败；其他可处理任务仍会继续运行。
- `2`：挂载、配置或扫描初始化失败，批处理没有正常启动。

需要诊断任务选择、LLM 请求或发布问题时，将全局日志参数放在子命令之前：

```bash
subtitle-translator --log-level DEBUG scan
```

## 只翻译一个视频

只测试一个视频时，可以不传视频名称：

```bash
subtitle-translator translate-one
```

程序会按任务路径排序，选择第一个尚未完成、未超过重试次数且不存在 SRT 命名冲突的有效
任务。也可以传入 `extract.state.json` 中精确的 `source.relative_path` 来指定视频：

```bash
subtitle-translator translate-one "Tanks/Painting Panther.mp4"
```

两种方式都只创建或更新所选视频的翻译状态、内部字幕 JSON 和最终 SRT，不处理或修改其他任务。
它仍会执行正常的挂载、输入校验、任务锁、配置指纹和 SRT 命名冲突检查。找不到对应任务或
发现多个匹配任务时以启动错误退出。

参数必须是 `extract.state.json` 中 `source.relative_path` 的精确值，而不是绝对路径，也不是
只包含文件名的模糊匹配。

翻译前会拒绝 `segments: []` 的空字幕：批量扫描或明确指定视频时记为 `input` 阶段失败，
不调用模型、不创建或覆盖译文 JSON/SRT；批量扫描继续处理后续任务。
自动选择单个任务时会记录警告并跳过空字幕，选择下一个有效任务；没有有效任务则报错退出。
API 对空字幕返回 HTTP 422。该检查属于翻译入口规则，源字幕的共享格式不变。

## 挂载与输出

程序启动时会先确认 `/home/simon/modeling-video` 已挂载且实际可写。默认按照
`.env.example` 将 Windows 的 `Y:\模型制作视频` 以 `drvfs,rw` 挂载到该目录；未挂载时
会调用 `sudo mount`，终端可能要求输入 sudo 密码。挂载或写权限检查失败时程序以退出码
2 结束，不扫描任务，也不调用 LLM。将
`SUBTITLE_TRANSLATOR_MEDIA_MOUNT_SOURCE` 留空可禁用自动挂载，但配置的媒体根目录仍须
存在且可写。

翻译结果保存在 `/home/simon/subtitle-output/jobs/<分片>/<job_id>/`：

```text
translate.zh-CN.state.json
zh-CN.subtitle.json
```

最终 SRT 发布到视频所在目录，例如：

```text
/home/simon/modeling-video/Tanks/Painting Panther.mp4
/home/simon/modeling-video/Tanks/Painting Panther.srt
```

相同原文和翻译配置再次运行时会跳过；若内部翻译 JSON 有效、满足当前术语要求（或问题已记录）而 SRT 发布失败，下次只重试
发布，不再次调用 LLM。程序不会覆盖来源不明或被用户修改过的 SRT。

批处理默认读取纳入版本控制的 `config/glossary.json`。正式格式是版本化 UTF-8 JSON：

```json
{
  "version": 1,
  "terms": [
    {
      "source": "weathering",
      "target": "旧化",
      "aliases": ["weathered", "weathering effects"],
      "case_sensitive": false,
      "enforcement": "required",
      "accepted_targets": ["做旧"],
      "usage": "模型表面模拟磨损、积尘等使用痕迹的技法"
    }
  ]
}
```

仍可读取旧的 `{"weathering":"旧化"}` 扁平对象。使用下列命令可安全维护或迁移术语表；
这些命令不检查媒体挂载、不调用模型，也不修改任务状态：

```bash
subtitle-translator glossary list
subtitle-translator glossary set "weathering" "旧化"
subtitle-translator glossary set "base" "地台" --enforcement preferred
subtitle-translator glossary remove "weathering"
subtitle-translator glossary validate
subtitle-translator glossary import terms.json
```

`enforcement` 可设为 `required` 或 `preferred`，省略时默认为 `required`。
每条字幕只携带该片段实际命中的术语，并将等级和 `usage` 一起发送给模型：

- `required`：要求出现 `target` 或 `accepted_targets` 中任一允许译文，适用于含义明确的专业短语。
- `preferred`：仅在符合专业词义时优先使用指定译文；其他含义按上下文翻译，不触发本地术语修复。
- `accepted_targets`：默认空列表，允许的其他译文；示例中的“做旧”可以满足“旧化”的要求。
- `usage`：可选的非空词义说明，用于模型提示，不是本地语义判定器。
- `aliases`：明确列出复数或其他拼写，例如 `Road wheel` 的 `Road wheels`。

匹配默认忽略大小写，将连续空白、普通连字符及 Unicode 连字符（U+2010、U+2011）视为等价分隔符，
同一位置优先匹配最长短语。不会跨字幕片段拼接短语，也不会自动猜测词形。
`Wash`、`Track`、`Base` 等多义单词在默认词表中作为建议；本地硬校验无法判断词义，
因此不要仅因添加了 `usage` 就将多义单词设为 `required`。
新增字段可直接编辑 JSON 或通过 `glossary import` 导入，再执行 `glossary validate`。
`glossary set` 更新现有术语时保留别名、允许译文、词义说明和未显式指定的等级。

若响应按原顺序漏掉部分 ID、译文为空、缺少 `text`，或未满足必需术语要求，只修复失败片段。
术语修复会附带原译文和缺少的术语原因；自动修复一次后仍不满足术语要求时，保留修复后的译文，
记录警告并继续后续翻译和字幕发布。新增、重复、重排 ID 或修复后仍缺段、空译文等结构问题仍会失败。
术语验收只检查允许译文是否出现，不能保证整句语义、数字或否定关系正确。

翻译复用采用两个指纹：

- `profile.fingerprint`：源词、别名、首选译文、词义说明、模型、提示词版本等翻译依据。
  这些内容或原文变化后，下次扫描重新翻译。
- `validation_fingerprint`：完整术语配置及验收规则版本。只调整等级或允许译文时，翻译指纹不变，
  已有译文按新规则复验；合格则只更新状态，保留 JSON 和 SRT，不调用模型。
  不合格则仅修复对应片段，合并后重新验收，原子保存及发布。规则变化后重新计算任务重试次数。

等级和允许译文确实会影响模型输入；允许复用经过复验的结果是明确的缓存策略，
不表示模型输入相同。旧状态缺少验收指纹时仍可读取，并在持锁处理时复验。
`validation_fingerprint` 在 processing/failed 状态中表示本次尝试的规则；只有 complete 状态表示整体完成验收及发布。

每个成功批次都会原子保存到 `translate.<locale>.progress.json`。恢复时先复验并按需修复已保存片段，
再继续未完成批次。修复完成一个批次后保存进度，即使后续修复中断也可继续复用。
进度中的验收指纹记录保存时的规则，不替代恢复时逐片段检查。原文或翻译依据变化时不复用旧进度。
完整翻译 JSON 安全写入后删除进度文件。仅导出重试也必须先通过当前术语验收，或已有匹配当前规则的复核问题记录。
接口、结构或文件写入失败仍保留旧 JSON/SRT，状态记为 failed；用户修改过的 SRT 仍按已有保护规则拒绝覆盖。
仅术语不一致且已记录复核问题的结果可以完成和发布。

未解决的术语问题集中保存在 `SUBTITLE_TRANSLATOR_DATA_DIR/translation-review.json`
（默认 `/home/simon/subtitle-output/translation-review.json`）。CLI 和 API 使用同一记录机制，
首次出现未解决问题时创建文件。每条记录包含视频路径、片段 ID、起止秒数、原文、初译、修复后译文、
缺少的术语及允许译法、模型、源文和术语规则指纹、记录时间。
可在 `suggested_translation` 中填写建议译文，在 `notes` 中填写备注，并用 `status` 标记
`pending` 或 `resolved`；这些人工字段会在后续追加时保留，**填写记录不会自动改写字幕**。

同一源文、术语规则、模型、片段和最终译文的问题只记录一次。中断续传、已完成任务扫描、仅导出重试
均复用已记录的容错结果，不反复调用模型修复。术语规则变化后重新检查；原文或译文变化会形成新的记录。
问题文件保留历史记录，后续修正不会删除旧问题。写入使用文件锁及原子替换，多任务不会互相覆盖；
问题记录无法保存时任务仍失败，避免未记录问题却静默发布。升级前因 `GlossaryComplianceError`
达到任务重试上限的任务也可以按新规则继续。

本次升级将提示词版本从 3 提升到 4，因此旧版本任务在下次扫描时会重新翻译。
升级后的等级及允许译文调整走上述复验流程，不会因此整段视频重新翻译。

## 可选 API

    subtitle-translator api

API 默认监听 http://127.0.0.1:8012，交互文档位于 `/docs`。

## API 示例

    curl -X POST http://127.0.0.1:8012/v1/translations \
      -H 'Content-Type: application/json' \
      -d '{
        "document": {
          "schema_version": "subtitle-document/v1",
          "media_file": "demo.mp4",
          "source_language": "en",
          "segments": [{"id": 0, "start": 0, "end": 2, "text": "Hello world"}]
        },
        "target_language": "zh-CN",
        "glossary": {"weathering": "旧化"}
      }'

API 请求同样固定使用 `deepseek-flash`。

## 测试方法

### 自动测试

默认测试全部使用临时目录、假客户端或 `httpx` 模拟传输，不访问 DeepSeek、不产生费用，
也不需要 GPU、SMB 挂载或提取端的 Qwen3-ASR 环境，不会修改真实任务、视频或 SRT：

```bash
cd /home/simon/ai/subtitle-translator/subtitle-translator
source .venv/bin/activate
pytest
```

可以按范围运行：

```bash
pytest tests/test_batch.py -q       # 扫描、跳过、重试、锁和安全发布
pytest tests/test_service.py -q     # 翻译分批及时间轴保持
pytest tests/test_llm_client.py -q  # DeepSeek 请求、响应和重试
pytest tests/test_glossary.py -q    # 术语表契约、匹配和 CLI
pytest tests/test_srt.py -q         # SRT 渲染和时间格式
pytest tests/test_mounting.py -q    # 挂载与写权限检查
pytest tests/test_main.py -q        # CLI、汇总和退出码
```

提交前同时执行静态检查和格式检查：

```bash
ruff check .
ruff format --check .
```

### DeepSeek 手工集成测试

该测试会调用真实 DeepSeek API、发送字幕文本并产生费用，也会写入所选任务的翻译状态、
内部 JSON 和最终 SRT。只应在明确配置 API Key、确认账户余额和数据使用范围后，对专门准备
的测试视频执行，并先确认视频旁边没有需要保留的同名 SRT。

```bash
# 1. 确认官方模型列表
curl https://api.deepseek.com/models \
  -H "Authorization: Bearer $SUBTITLE_TRANSLATOR_LLM_API_KEY"

# 2. 精确选择一个已经完成提取的任务
subtitle-translator --log-level DEBUG translate-one "Tanks/Painting Panther.mp4"

# 3. 再运行一次；输入和配置未变化时应显示 skipped，且不再调用 LLM
subtitle-translator translate-one "Tanks/Painting Panther.mp4"
```

验收时检查以下内容：

- job 目录中的 `translate.zh-CN.state.json` 状态为 `complete`。
- `zh-CN.subtitle.json` 的片段数量、ID、顺序和时间轴与 `source.subtitle.json` 一致，只有文本
  和目标语言发生变化。
- 视频目录中生成同名 `.srt`，播放器能够正常显示中文和时间轴。
- 第二次运行汇总为 `skipped: 1`；改变词汇表或翻译配置后会重新翻译。

### API 手工测试

在一个终端启动服务：

```bash
subtitle-translator api
```

在另一个终端检查健康状态并发送 README 上面的示例请求：

```bash
curl http://127.0.0.1:8012/health
curl http://127.0.0.1:8012/docs
```

API 测试只验证单个 JSON 文档的翻译接口；共享任务扫描、状态恢复和 SRT 发布应使用
`translate-one` 或 `scan` 验证。

### 两端端到端测试

1. 将一个短测试视频放入提取端配置的媒体目录。
2. 在 `subtitle-extractor` 仓库运行 `subtitle-extractor`，确认对应 job 中生成完整的
   `source.subtitle.json`。
3. 在本仓库运行 `subtitle-translator translate-one "<媒体相对路径>"`。
4. 按上述验收项检查翻译状态、内部字幕 JSON 和视频旁边的 SRT。

完整的批处理状态、安全覆盖和故障恢复约定见
[`docs/BATCH_TRANSLATION_DESIGN.md`](docs/BATCH_TRANSLATION_DESIGN.md)。

## 字幕排版、异常报告与预览

SRT 默认每行最多约 24 个汉字宽度、每屏最多 2 行。全角字符计 1，半角字符计 0.5；
这是字符宽度估算，播放器字体、字号和窗口尺寸仍影响实际占用宽度。
程序优先在标点和单词边界换行，尽量保持数字及能放入一行的首选术语译文完整。
超过两行时拆成多屏，保留全部文字，并按每屏文字宽度分配原片段的时间。
分页时间属于估算，会在报告中标记 `estimated_page_timing`，不能替代语音对齐。
原始 `source.subtitle.json` 和译文 JSON 的片段 ID、数量、起止时间不会因为排版改变。

可通过以下配置调整：

```env
SUBTITLE_TRANSLATOR_SRT_LINE_WIDTH=24
SUBTITLE_TRANSLATOR_SRT_MAX_LINES=2
SUBTITLE_TRANSLATOR_QUALITY_MAX_DURATION=8
SUBTITLE_TRANSLATOR_QUALITY_MAX_READING_SPEED=12
```

持续超过 8 秒、阅读速度超过每秒 12 个汉字宽度、相邻时间重叠、连续重复字幕、
高度重复文字和相对原文明显膨胀的译文，会写入任务目录的
`translate.<locale>.quality.json`。报告包含问题代码、片段 ID 和起止秒数，
并关联原文/译文 SHA-256。此报告是启发式诊断，不代表已确认误识别或语义错误；
默认记录警告并允许发布，不自动删词，也不统一截短每条字幕的结束时间。
极端短到无法以毫秒表示的片段会拒绝导出。

只检查已有任务、生成本地预览，不调用模型、不挂载媒体、不改变任务状态：

```bash
subtitle-translator preview /path/to/jobs/ab/job_id --output-dir /tmp/subtitle-preview
```

输出目录必须尚不存在，且位于任务目录、共享数据目录和媒体目录之外。
输出为 `preview.srt` 和 `quality.json`；可以用播放器手动加载预览检查换行和同步。
该命令是只读检查入口，与会发布结果的 `translate-one` 分开。

导出采用独立的排版指纹，记录于状态 `presentation_fingerprint` 及
`export.layout_fingerprint`；`export.cue_count` 记录显示块数。
旧状态缺少这些可选字段时触发重新导出。只改排版或诊断阈值不会使翻译缓存失效，
已有译文符合当前术语规则或对应问题已记录时无需调用模型。仍会拒绝覆盖用户改动或来源不明的 SRT。

## 与抓取端的时间戳升级

抓取端改为词级时间戳，按停顿、标点、时长和字符数组句；缺失的单词结束时间采用有上限的
短时兜底，并受下一词开始时间和音频块边界限制，不再拖到整块音频末尾。
提取端使用 Silero VAD 在 45–75 秒内寻找人声间隙，使用 Qwen3-ASR 和 Qwen3-ForcedAligner 识别并对齐原文，同时检查低音量和重复识别。
纯音乐或实际重复讲话仍需要人工核对，不能仅凭文字自动判断。

双方保持 `subtitle-document/v1` 字段和共享路径不变。新抓取配置指纹包含断句规则版本和参数：
下次运行抓取批处理时，旧配置的任务将重新提取；重新提取成功后的源字幕变化会使对应翻译重新生成。
提取失败保留旧源文件，但状态为 failed，翻译端不会消费该失败任务。
仅运行翻译端可修复旧译文的排版，并生成质量报告，不能修复已有源字幕的错误语音时间或误识别。
本次开发没有启动生产批处理；需要重提取的任务应先结合预览报告确认。
