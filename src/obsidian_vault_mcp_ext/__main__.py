"""Entry point: run the host MCP server with this package's extensions loaded.

Compose only the extensions (and install only the extras) you want:

    serve([RecurringExtension(), SemanticExtension(), TemplatesExtension()])
"""

from obsidian_vault_mcp.server import serve

from .compat import CompatExtension
from .createnote import CreateNoteExtension
from .forksemantics import ForkSemanticsExtension
from .freshindex import FreshIndexExtension
from .imports import ImportExtension
from .maintenance import MaintenanceExtension
from .ocr import OcrExtension
from .pdftext import PdfTextExtension
from .recurring import RecurringExtension
from .semantic import SemanticExtension
from .templates import TemplatesExtension
from .token_lifetime import apply_access_token_ttl


def default_extensions() -> list:
    """All eleven, in the order the default server loads them.

    Semantic fails soft without its [semantic] extra, PDF text without [pdf]; import stays
    inert until VAULT_IMPORT_URL_ENABLED / VAULT_IMPORT_FILE_ALLOWED_ROOTS, OCR until
    VAULT_OCR_ENABLED. Order matters for the two content extractors: PdfTextExtension
    before OcrExtension, so a PDF with a text layer never reaches OCR. FreshIndexExtension
    comes first, so that its write listener has updated the index before any other runs.
    """
    return [
        FreshIndexExtension(),
        TemplatesExtension(),
        SemanticExtension(),
        RecurringExtension(),
        ImportExtension(),
        MaintenanceExtension(),
        CompatExtension(),
        ForkSemanticsExtension(),
        CreateNoteExtension(),
        PdfTextExtension(),
        OcrExtension(),
    ]


def main() -> None:
    # For a subset, write your own entry point and pass only the extensions you want.
    apply_access_token_ttl()
    serve(default_extensions())


if __name__ == "__main__":
    main()
