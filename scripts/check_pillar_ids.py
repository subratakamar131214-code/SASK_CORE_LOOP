from pathlib import Path

import yaml


def main() -> None:
    cfg = Path("config/pillars.yaml").read_text(encoding="utf-8")
    data = yaml.safe_load(cfg)
    config_ids = sorted(p["id"] for p in data["pillars"])
    print("config ids:", config_ids)
    print("config unique:", len(set(config_ids)))
    print("config total:", len(config_ids))

    source_ids = []
    seen = {}
    for py in sorted(Path("src/pillars").glob("*.py")):
        if py.name in ("__init__.py", "base.py", "registry.py"):
            continue
        src = py.read_text(encoding="utf-8")
        for line_no, line in enumerate(src.splitlines(), start=1):
            stripped = line.strip()
            if stripped.startswith("pillar_id:"):
                after = stripped.split(":", 1)[1].strip()
                if "=" in after:
                    value = after.split("=", 1)[1].strip().strip('"')
                else:
                    continue
                seen[value] = seen.get(value, 0) + 1
                source_ids.append(value)
                print("  ", py.name, "line", line_no, "->", value)

    print("source ids (in file order):")
    for v in source_ids:
        print("  ", v)
    print("source unique:", len(set(source_ids)))
    print("source total:", len(source_ids))
    duplicates = {k: v for k, v in seen.items() if v > 1}
    print("duplicates:", duplicates)
    missing_from_config = sorted(set(source_ids) - set(config_ids))
    missing_from_sources = sorted(set(config_ids) - set(source_ids))
    print("missing from config:", missing_from_config)
    print("missing from sources:", missing_from_sources)


if __name__ == "__main__":
    main()
