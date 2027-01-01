"""Saved workflows on disk, and the name matching that finds them.

The store is the dashboard's: one JSON file in the data folder, validated
through `Routine.read` on the way in and again on the way out, so editing
the file by hand cannot smuggle a step past the validation that saved it.
The matching is shared with the brain (tasks/routines.py), so "run the
daily report" means the same thing typed into the dashboard and said to the
app — and neither surface ever picks a routine by resemblance.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from morpheus.tasks.routines import Routine, RoutineError, match, name_key
from morpheus.tasks.routines_store import RoutineStore

PLAN = {"request": "open the daily report", "target": "FixtureApp", "steps": [{"action": "plan"}]}


def store(tmp_path: Path) -> RoutineStore:
    return RoutineStore.in_data_dir(tmp_path)


# ------------------------------------------------------------------- the store
def test_saving_then_listing_round_trips_the_plan(tmp_path):
    s = store(tmp_path)
    assert s.entries() == ([], [])
    assert s.save("Daily Report", PLAN) == "Daily Report"
    kept, bad = s.entries()
    assert bad == []
    assert [(name, routine.payload()) for name, routine in kept] == [("Daily Report", PLAN)]


def test_saving_the_same_name_again_replaces_it(tmp_path):
    s = store(tmp_path)
    s.save("Daily Report", PLAN)
    s.save("daily report", dict(PLAN, request="the second one"))
    kept, bad = s.entries()
    assert bad == []
    # One routine under that name: the plan is the new one and the name is
    # the one just typed. Case never separates two routines (name_key), so
    # this is a save of the same workflow, not a second entry.
    assert [(name, r.request) for name, r in kept] == [("daily report", "the second one")]


def test_a_plan_the_brain_would_refuse_is_never_saved(tmp_path):
    s = store(tmp_path)
    with pytest.raises(RoutineError):
        s.save("Sneaky", {"request": "x", "target": "y", "steps": [{"action": "click"}]})
    assert s.entries() == ([], [])  # nothing was written behind the refusal


def test_a_name_that_is_not_a_name_is_refused(tmp_path):
    s = store(tmp_path)
    for bad_name in ("   ", None, 7):
        with pytest.raises(RoutineError):
            s.save(bad_name, PLAN)
    assert s.entries() == ([], [])


def test_a_hand_edited_file_is_read_back_through_the_same_validation(tmp_path):
    s = store(tmp_path)
    s.save("Daily Report", PLAN)
    data = json.loads(s.path.read_text(encoding="utf-8"))
    data["routines"]["Daily Report"]["steps"][0]["surprise"] = True  # a field no step declares
    s.path.write_text(json.dumps(data), encoding="utf-8")
    kept, bad = s.entries()
    assert kept == []
    assert len(bad) == 1 and "Daily Report" in bad[0]


def test_a_file_that_is_not_json_reports_instead_of_raising(tmp_path):
    s = store(tmp_path)
    s.path.write_text("{not json", encoding="utf-8")
    kept, bad = s.entries()
    assert kept == [] and bad


def test_removing_matches_a_name_as_the_user_says_it(tmp_path):
    s = store(tmp_path)
    s.save("Daily Report", PLAN)
    assert s.remove("  daily   report ") == "Daily Report"
    assert s.entries() == ([], [])
    assert s.remove("Daily Report") is None


def test_find_only_answers_for_run_and_only_for_a_saved_name(tmp_path):
    s = store(tmp_path)
    s.save("Daily Report", PLAN)
    assert s.find("run the daily report")[0] == "Daily Report"
    assert s.find("run weekly report") is None
    assert s.find("open the daily report") is None  # not "run": a plan, not a workflow


# ------------------------------------------------------------------- matching
@pytest.mark.parametrize(
    ("text", "found"),
    [
        ("run Daily Report", True),  # case aside, the name as saved
        ("run the daily report", True),  # filler around the act of running
        ("run daily-report", True),  # punctuation is not part of the name
        ("run daily report.", True),  # speech transcription adds a period
        ("run report daily", False),  # order is part of the name
        ("run nothing here", False),
        ("run", False),
        ("please run daily report", False),  # the text has to begin with run
        ("open the daily report", False),
    ],
)
def test_a_name_is_found_by_its_words_and_never_by_resemblance(text, found):
    routines = {name_key("Daily Report"): Routine.read(PLAN)}
    assert (match(routines, text) is not None) is found


def test_exact_takes_the_name_as_saved_or_nothing():
    routines = {name_key("Weekly Report"): Routine.read(dict(PLAN, request="weekly"))}
    assert match(routines, "run weekly report", exact=True) is not None
    # The period is speech, not part of the name: a Run button that asks
    # exactly gets nothing rather than something it did not name.
    assert match(routines, "run weekly report.", exact=True) is None
    assert match(routines, "run weekly report.", exact=False) is not None


def test_two_routines_the_words_cannot_tell_apart_are_no_match_at_all():
    routines = {
        name_key("Daily Report"): Routine.read(dict(PLAN, request="first")),
        name_key("daily-report"): Routine.read(dict(PLAN, request="second")),
    }
    # Ambiguous: never a guess, whichever one happens to come first.
    assert match(routines, "run the daily report") is None
    # The exact name still answers for itself.
    assert match(routines, "run daily report").request == "first"
