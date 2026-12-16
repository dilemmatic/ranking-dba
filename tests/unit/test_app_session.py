import queue

import pytest

from rankingdba import app as app_module
from rankingdba import capture as capture_module
from rankingdba.app import App
from rankingdba.config import default_config, save_config
from rankingdba.models import format_value
from rankingdba.providers.registry import PROVIDERS, get_provider_class


class DummyStatus:
    def __init__(self):
        self.values = []

    def set(self, value):
        self.values.append(value)


class DummyRoot:
    def __init__(self):
        self.after_calls = []

    def after(self, delay, callback):
        self.after_calls.append((delay, callback))


class DummyProvider:
    name = 'Proveedor de prueba'


def make_app_stub(session_id=2, busy=True):
    app = object.__new__(App)
    app.session_id = session_id
    app.busy = busy
    app.q = queue.Queue()
    app.status = DummyStatus()
    app.root = DummyRoot()
    app.provider = DummyProvider()
    app.rows = []
    app.visible = []
    return app


def test_registry_exposes_implemented_providers():
    assert [cls.id for cls in PROVIDERS] == ['sqlserver', 'postgresql', 'mysql', 'mariadb', 'oracle']
    assert get_provider_class('sqlserver').name == 'SQL Server'
    assert get_provider_class('postgresql').name == 'PostgreSQL'
    assert get_provider_class('mysql').name == 'MySQL'
    assert get_provider_class('mariadb').name == 'MariaDB'
    assert get_provider_class('oracle').name == 'Oracle'


def test_format_value_keeps_missing_distinct_from_zero():
    assert format_value(None, 'number', 'N/D') == 'N/D'
    assert format_value(0, 'number', 'N/D') == '0.00'
    assert format_value(None, 'number', '—') == '—'
    assert format_value(1234, 'integer', 'N/D') == '1,234'
    assert format_value(12.5, 'percent', 'N/D') == '+12.50%'
    assert format_value('SELECT\n 1', 'sqltext', 'N/D') == 'SELECT 1'


def test_poll_discards_results_from_previous_session():
    app = make_app_stub(session_id=2, busy=True)
    app.q.put((1, 'rows', ([{'nombre': 'respuesta vieja'}], 'info vieja')))

    app.poll()

    assert app.rows == []
    assert app.visible == []
    assert app.busy is True
    assert app.status.values == []
    assert app.root.after_calls == [(100, app.poll)]


def test_poll_handles_error_for_current_session(monkeypatch):
    app = make_app_stub(session_id=2, busy=True)
    errors = []
    monkeypatch.setattr(app_module.messagebox, 'showerror', lambda title, message: errors.append((title, message)))
    app.q.put((2, 'error', ('falló la consulta', None)))

    app.poll()

    assert app.busy is False
    assert app.status.values == ['Error']
    assert errors == [('Proveedor de prueba', 'falló la consulta')]


def test_run_tags_worker_result_with_session_id(monkeypatch):
    app = make_app_stub(session_id=7, busy=False)

    class InlineThread:
        def __init__(self, target, daemon):
            self.target = target

        def start(self):
            self.target()

    monkeypatch.setattr(app_module.threading, 'Thread', InlineThread)
    assert app.run('detail', lambda: 'resultado') is True
    assert app.busy is True
    assert app.q.get_nowait() == (7, 'detail', 'resultado')


def test_source_change_updates_source_and_labels_when_idle():
    from rankingdba.models import RankingSource

    class FakeProvider:
        def ranking_sources(self):
            return (
                RankingSource('digest', 'Sentencia/digest', 'Sentencia SQL', 'Buscar sentencia:'),
                RankingSource('programa', 'Programa almacenado', 'Programa almacenado', 'Buscar programa:'),
            )

        def object_label_for_source(self, source):
            return next(s.object_label for s in self.ranking_sources() if s.key == source)

        def search_label_for_source(self, source):
            return next(s.search_label for s in self.ranking_sources() if s.key == source)

    class FakeVar:
        def __init__(self, value):
            self.value = value

        def get(self):
            return self.value

        def set(self, value):
            self.value = value

    class FakeLabel:
        def __init__(self):
            self.text = ''

        def configure(self, text=None):
            self.text = text

    class FakeTree:
        def __init__(self):
            self.heading_text = ''

        def heading(self, key, text=None):
            self.heading_text = text

    app = object.__new__(App)
    app.busy = False
    app.provider = FakeProvider()
    app.rank_source = 'digest'
    app.source_var = FakeVar('Programa almacenado')
    app.search_label = FakeLabel()
    app.tree = FakeTree()
    app.history_cache = {'x': 1}
    app.rows = [{'nombre': 'x'}]
    app.visible = [{'nombre': 'x'}]
    app.page = 3
    app.dates = []
    app.render = lambda: app.__dict__.setdefault('rendered', True)
    app._on_source_change()
    assert app.rank_source == 'programa'
    assert app.tree.heading_text == 'Programa almacenado'
    assert app.search_label.text == 'Buscar programa:'
    assert app.history_cache == {}
    assert app.rows == []
    assert app.visible == []
    assert app.page == 0
    assert app.rendered is True


def test_metric_change_is_deferred_while_busy():
    from rankingdba.providers.postgresql import PostgresProvider

    class FakeVar:
        def __init__(self, value):
            self.value = value

        def get(self):
            return self.value

        def set(self, value):
            self.value = value

    app = object.__new__(App)
    app.busy = True
    app.provider = PostgresProvider({
        'host': 'pg.example',
        'port': 5432,
        'database': 'metrics',
        'user': 'reader',
        'sslmode': 'prefer',
    })
    app.rank_metric = 'time_avg_ms'
    app.metric_var = FakeVar('Bloques/ejec.')
    app._on_metric_change()
    assert app.rank_metric == 'time_avg_ms'
    assert app.metric_var.get() == 'Tiempo/ejec. (ms)'


def test_capture_cli_requires_provider():
    with pytest.raises(SystemExit):
        capture_module.parse_args([])


def test_capture_cli_reads_profile_without_storing_password(monkeypatch, tmp_path, capsys):
    path = tmp_path / 'connection.json'
    config = default_config()
    config['provider'] = 'postgresql'
    config['providers']['postgresql'] = {
        'host': 'pg.example',
        'port': 5432,
        'database': 'metrics',
        'user': 'reader',
        'sslmode': 'require',
    }
    save_config(config, path)
    created = []

    class FakeProvider:
        id = 'postgresql'
        name = 'PostgreSQL'

        @classmethod
        def normalize_settings(cls, data):
            return dict(data)

        @classmethod
        def check_available(cls):
            return None

        def __init__(self, settings, password):
            created.append((settings, password))

        def test_connection(self):
            return None

        def capture(self):
            return 'Captura ejecutada: 5 filas'

    monkeypatch.setattr(capture_module, 'get_provider_class', lambda provider_id: FakeProvider)
    result = capture_module.run_capture(
        'postgresql',
        password='secreta',
        config_file=path,
    )
    assert result == 'Captura ejecutada: 5 filas'
    assert created == [({
        'host': 'pg.example',
        'port': 5432,
        'database': 'metrics',
        'user': 'reader',
        'sslmode': 'require',
    }, 'secreta')]

    monkeypatch.setattr(capture_module, 'get_provider_class', lambda provider_id: FakeProvider)
    monkeypatch.setattr(capture_module.getpass, 'getpass', lambda prompt='': 'secreta')
    assert capture_module.main(['--provider', 'postgresql', '--config', str(path)]) == 0
    assert 'Captura ejecutada: 5 filas' in capsys.readouterr().out
