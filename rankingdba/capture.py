import argparse
import getpass
import sys
from pathlib import Path

from .config import CONFIG_PATH, read_config
from .providers.base import ProviderError
from .providers.registry import PROVIDERS, get_provider_class


def parse_args(argv=None):
    parser = argparse.ArgumentParser(
        description='Ejecuta una captura de RankingDBA usando la configuración guardada.'
    )
    parser.add_argument(
        '--provider',
        required=True,
        choices=[cls.id for cls in PROVIDERS],
        help='Proveedor de base de datos.',
    )
    parser.add_argument(
        '--no-password',
        action='store_true',
        help='No solicitar contraseña; usa autenticación integrada, .pgpass o credenciales del sistema.',
    )
    parser.add_argument(
        '--config',
        help='Ruta alternativa del archivo connection.json.',
    )
    return parser.parse_args(argv)


def run_capture(provider_id, no_password=False, config_file=None, password=None):
    cls = get_provider_class(provider_id)
    if cls is None:
        raise ProviderError(f'Proveedor no soportado: {provider_id}')
    config_path = CONFIG_PATH if config_file is None else Path(config_file)
    config = read_config(config_path)
    settings = cls.normalize_settings(config['providers'].get(provider_id, {}))
    cls.check_available()
    if password is None:
        password = '' if no_password else getpass.getpass(
            f'Contraseña para {cls.name} (vacío si no aplica): '
        )
    provider = cls(settings, password)
    provider.test_connection()
    return provider.capture()


def main(argv=None):
    args = parse_args(argv)
    try:
        result = run_capture(
            args.provider,
            no_password=args.no_password,
            config_file=args.config,
        )
    except ProviderError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(result)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
