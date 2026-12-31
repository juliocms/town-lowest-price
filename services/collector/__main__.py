import argparse
import logging
import sys
from pathlib import Path
from typing import Any

import yaml

from .runner import run_collector


def _discover_mercado_ids(config_dir: Path) -> list[str]:
    ids: list[str] = []
    for path in sorted(config_dir.glob("*.yaml")):
        with path.open("r", encoding="utf-8") as f:
            cfg = yaml.safe_load(f) or {}
        if cfg.get("ativo", True) is False:
            continue
        ids.append(str(cfg.get("id") or path.stem))
    return ids


def _log_summary(results: list[dict[str, Any]], logger: logging.Logger) -> None:
    logger.info("=== Resumo por mercado ===")
    for r in results:
        logger.info(
            "mercado=%s ok=%s skipped=%s status=%s run_id=%s pages=%s offers=%s review=%s retries=%s erro=%s",
            r.get("mercado_id"),
            r.get("ok"),
            r.get("skipped"),
            r.get("status"),
            r.get("run_id"),
            r.get("page_count"),
            r.get("offers_count"),
            r.get("review_count"),
            r.get("retries"),
            r.get("error"),
        )


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    parser = argparse.ArgumentParser(description="Collector CLI por mercado_id")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--mercado-id", help="ID do supermercado (ex: supermercados_bh)")
    group.add_argument("--all", action="store_true", help="Executa todos os mercados ativos")
    parser.add_argument("--dry-run", action="store_true", help="Executa em modo dry-run")
    parser.add_argument(
        "--force",
        action="store_true",
        help="Reprocessa e sobrescreve mesmo se o hash_raw ja existir",
    )
    args = parser.parse_args()

    root_dir = Path(__file__).resolve().parent.parent.parent
    config_dir = root_dir / "config" / "supermercados"

    mercado_ids = _discover_mercado_ids(config_dir) if args.all else [args.mercado_id]
    logger = logging.getLogger("collector")

    results: list[dict[str, Any]] = []
    failures = 0

    for mercado_id in mercado_ids:
        try:
            manifest = run_collector(
                mercado_id=mercado_id,
                config_dir=config_dir,
                root_dir=root_dir,
                dry_run=args.dry_run,
                force=args.force,
            )
            results.append(
                {
                    "mercado_id": mercado_id,
                    "ok": True,
                    "skipped": manifest.get("skipped", False),
                    "status": manifest.get("status", "dry-run" if args.dry_run else "ok"),
                    "run_id": manifest.get("run_id"),
                    "page_count": manifest.get("page_count"),
                    "offers_count": manifest.get("offers_count"),
                    "review_count": manifest.get("review_count"),
                    "retries": manifest.get("retries", 0),
                    "error": None,
                }
            )
        except Exception as exc:
            logger.error("Execucao falhou [%s]: %s", mercado_id, exc)
            failures += 1
            results.append(
                {
                    "mercado_id": mercado_id,
                    "ok": False,
                    "skipped": False,
                    "status": "error",
                    "error": str(exc),
                }
            )

    _log_summary(results, logger)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
