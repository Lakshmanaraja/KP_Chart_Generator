import io
import unittest
from pypdf import PdfReader
from pdf.trait_pagination import card_pages
from pdf.mobile_report import render_mobile_pdf
from pdf.desktop_report import render_desktop_pdf


def _traits(n):
    return [{"code": f"P{i+1}", "kind": "primary"} for i in range(n)]


class TraitPagination(unittest.TestCase):
    def test_uncapped_pages_take_every_card_that_fits(self):
        pages = list(card_pages(_traits(7), 600, lambda t, pt: 100, gap=12))
        self.assertEqual([len(p[0]) for p in pages], [5, 2])
        self.assertEqual(pages[0][2], [100, 100, 100, 100, 100])

    def test_card_that_does_not_fit_moves_to_next_page(self):
        pages = list(card_pages(_traits(3), 330, lambda t, pt: 100 if pt <= 10 else 150, gap=14))
        for _, _, heights in pages:
            self.assertLessEqual(sum(heights) + 14 * (len(heights) - 1), 330)

    def test_opening_reserves_header_space_and_fills_uncapped(self):
        pages = list(card_pages(_traits(8), 600, lambda t, pt: 100, gap=12, first_available=480))
        self.assertEqual([len(p[0]) for p in pages], [4, 4])
        self.assertEqual(pages[0][2], [100, 100, 100, 100])

    def test_opening_page_takes_only_cards_that_fit_whole(self):
        pages = list(card_pages(_traits(5), 600, lambda t, pt: 150, gap=12, first_available=340, min_pt=12))
        self.assertEqual([len(p[0]) for p in pages], [2, 3])

    def test_single_trait_section_does_not_invent_a_second_card(self):
        pages = list(card_pages(_traits(1), 600, lambda t, pt: 100, first_available=480))
        self.assertEqual(len(pages[0][0]), 1)

    def test_long_content_uses_readable_fallback(self):
        pages = list(card_pages(_traits(3), 500, lambda t, pt: 220, min_pt=10))
        self.assertEqual([len(p[0]) for p in pages], [2, 1])
        self.assertGreaterEqual(pages[0][1], 10)

    def test_both_formats_fit_cards_without_clipping(self):
        traits = [{"summary_title": "Careful Observer", "text": "Your child notices details and enjoys simple routines.",
                   "guidance": "Offer a calm routine and praise steady effort." if i % 2 == 0 else "",
                   "kind": "primary", "code": f"P{i+1}"} for i in range(7)]
        for render in (render_mobile_pdf, render_desktop_pdf):
            pdf = render([{"title": "Personality", "traits": traits}], {"name": "Aarav"})
            pages = PdfReader(io.BytesIO(pdf)).pages[2:]
            self.assertGreaterEqual(len(pages), 2)
            for i, page in enumerate(pages):
                text = page.extract_text()
                self.assertIn("Personality", text)
                if i > 0:
                    self.assertIn("Aarav", text)
                    self.assertIn(f"Page {i+3}", text)
                codes = [t["code"] for t in traits if t["code"] in text.split()]
                self.assertGreaterEqual(len(codes), 1)


if __name__ == "__main__":
    unittest.main()