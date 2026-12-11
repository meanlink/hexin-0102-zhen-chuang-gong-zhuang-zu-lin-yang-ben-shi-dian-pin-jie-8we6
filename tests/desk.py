"""Isolated fixture with all three incoming feeds and an actual SQLite store."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from domain import events, labeler, seed
from runtime.storage import connect


class DeskTest(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "history.db"
        self.conn = connect(self.path)
        self.addCleanup(self.conn.close)
        seed.seed(self.conn)
        self.conn.commit()

    def label(self,quote="QUOTE-ASH",clock="12:30:00"):
        return labeler.inspect(self.conn,{"quote":quote,"as_of":seed.instant(clock)})["sample"]

    def accept_correction(self,**changes):
        return events.append(self.conn,seed.evt("IN-ASH-PAPER",**changes))
