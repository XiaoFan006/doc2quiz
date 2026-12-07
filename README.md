# doc2quiz

把一段学习材料（课件、笔记、文章）变成**带答案解析的单选题**，可以限时作答并自动判分。

一个用于练手和作品集的小项目：Python + Streamlit + DeepSeek。

## 功能

- 📄 粘贴文本或上传 `.txt` / `.md` 文件
- ⚙️ 自选题量（3–10 题）和难度（简单 / 中等 / 困难）
- 🧠 通过 DeepSeek API 生成 4 选 1 单选题，每题附解析
- ✅ 作答后自动判分，逐题展示正确性、答案解析
- 🛡️ 对模型输出做容错解析：即使模型返回 Markdown 代码块或夹带解释文字，也能恢复出 JSON
- 🧪 核心逻辑有单元测试（离线运行，不消耗 API 额度）

## 截图

> 待补充（运行后截一张首页，一张作答结果页）

## 快速开始

需要 Python 3.10+。

```bash
git clone https://github.com/<你的用户名>/doc2quiz.git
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
│   └── quiz.py      # 截断、提示词、调用模型、JSON 容错解析
├── tests/
│   └── test_quiz.py # 离线单元测试
├── requirements.txt
├── .env.example
└── .gitignore
```

## 一些设计取舍

**为什么先截断文本？**
第一版只读取前 6000 个字符，控制调用成本、缩短响应时间。长讲义的完整处理（分段摘要再合并）放在 Roadmap 里。

**怎么保证模型稳定返回 JSON？**
两层防护：提示词里明确给出 JSON 模板并要求"只输出 JSON"；解析时再做三层兜底——直接 `json.loads` → 提取 Markdown 代码块 → 截取第一个 `{` 到最后一个 `}` 之间的内容。校验阶段还会丢弃选项数不为 4、答案越界的坏题，而不是让整个页面崩掉。

**为什么用 OpenAI SDK 调 DeepSeek？**
DeepSeek 提供 OpenAI 兼容接口，只需要改 `base_url`，以后换供应商也不用动业务代码。

## Roadmap

- [ ] 支持 PDF 上传（PyMuPDF 提取文本）
- [ ] 支持网页链接输入
- [ ] 长文档分段：逐段生成后再合并，避免截断丢失内容
- [ ] 一次生成后让模型自检答案，标记可疑题目
- [ ] 支持判断题、多选题
- [ ] 部署到 Streamlit Community Cloud

## License

MIT
