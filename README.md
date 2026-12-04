# 会员空间平台 · 隐私指引版本与同意记录接口

小程序会员空间的隐私合规底座：隐私指引多版本发布、未登录同意采集、登录后记录归属，以及**只追加**的同意留痕。

覆盖的四条验收标准：

| # | 验收标准 | 实现与证据 |
| --- | --- | --- |
| 1 | 发布 v1.1 后，已同意 v1.0 的用户 `need_reconsent=true` | 版本比较在 `app/privacy/versioning.py`，状态计算在 `app/privacy/service.py` 的 `build_consent_status`；`tests/test_consent_status.py`、`tests/test_versioning.py`，接口级证据 `docs/checks/api-smoke.log` |
| 2 | 提交未发布版本的同意返回 422 | `service.record_consent` 对 `status != published` 抛 `POLICY_VERSION_NOT_PUBLISHED`（422）；`tests/test_consent_submit.py` |
| 3 | 重复同意继续追加，模块内无 UPDATE/DELETE | 迁移内 `privacy_consent_reject_change()` 触发器 + 只插不改的服务层；`tests/test_append_only.py`、`scripts/scan_append_only.py`，输出 `docs/checks/append-only-scan.log` |
| 4 | 未登录记录经 `bind_consents_to_member` 后可按 `member_id` 查到 | 追加式绑定表 `privacy_consent_bindings`，读路径按会员或绑定集合取并集；`tests/test_bind.py`、`docs/checks/api-smoke.log` 中的 member view 段 |

## 技术栈

- Python 3.11+、FastAPI、Pydantic v2
- SQLAlchemy 2.x（同步 Session）
- Alembic：`alembic.ini` + `migrations/versions/0001_privacy_consent.py`
- PostgreSQL 16（生产目标库同时启用 pgvector；本模块不存向量列，因此不依赖该扩展）
- Redis：可选，缓存当前指引渲染结果，缓存不可用时自动回退到数据库

依赖版本见 `requirements.txt` 与 `requirements-dev.txt`。

## 目录结构

```
app/
  main.py                 ASGI 入口、异常处理器、/healthz
  config.py               环境变量配置（DATABASE_URL 缺失即报错，绝不回退 SQLite）
  db.py                   引擎与会话
  cache.py                可选 Redis 缓存（fail-open）
  iam_stub.py             S2-IAM / code2session 的本地替身、openid 签名凭据、身份解析
  mini_auth.py            POST /api/mini/auth/openid-exchange（code 换签名凭据）
  markdown.py             Markdown → 白名单 HTML
  privacy/
    models.py             两张业务表 + 一张归属映射表，公共审计字段
    repository.py         只读查询
    service.py            版本发布、同意追加、状态计算、登录后绑定
    schemas.py            请求/响应模型
    router.py             三个 HTTP 接口
    versioning.py         版本号解析与比较（v1.10 > v1.9）
migrations/
  env.py                  DATABASE_URL 只从环境变量读取
  versions/0001_privacy_consent.py  建表、索引、只追加触发器
tests/                    51 个用例，全部跑在真实 PostgreSQL 16 上
scripts/
  db_report.py            服务端版本、迁移版本、表结构、触发器、行数
  scan_append_only.py     静态扫描：同意模块内不得出现 UPDATE/DELETE
  smoke_api.py            接口 HTTP 往返转录（含凭据交换与伪造凭据 401）
docs/checks/              交付时保存的原始命令输出```

## 数据模型

### 公共字段

三张业务表都带 `id`(UUID 主键)、`org_id`、`site_id`、`created_at`、`created_by`、`updated_at`、`deleted_at`（软删除）。`org_id` / `site_id` 由环境变量注入，写入时跟随进程配置，因此同一套代码可以直接接多租户路由。本模块没有金额字段，若后续扩展计费字段，按项目约定以「分」存整数。

### privacy_policy_versions：指引版本

| 字段 | 说明 |
| --- | --- |
| `version` | 文本，唯一，形如 `v1.0`、`v1.1`、`v1.10`；命名由发布流程保证 |
| `title` | 版本标题 |
| `content_md` | 全文 Markdown，读取时渲染为白名单 HTML |
| `summary` | 弹窗摘要，约束 ≤300 字符（数据库 CHECK + 服务层校验） |
| `effective_at` | 生效时间，必须带时区 |
| `status` | `draft` / `published`，数据库 CHECK 约束 |

### privacy_consents：同意记录（只追加）

| 字段 | 说明 |
| --- | --- |
| `member_id` | 可空；未登录时为空，登录后由绑定表建立归属 |
| `openid_hash` | SHA-256 十六进制，长度 64，数据库 CHECK 校验 |
| `policy_version` | 同意（或撤回）的版本号 |
| `action` | `agree` / `withdraw`，CHECK 约束 |
| `scene` | `first_launch` / `version_update` / `settings`，CHECK 约束 |
| `client_info` | JSONB，基础库版本与机型等客户端信息 |
| `consented_at` | 采集时间（带时区） |

### privacy_consent_bindings：匿名记录归属（只追加）

登录成功后把 `openid_hash` 与 `member_id` 的对应关系**追加**一条记录，唯一约束 `(openid_hash, member_id)` 保证重复登录幂等。

为什么不直接 `UPDATE privacy_consents SET member_id = ...`：验收标准要求同意记录只追加、模块内不出现 UPDATE/DELETE。把归属关系放在独立的追加表里，同意行本身永不改写，读路径再按「会员本人」与「该会员绑定的 openid 哈希集合」取并集，历史完整可审计。

### 数据库层的只追加保证

迁移 `0001_privacy_consent` 创建 `privacy_consent_reject_change()`，并对 `privacy_consents`、`privacy_consent_bindings` 各挂一个 `BEFORE UPDATE OR DELETE` 行级触发器。任何绕过应用层的 UPDATE/DELETE 都会被数据库拒绝，错误信息以 `append-only` 结尾。触发器只做拒绝，不包含 `UPDATE 表名` / `DELETE FROM 表名` 语句，静态扫描为零命中。

## 接口

`policy/current` 是公开接口，无需身份。`consent-status` 与 `consents` 需要**服务端签发的 openid 凭据**：未登录也可调用，但客户端不能自己声明 openid。

### POST /api/mini/auth/openid-exchange（先换凭据）

```json
{ "code": "wx.login 返回的 code" }
```

服务端用 code 换取 openid（生产环境为微信 `code2session`），立刻计算 SHA-256，返回：

```json
{ "openid_token": "oid.<openid 的 SHA-256>.<HMAC-SHA256 签名>" }
```

之后的两个接口只认 `X-Mini-OpenId-Token: <openid_token>`（也接受 `Authorization: Bearer`）。签名由服务端 `IAM_STUB_SECRET` 生成，客户端无法伪造或改写载荷：缺失返回 401 `MISSING_OPENID_TOKEN`，签名或载荷不匹配返回 401 `INVALID_OPENID_TOKEN`，两种情况都不写入任何同意记录。

会员登录后可选传 `X-Mini-Member-Token`（S2-IAM 会员令牌的本地替身），此时 `consent-status` 走会员视角。

### GET /api/mini/privacy/policy/current

返回当前生效版本（`status=published` 且 `effective_at <= 当前时间` 中版本号最大者），`content_md` 已渲染为白名单 HTML：

```json
{
  "version": "v1.0",
  "title": "会员空间隐私指引",
  "summary": "说明会员资料与联系方式的处理方式，可在设置中撤回同意。",
  "content_html": "<h1>会员空间隐私指引</h1>\n<ul><li>收集会员资料</li><li>仅用于会员服务</li></ul>\n<p><strong>提示</strong>：可随时撤回同意。</p>",
  "effective_at": "2026-11-04T23:25:01.262013+08:00",
  "status": "published"
}
```

没有生效版本时返回 404 `NO_ACTIVE_POLICY`。渲染器只放行 `a`、`blockquote`、`br`、`code`、`em`、`h1`-`h3`、`hr`、`li`、`ol`、`p`、`pre`、`strong`、`ul`，链接仅允许 `http`/`https` 并附加 `rel="noopener nofollow"`，其余标签和属性一律转义丢弃。

### GET /api/mini/privacy/consent-status

```json
{
  "identity": { "member_id": null, "openid_hash": "2277...b228", "authenticated": false },
  "current_version": "v1.1",
  "latest_agreed_version": "v1.0",
  "last_consent": {
    "id": "0c29c58a-6759-47dc-b83f-0f3cc4c66bca",
    "policy_version": "v1.0",
    "action": "agree",
    "scene": "first_launch",
    "consented_at": "2026-12-04T23:25:04.619714+08:00",
    "client_info": null
  },
  "need_reconsent": true,
  "required_action": "agree"
}
```

判定规则：无当前版本则 `need_reconsent=false`；最近一次动作是 `withdraw`、或从未同意、或最近一次同意版本低于当前版本，则 `need_reconsent=true`。

### POST /api/mini/privacy/consents

请求体：

```json
{
  "policy_version": "v1.1",
  "action": "agree",
  "scene": "version_update",
  "client_info": { "sdk_version": "3.5.4", "model": "iPhone 15" }
}
```

成功返回 201，`next_step` 为 `none`；`action=withdraw` 时返回 `limited_mode`，前端据此把会员空间降级为受限模式。

| 状态码 | 错误码 | 触发条件 |
| --- | --- | --- |
| 422 | `POLICY_VERSION_NOT_PUBLISHED` | 版本存在但仍是草稿 |
| 422 | `POLICY_VERSION_UNKNOWN` | 版本不存在 |
| 422 | `POLICY_VERSION_NOT_EFFECTIVE` | 已发布但 `effective_at` 尚未到达 |
| 401 | `MISSING_OPENID_TOKEN` | 没有 openid 凭据（先调用 exchange） |
| 401 | `INVALID_OPENID_TOKEN` | 凭据格式错误、签名不匹配或载荷被改写 |
| 401 | `INVALID_MEMBER_TOKEN` | 会员令牌格式或签名不匹配 |

请求体字段由 Pydantic 约束：`action` 仅 `agree`/`withdraw`，`scene` 仅三个枚举值，非法值由 FastAPI 直接返回 422。

## 版本发布流程

1. 运营在后台创建草稿：`service.create_policy_version(session, version="v1.1", title=..., content_md=..., summary=..., effective_at=..., status="draft")`。`summary` 超过 300 字符会在服务层被拒绝，数据库 CHECK 是第二道防线。
2. 评审通过后发布：`service.publish_policy_version(session, "v1.1")`；可同时指定新的 `effective_at`。重复发布会是幂等的空操作。
3. 发布后 `policy/current` 立即返回新版本（Redis 按版本主键缓存，键名含版本 id，无需手动失效）。
4. 用户下次进入小程序时，`consent-status` 返回 `need_reconsent=true`、`required_action=agree`，前端弹窗展示 `summary`，用户确认后调用 `POST /consents`（`scene=version_update`）。
5. 撤回：前端调用同一接口传 `action=withdraw`，服务端追加一条撤回记录并返回 `next_step=limited_mode`。
6. 纠错：由于版本行与同意记录都不做原地改写，内容修正应发布新的更高版本（如 `v1.2`），旧版本保留用于审计；`draft` 版本可继续编辑，发布后即冻结。

版本比较使用点分段元组比较：`v1.10` 大于 `v1.9`，`v1.0.0` 与 `v1.0` 视为等价。`current` 取所有已发布且已生效版本中的最大者，因此补发历史版本不会抢占当前版本。

## 登录对接点（S2-IAM）

`app/iam_stub.py` 是 S2-IAM 与微信 code2session 的替身，接口形状即生产对接形状：

- 待接方法一：`StubIamGateway.exchange_code(code) -> str`。生产环境替换为微信 `code2session`（用 code 换 openid）。openid 永远由服务端从 code 换得，客户端无法指定。
- 待接方法二：`StubIamGateway.resolve_member(token) -> UUID`。生产环境替换为 S2-IAM 的会员令牌校验（令牌换会员 id、角色与数据范围）。
- 本地会员令牌格式：`stub.<member-uuid>.<hmac-sha256(member-uuid)>`，openid 凭据格式：`oid.<openid 的 SHA-256>.<hmac-sha256>`；两者都用 `IAM_STUB_SECRET` 签名，用 `hmac.compare_digest` 比较。
- openid 只在内存中短暂存在，落库与进凭据的都只有 `hash_openid(raw)` 的 SHA-256 十六进制。
- 替身只用于本地与测试；生产环境 `IAM_STUB_SECRET` 必须是随机长密钥，客户端也不允许直传 openid。

登录成功后的必接一步：

```python
from app.privacy import service

# session: 登录流程持有的 SQLAlchemy Session
# openid_hash: 登录 code 换取的 openid 的 SHA-256（即登录前同意记录里存的值）
# member_id: S2-IAM 返回的会员 UUID
result = service.bind_consents_to_member(session, openid_hash, member_id)
```

返回 `{"openid_hash": ..., "member_id": ..., "linked_consents": N}`。函数幂等：重复登录只保留一条绑定，`linked_consents` 为历史同意条数。绑定后 `consent-status` 用会员令牌查询即可看到登录前的匿名记录（按 `member_id` 本人 + 绑定哈希集合取并集）。

## 配置项

| 变量 | 必填 | 说明 |
| --- | --- | --- |
| `DATABASE_URL` | 是 | PostgreSQL 连接串，必须以 `postgresql` 开头，否则启动即报错 |
| `IAM_STUB_SECRET` | 是 | 会员令牌签名密钥，至少 16 字符 |
| `ORG_ID` | 否 | 租户 UUID，缺省为内置常量 |
| `SITE_ID` | 否 | 站点 UUID，缺省为内置常量 |
| `REDIS_URL` | 否 | 为空则使用空缓存，不连接 Redis |
| `POLICY_CACHE_TTL_SECONDS` | 否 | 当前指引缓存秒数，默认 60 |

参考 `.env.example`。所有密钥只从环境变量读取，代码与仓库中不保存任何凭据。

## 运行

```bash
python -m pip install -r requirements-dev.txt

export DATABASE_URL="postgresql+psycopg://<user>:<password>@<host>:<port>/<database>"
export IAM_STUB_SECRET="<at-least-16-characters>"

alembic upgrade head
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

## 数据库迁移

```bash
alembic upgrade head       # 建三张表、索引与只追加触发器
alembic current            # 期望输出 0001_privacy_consent (head)
alembic downgrade base     # 逆序删除触发器、函数与表
```

迁移只从环境变量读取 `DATABASE_URL`（`migrations/env.py` 不解析 `alembic.ini` 中的连接串）。

`alembic current` 打印的 `0001_privacy_consent` 是 **`alembic_version` 表 `version_num` 列的值（修订号）**，不是表名；表名始终是标准的 `alembic_version`。实测：

```text
columns of alembic_version: [('version_num', 'character varying')]
rows in alembic_version: [('0001_privacy_consent',)]
```

## 测试

测试必须连接真实的 PostgreSQL 16，`TEST_DATABASE_URL` 缺失或不是 PostgreSQL 时直接失败，不会退化为 SQLite：

```bash
export TEST_DATABASE_URL="$DATABASE_URL"
export IAM_STUB_SECRET="<at-least-16-characters>"
python -m pytest -v
```

`tests/conftest.py` 在每个测试会话开始时 `DROP SCHEMA public CASCADE` 并重建，然后执行 `alembic upgrade head`，并断言自己确实跑在 PostgreSQL 上：

- 断言迁移输出含 `Context impl PostgresqlImpl.`
- 断言 `alembic_version` 为 `0001_privacy_consent`、三张表与两个触发器存在
- 打印 `select version()` 的完整服务端版本串

本机实测结果：**51 passed**（`docs/checks/pytest.log`，末尾 `EXIT_CODE=0`），服务端版本串 `PostgreSQL 16.16 on x86_64-pc-linux-gnu`，使用独立测试库 `rev_2310`（避免与其它工单遗留的 `alembic_version` 冲突）。用例分布：

| 文件 | 覆盖点 |
| --- | --- |
| `tests/test_policy_current.py` | 当前版本选择、草稿不参与、HTML 渲染、404 |
| `tests/test_consent_status.py` | 首次进入、版本升级后 `need_reconsent`、撤回后状态 |
| `tests/test_consent_submit.py` | 匿名/会员提交、未发布 422、未生效 422、枚举校验、客户端信息落库 |
| `tests/test_append_only.py` | 重复同意追加、数据库触发器拒绝 UPDATE/DELETE、静态扫描零命中 |
| `tests/test_bind.py` | 登录后按 `member_id` 查询、幂等、非法哈希 |
| `tests/test_versioning.py` | `v1.10 > v1.9`、等价格式、非法版本 |
| `tests/test_markdown.py` | 白名单标签、脚本转义、链接协议与属性注入 |
| `tests/test_models.py` | 公共字段默认值、唯一约束、CHECK 约束 |
| `tests/test_auth.py` | code 换凭据、无凭据 401、伪造签名 401、载荷改写 401、非法 code 422 |

## 证据文件

`docs/checks/` 保存交付时的原始输出：

| 文件 | 内容 |
| --- | --- |
| `pytest.log` | `python -m pytest -v -s` 完整输出（数据库 `rev_2310`），含服务端版本串、迁移日志、逐用例结果、`EXIT_CODE=0` |
| `alembic-upgrade.log` | 空 schema 上执行 `alembic upgrade head`、`alembic current`，以及 `alembic_version` 的列/行实测 |
| `db-report.log` | 服务端版本与数据库名、编码、时区、扩展（含可用 pgvector 0.8.7）、迁移版本、三表列与 CHECK、四个触发器、行数 |
| `append-only-scan.log` | 静态扫描的零命中结果（17 个文件） |
| `api-smoke.log` | HTTP 往返：code 换凭据、伪造凭据 401、当前版本、匿名同意、草稿被拒 422、发布后 `need_reconsent`、撤回 `limited_mode`、绑定后会员视角 |

复现方式：

```bash
python scripts/db_report.py
python scripts/scan_append_only.py
python scripts/smoke_api.py
```

## 已知边界

- 本仓库只实现隐私指引与同意记录，不含会员注册、小程序端页面与后台管理界面；版本创建/发布通过 `service` 层函数被后台调用。
- 会员令牌与 openid 凭据都是本地替身：生产必须把 `StubIamGateway.exchange_code` 换成微信 `code2session`，并把 `resolve_member` 换成 S2-IAM 校验；替换点是这两个方法。
- 同意记录只追加，登录后的归属通过最小的 `privacy_consent_bindings` 映射表表达；该表不含 `policy_version`/`action`/`scene` 等同意业务字段，两张业务表严格按需求字段落地（对照见正文）。
- 同意记录的读取按 `org_id`/`site_id` 之外的会员维度聚合，跨租户隔离依赖上层传入的 `ORG_ID`/`SITE_ID` 与查询条件，本模块未做租户过滤（单租户进程内运行）。
- 没有强约束「同一时刻只有一个草稿」，发布顺序由运营流程保证；`current` 始终取最大已发布版本，避免误发布低版本影响线上。
- Redis 缓存是尽力而为：缓存故障只会退化为每次读库，不影响正确性。
- 测试数据全部为虚构内容，仓库不含任何真实客户名称、真实个人信息或凭据。
