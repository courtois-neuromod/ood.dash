"""The ood adapter of cndash (contract: `cndash/dataset.py` in cneuromod.dash.code).

A segment is a BIDS task `<source><N>`, a ~10 min part (1 or 2) of one of six films and TV
programs; its group is the source. Every segment was shown once: no run entity, no repeats.

One annotation track, `speech`, from the public `ood.annotations` repository (the
`ood_annotations` entry of invoke.yaml): word-level transcripts
(`annotations/transcripts/<source>/task-<segment>_model-AA_transcript.json`, `words: [{word,
start, end, confidence}]`, seconds from the segment start; French for `passepartout`). They have
no sentences, so the words are grouped into short subtitle lines (`sentence_groups`). `chaplin`
is a silent film with no transcript: its `events.json` has no track. No scene, shot or model
gaze track, and no physiology (ood has no physprep).
"""

import json
import re
import subprocess
from pathlib import Path

TASK = re.compile(r"^(?P<source>chaplin|mononoke|passepartout|planetearth|pulpfiction|wot)"
                  r"(?P<part>[12])$")
SOURCES = {
    "chaplin": "The Pawn Shop (Charlie Chaplin, 1916)",
    "mononoke": "Princess Mononoke",
    "passepartout": "Passe-Partout",
    "planetearth": "Planet Earth (Mountains)",
    "pulpfiction": "Pulp Fiction",
    "wot": "World of Tomorrow",
}
GROUP_LABEL = "Source"
STIMULUS_MB = 140  # one ~10 min segment (107-151 MB)


def parse_task(task):
    """`wot2` -> (`wot`, "Part 2"); None for any other task."""
    match = TASK.match(task)
    if match is None:
        return None
    return match["source"], f"Part {int(match['part'])}"


def group_label(group: str) -> str:
    return SOURCES[group]


def stimulus_path(root, segment) -> Path:
    """`bids/stimuli/<source>/task-<segment>_video.mkv` (not the uncut source next to it)."""
    return (Path(root) / "bids" / "stimuli" / parse_task(segment)[0]
            / f"task-{segment}_video.mkv")


ANNOTATIONS = "ood_annotations"  # the `datasets:` entry of invoke.yaml
TRACKS = {"speech": ("Speech", "interval")}  # bundle track id -> (label, kind)
SENTENCE_END = (".", "?", "!")
MAX_GAP_S = 1.5    # a longer silence between two words closes the line
MAX_WORDS = 12     # a longer sentence is cut into even lines, so a subtitle stays short


def transcript_path(roots, segment) -> Path | None:
    """The word-level transcript of the segment, or None when there is none (`chaplin`)."""
    parsed = parse_task(segment)
    if parsed is None:
        return None
    path = (Path(roots[ANNOTATIONS]) / "annotations" / "transcripts" / parsed[0]
            / f"task-{segment}_model-AA_transcript.json")
    return path if path.is_file() else None


def sentence_groups(words, max_gap_s=MAX_GAP_S, max_words=MAX_WORDS) -> list:
    """Split a word list into subtitle lines.

    A sentence ends after terminal punctuation or before a silence over `max_gap_s`; a sentence
    longer than `max_words` is cut into the fewest lines of at most `max_words`, of even length
    (13 words: 7 + 6, not 12 + 1).
    """
    sentences, current = [], []
    for word in words:
        if current and float(word["start"]) - float(current[-1]["end"]) > max_gap_s:
            sentences.append(current)
            current = []
        current.append(word)
        if word["word"].strip().endswith(SENTENCE_END):
            sentences.append(current)
            current = []
    if current:
        sentences.append(current)
    lines = []
    for sentence in sentences:
        n_lines = -(-len(sentence) // max_words)
        bounds = [round(k * len(sentence) / n_lines) for k in range(n_lines + 1)]
        lines += [sentence[lo:hi] for lo, hi in zip(bounds, bounds[1:])]
    return lines


def speech_events(words) -> list:
    """One interval per line, with its words' timings (`words`, format `0.6.0`)."""
    events = []
    for group in sentence_groups([w for w in words if w["word"].strip()]):
        start, end = float(group[0]["start"]), float(group[-1]["end"])
        events.append({
            "onset_s": start, "duration_s": end - start,
            "label": " ".join(w["word"].strip() for w in group),
            "words": [{"onset_s": float(w["start"]),
                       "duration_s": float(w["end"]) - float(w["start"]),
                       "text": w["word"].strip()} for w in group]})
    return events


def event_tracks(roots, segment, tracks) -> dict:
    """`{track: {label, kind, events}}` for the requested tracks whose file exists."""
    found = {}
    if "speech" in tracks:
        path = transcript_path(roots, segment)
        if path is not None:
            label, kind = TRACKS["speech"]
            words = json.loads(path.read_text())["words"]
            found["speech"] = {"label": label, "kind": kind, "events": speech_events(words)}
    return found


def annotations_status(roots, segment) -> str:
    """`yes` when the segment has a transcript, else `no`."""
    return "yes" if transcript_path(roots, segment) else "no"


def extra_fetch(c, source=None):
    """Clone the public ood.annotations repository and check out its pinned `ref`."""
    from airoh.datalad import install_dataset

    install_dataset(c, ANNOTATIONS, source=source)
    entry = c.config.get("datasets", {})[ANNOTATIONS]
    root = Path(entry["output_dir"])
    ref = entry.get("ref")
    if ref and not root.is_symlink():
        subprocess.run(["git", "-C", str(root), "fetch", "-q", "origin"], check=True)
        subprocess.run(["git", "-C", str(root), "checkout", "-q", ref], check=True)
    found = (root / "annotations" / "transcripts").is_dir()
    print(f"   transcripts: {'found' if found else 'MISSING'} (at {ref or 'HEAD'})")


def extra_clean_source(c):
    """Remove the ood.annotations clone (or symlink) under source_data/."""
    from cndash.sources.presence import remove_link_or_tree

    path = Path(c.config.get("datasets", {})[ANNOTATIONS]["output_dir"])
    print(f"{path}: {remove_link_or_tree(path, is_clone=True)}")
