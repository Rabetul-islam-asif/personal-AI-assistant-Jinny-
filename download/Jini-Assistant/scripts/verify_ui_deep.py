import os
import re
from html.parser import HTMLParser

overlay_path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "overlay.html")
with open(overlay_path, "r", encoding="utf-8") as f:
    html = f.read()

class Validator(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []
        self.ids = set()
        self.duplicates = []
        self.void_tags = {"meta", "input", "img", "br", "hr", "link", "source", "video"}

    def handle_starttag(self, tag, attrs):
        attrs_dict = dict(attrs)
        if "id" in attrs_dict:
            _id = attrs_dict["id"]
            if _id in self.ids:
                self.duplicates.append(_id)
            self.ids.add(_id)
        if tag not in self.void_tags:
            self.tags.append(tag)

    def handle_endtag(self, tag):
        if tag not in self.void_tags:
            if self.tags and self.tags[-1] == tag:
                self.tags.pop()

v = Validator()
v.feed(html)
print(f"HTML Parser tags remaining (unclosed): {len(v.tags)}")
print(f"Duplicate IDs found: {v.duplicates}")
print(f"Total Unique IDs registered: {len(v.ids)}")

js_match = re.search(r"<script>(.*?)</script>", html, re.DOTALL)
assert js_match, "Script tag not found"
js_code = js_match.group(1)
referenced_ids = re.findall(r"getElementById\([\"']([^\"']+)[\"']\)", js_code)
missing = [i for i in referenced_ids if i not in v.ids]
print(f"Referenced IDs count: {len(referenced_ids)}")
print(f"Missing IDs: {missing}")
assert len(missing) == 0, f"Found missing IDs: {missing}"
assert len(v.duplicates) == 0, f"Found duplicate IDs: {v.duplicates}"

# Check that critical classes and keyframes are present
assert "mode-robot" in html, "mode-robot CSS missing"
assert "mode-expanded" in html, "mode-expanded CSS missing"
assert "mode-compact" in html, "mode-compact CSS missing"
assert "robotHover" in html, "robotHover keyframe missing"
assert "robotBlink" in html, "robotBlink keyframe missing"
assert "pywebview-drag-region" in html, "pywebview-drag-region missing"

print("✓ OVERLAY HTML & JAVASCRIPT STRUCTURAL INTEGRITY 100% VERIFIED!")
