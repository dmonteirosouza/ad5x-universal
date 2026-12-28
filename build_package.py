"""Build the single-file package accepted by Orca's local plugin installer."""

import argparse
from pathlib import Path


def build_package(source, destination):
    plugin = (source / "ad5x_universal.py").read_text(encoding="utf-8")
    marker = "\nPANEL_HTML = None"
    if plugin.count(marker) != 1:
        raise ValueError("Expected one embedded panel placeholder")
    html = (source / "brasa.html").read_text(encoding="utf-8")
    payload = plugin.replace(marker, "\nPANEL_HTML = " + repr(html), 1)
    compile(payload, "ad5x_universal.py", "exec")
    destination.mkdir(parents=True, exist_ok=True)
    package = destination / "ad5x_universal.py"
    package.write_text(payload, encoding="utf-8")
    return package


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    print(build_package(Path(__file__).resolve().parent, args.output))
