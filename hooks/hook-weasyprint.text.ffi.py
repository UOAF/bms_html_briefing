from PyInstaller.compat import is_darwin, is_win
from PyInstaller.depend.utils import _resolveCtypesImports


# Supplement the standard WeasyPrint hook without replacing its other libraries
# and data files. HarfBuzz and its subset component must travel together.
if is_win:
    library = "libharfbuzz-subset-0.dll"
elif is_darwin:
    library = "libharfbuzz-subset.0.dylib"
else:
    library = "libharfbuzz-subset.so.0"

binaries = [(path, ".") for _, path, _ in _resolveCtypesImports([library])]
if not binaries:
    raise RuntimeError(f"Required PDF library not found: {library}")
