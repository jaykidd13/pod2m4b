import io
import unittest
from unittest.mock import patch

import official_episode_page_discovery as discovery


class LargeFeedTests(unittest.TestCase):
    def test_feed_over_8_mib_is_read(self):
        feed = (b"<rss><channel><!--" + b"x" * (9 * 1024 * 1024) + b"-->"
                b"<item><title>Ep</title><link>https://p.example/ep</link></item></channel></rss>")
        page = b"<title>Ep</title><p>0:00 Open</p><p>1:00 Next</p>"

        def opener(request, timeout=0):
            return io.BytesIO(feed if request.full_url.endswith("/feed") else page)

        row = {"show": "S", "episode_title": "Ep", "duration_seconds": 600}
        with patch.object(discovery.urllib.request, "urlopen", opener):
            result = discovery.discover(row, "https://p.example/feed")
        self.assertEqual(result["chapter_count"], 2)


if __name__ == "__main__":
    unittest.main()
