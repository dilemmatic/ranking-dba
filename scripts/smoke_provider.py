#!/usr/bin/env python3
import argparse
import getpass
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from rankingdba.config import CONFIG_PATH, read_config
from rankingdba.providers.base import ProviderError
from rankingdba.providers.registry import PROVIDERS, get_provider_class


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description='Verifica una conexión real a un proveedor usando el perfil guardado.'
    )
    parser.add_argument('--provider', required=True, choices=[cls.id for cls in PROVIDERS])
    parser.add_argument('--config', help='Ruta alternativa de connection.json')
    parser.add_argument(
        '--no-password',
        action='store_true',
        help='No solicitar secretos; usa autenticación del sistema, .pgpass o wallet sin contraseña.',
    )
    return parser.parse_args(argv)


def collect_secrets(cls, no_password=False):
    secrets = {}
    if no_password:
        return secrets
    for field in cls.connection_fields():
        if field.secret:
            value = getpass.getpass(f'{field.label} ({cls.name}, vacío si no aplica): ')
            if value or field.key == 'password':
                secrets[field.key] = value
    return secrets


def run_smoke(provider_id, config_file=None, no_password=False):
    cls = get_provider_class(provider_id)
    if cls is None:
        raise ProviderError(f'Proveedor no soportado: {provider_id}')
    config_path = CONFIG_PATH if config_file is None else Path(config_file)
    config = read_config(config_path)
    settings = cls.normalize_settings(config['providers'].get(provider_id, {}))
    cls.check_available()
    provider = cls(settings, secrets=collect_secrets(cls, no_password))
    provider.test_connection()
    dates = provider.list_capture_dates()
    print(f"{cls.name}: conexión OK, capturas={len(dates)}")
    if not dates:
        return 0
    day = dates[0]
    metric = provider.default_metric()
    source = provider.default_source()
    rows = provider.fetch_ranking(day, metric, source)
    print(f'ranking {day} ({metric}/{source}): {len(rows)} filas')
    if not rows:
        return 0
    selected = rows[0]
    detail = provider.fetch_detail_day(selected, day, metric)
    print(f'detalle: {len(detail)} filas')
    if detail:
        history = provider.fetch_statement_history(selected, detail[0])
        print(f'historial de sentencia: {len(history)} filas')
    print(f'historial de objeto: {len(provider.fetch_history(selected, metric))} filas')
    print(provider.fetch_capture_info(day))
    return 0


def main(argv=None):
    args = parse_args(argv)
    try:
        return run_smoke(args.provider, args.config, args.no_password)
    except ProviderError as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
