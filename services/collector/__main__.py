import argparse
import logging
import sys
from pathlib import Path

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
    args = parser.parse_args()

    root_dir = Path(__file__).resolve().parent.parent.parent
    config_dir = root_dir / "config" / "supermercados"

    mercado_ids = _discover_mercado_ids(config_dir) if args.all else [args.mercado_id]
    logger = logging.getLogger("collector")

    failures = 0
    for mercado_id in mercado_ids:
        try:
            run_collector(
                mercado_id=mercado_id,
                config_dir=config_dir,
                root_dir=root_dir,
                dry_run=args.dry_run,
            )
        except Exception as exc:
            logger.error("Execução falhou [%s]: %s", mercado_id, exc)
            failures += 1

    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())