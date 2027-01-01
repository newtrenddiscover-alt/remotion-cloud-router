"""Free tests: no network, no pod. Run: python -m unittest discover tests"""
import sys, tarfile, tempfile, time, unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "pod")]
import agent, router  # noqa: E402


def gpu(name, price, vcpu, **kw):
    return {"id": name, "name": name, "manufacturer": "NVIDIA", "secure": True, "price": {"secure": price}, "memory": 24, "minVcpuCount": vcpu, "availability": "HIGH", **kw}


class Choice(unittest.TestCase):
    def test_best_price_per_core_within_limit(self):
        rows = router.choose([gpu("A", .5, 8), gpu("B", .7, 16), gpu("C", .9, 64), gpu("D", .1, 4), gpu("E", .1, 32, availability="NONE"), gpu("RTX 2000 Ada", .2, 16)], .75)
        self.assertEqual([r["id"] for r in rows], ["B", "A"])

    def test_life_never_costs_more_than_the_cap(self):
        for price in (.17, .34, .72):
            self.assertLess(router.limit_minutes(.5, price) * price / 60, .5)


class Pack(unittest.TestCase):
    def test_secrets_and_node_modules_stay_home(self):
        with tempfile.TemporaryDirectory() as d:
            d = Path(d)
            for f in ("p/package.json", "p/.env", "p/.env.local", "p/.npmrc", "p/a.pem", "p/node_modules/x/i.js", "p/src/index.ts", "p/public/v.mp4"):
                (d / f).parent.mkdir(parents=True, exist_ok=True)
                (d / f).write_text("x")
            router.pack(d / "p", d / "t.tgz")
            with tarfile.open(d / "t.tgz") as t:
                self.assertEqual(sorted(t.getnames()), ["package.json", "public/v.mp4", "src/index.ts"])
            agent.unpack(d / "t.tgz", d / "u")
            self.assertEqual((d / "u/src/index.ts").read_text(), "x")


class Always(unittest.TestCase):
    def run_with(self, **pod):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "package.json").write_text("{}")
            card = {"id": "X", "price": .5, "vcpu": 8, "memory": 24}
            with mock.patch.object(router, "start", return_value=("pod1", card, time.time(), 30)), mock.patch.object(router, "our_pods", return_value=[]), \
                    mock.patch.object(router, "delete_pod", return_value=True) as gone, mock.patch.multiple(router.Pod, **pod):
                code = router.main(["render", "--dir", d, "--comp", "Main", "--out", str(Path(d) / "o.mp4")])
                return code, gone

    def test_pod_is_deleted_after_a_failed_render(self):
        code, gone = self.run_with(status=lambda s, tries=6: {"state": "failed", "error": "boom", "log": []}, ask=lambda *a, **k: b"{}")
        self.assertEqual(code, 1)
        gone.assert_called_once_with("pod1")

    def test_pod_is_deleted_after_ctrl_c(self):
        def stop(*a, **k):
            raise KeyboardInterrupt
        code, gone = self.run_with(status=stop)
        self.assertEqual(code, 1)
        gone.assert_called_once_with("pod1")


class Agent(unittest.TestCase):
    def test_project_folder_cannot_leave_the_repository(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertRaises(RuntimeError, agent.inside, d, "../..")
            self.assertEqual(agent.inside(d, None), Path(d).resolve())

    def test_only_https_projects(self):
        self.assertRaises(RuntimeError, agent.fetch_project, "--upload-pack=x", "y")

    def test_page_without_token_hides_log_and_link(self):
        agent.STATE.update(state="done", log=["secret line"])
        self.assertNotIn(b"secret line", agent.page(None, 0))
        self.assertIn(b"/file?token=abc", agent.page("abc", 0))


if __name__ == "__main__":
    unittest.main()
