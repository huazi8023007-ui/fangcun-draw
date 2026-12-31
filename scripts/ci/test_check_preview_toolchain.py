"""Self-test for check_preview_toolchain.py on the preview workflows.

Usage: python3 scripts/ci/test_check_preview_toolchain.py

The tests assert that both preview workflows pin ``dtolnay/rust-toolchain@1.97.0``,
run ``cargo build ... --locked`` and echo the commit SHA, ``rustc -Vv`` and
``cargo -V`` to the build log.
"""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_preview_toolchain import MACOS_WF, PREVIEW_WF, check_workflow

PIN = "      - uses: dtolnay/rust-toolchain@1.97.0\n"
BUILD = "      - run: cargo build --release --locked\n"
LOG = (
    "      - name: Log toolchain info\n"
    "        run: |\n"
    '          echo "sha: $(git rev-parse HEAD)"\n'
    "          rustc -Vv\n"
    "          cargo -V\n"
)


class PreviewToolchainTest(unittest.TestCase):
    def test_preview_pins_rust_and_locked(self):
        self.assertEqual(check_workflow(PREVIEW_WF), (True, ""))

    def test_macos_pins_rust_and_locked(self):
        self.assertEqual(check_workflow(MACOS_WF), (True, ""))

    def check_steps(self, steps, log=True):
        tail = LOG if log else ""
        for path, job in [(PREVIEW_WF, "windows-x64"), (MACOS_WF, "build")]:
            # A valid step in another job cannot make the build job pass.
            text = (
                f"jobs:\n  {job}:\n    steps:\n{steps}{tail}"
                f"  other:\n    steps:\n{PIN}{BUILD}{LOG}"
            )
            with patch.object(Path, "read_text", return_value=text):
                result = check_workflow(path)
            yield result

    def test_pin_is_an_action_before_the_build(self):
        for steps in [
            "      # uses: dtolnay/rust-toolchain@1.97.0\n" + BUILD,
            "      - run: echo dtolnay/rust-toolchain@1.97.0\n" + BUILD,
            PIN.replace("@1.97.0", "@1.97.01") + BUILD,
            PIN + "      - uses: dtolnay/rust-toolchain@stable\n" + BUILD,
            BUILD + PIN,
        ]:
            for ok, message in self.check_steps(steps):
                self.assertFalse(ok, steps)
                self.assertIn("1.97.0", message)

    def test_only_a_build_with_a_locked_argument_counts(self):
        for run in [
            "echo cargo build --locked",
            "cargo test --locked",
            "cargo build # --locked",
            "cargo build --locked-extra",
            "cargo build -- --locked",
            "cargo build; echo --locked",
            "cargo build --locked && cargo build",
            "cargo build --locked && env CARGO_TERM_COLOR=never cargo build",
            'cargo build --locked\n      - run: "cargo build --release"',
            'cargo build --locked\n      - run: "cargo build --release" # --locked',
            "|\n          # cargo build --locked\n          cargo build",
            "|\n          cargo build --locked\n          cargo build --release",
        ]:
            steps = PIN + f"      - run: {run}\n"
            for ok, message in self.check_steps(steps):
                self.assertFalse(ok, run)
                self.assertIn("cargo build", message)

    def test_quoted_builds_and_environment_prefixes(self):
        for run in [
            '"cargo build --locked" # preview',
            "'cargo build --locked' # preview",
            'env FOO="two words" BAR=1 cargo build --locked',
            "CARGO_TERM_COLOR=never cargo build --locked",
        ]:
            for result in self.check_steps(PIN + f"      - run: {run}\n"):
                self.assertEqual(result, (True, ""), run)

    def test_multiple_locked_builds_in_named_and_inline_steps(self):
        steps = PIN + BUILD + (
            "      - name: Build another target\n"
            "        run: |\n"
            '          cargo build --locked --target "$TARGET" # second target\n'
        )
        for result in self.check_steps(steps):
            self.assertEqual(result, (True, ""), result)

    def test_each_build_job_echoes_commit_and_tool_versions(self):
        # The other job has a valid log step; it must not satisfy this one.
        for ok, message in self.check_steps(PIN + BUILD, log=False):
            self.assertFalse(ok)
            self.assertIn("does not echo", message)
        for broken in [
            LOG.replace('echo "sha: $(git rev-parse HEAD)"\n', ""),
            LOG.replace(
                'echo "sha: $(git rev-parse HEAD)"',
                'echo "sha=$(git rev-parse HEAD)" >> "$GITHUB_OUTPUT"',
            ),
            LOG.replace(
                "          rustc -Vv\n",
                "          rustc -Vv > /dev/null 2>&1 || true\n",
            ),
            LOG.replace(
                "          cargo -V\n",
                "          cargo -V > /dev/null 2>&1 || true\n",
            ),
        ]:
            for ok, message in self.check_steps(PIN + BUILD + broken, log=False):
                self.assertFalse(ok, broken)
                self.assertIn("does not echo", message)


if __name__ == "__main__":
    unittest.main()
