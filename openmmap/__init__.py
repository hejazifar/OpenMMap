"""OpenMMap - an open-source editor for MindManager (.mmap) mind maps."""
from .model import MapDocument, MapFormatError, Relationship, Topic

__version__ = "0.1.2"
__all__ = ["MapDocument", "MapFormatError", "Relationship", "Topic", "__version__"]
