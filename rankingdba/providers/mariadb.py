from .mysql_common import MySQLBaseProvider


class MariaDBProvider(MySQLBaseProvider):
    id = 'mariadb'
    name = 'MariaDB'
