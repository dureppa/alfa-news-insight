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
