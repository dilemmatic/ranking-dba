import ssl
import sys
from datetime import date, datetime
from types import SimpleNamespace

import pytest

from rankingdba.providers import mysql_common
from rankingdba.providers.base import (
    AuthenticationError,
    InvalidConfigError,
    MissingDependencyError,
    PermissionDeniedError,
    ProviderError,
    QueryError,
)
from rankingdba.providers.mariadb import MariaDBProvider
from rankingdba.providers.mysql import MySQLProvider
from rankingdba.providers.mysql_common import (
    COMPAT_TABLE_SQL,
    DIGEST_REQUIRED_COLUMNS,
    PROGRAM_REQUIRED_COLUMNS,
    build_connect_kwargs,
)

ALL_DIGEST_COLUMNS = set(DIGEST_REQUIRED_COLUMNS) | {'SUM_CPU_TIME'}
ALL_PROGRAM_COLUMNS = set(PROGRAM_REQUIRED_COLUMNS) | {'SUM_ROWS_EXAMINED'}


def make_provider(cls=MySQLProvider, **overrides):
    settings = {
        'host': 'db.example',
        'port': 3306,
        'database': 'rankingdba',
        'user': 'reader',
        'ssl_mode': 'disabled',
        'ssl_ca': '',
    }
    settings.update(overrides)
    return cls(settings, 'secret')


def test_mysql_and_mariadb_are_separate_registered_providers():
    assert MySQLProvider.id == 'mysql'
    assert MySQLProvider.name == 'MySQL'
    assert MariaDBProvider.id == 'mariadb'
    assert MariaDBProvider.name == 'MariaDB'
    assert MySQLProvider.extra == 'mysql'
    assert MariaDBProvider.extra == 'mysql'
    assert MySQLProvider.dependency == 'pymysql'
    assert MySQLProvider.default_port == 3306
    assert MariaDBProvider.default_port == 3306
    assert make_provider(MariaDBProvider).display_target() == 'db.example:3306/rankingdba'


@pytest.mark.parametrize('cls', [MySQLProvider, MariaDBProvider])
def test_normalize_settings_validation(cls):
    settings = cls.normalize_settings({
        'host': ' db.example ',
        'port': '3307',
        'database': ' rankingdba ',
        'user': ' reader ',
        'ssl_mode': 'VERIFY_CA',
        'ssl_ca': ' /etc/ssl/ca.pem ',
    })
    assert settings == {
        'host': 'db.example',
        'port': 3307,
        'database': 'rankingdba',
        'user': 'reader',
        'ssl_mode': 'verify_ca',
        'ssl_ca': '/etc/ssl/ca.pem',
    }
    with pytest.raises(InvalidConfigError, match='host'):
        cls.normalize_settings({'database': 'db', 'user': 'u'})
    with pytest.raises(InvalidConfigError, match='base de datos'):
        cls.normalize_settings({'host': 'h', 'user': 'u'})
    with pytest.raises(InvalidConfigError, match='usuario'):
        cls.normalize_settings({'host': 'h', 'database': 'db'})
    with pytest.raises(InvalidConfigError, match='Puerto'):
        cls.normalize_settings({'host': 'h', 'database': 'db', 'user': 'u', 'port': 'abc'})
    with pytest.raises(InvalidConfigError, match='Puerto'):
        cls.normalize_settings({'host': 'h', 'database': 'db', 'user': 'u', 'port': 70000})
    with pytest.raises(InvalidConfigError, match='TLS'):
        cls.normalize_settings({'host': 'h', 'database': 'db', 'user': 'u', 'ssl_mode': 'bad'})
    with pytest.raises(InvalidConfigError, match='CA'):
        cls.normalize_settings({'host': 'h', 'database': 'db', 'user': 'u', 'ssl_mode': 'verify_identity'})


def test_sanitize_settings_falls_back_on_bad_types():
    assert MySQLProvider.sanitize_settings({
        'host': 123,
        'port': '3306',
        'database': None,
        'user': False,
        'ssl_mode': 'bad',
        'ssl_ca': 99,
    }) == MySQLProvider.default_settings()


def test_connection_fields_include_tls_choices():
    fields = {field.key: field for field in MySQLProvider.connection_fields()}
    assert list(fields) == ['host', 'port', 'database', 'user', 'password', 'ssl_mode', 'ssl_ca']
    assert fields['password'].secret is True
    assert fields['ssl_mode'].kind == 'choice'
    assert fields['ssl_mode'].choices == ('disabled', 'preferred', 'required', 'verify_ca', 'verify_identity')


def test_build_connect_kwargs_tls_modes(monkeypatch):
    settings = dict(
        host='db.example', port=3306, database='rankingdba',
        user='reader', ssl_mode='disabled', ssl_ca='',
    )
    kwargs = build_connect_kwargs(settings, 'secret')
    assert kwargs == {
        'host': 'db.example',
        'port': 3306,
        'database': 'rankingdba',
        'user': 'reader',
        'connect_timeout': 10,
        'read_timeout': 180,
        'write_timeout': 180,
        'password': 'secret',
    }
    assert 'ssl' not in kwargs
    assert 'password' not in build_connect_kwargs(settings, '')

    for mode in ('preferred', 'required'):
        kwargs = build_connect_kwargs(dict(settings, ssl_mode=mode), '')
        assert isinstance(kwargs['ssl'], ssl.SSLContext)
        assert kwargs['ssl'].verify_mode == ssl.CERT_NONE
        assert kwargs['ssl'].check_hostname is False

    calls = []
    fake_context = SimpleNamespace(verify_mode=None, check_hostname=None)

    def fake_create_default_context(cafile=None):
        calls.append(cafile)
        return fake_context

    monkeypatch.setattr(mysql_common.ssl, 'create_default_context', fake_create_default_context)
    kwargs = build_connect_kwargs(dict(settings, ssl_mode='verify_ca', ssl_ca='/ca.pem'), '')
    assert calls == ['/ca.pem']
    assert kwargs['ssl'] is fake_context
    assert fake_context.verify_mode == ssl.CERT_REQUIRED
    assert fake_context.check_hostname is False

    fake_context.check_hostname = None
    build_connect_kwargs(dict(settings, ssl_mode='verify_identity', ssl_ca='/ca.pem'), '')
    assert fake_context.check_hostname is True


def test_capabilities_without_cpu_or_program_table():
    provider = make_provider()
    assert provider.missing_text == 'N/D'
    assert provider.supports_capture is True
    assert [m.key for m in provider.metrics()] == ['time_avg_ms', 'rows_examined_avg']
    assert provider.default_metric() == 'time_avg_ms'
    assert [c.key for c in provider.ranking_columns()] == [
        'execs', 'time_total_ms', 'time_avg_ms', 'rows_examined', 'rows_examined_avg',
    ]
    detail_keys = [c.key for c in provider.detail_columns('time_avg_ms')]
    assert 'cpu_avg_ms' not in detail_keys
    assert detail_keys[-2:] == ['prev_metric', 'improvement']
    assert [c.key for c in provider.statement_history_columns()] == [
        'FechaCaptura', 'ejecuciones', 'TotalTiempoMs', 'PromedioTiempoMs',
        'TotalFilasExaminadas', 'PromedioFilasExaminadas',
    ]
    assert [s.key for s in provider.history_series('time_avg_ms')] == [
        'time_avg_ms', 'rows_examined_avg', 'pos',
    ]
    assert 'CPU' not in ' '.join(s.title for s in provider.history_series('time_avg_ms'))
    assert [s.key for s in provider.ranking_sources()] == ['digest']
    assert provider.object_label_for_source('digest') == 'Sentencia SQL'
    assert provider.search_label_for_source('digest') == 'Buscar sentencia:'
    assert provider.ranking_note('time_avg_ms').startswith('Ranking por Tiempo/ejec. (ms)')
    assert 'Huecos = sentencia' in provider.ranking_note('time_avg_ms')
    assert 'cpu' not in provider.ranking_csv_fields()
    assert ['cpu' in field for field in provider.detail_csv_fields('time_avg_ms')] == [False] * len(provider.detail_csv_fields('time_avg_ms'))
    assert provider.detail_compare_key('rows_examined_avg') == 'rows_examined_avg'
    assert provider.detail_compare_key('cpu_avg_ms') == 'time_avg_ms'


def test_capabilities_with_detected_cpu_and_program_table():
    provider = make_provider()
    provider.server_info.update({
        'has_cpu': True,
        'program_table_exists': True,
    })
    assert [m.key for m in provider.metrics()] == ['time_avg_ms', 'rows_examined_avg', 'cpu_avg_ms']
    assert [c.key for c in provider.ranking_columns()][-2:] == ['cpu_total_ms', 'cpu_avg_ms']
    assert [c.key for c in provider.detail_columns('cpu_avg_ms')][-4:] == [
        'cpu_total_ms', 'cpu_avg_ms', 'prev_metric', 'improvement',
    ]
    assert [s.key for s in provider.history_series('rows_examined_avg')] == [
        'time_avg_ms', 'rows_examined_avg', 'cpu_avg_ms', 'pos',
    ]
    assert 'Filas examinadas/ejec.' in provider.history_series('rows_examined_avg')[3].title
    assert 'cpu_avg_ms' in provider.ranking_csv_fields()
    assert 'cpu_avg_ms' in provider.detail_csv_fields('time_avg_ms')
    assert 'TotalCPUms' in provider.statement_history_csv_fields()
    assert [s.key for s in provider.ranking_sources()] == ['digest', 'programa']
    assert provider.object_label_for_source('programa') == 'Programa almacenado'
    assert provider.search_label_for_source('programa') == 'Buscar programa:'
    assert 'Huecos = programa' in provider.ranking_note('time_avg_ms', 'programa')
    assert provider.detail_compare_key('cpu_avg_ms') == 'cpu_avg_ms'


def make_environment_query(
    version='8.0.46',
    ps_enabled='1',
    digest_columns=None,
    program_columns=None,
    consumers=None,
    program_rows_exist=0,
):
    digest_columns = ALL_DIGEST_COLUMNS if digest_columns is None else digest_columns
    program_columns = ALL_PROGRAM_COLUMNS if program_columns is None else program_columns
    consumers = {'statements_digest': 'YES', 'events_statements_cpu': 'NO'} if consumers is None else consumers

    def query(sql, params=()):
        if 'VERSION() AS version' in sql:
            return [{'version': version, 'ps_enabled': ps_enabled}]
        if 'information_schema.COLUMNS' in sql and 'performance_schema' in sql and 'setup_consumers' not in sql:
            return [
                {'table_name': 'events_statements_summary_by_digest', 'column_name': col}
                for col in digest_columns
            ] + [
                {'table_name': 'events_statements_summary_by_program', 'column_name': col}
                for col in program_columns
            ]
        if 'setup_consumers' in sql:
            return [{'name': key, 'enabled': value} for key, value in consumers.items()]
        if 'EXISTS(SELECT 1 FROM rankingdba.fullprocesos' in sql:
            return [{'hay': program_rows_exist}]
        raise AssertionError(f'SQL inesperada: {sql}')

    return query


def test_inspect_environment_mysql_without_cpu_consumer():
    provider = make_provider()
    provider.query = make_environment_query(version='8.0.46', consumers={'statements_digest': 'YES', 'events_statements_cpu': 'NO'})
    info = provider.inspect_environment()
    assert info['version'] == '8.0.46'
    assert info['flavor'] == 'MySQL'
    assert info['performance_schema_enabled'] is True
    assert info['can_capture_digest'] is True
    assert info['can_capture_program'] is True
    assert info['program_table_exists'] is True
    assert info['has_cpu'] is False
    assert info['cpu_consumer_enabled'] is False


def test_inspect_environment_mysql_with_cpu_consumer():
    provider = make_provider()
    provider.query = make_environment_query(
        version='8.0.46',
        digest_columns=ALL_DIGEST_COLUMNS,
        consumers={'statements_digest': 'YES', 'events_statements_cpu': 'YES'},
    )
    info = provider.inspect_environment()
    assert info['has_cpu'] is True
    assert info['cpu_consumer_enabled'] is True
    assert [m.key for m in provider.metrics()] == ['time_avg_ms', 'rows_examined_avg', 'cpu_avg_ms']


def test_inspect_environment_mariadb_without_cpu_column():
    provider = make_provider(MariaDBProvider)
    provider.query = make_environment_query(
        version='10.11.20-MariaDB-ubu2204',
        digest_columns=DIGEST_REQUIRED_COLUMNS,
        consumers={'statements_digest': 'YES', 'events_statements_cpu': 'YES'},
    )
    info = provider.inspect_environment()
    assert info['flavor'] == 'MariaDB'
    assert info['has_cpu'] is False
    assert [m.key for m in provider.metrics()] == ['time_avg_ms', 'rows_examined_avg']


def test_inspect_environment_degrades_without_program_table_or_required_columns():
    provider = make_provider()
    missing_rows_column = set(DIGEST_REQUIRED_COLUMNS) - {'SUM_ROWS_EXAMINED'}
    provider.query = make_environment_query(
        digest_columns=missing_rows_column,
        program_columns=set(),
        program_rows_exist=0,
    )
    info = provider.inspect_environment()
    assert info['digest_table_exists'] is True
    assert info['can_capture_digest'] is False
    assert info['program_table_exists'] is False
    assert [s.key for s in provider.ranking_sources()] == ['digest']


def test_inspect_environment_detects_program_rows_for_readonly_user_fallback():
    provider = make_provider()
    provider.query = make_environment_query(
        digest_columns=set(),
        program_columns=set(),
        program_rows_exist=1,
    )
    info = provider.inspect_environment()
    assert info['program_table_exists'] is True
    assert [s.key for s in provider.ranking_sources()] == ['digest', 'programa']


def test_inspect_environment_disabled_performance_schema():
    provider = make_provider()
    provider.query = make_environment_query(ps_enabled='0', consumers={})
    info = provider.inspect_environment()
    assert info['performance_schema_enabled'] is False
    assert info['can_capture_digest'] is False


def test_inspect_environment_permission_error_is_graceful():
    provider = make_provider()
    provider.query = lambda sql, params=(): (_ for _ in ()).throw(
        PermissionDeniedError('Permisos insuficientes: SELECT command denied')
    )
    info = provider.inspect_environment()
    assert info['can_capture_digest'] is False
    assert 'Permisos insuficientes' in info['inspect_error']


@pytest.mark.parametrize(
    'info, exception, text',
    [
        ({'can_capture_digest': False, 'performance_schema_enabled': False}, ProviderError, 'performance_schema'),
        ({'can_capture_digest': False, 'performance_schema_enabled': True, 'digest_table_exists': False}, ProviderError, 'events_statements_summary_by_digest'),
        ({'can_capture_digest': False, 'performance_schema_enabled': True, 'digest_table_exists': True, 'digest_columns': DIGEST_REQUIRED_COLUMNS, 'digest_consumer_enabled': False}, ProviderError, 'statements_digest'),
        ({'can_capture_digest': False, 'performance_schema_enabled': True, 'digest_table_exists': True, 'digest_columns': DIGEST_REQUIRED_COLUMNS, 'inspect_error': 'Permisos insuficientes: denegado'}, PermissionDeniedError, 'Permisos insuficientes'),
    ],
)
def test_capture_preflight_messages(monkeypatch, info, exception, text):
    provider = make_provider()
    monkeypatch.setattr(provider, 'inspect_environment', lambda: info)
    with pytest.raises(exception, match=text.replace('_', '_')):
        provider.capture()


def test_capture_calls_procedure_and_returns_count(monkeypatch):
    provider = make_provider()
    monkeypatch.setattr(provider, 'inspect_environment', lambda: {
        'can_capture_digest': True,
    })
    captured = []

    def fake_query(sql, params=()):
        captured.append((sql, params))
        return [{'filas': 12}]

    provider.query = fake_query
    assert provider.capture() == 'Captura ejecutada: 12 filas'
    assert captured == [('CALL rankingdba.capturar_fullprocesos()', ())]


class MysqlDriverError(Exception):
    def __init__(self, errno, message):
        super().__init__(errno, message)
        self.errno = errno


class FakeCursor:
    def __init__(self, recorder, result_sets, state):
        self.recorder = recorder
        self.result_sets = result_sets
        self.state = state
        self.description = None
        self._rows = []
        self._index = -1

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False

    def _advance(self):
        self._index += 1
        if self._index >= len(self.result_sets):
            self.description = None
            self._rows = []
            return False
        rows = self.result_sets[self._index]
        if rows is None:
            self.description = None
            self._rows = []
        else:
            self.description = [('col',)]
            self._rows = rows
        return True

    def execute(self, sql, params):
        self.recorder.append((sql, params))
        if self.state:
            raise self.state
        self._index = -1
        self._advance()

    def fetchall(self):
        return self._rows

    def nextset(self):
        return self._advance()

    def close(self):
        pass


class FakeConnection:
    def __init__(self, recorder, result_sets, state):
        self.recorder = recorder
        self.result_sets = result_sets
        self.state = state
        self.closed = False

    def cursor(self, cursor_class):
        self.cursor_class = cursor_class
        return FakeCursor(self.recorder, self.result_sets, self.state)

    def close(self):
        self.closed = True


class FakePyMySQL:
    def __init__(self, result_sets=None, state=None):
        self.result_sets = result_sets if result_sets is not None else [[{'ok': 1}]]
        self.state = state
        self.calls = []
        self.recorder = []
        self.cursors = SimpleNamespace(DictCursor=object())

    def connect(self, **kwargs):
        self.calls.append(kwargs)
        return FakeConnection(self.recorder, self.result_sets, self.state)


def install_fake_pymysql(monkeypatch, fake):
    monkeypatch.setattr(mysql_common, 'pymysql', fake)


def test_query_passes_connection_kwargs_and_params(monkeypatch):
    fake = FakePyMySQL(result_sets=[[{'ok': 1}]])
    install_fake_pymysql(monkeypatch, fake)
    provider = make_provider()
    assert provider.query('SELECT %s AS ok', ('x',)) == [{'ok': 1}]
    assert fake.calls == [{
        'host': 'db.example',
        'port': 3306,
        'database': 'rankingdba',
        'user': 'reader',
        'connect_timeout': 10,
        'read_timeout': 180,
        'write_timeout': 180,
        'password': 'secret',
        'autocommit': True,
    }]
    assert fake.recorder == [('SELECT %s AS ok', ('x',))]


def test_query_consumes_multiple_result_sets_from_call(monkeypatch):
    fake = FakePyMySQL(result_sets=[None, [{'filas': 7}]])
    install_fake_pymysql(monkeypatch, fake)
    provider = make_provider()
    assert provider.query('CALL rankingdba.capturar_fullprocesos()') == [{'filas': 7}]


@pytest.mark.parametrize(
    'error, exception, text',
    [
        (MysqlDriverError(1045, "Access denied for user 'u'@'%' (using password: YES)"), AuthenticationError, 'Autenticación'),
        (MysqlDriverError(1044, "Access denied for user 'u'@'%' to database 'rankingdba'"), PermissionDeniedError, 'Permisos'),
        (MysqlDriverError(1142, "SELECT command denied to user 'u'@'%'"), PermissionDeniedError, 'Permisos'),
        (MysqlDriverError(1049, "Unknown database 'rankingdba'"), InvalidConfigError, 'Base de datos'),
        (MysqlDriverError(1305, 'PROCEDURE rankingdba.capturar_fullprocesos does not exist'), QueryError, 'Scripts_SQL'),
        (MysqlDriverError(1146, "Table 'rankingdba.fullprocesos' doesn't exist"), QueryError, 'Scripts_SQL'),
        (MysqlDriverError(1146, "Table 'performance_schema.events_statements_summary_by_digest' doesn't exist"), MissingDependencyError, 'performance_schema'),
        (MysqlDriverError(2026, 'SSL connection error: certificate verify failed'), ProviderError, 'TLS/SSL'),
    ],
)
def test_translates_common_errors(monkeypatch, error, exception, text):
    install_fake_pymysql(monkeypatch, FakePyMySQL(state=error))
    provider = make_provider()
    with pytest.raises(exception, match=text):
        provider.query('SELECT 1')


def test_missing_driver_message(monkeypatch):
    monkeypatch.setattr(mysql_common, 'pymysql', None)
    monkeypatch.setitem(sys.modules, 'pymysql', None)
    with pytest.raises(MissingDependencyError, match='PyMySQL'):
        MySQLProvider._load_driver()


def test_preferred_tls_falls_back_when_server_lacks_ssl(monkeypatch):
    class FallbackDriver:
        cursors = SimpleNamespace(DictCursor=object())

        def __init__(self):
            self.calls = []

        def connect(self, **kwargs):
            self.calls.append(kwargs)
            if 'ssl' in kwargs:
                raise MysqlDriverError(2026, 'SSL connection error: SSL is not supported')
            return FakeConnection([], [[{'ok': 1}]], None)

    fake = FallbackDriver()
    install_fake_pymysql(monkeypatch, fake)
    provider = make_provider(ssl_mode='preferred')
    assert provider.query('SELECT 1 AS ok') == [{'ok': 1}]
    assert len(fake.calls) == 2
    assert 'ssl' in fake.calls[0]
    assert 'ssl' not in fake.calls[1]


def test_ranking_detail_history_and_statement_sql_are_parameterized():
    provider = make_provider()
    provider.server_info.update({'has_cpu': True})
    captured = []

    def fake_query(sql, params=()):
        captured.append((sql, params))
        return []

    provider.query = fake_query
    day = date(2026, 12, 16)
    bounds = (datetime(2026, 12, 16), datetime(2026, 12, 17))
    provider.fetch_ranking(day, 'time_avg_ms', 'digest')
    provider.fetch_ranking(day, 'rows_examined_avg', 'programa')
    provider.fetch_ranking(day, 'cpu_avg_ms', 'digest')
    provider.fetch_ranking(day, 'desconocida', 'digest')
    provider.fetch_detail_day({'clave': 'h1', 'fuente': 'digest'}, day, 'time_avg_ms')
    provider.fetch_detail_day({'clave': 'h2', 'fuente': 'programa'}, day, 'rows_examined_avg')
    provider.fetch_history({'clave': 'h1', 'fuente': 'digest'}, 'rows_examined_avg')
    provider.fetch_history({'clave': 'h2', 'fuente': 'programa'}, 'cpu_avg_ms')
    provider.fetch_statement_history(
        {'clave': 'h1', 'fuente': 'digest'},
        {'huella': 'h1', 'base_datos': 'metrics', 'txt': 'SELECT 1'},
    )
    provider.fetch_statement_history({'clave': 'h2', 'fuente': 'programa'}, {'txt': 'PROCEDURE: metrics.demo_sp'})

    digest_sql, digest_params = captured[0]
    assert digest_params == bounds
    assert "fuente = 'digest'" in digest_sql
    assert 'ORDER BY time_avg_ms DESC, clave' in digest_sql
    assert 'fecha_captura >= %s AND fecha_captura < %s' in digest_sql
    assert 'NULLIF(SUM(llamadas), 0)' in digest_sql

    program_sql, program_params = captured[1]
    assert program_params == bounds
    assert "fuente = 'programa'" in program_sql
    assert 'ORDER BY rows_examined_avg DESC, clave' in program_sql

    cpu_sql, _ = captured[2]
    assert 'ORDER BY cpu_avg_ms DESC, clave' in cpu_sql
    fallback_sql, _ = captured[3]
    assert 'ORDER BY time_avg_ms DESC, clave' in fallback_sql

    detail_sql, detail_params = captured[4]
    assert detail_params == (datetime(2026, 12, 16), datetime(2026, 12, 17), 'h1')
    assert 'GROUP BY huella, base_datos, digest_text' in detail_sql
    assert 'AS detail_key' in detail_sql
    assert 'ORDER BY time_avg_ms DESC, origen' in detail_sql
    program_detail_sql, program_detail_params = captured[5]
    assert program_detail_params == (datetime(2026, 12, 16), datetime(2026, 12, 17), 'h2')
    assert 'GROUP BY huella, base_datos, objeto_tipo, objeto_nombre' in program_detail_sql
    assert 'ORDER BY rows_examined_avg DESC, origen' in program_detail_sql

    history_sql, history_params = captured[6]
    assert history_params == ('digest', 'h1')
    assert 'WHERE fuente = %s' in history_sql
    assert 'ROW_NUMBER() OVER' in history_sql
    assert 'FROM posiciones' in history_sql
    assert history_sql.index('WHERE huella = %s') > history_sql.index('FROM posiciones')
    assert 'ORDER BY rows_examined_avg DESC, huella' in history_sql
    program_history_sql, program_history_params = captured[7]
    assert program_history_params == ('programa', 'h2')
    assert 'ORDER BY cpu_avg_ms DESC, huella' in program_history_sql

    statement_sql, statement_params = captured[8]
    assert statement_params == ('h1', 'metrics', 'SELECT 1')
    assert 'base_datos <=> %s' in statement_sql
    assert 'digest_text <=> %s' in statement_sql
    assert 'GROUP BY fecha_captura' in statement_sql
    assert 'DATE(fecha_captura)' not in statement_sql
    program_statement_sql, program_statement_params = captured[9]
    assert program_statement_params == ('h2',)
    assert "fuente = 'programa'" in program_statement_sql
    assert 'GROUP BY fecha_captura' in program_statement_sql


def test_cpu_metric_falls_back_to_time_without_cpu_capability():
    provider = make_provider()
    provider.server_info['has_cpu'] = False
    captured = []
    provider.query = lambda sql, params=(): captured.append(sql) or []
    provider.fetch_ranking(date(2026, 12, 16), 'cpu_avg_ms', 'digest')
    assert 'ORDER BY time_avg_ms DESC, clave' in captured[0]
    assert 'ORDER BY cpu_avg_ms DESC, clave' not in captured[0]


def test_list_dates_capture_info_and_csv_rows():
    provider = make_provider()
    provider.query = lambda sql, params=(): [{'fecha': datetime(2026, 12, 16, 10)}]
    assert provider.list_capture_dates() == [date(2026, 12, 16)]

    def info_query(sql, params=()):
        if 'information_schema.TABLES' in sql:
            return [{'total': 12345}]
        return [{'filas': 50}]

    provider.query = info_query
    assert provider.fetch_capture_info(date(2026, 12, 16)) == (
        'Histórico: 12.345 aprox. | Filas día: 50 | Plan más antiguo: N/D'
    )

    provider.query = lambda sql, params=(): (_ for _ in ()).throw(RuntimeError('sin acceso'))
    assert provider.fetch_capture_info(date(2026, 12, 16)) == (
        'Histórico: — | Filas día: — | Plan más antiguo: N/D'
    )
    rows = provider.detail_csv_rows(
        {'nombre': 'SELECT 1', 'FechaCaptura': date(2026, 12, 16), 'prev_day': None},
        [{'detail_key': 'x', 'time_avg_ms': 1.0}],
        'time_avg_ms',
    )
    assert rows[0]['Nombre'] == 'SELECT 1'
    history_rows = provider.statement_history_csv_rows(
        {'nombre': 'SELECT 1'},
        {'txt': 'SELECT 1'},
        [{'FechaCaptura': datetime(2026, 12, 16), 'ejecuciones': 2}],
    )
    assert history_rows[0]['Objeto'] == 'SELECT 1'
    assert history_rows[0]['TextoSQL'] == 'SELECT 1'
