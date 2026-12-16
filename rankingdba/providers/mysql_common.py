import ssl

from ..models import ColumnSpec, ConnectionField, HistorySeries, MetricOption, RankingSource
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
    port=3306,
    database='rankingdba',
    user='',
    ssl_mode='preferred',
    ssl_ca='',
)
TLS_MODES = ('disabled', 'preferred', 'required', 'verify_ca', 'verify_identity')
ALL_METRICS = ('time_avg_ms', 'rows_examined_avg', 'cpu_avg_ms')

DIGEST_REQUIRED_COLUMNS = {
    'SCHEMA_NAME', 'DIGEST', 'DIGEST_TEXT', 'COUNT_STAR', 'SUM_TIMER_WAIT',
    'AVG_TIMER_WAIT', 'SUM_ROWS_EXAMINED', 'SUM_ROWS_SENT', 'SUM_ROWS_AFFECTED',
    'SUM_ERRORS', 'SUM_WARNINGS', 'FIRST_SEEN', 'LAST_SEEN',
}
PROGRAM_REQUIRED_COLUMNS = {
    'OBJECT_TYPE', 'OBJECT_SCHEMA', 'OBJECT_NAME', 'COUNT_STAR',
    'SUM_TIMER_WAIT', 'AVG_TIMER_WAIT',
}

pymysql = None

LIST_DATES_SQL = """
SELECT DISTINCT DATE(fecha_captura) AS fecha
FROM rankingdba.fullprocesos
ORDER BY 1 DESC
"""

RANKING_DIGEST_SQL_TEMPLATE = """
SELECT huella AS clave,
       huella,
       'digest' AS fuente,
       COALESCE(MIN(digest_text), '') AS nombre,
       SUM(llamadas) AS execs,
       SUM(tiempo_total_ms) AS time_total_ms,
       SUM(tiempo_total_ms) / NULLIF(SUM(llamadas), 0) AS time_avg_ms,
       SUM(filas_examinadas) AS rows_examined,
       SUM(filas_examinadas) / NULLIF(SUM(llamadas), 0) AS rows_examined_avg,
       SUM(cpu_total_ms) AS cpu_total_ms,
       SUM(cpu_total_ms) / NULLIF(SUM(llamadas), 0) AS cpu_avg_ms
FROM rankingdba.fullprocesos
WHERE fuente = 'digest'
  AND fecha_captura >= %s AND fecha_captura < %s
GROUP BY huella
ORDER BY {order} DESC, clave
"""

RANKING_PROGRAM_SQL_TEMPLATE = """
SELECT huella AS clave,
       huella,
       'programa' AS fuente,
       CONCAT(COALESCE(MIN(objeto_tipo), ''), ': ', COALESCE(MIN(base_datos), ''), '.', COALESCE(MIN(objeto_nombre), '')) AS nombre,
       SUM(llamadas) AS execs,
       SUM(tiempo_total_ms) AS time_total_ms,
       SUM(tiempo_total_ms) / NULLIF(SUM(llamadas), 0) AS time_avg_ms,
       SUM(filas_examinadas) AS rows_examined,
       SUM(filas_examinadas) / NULLIF(SUM(llamadas), 0) AS rows_examined_avg,
       NULL AS cpu_total_ms,
       NULL AS cpu_avg_ms
FROM rankingdba.fullprocesos
WHERE fuente = 'programa'
  AND fecha_captura >= %s AND fecha_captura < %s
GROUP BY huella, base_datos, objeto_tipo, objeto_nombre
ORDER BY {order} DESC, clave
"""

DETAIL_DIGEST_SQL_TEMPLATE = """
SELECT huella,
       base_datos,
       'digest' AS fuente,
       CONCAT(huella, '|', COALESCE(base_datos, ''), '|', MD5(COALESCE(digest_text, ''))) AS detail_key,
       COALESCE(base_datos, '(sin esquema)') AS origen,
       digest_text AS txt,
       SUM(llamadas) AS execs,
       SUM(tiempo_total_ms) AS time_total_ms,
       SUM(tiempo_total_ms) / NULLIF(SUM(llamadas), 0) AS time_avg_ms,
       SUM(filas_examinadas) AS rows_examined,
       SUM(filas_examinadas) / NULLIF(SUM(llamadas), 0) AS rows_examined_avg,
       SUM(cpu_total_ms) AS cpu_total_ms,
       SUM(cpu_total_ms) / NULLIF(SUM(llamadas), 0) AS cpu_avg_ms
FROM rankingdba.fullprocesos
WHERE fuente = 'digest'
  AND fecha_captura >= %s AND fecha_captura < %s
  AND huella = %s
GROUP BY huella, base_datos, digest_text
ORDER BY {order} DESC, origen
"""

DETAIL_PROGRAM_SQL_TEMPLATE = """
SELECT huella,
       base_datos,
       'programa' AS fuente,
       huella AS detail_key,
       CONCAT(COALESCE(objeto_tipo, ''), ': ', COALESCE(base_datos, ''), '.', COALESCE(objeto_nombre, '')) AS origen,
       CONCAT(COALESCE(objeto_tipo, ''), ': ', COALESCE(base_datos, ''), '.', COALESCE(objeto_nombre, '')) AS txt,
       SUM(llamadas) AS execs,
       SUM(tiempo_total_ms) AS time_total_ms,
       SUM(tiempo_total_ms) / NULLIF(SUM(llamadas), 0) AS time_avg_ms,
       SUM(filas_examinadas) AS rows_examined,
       SUM(filas_examinadas) / NULLIF(SUM(llamadas), 0) AS rows_examined_avg,
       NULL AS cpu_total_ms,
       NULL AS cpu_avg_ms
FROM rankingdba.fullprocesos
WHERE fuente = 'programa'
  AND fecha_captura >= %s AND fecha_captura < %s
  AND huella = %s
GROUP BY huella, base_datos, objeto_tipo, objeto_nombre
ORDER BY {order} DESC, origen
"""

HISTORY_SQL_TEMPLATE = """
WITH diarios AS (
    SELECT DATE(fecha_captura) AS FechaCaptura, huella,
           SUM(tiempo_total_ms) / NULLIF(SUM(llamadas), 0) AS time_avg_ms,
           SUM(filas_examinadas) / NULLIF(SUM(llamadas), 0) AS rows_examined_avg,
           SUM(cpu_total_ms) / NULLIF(SUM(llamadas), 0) AS cpu_avg_ms
    FROM rankingdba.fullprocesos
    WHERE fuente = %s
    GROUP BY DATE(fecha_captura), huella
), posiciones AS (
    SELECT FechaCaptura, huella, time_avg_ms, rows_examined_avg, cpu_avg_ms,
           ROW_NUMBER() OVER (
               PARTITION BY FechaCaptura
               ORDER BY {order} DESC, huella
           ) AS pos,
           COUNT(*) OVER (PARTITION BY FechaCaptura) AS universo
    FROM diarios
)
SELECT FechaCaptura, time_avg_ms, rows_examined_avg, cpu_avg_ms, pos, universo
FROM posiciones
WHERE huella = %s
ORDER BY FechaCaptura
"""

STATEMENT_HISTORY_DIGEST_SQL = """
SELECT fecha_captura AS FechaCaptura,
       SUM(llamadas) AS ejecuciones,
       SUM(tiempo_total_ms) AS TotalTiempoMs,
       SUM(tiempo_total_ms) / NULLIF(SUM(llamadas), 0) AS PromedioTiempoMs,
       SUM(filas_examinadas) AS TotalFilasExaminadas,
       SUM(filas_examinadas) / NULLIF(SUM(llamadas), 0) AS PromedioFilasExaminadas,
       SUM(cpu_total_ms) AS TotalCPUms,
       SUM(cpu_total_ms) / NULLIF(SUM(llamadas), 0) AS PromedioCPUms
FROM rankingdba.fullprocesos
WHERE fuente = 'digest'
  AND huella = %s
  AND base_datos <=> %s
  AND digest_text <=> %s
GROUP BY fecha_captura
ORDER BY fecha_captura DESC
"""

STATEMENT_HISTORY_PROGRAM_SQL = """
SELECT fecha_captura AS FechaCaptura,
       SUM(llamadas) AS ejecuciones,
       SUM(tiempo_total_ms) AS TotalTiempoMs,
       SUM(tiempo_total_ms) / NULLIF(SUM(llamadas), 0) AS PromedioTiempoMs,
       SUM(filas_examinadas) AS TotalFilasExaminadas,
       SUM(filas_examinadas) / NULLIF(SUM(llamadas), 0) AS PromedioFilasExaminadas,
       NULL AS TotalCPUms,
       NULL AS PromedioCPUms
FROM rankingdba.fullprocesos
WHERE fuente = 'programa'
  AND huella = %s
GROUP BY fecha_captura
ORDER BY fecha_captura DESC
"""

COMPAT_TABLE_SQL = (
    "SELECT TABLE_NAME AS table_name, COLUMN_NAME AS column_name "
    "FROM information_schema.COLUMNS "
    "WHERE TABLE_SCHEMA = 'performance_schema' "
    "AND TABLE_NAME IN ('events_statements_summary_by_digest', 'events_statements_summary_by_program')"
)


def build_ssl_context(settings):
    mode = settings['ssl_mode']
    if mode == 'disabled':
        return None
    if mode in ('preferred', 'required'):
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        return context
    if mode in ('verify_ca', 'verify_identity'):
        if not settings.get('ssl_ca'):
            raise InvalidConfigError('Indica la ruta del certificado CA para verificar TLS.')
        context = ssl.create_default_context(cafile=settings['ssl_ca'])
        context.verify_mode = ssl.CERT_REQUIRED
        context.check_hostname = mode == 'verify_identity'
        return context
    raise InvalidConfigError('Modo TLS no válido.')


def build_connect_kwargs(settings, password=''):
    kwargs = {
        'host': settings['host'],
        'port': settings['port'],
        'database': settings['database'],
        'user': settings['user'],
        'connect_timeout': 10,
        'read_timeout': 180,
        'write_timeout': 180,
    }
    if password:
        kwargs['password'] = password
    context = build_ssl_context(settings)
    if context is not None:
        kwargs['ssl'] = context
    return kwargs


def _translate_error(exc, provider_name):
    message = str(exc)
    args = getattr(exc, 'args', ())
    errno = getattr(exc, 'errno', None)
    if errno is None and args and isinstance(args[0], int):
        errno = args[0]
    state = getattr(exc, 'sqlstate', None) or ''
    lower = message.lower()
    if errno in (1044, 1142, 1227, 1228) or 'command denied' in lower or 'access denied to database' in lower:
        return PermissionDeniedError(f'Permisos insuficientes: {message}')
    if errno == 1045 or state in ('28000', '28001') or 'access denied for user' in lower:
        return AuthenticationError(f'Autenticación fallida: {message}')
    if errno == 1049 or 'unknown database' in lower:
        return InvalidConfigError(f'Base de datos no encontrada: {message}')
    if errno == 1305 or ('capturar_fullprocesos' in lower and ('does not exist' in lower or 'not exist' in lower)):
        return QueryError(
            'No se encontró el procedimiento rankingdba.capturar_fullprocesos(). '
            'Ejecuta los scripts de MySQL/MariaDB en Scripts_SQL/ (01 a 06).'
        )
    if errno == 1146 or "doesn't exist" in lower or 'does not exist' in lower:
        if 'performance_schema' in lower:
            return MissingDependencyError(
                'performance_schema no está disponible en el servidor; consulta docs/mysql-mariadb.md.'
            )
        if 'fullprocesos' in lower or 'rankingdba' in lower:
            return QueryError(
                'No se encontró rankingdba.fullprocesos. Ejecuta los scripts de MySQL/MariaDB '
                'en Scripts_SQL/ (01 a 06).'
            )
    if 'ssl' in lower or 'certificate' in lower or 'tls' in lower:
        return ProviderError(f'Error de TLS/SSL: {message}')
    return QueryError(f'Error de {provider_name}: {message}')


def _truthy(value):
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    return str(value).strip().upper() in ('1', 'ON', 'YES', 'TRUE')


class MySQLBaseProvider(BaseProvider):
    dependency = 'pymysql'
    extra = 'mysql'
    default_port = 3306
    object_label = 'Sentencia SQL'
    search_label = 'Buscar sentencia:'
    detail_title = 'Detalle de la sentencia por esquema'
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
        global pymysql
        if pymysql is None:
            try:
                import pymysql as module
            except ImportError as exc:
                raise MissingDependencyError(
                    'No se encontró PyMySQL. Instala el extra de MySQL/MariaDB '
                    '(python -m pip install -e ".[mysql]").'
                ) from exc
            pymysql = module
        return pymysql

    @classmethod
    def default_server_info(cls):
        return {
            'version': '',
            'flavor': '',
            'performance_schema_enabled': False,
            'digest_table_exists': False,
            'program_table_exists': False,
            'digest_columns': set(),
            'program_columns': set(),
            'consumers': {},
            'digest_consumer_enabled': False,
            'cpu_consumer_enabled': False,
            'has_cpu': False,
            'can_capture_digest': False,
            'can_capture_program': False,
            'inspect_error': '',
        }

    @classmethod
    def default_settings(cls):
        return dict(DEFAULT_SETTINGS)

    @classmethod
    def sanitize_settings(cls, data):
        if not isinstance(data, dict):
            data = {}
        result = {}
        for key in ('host', 'database', 'user', 'ssl_ca'):
            value = data.get(key)
            result[key] = value if isinstance(value, str) else DEFAULT_SETTINGS[key]
        ssl_mode = data.get('ssl_mode')
        result['ssl_mode'] = ssl_mode if isinstance(ssl_mode, str) and ssl_mode in TLS_MODES else DEFAULT_SETTINGS['ssl_mode']
        port = data.get('port')
        result['port'] = port if type(port) is int and 1 <= port <= 65535 else DEFAULT_SETTINGS['port']
        return result

    @classmethod
    def normalize_settings(cls, data):
        if not isinstance(data, dict):
            data = {}
        host = data.get('host') if isinstance(data.get('host'), str) else ''
        database = data.get('database') if isinstance(data.get('database'), str) else ''
        user = data.get('user') if isinstance(data.get('user'), str) else ''
        ssl_mode = data.get('ssl_mode') if isinstance(data.get('ssl_mode'), str) else DEFAULT_SETTINGS['ssl_mode']
        ssl_ca = data.get('ssl_ca') if isinstance(data.get('ssl_ca'), str) else ''
        host = host.strip()
        database = database.strip()
        user = user.strip()
        ssl_mode = ssl_mode.strip().lower()
        ssl_ca = ssl_ca.strip()
        if not host:
            raise InvalidConfigError('Indica host del servidor.')
        if not database:
            raise InvalidConfigError('Indica base de datos.')
        if not user:
            raise InvalidConfigError('Indica usuario.')
        if ssl_mode not in TLS_MODES:
            raise InvalidConfigError('Modo TLS no válido.')
        if ssl_mode in ('verify_ca', 'verify_identity') and not ssl_ca:
            raise InvalidConfigError('Indica la ruta del certificado CA para verificar TLS.')
        raw_port = data.get('port', DEFAULT_SETTINGS['port'])
        if isinstance(raw_port, str):
            raw_port = raw_port.strip()
            if not raw_port.isdigit():
                raise InvalidConfigError('Puerto no válido.')
            raw_port = int(raw_port)
        if type(raw_port) is not int or not (1 <= raw_port <= 65535):
            raise InvalidConfigError('Puerto no válido.')
        return {
            'host': host,
            'port': raw_port,
            'database': database,
            'user': user,
            'ssl_mode': ssl_mode,
            'ssl_ca': ssl_ca,
        }

    @classmethod
    def connection_fields(cls, platform_name=None):
        return [
            ConnectionField('host', 'Host'),
            ConnectionField('port', 'Puerto', kind='int', width=10),
            ConnectionField('database', 'Base de datos'),
            ConnectionField('user', 'Usuario'),
            ConnectionField('password', 'Contraseña', kind='password', secret=True),
            ConnectionField('ssl_mode', 'Modo TLS', kind='choice', choices=TLS_MODES),
            ConnectionField('ssl_ca', 'CA TLS (solo verificación)'),
        ]

    def display_target(self):
        return f"{self.settings['host']}:{self.settings['port']}/{self.settings['database']}"

    def _has_cpu(self):
        return bool(self.server_info.get('has_cpu'))

    def _metric_alias(self, metric_key):
        allowed = {'time_avg_ms', 'rows_examined_avg'}
        if self._has_cpu():
            allowed.add('cpu_avg_ms')
        return metric_key if metric_key in allowed else 'time_avg_ms'

    def _metric_label(self, metric_key):
        metric_key = self._metric_alias(metric_key)
        return next(
            (m.label for m in self.metrics() if m.key == metric_key),
            'Tiempo/ejec. (ms)',
        )

    def ranking_sources(self):
        sources = [
            RankingSource('digest', 'Sentencia/digest', 'Sentencia SQL', 'Buscar sentencia:')
        ]
        if self.server_info.get('program_table_exists'):
            sources.append(
                RankingSource('programa', 'Programa almacenado', 'Programa almacenado', 'Buscar programa:')
            )
        return tuple(sources)

    def metrics(self):
        metrics = [
            MetricOption('time_avg_ms', 'Tiempo/ejec. (ms)'),
            MetricOption('rows_examined_avg', 'Filas examinadas/ejec.'),
        ]
        if self._has_cpu():
            metrics.append(MetricOption('cpu_avg_ms', 'CPU/ejec. (ms)'))
        return tuple(metrics)

    def default_metric(self):
        return 'time_avg_ms'

    def ranking_columns(self):
        columns = [
            ColumnSpec('execs', 'Ejecuciones', 110, 'e', 'integer'),
            ColumnSpec('time_total_ms', 'Tiempo total (ms)', 150, 'e', 'number'),
            ColumnSpec('time_avg_ms', 'Tiempo/ejec. (ms)', 140, 'e', 'number'),
            ColumnSpec('rows_examined', 'Filas examinadas', 150, 'e', 'number'),
            ColumnSpec('rows_examined_avg', 'Filas examinadas/ejec.', 170, 'e', 'number'),
        ]
        if self._has_cpu():
            columns.extend([
                ColumnSpec('cpu_total_ms', 'CPU total (ms)', 140, 'e', 'number'),
                ColumnSpec('cpu_avg_ms', 'CPU/ejec. (ms)', 130, 'e', 'number'),
            ])
        return tuple(columns)

    def detail_columns(self, metric_key):
        metric_key = self._metric_alias(metric_key)
        labels = {
            'time_avg_ms': ('Tiempo/ejec. anterior (ms)', 'Mejora tiempo %'),
            'rows_examined_avg': ('Filas examinadas/ejec. anterior', 'Mejora filas %'),
            'cpu_avg_ms': ('CPU/ejec. anterior (ms)', 'Mejora CPU %'),
        }
        previous_title, improvement_title = labels[metric_key]
        columns = [
            ColumnSpec('origen', 'Origen', 230, 'w', 'text'),
            ColumnSpec('execs', 'Ejecuciones', 100, 'e', 'integer'),
            ColumnSpec('time_total_ms', 'Tiempo total (ms)', 150, 'e', 'number'),
            ColumnSpec('time_avg_ms', 'Tiempo/ejec. (ms)', 140, 'e', 'number'),
            ColumnSpec('rows_examined', 'Filas examinadas', 150, 'e', 'number'),
            ColumnSpec('rows_examined_avg', 'Filas examinadas/ejec.', 170, 'e', 'number'),
        ]
        if self._has_cpu():
            columns.extend([
                ColumnSpec('cpu_total_ms', 'CPU total (ms)', 140, 'e', 'number'),
                ColumnSpec('cpu_avg_ms', 'CPU/ejec. (ms)', 130, 'e', 'number'),
            ])
        columns.extend([
            ColumnSpec('prev_metric', previous_title, 180, 'e', 'number'),
            ColumnSpec('improvement', improvement_title, 130, 'e', 'percent'),
        ])
        return tuple(columns)

    def statement_history_columns(self):
        columns = [
            ColumnSpec('FechaCaptura', 'Fecha captura', 220, 'w', 'text'),
            ColumnSpec('ejecuciones', 'Ejecuciones', 130, 'e', 'integer'),
            ColumnSpec('TotalTiempoMs', 'Tiempo total (ms)', 170, 'e', 'number'),
            ColumnSpec('PromedioTiempoMs', 'Tiempo promedio (ms)', 170, 'e', 'number'),
            ColumnSpec('TotalFilasExaminadas', 'Filas examinadas', 170, 'e', 'number'),
            ColumnSpec('PromedioFilasExaminadas', 'Filas examinadas promedio', 190, 'e', 'number'),
        ]
        if self._has_cpu():
            columns.extend([
                ColumnSpec('TotalCPUms', 'CPU total (ms)', 160, 'e', 'number'),
                ColumnSpec('PromedioCPUms', 'CPU promedio (ms)', 170, 'e', 'number'),
            ])
        return tuple(columns)

    def history_series(self, metric_key):
        label = self._metric_label(metric_key)
        series = [
            HistorySeries('time_avg_ms', 'Tiempo promedio por ejecución (ms)', '#38bdf8'),
            HistorySeries('rows_examined_avg', 'Filas examinadas promedio por ejecución', '#a78bfa'),
        ]
        if self._has_cpu():
            series.append(HistorySeries('cpu_avg_ms', 'CPU promedio por ejecución (ms)', '#fbbf24'))
        series.append(
            HistorySeries('pos', f'Posición histórica en ranking ({label})', '#4ade80')
        )
        return tuple(series)

    def detail_compare_key(self, metric_key):
        return self._metric_alias(metric_key)

    def ranking_note(self, metric_key, source_key=None):
        label = self._metric_label(metric_key)
        objeto = 'programa' if source_key == 'programa' else 'sentencia'
        return (
            f'Ranking por {label}: #1 = mayor valor. '
            f'Huecos = {objeto} sin datos; no equivalen a cero.'
        )

    def ranking_csv_fields(self):
        fields = [
            'FechaCaptura', 'pos', 'prev_day', 'prev_pos', 'delta', 'universo',
            'nombre', 'clave', 'huella', 'fuente', 'execs', 'time_total_ms',
            'time_avg_ms', 'rows_examined', 'rows_examined_avg',
        ]
        if self._has_cpu():
            fields.extend(['cpu_total_ms', 'cpu_avg_ms'])
        return tuple(fields)

    def detail_csv_fields(self, metric_key):
        fields = [
            'Nombre', 'FechaCaptura', 'prev_day', 'pos', 'prev_pos', 'delta',
            'detail_key', 'fuente', 'origen', 'base_datos', 'txt', 'execs',
            'time_total_ms', 'time_avg_ms', 'rows_examined', 'rows_examined_avg',
        ]
        if self._has_cpu():
            fields.extend(['cpu_total_ms', 'cpu_avg_ms'])
        fields.extend(['prev_metric', 'improvement'])
        return tuple(fields)

    def statement_history_csv_fields(self):
        fields = [
            'Objeto', 'TextoSQL', 'FechaCaptura', 'ejecuciones', 'TotalTiempoMs',
            'PromedioTiempoMs', 'TotalFilasExaminadas', 'PromedioFilasExaminadas',
        ]
        if self._has_cpu():
            fields.extend(['TotalCPUms', 'PromedioCPUms'])
        return tuple(fields)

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
        kwargs = build_connect_kwargs(self.settings, self.password)
        try:
            try:
                conn = driver.connect(**kwargs, autocommit=True)
            except Exception as exc:
                if self.settings['ssl_mode'] == 'preferred' and 'ssl' in str(exc).lower():
                    fallback = dict(kwargs)
                    fallback.pop('ssl', None)
                    conn = driver.connect(**fallback, autocommit=True)
                else:
                    raise
            try:
                cur = conn.cursor(driver.cursors.DictCursor)
                try:
                    cur.execute(sql, params)
                    result = []
                    while True:
                        if cur.description is not None:
                            result = [dict(row) for row in cur.fetchall()]
                        if not cur.nextset():
                            break
                    return result
                finally:
                    cur.close()
            finally:
                conn.close()
        except ProviderError:
            raise
        except Exception as exc:
            raise _translate_error(exc, self.name) from exc

    def inspect_environment(self):
        info = self.default_server_info()
        try:
            rows = self.query('SELECT VERSION() AS version, @@performance_schema AS ps_enabled')
            if rows:
                row = rows[0]
                version = str(row.get('version') or '')
                info['version'] = version
                info['flavor'] = 'MariaDB' if 'mariadb' in version.lower() else 'MySQL'
                info['performance_schema_enabled'] = _truthy(row.get('ps_enabled'))
        except Exception as exc:
            info['inspect_error'] = str(exc)
            self.server_info = info
            return info
        try:
            col_rows = self.query(COMPAT_TABLE_SQL)
            for row in col_rows:
                table = str(row.get('table_name') or '').lower()
                column = str(row.get('column_name') or '').upper()
                if table == 'events_statements_summary_by_digest':
                    info['digest_columns'].add(column)
                elif table == 'events_statements_summary_by_program':
                    info['program_columns'].add(column)
        except Exception as exc:
            info['inspect_error'] = str(exc)
        info['digest_table_exists'] = bool(info['digest_columns'])
        info['program_table_exists'] = PROGRAM_REQUIRED_COLUMNS <= info['program_columns']
        if not info['program_table_exists']:
            try:
                rows = self.query(
                    "SELECT EXISTS(SELECT 1 FROM rankingdba.fullprocesos "
                    "WHERE fuente = 'programa' LIMIT 1) AS hay"
                )
                if rows and _truthy(rows[0].get('hay')):
                    info['program_table_exists'] = True
            except Exception:
                pass
        try:
            consumer_rows = self.query(
                "SELECT NAME AS name, ENABLED AS enabled FROM performance_schema.setup_consumers "
                "WHERE NAME IN ('statements_digest', 'events_statements_cpu')"
            )
            consumers = {}
            for row in consumer_rows:
                name = str(row.get('name') or '').lower()
                consumers[name] = _truthy(row.get('enabled'))
            info['consumers'] = consumers
        except Exception as exc:
            if not info['inspect_error']:
                info['inspect_error'] = str(exc)
        info['digest_consumer_enabled'] = bool(info['consumers'].get('statements_digest'))
        info['cpu_consumer_enabled'] = bool(info['consumers'].get('events_statements_cpu'))
        info['has_cpu'] = (
            info['performance_schema_enabled']
            and 'SUM_CPU_TIME' in info['digest_columns']
            and info['cpu_consumer_enabled']
        )
        info['can_capture_digest'] = (
            info['performance_schema_enabled']
            and DIGEST_REQUIRED_COLUMNS <= info['digest_columns']
            and info['digest_consumer_enabled']
        )
        info['can_capture_program'] = (
            info['performance_schema_enabled']
            and PROGRAM_REQUIRED_COLUMNS <= info['program_columns']
            and info['digest_consumer_enabled']
        )
        self.server_info = info
        return info

    def test_connection(self):
        self.query('SELECT 1 AS ok')
        self.inspect_environment()

    def list_capture_dates(self):
        rows = self.query(LIST_DATES_SQL)
        return [as_date(r['fecha']) for r in rows]

    def fetch_ranking(self, day, metric_key, source_key=None):
        start, end = date_bounds(day)
        source = 'programa' if source_key == 'programa' else 'digest'
        order = self._metric_alias(metric_key)
        if source == 'programa':
            sql = RANKING_PROGRAM_SQL_TEMPLATE.format(order=order)
        else:
            sql = RANKING_DIGEST_SQL_TEMPLATE.format(order=order)
        rows = self.query(sql, (start, end))
        if source == 'digest':
            for row in rows:
                if row.get('nombre') is not None:
                    row['nombre'] = ' '.join(str(row['nombre']).split())
        return rows

    def fetch_detail_day(self, selected, day, metric_key):
        start, end = date_bounds(day)
        order = self._metric_alias(metric_key)
        source = selected.get('fuente', 'digest')
        if source == 'programa':
            sql = DETAIL_PROGRAM_SQL_TEMPLATE.format(order=order)
        else:
            sql = DETAIL_DIGEST_SQL_TEMPLATE.format(order=order)
        return self.query(sql, (start, end, selected.get('clave')))

    def fetch_history(self, selected, metric_key):
        sql = HISTORY_SQL_TEMPLATE.format(order=self._metric_alias(metric_key))
        return self.query(
            sql,
            (selected.get('fuente', 'digest'), selected.get('clave')),
        )

    def fetch_statement_history(self, selected, detail_row):
        if selected.get('fuente', 'digest') == 'programa':
            return self.query(STATEMENT_HISTORY_PROGRAM_SQL, (selected.get('clave'),))
        return self.query(
            STATEMENT_HISTORY_DIGEST_SQL,
            (
                detail_row.get('huella', selected.get('clave')),
                detail_row.get('base_datos'),
                detail_row.get('txt'),
            ),
        )

    def fetch_capture_info(self, day):
        try:
            rows = self.query(
                "SELECT TABLE_ROWS AS total FROM information_schema.TABLES "
                "WHERE TABLE_SCHEMA = 'rankingdba' AND TABLE_NAME = 'fullprocesos'"
            )
            total = rows[0]['total'] if rows else None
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
                'WHERE fecha_captura >= %s AND fecha_captura < %s',
                (start, end),
            )[0]
            day_text = f"{row['filas']:,}".replace(',', '.')
        except Exception:
            day_text = '—'
        return f'Histórico: {total_text} | Filas día: {day_text} | Plan más antiguo: N/D'

    def capture(self):
        info = self.inspect_environment()
        if not info.get('can_capture_digest'):
            inspect_error = info.get('inspect_error') or ''
            if 'denied' in inspect_error.lower() or 'permisos insuficientes' in inspect_error.lower():
                if inspect_error.lower().startswith('permisos insuficientes'):
                    raise PermissionDeniedError(inspect_error)
                raise PermissionDeniedError(f'Permisos insuficientes: {inspect_error}')
            if not info.get('performance_schema_enabled'):
                raise ProviderError(
                    'performance_schema está deshabilitado. Habilítalo en la configuración '
                    'del servidor y reinicia según corresponda; consulta docs/mysql-mariadb.md.'
                )
            if not info.get('digest_table_exists') or not (DIGEST_REQUIRED_COLUMNS <= info['digest_columns']):
                raise ProviderError(
                    'No se encontró la tabla/columnas necesarias de '
                    'performance_schema.events_statements_summary_by_digest en esta versión.'
                )
            if not info.get('digest_consumer_enabled'):
                raise ProviderError(
                    'El consumer statements_digest de performance_schema no está habilitado; '
                    'consulta docs/mysql-mariadb.md.'
                )
            raise ProviderError(
                'La captura no está disponible; no se pudo inspeccionar performance_schema.'
            )
        rows = self.query('CALL rankingdba.capturar_fullprocesos()')
        count = rows[0].get('filas') if rows else None
        return f'Captura ejecutada: {count} filas' if count is not None else 'Captura ejecutada.'
