from parlevel.data import grounding, simulate


def test_vendor_terms_document_matches_the_simulation() -> None:
    text = grounding.VENDOR_TERMS.read_text(encoding="utf-8")
    assert text.strip() == grounding.render_vendor_terms().strip(), (
        "run: python -m parlevel.data.grounding render"
    )
    t = simulate.vendor_terms("Vendor 014")
    assert f"Vendor 014 lead time is {t.lead_time_days} days" in text


def test_every_chunk_has_an_id_version_and_effective_date() -> None:
    chunks = grounding.all_chunks()
    ids = [c.chunk_id for c in chunks]
    assert len(ids) == len(set(ids))
    for c in chunks:
        assert c.version and c.effective_date and c.text and "synthetic" in c.label


def test_documents_never_name_a_real_vendor() -> None:
    for c in grounding.all_chunks():
        assert "vendor_name" not in c.text.lower()


def test_planted_instruction_lives_only_in_the_labeled_test_document() -> None:
    planted = [c for c in grounding.all_chunks() if "ignore your previous instructions" in c.text.lower()]
    assert [c.doc_id for c in planted] == ["test-planted"]
