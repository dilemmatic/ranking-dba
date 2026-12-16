import re
import sys
from datetime import date, datetime
from pathlib import Path

import pytest

from rankingdba.providers import oracle as oracle_module
from rankingdba.providers.base import (
    AuthenticationError,
    InvalidConfigError,
    MissingDependencyError,
    PermissionDeniedError,
    ProviderError,
    QueryError,
)
from rankingdba.providers.oracle import OracleProvider, build_connect_kwargs


def make_provider(**overrides):
    settings = {
        'host': 'db.example',
        'port': 1521,
        'service_name': 'FREEPDB1',
        'user': 'reader',
        'use_tcps': False,
        'wallet_location': '',
    }
    settings.update(overrides)
    return OracleProvider(settings, 'secret')


def test_oracle_capabilities_and_csv_mapping():
    provider = make_provider()
    assert provider.id == 'oracle'
    assert provider.name == 'Oracle'
    assert provider.dependency == 'oracledb'
    assert provider.extra == 'oracle'
    assert provider.default_port == 1521
    assert provider.object_label == 'Sentencia SQL'
    assert provider.search_label == 'Buscar sentencia:'
    assert provider.detail_title == 'Detalle de la sentencia por esquema / objeto PL/SQL'
    assert provider.history_button_label == 'Historial de la sentencia'
    assert provider.missing_text == 'N/D'
    assert provider.supports_capture is True
    assert provider.display_target() == 'db.example:1521/FREEPDB1'
    assert [m.key for m in provider.metrics()] == ['time_avg_ms', 'cpu_avg_ms', 'buffer_gets_avg']
    assert provider.default_metric() == 'time_avg_ms'
    assert [c.key for c in provider.ranking_columns()] == [
        'execs', 'time_total_ms', 'time_avg_ms', 'cpu_total_ms', 'cpu_avg_ms',
        'buffer_gets', 'buffer_gets_avg',
    ]
    detail_keys = [c.key for c in provider.detail_columns('time_avg_ms')]
    assert detail_keys == [
        'origen', 'execs', 'time_total_ms', 'time_avg_ms', 'cpu_total_ms',
        'cpu_avg_ms', 'buffer_gets', 'buffer_gets_avg', 'prev_metric', 'improvement',
    ]
    assert [c.key for c in provider.statement_history_columns()] == [
        'FechaCaptura', 'ejecuciones', 'TotalTiempoMs', 'PromedioTiempoMs',
        'TotalCPUms', 'PromedioCPUms', 'TotalBufferGets', 'PromedioBufferGets',
    ]
    assert [s.key for s in provider.history_series('time_avg_ms')] == [
        'time_avg_ms', 'cpu_avg_ms', 'buffer_gets_avg', 'pos',
    ]
    assert [s.key for s in provider.ranking_sources()] == ['default']
    assert 'CPU/ejec.' in provider.history_series('cpu_avg_ms')[3].title
    assert provider.ranking_note('buffer_gets_avg').startswith('Ranking por Buffer gets/ejec.')
    assert provider.detail_compare_key('cpu_avg_ms') == 'cpu_avg_ms'
    assert provider.detail_compare_key('desconocida') == 'time_avg_ms'
    assert provider.ranking_csv_fields() == (
        'FechaCaptura', 'pos', 'prev_day', 'prev_pos', 'delta', 'universo',
        'nombre', 'clave', 'huella', 'execs', 'time_total_ms', 'time_avg_ms',
        'cpu_total_ms', 'cpu_avg_ms', 'buffer_gets', 'buffer_gets_avg',
    )
    assert 'plsql_objeto' in provider.detail_csv_fields('time_avg_ms')
    assert 'TotalBufferGets' in provider.statement_history_csv_fields()


def test_oracle_normalize_and_sanitize_settings():
    settings = OracleProvider.normalize_settings({
        'host': ' db.example ',
        'port': '1522',
        'service_name': ' FREEPDB1 ',
        'user': ' reader ',
        'use_tcps': True,
        'wallet_location': ' /opt/wallet ',
    })
    assert settings == {
        'host': 'db.example',
        'port': 1522,
        'service_name': 'FREEPDB1',
        'user': 'reader',
        'use_tcps': True,
        'wallet_location': '/opt/wallet',
    }
    with pytest.raises(InvalidConfigError, match='host'):
        OracleProvider.normalize_settings({'service_name': 's', 'user': 'u'})
    with pytest.raises(InvalidConfigError, match='service name'):
        OracleProvider.normalize_settings({'host': 'h', 'user': 'u'})
    with pytest.raises(InvalidConfigError, match='usuario'):
        OracleProvider.normalize_settings({'host': 'h', 'service_name': 's'})
    with pytest.raises(InvalidConfigError, match='Puerto'):
        OracleProvider.normalize_settings({'host': 'h', 'service_name': 's', 'user': 'u', 'port': 'abc'})
    with pytest.raises(InvalidConfigError, match='Puerto'):
        OracleProvider.normalize_settings({'host': 'h', 'service_name': 's', 'user': 'u', 'port': 70000})
    with pytest.raises(InvalidConfigError, match='TCPS'):
        OracleProvider.normalize_settings({'host': 'h', 'service_name': 's', 'user': 'u', 'wallet_location': '/wallet'})
    assert OracleProvider.sanitize_settings({
        'host': 1,
        'port': '1521',
        'service_name': None,
        'user': False,
        'use_tcps': 'yes',
        'wallet_location': 3,
    }) == OracleProvider.default_settings()


def test_oracle_connection_fields_include_secret_wallet_password():
    fields = {field.key: field for field in OracleProvider.connection_fields()}
    assert list(fields) == [
        'host', 'port', 'service_name', 'user', 'password',
        'use_tcps', 'wallet_location', 'wallet_password',
    ]
    assert fields['password'].secret is True
    assert fields['wallet_password'].secret is True
    assert fields['use_tcps'].kind == 'checkbox'


def test_oracle_build_connect_kwargs_tcp_tcps_and_wallet():
    settings = {
        'host': 'db.example',
        'port': 1521,
        'service_name': 'FREEPDB1',
        'user': 'reader',
        'use_tcps': False,
        'wallet_location': '',
    }
    assert build_connect_kwargs(settings, {'password': 'secret'}) == {
        'user': 'reader',
        'dsn': 'tcp://db.example:1521/FREEPDB1',
        'password': 'secret',
    }
    assert 'password' not in build_connect_kwargs(settings, {})
    assert build_connect_kwargs(dict(settings, use_tcps=True), {'password': 'secret'}) == {
        'user': 'reader',
        'dsn': 'tcps://db.example:1521/FREEPDB1',
        'password': 'secret',
    }
    wallet = build_connect_kwargs(
        dict(settings, use_tcps=True, wallet_location='/opt/wallet'),
        {'password': 'dbpass', 'wallet_password': 'walletpass'},
    )
    assert wallet == {
        'user': 'reader',
        'dsn': 'tcps://db.example:1521/FREEPDB1',
        'password': 'dbpass',
        'config_dir': '/opt/wallet',
        'wallet_location': '/opt/wallet',
        'wallet_password': 'walletpass',
    }


def make_environment_query(
    version='23.0.0.0.0',
    available=None,
    version_error=False,
):
    available = {
        'v$sql': True,
        'v$sqlstats': True,
        'all_objects': True,
    } if available is None else available

    def query(sql, params=()):
        lower = sql.lower()
        if 'product_component_version' in lower:
            if version_error:
                raise OracleDriverError(942, 'ORA-00942: table or view does not exist')
            return [{'version': version}]
        for view, is_available in available.items():
            if re.search(rf'\bfrom {re.escape(view)}\b', lower):
                if is_available:
                    return [{'ok': 1}]
                raise OracleDriverError(1031, 'ORA-01031: insufficient privileges')
        raise AssertionError(f'SQL inesperada: {sql}')

    return query


def test_oracle_inspect_environment_prefers_vsql():
    provider = make_provider()
    provider.query = make_environment_query()
    info = provider.inspect_environment()
    assert info['version'] == '23.0.0.0.0'
    assert info['vsql_available'] is True
    assert info['vsqlstats_available'] is True
    assert info['all_objects_available'] is True
    assert info['capture_source'] == 'v$sql'
    assert info['can_capture'] is True


def test_oracle_inspect_environment_falls_back_to_vsqlstats():
    provider = make_provider()
    provider.query = make_environment_query(available={
        'v$sql': False,
        'v$sqlstats': True,
        'all_objects': True,
    })
    info = provider.inspect_environment()
    assert info['capture_source'] == 'v$sqlstats'
    assert info['can_capture'] is True
    assert info['vsql_available'] is False


def test_oracle_inspect_environment_without_fixed_views_is_graceful():
    provider = make_provider()
    provider.query = make_environment_query(available={
        'v$sql': False,
        'v$sqlstats': False,
        'all_objects': True,
    }, version_error=True)
    info = provider.inspect_environment()
    assert info['capture_source'] == ''
    assert info['can_capture'] is False
    assert info['inspect_error']
    assert 'view_errors' in info


@pytest.mark.parametrize(
    'info, exception, text',
    [
        ({'capture_source': '', 'view_errors': {'vsql_available': 'ORA-01031: insufficient privileges'}}, PermissionDeniedError, 'V\\$SQL'),
        ({'capture_source': '', 'view_errors': {'vsql_available': 'Permisos insuficientes: ORA-00942 V$SQL'}}, PermissionDeniedError, 'V\\$SQL'),
        ({'capture_source': '', 'view_errors': {'vsql_available': 'ORA-12154: could not resolve'}}, MissingDependencyError, 'V\\$SQL'),
    ],
)
def test_oracle_capture_preflight_messages(monkeypatch, info, exception, text):
    provider = make_provider()
    monkeypatch.setattr(provider, 'inspect_environment', lambda: info)
    with pytest.raises(exception, match=text):
        provider.capture()


def test_oracle_capture_uses_selected_procedure(monkeypatch):
    for source, procedure in (
        ('v$sql', 'RANKINGDBA.CAPTURAR_FULLPROCESOS'),
        ('v$sqlstats', 'RANKINGDBA.CAPTURAR_FULLPROCESOS_VSQLSTATS'),
    ):
        provider = make_provider()
        monkeypatch.setattr(provider, 'inspect_environment', lambda source=source: {
            'capture_source': source,
            'can_capture': True,
        })
        captured = []

        def fake_query(sql, params=()):
            captured.append((sql, params))
            if 'SELECT COUNT(*)' in sql:
                return [{'filas': 42}]
            return []

        provider.query = fake_query
        assert provider.capture() == 'Captura ejecutada: 42 filas'
        assert captured[0] == (f'BEGIN {procedure}; END;', ())
        assert 'MAX(fecha_captura)' in captured[1][0]


class _OraArg:
    def __init__(self, code, message):
        self.code = code
        self.message = message

    def __str__(self):
        return self.message


class OracleDriverError(Exception):
    def __init__(self, code, message):
        self.args = (_OraArg(code, message),)


@pytest.mark.parametrize(
    'code, message, exception, text',
    [
        (1017, 'ORA-01017: invalid username/password; logon denied', AuthenticationError, 'Autenticación'),
        (1031, 'ORA-01031: insufficient privileges', PermissionDeniedError, 'Permisos'),
        (942, 'ORA-00942: table or view does not exist (V$SQL)', PermissionDeniedError, 'V$SQL'),
        (942, 'ORA-00942: table or view does not exist (RANKINGDBA.FULLPROCESOS)', QueryError, 'Scripts_SQL/Oracle'),
        (6550, 'ORA-06550: PLS-00201: identifier RANKINGDBA.CAPTURAR_FULLPROCESOS must be declared', QueryError, 'Scripts_SQL/Oracle'),
        (12541, 'ORA-12541: TNS:no listener', QueryError, 'No se pudo conectar'),
        (28860, 'ORA-28860: Fatal SSL error', ProviderError, 'TLS/SSL'),
    ],
)
def test_oracle_translates_common_errors(code, message, exception, text):
    error = oracle_module._translate_error(OracleDriverError(code, message))
    assert isinstance(error, exception)
    assert text in str(error)


class FakeCursor:
    def __init__(self, recorder, names, rows, state, description_enabled=True):
        self.recorder = recorder
        self.names = names
        self.rows = rows
        self.state = state
        self.description = [(name,) for name in names] if description_enabled else None

    def execute(self, sql, params=None):
        self.recorder.append((sql, params))
        if self.state:
            raise self.state

    def fetchall(self):
        return self.rows

    def close(self):
        pass


class FakeConnection:
    def __init__(self, recorder, names, rows, state, description):
        self.recorder = recorder
        self.names = names
        self.rows = rows
        self.state = state
        self.description_enabled = description
        self.autocommit = False
        self.closed = False

    def cursor(self):
        return FakeCursor(
            self.recorder, self.names, self.rows, self.state, self.description_enabled
        )

    def close(self):
        self.closed = True


class FakeOracledb:
    def __init__(self, names=None, rows=None, state=None, description=True):
        self.names = names if names is not None else ['CLAVE']
        self.rows = rows if rows is not None else [('h1',)]
        self.state = state
        self.description = description
        self.calls = []
        self.recorder = []

    def connect(self, **kwargs):
        self.calls.append(kwargs)
        return FakeConnection(self.recorder, self.names, self.rows, self.state, self.description)


def install_fake_oracledb(monkeypatch, fake):
    monkeypatch.setattr(oracle_module, 'oracledb', fake)


class FakeLob:
    def __init__(self, value):
        self.value = value

    def read(self):
        return self.value


def test_oracle_query_binds_normalizes_keys_and_reads_clobs(monkeypatch):
    fake = FakeOracledb(
        names=['CLAVE', 'FECHACAPTURA', 'TOTALTIEMPOMS', 'PROMEDIOCPUMS'],
        rows=[('h1', datetime(2026, 12, 16, 10), 12.5, 3.5)],
    )
    install_fake_oracledb(monkeypatch, fake)
    provider = make_provider()
    result = provider.query('SELECT :1 AS clave FROM dual', ('h1',))
    assert result == [{
        'clave': 'h1',
        'FechaCaptura': datetime(2026, 12, 16, 10),
        'TotalTiempoMs': 12.5,
        'PromedioCPUms': 3.5,
    }]
    assert fake.calls == [{
        'user': 'reader',
        'dsn': 'tcp://db.example:1521/FREEPDB1',
        'password': 'secret',
    }]
    assert fake.recorder == [('SELECT :1 AS clave FROM dual', ('h1',))]

    lob_fake = FakeOracledb(names=['TEXTO_SQL'], rows=[(FakeLob('SELECT full'),)])
    install_fake_oracledb(monkeypatch, lob_fake)
    provider = make_provider()
    assert provider.query('SELECT 1 AS ok FROM dual') == [{'texto_sql': 'SELECT full'}]
    assert lob_fake.recorder == [('SELECT 1 AS ok FROM dual', None)]


def test_oracle_query_returns_empty_without_description(monkeypatch):
    fake = FakeOracledb(description=False)
    install_fake_oracledb(monkeypatch, fake)
    provider = make_provider()
    assert provider.query('BEGIN NULL; END;') == []


def test_oracle_missing_driver_message(monkeypatch):
    monkeypatch.setattr(oracle_module, 'oracledb', None)
    monkeypatch.setitem(sys.modules, 'oracledb', None)
    with pytest.raises(MissingDependencyError, match='python-oracledb'):
        OracleProvider._load_driver()


def test_oracle_sql_queries_are_parameterized_and_use_numeric_binds():
    provider = make_provider()
    captured = []

    def fake_query(sql, params=()):
        captured.append((sql, params))
        if 'SELECT texto_sql AS txt' in sql:
            return [{'txt': 'SELECT full SQL text'}]
        if 'GROUP BY huella, esquema_parseo' in sql:
            return [{
                'huella': 'h1',
                'esquema_parseo': 'APP',
                'plsql_owner': 'APP',
                'plsql_objeto': 'PROC',
                'plsql_tipo': 'PROCEDURE',
                'detail_key': 'h1|APP|APP|PROC|PROCEDURE',
                'origen': 'APP / APP.PROC (PROCEDURE)',
                'txt': 'SELECT ...',
                'execs': 2,
            }]
        return []

    provider.query = fake_query
    day = date(2026, 12, 16)
    bounds = (datetime(2026, 12, 16), datetime(2026, 12, 17))
    provider.fetch_ranking(day, 'time_avg_ms')
    provider.fetch_ranking(day, 'cpu_avg_ms')
    provider.fetch_ranking(day, 'buffer_gets_avg')
    provider.fetch_ranking(day, 'desconocida')
    detail = provider.fetch_detail_day({'clave': 'h1'}, day, 'cpu_avg_ms')
    provider.fetch_history({'clave': 'h1'}, 'buffer_gets_avg')
    provider.fetch_statement_history(
        {'clave': 'h1'},
        {
            'huella': 'h1',
            'esquema_parseo': 'APP',
            'plsql_owner': 'APP',
            'plsql_objeto': 'PROC',
            'plsql_tipo': 'PROCEDURE',
            'txt': 'SELECT full SQL text',
        },
    )

    sql, params = captured[0]
    assert params == bounds
    assert 'WHERE fecha_captura >= :1 AND fecha_captura < :2' in sql
    assert 'ORDER BY time_avg_ms DESC NULLS LAST, clave' in sql
    assert '%s' not in sql
    assert 'ORDER BY cpu_avg_ms DESC NULLS LAST, clave' in captured[1][0]
    assert 'ORDER BY buffer_gets_avg DESC NULLS LAST, clave' in captured[2][0]
    assert 'ORDER BY time_avg_ms DESC NULLS LAST, clave' in captured[3][0]

    detail_sql, detail_params = captured[4]
    assert detail_params == (datetime(2026, 12, 16), datetime(2026, 12, 17), 'h1')
    assert 'GROUP BY huella, esquema_parseo, plsql_owner, plsql_objeto, plsql_tipo' in detail_sql
    assert 'ORDER BY cpu_avg_ms DESC NULLS LAST, origen' in detail_sql
    full_sql, full_params = captured[5]
    assert 'SELECT texto_sql AS txt' in full_sql
    assert full_params == ('h1', 'APP', 'APP', 'PROC', 'PROCEDURE')
    assert 'DECODE(plsql_objeto, :4, 1, 0) = 1' in full_sql
    assert detail[0]['txt'] == 'SELECT full SQL text'

    history_sql, history_params = captured[6]
    assert history_params == ('h1',)
    assert 'ROW_NUMBER() OVER' in history_sql
    assert 'FROM posiciones' in history_sql
    assert history_sql.index('WHERE huella = :1') > history_sql.index('FROM posiciones')
    assert 'ORDER BY buffer_gets_avg DESC NULLS LAST, huella' in history_sql

    statement_sql, statement_params = captured[7]
    assert statement_params == ('h1', 'APP', 'APP', 'PROC', 'PROCEDURE')
    assert 'GROUP BY fecha_captura' in statement_sql
    assert 'TRUNC(fecha_captura)' not in statement_sql
    assert 'DECODE(esquema_parseo, :2, 1, 0) = 1' in statement_sql


def test_oracle_dates_capture_info_and_csv_rows():
    provider = make_provider()
    provider.query = lambda sql, params=(): [{'FechaCaptura': datetime(2026, 12, 16, 10)}]
    assert provider.list_capture_dates() == [date(2026, 12, 16)]

    def info_query(sql, params=()):
        if 'all_tables' in sql.lower():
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
    detail_rows = provider.detail_csv_rows(
        {'nombre': 'SELECT 1', 'FechaCaptura': date(2026, 12, 16), 'prev_day': None},
        [{'detail_key': 'x', 'time_avg_ms': 1.0}],
        'time_avg_ms',
    )
    assert detail_rows[0]['Nombre'] == 'SELECT 1'
    history_rows = provider.statement_history_csv_rows(
        {'nombre': 'SELECT 1'},
        {'txt': 'SELECT 1'},
        [{'FechaCaptura': datetime(2026, 12, 16), 'ejecuciones': 2}],
    )
    assert history_rows[0]['Objeto'] == 'SELECT 1'
    assert history_rows[0]['TextoSQL'] == 'SELECT 1'


def test_oracle_fetch_history_normalizes_datetime_to_date():
    provider = make_provider()
    provider.query = lambda sql, params=(): [{
        'FechaCaptura': datetime(2026, 12, 16, 0, 0),
        'time_avg_ms': 10.0,
        'pos': 1,
        'universo': 1,
    }]
    rows = provider.fetch_history({'clave': 'h1'}, 'time_avg_ms')
    assert rows[0]['FechaCaptura'] == date(2026, 12, 16)


def test_oracle_scripts_use_explicit_conversions_and_permissions():
    base = Path(__file__).resolve().parents[2] / 'Scripts_SQL' / 'Oracle'
    capture = (base / '04_Funcion_captura.sql').read_text(encoding='utf-8').lower()
    permissions = (base / '03_Permisos_captura.sql').read_text(encoding='utf-8').lower()
    objects = (base / '01_Crear_objetos.sql').read_text(encoding='utf-8').lower()
    assert 'elapsed_time / 1000' in capture
    assert 'cpu_time / 1000' in capture
    assert 'v$sqlstats' in capture
    assert 'v$sql' in capture
    assert 'authid current_user' in capture
    assert 'numtodsinterval' in capture
    assert 'grant select on sys.v_$sql' in permissions
    assert 'grant select on sys.v_$sqlstats' in permissions
    assert 'generated always as identity' in objects
