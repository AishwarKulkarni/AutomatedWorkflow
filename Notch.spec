# PyInstaller folder distribution. No user data or reference sources are bundled.
from PyInstaller.utils.hooks import collect_dynamic_libs, collect_submodules

analysis = Analysis(
    ["src/main.py"], pathex=["src"], binaries=collect_dynamic_libs("uiautomation"),
    datas=[("assets/Opensky-LICENSE.txt", "licenses")],
    hiddenimports=["drivers.uia_worker", "websockets.sync.client", "av"] + collect_submodules("comtypes"),
    hookspath=[], runtime_hooks=[], excludes=["pytest", "faster_whisper", "onnxruntime", "torch"],
    noarchive=False,
)
archive = PYZ(analysis.pure)
desktop = EXE(archive, analysis.scripts, [], exclude_binaries=True, name="Notch",
              debug=False, bootloader_ignore_signals=False, strip=False, upx=False, console=False)
terminal = EXE(archive, analysis.scripts, [], exclude_binaries=True, name="NotchCLI",
               debug=False, bootloader_ignore_signals=False, strip=False, upx=False, console=True)
distribution = COLLECT(desktop, terminal, analysis.binaries, analysis.datas,
                       strip=False, upx=False, name="Notch")
