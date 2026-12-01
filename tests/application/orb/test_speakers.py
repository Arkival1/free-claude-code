"""Speaker labels: fingerprints grouped into voices, lines say who is talking."""

from types import SimpleNamespace
from typing import Any, ClassVar

import numpy as np
import pytest

from free_claude_code.application.orb.ears import LocalEars
from free_claude_code.application.orb.speakers import (
    MODEL_FILE,
    SpeakerSplitter,
    cluster,
    speaker_lines,
    split_pieces,
)


def whisper_download(size: str, out: str) -> str:
    open(f"{out}/model.bin", "wb").close()
    return out


def voice(seed, n=8, noise=0.05):
    """A fake voice fingerprint: one direction per person, a little noise per piece."""
    base = np.random.default_rng(seed).normal(size=64)
    rng = np.random.default_rng(seed * 100 + n)
    return base + rng.normal(scale=noise * np.linalg.norm(base), size=64)


def test_cluster_finds_people_and_numbers_them_by_first_voice():
    a, b, c = (np.random.default_rng(s).normal(size=64) for s in (1, 2, 3))
    vectors = [a, b, a * 1.1, b * 0.9, c, b]
    assert cluster(vectors) == [0, 1, 0, 1, 2, 1]
    assert cluster([]) == []


def test_cluster_can_be_told_how_many_people_talk():
    a, b, c = (np.random.default_rng(s).normal(size=64) for s in (1, 2, 3))
    labels = cluster([a, b, c, a, b], speakers=2)
    assert len(set(labels)) == 2 and labels[0] == labels[3] and labels[1] == labels[4]


def test_split_pieces_cuts_at_pauses_and_sentence_ends():
    W = lambda word, start, end: SimpleNamespace(word=word, start=start, end=end)  # noqa: E731
    seg = SimpleNamespace(
        start=0,
        end=9,
        text="x",
        words=[
            W(" Where", 0.0, 0.3),
            W(" now?", 0.3, 0.8),  # question, short breath
            W(" Here.", 1.0, 1.4),
            W(" And", 1.45, 1.6),
            W(" then", 1.6, 1.9),
            W(" later", 3.0, 3.4),  # a long pause
        ],
    )
    plain = SimpleNamespace(start=10.0, end=11.0, text="  no   words ", words=None)
    pieces = split_pieces([seg, plain])
    assert [p["text"] for p in pieces] == [
        "Where now?",
        "Here. And then",
        "later",
        "no words",
    ]
    assert pieces[0]["start"] == 0.0 and pieces[1]["end"] == 1.9


def test_speaker_lines_merge_turns_and_count_talk_time():
    pieces = [
        {"start": 0, "end": 4, "text": "Hi."},
        {"start": 4, "end": 6, "text": "Still me."},
        {"start": 6, "end": 8, "text": "Hello."},
    ]
    lines, stats = speaker_lines(pieces, [0, 0, 1], lambda s: f"{int(s):02d}")
    assert lines == ["[00] Speaker 1: Hi. Still me.", "[06] Speaker 2: Hello."]
    assert stats["Speaker 1"] == {"seconds": 6.0, "turns": 1, "share": 75}


class FakeExtractor:
    """Fingerprint = the piece's first sample value picks the voice."""

    chunk: Any = None

    def create_stream(self):
        return SimpleNamespace(
            accept_waveform=lambda rate, chunk: setattr(self, "chunk", chunk),
            input_finished=lambda: None,
        )

    def compute(self, stream):
        return voice(round(float(self.chunk[0])))


def ready_splitter(tmp_path):
    def download(url, target):
        target.write_bytes(b"model")

    splitter = SpeakerSplitter(
        tmp_path / "spk",
        downloader=download,
        extractor_factory=lambda p: FakeExtractor(),
    )
    assert splitter.start_download()
    splitter.wait(5)
    assert splitter.ready() and (tmp_path / "spk" / MODEL_FILE).is_file()
    return splitter


def test_short_pieces_join_the_nearest_voice_instead_of_making_new_people(tmp_path):
    splitter = ready_splitter(tmp_path)
    samples = np.zeros(16000 * 20, dtype=np.float32)
    plan = [
        (0, 3, 1),
        (3, 6, 2),
        (6, 6.6, 3),
        (6.6, 9, 1),
        (9, 12, 2),
    ]  # 0.6 s of a "new" voice
    for start, end, who in plan:
        samples[int(start * 16000) : int(end * 16000)] = who
    pieces = [{"start": s, "end": e, "text": "x"} for s, e, _ in plan]
    labels = splitter.label(samples, pieces)
    assert labels[0] == labels[3] and labels[1] == labels[4] and labels[0] != labels[1]
    assert len(set(labels)) == 2


def test_transcribe_file_labels_speakers_when_the_model_is_there(tmp_path):
    W = lambda word, start, end: SimpleNamespace(word=word, start=start, end=end)  # noqa: E731

    class Whisper:
        asked: ClassVar[list[bool]] = []

        def transcribe(self, samples, **kw):
            self.asked.append(kw["word_timestamps"])
            return iter(
                [
                    SimpleNamespace(
                        start=0.0,
                        end=4.0,
                        text="Hello there. Hi.",
                        words=[
                            W(" Hello", 0.0, 0.8),
                            W(" there.", 0.8, 2.0),
                            W(" Hi", 2.3, 2.6),
                            W(" again.", 2.6, 4.0),
                        ],
                    ),
                    SimpleNamespace(
                        start=4.0,
                        end=6.0,
                        text="Welcome.",
                        words=[W(" Welcome.", 4.2, 6.0)],
                    ),
                ]
            ), None

    samples = np.zeros(16000 * 6, dtype=np.float32)
    samples[: int(2.0 * 16000)] = 1  # voice 1 says "Hello there."
    samples[int(2.0 * 16000) : int(4.2 * 16000)] = 2
    samples[int(4.2 * 16000) :] = 1  # voice 1 again
    ears = LocalEars(
        tmp_path / "ears",
        downloader=whisper_download,
        model_factory=lambda p: Whisper(),
        decoder=lambda a: samples,
        speakers=ready_splitter(tmp_path),
    )
    ears.start_download()
    ears.wait(5)
    seen = []
    out = ears.transcribe_file(b"audio", seen.append)
    assert out["speaker_labels"] is True
    assert out["lines"] == [
        "[00:00:00] Speaker 1: Hello there.",
        "[00:00:02] Speaker 2: Hi again.",
        "[00:00:04] Speaker 1: Welcome.",
    ]
    assert out["speakers"]["Speaker 1"]["turns"] == 2 and seen[-1] == 99.0
    plain = ears.transcribe_file(b"audio", label_speakers=False)
    assert Whisper.asked == [True, False]
    assert (
        plain["speaker_labels"] is False
        and plain["lines"][0] == "[00:00:00] Hello there. Hi."
    )


def test_without_the_speaker_model_lines_still_come_back(tmp_path):
    class Whisper:
        def transcribe(self, samples, **kw):
            assert kw["word_timestamps"] is False
            return iter([SimpleNamespace(start=0.0, end=1.0, text="Hi.")]), None

    splitter = SpeakerSplitter(tmp_path / "spk", downloader=lambda u, t: None)
    ears = LocalEars(
        tmp_path / "ears",
        downloader=whisper_download,
        model_factory=lambda p: Whisper(),
        decoder=lambda a: np.zeros(16000, dtype=np.float32),
        speakers=splitter,
    )
    ears.start_download()
    ears.wait(5)
    out = ears.transcribe_file(b"audio")
    assert (
        out["lines"] == ["[00:00:00] Hi."]
        and "fcc-orb --prepare" in out["speaker_note"]
    )


def test_damaged_download_is_refused(tmp_path, monkeypatch):
    import io

    from free_claude_code.application.orb import speakers as mod

    monkeypatch.setattr(
        mod.urllib.request, "urlopen", lambda url, timeout: io.BytesIO(b"not the model")
    )
    with pytest.raises(mod.SpeakersError, match="checksum"):
        mod._download(mod.MODEL_URL, tmp_path / MODEL_FILE)
    assert (
        not (tmp_path / MODEL_FILE).exists()
        and not (tmp_path / "speaker-eres2net-base.part").exists()
    )
