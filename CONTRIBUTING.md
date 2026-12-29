# Contributing to `wblens`

Thank you for helping improve `wblens`!

## Design Principles
- **Zero runtime dependencies**: `wblens` uses Python 3.10+ standard library only (`dependencies = []`) so it runs instantly on air-gapped clusters, HPC nodes, and laptops via `uvx wblens` or `pip install wblens`.
- **Strict security**: All served and exported HTML enforces a strict Content-Security-Policy, zero external CDNs, safe JSON `<script>` escaping, and path-traversal-proof media resolution.

## Local Development

```bash
git clone https://github.com/haonan-ai/wblens.git
cd wblens
PYTHONPATH=src python3 -W error -m unittest discover -s tests -v
ruff check src tests
```

Try the built-in synthetic demo:

```bash
PYTHONPATH=src python3 -m wblens demo -o /tmp/wblens-demo
PYTHONPATH=src python3 -m wblens watch /tmp/wblens-demo/wandb
```
