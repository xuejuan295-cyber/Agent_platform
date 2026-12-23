# 智能体平台

一个可在本机运行的前后端一体应用。你可以自行配置 OpenAI 兼容模型，创建智能体，并与智能体对话。

## 功能

- 配置模型：显示名称、接口地址、API 密钥、模型 ID
- 调用 `POST {接口地址}/chat/completions`（OpenAI Chat Completions 格式）
- API 密钥只保存在服务器的 SQLite 数据库中，接口不会把密钥返回给浏览器，日志也不会记录密钥
- 创建和编辑智能体：名称、系统提示词、所用模型
- 与智能体对话；若接口支持流式输出，回复会逐步显示
- 模型配置、智能体和对话记录保存在 `data/platform.db`

## 环境

- Python 3.11 或更高版本
- Node.js 18 或更高版本（用于构建 Vue 3 前端）

## 运行

```bash
python3 -m pip install -r requirements.txt
npm install
npm run build
python3 -m backend.app
```

浏览器打开 [http://127.0.0.1:3000](http://127.0.0.1:3000)。

开发时可分别启动后端和前端：

```bash
python3 -m pip install -r requirements.txt
npm install
python3 -m backend.app
```

另开一个终端：

```bash
npm run dev
```

前端开发地址是 [http://127.0.0.1:5173](http://127.0.0.1:5173)，接口由后端 `3000` 端口提供。

## 添加 OpenAI 兼容接口

1. 打开「模型配置」
2. 填写：
   - **显示名称**：界面上看到的名字，例如 `OpenAI`
   - **接口地址**：兼容接口的根路径，需要包含版本前缀。平台会请求 `{接口地址}/chat/completions`
     - OpenAI：`https://api.openai.com/v1`
     - 其他兼容服务：按其文档填写，例如 `https://example.com/v1`
   - **API 密钥**：该服务的密钥。本地无鉴权服务可以留空
   - **模型 ID**：请求体里的 `model` 字段，例如 `gpt-4o-mini`
3. 保存后，到「智能体」里创建智能体并选择这个模型
4. 到「对话」页发送消息

编辑已保存的模型时，密钥输入框留空表示继续使用服务器上已保存的密钥。

## 本地模拟接口（可选）

如果暂时没有真实模型密钥，可以启动仓库自带的 OpenAI 兼容模拟服务：

```bash
python3 -m backend.mock_openai
```

模拟服务监听 `http://127.0.0.1:8787/v1`。在模型配置中填写：

- 显示名称：`本地模拟模型`
- 接口地址：`http://127.0.0.1:8787/v1`
- API 密钥：任意非空字符串，例如 `mock-key`
- 模型 ID：`mock-model`

然后执行前端构建并启动应用，或使用下面的命令同时启动模拟服务和应用（需已完成 `npm run build`）：

```bash
python3 scripts/demo.py
```

## 技术栈

- 前端：Vue 3 + Vite
- 后端：Python（FastAPI）
- 数据库：SQLite
