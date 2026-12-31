# -*- mode: python ; coding: utf-8 -*-
# Variante "em pasta" (Fase 7 — sugestão 100): SIGAA-Sniper\SIGAA-Sniper.exe + _internal\.
# Abre mais rápido (não extrai o programa a cada execução) e costuma gerar menos
# alertas de antivírus. O pacote padrão continua sendo o executável único
# (SIGAA-Sniper.spec); esta é uma alternativa. Build:
#   .buildenv\Scripts\pyinstaller.exe tools\SIGAA-Sniper-pasta.spec --clean --noconfirm --distpath dist_pasta
import os
import sys

sys.path.insert(0, SPECPATH)
from pacote import EXCLUIR, arquivos_de_dados, preparar

RAIZ = preparar(SPECPATH)

a = Analysis(
    [os.path.join(RAIZ, 'main.py')],
    pathex=[RAIZ],
    binaries=[],
    datas=arquivos_de_dados(RAIZ),
    hiddenimports=[],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=EXCLUIR,
    noarchive=False,
    optimize=2,
)
pyz = PYZ(a.pure)


exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name='SIGAA-Sniper',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    version=os.path.join(SPECPATH, 'version_info.txt'),
)
coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='SIGAA-Sniper',
)
