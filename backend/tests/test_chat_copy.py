from backend.chat_copy import public_chat_prefix, public_chat_text


def test_every_stream_prefix_keeps_private_identifiers_and_values_out():
    raw = (
        "Известно CL_PRODUCT_RKO_MARK: 1.0, но договор не подтверждён. "
        "analysis_ready = false. Условия нужно уточнить."
    )
    visible = ""
    for size in range(1, len(raw) + 1):
        projected = public_chat_prefix(raw[:size])
        if projected.startswith(visible):
            visible = projected
        assert "CL_PRODUCT" not in visible and "analysis_ready" not in visible
        assert "1.0" not in visible
    final = public_chat_text(raw)
    assert "договор не подтверждён" in final and "Условия нужно уточнить" in final
    assert "false" not in final and "1.0" not in final


def test_short_ordinary_prose_streams_without_waiting_for_a_complete_sentence():
    assert public_chat_prefix("Часть ответа") == "Часть ответа"
