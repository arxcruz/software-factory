"""Download the logs of a CI build for a root-cause analysis. Ported from
bin/log-download.sh.

The downloader is not part of the factory: set ci.log_downloader in
config.yaml (for example local/<script>, which git ignores). It is called as
`<downloader> --api URL --tenant T --build-id ID --download-dir DIR` and
writes into DIR/<tenant>/<build-id>/. A .py downloader runs through uv with
requests and requests_kerberos, and needs a kerberos ticket. RCA_API and
RCA_TENANT override the configured values (used by tests).
"""
import os
import shutil
import subprocess
from pathlib import Path

from factory.core import config, paths, proc
from factory.errors import FactoryError


def _downloader():
    found = os.path.expanduser(str(config.get("ci.log_downloader") or ""))
    if found and not found.startswith("/"):
        found = str(paths.factory_dir() / found)
    return found


def run(build_id, target_dir, say, warn, tenant=None, timeout=900):
    """Fetch one build's logs into `target_dir`. Raises FactoryError on failure
    (its `code` is the downloader's own exit code when it ran)."""
    api = os.environ.get("RCA_API") or config.get("ci.api")
    tenant = tenant or os.environ.get("RCA_TENANT") or config.get("ci.tenant")
    downloader = _downloader()
    if not (api and tenant):
        raise FactoryError("log-download: set ci.api and ci.tenant in config.yaml")
    if not downloader:
        raise FactoryError("log-download: set ci.log_downloader in config.yaml")
    if not Path(downloader).is_file():
        raise FactoryError(f"log-download: downloader not found: {downloader}")
    # Kerberos is required by the log API. Fail loudly instead of running kinit:
    # this runs from agents and skills, never from a login shell.
    if downloader.endswith(".py") and subprocess.run(
            ["klist", "-s"], capture_output=True).returncode != 0:
        raise FactoryError("log-download: no valid kerberos ticket — run kinit first")
    Path(target_dir).mkdir(parents=True, exist_ok=True)
    cmd = (["uv", "run", "--with", "requests", "--with", "requests_kerberos", downloader]
           if downloader.endswith(".py") else [downloader])
    try:
        p = subprocess.run([*cmd, "--api", api, "--tenant", tenant, "--build-id", build_id,
                            "--download-dir", str(target_dir)], capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise FactoryError("log download timed out")
    output = p.stdout + p.stderr
    if p.returncode == 0:
        if output.strip():
            say(output.rstrip("\n"))
        return
    # A build with no zuul_manifest artifact (typical for NODE_FAILURE: no node
    # ever ran, so no logs exist) makes a downloader die with a bare IndexError.
    if "IndexError: list index out of range" in output:
        raise FactoryError(f"log-download: no zuul_manifest for build {build_id} — the build produced no logs "
                           "(typical for NODE_FAILURE); nothing to download")
    warn(output.rstrip("\n"))
    raise FactoryError(f"log-download: downloader failed (exit {p.returncode}) for build {build_id}",
                       code=p.returncode)


def clean(ticket, say):
    """Delete a job's downloaded logs (jobs/<ticket>/rca/)."""
    if "/" in ticket or ".." in ticket:  # the folder is removed: never accept an escape
        raise FactoryError(f"log-download: invalid ticket: {ticket}")
    rca = paths.job_dir(ticket) / "rca"
    if rca.is_dir():
        shutil.rmtree(rca)
        say(f"removed {rca}")
    else:
        say(f"no rca directory for {ticket} (nothing to clean)")
