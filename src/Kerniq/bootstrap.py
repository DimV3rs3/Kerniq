"""Startup helpers: dependency check/install and environment readiness."""

from __future__ import annotations

import importlib
import logging
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Sequence, Tuple

from Kerniq.sandbox.proc import hidden_run

logger = logging.getLogger(__name__)

# (import_name, pip_name)
CORE_DEPS: List[Tuple[str, str]] = [
    ("httpx", "httpx"),
    ("pydantic", "pydantic"),
]

OPTIONAL_DEPS: List[Tuple[str, str]] = [
    ("mcp", "mcp"),
]


@dataclass
class DepStatus:
    name: str
    import_name: str
    available: bool
    error: Optional[str] = None


@dataclass
class BootstrapReport:
    checked: List[DepStatus] = field(default_factory=list)
    installed: List[str] = field(default_factory=list)
    failed: List[str] = field(default_factory=list)
    python: str = ""

    @property
    def ok(self) -> bool:
        return not self.failed and all(d.available for d in self.checked if d.name in {c[1] for c in CORE_DEPS})


def check_dependency(import_name: str, pip_name: str) -> DepStatus:
    try:
        importlib.import_module(import_name)
        return DepStatus(name=pip_name, import_name=import_name, available=True)
    except ImportError as e:
        return DepStatus(
            name=pip_name, import_name=import_name, available=False, error=str(e)
        )


def install_package(pip_name: str) -> bool:
    """Attempt to install a package with the current interpreter."""
    cmd = [sys.executable, "-m", "pip", "install", pip_name]
    logger.info("Installing dependency: %s", pip_name)
    try:
        result = hidden_run(
            cmd,
            capture_output=True,
            text=True,
            timeout=180,
        )
        if result.returncode == 0:
            logger.info("Installed %s", pip_name)
            return True
        logger.error("Failed to install %s: %s", pip_name, result.stderr[-500:])
        return False
    except Exception as e:
        logger.error("Install error for %s: %s", pip_name, e)
        return False


def ensure_dependencies(
    *,
    auto_install: bool = True,
    include_optional: bool = False,
    extra: Optional[Sequence[Tuple[str, str]]] = None,
) -> BootstrapReport:
    """
    Check required packages; optionally install missing ones.

    Safe defaults: only core deps are required. Optional (mcp) only if requested.
    """
    report = BootstrapReport(python=sys.version)
    deps = list(CORE_DEPS)
    if include_optional:
        deps.extend(OPTIONAL_DEPS)
    if extra:
        deps.extend(list(extra))

    for import_name, pip_name in deps:
        status = check_dependency(import_name, pip_name)
        if not status.available and auto_install:
            if install_package(pip_name):
                # Re-check
                status = check_dependency(import_name, pip_name)
                if status.available:
                    report.installed.append(pip_name)
                else:
                    report.failed.append(pip_name)
            else:
                report.failed.append(pip_name)
        elif not status.available:
            report.failed.append(pip_name)
        report.checked.append(status)

    return report


def format_bootstrap_report(report: BootstrapReport) -> str:
    lines = [f"Python: {report.python.split()[0]}"]
    for d in report.checked:
        mark = "OK" if d.available else "MISSING"
        lines.append(f"  {d.name}: {mark}")
    if report.installed:
        lines.append("Installed: " + ", ".join(report.installed))
    if report.failed:
        lines.append("Failed: " + ", ".join(report.failed))
    return "\n".join(lines)


def install_plugin_dependencies(plugin_path: str | Path) -> dict[str, Any]:
    """Install dependencies declared in plugin's requirements.txt or pyproject.toml."""
    folder = Path(plugin_path).resolve()
    results: list[dict[str, Any]] = []
    
    # Try requirements.txt first
    req_file = folder / "requirements.txt"
    if req_file.is_file():
        try:
            with open(req_file, "r", encoding="utf-8") as f:
                lines = f.read().splitlines()
            
            for line in lines:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                
                # Handle version specifiers: package>=1.0
                pkg_name = re.split(r"[<>=!]", line)[0].strip()
                
                success = install_package(pkg_name)
                results.append({
                    "package": pkg_name,
                    "version_spec": line,
                    "installed": success
                })
        except Exception as e:
            logger.error(f"Failed to parse requirements.txt for {folder}: {e}")
    
    # Try pyproject.toml
    pyproject_file = folder / "pyproject.toml"
    if pyproject_file.is_file():
        try:
            with open(pyproject_file, "rb") as f:
                import tomllib
                data = tomllib.load(f)
            
            dependencies = []
            # Check [project.dependencies] or [tool.poetry.dependencies]
            if isinstance(data.get("project"), dict):
                deps = data["project"].get("dependencies", [])
                for dep in deps:
                    if isinstance(dep, str):
                        pkg_name = re.split(r"[<>=!]", dep)[0].strip()
                        dependencies.append({"package": pkg_name})
            
            # Try optional-dependencies as well
            if isinstance(data.get("project"), dict) and isinstance(data["project"].get("optional-dependencies"), dict):
                for group in data["project"]["optional-dependencies"].values():
                    if isinstance(group, list):
                        for dep in group:
                            if isinstance(dep, str):
                                pkg_name = re.split(r"[<>=!]", dep)[0].strip()
                                dependencies.append({"package": pkg_name})
            
            # Try [tool.poetry.dependencies]
            elif isinstance(data.get("tool", {}).get("poetry"), dict) and \
                 isinstance(data["tool"]["poetry"].get("dependencies"), dict):
                for pkg_name in data["tool"]["poetry"]["dependencies"].keys():
                    if isinstance(pkg_name, str):
                        dependencies.append({"package": pkg_name})
            
            # Install each dependency
            for dep_info in dependencies:
                pkg_name = dep_info.get("package", "")
                if not pkg_name or any(r.get("package") == pkg_name and r.get("installed") for r in results):
                    continue
                    
                success = install_package(pkg_name)
                results.append({
                    "package": pkg_name,
                    "version_spec": "",
                    "installed": success
                })
                
        except Exception as e:
            logger.error(f"Failed to parse pyproject.toml for {folder}: {e}")
    
    # Return summary
    installed_count = sum(1 for r in results if r.get("installed"))
    failed_count = len(results) - installed_count
    
    return {
        "plugin_path": str(folder),
        "total": len(results),
        "installed": installed_count,
        "failed": failed_count,
        "details": results
    }


def check_plugin_dependencies(plugin_path: str | Path) -> dict[str, Any]:
    """Check if plugin dependencies are met without installing."""
    folder = Path(plugin_path).resolve()
    results: list[dict[str, Any]] = []
    
    req_file = folder / "requirements.txt"
    if req_file.is_file():
        try:
            with open(req_file, "r", encoding="utf-8") as f:
                lines = f.read().splitlines()
            
            for line in lines:
                line = line.strip()
                if not line or line.startswith("#"):
                    continue
                
                pkg_name = re.split(r"[<>=!]", line)[0].strip()
                
                try:
                    importlib.import_module(pkg_name)
                    results.append({"package": pkg_name, "installed": True})
                except ImportError:
                    results.append({
                        "package": pkg_name,
                        "installed": False,
                        "version_spec": line
                    })
        except Exception as e:
            logger.error(f"Failed to parse requirements.txt for {folder}: {e}")
    
    # Check pyproject.toml
    pyproject_file = folder / "pyproject.toml"
    if pyproject_file.is_file():
        try:
            with open(pyproject_file, "rb") as f:
                import tomllib
                data = tomllib.load(f)
            
            dependencies = []
            if isinstance(data.get("project"), dict):
                deps = data["project"].get("dependencies", [])
                for dep in deps:
                    if isinstance(dep, str):
                        pkg_name = re.split(r"[<>=!]", dep)[0].strip()
                        dependencies.append({"package": pkg_name})
            
            # Try optional-dependencies as well
            if isinstance(data.get("project"), dict) and isinstance(data["project"].get("optional-dependencies"), dict):
                for group in data["project"]["optional-dependencies"].values():
                    if isinstance(group, list):
                        for dep in group:
                            if isinstance(dep, str):
                                pkg_name = re.split(r"[<>=!]", dep)[0].strip()
                                dependencies.append({"package": pkg_name})
            
            # Try [tool.poetry.dependencies]
            elif isinstance(data.get("tool", {}).get("poetry"), dict) and \
                 isinstance(data["tool"]["poetry"].get("dependencies"), dict):
                for pkg_name in data["tool"]["poetry"]["dependencies"].keys():
                    if isinstance(pkg_name, str):
                        dependencies.append({"package": pkg_name})
            
            # Check each dependency
            for dep_info in dependencies:
                pkg_name = dep_info.get("package", "")
                if not pkg_name or any(r.get("package") == pkg_name and r.get("installed") for r in results):
                    continue
                    
                try:
                    importlib.import_module(pkg_name)
                    results.append({"package": pkg_name, "installed": True})
                except ImportError:
                    results.append({"package": pkg_name, "installed": False})
                    
        except Exception as e:
            logger.error(f"Failed to parse pyproject.toml for {folder}: {e}")
    
    # Return summary
    installed_count = sum(1 for r in results if r.get("installed"))
    missing_count = len(results) - installed_count
    
    return {
        "plugin_path": str(folder),
        "total": len(results),
        "installed": installed_count,
        "missing": missing_count,
        "details": results
    }