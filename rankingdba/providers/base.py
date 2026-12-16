from abc import ABC, abstractmethod
from datetime import datetime, time, timedelta

from ..models import ColumnSpec, ConnectionField, HistorySeries, MetricOption, RankingSource


class ProviderError(Exception):
    pass


class MissingDependencyError(ProviderError):
    pass


class AuthenticationError(ProviderError):
    pass


class PermissionDeniedError(ProviderError):
    pass


class InvalidConfigError(ProviderError, ValueError):
    pass


class QueryError(ProviderError):
    pass


def date_bounds(day):
    start = datetime.combine(day, time.min)
    return start, start + timedelta(days=1)


def as_date(value):
    if isinstance(value, datetime):
        return value.date()
    return value


class BaseProvider(ABC):
    id = ''
    name = ''
    dependency = ''
    extra = ''
    default_port = None
    object_label = 'Objeto'
    search_label = 'Buscar:'
    detail_title = 'Detalle'
    history_button_label = 'Historial'
    history_title_prefix = 'Historial'
    statement_history_title = 'Historial de sentencia SQL'
    statement_panel_label = 'Sentencia SQL completa (seleccione una fila)'
    missing_text = 'N/D'
    supports_capture = False
    initial_capture_info = 'Filas históricas: — | Plan más antiguo: N/D'
    loading_capture_info = 'Consultando filas…'
    previous_key = 'prev_metric'
    detail_key_field = 'txt'

    def __init__(self, settings, password='', secrets=None):
        self.settings = self.normalize_settings(settings)
        if secrets is None:
            self.secrets = {'password': password} if password else {}
        else:
            self.secrets = {key: str(value) for key, value in secrets.items() if value}
            if password and 'password' not in self.secrets:
                self.secrets['password'] = password
        self.password = self.secrets.get('password', '')

    @classmethod
    def check_available(cls):
        cls._load_driver()

    @classmethod
    @abstractmethod
    def _load_driver(cls):
        raise NotImplementedError

    @classmethod
    @abstractmethod
    def default_settings(cls):
        raise NotImplementedError

    @classmethod
    @abstractmethod
    def sanitize_settings(cls, data):
        raise NotImplementedError

    @classmethod
    @abstractmethod
    def normalize_settings(cls, data):
        raise NotImplementedError

    @classmethod
    @abstractmethod
    def connection_fields(cls, platform_name=None):
        raise NotImplementedError

    @abstractmethod
    def display_target(self):
        raise NotImplementedError

    @abstractmethod
    def metrics(self):
        raise NotImplementedError

    @abstractmethod
    def default_metric(self):
        raise NotImplementedError

    def ranking_sources(self):
        return (RankingSource('default', self.object_label, self.object_label, self.search_label),)

    def default_source(self):
        return self.ranking_sources()[0].key

    def object_label_for_source(self, source_key):
        for source in self.ranking_sources():
            if source.key == source_key:
                return source.object_label
        return self.object_label

    def search_label_for_source(self, source_key):
        for source in self.ranking_sources():
            if source.key == source_key:
                return source.search_label
        return self.search_label

    @abstractmethod
    def ranking_columns(self):
        raise NotImplementedError

    @abstractmethod
    def detail_columns(self, metric_key):
        raise NotImplementedError

    @abstractmethod
    def statement_history_columns(self):
        raise NotImplementedError

    @abstractmethod
    def history_series(self, metric_key):
        raise NotImplementedError

    @abstractmethod
    def detail_compare_key(self, metric_key):
        raise NotImplementedError

    @abstractmethod
    def ranking_note(self, metric_key, source_key=None):
        raise NotImplementedError

    @abstractmethod
    def ranking_csv_fields(self):
        raise NotImplementedError

    @abstractmethod
    def detail_csv_fields(self, metric_key):
        raise NotImplementedError

    @abstractmethod
    def statement_history_csv_fields(self):
        raise NotImplementedError

    @abstractmethod
    def detail_csv_rows(self, selected, rows, metric_key):
        raise NotImplementedError

    @abstractmethod
    def statement_history_csv_rows(self, selected, detail_row, rows):
        raise NotImplementedError

    @abstractmethod
    def test_connection(self):
        raise NotImplementedError

    @abstractmethod
    def list_capture_dates(self):
        raise NotImplementedError

    @abstractmethod
    def fetch_ranking(self, day, metric_key, source_key=None):
        raise NotImplementedError

    @abstractmethod
    def fetch_detail_day(self, selected, day, metric_key):
        raise NotImplementedError

    @abstractmethod
    def fetch_history(self, selected, metric_key):
        raise NotImplementedError

    @abstractmethod
    def fetch_statement_history(self, selected, detail_row):
        raise NotImplementedError

    @abstractmethod
    def fetch_capture_info(self, day):
        raise NotImplementedError

    @abstractmethod
    def capture(self):
        raise NotImplementedError
