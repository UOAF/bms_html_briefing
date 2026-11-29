from PyInstaller import isolated
from PyInstaller.compat import is_darwin, is_win
from PyInstaller.depend.utils import _resolveCtypesImports
from PyInstaller.utils.hooks import logger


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
    @isolated.decorate
    def supports_harfbuzz_subset():
        from weasyprint.text.ffi import harfbuzz

        return bool(harfbuzz.hb_version_atleast(4, 1, 0))

    # Older GTK runtimes use WeasyPrint's fontTools fallback unconditionally.
    if supports_harfbuzz_subset():
        raise RuntimeError(f"Required PDF library not found: {library}")
    logger.info("HarfBuzz < 4.1: PDF font subsetting uses fontTools")
