"""The ood adapter: task names, sources, stimulus paths, transcripts."""

from pathlib import Path

import pytest
from cndash.bundle.paths import run_ids
from cndash.sources.cneuromod import h5_run_key
from cndash.sources.selection import discover_runs, parse_selection, segments_of, select_runs

from analysis import dataset

REAL_ROOT = Path(__file__).parents[1] / "source_data" / "cneuromod.all" / "ood"
SOURCES = ["chaplin", "mononoke", "passepartout", "planetearth", "pulpfiction", "wot"]


def test_parse_task():
    assert dataset.parse_task("wot2") == ("wot", "Part 2")
    assert dataset.parse_task("passepartout1") == ("passepartout", "Part 1")
    for other in ("wot3", "wot01", "passepartoutS02E07", "chaplin", "bourne01"):
        assert dataset.parse_task(other) is None
    assert dataset.group_label("planetearth") == "Planet Earth (Mountains)"


def test_stimulus_path_is_the_cut_segment_not_the_source():
    assert dataset.stimulus_path(Path("o"), "mononoke1") == Path(
        "o/bids/stimuli/mononoke/task-mononoke1_video.mkv")


def _sidecar(root, subject, session, task):
    func = root / "bids" / subject / session / "func"
    func.mkdir(parents=True, exist_ok=True)
    (func / f"{subject}_{session}_{task}_bold.json").touch()


def test_runs_have_no_run_entity(tmp_path):
    _sidecar(tmp_path, "sub-01", "ses-001", "task-chaplin1")
    _sidecar(tmp_path, "sub-01", "ses-002", "task-wot2")
    _sidecar(tmp_path, "sub-05", "ses-002", "task-passepartout1")
    runs = discover_runs(tmp_path, dataset, SOURCES)
    ids = {(r.subject, r.session): ids for r, ids in run_ids(runs).items()}
    assert ids == {("sub-01", "ses-001"): "chaplin1", ("sub-01", "ses-002"): "wot2",
                   ("sub-05", "ses-002"): "passepartout1"}
    wot = next(r for r in runs if r.group == "wot")
    assert h5_run_key(wot) == "ses-002/ses-002_task-wot2_timeseries"
    picked = select_runs(runs, parse_selection(dataset, group="passepartout"))
    assert segments_of(picked) == ["passepartout1"]


def test_discover_real_ood_bids():
    if not (REAL_ROOT / "bids").exists():
        pytest.skip("cneuromod.all checkout not available")
    runs = discover_runs(REAL_ROOT, dataset, SOURCES)
    assert len(runs) == 4 * 12
    assert {r.group for r in runs} == set(SOURCES)
    assert all(r.bids_run is None for r in runs)


def _word(text, start, end):
    return {"word": text, "start": start, "end": end, "confidence": 1.0}


def test_sentence_groups_split_on_punctuation_silence_and_length():
    words = [_word("Hello", 0.0, 0.3), _word("there.", 0.3, 0.6),     # punctuation
             _word("Who", 1.0, 1.2), _word("is", 1.2, 1.3),            # then a 2 s silence
             _word("it", 3.3, 3.5)]
    words += [_word(f"w{k}", 4.0 + k * 0.2, 4.1 + k * 0.2) for k in range(14)]  # no punctuation
    groups = dataset.sentence_groups(words)
    texts = [[w["word"] for w in g] for g in groups]
    assert texts[:2] == [["Hello", "there."], ["Who", "is"]]
    assert texts[2:] == [["it"] + [f"w{k}" for k in range(7)], [f"w{k}" for k in range(7, 14)]]


def test_speech_events_shape():
    events = dataset.speech_events([_word("Copy", 1.0, 1.25), _word("that.", 1.25, 1.5),
                                    _word(" ", 1.5, 1.6)])
    assert events == [{"onset_s": 1.0, "duration_s": 0.5, "label": "Copy that.",
                       "words": [{"onset_s": 1.0, "duration_s": 0.25, "text": "Copy"},
                                 {"onset_s": 1.25, "duration_s": 0.25, "text": "that."}]}]


def test_event_tracks_reads_the_transcript(tmp_path):
    folder = tmp_path / "annotations" / "transcripts" / "passepartout"
    folder.mkdir(parents=True)
    (folder / "task-passepartout1_model-AA_transcript.json").write_text(
        '{"transcript": "Bonjour.", "words": [{"word": "Bonjour.", "start": 2.0, "end": 2.5, '
        '"confidence": 0.9}]}')
    roots = {dataset.ANNOTATIONS: tmp_path}
    tracks = dataset.event_tracks(roots, "passepartout1", ("speech",))
    assert tracks["speech"]["kind"] == "interval"
    assert tracks["speech"]["events"][0]["label"] == "Bonjour."
    assert dataset.annotations_status(roots, "passepartout1") == "yes"


def test_chaplin_has_no_speech_track(tmp_path):
    (tmp_path / "annotations" / "transcripts").mkdir(parents=True)
    roots = {dataset.ANNOTATIONS: tmp_path}
    assert dataset.event_tracks(roots, "chaplin1", ("speech",)) == {}
    assert dataset.annotations_status(roots, "chaplin1") == "no"
