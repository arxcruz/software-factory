"""The acceptance points of a spec are read, numbered, joined and enforced in code."""
import pytest

from factory import builder
from factory.core import acceptance as acc


SPEC_LIST = """# Spec

## 1. Mission

Do it.

## 6. Acceptance

- **A.** the first thing
  continues here
- **B.** the second thing
1. a numbered one

## 7. Notes

- not a point
"""


def test_happy_the_points_are_the_list_items_of_the_acceptance_section_numbered_in_order():
    points = acc.read_points(SPEC_LIST)
    assert [p for p, _ in points] == ["P1", "P2", "P3"]
    assert points[0][1] == "**A.** the first thing continues here"
    assert "not a point" not in " ".join(t for _, t in points)


def test_happy_without_a_list_each_paragraph_is_a_point():
    spec = "# S\n\n### Acceptance criteria\n\nFirst paragraph\nsame paragraph.\n\nSecond one.\n\n### Next\n\nx\n"
    assert acc.read_points(spec) == [("P1", "First paragraph same paragraph."), ("P2", "Second one.")]


@pytest.mark.parametrize("heading", ["Done when", "Definition of done", "ACCEPTANCE", "3) Acceptance:"])
def test_happy_other_headings_are_found(heading):
    assert acc.read_points(f"# S\n\n## {heading}\n\n- one\n- two\n") == [("P1", "one"), ("P2", "two")]


def test_edge_a_spec_with_no_acceptance_section_has_no_points():
    assert acc.read_points("# S\n\n## Goals\n\n- one\n") == []
    assert acc.read_points("") == []


def test_edge_the_section_ends_at_a_heading_of_the_same_or_higher_level_not_a_lower_one():
    spec = "## Acceptance\n\n- one\n\n### Detail\n\n- two\n\n## Other\n\n- three\n"
    assert [t for _, t in acc.read_points(spec)] == ["one", "two"]


def answer(pid, status, repo="app", category="", evidence=""):
    return {"id": pid, "status": status, "repo": repo, "category": category, "evidence": evidence}


def test_happy_two_parts_that_word_a_point_differently_are_joined_by_id():
    points = [("P1", "the thing")]
    one, _ = acc.answers_of({"acceptance": [{"id": "P1", "status": "met", "evidence": "code in a.py", "repo": "app"}]},
                            {"P1"}, ["app"])
    two, _ = acc.answers_of({"acceptance": [{"id": "p1", "status": "not proven", "evidence": "worded otherwise"}]},
                            {"P1"}, ["app"])
    joined = acc.join(points, [one, two])
    assert list(joined) == ["P1"] and joined["P1"]["status"] == "met" and joined["P1"]["evidence"] == "code in a.py"


def test_happy_a_point_met_by_code_in_one_part_and_a_test_in_another_is_met():
    joined = acc.join([("P1", "x")], [[answer("P1", "not proven")], [answer("P1", "met", evidence="test_x")]])
    assert joined["P1"]["status"] == "met" and not acc.blocks(joined["P1"])


def test_happy_not_met_in_any_part_wins():
    joined = acc.join([("P1", "x")], [[answer("P1", "met")], [answer("P1", "not met")]])
    assert joined["P1"]["status"] == "not met" and acc.blocks(joined["P1"])


def test_edge_an_id_nobody_answers_is_not_proven_and_blocks():
    joined = acc.join([("P1", "x"), ("P2", "y")], [[answer("P1", "met")]])
    assert joined["P2"]["status"] == "not proven" and not joined["P2"]["answered"] and acc.blocks(joined["P2"])
    assert joined["P2"]["repo"] is None


@pytest.mark.parametrize("category,blocks", [("security", True), ("data-loss", True), ("", False)])
def test_happy_not_proven_blocks_only_for_security_or_lost_data(category, blocks):
    joined = acc.join([("P1", "x")], [[answer("P1", "not proven", category=category)]])
    assert acc.blocks(joined["P1"]) is blocks


def test_edge_the_most_severe_category_any_part_gave_is_kept():
    joined = acc.join([("P1", "x")], [[answer("P1", "not proven")], [answer("P1", "not proven", category="security")]])
    assert joined["P1"]["category"] == "security"


def test_edge_answers_for_unknown_ids_are_ignored_and_listed():
    got, ignored = acc.answers_of({"acceptance": [{"id": "P9", "status": "met"}, "junk",
                                                  {"id": "P1", "status": "bogus"}]}, {"P1"}, ["app"])
    assert [a["status"] for a in got] == ["not proven"] and ignored == ["P9", "'junk'"]


def test_edge_deciding_answers_that_name_different_repositories_leave_the_repository_unknown():
    joined = acc.join([("P1", "x")], [[answer("P1", "not met", repo="a")], [answer("P1", "not met", repo="b")]])
    assert joined["P1"]["repo"] is None
    assert acc.join([("P1", "x")], [[answer("P1", "not met", repo="a")]], single="a")["P1"]["repo"] == "a"


def test_happy_the_repository_of_an_answer_is_read_as_a_finding_reads_it():
    got, _ = acc.answers_of({"acceptance": [{"id": "P1", "status": "met", "repo": "owner/lib"},
                                            {"id": "P1", "status": "met", "repository": "app"},
                                            {"id": "P1", "status": "met", "repo": "nope"},
                                            {"id": "P1", "status": "met"}]}, {"P1"}, ["app", "lib"])
    assert [a["repo"] for a in got] == ["lib", "app", None, None]
    one, _ = acc.answers_of({"acceptance": [{"id": "P1", "status": "met"}]}, {"P1"}, ["app"])
    assert one[0]["repo"] == "app"


def test_happy_a_point_that_names_another_repository_is_out_of_scope_for_a_fix():
    points = [("P1", "app writes the file"), ("P2", "lib exports it"), ("P3", "nothing named"), ("P4", "app and lib agree")]
    judged, skipped = acc.out_of_scope(points, "app", ["app", "lib", "app-ui"])
    assert [p for p, _ in judged] == ["P1", "P3", "P4"] and [s[0] for s in skipped] == ["P2"]


def test_edge_a_hyphenated_repository_name_is_not_found_inside_a_longer_one():
    judged, skipped = acc.out_of_scope([("P1", "the app-ui shows it")], "app", ["app", "app-ui"])
    assert judged == [] and [s[0] for s in skipped] == ["P1"]


def test_happy_on_a_never_merge_repository_no_point_of_the_job_is_judged():
    judged, skipped = acc.out_of_scope([("P1", "x"), ("P2", "y")], "tests", ["tests", "app"], never_merge=True)
    assert judged == [] and len(skipped) == 2 and "never-merge" in skipped[0][2]


# ---- the prompt limit counts bytes ---------------------------------------------------------------

def test_happy_a_cut_never_lands_inside_a_character():
    text = "é" * 10                                    # two bytes each
    head, rest = builder.cut_bytes(text, 5)
    assert head == "éé" and rest == "é" * 8 and builder.nbytes(head) <= 5
    assert builder.cut_bytes("abc", 10) == ("abc", "")


def test_happy_parts_are_cut_between_files_and_a_big_file_is_split_and_marked_partial():
    small = [("app", f"f{i}.py", f"diff --git a/f{i}.py b/f{i}.py\n+" + "x" * 100) for i in range(4)]
    parts = builder.pack_parts(small, 450)
    assert len(parts) > 1 and all(builder.nbytes(p) <= 450 for p in parts)
    assert all(f"f{i}.py" in "".join(parts) for i in range(4))
    big = [("app", "big.py", "diff --git a/big.py b/big.py\n+" + "é" * 600)]
    pieces = builder.pack_parts(big, 400)
    assert len(pieces) > 2 and all(builder.nbytes(p) <= 400 and "PARTIAL" in p for p in pieces)
    assert "".join(p.split("```diff\n", 1)[1].rsplit("\n```", 1)[0] for p in pieces) == big[0][2]


def test_error_no_room_for_the_diff_is_an_error_not_an_empty_part():
    with pytest.raises(builder.NoRoom):
        builder.pack_parts([("app", "a", "x")], 10)
