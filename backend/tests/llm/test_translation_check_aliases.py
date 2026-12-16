from covlens.llm.glossary import GlossaryEntry
from covlens.llm.translation_check import check_translation


def test_alias_is_not_accepted_as_glossary_rendering() -> None:
    # D-36: aliases widen search only; the fixed rendering `ko` is still required.
    cod = GlossaryEntry(
        term="COD",
        ko="상업운전개시일",
        lang="en",
        source="MOCK",
        status="confirmed",
        aliases=["준공"],
    )
    bad = check_translation("The COD is the start.", "준공이 시작이다.", [cod])
    assert [i.kind for i in bad] == ["glossary_violation"]
    good = check_translation("The COD is the start.", "상업운전개시일(COD)이 시작이다.", [cod])
    assert good == []
