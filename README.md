# 铃窗 · 中小学课间铃静默时段跟踪

青梧学校东校区的值班员分别维护标准日和短课日。没有听见响铃时，原流程易混淆考试静默、记录缺失和柜端时刻问题，历史记录也常跨日型比较。本服务将两个日型分开学习，综合最新听证、公告和柜端纸件签发校内修订请求。阈值与观测皆为合成演示。

| 角色 | 工作 |
|---|---|
| operator | 建听证日、登听证、提交时序复核与柜端修订 |
| admin | 管理静默、独立核准修订、归档历史 |
| viewer | 查看日表、公告、复核和批准记录 |

1. 08:00 东校启用 `QW-STD`，纸表 `PRINT-QW-STD`。
2. 08:05 值班记 08:00 第一铃已经响过。
3. 08:40 课间静默，记录听证。
4. 08:55 宣布考试静默至 09:05。
5. 09:10 跑 Markov 监查，发现 08:40 缺响，09:00 静默受保护。
6. 09:15 核实活动纸件号，提交修订请求。
7. 09:20 第二值班主管核准，交校内维修记录。

seed 提供两个日型各 14 日历史。完整并已处理请求的新增日期可执行归档，用作后续模型学习。

## 启动及接口

```sh
cp .env.example .env
docker compose config --quiet
docker compose up -d --build --wait
docker compose exec -T backend python -m scripts.seed_demo
```

用 `docker compose port gateway 80` 查网关，`GET /health` 检查服务，`GET /openapi.json` 为契约。通过 `POST /auth/login` 传 `username`、`password` 获取 Bearer Token。演示账号 `admin`、`operator`、`viewer` 的密码为 `admin-wangxu-demo`、`operator-wangxu-demo`、`viewer-wangxu-demo`。

查看 `GET /school-timetables`，`POST /bell-days` 开当天案卷。值班录 `/bell-days/{code}/observations`，管理员登记 `/silence`。通过 `/monitor-runs` 计算，`GET /jobs/{id}` 查分类，`/change-requests` 提交后由管理员使用 `/bell-change-requests/{code}/approval` 核准。 `/bell-days/{code}/archive` 可归档结果。

| 部件 | 用途 |
|---|---|
| Python 3.12 / FastAPI | 校内节点、权限及案卷 |
| Python Counter | 离散 Markov 条件概率 |
| PostgreSQL | 日型、听证、模型作业和修订单 |
| Redis | worker 心跳 |
| Nginx / Docker Compose | 网关和五服务管理 |

`.env.example` 含数据库、令牌、端口和种子控制。首次可覆写 `DEMO_ADMIN_PASSWORD`、`DEMO_OPERATOR_PASSWORD`、`DEMO_VIEWER_PASSWORD`，关闭 demo 用 `SEED_DEMO=false`。本机在 `backend/` 安装依赖后，设置 `DATABASE_URL`、`REDIS_URL`、`JWT_SECRET`、`PROJECT_ID`，运行 `uvicorn main:app` 和 `python -m core.queue_worker`。

## 模型

以当前计划用途与上一听证类别为条件，学习响铃、静默、晚响的转移概率。训练只纳入同校同日型的早期记录，受公告保护的静默从观测标签剔除。采用加一平滑及按用途回退，输出分段概率、训练摘要和保护告知。修订时复核新鲜现场签条、上一槽状态与实际纸件号。

`backend/domain/` 含日表、历史、监查、静默保护和修订。模式枚举 `Heard`、`SilenceReason` 在 `domain/contracts.py` 和迁移 020。MIT License，见 [LICENSE](LICENSE)。

## 目录结构

```text
├── backend/                       FastAPI 应用、业务处理和后台任务
│   ├── main.py                    应用入口，注册 API 路由并在启动时执行数据库迁移
│   ├── Dockerfile                 构建 API 和 worker 共用的 Python 镜像
│   ├── requirements.txt           Python 依赖清单
│   ├── core/                      运行配置、权限、数据库、审计与任务队列
│   │   ├── config.py              读取数据库、Redis 和应用运行配置
│   │   ├── auth_routes.py         登录和身份查询接口
│   │   ├── jobs.py                后台任务入队与状态查询
│   │   └── queue_worker.py        从 PostgreSQL 取任务，执行后记录结果并更新 Redis 心跳
│   ├── domain/                    课间铃时刻表、静默公告、听证筛查和修订申请
│   │   ├── routes.py              业务 API 的路由入口
│   │   ├── silence_calendar.py    登记考试等计划静默时段
│   │   ├── markov_transitions.py  按日型学习铃声状态转移
│   │   ├── missing_bells.py       依据听证筛查缺失铃声
│   │   ├── request_approval.py    处理修订请求的复核与核准
│   │   ├── tasks.py               为 worker 注册本项目的异步任务
│   │   └── seed.py                准备业务演示数据
│   ├── migrations/                按编号执行的 PostgreSQL 迁移，覆盖校历时刻表、听证记录和铃时修订
│   │   └── 001_core.sql           创建账号、审计事件和任务队列表
│   └── scripts/                   演示环境初始化命令
│       └── seed_demo.py           初始化演示账号并导入业务样例
├── gateway/                       Nginx 网关配置
│   └── default.conf               转发 HTTP 请求到 API，并限制登录频率
├── .env.example                   本地启动所需的环境变量示例
└── docker-compose.yml             编排网关、API、worker、PostgreSQL 与 Redis
```
