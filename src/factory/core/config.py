"""Project config, read through the engine's own reader (factory.config)."""
from factory.errors import FactoryError


def load():
    from factory import config as engine_config
    try:
        return engine_config.load()
    except SystemExit as e:  # the reader exits with its own message (PyYAML missing)
        raise FactoryError(str(e.code))
    except Exception as e:
        import yaml
        if isinstance(e, yaml.YAMLError):
            raise FactoryError(f"config.yaml is not valid YAML: {e}")
        raise


def branch_for(ticket):
    """The branch a job's work goes on: the configured prefix plus the ticket."""
    return load()["prefixes"]["branch"] + ticket


def repo_field(name, field, default=""):
    """One field of a configured repository (the base name of `app~fix` is `app`)."""
    cfg = load()
    from factory import config as engine_config
    repo = next((r for r in cfg["repos"] if r["name"] == engine_config.base_name(name)), {})
    value = repo.get(field)
    return value if value is not None else default


def repo_names(flag=None):
    return [r["name"] for r in load()["repos"] if not flag or flag in r["flags"]]


def get(dotted, default=""):
    """One value of the project's config. `factory_issues.*` is the factory's own
    setting, so it comes from the engine config (see engine_config)."""
    head, _, field = dotted.partition(".")
    if head == "factory_issues" and field in ("type", "host", "repo"):
        from factory.core import engine_config
        return engine_config.issues()[field] or default
    node = load()
    for part in dotted.split("."):
        node = node.get(part) if isinstance(node, dict) else None
    return node if node is not None else default
