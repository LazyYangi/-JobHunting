# 本地职位采集工作台

一个运行在本机的 Python 职位采集工具，包含浏览器工作台和命令行采集器。支持职位详情、筛选、去重、SQLite 历史记录和 CSV / JSON 导出。

## 环境要求

- Python 3.10 或更新版本
- [uv](https://docs.astral.sh/uv/)
- 可访问职位接口的账号会话

## 本机运行

```bash
uv sync --locked
cp config.example.json config.json
cp matching.example.json matching.json
```

在 `config.json` 中填写当前会话的 `mpt` 和 `wt2`，再启动工作台：

```bash
uv run --locked panel.py --open
```

默认地址为 [http://127.0.0.1:8765/](http://127.0.0.1:8765/)。也可以双击 `启动面板.command`。命令行采集示例：

```bash
uv run main.py --page 1 --page-size 20 --limit 20 -o jobs.json
```

已有同名输出文件时命令行脚本不会覆盖。也可以用 `ZHIPIN_MPT` 和 `ZHIPIN_WT2` 环境变量提供会话值。

## Docker 运行

需要 Docker Engine 和 Compose。复制环境与匹配模板，填写 `.env` 中的凭证后启动：

```bash
cp .env.example .env
cp matching.example.json matching.json
docker compose up -d --build
```

打开 [http://127.0.0.1:8766/](http://127.0.0.1:8766/)。容器端口只映射到本机；8766 用来避开本机运行时的 8765。SQLite 数据保存在 Docker 命名卷 `panel_data`，重建容器后仍会保留。

```bash
docker compose logs -f
docker compose down
```

执行 `docker compose down -v` 会同时删除命名卷中的采集数据库和历史记录。

## 匹配规则

匹配条件在本机的 `matching.json` 中配置，包括最低薪资、城市及权重、学历、最高经验年限、是否排除深度 AI 岗位和简历依据说明。修改文件后，匹配器会自动重新读取。仓库只包含通用模板 `matching.example.json`。

## 数据与凭证

- `config.json` 或 `.env`：本机账号会话凭证。
- `matching.json`：本机个人匹配偏好。
- `.panel/`：本机 SQLite 数据库、采集历史、沟通状态和日志。
- `jobs*.json`：命令行采集输出，可能包含完整职位描述。

以上本机文件均由 Git 忽略，不应提交或分享。工作台默认只监听本机地址。职位列表接口返回账号当前可见的职位流，城市和薪资筛选由本工具在本地执行；采集筛选不会改变平台推荐列表。

## 项目结构

```text
.
├── static/                  # 工作台页面、样式和脚本
├── tests/                   # 离线测试
├── docs/queries.sql         # 只读 SQLite 查询示例
├── main.py                  # HTTP 客户端和命令行入口
├── collector.py             # 采集与筛选流程
├── panel.py                 # Flask 工作台与 SQLite 持久化
├── matching.py              # 职位匹配规则引擎
├── contact.py               # 沟通状态和请求处理
├── schema.sql               # SQLite 视图和表结构
├── config.example.json      # 凭证模板
├── matching.example.json    # 匹配偏好模板
├── Dockerfile
└── compose.yaml
```

运行离线测试：

```bash
uv run --locked python -m unittest discover -s tests -v
```

职位服务的接口或响应格式可能变化。本项目是独立的本地客户端，与职位平台无隶属关系。
