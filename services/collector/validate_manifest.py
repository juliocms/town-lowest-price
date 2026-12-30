import argparse
import json
import sys
from pathlib import Path


def _extract_page_count(data: dict, manifest_dir: Path) -> int | None:
    for key in ("page_count", "pages_count", "num_pages", "total_pages"):
        val = data.get(key)
        if isinstance(val, int) and not isinstance(val, bool):
            return val
        if isinstance(val, list) or isinstance(val, dict):
            return len(val)

    for key in ("pages", "pngs", "images", "rendered_pages"):
        val = data.get(key)
        if isinstance(val, list) or isinstance(val, dict):
            return len(val)

    png_count = len(list(manifest_dir.rglob("*.png")))
    if png_count > 0:
        return png_count

    return None


def validate_manifest(manifest_path: Path) -> list[str]:
    errors: list[str] = []
    if not manifest_path.exists():
        return [f"Arquivo não encontrado: {manifest_path}"]

    data = json.loads(manifest_path.read_text(encoding="utf-8"))
    if not (data.get("mercado_id") or "").strip():
        errors.append("Campo obrigatório ausente: mercado_id")

    pdf_sha256 = (
        data.get("pdf_sha256")
        or data.get("sha256")
        or data.get("hash_raw")
    )
    if not pdf_sha256:
        errors.append("Campo obrigatório ausente: pdf_sha256")

    page_count = _extract_page_count(data, manifest_path.parent)
    if page_count is None:
        errors.append("Campo obrigatório ausente: page_count")

    offers = data.get("offers")
    if offers is None:
        offers = []
    if not isinstance(offers, list):
        errors.append("Campo 'offers' deve ser uma lista")
        return errors

    offers_count = data.get("offers_count")
    if offers_count is not None and offers_count != len(offers):
        errors.append(
            f"offers_count ({offers_count}) != len(offers) ({len(offers)})"
        )

    for idx, item in enumerate(offers):
        if not (item.get("produto_norm") or "").strip():
            errors.append(f"offers[{idx}]: produto_norm vazio")
        if not (item.get("unidade") or "").strip():
            errors.append(f"offers[{idx}]: unidade vazia")
        for field in ("preco_regular", "preco_promocional", "preco_clube"):
            val = item.get(field)
            if val is not None and (not isinstance(val, (int, float)) or val < 0):
                errors.append(f"offers[{idx}]: {field} inválido ({val})")

    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description="Valida manifest.json gerado pelo collector")
    parser.add_argument("manifest", type=Path)
    args = parser.parse_args()

    errors = validate_manifest(args.manifest)
    if errors:
        for err in errors:
            print(f"ERRO: {err}", file=sys.stderr)
        return 1
    print(f"OK: {args.manifest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())