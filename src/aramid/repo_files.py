"""Which of a repo's aramid-written files differ from what the installed tool
writes. Read-only, offline, and cheap: the session-start hook calls `behind`.

The heavy modules are imported inside `behind`, and looked up as module
attributes when it runs, so importing this module costs nothing and a test can
replace what a check calls.
"""
import contextlib
from pathlib import Path

LABELS = ("CLAUDE.md block", "AGENTS.md block", "agent hooks", "MCP entry",
          "git hook shims", "ARAMID.md")


def behind(root: Path) -> list[str]:
    """Labels, in the order of LABELS, of the files that are STALE. Any other
    state (absent, damaged, tampered...) is `doctor`'s to report: a line at
    every session start for a file that was removed would never go away.
    Never raises: a check that fails, an import included, contributes nothing
    and the rest still run. Each check imports what it uses inside its own
    body and looks the functions up as module attributes when it runs."""
    found: set[str] = set()

    def blocks():
        from aramid import agent_files
        for name, state in agent_files.agent_block_states(root):
            if state == "stale":
                found.add(f"{name} block")

    def agent_hooks():
        from aramid import agent_settings
        if agent_settings.settings_state(root) == "stale":
            found.add("agent hooks")

    def mcp():
        from aramid import agent_mcp
        if agent_mcp.mcp_state(root) == "stale":
            found.add("MCP entry")

    def shims():
        from aramid import hooks
        from aramid.commands import doctor
        # The second probe covers a hooks directory another tool moved, which
        # the first does not look at; its other lines report and do not count.
        # Both probes ask git where the hooks directory is; once is enough.
        with hooks.hooks_dir_once():
            stale = doctor.probe_stale_shims(root)
            relocated = doctor.probe_relocated_shims(root)
        if stale or any("is STALE" in line for line in relocated):
            found.add("git hook shims")

    def aramid_md():
        from aramid.commands import init
        wanted = init.aramid_md_as_recorded(root)
        if wanted is None:
            return
        have = (root / "ARAMID.md").read_text(encoding="utf-8")
        if wanted.replace("\r\n", "\n") != have.replace("\r\n", "\n"):
            found.add("ARAMID.md")

    for check in (blocks, agent_hooks, mcp, shims, aramid_md):
        with contextlib.suppress(Exception):
            check()
    return [label for label in LABELS if label in found]
