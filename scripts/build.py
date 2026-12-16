#!/usr/bin/env python3
import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def parse_args():
    parser = argparse.ArgumentParser(description='Construir el ejecutable de RankingDBA con PyInstaller.')
    parser.add_argument(
        '--skip-install',
        action='store_true',
        help='Omitir la instalación de dependencias y ejecutar solo PyInstaller.',
    )
    return parser.parse_args()


def main():
    args = parse_args()
    if not args.skip_install:
        subprocess.check_call(
            [sys.executable, '-m', 'pip', 'install', '-e', '.[sqlserver,postgresql,mysql,oracle,build]'],
            cwd=ROOT,
        )

    build_dir = ROOT / 'build'
    build_dir.mkdir(exist_ok=True)
    cmd = [
        sys.executable,
        '-m',
        'PyInstaller',
        '--noconfirm',
        '--clean',
        '--onefile',
        '--name',
        'RankingDBA',
        '--specpath',
        str(build_dir),
        '--workpath',
        str(build_dir),
    ]
    if sys.platform.startswith('win'):
        cmd.append('--windowed')
    cmd.append(str(ROOT / 'ranking.py'))

    subprocess.check_call(cmd, cwd=ROOT)
    artifact = ROOT / 'dist' / ('RankingDBA.exe' if sys.platform.startswith('win') else 'RankingDBA')
    if not artifact.is_file():
        print(f'No se encontró el ejecutable esperado: {artifact}', file=sys.stderr)
        return 1
    print(f'Ejecutable: {artifact}')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
