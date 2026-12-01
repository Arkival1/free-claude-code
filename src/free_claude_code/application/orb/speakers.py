"""Tell speakers apart in a recording, on this PC.

Each piece of speech Whisper finds gets a voice fingerprint (3D-Speaker ERes2Net,
Apache-2.0, run by sherpa-onnx on the CPU). Pieces with similar fingerprints are
the same person. Nothing leaves the PC; the 40 MB model downloads once.
"""

import hashlib
import itertools
import threading
import urllib.request
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

MODEL_URL = (
    "https://github.com/k2-fsa/sherpa-onnx/releases/download/"
    "speaker-recongition-models/3dspeaker_speech_eres2net_base_sv_zh-cn_3dspeaker_16k.onnx"
)
MODEL_FILE = "speaker-eres2net-base.onnx"
MODEL_SHA256 = "f1ee61be04000b50392a63442e5dd9feaea7e81dddd494d3647cf1c3d88a1498"
DOWNLOAD_MB = 40
RATE = 16_000
SAME_SPEAKER = 0.6  # cosine similarity: same voice ~0.8-0.95, different voices < 0.5
MIN_PIECE_SECONDS = 0.5
ANCHOR_SECONDS = 1.5
SENTENCE_PAUSE = (
    0.15  # a sentence that ends with a breath may be where the speaker changes
)
MAX_SPEAKERS = 12


class SpeakersError(RuntimeError):
    """The speaker model is missing or could not read the audio."""


def _download(url: str, target: Path) -> None:
    if not url.startswith("https://github.com/k2-fsa/sherpa-onnx/releases/download/"):
        raise SpeakersError(
            "refused: the speaker model only comes from sherpa-onnx's GitHub releases"
        )
    tmp = target.with_suffix(".part")
    digest = hashlib.sha256()
    with urllib.request.urlopen(url, timeout=60) as response, tmp.open("wb") as out:
        while chunk := response.read(1 << 20):
            digest.update(chunk)
            out.write(chunk)
    if digest.hexdigest() != MODEL_SHA256:
        tmp.unlink(missing_ok=True)
        raise SpeakersError(
            "the speaker model download was damaged (checksum mismatch)"
        )
    tmp.replace(target)


def _default_extractor(path: str) -> Any:
    import sherpa_onnx

    return sherpa_onnx.SpeakerEmbeddingExtractor(
        sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=path, num_threads=2)
    )


def _unit(vector: Any) -> Any:
    import numpy as np

    v = np.asarray(vector, dtype=np.float32)
    norm = float(np.linalg.norm(v))
    return v / norm if norm > 0 else v


def cluster(
    vectors: Sequence[Any],
    *,
    weights: Sequence[float] | None = None,
    speakers: int | None = None,
    threshold: float = SAME_SPEAKER,
) -> list[int]:
    """Group voice fingerprints into speakers. Returns one label (0, 1, ...) per vector.

    Greedy pass in time order, then two refinement passes against the centroids,
    then merges: centroids above the threshold (or down to ``speakers`` when the
    owner said how many people talk). Labels are numbered by first appearance.
    """
    import numpy as np

    if not vectors:
        return []
    units = [_unit(v) for v in vectors]
    w = np.asarray(
        weights if weights is not None else [1.0] * len(units), dtype=np.float32
    )
    labels: list[int] = []
    centroids: list[Any] = []
    for v in units:
        if centroids:
            sims = [float(v @ c) for c in centroids]
            best = int(np.argmax(sims))
            if sims[best] >= threshold:
                labels.append(best)
                continue
        labels.append(len(centroids))
        centroids.append(v)

    def rebuild() -> list[Any]:
        out = []
        for k in range(max(labels) + 1):
            members = [i for i, lab in enumerate(labels) if lab == k]
            if members:
                total = sum((units[i] * w[i] for i in members), np.zeros_like(units[0]))
                out.append(_unit(total))
            else:
                out.append(None)
        return out

    for _ in range(2):
        centroids = rebuild()
        live = [(k, c) for k, c in enumerate(centroids) if c is not None]
        labels = [max(live, key=lambda kc: float(v @ kc[1]))[0] for v in units]

    target = max(1, min(int(speakers), MAX_SPEAKERS)) if speakers else None
    while True:
        centroids = rebuild()
        live = [(k, c) for k, c in enumerate(centroids) if c is not None]
        if len(live) <= 1 or (target is not None and len(live) <= target):
            break
        pairs = [
            (float(a[1] @ b[1]), a[0], b[0])
            for i, a in enumerate(live)
            for b in live[i + 1 :]
        ]
        sim, keep, drop = max(pairs)
        if target is None and sim < threshold:
            break
        labels = [keep if lab == drop else lab for lab in labels]

    order: dict[int, int] = {}
    for lab in labels:
        order.setdefault(lab, len(order))
    return [order[lab] for lab in labels]


def split_pieces(
    segments: Sequence[Any], gap: float = 0.7, longest: float = 12.0
) -> list[dict[str, Any]]:
    """Whisper segments (with word timings) to pieces that are likely one speaker each.

    A segment is cut where the words pause for ``gap`` seconds or more, after a
    sentence that ends with a short breath, and long
    segments are cut at their biggest pause, because one person rarely talks for
    long without a breath while two people often share a Whisper segment.
    """
    pieces: list[dict[str, Any]] = []
    for seg in segments:
        words = [w for w in (getattr(seg, "words", None) or []) if str(w.word).strip()]
        if not words:
            text = " ".join(str(seg.text).split())
            if text:
                pieces.append(
                    {"start": float(seg.start), "end": float(seg.end), "text": text}
                )
            continue
        groups: list[list[Any]] = [[words[0]]]
        for prev, word in itertools.pairwise(words):
            pause = float(word.start) - float(prev.end)
            sentence_end = str(prev.word).strip().endswith((".", "?", "!"))
            if pause >= gap or (sentence_end and pause >= SENTENCE_PAUSE):
                groups.append([word])
            else:
                groups[-1].append(word)
        final: list[list[Any]] = []
        for group in groups:
            while (
                float(group[-1].end) - float(group[0].start) > longest
                and len(group) > 2
            ):
                gaps = [
                    float(b.start) - float(a.end) for a, b in itertools.pairwise(group)
                ]
                cut = gaps.index(max(gaps)) + 1
                final.append(group[:cut])
                group = group[cut:]
            final.append(group)
        for group in final:
            text = " ".join("".join(str(w.word) for w in group).split())
            if text:
                pieces.append(
                    {
                        "start": float(group[0].start),
                        "end": float(group[-1].end),
                        "text": text,
                    }
                )
    return pieces


class SpeakerSplitter:
    """Downloads the fingerprint model once and labels pieces of a recording."""

    def __init__(
        self,
        root: Path,
        *,
        downloader: Callable[[str, Path], None] = _download,
        extractor_factory: Callable[[str], Any] = _default_extractor,
    ) -> None:
        self.root = root
        self._downloader = downloader
        self._factory = extractor_factory
        self._extractor: Any = None
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self.error = ""

    @property
    def model_path(self) -> Path:
        return self.root / MODEL_FILE

    def ready(self) -> bool:
        return self.model_path.is_file()

    @property
    def downloading(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def status(self) -> dict[str, Any]:
        return {
            "ready": self.ready(),
            "downloading": self.downloading,
            "error": self.error,
            "download_mb": DOWNLOAD_MB,
        }

    def start_download(self) -> bool:
        with self._lock:
            if self.ready() or self.downloading:
                return False
            self.error = ""
            self._thread = threading.Thread(
                target=self._download, name="orb-speakers-download", daemon=True
            )
            self._thread.start()
            return True

    def wait(self, timeout: float | None = None) -> None:
        thread = self._thread
        if thread is not None:
            thread.join(timeout)

    def _download(self) -> None:
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            self._downloader(MODEL_URL, self.model_path)
            if not self.ready():
                raise SpeakersError("the model file did not arrive")
        except Exception as exc:  # network or disk: try again later
            self.error = f"The speaker model download failed: {exc}. Try again later."

    def _ready_extractor(self) -> Any:
        if not self.ready():
            raise SpeakersError(
                "The speaker model is not downloaded yet. Run fcc-orb --prepare."
            )
        with self._lock:
            if self._extractor is None:
                self._extractor = self._factory(str(self.model_path))
            return self._extractor

    @staticmethod
    def _group(
        vectors: list[Any], weights: list[float], speakers: int | None
    ) -> list[int]:
        """Cluster the longer pieces; short ones ("Interesting.") join the nearest voice.

        A second of speech gives a shaky fingerprint, so only pieces of at least
        ANCHOR_SECONDS may start a new speaker.
        """
        import numpy as np

        anchors = [i for i, w in enumerate(weights) if w >= ANCHOR_SECONDS]
        if len(anchors) < 2:
            return cluster(vectors, weights=weights, speakers=speakers)
        found = cluster(
            [vectors[i] for i in anchors],
            weights=[weights[i] for i in anchors],
            speakers=speakers,
        )
        units = [_unit(v) for v in vectors]
        centroids = []
        for k in range(max(found) + 1):
            members = [anchors[j] for j, lab in enumerate(found) if lab == k]
            centroids.append(
                _unit(
                    sum(
                        (units[i] * weights[i] for i in members),
                        np.zeros_like(units[0]),
                    )
                )
            )
        labels = [0] * len(vectors)
        for j, i in enumerate(anchors):
            labels[i] = found[j]
        for i in range(len(vectors)):
            if i not in anchors:
                labels[i] = int(np.argmax([float(units[i] @ c) for c in centroids]))
        return labels

    def label(
        self, samples: Any, pieces: list[dict[str, Any]], speakers: int | None = None
    ) -> list[int]:
        """One speaker number per piece (0 = first voice heard)."""
        extractor = self._ready_extractor()
        vectors, weights, index = [], [], []
        for i, piece in enumerate(pieces):
            seconds = piece["end"] - piece["start"]
            if seconds < MIN_PIECE_SECONDS:
                continue
            chunk = samples[int(piece["start"] * RATE) : int(piece["end"] * RATE)]
            if len(chunk) < int(MIN_PIECE_SECONDS * RATE):
                continue
            stream = extractor.create_stream()
            stream.accept_waveform(RATE, chunk)
            stream.input_finished()
            vectors.append(extractor.compute(stream))
            weights.append(min(seconds, 15.0))
            index.append(i)
        if not vectors:
            return [0] * len(pieces)
        found = self._group(vectors, weights, speakers)
        labels: list[int | None] = [None] * len(pieces)
        for i, lab in zip(index, found, strict=True):
            labels[i] = lab
        # very short pieces ("Yes.", "Right.") take the nearest labelled neighbour
        for i in range(len(labels)):
            if labels[i] is None:
                before = next(
                    (labels[j] for j in range(i - 1, -1, -1) if labels[j] is not None),
                    None,
                )
                after = next(
                    (
                        labels[j]
                        for j in range(i + 1, len(labels))
                        if labels[j] is not None
                    ),
                    None,
                )
                labels[i] = (
                    before
                    if before is not None
                    else (after if after is not None else 0)
                )
        return [int(lab or 0) for lab in labels]


def speaker_lines(
    pieces: list[dict[str, Any]], labels: list[int], clock: Callable[[float], str]
) -> tuple[list[str], dict[str, dict[str, Any]]]:
    """Labelled transcript lines (one per turn) and a who-spoke summary."""
    lines: list[str] = []
    stats: dict[str, dict[str, Any]] = {}
    current: int | None = None
    for piece, lab in zip(pieces, labels, strict=True):
        name = f"Speaker {lab + 1}"
        s = stats.setdefault(name, {"seconds": 0.0, "turns": 0})
        s["seconds"] += max(0.0, piece["end"] - piece["start"])
        if lab != current:
            s["turns"] += 1
            lines.append(f"[{clock(piece['start'])}] {name}: {piece['text']}")
            current = lab
        else:
            lines[-1] += " " + piece["text"]
    total = sum(s["seconds"] for s in stats.values()) or 1.0
    for s in stats.values():
        s["seconds"] = round(s["seconds"], 1)
        s["share"] = round(100.0 * s["seconds"] / total)
    return lines, stats
