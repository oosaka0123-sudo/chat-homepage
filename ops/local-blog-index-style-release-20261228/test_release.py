import unittest
from unittest.mock import patch as mock_patch
import release

class ReleaseTest(unittest.TestCase):
    def test_patch_each(self):
        for region,p in release.PREFIX.items():
            raw = f'<html><head></head><body><ul data-{p}-list><li>article</li></ul></body></html>'.encode()
            new = release.patch(region, raw)
            self.assertEqual(new.replace(release.STYLES[region].encode(), b""), raw)
            self.assertEqual(release.patch(region,new),new)
            with self.assertRaises(RuntimeError):
                release.patch(region,raw.replace(b'</head>',f'<style id="{p}-index-card-style">other</style></head>'.encode()))
            with self.assertRaises(RuntimeError):
                release.patch(region,b"<html><head></head><body></body></html>")
    def test_digest_or_noop_does_not_connect(self):
        for region,p in release.PREFIX.items():
            raw = f'<head></head><ul data-{p}-list></ul>'.encode()
            class Fake:
                @staticmethod
                def public(path):
                    assert path == release.TARGET
                    return raw
                @staticmethod
                def connect():
                    raise AssertionError("No FTP in plan or wrong digest")
            release.run(region,"plan",mod=Fake())
            with self.assertRaises(RuntimeError):
                release.run(region,"publish","0"*64,mod=Fake())

    def test_verified_release_and_rollback(self):
        region = "kyushu"
        raw = b'<head></head><ul data-klb-list></ul>'
        target = release.patch(region,raw)
        for rollback in (False, True):
            writes = []
            state = {"content":raw,"reads":0}
            class Fake:
                @staticmethod
                def public(path):
                    state["reads"] += 1
                    if rollback and state["reads"] == 3:
                        return b"unverified"
                    return state["content"]
                @staticmethod
                def connect():
                    return Fake()
                def close(self):
                    pass
                @staticmethod
                def Remote(ftp):
                    return Fake()
                def fresh_read(self,path):
                    return state["content"]
            def store(remote, data):
                writes.append(data)
                state["content"] = data
            with mock_patch.dict(release.os.environ, {"CONFIRM_INDEX_DOMAIN":"kyushu.rss7.net"}), mock_patch.object(release,"atomic",side_effect=store):
                if rollback:
                    with self.assertRaises(RuntimeError):
                        release.run(region,"publish",release.sha(raw),Fake())
                else:
                    release.run(region,"publish",release.sha(raw),Fake())
            self.assertEqual(writes,[target,raw] if rollback else [target])
            self.assertEqual(state["content"],raw if rollback else target)

if __name__ == "__main__":
    unittest.main()
