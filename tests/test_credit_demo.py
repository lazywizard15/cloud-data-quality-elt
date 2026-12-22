"""Test the cost guard and failure cleanup without cloud credentials or resources."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import pytest

SCRIPT = Path(__file__).parents[1] / "scripts" / "azure_credit_demo.sh"

@pytest.fixture
def demo(tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "scripts").mkdir()
    shutil.copyfile(SCRIPT, root / "scripts" / SCRIPT.name)
    for name in ("Dockerfile", ".dockerignore", "requirements-platform.txt",
                 "frontend/package.json", "src/__init__.py",
                 "platform_service/__init__.py", "infra/main.tf"):
        f = root / name
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text("")
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    subprocess.run(["git", "-C", str(root), "add", "."], check=True)
    subprocess.run(["git", "-C", str(root), "-c", "user.name=Test", "-c",
                    "user.email=test@example.invalid", "commit", "-qm", "fixture"], check=True)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    marker = tmp_path / "created"
    logfile = tmp_path / "calls"
    def stub(name, content):
        f = bin_dir / name
        f.write_text("#!/usr/bin/env bash\nset -eu\n" + content)
        f.chmod(0o700)
    stub("az", '''
echo "az $*" >> "$MOCK_LOG"
case "$1 $2" in
  "account show")
    case "$*" in
      *"--query id "*) echo test-subscription;;
      *"--query state "*) echo Enabled;;
      *"--query name "*) echo Test-Subscription;;
      *) exit 9;;
    esac;;
  "rest --method") echo "$MOCK_SPENDING_LIMIT";;
  "group exists") if [ -f "$MOCK_MARKER" ]; then echo true; else echo false; fi;;
  "group show") echo "${MOCK_GROUP_TAG:-data-quality-observatory}";;
  "group delete") rm -f "$MOCK_MARKER";;
  "group wait") exit 0;;
  *) exit 9;;
esac
''')
    stub("terraform", '''
echo "terraform $*" >> "$MOCK_LOG"
if [[ "$*" == *"apply -input=false foundation.tfplan"* ]]; then
    touch "$MOCK_MARKER"
    exit 1
fi
''')
    stub("npm", 'echo "npm $*" >> "$MOCK_LOG"')
    stub("npx", 'echo "npx $*" >> "$MOCK_LOG"')
    env = dict(os.environ, PATH=str(bin_dir)+os.pathsep+os.environ["PATH"],
               MOCK_LOG=str(logfile), MOCK_MARKER=str(marker), MOCK_SPENDING_LIMIT="On",
               TMPDIR=str(tmp_path))
    def launch(limit="On", answer="DEMO\n", **overrides):
        return subprocess.run(["bash", str(root/"scripts"/SCRIPT.name)],
                              cwd=root, text=True, input=answer, capture_output=True,
                              env=dict(env, MOCK_SPENDING_LIMIT=limit, **overrides), timeout=20)
    return launch, logfile, marker

@pytest.mark.parametrize("limit", ["Off", "CurrentPeriodOff", ""])
def test_spending_limit_refuses_all_unprotected_subscriptions(demo, limit):
    launch, logfile, marker = demo
    run = launch(limit)
    assert run.returncode == 3
    assert "No resources were created" in run.stderr
    assert "terraform" not in logfile.read_text()
    assert not marker.exists()

def test_declining_confirmation_never_provisions(demo):
    launch, logfile, marker = demo
    run = launch(answer="no\n")
    assert run.returncode == 0
    assert "nothing provisioned" in run.stdout
    assert "terraform" not in logfile.read_text()
    assert not marker.exists()

def test_apply_failure_tears_down_disposable_group(demo):
    launch, logfile, marker = demo
    run = launch()
    assert run.returncode == 1, run.stderr
    assert "Confirmed resource group removed" in run.stdout
    assert "group delete" in logfile.read_text()
    assert not marker.exists()

def test_never_deletes_group_with_wrong_ownership_tag(demo):
    launch, logfile, marker = demo
    run = launch(MOCK_GROUP_TAG="unrelated")
    assert run.returncode == 4
    assert "not deleting automatically" in run.stderr
    assert "group delete" not in logfile.read_text()
    assert marker.exists()
