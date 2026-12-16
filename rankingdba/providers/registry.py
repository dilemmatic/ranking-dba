from .mariadb import MariaDBProvider
from .mysql import MySQLProvider
from .oracle import OracleProvider
from .postgresql import PostgresProvider
from .sqlserver import SqlServerProvider

PROVIDERS = (
    SqlServerProvider,
    PostgresProvider,
    MySQLProvider,
    MariaDBProvider,
    OracleProvider,
)


def get_provider_class(provider_id):
    for cls in PROVIDERS:
        if cls.id == provider_id:
            return cls
    return None
