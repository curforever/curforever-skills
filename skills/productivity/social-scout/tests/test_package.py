import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class Package(unittest.TestCase):
    def test_manual_only(self):
        data = (ROOT/'agents/openai.yaml').read_text(encoding='utf-8')
        self.assertRegex(data, r'(?m)^policy:\r?\n  allow_implicit_invocation: false$')
        self.assertIn('display_name: "口碑调研"', data)
        self.assertIn('$social-scout', data)
        doc = (ROOT/'SKILL.md').read_text(encoding='utf-8')
        self.assertTrue(doc.startswith('---\nname: social-scout\n'))
        self.assertIn('仅显式', doc.split('---')[1])

    def test_references(self):
        doc = (ROOT/'SKILL.md').read_text(encoding='utf-8')
        links = re.findall(r'\]\(((?:references|scripts|tests)/[^)]+)\)', doc)
        self.assertTrue({'references/search.md','references/evidence.md','references/media.md'} <= set(links))
        for link in links:
            self.assertTrue((ROOT/link).is_file(), link)

    def test_portable(self):
        for p in ROOT.rglob('*'):
            if p.suffix in {'.md', '.yaml', '.ps1', '.py'}:
                self.assertNotRegex(p.read_text(encoding='utf-8'), r'(?i)\b[A-Z]:[\\/](?![\\/])')
