"""
Errors the pipeline raises on purpose - Sheria Yangu

Each one has a clear cause that a caller can explain to the user, so the API
and the demo can answer with a plain message instead of a server error.
"""


class UnreadableDocumentError(Exception):
    """The upload or the pasted text holds no text the pipeline can read."""


class DocumentTooLongError(Exception):
    """The document holds more text than one analysis may send to a model (config.MAX_TEXT_LENGTH)."""


class ModelOutputError(Exception):
    """A model reply was empty, was not JSON, or did not have the expected shape."""


class ConfigurationError(Exception):
    """The server has no API key for the configured model provider."""
