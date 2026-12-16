# Instalación y ejecución en Linux

RankingDBA puede ejecutarse desde código fuente o como binario nativo en Ubuntu/Debian y Fedora. En esta versión puedes conectarte a SQL Server (mediante Microsoft ODBC Driver 18), PostgreSQL (mediante `psycopg` y la extensión `pg_stat_statements`), MySQL/MariaDB (mediante `PyMySQL` y `performance_schema`) u Oracle (mediante `python-oracledb` en modo Thin, sin Instant Client).

## 1. Dependencias del sistema

### Ubuntu / Debian

```bash
sudo apt update
sudo apt install python3 python3-venv python3-pip python3-tk \
    python3-dev build-essential unixodbc unixodbc-dev
```

### Fedora

```bash
sudo dnf install python3 python3-pip python3-tkinter \
    python3-devel gcc unixODBC unixODBC-devel
```

Si usas paquetes de Matplotlib/Pillow provistos por la distribución en lugar de instalarlos con `pip`, necesitas también el soporte Tk de Pillow:

- Ubuntu/Debian: `sudo apt install python3-pil.imagetk`
- Fedora: `sudo dnf install python3-pillow-tk`

La instalación recomendada con `pip` descarga Pillow con soporte `PIL.ImageTk`.

## 2. Microsoft ODBC Driver 18 para SQL Server

Instala el driver desde el repositorio de Microsoft correspondiente a tu distribución y versión siguiendo la documentación oficial de Microsoft. Después verifica que el nombre del driver coincida con el valor esperado por la aplicación:

```bash
odbcinst -q -d
```

Debe aparecer:

```text
[ODBC Driver 18 for SQL Server]
```

La aplicación construye la conexión con `Encrypt=yes`; la casilla para confiar en el certificado del servidor solo debe activarse si conoces y autorizas el servidor.

## 3. Ejecutar desde código fuente

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[sqlserver,postgresql,mysql,oracle]"
python ranking.py
```

Las dependencias están definidas en `pyproject.toml`. El extra `sqlserver` instala `pyodbc`; si no existe una rueda para tu versión de Python, la compilación necesita `unixODBC-devel` (Fedora) o `unixodbc-dev` (Ubuntu/Debian) y las herramientas de compilación indicadas arriba. El extra `postgresql` instala `psycopg[binary]`; si se compila desde fuente en lugar de usar la rueda, necesita `libpq-devel` (Fedora) o `libpq-dev` (Ubuntu/Debian). El extra `mysql` instala `PyMySQL` y `cryptography` (Python puro/ruedas; no necesita bibliotecas cliente de MySQL del sistema). El extra `oracle` instala `python-oracledb`; en modo Thin no necesita Oracle Instant Client.

Para desarrollo y pruebas:

```bash
python -m pip install -e ".[sqlserver,postgresql,mysql,oracle,dev]"
python -m pytest tests/unit -q
sudo apt install xvfb   # Ubuntu/Debian; en Fedora: sudo dnf install xorg-x11-server-Xvfb
xvfb-run -a python -m pytest tests/ui -q
```

El entorno de contenedores de desarrollo de los cinco motores está en `compose.yaml` y la matriz de pruebas/plataformas en `docs/matriz-pruebas.md`.

La instalación y permisos de PostgreSQL están detallados en `docs/postgresql.md`; los de MySQL y MariaDB en `docs/mysql-mariadb.md`; los de Oracle en `docs/oracle.md`.

## 4. Compilar el binario Linux

```bash
./crear_binario.sh
./dist/RankingDBA
```

El script instala `.[sqlserver,postgresql,mysql,oracle,build]` e invoca PyInstaller con salida `dist/RankingDBA`. Si las dependencias ya están instaladas, puedes omitir esa instalación:

```bash
./crear_binario.sh --skip-install
```

PyInstaller no compila de forma cruzada: el binario de Linux debe generarse en Linux y `dist\RankingDBA.exe` debe generarse en Windows con `crear_exe.bat`. El driver ODBC del sistema no queda incluido en el binario.

## 5. Conexión y configuración

La configuración se guarda en:

```text
${XDG_CONFIG_HOME:-$HOME/.config}/rankingdba/connection.json
```

En Linux el archivo se crea con permisos `0600`. No se guarda la contraseña ni se conecta automáticamente al abrir la aplicación.

En Linux, para SQL Server se requiere un usuario y contraseña: dejar el usuario vacío no activa autenticación integrada de Windows. La autenticación Kerberos no está configurada por la aplicación en esta versión. Para PostgreSQL se usa el usuario/contraseña indicados o la autenticación configurada en el servidor. Para MySQL/MariaDB se usa usuario/contraseña y modo TLS; en MariaDB recuerda que solo hay un rol activo por sesión. Para Oracle se usa host, puerto, service name, usuario/contraseña y TCPS/wallet opcionales.

## Solución de problemas

- `No module named pyodbc`: instala el extra con `python -m pip install -e ".[sqlserver]"`.
- `No module named psycopg`: instala el extra con `python -m pip install -e ".[postgresql]"`.
- `No module named pymysql`: instala el extra con `python -m pip install -e ".[mysql]"`.
- `No module named oracledb`: instala el extra con `python -m pip install -e ".[oracle]"`.
- `Can't open lib 'ODBC Driver 18 for SQL Server'`: falta el driver del sistema o su nombre registrado no coincide; revisa `odbcinst -q -d`.
- Error al importar `PIL.ImageTk`: instala los paquetes de Tk/Pillow indicados arriba o usa el entorno virtual con dependencias de `pyproject.toml`.
- No se abre la ventana principal: primero debes completar el diálogo inicial de proveedor y conexión; cancelar cierra la aplicación sin dejar una ventana vacía.
