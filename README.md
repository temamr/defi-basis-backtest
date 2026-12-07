# Basis trading на Uniswap V3 и Hyperliquid

Учебный исторический бэктест. Спотовая нога — WETH/USDC на Uniswap V3 в Ethereum. Хедж — шорт ETH-perp на Hyperliquid. Основное сравнение — хедж с ребалансировкой, статический хедж и депозит USDC в Aave V3.

Период данных — с 1 сентября по 29 ноября 2026 года включительно, UTC.

## Проверка данных за одни сутки

```bash
python3 scripts/collect_day.py 2026-09-01
```

Скрипт сохраняет 24 строки в `data/basis_day.csv`. Спотовые цены выражены в USDC за WETH. Поля `perp_open` и `perp_close` — цены сделок по ETH-perp. Реальная отметка времени расчёта funding сохраняется отдельно от начала часа. Пропущенный или повторный час останавливает сбор.

Источники — [свечи пула Uniswap в GeckoTerminal](https://docs.coingecko.com/reference/pool-ohlcv-contract-address) и [свечи ETH и funding в Hyperliquid Info API](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint). Сохранённая ставка относится к событию расчёта внутри часа. При симуляции её нужно применять только к позиции, уже открытой к этому событию.
