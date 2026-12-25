# 轻量进销存系统

面向中小门店、小型仓库的库存管理后台。覆盖商品档案、出入库登记、库存预警、数据看板、流水导出、账号与操作日志，部署只需要一个 Python 进程和一个 SQLite 文件，不需要额外的数据库服务。

## 功能一览

| 模块 | 说明 |
| --- | --- |
| 登录与账号 | JWT 登录；管理员 / 库存员两种角色；连续登录失败锁定；账号禁用后令牌立即失效 |
| 商品与分类 | 商品档案增删改查，SKU 唯一；有库存的商品不可删除，只能停用 / 启用 |
| 出入库 | 入库、出库登记；库存不足时拒绝并回滚；流水记录变动前后库存 |
| 库存预警 | 库存不高于安全库存的商品自动标记，看板首页高亮展示 |
| 数据看板 | 商品数、库存量、库存金额、今日出入库、近 N 天趋势图、分类占比图 |
| 流水查询 | 按商品、类型、日期范围筛选，支持导出 CSV（Excel 可直接打开） |
| 操作日志 | 记录登录、商品变更、出入库、账号变更等操作，可按关键字检索 |

## 技术栈

- 后端：Python 3.9+、FastAPI、SQLite（标准库 `sqlite3`）
- 前端：原生 HTML / CSS / JavaScript 单页应用，无构建步骤，图表用 SVG 手绘
- 认证：JWT（PyJWT），密码使用 PBKDF2-SHA256 加盐哈希

## 快速开始

```bash
python -m venv .venv
# Windows
.venv\Scripts\activate
# macOS / Linux
source .venv/bin/activate

pip install -r requirements.txt

python -m app.seed     # 可选：清空并写入演示数据
python -m app.main     # 启动后访问 http://127.0.0.1:8000
```

演示账号：

| 角色 | 账号 | 密码 |
| --- | --- | --- |
| 管理员 | `admin` | `admin123` |
| 库存员 | `staff` | `staff123` |

交互式接口文档（Swagger）：启动后访问 http://127.0.0.1:8000/docs

## 运行测试

```bash
pytest -q
```

22 个用例，覆盖登录鉴权、角色权限、商品管理、库存事务、日期筛选与导出、统计接口、并行请求。

## 目录结构

```
inventory-system/
├── app/
│   ├── main.py          # 应用入口：注册路由、静态资源、初始化数据库
│   ├── config.py        # 配置（环境变量）
│   ├── database.py      # SQLite 连接、建表脚本、事务辅助
│   ├── models.py        # 接口出入参模型
│   ├── security.py      # 密码哈希、JWT 签发与校验
│   ├── deps.py          # 当前登录用户、角色校验依赖
│   ├── services.py      # 业务逻辑：库存事务、统计、分页、日志
│   ├── exceptions.py    # 统一异常与错误响应
│   ├── seed.py          # 演示数据
│   └── routers/         # 认证、商品、出入库、统计与日志
├── static/              # 前端页面（index.html / app.js / style.css）
├── tests/test_api.py    # 接口自动化测试
├── requirements.txt
└── 开发文档.md
```

## 环境变量

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `INVENTORY_DB_PATH` | `data/inventory.db` | 数据库文件路径 |
| `INVENTORY_SECRET_KEY` | 开发密钥 | JWT 签名密钥，**上线前必须修改** |
| `INVENTORY_TOKEN_EXPIRE_HOURS` | `8` | 登录令牌有效期（小时） |
| `INVENTORY_ADMIN_USERNAME` | `admin` | 首次启动创建的管理员账号 |
| `INVENTORY_ADMIN_PASSWORD` | `admin123` | 首次启动创建的管理员密码 |

需求分析、数据库设计、接口设计与关键实现见 [开发文档.md](开发文档.md)。
