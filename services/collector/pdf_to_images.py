from pathlib import Path

import fitz  # PyMuPDF


def convert_pdf_to_images(pdf_path: Path, output_dir: Path, dpi: int = 150) -> list[Path]:
    """Convert each page of a PDF into a PNG image using PyMuPDF."""
    output_dir.mkdir(parents=True, exist_ok=True)
    image_paths: list[Path] = []
    with fitz.open(pdf_path) as doc:
        for idx, page in enumerate(doc, start=1):
            pix = page.get_pixmap(dpi=dpi)
            img_path = output_dir / f"page_{idx:03d}.png"
            pix.save(str(img_path))
            image_paths.append(img_path)
    return image_paths
