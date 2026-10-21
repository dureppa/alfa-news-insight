"""Behavior checks for conservative, non-mutating post-OCR warnings."""

import unittest

from alfa_pdf_ingestion.models import PageText
from alfa_pdf_ingestion.quality import check_quality


class QualityTests(unittest.TestCase):
    def check_page(self, text):
        return check_quality([PageText(page_number=1, text=text)])

    def test_empty_input_returns_a_versioned_empty_report(self):
        report = check_quality([])

        self.assertEqual(report.ruleset_version, "0.1.0")
        self.assertEqual(report.issues, [])

    def test_valid_financial_values_are_not_flagged(self):
        text = (
            "Период 1П2026 / 1H2026: рост 125,4%, доходность -3.5%.\n"
            "Купон 80бп; спред 10–17 б.п.; премия 15 б.п. к ОФЗ.\n"
            "Выручка 123 456 789 012,34 руб., капитал 9,5 млрд RUB.\n"
            "Период 2024 2025 1П2026 1H2026 1П 2026\n"
            "Маржа 17,5% -2,0% N/A\n"
            "Прибыль 12 15 N / A\n"
        )

        self.assertEqual(self.check_page(text).issues, [])

    def test_corrupted_suffix_is_flagged_in_a_financial_sentence(self):
        for token in ("806n", "80бn"):
            with self.subTest(token=token):
                text = f"Премия к ОФЗ оценивается в {token}."
                issues = self.check_page(text).issues

                self.assertEqual(len(issues), 1)
                issue = issues[0]
                self.assertEqual(issue.rule_id, "suspicious_number_suffix")
                self.assertEqual(issue.category, "number")
                self.assertEqual(issue.text, token)
                self.assertEqual(issue.page_number, 1)
                self.assertTrue(issue.message.strip())

    def test_corrupted_basis_point_units_are_flagged_in_financial_context(self):
        for text in (
            "Спред к ОФЗ составляет 10-17 6.п.",
            "Премия к ОФЗ составляет 15 6.n.",
        ):
            with self.subTest(text=text):
                issues = self.check_page(text).issues

                self.assertEqual(len(issues), 1)
                self.assertEqual(issues[0].rule_id, "suspicious_basis_points_unit")
                self.assertEqual(issues[0].category, "unit")

    def test_corrupted_currency_units_are_flagged_next_to_amounts(self):
        for text in (
            "Выручка составила 12 млрд py6.",
            "Расходы составили 8,5 млн ру6.",
            "Итого: 150 py6.",
        ):
            with self.subTest(text=text):
                issues = self.check_page(text).issues

                self.assertEqual(len(issues), 1)
                self.assertEqual(issues[0].rule_id, "suspicious_currency_unit")
                self.assertEqual(issues[0].category, "unit")

    def test_corrupted_period_is_flagged_in_a_comparative_table_header(self):
        for token in ("112026", "102026", "12026"):
            with self.subTest(token=token):
                text = f"Период    2024    2025    {token}\nВыручка 10 12 15"
                issues = self.check_page(text).issues

                self.assertEqual(len(issues), 1)
                self.assertEqual(issues[0].rule_id, "suspicious_period_header")
                self.assertEqual(issues[0].category, "period")
                self.assertEqual(issues[0].text, token)

    def test_corrupted_missing_value_marker_is_flagged_in_numeric_rows(self):
        for token in ("М/А", "M/A"):
            with self.subTest(token=token):
                text = f"Долг/Капитал    -12,5    17.0    {token}"
                issues = self.check_page(text).issues

                self.assertEqual(len(issues), 1)
                self.assertEqual(issues[0].rule_id, "suspicious_missing_value_marker")
                self.assertEqual(issues[0].category, "number")

    def test_ambiguous_codes_are_not_flagged_without_local_context(self):
        text = (
            "Идентификатор документа: 806n.\n"
            "Артикул товара: 112026.\n"
            "Описание обозначения М/А.\n"
            "В 2024 и 2025 идентификатор 112026.\n"
            "Идентификатор py6.\n"
            "Купон и доходность описаны в следующем разделе.\n"
            "Код 80бn.\n"
            "Загрузка 50%, артикул 806n.\n"
            "2024 2025 992026\n"
        )

        self.assertEqual(self.check_page(text).issues, [])

    def test_context_does_not_leak_between_lines_or_pages(self):
        pages = [
            PageText(1, "Премия к ОФЗ\n806n\n2024 2025\n112026"),
            PageText(2, "Спред к ОФЗ"),
            PageText(3, "80бn"),
        ]

        self.assertEqual(check_quality(pages).issues, [])

    def test_offsets_point_to_exact_unicode_text_on_each_page(self):
        pages = [
            PageText(7, "💼 Отчёт\r\nПремия к ОФЗ: 806n.\r\nКонец."),
            PageText(2, "Раздел\nПериод 2024 2025 112026\n"),
        ]
        issues = check_quality(pages).issues

        self.assertEqual(len(issues), 2)
        self.assertEqual([issue.page_number for issue in issues], [7, 2])
        for issue, page, token in zip(issues, pages, ("806n", "112026"), strict=True):
            with self.subTest(page_number=page.page_number):
                self.assertEqual(issue.start, page.text.index(token))
                self.assertEqual(issue.end, issue.start + len(token))
                self.assertEqual(issue.text, token)
                self.assertEqual(page.text[issue.start : issue.end], issue.text)

    def test_warnings_are_deterministic_and_follow_input_page_order(self):
        pages = [
            PageText(9, "Выручка 12 млн py6.\nПремия к ОФЗ: 806n."),
            PageText(1, "Период 2024 2025 112026\nМаржа 10 20 М/А"),
        ]

        def signature(report):
            return [
                (issue.page_number, issue.start, issue.rule_id, issue.end, issue.text)
                for issue in report.issues
            ]

        report = check_quality(pages)
        actual = signature(report)
        page_order = {page.page_number: index for index, page in enumerate(pages)}
        expected = sorted(
            actual,
            key=lambda item: (page_order[item[0]], item[1], item[2]),
        )

        self.assertEqual(len(actual), 4)
        self.assertEqual(actual, expected)
        self.assertEqual(signature(check_quality(pages)), actual)

    def test_source_pages_are_not_changed_when_warnings_are_emitted(self):
        pages = [
            PageText(1, "Премия к ОФЗ: 806n.\r\nВыручка 8 млрд py6."),
            PageText(2, ""),
        ]
        original_pages = list(pages)
        original_texts = [page.text for page in pages]

        report = check_quality(pages)

        self.assertEqual(len(report.issues), 2)
        self.assertEqual(pages, original_pages)
        self.assertEqual([page.text for page in pages], original_texts)
        self.assertIs(pages[0], original_pages[0])


if __name__ == "__main__":
    unittest.main()
