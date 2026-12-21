# QQQ 盯盘（MA150 + RSI14 日线策略）

0 成本运行的 QQQ 每日策略评估 + 盘中实时预警 + 复盘页面。手机浏览器打开 GitHub Pages 即可使用，提醒推到飞书。

> 仅供个人研究参考，不构成投资建议。本工具只提醒，不自动下单。

## 它做什么

- **每日 07:00（HKT）自动评估**：拉取 QQQ 日线（2016 年至今），按策略逐日回放，写入 `docs/data.json` 并推送飞书简报 / 买卖信号。
- **盘中实时预警**：美股交易时段通过 Finnhub WebSocket 监听 QQQ 逐笔成交，价格接近 / 达到下一交易日触发价时推飞书（同一类提醒每天只发一次）。
- **手机端页面**（GitHub Pages）：盯盘（今日信号、下一交易日触发价、走势图、最近信号）／策略（规则与口径）／复盘（胜率、平均收益、策略 vs 买入持有净值、交易记录）。

## 策略规则（MA150 + RSI14）

| 规则 | 条件 | 动作 |
| --- | --- | --- |
| 右侧趋势买入（3 项同满足） | T 日收盘 > MA150、T-1 日收盘 > MA150、MA150 斜率向上 | T 日收盘确认买入 |
| 左侧超跌抄底（无视均线） | T 日收盘 RSI(14) < 30 | 买入，至少持有至 T+2 收盘 |
| 统一离场清仓（2 项同满足） | 连续两日收盘 < MA150 且 T 日 RSI(14) > 30 | 清仓；若 RSI 仍 ≤ 30 则继续持有，等 RSI > 30 再卖 |

口径说明：

- MA150、RSI14 均含当日收盘价；RSI 用 Wilder 平滑。
- MA150 斜率向上 = 今日 MA150 > 昨日 MA150。
- 左侧买入最早在 T+2 收盘评估离场（T 为信号日）。
- 同一时间最多一档仓位；买卖价按信号日收盘价记录。
- 离场按“2 项同满足”字面口径：离场当日需同时满足「连续两日收盘 < MA150」且「RSI > 30」。
- 触发价：已知今日收盘后，反推出下一交易日收盘需要满足的临界价（右侧 / 左侧为单值，离场为区间）。

## 架构与数据源

```
Twelve Data 日线（2016→今，免费层）──► GitHub Actions「QQQ Daily Eval」每日 23:00 UTC
   └─ 失败 / 未配 key 时自动回退 Yahoo Finance 公开接口          ├─ 回放策略 → docs/data.json（提交触发 Pages 更新）
                                                                └─ 飞书机器人推送（每日简报 / 买卖信号）
Finnhub WebSocket（QQQ 盘中逐笔）──► GitHub Actions「QQQ Intraday Watch」两班 cron 接力
                                        └─ 触及阈值 → 飞书机器人推送（每日去重）
GitHub Pages（/docs 静态页）──► 手机浏览器查看
```

| 用途 | 服务 | 免费层情况 |
| --- | --- | --- |
| 日线历史（主源） | Twelve Data | 免费 Basic 计划：800 credits/天、8 次/分；每天只发 1 次请求（一次返回 2016 年至今约 2700 根日线，远低于 5000 上限） |
| 日线历史（兜底） | Yahoo Finance chart 公开接口 | 无需 key，Twelve Data 失败或未配置时自动使用；非官方接口，稳定性不保证 |
| 盘中实时 | Finnhub WebSocket | 免费，60 次/分、50 个标的，个人使用 |
| 定时与托管 | GitHub Actions + Pages | 公开仓库免费 |
| 推送 | 飞书自定义机器人 | 免费 |

数据口径：收盘价、拆股调整、不含股息再投资。QQQ 自 2000-03 之后没有拆股，Twelve Data 返回的原始收盘价与复权口径一致。

## 目录结构

```
qqq-watch/
├── config.json                 # 策略参数（MA150 / RSI14 / 阈值等）
├── requirements.txt
├── engine/
│   ├── indicators.py           # SMA、Wilder RSI、反推触发价用的 RSI 求解
│   ├── strategy.py             # 逐日回放：信号、交易、净值、下一交易日触发价
│   ├── market_data.py          # 日线数据源：Twelve Data 主源 + Yahoo 兜底
│   ├── payload.py              # 生成 docs/data.json
│   ├── daily_run.py            # 每日评估入口 + 飞书简报
│   ├── intraday.py             # 盘中预警判断（纯函数）
│   ├── realtime_listener.py    # Finnhub WebSocket 监听
│   └── notify.py               # 飞书机器人推送
├── docs/
│   ├── index.html              # 手机端页面（盯盘 / 策略 / 复盘）
│   └── data.json               # 每日自动生成
├── tests/                      # 单元测试 + 合成场景 + 样本生成
└── .github/workflows/
    ├── daily.yml               # 每日 23:00 UTC 评估
    └── realtime.yml            # 盘中两班 cron 监听
```

## 一次性部署（约 10 分钟）

### 1. 准备 3 个密钥 / 地址

| Secret 名称 | 从哪里拿 |
| --- | --- |
| `TWELVE_DATA_API_KEY` | [twelvedata.com](https://twelvedata.com/pricing) 注册（免费 Basic 计划，邮箱或 Google 账号均可）→ 登录后进入 Dashboard / API Keys → 复制 API Key |
| `FINNHUB_TOKEN` | [finnhub.io](https://finnhub.io) 注册 → Dashboard → API Key |
| `FEISHU_WEBHOOK` | 飞书群 → 设置 → 群机器人 → 添加机器人 → 自定义机器人 → 复制 Webhook 地址（安全设置建议先不设签名校验；如需校验，需自行改 `engine/notify.py`） |

> `TWELVE_DATA_API_KEY` 不配也能跑（会自动改用 Yahoo Finance 公开接口拿日线），但推荐配上更稳定。

### 2. 在 GitHub 仓库添加 Secrets

仓库页 → **Settings → Secrets and variables → Actions → New repository secret**，逐个添加上面 3 个名字。

### 3. 开启 GitHub Pages

仓库页 → **Settings → Pages → Build and deployment**：Source 选 **Deploy from a branch**，Branch 选 **main**，目录选 **/docs** → Save。

### 4. 首次手动运行

仓库页 → **Actions → QQQ Daily Eval → Run workflow**（main 分支）。约 1 分钟后：

- `docs/data.json` 被自动提交（`meta.status` 变为 `ok`，含 2016 年至今的回测统计与下一交易日触发价）；
- 飞书收到一条每日简报；
- 1～3 分钟后 `https://<你的用户名>.github.io/qqq-watch/` 生效，手机打开即可（可「添加到主屏幕」）。

之后每天 07:00（HKT）自动跑，无需人工操作。

## 定时与已知限制

- **每日评估**：cron `0 23 * * *` UTC = 07:00 HKT。对应美股周二～周六早的收盘（周一早 HKT 没有新日线，脚本检测到 `data_date` 未变化会跳过推送）。GitHub 定时任务可能延迟数分钟到 20 分钟。
- **盘中监听**：两班 cron `25 13 * * 1-5` 与 `27 17 * * 1-5` UTC，每班最长约 238 分钟，用 `concurrency` 排队接力。可覆盖夏令时 13:30–20:00 UTC 与冬令时 14:30–21:00 UTC 的完整时段；但 GitHub cron 偶发延迟或单班异常退出时，可能出现几分钟到十几分钟的空档。
- **Finnhub 盘中推送仅作「接近 / 触及触发价」的预警**；最终是否出信号，以日线收盘评估结果为准。
- 公开仓库的 Actions 日志对所有人可见：脚本不会打印任何密钥，但请勿把密钥写进代码或日志。
- 数据源回退情况会记录在 `data.json` 的 `meta.source` 与 `meta.warnings` 里；若主源、兜底源都失败，工作流会报错退出，`docs/data.json` 保持上一次的内容不被覆盖。

## 本地运行 / 测试

```bash
python -m pip install -r requirements.txt
python -m unittest discover -s tests -t . -v      # 24 个单元测试
python tests/make_sample.py out.json              # 用合成场景生成样本 data.json（仅预览用，非真实行情）
```

设置环境变量 `TWELVE_DATA_API_KEY`、`FEISHU_WEBHOOK` 后可本地跑每日评估（不配 key 则走 Yahoo 兜底）：

```bash
python -m engine.daily_run
```
