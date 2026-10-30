# -*- coding: utf-8 -*-
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from tools.build_seed_dictionary import read_source
from tools.fetch_danbooru_tags import fetch_tags, write_download


class FakeResponse:
    def __init__(self, payload):
        self.payload = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def read(self):
        return self.payload


class TestDanbooruTagFetcher(unittest.TestCase):
    @patch("tools.fetch_danbooru_tags.time.sleep")
    @patch("tools.fetch_danbooru_tags.urllib.request.urlopen")
    def test_fetch_respects_page_size_limit_and_category(self, urlopen, sleep):
        urlopen.side_effect = [
            FakeResponse(
                [
                    {"id": 1, "name": "first_tag", "category": 0, "post_count": 100},
                    {"id": 2, "name": "second_tag", "category": 0, "post_count": 90},
                ]
            ),
            FakeResponse(
                [
                    {"id": 3, "name": "third_tag", "category": 0, "post_count": 80},
                    {"id": 4, "name": "extra_tag", "category": 0, "post_count": 70},
                ]
            ),
        ]

        tags = fetch_tags(max_tags=3, page_size=2, category=0, delay=0)

        self.assertEqual([tag["name"] for tag in tags], ["first_tag", "second_tag", "third_tag"])
        self.assertEqual(urlopen.call_count, 2)
        requests = [call.args[0] for call in urlopen.call_args_list]
        queries = [parse_qs(urlsplit(request.full_url).query) for request in requests]
        self.assertEqual([query["page"][0] for query in queries], ["1", "2"])
        self.assertEqual([query["limit"][0] for query in queries], ["2", "1"])
        self.assertEqual(queries[0]["search[category]"], ["0"])
        sleep.assert_not_called()

    @patch("tools.fetch_danbooru_tags.urllib.request.urlopen")
    def test_fetch_stops_when_api_returns_short_page(self, urlopen):
        urlopen.return_value = FakeResponse(
            [{"name": "one_tag", "category": 0, "post_count": 1}]
        )

        tags = fetch_tags(max_tags=10, page_size=2, delay=0)

        self.assertEqual(len(tags), 1)
        urlopen.assert_called_once()

    def test_download_json_can_be_used_as_builder_input(self):
        tags = [{"name": "sample_tag", "category": 0, "post_count": 5}]
        with tempfile.TemporaryDirectory() as temp_dir:
            output_path = Path(temp_dir) / "danbooru_tags.json"
            write_download(output_path, tags, 0)

            payload = json.loads(output_path.read_text(encoding="utf-8"))
            self.assertEqual(payload["source"], "danbooru")
            self.assertEqual(read_source(output_path), tags)


if __name__ == "__main__":
    unittest.main()