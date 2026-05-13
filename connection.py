"""Loads connection.yaml and wires the target repo into the current Python process."""
import sys, importlib
from pathlib import Path

_ROOT = Path(__file__).parent


def load_config() -> dict:
    path = _ROOT / "connection.yaml"
    if not path.exists():
        raise FileNotFoundError(
            "connection.yaml not found — copy connection.yaml.example and fill it in."
        )
    try:
        import yaml
    except ImportError:
        raise ImportError("pyyaml is required: pip install pyyaml")
    return yaml.safe_load(path.read_text())


def setup(config: dict) -> None:
    """Add repo_path to sys.path and import all modules listed under 'imports'."""
    repo = Path(config["repo_path"]).expanduser().resolve()
    if str(repo) not in sys.path:
        sys.path.insert(0, str(repo))
    for module in config.get("imports", []):
        importlib.import_module(module)


def get_model(config: dict):
    """Return the RAI Model instance (from <module> import <attr>)."""
    mc = config["model"]
    mod = importlib.import_module(mc["module"])
    return getattr(mod, mc["attr"])
