from pathlib import Path


def main() -> None:
    root = Path(__file__).resolve().parent.parent
    configs = sorted((root / "config" / "supermercados").glob("*.yaml"))
    print(f"Configs encontrados: {len(configs)}")
    for cfg in configs:
        print(f"- {cfg.name}")


if __name__ == "__main__":
    main()
