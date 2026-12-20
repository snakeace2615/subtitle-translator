from concurrent.futures import ThreadPoolExecutor

from subtitle_translator.glossary import GlossaryDocument, GlossaryTerm
from subtitle_translator.models import (
    SubtitleDocument,
    SubtitleSegment,
    TranslatedItem,
    TranslationRequest,
)
from subtitle_translator.review import TranslationReviewFile, TranslationReviewStore


def test_concurrent_records_are_preserved_and_deduplicated(tmp_path):
    glossary = GlossaryDocument(terms=[GlossaryTerm(source="Drilling", target="钻孔")])

    def record(index):
        source = SubtitleSegment(id=0, start=0, end=1, text="Drilling a hole")
        request = TranslationRequest(
            document=SubtitleDocument(
                media_file=f"video-{index}.mp4", source_language="en", segments=[source]
            ),
            glossary=glossary,
        )
        translated = TranslatedItem(id=0, text="钻一个洞")
        store = TranslationReviewStore(tmp_path, "model")
        store.record(request, source, translated, translated, glossary, glossary.terms)

    with ThreadPoolExecutor(max_workers=4) as executor:
        list(executor.map(record, [0, 1, 2, 3, 0, 1, 2, 3]))
    document = TranslationReviewFile.model_validate_json(
        (tmp_path / "translation-review.json").read_text()
    )
    assert len(document.issues) == 4
    assert {issue.media_file for issue in document.issues} == {f"video-{i}.mp4" for i in range(4)}
