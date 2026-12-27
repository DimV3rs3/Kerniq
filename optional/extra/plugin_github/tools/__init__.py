"""GitHub Integration tools package."""

import importlib.util
import os
import sys

# Load core classes from main.py
_plugin_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_main_path = os.path.join(_plugin_dir, "main.py")
_pm_spec = importlib.util.spec_from_file_location("github_main", _main_path)
_pm_mod = importlib.util.module_from_spec(_pm_spec)
sys.modules["github_main"] = _pm_mod
_pm_spec.loader.exec_module(_pm_mod)


def create_tools(plugin) -> list:
    """Create tools for the plugin."""
    return [
        _pm_mod.GitHubAuthTool(),
        _pm_mod.GitHubRepoCreateTool(),
        _pm_mod.GitHubRepoListTool(),
        _pm_mod.GitHubRepoGetTool(),
        _pm_mod.GitHubRepoDeleteTool(),
        _pm_mod.GitHubRepoEditTool(),
        _pm_mod.GitHubBranchCreateTool(),
        _pm_mod.GitHubBranchDeleteTool(),
        _pm_mod.GitHubBranchListTool(),
        _pm_mod.GitHubFileCreateTool(),
        _pm_mod.GitHubFileReadTool(),
        _pm_mod.GitHubFileDeleteTool(),
        _pm_mod.GitHubIssueCreateTool(),
        _pm_mod.GitHubIssueListTool(),
        _pm_mod.GitHubPRCreateTool(),
        _pm_mod.GitHubPRListTool(),
        _pm_mod.GitHubPRMergeTool(),
        _pm_mod.GitHubSearchTool(),
        _pm_mod.GitHubRateLimitTool(),
        _pm_mod.GitHubCloneTool(),
        _pm_mod.GitHubForkTool(),
        _pm_mod.GitHubCommitListTool(),
        _pm_mod.GitHubUserInfoTool(),
        _pm_mod.GitHubTagCreateTool(),
        _pm_mod.GitHubTagListTool(),
        _pm_mod.GitHubReleaseCreateTool(),
        _pm_mod.GitHubReleaseListTool(),
        _pm_mod.GitHubWorkflowRunTool(),
        _pm_mod.GitHubWorkflowListTool(),
        _pm_mod.GitHubRepoStarTool(),
        _pm_mod.GitHubRepoTopicsTool(),
    ]
