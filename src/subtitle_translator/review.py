"""Durable review queue for glossary mismatches accepted after one repair."""

from __future__ import annotations

import fcntl
import hashlib
import json
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from subtitle_translator.glossary import GlossaryDocument, GlossaryTerm
from subtitle_translator.models import SubtitleSegment, TranslatedItem, TranslationRequest
from subtitle_translator.state import atomic_write_model, utc_now


class TranslationReviewIssue(BaseModel):
    key: str
    created_at: str
    reason: str = "Required glossary terms still missing after one repair"
    media_file: str
    target_language: str
    model: str
    source_fingerprint: str
    validation_fingerprint: str
    segment_id: int
    start: float
    end: float
    source_text: str
    initial_translation: str
    translated_text: str
    missing_terms: list[GlossaryTerm]
    suggested_translation: str = ""
    notes: str = ""
    status: Literal["pending", "resolved"] = "pending"


class TranslationReviewFile(BaseModel):
    version: Literal[1] = 1
    issues: list[TranslationReviewIssue] = Field(default_factory=list)


def fingerprint(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()


class TranslationReviewStore:
    def __init__(self, data_dir: Path, model: str) -> None:
        self.path = data_dir.expanduser().resolve() / "translation-review.json"
        self.model = model
        self._keys: set[str] | None = None

    def _read(self) -> TranslationReviewFile:
        if not self.path.exists():
            return TranslationReviewFile()
        return TranslationReviewFile.model_validate_json(self.path.read_text(encoding="utf-8"))

    def _identity(
        self,
        request: TranslationRequest,
        source: SubtitleSegment,
        translated: TranslatedItem | SubtitleSegment,
        glossary: GlossaryDocument,
    ) -> dict[str, object]:
        return {
            "media_file": request.document.media_file,
            "target_language": request.target_language,
            "model": self.model,
            "source_fingerprint": fingerprint(request.document.model_dump(mode="json")),
            "validation_fingerprint": glossary.validation_fingerprint,
            "segment_id": source.id,
            "translated_text": translated.text,
        }

    def contains(
        self,
        request: TranslationRequest,
        source: SubtitleSegment,
        translated: TranslatedItem | SubtitleSegment,
        glossary: GlossaryDocument,
    ) -> bool:
        if self._keys is None:
            self._keys = {issue.key for issue in self._read().issues}
        return fingerprint(self._identity(request, source, translated, glossary)) in self._keys

    def record(
        self,
        request: TranslationRequest,
        source: SubtitleSegment,
        initial: TranslatedItem,
        translated: TranslatedItem,
        glossary: GlossaryDocument,
        missing_terms: list[GlossaryTerm],
    ) -> None:
        identity = self._identity(request, source, translated, glossary)
        issue = TranslationReviewIssue(
            **identity,
            key=fingerprint(identity),
            created_at=utc_now(),
            start=source.start,
            end=source.end,
            source_text=source.text,
            initial_translation=initial.text,
            missing_terms=missing_terms,
        )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        # A shared queue can be updated by distinct video jobs or API requests.
        # Lock a separate file because the JSON itself is replaced atomically.
        with self.path.with_suffix(".lock").open("a") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            document = self._read()
            self._keys = {item.key for item in document.issues}
            if issue.key not in self._keys:
                document.issues.append(issue)
                atomic_write_model(self.path, document)
                self._keys.add(issue.key)
