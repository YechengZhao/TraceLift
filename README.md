# TraceLift 3.0 · A/B 实验异常调查助手

支付页改版后，整体转化率从 13.30% 升到 16.60%，老客、回流用户、新客却全部下降。把两组人群占比调成一样，新版还领先吗？示例里差值变为 −1.35 个百分点。系统记录统计步骤、找出可复查的资料，再提示你查哪些日志。分层发生在实验之后时，不能据此判定改版造成了损失。

[统计工具](app/services/tools.py) · [Agent 工作流](app/services/agent.py) · [检索与重排](app/services/ranking.py) · [评测与复现](docs/评测与复现.md)

默认模式无需模型 API 密钥。可选择由 LangGraph 编排工具调用，统计计算由 Python 执行。检索结合 BM25 和本地 BGE 向量，报告保留引用与分析轨迹。评测使用合成实验数据。

## 在 Windows 上体验

1. 打开项目根目录。停止旧服务，确认本机装有 CPython 3.12 x64。不要复制旧虚拟环境或数据库。
2. 双击 `start.bat`。脚本在本目录建虚拟环境，首次运行需联网安装依赖，启动后保留窗口。访问 [工作台](http://127.0.0.1:8018)，注册演示账号。新数据库为 `data/tracelift-v3.db`，旧数据不会自动迁入。默认随机签名密钥，重启后需重新登录。
3. 打开示例调查，在「人群对比」切到流量占比。点击诊断中的证据编号，展开手册原文。看清哪些是计算结果，哪些是尚待核查的解释。
4. 在「知识库」导入 `examples/渠道复盘.md`。搜索“老用户收到短信后大量回访”，轮换标签、BM25、向量、融合与重排策略。选同一风险标签比较排名。上传的文档只对当前账号检索。
5. 在工作台点「人工复核」，确认结论，在「可复用经验」里写“短信召回集中投给老客，复核投放名单与分桶时间”。再「调整重跑」，填入短信召回背景，查看新调查里来自手册、文件与历史案例的证据。复核私有备注不进入检索文本。
6. 「评测」页展示随包合成测试快照。双击 `verify.bat` 会重算快照、跑测试、重新执行本地检索和故障实验，输出在 `data/*-repeat.json`。它不会自动覆盖快照，也不会下载生成模型或自动压测。

若提示解释器不匹配，用 `py -0p` 检查 Python。若提示 DLL 加载失败，请检查 x64 Visual C++ 运行库。若启动后仍为老界面，检查旧服务和浏览器缓存。向量不可用时查询会提示降级，文档导入会停止。开发调试可显式设置 `TL_EMBEDDING=off`。支持可复制文本的 PDF（最多 30 页）、UTF-8 Markdown 和 TXT，每个文件至多 2 MB、3 万字符和 128 个片段。移除文件后历史调查仍保留当次引用快照。只用脱敏实验数据和可信文档。

## 选哪种运行方式

| 选择 | 运行内容 | 需要的额外配置 |
|---|---|---|
| 双击启动 | SQLite、进程内任务、七个统计工具、本地 BGE 向量、规则诊断 | 无 |
| 仅收尾诊断 | 统计路径由程序决定，模型最后读证据，生成可检验解释 | 兼容工具调用的模型服务 |
| 逐轮选择工具 | LangGraph 在允许范围内让模型选工具，必要时补查一次 | 同上 |
| 队列部署 | MySQL、Redis、Celery Worker 和定时巡检 | Docker Compose 或单独搭建 |

Linux 环境可用 Python 3.12 新建虚拟环境，执行 `python -m pip install -r requirements-dev.txt` 和 `python run.py`。Docker 模式先执行 `python scripts/init_env.py`，再运行 `docker compose up --build`，勿同时占用 8018。密钥在本地 .env 中，不要提交。关闭用 `docker compose down`。测试环境为 Linux，当前源码版未在原生 Windows 或 MySQL Compose 环境完成实机验证。

## 可选的本地生成模型

仓库包含 BGE 编码器。Qwen GGUF 和 llama-cpp-python 单独安装，可能需要本机 C++ 编译工具、CMake 和网络。下面的命令在项目根目录 PowerShell 执行。先停止已有应用。

```powershell
py -3.12 -m venv .model-env
.\.model-env\Scripts\python.exe -m pip install -r requirements-local-model.txt
.\.model-env\Scripts\python.exe scripts/download_model.py
$env:TL_GGUF = "$PWD\data\qwen.gguf"
.\.model-env\Scripts\python.exe scripts/local_model.py
```

在第二个窗口设置模型，执行已完成首次安装的启动脚本。

```powershell
$env:TL_BASE_URL = "http://127.0.0.1:8091/v1"
$env:TL_MODEL = "qwen2.5-0.5b-q4"
$env:TL_TIMEOUT = "60"
.\start.bat
```

每次新调查明确选择模式。若改用外部模型服务，配置 HTTPS 的 `TL_BASE_URL`、`TL_MODEL` 与 `TL_API_KEY`。模型模式默认发送移除人群名的统计观测、目标和公共手册片段。仅选中分享时，才允许发送背景与命中的个人文档和复盘内容。请核对服务地址与内容授权。模型只能提供核查建议，最终风险由程序判断。

## 阅读顺序与来源

- [评测与复现](docs/评测与复现.md) 包含对照、分母及失败样例。
- [按一次调查读代码](docs/架构与设计.md) 介绍代码入口和设计取舍。
- 沿用原项目的分层结构，早期参考 [Folio](https://github.com/idkhgxyy/fastapi_starter)。[LangGraph](https://github.com/langchain-ai/langgraph) 用于图编排。内置手册、案例和评测问题均为教学用合成内容。
- 向量模型来自 [BAAI/bge-small-zh-v1.5](https://huggingface.co/BAAI/bge-small-zh-v1.5)，采用 [Xenova ONNX 转换版](https://huggingface.co/Xenova/bge-small-zh-v1.5/tree/75c43b069aac4d136ba6bc1122f995fedcfd2781) 的 onnx/model_quantized.onnx 和 tokenizer.json。保留 `app/encoder/LICENSE`，文件哈希见 `embedding.py`。可选 [Qwen2.5 GGUF](https://huggingface.co/Qwen/Qwen2.5-0.5B-Instruct-GGUF) 的下载与哈希校验在 `scripts/download_model.py`。
