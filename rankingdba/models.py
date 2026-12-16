from dataclasses import dataclass


@dataclass(frozen=True)
class ConnectionField:
    key: str
    label: str
    kind: str = 'text'
    choices: tuple = ()
    width: int = 40
    secret: bool = False


@dataclass(frozen=True)
class ColumnSpec:
    key: str
    title: str
    width: int = 110
    anchor: str = 'e'
    kind: str = 'number'


@dataclass(frozen=True)
class MetricOption:
    key: str
    label: str


@dataclass(frozen=True)
class RankingSource:
    key: str
    label: str
    object_label: str
    search_label: str


@dataclass(frozen=True)
class HistorySeries:
    key: str
    title: str
    color: str = '#38bdf8'


def compare_statements(current, previous, metric_key='io_avg', previous_key='prev_io_avg', key_field='txt'):
    prior = {r.get(key_field): (i, r) for i, r in enumerate(previous, 1)}
    result = []
    for i, r in enumerate(current, 1):
        old = prior.get(r.get(key_field))
        prev = old[1].get(metric_key) if old else None
        value = r.get(metric_key)
        improvement = (
            (prev - value) * 100 / prev
            if prev not in (None, 0) and value is not None
            else None
        )
        item = dict(
            r,
            pos=i,
            prev_pos=old[0] if old else None,
            delta=i - old[0] if old else None,
            improvement=improvement,
        )
        item[previous_key] = prev
        result.append(item)
    return result


def daily_rows(rows, day):
    result = []
    for i, r in enumerate(rows, 1):
        item = dict(r, pos=i, FechaCaptura=day, universo=len(rows))
        if 'clave' not in item:
            item['clave'] = item.get('nombre')
        result.append(item)
    return result


def format_value(value, kind='number', missing='—'):
    if value is None:
        return missing
    if kind == 'rank':
        return str(value)
    if kind == 'integer':
        return f'{value:,.0f}'
    if kind == 'number':
        return f'{value:,.2f}'
    if kind == 'percent':
        return f'{value:+,.2f}%'
    if kind == 'sqltext':
        return ' '.join(str(value).split())
    return str(value)
