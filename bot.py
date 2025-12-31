import asyncio
import logging
from datetime import datetime
from aiogram import Bot, Dispatcher, types
from aiogram.filters import Command
from tinkoff.invest import AsyncClient, InstrumentIdType, InstrumentStatus
from tinkoff.invest.services import InstrumentsService
from config import TINKOFF_TOKEN, TELEGRAM_TOKEN

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

bot = Bot(token=TELEGRAM_TOKEN)
dp = Dispatcher()


def quotation_to_float(quotation) -> float:
    """
    Конвертирует объект Quotation (units, nano) в число с плавающей точкой.
    Обрабатывает отрицательные значения корректно (nano может быть отрицательным).
    """
    if not hasattr(quotation, 'units') or not hasattr(quotation, 'nano'):
        return 0.0
    # Основываясь на примерах API[citation:6], дробная часть nano обрабатывается отдельно.
    return float(quotation.units) + float(quotation.nano) / 1_000_000_000


def format_price(price: float, currency: str) -> str:
    """Форматирует цену для отображения в зависимости от валюты."""
    if currency.lower() in ['rub', 'rur']:
        # Для рублей обычно 2-4 знака после запятой
        return f"{price:.4f}".rstrip('0').rstrip('.')
    else:
        return f"{price:.2f}".rstrip('0').rstrip('.')


@dp.message(Command('start'))
async def cmd_start(message: types.Message):
    help_text = (
        "Привет! Я бот для выгрузки стакана по акциям и облигациям.\n"
        "Доступные команды:\n"
        "/start - показать это сообщение\n"
        "/help - помощь\n"
        "/orderbook <тикер> - получить стакан по указанному тикеру (например, /orderbook VTBR)"
    )
    await message.answer(help_text)


@dp.message(Command('help'))
async def cmd_help(message: types.Message):
    help_text = (
        "Для получения стакана отправьте команду:\n"
        "/orderbook <тикер>\n"
        "Например: /orderbook VTBR (для акции ВТБ)\n"
        "Или: /orderbook SU26238RMFS4 (для облигации)\n"
        "\n⚠️ Данные доступны только в рабочее время биржи!"
    )
    await message.answer(help_text)


@dp.message(Command('orderbook'))
async def cmd_orderbook(message: types.Message):
    args = message.text.split()
    if len(args) < 2:
        await message.answer("Укажите тикер. Например: /orderbook VTBR")
        return
    ticker = args[1].upper()

    try:
        async with AsyncClient(TINKOFF_TOKEN) as client:
            # 1. ПОИСК ИНСТРУМЕНТА С УКАЗАНИЕМ КЛАССА
            # Для акций Московской биржи класс = TQBR, для валюты - CETS и т.д.
            # Сначала пробуем акции (TQBR)
            class_codes_to_try = ['TQBR', 'TQTD', 'SPBXM']
            instrument = None
            instrument_info = None

            for class_code in class_codes_to_try:
                try:
                    logger.info(f"Пробуем найти инструмент {ticker} в классе {class_code}")
                    instruments: InstrumentsService = client.instruments
                    # Ищем по тикеру и классу площадки
                    instrument_response = await instruments.get_instrument_by(
                        id_type=InstrumentIdType.INSTRUMENT_ID_TYPE_TICKER,
                        class_code=class_code,
                        id=ticker
                    )
                    if instrument_response.instrument:
                        instrument = instrument_response.instrument
                        instrument_info = instrument
                        logger.info(f"Инструмент найден в классе {class_code}")
                        break
                except Exception as e:
                    logger.debug(f"Инструмент не найден в классе {class_code}: {e}")
                    continue

            # Если не нашли через get_instrument_by, пробуем старый способ
            if not instrument:
                logger.info(f"Пробуем найти инструмент {ticker} через find_instrument")
                find_response = await client.instruments.find_instrument(query=ticker)
                if find_response.instruments:
                    # Берем первый активный инструмент
                    active_instruments = [i for i in find_response.instruments
                                          if i.api_trade_available_flag and i.buy_available_flag]
                    if active_instruments:
                        instrument = active_instruments[0]
                        # Получаем полную информацию по FIGI
                        figi_response = await client.instruments.get_instrument_by(
                            id_type=InstrumentIdType.INSTRUMENT_ID_TYPE_FIGI,
                            id=instrument.figi
                        )
                        instrument_info = figi_response.instrument
                    else:
                        instrument = find_response.instruments[0]

            if not instrument:
                await message.answer(f"Инструмент с тикером '{ticker}' не найден.")
                return

            # 2. ПОЛУЧЕНИЕ ПОЛНОЙ ИНФОРМАЦИИ
            figi = instrument.figi
            instrument_name = getattr(instrument_info, 'name', getattr(instrument, 'name', ticker))
            instrument_lot = getattr(instrument_info, 'lot', getattr(instrument, 'lot', 1))
            instrument_currency = getattr(instrument_info, 'currency',
                                          getattr(instrument, 'currency', 'N/A'))
            api_trade_available = getattr(instrument, 'api_trade_available_flag', False)

            # 3. ПРОВЕРКА ДОСТУПНОСТИ ТОРГОВЛИ
            if not api_trade_available:
                await message.answer(
                    f"⚠️ Для {instrument_name} ({ticker}) торговля через API временно недоступна.\n"
                    f"Попробуйте позже или используйте другой инструмент."
                )
                return

            # 4. ПОЛУЧЕНИЕ СТАТУСА ТОРГОВЛИ
            trading_status = "Неизвестен"
            try:
                status_response = await client.market_data.get_trading_status(figi=figi)
                trading_status = str(status_response.market_order_available_flag)
            except Exception as e:
                logger.warning(f"Не удалось получить торговый статус: {e}")

            # 5. ПОЛУЧЕНИЕ СТАКАНА
            orderbook_response = await client.market_data.get_order_book(figi=figi, depth=10)

            # 6. ФОРМАТИРОВАНИЕ ОТВЕТА
            last_price_float = quotation_to_float(orderbook_response.last_price)

            lines = [
                f"📊 Стакан для {instrument_name} ({ticker}):",
                f"FIGI: {figi}",
                f"Торговый статус: {'Доступен' if trading_status == 'True' else 'Недоступен'}",
                f"Лот: {instrument_lot}",
                f"Валюта: {instrument_currency}",
                f"Цена последней сделки: {format_price(last_price_float, instrument_currency)} {instrument_currency}",
                ""
            ]

            # Проверяем, есть ли данные в стакане
            bids = getattr(orderbook_response, 'bids', [])
            asks = getattr(orderbook_response, 'asks', [])

            if not bids and not asks:
                lines.append("⚠️ Стакан пуст в данный момент.")
                lines.append("Возможные причины:")
                lines.append("• Торги по инструменту не идут")
                lines.append("• Временное отсутствие ликвидности")
                lines.append("• Внебиржевой инструмент")
            else:
                lines.append("🔻 Заявки на покупку (bid):")
                if bids:
                    for bid in bids[:5]:  # Показываем первые 5 заявок
                        price = quotation_to_float(bid.price)
                        lines.append(
                            f"  {format_price(price, instrument_currency)} {instrument_currency} × {bid.quantity}")
                else:
                    lines.append("  (нет заявок)")

                lines.append("")
                lines.append("🔺 Заявки на продажу (ask):")
                if asks:
                    for ask in asks[:5]:  # Показываем первые 5 заявок
                        price = quotation_to_float(ask.price)
                        lines.append(
                            f"  {format_price(price, instrument_currency)} {instrument_currency} × {ask.quantity}")
                else:
                    lines.append("  (нет заявок)")

            lines.append("")
            lines.append(f"Глубина стакана: {getattr(orderbook_response, 'depth', 10)}")

            # Время обновления
            time_value = getattr(orderbook_response, 'time', None)
            if time_value:
                try:
                    # Конвертируем время в читаемый формат
                    dt = time_value.replace(tzinfo=None)
                    time_str = dt.strftime('%H:%M:%S')
                    lines.append(f"Время обновления: {time_str}")
                except Exception as e:
                    logger.debug(f"Ошибка форматирования времени: {e}")
                    lines.append(f"Время обновления: {time_value}")
            else:
                lines.append("Время обновления: N/A")

            # Отправляем результат
            await message.answer("\n".join(lines))

    except Exception as e:
        logger.exception(f"Ошибка при получении стакана для {ticker}")
        error_msg = str(e)
        if "not found" in error_msg.lower() or "не найден" in error_msg.lower():
            await message.answer(f"Инструмент '{ticker}' не найден. Проверьте тикер.")
        elif "unavailable" in error_msg.lower() or "недоступен" in error_msg.lower():
            await message.answer(f"Сервис временно недоступен. Попробуйте позже.")
        else:
            await message.answer(f"Произошла ошибка: {error_msg}")


async def main():
    logger.info("Запуск бота...")
    await dp.start_polling(bot)


if __name__ == '__main__':
    asyncio.run(main())