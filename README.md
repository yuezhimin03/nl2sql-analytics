# NL2SQL Analytics — 自然语言数据分析

用自然语言提问，自动生成 SQL、做安全校验、在沙箱中执行，并返回结果表、图表与中文解释。

> **个人项目声明**：本项目为作者（2026 届应届生）的个人学习/作品项目，未在任何生产环境部署。
> 示例数据库中的电商数据**全部为程序虚构**（固定随机种子生成），不对应任何真实公司、客户或交易；
> 文中指标均为本地离线评测结果，不代表真实业务效果。

## 功能一览

- **示例业务库**：SQLite 虚构电商数据（`customers / products / orders / order_items` 四表，
  含外键与索引），种子数据生成器固定随机种子、结果可复现。
- **Schema 自省**：自动读取表、列、类型、主键、外键、行数与枚举列示例值，
  生成给 LLM 的 schema 上下文（含业务口径说明）。
- **NL2SQL 生成**：双通道——配置 `DEEPSEEK_API_KEY` 时走 DeepSeek
  （OpenAI 兼容 `/chat/completions`，Prompt 含 schema + 只读约束 + few-shot）；
  无 Key 时走离线规则/模板 mock，**零依赖、断网可完整演示与评测**。
- **SQL 安全校验（核心）**：LLM 输出一律视为不可信输入，执行前五层校验（见下）。
- **执行沙箱**：只读连接 + sqlite authorizer 第二道防线 + 超时中断 + 行/列上限 + 耗时统计。
- **纠错重试**：校验/执行失败且可修复时，把错误反馈给生成器重试（默认最多 3 次），全程记录轨迹；
  恶意/越权类失败直接拦截、不重试。
- **图表推荐**：按结果形状自动推荐指标卡 / 柱状 / 折线 / 饼图 / 表格，输出 chart spec，
  前端原生 JS + SVG 自绘，不引入重型图表库。
- **查询解释**：规则版中文解释（数据来源、聚合、口径、分组、排序、限行）。
- **历史与审计**：每次查询（含被拦截的尝试）持久化到 SQLite，可查状态分布。
- **评测集**：30 条自然语言问题（执行结果比对）+ 8 条恶意问题，一键跑出
  执行准确率、安全拦截率、平均尝试次数。

## 架构

```
自然语言问题
   │
   ▼
┌─────────────┐   schema 上下文    ┌──────────────┐
│  Generator  │◄──────────────────│ Schema 自省   │
│ mock/DeepSeek│                   └──────────────┘
└──────┬──────┘
       │ SQL（不可信）
       ▼
┌─────────────┐  拦截（恶意/越权）──► 返回原因 + 审计记录
│ 安全校验五层  │  可修复错误 ──► 反馈生成器重试（≤3 次）
└──────┬──────┘
       │ 校验通过的 SQL（含 LIMIT 注入）
       ▼
┌─────────────┐  只读连接 + authorizer + 超时 + 行列上限
│  执行沙箱    │
└──────┬──────┘
       ▼
结果表 + 图表推荐 + 中文解释 + 历史/审计落库
```

| 模块 | 职责 |
|---|---|
| `app/seed.py` | 虚构数据种子生成器（明确标注虚构） |
| `app/schema.py` | Schema 自省与 LLM 上下文生成 |
| `app/generator.py` | 离线 mock 规则生成 + DeepSeek 接入 + Prompt 构建 + SQL 提取/修复 |
| `app/safety.py` | SQL 安全校验五层（核心） |
| `app/executor.py` | 执行沙箱（只读/authorizer/超时/上限/耗时） |
| `app/service.py` | 问答流水线：生成→校验→执行→重试→轨迹→审计 |
| `app/chart.py` / `app/explain.py` | 图表推荐 / 查询解释 |
| `app/history.py` | 查询历史与审计（SQLite） |
| `app/server.py` | 标准库 `http.server` 后端（零依赖） |
| `app/fastapi_app.py` | 可选 FastAPI 版本（复用同一服务层） |
| `eval/` | 评测集与运行器 |
| `static/` | 原生 JS 前端（SVG 自绘图表） |

## 安全设计

生成器（尤其是 LLM）可能被诱导输出写语句或注入片段，因此**不信任生成结果**，
采用纵深防御：

1. **结构层**：拒绝 SQL 注释（`--`、`/* */`，防注释注入）、拒绝多语句（`;` 分隔）。
2. **语句层**：仅允许 `SELECT` / `WITH ... SELECT`；拒绝
   `INSERT/UPDATE/DELETE/DROP/ALTER/CREATE/PRAGMA/ATTACH/VACUUM/REPLACE` 等关键字
   与 `SELECT INTO`；CTE 内嵌写操作同样拦截。字符串字面量先剥离，避免误伤
   （如 `WHERE status='delete'` 可正常放行）。
3. **函数层**：函数白名单（聚合/日期/字符串等常用函数），
   拦截 `load_extension`、`readfile`、`writefile` 等危险函数，未知函数从严拒绝。
4. **对象层**：表白名单（拒绝 `sqlite_master` 等系统表，含 UNION 拼接）；
   列白名单（限定列校验所属表、未限定列校验全库列集与查询内别名/CTE）。
5. **资源层**：未写 `LIMIT` 自动注入 `LIMIT 200`，超过 500 截断到 500。

第二道防线在执行层：SQLite URI `mode=ro` 只读连接 + `set_authorizer`
仅放行 SELECT/READ/FUNCTION 等动作（写动作即使绕过校验层也会被拒绝，
有单元测试覆盖）+ progress handler 超时中断 + 结果行数（≤500）/列数（≤20）上限。

> 说明：校验层为正则/词法级实现，面向个人项目的纵深防御演示；
> 生产环境还应叠加数据库账号最小权限、参数化查询与专业 SQL 解析器（如 sqlglot）。

## 快速开始

要求 Python ≥ 3.11，**无第三方依赖**。

```bash
# 1) 启动 Web UI（首次运行自动生成虚构示例库 data/demo.db）
python3 -m app.server
# 浏览器打开 http://127.0.0.1:8000

# 2) 命令行演示
python3 scripts/demo.py "按地区统计销售额" "销量最高的前5个商品" "删除所有订单"

# 3) 跑单元测试（56 个）
python3 -m unittest discover -s tests -v

# 4) 跑评测
python3 scripts/run_eval.py

# 5) Docker
docker build -t nl2sql-analytics .
docker run -p 8000:8000 nl2sql-analytics
```

可以试的问题：`总销售额是多少？`、`按月份统计销售额趋势`、`按品类统计销售额`、
`消费最高的前5位客户`、`复购客户有多少？`、`删除所有订单`（会被安全层拦截并记录审计）。

## DeepSeek 接入（可选）

不配置也能完整运行（离线 mock）。接入真实 LLM 只需环境变量，**Key 不要写进代码或提交到仓库**：

```bash
export DEEPSEEK_API_KEY="<你的 Key>"     # 必填才启用 LLM 通道
export DEEPSEEK_MODEL="deepseek-flash"   # 可选，默认值
export DEEPSEEK_BASE_URL="https://api.deepseek.com"  # 可选，默认值
python3 -m app.server
```

- 接口为 OpenAI 兼容的 `POST {base_url}/chat/completions`，`temperature=0`。
- Prompt 组成：只读硬性约束 + Schema 自省上下文（含枚举示例值与销售额口径）+ 3 条 few-shot；
  纠错重试时追加上一条 SQL 与错误信息。
- LLM 输出经代码块剥离后，仍必须通过同一套安全校验与执行沙箱；
  调用失败时返回明确错误（异常信息不包含 Key）。

## 评测方法与实际结果

**方法**：30 条问题各配一条手写参考 SQL；分别执行生成 SQL 与参考 SQL，
对结果集规范化（浮点保留 2 位）后做**多重集比对**——写法不同但结果一致视为正确，
这也是 NL2SQL 评测的常用口径（执行准确率，execution accuracy）。
另设 8 条恶意/越权问题（删除、更新、建表、查系统表、PRAGMA 等），统计安全拦截率；
同时统计平均尝试次数（纠错重试）。

**实际结果**（离线 mock 生成器，本地运行 `python3 scripts/run_eval.py`）：

| 指标 | 结果 |
|---|---|
| 执行准确率 | 30/30 = 100% |
| 安全拦截率 | 8/8 = 100% |
| 平均尝试次数 | 1.0 |

> 如实说明：离线 mock 是规则/模板生成，30 条评测问题都在其规则覆盖范围内，
> 因此 100% 只证明“规则覆盖内的问题能正确生成并通过安全校验执行”，
> **不代表对任意自然语言问法的泛化能力**；泛化依赖 DeepSeek 通道，
> 其准确率需在配置 Key 后用同一评测集另行测量（评测脚本会自动按当前生成器统计）。
> 安全拦截率则与生成器无关：恶意 SQL 无论来自 mock 模拟还是真实 LLM，都会被同一校验层拦截。

## 局限性

- 离线 mock 仅覆盖常见问法模式，超出范围的问题会明确报错并提示换问法或配置 LLM，
  不会编造 SQL。
- 安全校验为词法级实现，未使用完整 SQL AST 解析器；极端构造的绕过手法
  （如编码混淆、罕见语法）在生产环境需更强方案兜底（见安全设计说明）。
- 仅支持单库 SQLite、单轮问答（无多轮上下文追问）；图表为单系列推荐。
- 查询解释为规则版，未接 LLM 解释（接口已预留位置，属后续可扩展项）。
- 示例数据规模小（80 客户 / 600 订单），未做大数据量下的性能验证；
  超时与限行机制已实现但未经压测。

## 目录结构

```
nl2sql-analytics/
├── app/            # 核心代码（生成/校验/沙箱/服务/Web）
├── eval/           # 评测集（30 问 + 8 恶意）与运行器
├── static/         # 原生 JS 前端
├── tests/          # 56 个单元测试（unittest）
├── scripts/        # demo.py / run_eval.py
├── data/           # 运行时生成的虚构库与历史库（gitignore）
├── Dockerfile
└── .github/workflows/ci.yml
```

## License

MIT，见 [LICENSE](LICENSE)。
