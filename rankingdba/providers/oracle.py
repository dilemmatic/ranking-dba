import re

from ..models import ColumnSpec, ConnectionField, HistorySeries, MetricOption
from .base import (
    AuthenticationError,
    BaseProvider,
    InvalidConfigError,
    MissingDependencyError,
    PermissionDeniedError,
    ProviderError,
    QueryError,
    as_date,
    date_bounds,
)

DEFAULT_SETTINGS = dict(
    host='localhost',
    port=1521,
    service_name='',
    user='',
    use_tcps=False,
    wallet_location='',
)
METRICS = ('time_avg_ms', 'cpu_avg_ms', 'buffer_gets_avg')

oracledb = None

LIST_DATES_SQL = """
SELECT DISTINCT TRUNC(fecha_captura) AS FechaCaptura
FROM rankingdba.fullprocesos
ORDER BY 1 DESC
"""

RANKING_SQL_TEMPLATE = """
SELECT huella AS clave,
       huella,
       NVL(MIN(resumen_sql), '') AS nombre,
       SUM(llamadas) AS execs,
       SUM(tiempo_total_ms) AS time_total_ms,
       SUM(tiempo_total_ms) / NULLIF(SUM(llamadas), 0) AS time_avg_ms,
       SUM(cpu_total_ms) AS cpu_total_ms,
       SUM(cpu_total_ms) / NULLIF(SUM(llamadas), 0) AS cpu_avg_ms,
       SUM(buffer_gets) AS buffer_gets,
       SUM(buffer_gets) / NULLIF(SUM(llamadas), 0) AS buffer_gets_avg
FROM rankingdba.fullprocesos
WHERE fecha_captura >= :1 AND fecha_captura < :2
GROUP BY huella
ORDER BY {order} DESC NULLS LAST, clave
"""

DETAIL_SQL_TEMPLATE = """
SELECT huella,
       esquema_parseo,
       plsql_owner,
       plsql_objeto,
       plsql_tipo,
       huella || '|' || NVL(esquema_parseo, '') || '|' || NVL(plsql_owner, '') || '|' ||
           NVL(plsql_objeto, '') || '|' || NVL(plsql_tipo, '') AS detail_key,
       NVL(esquema_parseo, '(sin esquema)') ||
           CASE
               WHEN plsql_objeto IS NOT NULL
               THEN ' / ' || NVL(plsql_owner, '') || '.' || plsql_objeto || ' (' || NVL(plsql_tipo, 'PL/SQL') || ')'
               ELSE ''
           END AS origen,
       NVL(MAX(resumen_sql), '(sin texto)') AS txt,
       SUM(llamadas) AS execs,
       SUM(tiempo_total_ms) AS time_total_ms,
       SUM(tiempo_total_ms) / NULLIF(SUM(llamadas), 0) AS time_avg_ms,
       SUM(cpu_total_ms) AS cpu_total_ms,
       SUM(cpu_total_ms) / NULLIF(SUM(llamadas), 0) AS cpu_avg_ms,
       SUM(buffer_gets) AS buffer_gets,
       SUM(buffer_gets) / NULLIF(SUM(llamadas), 0) AS buffer_gets_avg
FROM rankingdba.fullprocesos
WHERE fecha_captura >= :1 AND fecha_captura < :2 AND huella = :3
GROUP BY huella, esquema_parseo, plsql_owner, plsql_objeto, plsql_tipo
ORDER BY {order} DESC NULLS LAST, origen
"""

FULL_TEXT_SQL = """
SELECT texto_sql AS txt
FROM rankingdba.fullprocesos
WHERE huella = :1
  AND DECODE(esquema_parseo, :2, 1, 0) = 1
  AND DECODE(plsql_owner, :3, 1, 0) = 1
  AND DECODE(plsql_objeto, :4, 1, 0) = 1
  AND DECODE(plsql_tipo, :5, 1, 0) = 1
  AND ROWNUM = 1
"""

HISTORY_SQL_TEMPLATE = """
WITH diarios AS (
    SELECT TRUNC(fecha_captura) AS FechaCaptura, huella,
           SUM(tiempo_total_ms) / NULLIF(SUM(llamadas), 0) AS time_avg_ms,
           SUM(cpu_total_ms) / NULLIF(SUM(llamadas), 0) AS cpu_avg_ms,
           SUM(buffer_gets) / NULLIF(SUM(llamadas), 0) AS buffer_gets_avg
    FROM rankingdba.fullprocesos
    GROUP BY TRUNC(fecha_captura), huella
), posiciones AS (
    SELECT FechaCaptura, huella, time_avg_ms, cpu_avg_ms, buffer_gets_avg,
           ROW_NUMBER() OVER (
               PARTITION BY FechaCaptura
               ORDER BY {order} DESC NULLS LAST, huella
           ) AS pos,
           COUNT(*) OVER (PARTITION BY FechaCaptura) AS universo
    FROM diarios
)
SELECT FechaCaptura, time_avg_ms, cpu_avg_ms, buffer_gets_avg, pos, universo
FROM posiciones
WHERE huella = :1
ORDER BY FechaCaptura
"""

STATEMENT_HISTORY_SQL = """
SELECT fecha_captura AS FechaCaptura,
       SUM(llamadas) AS ejecuciones,
       SUM(tiempo_total_ms) AS TotalTiempoMs,
       SUM(tiempo_total_ms) / NULLIF(SUM(llamadas), 0) AS PromedioTiempoMs,
       SUM(cpu_total_ms) AS TotalCPUms,
       SUM(cpu_total_ms) / NULLIF(SUM(llamadas), 0) AS PromedioCPUms,
       SUM(buffer_gets) AS TotalBufferGets,
       SUM(buffer_gets) / NULLIF(SUM(llamadas), 0) AS PromedioBufferGets
FROM rankingdba.fullprocesos
WHERE huella = :1
  AND DECODE(esquema_parseo, :2, 1, 0) = 1
  AND DECODE(plsql_owner, :3, 1, 0) = 1
  AND DECODE(plsql_objeto, :4, 1, 0) = 1
  AND DECODE(plsql_tipo, :5, 1, 0) = 1
GROUP BY fecha_captura
ORDER BY fecha_captura DESC
"""


def build_connect_kwargs(settings, secrets=None):
    secrets = secrets or {}
    protocol = 'tcps' if settings['use_tcps'] else 'tcp'
    dsn = f"{protocol}://{settings['host']}:{settings['port']}/{settings['service_name']}"
    kwargs = {
        'user': settings['user'],
        'dsn': dsn,
    }
    password = secrets.get('password') or ''
    if password:
        kwargs['password'] = password
    wallet = settings.get('wallet_location') or ''
    if wallet:
        kwargs['config_dir'] = wallet
        kwargs['wallet_location'] = wallet
        wallet_password = secrets.get('wallet_password') or ''
        if wallet_password:
            kwargs['wallet_password'] = wallet_password
    return kwargs


def _ora_code(exc):
    args = getattr(exc, 'args', ())
    if args:
        first = args[0]
        code = getattr(first, 'code', None)
        if isinstance(code, int):
            return code
        if isinstance(first, int):
            return first
    match = re.search(r'ORA-(\d{5})', str(exc))
    if match:
        return int(match.group(1))
    return None


def _translate_error(exc):
    message = str(exc)
    code = _ora_code(exc)
    lower = message.lower()
    if code in (1017, 28000, 28001) or 'invalid username/password' in lower:
        return AuthenticationError(f'Autenticación fallida: {message}')
    if code in (1031, 1039) or 'insufficient privileges' in lower:
        return PermissionDeniedError(f'Permisos insuficientes: {message}')
    if code == 942 or 'table or view does not exist' in lower:
        if 'v$sql' in lower or 'v_$sql' in lower:
            return PermissionDeniedError(
                f'Permisos insuficientes para acceder a V$SQL/V$SQLSTATS: {message}'
            )
        if 'fullprocesos' in lower or 'rankingdba' in lower:
            return QueryError(
                'No se encontró el esquema/tabla RANKINGDBA.FULLPROCESOS. '
                'Ejecuta los scripts de Oracle en Scripts_SQL/Oracle/ (01 a 06).'
            )
        return QueryError(f'Error de Oracle: {message}')
    if code in (6550, 4063) or 'capturar_fullprocesos' in lower and ('must be declared' in lower or 'does not exist' in lower):
        return QueryError(
            'No se encontró el procedimiento RANKINGDBA.CAPTURAR_FULLPROCESOS. '
            'Ejecuta los scripts de Oracle en Scripts_SQL/Oracle/ (01 a 06).'
        )
    if code in (12541, 12545, 12514, 12170, 12154) or 'no listener' in lower or 'could not connect' in lower:
        return QueryError(f'No se pudo conectar a Oracle: {message}')
    if 'ssl' in lower or 'tls' in lower or 'certificate' in lower or code in (28860, 29070):
        return ProviderError(f'Error de TLS/SSL: {message}')
    return QueryError(f'Error de Oracle: {message}')


_SPECIAL_KEYS = {
    'FECHACAPTURA': 'FechaCaptura',
    'TOTALTIEMPOMS': 'TotalTiempoMs',
    'PROMEDIOTIEMPOMS': 'PromedioTiempoMs',
    'TOTALCPUMS': 'TotalCPUms',
    'PROMEDIOCPUMS': 'PromedioCPUms',
    'TOTALBUFFERGETS': 'TotalBufferGets',
    'PROMEDIOBUFFERGETS': 'PromedioBufferGets',
}


def _normalize_key(name):
    upper = str(name).upper()
    return _SPECIAL_KEYS.get(upper, upper.lower())


def _normalize_lob(value):
    if hasattr(value, 'read'):
        try:
            return value.read()
        except Exception:
            return str(value)
    return value


def _order_alias(metric_key):
    return metric_key if metric_key in METRICS else 'time_avg_ms'


class OracleProvider(BaseProvider):
    id = 'oracle'
    name = 'Oracle'
    dependency = 'oracledb'
    extra = 'oracle'
    default_port = 1521
    object_label = 'Sentencia SQL'
    search_label = 'Buscar sentencia:'
    detail_title = 'Detalle de la sentencia por esquema / objeto PL/SQL'
    history_button_label = 'Historial de la sentencia'
    history_title_prefix = 'Historial de la sentencia'
    statement_history_title = 'Historial de sentencia SQL'
    statement_panel_label = 'Sentencia SQL completa (seleccione una fila)'
    missing_text = 'N/D'
    supports_capture = True
    initial_capture_info = 'Histórico: — | Filas día: — | Plan más antiguo: N/D'
    loading_capture_info = 'Consultando filas…'
    previous_key = 'prev_metric'
    detail_key_field = 'detail_key'

    def __init__(self, settings, password='', secrets=None):
        super().__init__(settings, password, secrets)
        self.server_info = self.default_server_info()

    @classmethod
    def _load_driver(cls):
        global oracledb
        if oracledb is None:
            try:
                import oracledb as module
            except ImportError as exc:
                raise MissingDependencyError(
                    'No se encontró python-oracledb. Instala el extra de Oracle '
                    '(python -m pip install -e ".[oracle]").'
                ) from exc
            oracledb = module
        return oracledb

    @classmethod
    def default_server_info(cls):
        return {
            'version': '',
            'vsql_available': False,
            'vsqlstats_available': False,
            'all_objects_available': False,
            'capture_source': '',
            'can_capture': False,
            'inspect_error': '',
            'view_errors': {},
        }

    @classmethod
    def default_settings(cls):
        return dict(DEFAULT_SETTINGS)

    @classmethod
    def sanitize_settings(cls, data):
        if not isinstance(data, dict):
            data = {}
        result = {}
        for key in ('host', 'service_name', 'user', 'wallet_location'):
            value = data.get(key)
            result[key] = value if isinstance(value, str) else DEFAULT_SETTINGS[key]
        port = data.get('port')
        result['port'] = port if type(port) is int and 1 <= port <= 65535 else DEFAULT_SETTINGS['port']
        use_tcps = data.get('use_tcps')
        result['use_tcps'] = use_tcps if isinstance(use_tcps, bool) else DEFAULT_SETTINGS['use_tcps']
        return result

    @classmethod
    def normalize_settings(cls, data):
        if not isinstance(data, dict):
            data = {}
        host = data.get('host') if isinstance(data.get('host'), str) else ''
        service_name = data.get('service_name') if isinstance(data.get('service_name'), str) else ''
        user = data.get('user') if isinstance(data.get('user'), str) else ''
        wallet_location = data.get('wallet_location') if isinstance(data.get('wallet_location'), str) else ''
        host = host.strip()
        service_name = service_name.strip()
        user = user.strip()
        wallet_location = wallet_location.strip()
        use_tcps = data.get('use_tcps') if isinstance(data.get('use_tcps'), bool) else False
        if not host:
            raise InvalidConfigError('Indica host Oracle.')
        if not service_name:
            raise InvalidConfigError('Indica service name Oracle.')
        if not user:
            raise InvalidConfigError('Indica usuario Oracle.')
        raw_port = data.get('port', DEFAULT_SETTINGS['port'])
        if isinstance(raw_port, str):
            raw_port = raw_port.strip()
            if not raw_port.isdigit():
                raise InvalidConfigError('Puerto Oracle no válido.')
            raw_port = int(raw_port)
        if type(raw_port) is not int or not (1 <= raw_port <= 65535):
            raise InvalidConfigError('Puerto Oracle no válido.')
        if wallet_location and not use_tcps:
            raise InvalidConfigError('La wallet Oracle requiere TCPS (TLS).')
        return {
            'host': host,
            'port': raw_port,
            'service_name': service_name,
            'user': user,
            'use_tcps': use_tcps,
            'wallet_location': wallet_location,
        }

    @classmethod
    def connection_fields(cls, platform_name=None):
        return [
            ConnectionField('host', 'Host'),
            ConnectionField('port', 'Puerto', kind='int', width=10),
            ConnectionField('service_name', 'Service name'),
            ConnectionField('user', 'Usuario'),
            ConnectionField('password', 'Contraseña', kind='password', secret=True),
            ConnectionField('use_tcps', 'Usar TCPS (TLS)', kind='checkbox'),
            ConnectionField('wallet_location', 'Wallet Oracle (directorio, opcional)'),
            ConnectionField('wallet_password', 'Contraseña del wallet (opcional)', kind='password', secret=True),
        ]

    def display_target(self):
        return f"{self.settings['host']}:{self.settings['port']}/{self.settings['service_name']}"

    def metrics(self):
        return (
            MetricOption('time_avg_ms', 'Tiempo/ejec. (ms)'),
            MetricOption('cpu_avg_ms', 'CPU/ejec. (ms)'),
            MetricOption('buffer_gets_avg', 'Buffer gets/ejec.'),
        )

    def default_metric(self):
        return 'time_avg_ms'

    def ranking_columns(self):
        return (
            ColumnSpec('execs', 'Ejecuciones', 110, 'e', 'integer'),
            ColumnSpec('time_total_ms', 'Tiempo total (ms)', 150, 'e', 'number'),
            ColumnSpec('time_avg_ms', 'Tiempo/ejec. (ms)', 140, 'e', 'number'),
            ColumnSpec('cpu_total_ms', 'CPU total (ms)', 140, 'e', 'number'),
            ColumnSpec('cpu_avg_ms', 'CPU/ejec. (ms)', 130, 'e', 'number'),
            ColumnSpec('buffer_gets', 'Buffer gets', 140, 'e', 'number'),
            ColumnSpec('buffer_gets_avg', 'Buffer gets/ejec.', 150, 'e', 'number'),
        )

    def detail_columns(self, metric_key):
        metric_key = _order_alias(metric_key)
        labels = {
            'time_avg_ms': ('Tiempo/ejec. anterior (ms)', 'Mejora tiempo %'),
            'cpu_avg_ms': ('CPU/ejec. anterior (ms)', 'Mejora CPU %'),
            'buffer_gets_avg': ('Buffer gets/ejec. anterior', 'Mejora buffer gets %'),
        }
        previous_title, improvement_title = labels[metric_key]
        return (
            ColumnSpec('origen', 'Esquema / objeto PL/SQL', 260, 'w', 'text'),
            ColumnSpec('execs', 'Ejecuciones', 100, 'e', 'integer'),
            ColumnSpec('time_total_ms', 'Tiempo total (ms)', 150, 'e', 'number'),
            ColumnSpec('time_avg_ms', 'Tiempo/ejec. (ms)', 140, 'e', 'number'),
            ColumnSpec('cpu_total_ms', 'CPU total (ms)', 140, 'e', 'number'),
            ColumnSpec('cpu_avg_ms', 'CPU/ejec. (ms)', 130, 'e', 'number'),
            ColumnSpec('buffer_gets', 'Buffer gets', 140, 'e', 'number'),
            ColumnSpec('buffer_gets_avg', 'Buffer gets/ejec.', 150, 'e', 'number'),
            ColumnSpec('prev_metric', previous_title, 190, 'e', 'number'),
            ColumnSpec('improvement', improvement_title, 140, 'e', 'percent'),
        )

    def statement_history_columns(self):
        return (
            ColumnSpec('FechaCaptura', 'Fecha captura', 220, 'w', 'text'),
            ColumnSpec('ejecuciones', 'Ejecuciones', 130, 'e', 'integer'),
            ColumnSpec('TotalTiempoMs', 'Tiempo total (ms)', 170, 'e', 'number'),
            ColumnSpec('PromedioTiempoMs', 'Tiempo promedio (ms)', 170, 'e', 'number'),
            ColumnSpec('TotalCPUms', 'CPU total (ms)', 160, 'e', 'number'),
            ColumnSpec('PromedioCPUms', 'CPU promedio (ms)', 170, 'e', 'number'),
            ColumnSpec('TotalBufferGets', 'Buffer gets', 160, 'e', 'number'),
            ColumnSpec('PromedioBufferGets', 'Buffer gets promedio', 180, 'e', 'number'),
        )

    def history_series(self, metric_key):
        metric_key = _order_alias(metric_key)
        label = next((m.label for m in self.metrics() if m.key == metric_key), 'Tiempo/ejec. (ms)')
        return (
            HistorySeries('time_avg_ms', 'Tiempo promedio por ejecución (ms)', '#38bdf8'),
            HistorySeries('cpu_avg_ms', 'CPU promedio por ejecución (ms)', '#fbbf24'),
            HistorySeries('buffer_gets_avg', 'Buffer gets promedio por ejecución', '#a78bfa'),
            HistorySeries('pos', f'Posición histórica en ranking ({label})', '#4ade80'),
        )

    def detail_compare_key(self, metric_key):
        return _order_alias(metric_key)

    def ranking_note(self, metric_key, source_key=None):
        label = next((m.label for m in self.metrics() if m.key == _order_alias(metric_key)), 'Tiempo/ejec. (ms)')
        return (
            f'Ranking por {label}: #1 = mayor valor. '
            'Huecos = sentencia sin datos; no equivalen a cero.'
        )

    def ranking_csv_fields(self):
        return (
            'FechaCaptura', 'pos', 'prev_day', 'prev_pos', 'delta', 'universo',
            'nombre', 'clave', 'huella', 'execs', 'time_total_ms', 'time_avg_ms',
            'cpu_total_ms', 'cpu_avg_ms', 'buffer_gets', 'buffer_gets_avg',
        )

    def detail_csv_fields(self, metric_key):
        return (
            'Nombre', 'FechaCaptura', 'prev_day', 'pos', 'prev_pos', 'delta',
            'detail_key', 'huella', 'esquema_parseo', 'plsql_owner', 'plsql_objeto',
            'plsql_tipo', 'origen', 'txt', 'execs', 'time_total_ms', 'time_avg_ms',
            'cpu_total_ms', 'cpu_avg_ms', 'buffer_gets', 'buffer_gets_avg',
            'prev_metric', 'improvement',
        )

    def statement_history_csv_fields(self):
        return (
            'Objeto', 'TextoSQL', 'FechaCaptura', 'ejecuciones', 'TotalTiempoMs',
            'PromedioTiempoMs', 'TotalCPUms', 'PromedioCPUms', 'TotalBufferGets',
            'PromedioBufferGets',
        )

    def detail_csv_rows(self, selected, rows, metric_key):
        return [
            dict(r, Nombre=selected['nombre'], FechaCaptura=selected['FechaCaptura'], prev_day=selected['prev_day'])
            for r in rows
        ]

    def statement_history_csv_rows(self, selected, detail_row, rows):
        name = selected.get('nombre')
        statement = detail_row.get('txt')
        return [dict(r, Objeto=name, TextoSQL=statement) for r in rows]

    def query(self, sql, params=()):
        driver = self._load_driver()
        kwargs = build_connect_kwargs(self.settings, self.secrets)
        try:
            conn = driver.connect(**kwargs)
            try:
                conn.autocommit = True
                cur = conn.cursor()
                try:
                    if params:
                        cur.execute(sql, params)
                    else:
                        cur.execute(sql)
                    if cur.description is None:
                        return []
                    names = [_normalize_key(col[0]) for col in cur.description]
                    result = []
                    for row in cur.fetchall():
                        result.append({
                            name: _normalize_lob(value)
                            for name, value in zip(names, row)
                        })
                    return result
                finally:
                    cur.close()
            finally:
                conn.close()
        except ProviderError:
            raise
        except Exception as exc:
            raise _translate_error(exc) from exc

    def inspect_environment(self):
        info = self.default_server_info()
        try:
            rows = self.query(
                "SELECT version AS version FROM product_component_version "
                "WHERE product LIKE 'Oracle%Database%' AND ROWNUM = 1"
            )
            if rows:
                info['version'] = str(rows[0].get('version') or '')
        except Exception as exc:
            info['inspect_error'] = str(exc)
        for key, view in (
            ('vsql_available', 'v$sql'),
            ('vsqlstats_available', 'v$sqlstats'),
            ('all_objects_available', 'all_objects'),
        ):
            try:
                self.query(f'SELECT 1 AS ok FROM {view} WHERE ROWNUM = 1')
                info[key] = True
            except Exception as exc:
                info['view_errors'][key] = str(exc)
        if info['vsql_available'] and info['all_objects_available']:
            info['capture_source'] = 'v$sql'
        elif info['vsqlstats_available']:
            info['capture_source'] = 'v$sqlstats'
        info['can_capture'] = bool(info['capture_source'])
        self.server_info = info
        return info

    def test_connection(self):
        self.query('SELECT 1 AS ok FROM dual')
        self.inspect_environment()

    def list_capture_dates(self):
        rows = self.query(LIST_DATES_SQL)
        return [as_date(r['FechaCaptura']) for r in rows]

    def fetch_ranking(self, day, metric_key, source_key=None):
        start, end = date_bounds(day)
        sql = RANKING_SQL_TEMPLATE.format(order=_order_alias(metric_key))
        rows = self.query(sql, (start, end))
        for row in rows:
            if row.get('nombre') is not None:
                row['nombre'] = ' '.join(str(row['nombre']).split())
        return rows

    def fetch_detail_day(self, selected, day, metric_key):
        start, end = date_bounds(day)
        sql = DETAIL_SQL_TEMPLATE.format(order=_order_alias(metric_key))
        rows = self.query(sql, (start, end, selected.get('clave')))
        for row in rows:
            full_text = self.query(
                FULL_TEXT_SQL,
                (
                    row.get('huella', selected.get('clave')),
                    row.get('esquema_parseo'),
                    row.get('plsql_owner'),
                    row.get('plsql_objeto'),
                    row.get('plsql_tipo'),
                ),
            )
            if full_text and full_text[0].get('txt'):
                row['txt'] = full_text[0]['txt']
        return rows

    def fetch_history(self, selected, metric_key):
        sql = HISTORY_SQL_TEMPLATE.format(order=_order_alias(metric_key))
        rows = self.query(sql, (selected.get('clave'),))
        for row in rows:
            if row.get('FechaCaptura') is not None:
                row['FechaCaptura'] = as_date(row['FechaCaptura'])
        return rows

    def fetch_statement_history(self, selected, detail_row):
        return self.query(
            STATEMENT_HISTORY_SQL,
            (
                detail_row.get('huella', selected.get('clave')),
                detail_row.get('esquema_parseo'),
                detail_row.get('plsql_owner'),
                detail_row.get('plsql_objeto'),
                detail_row.get('plsql_tipo'),
            ),
        )

    def fetch_capture_info(self, day):
        try:
            rows = self.query(
                "SELECT num_rows AS total FROM all_tables "
                "WHERE owner = 'RANKINGDBA' AND table_name = 'FULLPROCESOS'"
            )
            total = rows[0].get('total') if rows else None
            if total is None or total < 0:
                total_text = '—'
            else:
                total_text = f'{int(total):,}'.replace(',', '.') + ' aprox.'
        except Exception:
            total_text = '—'
        try:
            start, end = date_bounds(day)
            row = self.query(
                'SELECT COUNT(*) AS filas FROM rankingdba.fullprocesos '
                'WHERE fecha_captura >= :1 AND fecha_captura < :2',
                (start, end),
            )[0]
            day_text = f"{row['filas']:,}".replace(',', '.')
        except Exception:
            day_text = '—'
        return f'Histórico: {total_text} | Filas día: {day_text} | Plan más antiguo: N/D'

    def capture(self):
        info = self.inspect_environment()
        source = info.get('capture_source')
        if not source:
            errors = ' '.join(info.get('view_errors', {}).values()).lower()
            if any(token in errors for token in (
                'insufficient privileges',
                'ora-01031',
                'ora-00942',
                'permisos insuficientes',
            )):
                raise PermissionDeniedError(
                    'No se pudo acceder a V$SQL ni V$SQLSTATS. Concede los permisos '
                    'de captura descritos en docs/oracle.md.'
                )
            raise MissingDependencyError(
                'No se pudo acceder a V$SQL ni V$SQLSTATS. Verifica los permisos '
                'y la versión de Oracle; consulta docs/oracle.md.'
            )
        procedure = (
            'RANKINGDBA.CAPTURAR_FULLPROCESOS'
            if source == 'v$sql'
            else 'RANKINGDBA.CAPTURAR_FULLPROCESOS_VSQLSTATS'
        )
        self.query(f'BEGIN {procedure}; END;')
        rows = self.query(
            'SELECT COUNT(*) AS filas FROM rankingdba.fullprocesos '
            'WHERE fecha_captura = (SELECT MAX(fecha_captura) FROM rankingdba.fullprocesos)'
        )
        count = rows[0].get('filas') if rows else None
        return f'Captura ejecutada: {count} filas' if count is not None else 'Captura ejecutada.'
