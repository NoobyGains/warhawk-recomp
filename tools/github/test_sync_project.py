"""Offline tests for the native Projects v2 bootstrap."""

from __future__ import annotations

import io
import unittest

from tools.github import sync_project as bootstrap


class FakeClient:
    """Small GraphQL-shaped fake; no gh process, token, or network is used."""

    def __init__(self, *, missing_issue: int | None = None, fail_first_status: bool = False,
                 missing_status_option: str | None = None):
        self.issues = [
            {"id": f"ISSUE_{number}", "number": number, "title": f"Issue {number}",
             "state": "CLOSED" if number % 2 == 0 else "OPEN", "url": f"https://example.test/issues/{number}"}
            for number in bootstrap.ISSUE_NUMBERS if number != missing_issue
        ]
        self.project: dict | None = None
        self.items: dict[str, dict] = {}
        self.fail_first_status = fail_first_status
        self.missing_status_option = missing_status_option
        self.in_progress_label = bootstrap.IN_PROGRESS_STATUS
        self.status_failure_used = False
        self.calls: list[tuple[str, dict]] = []
        self.mutations: list[str] = []

    @staticmethod
    def _connection(nodes: list[dict], after: str | None, *, page_size: int = 5) -> dict:
        start = int(after) if after else 0
        values = nodes[start:start + page_size]
        end = start + len(values)
        has_next = end < len(nodes)
        return {
            "nodes": values,
            "pageInfo": {"hasNextPage": has_next, "endCursor": str(end) if has_next else None},
        }

    def query(self, document: str, **variables):
        self.calls.append((document, variables))
        after = variables.get("after")

        if document == bootstrap.IDENTITY_QUERY:
            return {
                "viewer": {"login": bootstrap.EXPECTED_OWNER},
                "repository": {"id": "REPO_1", "nameWithOwner": bootstrap.DEFAULT_REPOSITORY,
                               "owner": {"login": bootstrap.EXPECTED_OWNER}},
                "user": {"id": "USER_1", "login": bootstrap.EXPECTED_OWNER},
            }
        if document == bootstrap.ISSUES_QUERY:
            return {"repository": {"issues": self._connection(self.issues, after)}}
        if document == bootstrap.REPO_PROJECTS_QUERY:
            projects = [self.project] if self.project else []
            return {"repository": {"projectsV2": self._connection(projects, after)}}
        if document == bootstrap.OWNER_PROJECTS_QUERY:
            projects = [self.project] if self.project else []
            return {"user": {"projectsV2": self._connection(projects, after)}}
        if document == bootstrap.CREATE_PROJECT_MUTATION:
            self.mutations.append("create")
            self.project = {"id": "PROJECT_1", "title": variables["title"], "number": 7,
                            "url": "https://github.com/users/NoobyGains/projects/7"}
            return {"createProjectV2": {"projectV2": self.project}}
        if document == bootstrap.PROJECT_FIELDS_QUERY:
            options = [
                {"id": "TODO_OPTION", "name": bootstrap.OPEN_STATUS},
                {"id": "PROGRESS_OPTION", "name": self.in_progress_label},
                {"id": "DONE_OPTION", "name": bootstrap.CLOSED_STATUS},
            ]
            options = [option for option in options if option["name"] != self.missing_status_option]
            return {"node": {
                **self.project,
                "fields": {"nodes": [{"id": "STATUS_FIELD", "name": "Status", "options": options}]},
            }}
        if document == bootstrap.PROJECT_ITEMS_QUERY:
            return {"node": {"items": self._connection(list(self.items.values()), after)}}
        if document == bootstrap.ADD_ISSUE_MUTATION:
            self.mutations.append("add")
            issue_id = variables["contentId"]
            item = {"id": f"ITEM_{issue_id}", "content": {
                "__typename": "Issue", "id": issue_id,
                "number": int(issue_id.split("_")[1]), "state": next(
                    issue["state"] for issue in self.issues if issue["id"] == issue_id
                ), "repository": {"nameWithOwner": bootstrap.DEFAULT_REPOSITORY},
            }, "statusValue": None}
            self.items[issue_id] = item
            return {"addProjectV2ItemById": {"item": {"id": item["id"]}}}
        if document == bootstrap.SET_STATUS_MUTATION:
            if self.fail_first_status and not self.status_failure_used:
                self.status_failure_used = True
                raise bootstrap.SyncError("synthetic status failure")
            self.mutations.append("set")
            item = next(item for item in self.items.values() if item["id"] == variables["itemId"])
            option_name = {
                "TODO_OPTION": bootstrap.OPEN_STATUS,
                "PROGRESS_OPTION": bootstrap.IN_PROGRESS_STATUS,
                "DONE_OPTION": bootstrap.CLOSED_STATUS,
            }[variables["optionId"]]
            item["statusValue"] = {"name": option_name}
            return {"updateProjectV2ItemFieldValue": {"projectV2Item": {"id": item["id"]}}}
        raise AssertionError(f"Unexpected query: {document}")


class SyncProjectTests(unittest.TestCase):
    def test_dry_run_is_offline_by_default(self):
        class NeverCallClient:
            def query(self, *_args, **_kwargs):
                raise AssertionError("dry-run must not call GraphQL")

        out = io.StringIO()
        self.assertEqual(0, bootstrap.main([], client=NeverCallClient(), out=out, err=io.StringIO()))
        plan = __import__("json").loads(out.getvalue())
        self.assertEqual("dry-run", plan["mode"])
        self.assertEqual(0, plan["network_calls"])
        self.assertEqual(list(range(1, 16)) + list(range(17, 23)), plan["issue_numbers"])
        explicit = io.StringIO()
        self.assertEqual(0, bootstrap.main(["--dry-run"], client=NeverCallClient(), out=explicit, err=io.StringIO()))
        self.assertEqual("dry-run", __import__("json").loads(explicit.getvalue())["mode"])

    def test_bootstrap_paginates_and_rerun_preserves_manual_status(self):
        client = FakeClient()
        client.in_progress_label = "in progress"  # Match user-edited capitalization safely.
        target = bootstrap.parse_target(bootstrap.DEFAULT_REPOSITORY)

        first = bootstrap.sync_project(client, target)
        self.assertTrue(first["project_created"])
        self.assertEqual(list(bootstrap.ISSUE_NUMBERS), first["issues_added"])
        self.assertEqual(list(bootstrap.ISSUE_NUMBERS), first["blank_statuses_initialized"])
        self.assertEqual([], first["existing_statuses_preserved"])
        self.assertEqual(bootstrap.OPEN_STATUS, client.items["ISSUE_1"]["statusValue"]["name"])
        self.assertEqual(bootstrap.CLOSED_STATUS, client.items["ISSUE_2"]["statusValue"]["name"])
        self.assertEqual(bootstrap.IN_PROGRESS_STATUS, client.items["ISSUE_9"]["statusValue"]["name"])

        # A human moves an open issue to In Progress. The bootstrap must leave it alone.
        client.items["ISSUE_3"]["statusValue"]["name"] = "In Progress"
        prior_set_count = client.mutations.count("set")
        second = bootstrap.sync_project(client, target)
        self.assertFalse(second["project_created"])
        self.assertEqual([], second["issues_added"])
        self.assertEqual(list(bootstrap.ISSUE_NUMBERS), second["existing_statuses_preserved"])
        self.assertEqual(prior_set_count, client.mutations.count("set"))
        self.assertEqual("In Progress", client.items["ISSUE_3"]["statusValue"]["name"])
        self.assertEqual(10, sum(1 for doc, _ in client.calls if doc == bootstrap.ISSUES_QUERY))
        self.assertTrue(any(doc == bootstrap.ISSUES_QUERY and variables.get("after") for doc, variables in client.calls))

    def test_rerun_recovers_project_after_add_before_status_failure(self):
        client = FakeClient(fail_first_status=True)
        target = bootstrap.parse_target(bootstrap.DEFAULT_REPOSITORY)

        with self.assertRaisesRegex(bootstrap.SyncError, "synthetic status failure"):
            bootstrap.sync_project(client, target)
        self.assertIsNotNone(client.project)
        self.assertEqual(1, len(client.items))
        self.assertIsNone(client.items["ISSUE_1"]["statusValue"])

        result = bootstrap.sync_project(client, target)
        self.assertFalse(result["project_created"])
        self.assertEqual(list(bootstrap.ISSUE_NUMBERS[1:]), result["issues_added"])
        self.assertEqual(list(bootstrap.ISSUE_NUMBERS), result["blank_statuses_initialized"])

    def test_missing_planned_issue_fails_before_any_mutation(self):
        client = FakeClient(missing_issue=7)
        target = bootstrap.parse_target(bootstrap.DEFAULT_REPOSITORY)

        with self.assertRaisesRegex(bootstrap.SyncError, r"\[7\].*No project mutations were made"):
            bootstrap.sync_project(client, target)
        self.assertEqual([], client.mutations)

    def test_target_parser_rejects_other_repositories(self):
        with self.assertRaisesRegex(bootstrap.SyncError, "scoped to NoobyGains/warhawk-recomp"):
            bootstrap.parse_target("NoobyGains/another-repository")

    def test_missing_required_status_option_fails_before_linking_issues(self):
        client = FakeClient(missing_status_option=bootstrap.IN_PROGRESS_STATUS)
        client.project = {"id": "PROJECT_1", "title": bootstrap.PROJECT_TITLE, "number": 7,
                          "url": "https://github.com/users/NoobyGains/projects/7"}
        target = bootstrap.parse_target(bootstrap.DEFAULT_REPOSITORY)

        with self.assertRaisesRegex(bootstrap.SyncError, "In Progress.*no issues were changed"):
            bootstrap.sync_project(client, target)
        self.assertEqual([], client.mutations)
        self.assertEqual({}, client.items)

    def test_gh_transport_uses_raw_fields_for_dynamic_variables(self):
        captured = {}

        def run(command, **kwargs):
            captured["command"] = command
            captured.update(kwargs)
            return type("Result", (), {"returncode": 0, "stdout": '{"data": {}}', "stderr": ""})()

        client = bootstrap.GraphQLClient(run=run)
        client.query(bootstrap.IDENTITY_QUERY, owner="NoobyGains", name="@local-file/{owner}")

        command = captured["command"]
        self.assertIn("-F", command)
        self.assertIn("query=@-", command)
        self.assertIn("-f", command)
        self.assertIn("name=@local-file/{owner}", command)
        self.assertNotIn("-F name=@local-file/{owner}", command)
        self.assertEqual(bootstrap.IDENTITY_QUERY, captured["input"])

    def test_insufficient_scope_error_gives_safe_actionable_guidance(self):
        error_json = '{"errors":[{"message":"private token detail",' \
                     '"extensions":{"code":"INSUFFICIENT_SCOPES"}}]}'
        for returncode in (0, 1):
            def run(_command, **_kwargs):
                return type("Result", (), {
                    "returncode": returncode,
                    "stdout": error_json,
                    "stderr": "Authorization: Bearer fake-secret-token",
                })()

            with self.subTest(returncode=returncode), self.assertRaises(bootstrap.SyncError) as caught:
                bootstrap.GraphQLClient(run=run).query(
                    bootstrap.IDENTITY_QUERY, owner="NoobyGains", name="warhawk-recomp"
                )
            message = str(caught.exception)
            self.assertIn("read:project,project", message)
            self.assertIn("gh auth refresh", message)
            self.assertNotIn("private token detail", message)
            self.assertNotIn("fake-secret-token", message)

    def test_repeated_pagination_cursor_fails_closed(self):
        class RepeatingCursorClient:
            def query(self, *_args, **_kwargs):
                return {"repository": {"issues": {
                    "nodes": [], "pageInfo": {"hasNextPage": True, "endCursor": "same"}
                }}}

        with self.assertRaisesRegex(bootstrap.SyncError, "repeated a cursor"):
            bootstrap._collect_pages(RepeatingCursorClient(), bootstrap.ISSUES_QUERY,
                                     ("repository", "issues"), owner="NoobyGains", name="warhawk-recomp")


if __name__ == "__main__":
    unittest.main()
