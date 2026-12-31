"""Tests for saving the owner's answers to a review."""
import json
import os

import pytest

from alx_zoning_illegal_homes.review import answers

REVIEW = {"sources": ["City's data", "Laser scan"],
          "items": [{"id": "a", "values": {"City's data": "9 ft", "Laser scan": "16 ft"}},
                    {"id": "b", "values": {"City's data": "12 ft", "Laser scan": "No building"}}]}


def test_answers_start_empty_when_the_file_is_missing(tmp_path):
    assert answers.load_answers(tmp_path / "answers.json") == {}


def test_saving_stores_answer_note_time_and_values(tmp_path):
    path = tmp_path / "answers.json"
    saved = answers.save_answer(path, REVIEW, "a", "Laser scan", "Two stories")
    assert saved["answer"] == "Laser scan" and saved["note"] == "Two stories"
    assert saved["values"] == {"City's data": "9 ft", "Laser scan": "16 ft"}
    assert len(saved["answered"]) == 19
    assert answers.load_answers(path) == {"a": saved}


def test_saving_again_replaces_the_answer(tmp_path):
    path = tmp_path / "answers.json"
    answers.save_answer(path, REVIEW, "a", "Laser scan")
    answers.save_answer(path, REVIEW, "a", "City's data")
    assert answers.load_answers(path)["a"]["answer"] == "City's data"


def test_clearing_removes_the_answer(tmp_path):
    path = tmp_path / "answers.json"
    answers.save_answer(path, REVIEW, "a", "Laser scan")
    assert answers.save_answer(path, REVIEW, "a", None) is None
    assert answers.load_answers(path) == {}


@pytest.mark.parametrize("item_id,choice", [("zzz", "Laser scan"), ("a", "Maybe")])
def test_unknown_item_or_choice_is_refused(tmp_path, item_id, choice):
    path = tmp_path / "answers.json"
    answers.save_answer(path, REVIEW, "b", "Laser scan")
    before = path.read_bytes()
    with pytest.raises(ValueError):
        answers.save_answer(path, REVIEW, item_id, choice)
    assert path.read_bytes() == before


@pytest.mark.parametrize("choice", answers.EXTRA_CHOICES)
def test_extra_choices_are_always_allowed(tmp_path, choice):
    path = tmp_path / "answers.json"
    assert answers.save_answer(path, REVIEW, "a", choice)["answer"] == choice


def test_note_round_trips_exactly(tmp_path):
    path = tmp_path / "answers.json"
    note = 'Say "hi" <b> & 3½ ft, café'
    answers.save_answer(path, REVIEW, "a", "Laser scan", note)
    assert answers.load_answers(path)["a"]["note"] == note
    assert "café" in path.read_text(encoding="utf-8")


def test_answers_for_items_no_longer_listed_are_kept(tmp_path):
    path = tmp_path / "answers.json"
    path.write_text(json.dumps({"gone": {"answer": "Laser scan"}}), encoding="utf-8")
    answers.save_answer(path, REVIEW, "b", "City's data")
    assert set(answers.load_answers(path)) == {"gone", "b"}


def test_failed_write_leaves_the_old_file(tmp_path, monkeypatch):
    path = tmp_path / "answers.json"
    answers.save_answer(path, REVIEW, "a", "Laser scan")

    def broken(*_args):
        raise OSError("disk full")
    monkeypatch.setattr(os, "replace", broken)
    with pytest.raises(OSError):
        answers.save_answer(path, REVIEW, "a", "City's data")
    assert answers.load_answers(path)["a"]["answer"] == "Laser scan"
