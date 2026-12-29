# `wblens` — 零依赖离线 `.wandb` 本地看板、单文件 HTML 报告与迁移桥

[English README](README.md)

**不用改一行训练代码，只需 `export WANDB_MODE=offline` —— 零 Docker、零数据库、零第三方 Python 依赖，本地直接实时看曲线、对比超参/图像/表格、导出单文件交互报告，并一键转存 TensorBoard / CSV / Trackio / SwanLab。**

---

## 为什么做 `wblens`？

2026 年 11 月起 W&B（CoreWeave Forge）限制了中国大陆 IP 访问 `api.wandb.ai`（HTTP 403），同时大量高校实验室、内网集群与具身/大模型训练机本就处于离线环境：

- 上游开源训练仓（`transformers`、`LLaMA-Factory`、`verl`、`lerobot` 等）大多写死了 `import wandb`，只要加 `export WANDB_MODE=offline` 就能**零改动**完整落盘 `.wandb` 二进制日志；
- 新版 `wandb`（如 `0.32.0`）的离线模式不再往 `files/` 写明文 `config.yaml` / `wandb-summary.json`，所有标量、超参、系统监控、stdout 都封在二进制 `.wandb`（LevelDB + Protobuf）文件里；
- `wblens` 用**纯 Python 3.10+ 标准库**原生解析 `.wandb`（`dependencies = []`），无需安装 `wandb`、Docker 或 ClickHouse/Postgres，一条 `uvx` 命令即可实时看图、分享和迁移历史离线实验资产。

---

## 三步快速上手

```bash
# 1. 原有训练脚本一行不改，开启离线模式
export WANDB_MODE=offline
python train.py

# 2. 启动本地实时 Web 看板（自动增量追踪正在跑的实验）
uvx wblens watch ./wandb

# 3. 导出单文件交互 HTML 报告发给导师/同事，或一键迁移到其他工具
uvx wblens export ./wandb -o report.html
uvx wblens convert ./wandb --to tensorboard -o ./tb_logs   # 无需安装 TensorFlow！
uvx wblens convert ./wandb --to csv -o ./csv_out
uvx wblens convert ./wandb --to trackio -o ./trackio_migration
uvx wblens convert ./wandb --to swanlab -o ./swanlab_migration
```

手头暂时没有 `.wandb` 日志？直接用内置命令生成 4 组逼真离线实验体验：

```bash
uvx wblens demo -o /tmp/wblens-demo
uvx wblens watch /tmp/wblens-demo/wandb
```

---

## 核心能力

- **纯标准库 `.wandb` 二进制解析器**：完整实现 IEEE CRC32（`zlib.crc32`）校验、32 KiB LevelDB 分片重组（`FIRST/MIDDLE/LAST`）、`wandb_internal.proto` 线协议解码（实测 `wandb 0.32.0` 2,500 步 / 5,000+ 点扫描索引仅 `89 ms`，零告警），支持对正在写入的 `.wandb` 按字节偏移增量 tail，并自动去重 `wandb/latest-run` 软链。
- **类 W&B 交互式本地 Web 看板**：
  - 服务端 **LTTB 降采样** + SQLite 增量索引，10 万步曲线依然丝滑；
  - EMA 平滑滑块、线性/对数 Y 轴、`step`/`runtime`/`timestamp` X 轴切换、正则筛选指标、**按 Group 聚合均值±标准差阴影带**；
  - **System**（GPU/CPU/内存监控）、**Media**（图片/视频/音频/`.table.json` 表格）、**Config & Diff**（一键仅高亮不同超参）、**Logs**（训练日志）。
- **严格离线安全**：全站零 CDN 外链、严格 CSP、JSON `<script>` 防 XSS 注入转义、媒体接口防路径穿越。
- **零依赖迁移桥**：内置纯 Python TFRecord + `tfevents` 写入器，不装 TensorFlow 也能输出原生 TensorBoard 日志，并支持 CSV/JSONL/Trackio/SwanLab 迁移。

## License

MIT License — 详见 [LICENSE](LICENSE)。
