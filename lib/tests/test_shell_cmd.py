"""shell_cmd 的分段與拆前綴：每一條都是 git 守衛曾經放過、或該放行卻擋下的寫法。"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from shell_cmd import Command, commands, has_option, split_options  # noqa: E402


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


@pytest.mark.parametrize(
    "line",
    [
        # 這些 `<<` 不是 heredoc：之後各行仍是指令
        "echo $[1<<2]\ngit add .",
        "echo $[ 1 << 2 ]\ngit add .",
        "echo ${x:1<<2}\ngit add .",
        "echo ${x:-<<}\ngit add .",
        "echo ${x:-${y:1<<2}}\ngit add .",
        "echo $(echo ${x:1<<2}\n)\ngit add .",
        "a[1<<2]=3\ngit add .",
        "a[1<<2]+=3\ngit add .",
        "a[1<<2]\ngit add .",
        "a[ 1 << 2 ]=3\ngit add .",
        "x=1 a[1<<2]=3\ngit add .",
        "if true; then a[1<<2]=3; fi\ngit add .",
        "echo $(a[1<<2]=3\n)\ngit add .",
        "a=([1<<2]=3)\ngit add .",
        "a=(\n[1<<2]=3 # don't\n)\ngit add .",
        'echo $(a=([1<<2]=3)\n)\ngit add .',
        # 引號裡的括號不影響找算術與展開的結尾
        '(( x = ")" << 2 ))\ngit add .',
        '(( x = ${y#")"} << 2 ))\ngit add .',
        'echo $(echo ${a[")"]}; git add .)',
        # 同一行的陣列元素或 `+=` 指定是前綴
        "a[0]=1 git add .",
        "a[ 0 ]=1 git add .",
        "x+=1 git add .",
        # 未加引號的 heredoc：內文裡的命令替換會執行，內文的引號不保護
        "cat <<EOF\n$(git add .)\nEOF",
        "cat <<EOF\n'$(git add .)'\nEOF",
        "cat <<-EOF\n\t`git add .`\n\tEOF",
        "cat <<EOF\n$((1 + $(git add .)))\nEOF",
        "bash <<EOF\necho '$(git add .)'\nEOF",
        'x="$(cat <<EOF\n$(git add .)\nEOF\n)"',
        "cat <<A <<'B'\n$(git add .)\nA\nliteral\nB",
    ],
)
def test_command_is_seen(line: str) -> None:
    assert git("add", ".") in commands(line), commands(line)


@pytest.mark.parametrize(
    "line",
    [
        "cat <<EOF\n\\$(git add .)\n\\`git add .\\`\nEOF",
        "cat <<'EOF'\n$(git add .)\nEOF",
        "cat <<\\EOF\n`git add .`\nEOF",
        "cat <<EOF\ngit add .\n$HOME ${x} $((1 + 2))\nEOF",
        # 參數位置的 `a[…]` 與 declare 之後的 `<<` 仍是 heredoc
        "echo a[1<<2\ngit add .\n2",
        "declare a[1<<2\ngit add .\n2",
    ],
)
def test_heredoc_data_stays_data(line: str) -> None:
    assert git("add", ".") not in commands(line), commands(line)


def after(line: str) -> list[str | None]:
    """最後一段 `git commit` 之前、一定成功過的指令的子指令。"""
    commit = [c for c in commands(line) if c.program == "git" and c.args[:1] == ("commit",)][-1]
    return [c.args[0] if c and c.args else None for c in commit.after]


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("git switch -c x && git commit", ["switch"]),
        ("git switch -c x &&\n  git add f && # 註解\n git commit", ["switch", "add"]),
        ("git status; git switch -c x && git commit", ["switch"]),
        ("a || b && git switch -c x && git commit", ["switch"]),
        ("git switch -c x; git commit", []),
        ("git switch -c x\ngit commit", []),
        ("git switch -c x || git commit", []),
        ("git switch -c x & git commit", []),
        ("git switch -c x | cat && git commit", []),
        ("true | git switch -c x && git commit", []),
        ("true || git switch -c x && git commit", []),
        ("true ||\n git switch -c x && git commit", []),
        ("git switch -c x || true && git commit", []),
        ("(git switch -c x || true) && git commit", []),
        ("git switch -c x && (git commit)", []),
        ("{ git switch -c x; true; } && git commit", [None]),
    ],
)
def test_and_chain(line: str, expected: list[str | None]) -> None:
    got = after(line)
    if line.startswith("{"):
        assert "switch" not in got, got
    else:
        assert got == expected


@pytest.mark.parametrize(
    ("line", "plain"),
    [
        ("git commit", True),
        ("git -C repo commit", True),
        ("GIT_DIR=x git commit", False),
        ("env git commit", False),
        ("git --git-dir=x commit", False),
        ("! git commit", False),
        ("bash -c 'git commit'", False),
        ("echo $(git commit)", False),
    ],
)
def test_plain_git(line: str, plain: bool) -> None:
    (commit,) = [c for c in commands(line) if c.program == "git"]
    assert commit.plain is plain


def test_has_option_accepts_long_abbreviations() -> None:
    opts = [("--forc", None), ("-d", None)]
    assert has_option(opts, "--force") and has_option(opts, "-d")
    assert not has_option(opts, "--format", "-D")
    assert not has_option([("--force-with-lease", None)], "--force")
