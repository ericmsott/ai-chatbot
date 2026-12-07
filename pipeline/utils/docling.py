from pathlib import Path

from docling.datamodel.base_models import InputFormat
from docling.datamodel.pipeline_options import HeadingHierarchyOptions, PdfPipelineOptions
from docling.document_converter import DocumentConverter, PdfFormatOption


DATA_DIR = Path(__file__).resolve().parents[2] / "data"


def convert_pdf_to_markdown(source: Path, output: Path) -> Path:
    options = PdfPipelineOptions(
        do_ocr=False,
        do_table_structure=False,
        heading_hierarchy_options=HeadingHierarchyOptions(enabled=True),
    )
    converter = DocumentConverter(
        allowed_formats=[InputFormat.PDF],
        format_options={InputFormat.PDF: PdfFormatOption(pipeline_options=options)},
    )
    markdown = converter.convert(source).document.export_to_markdown().strip()
    if not markdown:
        raise ValueError(f"O PDF não gerou conteúdo Markdown: {source}")

    output.write_text(markdown + "\n", encoding="utf-8")
    return output


def main() -> None:
    source = DATA_DIR / "políticas_da_loja.pdf"
    output = DATA_DIR / "políticas_da_loja.md"
    print(convert_pdf_to_markdown(source, output))


if __name__ == "__main__":
    main()
