# Basis trading на Uniswap V3 и Hyperliquid

Учебный исторический бэктест. Спотовая нога — WETH/USDC на Uniswap V3 в Ethereum. Хедж — шорт ETH-perp на Hyperliquid. Основное сравнение — хедж с ребалансировкой, статический хедж и депозит USDC в Aave V3.

Период данных — с 1 сентября по 29 ноября 2026 года включительно, UTC.

## Проверка данных за одни сутки

```bash
python3 scripts/collect_day.py 2026-09-01
```

Скрипт сохраняет 24 строки в `data/basis_day.csv`. Спотовые цены выражены в USDC за WETH. Поля `perp_open` и `perp_close` — цены сделок по ETH-perp. Реальная отметка времени расчёта funding сохраняется отдельно от начала часа. Пропущенный или повторный час останавливает сбор.

Источники — [свечи пула Uniswap в GeckoTerminal](https://docs.coingecko.com/reference/pool-ohlcv-contract-address) и [свечи ETH и funding в Hyperliquid Info API](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint). Сохранённая ставка относится к событию расчёта внутри часа. При симуляции её нужно применять только к позиции, уже открытой к этому событию.

## Данные за 90 дней

В `data/basis_hourly.csv` хранятся 2 160 общих часов спота, перпа и funding. В `data/aave_usdc_daily.csv` хранятся 90 дневных значений базовой APY в процентах без токеновых наград. В `data/aave_usdc_warmup.csv` сохранён последний снимок перед началом периода, чтобы начислять доход с первого часа по уже известной ставке. Источник APY — [Aave V3 USDC на Ethereum в DeFiLlama](https://defillama.com/yields/pool/aa70268e-4b52-42bf-a116-608b370f9501).

Исходная отметка времени снимка APY сохранена. При моделировании ставку нельзя использовать до этой отметки. Свечи Hyperliquid содержат цены сделок. Исторический mark price в этих данных отсутствует.

Повторная загрузка работает на Python 3.10+ без сторонних библиотек, пока API отдают нужный период. Сохранённые CSV доступны для прогона без API.

```bash
python3 scripts/collect_history.py
```

## Проверочный прогон Fractal

```bash
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
python -m scripts.check_fractal
```

Последняя команда строит наблюдения для всего CSV и прогоняет проверочную пару на первых трёх часах. Это проверка подключения данных без торговых издержек. Она не рассчитывает результат стратегии за период.

На открытии часа обе ноги получают свои цены. Событие funding с более поздней отметкой приходит отдельным наблюдением без торговых действий. Если отметки совпадают, Fractal сначала начисляет funding на существующую позицию, затем открывает или меняет позицию. Реальная ставка сохранена в `recorded_funding_rate`.

Для проверочного прогона цена открытия ETH-perp используется как приближение для поля mark price, а цена открытия WETH на Uniswap — как приближение цены оракула для расчёта funding. Это разные приближения. Для моделирования ликвидаций и точного сверения выплат потребуются исторические цены Hyperliquid. [Порядок расчёта funding на Hyperliquid](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/funding)
