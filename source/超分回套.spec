# -*- mode: python ; coding: utf-8 -*-
from pathlib import Path
from PyInstaller.utils.hooks import collect_all
source=Path(SPECPATH)

datas=[(str(source/'check.svg'),'.'),(str(source/'notices.txt'),'.')]
# This Python distribution loads an adjacent CA policy file from SSLContext.__new__.
# Keep its SSL policy intact inside the one-file executable.
import ssl
ssl_module=Path(ssl.__file__)
ssl_policy=ssl_module.with_name('codex-rejected-cas.pem')
if ssl_policy.is_file():
    datas.append((str(ssl_policy),'.'))
elif ssl_module.is_file() and ssl_policy.name in ssl_module.read_text(encoding='utf-8'):
    raise FileNotFoundError('Missing CA policy for the build interpreter: '+str(ssl_policy))
datas.extend((str(source/'wv2'/name),'wv2') for name in (
    'DreamaLogin.exe','WebView2Loader.dll','Microsoft.Web.WebView2.Core.dll',
    'Microsoft.Web.WebView2.WinForms.dll','LICENSE.txt'))
import av
avlibs=Path(av.__file__).parent.parent/'av.libs'
binaries=[(str(avlibs/'*.dll'),'av.libs')] if avlibs.is_dir() else []
hiddenimports = ['comtypes.gen.UIAutomationClient','comtypes.gen.stdole']
from PyInstaller.utils.hooks import collect_submodules,collect_dynamic_libs
hiddenimports += collect_submodules('comtypes.gen')
binaries += collect_dynamic_libs('uiautomation')
import PySide6
qt=Path(PySide6.__file__).parent
for prefix in ('avcodec-','avformat-','avutil-','swresample-','swscale-'):
    binaries.extend((str(v),'PySide6') for v in qt.glob(prefix+'*.dll'))
binaries.extend((str(v),'PySide6/plugins/multimedia') for v in (qt/'plugins/multimedia').glob('*.dll'))
tmp_ret = collect_all('av')
datas += tmp_ret[0]; binaries += tmp_ret[1]; hiddenimports += tmp_ret[2]


a = Analysis(
    [str(source/'desktop.py'),str(source/'agent_entry.py')],
    pathex=[str(source)],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['numpy', 'tkinter', 'PIL', 'matplotlib', 'scipy', 'pandas', 'IPython', 'torch', 'pytest', 'PyQt5', 'PyQt6', 'setuptools', 'notebook', 'sphinx', 'numba', 'boto3', 'cryptography', 'cv2', 'jinja2'],
    noarchive=False,
    optimize=0,
)
bundled_av={name.split('\\')[-1] for name,src,kind in a.binaries if name.startswith('av.libs\\')}
a.binaries=[r for r in a.binaries if r[0] not in bundled_av]
pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    [r for r in a.scripts if r[0]!='agent_entry'],
    a.binaries,
    a.datas,
    [],
    name='映序_6.0.0_Windows_x64',
    version=str(source/'version.txt'),
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=[str(source/'yingxu.ico')],
)

# Two independent entry points share one analyzed module set.
cli = EXE(pyz,[r for r in a.scripts if r[0]!='desktop'],a.binaries,a.datas,[],name='yingxu',
          version=str(source/'agent_version.txt'),console=True,debug=False,strip=False,upx=False,icon=[str(source/'yingxu.ico')])
