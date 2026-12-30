import hashlib
import json
import logging
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import fitz
import yaml

from .normalize import normalize_offers
from .persistence import persist_manifest
from .vision_parser import parse_pages_with_vision

logger = logging.getLogger("collector")


def _load_yaml(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def convert_pdf_to_images(pdf_path: Path, output_dir: Path, dpi: int = 150) -> list[Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    doc = fitz.open(pdf_path)
    images: list[Path] = []
    zoom = dpi / 72.0
    matrix = fitz.Matrix(zoom, zoom)
    try:
        for idx, page in enumerate(doc, start=1):
            pix = page.get_pixmap(matrix=matrix)
            img_path = output_dir / f"page_{idx:02d}.png"
            pix.save(str(img_path))
            images.append(img_path)
    finally:
        doc.close()
    return images


def _extract_validity_from_pdf(pdf_path: Path) -> str | None:
    doc = fitz.open(pdf_path)
    try:
        text = "\n".join(page.get_text("text") for page in doc)
    finally:
        doc.close()
    match = re.search(r"\b\d{2}/\d{2}/\d{2,4}\s*(?:a|até|-)\s*\d{2}/\d{2}/\d{2,4}\b", text, re.I)
    return match.group(0) if match else None


def run_collector(
    mercado_id: str,
    config_dir: Path,
    root_dir: Path,
    dry_run: bool = False,
) -> dict[str, Any]:
    cfg_path = config_dir / f"{mercado_id}.yaml"
    if not cfg_path.exists():
        raise FileNotFoundError(f"Configuração não encontrada: {cfg_path}")

    cfg = _load_yaml(cfg_path)
    coleta = cfg.get("coleta") or {}
    fetcher = cfg.get("fetcher") or {}
    destino_raw = root_dir / str(coleta.get("destino_raw") or f"storage/raw/{mercado_id}")
    destino_raw.mkdir(parents=True, exist_ok=True)

    pdf_path = destino_raw / "folheto.pdf"
    steps = fetcher.get("steps") or []
    for step in steps:
        action = step.get("action")
        if action == "download_current_or_new_tab_pdf" and step.get("destino"):
            pdf_path = root_dir / str(step["destino"])

    if not pdf_path.exists():
        raise FileNotFoundError(f"PDF não encontrado para {mercado_id}: {pdf_path}")

    pdf_sha256 = _sha256_file(pdf_path)
    pages_dir = destino_raw / "pages"
    images = convert_pdf_to_images(pdf_path, pages_dir)

    validade_regex = _extract_validity_from_pdf(pdf_path)
    vision_result = (
        parse_pages_with_vision(images, mercado_id)
        if images and not dry_run
        else {"validade_texto": None, "offers": []}
    )

    clube_enabled = bool(
        ((cfg.get("normalizacao") or {}).get("clube_fidelidade") or {}).get("habilitado", False)
    )
    offers = normalize_offers(vision_result.get("offers") or [], clube_enabled=clube_enabled)
    validade_texto = vision_result.get("validade_texto") or validade_regex

    manifest = {
        "mercado_id": mercado_id,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "dry_run": dry_run,
        "pdf_path": str(pdf_path),
        "pdf_sha256": pdf_sha256,
        "page_count": len(images),
        "validade_texto": validade_texto,
        "offers_count": len(offers),
        "offers": offers,
    }
    manifest_path = persist_manifest(manifest, destino_raw)
    logger.info(
        "[%s] Concluído: %d páginas, %d ofertas (%s)",
        mercado_id,
        len(images),
        len(offers),
        manifest_path.name,
    )
    return manifest