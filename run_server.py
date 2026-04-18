from __future__ import annotations

import importlib.util
import sys
from pathlib import Path


ROOT_DIR = Path(__file__).resolve().parent


def load_local_module(module_name: str, relative_path: str):
    path = ROOT_DIR / relative_path
    spec = importlib.util.spec_from_file_location(module_name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Could not load module {module_name} from {path}")
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    spec.loader.exec_module(module)
    return module


def main() -> None:
    load_local_module("providers", "app/providers.py")
    load_local_module("workflow", "app/workflow.py")
    server_module = load_local_module("ltbg_server", "app/server.py")
    server_module.main()


if __name__ == "__main__":
    main()
