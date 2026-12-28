import unittest

from monitor import is_restock_alert


class TestRestockMatcher(unittest.TestCase):
    def test_true_restock_posts(self) -> None:
        positives = [
            ("Playstation gift cards available in Amazon, get it before it's gone!", ""),
            ("Ps gift card available at amazon", ""),
            ("PSN Giftcards finally back in stock on Amazon India", ""),
            ("PlayStation Store gift vouchers back in stock on amazon.in!", ""),
            ("Rs 1000 & 2000 PS5 wallet top-up live on Amazon right now", ""),
            ("PSN gift card restocked on Amazon", "Grab them fast before out of stock"),
        ]
        for title, body in positives:
            with self.subTest(title=title):
                self.assertTrue(is_restock_alert(title, body))

    def test_false_positive_posts_rejected(self) -> None:
        negatives = [
            ("why are ps giftcards out of stock for so long? (Amazon, flipkart and jio)", ""),
            ("Why is there no ps giftcards currently on amazon", ""),
            ("Where to buy playstation gift cards from?", "Not available on Amazon"),
            ("Are there any websites where I can use amazon pay balance to buy PSN gift card?", ""),
            ("[Warning] Don't buy PS Gift Card from this Amazon seller", ""),
            ("Bought gift card from Amazon last night still didn't receive", ""),
            ("PS giftcards currently unavailable on Amazon US", ""),
            ("Are PS5 gift cards available on Amazon right now?", ""),
            ("PS5 Slim Disc Edition back in stock on Amazon India!", ""),
            ("Steam gift cards available on Amazon India", ""),
        ]
        for title, body in negatives:
            with self.subTest(title=title):
                self.assertFalse(is_restock_alert(title, body))


if __name__ == "__main__":
    unittest.main()
