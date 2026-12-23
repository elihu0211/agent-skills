"""逐檔判定：什麼情形可以當成「貢獻已完整進預設分支」，什麼情形一定要交給人。"""

from __future__ import annotations

import os
import subprocess
import unicodedata

import pytest
from _git_forge import RemoteBranch
from conftest import Repo
from landed import NEEDS_HUMAN, SAFE, PullRequest, judge

DEFAULT = RemoteBranch("origin", "main")


def verdict(repo: Repo, branch: str, merge: str, head: str | None = None, **pr: str) -> tuple[str, str]:
    tip = repo.sha(f"refs/heads/{branch}")
    mainline = set(repo.git("rev-list", "--first-parent", DEFAULT.ref).split())
    fields = {"number": "7", "state": "merged", "merge_sha": merge, "head_sha": tip if head is None else head, **pr}
    return judge(repo.path, tip, PullRequest(**fields), DEFAULT, mainline)


def two_parent(repo: Repo, base: str, second: str) -> str:
    """把 main 現在的內容改成雙親 merge commit 的形狀。"""
    sha = repo.git("commit-tree", "HEAD^{tree}", "-p", base, "-p", second, "-m", "Merge")
    repo.git("reset", "-q", "--hard", sha)
    repo.git("update-ref", DEFAULT.ref, sha)
    return sha


def squash_tree(repo: Repo, head: str) -> str:
    """不經工作目錄，把 head 的內容做成主幹上的 squash commit。"""
    sha = repo.git("commit-tree", f"{head}^{{tree}}", "-p", DEFAULT.ref, "-m", "squash")
    repo.git("update-ref", DEFAULT.ref, sha)
    return sha


def rename_data(repo: Repo) -> None:
    (repo.path / "new").mkdir()
    repo.git("mv", "old/data.yaml", "new/data.yaml")


# ---- 可以刪 -----------------------------------------------------------------


def test_squash_with_rename_after_main_advanced(repo: Repo) -> None:
    repo.branch("feat/x")
    rename_data(repo)
    repo.commit("rename + change", code_dot_txt="l1\nl2\nl3\n")
    base = repo.advance(other_dot_txt="unrelated\n")
    repo.squash("feat/x")
    assert verdict(repo, "feat/x", two_parent(repo, base, "feat/x"))[0] == SAFE


def test_merge_may_bring_more_than_the_branch(repo: Repo) -> None:
    repo.branch("feat/x")
    repo.commit("工作", case_dot_txt="a\n")
    assert verdict(repo, "feat/x", repo.squash("feat/x", case_dot_txt="B\na\n"))[0] == SAFE


def test_branch_synced_with_main_after_merge(repo: Repo) -> None:
    repo.branch("feat/x")
    head = repo.commit("自己的工作", x_dot_txt="x\n")
    merge = repo.squash("feat/x")
    repo.advance(later_dot_txt="別人\n")
    repo.git("switch", "-q", "feat/x")
    repo.git("merge", "-q", "main", "-m", "sync")
    assert verdict(repo, "feat/x", merge, head)[0] == SAFE


def test_tip_on_mainline_needs_no_pr(repo: Repo) -> None:
    repo.advance(other_dot_txt="v1\n")
    repo.git("branch", "feat/x", "main")
    repo.advance(other_dot_txt="v2\n")  # 現在的主幹已和 tip 不同，仍然只是主幹的過去
    assert verdict(repo, "feat/x", "", error="gh 沒登入")[0] == SAFE


def test_stacked_branch_after_lower_landed_and_changed(repo: Repo) -> None:
    repo.branch("feat/lower")
    repo.commit("下層", lower_dot_txt="lower\n")
    repo.branch("feat/upper", "feat/lower")
    repo.commit("上層", upper_dot_txt="upper\n")
    repo.squash("feat/lower")
    merge = repo.squash("feat/upper")
    repo.branch("feat/lost", "feat/upper")
    repo.commit("從沒進過主幹", lost_dot_txt="lost\n")
    repo.advance(lower_dot_txt="lower v2\n")
    assert verdict(repo, "feat/upper", merge)[0] == SAFE
    # 同樣的形狀，只多一個沒帶進去的檔案：放行條件不能連它一起吃掉
    got, note = verdict(repo, "feat/lost", merge)
    assert got == NEEDS_HUMAN and "lost.txt" in note


@pytest.mark.parametrize(
    ("local", "later"),
    [
        ({"note_dot_md": "標題\n內文"}, {"note_dot_md": "標題\n內文\n"}),
        ({"code_dot_txt": None}, {"code_dot_txt__a_dot_txt": "同名目錄\n"}),
        ({"note_dot_md": "內文\n"}, {"docs__a_dot_txt": None, "docs__b_dot_txt": "base\n主幹\n"}),
    ],
    ids=["補檔尾換行", "檔案換成目錄", "改別的檔名"],
)
def test_local_branch_behind_the_pr(repo: Repo, local: dict, later: dict) -> None:
    """PR 上後來又有 commit（機器人修格式、別人推的），本機沒拉：只看本機自己的工作有沒有進去。"""
    repo.branch("feat/x")
    repo.commit("本機的工作", **local)
    repo.branch("full", "feat/x")
    head = repo.commit("PR 上後來的 commit", **later)
    assert verdict(repo, "feat/x", repo.advance("沒帶進去", other_dot_txt="別的\n"), head)[0] == NEEDS_HUMAN
    assert verdict(repo, "feat/x", repo.squash("full"), head)[0] == SAFE


def test_binary_that_landed(repo: Repo) -> None:
    repo.branch("feat/x")
    repo.commit("logo", logo_dot_bin=b"\0\1logo")
    assert verdict(repo, "feat/x", repo.squash("feat/x"))[0] == SAFE


# ---- 內容沒有全部進去 ---------------------------------------------------------


@pytest.mark.parametrize("content", ["never merged\n", b"\0\1lost", ""])
def test_work_that_never_landed(repo: Repo, content: str | bytes) -> None:
    """PR 號稱合併、merge commit 也真的在主幹裡：只有逐檔比對擋得下來。文字、binary、空檔都要認得。"""
    repo.branch("feat/x")
    repo.commit("沒進主幹", ghost_dot_txt=content)
    got, note = verdict(repo, "feat/x", repo.advance(other_dot_txt="別的\n"))
    assert got == NEEDS_HUMAN and "ghost.txt" in note


@pytest.mark.parametrize(
    ("before", "branch", "merged"),
    [
        ("fetch\n", "fetch\nretry\nretry\n", "fetch\nretry\n"),
        ("fetch\nretry\nretry\nretry\n", "fetch\nretry\n", "fetch\nretry\nretry\n"),
    ],
    ids=["加兩行只進了一行", "刪兩行只刪了一行"],
)
def test_repeated_lines_are_counted(repo: Repo, before: str, branch: str, merged: str) -> None:
    """內容相同的行要比次數：只比有沒有出現過，會把只進去一半的變更當成全部進去。"""
    repo.advance(steps_dot_txt=before)
    repo.branch("feat/x")
    repo.commit("重複的行", steps_dot_txt=branch)
    got, note = verdict(repo, "feat/x", repo.advance(steps_dot_txt=merged))
    assert got == NEEDS_HUMAN and "steps.txt" in note


def test_mode_change_that_did_not_land(repo: Repo) -> None:
    """同一個檔案既改內容又改權限：內容進了主幹，不代表權限也進了。"""
    repo.branch("feat/x")
    (repo.path / "code.txt").chmod(0o755)
    repo.git("update-index", "--chmod=+x", "code.txt")  # core.fileMode=false 時只認 index
    repo.commit("改內容與權限", code_dot_txt="l1\nl2\nl3\n")
    got, note = verdict(repo, "feat/x", repo.advance("只帶內容", code_dot_txt="l1\nl2\nl3\n"))
    assert got == NEEDS_HUMAN and "code.txt" in note
    assert verdict(repo, "feat/x", repo.squash("feat/x"))[0] == SAFE


@pytest.mark.parametrize(("branch", "merged"), [(None, ""), ("", None)], ids=["刪檔只清空", "清空卻刪檔"])
def test_deletion_is_not_the_same_as_emptying(repo: Repo, branch: str | None, merged: str | None) -> None:
    repo.branch("feat/x")
    repo.commit("分支", code_dot_txt=branch)
    got, note = verdict(repo, "feat/x", repo.advance("合併結果", code_dot_txt=merged))
    assert got == NEEDS_HUMAN and "code.txt" in note


@pytest.mark.parametrize(
    ("branch", "merged"),
    [("l1\nl3", "l1\nl3\n"), ("l1\nl2\nl3\r\n", "l1\nl2\nl3\n"), ("l1\nl2\na\rb\n", "l1\nl2\na\rc\n")],
    ids=["檔尾換行", "CRLF", "CR 之後的字"],
)
def test_line_endings_that_did_not_land(repo: Repo, branch: str, merged: str) -> None:
    repo.branch("feat/x")
    repo.commit("分支", code_dot_txt=branch)
    got, note = verdict(repo, "feat/x", repo.advance("字相同，換行不同", code_dot_txt=merged))
    assert got == NEEDS_HUMAN and "code.txt" in note


def test_local_work_dropped_by_a_later_commit_on_the_pr(repo: Repo) -> None:
    """別人在 PR 上解衝突時選了主幹版，本機沒拉：PR 合併了，本機那幾行卻沒進主幹。"""
    repo.branch("feat/x")
    repo.commit("本機的工作", code_dot_txt="l1\nl2 本機\n", other_dot_txt="一起推的\n")
    repo.branch("full", "feat/x")
    head = repo.commit("解衝突時丟掉", code_dot_txt="l1\nl2\n")
    got, note = verdict(repo, "feat/x", repo.squash("full"), head)
    assert got == NEEDS_HUMAN and "code.txt" in note


def test_rename_landed_only_half(repo: Repo) -> None:
    repo.branch("feat/x")
    rename_data(repo)
    repo.commit("rename")
    moved = (repo.path / "new/data.yaml").read_text(encoding="utf-8")
    got, note = verdict(repo, "feat/x", repo.advance("只加了新檔，舊檔沒刪", new__data_dot_yaml=moved))
    assert got == NEEDS_HUMAN and "old/data.yaml" in note


def test_ours_merge_makes_tip_an_ancestor_without_its_content(repo: Repo) -> None:
    repo.branch("feat/x")
    repo.commit("被丟掉的工作", x_dot_txt="x\n")
    repo.git("switch", "-q", "main")
    repo.git("merge", "-q", "-s", "ours", "feat/x", "-m", "ours")
    repo.git("update-ref", DEFAULT.ref, "main")
    assert repo.git("merge-base", "--is-ancestor", "feat/x", "main") == ""
    assert verdict(repo, "feat/x", repo.sha("main"))[0] == NEEDS_HUMAN


# ---- 合併之後本機又多了工作 ----------------------------------------------------


@pytest.fixture
def merged(repo: Repo) -> tuple[Repo, str, str]:
    """feat/x 已 squash 進主幹，目前停在 feat/x；回傳 (repo, merge commit, PR head)。"""
    repo.branch("feat/x")
    head = repo.commit("加兩行", code_dot_txt="l1\nl2\nADD-A\nADD-B\n")
    merge = repo.squash("feat/x")
    repo.git("switch", "-q", "feat/x")
    assert verdict(repo, "feat/x", merge, head)[0] == SAFE
    return repo, merge, head


@pytest.mark.parametrize(
    "files",
    [
        {"shot_dot_png": b"\211PNG\0\1"},
        {"marker_dot_empty": ""},
        {"code_dot_txt": "l1\nl2\nADD-A\n"},  # 拿掉一行：剩下的增刪行仍是合併內容的子集合
        {"docs__a_dot_txt": None},
        {"notes_dot_md": "只在本機\n"},
    ],
    ids=["binary", "空檔", "拿掉已合併的一行", "刪檔", "新檔"],
)
def test_local_work_after_merge(merged: tuple[Repo, str, str], files: dict) -> None:
    repo, merge, head = merged
    repo.commit("只在本機", **files)
    assert verdict(repo, "feat/x", merge, head)[0] == NEEDS_HUMAN


@pytest.mark.parametrize(
    "name",
    [
        unicodedata.normalize("NFD", "café.txt"),
        pytest.param("Icon\r", marks=pytest.mark.skipif(os.name == "nt", reason="Windows 的 git 不收含 CR 的檔名")),
    ],
    ids=["NFD", "CR"],
)
def test_local_work_in_a_file_with_an_unusual_name(repo: Repo, name: str) -> None:
    """路徑在傳給 git 或讀回來的途中被改寫，就到處都「查無此檔」，看起來像原封不動。"""

    def commit(text: str) -> str:
        blob = repo.path.parent / "blob"
        blob.write_text(text, encoding="utf-8")
        sha = repo.git("hash-object", "-w", str(blob))
        # 不經工作目錄與 git 的路徑參數，檔名才會原樣進 index
        subprocess.run(["git", "update-index", "-z", "--index-info"], cwd=repo.path, input=f"100644 {sha}\t{name}\0".encode(), check=True)
        repo.git("commit", "-qm", "改檔")
        return repo.sha()

    repo.branch("feat/x")
    head = commit("v1\n")
    merge = squash_tree(repo, head)
    assert verdict(repo, "feat/x", merge, head)[0] == SAFE
    repo.git("symbolic-ref", "HEAD", "refs/heads/feat/x")
    repo.git("read-tree", "HEAD")
    commit("v1\n只在本機\n")
    assert verdict(repo, "feat/x", merge, head)[0] == NEEDS_HUMAN


def test_mode_change_after_merge(merged: tuple[Repo, str, str]) -> None:
    repo, merge, head = merged
    repo.git("update-index", "--chmod=+x", "docs/a.txt")
    repo.git("commit", "-qm", "只改權限")
    assert verdict(repo, "feat/x", merge, head)[0] == NEEDS_HUMAN


# ---- PR 資料不足或查不到 -------------------------------------------------------


@pytest.mark.parametrize(
    ("fields", "reason"),
    [
        ({"error": "gh auth login"}, "查 PR 失敗：gh auth login"),
        ({"state": ""}, "查無 PR"),
        ({"state": "open"}, "open"),
        ({"state": "closed"}, "closed"),
        ({"merge_sha": ""}, "merge commit"),
        ({"head_sha": ""}, "沒有回報 head commit"),
        ({"head_sha": "f" * 40}, "refs/pull/7/head"),
        ({"merge_sha": "f" * 40}, "歷史內"),
    ],
)
def test_incomplete_pr_data(merged: tuple[Repo, str, str], fields: dict[str, str], reason: str) -> None:
    repo, merge, head = merged
    pr = {"number": "7", "state": "merged", "merge_sha": merge, "head_sha": head, **fields}
    got, note = judge(repo.path, head, PullRequest(**pr), DEFAULT, set())
    assert got == NEEDS_HUMAN and reason in note


def test_merge_commit_outside_default_branch(repo: Repo) -> None:
    """合併進別的分支（例如疊層 PR 的下層）不算進預設分支。"""
    repo.branch("feat/lower")
    repo.branch("feat/x", "feat/lower")
    head = repo.commit("工作", x_dot_txt="x\n")
    repo.git("switch", "-q", "feat/lower")
    repo.git("merge", "-q", "--squash", "feat/x")
    got, note = verdict(repo, "feat/x", repo.commit("squash 進 feat/lower"), head)
    assert got == NEEDS_HUMAN and "歷史內" in note


def test_git_failure_is_not_an_empty_diff(merged: tuple[Repo, str, str]) -> None:
    repo, merge, head = merged
    blob = repo.sha("refs/heads/feat/x:code.txt")
    loose = repo.path / ".git/objects" / blob[:2] / blob[2:]
    loose.chmod(0o644)  # Windows 不能刪唯讀檔
    loose.unlink()
    got, note = verdict(repo, "feat/x", merge, head)
    assert got == NEEDS_HUMAN and "git diff 失敗" in note


def test_user_diff_settings_do_not_change_the_verdict(merged: tuple[Repo, str, str]) -> None:
    repo, merge, head = merged
    repo.git("config", "diff.external", "/usr/bin/true")
    repo.git("config", "color.ui", "always")
    repo.git("config", "diff.renames", "copies")
    assert verdict(repo, "feat/x", merge, head)[0] == SAFE
    repo.commit("只在本機", code_dot_txt="l1\nl2\nADD-A\nADD-C\n")
    assert verdict(repo, "feat/x", merge, head)[0] == NEEDS_HUMAN
