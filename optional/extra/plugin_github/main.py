"""GitHub Integration Plugin: full GitHub API management via PyGithub."""

from __future__ import annotations

import logging
import re
import shutil
from pathlib import Path
from typing import Any, Dict, List, Optional

from Kerniq.plugins.base import Plugin, PluginContext
from Kerniq.plugins.manifest import PluginManifest
from Kerniq.interfaces.tools import Tool, ToolResult

logger = logging.getLogger(__name__)

# GitHub API base URL
_GITHUB_API_BASE = "https://api.github.com"

# Default token storage path
_DEFAULT_TOKEN_FILE = "github_token.txt"


def _get_token_file() -> Path:
    """Get the path to the token storage file."""
    cwd = Path.cwd()
    # Check workspace root first
    for candidate in [cwd / ".kerniq-github-token", cwd / ".github-token"]:
        if candidate.exists():
            return candidate
    # Fallback to current directory
    return cwd / _DEFAULT_TOKEN_FILE


def _load_token() -> Optional[str]:
    """Load GitHub token from file."""
    token_file = _get_token_file()
    if token_file.exists():
        try:
            return token_file.read_text(encoding="utf-8").strip()
        except Exception as e:
            logger.error(f"Failed to read token file: {e}")
    return None


def _save_token(token: str) -> bool:
    """Save GitHub token to file."""
    try:
        token_file = _get_token_file()
        token_file.write_text(token.strip(), encoding="utf-8")
        # Set restrictive permissions on Windows
        try:
            import os
            os.chmod(token_file, 0o600)
        except Exception:
            pass  # Windows may not support chmod
        return True
    except Exception as e:
        logger.error(f"Failed to save token: {e}")
        return False


def _delete_token() -> bool:
    """Delete stored GitHub token."""
    try:
        token_file = _get_token_file()
        if token_file.exists():
            token_file.unlink()
        return True
    except Exception as e:
        logger.error(f"Failed to delete token: {e}")
        return False


def _get_github_instance(token: Optional[str] = None):
    """Get a PyGithub Github instance."""
    try:
        from github import Github, Auth

        if token:
            auth = Auth.Token(token)
            return Github(auth=auth)
        else:
            return Github()
    except ImportError:
        raise ImportError(
            "PyGithub is not installed. Install it with: pip install PyGithub"
        )


def _safe_repo_name(name: str) -> str:
    """Sanitize repository name."""
    return re.sub(r"[^a-zA-Z0-9_\-\.]", "_", name)[:100]


class GitHubAuthTool(Tool):
    """Manage GitHub authentication tokens."""

    @property
    def tool_id(self) -> str:
        return "github_auth"

    @property
    def name(self) -> str:
        return "github_auth"

    @property
    def display_phrase(self) -> str:
        return "GitHub auth operations"

    @property
    def description(self) -> str:
        return (
            "Manage GitHub authentication. "
            "Use 'set' to store a personal access token, "
            "'get' to check if a token is set, "
            "'remove' to delete the stored token. "
            "Token is stored in .kerniq-github-token file in the workspace root."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "action": {
                    "type": "string",
                    "enum": ["set", "get", "remove"],
                    "description": "Action to perform: set, get, or remove token",
                },
                "token": {
                    "type": "string",
                    "description": "GitHub personal access token (required for 'set' action)",
                },
            },
            "required": ["action"],
        }

    @property
    def category(self) -> str:
        return "github"

    @property
    def risk_level(self) -> str:
        return "high"

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        action = arguments.get("action", "").lower()

        if action == "set":
            token = arguments.get("token", "").strip()
            if not token:
                return ToolResult(
                    tool_call_id=arguments.get("tool_call_id", ""),
                    tool_id=self.tool_id,
                    status="error",
                    success=False,
                    error="Token is required for 'set' action",
                    human_readable="Error: Please provide a GitHub personal access token.",
                )
            if _save_token(token):
                # Verify token by making a test API call
                try:
                    gh = _get_github_instance(token)
                    user = gh.get_user()
                    return ToolResult(
                        tool_call_id=arguments.get("tool_call_id", ""),
                        tool_id=self.tool_id,
                        status="success",
                        success=True,
                        output={"username": user.login, "authenticated": True},
                        human_readable=f"GitHub token saved and verified. Authenticated as: {user.login}",
                    )
                except Exception as e:
                    _delete_token()
                    return ToolResult(
                        tool_call_id=arguments.get("tool_call_id", ""),
                        tool_id=self.tool_id,
                        status="error",
                        success=False,
                        error=str(e),
                        human_readable=f"Error: Token is invalid. {str(e)}",
                    )
            else:
                return ToolResult(
                    tool_call_id=arguments.get("tool_call_id", ""),
                    tool_id=self.tool_id,
                    status="error",
                    success=False,
                    error="Failed to save token",
                    human_readable="Error: Could not save token to file.",
                )

        elif action == "get":
            token = _load_token()
            if token:
                try:
                    gh = _get_github_instance(token)
                    user = gh.get_user()
                    return ToolResult(
                        tool_call_id=arguments.get("tool_call_id", ""),
                        tool_id=self.tool_id,
                        status="success",
                        success=True,
                        output={
                            "authenticated": True,
                            "username": user.login,
                            "token_set": True,
                        },
                        human_readable=f"Authenticated as: {user.login}",
                    )
                except Exception as e:
                    return ToolResult(
                        tool_call_id=arguments.get("tool_call_id", ""),
                        tool_id=self.tool_id,
                        status="error",
                        success=False,
                        error=str(e),
                        human_readable=f"Error: Token is invalid. {str(e)}",
                    )
            else:
                return ToolResult(
                    tool_call_id=arguments.get("tool_call_id", ""),
                    tool_id=self.tool_id,
                    status="success",
                    success=True,
                    output={"authenticated": False, "token_set": False},
                    human_readable="No GitHub token is set.",
                )

        elif action == "remove":
            if _delete_token():
                return ToolResult(
                    tool_call_id=arguments.get("tool_call_id", ""),
                    tool_id=self.tool_id,
                    status="success",
                    success=True,
                    output={"removed": True},
                    human_readable="GitHub token removed.",
                )
            else:
                return ToolResult(
                    tool_call_id=arguments.get("tool_call_id", ""),
                    tool_id=self.tool_id,
                    status="error",
                    success=False,
                    error="Failed to remove token",
                    human_readable="Error: Could not remove token.",
                )

        else:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error=f"Unknown action: {action}",
                human_readable=f"Error: Unknown action '{action}'. Use 'set', 'get', or 'remove'.",
            )


class GitHubRepoCreateTool(Tool):
    """Create a new GitHub repository."""

    @property
    def tool_id(self) -> str:
        return "github_repo_create"

    @property
    def name(self) -> str:
        return "github_repo_create"

    @property
    def display_phrase(self) -> str:
        return "GitHub repo creation"

    @property
    def description(self) -> str:
        return (
            "Create a new GitHub repository. "
            "Options: name (required), description, private (bool), "
            "auto_init (bool), gitignore, license, allow_squash_merge, "
            "allow_merge_commit, allow_rebase_merge."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "Repository name (required)",
                },
                "description": {
                    "type": "string",
                    "description": "Repository description",
                },
                "private": {
                    "type": "boolean",
                    "description": "Whether the repository is private",
                    "default": False,
                },
                "auto_init": {
                    "type": "boolean",
                    "description": "Initialize with README",
                    "default": False,
                },
                "gitignore": {
                    "type": "string",
                    "description": "Gitignore template (e.g., Python, Node)",
                },
                "license": {
                    "type": "string",
                    "description": "License template (e.g., MIT, GPL-3.0)",
                },
            },
            "required": ["name"],
        }

    @property
    def category(self) -> str:
        return "github"

    @property
    def risk_level(self) -> str:
        return "high"

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        token = _load_token()
        if not token:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error="No GitHub token set",
                human_readable="Error: Please authenticate with GitHub first using github_auth tool.",
            )

        try:
            gh = _get_github_instance(token)
            user = gh.get_user()
            name = _safe_repo_name(arguments.get("name", ""))

            repo_args = {
                "name": name,
                "description": arguments.get("description"),
                "private": arguments.get("private", False),
                "auto_init": arguments.get("auto_init", False),
                "gitignore": arguments.get("gitignore"),
                "license_template": arguments.get("license"),
            }

            repo = user.create_repo(**{k: v for k, v in repo_args.items() if v is not None})

            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="success",
                success=True,
                output={
                    "full_name": repo.full_name,
                    "html_url": repo.html_url,
                    "private": repo.private,
                    "created": True,
                },
                human_readable=f"Repository created: {repo.html_url}",
            )
        except Exception as e:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error=str(e),
                human_readable=f"Error creating repository: {str(e)}",
            )


class GitHubRepoListTool(Tool):
    """List GitHub repositories."""

    @property
    def tool_id(self) -> str:
        return "github_repo_list"

    @property
    def name(self) -> str:
        return "github_repo_list"

    @property
    def display_phrase(self) -> str:
        return "GitHub repo listing"

    @property
    def description(self) -> str:
        return (
            "List GitHub repositories. "
            "Options: type (all/owner/public/private/fork/source/member), "
            "sort (created/updated/pushed/full_name), "
            "direction (asc/desc), per_page (1-100)."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "type": {
                    "type": "string",
                    "enum": ["all", "owner", "public", "private", "fork", "source", "member"],
                    "description": "Type of repositories to list",
                    "default": "all",
                },
                "sort": {
                    "type": "string",
                    "enum": ["created", "updated", "pushed", "full_name"],
                    "description": "Sort repositories by",
                    "default": "updated",
                },
                "direction": {
                    "type": "string",
                    "enum": ["asc", "desc"],
                    "description": "Sort direction",
                    "default": "desc",
                },
                "per_page": {
                    "type": "integer",
                    "description": "Results per page (1-100)",
                    "default": 30,
                },
            },
            "required": [],
        }

    @property
    def category(self) -> str:
        return "github"

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        token = _load_token()
        if not token:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error="No GitHub token set",
                human_readable="Error: Please authenticate with GitHub first.",
            )

        try:
            gh = _get_github_instance(token)
            user = gh.get_user()
            repo_type = arguments.get("type", "all")
            sort = arguments.get("sort", "updated")
            direction = arguments.get("direction", "desc")
            per_page = min(max(int(arguments.get("per_page", 30)), 1), 100)

            repos = list(
                user.get_repos(
                    type=repo_type, sort=sort, direction=direction, per_page=per_page
                )
            )

            result = []
            for repo in repos:
                result.append(
                    {
                        "full_name": repo.full_name,
                        "name": repo.name,
                        "description": repo.description,
                        "html_url": repo.html_url,
                        "private": repo.private,
                        "stars": repo.stargazers_count,
                        "forks": repo.forks_count,
                        "updated_at": str(repo.updated_at),
                    }
                )

            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="success",
                success=True,
                output={"repositories": result, "count": len(result)},
                human_readable=f"Found {len(result)} repositories.",
            )
        except Exception as e:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error=str(e),
                human_readable=f"Error listing repositories: {str(e)}",
            )


class GitHubRepoGetTool(Tool):
    """Get details of a specific GitHub repository."""

    @property
    def tool_id(self) -> str:
        return "github_repo_get"

    @property
    def name(self) -> str:
        return "github_repo_get"

    @property
    def display_phrase(self) -> str:
        return "GitHub repo details"

    @property
    def description(self) -> str:
        return "Get detailed information about a GitHub repository by full name (owner/repo)."

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "full_name": {
                    "type": "string",
                    "description": "Repository full name (e.g., owner/repo)",
                },
            },
            "required": ["full_name"],
        }

    @property
    def category(self) -> str:
        return "github"

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        token = _load_token()
        if not token:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error="No GitHub token set",
                human_readable="Error: Please authenticate with GitHub first.",
            )

        try:
            gh = _get_github_instance(token)
            repo = gh.get_repo(arguments.get("full_name", ""))

            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="success",
                success=True,
                output={
                    "full_name": repo.full_name,
                    "description": repo.description,
                    "html_url": repo.html_url,
                    "private": repo.private,
                    "stars": repo.stargazers_count,
                    "forks": repo.forks_count,
                    "open_issues": repo.open_issues_count,
                    "language": repo.language,
                    "default_branch": repo.default_branch,
                    "created_at": str(repo.created_at),
                    "updated_at": str(repo.updated_at),
                    "has_wiki": repo.has_wiki,
                    "has_issues": repo.has_issues,
                    "has_projects": repo.has_projects,
                },
                human_readable=f"Repository: {repo.html_url}\nDescription: {repo.description or 'N/A'}\nStars: {repo.stargazers_count} | Forks: {repo.forks_count}",
            )
        except Exception as e:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error=str(e),
                human_readable=f"Error getting repository: {str(e)}",
            )


class GitHubRepoDeleteTool(Tool):
    """Delete a GitHub repository."""

    @property
    def tool_id(self) -> str:
        return "github_repo_delete"

    @property
    def name(self) -> str:
        return "github_repo_delete"

    @property
    def display_phrase(self) -> str:
        return "GitHub repo deletion"

    @property
    def description(self) -> str:
        return (
            "Delete a GitHub repository. "
            "Requires confirm=true to prevent accidental deletion."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "full_name": {
                    "type": "string",
                    "description": "Repository full name (e.g., owner/repo)",
                },
                "confirm": {
                    "type": "boolean",
                    "description": "Must be true to confirm deletion",
                    "default": False,
                },
            },
            "required": ["full_name", "confirm"],
        }

    @property
    def category(self) -> str:
        return "github"

    @property
    def risk_level(self) -> str:
        return "critical"

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        if not arguments.get("confirm", False):
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error="Confirmation required",
                human_readable="Error: Set confirm=true to delete a repository.",
            )

        token = _load_token()
        if not token:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error="No GitHub token set",
                human_readable="Error: Please authenticate with GitHub first.",
            )

        try:
            gh = _get_github_instance(token)
            repo = gh.get_repo(arguments.get("full_name", ""))
            repo.delete()

            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="success",
                success=True,
                output={"deleted": True, "full_name": arguments.get("full_name")},
                human_readable=f"Repository deleted: {arguments.get('full_name')}",
            )
        except Exception as e:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error=str(e),
                human_readable=f"Error deleting repository: {str(e)}",
            )


class GitHubRepoEditTool(Tool):
    """Edit GitHub repository settings."""

    @property
    def tool_id(self) -> str:
        return "github_repo_edit"

    @property
    def name(self) -> str:
        return "github_repo_edit"

    @property
    def display_phrase(self) -> str:
        return "GitHub repo editing"

    @property
    def description(self) -> str:
        return (
            "Edit GitHub repository settings. "
            "Options: name, description, private, default_branch, "
            "has_issues, has_projects, has_wiki, allow_squash_merge, "
            "allow_merge_commit, allow_rebase_merge, delete_branch_on_merge."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "full_name": {
                    "type": "string",
                    "description": "Repository full name (e.g., owner/repo)",
                },
                "name": {"type": "string", "description": "New repository name"},
                "description": {"type": "string", "description": "New description"},
                "private": {
                    "type": "boolean",
                    "description": "Make repository private",
                },
                "default_branch": {
                    "type": "string",
                    "description": "New default branch name",
                },
                "has_issues": {
                    "type": "boolean",
                    "description": "Enable/disable issues",
                },
                "has_projects": {
                    "type": "boolean",
                    "description": "Enable/disable projects",
                },
                "has_wiki": {"type": "boolean", "description": "Enable/disable wiki"},
            },
            "required": ["full_name"],
        }

    @property
    def category(self) -> str:
        return "github"

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        token = _load_token()
        if not token:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error="No GitHub token set",
                human_readable="Error: Please authenticate with GitHub first.",
            )

        try:
            gh = _get_github_instance(token)
            repo = gh.get_repo(arguments.get("full_name", ""))

            edit_args = {}
            for key in [
                "name",
                "description",
                "private",
                "default_branch",
                "has_issues",
                "has_projects",
                "has_wiki",
            ]:
                if key in arguments:
                    edit_args[key] = arguments[key]

            if edit_args:
                repo.edit(**edit_args)

            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="success",
                success=True,
                output={"edited": True, "full_name": arguments.get("full_name")},
                human_readable=f"Repository settings updated: {arguments.get('full_name')}",
            )
        except Exception as e:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error=str(e),
                human_readable=f"Error editing repository: {str(e)}",
            )


class GitHubBranchCreateTool(Tool):
    """Create a new branch in a GitHub repository."""

    @property
    def tool_id(self) -> str:
        return "github_branch_create"

    @property
    def name(self) -> str:
        return "github_branch_create"

    @property
    def display_phrase(self) -> str:
        return "GitHub branch creation"

    @property
    def description(self) -> str:
        return (
            "Create a new branch from a reference commit or branch. "
            "Requires full_name, branch name, and optionally from_branch or from_sha."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "full_name": {
                    "type": "string",
                    "description": "Repository full name (e.g., owner/repo)",
                },
                "branch": {
                    "type": "string",
                    "description": "New branch name",
                },
                "from_branch": {
                    "type": "string",
                    "description": "Source branch to create from",
                },
                "from_sha": {
                    "type": "string",
                    "description": "Source commit SHA to create from",
                },
            },
            "required": ["full_name", "branch"],
        }

    @property
    def category(self) -> str:
        return "github"

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        token = _load_token()
        if not token:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error="No GitHub token set",
                human_readable="Error: Please authenticate with GitHub first.",
            )

        try:
            gh = _get_github_instance(token)
            repo = gh.get_repo(arguments.get("full_name", ""))
            branch_name = arguments.get("branch", "")

            # Get source reference
            if arguments.get("from_sha"):
                from_ref = arguments["from_sha"]
            elif arguments.get("from_branch"):
                from_branch = repo.get_branch(arguments["from_branch"])
                from_ref = from_branch.commit.sha
            else:
                from_ref = repo.get_branch(repo.default_branch).commit.sha

            repo.create_git_ref(
                ref=f"refs/heads/{branch_name}", sha=from_ref
            )

            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="success",
                success=True,
                output={"created": True, "branch": branch_name},
                human_readable=f"Branch created: {branch_name}",
            )
        except Exception as e:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error=str(e),
                human_readable=f"Error creating branch: {str(e)}",
            )


class GitHubBranchDeleteTool(Tool):
    """Delete a branch from a GitHub repository."""

    @property
    def tool_id(self) -> str:
        return "github_branch_delete"

    @property
    def name(self) -> str:
        return "github_branch_delete"

    @property
    def display_phrase(self) -> str:
        return "GitHub branch deletion"

    @property
    def description(self) -> str:
        return "Delete a branch from a repository. Requires full_name and branch name."

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "full_name": {
                    "type": "string",
                    "description": "Repository full name (e.g., owner/repo)",
                },
                "branch": {
                    "type": "string",
                    "description": "Branch name to delete",
                },
            },
            "required": ["full_name", "branch"],
        }

    @property
    def category(self) -> str:
        return "github"

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        token = _load_token()
        if not token:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error="No GitHub token set",
                human_readable="Error: Please authenticate with GitHub first.",
            )

        try:
            gh = _get_github_instance(token)
            repo = gh.get_repo(arguments.get("full_name", ""))
            branch_name = arguments.get("branch", "")

            ref = repo.get_git_ref(f"heads/{branch_name}")
            ref.delete()

            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="success",
                success=True,
                output={"deleted": True, "branch": branch_name},
                human_readable=f"Branch deleted: {branch_name}",
            )
        except Exception as e:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error=str(e),
                human_readable=f"Error deleting branch: {str(e)}",
            )


class GitHubBranchListTool(Tool):
    """List branches in a GitHub repository."""

    @property
    def tool_id(self) -> str:
        return "github_branch_list"

    @property
    def name(self) -> str:
        return "github_branch_list"

    @property
    def display_phrase(self) -> str:
        return "GitHub branch listing"

    @property
    def description(self) -> str:
        return "List all branches in a repository."

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "full_name": {
                    "type": "string",
                    "description": "Repository full name (e.g., owner/repo)",
                },
            },
            "required": ["full_name"],
        }

    @property
    def category(self) -> str:
        return "github"

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        token = _load_token()
        if not token:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error="No GitHub token set",
                human_readable="Error: Please authenticate with GitHub first.",
            )

        try:
            gh = _get_github_instance(token)
            repo = gh.get_repo(arguments.get("full_name", ""))
            branches = list(repo.get_branches())

            result = []
            for branch in branches:
                result.append(
                    {
                        "name": branch.name,
                        "commit_sha": branch.commit.sha,
                        "protected": branch.protected,
                    }
                )

            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="success",
                success=True,
                output={"branches": result, "count": len(result)},
                human_readable=f"Found {len(result)} branches.",
            )
        except Exception as e:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error=str(e),
                human_readable=f"Error listing branches: {str(e)}",
            )


class GitHubFileCreateTool(Tool):
    """Create or update a file in a GitHub repository."""

    @property
    def tool_id(self) -> str:
        return "github_file_create"

    @property
    def name(self) -> str:
        return "github_file_create"

    @property
    def display_phrase(self) -> str:
        return "GitHub file creation"

    @property
    def description(self) -> str:
        return (
            "Create or update a file in a GitHub repository. "
            "Requires full_name, path, content, and message."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "full_name": {
                    "type": "string",
                    "description": "Repository full name (e.g., owner/repo)",
                },
                "path": {
                    "type": "string",
                    "description": "File path in the repository",
                },
                "content": {
                    "type": "string",
                    "description": "File content (will be base64 encoded)",
                },
                "message": {
                    "type": "string",
                    "description": "Commit message",
                },
                "branch": {
                    "type": "string",
                    "description": "Branch to commit to (default: main or master)",
                },
            },
            "required": ["full_name", "path", "content", "message"],
        }

    @property
    def category(self) -> str:
        return "github"

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        import base64

        token = _load_token()
        if not token:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error="No GitHub token set",
                human_readable="Error: Please authenticate with GitHub first.",
            )

        try:
            gh = _get_github_instance(token)
            repo = gh.get_repo(arguments.get("full_name", ""))
            file_path = arguments.get("path", "")
            content = arguments.get("content", "")
            message = arguments.get("message", "")
            branch = arguments.get("branch") or repo.default_branch

            # Base64 encode the content
            content_b64 = base64.b64encode(content.encode("utf-8")).decode("utf-8")

            # Check if file exists
            try:
                existing_file = repo.get_contents(file_path, ref=branch)
                # Update existing file
                repo.update_file(
                    path=file_path,
                    message=message,
                    content=content_b64,
                    sha=existing_file.sha,
                    branch=branch,
                )
            except Exception:
                # Create new file
                repo.create_file(
                    path=file_path,
                    message=message,
                    content=content_b64,
                    branch=branch,
                )

            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="success",
                success=True,
                output={"created": True, "path": file_path, "branch": branch},
                human_readable=f"File created/updated: {file_path} in {branch}",
            )
        except Exception as e:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error=str(e),
                human_readable=f"Error creating file: {str(e)}",
            )


class GitHubFileReadTool(Tool):
    """Read a file from a GitHub repository."""

    @property
    def tool_id(self) -> str:
        return "github_file_read"

    @property
    def name(self) -> str:
        return "github_file_read"

    @property
    def display_phrase(self) -> str:
        return "GitHub file reading"

    @property
    def description(self) -> str:
        return "Read a file from a GitHub repository. Requires full_name and path."

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "full_name": {
                    "type": "string",
                    "description": "Repository full name (e.g., owner/repo)",
                },
                "path": {
                    "type": "string",
                    "description": "File path in the repository",
                },
                "branch": {
                    "type": "string",
                    "description": "Branch to read from (default: main or master)",
                },
            },
            "required": ["full_name", "path"],
        }

    @property
    def category(self) -> str:
        return "github"

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        import base64

        token = _load_token()
        if not token:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error="No GitHub token set",
                human_readable="Error: Please authenticate with GitHub first.",
            )

        try:
            gh = _get_github_instance(token)
            repo = gh.get_repo(arguments.get("full_name", ""))
            file_path = arguments.get("path", "")
            branch = arguments.get("branch") or repo.default_branch

            file_content = repo.get_contents(file_path, ref=branch)

            if isinstance(file_content, list):
                return ToolResult(
                    tool_call_id=arguments.get("tool_call_id", ""),
                    tool_id=self.tool_id,
                    status="error",
                    success=False,
                    error="Path is a directory",
                    human_readable=f"Error: {file_path} is a directory, not a file.",
                )

            content = base64.b64decode(file_content.content).decode("utf-8")

            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="success",
                success=True,
                output={
                    "path": file_path,
                    "branch": branch,
                    "size": file_content.size,
                    "content": content,
                },
                human_readable=f"File read: {file_path} ({file_content.size} bytes)",
            )
        except Exception as e:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error=str(e),
                human_readable=f"Error reading file: {str(e)}",
            )


class GitHubFileDeleteTool(Tool):
    """Delete a file from a GitHub repository."""

    @property
    def tool_id(self) -> str:
        return "github_file_delete"

    @property
    def name(self) -> str:
        return "github_file_delete"

    @property
    def display_phrase(self) -> str:
        return "GitHub file deletion"

    @property
    def description(self) -> str:
        return (
            "Delete a file from a GitHub repository. "
            "Requires full_name, path, message, and sha."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "full_name": {
                    "type": "string",
                    "description": "Repository full name (e.g., owner/repo)",
                },
                "path": {
                    "type": "string",
                    "description": "File path to delete",
                },
                "message": {
                    "type": "string",
                    "description": "Commit message",
                },
                "sha": {
                    "type": "string",
                    "description": "File SHA (required for deletion)",
                },
                "branch": {
                    "type": "string",
                    "description": "Branch to delete from",
                },
            },
            "required": ["full_name", "path", "message", "sha"],
        }

    @property
    def category(self) -> str:
        return "github"

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        token = _load_token()
        if not token:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error="No GitHub token set",
                human_readable="Error: Please authenticate with GitHub first.",
            )

        try:
            gh = _get_github_instance(token)
            repo = gh.get_repo(arguments.get("full_name", ""))
            file_path = arguments.get("path", "")
            message = arguments.get("message", "")
            sha = arguments.get("sha", "")
            branch = arguments.get("branch") or repo.default_branch

            repo.delete_file(
                path=file_path, message=message, sha=sha, branch=branch
            )

            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="success",
                success=True,
                output={"deleted": True, "path": file_path},
                human_readable=f"File deleted: {file_path}",
            )
        except Exception as e:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error=str(e),
                human_readable=f"Error deleting file: {str(e)}",
            )


class GitHubIssueCreateTool(Tool):
    """Create an issue in a GitHub repository."""

    @property
    def tool_id(self) -> str:
        return "github_issue_create"

    @property
    def name(self) -> str:
        return "github_issue_create"

    @property
    def display_phrase(self) -> str:
        return "GitHub issue creation"

    @property
    def description(self) -> str:
        return (
            "Create an issue in a GitHub repository. "
            "Requires full_name and title. Optional: body, labels, assignees."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "full_name": {
                    "type": "string",
                    "description": "Repository full name (e.g., owner/repo)",
                },
                "title": {
                    "type": "string",
                    "description": "Issue title (required)",
                },
                "body": {
                    "type": "string",
                    "description": "Issue body/description",
                },
                "labels": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Labels to add",
                },
                "assignees": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Usernames to assign",
                },
            },
            "required": ["full_name", "title"],
        }

    @property
    def category(self) -> str:
        return "github"

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        token = _load_token()
        if not token:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error="No GitHub token set",
                human_readable="Error: Please authenticate with GitHub first.",
            )

        try:
            gh = _get_github_instance(token)
            repo = gh.get_repo(arguments.get("full_name", ""))
            title = arguments.get("title", "")
            body = arguments.get("body")
            labels = arguments.get("labels", [])
            assignees = arguments.get("assignees", [])

            issue = repo.create_issue(
                title=title,
                body=body,
                labels=labels if labels else None,
                assignees=assignees if assignees else None,
            )

            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="success",
                success=True,
                output={
                    "number": issue.number,
                    "html_url": issue.html_url,
                    "state": issue.state,
                },
                human_readable=f"Issue created: #{issue.number} - {issue.html_url}",
            )
        except Exception as e:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error=str(e),
                human_readable=f"Error creating issue: {str(e)}",
            )


class GitHubIssueListTool(Tool):
    """List issues in a GitHub repository."""

    @property
    def tool_id(self) -> str:
        return "github_issue_list"

    @property
    def name(self) -> str:
        return "github_issue_list"

    @property
    def display_phrase(self) -> str:
        return "GitHub issue listing"

    @property
    def description(self) -> str:
        return (
            "List issues in a repository. "
            "Options: state (open/closed/all), labels, sort, direction."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "full_name": {
                    "type": "string",
                    "description": "Repository full name (e.g., owner/repo)",
                },
                "state": {
                    "type": "string",
                    "enum": ["open", "closed", "all"],
                    "description": "Issue state",
                    "default": "open",
                },
                "labels": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Filter by labels",
                },
                "sort": {
                    "type": "string",
                    "enum": ["created", "updated", "comments"],
                    "description": "Sort issues by",
                    "default": "created",
                },
                "direction": {
                    "type": "string",
                    "enum": ["asc", "desc"],
                    "description": "Sort direction",
                    "default": "desc",
                },
            },
            "required": ["full_name"],
        }

    @property
    def category(self) -> str:
        return "github"

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        token = _load_token()
        if not token:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error="No GitHub token set",
                human_readable="Error: Please authenticate with GitHub first.",
            )

        try:
            gh = _get_github_instance(token)
            repo = gh.get_repo(arguments.get("full_name", ""))
            state = arguments.get("state", "open")
            sort = arguments.get("sort", "created")
            direction = arguments.get("direction", "desc")
            labels = arguments.get("labels", [])

            issues = list(
                repo.get_issues(
                    state=state, sort=sort, direction=direction, labels=labels or None
                )
            )

            result = []
            for issue in issues[:50]:  # Limit to 50 results
                result.append(
                    {
                        "number": issue.number,
                        "title": issue.title,
                        "state": issue.state,
                        "html_url": issue.html_url,
                        "created_at": str(issue.created_at),
                        "labels": [label.name for label in issue.labels],
                    }
                )

            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="success",
                success=True,
                output={"issues": result, "count": len(result)},
                human_readable=f"Found {len(result)} issues.",
            )
        except Exception as e:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error=str(e),
                human_readable=f"Error listing issues: {str(e)}",
            )


class GitHubPRCreateTool(Tool):
    """Create a pull request in a GitHub repository."""

    @property
    def tool_id(self) -> str:
        return "github_pr_create"

    @property
    def name(self) -> str:
        return "github_pr_create"

    @property
    def display_phrase(self) -> str:
        return "GitHub PR creation"

    @property
    def description(self) -> str:
        return (
            "Create a pull request. "
            "Requires full_name, title, head (source branch), base (target branch)."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "full_name": {
                    "type": "string",
                    "description": "Repository full name (e.g., owner/repo)",
                },
                "title": {
                    "type": "string",
                    "description": "PR title (required)",
                },
                "body": {
                    "type": "string",
                    "description": "PR description",
                },
                "head": {
                    "type": "string",
                    "description": "Source branch (required)",
                },
                "base": {
                    "type": "string",
                    "description": "Target branch (required)",
                },
                "draft": {
                    "type": "boolean",
                    "description": "Create as draft PR",
                    "default": False,
                },
            },
            "required": ["full_name", "title", "head", "base"],
        }

    @property
    def category(self) -> str:
        return "github"

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        token = _load_token()
        if not token:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error="No GitHub token set",
                human_readable="Error: Please authenticate with GitHub first.",
            )

        try:
            gh = _get_github_instance(token)
            repo = gh.get_repo(arguments.get("full_name", ""))
            title = arguments.get("title", "")
            head = arguments.get("head", "")
            base = arguments.get("base", "")
            body = arguments.get("body")
            draft = arguments.get("draft", False)

            pr = repo.create_pull(
                title=title, body=body, head=head, base=base, draft=draft
            )

            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="success",
                success=True,
                output={
                    "number": pr.number,
                    "html_url": pr.html_url,
                    "state": pr.state,
                },
                human_readable=f"PR created: #{pr.number} - {pr.html_url}",
            )
        except Exception as e:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error=str(e),
                human_readable=f"Error creating PR: {str(e)}",
            )


class GitHubPRListTool(Tool):
    """List pull requests in a GitHub repository."""

    @property
    def tool_id(self) -> str:
        return "github_pr_list"

    @property
    def name(self) -> str:
        return "github_pr_list"

    @property
    def display_phrase(self) -> str:
        return "GitHub PR listing"

    @property
    def description(self) -> str:
        return "List pull requests in a repository."

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "full_name": {
                    "type": "string",
                    "description": "Repository full name (e.g., owner/repo)",
                },
                "state": {
                    "type": "string",
                    "enum": ["open", "closed", "all"],
                    "description": "PR state",
                    "default": "open",
                },
                "sort": {
                    "type": "string",
                    "enum": ["created", "updated", "popularity", "long-running"],
                    "description": "Sort PRs by",
                    "default": "created",
                },
            },
            "required": ["full_name"],
        }

    @property
    def category(self) -> str:
        return "github"

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        token = _load_token()
        if not token:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error="No GitHub token set",
                human_readable="Error: Please authenticate with GitHub first.",
            )

        try:
            gh = _get_github_instance(token)
            repo = gh.get_repo(arguments.get("full_name", ""))
            state = arguments.get("state", "open")
            sort = arguments.get("sort", "created")

            prs = list(repo.get_pulls(state=state, sort=sort))

            result = []
            for pr in prs[:50]:  # Limit to 50 results
                result.append(
                    {
                        "number": pr.number,
                        "title": pr.title,
                        "state": pr.state,
                        "html_url": pr.html_url,
                        "head": pr.head.ref,
                        "base": pr.base.ref,
                        "created_at": str(pr.created_at),
                    }
                )

            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="success",
                success=True,
                output={"pull_requests": result, "count": len(result)},
                human_readable=f"Found {len(result)} pull requests.",
            )
        except Exception as e:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error=str(e),
                human_readable=f"Error listing PRs: {str(e)}",
            )


class GitHubPRMergeTool(Tool):
    """Merge a pull request."""

    @property
    def tool_id(self) -> str:
        return "github_pr_merge"

    @property
    def name(self) -> str:
        return "github_pr_merge"

    @property
    def display_phrase(self) -> str:
        return "GitHub PR merging"

    @property
    def description(self) -> str:
        return (
            "Merge a pull request. "
            "Requires full_name, pr_number, and merge_method (merge/squash/rebase)."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "full_name": {
                    "type": "string",
                    "description": "Repository full name (e.g., owner/repo)",
                },
                "pr_number": {
                    "type": "integer",
                    "description": "Pull request number",
                },
                "merge_method": {
                    "type": "string",
                    "enum": ["merge", "squash", "rebase"],
                    "description": "Merge method",
                    "default": "merge",
                },
                "commit_title": {
                    "type": "string",
                    "description": "Title for squash/rebase commit",
                },
                "commit_message": {
                    "type": "string",
                    "description": "Message for squash/rebase commit",
                },
            },
            "required": ["full_name", "pr_number"],
        }

    @property
    def category(self) -> str:
        return "github"

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        token = _load_token()
        if not token:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error="No GitHub token set",
                human_readable="Error: Please authenticate with GitHub first.",
            )

        try:
            gh = _get_github_instance(token)
            repo = gh.get_repo(arguments.get("full_name", ""))
            pr_number = arguments.get("pr_number", 0)
            merge_method = arguments.get("merge_method", "merge")

            pr = repo.get_pull(pr_number)
            pr.merge(merge=merge_method)

            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="success",
                success=True,
                output={"merged": True, "pr_number": pr_number},
                human_readable=f"PR #{pr_number} merged.",
            )
        except Exception as e:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error=str(e),
                human_readable=f"Error merging PR: {str(e)}",
            )


class GitHubSearchTool(Tool):
    """Search GitHub repositories, code, issues, and users."""

    @property
    def tool_id(self) -> str:
        return "github_search"

    @property
    def name(self) -> str:
        return "github_search"

    @property
    def display_phrase(self) -> str:
        return "GitHub search"

    @property
    def description(self) -> str:
        return (
            "Search GitHub for repositories, code, issues, and users. "
            "Type can be: repos, code, issues, users."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "type": {
                    "type": "string",
                    "enum": ["repos", "code", "issues", "users"],
                    "description": "Search type",
                    "default": "repos",
                },
                "query": {
                    "type": "string",
                    "description": "Search query (required)",
                },
                "sort": {
                    "type": "string",
                    "description": "Sort field (e.g., stars, forks)",
                },
                "order": {
                    "type": "string",
                    "enum": ["asc", "desc"],
                    "description": "Sort order",
                },
            },
            "required": ["type", "query"],
        }

    @property
    def category(self) -> str:
        return "github"

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        token = _load_token()
        if not token:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error="No GitHub token set",
                human_readable="Error: Please authenticate with GitHub first.",
            )

        try:
            gh = _get_github_instance(token)
            search_type = arguments.get("type", "repos")
            query = arguments.get("query", "")
            sort = arguments.get("sort")
            order = arguments.get("order", "desc")

            if search_type == "repos":
                results = gh.search_repositories(query, sort=sort, direction=order)
            elif search_type == "code":
                results = gh.search_code(query, sort=sort, direction=order)
            elif search_type == "issues":
                results = gh.search_issues(query, sort=sort, direction=order)
            elif search_type == "users":
                results = gh.search_users(query, sort=sort, direction=order)
            else:
                return ToolResult(
                    tool_call_id=arguments.get("tool_call_id", ""),
                    tool_id=self.tool_id,
                    status="error",
                    success=False,
                    error=f"Unknown search type: {search_type}",
                    human_readable=f"Error: Unknown search type '{search_type}'.",
                )

            items = []
            for item in list(results)[:20]:  # Limit to 20 results
                if search_type == "repos":
                    items.append(
                        {
                            "full_name": item.full_name,
                            "description": item.description,
                            "html_url": item.html_url,
                            "stars": item.stargazers_count,
                            "forks": item.forks_count,
                        }
                    )
                elif search_type == "code":
                    items.append(
                        {
                            "name": item.name,
                            "path": item.path,
                            "repository": item.repository.full_name,
                            "html_url": item.html_url,
                        }
                    )
                elif search_type == "issues":
                    items.append(
                        {
                            "title": item.title,
                            "number": item.number,
                            "state": item.state,
                            "html_url": item.html_url,
                            "repository": item.repository.full_name,
                        }
                    )
                elif search_type == "users":
                    items.append(
                        {
                            "login": item.login,
                            "type": item.type,
                            "html_url": item.html_url,
                            "avatar_url": item.avatar_url,
                        }
                    )

            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="success",
                success=True,
                output={
                    "type": search_type,
                    "query": query,
                    "results": items,
                    "count": len(items),
                },
                human_readable=f"Found {len(items)} results for '{query}'.",
            )
        except Exception as e:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error=str(e),
                human_readable=f"Error searching: {str(e)}",
            )


class GitHubRateLimitTool(Tool):
    """Check GitHub API rate limit."""

    @property
    def tool_id(self) -> str:
        return "github_rate_limit"

    @property
    def name(self) -> str:
        return "github_rate_limit"

    @property
    def display_phrase(self) -> str:
        return "GitHub rate limit check"

    @property
    def description(self) -> str:
        return "Check current GitHub API rate limit status."

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {"type": "object", "properties": {}, "required": []}

    @property
    def category(self) -> str:
        return "github"

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        token = _load_token()
        if not token:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error="No GitHub token set",
                human_readable="Error: Please authenticate with GitHub first.",
            )

        try:
            gh = _get_github_instance(token)
            rate_limit = gh.get_rate_limit()

            core = rate_limit.core
            graphql = rate_limit.graphql
            search = rate_limit.search

            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="success",
                success=True,
                output={
                    "core": {
                        "limit": core.limit,
                        "remaining": core.remaining,
                        "reset": str(core.reset),
                    },
                    "graphql": {
                        "limit": graphql.limit,
                        "remaining": graphql.remaining,
                        "reset": str(graphql.reset),
                    },
                    "search": {
                        "limit": search.limit,
                        "remaining": search.remaining,
                        "reset": str(search.reset),
                    },
                },
                human_readable=(
                    f"Core API: {core.remaining}/{core.limit} requests remaining "
                    f"(resets at {core.reset})"
                ),
            )
        except Exception as e:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error=str(e),
                human_readable=f"Error checking rate limit: {str(e)}",
            )


class GitHubCloneTool(Tool):
    """Clone a GitHub repository to the workspace."""

    @property
    def tool_id(self) -> str:
        return "github_clone"

    @property
    def name(self) -> str:
        return "github_clone"

    @property
    def display_phrase(self) -> str:
        return "GitHub cloning"

    @property
    def description(self) -> str:
        return (
            "Clone a GitHub repository to the workspace. "
            "Supports both public and private repositories (with auth)."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": "Repository URL (e.g., https://github.com/owner/repo.git)",
                },
                "target_dir": {
                    "type": "string",
                    "description": "Target directory name (optional)",
                },
                "branch": {
                    "type": "string",
                    "description": "Branch to clone (optional)",
                },
            },
            "required": ["url"],
        }

    @property
    def category(self) -> str:
        return "github"

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        import subprocess

        url = arguments.get("url", "")
        target_dir = arguments.get("target_dir")
        branch = arguments.get("branch")

        # Determine target directory
        if target_dir:
            target = Path(target_dir)
        else:
            # Extract repo name from URL
            repo_name = url.rstrip("/").split("/")[-1].replace(".git", "")
            target = Path(repo_name)

        if target.exists():
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error="Directory already exists",
                human_readable=f"Error: Directory '{target}' already exists.",
            )

        try:
            cmd = ["git", "clone", url, str(target)]
            if branch:
                cmd.insert(3, "-b")
                cmd.insert(4, branch)

            result = subprocess.run(
                cmd, capture_output=True, text=True, timeout=300
            )

            if result.returncode == 0:
                return ToolResult(
                    tool_call_id=arguments.get("tool_call_id", ""),
                    tool_id=self.tool_id,
                    status="success",
                    success=True,
                    output={"cloned": True, "path": str(target)},
                    human_readable=f"Repository cloned to: {target}",
                )
            else:
                return ToolResult(
                    tool_call_id=arguments.get("tool_call_id", ""),
                    tool_id=self.tool_id,
                    status="error",
                    success=False,
                    error=result.stderr,
                    human_readable=f"Error cloning: {result.stderr}",
                )
        except subprocess.TimeoutExpired:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error="Clone timed out",
                human_readable="Error: Clone operation timed out.",
            )
        except Exception as e:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error=str(e),
                human_readable=f"Error cloning: {str(e)}",
            )


class GitHubForkTool(Tool):
    """Fork a GitHub repository."""

    @property
    def tool_id(self) -> str:
        return "github_fork"

    @property
    def name(self) -> str:
        return "github_fork"

    @property
    def display_phrase(self) -> str:
        return "GitHub forking"

    @property
    def description(self) -> str:
        return "Fork a GitHub repository to your account."

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "full_name": {
                    "type": "string",
                    "description": "Repository full name (e.g., owner/repo)",
                },
                "organization": {
                    "type": "string",
                    "description": "Organization to fork to (optional)",
                },
            },
            "required": ["full_name"],
        }

    @property
    def category(self) -> str:
        return "github"

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        token = _load_token()
        if not token:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error="No GitHub token set",
                human_readable="Error: Please authenticate with GitHub first.",
            )

        try:
            gh = _get_github_instance(token)
            repo = gh.get_repo(arguments.get("full_name", ""))
            org = arguments.get("organization")

            if org:
                fork = repo.create_fork(organization=org)
            else:
                fork = repo.create_fork()

            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="success",
                success=True,
                output={
                    "full_name": fork.full_name,
                    "html_url": fork.html_url,
                },
                human_readable=f"Repository forked: {fork.html_url}",
            )
        except Exception as e:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error=str(e),
                human_readable=f"Error forking: {str(e)}",
            )


class GitHubCommitListTool(Tool):
    """List commits in a GitHub repository."""

    @property
    def tool_id(self) -> str:
        return "github_commit_list"

    @property
    def name(self) -> str:
        return "github_commit_list"

    @property
    def display_phrase(self) -> str:
        return "GitHub commit listing"

    @property
    def description(self) -> str:
        return "List commits in a repository."

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "full_name": {
                    "type": "string",
                    "description": "Repository full name (e.g., owner/repo)",
                },
                "sha": {
                    "type": "string",
                    "description": "Branch or commit SHA to list commits from",
                },
                "path": {
                    "type": "string",
                    "description": "Limit commits to those affecting this path",
                },
                "per_page": {
                    "type": "integer",
                    "description": "Results per page (1-100)",
                    "default": 30,
                },
            },
            "required": ["full_name"],
        }

    @property
    def category(self) -> str:
        return "github"

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        token = _load_token()
        if not token:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error="No GitHub token set",
                human_readable="Error: Please authenticate with GitHub first.",
            )

        try:
            gh = _get_github_instance(token)
            repo = gh.get_repo(arguments.get("full_name", ""))
            sha = arguments.get("sha")
            path = arguments.get("path")
            per_page = min(max(int(arguments.get("per_page", 30)), 1), 100)

            commits = list(repo.get_commits(sha=sha, path=path, per_page=per_page))

            result = []
            for commit in commits:
                result.append(
                    {
                        "sha": commit.sha,
                        "message": commit.commit.message,
                        "author": commit.commit.author.name,
                        "date": str(commit.commit.author.date),
                        "html_url": commit.html_url,
                    }
                )

            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="success",
                success=True,
                output={"commits": result, "count": len(result)},
                human_readable=f"Found {len(result)} commits.",
            )
        except Exception as e:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error=str(e),
                human_readable=f"Error listing commits: {str(e)}",
            )


class GitHubUserInfoTool(Tool):
    """Get information about the authenticated GitHub user."""

    @property
    def tool_id(self) -> str:
        return "github_user_info"

    @property
    def name(self) -> str:
        return "github_user_info"

    @property
    def display_phrase(self) -> str:
        return "GitHub user info"

    @property
    def description(self) -> str:
        return "Get information about the authenticated GitHub user."

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {"type": "object", "properties": {}, "required": []}

    @property
    def category(self) -> str:
        return "github"

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        token = _load_token()
        if not token:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error="No GitHub token set",
                human_readable="Error: Please authenticate with GitHub first.",
            )

        try:
            gh = _get_github_instance(token)
            user = gh.get_user()

            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="success",
                success=True,
                output={
                    "login": user.login,
                    "name": user.name,
                    "email": user.email,
                    "bio": user.bio,
                    "html_url": user.html_url,
                    "avatar_url": user.avatar_url,
                    "public_repos": user.public_repos,
                    "public_gists": user.public_gists,
                    "followers": user.followers,
                    "following": user.following,
                    "created_at": str(user.created_at),
                },
                human_readable=(
                    f"GitHub User: {user.login}\n"
                    f"Name: {user.name or 'N/A'}\n"
                    f"Repos: {user.public_repos} | Followers: {user.followers}"
                ),
            )
        except Exception as e:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error=str(e),
                human_readable=f"Error getting user info: {str(e)}",
            )


class GitHubTagCreateTool(Tool):
    """Create a tag in a GitHub repository."""

    @property
    def tool_id(self) -> str:
        return "github_tag_create"

    @property
    def name(self) -> str:
        return "github_tag_create"

    @property
    def display_phrase(self) -> str:
        return "GitHub tag creation"

    @property
    def description(self) -> str:
        return (
            "Create a lightweight or annotated tag in a repository. "
            "Requires full_name, tag name, and optionally message and sha."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "full_name": {
                    "type": "string",
                    "description": "Repository full name (e.g., owner/repo)",
                },
                "tag": {
                    "type": "string",
                    "description": "Tag name (required)",
                },
                "message": {
                    "type": "string",
                    "description": "Tag message (for annotated tags)",
                },
                "sha": {
                    "type": "string",
                    "description": "Commit SHA to tag (optional, defaults to HEAD)",
                },
            },
            "required": ["full_name", "tag"],
        }

    @property
    def category(self) -> str:
        return "github"

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        token = _load_token()
        if not token:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error="No GitHub token set",
                human_readable="Error: Please authenticate with GitHub first.",
            )

        try:
            gh = _get_github_instance(token)
            repo = gh.get_repo(arguments.get("full_name", ""))
            tag_name = arguments.get("tag", "")
            message = arguments.get("message")
            sha = arguments.get("sha")

            if message and sha:
                # Create annotated tag
                ref = repo.create_git_tag(tag=tag_name, message=message, sha=sha)
                repo.create_git_ref(ref=f"refs/tags/{tag_name}", sha=ref.sha)
            else:
                # Create lightweight tag
                if sha:
                    ref_sha = sha
                else:
                    ref_sha = repo.get_branch(repo.default_branch).commit.sha
                repo.create_git_ref(ref=f"refs/tags/{tag_name}", sha=ref_sha)

            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="success",
                success=True,
                output={"created": True, "tag": tag_name},
                human_readable=f"Tag created: {tag_name}",
            )
        except Exception as e:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error=str(e),
                human_readable=f"Error creating tag: {str(e)}",
            )


class GitHubTagListTool(Tool):
    """List tags in a GitHub repository."""

    @property
    def tool_id(self) -> str:
        return "github_tag_list"

    @property
    def name(self) -> str:
        return "github_tag_list"

    @property
    def display_phrase(self) -> str:
        return "GitHub tag listing"

    @property
    def description(self) -> str:
        return "List all tags in a repository."

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "full_name": {
                    "type": "string",
                    "description": "Repository full name (e.g., owner/repo)",
                },
            },
            "required": ["full_name"],
        }

    @property
    def category(self) -> str:
        return "github"

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        token = _load_token()
        if not token:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error="No GitHub token set",
                human_readable="Error: Please authenticate with GitHub first.",
            )

        try:
            gh = _get_github_instance(token)
            repo = gh.get_repo(arguments.get("full_name", ""))
            tags = list(repo.get_tags())

            result = []
            for tag in tags[:50]:  # Limit to 50 results
                result.append(
                    {
                        "name": tag.name,
                        "commit_sha": tag.commit.sha,
                        "url": tag.url,
                    }
                )

            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="success",
                success=True,
                output={"tags": result, "count": len(result)},
                human_readable=f"Found {len(result)} tags.",
            )
        except Exception as e:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error=str(e),
                human_readable=f"Error listing tags: {str(e)}",
            )


class GitHubReleaseCreateTool(Tool):
    """Create a GitHub release."""

    @property
    def tool_id(self) -> str:
        return "github_release_create"

    @property
    def name(self) -> str:
        return "github_release_create"

    @property
    def display_phrase(self) -> str:
        return "GitHub release creation"

    @property
    def description(self) -> str:
        return (
            "Create a GitHub release. "
            "Requires full_name, tag_name, target_commitish, and name."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "full_name": {
                    "type": "string",
                    "description": "Repository full name (e.g., owner/repo)",
                },
                "tag_name": {
                    "type": "string",
                    "description": "Tag name for the release (required)",
                },
                "target_commitish": {
                    "type": "string",
                    "description": "Branch or commit SHA (required)",
                },
                "name": {
                    "type": "string",
                    "description": "Release name/title (required)",
                },
                "body": {
                    "type": "string",
                    "description": "Release description",
                },
                "draft": {
                    "type": "boolean",
                    "description": "Create as draft release",
                    "default": False,
                },
                "prerelease": {
                    "type": "boolean",
                    "description": "Mark as prerelease",
                    "default": False,
                },
            },
            "required": ["full_name", "tag_name", "target_commitish", "name"],
        }

    @property
    def category(self) -> str:
        return "github"

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        token = _load_token()
        if not token:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error="No GitHub token set",
                human_readable="Error: Please authenticate with GitHub first.",
            )

        try:
            gh = _get_github_instance(token)
            repo = gh.get_repo(arguments.get("full_name", ""))
            tag_name = arguments.get("tag_name", "")
            target_commitish = arguments.get("target_commitish", "")
            name = arguments.get("name", "")
            body = arguments.get("body")
            draft = arguments.get("draft", False)
            prerelease = arguments.get("prerelease", False)

            release = repo.create_git_release(
                tag=tag_name,
                name=name,
                message=body or name,
                target_commitish=target_commitish,
                draft=draft,
                prerelease=prerelease,
            )

            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="success",
                success=True,
                output={
                    "tag_name": release.tag_name,
                    "html_url": release.html_url,
                    "draft": release.draft,
                },
                human_readable=f"Release created: {release.html_url}",
            )
        except Exception as e:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error=str(e),
                human_readable=f"Error creating release: {str(e)}",
            )


class GitHubReleaseListTool(Tool):
    """List releases in a GitHub repository."""

    @property
    def tool_id(self) -> str:
        return "github_release_list"

    @property
    def name(self) -> str:
        return "github_release_list"

    @property
    def display_phrase(self) -> str:
        return "GitHub release listing"

    @property
    def description(self) -> str:
        return "List all releases in a repository."

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "full_name": {
                    "type": "string",
                    "description": "Repository full name (e.g., owner/repo)",
                },
            },
            "required": ["full_name"],
        }

    @property
    def category(self) -> str:
        return "github"

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        token = _load_token()
        if not token:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error="No GitHub token set",
                human_readable="Error: Please authenticate with GitHub first.",
            )

        try:
            gh = _get_github_instance(token)
            repo = gh.get_repo(arguments.get("full_name", ""))
            releases = list(repo.get_releases())

            result = []
            for release in releases[:50]:  # Limit to 50 results
                result.append(
                    {
                        "tag_name": release.tag_name,
                        "name": release.name,
                        "html_url": release.html_url,
                        "draft": release.draft,
                        "prerelease": release.prerelease,
                        "created_at": str(release.created_at),
                    }
                )

            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="success",
                success=True,
                output={"releases": result, "count": len(result)},
                human_readable=f"Found {len(result)} releases.",
            )
        except Exception as e:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error=str(e),
                human_readable=f"Error listing releases: {str(e)}",
            )


class GitHubWorkflowRunTool(Tool):
    """Run a GitHub Actions workflow."""

    @property
    def tool_id(self) -> str:
        return "github_workflow_run"

    @property
    def name(self) -> str:
        return "github_workflow_run"

    @property
    def display_phrase(self) -> str:
        return "GitHub workflow run"

    @property
    def description(self) -> str:
        return (
            "Trigger a GitHub Actions workflow run. "
            "Requires full_name, workflow_id, and optionally ref (branch/tag)."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "full_name": {
                    "type": "string",
                    "description": "Repository full name (e.g., owner/repo)",
                },
                "workflow_id": {
                    "type": "string",
                    "description": "Workflow file name or ID (required)",
                },
                "ref": {
                    "type": "string",
                    "description": "Branch or tag to run workflow on",
                },
                "inputs": {
                    "type": "object",
                    "description": "Workflow inputs as key-value pairs",
                },
            },
            "required": ["full_name", "workflow_id"],
        }

    @property
    def category(self) -> str:
        return "github"

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        token = _load_token()
        if not token:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error="No GitHub token set",
                human_readable="Error: Please authenticate with GitHub first.",
            )

        try:
            gh = _get_github_instance(token)
            repo = gh.get_repo(arguments.get("full_name", ""))
            workflow_id = arguments.get("workflow_id", "")
            ref = arguments.get("ref")
            inputs = arguments.get("inputs", {})

            workflow = repo.get_workflow(workflow_id)
            workflow.create_dispatch(ref=ref, inputs=inputs if inputs else None)

            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="success",
                success=True,
                output={"triggered": True, "workflow_id": workflow_id},
                human_readable=f"Workflow triggered: {workflow_id}",
            )
        except Exception as e:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error=str(e),
                human_readable=f"Error triggering workflow: {str(e)}",
            )


class GitHubWorkflowListTool(Tool):
    """List workflows in a GitHub repository."""

    @property
    def tool_id(self) -> str:
        return "github_workflow_list"

    @property
    def name(self) -> str:
        return "github_workflow_list"

    @property
    def display_phrase(self) -> str:
        return "GitHub workflow listing"

    @property
    def description(self) -> str:
        return "List all workflows in a repository."

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "full_name": {
                    "type": "string",
                    "description": "Repository full name (e.g., owner/repo)",
                },
            },
            "required": ["full_name"],
        }

    @property
    def category(self) -> str:
        return "github"

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        token = _load_token()
        if not token:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error="No GitHub token set",
                human_readable="Error: Please authenticate with GitHub first.",
            )

        try:
            gh = _get_github_instance(token)
            repo = gh.get_repo(arguments.get("full_name", ""))
            workflows = list(repo.get_workflows())

            result = []
            for workflow in workflows:
                result.append(
                    {
                        "id": workflow.id,
                        "name": workflow.name,
                        "path": workflow.path,
                        "state": workflow.state,
                        "created_at": str(workflow.created_at),
                    }
                )

            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="success",
                success=True,
                output={"workflows": result, "count": len(result)},
                human_readable=f"Found {len(result)} workflows.",
            )
        except Exception as e:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error=str(e),
                human_readable=f"Error listing workflows: {str(e)}",
            )


class GitHubRepoStarTool(Tool):
    """Star or unstar a GitHub repository."""

    @property
    def tool_id(self) -> str:
        return "github_repo_star"

    @property
    def name(self) -> str:
        return "github_repo_star"

    @property
    def display_phrase(self) -> str:
        return "GitHub repo starring"

    @property
    def description(self) -> str:
        return (
            "Star or unstar a GitHub repository. "
            "Action can be 'star' or 'unstar'."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "full_name": {
                    "type": "string",
                    "description": "Repository full name (e.g., owner/repo)",
                },
                "action": {
                    "type": "string",
                    "enum": ["star", "unstar"],
                    "description": "Action to perform",
                },
            },
            "required": ["full_name", "action"],
        }

    @property
    def category(self) -> str:
        return "github"

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        token = _load_token()
        if not token:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error="No GitHub token set",
                human_readable="Error: Please authenticate with GitHub first.",
            )

        try:
            gh = _get_github_instance(token)
            user = gh.get_user()
            repo = gh.get_repo(arguments.get("full_name", ""))
            action = arguments.get("action", "")

            if action == "star":
                user.star_repo(repo)
                return ToolResult(
                    tool_call_id=arguments.get("tool_call_id", ""),
                    tool_id=self.tool_id,
                    status="success",
                    success=True,
                    output={"starred": True, "full_name": arguments.get("full_name")},
                    human_readable=f"Repository starred: {arguments.get('full_name')}",
                )
            elif action == "unstar":
                user.unstar_repo(repo)
                return ToolResult(
                    tool_call_id=arguments.get("tool_call_id", ""),
                    tool_id=self.tool_id,
                    status="success",
                    success=True,
                    output={"unstarred": True, "full_name": arguments.get("full_name")},
                    human_readable=f"Repository unstarred: {arguments.get('full_name')}",
                )
            else:
                return ToolResult(
                    tool_call_id=arguments.get("tool_call_id", ""),
                    tool_id=self.tool_id,
                    status="error",
                    success=False,
                    error=f"Unknown action: {action}",
                    human_readable=f"Error: Unknown action '{action}'. Use 'star' or 'unstar'.",
                )
        except Exception as e:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error=str(e),
                human_readable=f"Error starring repository: {str(e)}",
            )


class GitHubRepoTopicsTool(Tool):
    """Get or set repository topics."""

    @property
    def tool_id(self) -> str:
        return "github_repo_topics"

    @property
    def name(self) -> str:
        return "github_repo_topics"

    @property
    def display_phrase(self) -> str:
        return "GitHub repo topics"

    @property
    def description(self) -> str:
        return (
            "Get or set repository topics. "
            "Action can be 'get' or 'set'. For 'set', provide topics as a list."
        )

    @property
    def input_schema(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "full_name": {
                    "type": "string",
                    "description": "Repository full name (e.g., owner/repo)",
                },
                "action": {
                    "type": "string",
                    "enum": ["get", "set"],
                    "description": "Action to perform",
                },
                "topics": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Topics to set (for 'set' action)",
                },
            },
            "required": ["full_name", "action"],
        }

    @property
    def category(self) -> str:
        return "github"

    async def execute(self, arguments: Dict[str, Any], context: Any) -> ToolResult:
        token = _load_token()
        if not token:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error="No GitHub token set",
                human_readable="Error: Please authenticate with GitHub first.",
            )

        try:
            gh = _get_github_instance(token)
            repo = gh.get_repo(arguments.get("full_name", ""))
            action = arguments.get("action", "")

            if action == "get":
                topics = repo.get_topics()
                return ToolResult(
                    tool_call_id=arguments.get("tool_call_id", ""),
                    tool_id=self.tool_id,
                    status="success",
                    success=True,
                    output={"topics": topics},
                    human_readable=f"Topics: {', '.join(topics)}",
                )
            elif action == "set":
                topics = arguments.get("topics", [])
                repo.replace_topics(topics)
                return ToolResult(
                    tool_call_id=arguments.get("tool_call_id", ""),
                    tool_id=self.tool_id,
                    status="success",
                    success=True,
                    output={"topics": topics},
                    human_readable=f"Topics updated: {', '.join(topics)}",
                )
            else:
                return ToolResult(
                    tool_call_id=arguments.get("tool_call_id", ""),
                    tool_id=self.tool_id,
                    status="error",
                    success=False,
                    error=f"Unknown action: {action}",
                    human_readable=f"Error: Unknown action '{action}'. Use 'get' or 'set'.",
                )
        except Exception as e:
            return ToolResult(
                tool_call_id=arguments.get("tool_call_id", ""),
                tool_id=self.tool_id,
                status="error",
                success=False,
                error=str(e),
                human_readable=f"Error managing topics: {str(e)}",
            )


class GitHubImpl(Plugin):
    """GitHub Integration Plugin."""

    def __init__(self) -> None:
        self._manifest = PluginManifest(
            plugin_id="plugin_github",
            name="GitHub Integration",
            version="0.1.1",
            api_version="1.0",
            manifest_version="1.0",
            entry_point="main.PluginImpl",
            description=(
                "Full GitHub integration: manage repositories, branches, issues, "
                "PRs, files, releases, workflows, and more via GitHub API v3"
            ),
            capabilities=["tools"],
            author="Kerniq",
            license="MIT",
            dependencies=["PyGithub>=2.3"],
            permissions=["network", "filesystem"],
        )

    @property
    def manifest(self) -> PluginManifest:
        return self._manifest

    async def initialize(self, context: PluginContext) -> bool:
        tools = [
            GitHubAuthTool(),
            GitHubRepoCreateTool(),
            GitHubRepoListTool(),
            GitHubRepoGetTool(),
            GitHubRepoDeleteTool(),
            GitHubRepoEditTool(),
            GitHubBranchCreateTool(),
            GitHubBranchDeleteTool(),
            GitHubBranchListTool(),
            GitHubFileCreateTool(),
            GitHubFileReadTool(),
            GitHubFileDeleteTool(),
            GitHubIssueCreateTool(),
            GitHubIssueListTool(),
            GitHubPRCreateTool(),
            GitHubPRListTool(),
            GitHubPRMergeTool(),
            GitHubSearchTool(),
            GitHubRateLimitTool(),
            GitHubCloneTool(),
            GitHubForkTool(),
            GitHubCommitListTool(),
            GitHubUserInfoTool(),
            GitHubTagCreateTool(),
            GitHubTagListTool(),
            GitHubReleaseCreateTool(),
            GitHubReleaseListTool(),
            GitHubWorkflowRunTool(),
            GitHubWorkflowListTool(),
            GitHubRepoStarTool(),
            GitHubRepoTopicsTool(),
        ]

        for tool in tools:
            tool._agent_visible = False
            try:
                context.register_tool(tool)
            except ValueError:
                pass

        if context.logger:
            context.logger.info("GitHub Integration plugin initialized")
        return True

    async def shutdown(self) -> None:
        pass


PluginImpl = GitHubImpl
