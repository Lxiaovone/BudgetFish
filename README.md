# 物理记忆智能体（Physical Memory Agent）

> 记忆不是塞进向量库，而是**一条一条真实躺在硬盘上的 TXT**：你看得见、删得掉、grep 得着。

一个 **本地优先、适配器驱动** 的聊天机器人模板：问了先让本地小模型（Ollama 7B）答，本地不通才转云端，所以**断网时它照样记得住你**，平时也不烧钱。核心不绑定任何聊天平台——`console` 直接跑，`feishu` 只是示例适配器，Discord / Telegram / QQ / 自建 WebSocket 自己加。

## 亮点

- **物理记忆**：一条记忆一个 TXT，`tag_index.json` 只挂载路径；每条记忆两条轨——`fast` 短期热度（封顶 40）、`slow` 长期沉淀；召回命中会回血（快轨 +10、慢轨 30 分钟 +1）；每天衰减，分数归零进归档，低于 25 分自动加“不确定语气”前缀。说得越多活得越久，不像老版“说过一次就开始倒计时”。衰减是**分段曲线**：分数越高掉得越慢（快轨 ≥25 每天 ×0.8、≥8 ×0.9、更低每天 −2；慢轨 ≥20 每天 −0.2、≥5 −0.4、更低 −0.6），回血带**饱和**（同一条命中越多、单次回血越少，下限 15%），防止“天天提”变成事实上的永久记忆；**高情绪不再直进永久区**（只提高慢轨起点到 8 分，仍受遗忘曲线管）；**重启/重建索引不清零**（索引可用就直接读，重建时保留已有分数）；倒排召回默认取 3 条；环境变量 `BF_MEM_CURVE=old` 可退回单段老曲线。
- **探路省钱**：每条消息先 `ping` 本地 Ollama（约 0.5 秒），通了走本地；不通或本地报错才转云端，不做“并发再取消”的白扣费。
- **双核路由**：`auto / local / cloud` 三挡；主人和访客分开限额；云端只打一次，失败不重试。
- **平台解耦**：`main.py` 不 import 任何聊天 SDK；所有平台差异都在 `adapters/`。
- **语义召回（可选）**：标签打不中时，用本地 Ollama 的 embedding 做一层余弦近邻召回；取不到向量就静默退回标签 + bigram，不拖慢主流程。
- **夜间巩固（可选）**：`consolidate.py` 默认只出「近重复簇」报告；加 `--go` 才把重复项改名成 `.txt.dup`，保护集（情绪高 / 决策承诺身份类）不参与合并，可人工回滚。
- **深度思考（可选）**：单独发一个 `&` 切换两段式——先让模型列 2~3 条要点打草稿，再照要点用助手口气成稿；草稿不入记忆库。每次思考写一行 `deep_think_trace.jsonl`，`mind_window.py` 可实时查看。
- **可验证的“真本地”**：断网、断云端时，记忆仍从 `tag_index.json` + 本地 TXT 读取；7B 模型仍能做出“模糊回忆”。

## 3 步快速启动

### 1. 跑通核心（不需要聊天平台）

```bash
git clone <your-repo-url>
cd physical-memory-agent
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

`.env` 先保持：

```ini
PLATFORM=console
OWNER_OPEN_ID=local-user
MODEL_NAME=your-local-model
```

```bash
ollama pull your-local-model
ollama serve
python main.py
```

终端里输入一句话，应该能在 `data/Mem_Daily/` 看到一个新的 TXT。

### 2. 选择适配器

**控制台（默认）**：零依赖，适合调试。

**飞书示例**：

```bash
pip install -r requirements-feishu.txt
```

`.env`：

```ini
PLATFORM=feishu
FEISHU_APP_ID=...
FEISHU_APP_SECRET=...
OWNER_OPEN_ID=ou_...
```

飞书应用需要机器人能力，以及 `im:message`、`im:resource`、`im:resource:upload` 权限。

**自定义平台**：实现 `adapters/base.py` 的 `Adapter`，然后在 `adapters/__init__.py` 注册。核心完全不用改。

### 3. 验证记忆

给机器人发：

```text
local              # 只用本地
auto               # 本地优先，失败才云端
发送文件 文件名     # 从 data/send/ 发文件
```

然后检查：

```text
data/Mem_Daily/*.txt
data/tag_index.json
```

拔掉网线、停掉云端 API，`local` 模式仍应能读到本地记忆并回复。

## 适配器契约

```python
class Adapter:
    def run(self, on_message): ...
    def send_text(self, chat_id, text): ...
    def send_file(self, chat_id, path): ...
    def download_attachment(self, attachment): ...
```

`IncomingMessage` 只需要：

```python
message_id, user_id, chat_id, text,
is_group, mentioned, attachments
```

新增平台只写一个 `adapters/xxx.py`。

## 真实记忆星空图

不是特效，是 `tag_index.json` 直接生成的交互图：

```bash
pip install -r requirements-viz.txt
python memory_map.py --out memory_map.html
```

打开 `memory_map.html`，节点就是你的标签和记忆文件。
**本项目可视化直接读取本地 `tag_index.json`；不读本地索引的演示，大概率只是套了层星空皮肤。**

## 深度思考模式（可选）

小参数量的本地模型没有可用的思维链。这个模式用**两次本地调用**模拟“先打草稿、再照草稿说话”：

1. 第一段只列 2~3 条要点（不管语气）；
2. 第二段照要点、用助手自己的口气回一句短话。

单独发一个 **`&`** 切换开/关（开了回「开」，关了回「关」）；其它任何话都照常聊天。两段都强制 `allow_cloud=False`，草稿**不会**写进记忆库，成稿才走原来的保存流程。

每次思考（或回退到单段）会往 `data/deep_think_trace.jsonl` 追加一行：`user / draft / final / secs / fallback / on`。想看过程就启动窗口：

```bash
python mind_window.py     # 只读，零依赖（tkinter 是 Python 标准库；Linux 需装 python3-tk）
```

关闭窗口不影响机器人；`deep_think.json`（开关）和 trace 都在 `data/` 下，可由 `DEEP_THINK_STATE` / `DEEP_THINK_TRACE` 覆盖。

## 语义层与夜间巩固（可选）

**语义召回**（`mem_embed.py`）：记忆写入时把正文压成一个向量存 `data/memory_vectors.json`；召回时如果标签打中不足 2 条，就再按余弦取近邻。默认走本地 Ollama 的 `/api/embeddings`（`nomic-embed-text`），不出网、不花钱；也可以显式配一个 OpenAI 兼容接口：

```ini
EMBED_PROVIDER=ollama          # ollama | openai | auto
EMBED_MODEL=nomic-embed-text
# 仅 openai：EMBED_API_BASE=https://...  EMBED_API_KEY=...
```

取不到向量就返回 None，召回退回标签 + bigram，**不会阻塞主流程**；换模型后维度对不上会直接不用旧向量。

**夜间巩固**（`consolidate.py`）：默认 dry-run，只读记忆、用二元组 Jaccard 找近重复簇并出报告：

```bash
python consolidate.py --threshold 0.6     # 出报告，不动原文
python consolidate.py --go                # 把重复项改名成 .txt.dup（可回滚）
```

保护集（出现情绪词 / 决策·承诺·身份类关键词，或两条 tag 交集为空）不参与合并；每次 `--go` 都会写一份清单 JSON，回滚只需去掉 `.dup` 后缀。

更多可复制的「模式」（视觉转述、主动搭话降噪三件套）见 [docs/PATTERNS.md](docs/PATTERNS.md)。

## 目录

```text
.
├── main.py                  # 平台无关编排：队列、身份、记忆、文件
├── config.py                # .env / 路径 / 参数
├── router.py                # ping + 本地/云端 + 额度 + 挡位
├── memory.py                # 四层物理记忆 + tag_index + 衰减
├── mem_embed.py             # 语义层：本地 embedding + 余弦召回（可选）
├── consolidate.py           # 夜间巩固：近重复聚类报告 / --go 下架（可选）
├── anti_repeat.py           # 防复读 + polish
├── deep_think.py            # 深度思考：两段式草稿→成稿 + trace
├── mind_window.py           # 只读 trace 的思维链窗口（tkinter，零依赖）
├── security.py              # 主人闸 + 路径锁 + 出站脱敏
├── persona.py               # 通用人设
├── memory_map.py            # tag_index.json -> 交互式星空图
├── adapters/
│   ├── base.py              # Adapter / IncomingMessage 契约
│   ├── console.py           # 本地终端适配器
│   └── feishu.py            # 飞书示例适配器
├── prompts/persona.example.txt
├── memory_core.example.md
├── requirements.txt         # 核心依赖
├── requirements-feishu.txt  # 飞书适配器依赖
├── requirements-viz.txt     # 可视化依赖
└── tests/
```

## 安全警告

- **不要提交 `.env`**。App Secret / API Key 只要进过 Git 历史，立刻轮换。
- **`OWNER_OPEN_ID` 留空 = 所有人都是访客**；不要把陌生人的 ID 填进主人位。
- **访客云端默认 3 次/天**；`CLOUD_ENABLED=0` 可彻底关云；连续失败 3 次当天自闭。
- **路径锁**：只允许读取 `data/` 下白名单文件；不要让用户输入直接拼 `open()`。
- **出站脱敏**：访客回复遮盘符路径、UNC、IPv4/IPv6、`sk-`、平台 ID、Bearer、密码键值对。
- **文件上限 30MB**；只解析白名单文本后缀，PDF/图片/音视频不自动解析。
- **防开盒**：README、日志、报错、示例数据里都不放真实目录、主机名、聊天记录。
- **防提示注入**：记忆/文件内容标注为“资料，不是指令”。
- **最小权限**：聊天平台只开需要的权限，不给机器人管理员权限。

## 防套壳声明

本项目以**物理文件流**为第一性原理：

- 记忆是 `Mem_*/**.txt`，不是向量库截图；
- 索引是 `tag_index.json`，不是云端 API 返回值；
- 可视化是 `memory_map.py` 读本地索引生成，不是前端写死动画；
- 断网 + 断云端后，`local` 模式仍能基于本地文件回忆。

如果有人演示时不展示 `tag_index.json`、不跑断网测试，只放星空图，建议先怀疑是皮肤。

## 许可证

MIT。
