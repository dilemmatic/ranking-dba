import json
import os
import sys
from pathlib import Path

CONFIG_VERSION = 2


def config_path(platform_name=None, env=None, home=None):
    platform_name = sys.platform if platform_name is None else platform_name
    env = os.environ if env is None else env
    home = Path.home() if home is None else Path(home)
    if platform_name.startswith('win'):
        base = env.get('LOCALAPPDATA')
        directory = (Path(base) if base else home) / 'RankingDBA'
    else:
        base = env.get('XDG_CONFIG_HOME')
        directory = (Path(base) if base else home / '.config') / 'rankingdba'
    return directory / 'connection.json'


CONFIG_PATH = config_path()


def _provider_classes():
    from .providers.registry import PROVIDERS
    return PROVIDERS


def default_config():
    return {
        'version': CONFIG_VERSION,
        'provider': 'sqlserver',
        'providers': {cls.id: cls.default_settings() for cls in _provider_classes()},
    }


def _is_legacy_connection(data):
    return (
        isinstance(data, dict)
        and 'providers' not in data
        and any(key in data for key in ('server', 'driver', 'user', 'trust'))
    )


def read_config(path=None):
    path = CONFIG_PATH if path is None else Path(path)
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError, TypeError, AttributeError):
        return default_config()

    config = default_config()
    classes = {cls.id: cls for cls in _provider_classes()}

    if _is_legacy_connection(data):
        sqlserver = classes.get('sqlserver')
        if sqlserver is not None:
            config['provider'] = 'sqlserver'
            config['providers']['sqlserver'] = sqlserver.sanitize_settings(data)
        return config

    if not isinstance(data, dict):
        return config

    provider = data.get('provider')
    if isinstance(provider, str) and provider in classes:
        config['provider'] = provider

    provider_data = data.get('providers')
    if not isinstance(provider_data, dict):
        provider_data = {}
    for provider_id, cls in classes.items():
        config['providers'][provider_id] = cls.sanitize_settings(provider_data.get(provider_id, {}))
    return config


def _write_private_text(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    if os.name == 'nt':
        tmp.write_text(payload, encoding='utf-8')
    else:
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as f:
            f.write(payload)
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
    tmp.replace(path)


def save_config(config, path=None):
    path = CONFIG_PATH if path is None else Path(path)
    clean = default_config()
    source = config if isinstance(config, dict) else {}
    provider = source.get('provider')
    if isinstance(provider, str) and provider in clean['providers']:
        clean['provider'] = provider
    provider_data = source.get('providers')
    if not isinstance(provider_data, dict):
        provider_data = {}
    for provider_id, cls in ((cls.id, cls) for cls in _provider_classes()):
        clean['providers'][provider_id] = cls.sanitize_settings(provider_data.get(provider_id, {}))
    payload = json.dumps(clean, ensure_ascii=False, indent=2, sort_keys=True)
    _write_private_text(path, payload)


def remember_provider(config, provider):
    updated = {
        'version': CONFIG_VERSION,
        'provider': provider.id,
        'providers': {
            provider_id: dict(values)
            for provider_id, values in config.get('providers', {}).items()
        },
    }
    updated['providers'][provider.id] = provider.__class__.sanitize_settings(provider.settings)
    return updated


# Compatibility helpers for callers that still work with the SQL Server profile.
def read_connection(path=None):
    return read_config(path)['providers']['sqlserver']


def save_connection(data, path=None):
    config = read_config(path)
    config['provider'] = 'sqlserver'
    config['providers']['sqlserver'] = data
    save_config(config, path)
