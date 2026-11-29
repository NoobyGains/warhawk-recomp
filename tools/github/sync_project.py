"""Idempotently seed the repository's native GitHub Projects v2 board.

Dry-run is the default and performs no subprocess, network, or credential
access. Pass --apply to use the authenticated GitHub CLI (`gh api graphql`).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import dataclass
from typing import Any, Callable, Iterable


EXPECTED_OWNER = "NoobyGains"
DEFAULT_REPOSITORY = "NoobyGains/warhawk-recomp"
PROJECT_TITLE = "Warhawk Recomp: Whole-Project Board"
ISSUE_NUMBERS = tuple(range(1, 16)) + tuple(range(17, 23))
OPEN_STATUS = "Todo"
IN_PROGRESS_STATUS = "In Progress"
CLOSED_STATUS = "Done"
IN_PROGRESS_ISSUES = frozenset((9, 17, 21, 22))


class SyncError(RuntimeError):
    """A safe-to-display project bootstrap failure."""


def _is_insufficient_project_scope(payload: Any) -> bool:
    """Recognize only the structured GitHub OAuth scope error category."""
    if not isinstance(payload, dict):
        return False
    errors = payload.get("errors")
    if isinstance(errors, list):
        for error in errors:
            if not isinstance(error, dict):
                continue
            extensions = error.get("extensions")
            code = extensions.get("code") if isinstance(extensions, dict) else None
            if code == "INSUFFICIENT_SCOPES" or error.get("type") == "INSUFFICIENT_SCOPES":
                return True
    return payload.get("type") == "INSUFFICIENT_SCOPES"


def _scope_guidance() -> str:
    return (
        "GitHub denied Projects access because the authenticated token lacks required Projects scopes. "
        "Run `gh auth refresh --hostname github.com --scopes read:project,project`, then retry."
    )


class GraphQLClient:
    """Thin gh GraphQL transport. Does not read or print credentials."""

    def __init__(self, run: Callable[..., Any] = subprocess.run):
        self._run = run

    def query(self, document: str, **variables: Any) -> dict[str, Any]:
        command = ["gh", "api", "graphql", "-F", "query=@-"]
        for key, value in variables.items():
            if value is None:
                continue
            # All variables are strings/IDs. Raw fields prevent gh's typed
            # @file and {placeholder} expansion on user-controlled values.
            command.extend(["-f", f"{key}={value}"])
        try:
            result = self._run(
                command, input=document, capture_output=True, text=True, check=False
            )
        except FileNotFoundError as exc:
            raise SyncError("GitHub CLI `gh` was not found; install/authenticate it before --apply.") from exc
        if result.returncode:
            try:
                error_payload = json.loads(result.stdout)
            except (TypeError, json.JSONDecodeError):
                error_payload = None
            if _is_insufficient_project_scope(error_payload):
                raise SyncError(_scope_guidance())
            # Avoid echoing arbitrary CLI diagnostics, which can contain request
            # details when GH_DEBUG is enabled.
            raise SyncError(f"`gh api graphql` failed (exit {result.returncode}); see the CLI output with GH_DEBUG disabled.")
        try:
            payload = json.loads(result.stdout)
        except (TypeError, json.JSONDecodeError) as exc:
            raise SyncError("GitHub returned invalid JSON for a GraphQL request.") from exc
        if payload.get("errors"):
            if _is_insufficient_project_scope(payload):
                raise SyncError(_scope_guidance())
            messages = "; ".join(str(error.get("message", "GraphQL error")) for error in payload["errors"])
            raise SyncError(f"GitHub GraphQL rejected the request: {messages}")
        data = payload.get("data")
        if not isinstance(data, dict):
            raise SyncError("GitHub GraphQL response did not contain data.")
        return data


@dataclass(frozen=True)
class Target:
    owner: str
    repository: str

    @property
    def name(self) -> str:
        return f"{self.owner}/{self.repository}"


def parse_target(value: str) -> Target:
    pieces = value.split("/")
    if len(pieces) != 2 or not all(pieces):
        raise SyncError("Repository target must use OWNER/REPOSITORY form.")
    owner, repository = pieces
    if f"{owner}/{repository}".casefold() != DEFAULT_REPOSITORY.casefold():
        raise SyncError(f"This bootstrap is scoped to {DEFAULT_REPOSITORY}; received {value!r}.")
    return Target(owner=EXPECTED_OWNER, repository=repository)


def dry_run_plan(target: Target, title: str = PROJECT_TITLE) -> dict[str, Any]:
    return {
        "mode": "dry-run",
        "network_calls": 0,
        "credential_access": 0,
        "owner": target.owner,
        "repository": target.name,
        "project_title": title,
        "issue_numbers": list(ISSUE_NUMBERS),
        "status_policy": {
            "new_open_issue": OPEN_STATUS,
            "new_active_issue_numbers": sorted(IN_PROGRESS_ISSUES),
            "new_active_issue_status": IN_PROGRESS_STATUS,
            "new_closed_issue": CLOSED_STATUS,
            "existing_status": "preserved; only blank status values are initialized",
        },
    }


def _nodes(connection: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not connection:
        return []
    nodes = connection.get("nodes")
    return nodes if isinstance(nodes, list) else []


def _page_info(connection: dict[str, Any]) -> tuple[bool, str | None]:
    page = connection.get("pageInfo")
    if not isinstance(page, dict) or not isinstance(page.get("hasNextPage"), bool):
        raise SyncError("GitHub response did not contain valid pagination information.")
    cursor = page.get("endCursor")
    if cursor is not None and not isinstance(cursor, str):
        raise SyncError("GitHub response contained an invalid pagination cursor.")
    return page["hasNextPage"], cursor


def _collect_pages(
    client: GraphQLClient,
    query: str,
    connection_path: tuple[str, ...],
    **variables: Any,
) -> list[dict[str, Any]]:
    """Collect nodes from a nested GraphQL connection, following every cursor."""
    output: list[dict[str, Any]] = []
    cursor: str | None = None
    seen_cursors: set[str] = set()
    while True:
        data = client.query(query, **variables, after=cursor)
        connection: Any = data
        for segment in connection_path:
            if not isinstance(connection, dict) or segment not in connection:
                path = ".".join(connection_path)
                raise SyncError(f"GitHub response did not contain the expected {path} connection.")
            connection = connection[segment]
        if not isinstance(connection, dict):
            path = ".".join(connection_path)
            raise SyncError(f"GitHub response did not contain the expected {path} connection.")
        nodes = connection.get("nodes")
        if not isinstance(nodes, list):
            path = ".".join(connection_path)
            raise SyncError(f"GitHub response did not contain nodes for {path}.")
        output.extend(node for node in nodes if isinstance(node, dict))
        has_next, cursor = _page_info(connection)
        if not has_next:
            return output
        if not cursor:
            raise SyncError(f"GitHub pagination for {'.'.join(connection_path)} claimed another page without a cursor.")
        if cursor in seen_cursors:
            raise SyncError(f"GitHub pagination for {'.'.join(connection_path)} repeated a cursor.")
        seen_cursors.add(cursor)


IDENTITY_QUERY = """query projectBootstrapIdentity($owner: String!, $name: String!) {
  viewer { login }
  repository(owner: $owner, name: $name) { id nameWithOwner owner { login } }
  user(login: $owner) { id login }
}"""
ISSUES_QUERY = """query projectBootstrapIssues($owner: String!, $name: String!, $after: String) {
  repository(owner: $owner, name: $name) {
    issues(first: 100, after: $after, states: [OPEN, CLOSED]) {
      nodes { id number title state url }
      pageInfo { hasNextPage endCursor }
    }
  }
}"""
REPO_PROJECTS_QUERY = """query projectBootstrapRepoProjects($owner: String!, $name: String!, $after: String) {
  repository(owner: $owner, name: $name) {
    projectsV2(first: 100, after: $after) {
      nodes { id title number url }
      pageInfo { hasNextPage endCursor }
    }
  }
}"""
OWNER_PROJECTS_QUERY = """query projectBootstrapOwnerProjects($owner: String!, $after: String) {
  user(login: $owner) {
    projectsV2(first: 100, after: $after) {
      nodes { id title number url }
      pageInfo { hasNextPage endCursor }
    }
  }
}"""
PROJECT_FIELDS_QUERY = """query projectBootstrapFields($id: ID!) {
  node(id: $id) {
    ... on ProjectV2 {
      id title url number
      fields(first: 100) { nodes { ... on ProjectV2SingleSelectField { id name options { id name } } } }
    }
  }
}"""
PROJECT_ITEMS_QUERY = """query projectBootstrapItems($id: ID!, $after: String) {
  node(id: $id) {
    ... on ProjectV2 {
      items(first: 100, after: $after) {
        nodes {
          id
          content { __typename ... on Issue { id number state repository { nameWithOwner } } }
          statusValue: fieldValueByName(name: "Status") {
            ... on ProjectV2ItemFieldSingleSelectValue { name }
          }
        }
        pageInfo { hasNextPage endCursor }
      }
    }
  }
}"""
CREATE_PROJECT_MUTATION = """mutation projectBootstrapCreate($ownerId: ID!, $repositoryId: ID!, $title: String!) {
  createProjectV2(input: { ownerId: $ownerId, repositoryId: $repositoryId, title: $title }) {
    projectV2 { id title url number }
  }
}"""
ADD_ISSUE_MUTATION = """mutation projectBootstrapAddIssue($projectId: ID!, $contentId: ID!) {
  addProjectV2ItemById(input: { projectId: $projectId, contentId: $contentId }) { item { id } }
}"""
SET_STATUS_MUTATION = """mutation projectBootstrapSetStatus($projectId: ID!, $itemId: ID!, $fieldId: ID!, $optionId: String!) {
  updateProjectV2ItemFieldValue(input: {
    projectId: $projectId, itemId: $itemId, fieldId: $fieldId,
    value: { singleSelectOptionId: $optionId }
  }) { projectV2Item { id } }
}"""


def _status_field(project: dict[str, Any]) -> tuple[str, dict[str, str]]:
    fields = _nodes(project.get("fields"))
    status = next((field for field in fields if field.get("name") == "Status"), None)
    if status is None or not status.get("id"):
        raise SyncError("Target project has no single-select Status field; no issues were changed.")
    options: dict[str, str] = {}
    for option in status.get("options", []):
        name, option_id = option.get("name"), option.get("id")
        if not isinstance(name, str) or not isinstance(option_id, str):
            continue
        key = name.casefold()
        if key in options and options[key] != option_id:
            raise SyncError(f"Target project's Status field has ambiguous case-insensitive option {name!r}.")
        options[key] = option_id
    if not options.get(OPEN_STATUS.casefold()) or not options.get(CLOSED_STATUS.casefold()):
        raise SyncError("Target project's Status field must include Todo and Done options; no issues were changed.")
    return status["id"], options


def _item_status(item: dict[str, Any]) -> str | None:
    value = item.get("statusValue")
    return value.get("name") if isinstance(value, dict) else None


def sync_project(client: GraphQLClient, target: Target, title: str = PROJECT_TITLE) -> dict[str, Any]:
    identity = client.query(IDENTITY_QUERY, owner=target.owner, name=target.repository)
    viewer = (identity.get("viewer") or {}).get("login")
    if not viewer or viewer.casefold() != EXPECTED_OWNER.casefold():
        raise SyncError(f"Authenticated GitHub account must be {EXPECTED_OWNER}; current viewer is {viewer or 'unknown'}.")
    repo = identity.get("repository")
    owner = identity.get("user")
    if not repo or not owner or (repo.get("owner") or {}).get("login", "").casefold() != EXPECTED_OWNER.casefold():
        raise SyncError(f"Repository {target.name} or its expected user owner was not found.")

    issues = _collect_pages(
        client, ISSUES_QUERY, ("repository", "issues"), owner=target.owner, name=target.repository
    )
    issue_by_number = {int(issue["number"]): issue for issue in issues if issue.get("number") is not None}
    missing = sorted(set(ISSUE_NUMBERS) - set(issue_by_number))
    if missing:
        raise SyncError(f"Expected repository issues are missing or unavailable: {missing}. No project mutations were made.")

    repo_projects = _collect_pages(
        client, REPO_PROJECTS_QUERY, ("repository", "projectsV2"), owner=target.owner, name=target.repository
    )
    owner_projects = _collect_pages(
        client, OWNER_PROJECTS_QUERY, ("user", "projectsV2"), owner=target.owner
    )
    matching_linked = [p for p in repo_projects if p.get("title") == title]
    if len(matching_linked) > 1:
        raise SyncError("Multiple repository-linked projects have the configured title; refusing to choose one.")
    project = matching_linked[0] if matching_linked else None
    if project is None and any(p.get("title") == title for p in owner_projects):
        raise SyncError("A project with this title exists under the owner but is not linked to this repository; refusing to touch or duplicate it.")
    created = False
    if project is None:
        created = True
        data = client.query(CREATE_PROJECT_MUTATION, ownerId=owner["id"], repositoryId=repo["id"], title=title)
        project = ((data.get("createProjectV2") or {}).get("projectV2"))
        if not project or not project.get("id"):
            raise SyncError("GitHub did not return the newly created project identity.")

    project_data = client.query(PROJECT_FIELDS_QUERY, id=project["id"]).get("node")
    if not project_data:
        raise SyncError("Could not read the target project fields; no issues were changed.")
    field_id, status_options = _status_field(project_data)
    required_statuses = {
        CLOSED_STATUS if issue["state"] == "CLOSED"
        else IN_PROGRESS_STATUS if number in IN_PROGRESS_ISSUES
        else OPEN_STATUS
        for number, issue in issue_by_number.items()
        if number in ISSUE_NUMBERS
    }
    missing_statuses = sorted(status for status in required_statuses if not status_options.get(status.casefold()))
    if missing_statuses:
        raise SyncError(
            f"Target project's Status field is missing required options {missing_statuses}; no issues were changed."
        )
    items = _collect_pages(client, PROJECT_ITEMS_QUERY, ("node", "items"), id=project["id"])
    tracked: dict[str, dict[str, Any]] = {}
    for item in items:
        content = item.get("content") or {}
        if content.get("__typename") == "Issue" and content.get("repository", {}).get("nameWithOwner", "").casefold() == target.name.casefold():
            tracked[str(content.get("id"))] = item

    added: list[int] = []
    initialized: list[int] = []
    preserved: list[int] = []
    for number in ISSUE_NUMBERS:
        issue = issue_by_number[number]
        issue_id = str(issue["id"])
        status_name = (
            CLOSED_STATUS if issue["state"] == "CLOSED"
            else IN_PROGRESS_STATUS if number in IN_PROGRESS_ISSUES
            else OPEN_STATUS
        )
        item = tracked.get(issue_id)
        if item is None:
            response = client.query(ADD_ISSUE_MUTATION, projectId=project["id"], contentId=issue_id)
            item_id = (((response.get("addProjectV2ItemById") or {}).get("item") or {}).get("id"))
            if not item_id:
                raise SyncError(f"GitHub did not return a project item for issue #{number}.")
            added.append(number)
        elif _item_status(item):
            preserved.append(number)
            continue
        else:
            item_id = item["id"]
        option_id = status_options.get(status_name.casefold())
        if not option_id:
            raise SyncError(f"Target Status field has no {status_name!r} option; issue #{number} was linked but its status was not set.")
        client.query(SET_STATUS_MUTATION, projectId=project["id"], itemId=item_id, fieldId=field_id, optionId=option_id)
        initialized.append(number)

    return {
        "mode": "apply",
        "project_created": created,
        "project": {key: project.get(key) for key in ("id", "title", "number", "url")},
        "repository": target.name,
        "issues_added": added,
        "blank_statuses_initialized": initialized,
        "existing_statuses_preserved": preserved,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--apply", action="store_true", help="Use authenticated gh GraphQL API")
    mode.add_argument("--dry-run", action="store_true", help="Print the offline plan without network or credential access (default)")
    return parser


def main(argv: Iterable[str] | None = None, *, client: GraphQLClient | None = None, out: Any = None, err: Any = None) -> int:
    out = out or sys.stdout
    err = err or sys.stderr
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        target = parse_target(DEFAULT_REPOSITORY)
        if not args.apply:
            print(json.dumps(dry_run_plan(target), indent=2), file=out)
            return 0
        result = sync_project(client or GraphQLClient(), target)
        print(json.dumps(result, indent=2), file=out)
        return 0
    except SyncError as exc:
        print(f"error: {exc}", file=err)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
