# LLM 调用网关 + 用量统计 + RAG 检索问答

[![tests](https://github.com/zzz5081/llm-gateway/actions/workflows/test.yml/badge.svg)](https://github.com/zzz5081/llm-gateway/actions/workflows/test.yml)

一个基于 **FastAPI** 的大模型统一调用服务：给内部多个应用提供「统一调大模型」的后端能力 ——
**集中管理调用、记录 token 与费用、查询用量**；
并在这条主线上加了一条 **RAG 检索问答** 业务线（上传文档 → BM25 检索 → 调大模型生成 → 返回答案 + 引用来源）。

🌐 **线上演示**：<http://1.15.229.209:8000/docs> （腾讯云轻量 · Docker 三容器编排）

> 个人学习项目。技术栈与项目结构按生产后端的方式组织：鉴权、记账、限流、缓存、异常分支、接口测试、CI、容器化部署。
>
> ⚠️ 演示环境跑的是 `LLM_MODE=real`（**真调 DeepSeek**，一次问答约 `$0.00005`）；测试与 CI 用 `LLM_MODE=mock`（零成本、可离线）。
> 注册是开放的，如果你试了 `/v1/rag/ask`，那就是真的花掉了一点点钱 —— 请手下留情 🙂

---

## 这是什么

在公司里，如果 10 个业务应用各自去调大模型，会有三个问题：

1. **密钥散落**：API Key 存在 10 个地方，泄露了不知道是哪个
2. **成本不可见**：月底账单一来，不知道钱花在谁身上
3. **没有统一治理**：限流、重试、模型切换各写各的

所以需要一个网关：**所有调用都经过它，它负责转发、记账、统计。**

本项目实现了其中的 MVP：

| 接口 | 作用 |
|---|---|
| `POST /auth/register` | 注册（密码 bcrypt 加盐哈希） |
| `POST /auth/login` | 登录，签发 JWT |
| `GET /auth/me` | 查当前用户 |
| `POST /v1/chat` | **转发到 LLM，并把 token / 费用落库记账** |
| `GET /v1/usage` | **查用量：今日/本月 × 成功/失败 + 总 token + 总花费** |
| `POST /v1/rag/documents` | **上传文档（自动切块入库）** |
| `GET /v1/rag/documents` | **文档列表（带切块数）** |
| `POST /v1/rag/ask` | **提问 → 检索 → 生成 → 返回答案 + 引用来源** |

---

## 技术栈

```
Python 3.12        FastAPI 0.141      Pydantic 2.13
SQLAlchemy 2.0     MySQL 8.0          PyMySQL
Redis 8.1          PyJWT 2.15         bcrypt 5.0
python-dotenv      pytest 9.1         httpx（TestClient）

容器化：Dockerfile（python:3.12-slim）+ docker-compose（app / mysql / redis 三服务）
```

---

## 三个值得说的设计决策

### 1. LLM 调用层可切换：`LLM_MODE=mock|real`

```python
# llm_client.py
LLM_MODE = os.environ.get("LLM_MODE", "mock")

def chat_completion(prompt, model=DEFAULT_MODEL, temperature=0.0) -> dict:
    result = _mock_call(prompt) if LLM_MODE == "mock" else _real_call(...)
    result["model"] = model
    result["cost"] = calc_cost(model, result["prompt_tokens"], result["completion_tokens"])
    return result
```

**为什么要这样分层：**

- **测试不依赖外部 API**：pytest 全程跑 mock，不需要真实 Key、不花钱、不会因为网络抖动而红
- **计费逻辑独立可测**：`calc_cost()` 是纯函数，可以单独测
- **mock 与 real 返回同一形状**：切换上下层时，上面的路由代码一行都不用改

> 细节：mock 的回复带 `[mock]` 前缀（`f"[mock] 你说的是: {prompt}"`），
> 让「假数据」自带指纹 —— 如果哪天误把用户输入当成 LLM 回复返回，一眼就能看出来。

### 2. 金额用 `Decimal`，不用 `float`

```python
PRICE = {"gpt-4o-mini": {"prompt": Decimal("0.15"), "completion": Decimal("0.60")}}
cost = mapped_column(Numeric(10, 6))
```

**实测差异：**

```
Decimal 累加 1000 次  → 0.45000         ✅
float   累加 1000 次  → 0.450000000000005  ❌
```

金额计算一旦用 float，误差会随着调用量累积，最后对不上账。

### 3. `api_calls` 表的联合索引按「最左前缀」设计

```python
Index("ix_api_calls_user_created", "user_id", "created_at")
```

用量查询几乎都是「**某个用户的、某个时间段内的**」记录 —— 所以**等值字段（user_id）在前，范围字段（created_at）在后**。

```
WHERE user_id = ?                        → key_len = 4   （只用第 1 列）
WHERE user_id = ? AND created_at >= ?    → key_len = 9   （两列都用上）
WHERE created_at >= ?                    → 跳过第 1 列，索引失效
```

---

## 记账的失败分支

`POST /v1/chat` 失败时**也要记一笔账**：

```python
try:
    result = chat_completion(...)
except Exception:
    db.add(ApiCall(user_id=current_user.id, model=body.model, status="failed"))
    db.commit()
    raise HTTPException(502, "上游服务暂时不可用")
```

**三个考虑：**

1. **成本可观测**：失败的调用也要能在报表里看见，否则「有人拿错误请求刷接口」这件事在数据上隐身
2. **`try` 只包住 LLM 调用那一行**：写库失败不是「上游挂了」，不该报 502
3. **`detail` 只写人话**：不把异常原文返回给客户端（避免泄露内部信息），

另外 `/v1/usage` 把 **成功和失败分开统计**，而不是混成一个数 —— 双方都能看到真相。

---

## 用量统计：一条 SQL 算 7 个指标

```sql
SELECT
  COUNT(CASE WHEN created_at >= CURDATE() AND status='success' THEN 1 END) AS today_success,
  COUNT(CASE WHEN created_at >= CURDATE() AND status='failed'  THEN 1 END) AS today_failed,
  COUNT(CASE WHEN created_at >= DATE_FORMAT(CURDATE(),'%Y-%m-01') AND status='success' THEN 1 END) AS month_success,
  COUNT(CASE WHEN created_at >= DATE_FORMAT(CURDATE(),'%Y-%m-01') AND status='failed'  THEN 1 END) AS month_failed,
  COALESCE(SUM(prompt_tokens),0)     AS total_prompt_tokens,
  COALESCE(SUM(completion_tokens),0) AS total_completion_tokens,
  COALESCE(SUM(cost),0)              AS total_cost
FROM api_calls
WHERE user_id = :uid
```

**两个踩过的坑：**

- **`SUM` 在空集上返回 `NULL`，不是 0** —— 新用户零调用时，`SUM(cost)` 返回 NULL，
  直接塞进 Pydantic 的 `Decimal` 字段会抛 `ValidationError` → 接口 500。
  所以 `SUM/AVG/MAX/MIN` 必须包 `COALESCE(..., 0)`；而 `COUNT` 返回 0，不用包。
  （即使写 `SUM(CASE WHEN ... ELSE 0 END)` 也没用 —— 零行时 CASE 从未被求值）
- **日期边界交给数据库算**（`CURDATE()`），不在 Python 里算 ——
  否则 Python 的时区和 MySQL 的时区不一致，凌晨 0–8 点的调用会被算进「昨天」

---

## 安全设计

| 机制 | 实现 |
|---|---|
| 密码存储 | bcrypt 加盐哈希（实测比 sha256 慢约 33 万倍） |
| 身份认证 | JWT（HS256），`Authorization: Bearer <token>` |
| 鉴权 | FastAPI `Depends` + `HTTPBearer` 注入当前用户 |
| **防越权（IDOR）** | **`user_id` 只从 JWT 解出的 `current_user.id` 取，绝不信请求体** |
| 输入校验 | Pydantic 模型约束 + 模型白名单（不在价格表 → 422） |
| 错误信息 | 5xx 只返回人话，异常原文不返回给客户端 |
| **限流** | Redis 固定窗口计数器，`10 次 / 60 秒`，超限 429（**在调 LLM 之前拦截**） |

---

## 限流 + 缓存（Redis）

两个都落在 Redis 上，但解决的问题相反：**限流是省「下游的钱」**（别让一个用户把额度刷爆），
**缓存是省「上游的钱」**（同样的确定性请求不重复付费）。

### 限流：固定窗口计数器

```python
# ratelimit.py
bucket = int(time.time()) // window     # 按 window 对齐的窗口号
key = f"rl:{user_id},{bucket}"
n = r.incr(key)                          # 原子自增
if n == 1:
    r.expire(key, window)                # 只在窗口第一次设过期
return (n <= limit, n)
```

**三个设计点：**

1. **为什么用 Redis 而不是 MySQL** —— MySQL 每次要 `UPDATE` 一行，高频下会把数据库打爆；
   Redis 的 `INCR` 是内存里的原子操作，几乎零成本
2. **窗口推进只能靠一个机制** —— 桶号已经进了 key 名，所以 `EXPIRE` 只是兜底清理。
   如果既靠桶号又靠 TTL 做窗口推进，两者会打架
3. **限流必须在调 LLM 之前** —— 放在后面的话，钱已经花了再返回 429，等于没限流

**已知缺陷（写出来是因为知道它存在）：**

```
固定窗口的「边界双倍」：
用户在 t=59s 打满 10 次，t=61s 再过 2 秒又打满 10 次
→ 2 秒内实际通过了 20 次，是本该允许速率的 2 倍
解法：滑动窗口（ZSET 存时间戳）或令牌桶 —— 本项目暂不做
```

实测：第 1–10 次返回 200，第 11 次起返回 429。
**注意：被拒绝的请求也会 `INCR`**，所以超限后计数器只涨不跌，要等窗口翻页才恢复 ——
这是刻意的（防止在窗口末尾反复试探），代价是一旦超限，剩余窗口内会被彻底锁死。

### 缓存：只缓存 `temperature == 0`

```python
if body.temperature == 0:                       # ★ 只有确定性请求才缓存
    ck = "cache:" + sha256(json({"prompt": ..., "model": ...}))
    hit = r.get(ck)
    if hit:
        return {...,
                "prompt_tokens": 0, "completion_tokens": 0,
                "cost": Decimal("0"), "cached": True}   # ★ 命中不记账
```

**两个关键取舍：**

1. **`temperature > 0` 绝不缓存** —— 采样本来就是「每次不一样」，缓存会改变语义
   （用户要的就是多样性，你给他同一句回复就是 bug）
2. **命中不写 `api_calls`** —— 命中时没有产生真实成本，记账就错了；
   但接口仍返回 `cached: true`，让调用方能区分「这次是不是真的花钱了」

实测对比：

```
第 1 次   {"prompt_tokens":4,"completion_tokens":20,"cost":"0.000013","cached":false}
第 2 次   {"prompt_tokens":0,"completion_tokens":0,"cost":"0","cached":true}
```

### 顺带踩到的测试坑：缓存会污染测试

`monkeypatch` 把 LLM 换成「必抛异常」的函数之后，测试仍然绿 ——
因为请求命中了上一次测试留下的缓存，**根本没走到 LLM 那一行**。

```python
# conftest.py —— 每个测试前清 cache:* 和 rl:*
@pytest.fixture(autouse=True)
def clean_redis():
    ...
```

这是「测试的外部状态」的**第四类：缓存残留**（前三类：数据残留 / 顺序依赖 / 环境残留）。
不清的话，测试名和它实际验证的行为对不上 —— 属于最难发现的一种「假通过」。

---

## RAG 业务线：检索增强问答

不是另起一个项目，而是**在网关上扩展一条业务线**：`POST /v1/rag/ask` 复用已有的 JWT 鉴权 / 限流 / 记账 / usage 统计，
中间插入「检索」这一段。

```
上传: content -> split_text 切块 -> documents + chunks 落库
提问: question -> tokenize -> BM25 只在「自己的 chunks」上打分 -> top_k
      -> 拼 prompt（带编号 + 出处）-> 调 DeepSeek -> 答案 + sources
```

### 四个模块（都不依赖向量库）

| 模块 | 做什么 | 关键点 |
|---|---|---|
| `rag/splitter.py` | 切块 | `max_chars=500` / `overlap=80`，单游标；`overlap >= max_chars` 直接 `ValueError` |
| `rag/tokenizer.py` | 中文分词 | 先按字符过滤标点空白 → `jieba.lcut` → 再按词过滤停用词（**两种粒度不能混进同一个循环**） |
| `rag/bm25.py` | 打分 | 自己实现 IDF / TF 饱和 / 长度归一化，`k1=1.5 b=0.75`；`min_score` 是**含边界**（`>=`） |
| `rag/retriever.py` | 组装 sources | 只在自己的文档里检索（`user_id` 来自 token，请求体里没有这个字段） |
| `rag/prompts.py` | 拼 prompt | 每块写成 `[1]《标题》第N块`，`=== 资料 ===` 分隔 |
| `rag/generator.py` | 调大模型 | 复用 `chat_completion`，跟着 `LLM_MODE=mock\|real` 走 |

**为什么一期不上向量检索**：先把链路用最低成本跑通、拿到一个**可测量的召回率 baseline**，
二期换向量检索才有「换完到底涨了多少」的对比。直接上向量库，就只剩一句「我做了个 RAG」。

### 召回评测（有实测数字，不是「我做了」）

13 道标注题（10 道词面可命中 + 3 道同义改写）+ 3 个负样本，语料是项目设计文档（4128 字 → 10 块）：

| 类别 | hit@1 | hit@3 |
|---|---|---|
| lexical（10 题） | 7/10 | **9/10** |
| synonym（3 题） | 0/3 | 0/3 |
| 负样本（3 题） | — | **0 误命中** |

3 个 hit@1 没命中的，逐个查了原因（这是比分数更值钱的部分）：

1. **通用词被分散**：「服务」只指向块 0、「跑」只指向块 7 → BM25 的分数被拉走（期望的块只排到第 4）
2. **块边界**：`overlap=80` 让相邻块有重复内容，两块分数只差 **0.12**（1.5612 vs 1.4390）
3. **同一段文字同时出现在相邻两块里** → top1 变成抛硬币

然后做了 20 组 `k1 × b` 参数扫描（k1 ∈ {0.9,1.2,1.5,2.0,3.0} × b ∈ {0.0,0.5,0.75,1.0}）：

- **结果几乎完全一样**（除 `b=0` 掉到 5/10、8/10）
- → 结论：**瓶颈不在调参，在词面匹配本身** —— 这就是二期上向量检索的根据
- → 反向验证：关掉长度归一化会掉一题 → 那个 norm 公式真的在干活

### 三个可以讲的设计点

1. **引用溯源**：回答里的 `[1]` 对应 `sources[0]`（`doc_title` / `chunk_idx` / `score` / `text_snippet`）。
   没有引用就分不清「模型编的」和「资料里有的」
2. **降级**：DeepSeek 挂了（或 key 没配）→ 返回检索结果 + 提示文案，**不返 500**（有 monkeypatch 测试）
3. **按接口分限流 scope**：key 是 `rl:{scope}:{user_id},{bucket}`，`chat=10 / upload=10 / ask=5`
   —— ask 更贵、更慢，所以限得更严

### 测试

`tests/test_rag.py` 10 个用例：无 token → 401 / 空内容 → 400 / 正常返回 sources /
无命中时 sources 为空 / **越权隔离**（用户 B 有自己的文档时，也检索不到 A 的）/
生成服务挂了 → 降级（不返 500）。

`rag/` 里另有 **4 个独立验收脚本**（`验收_第1步.py` … `验收_第4步.py`，共 87 条断言）
和评测脚本（`eval.py` / `eval_params.py` / `评测集自检.py`）——
**不依赖 pytest 也能跑**，用来交叉验证 pytest 没盖到的地方（比如边界组合、随机输入的暴力对拍）。

---

## 怎么跑起来

### 1. 建库和账号

```sql
CREATE DATABASE llm_gateway_db CHARACTER SET utf8mb4;
CREATE USER 'dev'@'localhost' IDENTIFIED BY '换成你自己的密码';
GRANT ALL ON llm_gateway_db.* TO 'dev'@'localhost';
```

### 2. 装依赖

```bash
pip install -r requirements.txt
```

### 3. 配置环境变量

复制 `.env.example` 为 `.env`，填入：

```
APP_SECRET=<随机字符串，用于签发 JWT>
DATABASE_URL=mysql+pymysql://dev:你的密码@localhost/llm_gateway_db?charset=utf8mb4
LLM_MODE=mock          # mock=不花钱不联网；real=真调上游
DEEPSEEK_API_KEY=      # 只有 LLM_MODE=real 时才需要
```

> `.env` 已在 `.gitignore` 里，不会被提交，也不会进镜像（`.dockerignore` 也排除了它）。
> 缺 `DEEPSEEK_API_KEY` 时 `_real_call` 会直接抛 `RuntimeError("DEEPSEEK_API_KEY 没设置")`，
> 不会静默失败 —— 这让「key 没传进容器」这种问题一眼可见。

### 4. 建表并起服务

```bash
python reset_db.py                 # 建表（开发期：DROP + 重建，会要求输入 yes 确认）
python -m uvicorn main:app --reload
```

打开 http://127.0.0.1:8000/docs

### 5. 手动试一遍

```bash
python try_chat.py                              # 调一次 /v1/chat
python try_chat.py --usage                      # 查自己的用量
python try_chat.py --usage --user 用户名:密码     # 查指定用户的用量
```

RAG 那条线（`/docs` 里也能直接点，或用 `rag/rag_demo.py` 串一遍全链路）：

```bash
# 1) 注册 + 登录拿 token
# 2) 上传一篇文档
curl -X POST http://127.0.0.1:8000/v1/rag/documents \
     -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
     -d '{"title":"测试文档","content":"检索用 BM25，分词用 jieba，暗号是紫菜蛋花汤。"}'
#    -> {"doc_id":1,"chunks":1}

# 3) 提问
curl -X POST http://127.0.0.1:8000/v1/rag/ask \
     -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
     -d '{"question":"暗号是什么？"}'
#    -> {"answer":"暗号是紫菜蛋花汤 [1]",
#        "sources":[{"doc_title":"测试文档","chunk_idx":0,"score":0.86,"text_snippet":"..."}]}
```

> `try_chat.py` 是手测工具，用 httpx 直接打接口。
> 不用 PowerShell 的 `Invoke-RestMethod` 是因为它在 Windows PowerShell 5.1 下
> 会把请求体里的中文编码成 `?`（数据不可逆丢失），响应也按错误的编码解码。

---

## 测试

```bash
python -m pytest -v
```

```
tests/test_smoke.py    3 个  健康检查 / 响应头 / 404
tests/test_auth.py     5 个  注册 / 重复注册 409 / 登录 / 密码错 401 / 无 token 401
tests/test_chat.py     3 个  chat 成功落库 / LLM 挂掉返回 502 且记 status='failed' / 接口 cost 与库一致
tests/test_usage.py    3 个  空用户全 0 / 一次成功后的数字 / 失败调用只算 failed
tests/test_cache.py    2 个  命中缓存不记账 / temperature>0 不缓存
                      ─────
                      16 个  全绿
```

**测试的几个做法：**

- **fixture 里也断言**：注册/登录失败时直接报出真实原因，而不是在后面抛出一个看不懂的 `KeyError: 'access_token'`
- **用 `monkeypatch` 注入故障**：mock 模式永远不会失败，所以测试里把 `routers.chat.chat_completion` 换成会抛异常的函数
  （注意要打 `routers.chat` 这份，因为 `from x import f` 是把名字复制进当前模块）
- **断言看内容，不只看状态码**：
  ```python
  assert "[mock]" in r.json()["reply"]        # 只 assert 非空抓不到"回显用户输入"的 bug
  assert len(rows) == 1                        # 同时抓「漏写」和「重复记账」
  assert "RuntimeError" not in r.text          # 锁住"别把异常原文吐给客户端"
  assert Decimal(j["total_cost"]) == 0         # 断言值，不断言字面格式
  ```
- **断言用 `j["key"]`，不用 `j.get("key", 0)`**：
  键名写错时，`[...]` 会抛 `KeyError`（响亮地失败），`.get()` 会静默返回默认值（假通过）
- **跑完查库**：`pytest` 全绿不代表数据库干净，清理失效是静默的 —— 每次跑完对一下 `COUNT(*)`

### 变异测试：证明测试有牙齿

测试写完不代表有效，要**故意把代码改坏，看测试会不会红**。

```
正常代码                        13 passed
变异 1：COALESCE(SUM(cost),0)  只有 test_usage_for_new_user 变红
        → SUM(cost)                 （空集返回 NULL → total_cost 是 None → 500）
变异 2：COUNT(CASE WHEN ...    只有 test_usage_counts_failed 变红
        → COUNT(*)                  （失败的调用被算进了 success → assert 1 == 0）
```

**三个测试各管一段，没有一个多余**；两个变异都被杀掉，说明覆盖到了关键行为。
测试「红了」叫**杀死变异**，「还是绿」叫**存活变异** —— 存活越多，测试越虚。


---

## 持续集成（GitHub Actions）

[![tests](https://github.com/zzz5081/llm-gateway/actions/workflows/test.yml/badge.svg)](https://github.com/zzz5081/llm-gateway/actions/workflows/test.yml)

每次 `push` 到 `main` 或提 PR，GitHub 会自动开一台干净的 Ubuntu，把整个测试流程跑一遍（约 50 秒）。

```
.github/workflows/test.yml
  ├─ services: 起 MySQL 8.0 + Redis 7 容器（CI 机器上没有任何本地服务）
  ├─ env:      注入 APP_SECRET / DATABASE_URL / REDIS_HOST（CI 上没有 .env）
  ├─ 装依赖    requirements.txt（运行依赖）
  │            + pytest httpx（开发依赖，故意不放进 requirements.txt）
  ├─ 建表      python -c "from db import init_db; init_db()"
  └─ 跑测试    python -m pytest -v        →  16 passed
```

### 在 CI 里遇到的三个「本地有、CI 没有」

| 本地有 | CI 里 | 解法 |
|---|---|---|
| MySQL / Memurai 服务 | 空机器 | `services:` 起容器，端口映射到 runner 的 `3306/6379` |
| `.env` 里的 `APP_SECRET` | 没有（也不该有，密钥不进仓库） | `env:` 注入一个**假的**固定值，仅用于测试 |
| 已经建好的表 | 空数据库 | 用幂等、无交互的 `init_db()` |

> **为什么建表用 `init_db()` 而不是 `reset_db.py`：**
> `reset_db.py` 里有 `input("输入 yes 继续")` 做二次确认，而 **CI 是无交互环境**，
> `input()` 会直接抛 `EOFError: EOF when reading a line`。
> 另外 `init_db()` 走 `create_all`（只建不存在的表），幂等；`reset_db.py` 是 `DROP` 重建，破坏性。

### CI 自身也做过「变异测试」

只看到绿色不能说明 CI 在跑测试，也可能是它压根没执行。所以验证过一次：

```
把 tests/test_smoke.py 里的 assert 故意改错  →  CI 变红 ❌   （说明它真的在跑）
改回来                                      →  CI 变绿 ✅
```

两次运行记录留在 Actions 页面里，可以直接查。

---

## 性能测试（Locust）

压测环境：腾讯云轻量 **2 核 2G**，单 uvicorn worker，MySQL 8 与 Redis 同机（docker-compose）。
压测脚本：`locustfile.py`（每个虚拟用户先注册 + 登录，再循环压目标接口）。

### 结果：`GET /v1/usage`

| 指标 | 结果 |
|---|---|
| 并发 / 时长 | 20 用户（5/s 递增） × 60 秒 |
| 总请求 / 失败 | **4707 / 0（0.00%）** |
| **QPS** | **78.3** |
| **P50 / P95 / P99** | **19 ms / 37 ms / 68 ms** |
| Max | 605 ms |

### 为什么压 `/v1/usage` 而不是 `/v1/chat`

`/v1/chat` 上有 **10 次 / 60 秒**的固定窗口限流。20 并发打 60 秒会发几千个请求，
从第 11 个开始全是 429 —— 压出来的是**限流的 QPS**，不是**服务的 QPS**。

`/v1/usage` 没有限流，而且它真的在做工作：`COUNT(CASE WHEN ...)` + `COALESCE(SUM(...))` 的聚合查询，
是这条链路上最「重」的只读接口，适合作为吞吐基准。

> **选对被测接口本身就是一个判断：压测时识别并规避限流，才能测到真实的服务能力。**

### 一个容易被误判为缺陷的数字：注册接口 P50 = 2.6 秒

```
POST /auth/register   20 reqs  0 failed  P50 2600ms  Max 3826ms
POST /auth/login      20 reqs  0 failed  P50 2300ms  Max 3709ms
```

**这不是性能问题，是 bcrypt 在按设计工作：**

```
bcrypt cost=12 → 单次哈希约 250 ms（故意慢，防彩虹表 / 暴力破解）
20 个用户同时注册，2 核 CPU → 排队
20 × 250ms ÷ 2 核 ≈ 2500ms   ← 与实测吻合
```

> 如果这个数字很快，反而说明密码哈希的 cost 被调低了 —— 拿安全性换了吞吐。
> **这是「安全 vs 吞吐」的显式取舍，不是疏忽。**

### 瓶颈分析与优化方向

| 现象 | 原因 |
|---|---|
| P50 19ms，但 P99 68ms、P99.9 370ms | 高并发下多个请求同时做 MySQL 聚合，抢 SQLAlchemy 连接池（默认 `pool_size=5, max_overflow=10`），尾部排队 |
| QPS 78 的天花板 | 单 uvicorn worker + 2 核；FastAPI 的 sync 端点跑在线程池（默认 40 线程），能并发但受 CPU 限制 |

按收益排序的优化路径：

1. **加 worker**：`uvicorn --workers 2`（受 2 核限制，上限提升有限）
2. **减轻数据库压力**：`/v1/usage` 的聚合结果做短 TTL 缓存（如 10 秒），或把「本月」统计改成定时任务预计算
3. **扩规格**：换 2 核 4G（这也是本项目 12 月续费时准备做的）

---

## Docker 部署：三个容器

线上跑的是 `docker-compose.yml` 里的三个服务：

```
app（本项目镜像，:8000）──→ mysql  (8.0，数据落在 mysql_data 卷)
                        └──→ redis  (7-alpine，限流 + 缓存)
```

**compose 里的几个关键点：**

| 配置 | 为什么这么写 |
|---|---|
| `depends_on: mysql: condition: service_healthy` | 等 mysql **真的能接受连接**才起 app，不是「容器启动了」就算 |
| `DATABASE_URL` 里写 `@mysql:3306` | **服务名当主机名** —— 容器里的 `localhost` 指的是容器自己，不是别的容器 |
| `REDIS_HOST: redis` | 同上 |
| `mysql` / `redis` **不写 `ports`** | 不暴露到宿主机，只有 compose 内部网络能访问（最小暴露面） |
| `restart: unless-stopped` | 宿主机重启后自动拉起 |
| `mysql_data` 卷 | 容器删了数据还在（但卷仍绑在这台机器上，换机器要 `mysqldump`） |

### 镜像怎么交付到服务器

**不在服务器上 build**，而是在本地构建好、导出成 tar 传过去：

```bash
# 本地
docker build -t llm-gateway:v2 .
docker save llm-gateway:v2 -o llm-gateway-v2.tar      # 63.7 MB
scp llm-gateway-v2.tar ubuntu@<公网IP>:/home/ubuntu/

# 服务器
docker load -i llm-gateway-v2.tar
docker compose up -d            # compose 里 app 用 image: 而不是 build:
```

**为什么不直接在 2核2G 的服务器上 `build`：**

- 服务器 build 要重新下载 10 个依赖包（国内源慢，还可能撞 `THESE PACKAGES DO NOT MATCH THE HASHES`）
- 2G 内存下 pip 装包的内存尖峰会导致 OOM

至于 `mysql:8.0` / `redis:7-alpine` 这类标准镜像，仍然由服务器自己 `pull` ——
镜像加速器有缓存，比自己传文件快得多。
**分工原则：标准镜像走 registry，自定义镜像走文件。**

### 三个真踩过的坑

**① 镜像比代码旧（最坑的一个）**

改了 `ratelimit.py` 但没重新 build，服务器上 `/v1/chat` 返回 500：

```
redis.exceptions.ConnectionError: Error 111 connecting to localhost:6379. Connection refused.
```

镜像里还是 `host="localhost"` 的旧代码。
→ **镜像 = 某一刻的快照**，改完代码必须 rebuild + 重新分发，改磁盘上的 `.py` 对容器没有任何影响。
→ 诊断动作（不用启动容器就能看镜像里是哪一版）：
`docker run --rm <镜像名> grep -n "关键字" /app/xxx.py`

**② 新 MySQL 容器是空库**

三个容器都 Up，但注册接口 500 —— 因为新数据库里一张表都没有。
首次必须建表：

```bash
docker compose exec app python -c "from db import init_db; init_db()"
```

**③「服务 Up」≠「服务能用」**

`docker compose ps` 显示 Up、`/health` 返回 200，但一发请求就 500 ——
因为 SQLAlchemy 的 `create_engine()` 是**惰性**的，启动时根本不去连数据库。

→ 验收必须发一个**真的会碰数据库**的请求（比如注册），不能只看健康检查和端口。

### 部署后怎么验

```bash
curl localhost:8000/health                        # {"status":"ok"}
curl -X POST localhost:8000/auth/register \
     -H "Content-Type: application/json" \
     -d '{"username":"demo","password":"abc12345"}'   # 201，拿到 id
```

最后**用手机流量访问** `http://<公网IP>:8000/docs` ——
手机能打开才是真的公网可访问（在自己电脑上访问 `localhost` 不算）。

> 💡 不需要 ICP 备案：用的是 `8000` 端口而不是 `80/443`，直接 IP 访问。
> 备案只在「用域名走 80/443」时才需要。

---

## 目录结构

```
.
├── main.py            应用入口：路由挂载 / CORS / 请求耗时中间件
├── db.py              ORM 模型（users / api_calls / documents / chunks）+ 引擎 + Session
├── security.py        bcrypt 哈希 + JWT 签发与校验
├── deps.py            get_current_user 依赖（HTTPBearer）
├── schemas.py         Pydantic 请求/响应模型
├── llm_client.py      LLM 调用层（mock / real 可切换）+ 计费
├── ratelimit.py       Redis 固定窗口限流（INCR + 桶号进 key，按接口分 scope）
├── routers/
│   ├── auth.py        注册 / 登录 / me
│   ├── chat.py        POST /v1/chat（限流 → 缓存 → LLM → 记账）
│   ├── usage.py       GET  /v1/usage
│   └── rag.py         POST/GET /v1/rag/documents + POST /v1/rag/ask
├── rag/               RAG 业务线
│   ├── splitter.py     切块（单游标 + overlap）
│   ├── tokenizer.py    中文分词（字符级过滤 → jieba → 停用词）
│   ├── bm25.py         BM25 打分（自己实现）
│   ├── retriever.py    读块 → 分词 → 打分 → 组装 sources
│   ├── prompts.py      拼 prompt（编号 + 出处）
│   ├── generator.py    调大模型生成
│   ├── schemas.py      请求/响应模型
│   ├── 评测集.json      13 道标注题 + 3 个负样本
│   ├── eval.py         hit@1 / hit@3（按 lexical / synonym 分档）
│   ├── eval_params.py  k1 × b 参数扫描
│   └── 验收_第1~4步.py  4 个独立验收脚本（共 87 条断言，不依赖 pytest）
├── tests/             pytest 接口测试（7 个文件，30 个用例）
├── conftest.py        fixture：client / cleanup / temp_user / auth_user / make_user
│                      + autouse 的 clean_redis（清缓存和限流计数器）
├── .github/workflows/ GitHub Actions CI（services 起 MySQL + Redis → 建表 → pytest）
├── Dockerfile         6 条指令；requirements.txt 单独 COPY 以利用层缓存
├── .dockerignore      排除 .env（密钥不进镜像）/ tests / __pycache__
├── docker-compose.yml app + mysql + redis 三服务编排
├── requirements.txt   运行依赖（不含 pytest / httpx —— 那是开发依赖）
├── redis_demo.py      Redis 五组验证脚本（String / Hash / List / Set / ZSet）
├── reset_db.py        开发工具：重建表
└── try_chat.py        手测工具（CLI）
```

---

## 还没做的

- [ ] **RAG 二期：向量检索 + rerank** —— 一期 BM25 已有 baseline（hit@3 = 9/10），换向量检索才有对比
- [ ] RAG：PDF 解析 / 多轮对话 / 前端界面（一期明确不做）
- [ ] 探活加超时 —— 数据库卡住时 `/health` 也会卡住，负载均衡的探活请求会堆积
- [ ] 429 响应加 `Retry-After` 头，让客户端知道要等多久
- [ ] 限流补测试（窗口传小 + `sleep`，或用 `monkeypatch` 固定 `time.time`）
- [ ] 滑动窗口 / 令牌桶（解决固定窗口的「边界双倍」）
- [ ] 多模型路由（目前只接了一家上游；`PRICE` 白名单里留着 `gpt-4o-mini` 是为了 mock 模式和历史记账）
- [ ] 镜像 tag 现在有 `v1`…`v6`（每次发布一个新 tag，便于回滚，但也容易拿错 —— 已用
      `docker run --rm <img> grep 关键字 /app/xxx.py` 校验镜像里的代码来兜底）
- [ ] Alembic 迁移（目前用 `reset_db.py` 重建，生产环境必须用迁移工具）
- [ ] 金额精度口径统一（接口返回 7 位小数，数据库 `NUMERIC(10,6)` 存 6 位，需要对账策略）
- [ ] CI/CD：push 到 GitHub 自动构建镜像并部署

> 已完成的原计划项（留个记录）：真实 LLM 调用（`_real_call`，接 OpenAI 兼容接口，线上跑 `LLM_MODE=real`）、
> `/health` 改成真探活（查 MySQL + Redis，挂了返 503）、限流 key 改冒号分层并**按接口分 scope**、
> 注册接口偶发 500（`pool_pre_ping`）、缓存只缓 `temperature == 0`。

---

## 备注

这个项目是学习过程中做的，代码里有不少注释是给自己看的。
如果发现任何问题，欢迎指出。
