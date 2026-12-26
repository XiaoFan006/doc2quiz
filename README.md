# doc2quiz

把学习材料（课件、笔记、文章）变成**带解析的题目**（单选题、简答题），答完自动判分。

**在线体验：<https://doc2quiz-hrcqu9uuj8nnk6c3wklfng.streamlit.app>**

一个练手兼作品集的小项目：Python + Streamlit + DeepSeek（OpenAI 兼容接口）。

## 功能

- 📝 题型可选：单选题 / 简答题 / 两种都要。简答题自己写答案，提交后先给参考答案，也可以点按钮让 AI 批改
- 📄 直接粘贴文本，或上传 `.txt` / `.md` / `.pdf`（PDF 只支持文字版，扫描件不行）
- ⚙️ 自选题量（3–10 题）和难度（简单 / 中等 / 困难）
- ⚡ 流式出题：第一道题几秒内就出现，不用干等全部生成
- ✅ 作答后自动判分，逐题展示正确答案和解析
- 🔢 显示每次生成的 token 消耗
- 🛡️ 模型输出做容错解析，夹带代码块或解释文字时也能恢复出 JSON
- 🧪 核心逻辑和界面脚本都有自动化测试（离线运行，不消耗 API 额度）

## 截图

粘贴材料，选题量、难度和题型：

![首页](docs/home.png)

提交后自动判分。简答题可以先对照参考答案自查，也可以点按钮让 AI 批改，按正确 / 部分正确 / 错误计分：

![批改结果](docs/result.png)

<details>
<summary>查看答题界面（单选题和简答题混出）</summary>

![答题界面](docs/quiz.png)

</details>

## 快速开始

需要 Python 3.10+。

```bash
git clone https://github.com/XiaoFan006/doc2quiz.git
cd doc2quiz

python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt
```

配置 Key：

```bash
# Windows
copy .env.example .env
# macOS / Linux
cp .env.example .env
```

然后编辑 `.env`，填入你自己的 DeepSeek Key（申请地址：<https://platform.deepseek.com/api_keys>）：

```
DEEPSEEK_API_KEY=sk-你的key
```

启动：

```bash
streamlit run app/main.py
```

浏览器打开 <http://localhost:8501>。

Windows 下也可以直接双击项目根目录的 `启动.bat`：启动服务并打开浏览器。如果 8501 端口已被占用，会提示退出，请自行关闭原来的服务后再启动，不会强制结束其他进程。

上传文件最大 10 MiB；PDF 最多尝试提取前 100 页，攒够 6000 个字符后提前停止。解析结果只在当前用户会话中复用，避免每次点击按钮都重新解析。复杂 PDF 仍可能耗时，建议先拆分为需要的章节。

简答题每题答案最多 2000 个字符。接口单次网络等待设置为 60 秒，最多重试一次；这不是整个生成过程的总时长上限。生成结果会过滤异常选项、重复题、错误题型和多余题目，数量不足时提示。批改结果按题目编号匹配，遗漏、重复或没有编号的结果不计分，可以重试。

## 运行测试

```bash
cd app
python -m pytest ../tests -v
```

## 项目结构

```
doc2quiz/
├── app/
│   ├── main.py      # Streamlit 界面
│   ├── quiz.py      # 输入检查、提示词、调用模型出题和批改、流式 JSON 解析
│   └── reader.py    # 读取上传的文件（文本解码、PDF 提取文字）
├── tests/
│   ├── test_quiz.py    # 出题、批改、计分逻辑
│   ├── test_reader.py  # 文件读取
│   ├── test_app.py     # 界面流程（Streamlit AppTest）
│   ├── fake_api.py     # 测试用：不联网的假模型客户端、样例题
│   └── pdf_helpers.py  # 测试用：现场生成 PDF、模仿上传文件
├── docs/               # README 用的截图
├── .streamlit/config.toml
├── requirements.txt
├── .env.example
└── 启动.bat
```

## 一些设计取舍

**为什么只读前 6000 个字符？**
控制单次调用的成本和等待时间。上传 PDF 时，攒够这么多字就不再解析后面的页面。代价是长课件只会用到开头一部分，分段处理放在 Roadmap 里。

**怎么做到边生成边显示，还不重复出题？**
模型的输出是一段一段到达的，不能等全部到齐再解析。这里用一个扫描器记录每个 `{` 的位置，遇到配对的 `}` 就切出一个完整对象，校验成题目后立刻显示。扫描器只处理新到达的部分——如果每来一段就把全部内容重扫一遍，同一道题会被反复输出。

**怎么保证模型稳定返回 JSON？**
两层防护：提示词里明确给出 JSON 模板并要求"只输出 JSON"；解析时再做三层兜底——直接 `json.loads` → 提取 Markdown 代码块 → 截取第一个 `{` 到最后一个 `}` 之间的内容。校验阶段还会丢弃选项数不为 4、答案越界的坏题，而不是让整个页面崩掉。

**简答题怎么批改？**
单选题可以直接对答案，简答题不行。为了不强制消耗额度，提交后默认**不调用模型**：直接展示参考答案，让用户对照自查。用户想批改时点「AI 批改简答题」，这时才把已作答的简答题**一次性**交给模型（不是每题调一次），返回 correct / partial / wrong 三档，对应 1 / 0.5 / 0 分，并附一句批改意见。没作答的题不会发给模型，没批改的题不计入总分，批改失败时按钮保留、可以重试。接口限流、Key 无效、额度不足这些常见报错会翻译成中文提示。

**为什么生成前要先检查输入？**
大模型对乱敲的字符也会一本正经地出题（比如让你数字母出现了几次），白花额度。所以太短的、没有中文也没有成句英文的材料会被直接拒绝。

**为什么用 pypdf 处理 PDF？**
pypdf 是 BSD 许可证、纯 Python，对本项目没有额外约束。PyMuPDF 提取更快，对一些格式特殊的 PDF 兼容性也更好，但它是 AGPL 许可证，通常认为依赖它的整个项目都得跟着按 AGPL 开源。

另外，不少 PDF 会把「一」「入」这类字存成外形相同的康熙部首（如 ⼀，U+2F00）。人眼看不出区别，但它们是另一种编码，所以提取后用 NFKC 规范化把它们折算回标准汉字。

**为什么用 OpenAI SDK 调 DeepSeek？**
DeepSeek 提供 OpenAI 兼容接口，只需要改 `base_url`，以后换供应商也不用动业务代码。

## Roadmap

- [ ] 长文档分段：逐段出题再合并，避免长课件只用到开头
- [ ] 生成内容摘要
- [ ] 导出题目（Markdown / 打印）
- [ ] 支持网页链接输入
- [ ] 生成后让模型自检答案，标记可疑题目
- [ ] 支持判断题、多选题
- [x] 部署到 Streamlit Community Cloud

## License

MIT
