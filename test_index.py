import tempfile
import unittest
from pathlib import Path
from index_uvm import Index, TIME

class IndexTests(unittest.TestCase):
    def test_transcript(self):
        with Path(__file__).with_name("example.log").open("rb") as f, tempfile.TemporaryFile() as t:
            idx = Index(f,t)
            try:
                self.assertEqual(idx.groups,[("TEXT",""),("INFO","START"),("INFO","PACKET"),("WARNING","STALL"),("ERROR","PACKET"),("FATAL","STOP")])
                start = idx.entry(2)[0]
                stop = idx.entry(3)[0]
                self.assertIn(b"data = 4",idx.data[start:stop])
                self.assertEqual(TIME.search(idx.data,start,stop)[1],b"7.5 ns")
                self.assertEqual(idx.seek_visible(2,1,{2,3}),4)
                self.assertIsNone(idx.seek_visible(0,1,set(range(6))))
            finally:
                idx.close()

if __name__ == "__main__":
    unittest.main()
