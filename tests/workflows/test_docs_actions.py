import json
import os
import subprocess
from pathlib import Path

import pytest
import yaml

REPOSITORY = Path(__file__).resolve().parents[2]


def read_action(name):
    directory = REPOSITORY / ".github/actions" / name
    return directory, yaml.safe_load((directory / "action.yml").read_text())


def test_build_preserves_failure_and_logs_output(tmp_path):
    workflow = yaml.safe_load(
        (REPOSITORY / ".github/workflows/docs-pr.yaml").read_text()
    )
    step = next(
        step
        for step in workflow["jobs"]["build"]["steps"]
        if step.get("id") == "docs-build"
    )
    assert step["shell"] == "bash"
    make = tmp_path / "make"
    make.write_text(
        "#!/bin/sh\n"
        '[ "$1" = "-C" ] && [ "$2" = "docs" ] || exit 97\n'
        "echo 'WARNING: missing reference' >&2\n"
        "echo 'ERROR: build failed' >&2\n"
        "exit 3\n"
    )
    make.chmod(0o755)
    result = subprocess.run(
        ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]],
        env={
            **os.environ,
            "PATH": f"{tmp_path}:{os.environ['PATH']}",
            "RUNNER_TEMP": str(tmp_path),
        },
        capture_output=True,
        text=True,
    )
    assert result.returncode == 3
    assert "WARNING: missing reference" in result.stdout
    assert "ERROR: build failed" in (tmp_path / "docs-build.log").read_text()


def test_audit_runs_pull_request_code_without_write_access():
    workflow = yaml.safe_load(
        (REPOSITORY / ".github/workflows/docs-pr-audit.yaml").read_text()
    )
    # PyYAML reads the `on` key as True.
    assert list(workflow[True]) == ["pull_request"]
    assert workflow["permissions"] == {"contents": "read"}
    assert "permissions" not in workflow["jobs"]["audit"]


@pytest.mark.parametrize(
    "output, make_exit_code, expected_exit_code",
    [
        ("Found no known vulnerabilities", 0, 0),
        ("setuptools 83.0.0 has 1 known vulnerability", 2, 1),
        ("error: The lockfile at `uv.lock` needs to be updated", 2, 1),
    ],
    ids=["clean", "vulnerable", "outdated-lockfile"],
)
def test_audit_fails_the_check_and_explains_why(
    tmp_path, output, make_exit_code, expected_exit_code
):
    workflow = yaml.safe_load(
        (REPOSITORY / ".github/workflows/docs-pr-audit.yaml").read_text()
    )
    step = workflow["jobs"]["audit"]["steps"][-1]
    assert step["shell"] == "bash"
    make = tmp_path / "make"
    make.write_text(
        "#!/bin/sh\n"
        '[ "$*" = "-C docs audit" ] || exit 97\n'
        f"echo '{output}' >&2\n"
        f"exit {make_exit_code}\n"
    )
    make.chmod(0o755)
    summary = tmp_path / "summary.md"
    summary.touch()
    result = subprocess.run(
        ["bash", "--noprofile", "--norc", "-eo", "pipefail", "-c", step["run"]],
        env={
            **os.environ,
            "PATH": f"{tmp_path}:{os.environ['PATH']}",
            "RUNNER_TEMP": str(tmp_path),
            "GITHUB_STEP_SUMMARY": str(summary),
        },
        capture_output=True,
        text=True,
    )
    assert result.returncode == expected_exit_code
    assert output in result.stdout
    if expected_exit_code == 0:
        assert summary.read_text() == ""
        assert "::error" not in result.stdout
    else:
        assert f"~~~text\n{output}\n~~~\n" in summary.read_text()
        assert "how to fix a failed audit" in summary.read_text()
        assert "::error title=Docs dependency audit failed::" in result.stdout


@pytest.mark.parametrize("event_name", ["pull_request", "workflow_run"])
def test_report_loads_bundled_helper_outside_the_callers_checkout(tmp_path, event_name):
    directory, action = read_action("docs-report")
    step = action["runs"]["steps"][-1]
    # Run the actual github-script entry point from a different repository.
    # Only the action path should determine which helper is executed.
    report_script = step["env"]["REPORT_SCRIPT"].replace(
        "${{ github.action_path }}", str(directory)
    )
    (tmp_path / "docs-warnings.log").write_text("WARNING: missing reference\n")
    (tmp_path / "docs-build.log").write_text("ERROR: build failed\n")
    runner = r"""
const AsyncFunction = Object.getPrototypeOf(async function () {}).constructor;
let body;
const core = {
  info() {}, warning() {},
  summary: { addRaw(value) { body = value; return this; }, async write() {} },
};
const run = {
  id: 123, run_attempt: 1, workflow_id: 9, event: 'pull_request',
  path: '.github/workflows/docs-pr.yaml',
  conclusion: 'failure', head_sha: 'abcdef123456', pull_requests: [{ number: 17 }],
  html_url: 'https://github.com/example/docs/actions/runs/123',
};
const context = { eventName: process.argv[2], repo: { owner: 'example', repo: 'docs' },
  payload: { workflow_run: run } };
const github = {
  rest: {
    pulls: { get: async () => ({ data: { number: 17, state: 'open', head: { sha: run.head_sha } } }) },
    actions: {
      listWorkflowRuns: async () => ({ data: { workflow_runs: [] } }),
      listJobsForWorkflowRunAttempt() {},
      downloadJobLogsForWorkflowRun: async () => ({ data: 'WARNING: missing reference\nERROR: build failed' }),
    },
    issues: { listComments() {}, createComment: async ({ body: value }) => { body = value; } },
  },
  paginate: async method => method === github.rest.actions.listJobsForWorkflowRunAttempt
    ? [{ id: 88, name: 'build', steps: [] }] : [],
};
new AsyncFunction('require', 'core', 'context', 'github', process.argv[1])(require, core, context, github)
  .then(() => process.stdout.write(JSON.stringify(body)))
  .catch(error => { console.error(error); process.exitCode = 1; });
"""
    result = subprocess.run(
        ["node", "-e", runner, step["with"]["script"], event_name],
        cwd=tmp_path,
        env={
            **os.environ,
            "REPORT_SCRIPT": report_script,
            "RUNNER_TEMP": str(tmp_path),
            "DOCS_BUILD_OUTCOME": "failure",
            "GITHUB_RUN_ID": "123",
            "GITHUB_RUN_ATTEMPT": "1",
            "GITHUB_SHA": "abcdef123456",
            "GITHUB_SERVER_URL": "https://github.com",
            "GITHUB_REPOSITORY": "example/docs",
        },
        capture_output=True,
        text=True,
        check=True,
    )
    body = json.loads(result.stdout)
    assert "Docs / Build PR failed" in body
    assert "WARNING: missing reference" in body
    assert "ERROR: build failed" in body
    assert "https://github.com/example/docs/actions/runs/123" in body
