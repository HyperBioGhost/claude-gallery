# PyInstaller spec for claude-gallery-server
# Build: pyinstaller build/claude-gallery-server.spec

block_cipher = None

a = Analysis(
    ['../src/server.py'],
    pathex=[],
    binaries=[],
    datas=[],
    hiddenimports=[
        'email', 'email.mime', 'email.mime.text',
        'email.utils', 'email.message', 'email.header',
        'http.server', 'http.client',
        # The folder watcher. watchdog picks its OS backend at run time, so
        # PyInstaller cannot see which module to bundle; name them all. A
        # build without them still runs, but checks the folder every 2 s.
        'watchdog', 'watchdog.events', 'watchdog.observers', 'watchdog.observers.api',
        'watchdog.observers.read_directory_changes', 'watchdog.observers.winapi',
        'watchdog.observers.fsevents', 'watchdog.observers.inotify', 'watchdog.observers.polling',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tkinter', 'unittest', 'xml', 'pydoc'],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name='claude-gallery-server',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    icon='../assets/icon.ico',
    disable_windowed_traceback=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
