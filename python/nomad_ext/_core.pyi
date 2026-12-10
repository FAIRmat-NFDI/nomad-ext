"""Type stubs for the native extension module ``nomad_ext._core``."""

from types import ModuleType

__version__: str

class _ArchiveModule(ModuleType):
    @staticmethod
    def dump_msgpack(path: str, obj: object) -> None:
        """
        Serialize ``obj`` into a msgpack-based archive at the local file ``path``.

        Reads its settings from ``nomad_ext.archive.config.config`` and the magic bytes
        from ``nomad_ext.archive.writer.LazyWriter.magic``. Raises ``TypeError`` for
        values that cannot be represented in the archive format.
        """

archive: _ArchiveModule
