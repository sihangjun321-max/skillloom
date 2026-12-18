import unittest
from pathlib import Path
from unittest.mock import patch

import roundtrip


class RoundTripTests(unittest.TestCase):
    def test_bundled_samples_are_self_contained(self):
        errors=[]
        samples=list(roundtrip.samples(None,errors))
        self.assertEqual(len(samples),10)
        self.assertFalse(errors)
        for _,spec,source,plan in samples:
            lines=source.splitlines()
            self.assertEqual(len(lines),len(spec[5]))
            for refs in plan["sourceMap"].values():
                self.assertTrue(all(1<=n<=len(lines) and lines[n-1].strip() for n in refs))

    def test_changed_source_reports_referenced_line_and_continues(self):
        specs=list(roundtrip.suite())
        baseline={spec[0]:"\n".join("example "+str(n) for n in range(1,spec[2]+1)) for spec in specs}
        hashes={k:roundtrip.digest(v) for k,v in baseline.items()}
        lines={spec[0]:{n:roundtrip.digest("example "+str(n))[:12] for _,n,_ in spec[5]} for spec in specs}
        errors=[]
        baseline[specs[2][0]]=baseline[specs[2][0]].replace("example 45","changed")
        with patch.object(roundtrip,"HASHES",hashes),patch.object(roundtrip,"LINE_HASHES",lines), \
                patch.object(Path,"read_text",lambda path,**kw: baseline[path.parent.name]):
            items=list(roundtrip.samples(Path("test-root"),errors))
        self.assertEqual([item[0] for item in items],[1,2,4,5,6,7,8,9,10])
        self.assertEqual(len(errors),1)
        self.assertIn("requesting-code-review/SKILL.md",errors[0]["path"])
        self.assertEqual(errors[0]["changedReferences"],[45])
