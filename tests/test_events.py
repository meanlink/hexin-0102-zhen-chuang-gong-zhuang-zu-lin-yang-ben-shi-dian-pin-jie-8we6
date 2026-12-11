"""Source idempotency, bad anchors and receipt correction."""
from domain import events, seed
from runtime.errors import BusinessError
from tests.desk import DeskTest


class EventTests(DeskTest):
    def test_exact_replay_keeps_original_arrival_position(self):
        original = events.find(self.conn,"IN-ELM")
        duplicate = events.append(self.conn,seed.evt("IN-ELM"))
        self.assertTrue(duplicate["deduplicated"])
        self.assertEqual(duplicate["event"]["seq"],original["seq"])

    def test_mutation_of_external_event_identity_fails(self):
        changed = seed.evt("IN-ELM",event_at="11:58:00")
        with self.assertRaisesRegex(BusinessError,"different original contents"):
            events.append(self.conn,changed)
        self.assertEqual(events.find(self.conn,"IN-ELM")["event_at"],events.find(self.conn,"OUT-ELM")["event_at"]+2400)

    def test_same_serial_cannot_join_other_rental_checkout(self):
        repayment = seed.evt("IN-ASH-PAPER",anchor="OUT-ELM")
        with self.assertRaises(BusinessError) as error:
            events.append(self.conn,repayment)
        self.assertEqual(error.exception.code,"anchor_scope")
        self.assertIsNone(events.find(self.conn,"IN-ASH-PAPER"))

    def test_missing_checkout_anchor_stays_quarantined(self):
        late = self.accept_correction(anchor="OUT-LOST")
        self.assertTrue(late["awaiting_anchor"])
        self.assertTrue(late["event"]["late"])
        history = events.exposure_timeline(self.conn,{"quote":"QUOTE-ASH","as_of":seed.instant("13:45:00")})
        self.assertEqual(history["quarantined"],["IN-ASH-PAPER"])
        self.assertIsNone(history["effective_return"])

    def test_void_is_explicit_return_record_not_last_write_wins(self):
        receipt = self.accept_correction()["event"]
        void = seed.evt("IN-ASH-PAPER",kind="void_return",event_ref="VOID-ASH",event_at="11:05:00",
                        seen_at="13:35:00",anchor=receipt["event_ref"])
        events.append(self.conn,void)
        result = self.label(clock="13:40:00")
        self.assertEqual(result["label"],0)
        self.assertEqual(result["label_reason"],"no_return")
        self.assertIsNone(result["return_event"])

    def test_checkout_expiry_is_exclusive(self):
        late = seed.evt("OUT-ASH",event_ref="OUT-FIR",rental="RENT-FIR",quote="QUOTE-FIR",
                       asset="TOOL-77",event_at="11:45:00",seen_at="12:27:00")
        with self.assertRaisesRegex(BusinessError,"quote expired"):
            events.append(self.conn,late)

    def test_review_lane_uses_own_visibility_cutoff(self):
        self.accept_correction()
        old = events.review_lane(self.conn,{"lane":"returns","as_of":seed.instant("13:20:00")})
        future = events.review_lane(self.conn,{"lane":"returns","as_of":seed.instant("13:40:00")})
        self.assertFalse(old["late_arrivals"])
        self.assertEqual(future["late_arrivals"][0]["event_ref"],"IN-ASH-PAPER")
        self.assertIsNone(future["late_arrivals"][0]["scope_issue"])

    def test_unrelated_asset_serial_triggers_scope_error(self):
        with self.assertRaisesRegex(BusinessError,"different checkouts"):
            self.accept_correction(asset="TOOL-77")

    def test_cannot_assign_knowledge_time_before_already_observed_frontier(self):
        with self.assertRaises(BusinessError) as failure:
            self.accept_correction(seen_at="12:20:00")
        self.assertEqual(failure.exception.code,"arrival_before_frontier")
        self.assertIsNone(events.find(self.conn,"IN-ASH-PAPER"))
        self.assertEqual(self.label(clock="12:30:00")["label"],0)
