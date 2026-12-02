"""B2 endpoint handling (needs boto3; network calls are mocked)."""
import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import storage  # noqa: E402

try:
    import boto3  # noqa: F401
    from botocore.exceptions import ClientError
except ImportError:  # pragma: no cover
    boto3 = None

AUTH_V3 = {
    "accountId": "abc",
    "apiInfo": {"storageApi": {"s3ApiUrl": "https://s3.us-west-004.backblazeb2.com",
                               "allowed": {"buckets": [{"id": "1", "name": "my-bucket"}]}}},
}


class FakeResponse(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def fake_urlopen(req, timeout=0):
    assert req.full_url == storage.B2_AUTH_URL
    assert req.headers["Authorization"].startswith("Basic ")
    return FakeResponse(json.dumps(AUTH_V3).encode())


class EndpointTest(unittest.TestCase):
    def test_normalize(self):
        n = storage.normalize_endpoint
        self.assertEqual(n("s3.us-west-004.backblazeb2.com"), "https://s3.us-west-004.backblazeb2.com")
        self.assertEqual(n(" https://S3.us-west-004.backblazeb2.com/bucket/x "), "https://s3.us-west-004.backblazeb2.com")
        self.assertEqual(n(""), "")

    def test_discover(self):
        with mock.patch("urllib.request.urlopen", fake_urlopen):
            info = storage.discover_b2_endpoint("k", "s")
        self.assertEqual(info, {"endpoint": "https://s3.us-west-004.backblazeb2.com", "buckets": ["my-bucket"]})

    def test_discover_bad_key(self):
        import urllib.error

        def denied(req, timeout=0):
            raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, None)

        with mock.patch("urllib.request.urlopen", denied):
            with self.assertRaises(storage.B2ConfigError):
                storage.discover_b2_endpoint("k", "bad")


@unittest.skipIf(boto3 is None, "boto3 not installed")
class B2StorageTest(unittest.TestCase):
    def test_empty_or_non_s3_endpoint_is_discovered(self):
        for given in ("", "f004.backblazeb2.com", "https://api.backblazeb2.com"):
            with mock.patch("urllib.request.urlopen", fake_urlopen):
                st = storage.B2Storage("k", "s", "my-bucket", given)
            self.assertEqual(st.endpoint, "https://s3.us-west-004.backblazeb2.com", given)

    def test_wrong_region_redirect_is_fixed(self):
        st = storage.B2Storage("k", "s", "my-bucket", "s3.us-east-005.backblazeb2.com")
        redirect = ClientError({"Error": {"Code": "302", "Message": "Found"},
                                "ResponseMetadata": {"HTTPStatusCode": 302}}, "HeadBucket")
        calls = []

        def head_bucket(Bucket):
            calls.append(st.endpoint)
            if st.endpoint.endswith("us-east-005.backblazeb2.com"):
                raise redirect
            return {}

        with mock.patch("urllib.request.urlopen", fake_urlopen), \
             mock.patch.object(storage.B2Storage, "_connect", lambda self, ep: setattr(self, "endpoint", ep)):
            st.client = mock.Mock(head_bucket=head_bucket)
            st.check()
        self.assertEqual(st.endpoint, "https://s3.us-west-004.backblazeb2.com")
        self.assertEqual(len(calls), 2)

    def test_missing_bucket_message(self):
        st = storage.B2Storage("k", "s", "nope", "s3.us-west-004.backblazeb2.com")
        st.client = mock.Mock(head_bucket=mock.Mock(side_effect=ClientError(
            {"Error": {"Code": "404"}, "ResponseMetadata": {"HTTPStatusCode": 404}}, "HeadBucket")))
        with self.assertRaises(storage.B2ConfigError) as ctx:
            st.check()
        self.assertIn("B2_BUCKET", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
