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

DEFAULT_SETTINGS = dict(host='localhost', port=5432, database='', user='', sslmode='prefer')
SSLMODES = ('disable', 'allow', 'prefer', 'require', 'verify-ca', 'verify-full')
METRICS = ('time_avg_ms', 'blocks_avg')

psycopg = None
dict_row = None

LIST_DATES_SQL = """
SELECT DISTINCT fecha_captura::date AS "FechaCaptura"
FROM rankingdba.fullprocesos
ORDER BY 1 DESC
"""

RANKING_SQL_TEMPLATE = """
SELECT huella AS clave,
       huella,
       regexp_replace(COALESCE(MIN(sentencia), ''), '[[:space:]]+', ' ', 'g') AS nombre,
       SUM(llamadas) AS execs,
       SUM(bloques_compartidos_total) AS blocks,
       SUM(bloques_compartidos_total)::double precision / NULLIF(SUM(llamadas),0) AS blocks_avg,
       SUM(tiempo_total_ms) AS time_total_ms,
       SUM(tiempo_total_ms) / NULLIF(SUM(llamadas),0) AS time_avg_ms,
       SUM(filas) AS rows_total
FROM rankingdba.fullprocesos
WHERE fecha_captura >= %s AND fecha_captura < %s
GROUP BY huella
ORDER BY {order} DESC NULLS LAST, clave
"""

DETAIL_SQL_TEMPLATE = """
SELECT huella,
       base_datos,
       usuario,
       huella || '|' || COALESCE(base_datos, '') || '|' || COALESCE(usuario, '') || '|' ||
           md5(COALESCE(sentencia, '')) AS detail_key,
       COALESCE(base_datos, '(sin base)') || ' / ' || COALESCE(usuario, '(sin usuario)') AS origen,
       sentencia AS txt,
       SUM(llamadas) AS execs,
       SUM(bloques_compartidos_total) AS blocks,
       SUM(bloques_compartidos_total)::double precision / NULLIF(SUM(llamadas),0) AS blocks_avg,
       SUM(tiempo_total_ms) AS time_total_ms,
       SUM(tiempo_total_ms) / NULLIF(SUM(llamadas),0) AS time_avg_ms
FROM rankingdba.fullprocesos
WHERE fecha_captura >= %s AND fecha_captura < %s AND huella = %s
GROUP BY huella, base_datos, usuario, sentencia
ORDER BY {order} DESC NULLS LAST, origen
"""

HISTORY_SQL_TEMPLATE = """
WITH diarios AS (
    SELECT fecha_captura::date AS "FechaCaptura", huella,
           SUM(tiempo_total_ms) / NULLIF(SUM(llamadas),0) AS time_avg_ms,
           SUM(bloques_compartidos_total)::double precision / NULLIF(SUM(llamadas),0) AS blocks_avg
    FROM rankingdba.fullprocesos
    GROUP BY fecha_captura::date, huella
), posiciones AS (
    SELECT "FechaCaptura", huella, time_avg_ms, blocks_avg,
           ROW_NUMBER() OVER (
               PARTITION BY "FechaCaptura"
               ORDER BY {order} DESC NULLS LAST, huella
           ) AS pos,
           COUNT(*) OVER (PARTITION BY "FechaCaptura") AS universo
    FROM diarios
)
SELECT "FechaCaptura", time_avg_ms, blocks_avg, pos, universo
FROM posiciones
WHERE huella = %s
ORDER BY "FechaCaptura"
"""

STATEMENT_HISTORY_SQL = """
SELECT fecha_captura AS "FechaCaptura",
       SUM(llamadas) AS ejecuciones,
       SUM(bloques_compartidos_total) AS "TotalBloques",
       SUM(tiempo_total_ms) AS "TotalTiempoMs",
       SUM(bloques_compartidos_total)::double precision / NULLIF(SUM(llamadas),0) AS "PromedioBloques",
       SUM(tiempo_total_ms) / NULLIF(SUM(llamadas),0) AS "PromedioTiempoMs"
FROM rankingdba.fullprocesos
WHERE huella = %s
  AND base_datos IS NOT DISTINCT FROM %s
  AND usuario IS NOT DISTINCT FROM %s
  AND sentencia IS NOT DISTINCT FROM %s
GROUP BY fecha_captura
ORDER BY fecha_captura DESC
"""


def build_connect_kwargs(settings, password=''):
    kwargs = {
        'host': settings['host'],
        'port': settings['port'],
        'dbname': settings['database'],
        'user': settings['user'],
        'sslmode': settings['sslmode'],
        'connect_timeout': 10,
        'application_name': 'RankingDBA',
    }
    if password:
        kwargs['password'] = password
    return kwargs


def _translate_error(exc):
    message = str(exc)
    state = getattr(exc, 'sqlstate', None) or getattr(exc, 'pgcode', None) or ''
    lower = message.lower()
    if state in ('28P01', '28000') or 'password authentication failed' in lower or 'authentication failed' in lower:
        return AuthenticationError(f'Autenticación fallida: {message}')
    if state == '42501' or 'permission denied' in lower or 'insufficient privilege' in lower:
        return PermissionDeniedError(f'Permisos insuficientes: {message}')
    if state == '3D000':
        return InvalidConfigError(f'Base de datos no encontrada: {message}')
    if state == '42P01':
        if 'pg_stat_statements' in lower:
            return MissingDependencyError(
                'pg_stat_statements no está disponible. Instala y habilita la extensión '
                'antes de capturar; consulta docs/postgresql.md.'
            )
        if 'fullprocesos' in lower:
            return QueryError(
                'No se encontró rankingdba.fullprocesos. Ejecuta los scripts de PostgreSQL '
                'en Scripts_SQL/PostgreSQL/ (01 a 06).'
            )
    if state == '42883' and 'capturar_fullprocesos' in lower:
        return QueryError(
            'No se encontró la función rankingdba.capturar_fullprocesos(). '
            'Ejecuta Scripts_SQL/PostgreSQL/04_Funcion_captura.sql.'
        )
    return QueryError(f'Error de PostgreSQL: {message}')


def _order_alias(metric_key):
    return metric_key if metric_key in METRICS else 'time_avg_ms'


class PostgresProvider(BaseProvider):
    id = 'postgresql'
    name = 'PostgreSQL'
    dependency = 'psycopg'
    extra = 'postgresql'
    default_port = 5432
    object_label = 'Sentencia SQL'
    search_label = 'Buscar sentencia:'
    detail_title = 'Detalle de la sentencia por base y usuario'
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

    @classmethod
    def _load_driver(cls):
        global psycopg, dict_row
        if psycopg is None:
            try:
                import psycopg as module
                from psycopg.rows import dict_row as row_factory
            except ImportError as exc:
                raise MissingDependencyError(
                    'No se encontró psycopg. Instala el extra de PostgreSQL '
                    '(python -m pip install -e ".[postgresql]").'
                ) from exc
            psycopg = module
            dict_row = row_factory
        return psycopg

    @classmethod
    def default_settings(cls):
        return dict(DEFAULT_SETTINGS)

    @classmethod
    def sanitize_settings(cls, data):
        if not isinstance(data, dict):
            data = {}
        result = {}
        for key in ('host', 'database', 'user'):
            value = data.get(key)
            result[key] = value if isinstance(value, str) else DEFAULT_SETTINGS[key]
        sslmode = data.get('sslmode')
        result['sslmode'] = sslmode if isinstance(sslmode, str) and sslmode in SSLMODES else DEFAULT_SETTINGS['sslmode']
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
        sslmode = data.get('sslmode') if isinstance(data.get('sslmode'), str) else DEFAULT_SETTINGS['sslmode']
        host = host.strip()
        database = database.strip()
        user = user.strip()
        sslmode = sslmode.strip().lower()
        if not host:
            raise InvalidConfigError('Indica host PostgreSQL.')
        if not database:
            raise InvalidConfigError('Indica base de datos PostgreSQL.')
        if not user:
            raise InvalidConfigError('Indica usuario PostgreSQL.')
        if sslmode not in SSLMODES:
            raise InvalidConfigError('Modo SSL no válido para PostgreSQL.')
        raw_port = data.get('port', DEFAULT_SETTINGS['port'])
        if isinstance(raw_port, str):
            raw_port = raw_port.strip()
            if not raw_port.isdigit():
                raise InvalidConfigError('Puerto PostgreSQL no válido.')
            raw_port = int(raw_port)
        if type(raw_port) is not int or not (1 <= raw_port <= 65535):
            raise InvalidConfigError('Puerto PostgreSQL no válido.')
        return {
            'host': host,
            'port': raw_port,
            'database': database,
            'user': user,
            'sslmode': sslmode,
        }

    @classmethod
    def connection_fields(cls, platform_name=None):
        return [
            ConnectionField('host', 'Host'),
            ConnectionField('port', 'Puerto', kind='int', width=10),
            ConnectionField('database', 'Base de datos'),
            ConnectionField('user', 'Usuario'),
            ConnectionField('password', 'Contraseña', kind='password', secret=True),
            ConnectionField('sslmode', 'Modo SSL', kind='choice', choices=SSLMODES),
        ]

    def display_target(self):
        return f"{self.settings['host']}:{self.settings['port']}/{self.settings['database']}"

    def metrics(self):
        return (
            MetricOption('time_avg_ms', 'Tiempo/ejec. (ms)'),
            MetricOption('blocks_avg', 'Bloques/ejec.'),
        )

    def default_metric(self):
        return 'time_avg_ms'

    def ranking_columns(self):
        return (
            ColumnSpec('execs', 'Ejecuciones', 110, 'e', 'integer'),
            ColumnSpec('blocks', 'Bloques compartidos', 150, 'e', 'number'),
            ColumnSpec('blocks_avg', 'Bloques/ejec.', 120, 'e', 'number'),
            ColumnSpec('time_total_ms', 'Tiempo total (ms)', 150, 'e', 'number'),
            ColumnSpec('time_avg_ms', 'Tiempo/ejec. (ms)', 140, 'e', 'number'),
        )

    def detail_columns(self, metric_key):
        metric_key = _order_alias(metric_key)
        if metric_key == 'blocks_avg':
            previous_title = 'Bloques/ejec. anterior'
            improvement_title = 'Mejora bloques %'
        else:
            previous_title = 'Tiempo/ejec. anterior (ms)'
            improvement_title = 'Mejora tiempo %'
        return (
            ColumnSpec('origen', 'Base / usuario', 230, 'w', 'text'),
            ColumnSpec('execs', 'Ejecuciones', 100, 'e', 'integer'),
            ColumnSpec('blocks', 'Bloques compartidos', 150, 'e', 'number'),
            ColumnSpec('blocks_avg', 'Bloques/ejec.', 120, 'e', 'number'),
            ColumnSpec('time_total_ms', 'Tiempo total (ms)', 150, 'e', 'number'),
            ColumnSpec('time_avg_ms', 'Tiempo/ejec. (ms)', 140, 'e', 'number'),
            ColumnSpec('prev_metric', previous_title, 150, 'e', 'number'),
            ColumnSpec('improvement', improvement_title, 120, 'e', 'percent'),
        )

    def statement_history_columns(self):
        return (
            ColumnSpec('FechaCaptura', 'Fecha captura', 220, 'w', 'text'),
            ColumnSpec('ejecuciones', 'Ejecuciones', 130, 'e', 'integer'),
            ColumnSpec('TotalBloques', 'Bloques compartidos', 170, 'e', 'number'),
            ColumnSpec('TotalTiempoMs', 'Tiempo total (ms)', 170, 'e', 'number'),
            ColumnSpec('PromedioBloques', 'Bloques promedio', 170, 'e', 'number'),
            ColumnSpec('PromedioTiempoMs', 'Tiempo promedio (ms)', 170, 'e', 'number'),
        )

    def history_series(self, metric_key):
        label = next((m.label for m in self.metrics() if m.key == _order_alias(metric_key)), 'Tiempo/ejec. (ms)')
        return (
            HistorySeries('time_avg_ms', 'Tiempo promedio por ejecución (ms)', '#38bdf8'),
            HistorySeries('blocks_avg', 'Bloques compartidos promedio por ejecución', '#a78bfa'),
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
            'nombre', 'clave', 'huella', 'execs', 'blocks', 'blocks_avg',
            'time_total_ms', 'time_avg_ms', 'rows_total',
        )

    def detail_csv_fields(self, metric_key):
        return (
            'Nombre', 'FechaCaptura', 'prev_day', 'pos', 'prev_pos', 'delta',
            'detail_key', 'origen', 'base_datos', 'usuario', 'txt', 'execs',
            'blocks', 'blocks_avg', 'time_total_ms', 'time_avg_ms', 'prev_metric',
            'improvement',
        )

    def statement_history_csv_fields(self):
        return (
            'Objeto', 'TextoSQL', 'FechaCaptura', 'ejecuciones', 'TotalBloques',
            'TotalTiempoMs', 'PromedioBloques', 'PromedioTiempoMs',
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
        kwargs = build_connect_kwargs(self.settings, self.password)
        try:
            with driver.connect(**kwargs, autocommit=True) as conn:
                with conn.cursor(row_factory=dict_row) as cur:
                    cur.execute(sql, params)
                    if cur.description is None:
                        return []
                    return [dict(row) for row in cur.fetchall()]
        except ProviderError:
            raise
        except Exception as exc:
            raise _translate_error(exc) from exc

    def test_connection(self):
        self.query('SELECT 1 AS ok')

    def list_capture_dates(self):
        rows = self.query(LIST_DATES_SQL)
        return [as_date(r['FechaCaptura']) for r in rows]

    def fetch_ranking(self, day, metric_key, source_key=None):
        start, end = date_bounds(day)
        sql = RANKING_SQL_TEMPLATE.format(order=_order_alias(metric_key))
        return self.query(sql, (start, end))

    def fetch_detail_day(self, selected, day, metric_key):
        start, end = date_bounds(day)
        sql = DETAIL_SQL_TEMPLATE.format(order=_order_alias(metric_key))
        return self.query(sql, (start, end, selected.get('clave')))

    def fetch_history(self, selected, metric_key):
        sql = HISTORY_SQL_TEMPLATE.format(order=_order_alias(metric_key))
        return self.query(sql, (selected.get('clave'),))

    def fetch_statement_history(self, selected, detail_row):
        return self.query(
            STATEMENT_HISTORY_SQL,
            (
                detail_row.get('huella', selected.get('clave')),
                detail_row.get('base_datos'),
                detail_row.get('usuario'),
                detail_row.get('txt'),
            ),
        )

    def fetch_capture_info(self, day):
        try:
            row = self.query(
                "SELECT reltuples::bigint AS total FROM pg_class c "
                "JOIN pg_namespace n ON n.oid=c.relnamespace "
                "WHERE n.nspname='rankingdba' AND c.relname='fullprocesos'"
            )
            total = row[0]['total'] if row else None
            if total is None or total < 0:
                total_text = '—'
            else:
                total_text = f'{total:,}'.replace(',', '.') + ' aprox.'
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
        row = self.query(
            "SELECT to_regclass('public.pg_stat_statements') IS NOT NULL AS disponible"
        )
        if not row or not row[0].get('disponible'):
            raise MissingDependencyError(
                'pg_stat_statements no está disponible. Instala y habilita la extensión '
                'antes de capturar; consulta docs/postgresql.md.'
            )
        rows = self.query('SELECT rankingdba.capturar_fullprocesos() AS filas')
        count = rows[0].get('filas') if rows else None
        return f'Captura ejecutada: {count} filas' if count is not None else 'Captura ejecutada.'
