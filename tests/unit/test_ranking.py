import json
from datetime import date, datetime
from pathlib import Path

import pytest

import ranking
from rankingdba.providers import sqlserver
from rankingdba.providers.base import AuthenticationError, InvalidConfigError
from rankingdba.providers.sqlserver import SqlServerProvider

FIXTURES = Path(__file__).resolve().parents[1] / 'fixtures'


def load_fixture():
    return json.loads((FIXTURES / 'sqlserver_regression.json').read_text(encoding='utf-8'))


def make_provider():
    return SqlServerProvider(
        {
            'server': 'sql.example',
            'driver': 'ODBC Driver 18 for SQL Server',
            'user': 'reader',
            'trust': False,
        },
        'secret',
    )


def test_connection_string_windows_empty_user_uses_integrated_auth():
    connection = ranking.build_connection_string(
        ' localhost ',
        ' ODBC Driver 18 for SQL Server ',
        '',
        'ignored',
        True,
        windows=True,
    )
    assert connection == (
        'DRIVER={ODBC Driver 18 for SQL Server};SERVER={localhost};DATABASE=bd_binn;'
        'Encrypt=yes;TrustServerCertificate=yes;Trusted_Connection=yes'
    )


def test_connection_string_sql_auth_escapes_braces_and_uses_sql_auth_on_linux():
    connection = ranking.build_connection_string(
        'sql.example',
        'ODBC Driver 18 for SQL Server',
        'dom\\reader',
        'p}a',
        False,
        windows=False,
    )
    assert connection == (
        'DRIVER={ODBC Driver 18 for SQL Server};SERVER={sql.example};DATABASE=bd_binn;'
        'Encrypt=yes;TrustServerCertificate=no;UID={dom\\reader};PWD={p}}a}'
    )
    assert 'Trusted_Connection' not in connection


def test_connection_string_requires_sql_user_on_linux():
    with pytest.raises(ValueError, match='Indica usuario SQL Server'):
        ranking.build_connection_string('sql.example', 'Driver', '', 'pw', False, windows=False)


def test_connection_string_requires_server_and_driver():
    with pytest.raises(ValueError, match='Indica servidor y driver ODBC'):
        ranking.build_connection_string('', 'Driver', 'reader', 'pw', False, windows=True)


def test_sqlserver_normalize_settings_platform_auth(monkeypatch):
    monkeypatch.setattr(sqlserver, 'IS_WINDOWS', False)
    with pytest.raises(InvalidConfigError):
        SqlServerProvider.normalize_settings({'server': 'sql', 'driver': 'ODBC Driver 18 for SQL Server'})

    monkeypatch.setattr(sqlserver, 'IS_WINDOWS', True)
    settings = SqlServerProvider.normalize_settings({
        'server': ' sql ',
        'driver': ' ODBC Driver 18 for SQL Server ',
        'user': ' ',
        'trust': True,
    })
    assert settings == {
        'server': 'sql',
        'driver': 'ODBC Driver 18 for SQL Server',
        'user': '',
        'trust': True,
    }


def test_compare_statements_matches_sqlserver_fixture():
    fixture = load_fixture()
    result = ranking.compare_statements(
        fixture['current_statements'],
        fixture['previous_statements'],
    )

    assert [row['txt'] for row in result] == [
        'SELECT A',
        'SELECT B',
        'SELECT NUEVO',
        'SELECT SIN IO',
        None,
    ]
    by_text = {row['txt']: row for row in result}

    assert by_text['SELECT A']['pos'] == 1
    assert by_text['SELECT A']['prev_pos'] == 1
    assert by_text['SELECT A']['delta'] == 0
    assert by_text['SELECT A']['prev_io_avg'] == 80
    assert by_text['SELECT A']['improvement'] == -25.0

    assert by_text['SELECT B']['prev_pos'] == 2
    assert by_text['SELECT B']['improvement'] == 25.0

    assert by_text['SELECT NUEVO']['prev_pos'] is None
    assert by_text['SELECT NUEVO']['delta'] is None
    assert by_text['SELECT NUEVO']['prev_io_avg'] is None
    assert by_text['SELECT NUEVO']['improvement'] is None

    assert by_text['SELECT SIN IO']['prev_io_avg'] == 0
    assert by_text['SELECT SIN IO']['improvement'] is None
    assert by_text[None]['prev_pos'] == 5
    assert 'SELECT RETIRADO' not in by_text


def test_compare_statements_handles_missing_current_io_average():
    result = ranking.compare_statements(
        [{'txt': 'SELECT X', 'io_avg': None}],
        [{'txt': 'SELECT X', 'io_avg': 100}],
    )
    assert result[0]['improvement'] is None


def test_compare_statements_supports_generic_metric_and_key():
    result = ranking.compare_statements(
        [{'detail_key': 'a', 'time_avg_ms': 50}],
        [{'detail_key': 'a', 'time_avg_ms': 100}],
        metric_key='time_avg_ms',
        previous_key='prev_metric',
        key_field='detail_key',
    )
    assert result[0]['prev_metric'] == 100
    assert result[0]['improvement'] == 50.0


def test_daily_rows_adds_position_and_universe_without_mutating_input():
    fixture = load_fixture()
    raw_rows = [dict(row) for row in fixture['current_day']]
    day = date(2026, 12, 16)

    result = ranking.daily_rows(raw_rows, day)

    assert [row['pos'] for row in result] == [1, 2, 3]
    assert all(row['FechaCaptura'] == day for row in result)
    assert all(row['universo'] == 3 for row in result)
    assert result[0]['nombre'] == 'dbo.SP_ALTO'
    assert result[0]['clave'] == 'dbo.SP_ALTO'
    assert result[2]['nombre'] is None
    assert 'pos' not in raw_rows[0]


class FakeProviderForFetch:
    def __init__(self, rows):
        self.rows = rows
        self.calls = []

    def fetch_ranking(self, day, metric_key, source_key=None):
        self.calls.append((day, metric_key, source_key))
        return [dict(row) for row in self.rows]


def test_fetch_day_uses_half_open_midnight_range():
    fixture = load_fixture()
    provider = FakeProviderForFetch(fixture['current_day'])
    app = object.__new__(ranking.App)
    app.provider = provider
    app.rank_metric = 'io_avg'
    app.rank_source = 'default'
    result = app.fetch_day(date(2026, 12, 16))

    assert provider.calls == [(date(2026, 12, 16), 'io_avg', 'default')]
    provider_rows = provider.rows
    assert result[0]['pos'] == 1
    assert result[0]['universo'] == 3
    assert provider_rows == fixture['current_day']


def test_fetch_comparison_uses_previous_available_date_and_rank_delta():
    app = object.__new__(ranking.App)
    app.dates = [date(2026, 12, 14), date(2026, 12, 15), date(2026, 12, 17)]
    rows_by_day = {
        date(2026, 12, 15): [
            {'nombre': 'dbo.SP_B', 'pos': 1},
            {'nombre': 'dbo.SP_A', 'pos': 2},
        ],
        date(2026, 12, 17): [
            {'nombre': 'dbo.SP_A', 'pos': 1},
            {'nombre': 'dbo.SP_B', 'pos': 2},
            {'nombre': 'dbo.SP_NUEVO', 'pos': 3},
        ],
    }
    calls = []

    def fake_fetch_day(day):
        calls.append(day)
        return [dict(row) for row in rows_by_day[day]]

    app.fetch_day = fake_fetch_day
    result = app.fetch_comparison(date(2026, 12, 17))

    assert calls == [date(2026, 12, 17), date(2026, 12, 15)]
    by_name = {row['nombre']: row for row in result}
    assert by_name['dbo.SP_A']['prev_day'] == date(2026, 12, 15)
    assert by_name['dbo.SP_A']['prev_pos'] == 2
    assert by_name['dbo.SP_A']['delta'] == -1
    assert by_name['dbo.SP_B']['delta'] == 1
    assert by_name['dbo.SP_NUEVO']['prev_day'] == date(2026, 12, 15)
    assert by_name['dbo.SP_NUEVO']['prev_pos'] is None
    assert by_name['dbo.SP_NUEVO']['delta'] is None


def test_fetch_comparison_without_previous_capture():
    app = object.__new__(ranking.App)
    app.dates = [date(2026, 12, 14)]
    calls = []

    def fake_fetch_day(day):
        calls.append(day)
        return [{'nombre': 'dbo.SP_A', 'pos': 1}]

    app.fetch_day = fake_fetch_day
    result = app.fetch_comparison(date(2026, 12, 14))

    assert calls == [date(2026, 12, 14)]
    assert result[0]['prev_day'] is None
    assert result[0]['prev_pos'] is None
    assert result[0]['delta'] is None


def test_daily_sql_sums_same_day_captures_and_orders_by_io_average():
    sql = ranking.DAILY_SQL
    assert 'WHERE FechaCaptura >= ? AND FechaCaptura < ?' in sql
    assert 'SUM(CONVERT(decimal(38,0),execution_count))' in sql
    assert 'NULLIF(SUM(CONVERT(decimal(38,0),execution_count)),0)' in sql
    assert 'GROUP BY NombreSP' in sql
    assert 'GROUP BY CONVERT(date,FechaCaptura)' not in sql
    assert 'ORDER BY io_avg DESC, nombre' in sql


def test_detail_sql_handles_null_procedure_and_orders_by_io_average():
    sql = ranking.DETAIL_SQL
    assert 'AND (NombreSP = ? OR (NombreSP IS NULL AND ? IS NULL))' in sql
    assert 'GROUP BY TextoSQL' in sql
    assert 'ORDER BY io_avg DESC, TextoSQL' in sql


def test_statement_history_sql_uses_exact_capture_and_nvarchar_max():
    sql = ranking.STATEMENT_HISTORY_SQL
    captures = load_fixture()['statement_history_exact_capture']
    assert len({row['FechaCaptura'] for row in captures}) == 2
    assert len({row['FechaCaptura'][:10] for row in captures}) == 1
    assert 'CONVERT(nvarchar(max), TextoSQL) = CONVERT(nvarchar(max), ?)' in sql
    assert 'CONVERT(nvarchar(max), ?) IS NULL' in sql
    assert 'GROUP BY FechaCaptura' in sql
    assert 'CONVERT(date,FechaCaptura)' not in sql
    assert 'ORDER BY FechaCaptura DESC' in sql


def test_history_sql_ranks_all_procedures_before_filtering():
    sql = ranking.HISTORY_SQL
    assert 'GROUP BY CONVERT(date,FechaCaptura), NombreSP' in sql
    assert 'ROW_NUMBER() OVER (PARTITION BY FechaCaptura ORDER BY io_avg DESC, NombreSP) AS pos' in sql
    assert 'COUNT_BIG(*) OVER (PARTITION BY FechaCaptura) AS universo' in sql
    assert sql.index('WHERE (NombreSP = ? OR (NombreSP IS NULL AND ? IS NULL))') > sql.index('FROM posiciones')


def test_sqlserver_provider_capabilities_preserve_current_labels_and_columns():
    provider = make_provider()
    assert provider.id == 'sqlserver'
    assert provider.name == 'SQL Server'
    assert provider.object_label == 'Procedimiento'
    assert provider.search_label == 'Buscar SP:'
    assert provider.detail_title == 'Ranking interno por sentencia SQL'
    assert provider.history_button_label == 'Historial del SP'
    assert provider.missing_text == '—'
    assert [m.key for m in provider.metrics()] == ['io_avg']
    assert provider.default_metric() == 'io_avg'
    assert [c.key for c in provider.ranking_columns()] == ['execs', 'io', 'io_avg', 'cpu', 'cpu_avg']
    assert [c.key for c in provider.detail_columns('io_avg')] == [
        'txt', 'execs', 'io', 'cpu', 'io_avg', 'cpu_avg', 'prev_io_avg', 'improvement',
    ]
    assert [s.key for s in provider.history_series('io_avg')] == ['io_avg', 'cpu_avg', 'pos']
    assert provider.ranking_note('io_avg') == (
        'Ranking por IO/ejec.: #1 = mayor consumo. Huecos = SP sin datos; no equivalen a cero.'
    )
    assert provider.ranking_csv_fields() == (
        'FechaCaptura', 'pos', 'prev_day', 'prev_pos', 'delta', 'universo',
        'nombre', 'io', 'cpu', 'execs', 'io_avg', 'cpu_avg',
    )
    assert provider.detail_csv_fields('io_avg') == (
        'NombreSP', 'FechaCaptura', 'prev_day', 'pos', 'prev_pos', 'delta', 'txt',
        'execs', 'io', 'cpu', 'io_avg', 'cpu_avg', 'prev_io_avg', 'improvement',
    )


def test_sqlserver_provider_binds_queries_like_baseline():
    provider = make_provider()
    captured = []

    def fake_query(sql, params=()):
        captured.append((sql, params))
        return []

    provider.query = fake_query
    provider.fetch_ranking(date(2026, 12, 16), 'io_avg')
    provider.fetch_detail_day({'nombre': 'dbo.SP'}, date(2026, 12, 16), 'io_avg')
    provider.fetch_history({'nombre': 'dbo.SP'}, 'io_avg')
    provider.fetch_statement_history({'nombre': 'dbo.SP'}, {'txt': 'SELECT texto largo'})

    assert captured[0] == (
        ranking.DAILY_SQL,
        (datetime(2026, 12, 16), datetime(2026, 12, 17)),
    )
    assert captured[1] == (
        ranking.DETAIL_SQL,
        (datetime(2026, 12, 16), datetime(2026, 12, 17), 'dbo.SP', 'dbo.SP'),
    )
    assert captured[2] == (ranking.HISTORY_SQL, ('dbo.SP', 'dbo.SP'))
    assert captured[3] == (
        ranking.STATEMENT_HISTORY_SQL,
        ('SELECT texto largo', 'SELECT texto largo', 'dbo.SP', 'dbo.SP'),
    )


class FakeCursor:
    def __init__(self, recorder, rows, state=None):
        self.recorder = recorder
        self.rows = rows
        self.state = state
        self.description = None
        self._result = []

    def execute(self, sql, *params):
        self.recorder.append((sql, params))
        if self.state:
            raise self.state
        if sql.startswith('SET '):
            self.description = None
            self._result = []
        else:
            self.description = [('ok',)]
            self._result = self.rows

    def fetchall(self):
        return self._result


class FakeConnection:
    def __init__(self, recorder, rows, state=None):
        self.recorder = recorder
        self.rows = rows
        self.state = state
        self.timeout = 0

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def cursor(self):
        return FakeCursor(self.recorder, self.rows, self.state)


class FakePyodbc:
    def __init__(self, rows=None, state=None):
        self.rows = rows if rows is not None else []
        self.state = state
        self.calls = []
        self.recorder = []

    def connect(self, connstr, timeout, autocommit):
        self.calls.append((connstr, timeout, autocommit))
        return FakeConnection(self.recorder, self.rows, self.state)


def test_sqlserver_query_executes_guard_and_returns_dicts(monkeypatch):
    fake = FakePyodbc(rows=[(1,)])
    monkeypatch.setattr(sqlserver, 'pyodbc', fake)
    monkeypatch.setattr(sqlserver, 'IS_WINDOWS', False)
    provider = make_provider()
    result = provider.query('SELECT ? AS ok', ('x',))

    assert result == [{'ok': 1}]
    assert fake.calls[0][0].endswith('UID={reader};PWD={secret}')
    assert fake.calls[0][1:] == (10, True)
    assert fake.recorder[0] == ('SET DEADLOCK_PRIORITY LOW; SET LOCK_TIMEOUT 10000;', ())
    assert fake.recorder[1] == ('SELECT ? AS ok', ('x',))


def test_sqlserver_query_translates_auth_errors(monkeypatch):
    error = Exception('28000', '[28000] Login failed for user')
    fake = FakePyodbc(state=error)
    monkeypatch.setattr(sqlserver, 'pyodbc', fake)
    provider = make_provider()
    with pytest.raises(AuthenticationError):
        provider.query('SELECT 1')


def test_sqlserver_missing_dependency_message(monkeypatch):
    monkeypatch.setattr(sqlserver, 'pyodbc', None)
    monkeypatch.setitem(__import__('sys').modules, 'pyodbc', None)
    with pytest.raises(Exception) as excinfo:
        SqlServerProvider._load_driver()
    assert 'pyodbc' in str(excinfo.value)
