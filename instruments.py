# 1. Посмотрите, какие подмодули есть в пакете tinkoff.invest
import tinkoff.invest
print([attr for attr in dir(tinkoff.invest) if not attr.startswith('_')])

# 2. Проверьте, есть ли модуль 'caching'
import tinkoff.invest.caching
print([attr for attr in dir(tinkoff.invest.caching) if not attr.startswith('_')])

# 3. Если caching есть, проверьте его содержимое
import tinkoff.invest.caching.instruments_cache
print([attr for attr in dir(tinkoff.invest.caching.instruments_cache) if not attr.startswith('_')])