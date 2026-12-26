import unittest

import app


def send_back_script():
    script = app.INDEX_HTML
    start = script.index("async function sendBackSelected")
    end = script.index("async function resetSelected", start)
    return script[start:end]


class SendBackFollowTests(unittest.TestCase):
    def test_send_back_follows_the_sent_images_tier(self):
        body = send_back_script()
        self.assertIn("data.items[images[0]]?.[nodeKey()]", body)
        self.assertIn("state.activeNode = dest;", body)
        self.assertIn("state.activeFilter = null;", body)

    def test_send_back_no_longer_stays_on_the_active_section(self):
        body = send_back_script()
        self.assertNotIn("remainingAtCurrent", body)
        self.assertNotIn("prevNode", body)

    def test_group_tab_follows_through_node_key(self):
        # nodeKey() resolves to group_step on the Group tab, so the same
        # follow expression covers group steps too.
        script = app.INDEX_HTML
        key = script[script.index("function nodeKey()"):]
        key = key[:key.index("}", key.index("return ")) + 1]
        self.assertIn('state.tab === "group" ? "group_step"', key)


if __name__ == "__main__":
    unittest.main()
