from backend.partial_json import completed_top_level_strings


def test_a_closed_string_is_visible_while_the_next_one_is_still_open() -> None:
    partial = '{"mechanism":"Влияние на ставку","text":"Важ'

    assert completed_top_level_strings(partial) == {"mechanism": "Влияние на ставку"}


def test_fields_keep_the_order_in_which_they_closed() -> None:
    swapped = '{"text":"Сначала важность","mechanism":"Потом влияние"}'

    assert list(completed_top_level_strings(swapped)) == ["text", "mechanism"]


def test_escapes_and_a_markdown_fence_do_not_close_a_string_early() -> None:
    fenced = '```json\n{"mechanism":"Цитата: \\"ставка\\"","conditions":["ещё"]}\n```'

    assert completed_top_level_strings(fenced)["mechanism"] == 'Цитата: "ставка"'


def test_a_trailing_escape_keeps_the_field_hidden() -> None:
    assert completed_top_level_strings('{"mechanism":"абв\\') == {}


def test_streaming_answer_is_a_monotonic_decoded_prefix_even_for_split_escapes() -> None:
    import json

    from backend.partial_json import streaming_top_level_string

    answer = 'Строка "с кавычками"\nЮникод 😀 и обратный слеш \\.'
    for ensure_ascii in (True, False):
        payload = json.dumps({"answer": answer, "citations": []}, ensure_ascii=ensure_ascii)
        previous = ""
        for size in range(len(payload) + 1):
            text = streaming_top_level_string(payload[:size], "answer")
            if text is not None:
                assert answer.startswith(text)
                assert text.startswith(previous)
                previous = text
        assert previous == answer


def test_streaming_answer_does_not_leak_other_fields_or_partial_unicode() -> None:
    from backend.partial_json import streaming_top_level_string

    assert (
        streaming_top_level_string('{"secret":"не показывать","answer":"Ответ', "answer") == "Ответ"
    )
    assert streaming_top_level_string('{"answer":"A\\uD83D', "answer") == "A"
    assert streaming_top_level_string('{"answer":"A\\uD83D\\uDE00', "answer") == "A😀"
    assert streaming_top_level_string('{"answer":"A\\q', "answer") is None
    assert streaming_top_level_string('{"citations":[{"quote":"чужой текст"}', "answer") is None
