import time
import tkinter as tk
from datetime import date

import pytest

from rankingdba import app as app_module
from rankingdba.app import App
from rankingdba.config import default_config
from rankingdba.providers.base import MissingDependencyError
from rankingdba.providers.mariadb import MariaDBProvider
from rankingdba.providers.mysql import MySQLProvider
from rankingdba.providers.postgresql import PostgresProvider
from rankingdba.providers.sqlserver import SqlServerProvider
from rankingdba.ui.connection import ConnectionDialog

pytestmark = pytest.mark.ui


@pytest.fixture
def tk_root():
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f'Tk no disponible: {exc}')
    root.withdraw()
    yield root
    try:
        root.destroy()
    except tk.TclError:
        pass


def wait_until(root, predicate, timeout=5):
    deadline = time.time() + timeout
    while time.time() < deadline:
        root.update()
        if predicate():
            return
        time.sleep(0.02)
    raise AssertionError('Tiempo de espera agotado esperando evento de interfaz')


def valid_sqlserver():
    return SqlServerProvider({
        'server': 'sql.example',
        'driver': 'ODBC Driver 18 for SQL Server',
        'user': 'reader',
        'trust': False,
    }, 'secret')


def valid_postgres():
    return PostgresProvider({
        'host': 'pg.example',
        'port': 5432,
        'database': 'metrics',
        'user': 'reader',
        'sslmode': 'prefer',
    }, 'secret')


def test_connection_dialog_lists_all_providers_and_dynamic_fields(tk_root):
    dialog = ConnectionDialog(tk_root, default_config(), on_success=lambda *a: None)
    tk_root.update_idletasks()
    assert dialog.provider_combo['values'] == (
        'SQL Server', 'PostgreSQL', 'MySQL', 'MariaDB', 'Oracle',
    )
    expected = {
        'SQL Server': ['server', 'driver', 'user', 'password', 'trust'],
        'PostgreSQL': ['host', 'port', 'database', 'user', 'password', 'sslmode'],
        'MySQL': ['host', 'port', 'database', 'user', 'password', 'ssl_mode', 'ssl_ca'],
        'MariaDB': ['host', 'port', 'database', 'user', 'password', 'ssl_mode', 'ssl_ca'],
        'Oracle': [
            'host', 'port', 'service_name', 'user', 'password',
            'use_tcps', 'wallet_location', 'wallet_password',
        ],
    }
    for label, fields in expected.items():
        dialog.provider_var.set(label)
        dialog._on_provider_change()
        tk_root.update_idletasks()
        assert list(dialog.fields) == fields
        assert dialog.fields['password'][0].secret is True
    dialog.cancel()


def test_dialog_missing_dependency_disables_connect_until_other_provider(tk_root, monkeypatch):
    def missing(cls):
        raise MissingDependencyError('Falta un driver de prueba')

    monkeypatch.setattr(SqlServerProvider, 'check_available', classmethod(missing))
    monkeypatch.setattr(PostgresProvider, 'check_available', classmethod(lambda cls: None))
    dialog = ConnectionDialog(tk_root, default_config(), on_success=lambda *a: None)
    tk_root.update_idletasks()
    assert str(dialog.connect_btn['state']) == 'disabled'
    assert 'Falta un driver de prueba' in dialog.dep_var.get()

    dialog.provider_var.set('PostgreSQL')
    dialog._on_provider_change()
    tk_root.update_idletasks()
    assert str(dialog.connect_btn['state']) == 'normal'
    assert dialog.dep_var.get() == ''
    dialog.cancel()


def test_dialog_cancel_invokes_callback_without_connecting(tk_root):
    calls = []
    dialog = ConnectionDialog(
        tk_root,
        default_config(),
        on_success=lambda *args: calls.append(('success', args)),
        on_cancel=lambda: calls.append(('cancel',)),
    )
    tk_root.update_idletasks()
    dialog.cancel()
    assert calls == [('cancel',)]
    assert dialog.closed is True


def test_dialog_success_tests_connection_in_background(tk_root, monkeypatch):
    monkeypatch.setattr(SqlServerProvider, 'check_available', classmethod(lambda cls: None))
    monkeypatch.setattr(SqlServerProvider, 'test_connection', lambda self: None)
    monkeypatch.setattr(
        SqlServerProvider,
        'list_capture_dates',
        lambda self: [date(2026, 12, 16)],
    )
    config = default_config()
    config['providers']['sqlserver'] = {
        'server': 'sqlhost',
        'driver': 'ODBC Driver 18 for SQL Server',
        'user': 'reader',
        'trust': False,
    }
    result = {}
    dialog = ConnectionDialog(
        tk_root,
        config,
        on_success=lambda provider, dates: result.update(provider=provider, dates=dates),
    )
    tk_root.update_idletasks()
    assert dialog.fields['server'][1].get() == 'sqlhost'
    assert dialog.fields['password'][1].get() == ''
    dialog.fields['password'][1].set('secret')
    dialog.connect()
    wait_until(tk_root, lambda: 'provider' in result)
    assert isinstance(result['provider'], SqlServerProvider)
    assert result['provider'].password == 'secret'
    assert result['dates'] == [date(2026, 12, 16)]
    assert dialog.closed is True


def test_apply_connection_closes_windows_resets_state_and_updates_sources(tk_root, tmp_path):
    config_file = tmp_path / 'connection.json'
    app = App(
        tk_root,
        valid_postgres(),
        [],
        config=default_config(),
        config_file=config_file,
    )
    tk_root.update()
    window = tk.Toplevel(tk_root)
    app._track_window(window)
    app.rows = [{'nombre': 'viejo'}]
    app.visible = [{'nombre': 'viejo'}]
    app.page = 2
    old_session = app.session_id

    app.apply_connection(valid_sqlserver(), [])
    tk_root.update()
    assert app.session_id == old_session + 1
    assert not window.winfo_exists()
    assert app.rows == []
    assert app.visible == []
    assert app.page == 0
    assert tk_root.title() == 'RankingDBA v1.1.0 — sql.example'
    assert app.tree.heading('nombre')['text'] == 'Procedimiento'
    assert app.search_label.cget('text') == 'Buscar SP:'
    assert app.metric_combo.winfo_manager() == ''
    assert app.source_combo.winfo_manager() == ''

    mysql = MySQLProvider({
        'host': 'mysql.example',
        'port': 3306,
        'database': 'rankingdba',
        'user': 'reader',
        'ssl_mode': 'disabled',
        'ssl_ca': '',
    }, 'secret')
    mysql.server_info['program_table_exists'] = True
    app.apply_connection(mysql, [])
    tk_root.update()
    assert app.tree.heading('nombre')['text'] == 'Sentencia SQL'
    assert app.source_combo.winfo_manager() == 'pack'
    assert app.source_combo['values'] == ('Sentencia/digest', 'Programa almacenado')
    app.source_var.set('Programa almacenado')
    app._on_source_change()
    tk_root.update()
    assert app.rank_source == 'programa'
    assert app.tree.heading('nombre')['text'] == 'Programa almacenado'
    assert app.search_label.cget('text') == 'Buscar programa:'


def test_manual_capture_confirmation_updates_dates_and_ranking(tk_root, monkeypatch, tmp_path):
    app = App(
        tk_root,
        valid_postgres(),
        [],
        config=default_config(),
        config_file=tmp_path / 'connection.json',
    )
    tk_root.update()
    calls = {'capture': 0, 'load': 0}

    def fake_capture():
        calls['capture'] += 1
        return 'Captura ejecutada: 3 filas'

    app.provider.capture = fake_capture
    app.provider.list_capture_dates = lambda: [date(2026, 12, 16)]
    app.load = lambda: calls.__setitem__('load', calls['load'] + 1)
    monkeypatch.setattr(app_module.messagebox, 'askyesno', lambda *args, **kwargs: True)
    info_messages = []
    monkeypatch.setattr(
        app_module.messagebox,
        'showinfo',
        lambda title, message, **kwargs: info_messages.append((title, message)),
    )
    app.capture_now()
    wait_until(tk_root, lambda: calls['load'] == 1 and info_messages)
    assert calls['capture'] == 1
    assert info_messages == [('Captura completada', 'Captura ejecutada: 3 filas')]
    assert app.datebox['values'] == ('2026-12-16',)
    assert app.date.get() == '2026-12-16'
    assert app.busy is False


def test_csv_export_is_utf8_sig_semicolon_and_preserves_unicode(tmp_path):
    path = tmp_path / 'export.csv'
    App._write_csv(
        path,
        ['nombre', 'valor'],
        [{'nombre': 'Ñandú;日本', 'valor': 1}],
    )
    raw = path.read_bytes()
    assert raw.startswith(b'\xef\xbb\xbf')
    text = raw.decode('utf-8-sig')
    assert 'nombre;valor' in text
    assert '"Ñandú;日本";1' in text
