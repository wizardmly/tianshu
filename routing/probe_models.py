"""Read CLI capabilities without copying configuration, diagnostics or private paths."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import platform
import re
import shutil
import subprocess
import sys
import tomllib
from urllib.parse import urlsplit

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.security import PRIVATE_LOCATION, atomic_write, check_secrets

INVALID_CONFIG = "invalid config.toml"
INVALID_CATALOG = "invalid or unreadable codex catalog"
MISSING_CONFIGURED_CATALOG = "missing configured model_catalog_json"


def run_readonly(cmd, warnings):
    exe = shutil.which(cmd[0])
    if exe:
        try:
            proc = subprocess.run([exe, *cmd[1:]], capture_output=True, encoding="utf-8",
                                  errors="replace", timeout=20, check=True)
            return proc.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            pass
    warnings.append(" ".join(cmd) + " unavailable")
    return ""


def redact_url_host(url):
    if not url:
        return None
    try:
        parts = urlsplit(url)
        host = parts.hostname
        if host and PRIVATE_LOCATION.search(host):
            return None
        if parts.scheme in ("http", "https") and host and re.fullmatch(r"[a-z0-9.:_-]+", host):
            host = f"[{host}]" if ":" in host else host
            return f"{parts.scheme}://{host}" + (f":{parts.port}" if parts.port else "")
    except ValueError:
        pass
    return None


def parse_config_paths(cfg_path):
    if not cfg_path.is_file():
        return None, None
    config = tomllib.loads(cfg_path.read_text(encoding="utf-8-sig"))
    raw = config.get("model_catalog_json")
    if raw is not None and (not isinstance(raw, str) or not raw.strip()):
        raise ValueError("invalid model_catalog_json")
    path = cfg_path.parent / Path(raw).expanduser() if raw else None
    return path, config.get("openai_base_url")


def check_codex_code_mode_host():
    exe = shutil.which("codex")
    if not exe:
        return None
    names = ["codex-code-mode-host"]
    if platform.system() == "Windows":
        names.insert(0, "codex-code-mode-host.exe")
    for name in names:
        if Path(exe).resolve().with_name(name).is_file():
            return "sibling"
    return "PATH" if shutil.which("codex-code-mode-host") else None


def identifier(value):
    if (isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9][\w.-]{0,127}", value)
            and not check_secrets(value)):
        return value
    return None


def version(command, warnings):
    output = run_readonly([command, "--version"], warnings)
    match = re.search(r"(?m)^(?:[\w -]+ )?v?(\d+\.\d+\.\d+)\b", output)
    return match[1] if match else None


def listed_models(data):
    if not isinstance(data["models"], list):
        raise ValueError("invalid model list")
    models = []
    for row in data["models"]:
        if not isinstance(row, dict) or row.get("visibility", "list") != "list":
            continue
        slug = identifier(row.get("slug"))
        if not slug:
            continue
        levels = [identifier(level.get("effort") if isinstance(level, dict) else level)
                  for level in row.get("supported_reasoning_levels") or []]
        model = {"slug": slug, "tool_mode": identifier(row.get("tool_mode")),
                 "supported_reasoning_levels": [level for level in levels if level]}
        for key in ("priority", "context_window"):
            model[key] = row.get(key) if type(row.get(key)) is int else None
        models.append(model)
    return sorted(models, key=lambda m: m["priority"] if m["priority"] is not None else 999)


def probe():
    warnings = []
    agy = {"version": version("agy", warnings), "models": []}
    for line in run_readonly(["agy", "models"], warnings).splitlines():
        name = identifier(line.partition("\t")[0].strip())
        if name and not check_secrets(line):
            agy["models"].append(name)

    home = Path.home() / ".codex"
    cfg = home / "config.toml"
    try:
        path, url = parse_config_paths(cfg)
        host = redact_url_host(url)
    except (OSError, RuntimeError, ValueError, TypeError, AttributeError):
        path = host = None
        warnings.append(INVALID_CONFIG)
    source = "model_catalog_json"
    if path is None:
        source = "models_cache.json"
        path = home / source
    codex = {"version": version("codex", warnings), "code_mode_host": check_codex_code_mode_host(),
             "config_toml_exists": cfg.is_file(), "base_url_host": host,
             "catalog_source": source, "models": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        codex["models"] = listed_models(data)
        for key in ("fetched_at", "client_version"):
            if isinstance(data.get(key), str) and re.fullmatch(r"[\dT.Z:+-]+", data[key]):
                codex[key] = data[key]
    except FileNotFoundError:
        warnings.append(MISSING_CONFIGURED_CATALOG if source == "model_catalog_json"
                        else "missing codex catalog")
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        warnings.append(INVALID_CATALOG)
    if not codex["code_mode_host"] and any(m["tool_mode"] == "code_mode_only" for m in codex["models"]):
        warnings.append("required codex-code-mode-host missing")
    return {"probed_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "env": {"os": platform.system(), "release": platform.release(),
                    "machine": platform.machine(), "python": platform.python_version()},
            "agy": agy, "codex": codex, "warnings": warnings}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--write-catalog", type=Path)
    args = parser.parse_args(argv)
    result = probe()
    text = json.dumps(result, ensure_ascii=False, indent=2) + "\n"
    if check_secrets(text) or PRIVATE_LOCATION.search(text):
        parser.error("unsafe probe data, refused output")
    invalid = any(warning in (INVALID_CONFIG, INVALID_CATALOG, MISSING_CONFIGURED_CATALOG)
                  for warning in result["warnings"])
    if args.write_catalog and not invalid:
        atomic_write(args.write_catalog, text, overwrite=True)
    if args.json:
        print(text, end="")
    else:
        for key, value in result.items():
            print(key, json.dumps(value, ensure_ascii=False))
    return int(invalid)


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    raise SystemExit(main())
