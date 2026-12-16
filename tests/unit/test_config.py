import json
import os
import stat
from pathlib import Path

from rankingdba.config import (
    CONFIG_VERSION,
    config_path,
    default_config,
    read_config,
    read_connection,
    remember_provider,
    save_config,
    save_connection,
)
from rankingdba.providers.postgresql import PostgresProvider
from rankingdba.providers.sqlserver import SqlServerProvider


def test_config_path_windows_uses_localappdata(tmp_path):
    path = config_path('win32', {'LOCALAPPDATA': str(tmp_path / 'Local')}, tmp_path)
    assert path == tmp_path / 'Local' / 'RankingDBA' / 'connection.json'


def test_config_path_windows_falls_back_to_home(tmp_path):
    path = config_path('win32', {}, tmp_path)
    assert path == tmp_path / 'RankingDBA' / 'connection.json'


def test_config_path_linux_uses_xdg_config_home(tmp_path):
    path = config_path('linux', {'XDG_CONFIG_HOME': str(tmp_path / 'config')}, tmp_path)
    assert path == tmp_path / 'config' / 'rankingdba' / 'connection.json'


def test_config_path_linux_defaults_to_dot_config(tmp_path):
    path = config_path('linux', {}, tmp_path)
    assert path == tmp_path / '.config' / 'rankingdba' / 'connection.json'


def test_default_config_has_version_and_known_profiles(tmp_path):
    config = read_config(tmp_path / 'missing.json')
    assert config['version'] == CONFIG_VERSION
    assert config['provider'] == 'sqlserver'
    assert set(config['providers']) == {'sqlserver', 'postgresql', 'mysql', 'mariadb', 'oracle'}
    assert config['providers']['sqlserver'] == SqlServerProvider.default_settings()
    assert config['providers']['postgresql'] == PostgresProvider.default_settings()


def test_read_config_migrates_legacy_single_sqlserver_connection(tmp_path):
    path = tmp_path / 'connection.json'
    legacy = {
        'server': 'sql.example',
        'driver': 'ODBC Driver 18 for SQL Server',
        'user': 'reader',
        'trust': True,
    }
    path.write_text(json.dumps(legacy), encoding='utf-8')

    config = read_config(path)

    assert config['version'] == CONFIG_VERSION
    assert config['provider'] == 'sqlserver'
    assert config['providers']['sqlserver'] == legacy
    assert config['providers']['postgresql'] == PostgresProvider.default_settings()


def test_read_config_sanitizes_postgresql_profile_and_discards_secrets(tmp_path):
    path = tmp_path / 'connection.json'
    path.write_text(
        json.dumps({
            'version': 2,
            'provider': 'postgresql',
            'providers': {
                'sqlserver': {'server': 'sql.example', 'driver': 'ODBC Driver 18 for SQL Server', 'user': 'reader', 'trust': True},
                'postgresql': {
                    'host': 'pg.example',
                    'port': 6543,
                    'database': 'metrics',
                    'user': 'reader',
                    'sslmode': 'require',
                    'password': 'no debe guardarse',
                    'extra': 'ignorado',
                },
            },
        }),
        encoding='utf-8',
    )

    config = read_config(path)

    assert config['provider'] == 'postgresql'
    assert config['providers']['postgresql'] == {
        'host': 'pg.example',
        'port': 6543,
        'database': 'metrics',
        'user': 'reader',
        'sslmode': 'require',
    }
    assert 'password' not in config['providers']['postgresql']
    assert 'extra' not in config['providers']['postgresql']


def test_save_config_round_trip_no_secrets_and_private_permissions(tmp_path):
    path = tmp_path / 'RankingDBA' / 'connection.json'
    config = default_config()
    config['provider'] = 'postgresql'
    config['providers']['postgresql'] = {
        'host': 'pg.example',
        'port': 5433,
        'database': 'metrics',
        'user': 'reader',
        'sslmode': 'verify-full',
        'password': 'secreto',
        'unknown': 'ignorado',
    }
    config['providers']['sqlserver'] = {
        'server': 'sql.example',
        'driver': 'ODBC Driver 18 for SQL Server',
        'user': 'reader',
        'trust': True,
        'password': 'tambien secreto',
    }

    save_config(config, path)

    stored = json.loads(path.read_text(encoding='utf-8'))
    assert stored['version'] == CONFIG_VERSION
    assert stored['provider'] == 'postgresql'
    assert stored['providers']['postgresql'] == {
        'host': 'pg.example',
        'port': 5433,
        'database': 'metrics',
        'user': 'reader',
        'sslmode': 'verify-full',
    }
    assert 'password' not in json.dumps(stored)
    assert stored['providers']['sqlserver'] == {
        'server': 'sql.example',
        'driver': 'ODBC Driver 18 for SQL Server',
        'user': 'reader',
        'trust': True,
    }
    assert read_config(path) == stored
    assert not list(path.parent.glob('*.tmp'))
    if os.name != 'nt':
        assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_read_config_accepts_mysql_and_mariadb_profiles_and_drops_secrets(tmp_path):
    path = tmp_path / 'connection.json'
    path.write_text(
        json.dumps({
            'version': 2,
            'provider': 'mariadb',
            'providers': {
                'mysql': {
                    'host': 'mysql.example',
                    'port': 3307,
                    'database': 'rankingdba',
                    'user': 'mysqlreader',
                    'ssl_mode': 'verify_ca',
                    'ssl_ca': '/ca.pem',
                    'password': 'mysql-secreto',
                },
                'mariadb': {
                    'host': 'maria.example',
                    'port': 3308,
                    'database': 'rankingdba',
                    'user': 'mariareader',
                    'ssl_mode': 'required',
                    'ssl_ca': '',
                    'password': 'maria-secreto',
                },
            },
        }),
        encoding='utf-8',
    )
    config = read_config(path)
    assert config['provider'] == 'mariadb'
    assert config['providers']['mysql'] == {
        'host': 'mysql.example',
        'port': 3307,
        'database': 'rankingdba',
        'user': 'mysqlreader',
        'ssl_mode': 'verify_ca',
        'ssl_ca': '/ca.pem',
    }
    assert config['providers']['mariadb'] == {
        'host': 'maria.example',
        'port': 3308,
        'database': 'rankingdba',
        'user': 'mariareader',
        'ssl_mode': 'required',
        'ssl_ca': '',
    }
    assert 'secreto' not in json.dumps(config)


def test_read_config_accepts_oracle_profile_and_drops_wallet_password(tmp_path):
    path = tmp_path / 'connection.json'
    path.write_text(
        json.dumps({
            'version': 2,
            'provider': 'oracle',
            'providers': {
                'oracle': {
                    'host': 'ora.example',
                    'port': 1521,
                    'service_name': 'FREEPDB1',
                    'user': 'reader',
                    'use_tcps': True,
                    'wallet_location': '/opt/wallet',
                    'password': 'db-secreto',
                    'wallet_password': 'wallet-secreto',
                },
            },
        }),
        encoding='utf-8',
    )
    config = read_config(path)
    assert config['provider'] == 'oracle'
    assert config['providers']['oracle'] == {
        'host': 'ora.example',
        'port': 1521,
        'service_name': 'FREEPDB1',
        'user': 'reader',
        'use_tcps': True,
        'wallet_location': '/opt/wallet',
    }
    assert 'secreto' not in json.dumps(config)


def test_save_connection_compatibility_writes_sqlserver_profile(tmp_path):
    path = tmp_path / 'connection.json'
    save_connection(
        {
            'server': 'sql.example',
            'driver': 'ODBC Driver 18 for SQL Server',
            'user': 'reader',
            'trust': True,
        },
        path,
    )
    stored = json.loads(path.read_text(encoding='utf-8'))
    assert stored['provider'] == 'sqlserver'
    assert read_connection(path) == stored['providers']['sqlserver']


def test_read_config_invalid_content_falls_back_to_defaults(tmp_path):
    path = tmp_path / 'connection.json'
    path.write_text('{json inválido', encoding='utf-8')
    assert read_config(path) == default_config()

    path.write_text(json.dumps({'version': 2, 'provider': 'postgresql', 'providers': {'postgresql': {'host': 123, 'port': 'abc', 'database': None, 'user': False, 'sslmode': 'nope'}}}), encoding='utf-8')
    config = read_config(path)
    assert config['provider'] == 'postgresql'
    assert config['providers']['postgresql'] == PostgresProvider.default_settings()


def test_remember_provider_updates_last_provider_and_profile_without_touching_other_profile(tmp_path):
    config = default_config()
    config['providers']['sqlserver'] = {
        'server': 'sql.example',
        'driver': 'ODBC Driver 18 for SQL Server',
        'user': 'reader',
        'trust': True,
    }
    provider = PostgresProvider({
        'host': 'pg.example',
        'port': 5433,
        'database': 'metrics',
        'user': 'pgreader',
        'sslmode': 'require',
    }, 'no se guarda')
    updated = remember_provider(config, provider)
    assert updated['provider'] == 'postgresql'
    assert updated['providers']['postgresql'] == {
        'host': 'pg.example',
        'port': 5433,
        'database': 'metrics',
        'user': 'pgreader',
        'sslmode': 'require',
    }
    assert updated['providers']['sqlserver'] == config['providers']['sqlserver']
    assert 'password' not in json.dumps(updated)
