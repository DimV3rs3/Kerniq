"""Plugin dependencies management commands."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from Kerniq.bootstrap import check_plugin_dependencies, install_plugin_dependencies


async def cmd_plugins_dependencies(
    args: argparse.Namespace,
) -> int:
    """Handle plugin dependencies commands."""
    if args.action == "check":
        return await cmd_deps_check(args.plugin)
    elif args.action == "install":
        return await cmd_deps_install(args.plugin)
    else:
        print("Usage: kerniq plugins dependencies check|install <plugin_name>")
        return 1


async def cmd_deps_check(plugin_name: str) -> int:
    """Check if plugin dependencies are met."""
    from Kerniq.devtools.paths import find_plugins_dirs

    plugin_dirs = find_plugins_dirs()
    plugin_folder = None
    
    for d in plugin_dirs:
        candidate = d / plugin_name
        if candidate.is_dir() and (candidate / "manifest.toml").is_file():
            plugin_folder = candidate
            break
    
    if not plugin_folder:
        print(f"Plugin '{plugin_name}' not found.")
        return 1
    
    result = check_plugin_dependencies(plugin_folder)
    
    print(f"Dependencies for {plugin_name}:")
    print(f"  Total: {result['total']}")
    print(f"  Installed: {result['installed']}")
    print(f"  Missing: {result['missing']}")
    
    if result['details']:
        print("\nDetails:")
        for item in result['details']:
            status = "✓" if item.get("installed") else "✗"
            spec = f" ({item.get('version_spec', '')})" if item.get("version_spec") else ""
            print(f"  {status} {item['package']}{spec}")
    
    return 0 if result['missing'] == 0 else 1


async def cmd_deps_install(plugin_name: str) -> int:
    """Install missing dependencies for a plugin."""
    from Kerniq.devtools.paths import find_plugins_dirs

    plugin_dirs = find_plugins_dirs()
    plugin_folder = None
    
    for d in plugin_dirs:
        candidate = d / plugin_name
        if candidate.is_dir() and (candidate / "manifest.toml").is_file():
            plugin_folder = candidate
            break
    
    if not plugin_folder:
        print(f"Plugin '{plugin_name}' not found.")
        return 1
    
    # First check what's missing
    result = check_plugin_dependencies(plugin_folder)
    
    if result['missing'] == 0:
        print("All dependencies already installed.")
        return 0
    
    print(f"Installing {result['missing']} missing dependency(-ies)...")
    install_result = install_plugin_dependencies(plugin_folder)
    
    print(f"\nInstallation complete:")
    print(f"  Total: {install_result['total']}")
    print(f"  Installed: {install_result['installed']}")
    print(f"  Failed: {install_result['failed']}")
    
    if install_result['details']:
        print("\nDetails:")
        for item in install_result['details']:
            status = "✓" if item.get("installed") else "✗"
            spec = f" ({item.get('version_spec', '')})" if item.get("version_spec") else ""
            print(f"  {status} {item['package']}{spec}")
    
    return 0 if install_result['failed'] == 0 else 1


def add_subparser(subparsers: argparse._SubParsersAction) -> None:
    """Add dependencies subcommand to plugins parser."""
    deps_parser = subparsers.add_parser(
        "dependencies",
        help="Manage plugin dependencies"
    )
    deps_sub = deps_parser.add_subparsers(dest="action")
    
    check_parser = deps_sub.add_parser(
        "check",
        help="Check if plugin dependencies are installed"
    )
    check_parser.add_argument("plugin", help="Plugin name to check")
    
    install_parser = deps_sub.add_parser(
        "install",
        help="Install missing dependencies for a plugin"
    )
    install_parser.add_argument("plugin", help="Plugin name to install dependencies for")
