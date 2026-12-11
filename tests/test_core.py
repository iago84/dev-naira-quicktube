import unittest


from mainv2_threads import is_valid_playlist_items, build_video_format_selector


class TestPlaylistItemsValidation(unittest.TestCase):
    def test_accepts_ranges_and_open_end(self):
        self.assertTrue(is_valid_playlist_items("1-5"))
        self.assertTrue(is_valid_playlist_items("7"))
        self.assertTrue(is_valid_playlist_items("10-"))
        self.assertTrue(is_valid_playlist_items("1-5,7,10-"))

    def test_rejects_invalid(self):
        self.assertFalse(is_valid_playlist_items(""))
        self.assertFalse(is_valid_playlist_items("a-b"))
        self.assertFalse(is_valid_playlist_items("1--5"))
        self.assertFalse(is_valid_playlist_items("1-5,"))


class TestVideoFormatSelector(unittest.TestCase):
    def test_mp4_and_webm_map_to_valid_selectors(self):
        self.assertIn("[ext=mp4]", build_video_format_selector("mp4"))
        self.assertIn("[ext=webm]", build_video_format_selector("webm"))

    def test_passthrough_other(self):
        self.assertEqual(build_video_format_selector("best"), "best")
        self.assertEqual(build_video_format_selector("bestvideo+bestaudio"), "bestvideo+bestaudio")


if __name__ == "__main__":
    unittest.main()

