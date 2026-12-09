"""shell_cmd 的分段與拆前綴：每一條都是 git 守衛曾經放過、或該放行卻擋下的寫法。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from shell_cmd import Command, commands, split_options  # noqa: E402


def git(*args: str, cwd: str | None = None) -> Command:
    return Command("git", args, cwd)


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("git branch -D x", [git("branch", "-D", "x")]),
        ("git status; git add .", [git("status"), git("add", ".")]),
        ("git fetch && git push || true", [git("fetch"), git("push"), Command("true", ())]),
        ("git log | head", [git("log"), Command("head", ())]),
        ("git status\ngit branch -D y", [git("status"), git("branch", "-D", "y")]),
        ("(cd x && git push)", [Command("cd", ("x",)), git("push")]),
        ("git push origin main &>/dev/null &", [git("push", "origin", "main")]),
        ("git branch -D x 2>/dev/null >&2", [git("branch", "-D", "x")]),
    ],
)
def test_segments(line: str, expected: list[Command]) -> None:
    assert commands(line) == expected


@pytest.mark.parametrize(
    "line",
    [
        "FOO=1 git add .",
        "env git add .",
        "env -i -u HOME BAR=2 git add .",
        "command git add .",
        "command -p git add .",
        "exec git add .",
        "nohup git add .",
        "time -p git add .",
        "/usr/bin/git add .",
        'bash -c "git add ."',
        "sh -lc 'git add .'",
        "bash -o pipefail -c 'git add .'",
        "eval git add .",
        "echo $(git add .)",
        'echo "$(git add .)"',
        "echo `git add .`",
        "if true; then git add .; fi",
        "for f in a; do git add .; done",
        "{ git add .; }",
        "git status # 先看狀態\ngit add .",
        "bash <<'EOF'\ngit add .\nEOF",
        # `$(…)` 裡的 heredoc 內文與註解是資料，其中的引號、括號不能打斷配對
        'git commit -m "$(cat <<\'EOF\'\ndon\'t\nEOF\n)" && git add .',
        "x=$(cat <<'EOF'\na) don't\nEOF\n); git add .",
        'x="$(cat <<\'EOF\'\nsay "hi\nEOF\n)"; git add .',
        'x="$(cat <<-EOF\n\tit\'s\n\tEOF\n)"; git add .',
        'x="$(cat <<EOF\nit\'s\nEOF)"; git add .',
        'x="$(echo "$(cat <<\'EOF\'\n\'\nEOF\n)")"; git add .',
        'x="$(ls # don\'t\n)"; git add .',
        'x="$(echo $((1<<2))\n)"; git add .',
        'x="$(wc -c <<<a\n)"; git add .',
        # 算術 `((…))` 裡的 `<<` 是位移，之後各行仍是指令
        "echo $((1<<2))\ngit add .",
        "echo $(((1<<2)+1))\ngit add .",
        "((x<<=1))\ngit add .",
        "((x = 1 << 2)) && echo ok\ngit add .",
        "for ((i=0; i<1<<3; i++)); do :; done\ngit add .",
        "a=($((1<<2)))\ngit add .",
        "echo $((\n1 << 2\n))\ngit add .",
        "echo $(( $(git add .) << 1 ))",
        # `((a); b)` 是巢狀子 shell，不是算術
        "x=\"$( ((cat <<'EOF'\na) it's\nEOF\n); true) )\"; git add .",
    ],
)
def test_unwraps_to_git_add(line: str) -> None:
    assert git("add", ".") in commands(line), commands(line)


@pytest.mark.parametrize(
    "line",
    [
        "command -v git",
        "echo 'git add .'",
        "echo '$(git add .)'",
        "# git add .",
        "cat <<'EOF'\ngit add .\nEOF",
        "cat <<-EOF\n\tgit add .\n\tEOF",
        'git commit -m "$(cat <<\'EOF\'\n不要 git add .\nEOF\n)"',
        "grep -r 'git add .' docs",
        "((cat <<'EOF'\ngit add .\nEOF\n); true)",
        "echo $((1<<2)); cat <<'EOF'\ngit add .\nEOF",
    ],
)
def test_data_is_not_a_command(line: str) -> None:
    assert git("add", ".") not in commands(line), commands(line)


def test_heredoc_body_skipped_but_later_lines_parsed() -> None:
    assert commands("cat <<EOF > notes.md\ngit add .\nEOF\ngit status") == [
        Command("cat", (), unquoted_heredoc=True),
        git("status"),
    ]


def test_unquoted_heredoc_tracking() -> None:
    assert commands("cat <<EOF\nhi\nEOF") == [Command("cat", (), unquoted_heredoc=True)]
    for quoted in ("cat <<'EOF'\nhi\nEOF", 'cat <<"EOF"\nhi\nEOF', "cat <<\\EOF\nhi\nEOF"):
        assert commands(quoted) == [Command("cat", (), unquoted_heredoc=False)], quoted
    nested = commands('gh pr create --body "$(cat <<EOF\nhi\nEOF)"')
    assert any(c.program == "gh" and c.args[:2] == ("pr", "create") for c in nested)
    assert any(c.program == "cat" and c.unquoted_heredoc for c in nested)
    assert commands('echo "gh pr create <<EOF"') == [Command("echo", ("gh pr create <<EOF",))]
    assert commands("cat <<'EOF'\ngh pr create <<EOF\nEOF") == [Command("cat", (), unquoted_heredoc=False)]


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("git -C repo push", git("push", cwd="repo")),
        ("git -C a -C b push", git("push", cwd="a/b")),
        ("git -C a -C /abs push", git("push", cwd="/abs")),
        ("git -c core.hooksPath=x --no-pager --git-dir .git --work-tree . push", git("push")),
        ("git --git-dir=.git --namespace ns --config-env x=Y --attr-source HEAD commit", git("commit")),
    ],
)
def test_git_global_options(line: str, expected: Command) -> None:
    assert commands(line) == [expected]


def test_line_continuation_and_quotes() -> None:
    assert commands("git push \\\n  origin 'feat/a b'") == [git("push", "origin", "feat/a b")]


def test_split_options_values_are_not_flags() -> None:
    opts, operands = split_options(
        ["-m", "-n", "-am", "x", "--author", "a", "--no-verify", "--date=now", "--", "-q"],
        short_values="mF",
        long_values=["--author"],
    )
    assert opts == [("-m", "-n"), ("-a", None), ("-m", "x"), ("--author", "a"), ("--no-verify", None), ("--date", "now")]
    assert operands == ["-q"]


def test_split_options_attached_value_never_takes_next_argument() -> None:
    opts, operands = split_options(["-uall", "-S", "x", "-aSdeadbeef"], short_values="m", short_attached="uS")
    assert opts == [("-u", "all"), ("-S", None), ("-a", None), ("-S", "deadbeef")]
    assert operands == ["x"]


def test_split_options_clusters() -> None:
    opts, operands = split_options(["-fD", "feat/x"])
    assert opts == [("-f", None), ("-D", None)]
    assert operands == ["feat/x"]
