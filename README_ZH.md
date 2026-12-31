# `wblens` — 零依赖离线 `.wandb` 本地看板、单文件 HTML 报告与迁移桥

[English README](README.md)

**不用改一行训练代码，只需 `export WANDB_MODE=offline` —— 零 Docker、零数据库、零第三方 Python 依赖，本地直接实时看曲线、拖拽缩放、导 PNG、终端 Diff、生成单文件交互报告，并一键转存原生 TensorBoard / CSV / Trackio / SwanLab。**

![wblens 交互式训练曲线看板](docs/dashboard-charts.png)

---

## 为什么做 `wblens`？

2026 年 11 月起 W&B（CoreWeave Forge）限制了中国大陆 IP 访问 `api.wandb.ai`（HTTP 403，详见 `wandb/wandb#13337`），同时大量高校实验室、内网集群与具身/大模型训练机本就处于离线环境：

- 上游开源训练仓（`transformers`、`LLaMA-Factory`、`verl`、`lerobot` 等）大多写死了 `import wandb`，只要加 `export WANDB_MODE=offline` 就能**零改动**完整落盘 `.wandb` 二进制日志；
- 新版 `wandb`（实测 `0.32.0`）的离线模式不再往 `files/` 写明文 `config.yaml` / `wandb-summary.json`，所有标量、超参、图像/表格元数据、系统监控、stdout 都封在二进制 `.wandb`（LevelDB + Protobuf）文件里；
- `wblens` 用**纯 Python 3.10+ 标准库**原生解析 `.wandb`（`dependencies = []`），无需安装 `wandb`、Docker 或 ClickHouse/Postgres，一条 `uvx` 命令即可实时看图、分享和迁移历史离线实验资产。

---

## 三步快速上手

```bash
# 1. 原有训练脚本一行不改，开启离线模式
export WANDB_MODE=offline
python train.py

# 2. 启动本地实时 Web 看板（加 --cache auto 开启 SQLite 持久化缓存，重启秒开；加 --allow-lan 局域网共享）
uvx wblens watch ./wandb --cache auto

# 或直接在 SSH 终端看 Unicode 趋势图排行榜 / 导出 Markdown 实验汇总表
uvx wblens summary ./wandb --sort-by eval/loss
uvx wblens summary ./wandb --sort-by eval/loss --markdown

# 零依赖超参重要性/相关性排行（Spearman/Pearson + 类别 eta²，直接找出影响 loss/acc 的关键超参）
uvx wblens sweep ./wandb --metric eval/loss --markdown

# 多随机种子消融聚合（按 group 或任意超参分组算均值 ± 标准差、95% CI，直接出 Markdown / 论文级 LaTeX booktabs）
uvx wblens group ./wandb --by scheduler --sort-by eval/loss --latex

# 自动体检训练异常（NaN/Inf、非零退出崩溃、0 步卡死、loss 尖峰；支持 --filter 与 CI --strict）
uvx wblens check ./wandb --strict --filter scheduler=cosine

# 或直接在 SSH 终端秒看两组实验的超参与指标差异（支持 --markdown）
uvx wblens diff baseline-lr3e4 cosine-warmup-s1 --path ./wandb --markdown

# 3. 导出单文件交互 HTML 报告发给导师/同事，或一键迁移到其他工具
uvx wblens export ./wandb -o report.html
uvx wblens convert ./wandb --to tensorboard -o ./tb_logs   # 无需安装 TensorFlow，已过官方 TensorBoard 实测！
uvx wblens convert ./wandb --to csv -o ./csv_out
uvx wblens convert ./wandb --to trackio -o ./trackio_migration
uvx wblens convert ./wandb --to swanlab -o ./swanlab_migration
```

手头暂时没有 `.wandb` 日志？直接用内置命令 1 秒生成 4 组逼真离线实验体验：

```bash
uvx wblens demo -o /tmp/wblens-demo
uvx wblens watch /tmp/wblens-demo/wandb
```

---

## 超参 Diff 与最优指标自动高亮

![wblens 超参对比与汇总表](docs/dashboard-diff.png)

---

## 真机实测性能与兼容性

| 实测项 | 实测结果（纯 Python 标准库，0 第三方依赖） |
| :--- | :--- |
| **真机 `wandb 0.32.0` 兼容**（2,500 步 + `wandb.Image` + `wandb.Table` + 37 项系统监控 + stdout） | **0 告警**，`89.0 ms` 完成扫描索引，扁平化媒体元数据完整还原且不污染标量曲线 |
| **50,000 步大规模压测**（`6.2 MiB` `.wandb`，**20 万标量点**） | 冷解析入库 **`878 ms`** · LTTB 20万→3千点 **`230.7 ms`** · `--cache auto` 热重启 **`14.5 ms`** |
| **零依赖 TensorBoard `tfevents` 导出**（5,000 条标量事件） | **`28.6 ms`**，已用官方 `tensorboard` `EventAccumulator` 100% 校验读通 |
| **单文件交互 HTML 报告**（`97.4 KiB`，严格 CSP，0 外链） | **`6.2 ms`**，Chromium 真机 0 控制台报错、0 外部网络请求 |
| **真机 `wandb 0.32.0` 异常检测**（`float('nan')` / `float('inf')` / 12× loss 尖峰 / `exit_code=1`） | **`100%` 精准捕获** `NON_FINITE` / `LOSS_SPIKE` / `CRASHED`（CLI + Web UI `Health` 面板同步展示） |
| **超参重要性分析 (`wblens sweep`)**（10 组 × 5k 步 = 20 万点 + 真机 `wandb 0.32.0` 6 组 sweep） | 冷扫 **`826 ms`** · Spearman/$\eta^2$ 排行 **`70.8 ms`** · `--cache auto` 热启 **`83.9 ms`** · `92.4 MiB` 峰值内存 · **0 告警** |

---

## 核心能力（`v0.5.0`）

- **纯标准库 `.wandb` 二进制解析器**：完整实现 IEEE CRC32（`zlib.crc32`）校验、32 KiB LevelDB 跨块分片重组、快速路径 Protobuf 解码、新版 `wandb 0.20–0.32+` 扁平化媒体对象重组（完整保留 `caption`/`width`/`height` 并过滤 `.size`/`.ncols` 噪音）、`AlertRecord` 与旧版 `files/config.yaml` 回退。
- **类 W&B 交互式本地 Web 看板**：
  - **双层 EMA 平滑**（浅色原始噪声曲线 + 清晰平滑主曲线）；
  - **鼠标横向拖拽局部放大**、双击复原、**全图同步缩放（Sync Zoom）**；
  - 悬停**垂直十字准星 + 曲线高亮点 + 悬浮读数面板**；
  - 单图一键导出高清 **`↓PNG`**（自带标题与图例，直接贴论文/周报）与 **`⤢`** 全屏放大弹窗；
  - **自定义 X 轴**（支持 `step`、`runtime`、`timestamp` 或任意已记录的标量指标如 `optim/tokens_M`）；
  - **按 Group 聚合均值±标准差阴影带**、对数 Y 轴、1/2/3 列切换、快捷键（`/` 搜指标、`Esc` 复位/关弹窗）；
  - **System**（GPU/CPU/内存监控）、**Media**（按键分组的图像/视频/表格）、**Config & Diff**（自动绿底高亮最低 loss / 最高 acc）、**Sweep**（零依赖超参重要性/Spearman/$\eta^2$ 排行与 Top Runs 榜单，支持 `/api/sweep`）、**Health**（`NaN`/`Inf`/崩溃/loss 尖峰异常体检面板，支持 `/api/check` 与 `/api/summary`）、**Logs**（训练日志）。
- **严格离线安全**：零 CDN、零外链、严格 CSP、JSON `<script>` 防 XSS 转义、媒体接口防路径穿越。

## License

MIT License — 详见 [LICENSE](LICENSE)。
