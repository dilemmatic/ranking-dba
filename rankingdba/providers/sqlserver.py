import sys
from datetime import datetime, timedelta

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

IS_WINDOWS = sys.platform.startswith('win')
pyodbc = None

DEFAULT_SETTINGS = dict(server='', driver='ODBC Driver 18 for SQL Server', user='', trust=False)

DAILY_SQL = """SELECT NombreSP AS nombre,
 SUM(CONVERT(decimal(38,0),execution_count)) AS execs,
 SUM(CONVERT(decimal(38,0),IO_Total)) AS io,
 SUM(CONVERT(decimal(38,0),IO_Total)) / NULLIF(SUM(CONVERT(decimal(38,0),execution_count)),0) AS io_avg,
 SUM(CONVERT(decimal(38,4),CPU_Total_ms)) AS cpu,
 SUM(CONVERT(decimal(38,4),CPU_Total_ms)) / NULLIF(SUM(CONVERT(decimal(38,0),execution_count)),0) AS cpu_avg
FROM bd_binn.dbo.FullProcesos_2300
WHERE FechaCaptura >= ? AND FechaCaptura < ?
GROUP BY NombreSP
ORDER BY io_avg DESC, nombre;"""

DETAIL_SQL = """SELECT TextoSQL AS txt,
 SUM(CONVERT(decimal(38,0),execution_count)) AS execs,
 SUM(CONVERT(decimal(38,0),IO_Total)) AS io,
 SUM(CONVERT(decimal(38,0),IO_Total)) / NULLIF(SUM(CONVERT(decimal(38,0),execution_count)),0) AS io_avg,
 SUM(CONVERT(decimal(38,4),CPU_Total_ms)) AS cpu,
 SUM(CONVERT(decimal(38,4),CPU_Total_ms)) / NULLIF(SUM(CONVERT(decimal(38,0),execution_count)),0) AS cpu_avg
FROM bd_binn.dbo.FullProcesos_2300
WHERE FechaCaptura >= ? AND FechaCaptura < ?
 AND (NombreSP = ? OR (NombreSP IS NULL AND ? IS NULL))
GROUP BY TextoSQL
ORDER BY io_avg DESC, TextoSQL;"""

STATEMENT_HISTORY_SQL = """SELECT FechaCaptura,
 SUM(CONVERT(decimal(38,0),execution_count)) AS ejecuciones,
 SUM(CONVERT(decimal(38,0),IO_Total)) AS TotalIO,
 SUM(CONVERT(decimal(38,4),CPU_Total_ms)) AS TotalCPUms,
 SUM(CONVERT(decimal(38,0),IO_Total)) / NULLIF(SUM(CONVERT(decimal(38,0),execution_count)),0) AS PromedioIO,
 SUM(CONVERT(decimal(38,4),CPU_Total_ms)) / NULLIF(SUM(CONVERT(decimal(38,0),execution_count)),0) AS PromedioCPUms
FROM bd_binn.dbo.FullProcesos_2300
WHERE (CONVERT(nvarchar(max), TextoSQL) = CONVERT(nvarchar(max), ?) OR (TextoSQL IS NULL AND CONVERT(nvarchar(max), ?) IS NULL))
 AND (NombreSP = ? OR (NombreSP IS NULL AND ? IS NULL))
GROUP BY FechaCaptura
ORDER BY FechaCaptura DESC;"""

HISTORY_SQL = """WITH diarios AS (
      SELECT CONVERT(date,FechaCaptura) AS FechaCaptura, NombreSP,
        SUM(CONVERT(decimal(38,0),IO_Total)) /
          NULLIF(SUM(CONVERT(decimal(38,0),execution_count)),0) AS io_avg,
        SUM(CONVERT(decimal(38,4),CPU_Total_ms)) /
          NULLIF(SUM(CONVERT(decimal(38,0),execution_count)),0) AS cpu_avg
      FROM bd_binn.dbo.FullProcesos_2300
      GROUP BY CONVERT(date,FechaCaptura), NombreSP
    ), posiciones AS (
      SELECT FechaCaptura, NombreSP, io_avg, cpu_avg,
        ROW_NUMBER() OVER (PARTITION BY FechaCaptura ORDER BY io_avg DESC, NombreSP) AS pos,
        COUNT_BIG(*) OVER (PARTITION BY FechaCaptura) AS universo
      FROM diarios
    )
    SELECT FechaCaptura, io_avg, cpu_avg, pos, universo
    FROM posiciones
    WHERE (NombreSP = ? OR (NombreSP IS NULL AND ? IS NULL))
    ORDER BY FechaCaptura;"""


def build_connection_string(server, driver, user, password, trust, windows=None):
    server = server.strip()
    driver = driver.strip()
    user = user.strip()
    windows = IS_WINDOWS if windows is None else windows
    if not server or not driver:
        raise InvalidConfigError('Indica servidor y driver ODBC.')
    if not windows and not user:
        raise InvalidConfigError('Indica usuario SQL Server.')
    esc = lambda s: '{' + s.replace('}', '}}') + '}'
    auth = 'UID=' + esc(user) + ';PWD=' + esc(password) if user else 'Trusted_Connection=yes'
    return (
        'DRIVER=' + esc(driver) + ';SERVER=' + esc(server) + ';DATABASE=bd_binn;Encrypt=yes;'
        'TrustServerCertificate=' + ('yes' if trust else 'no') + ';' + auth
    )


def _translate_error(exc):
    message = str(exc)
    state = ''
    args = getattr(exc, 'args', ())
    if args and isinstance(args[0], str) and len(args[0]) == 5:
        state = args[0]
    lower = message.lower()
    if state in ('28000', '28P01') or 'login failed' in lower or 'authentication failed' in lower:
        return AuthenticationError(f'Autenticación fallida: {message}')
    if 'permission denied' in lower or 'permission was denied' in lower or 'no tiene permisos' in lower:
        return PermissionDeniedError(f'Permisos insuficientes: {message}')
    return QueryError(f'Error de SQL Server: {message}')


class SqlServerProvider(BaseProvider):
    id = 'sqlserver'
    name = 'SQL Server'
    dependency = 'pyodbc'
    extra = 'sqlserver'
    default_port = 1433
    object_label = 'Procedimiento'
    search_label = 'Buscar SP:'
    detail_title = 'Ranking interno por sentencia SQL'
    history_button_label = 'Historial del SP'
    history_title_prefix = 'Historial del SP'
    statement_history_title = 'Historial de sentencia SQL'
    statement_panel_label = 'Sentencia SQL completa (seleccione una fila)'
    missing_text = '—'
    supports_capture = True
    initial_capture_info = 'Filas históricas: — | Plan más antiguo: —'
    loading_capture_info = 'Consultando filas y antigüedad…'
    previous_key = 'prev_io_avg'
    detail_key_field = 'txt'

    @classmethod
    def _load_driver(cls):
        global pyodbc
        if pyodbc is None:
            try:
                import pyodbc as module
            except ImportError as exc:
                raise MissingDependencyError(
                    'No se encontró pyodbc. Instala el extra de SQL Server '
                    '(python -m pip install -e ".[sqlserver]").'
                ) from exc
            pyodbc = module
        return pyodbc

    @classmethod
    def default_settings(cls):
        return dict(DEFAULT_SETTINGS)

    @classmethod
    def sanitize_settings(cls, data):
        if not isinstance(data, dict):
            return cls.default_settings()
        return {
            k: data[k] if type(data.get(k)) is type(v) else v
            for k, v in DEFAULT_SETTINGS.items()
        }

    @classmethod
    def normalize_settings(cls, data):
        if not isinstance(data, dict):
            data = {}
        server = data.get('server') if isinstance(data.get('server'), str) else ''
        driver = data.get('driver') if isinstance(data.get('driver'), str) else ''
        user = data.get('user') if isinstance(data.get('user'), str) else ''
        trust = data.get('trust') if isinstance(data.get('trust'), bool) else False
        server = server.strip()
        driver = driver.strip()
        user = user.strip()
        if not server or not driver:
            raise InvalidConfigError('Indica servidor y driver ODBC.')
        if not IS_WINDOWS and not user:
            raise InvalidConfigError('Indica usuario SQL Server.')
        return {
            'server': server,
            'driver': driver,
            'user': user,
            'trust': trust,
        }

    @classmethod
    def connection_fields(cls, platform_name=None):
        windows = IS_WINDOWS if platform_name is None else platform_name.startswith('win')
        user_label = 'Usuario (vacío = Windows)' if windows else 'Usuario SQL Server'
        return [
            ConnectionField('server', 'Servidor'),
            ConnectionField('driver', 'Driver ODBC'),
            ConnectionField('user', user_label),
            ConnectionField('password', 'Contraseña', kind='password', secret=True),
            ConnectionField(
                'trust',
                'Confiar en certificado del servidor (solo si autorizado)',
                kind='checkbox',
            ),
        ]

    def display_target(self):
        return self.settings['server']

    def metrics(self):
        return (MetricOption('io_avg', 'IO/ejec.'),)

    def default_metric(self):
        return 'io_avg'

    def ranking_columns(self):
        return (
            ColumnSpec('execs', 'Ejecuciones', 110, 'e', 'integer'),
            ColumnSpec('io', 'IO total', 130, 'e', 'number'),
            ColumnSpec('io_avg', 'IO/ejec', 110, 'e', 'number'),
            ColumnSpec('cpu', 'CPU total (ms)', 130, 'e', 'number'),
            ColumnSpec('cpu_avg', 'CPU ms/ejec', 110, 'e', 'number'),
        )

    def detail_columns(self, metric_key):
        return (
            ColumnSpec('txt', 'Sentencia SQL', 390, 'w', 'sqltext'),
            ColumnSpec('execs', 'Ejecuciones', 100, 'e', 'integer'),
            ColumnSpec('io', 'IO total', 120, 'e', 'number'),
            ColumnSpec('cpu', 'CPU total (ms)', 120, 'e', 'number'),
            ColumnSpec('io_avg', 'IO/ejec.', 110, 'e', 'number'),
            ColumnSpec('cpu_avg', 'CPU ms/ejec.', 110, 'e', 'number'),
            ColumnSpec('prev_io_avg', 'IO/ejec. anterior', 130, 'e', 'number'),
            ColumnSpec('improvement', 'Mejora IO %', 110, 'e', 'percent'),
        )

    def statement_history_columns(self):
        return (
            ColumnSpec('FechaCaptura', 'Fecha captura', 220, 'w', 'text'),
            ColumnSpec('ejecuciones', 'Ejecuciones', 130, 'e', 'integer'),
            ColumnSpec('TotalIO', 'IO total', 180, 'e', 'number'),
            ColumnSpec('TotalCPUms', 'CPU total (ms)', 180, 'e', 'number'),
            ColumnSpec('PromedioIO', 'IO promedio', 180, 'e', 'number'),
            ColumnSpec('PromedioCPUms', 'CPU promedio (ms)', 180, 'e', 'number'),
        )

    def history_series(self, metric_key):
        return (
            HistorySeries('io_avg', 'IO promedio por ejecución', '#38bdf8'),
            HistorySeries('cpu_avg', 'CPU promedio por ejecución (ms)', '#fbbf24'),
            HistorySeries('pos', 'Posición histórica en ranking (IO/ejec.)', '#4ade80'),
        )

    def detail_compare_key(self, metric_key):
        return 'io_avg'

    def ranking_note(self, metric_key, source_key=None):
        return 'Ranking por IO/ejec.: #1 = mayor consumo. Huecos = SP sin datos; no equivalen a cero.'

    def ranking_csv_fields(self):
        return (
            'FechaCaptura', 'pos', 'prev_day', 'prev_pos', 'delta', 'universo',
            'nombre', 'io', 'cpu', 'execs', 'io_avg', 'cpu_avg',
        )

    def detail_csv_fields(self, metric_key):
        return (
            'NombreSP', 'FechaCaptura', 'prev_day', 'pos', 'prev_pos', 'delta', 'txt',
            'execs', 'io', 'cpu', 'io_avg', 'cpu_avg', 'prev_io_avg', 'improvement',
        )

    def statement_history_csv_fields(self):
        return (
            'NombreSP', 'TextoSQL', 'FechaCaptura', 'ejecuciones', 'TotalIO',
            'TotalCPUms', 'PromedioIO', 'PromedioCPUms',
        )

    def detail_csv_rows(self, selected, rows, metric_key):
        return [
            dict(r, NombreSP=selected['nombre'], FechaCaptura=selected['FechaCaptura'], prev_day=selected['prev_day'])
            for r in rows
        ]

    def statement_history_csv_rows(self, selected, detail_row, rows):
        name = selected.get('nombre')
        statement = detail_row.get('txt')
        return [dict(r, NombreSP=name, TextoSQL=statement) for r in rows]

    def _connection_string(self):
        return build_connection_string(
            self.settings['server'],
            self.settings['driver'],
            self.settings['user'],
            self.password,
            self.settings['trust'],
            windows=IS_WINDOWS,
        )

    def query(self, sql, params=()):
        driver = self._load_driver()
        try:
            with driver.connect(self._connection_string(), timeout=10, autocommit=True) as c:
                c.timeout = 180
                cur = c.cursor()
                cur.execute('SET DEADLOCK_PRIORITY LOW; SET LOCK_TIMEOUT 10000;')
                cur.execute(sql, *params)
                if cur.description is None:
                    return []
                names = [x[0] for x in cur.description]
                return [dict(zip(names, r)) for r in cur.fetchall()]
        except ProviderError:
            raise
        except Exception as exc:
            raise _translate_error(exc) from exc

    def test_connection(self):
        self.query('SELECT 1 AS ok')

    def list_capture_dates(self):
        rows = self.query(
            'SELECT DISTINCT CONVERT(date,FechaCaptura) AS FechaCaptura '
            'FROM dbo.FullProcesos_2300 ORDER BY FechaCaptura DESC'
        )
        return [as_date(r['FechaCaptura']) for r in rows]

    def fetch_ranking(self, day, metric_key, source_key=None):
        start, end = date_bounds(day)
        return self.query(DAILY_SQL, (start, end))

    def fetch_detail_day(self, selected, day, metric_key):
        start, end = date_bounds(day)
        target = selected.get('nombre')
        return self.query(DETAIL_SQL, (start, end, target, target))

    def fetch_history(self, selected, metric_key):
        target = selected.get('nombre')
        return self.query(HISTORY_SQL, (target, target))

    def fetch_statement_history(self, selected, detail_row):
        name = selected.get('nombre')
        statement = detail_row.get('txt')
        return self.query(STATEMENT_HISTORY_SQL, (statement, statement, name, name))

    def fetch_capture_info(self, day):
        try:
            total = self.query(
                "SELECT SUM(CONVERT(bigint,rows)) AS total FROM bd_binn.sys.partitions "
                "WHERE object_id=OBJECT_ID('bd_binn.dbo.FullProcesos_2300') AND index_id IN (0,1)"
            )[0]['total']
            if total is None:
                raise ValueError('Sin metadatos de filas')
            total_text = f'{total:,}'.replace(',', '.') + ' aprox.'
        except Exception:
            total_text = '—'
        try:
            columns = self.query(
                "SELECT name FROM bd_binn.sys.columns "
                "WHERE object_id=OBJECT_ID('bd_binn.dbo.FullProcesos_2300')"
            )
            names = {r['name'].lower(): r['name'] for r in columns}
            col = next(
                (
                    names[k]
                    for k in (
                        'creation_time',
                        'fechacargaplan',
                        'fecha_carga_plan',
                        'plan_creation_time',
                        'fechacreacionplan',
                        'fecha_creacion_plan',
                    )
                    if k in names
                ),
                None,
            )
            start, _ = date_bounds(day)
            age_expr = (
                'CAST(NULL AS bigint)'
                if col is None
                else 'MAX(CASE WHEN ' + '[' + col.replace(']', ']]') + ']' + ' <= FechaCaptura THEN '
                'DATEDIFF_BIG(second, [' + col.replace(']', ']]') + '], FechaCaptura) END)'
            )
            row = self.query(
                'SELECT COUNT_BIG(*) AS filas, ' + age_expr + ' AS edad '
                'FROM bd_binn.dbo.FullProcesos_2300 WHERE FechaCaptura >= ? AND FechaCaptura < ?',
                (start, start + timedelta(days=1)),
            )[0]
            age = row['edad']
            age_text = (
                'Sin columna de creación'
                if col is None
                else '—'
                if age is None
                else f'{age // 3600} h {(age % 3600) // 60:02d} min'
            )
            day_text = f"{row['filas']:,}".replace(',', '.')
        except Exception:
            age_text = 'No disponible'
            day_text = '—'
        return f'Histórico: {total_text} | Filas día: {day_text} | Plan más antiguo: {age_text}'

    def capture(self):
        rows = self.query('EXEC dbo.CapturaFullProcesos')
        count = rows[0].get('FilasCapturadas') if rows else None
        return f'Captura ejecutada: {count} filas' if count is not None else 'Captura ejecutada.'
