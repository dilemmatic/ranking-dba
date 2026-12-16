import sys
from datetime import date, datetime

import pytest

from rankingdba.providers import postgresql
from rankingdba.providers.base import (
    AuthenticationError,
    InvalidConfigError,
    MissingDependencyError,
    PermissionDeniedError,
    QueryError,
)
from rankingdba.providers.postgresql import PostgresProvider, build_connect_kwargs


def make_provider(password='secret'):
    return PostgresProvider(
        {
            'host': 'pg.example',
            'port': 5432,
            'database': 'metrics',
            'user': 'reader',
            'sslmode': 'require',
        },
        password,
    )


def test_postgresql_normalize_settings_validation():
    provider = PostgresProvider.normalize_settings({
        'host': ' pg.example ',
        'port': '6543',
        'database': ' metrics ',
        'user': ' reader ',
        'sslmode': 'REQUIRE',
    })
    assert provider == {
        'host': 'pg.example',
        'port': 6543,
        'database': 'metrics',
        'user': 'reader',
        'sslmode': 'require',
    }
    with pytest.raises(InvalidConfigError, match='host'):
        PostgresProvider.normalize_settings({'database': 'db', 'user': 'u'})
    with pytest.raises(InvalidConfigError, match='base de datos'):
        PostgresProvider.normalize_settings({'host': 'h', 'user': 'u'})
    with pytest.raises(InvalidConfigError, match='usuario'):
        PostgresProvider.normalize_settings({'host': 'h', 'database': 'db'})
    with pytest.raises(InvalidConfigError, match='Puerto'):
        PostgresProvider.normalize_settings({'host': 'h', 'database': 'db', 'user': 'u', 'port': 'abc'})
    with pytest.raises(InvalidConfigError, match='Puerto'):
        PostgresProvider.normalize_settings({'host': 'h', 'database': 'db', 'user': 'u', 'port': 70000})
    with pytest.raises(InvalidConfigError, match='SSL'):
        PostgresProvider.normalize_settings({'host': 'h', 'database': 'db', 'user': 'u', 'sslmode': 'bad'})


def test_postgresql_sanitize_settings_falls_back_on_bad_types():
    assert PostgresProvider.sanitize_settings({
        'host': 12,
        'port': '5432',
        'database': None,
        'user': False,
        'sslmode': 'bad',
    }) == PostgresProvider.default_settings()


def test_postgresql_connection_fields_and_build_kwargs():
    fields = {field.key: field for field in PostgresProvider.connection_fields()}
    assert list(fields) == ['host', 'port', 'database', 'user', 'password', 'sslmode']
    assert fields['password'].secret is True
    assert fields['sslmode'].kind == 'choice'
    assert 'verify-full' in fields['sslmode'].choices

    settings = {
        'host': 'pg.example',
        'port': 5433,
        'database': 'metrics',
        'user': 'reader',
        'sslmode': 'require',
    }
    kwargs = build_connect_kwargs(settings, 'secret')
    assert kwargs == {
        'host': 'pg.example',
        'port': 5433,
        'dbname': 'metrics',
        'user': 'reader',
        'sslmode': 'require',
        'connect_timeout': 10,
        'application_name': 'RankingDBA',
        'password': 'secret',
    }
    assert 'password' not in build_connect_kwargs(settings, '')


def test_postgresql_capabilities_have_no_fake_cpu_or_plan_age():
    provider = make_provider()
    assert provider.id == 'postgresql'
    assert provider.name == 'PostgreSQL'
    assert provider.object_label == 'Sentencia SQL'
    assert provider.search_label == 'Buscar sentencia:'
    assert provider.detail_title == 'Detalle de la sentencia por base y usuario'
    assert provider.missing_text == 'N/D'
    assert provider.supports_capture is True
    assert [m.key for m in provider.metrics()] == ['time_avg_ms', 'blocks_avg']
    assert provider.default_metric() == 'time_avg_ms'
    assert [c.key for c in provider.ranking_columns()] == [
        'execs', 'blocks', 'blocks_avg', 'time_total_ms', 'time_avg_ms',
    ]
    detail_keys = [c.key for c in provider.detail_columns('time_avg_ms')]
    assert detail_keys == [
        'origen', 'execs', 'blocks', 'blocks_avg', 'time_total_ms',
        'time_avg_ms', 'prev_metric', 'improvement',
    ]
    assert 'cpu' not in detail_keys
    assert [c.key for c in provider.detail_columns('blocks_avg')][-2:] == ['prev_metric', 'improvement']
    assert [s.key for s in provider.history_series('blocks_avg')] == [
        'time_avg_ms', 'blocks_avg', 'pos',
    ]
    assert 'Posición histórica' in provider.history_series('time_avg_ms')[2].title
    assert 'Tiempo/ejec.' in provider.history_series('time_avg_ms')[2].title
    assert 'Bloques/ejec.' in provider.history_series('blocks_avg')[2].title
    assert 'CPU' not in ' '.join(s.title for s in provider.history_series('time_avg_ms'))
    assert provider.ranking_note('time_avg_ms').startswith('Ranking por Tiempo/ejec. (ms)')
    assert provider.ranking_note('blocks_avg').startswith('Ranking por Bloques/ejec.')
    assert 'cpu' not in provider.ranking_csv_fields()
    assert 'prev_metric' in provider.detail_csv_fields('time_avg_ms')
    assert 'prev_io_avg' not in provider.detail_csv_fields('time_avg_ms')
    assert provider.detail_compare_key('blocks_avg') == 'blocks_avg'
    assert provider.detail_compare_key('desconocida') == 'time_avg_ms'
    assert provider.statement_history_csv_fields()[0] == 'Objeto'


class PgError(Exception):
    def __init__(self, sqlstate, message):
        super().__init__(message)
        self.sqlstate = sqlstate


class FakePgCursor:
    def __init__(self, recorder, rows, state, kwargs):
        self.recorder = recorder
        self.rows = rows
        self.state = state
        self.kwargs = kwargs
        self.description = None
        self._result = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def execute(self, sql, params):
        self.recorder.append((sql, params, self.kwargs))
        if self.state:
            raise self.state
        self.description = [('ok',)]
        self._result = self.rows

    def fetchall(self):
        return self._result


class FakePgConnection:
    def __init__(self, recorder, rows, state, kwargs):
        self.recorder = recorder
        self.rows = rows
        self.state = state
        self.kwargs = kwargs
        self.row_factory = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def cursor(self, row_factory=None):
        self.row_factory = row_factory
        return FakePgCursor(self.recorder, self.rows, self.state, self.kwargs)


class FakePsycopg:
    def __init__(self, rows=None, state=None):
        self.rows = rows if rows is not None else []
        self.state = state
        self.calls = []
        self.recorder = []

    def connect(self, **kwargs):
        self.calls.append(kwargs)
        return FakePgConnection(self.recorder, self.rows, self.state, kwargs)


def install_fake_psycopg(monkeypatch, fake):
    monkeypatch.setattr(postgresql, 'psycopg', fake)
    monkeypatch.setattr(postgresql, 'dict_row', object())


def test_postgresql_query_passes_kwargs_and_params(monkeypatch):
    fake = FakePsycopg(rows=[{'ok': 1}])
    install_fake_psycopg(monkeypatch, fake)
    provider = make_provider()
    assert provider.query('SELECT %s AS ok', ('x',)) == [{'ok': 1}]
    assert fake.calls == [{
        'host': 'pg.example',
        'port': 5432,
        'dbname': 'metrics',
        'user': 'reader',
        'sslmode': 'require',
        'connect_timeout': 10,
        'application_name': 'RankingDBA',
        'password': 'secret',
        'autocommit': True,
    }]
    assert fake.recorder[0][0:2] == ('SELECT %s AS ok', ('x',))


@pytest.mark.parametrize(
    'error, exception, text',
    [
        (PgError('28P01', 'password authentication failed'), AuthenticationError, 'Autenticación'),
        (PgError('42501', 'permission denied for table fullprocesos'), PermissionDeniedError, 'Permisos'),
        (PgError('42P01', 'relation "public.pg_stat_statements" does not exist'), MissingDependencyError, 'pg_stat_statements'),
        (PgError('42883', 'function rankingdba.capturar_fullprocesos() does not exist'), QueryError, 'Scripts_SQL/PostgreSQL/04'),
    ],
)
def test_postgresql_translates_common_errors(monkeypatch, error, exception, text):
    install_fake_psycopg(monkeypatch, FakePsycopg(state=error))
    provider = make_provider()
    with pytest.raises(exception, match=text.replace('/', '\\/')):
        provider.query('SELECT 1')


def test_postgresql_missing_driver_message(monkeypatch):
    monkeypatch.setattr(postgresql, 'psycopg', None)
    monkeypatch.setattr(postgresql, 'dict_row', None)
    monkeypatch.setitem(sys.modules, 'psycopg', None)
    with pytest.raises(MissingDependencyError, match='psycopg'):
        PostgresProvider._load_driver()


def test_postgresql_ranking_and_detail_queries_are_parameterized():
    provider = make_provider()
    captured = []

    def fake_query(sql, params=()):
        captured.append((sql, params))
        return []

    provider.query = fake_query
    day = date(2026, 12, 16)
    provider.fetch_ranking(day, 'blocks_avg')
    provider.fetch_ranking(day, 'desconocida')
    provider.fetch_detail_day({'clave': 'huella-1'}, day, 'time_avg_ms')
    provider.fetch_history({'clave': 'huella-1'}, 'blocks_avg')
    provider.fetch_statement_history(
        {'clave': 'huella-1'},
        {'huella': 'huella-1', 'base_datos': 'metrics', 'usuario': 'reader', 'txt': 'SELECT 1'},
    )

    bounds = (datetime(2026, 12, 16), datetime(2026, 12, 17))
    ranking_sql, ranking_params = captured[0]
    assert ranking_params == bounds
    assert 'WHERE fecha_captura >= %s AND fecha_captura < %s' in ranking_sql
    assert 'ORDER BY blocks_avg DESC NULLS LAST, clave' in ranking_sql
    assert 'NULLIF(SUM(llamadas),0)' in ranking_sql
    assert 'GROUP BY huella' in ranking_sql

    fallback_sql, fallback_params = captured[1]
    assert fallback_params == bounds
    assert 'ORDER BY time_avg_ms DESC NULLS LAST, clave' in fallback_sql

    detail_sql, detail_params = captured[2]
    assert detail_params == (datetime(2026, 12, 16), datetime(2026, 12, 17), 'huella-1')
    assert 'GROUP BY huella, base_datos, usuario, sentencia' in detail_sql
    assert 'AS detail_key' in detail_sql
    assert 'ORDER BY time_avg_ms DESC NULLS LAST, origen' in detail_sql

    history_sql, history_params = captured[3]
    assert history_params == ('huella-1',)
    assert 'ROW_NUMBER() OVER' in history_sql
    assert 'FROM posiciones' in history_sql
    assert history_sql.index('WHERE huella = %s') > history_sql.index('FROM posiciones')
    assert 'ORDER BY blocks_avg DESC NULLS LAST, huella' in history_sql

    statement_sql, statement_params = captured[4]
    assert statement_params == ('huella-1', 'metrics', 'reader', 'SELECT 1')
    assert 'GROUP BY fecha_captura' in statement_sql
    assert 'fecha_captura::date' not in statement_sql
    assert 'IS NOT DISTINCT FROM %s' in statement_sql


def test_postgresql_list_dates_and_capture_info(monkeypatch):
    provider = make_provider()
    provider.query = lambda sql, params=(): [{'FechaCaptura': datetime(2026, 12, 16, 23, 30)}]
    assert provider.list_capture_dates() == [date(2026, 12, 16)]

    def info_query(sql, params=()):
        if 'reltuples' in sql:
            return [{'total': 1234}]
        return [{'filas': 50}]

    provider.query = info_query
    assert provider.fetch_capture_info(date(2026, 12, 16)) == (
        'Histórico: 1.234 aprox. | Filas día: 50 | Plan más antiguo: N/D'
    )

    def failing_query(sql, params=()):
        raise RuntimeError('sin permisos')

    provider.query = failing_query
    assert provider.fetch_capture_info(date(2026, 12, 16)) == (
        'Histórico: — | Filas día: — | Plan más antiguo: N/D'
    )


def test_postgresql_capture_requires_extension_and_reports_rows():
    provider = make_provider()
    provider.query = lambda sql, params=(): [{'disponible': False}]
    with pytest.raises(MissingDependencyError, match='pg_stat_statements'):
        provider.capture()

    def query(sql, params=()):
        if 'to_regclass' in sql:
            return [{'disponible': True}]
        return [{'filas': 7}]

    provider.query = query
    assert provider.capture() == 'Captura ejecutada: 7 filas'
