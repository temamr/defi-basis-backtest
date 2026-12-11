import csv
import json
from datetime import datetime
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    Image, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle,
)

RESULTS = Path("results")
OUT = Path("output/pdf")
COLORS = ("#00796B", "#4867A0", "#955C20")
INK = "#16283C"
LABELS = ("С ребалансировкой", "Статический хедж", "Aave V3")
NAMES = ("dynamic", "static", "aave")


def read_rows(name):
    with (RESULTS / f"test_{name}.csv").open(newline="", encoding="utf-8") as file:
        return list(csv.DictReader(file))


def style_axis(ax):
    ax.grid(axis="y", alpha=0.25)
    ax.spines[["top", "right"]].set_visible(False)
    ax.xaxis.set_major_locator(mdates.WeekdayLocator(interval=2))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%d.%m"))
    ax.tick_params(labelsize=8, length=3)
    ax.margins(x=0.01)


def make_figures():
    data = [read_rows(name) for name in NAMES]
    times = [datetime.fromisoformat(r["time"]) for r in data[0]]
    fig, axes = plt.subplots(2, 1, figsize=(7.3, 4.1), layout="constrained")
    for rows, label, color in zip(data, LABELS, COLORS):
        y = [float(r["nav"]) - 10_000 for r in rows]
        axes[0].plot(times, y, color=color, label=label, linewidth=1.05)
        axes[1].plot(times[::24], y[::24], color=color, linewidth=1.4)
    for ax, title in zip(axes, ("Все часовые оценки", "Оценки на границах суток, UTC")):
        ax.set_title(title, loc="left", fontsize=9, fontweight="bold")
        ax.set_ylabel("PnL, USDC", fontsize=8)
        ax.axhline(0, color="#81909E", linewidth=0.65)
        style_axis(ax)
    axes[0].legend(loc="upper left", fontsize=7, frameon=False, ncol=3)
    fig.savefig(RESULTS / "pnl.png", dpi=180)
    plt.close(fig)

    fig, axes = plt.subplots(2, 1, figsize=(7.3, 3.3), layout="constrained")
    for rows, label, color in zip(data[:2], LABELS[:2], COLORS[:2]):
        axes[0].plot(times[:-1], [float(r["leverage"]) for r in rows[:-1]],
                     color=color, label=label, linewidth=1)
        axes[1].plot(times, [float(r["funding"]) for r in rows],
                     color=color, linewidth=1.3)
    for value in (1.25, 1.75):
        axes[0].axhline(value, color="#81909E", linestyle="--", linewidth=0.85)
    i = next(i for i, row in enumerate(data[0]) if row["event"] == "rebalance")
    axes[0].scatter(times[i], float(data[0][i]["leverage"]), color=COLORS[0], s=18, zorder=3)
    axes[0].legend(fontsize=7, frameon=False, ncol=2, loc="upper right")
    axes[0].set_ylabel("Плечо, ×", fontsize=8)
    axes[1].set_ylabel("Funding, USDC", fontsize=8)
    for ax in axes:
        style_axis(ax)
    fig.savefig(RESULTS / "hedge.png", dpi=180)
    plt.close(fig)


def number(n, places=2):
    return f"{n:,.{places}f}".replace(",", " ").replace(".", ",")


def footer(canvas, doc):
    w, _ = A4
    canvas.setStrokeColor(colors.HexColor("#D7E0E7"))
    canvas.line(44, 43, w - 44, 43)
    canvas.setFillColor(colors.HexColor("#52677A"))
    canvas.setFont("Body", 8)
    canvas.drawString(44, 28, "Uniswap V3 / Hyperliquid   •   Бэктест базиса ETH")
    canvas.drawRightString(w - 44, 28, str(doc.page))


def make_pdf(summary):
    fonts = Path(matplotlib.get_data_path()) / "fonts/ttf"
    pdfmetrics.registerFont(TTFont("Body", str(fonts / "DejaVuSans.ttf")))
    pdfmetrics.registerFont(TTFont("Bold", str(fonts / "DejaVuSans-Bold.ttf")))
    pdfmetrics.registerFontFamily("Body", normal="Body", bold="Bold")
    body = ParagraphStyle("Body", fontName="Body", fontSize=9.4, leading=14.5,
                          textColor=colors.HexColor(INK), spaceAfter=8)
    small = ParagraphStyle("Small", parent=body, fontSize=8, leading=12,
                           textColor=colors.HexColor("#52677A"))
    h1 = ParagraphStyle("Title", parent=body, fontName="Bold", fontSize=25,
                        leading=30, spaceAfter=14)
    h2 = ParagraphStyle("Heading", parent=body, fontName="Bold", fontSize=13.5,
                        leading=17.5, spaceBefore=10, spaceAfter=8)
    cell = ParagraphStyle("Cell", parent=body, fontSize=8.1, leading=11, spaceAfter=0,
                          alignment=TA_LEFT)
    story = []

    def p(value, style=body):
        story.append(Paragraph(value, style))

    def heading(value):
        p(value, h2)

    def table(headers, rows, widths):
        grid = [[Paragraph(f"<b>{v}</b>", cell) for v in headers]]
        grid.extend([[Paragraph(str(v), cell) for v in row] for row in rows])
        result = Table(grid, colWidths=widths, hAlign="LEFT", repeatRows=1)
        result.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#DCEAE8")),
            ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, colors.HexColor("#F3F6F8")]),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ("TOPPADDING", (0, 0), (-1, -1), 5),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
        ]))
        story.extend([result, Spacer(1, 9)])

    def fig(name, height):
        story.append(Image(str(RESULTS / name), width=507, height=height, hAlign="LEFT"))

    test = summary["periods"]["test"]
    full = summary["periods"]["full"]
    quotes = summary["quote_sensitivity"]
    p("Бэктест базисной стратегии<br/>на Uniswap V3 и Hyperliquid", h1)
    p("WETH/USDC и ETH perpetual · 1 сентября — 29 ноября 2026 года · UTC", small)
    heading("1. Задача и гипотеза")
    p("Покупаем WETH на Uniswap V3 и открываем шорт ETH на Hyperliquid на то же количество ETH. "
      "Противоположные позиции гасят большую часть направленного риска. Источники результата — "
      "выплаты funding и изменение спреда между рынками. Положительный funding приносит доход шорту, "
      "отрицательный создаёт расход. Разница цен, затраты и риск ликвидации сохраняются.")
    p("Проверяем, приносит ли изменение размера обеих ног по плечу больше чистого PnL при приемлемой "
      "нагрузке на маржу. На отдельном 60-дневном отрезке динамический хедж заработал "
      f"<b>{number(test['dynamic']['net_pnl'])} USDC</b>, статический — "
      f"<b>{number(test['static']['net_pnl'])} USDC</b>, Aave — "
      f"<b>{number(test['aave']['net_pnl'])} USDC</b>. Разница двух хеджей мала и меняет знак при росте издержек.")
    heading("2. Рынки и данные")
    table(["Ряд", "Источник и частота", "Обработка"], [
        ("Спот WETH/USDC", "Uniswap V3, Ethereum, GeckoTerminal. 2 160 часовых свечей.",
         "Открытие и последнее закрытие в USDC за WETH. Пара и порядок токенов проверяются."),
        ("ETH-perp и funding", "Hyperliquid Info API. 2 160 свечей и 2 160 фактических ставок.",
         "Один funding на час. Храним точное время события. Цены сделок служат приближением mark price."),
        ("Aave V3 USDC", "DeFiLlama, Ethereum. 90 снимков APY и один предшествующий.",
         "Базовая APY без наград. Каждая ставка действует с момента снимка."),
    ], [113, 180, 214])
    p("UTC-индекс непрерывен. Загрузчик проверяет пропуски и дубликаты часов, корректность цен "
      "и соответствие времени funding свечам. Основной сценарий сохраняет исходные котировки. "
      "Сырые API-ответы заменены проверенными CSV с полями, нужными для воспроизведения.")
    p("Пул Ethereum WETH/USDC 0,05%<br/>0x88e6a0c2ddd26feeb64f039a2c41296fcb3f5640", small)
    story.append(PageBreak())

    heading("3. Позиция и правило ребалансировки")
    p("Стартовый капитал C = 10 000 USDC. На Ethereum оставляем 10% капитала в резерве после входа. "
      "Остальной капитал распределяем на покупку q WETH и маржу шорта −q. "
      "Вход обеих ног на первой часовой отметке. Целевое эффективное плечо шорта L* = 1,50× после комиссии входа.")
    p("Пусть S — цена WETH, P — цена ETH-perp, M — стоимость маржинального счёта с нереализованным PnL. "
      "Плечо L = qP/M. При отклонении |L − L*| > b ставим сигнал. На следующем часовом открытии "
      "исполняем его, если отклонение ещё сохраняется. Новый размер тянется к L*; для расчёта учитываем "
      "предстоящую комиссию перпа и проскальзывание. Изменяем обе ноги на одинаковое количество ETH.")
    p("Если хедж надо уменьшить, продаём WETH и выкупаем часть шорта. Если надо увеличить, покупаем "
      "WETH за имеющийся резерв, оставляя средства на газ. Пропускаем корректировку размером меньше "
      "10 USDC на споте. Межсетевых переводов и внешних пополнений в ходе прогона нет.")
    p("Обе ноги закрываются по ценам закрытия последней свечи. При моделируемой ликвидации шорта "
      "остаток WETH продаётся на ближайшей доступной торговой отметке. Статический вариант входит "
      "в тот же размер на той же марже и держит его до выхода. Aave размещает капитал за вычетом газа.")
    heading("4. Хронология, комиссии и калибровка")
    p("Fractal 1.4.0 обновляет позиции до вызова стратегии. Если funding совпадает с началом часа, "
      "начисляем его на старый размер до торговли. Событие внутри часа приходит отдельно и применяет "
      "ставку к открытой к этому моменту позиции. Платёж шорту равен q × S × r, где r — ставка, "
      "а S — приближение oracle price. На последнем закрытии дополнительного funding нет.")
    table(["Допущение", "Базовое значение"], [
        ("Комиссия", "5 б.п. Uniswap, 4,5 б.п. Hyperliquid taker на каждую сделку."),
        ("Проскальзывание", "2 б.п. на каждую ногу, добавляем к комиссии в исполнении Fractal."),
        ("Газ", "3 USDC за спотовый своп, 3 USDC за вход и 3 USDC за выход в Aave."),
        ("Маржа и учёт", "Изолированная модель Fractal, параметр max leverage 25×, USDC ≈ USD."),
    ], [140, 367])
    p("На сентябрьских 30 днях выбираем b из {0,15; 0,25; 0,35}: максимальный чистый PnL среди "
      "вариантов с наблюдаемым плечом ≤ 2×. Если таких нет, выбираем минимальное пиковое плечо.")
    table(["Порог b", "Чистый PnL, USDC", "Пик плеча"], [
        (number(float(b)), number(m["net_pnl"]), number(m["max_leverage"]) + "×")
        for b, m in summary["calibration"].items()
    ], [136, 200, 171])
    p(f"Выбран b = {number(summary['band'])}, рабочий диапазон 1,25–1,75×. "
      "На 1 октября все варианты стартуют заново. Октябрь и ноябрь не участвуют в выборе b.", small)
    story.append(PageBreak())

    heading("5. Результаты вне калибровки")
    p("1 октября — 29 ноября, 60 суток. Все результаты приведены после комиссий и закрытия позиций.")
    rows = []
    for label, key, digits in [
        ("Чистый PnL, USDC", "net_pnl", 2),
        ("Доходность, %", "return_pct", 3),
        ("Годовой эквивалент, %", "annualized_pct", 2),
        ("Sharpe, дневной ряд", "sharpe", 2),
        ("Макс. просадка, %", "max_drawdown_pct", 2),
        ("Оборот двух ног, USDC", "turnover", 2),
        ("Комиссии / проскальз. / газ, USDC", None, 2),
        ("Funding, USDC", "funding", 2),
        ("Пик плеча, ×", "max_leverage", 2),
        ("Ребалансировки / ликвидации", None, 0),
    ]:
        if key:
            values = [number(test[name][key], digits) for name in NAMES]
            if key == "max_leverage":
                values[-1] = "—"
        elif digits == 2:
            values = [" / ".join(number(test[name][k]) for k in ("fees", "slippage", "gas"))
                      for name in NAMES]
        else:
            values = [f"{test[name]['rebalances']} / {test[name]['liquidations']}"
                      for name in NAMES[:2]] + ["—"]
        rows.append((label, *values))
    table(["Показатель", "Ребалансировка", "Статический", "Aave V3"], rows, [197, 104, 104, 102])
    fig("pnl.png", 280)
    p("Рис. 1. Чистый накопленный результат от стартовых 10 000 USDC. Верхняя панель показывает "
      "все наблюдения, включая всплеск 29 октября. Нижняя показывает оценки на границах суток.", small)
    p("Просадка измерена от часового максимума NAV, включая стартовый капитал. Sharpe рассчитан "
      "по дневным доходностям с нулевой ставкой сравнения и множителем √365. У Aave гладкий "
      "модельный ряд из снимков APY, поэтому его Sharpe ограниченно сопоставим с результатом рыночного хеджа.", small)
    story.append(PageBreak())

    heading("6. Почему меняется результат")
    fig("hedge.png", 222)
    p("Рис. 2. Плечо после часовых действий и накопленный funding. Точка отмечает ребалансировку, "
      "пунктир — пороги. На 60-дневном отрезке размер вырос один раз. Спотового резерва хватило "
      "на частичное восстановление плеча, до 1,41×.", small)
    p(f"Чистый прирост к статике составил {number(test['dynamic']['net_pnl'] - test['static']['net_pnl'])} "
      "USDC. Дополнительные выплаты funding перекрыли издержки ребалансировки. "
      "На этом отрезке ребалансировка не снизила пиковое плечо.")
    table(["Сценарий", "Ребалансировка", "Статический", "Aave V3"], [
        ("Газ и проскальзывание ×0", *[number(summary["sensitivity"]["0"][n]["net_pnl"]) for n in NAMES]),
        ("Базовый сценарий ×1", *[number(test[n]["net_pnl"]) for n in NAMES]),
        ("Газ и проскальзывание ×2", *[number(summary["sensitivity"]["2"][n]["net_pnl"]) for n in NAMES]),
        ("Полные 90 дней, включая калибровку", *[number(full[n]["net_pnl"]) for n in NAMES]),
    ], [197, 104, 104, 102])
    p("Чистый PnL в USDC. Торговые комиссии в трёх сценариях издержек одинаковы в б.п.", small)
    p("На полных 90 днях динамический вариант удерживал плечо ниже (пик "
      f"{number(full['dynamic']['max_leverage'])}× против {number(full['static']['max_leverage'])}×), "
      "но заработал меньше статики. Этот прогон включает период выбора порогов и служит иллюстрацией.")
    p("Дни теста разделили по движению WETH между границами суток. На "
      f"{summary['regimes']['up']['days']} днях роста динамический хедж набрал "
      f"{number(summary['regimes']['up']['dynamic'])} USDC против "
      f"{number(summary['regimes']['up']['static'])} у статики. На "
      f"{summary['regimes']['down']['days']} днях снижения — "
      f"{number(summary['regimes']['down']['dynamic'])} против "
      f"{number(summary['regimes']['down']['static'])}. Группы рассчитаны после прогона.")
    story.append(PageBreak())

    heading("7. Проверка устойчивости и ограничения")
    p("29 октября в 21:00 UTC открытие WETH на Uniswap составило 2 632,36 USDC против 2 256,60 "
      "на Hyperliquid. Базис достиг −14,27%. По часовым свечам нельзя установить, был ли такой "
      "разрыв доступен одновременному исполнению. Основные оценки сохраняют наблюдение.")
    p(f"В диагностике ограничили базис диапазоном ±50 б.п. через цену спота на той же отметке "
      f"({len(quotes['changed_hours'])} изменённых часов). Просадка динамики изменилась с "
      f"{number(test['dynamic']['max_drawdown_pct'])}% до {number(quotes['dynamic']['max_drawdown_pct'])}%, "
      f"статики — с {number(test['static']['max_drawdown_pct'])}% до "
      f"{number(quotes['static']['max_drawdown_pct'])}%. Итоговый PnL обоих хеджей изменился меньше "
      "чем на 0,01 USDC. Это синтетическая проверка чувствительности к оценке NAV, а не исправленная история цен.")
    p("Часовой open на двух рынках может относиться к разным сделкам внутри часа. Нет истории "
      "mark/oracle, стакана, ликвидности по тикам и фактического газа каждой сделки. Модель может "
      "пропустить ликвидацию внутри часа. Исполнение двух ног считается одновременным. Начальные "
      "средства размещены заранее, стоимость ввода между сетями и риск USDC в расчёт не включены. "
      "Aave также несёт риск протокола и ликвидности выхода.")
    heading("8. Вывод и воспроизводимость")
    p("Динамический хедж показал небольшую чистую прибавку к статике на тестовом отрезке, "
      "уступил Aave и проиграл статике при удвоенном газе и проскальзывании. Ребалансировка "
      "может ограничить рост плеча, но её выгода зависит от направления рынка и стоимости сделок. "
      "Для более сильного вывода нужны более длинный период и синхронизированные котировки.")
    p("В GitHub сохранены исходные CSV, код, тесты и результаты. "
      "Бэктест пересчитывается локально без обращений к API. В коде проверяются замыкание обеих "
      "позиций, баланс PnL на каждом событии, комиссии по журналу Fractal и момент начисления funding.")
    heading("Источники")
    for title, url in [
        ("Adams et al., Uniswap v3 Core", "https://app.uniswap.org/whitepaper-v3.pdf"),
        ("CoinGecko, Pool OHLCV by address", "https://docs.coingecko.com/reference/pool-ohlcv-contract-address"),
        ("Hyperliquid, Info endpoint", "https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint"),
        ("Hyperliquid, Funding", "https://hyperliquid.gitbook.io/hyperliquid-docs/trading/funding"),
        ("Hyperliquid, Fees", "https://hyperliquid.gitbook.io/hyperliquid-docs/trading/fees"),
        ("DeFiLlama, Aave Ethereum USDC", "https://defillama.com/yields/pool/aa70268e-4b52-42bf-a116-608b370f9501"),
        ("Fractal, исходный код и документация", "https://github.com/Logarithm-Labs/fractal-defi"),
        ("Репозиторий проекта", "https://github.com/temamr/uniswap-hyperliquid-basis"),
    ]:
        p(f'<a href="{url}" color="#006B62">{title}</a>', small)

    OUT.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(str(OUT / "whitepaper.pdf"), pagesize=A4,
                            leftMargin=44, rightMargin=44, topMargin=43, bottomMargin=54,
                            title="Бэктест базисной стратегии на Uniswap V3 и Hyperliquid")
    doc.build(story, onFirstPage=footer, onLaterPages=footer)


if __name__ == "__main__":
    make_figures()
    make_pdf(json.loads((RESULTS / "summary.json").read_text()))
