"""GISEle-L core: the blocks as pure functions with typed inputs and outputs.

Nothing in this package imports a cloud SDK or a data adapter. Blocks receive
artefacts (see `gisele.core.types`) and return typed outputs with provenance.
"""

from gisele.core.version import CODE_VERSION, __version__

__all__ = ["CODE_VERSION", "__version__"]
